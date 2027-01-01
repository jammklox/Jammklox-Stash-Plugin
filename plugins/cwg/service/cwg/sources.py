"""Which pictures may be used, and finding the right ones among them.

The index holds every picture with a performer, and those that match a saved filter the user has chosen. rules.py judges each of
them at every sync. That is not enough: somebody may tag a picture right now. So check() asks Stash about the very pictures that
are about to be shown or used, at most a minute ago, and everything that shows pixels goes through it.
"""

import asyncio
import json
import logging
import threading
import time
from collections import OrderedDict

import numpy as np

from . import neighbors as N
from .filters import Filters
from .rules import Rules, blocked_tags, underage
from .store import low

log = logging.getLogger("cwg")
FRESH = 60                       # seconds an answer of Stash about one picture counts
GENDERS = {"female": ("FEMALE",), "male": ("MALE",), "trans": ("TRANSGENDER_FEMALE", "TRANSGENDER_MALE"), "other": ("INTERSEX", "NON_BINARY"), "none": ("",)}      # as in Tag Review
WITH = {"performer_count": {"value": 0, "modifier": "GREATER_THAN"}}
NEAR = 9                         # fingerprints that differ in fewer bits: nearly the same picture


class Blocked(ValueError):
    """A picture may not be used (any more)."""


def when():
    return time.strftime("%Y-%m-%d")


