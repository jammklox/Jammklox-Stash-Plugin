"""Review, queue, download, scan and metadata logic."""

import os
import time

import plog
from i18n import tr
from sites import SiteError, erome, nudostar
from sites.base import HttpClient, safe_component

FINALIZE_TASK = "Finalize imports"
PROCESS_TASK = "Process import queue"
DEFAULT_MARKER_TAG = "Erome/NudoStar Import"


# =================================================================== config
class Config:
    def __init__(self, env):
        s = env.get("settings") or {}
        self.image_path = (s.get("imagePath") or "").strip()
        self.video_path = (s.get("videoPath") or "").strip() or self.image_path
        self.skip_videos = bool(s.get("skipEromeVideos"))
        self.uploader_as = (s.get("eromeUploaderAs") or "studio").strip().lower()
        if self.uploader_as not in ("studio", "performer", "none"):
            self.uploader_as = "studio"
        marker = s.get("markerTag")
        self.marker_tag = DEFAULT_MARKER_TAG if marker is None or marker == "" else marker.strip()
        if self.marker_tag.lower() == "none":
            self.marker_tag = ""
        self.auto_create_tags = bool(s.get("autoCreateTags"))
        self.delay_ms = int(s.get("requestDelayMs") or 300)
        batch = s.get("watchlistBatch")
        self.watch_batch = 500 if batch in (None, "", 0) else int(batch)  # -1 = unlimited
        self.stashes = env.get("stashes") or []
        self.folder_galleries = env.get("folder_galleries")

    def client(self):
        return HttpClient(delay_ms=self.delay_ms)

    def _inside(self, path, kind):
        path = os.path.normpath(path)
        for stash in self.stashes:
            root = os.path.normpath(stash.get("path") or "")
            if not root:
                continue
            if path == root or path.startswith(root.rstrip(os.sep) + os.sep):
                if kind == "image" and stash.get("excludeImage"):
                    continue
                if kind == "video" and stash.get("excludeVideo"):
                    continue
                return True
        return False

    def problems(self):
        out = []
        if not self.image_path:
            out.append(tr("Plugin setting 'Download folder (images)' is empty.",
                          "Plugin-Einstellung 'Download folder (images)' ist leer."))
        elif not os.path.isabs(self.image_path):
            out.append(tr("Image folder must be an absolute path: %s",
                          "Bilder-Ordner muss ein absoluter Pfad sein: %s") % self.image_path)
        elif self.stashes and not self._inside(self.image_path, "image"):
            out.append(tr("Image folder %s is not inside a Stash library that scans images.",
                          "Bilder-Ordner %s liegt in keiner Stash-Bibliothek, die Bilder scannt.")
                       % self.image_path)
        if self.video_path and self.video_path != self.image_path and self.stashes \
                and not self._inside(self.video_path, "video"):
            out.append(tr("Video folder %s is not inside a Stash library that scans videos.",
                          "Video-Ordner %s liegt in keiner Stash-Bibliothek, die Videos scannt.")
                       % self.video_path)
        elif self.video_path == self.image_path and self.image_path and self.stashes \
                and not self._inside(self.video_path, "video"):
            out.append(tr("The image folder does not scan videos - erome videos would not become "
                          "scenes. Set 'Download folder (videos)'.",
                          "Bilder-Ordner scannt keine Videos - Erome-Videos würden nicht als "
                          "Szenen erkannt. Setze 'Download folder (videos)'."))
        return out

    def require(self):
        problems = self.problems()
        if problems:
            raise ValueError(" ".join(problems))


# ===================================================================== paths
def folder_rel(site, info):
    if site == "erome":
        user = safe_component(info.get("user") or "unknown", 60, "unknown")
        title = safe_component(info.get("title") or "", 60, "")
        name = (info["id"] + " " + title).strip()
        return os.path.join("erome", user, name)
    parts = [safe_component(p, 80, "") for p in
             (info.get("folder") or info["slug"]).replace("\\", "/").split("/")]
    parts = [p for p in parts if p and p not in (".", "..")] or [info["slug"]]
    return os.path.join("nudostar", *parts)


def target_dirs(config, payload):
    rel = payload["folder_rel"]
    return (os.path.join(config.image_path, rel),
            os.path.join(config.video_path or config.image_path, rel))


