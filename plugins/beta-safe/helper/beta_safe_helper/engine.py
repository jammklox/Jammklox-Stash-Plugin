"""Detection queue, on-demand rendering and the render cache."""

import asyncio
import concurrent.futures
import hashlib
import json
import logging
import os
import time

import aiohttp

from . import models, worker
from .stash import StashError

log = logging.getLogger("beta-safe")

INLINE_TIMEOUT = 8.0     # seconds a browser request waits for a fresh detection


def _sha(data):
    return hashlib.sha1(data).hexdigest()[:16]


def is_placeholder(kind, data):
    """Stash's built-in silhouette for performers, galleries ... without a picture.

    It is a small SVG, which Pillow cannot read and which holds nothing to censor. An SVG that
    embeds or links a picture is not one, and images of the library never are.
    """
    if kind == "image" or not data or len(data) > 200000:
        return False
    head = bytes(data[:1000]).lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if not head.startswith((b"<svg", b"<?xml", b"<!--", b"<!doctype svg")):
        return False
    low = bytes(data).lower()
    return b"<svg" in low and not any(x in low for x in (b"<image", b"<foreignobject", b"<script", b"data:"))


class Engine:
    def __init__(self, config, db, stash):
        self.config = config
        self.db = db
        self.stash = stash
        self.pool = None
        self.workers = 0
        self.model_name = None
        self.model_path = None
        self.inflight = {}
        self.bg_running = set()
        self.wake = asyncio.Event()
        self.jobs = {}            # name -> {"state", "done", "total", "started", "error"}
        self.last_poll = None
        self.model_error = None
        self.index = None         # QuizIndex (Body Quiz), set by __main__
        self.rate = (0, 0.0)      # (items detected, seconds) of the last finished batch

    # ------------------------------------------------------------ lifecycle
    async def start(self):
        self.db.requeue("status='error'")   # retry after restarts (e.g. model fixed)
        await self.apply_settings()
        loop = asyncio.get_running_loop()
        self.tasks = [loop.create_task(self._detect_loop()), loop.create_task(self._poll_loop())]

    async def stop(self):
        for t in getattr(self, "tasks", []):
            t.cancel()
        if self.pool:
            self.pool.shutdown(wait=False, cancel_futures=True)

    async def apply_settings(self):
        s = self.db.settings()
        workers = max(1, min(8, int(s["workers"])))
        if workers != self.workers:
            old = self.pool
            self.pool = concurrent.futures.ProcessPoolExecutor(
                max_workers=workers, initializer=worker.init_worker, initargs=(19,))
            self.workers = workers
            if old:
                old.shutdown(wait=False, cancel_futures=True)
        if not s["auto_detect"]:
            # background detection is off: queued background items belong in the backlog,
            # where the batch tasks find them (task batches keep running)
            parked = self.db.park_background()
            if parked:
                log.info("auto detect is off: %d queued items moved to the backlog", parked)
        if s["model"] != self.model_name:
            try:
                self.model_path = await asyncio.to_thread(models.ensure_model, self.config.model_dir, s["model"])
                self.model_name = s["model"]
                self.model_error = None
            except Exception as exc:  # noqa: BLE001
                self.model_error = str(exc)
                log.error("model %s unavailable: %s", s["model"], exc)
                if not self.model_path:
                    self.model_path = await asyncio.to_thread(models.ensure_model, self.config.model_dir, "320n")
                    self.model_name = "320n"
        self.wake.set()

    async def _run(self, fn, *args):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.pool, fn, *args)

    # ------------------------------------------------------------- helpers
    def kinds(self, s=None):
        s = s or self.db.settings()
        kinds = ["image", "scene"]
        if s["censor_performers"]:
            kinds.append("performer")
        if s["censor_galleries"]:
            kinds.append("gallery")
        if s["censor_groups"]:
            kinds += ["group_front", "group_back"]
        return kinds

    def active_preset(self, s=None):
        s = s or self.db.settings()
        preset = self.db.preset(s["active_preset"])
        if preset is None:
            presets = self.db.presets()
            preset = presets[0] if presets else {"id": "", "hash": "none", "rules": {}, "fallback": "full"}
        return preset

    def _cache_path(self, kind, mid, variant, key):
        return os.path.join(self.config.cache_dir, kind, variant, str(mid // 1000), "%d_%s.jpg" % (mid, key))

    @staticmethod
    def _key(preset, row):
        # sticker_fp: presets with the sticker effect re-render when the censor stickers change
        det = hashlib.sha1(("%s|%s|%s" % (row["source_sha"], row["model"], preset.get("sticker_fp", "")))
                           .encode()).hexdigest()[:10]
        return "%s_%s" % (preset["hash"], det)

    def _with_stickers(self, preset):
        """Presets using the sticker effect get the censor sticker folder and its fingerprint."""
        if not any((r or {}).get("effect") == "sticker" for r in (preset.get("rules") or {}).values()):
            return preset
        folder = os.path.join(self.config.data_dir, "stickers", "censor")
        now = time.time()
        cached = getattr(self, "_sticker_fp", None)
        if not cached or now - cached[0] > 10:
            try:
                names = sorted(n for n in os.listdir(folder) if not n.startswith("."))
                body = "|".join("%s:%d" % (n, os.path.getmtime(os.path.join(folder, n))) for n in names)
            except OSError:
                body = ""
            cached = (now, hashlib.sha1(body.encode()).hexdigest()[:8])
            self._sticker_fp = cached
        return dict(preset, sticker_dir=folder, sticker_fp=cached[1])

    @staticmethod
    def _write(path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp%d" % os.getpid()
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)

    async def _once(self, key, factory):
        """Run factory() once for concurrent identical requests."""
        fut = self.inflight.get(key)
        if fut is not None:
            return await asyncio.shield(fut)
        fut = asyncio.get_running_loop().create_task(factory())
        self.inflight[key] = fut
        try:
            return await asyncio.shield(fut)
        finally:
            if fut.done():
                self.inflight.pop(key, None)
            else:
                fut.add_done_callback(lambda _f: self.inflight.pop(key, None))

    # ----------------------------------------------------------- detection
    async def detect_item(self, kind, mid, data=None):
        """Fetch the source, run NudeNet if it changed, store. Returns the media row."""
        async def work():
            src = data if data is not None else await self.stash.fetch_source(kind, mid)
            sha = _sha(src)
            row = self.db.media(kind, mid)
            if row and row["source_sha"] == sha and row["model"] == self.model_name and row["dets"] is not None:
                self.db.mark_unchanged(kind, mid)
            elif is_placeholder(kind, src):
                # nothing to detect; width 0 marks it, so a real picture set later is detected first
                self.db.store_detection(kind, mid, sha, self.model_name, 0, 0, [])
            else:
                width, height, dets = await self._run(worker.detect, self.model_path, src)
                self.db.store_detection(kind, mid, sha, self.model_name, width, height, dets)
                if kind == "image" and self.index is not None:
                    try:
                        self.index.rebuild([mid])
                    except Exception as exc:  # noqa: BLE001
                        log.warning("quiz index for image %s: %s", mid, exc)
            return self.db.media(kind, mid)

        return await self._once(("detect", kind, mid), work)

    async def _detect_loop(self):
        while True:
            try:
                s = self.db.settings()
                rows = [r for r in self.db.next_pending(64, self.kinds(s))
                        if (r["kind"], r["id"]) not in self.bg_running]
                if self._paused(s) or not s["auto_detect"]:
                    # the pause window and "auto detect off" hold background work,
                    # not batches you started yourself
                    rows = [r for r in rows if r["priority"] >= 2]
                    if not rows:
                        await self._sleep(60)
                        continue
                if not rows:
                    await self._sleep(30)
                    continue
                for r in rows:
                    # Slots are counted against self.workers on every pass (no semaphore):
                    # apply_settings can change the worker count while we wait here.
                    while len(self.bg_running) >= self.workers:
                        await asyncio.sleep(0.1)
                    key = (r["kind"], r["id"])
                    self.bg_running.add(key)
                    asyncio.get_running_loop().create_task(self._bg_one(key))
                # wait for a free slot before fetching the next rows
                while len(self.bg_running) >= self.workers:
                    await asyncio.sleep(0.2)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("detection loop")
                await asyncio.sleep(10)

    async def _bg_one(self, key):
        kind, mid = key
        try:
            await self.detect_item(kind, mid)
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as exc:
            # Stash not reachable (restarting?) - keep it queued and slow down
            log.info("Stash not reachable (%s), retrying later", exc)
            await asyncio.sleep(15)
        except StashError as exc:
            self.db.mark_error(kind, mid, exc)
        except asyncio.CancelledError:
            # the old pool was shut down (worker count changed): the row stays pending
            # and the loop picks it up again with the new pool
            pass
        except Exception as exc:  # noqa: BLE001
            log.warning("detect %s %s failed: %s", kind, mid, exc)
            self.db.mark_error(kind, mid, exc)
        finally:
            self.bg_running.discard(key)

    async def _sleep(self, seconds):
        self.wake.clear()
        try:
            await asyncio.wait_for(self.wake.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    @staticmethod
    def _paused(s):
        a, b = s.get("pause_from") or "", s.get("pause_to") or ""
        if len(a) != 5 or len(b) != 5:
            return False
        now = time.strftime("%H:%M")
        return (a <= now < b) if a <= b else (now >= a or now < b)

    # ------------------------------------------------------------- polling
    async def _poll_loop(self):
        await asyncio.sleep(5)
        while True:
            s = self.db.settings()
            if s["auto_detect"]:
                try:
                    await self.sync_changed()
                except Exception as exc:  # noqa: BLE001
                    log.warning("poll failed: %s", exc)
            await self.sync_index()
            await asyncio.sleep(max(1, int(s["poll_minutes"])) * 60)

    async def sync_index(self, full=False):
        """Body Quiz index (sizes, performers, tags). Cheap after the first run."""
        if self.index is None:
            return 0
        try:
            return await self.index.sync(full=full)
        except Exception as exc:  # noqa: BLE001
            log.warning("quiz index sync failed: %s", exc)
            return 0

    async def sync_changed(self, full=False, status="pending"):
        s = self.db.settings()
        groups = ["image", "scene"]
        if s["censor_performers"]:
            groups.append("performer")
        if s["censor_galleries"]:
            groups.append("gallery")
        if s["censor_groups"]:
            groups.append("group")
        found = 0
        for group in groups:
            since = None if full else self.db.get_meta("wm_" + group)
            # The very first listing of a group (fresh install) is the whole library:
            # it goes into the backlog for the batch tasks, not into the background queue.
            st = "backlog" if since is None else status
            newest = since or ""
            batch = []
            async for kind, mid, updated in self.stash.list_changed(group, since):
                batch.append((kind, mid, updated))
                newest = max(newest, updated or "")
                if len(batch) >= 500:
                    found += self.db.bulk_seen(batch, st)
                    batch = []
            found += self.db.bulk_seen(batch, st)
            if newest:
                self.db.set_meta("wm_" + group, newest)
        self.last_poll = time.time()
        if found:
            self.wake.set()
        return found

    # ---------------------------------------------------------- rendering
    async def censored(self, kind, mid, full=False, preset=None):
        """Return (path_or_bytes, etag). Never returns the original."""
        s = self.db.settings()
        preset = self._with_stickers(preset or self.active_preset(s))
        quality = s["jpeg_quality"]
        variant = "full" if full else "thumb"
        max_side = s["full_max_side"] if full else 0
        row = self.db.media(kind, mid)
        thumb_data = None
        if row is None or row["dets"] is None or row["width"] == 0:
            try:
                thumb_data = await self.stash.fetch_source(kind, mid)
                if is_placeholder(kind, thumb_data):
                    return thumb_data, None
                row = await asyncio.wait_for(asyncio.shield(self.detect_item(kind, mid, thumb_data)),
                                             INLINE_TIMEOUT)
            except asyncio.TimeoutError:
                return await self._placeholder(kind, mid, full, thumb_data, s), None
            except StashError:
                raise
        key = self._key(preset, row)
        path = self._cache_path(kind, mid, variant, key)
        if os.path.exists(path):
            return path, key

        async def work():
            if full:
                data = await self.stash.fetch_source(kind, mid, full=True)
            else:
                data = thumb_data if thumb_data is not None else await self.stash.fetch_source(kind, mid)
            dets = json.loads(row["dets"])
            out = await self._run(worker.render_censored, data, dets, preset, max_side, quality)
            self._write(path, out)
            return path

        try:
            return await self._once(("render", path), work), key
        except StashError:
            raise
        except Exception as exc:  # noqa: BLE001  (e.g. animated/video "images" Pillow cannot read)
            log.info("render %s %s (%s) failed: %s - serving censored thumbnail", kind, mid, variant, exc)
            if full:
                return await self.censored(kind, mid, full=False, preset=preset)
            return await self._placeholder(kind, mid, False, thumb_data, s), None

    async def _placeholder(self, kind, mid, full, data, s):
        try:
            if data is None:
                data = await self.stash.fetch_source(kind, mid)
            return await self._run(worker.render_obscured, data, 640, s["jpeg_quality"])
        except Exception:  # noqa: BLE001
            return b""

    async def obscured_url(self, path_qs):
        """Unrecognisable version of an arbitrary Stash picture (sprites, marker screenshots ...)."""
        s = self.db.settings()
        data = await self.stash.fetch_url(path_qs)
        return await self._run(worker.render_obscured, data, 4096, s["jpeg_quality"])

    async def preview(self, kind, mid, preset):
        row = self.db.media(kind, mid)
        data = await self.stash.fetch_source(kind, mid)
        if row is None or row["dets"] is None:
            row = await self.detect_item(kind, mid, data)
        dets = json.loads(row["dets"])
        s = self.db.settings()
        return await self._run(worker.render_censored, data, dets, self._with_stickers(preset), 0, s["jpeg_quality"])

    # ---------------------------------------------------------------- jobs
    HEARTBEAT = 15.0     # a task-started batch stops when its Stash task has not pinged for this long
    BATCH_JOBS = ("detect_batch", "detect_candidates", "prerender")

    def _job(self, name, total=0, task=False, limit=0):
        job = {"state": "running", "done": 0, "total": total, "started": time.time(), "error": None,
               "task": bool(task), "ping": time.time(), "limit": limit, "cancel": False}
        self.jobs[name] = job
        return job

    def ping(self, name):
        job = self.jobs.get(name)
        if job:
            job["ping"] = time.time()
        return job

    def _stopped(self, job):
        if job["cancel"]:
            return True
        if job["task"] and time.time() - job["ping"] > self.HEARTBEAT:
            log.info("Stash task stopped - cancelling the batch")
            job["cancel"] = True
            return True
        return False

    async def run_job(self, name, body=None):
        body = body or {}
        if name == "stop":
            return self.stop_batches()
        if self.jobs.get(name, {}).get("state") == "running":
            if body.get("task"):
                self.ping(name)        # a new task takes over the running job
                self.jobs[name]["task"] = True
            return {"state": "already running"}
        coro = {
            "detect_new": self._job_detect_new,
            "detect_all": self._job_detect_all,
            "redetect_all": self._job_redetect_all,
            "detect_batch": self._job_detect_batch,
            "detect_candidates": self._job_detect_candidates,
            "prerender": self._job_prerender,
            "cleanup": self._job_cleanup,
            "quiz_index": self._job_quiz_index,
        }.get(name)
        if coro is None:
            raise ValueError("unknown job %s" % name)
        try:
            limit = max(0, int(float(body.get("limit") or 0)))
        except (TypeError, ValueError):
            limit = 0
        job = self._job(name, task=body.get("task"), limit=limit)

        async def runner():
            try:
                await coro(job)
                if job["state"] == "running":
                    job["state"] = "cancelled" if job["cancel"] else "finished"
            except Exception as exc:  # noqa: BLE001
                log.exception("job %s", name)
                job.update(state="failed", error=str(exc))
            job["finished"] = time.time()

        asyncio.get_running_loop().create_task(runner())
        return {"state": "started"}

    def stop_batches(self):
        stopped = []
        for name, job in self.jobs.items():
            if name in self.BATCH_JOBS and job.get("state") == "running":
                job["cancel"] = True
                stopped.append(name)
        n = self.db.cancel_batch(None)
        return {"state": "stopped", "jobs": stopped, "requeued": n}

    async def _job_detect_new(self, job):
        job["done"] = await self.sync_changed()
        await self.sync_index()

    async def _job_detect_all(self, job):
        """Make every known item part of the backlog. Detection then runs in batches."""
        job["done"] = await self.sync_changed(full=True, status="backlog")
        job["done"] += self.db.requeue("status='error'")
        self.db.set_meta("full_synced", str(time.time()))
        self.wake.set()

    async def _job_redetect_all(self, job):
        job["done"] = self.db.reset_all()
        job["done"] += await self.sync_changed(full=True, status="backlog")
        self.db.set_meta("full_synced", str(time.time()))
        self.wake.set()

    async def _job_quiz_index(self, job):
        job["done"] = await self.sync_index(full=True)
        if self.index is not None:
            job["done"] = await asyncio.to_thread(self.index.rebuild_all)

    async def _job_detect_candidates(self, job):
        await self._job_detect_batch(job, candidates_only=True)

    async def _job_detect_batch(self, job, candidates_only=False):
        """Queue up to `limit` backlog items (game pictures first) and wait until they are detected."""
        if not self.db.get_meta("full_synced"):
            await self.sync_changed(full=True, status="backlog")
            self.db.set_meta("full_synced", str(time.time()))
        else:
            await self.sync_changed()
        await self.sync_index()
        kinds = ["image"] if candidates_only else self.kinds()
        batch = "b%d" % int(time.time() * 1000)
        job["batch"] = batch
        job["total"] = self.db.queue_batch(batch, job["limit"], kinds, self.model_name, candidates_only)
        job["backlog"] = self.db.backlog_count(self.kinds(), self.model_name)
        self.wake.set()
        started = time.time()
        while True:
            await asyncio.sleep(2)
            counts = self.db.batch_counts(batch)
            job["done"] = counts.get("done", 0) + counts.get("error", 0)
            if job["done"] and time.time() > started:
                job["rate"] = round(job["done"] / (time.time() - started), 2)
            if self._stopped(job):
                self.db.cancel_batch(batch)
                return
            if not counts.get("pending"):
                break
        self.rate = (job["done"], time.time() - started)
        job["backlog"] = self.db.backlog_count(self.kinds(), self.model_name)

    async def _job_prerender(self, job):
        """Render up to `limit` not yet cached thumbnails for the active preset."""
        s = self.db.settings()
        preset = self.active_preset(s)
        kinds = self.kinds(s)
        total = sum(self.db.counts().get(k, {}).get("done", 0) for k in kinds)
        job["total"] = min(total, job["limit"]) if job["limit"] else total
        job["skipped"] = 0
        sem = asyncio.Semaphore(self.workers)

        async def one(kind, mid):
            try:
                await self.censored(kind, mid, preset=preset)
            except Exception:  # noqa: BLE001
                pass
            finally:
                job["done"] += 1
                sem.release()

        started = 0
        for kind in kinds:
            after = 0
            while True:
                ids = self.db.done_ids(kind, after, 500)
                if not ids:
                    break
                for mid in ids:
                    if self._stopped(job) or (job["limit"] and started >= job["limit"]):
                        break
                    row = self.db.media(kind, mid)
                    if row is None or os.path.exists(self._cache_path(kind, mid, "thumb", self._key(preset, row))):
                        job["skipped"] += 1
                        continue
                    await sem.acquire()
                    started += 1
                    asyncio.get_running_loop().create_task(one(kind, mid))
                else:
                    after = ids[-1]
                    continue
                break
            if self._stopped(job) or (job["limit"] and started >= job["limit"]):
                break
        job["total"] = started
        for _ in range(self.workers):
            await sem.acquire()

    async def _job_cleanup(self, job):
        s = self.db.settings()
        job["done"] = await asyncio.to_thread(
            cleanup_cache, self.config.cache_dir, self.db.preset_hashes(), s["cache_max_gb"])

    async def delete_preset_files(self, phash):
        return await asyncio.to_thread(cleanup_cache, self.config.cache_dir, None, None, phash)

    def cache_size(self):
        total = 0
        for base, _dirs, files in os.walk(self.config.cache_dir):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(base, f))
                except OSError:
                    pass
        return total


def cleanup_cache(cache_dir, keep_hashes=None, max_gb=None, drop_hash=None):
    """Delete renders of unknown/dropped presets, then trim to max_gb (oldest first)."""
    removed = 0
    files = []
    now = time.time()
    for base, _dirs, names in os.walk(cache_dir):
        for name in names:
            path = os.path.join(base, name)
            if ".tmp" in name:
                try:
                    if now - os.path.getmtime(path) > 3600:
                        os.remove(path)
                except OSError:
                    pass
                continue
            parts = name[:-4].split("_")
            phash = parts[1] if len(parts) >= 3 else ""
            if (drop_hash and phash == drop_hash) or (keep_hashes is not None and phash not in keep_hashes):
                try:
                    os.remove(path)
                    removed += 1
                except OSError:
                    pass
                continue
            try:
                st = os.stat(path)
                files.append((st.st_atime, st.st_size, path))
            except OSError:
                pass
    if max_gb:
        limit = float(max_gb) * 1024 ** 3
        total = sum(f[1] for f in files)
        if total > limit:
            for _atime, size, path in sorted(files):
                try:
                    os.remove(path)
                    removed += 1
                    total -= size
                except OSError:
                    pass
                if total <= limit * 0.9:
                    break
    return removed