class Sources:
    def __init__(self, cfg, store, stash, settings):
        self.cfg, self.store, self.stash, self.settings = cfg, store, stash, settings
        self.filters, self.tr = Filters(stash), N.TagReview(cfg.tag_review)
        self.rules, self.trouble = None, ""             # trouble: why nothing can be used at the moment
        self.version, self.lock = 0, threading.Lock()   # version: changes with every sync that changed something
        self.hot = 0                                    # changes with Stash's o-counter
        self.pools, self.fresh = OrderedDict(), {}      # fresh: picture -> (until, allowed)
        self.state = {"state": "never", "at": store.get("synced") or 0, "done": 0, "total": 0, "error": ""}
        self.syncing, self.hide, self.gone = asyncio.Lock(), [], []
        self.read = 0.0                                 # when Tag Review's private list was read
        self.on_out = self.on_news = None               # called with the numbers of pictures that may no longer be used; when a sync is needed

    # ------------------------------------------------------------------ rules
    async def _private(self):
        """(Tag Review's private list, trouble). If it is installed but does not answer, nothing may be used."""
        self.read, nothing = time.monotonic(), {"pictures": set(), "performers": set(), "leave_out": [], "hide": []}
        if self.tr.there():
            try:
                private = await asyncio.to_thread(self.tr.private)
                if not self.store.get("tag_review_seen"):
                    self.store.put("tag_review_seen", True)
                return private, ""
            except N.Unreadable as exc:
                log.warning("Tag Review's private list cannot be read, so no picture is used: %s", exc)
                return nothing, "private"
        return nothing, "private" if self.store.get("tag_review_seen") else ""      # it was there once: rather nothing than somebody private

    async def _rules(self):
        """Tags, performers, private people -> self.rules. Returns the trouble: bad news count at once, good news only when every
        picture has been judged again."""
        private, trouble = await self._private()
        self.trouble = trouble or self.trouble
        tags, perfs = await self.stash.tags(), await self.stash.performers()
        bad = blocked_tags(tags, [*self.settings["leave_out"], *private["leave_out"]])
        r = Rules(bad, {}, private["pictures"], {x[0] for x in self.store.q("SELECT image FROM mine")}, self.settings["folder"], when())
        for p in perfs:
            why = next((bad[t] for t in p["tags"] if t in bad), None) or ("minors" if underage(p["born"], "", r.today) else None) or ("private" if p["id"] in private["performers"] else None)
            if why:
                r.perfs[p["id"]] = why
            if p["born"]:
                r.born[p["id"]] = p["born"]
        own = next((t[0] for t in tags if t[1].lower() == self.settings["tag"].lower()), None)
        if own:
            r.tags.setdefault(own, "mine")
        self.hide = self.settings["hide"] if self.settings["hide"] is not None else private["hide"]
        boxes = await asyncio.to_thread(self.tr.looks) if self.tr.there() else {}
        with self.store:
            self.store.x("DELETE FROM tags")
            self.store.many("INSERT INTO tags VALUES (?, ?, ?)", [(t[0], t[1], r.tags.get(t[0])) for t in tags])
            self.store.x("DELETE FROM perfs")
            self.store.many("INSERT INTO perfs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            [(p["id"], p["name"], "\n".join(p["aliases"]), p["gender"], p["born"], p["img"], int(p["fav"]), r.perfs.get(p["id"]), boxes.get((p["id"], p["img"]))) for p in perfs])
        self.rules = r
        return trouble

    # ------------------------------------------------------------------ sync
    async def sync(self, full=False):
        """full: reads everything again. So does the first look, and the next one when somebody has taken away the date of the last ("since")."""
        async with self.syncing:
            st = self.state
            st.update(state="running", done=0, total=0, error="")
            try:
                await self._sync(full or not self.store.get("since"))
                st.update(state="ok", at=time.time())
                self.store.put("synced", st["at"])
            except Exception as exc:
                st.update(state="error", error=str(exc))
                raise

    async def _sync(self, full):
        st, store, before = self.state, self.store, self._sums()
        trouble = await self._rules()
        rules = self.rules
        since = None if full else store.get("since")
        last = since
        async for total, items in self.stash.pages(WITH, since):
            if items:
                last = items[-1]["updated"]
                await asyncio.to_thread(self._save, items)
            st.update(done=st["done"] + len(items), total=max(st["total"], total))
        have = await self.stash.ids(WITH)
        known = {r[0] for r in store.q("SELECT id FROM pics WHERE who=1")}
        await self._fetch(sorted(have - known))                              # got a performer without a new date
        if known - have:
            store.many("UPDATE pics SET who=0 WHERE id=?", [(i,) for i in known - have])
            store.many("DELETE FROM pic_perfs WHERE pic=?", [(i,) for i in known - have])
        self.gone = []
        for key in self.settings["filters"]:
            ids = await self.filters.ids(key)
            if ids is None:
                self.gone.append(key)
                ids = set()
            old = {r[0] for r in store.q("SELECT pic FROM pic_via WHERE filter=?", (key,))}
            await self._fetch(sorted(ids - {r[0] for r in store.q("SELECT id FROM pics")}))
            with store:
                store.many("DELETE FROM pic_via WHERE filter=? AND pic=?", [(key, i) for i in old - ids])
                store.many("INSERT OR IGNORE INTO pic_via VALUES (?, ?)", [(i, key) for i in ids - old])
        with store:
            marks = ",".join("?" * len(self.settings["filters"]))
            store.x("DELETE FROM pic_via WHERE filter NOT IN (%s)" % marks, self.settings["filters"])
            store.x("DELETE FROM pics WHERE who=0 AND id NOT IN (SELECT pic FROM pic_via)")
            for t in ("pic_perfs", "pic_tags", "parts", "faces", "poses"):
                store.x("DELETE FROM %s WHERE pic NOT IN (SELECT id FROM pics)" % t)
        if last != since:
            store.put("since", last)
        # Pictures that lost their last tag or changed while the pages were read come again with the next sync (their date is new).
        # Pictures in a gallery with a blocked tag:
        shut = {}
        for why in ("minors", "unaware", "left_out"):
            ids = [str(t) for t, r in rules.tags.items() if r == why]
            if ids:
                for i in await self.stash.ids({"galleries_filter": {"tags": {"value": ids, "modifier": "INCLUDES", "depth": 0}}}):
                    shut.setdefault(i, why)
        out = await asyncio.to_thread(self._judge, shut)
        hot = await self.stash.loved()
        if hot != dict(store.q("SELECT pic, n FROM hot")):
            with store:
                store.x("DELETE FROM hot")
                store.many("INSERT INTO hot VALUES (?, ?)", list(hot.items()))
            self.hot += 1
        self.trouble = trouble
        # What check() has found stays out, but the reason may be gone by now, and the date of the picture does not tell.
        await self.allowed([r[0] for r in store.q("SELECT id FROM pics WHERE out LIKE '!%' ORDER BY random() LIMIT 2000")])
        await asyncio.to_thread(self._neighbors, full)
        if out and self.on_out:
            await self.on_out(out)
        if self._sums() != before or full:
            self.version += 1
            self.pools.clear()

    def _sums(self):
        return self.store.one("SELECT count(*), count(out), total(id), max(updated) FROM pics"), self.store.one("SELECT count(*), total(pic) FROM pic_via"), self.store.one("SELECT count(*) FROM parts"), self.hide, self.trouble

    async def _fetch(self, ids):
        for i in range(0, len(ids), 1000):
            await asyncio.to_thread(self._save, await self.stash.by_ids(ids[i:i + 1000]))
            self.state["done"] += len(ids[i:i + 1000])

    def _save(self, items):
        with self.store as s:
            for x in items:
                old = s.one("SELECT updated, out FROM pics WHERE id=?", (x["id"],))
                late = old[1] if old and old[0] == x["updated"] and (old[1] or "").startswith("!") else None      # found by check(), and nothing has changed
                s.x("INSERT OR REPLACE INTO pics (id, w, h, path, date, rating, phash, created, updated, who, out) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (x["id"], x["w"], x["h"], x["path"], x["date"], x["rating"], x["phash"], x["created"], x["updated"], int(bool(x["perfs"])), late or ("clip" if x["clip"] or not x["w"] or not x["h"] else None)))
                s.x("DELETE FROM pic_tags WHERE pic=?", (x["id"],))
                s.x("DELETE FROM pic_perfs WHERE pic=?", (x["id"],))
                s.db.executemany("INSERT OR IGNORE INTO pic_tags VALUES (?, ?)", [(x["id"], t) for t in x["tags"]])
                s.db.executemany("INSERT OR IGNORE INTO pic_perfs VALUES (?, ?)", [(x["id"], p) for p in x["perfs"]])

    def _judge(self, shut):
        """Every picture against the rules. Returns those that may no longer be used."""
        s, r = self.store, self.rules
        tags, perfs = {}, {}
        for p, t in s.q("SELECT pic, tag FROM pic_tags WHERE tag IN (SELECT id FROM tags WHERE out IS NOT NULL)"):
            tags.setdefault(p, []).append(t)
        for p, f in s.q("SELECT pic, perf FROM pic_perfs"):
            perfs.setdefault(p, []).append(f)
        new, lost = [], []
        for i, path, date, out in s.q("SELECT id, path, date, out FROM pics"):
            why = shut.get(i) or r.why({"id": i, "path": path, "date": date, "tags": tags.get(i, ()), "perfs": perfs.get(i, ())}) or (out if out == "clip" or (out or "").startswith("!") else None)
            if why != out:
                new.append((why, i))
                if why:
                    lost.append(i)
        s.many("UPDATE pics SET out=? WHERE id=?", new)
        self.fresh.clear()
        return lost

    def _neighbors(self, full):
        """Body parts from Beta Safe, faces and poses from Tag Review."""
        s = self.store
        ids = [r[0] for r in s.q("SELECT id FROM pics WHERE out IS NULL")]
        rows, newest = N.parts_of(self.cfg.beta_safe_db, ids)
        sign = [len(rows), newest, len(ids), sum(ids)]
        if rows and (full or s.get("parts_from") != sign):
            with s:
                s.x("DELETE FROM parts")
                s.many("INSERT OR REPLACE INTO parts VALUES (?,?,?,?,?,?,?)", rows)
                s.put("parts_from", sign)
        if self.tr.there():
            faces = self.tr.faces(ids)
            if faces:
                with s:
                    s.x("DELETE FROM faces")
                    s.many("INSERT OR IGNORE INTO faces VALUES (?, ?, ?)", faces)
            have = set() if full else {r[0] for r in s.q("SELECT pic FROM poses")}
            new = [i for i in ids if i not in have]
            for p, b in self.tr.poses(new) if new else ():
                s.x("INSERT INTO poses (pic, bits) VALUES (?, ?) ON CONFLICT (pic) DO UPDATE SET bits=excluded.bits", (p, b))

    def forget_tag_review(self):
        """The user has removed Tag Review for good. Possible only if it is really gone."""
        if self.tr.there():
            raise ValueError("Tag Review is still there")
        self.store.put("tag_review_seen", False)

    # ------------------------------------------------------------------ may it be used?
    async def check(self, ids):
        """Raises Blocked if one of these pictures may not be used right now. Asks Stash, at most a minute ago."""
        bad = set(ids) - await self.allowed(ids)
        if bad:
            raise Blocked("this picture may not be used" if len(bad) == 1 else "%d of these pictures may not be used" % len(bad))

    async def allowed(self, ids, keep=FRESH):
        """Which of these pictures may be used right now. keep: an answer from Stash counts for so many seconds."""
        ids, now = {int(i) for i in ids}, time.monotonic()
        if not ids or self.rules is None or self.trouble:
            return set()
        out, ask = {}, []
        for i in ids:                                               # a sync may empty this memory at any moment
            until, ok = self.fresh.get(i, (float("-inf"), False))          # not 0: that is only minutes ago when the machine has just started
            if until + keep - FRESH > now:
                out[i] = ok
            else:
                ask.append(i)
        if ask and now - self.read > FRESH:                         # has somebody become private since the last sync?
            private, trouble = await self._private()
            if trouble:
                self.trouble = trouble
                if self.on_news:                                    # perhaps only for a moment: a sync finds out
                    self.on_news()
                return set()
            if private["pictures"] - self.rules.private or private["performers"] - set(self.rules.perfs):
                self.rules.private |= private["pictures"]
                for p in private["performers"]:
                    self.rules.perfs.setdefault(p, "private")
                if self.on_news:
                    self.on_news()
        if ask:
            live, rules = await self.stash.live(ask), self.rules
            known = {r[0]: r[1] for r in self.store.within("SELECT id, out FROM pics WHERE id IN (%s)", ask)}
            for i in ask:
                why = known.get(i, "gone") if i in live else "gone"
                if i in live and (why is None or why.startswith("!")):
                    x = live[i]
                    for p in x["people"]:                           # what Stash says about them now
                        if p["born"]:
                            rules.born[p["id"]] = p["born"]
                        t = next((rules.tags[t] for t in p["tags"] if t in rules.tags), None)
                        if t:
                            rules.perfs[p["id"]] = t
                    new = rules.why(x)
                    if new is None and not x["perfs"] and not self.store.one("SELECT 1 FROM pic_via WHERE pic=?", (i,)):
                        new = "unnamed"                             # the performer was taken away, and no filter lets it in
                    if (new and "!" + new) != why:
                        self.store.x("UPDATE pics SET out=? WHERE id=?", (new and "!" + new, i))
                        self.pools.clear()
                    why = new
                if why and self.on_out:
                    await self.on_out([i])
                self.fresh[i] = (now + FRESH, not why)
                out[i] = not why
        return {i for i, ok in out.items() if ok}

    def usable(self, ids):
        """The quick answer from the index, for lists."""
        if self.trouble or self.rules is None:
            return set()
        return {r[0] for r in self.store.within("SELECT id FROM pics WHERE out IS NULL AND id IN (%s)", ids)}

    # ------------------------------------------------------------------ finding
    def _where(self, q):
        """SQL for a request. q: perfs, tags, tags_all, tags_not, poses, via, rating, alone, orient, parts, covered, cut, exact, pics."""
        w, a = ["p.out IS NULL"], []

        def some(sql, ids):
            w.append(sql % ",".join("?" * len(ids)))
            a.extend(ids)
        ints = lambda k: [int(x) for x in q.get(k) or ()]  # noqa: E731
        if ints("perfs"):
            some("p.id IN (SELECT pic FROM pic_perfs WHERE perf IN (%s))", ints("perfs"))
        for t in ints("tags_all"):
            some("p.id IN (SELECT pic FROM pic_tags WHERE tag IN (%s))", [t])
        if ints("tags"):
            some("p.id IN (SELECT pic FROM pic_tags WHERE tag IN (%s))", ints("tags"))
        if ints("tags_not"):
            some("p.id NOT IN (SELECT pic FROM pic_tags WHERE tag IN (%s))", ints("tags_not"))
        if ints("pics"):
            some("p.id IN (%s)", ints("pics"))
        if q.get("exact"):
            some("p.id IN (SELECT pic FROM cuts WHERE hidden=0 AND part IN (%s))", [str(x) for x in q["exact"]])
        if q.get("via"):
            some("p.id IN (SELECT pic FROM pic_via WHERE filter IN (%s))", [str(x) for x in q["via"]])
        if q.get("poses"):
            w.append("p.id IN (SELECT pic FROM poses WHERE coalesce(own, bits) & ?)")
            a.append(N.bits_of(q["poses"]))
        if q.get("rating"):
            w.append("p.rating >= ?")
            a.append(int(q["rating"]))
        if q.get("alone"):
            w.append("(SELECT count(*) FROM pic_perfs WHERE pic=p.id) <= 1 AND p.id NOT IN (SELECT pic FROM parts WHERE alone=0)")
        if q.get("orient") in ("portrait", "landscape"):
            w.append("p.h > p.w" if q["orient"] == "portrait" else "p.w > p.h")
        if q.get("cut"):
            w.append("p.id IN (SELECT pic FROM cuts WHERE hidden=0)")
        hide = [g for k in self.hide for g in GENDERS.get(k, ())]
        if hide:
            some("p.id NOT IN (SELECT x.pic FROM pic_perfs x JOIN perfs y ON y.id=x.perf WHERE coalesce(y.gender, '') IN (%s))", hide)
        return " AND ".join(w), a

    def pool(self, q):
        """Everything that fits a request, as arrays: id, w, h, rating, phash, perf; with q.parts one row per picture and part, and roi: where it
        is (x0, y0, x1, y1 in parts of the picture). q.exact: parts that were cut out by hand, roi is the box of that cutout and who its number."""
        key = json.dumps(q, sort_keys=True)
        with self.lock:
            hit = self.pools.get(key)
            if hit is not None and hit["v"] == self.version:
                self.pools.move_to_end(key)
                return hit
        where, args = self._where(q)
        if self.trouble or self.rules is None:
            where += " AND 0"
        cols = "p.id, p.w, p.h, p.rating, p.phash"
        parts, perfs, more = [x for x in q.get("parts") or () if x in N.PARTS], [int(x) for x in q.get("perfs") or ()], ""
        among = " AND %s.perf IN (" + ",".join("?" * len(perfs)) + ")" if perfs else ""
        exact = [str(x) for x in q.get("exact") or ()]
        if exact:
            parts = []
            rows = self.store.q("SELECT %s, c.perf, c.part, c.box, c.who FROM cuts c JOIN pics p ON p.id=c.pic WHERE c.hidden=0 AND c.part IN (%s)%s AND %s" % (
                cols, ",".join("?" * len(exact)), " AND c.perf IN (0, " + ",".join("?" * len(perfs)) + ")" if perfs else "", where), [*exact, *perfs, *args])
        elif parts:
            if perfs:
                more += among % "b"
            if q.get("covered") in (0, 1):
                more += " AND b.covered=%d" % q["covered"]
            rows = self.store.q("SELECT %s, b.perf, b.part, b.boxes, b.covered FROM parts b JOIN pics p ON p.id=b.pic WHERE b.part IN (%s)%s AND %s" % (
                cols, ",".join("?" * len(parts)), more, where), [*parts, *perfs, *args])
        else:
            rows = self.store.q("SELECT %s, coalesce((SELECT x.perf FROM pic_perfs x WHERE x.pic=p.id%s LIMIT 1), 0) FROM pics p WHERE %s" % (cols, among and among % "x", where), [*perfs, *args])
        out = {"v": self.version, "n": len(rows)}
        col = list(zip(*rows)) if rows else [[]] * 9
        for i, k in enumerate(("id", "w", "h", "rating")):
            out[k] = np.array(col[i], np.int64)
        out["phash"] = np.array([int(x, 16) if x else 0 for x in col[4]], np.uint64)
        out["perf"] = np.array([x or 0 for x in col[5]], np.int64)
        if parts:
            out["roi"] = np.array([union(json.loads(b)) for b in col[7]], np.float32).reshape(-1, 4)
        elif exact:
            out["roi"] = np.array([json.loads(b) for b in col[7]], np.float32).reshape(-1, 4)
            out["who"] = np.array(col[8], np.int64)
        with self.lock:
            self.pools[key] = out
            while len(self.pools) > 24:
                self.pools.popitem(last=False)
        return out

    def used(self):
        """{picture: (how often, when last)}"""
        return {p: (n, at) for p, n, at in self.store.q("SELECT pic, n, at FROM uses")}

    def about(self, ids):
        """What the page shows and the layouts need: {id: {w, h, perfs, faces, parts, poses}}"""
        ids = [int(i) for i in ids]
        out = {i: {"id": i, "w": w, "h": h, "rating": r, "perfs": [], "faces": [], "parts": [], "poses": []} for i, w, h, r in self.store.within("SELECT id, w, h, rating FROM pics WHERE id IN (%s)", ids)}
        for p, f, n in self.store.within("SELECT x.pic, y.id, y.name FROM pic_perfs x JOIN perfs y ON y.id=x.perf WHERE x.pic IN (%s)", ids):
            if p in out:
                out[p]["perfs"].append({"id": f, "name": n})
        for p, part, cov, perf, boxes in self.store.within("SELECT pic, part, covered, perf, boxes FROM parts WHERE pic IN (%s)", ids):
            if p in out:
                b = [[x, y, x + w, y + h] for x, y, w, h in json.loads(boxes)]
                out[p]["parts"].append({"part": part, "covered": cov, "perf": perf, "boxes": b})
                if part == "face":
                    out[p]["faces"] += b
        for p, b in self.store.within("SELECT pic, box FROM faces WHERE pic IN (%s)", ids):
            if p in out:
                b = json.loads(b)
                if not any(overlap(b, f) > 0.3 for f in out[p]["faces"]):
                    out[p]["faces"].append(b)
        for p, b in self.store.within("SELECT pic, coalesce(own, bits) FROM poses WHERE pic IN (%s)", ids):
            if p in out:
                out[p]["poses"] = N.poses_of(b)
        return out

    def faces(self, ids):
        """What performers look like: {id: {img, box}}, {img} or, without a profile picture, a face from one of their pictures {pic, a, box}."""
        out, rest = {}, []
        for i, img, box in self.store.within("SELECT id, img, box FROM perfs WHERE out IS NULL AND id IN (%s)", ids):
            if img:
                out[i] = {"img": img, "box": json.loads(box)} if box else {"img": img}
            else:
                rest.append(i)
        for i in rest:
            best = max(((json.loads(b), p, w / h) for b, p, w, h in self.store.q("SELECT f.box, p.id, p.w, p.h FROM faces f JOIN pics p ON p.id=f.pic WHERE f.perf=? AND p.out IS NULL LIMIT 60", (i,))),
                       key=lambda x: (x[0][2] - x[0][0]) * (x[0][3] - x[0][1]), default=None)
            if best:
                out[i] = {"pic": best[1], "a": round(best[2], 4), "box": best[0]}
        return out

    def people(self, text="", n=60, skip=0):
        """Performers with usable pictures, those with the most first."""
        hide, text = [g for k in self.hide for g in GENDERS.get(k, ())], low(text)
        rows = self.store.q("SELECT y.id, y.name, y.fav, count(*) c, sum(EXISTS (SELECT 1 FROM cuts z WHERE z.pic=x.pic)) FROM perfs y JOIN pic_perfs x ON x.perf=y.id JOIN pics p ON p.id=x.pic AND p.out IS NULL "
                            "WHERE y.id IN (SELECT id FROM perfs WHERE out IS NULL AND (instr(low(name), ?) OR instr(low(aliases), ?)) AND coalesce(gender, '') NOT IN (%s)) GROUP BY y.id ORDER BY instr(low(y.name), ?)=1 DESC, c DESC LIMIT ? OFFSET ?" % ",".join("?" * len(hide)),
                            [text, text, *hide, text, n, skip])
        face = self.faces([r[0] for r in rows])
        return [{"id": i, "name": nm, "face": face.get(i), "fav": bool(f), "n": c, "cuts": k or 0} for i, nm, f, c, k in rows]

    def tags(self, text="", n=60, skip=0):
        rows = self.store.q("SELECT t.id, t.name, count(*) c FROM tags t JOIN pic_tags x ON x.tag=t.id JOIN pics p ON p.id=x.pic AND p.out IS NULL WHERE t.id IN (SELECT id FROM tags WHERE out IS NULL AND instr(low(name), ?)) "
                            "GROUP BY t.id ORDER BY instr(low(t.name), ?)=1 DESC, c DESC LIMIT ? OFFSET ?", (low(text), low(text), n, skip))
        return [{"id": i, "name": nm, "n": c} for i, nm, c in rows]

    def exact(self):
        """Parts that were cut out by hand: {name: how many}"""
        return dict(self.store.q("SELECT c.part, count(*) FROM cuts c JOIN pics p ON p.id=c.pic WHERE c.hidden=0 AND c.part IS NOT NULL AND p.out IS NULL GROUP BY 1 ORDER BY 2 DESC"))

    def counts(self):
        """For the page: how many may be used, how many not and why."""
        out = {}
        for why, n in self.store.q("SELECT coalesce(out, ''), count(*) FROM pics GROUP BY 1"):
            out[why.lstrip("!")] = out.get(why.lstrip("!"), 0) + n
        return {"usable": 0 if self.trouble else out.pop("", 0), "out": {k: v for k, v in out.items() if k}, "parts": self.store.one("SELECT count(DISTINCT pic) FROM parts")[0], "poses": self.store.one("SELECT count(*) FROM poses")[0]}


def union(boxes):
    """[x, y, w, h] boxes -> one box as corners: around all of them if they are close, otherwise the biggest."""
    b = [[x, y, x + w, y + h] for x, y, w, h in boxes]
    u = [min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)]
    size = lambda x: (x[2] - x[0]) * (x[3] - x[1])  # noqa: E731
    return u if size(u) <= 2.5 * sum(map(size, b)) else max(b, key=size)


def overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h)