# ==================================================================== review
def _status(stash, store, kind, name):
    mapping = store.get_mapping(kind, name)
    if mapping:
        if mapping["ignore"]:
            return {"name": name, "status": "ignored", "action": "skip"}
        return {"name": name, "status": "mapped", "action": "use",
                "id": mapping["target_id"], "target": mapping["target_name"]}
    found = getattr(stash, "find_" + kind)(name)
    if found:
        return {"name": name, "status": "exists", "action": "use",
                "id": found["id"], "target": found["name"]}
    return {"name": name, "status": "missing", "action": "create"}


def review(stash, store, config, draft):
    """Attach Stash match status to every performer, studio and tag of a draft."""
    out = dict(draft)
    out["performers"] = []
    for p in draft.get("performers") or []:
        st = _status(stash, store, "performer", p["name"])
        if st["status"] == "missing":
            for alias in p.get("aliases") or []:
                alt = stash.find_performer(alias)
                if alt:
                    st = {"name": p["name"], "status": "exists", "action": "use",
                          "id": alt["id"], "target": alt["name"]}
                    break
        st["aliases"] = p.get("aliases") or []
        out["performers"].append(st)
    studio = draft.get("studio")
    out["studio"] = _status(stash, store, "studio", studio["name"]) if studio else None
    out["tags"] = []
    for t in draft.get("tags") or []:
        st = _status(stash, store, "tag", t["name"])
        if st["status"] == "missing" and not config.auto_create_tags and draft.get("auto"):
            st["action"] = "skip"
        out["tags"].append(st)
    if config.marker_tag:
        st = _status(stash, store, "tag", config.marker_tag)
        st["marker"] = True
        if st["action"] == "skip":
            st["action"] = "create"
        out["tags"].append(st)
    return out


def remember_mappings(store, reviewed):
    """Store user decisions (mapped to another entity / ignored) for next time."""
    for kind, entries in (("performer", reviewed.get("performers") or []),
                          ("tag", reviewed.get("tags") or []),
                          ("studio", [reviewed["studio"]] if reviewed.get("studio") else [])):
        for e in entries:
            if e.get("marker") or e.get("per_album"):
                continue
            if e.get("action") == "skip" and e.get("remember_ignore"):
                store.set_mapping(kind, e["name"], ignore=True)
            elif e.get("action") == "use" and e.get("id") and e.get("target") and \
                    e["target"].casefold() != e["name"].casefold():
                store.set_mapping(kind, e["name"], e["id"], e["target"])


# ================================================================= preview
def preview_url(stash, store, config, url_or_name, page=1):
    """Everything the UI needs to show for an input."""
    from sites import detect
    client = config.client()
    detected = detect(url_or_name)
    if not detected:
        slug = nudostar.slugify(url_or_name)
        if not slug:
            raise ValueError(tr("Unknown input: %s", "Unbekannte Eingabe: %s") % url_or_name)
        detected = ("nudostar", {"type": "model", "slug": slug, "num": None})
    site, parsed = detected

    if site == "nudostar":
        model = nudostar.fetch_model(client, parsed["slug"])
        if not model["count"]:
            model["count"] = nudostar.probe_count(client, parsed["slug"], 1)
        items = nudostar.model_items(model)
        items.reverse()  # newest first
        imported = store.imported_keys(i["key"] for i in items)
        for item in items:
            item["imported"] = item["key"] in imported
        watch = store.watch_get("nudostar", model["slug"])
        return {"site": site, "type": "model", "model": model, "items": items,
                "imported": len(imported), "watch": watch,
                "draft": nudostar.draft_metadata(model)}

    if parsed["type"] == "album":
        album = erome.fetch_album(client, parsed["id"])
        imported = store.imported_keys(i["key"] for i in album["items"])
        for item in album["items"]:
            item["imported"] = item["key"] in imported
        return {"site": site, "type": "album", "album": album, "items": album["items"],
                "imported": len(imported),
                "draft": erome.draft_metadata(album, config.uploader_as)}

    listing = erome.fetch_listing(client, parsed, page)
    ids = [a["id"] for a in listing["albums"]]
    done = set()
    for row in store.db.execute(
            "SELECT DISTINCT page_url FROM history WHERE site='erome' AND page_url IN (%s)"
            % ",".join("?" * len(ids)) if ids else "SELECT 1 WHERE 0",
            [erome.album_url(i) for i in ids]):
        done.add(row[0])
    for album in listing["albums"]:
        album["imported"] = album["url"] in done
        if not album.get("user") and parsed["type"] == "user":
            album["user"] = parsed["user"]
    listing["watch"] = store.watch_get("erome", parsed["user"]) \
        if parsed["type"] == "user" else None
    return {"site": site, "type": "listing", "listing": listing}


