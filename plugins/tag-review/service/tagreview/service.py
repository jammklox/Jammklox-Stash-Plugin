"""Ties it together: sync with Stash, decisions and undo, learning in the background, scan results."""

import asyncio
import datetime
import json
import logging
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import describe, recipes
from .atlas import Atlas
from .brain import FULL, NUDE, Brain, Tag
from .check import Check
from .colors import Colors
from .feats import SIG, Feats
from .filters import Filters
from .funscript import Funscripts
from .galleries import Galleries
from .inbox import Inbox
from .made import Maker
from .markers import Markers
from .near import Near
from .people import People, gender
from .persons import Persons
from .scan import Scan, Viewer
from .stash import PART, Stash, StashError
from .stats import Stats
from .store import Store
from .swipe import Swipe

log = logging.getLogger("tag-review")
SETTINGS = {"leave_out": [], "faces": True, "idle_minutes": 5, "details": False, "rush": True, "inbox_from": 0, "no_markers": [],
            "allowed": [],                                             # ids of tags that recipes.why_never() blocks and the user has allowed
            "words_off": [], "words_own": [],                          # recipes.WORDS that do not block any more | words the user has added
            "mute": [], "hide": []}                                    # genders (people.GENDERS): never asked about | their pictures are not shown
PLACE = {"tag_ids": ("item_tags", "tag"), "performer_ids": ("item_perfs", "perf")}         # Stash's name of a field -> our table and column


def when(text):
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return 0.0


def _before(text):
    """Two seconds earlier: Stash's times have no fractions, so something may have changed in the same second."""
    return (datetime.datetime.fromisoformat(text.replace("Z", "+00:00")) - datetime.timedelta(seconds=2)).isoformat()