def preview_albums(store, config, keys, limit=60):
    """Several erome albums at once (multi-select in a listing). Items get album_id /
    album_title so the UI can group them; broken albums are reported, not fatal."""
    client = config.client()
    albums, items, failed = [], [], []
    for key in list(dict.fromkeys(str(k) for k in keys))[:limit]:
        try:
            album = erome.fetch_album(client, key)
        except SiteError as exc:
            failed.append({"id": key, "error": str(exc)})
            continue
        imported = store.imported_keys(i["key"] for i in album["items"])
        for item in album["items"]:
            item["imported"] = item["key"] in imported
            item["album_id"] = album["id"]
            item["album_title"] = album["title"]
            items.append(item)
        info = {k: v for k, v in album.items() if k != "items"}
        albums.append({"album": info, "imported": len(imported),
                       "draft": erome.draft_metadata(album, config.uploader_as)})
    if not albums:
        raise ValueError(tr("None of the albums could be loaded. ",
                            "Keines der Alben konnte geladen werden. ") +
                         "; ".join(f["error"] for f in failed[:3]))
    return {"site": "erome", "type": "multi", "albums": albums, "items": items,
            "imported": sum(1 for i in items if i["imported"]), "failed": failed}


# ==================================================================== queue
def clean_exclude(exclude, items):
    """Per-file exclusions from the review: {item_key: {"performers": [names],
    "tags": [names]}}. Keeps only selected items and non-empty lists."""
    keys = {i["key"] for i in items}
    out = {}
    for key, ex in (exclude or {}).items():
        if key not in keys or not isinstance(ex, dict):
            continue
        entry = {}
        for kind in ("performers", "tags"):
            names = [str(n) for n in (ex.get(kind) or []) if str(n)]
            if names:
                entry[kind] = sorted(set(names))
        if entry:
            out[key] = entry
    return out


def build_payload(config, site, info, items, reviewed, organized=False, watch=None,
                  exclude=None):
    if site == "erome":
        rel = folder_rel("erome", info)
        source_url = info["page_url"]
        if config.skip_videos:
            items = [i for i in items if i["kind"] != "video"]
    else:
        rel = folder_rel("nudostar", info)
        source_url = info["page_url"]
    keep = ("key", "kind", "num", "url", "page_url", "filename", "referer")
    return {
        "site": site,
        "source_url": source_url,
        "title": reviewed.get("title") or info.get("title") or "",
        "date": reviewed.get("date"),
        "details": reviewed.get("details") or "",
        "urls": reviewed.get("urls") or [source_url],
        "performers": reviewed.get("performers") or [],
        "studio": reviewed.get("studio"),
        "tags": reviewed.get("tags") or [],
        "organized": bool(organized),
        "folder_rel": rel,
        "items": [{k: i.get(k) for k in keep} for i in items],
        "exclude": clean_exclude(exclude, items),
        "watch": watch,
    }


def enqueue_lazy_erome(store, album_id, watch=None):
    url = erome.album_url(album_id)
    payload = {"site": "erome", "lazy": True, "album_id": album_id,
               "source_url": url, "watch": watch}
    return store.enqueue("erome", url, album_id, payload)


def _expand_lazy(stash, store, config, client, payload):
    album = erome.fetch_album(client, payload["album_id"])
    draft = erome.draft_metadata(album, config.uploader_as)
    draft["auto"] = True
    reviewed = review(stash, store, config, draft)
    new = build_payload(config, "erome", album, album["items"], reviewed,
                        watch=payload.get("watch"))
    return new


# ================================================================= process
def _mb(n):
    return "%.1f MB" % ((n or 0) / 1048576.0)


class _Progress:
    """Live progress of one queue entry: written to the DB for the UI (every ~1.5 s)
    and logged for large files (every 25 %), so long video downloads never look hung."""

    BIG = 20 * 1048576

    def __init__(self, store, entry_id, files):
        self.store = store
        self.entry_id = entry_id
        self.state = {"files": files, "file": 0, "name": "", "bytes": 0, "size": None,
                      "done_bytes": 0, "speed": 0.0, "started": time.time(),
                      "errors": 0, "skipped": 0}
        self.errors = 0
        self._last_write = 0.0
        self._last_plog = 0.0
        self._logged_quarter = 0
        self._file_started = time.time()

    def start_file(self, index, name):
        self.state.update(file=index, name=name, bytes=0, size=None)
        self._file_started = time.time()
        self._logged_quarter = 0
        self.flush()

    def update(self, written, size):
        self.state["bytes"] = written
        self.state["size"] = size
        elapsed = max(time.time() - self._file_started, 0.001)
        self.state["speed"] = written / elapsed
        if size and size >= self.BIG:
            quarter = int(written * 4 / size)
            if 0 < quarter < 4 and quarter > self._logged_quarter:
                self._logged_quarter = quarter
                plog.info("%s: %d%% (%s of %s, %s/s)" % (
                    self.state["name"], quarter * 25, _mb(written), _mb(size),
                    _mb(self.state["speed"])))
        self.flush()

    def finish_file(self, size, downloaded):
        self.state["done_bytes"] += size
        if not downloaded:
            self.state["skipped"] += 1
        elif size >= self.BIG:
            elapsed = max(time.time() - self._file_started, 0.001)
            plog.info("%s: done (%s in %ds)" % (self.state["name"], _mb(size), elapsed))
        self.state.update(bytes=size, size=size)
        self.flush()

    def flush(self, force=False):
        now = time.time()
        if not force and now - self._last_write < 1.5:
            return
        self._last_write = now
        self.state["errors"] = self.errors
        self.state["updated"] = now
        try:
            self.store.set_progress(self.entry_id, self.state)
        except Exception:  # progress is cosmetic - never break a download for it
            pass


def plog_throttled(meter, value):
    now = time.time()
    if now - meter._last_plog >= 1.0:
        meter._last_plog = now
        plog.progress(value)


def process_queue(stash, store, config, entry_ids=None):
    """Download every pending entry, then queue a scan + the finalize task."""
    config.require()
    client = config.client()
    entries = store.queue_entries(["pending", "downloading"], limit=10000)
    if entry_ids:
        wanted = {int(i) for i in entry_ids}
        entries = [e for e in entries if e["id"] in wanted]
    entries.reverse()  # oldest first
    if not entries:
        plog.info("Import queue is empty.")
        return {"processed": 0}

    # expand lazy entries (bookmarks / watchlist erome albums)
    for entry in entries:
        if entry["payload"].get("lazy"):
            try:
                entry["payload"] = _expand_lazy(stash, store, config, client, entry["payload"])
                store.update_queue(entry["id"], "pending", payload=entry["payload"],
                                   message="")
            except Exception as exc:  # removed/blocked album or anything unexpected
                store.update_queue(entry["id"], "failed", message=str(exc))
                plog.warning("Album %s: %s" % (entry["source_url"], exc))
                entry["failed"] = True
    entries = [e for e in entries if not e.get("failed")]

    total = sum(len(e["payload"]["items"]) for e in entries) or 1
    done = 0
    scan_dirs = []
    finished_ids = []
    for entry in entries:
        payload = entry["payload"]
        img_dir, vid_dir = target_dirs(config, payload)
        store.update_queue(entry["id"], "downloading", message="")
        errors = []
        files = []
        count = len(payload["items"])
        plog.info("Downloading %d file(s): %s" % (count, entry["title"]))
        meter = _Progress(store, entry["id"], count)
        for index, item in enumerate(payload["items"]):
            folder = vid_dir if item["kind"] == "video" else img_dir
            dest = os.path.join(folder, item["filename"])
            meter.start_file(index, item["filename"])

            def on_chunk(written, size, _done=done):
                frac = (written / size) if size else 0.0
                meter.update(written, size)
                plog_throttled(meter, (_done + min(frac, 1.0)) / total * 0.95)

            try:
                result = client.download(item["url"], dest, referer=item.get("referer"),
                                         progress=on_chunk)
                files.append({"key": item["key"], "path": dest, "kind": item["kind"],
                              "page_url": item.get("page_url"), "new": result["downloaded"]})
                meter.finish_file(result.get("size") or 0, result["downloaded"])
            except Exception as exc:  # site error, disk full, permissions ... - keep going
                errors.append("%s: %s" % (item["filename"], exc))
                plog.warning("%s: %s" % (item["filename"], exc))
                meter.errors += 1
            done += 1
            plog.progress(done / total * 0.95)
        meter.flush(force=True)
        payload["files"] = files
        payload["errors"] = errors
        if not files:
            store.update_queue(entry["id"], "failed", payload=payload,
                               message=tr("No download succeeded. ", "Kein Download erfolgreich. ")
                               + "; ".join(errors[:3]))
            continue
        for d in {os.path.dirname(f["path"]) for f in files}:
            if d not in scan_dirs:
                scan_dirs.append(d)
        store.update_queue(entry["id"], "downloaded", payload=payload,
                           message=tr("%d file(s), %d error(s)", "%d Datei(en), %d Fehler")
                           % (len(files), len(errors)))
        finished_ids.append(entry["id"])

    if not finished_ids:
        return {"processed": 0}
    job_id = stash.scan(scan_dirs)
    for entry_id in finished_ids:
        store.update_queue(entry_id, "downloaded", scan_job=job_id)
    plog.info("Started Stash scan (job %s) for %d folder(s)" % (job_id, len(scan_dirs)))
    stash.run_task(FINALIZE_TASK, {"mode": "finalize"})
    plog.progress(1.0)
    return {"processed": len(finished_ids), "scan_job": job_id}