def enough(t):
    """Worth learning again? In single mode every picture answers dozens of tags, but one answer in a hundred changes little."""
    return t.new >= max(3, t.model["n"] // 20)


class Service:
    def __init__(self, cfg):
        self.cfg, self.store = cfg, Store(cfg.db_path)
        last = self.store.one("SELECT MAX(f) FROM frames")[0]
        self.feats = Feats(cfg.feat_path, 0 if last is None else last + 1)
        self.brain = Brain(self.store, self.feats, cfg.model_dir)
        self.people = People(self.store, self.brain, os.path.join(cfg.data_dir, "people.npz"))
        self.stash, self.viewer, self.scan = Stash(cfg), Viewer(), Scan(self)
        self.filters, self.stats = Filters(self.stash, self.brain), Stats(self)
        self.settings = dict(SETTINGS, **(self.store.get("settings") or {}))
        self.viewer.minutes = self.settings["idle_minutes"]
        self.brain.allowed = set(self.settings["allowed"])
        self.brain.rules = recipes.Rules(self.settings["words_off"], self.settings["words_own"])
        self.people.mute, self._shown = set(self.settings["mute"]), None
        self.quick, self.heavy, self.saver = ThreadPoolExecutor(2), ThreadPoolExecutor(1), ThreadPoolExecutor(1)    # pages | learning, scan results | decisions
        self.save_lock, self.sync_lock = asyncio.Lock(), asyncio.Lock()
        self.buf, self.buf_at, self.touched, self.fresh, self.tidied = [], time.time(), set(), [], time.time()
        self.sync_state, self.compared = {"state": "never", "at": self.store.get("synced")}, [None, None]
        self.last_save, self.busy, self.tasks = 0.0, "", []
        self.wrote = {}                                                # (kind or "perf", id) -> when we changed it in Stash, since the last sync began
        self.job, self.job_task = None, None                           # a long save in the background
        self.slow_by, self.pace = [], 0.0                              # plugins that make saving slow; seconds per changed item
        self.maker, self.persons, self.check = Maker(self), Persons(self), Check(self)
        self.inbox, self.markers = Inbox(self), Markers(self)
        self.near, self.galleries, self.atlas, self.swipe = Near(self), Galleries(self), Atlas(self), Swipe(self)
        self.colors = self.filters.colors = Colors(self)
        self.funscript = Funscripts(self)
        self.calc = ThreadPoolExecutor(1)                              # the map and the sets: minutes, one after the other
        self.filters.local.update({"=inbox": self.inbox.ids, "=faceless": self.persons.waiting, "=map": self.atlas.ids})
        self.done = {k: {r for (r,) in self.store.q("SELECT row FROM done WHERE what=?", (k,))} for k in ("inbox", "markers", "sets")}      # dealt with there

    async def fast(self, fn, *a, **k):
        return await asyncio.get_running_loop().run_in_executor(self.quick, lambda: fn(*a, **k))

    async def slow(self, fn, *a, **k):
        return await asyncio.get_running_loop().run_in_executor(self.heavy, lambda: fn(*a, **k))

    async def write(self, fn, *a, **k):
        """For decisions: they never wait until the AI has finished learning."""
        return await asyncio.get_running_loop().run_in_executor(self.saver, lambda: fn(*a, **k))

    async def long(self, fn, *a, **k):
        return await asyncio.get_running_loop().run_in_executor(self.calc, lambda: fn(*a, **k))

    # ------------------------------------------------------------------ life
    async def start(self):
        await self.stash.open()
        self.describer = describe.Describer(self.cfg, self.stash.http)
        self.tasks = [asyncio.create_task(t) for t in (self._boot(), self._learn_loop(), self.colors.run(), self.funscript.run())]

    async def stop(self):
        self.galleries.work.ended = self.atlas.work.ended = True
        try:
            await asyncio.wait_for(self.end_job(), 45)              # the part it is working on is finished, never half of it
        except Exception as exc:  # noqa: BLE001
            log.warning("a long save did not end in time: %r", exc)
        await self.funscript.close()
        for t in self.tasks:
            t.cancel()
        self.colors.close()
        if self.scan.engine:
            await self.scan.engine.stop()
        await self.describer.stop()
        for t in (self.scan.task, self.scan.errand):
            if t:
                t.cancel()
        try:
            await asyncio.wait_for(self.slow(self.people.save), 20)
        except Exception as exc:  # noqa: BLE001  - only costs time at the next start
            log.info("could not keep the face comparison: %r", exc)
        await self.stash.close()

    async def _boot(self):
        try:
            t = time.time()
            self.busy = "loading"
            self.inbox.start()
            await self.slow(self.brain.load)
            await self.slow(self.people.load)
            await self.slow(self.people.save)
            self.busy = ""
            log.info("loaded %d items, %d fingerprints, %d faces in %.1f s", self.brain.n, self.feats.n, self.people.F, time.time() - t)
        except Exception:
            log.exception("loading failed")
            self.busy = "loading failed, see the log"
            raise
        first = True
        while True:
            try:
                await self.sync()
                if first:
                    await self.scan.resume()
                    first = False
                self.inbox.hurry()
            except StashError as exc:
                self.sync_state.update(state="error", error=str(exc))
            except Exception as exc:  # noqa: BLE001
                log.exception("sync failed")
                self.sync_state.update(state="error", error=str(exc)[:200])
            for _ in range(60 if self.viewer.active() else 600):
                await asyncio.sleep(1)
                if self.viewer.active() and time.time() - (self.sync_state["at"] or 0) > 120:
                    break

    async def _learn_loop(self):
        while True:
            await asyncio.sleep(1)
            if self.describer.idle():
                await self.describer.stop()
            if not self.brain.ready:
                continue
            wait = time.time() - self.last_save
            quiet = wait > 6
            due = [t for t in self.brain.on_tags() if t.new >= 40 or quiet and enough(t) or t.new and wait > 60]
            if due:
                try:
                    await self.slow(self.brain.train, due)
                except Exception:
                    log.exception("learning failed")
                    for t in due:
                        t.new = 0
            try:
                if self.people.dirty and quiet and not self.busy and not self.sync_lock.locked():
                    await self.slow(self.people.rebuild)
                    await self.slow(self.people.group_unknown)
                if self.touched and time.time() - self.tidied > 600:      # a long scan: do not wait for its end
                    await self.tidy()
            except Exception:
                log.exception("sorting faces failed")
                self.people.dirty = False

    # ------------------------------------------------------------------ sync
    async def sync(self, full=False):
        """Bring the copy of Stash's library up to date. The first time takes a few minutes."""
        async with self.sync_lock:
            self.wrote.clear()                                         # nothing older is on its way to us
            st = self.sync_state
            st.update(state="running", error="", done=0, total=0)
            async with self.save_lock:
                await self._half()
            try:
                self.slow_by = await self.stash.slow_plugins()
            except StashError as exc:
                log.info("no list of plugins: %s", exc)
            await self.slow(self._save_tags, await self.stash.tags())
            asked = time.time()
            await self.slow(self._save_perfs, await self.stash.performers(), asked)
            names = {n.lower() for n in self.settings["leave_out"]}
            out = [t.id for t in self.brain.tags.values() if t.name.lower() in names]
            skip = [await self.stash.with_tags(k, out) if out else set() for k in (0, 1)]
            new = 0
            for kind in (0, 1):
                since = None if full else self.store.get("since%d" % kind)
                last, asked = since, time.time()
                async for total, items in self.stash.pages(kind, since and _before(since)):
                    if items:
                        new += len(items)
                        last = items[-1]["updated"]
                        await self.slow(self._save_items, items, skip[kind], asked)
                    st.update(done=st["done"] + len(items), total=max(st["total"], st["done"] + total))
                    asked = time.time()
                if last != since:
                    self.store.put("since%d" % kind, last)
            day = time.time() - (self.store.get("ids_checked") or 0) > 86400
            for kind in (0, 1):                               # deleted in Stash, or changed while the pages were read
                count = await self.stash.count(kind)
                if full or day or count != self.brain.count(kind) and self.compared[kind] != (count, self.brain.count(kind)):
                    lost = sorted(await self.slow(self._compare, kind, await self.stash.ids(kind)))
                    for i in range(0, len(lost), 500):
                        asked = time.time()
                        await self.slow(self._save_items, await self.stash.by_ids(kind, lost[i:i + 500]), skip[kind], asked)
                    self.compared[kind] = (count, self.brain.count(kind))
            if full or day:
                self.store.put("ids_checked", time.time())
            await self.slow(self._apply_skip, skip)
            await self.slow(self._nudenet)
            st.update(state="ok", at=time.time(), changed=new)
            self.colors.news += new
            self.store.put("synced", st["at"])

    def _save_tags(self, tags):
        b = self.brain
        with self.store:
            self.store.x("UPDATE tags SET gone=1")
            for i, name, al, used in tags:
                self.store.x("INSERT INTO tags (id, name, aliases, used) VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                             "name=excluded.name, aliases=excluded.aliases, used=excluded.used, gone=0", (i, name, "\n".join(al), used))
        with self.store, b.lock:
            seen = set()
            for i, name, al, used in tags:
                seen.add(i)
                t = b.tags.get(i)
                if t is None:
                    r = self.store.one("SELECT on_, recipe, own FROM tags WHERE id=?", (i,))
                    b.tags[i] = Tag(i, name, al, used, False, json.loads(r[1]) if r[1] else None, bool(r[2]))
                else:
                    t.name, t.aliases, t.used = name, al, used
                b.judge(b.tags[i])
            for i in [i for i in b.tags if i not in seen]:
                del b.tags[i]
            renamed = [t.id for t in b.tags.values() if t.on and t.never]
        if renamed:                                                    # the new name is one of those that are not suggested
            b.set_tags(renamed, False)

    def _save_perfs(self, perfs, asked):
        """asked: when Stash was asked. Who was created, deleted or got a picture by us since then stays as we know it."""
        with self.store:
            ours = {i for (k, i), t in self.wrote.items() if k == "perf" and t >= asked}
            self.store.x("UPDATE perfs SET gone=1" + (" WHERE id NOT IN (%s)" % ",".join(map(str, ours)) if ours else ""))
            for i, name, al, gender, img, used in perfs:
                if i not in ours:
                    self.store.x("INSERT INTO perfs (id, name, aliases, gender, img, used) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                                 "name=excluded.name, aliases=excluded.aliases, gender=excluded.gender, img=excluded.img, used=excluded.used, gone=0",
                                 (i, name, "\n".join(al), gender, img, used))
        self.people.load_names()

    def _save_items(self, items, skip, asked):
        """asked: when Stash was asked for them. What we have changed since then is newer than this; the next sync brings it once more."""
        with self.store:
            items = [x for x in items if self.wrote.get((x["kind"], x["id"]), 0) < asked]
            for x in items:                      # skip counts for new items here; changes are handled by _apply_skip
                x["skip"], x["created"] = x["id"] in skip, when(x["created"])
            rows = self.brain.upsert(items)
            for r, x in zip(rows, items):
                self.store.x("INSERT INTO items (row, kind, id, path, folder, w, h, dur, created, updated, views, skip) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                             "ON CONFLICT (row) DO UPDATE SET path=excluded.path, folder=excluded.folder, w=excluded.w, h=excluded.h, dur=excluded.dur, "
                             "created=excluded.created, updated=excluded.updated, views=excluded.views, gone=0",
                             (r, x["kind"], x["id"], x["path"], x["folder"], x["w"], x["h"], x["dur"], x["created"], x["updated"], x["views"], int(x["skip"])))
                self.store.x("DELETE FROM item_tags WHERE row=?", (r,))
                self.store.x("DELETE FROM item_perfs WHERE row=?", (r,))
                self.store.db.executemany("INSERT OR IGNORE INTO item_tags VALUES (?, ?)", [(r, t) for t in x["tags"]])
                self.store.db.executemany("INSERT OR IGNORE INTO item_perfs VALUES (?, ?)", [(r, p) for p in x["perfs"]])
            with self.people.lock:
                for r, x in zip(rows, items):
                    new = set(x["perfs"])
                    if new != self.people.has.get(r, set()):      # a name given in Stash itself helps to recognise the person
                        self.people.has[r] = new
                        self.people.dirty = True

    def _compare(self, kind, have):
        """Which items does Stash still have? Marks the deleted ones, returns those we have never seen."""
        b = self.brain
        with b.lock:
            known = {i: r for (k, i), r in b.rowof.items() if k == kind and not b.gone[r]}
            gone = [r for i, r in known.items() if i not in have]
            b.gone[gone] = True
            b.version += 1
        self.store.many("UPDATE items SET gone=1 WHERE row=?", [(r,) for r in gone])
        return have - known.keys()

    def _apply_skip(self, skip):
        """Left-out items: no fingerprint is used, no faces, no description; their performers are never suggested."""
        b = self.brain
        with b.lock:
            want = np.zeros(b.n, bool)
            want[[r for (k, i), r in b.rowof.items() if i in skip[k]]] = True
            on, off = np.flatnonzero(want & ~b.skip[:b.n]), np.flatnonzero(~want & b.skip[:b.n])
            b.skip[:b.n] = want
            if len(off):
                b.state[off] = 0
        with self.store:
            self.store.db.executemany("UPDATE items SET skip=1 WHERE row=?", [(int(r),) for r in np.flatnonzero(want)])
            self.store.db.executemany("UPDATE items SET skip=0, state=0 WHERE row=?", [(int(r),) for r in off])
            self.store.x("DELETE FROM faces WHERE row IN (SELECT row FROM items WHERE skip=1)")
            self.store.x("DELETE FROM descs_fts WHERE rowid IN (SELECT row FROM items WHERE skip=1)")
            self.store.x("DELETE FROM descs WHERE row IN (SELECT row FROM items WHERE skip=1)")
            self.store.x("UPDATE perfs SET private = id IN (SELECT DISTINCT p.perf FROM item_perfs p JOIN items i ON i.row=p.row WHERE i.skip=1)")
            self.store.x("UPDATE perfs SET ref=NULL, ref_img=NULL, ref_box=NULL WHERE private=1")
        self.people.load_names()
        self.people.drop(on.tolist())

    def _nudenet(self):
        """Results of Beta Safe, if it is installed on this machine."""
        path, b = self.cfg.nudenet_db, self.brain
        if not os.access(path, os.R_OK):
            return
        since = getattr(self, "_nude_at", 0)
        try:
            db = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=20)
            rows = db.execute("SELECT id, dets, detected_at FROM media WHERE kind='image' AND status='done' AND detected_at > ?", (since,)).fetchall()
            db.close()
        except sqlite3.Error as exc:
            log.info("no NudeNet results: %s", exc)
            return
        at = {c: i for i, c in enumerate(NUDE)}
        with b.lock:
            for i, dets, ts in rows:
                r = b.rowof.get((0, i))
                since = max(since, ts or 0)
                if r is None:
                    continue
                v = np.zeros(len(NUDE), np.uint8)
                for d in json.loads(dets or "[]"):
                    if d[0] in at:
                        v[at[d[0]]] = max(v[at[d[0]]], min(100, int(100 * d[1])))
                b.nude[r] = v
        first, self._nude_at = not hasattr(self, "_nude_at"), since
        if first and rows:
            b.rescore([t for t in b.on_tags() if t.recipe["nude"]])

    # ------------------------------------------------- who is not shown or asked about
    def shown(self):
        """Which items may be shown: those without a performer of a hidden gender, in Stash or recognized. None: all. Kept for 20 seconds."""
        want, b, p = set(self.settings["hide"]), self.brain, self.people
        if not want:
            return None
        kept = self._shown
        if kept and kept[0] == (want, b.n) and time.time() - kept[1] < 20:
            return kept[2]
        n = b.n
        m = np.ones(n, bool)
        row, perf, _, _, known = p.guesses(.5)
        with p.lock:
            who = {i for i, v in p.info.items() if gender(v["gender"]) in want}
            m[[r for r, ps in p.has.items() if r < n and not who.isdisjoint(ps)]] = False
        r = row[np.isin(perf, list(who)) & (known != 1)]
        m[r[r < n]] = False
        self._shown = ((want, n), time.time(), m)
        return m

    def genders(self, mute, hide):
        """New choice. Everything that was prepared with the old one is dropped."""
        s = self.settings
        s["mute"], s["hide"] = sorted(mute), sorted(hide)
        self.people.mute, self._shown = set(mute), None
        self.people.load_names()
        self.people._open, self.inbox.kept = (0.0, {}), (0, None, None)
        for m in self.atlas.maps.values():
            m.pop("named", None)
        with self.brain.lock:
            self.brain.version += 1

    # ----------------------------------------------------------- scan results
    def missing_references(self, boxes=False):
        """Profile pictures that are new or changed. boxes: also those where only the place of the face is not known yet."""
        return self.store.q("SELECT id, img FROM perfs WHERE gone=0 AND private=0 AND img != '' AND (ref_img IS NULL OR ref_img != img%s)" % (" OR ref_box IS NULL" if boxes else ""))

    async def got_reference(self, pid, emb, box, err):
        if not err or not ("HTTP" in err or "URL" in err or "timed out" in err):      # those are tried again next time
            await self.slow(self.store.x, "UPDATE perfs SET ref=?, ref_box=?, ref_img=img WHERE id=? AND private=0",
                            (None if emb is None else emb.astype("<f2").tobytes(), json.dumps(box or []), pid))

    async def failed(self, row, err):
        with self.brain.lock:
            self.brain.state[row] = 2
        await self.slow(self.store.x, "UPDATE items SET state=2, err=?, scanned=? WHERE row=?", (err, time.time(), row))

    async def closeup(self, row, res, err):
        await self.markers.closed(row, res, err)

    async def looked(self, row, res):
        self.buf.append((row, res))
        if len(self.buf) >= 32 or time.time() - self.buf_at > 3:
            await self._flush()

    async def _flush(self):
        buf, self.buf, self.buf_at = self.buf, [], time.time()
        if buf:
            await self.slow(self._store_looks, buf)

    def _store_looks(self, buf):
        out = []
        with self.store:
            for row, (head, X, E) in buf:
                a = self.feats.append(X)
                self.store.x("DELETE FROM frames WHERE row=?", (row,))
                self.store.db.executemany("INSERT INTO frames VALUES (?, ?, ?)", [(a + i, row, t) for i, t in enumerate(head["t"])])
                if head.get("at"):
                    self.store.x("INSERT OR REPLACE INTO samples (row, at) VALUES (?, ?)", (row, json.dumps(head["at"])))
                self.store.x("UPDATE items SET state=1, err=NULL, scanned=? WHERE row=?", (time.time(), row))
                out.append((row, a, len(X)))
                self.fresh.append(row)
                if head["faces"] and not self.brain.skip[row]:
                    self.people.add(row, [(head["t"][f["f"]], f["box"], f["px"], 1, e) for f, e in zip(head["faces"], E)])
                self.touched.add(int(self.brain.folder[row]))
        self.brain.scanned(out)

    async def scan_flush(self, phase):
        if phase != "look":
            return self.details_now()
        await self._flush()
        await self.slow(self.brain.few)
        if self.touched:
            await self.tidy()

    async def tidy(self):
        """After new scan results: find near-identical pictures, compare faces, count unknown people."""
        folders, rows, self.touched, self.fresh, self.tidied = self.touched, self.fresh, set(), [], time.time()
        await self.slow(self.brain.restack, folders, rows)
        for fn in (self.people.rebuild, self.people.group_unknown, self.people.save):
            await self.slow(fn)

    # ----------------------------------------------------------- descriptions
    def _facts(self, row, yes=(), no=()):
        """JoyTag's labels for all frames, and the moment with the most sure labels. yes, no: tags the user has ticked or not."""
        b = self.brain
        sure = [b.tags[t].name for t in yes if t in b.tags and not b.tags[t].never]
        drop = {x for t in no if t in b.tags and b.tags[t].recipe for x in b.tags[t].recipe["labels"]}
        X = self.feats.block(int(b.fs[row]), int(b.fs[row]) + int(b.fc[row]))[:, SIG:]
        P = 1 / (1 + np.exp(-(X @ b.HW.T + b.hb)))
        k = int((P >= describe.SURE).sum(1).argmax())
        return describe.notes(b.names, np.sort(P, axis=0)[-min(2, len(P)):].mean(0), sure=sure, drop=drop), k

    async def describe_row(self, row, yes=(), no=(), **how):
        b = self.brain
        facts, k = await self.fast(self._facts, row, yes, no)
        if b.kind[row] == 0:
            url, h = "%s/image/%d/thumbnail" % (self.cfg.stash_url, int(b.id[row])), {"ApiKey": self.cfg.api_key} if self.cfg.api_key else {}
            async with self.stash.http.get(url, headers=h, allow_redirects=False) as r:
                if r.status != 200:
                    raise RuntimeError("HTTP %d for the picture" % r.status)
                jpeg = await r.read()
            if not jpeg:                             # empty thumbnail in Stash: the original
                path = self.store.one("SELECT path FROM items WHERE row=?", (row,))[0]
                jpeg = await asyncio.to_thread(lambda: open(path, "rb").read())
        else:
            t = self.store.q("SELECT t FROM frames WHERE row=? ORDER BY f", (row,))[k][0]
            jpeg = await asyncio.to_thread(self.frame, row, t)
        return await self.describer.ask(jpeg, facts, bool(b.kind[row]), **how)

    async def describe_now(self, row, yes=(), no=(), size="normal", again=False):
        """A text for the picture that is open in single mode. It is kept if there was none; otherwise the page decides."""
        b, d = self.brain, self.describer
        if not d.available():
            raise ValueError("the describing model is not installed")
        if b.skip[row] or b.gone[row] or b.fc[row] < 1 or size not in describe.SIZES:
            raise ValueError("no description for this one")
        if not await self.scan.lend():
            raise ValueError("busy: the scan is using the graphics card")
        d.until = time.time() + describe.KEEP
        await self.funscript.room("text")
        try:
            await d.start(self.store.get("device") != "cpu")
        finally:
            self.funscript.guests.discard("text")                      # from here on the describer itself says that it is running
        d.asked += 1
        try:
            text = await self.describe_row(row, yes, no, size=size, again=again)
        finally:
            d.asked -= 1
        d.until = time.time() + describe.KEEP
        if not text:
            raise ValueError("the describing model gave no answer")
        if not self.store.one("SELECT 1 FROM descs WHERE row=?", (row,)):
            await self.described(row, text)
        return {"text": text}

    async def described(self, row, text):
        await self.slow(self._put_text, row, text, "vlm", 0)

    def _put_text(self, row, text, by, written):
        """Our description of an item, also for the search. written: see the table in store.py."""
        with self.store:
            self.store.x("INSERT OR REPLACE INTO descs (row, text, model, ts, written) VALUES (?, ?, ?, ?, ?)", (row, text, by, time.time(), written))
            self.store.x("INSERT OR REPLACE INTO descs_fts (rowid, text) VALUES (?, ?)", (row, text))

    def frame(self, row, t, width=640):
        """One frame of a scene as JPEG."""
        import io
        o = io.BytesIO()
        self.still(row, t, width).save(o, "JPEG", quality=84)
        return o.getvalue()

    def still(self, row, t, width):
        """One frame of a scene, not larger than width."""
        import av
        path = self.store.one("SELECT path FROM items WHERE row=?", (row,))[0]
        with av.open(path) as c:
            s = c.streams.video[0]
            start = float((s.start_time or 0) * s.time_base)
            c.seek(int((max(0, t) + start) / s.time_base), stream=s)
            im = None
            for k, f in enumerate(c.decode(s)):
                im = f
                if f.pts is None or float(f.pts * s.time_base) - start >= t - 0.05 or k > 240:
                    break
            if im is None:
                raise ValueError("no frame")
            f = min(1.0, width / max(im.width, im.height))
            p = im.to_image(width=max(2, int(im.width * f) // 2 * 2), height=max(2, int(im.height * f) // 2 * 2))
            rot = getattr(im, "rotation", 0) or 0
            p = p.rotate(rot, expand=True) if rot else p
        return p.convert("RGB")

    # -------------------------------------------------------------- decisions
    async def _half(self):
        """A save broke off in the middle (Stash gone, power cut): take back the part that had arrived."""
        h = self.store.get("half")
        if h:
            log.warning("taking back a save that broke off")
            await self._revert(h)
            self.store.x("DELETE FROM meta WHERE key='half'")

    async def decide(self, src, votes=(), not_all=(), label="", drop=(), seen=(), act=None, texts=None, make=(), done=None):
        """Save decisions. Writes to Stash first; if that fails, nothing is remembered. act: add to this earlier step.

        votes    [{"rows": [first, near copies...], "tag" or "perf": id, "yes": bool, "face": id or None}]; perf "new": the performer in make
        not_all  [{"rows": [...], "keys": ["t5", "p7"]}]
        drop     [{"rows": [...], "tag" or "perf": id}]   remove something wrong that Stash already has
        seen     rows that are done in single mode
        texts    {row: {"text": ours, "new": the whole details field, "was": what the page saw there, "mine": bool}}
                 or {row: None} = no description wanted. If Stash holds another text by now, it stays.
        make     what to create in Stash (made.py)
        done     {"inbox", "markers" or "sets": rows} that are dealt with there
        """
        async with self.save_lock:
            await self._half()
            ch = {"add": [], "del": [], "text": [], "made": []}

            async def create(x):
                async for note in self.maker.make(x):
                    ch["made"].append(note)
                    await self.write(self.store.put, "half", ch)
            try:
                for x in make:
                    if x["type"] == "performer":                      # first: the votes need the number
                        await create(x)
                        for v in votes:
                            if v.get("perf") == "new":
                                v["perf"] = ch["made"][-1]["id"]
                texts = await self._changes(ch, votes, drop, texts or {})
                add, rem, txt = ch["add"], ch["del"], ch["text"]
                if add or rem or txt:
                    await self.write(self.store.put, "half", ch)
                    t0 = time.time()
                    await self.stash.change(add, "ADD", texts={(x["kind"], x["id"]): x["new"] for x in txt})
                    await self.stash.change(rem, "REMOVE")
                    took = (time.time() - t0) / len({(a["kind"], i) for a in add + rem for i in a["ids"]} | {(x["kind"], x["id"]) for x in txt})
                    self.pace = 0.7 * self.pace + 0.3 * took if self.pace else took
                for x in make:
                    if x["type"] != "performer":
                        await create(x)
            except Exception:
                await self._half()                                    # half done is worse than not done
                raise
            return await self.write(self._remember, src, label, votes, not_all, ch, seen, act, texts, done or {})

    async def _changes(self, ch, votes, drop, texts):
        """Compare with what Stash has right now: ch gets only what is really missing or too much. Returns the texts that may be written."""
        b = self.brain
        want, away = defaultdict(set), defaultdict(set)               # (kind, field, value) -> rows
        for lst, dst in (([v for v in votes if v["yes"]], want), (drop, away)):
            for v in lst:
                f = ("tag_ids", v["tag"]) if "tag" in v else ("performer_ids", v["perf"])
                for r in v["rows"]:
                    dst[(int(b.kind[r]), *f)].add(r)
        now = {}
        for kind in (0, 1):
            rows = sorted({r for (k, _, _), s in [*want.items(), *away.items()] if k == kind for r in s} | {r for r, x in texts.items() if x and b.kind[r] == kind})
            cur = await self.stash.current(kind, [int(b.id[r]) for r in rows]) if rows else {}
            lost = [r for r in rows if int(b.id[r]) not in cur]
            if lost:
                with b.lock:
                    b.gone[lost] = True
            now.update({r: cur[int(b.id[r])] for r in rows if int(b.id[r]) in cur})
        for key, src in (("add", want), ("del", away)):
            for (kind, field, val), rows in src.items():
                i = 0 if field == "tag_ids" else 1
                ids = [int(b.id[r]) for r in sorted(rows) if r in now and (val in now[r][i]) == (key == "del")]
                if ids:
                    ch[key].append({"kind": kind, "field": field, "value": val, "ids": ids})
        texts = {r: x for r, x in texts.items() if x is None or r in now and now[r][2].strip() in (x["was"].strip(), x["new"].strip())}
        ch["text"] = [{"kind": int(b.kind[r]), "id": int(b.id[r]), "old": now[r][2], "new": x["new"]} for r, x in texts.items() if x and now[r][2].strip() != x["new"].strip()]
        return texts

    def _remember(self, src, label, votes, not_all, ch, seen, act, texts, done):
        b, p, ts, add, rem = self.brain, self.people, time.time(), ch["add"], ch["del"]
        by = defaultdict(list)
        with self.store:
            act = self.store.action(src, label, ch, act)
            self.store.x("DELETE FROM meta WHERE key='half'")
            self.store.db.executemany("INSERT OR REPLACE INTO seen (row, act) VALUES (?, ?)", [(r, act) for r in seen])
            for what, rows in done.items():
                self.store.db.executemany("INSERT OR REPLACE INTO done (what, row, act) VALUES (?, ?, ?)", [(what, int(r), act) for r in rows])
            for x in ch["made"]:
                if x["type"] in ("performer", "picture"):
                    self.wrote["perf", x["id" if x["type"] == "performer" else "perf"]] = time.time()
                if x["type"] == "performer":
                    self.store.x("INSERT OR REPLACE INTO perfs (id, name, aliases, gender, img, used) VALUES (?, ?, '', '', ?, 0)", (x["id"], x["name"], x["img"]))
                elif x["type"] == "picture":
                    self.store.x("UPDATE perfs SET img=? WHERE id=?", (x["img"], x["perf"]))
            for v in votes:
                rows = [r for r in v["rows"] if not b.gone[r]]
                if "tag" in v:
                    P = b.tags[v["tag"]].P
                    self.store.db.executemany(
                        "INSERT INTO answers (act, ts, row, tag, yes, p, src, rep) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(act, ts, r, v["tag"], int(v["yes"]), None if P is None else P[r] / FULL, src, int(i == 0 and src != "rest")) for i, r in enumerate(rows)])
                    by[(v["tag"], v["yes"])] += rows
                else:
                    for r in rows:
                        sim, face = p.answer(r, v["perf"], v["yes"], v.get("face") if r == rows[0] else None)
                        self.store.x("INSERT INTO person_answers (act, ts, row, face, perf, yes, sim, src) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                     (act, ts, r, face, v["perf"], int(v["yes"]), sim, src))
            for x in not_all:
                for r in x["rows"]:
                    self.store.x("INSERT INTO not_all (act, row, keys) VALUES (?, ?, ?)", (act, r, " ".join(sorted(x["keys"]))))
                    with b.lock:
                        b.not_all[frozenset(x["keys"])].add(r)
            self._put(add, True)
            self._put(rem, False)
            for a in rem:
                for r in (b.rowof[(a["kind"], i)] for i in a["ids"]):
                    if a["field"] == "performer_ids":
                        p.has[r].discard(a["value"])
                    elif b.tags.get(a["value"]) is not None and b.tags[a["value"]].has is not None:
                        b.tags[a["value"]].has[r] = False
            for r, x in texts.items():
                if x is None:                                  # the user does not want this one: never written on its own
                    self.store.x("UPDATE descs SET written=3 WHERE row=? AND written=0", (r,))
                else:
                    self._put_text(r, x["text"], "you" if x["mine"] else "vlm", 1 if x["text"].strip() == x["new"].strip() else 2)
        for (tid, yes), rows in by.items():
            b.answered(tid, rows, yes, learn=src != "rest")
        for what, rows in done.items():
            self.done[what].update(int(r) for r in rows)
        with b.lock:
            b.solo[list(seen)] = True
            b.version += 1
        if ch["made"]:
            p.load_names()
        self.last_save = time.time()
        return {"action": act, "changed": sum(len(a["ids"]) for a in add), "removed": sum(len(a["ids"]) for a in rem), "texts": [r for r, x in texts.items() if x], "made": ch["made"]}

    async def delete(self, row):
        """Delete one picture or scene in Stash, with its file. This cannot be undone. Near copies stay."""
        b = self.brain
        if not 0 <= row < b.n or b.skip[row]:
            raise ValueError("no such picture")
        kind, i = int(b.kind[row]), int(b.id[row])
        async with self.save_lock:
            if i in await self.stash.current(kind, [i]):               # otherwise somebody was faster
                await self.stash.destroy(kind, i)
            await self.write(self._deleted, row, (kind, i))
        return {"deleted": row}

    def _deleted(self, row, key):
        b = self.brain
        self.wrote[key] = time.time()                                  # a sync that has read it just before must not bring it back
        with self.store:
            self.store.x("UPDATE items SET gone=1 WHERE row=?", (row,))
        with b.lock:
            b.gone[row] = True
            b.version += 1
        self.last_save = time.time()

    def _put(self, changes, there):
        """Our copy of who has which tag and performer."""
        for a in changes:
            self.wrote.update(((a["kind"], i), time.time()) for i in a["ids"])
            t, col = PLACE[a["field"]]
            sql = "INSERT OR IGNORE INTO %s (row, %s) VALUES (?, ?)" if there else "DELETE FROM %s WHERE row=? AND %s=?"
            self.store.db.executemany(sql % (t, col), [(self.brain.rowof[(a["kind"], i)], a["value"]) for i in a["ids"]])

    async def _revert(self, ch, tell=None):
        """Take changes back. What was deleted meanwhile stays gone, and what the user has changed since then stays: descriptions, markers,
        galleries. Returns the notes of the created things that are gone now."""
        add, rem, text, need = ch["add"], ch["del"], ch.get("text", ()), defaultdict(set)
        for a in [*add, *rem]:
            need[a["kind"]].update(a["ids"])
        for x in text:
            need[x["kind"]].add(x["id"])
        now = {k: await self.stash.current(k, sorted(ids)) for k, ids in need.items()}
        back = {(x["kind"], x["id"]): x["old"] for x in text if x["id"] in now[x["kind"]] and now[x["kind"]][x["id"]][2].strip() == x["new"].strip()}
        for lst, mode, texts in ((add, "REMOVE", back), (rem, "ADD", None)):
            await self.stash.change([dict(a, ids=[i for i in a["ids"] if i in now[a["kind"]]]) for a in lst], mode, tell, texts)
        return await self.maker.unmake(ch.get("made", ()))

    # ------------------------------------------------------------- long saves
    def start_job(self, what, total, work):
        """Thousands of changes can take many minutes, so they run in the background; the page shows how far they are."""
        if self.job and self.job["state"] == "running":
            raise ValueError("another long save is still running")
        job = self.job = {"id": time.time(), "what": what, "done": 0, "total": total, "state": "running", "stop": False}

        async def run():
            try:
                res = await work(job)
                job.update(res or {}, state="stopped" if job["stop"] and job["done"] < total else "done")
            except Exception as exc:  # noqa: BLE001
                if not isinstance(exc, (StashError, ValueError)):
                    log.exception("%s failed", what)
                job.update(state="error", error=str(exc) or type(exc).__name__)
        self.job_task = asyncio.create_task(run())
        return {"job": job}

    async def end_job(self):
        """Stop a long save after the part it is working on."""
        if self.job and self.job["state"] == "running":
            self.job["stop"] = True
            await self.job_task

    async def accept(self, job, tags, perf, rows, name):
        """ "Accept the rest": in parts, all of them one step in the history. What is done stays done if it stops."""
        act, n = None, 0
        for i in range(0, len(rows), PART):
            if job["stop"]:
                break
            part = [int(r) for r in rows[i:i + PART]]
            votes = [{"rows": part, "tag": t, "yes": True} for t in tags] + ([{"rows": part, "perf": perf, "yes": True}] if perf else [])
            r = await self.decide("rest", votes, (), "%s: accepted %d without looking" % (name, i + len(part)), act=act)
            act, n = r["action"], n + r["changed"]
            job.update(done=i + len(part), action=act, changed=n)

    async def undo(self, act=None, tell=None):
        """Take back one saved step: only what that step itself added to Stash is removed again."""
        if self.job and self.job["what"] == "rest" and act in (None, self.job.get("action")):       # it may still be running
            await self.end_job()
        async with self.save_lock:
            r = self.store.one("SELECT id, src, label, changes FROM actions WHERE undone IS NULL AND (? IS NULL OR id=?) ORDER BY id DESC LIMIT 1", (act, act))
            if not r:
                raise ValueError("nothing to undo")
            ch = json.loads(r[3])
            await self.write(self._forget, r[0], ch, await self._revert(ch, tell))
            return {"action": r[0], "label": r[2]}

    def _forget(self, act, ch, gone):
        b, p = self.brain, self.people
        ans = self.store.q("SELECT row, tag FROM answers WHERE act=?", (act,))
        per = self.store.q("SELECT row, perf FROM person_answers WHERE act=?", (act,))
        nots = self.store.q("SELECT row, keys FROM not_all WHERE act=?", (act,))
        seen = [r for (r,) in self.store.q("SELECT row FROM seen WHERE act=?", (act,))]
        done = self.store.q("SELECT what, row FROM done WHERE act=?", (act,))
        with self.store:
            for t in ("answers", "person_answers", "not_all", "seen", "done"):
                self.store.x("DELETE FROM %s WHERE act=?" % t, (act,))
            self.store.x("UPDATE actions SET undone=? WHERE id=?", (time.time(), act))
            self._put(ch["add"], False)
            self._put(ch["del"], True)
            for lst, there in ((ch["add"], False), (ch["del"], True)):
                for a in lst:
                    rows = [b.rowof[(a["kind"], i)] for i in a["ids"]]
                    if a["field"] == "tag_ids" and b.tags.get(a["value"]) is not None and b.tags[a["value"]].has is not None:
                        b.tags[a["value"]].has[rows] = there
                    elif a["field"] == "performer_ids" and there:
                        for r in rows:
                            p.has[r].add(a["value"])
            for x in gone:
                if x["type"] in ("performer", "picture"):
                    self.wrote["perf", x["id" if x["type"] == "performer" else "perf"]] = time.time()
                if x["type"] == "performer":
                    self.store.x("UPDATE perfs SET gone=1 WHERE id=?", (x["id"],))
                elif x["type"] == "picture":
                    self.store.x("UPDATE perfs SET img='', ref=NULL, ref_img=NULL, ref_box=NULL WHERE id=?", (x["perf"],))
            self.store.db.executemany("UPDATE descs SET written=0 WHERE row=? AND written=3", [(r,) for r in seen])
            self.store.db.executemany("UPDATE descs SET written=3 WHERE row=?", [(b.rowof[(x["kind"], x["id"])],) for x in ch.get("text", ())])
        with b.lock:
            for r, k in nots:
                b.not_all[frozenset(k.split())].discard(r)
            b.solo[seen] = False
        added = {(a["value"], b.rowof[(a["kind"], i)]) for a in ch["add"] if a["field"] == "performer_ids" for i in a["ids"]}
        for pid in {x for _, x in per}:
            p.forget([r for r, x in per if x == pid], pid, {r for v, r in added if v == pid})
        by = defaultdict(list)
        for r, t in ans:
            by[t].append(r)
        for t, rows in by.items():
            b.refresh([t], rows)
        for what, r in done:
            self.done[what].discard(r)
        if gone:
            p.load_names()
            p.dirty = True
        with b.lock:
            b.version += 1
        self.last_save = time.time()

    # ------------------------------------------------------------------ pages
    def pp(self, perf):
        return None if perf is None else self.people.for_performer(perf, self.brain.n)

    def page(self, q, only=None):
        b, perf, old = self.brain, q.get("perf"), bool(q.get("old"))       # old: check what Stash has already
        r = b.batch(q["tags"], perf, None if old else self.pp(perf), q.get("kind"), q.get("lo", 60), q.get("hi", 100), q.get("sort", "sure"),
                    min(600, q.get("n", 80)), q.get("stacks", True), q.get("seed", 0), only, self.check.pool(q["tags"], perf, only) if old else None)
        for x in r["items"]:
            x["who"] = self.people.faces(x["row"], 1)
            if x["kind"] == 1 and q["tags"]:
                m = b.moments(x["row"], [b.tags[t] for t in q["tags"]])
                x["at"] = m[min(q["tags"], key=lambda t: x["p"][t])]
        if old and perf is not None:
            for x in r["items"]:
                x["pp"] = x["like"]
        elif perf is not None:
            p = self.pp(perf)
            for x in r["items"]:
                x["pp"] = 100.0 if p[1][x["row"]] else round(float(p[0][x["row"]]) / 600, 1)
        return r

    def next(self, q, only=None):
        """The next item for single mode. only: what the chosen filters match."""
        b = self.brain
        if q.get("perf"):
            P, sat, _ = self.pp(q["perf"])
            only = b.both((P >= FULL // 2) | sat, only)
        if q.get("tag"):
            t = b.tags[q["tag"]]
            only = b.both(t.P[:b.n] >= FULL * 0.3, only)
        order = q.get("order", "gain")
        o = b.queue(order, q.get("kind"), only, q.get("seed", 0), self.people.unknown_per_row(b.n) if order == "face" else None, self.quick.submit)
        skip = set(q.get("skip") or ())
        row = q.get("row")
        if row is None:
            row = next((int(r) for r in o if int(r) not in skip and not b.solo[r]), None)
        if row is None:
            return {"item": None, "left": 0}
        with b.lock:
            st = b.stack[row]
            more = [int(r) for r in np.flatnonzero((b.stack[:b.n] == st) & ~b.gone[:b.n] & ~b.skip[:b.n]) if r != row] if q.get("stacks", True) else []
        names = self.store.q("SELECT t.id, t.name FROM item_tags i JOIN tags t ON t.id=i.tag WHERE i.row=? ORDER BY t.name", (row,))
        who = self.people.faces(row, 9)
        for f in who["faces"]:
            f["seen"] = 0 if f["perf"] or (f["cand"] and f["cand"][0]["p"] >= 50) else f["seen"]
        d = self.store.one("SELECT text, written, model FROM descs WHERE row=?", (row,))
        path = self.store.one("SELECT path FROM items WHERE row=?", (row,))[0]
        return {"item": dict(b.item(row), row=row, more=more, has=[{"id": i, "name": n} for i, n in names], who=who, desc=d and d[0],
                             written=d[1] if d else 0, mine=bool(d and d[2] == "you"), file=os.path.basename(path or ""), zip=bool(re.search(r"\.(zip|cbz)[/\\]", path or "", re.I)),
                             **b.single(row, q.get("most") or 0)), "left": int(len(o))}

    async def details_of(self, row):
        """What Stash's details field holds right now. None: unknown, so nothing is written there."""
        kind, i = int(self.brain.kind[row]), int(self.brain.id[row])
        try:
            return (await self.stash.current(kind, [i])).get(i, (0, 0, None))[2]
        except StashError as exc:
            log.info("no details: %s", exc)
            return None

    def find(self, text, n=120):
        """Free text: words in the descriptions first, then pictures that look like it."""
        b = self.brain
        words = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1]
        hit = []
        if words:
            hit = [r for (r,) in self.store.q("SELECT rowid FROM descs_fts WHERE descs_fts MATCH ? ORDER BY rank LIMIT ?", (" ".join('"%s"' % w for w in words), n))]
        v = b.text_vector(text.strip()[:200])
        with b.lock:
            rows = np.flatnonzero((b.fc[:b.n] > 0) & ~b.gone[:b.n] & ~b.skip[:b.n])
        s = np.full(b.n, -9.0, np.float32)
        rows = rows[np.argsort(b.fs[rows])]

        def one(i):
            r = rows[i:i + 6000]
            c = b.fc[r]
            f = np.repeat(b.fs[r], c) + (np.arange(c.sum()) - np.repeat(np.concatenate([[0], np.cumsum(c)[:-1]]), c))
            np.maximum.at(s, np.repeat(r, c), self.feats.rows(f)[:, :SIG] @ v)
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(one, range(0, len(rows), 6000)))
        see = self.shown()
        if see is not None:
            rows = rows[b.both(np.ones(b.n, bool), see)[rows]]
            s[~b.both(np.ones(len(s), bool), see)] = -9
        m, sd = float(s[rows].mean()) if len(rows) else 0, float(s[rows].std()) + 1e-6 if len(rows) else 1
        top = [int(r) for r in rows[np.argsort(-s[rows])][:n * 3] if s[r] > m + 2 * sd]
        out, seen = [], set()
        for r in [x for x in hit if s[x] > -9] + top:
            if int(b.stack[r]) not in seen and len(out) < n:
                seen.add(int(b.stack[r]))
                d = self.store.one("SELECT text FROM descs WHERE row=?", (r,))
                out.append(dict(b.item(r), row=r, words=r in hit, z=round(float((s[r] - m) / sd), 1), desc=d and d[0]))
        return {"items": out, "in_text": len(hit)}

    async def allow(self, tid, yes):
        await self.slow(self.brain.allow, tid, yes)
        self.settings["allowed"] = sorted(self.brain.allowed)
        self.store.put("settings", self.settings)

    async def words(self, off, own):
        """Which words in a name keep a tag from being suggested. Raises ValueError before anything has changed."""
        known = [w for k in recipes.WORDS.values() for w in k]
        off, own = [w for w in known if w in off], recipes.clean_words(own)
        await self.slow(self.brain.set_rules, recipes.Rules(off, own))
        self.settings.update(words_off=off, words_own=own)

    async def switch(self, ids, on):
        """Many tags at once. The first time, every new sentence has to be encoded, which takes a moment."""
        def tell(k, n):
            self.busy = {"tags": [k, n]}
        try:
            tell(0, len(ids))
            return await self.slow(self.brain.set_tags, ids, on, tell)
        finally:
            self.busy = ""

    def undo_size(self, act=None):
        """How many items the next undo has to change."""
        r = self.store.one("SELECT changes FROM actions WHERE undone IS NULL AND (? IS NULL OR id=?) ORDER BY id DESC LIMIT 1", (act, act))
        ch = json.loads(r[0]) if r else {"add": [], "del": []}
        n = sum(len({(a["kind"], i) for a in ch[k] for i in a["ids"]} | {(x["kind"], x["id"]) for x in (ch.get("text", ()) if k == "add" else ())}) for k in ("add", "del"))
        return n + sum(len(x.get("ids") or [0]) for x in ch.get("made", ()))

    def details_job(self, on):
        n = self.store.one("SELECT COUNT(*) FROM descs WHERE written=?", (int(not on),))[0]
        return self.start_job("details" if on else "details out", n, lambda job: self.all_details(job, on))

    def details_now(self):
        """New descriptions go to Stash on their own, if the user has switched that on."""
        if self.settings["details"] and not (self.job and self.job["state"] == "running") and self.store.one("SELECT 1 FROM descs WHERE written=0 LIMIT 1"):
            self.details_job(True)

    async def all_details(self, job, on):
        """All descriptions into Stash's details field, or all of ours out again."""
        rows, n = [r for (r,) in self.store.q("SELECT row FROM descs WHERE written=? ORDER BY row", (int(not on),))], 0
        for i in range(0, len(rows), PART):
            if job["stop"]:
                break
            n += (await self.write_details(rows[i:i + PART], on))["written"]
            job["done"] = i + len(rows[i:i + PART])
        return {"changed": n}

    async def write_details(self, rows, on=True):
        """Copy descriptions into Stash's details field, but only where it is empty. on=False: take them out again,
        but only where the text is still exactly ours."""
        b, done, kept, mark = self.brain, 0, 0, []
        for kind in (0, 1):
            rs = [r for r in rows if b.kind[r] == kind]
            if not rs:
                continue
            cur = await self.stash.current(kind, [int(b.id[r]) for r in rs])
            texts = {}
            for r in rs:
                d, i = self.store.one("SELECT text FROM descs WHERE row=?", (r,)), int(b.id[r])
                if d and i in cur:
                    there = cur[i][2].strip()
                    if there and there != d[0]:                        # the user's own text stays
                        kept += 1
                        mark.append((2, r))
                        continue
                    if bool(there) != on:
                        texts[i] = d[0] if on else ""
                    mark.append((int(on), r))
            await self.stash.details(kind, texts)
            done += len(texts)
        self.store.many("UPDATE descs SET written=? WHERE row=?", mark)
        return {"written": done, "kept": kept}

    def state(self):
        b = self.brain
        with b.lock:
            n = b.n
            vis = ~b.gone[:n] & ~b.skip[:n]
            c = [[int((vis & (b.kind[:n] == k)).sum()), int((vis & (b.kind[:n] == k) & (b.state[:n] == 1)).sum())] for k in (0, 1)]
            out = {"items": {"pictures": c[0], "scenes": c[1], "left_out": int((b.skip[:n] & ~b.gone[:n]).sum()), "failed": int((vis & (b.state[:n] == 2)).sum())},
                   "tags": sorted(({"id": t.id, "name": t.name, "used": t.used, "n": t.model["n"], "yes": t.model["yes"], "learning": enough(t)} for t in b.on_tags()), key=lambda t: t["name"].lower()),
                   "learning": b.bg is not None and any(enough(t) for t in b.on_tags()), "few": b.bg is None}
        u = self.store.one("SELECT id, label, ts FROM actions WHERE undone IS NULL ORDER BY id DESC LIMIT 1")
        out.update(ready=b.ready, busy=self.busy, sync=self.sync_state, scan=self.scan.status(), settings=self.settings, viewer=self.viewer.active(),
                   undo=u and {"id": u[0], "label": u[1], "ts": u[2]}, faces=self.people.F, describer=self.describer.available(),
                   describer_fast=self.store.get("device") != "cpu",
                   inbox=self.inbox.count() if b.ready else None, funscript=self.funscript.brief(), private=sum(v["private"] for v in self.people.info.values()),
                   genders=dict(Counter(gender(v["gender"]) for v in self.people.info.values())), words=dict(recipes.WORDS, fixed=recipes.FIXED), job=self.job, slow_by=self.slow_by, pace=round(self.pace, 3))
        w = dict(self.store.q("SELECT written, COUNT(*) FROM descs GROUP BY written"))
        out.update(descs=sum(w.values()), descs_open=w.get(0, 0), descs_in=w.get(1, 0))
        return out

    def history(self, n=60):
        """The last steps, the newest first. Swipes that followed each other count as one: ids has all of them."""
        out = []
        for i, ts, s, lb, c, u in self.store.q("SELECT id, ts, src, label, changes, undone FROM actions ORDER BY id DESC LIMIT ?", (n * 20,)):
            c, x = json.loads(c), out[-1] if out else None
            k = sum(len(a["ids"]) for a in c["add"])
            if s == "swipe" and x and x["src"] == "swipe" and x["undone"] == bool(u) and x["from"] - ts < 1800:
                x["ids"].append(i)
                x.update({"from": ts}, changed=x["changed"] + k, label="%d answers by swiping" % len(x["ids"]))
                continue
            if len(out) == n:
                break
            out.append({"id": i, "ids": [i], "ts": ts, "from": ts, "src": s, "label": lb, "undone": bool(u), "changed": k, "removed": sum(len(a["ids"]) for a in c.get("del", ())), "made": [x["type"] for x in c.get("made", ())]})
        return out