# ================================================================ finalize
def _scan_ready(stash, job_id, timeout=4 * 3600):
    """True once the scan job is gone/finished.

    Stash runs jobs one after another. A scan that is still READY is queued
    *behind* this task - waiting for it would deadlock, so we return False and
    leave the entry to the finalize task that was queued right after that scan.
    Only a RUNNING scan (parallel job execution) is waited for.
    """
    if not job_id:
        return True
    started = time.time()
    while time.time() - started < timeout:
        job = stash.find_job(job_id)
        status = (job or {}).get("status")
        if status in (None, "FINISHED", "FAILED", "CANCELLED"):
            return True
        if status == "READY":
            return False
        time.sleep(3)
    return False


def _resolve(stash, kind, entry, extra=None):
    if not entry or entry.get("action") == "skip":
        return None
    if entry.get("action") == "use" and entry.get("id"):
        return entry["id"]
    found = getattr(stash, "find_" + kind)(entry.get("target") or entry["name"])
    if found:
        return found["id"]
    name = entry.get("target") or entry["name"]
    if kind == "performer":
        created = stash.create_performer(name, entry.get("aliases"), (extra or {}).get("urls"))
    elif kind == "studio":
        created = stash.create_studio(name, (extra or {}).get("url"))
    else:
        created = stash.create_tag(name)
    plog.info("Created %s '%s'" % (kind, created["name"]))
    return created["id"]


def _merge(existing, new):
    out = [str(x) for x in existing]
    for x in new:
        if x and str(x) not in out:
            out.append(str(x))
    return out


def _ids(objs):
    return [o["id"] for o in (objs or []) if o.get("id")]


def _paths(obj):
    out = []
    for f in (obj.get("visual_files") or obj.get("files") or []):
        if f and f.get("path"):
            out.append(os.path.normpath(f["path"]))
    return out


def finalize_entry(stash, store, config, entry):
    payload = entry["payload"]
    site = payload["site"]
    perf_extra = {"urls": [payload["source_url"]]} if site == "nudostar" else {}
    # (source name, stash id) pairs, so per-file exclusions can drop single entries
    performer_pairs = [(p["name"], i) for p, i in
                       ((p, _resolve(stash, "performer", p, perf_extra))
                        for p in payload["performers"]) if i]
    studio_extra = {"url": erome.user_url(payload["studio"]["name"])} \
        if site == "erome" and payload.get("studio") else {}
    studio_id = _resolve(stash, "studio", payload.get("studio"), studio_extra)
    tag_pairs = [(t["name"], i, bool(t.get("marker"))) for t, i in
                 ((t, _resolve(stash, "tag", t)) for t in payload["tags"]) if i]
    performer_ids = [i for _, i in performer_pairs]
    tag_ids = [i for _, i, _ in tag_pairs]
    exclude = payload.get("exclude") or {}

    def file_ids(key):
        """Performer/tag ids for one file: everything minus its exclusions.
        The marker tag is never excluded."""
        ex = exclude.get(key) or {}
        no_perf = set(ex.get("performers") or [])
        no_tag = set(ex.get("tags") or [])
        return ([i for n, i in performer_pairs if n not in no_perf],
                [i for n, i, marker in tag_pairs if marker or n not in no_tag])

    files = payload.get("files") or []
    image_files = {os.path.normpath(f["path"]): f for f in files if f["kind"] == "image"}
    video_files = {os.path.normpath(f["path"]): f for f in files if f["kind"] == "video"}

    images = []
    if image_files:
        folder = os.path.dirname(next(iter(image_files)))
        for img in stash.images_in_folder(folder):
            if any(p in image_files for p in _paths(img)):
                images.append(img)
    scenes = []
    if video_files:
        folder = os.path.dirname(next(iter(video_files)))
        for sc in stash.scenes_in_folder(folder):
            if any(p in video_files for p in _paths(sc)):
                scenes.append(sc)

    missing = (len(image_files) - len(images)) + (len(video_files) - len(scenes))

    # gallery for images
    gallery_id = None
    if images:
        gallery = stash.find_gallery_by_url(payload["source_url"])
        if not gallery:
            img_folder = os.path.dirname(next(iter(image_files)))
            for img in images:
                for g in img.get("galleries") or []:
                    if g.get("folder") and os.path.normpath(g["folder"]["path"]) == img_folder:
                        gallery = stash.find_gallery(g["id"])
                        break
                if gallery:
                    break
        base = {
            "title": payload["title"],
            "details": payload.get("details") or None,
            "date": payload.get("date") or None,
            "organized": True if payload.get("organized") else None,
        }
        if studio_id:
            base["studio_id"] = studio_id
        if gallery:
            gallery_id = gallery["id"]
            upd = dict(base, id=gallery_id,
                       urls=_merge(gallery.get("urls") or [], payload["urls"]),
                       performer_ids=_merge(_ids(gallery.get("performers")), performer_ids),
                       tag_ids=_merge(_ids(gallery.get("tags")), tag_ids),
                       scene_ids=_merge(_ids(gallery.get("scenes")), _ids(scenes)))
            stash.update_gallery({k: v for k, v in upd.items() if v is not None})
            if not gallery.get("folder"):
                stash.add_gallery_images(gallery_id, [i["id"] for i in images])
        else:
            new = dict(base, urls=payload["urls"], performer_ids=performer_ids,
                       tag_ids=tag_ids, scene_ids=_ids(scenes))
            gallery_id = stash.create_gallery({k: v for k, v in new.items() if v is not None})
            stash.add_gallery_images(gallery_id, [i["id"] for i in images])

    by_path = {}
    for f in files:
        by_path[os.path.normpath(f["path"])] = f
    def file_of(obj):
        return next((by_path[p] for p in _paths(obj) if p in by_path), {})

    for n, img in enumerate(images, 1):
        f = file_of(img)
        page_url = f.get("page_url")
        img_perf, img_tags = file_ids(f.get("key"))
        upd = {
            "id": img["id"],
            "urls": _merge(img.get("urls") or [], [page_url] if page_url else []),
            "performer_ids": _merge(_ids(img.get("performers")), img_perf),
            "tag_ids": _merge(_ids(img.get("tags")), img_tags),
        }
        if studio_id and not (img.get("studio") or {}).get("id"):
            upd["studio_id"] = studio_id
        if payload.get("organized"):
            upd["organized"] = True
        stash.update_image(upd)
        if n % 25 == 0:
            plog.debug("Updated %d/%d images" % (n, len(images)))

    multi = len(scenes) > 1
    for n, sc in enumerate(sorted(scenes, key=lambda s: _paths(s)[0] if _paths(s) else ""), 1):
        sc_perf, sc_tags = file_ids(file_of(sc).get("key"))
        upd = {
            "id": sc["id"],
            "title": payload["title"] + (" (%d)" % n if multi else ""),
            "urls": _merge(sc.get("urls") or [], payload["urls"]),
            "performer_ids": _merge(_ids(sc.get("performers")), sc_perf),
            "tag_ids": _merge(_ids(sc.get("tags")), sc_tags),
        }
        if payload.get("date"):
            upd["date"] = payload["date"]
        if payload.get("details"):
            upd["details"] = payload["details"]
        if studio_id:
            upd["studio_id"] = studio_id
        if gallery_id:
            upd["gallery_ids"] = _merge(_ids(sc.get("galleries")), [gallery_id])
        if payload.get("organized"):
            upd["organized"] = True
        stash.update_scene(upd)

    found_paths = set()
    for obj in images + scenes:
        found_paths.update(_paths(obj))
    store.add_history([{"key": f["key"], "site": site, "page_url": payload["source_url"],
                        "path": f["path"]} for f in files
                       if os.path.normpath(f["path"]) in found_paths])

    _refresh_list_counts(store, site, payload)

    watch = payload.get("watch")
    if watch:
        current = store.watch_get(watch["site"], watch["key"])
        if current:
            if "last_num" in watch:
                if int(watch["last_num"]) > int(current["last_num"] or 0):
                    store.watch_set(watch["site"], watch["key"], last_num=int(watch["last_num"]))
            if watch.get("seen_add"):
                store.watch_set(watch["site"], watch["key"],
                                seen=current["seen"] + list(watch["seen_add"]))

    summary = tr("%d image(s), %d video(s)", "%d Bild(er), %d Video(s)") % (len(images), len(scenes))
    if gallery_id:
        summary += tr(", gallery %s", ", Galerie %s") % gallery_id
    if missing:
        summary += tr(", %d file(s) not found in Stash after the scan",
                      ", %d Datei(en) nach dem Scan nicht in Stash gefunden") % missing
    if payload.get("errors"):
        summary += tr(", %d download error(s)", ", %d Download-Fehler") % len(payload["errors"])
    return {"gallery_id": gallery_id, "images": len(images), "scenes": len(scenes),
            "missing": missing, "summary": summary}


def _refresh_list_counts(store, site, payload):
    """Keep 'imported / new' of the matching list entry current after an import."""
    if site == "nudostar":
        slug = nudostar.parse_url(payload["source_url"])["slug"]
        w = store.watch_get("nudostar", slug)
        if w and w.get("total_count") is not None:
            imported = store.count_history("nudostar:%s:" % slug)
            store.watch_set("nudostar", slug, imported_count=imported,
                            new_count=max(0, int(w["total_count"]) - imported))
    else:
        album_id = erome.parse_url(payload["source_url"])["id"]
        if store.watch_get("erome-album", album_id):
            store.watch_set("erome-album", album_id, total_count=1, imported_count=1,
                            new_count=0)


def finalize(stash, store, config):
    entries = store.queue_entries(["downloaded"], limit=10000)
    entries.reverse()
    if not entries:
        plog.info("Nothing to finalize.")
        return {"finalized": 0}
    ready = {}
    for job in {e.get("scan_job") for e in entries}:
        ready[job] = _scan_ready(stash, job)
    later = [e for e in entries if not ready[e.get("scan_job")]]
    entries = [e for e in entries if ready[e.get("scan_job")]]
    if later:
        plog.info("%d import(s) wait for a later scan and are finalized afterwards." % len(later))
    if not entries:
        return {"finalized": 0, "deferred": len(later)}
    results = []
    for n, entry in enumerate(entries, 1):
        try:
            result = finalize_entry(stash, store, config, entry)
            status = "done" if (result["images"] or result["scenes"]) else "failed"
            message = result["summary"]
            if status == "failed":
                message += tr(". Is the download folder inside a Stash library?",
                              ". Liegt der Download-Ordner in einer Stash-Bibliothek?")
            store.update_queue(entry["id"], status, message=message)
            results.append({"id": entry["id"], "status": status, **result})
            plog.info("%s: %s" % (entry["title"], message))
        except Exception as exc:  # keep going with the other entries
            store.update_queue(entry["id"], "failed", message=tr("Metadata: %s", "Metadaten: %s") % exc)
            plog.error("%s: %s" % (entry["title"], exc))
            results.append({"id": entry["id"], "status": "failed", "error": str(exc)})
        plog.progress(n / len(entries))
    return {"finalized": len(results), "results": results}
