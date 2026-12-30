"""The Galleries tab: pictures that are in no gallery but look like one set."""

import os
import re
import time

import numpy as np

from . import grouping
from .brain import FULL
from .near import Work, common, unit

LEAST = 4                    # different pictures in a set
FACE = 40                    # smaller faces say nothing about who it is (pixels)
ALIKE = 0.5                  # similarity to the middle of a set from which another picture may belong to it
NUMBER = re.compile(r"\d+")


def stem(name):
    """The beginning of names like "beach 04.jpg", "beach (12).jpg": "beach"; None if there is no number at the end."""
    m = re.match(r"^(.*?)[\s_\-.(\[]*\d{1,4}[)\]]?$", os.path.splitext(name)[0])
    return m[1].lower() if m and len(m[1]) >= 3 else None


class Galleries:
    def __init__(self, svc):
        self.svc, self.work = svc, Work()
        self.sets, self.at, self.count, self.loose = [], 0, 0, None       # count: pictures scanned when the sets were made
        self.up = 0.0                                                     # see lift() in grouping.py

    # ---------------------------------------------------------------- finding
    async def find(self):
        s, w = self.svc, self.work
        w.tell("pictures without a gallery")
        ids = await s.stash.ids(0, {"is_missing": "galleries"})
        await s.long(self._find, ids)

    def _find(self, ids):
        s, b, p, w = self.svc, self.svc.brain, self.svc.people, self.work
        s.near.update(w.tell("fingerprints", 0.05, 0.5))
        with b.lock:
            n = b.n
            m = (b.kind[:n] == 0) & ~b.gone[:n] & ~b.skip[:n]
            rows = np.flatnonzero(m)
            rows = rows[np.isin(b.id[rows], np.fromiter(ids, np.int64, len(ids)))]
            folder, iid, stack, new = b.folder[rows].copy(), b.id[rows].copy(), b.stack[rows].copy(), b.created[rows].copy()
        w.tell("names", 0.5)
        path = dict(s.store.q("SELECT row, path FROM items WHERE kind=0 AND gone=0"))
        name = [os.path.basename(path.get(int(r)) or "") for r in rows]
        codes = {}
        stems = np.array([-1 if (k := stem(x)) is None else codes.setdefault((int(f), k), len(codes)) for x, f in zip(name, folder)], int)
        by_name = np.argsort(np.argsort(np.array([NUMBER.sub(lambda m: m[0].zfill(12), x.lower()) for x in name] or [""]))[: len(rows)])
        Z = s.near.of(rows)
        ok = Z.any(1)
        spot, links, up = np.cumsum(ok) - 1, [], grouping.lift(Z[ok])
        for key in (iid, by_name):
            o = np.lexsort((key, folder))
            f = folder[o]
            first = np.flatnonzero(np.concatenate([[True], f[1:] != f[:-1]])) if len(f) else np.zeros(0, int)
            place = np.arange(len(o)) - np.repeat(first, np.diff(np.concatenate([first, [len(o)]])))
            k = ok[o]                                                       # places count all pictures, also those not scanned yet
            i, j, v = grouping.pairs(Z[o[k]], f[k], place[k], stems[o[k]], up)
            links.append((spot[o[k]][i], spot[o[k]][j], v))
        links = [np.concatenate(x) for x in zip(*links)]
        w.tell("sets", 0.7)
        rows, Z, stack, new = rows[ok], Z[ok], stack[ok], new[ok]
        g = grouping.group(Z, links, self._faces(p, rows), up)
        o = np.argsort(g, kind="stable")
        out = []
        for part in np.split(o, np.flatnonzero(np.diff(g[o])) + 1) if len(o) else ():
            if len(part) >= LEAST and len(np.unique(stack[part])) >= LEAST:
                c = unit(Z[part].sum(0)[None])[0]
                out.append({"rows": rows[part][np.argsort(b.id[rows[part]])], "sure": float((Z[part] @ c).mean()), "new": float(new[part].max()), "mid": c})
        self.sets, self.at, self.count, self.loose, self.up = out, time.time(), self._scanned(), rows, up

    def _scanned(self):
        b = self.svc.brain
        return int((b.fc[:b.n] > 0).sum())

    @staticmethod
    def _faces(p, rows):
        """The largest face of every picture."""
        F = np.zeros((len(rows), 512), np.float32)
        with p.lock:
            for k, r in enumerate(rows.tolist()):
                idx = p.by_row.get(r)
                if idx:
                    j = max(idx, key=lambda i: p.px[i])
                    if p.px[j] >= FACE:
                        F[k] = p.emb[j]
        return F

    def begin(self, force=False):
        """Look for sets if that has not happened yet, or when a lot was scanned since then."""
        grown = self._scanned() - self.count
        if not self.work.busy and (force or not self.at or grown > max(200, 0.02 * self.count) and time.time() - self.at > 600):
            self.work.start(self.find)

    # ---------------------------------------------------------------- showing
    def open(self, only=None, perf=None):
        """Sets nobody has dealt with, with what is left of them."""
        s, b, out, done = self.svc, self.svc.brain, [], self.svc.done["sets"]
        P = None
        if perf:
            a, sat, _ = s.pp(perf)
            P = (a >= FULL // 2) | sat
        for x in self.sets:
            r = x["rows"]
            r = r[s.persons.visible(r)]
            if len(r) < LEAST or sum(int(i) in done for i in r) * 2 > len(r):
                continue
            if only is not None and s.persons.visible(r, only).mean() < 0.5 or P is not None and not P[r].any():
                continue
            out.append(dict(x, rows=r))
        return out

    def table(self, q, only=None):
        lst = self.open(only, q.get("perf"))
        lst.sort(key={"sure": lambda x: -x["sure"], "new": lambda x: -x["new"]}.get(q.get("order"), lambda x: -len(x["rows"])))
        a = int(q.get("skip") or 0)
        return {"list": [self.card(x) for x in lst[a:a + min(60, int(q.get("n") or 24))]], "total": len(lst), "pictures": sum(len(x["rows"]) for x in lst),
                "scanned": self.count, "at": self.at, "work": self.work.now}

    def card(self, x, k=5):
        b, r = self.svc.brain, x["rows"]
        _, first = np.unique(b.stack[r], return_index=True)
        show = r[np.sort(first)]
        show = show[np.unique(np.linspace(0, len(show) - 1, k).round().astype(int))]
        c = common(self.svc, r, 4)
        return {"key": int(r[0]), "n": len(r), "sure": round(100 * x["sure"]), "show": [dict(b.item(i), row=int(i)) for i in show], "people": c["people"][:3], "tags": [t["name"] for t in c["tags"] if t["share"] >= 60][:4]}

    def _of(self, key):
        x = next((x for x in self.sets if key in x["rows"]), None)
        if x is None:
            raise ValueError("this set does not exist any more")
        return dict(x, rows=x["rows"][self.svc.persons.visible(x["rows"])])

    def one(self, key):
        """A set with everything the page needs, and other loose pictures that may belong to it."""
        s, b = self.svc, self.svc.brain
        x = self._of(key)
        r, c = x["rows"], common(s, x["rows"], 12)
        rest = np.setdiff1d(self.loose, x["rows"])
        rest = rest[s.persons.visible(rest)]
        rest = rest[~np.isin(rest, np.fromiter(s.done["sets"], int, len(s.done["sets"])))]
        like = s.near.of(rest) @ x["mid"]
        more = [i for i in np.argsort(-like)[:30] if like[i] >= ALIKE + self.up]
        mine = [t for t in c["tags"] if t["share"] >= 60]
        who = [w for w in c["people"] if w["n"] >= max(2, 0.2 * len(r))]
        names = [os.path.basename(p or "") for (p,) in s.store.q("SELECT path FROM items WHERE row IN (%s)" % ",".join(map(str, r.tolist())))]
        stems = [k for k in map(stem, names) if k and re.search("[a-z]{3}", k) and not re.fullmatch("[0-9a-f]+", k)]
        base = who[0]["name"] if who else max(set(stems), key=stems.count).strip() if len(stems) > 0.6 * len(r) else ""
        small = ", ".join(t["name"] for t in mine[:2])
        return {"key": key, "items": [dict(b.item(i), row=int(i), copy=bool(b.stack[i] != i and b.stack[i] in r)) for i in r], "more": [dict(b.item(rest[i]), row=int(rest[i]), p=round(100 * float(like[i]))) for i in more],
                "title": " \u2013 ".join(k for k in (base, small) if k) or "Set of %d pictures" % len(r), "people": who, "tags": mine, "sure": round(100 * x["sure"])}

    # ----------------------------------------------------------- for the page
    async def do_list(self, q, only):
        self.begin(bool(q.get("again")))
        return await self.svc.fast(self.table, q, only)

    async def do_one(self, q, only):
        x = await self.svc.fast(self.one, int(q["key"]))
        x["like"] = await self._album(self._of(int(q["key"])))
        return x

    async def _album(self, x):
        """Is there already a gallery with pictures that look like this set?"""
        s, b = self.svc, self.svc.brain

        def near():
            with b.lock:
                m = (b.kind[:b.n] == 0) & (b.fc[:b.n] > 0) & ~b.gone[:b.n] & ~b.skip[:b.n]
            m[self.loose] = False
            r = np.flatnonzero(m)
            v = s.near.of(r) @ x["mid"]
            return [int(b.id[r[i]]) for i in np.argsort(-v)[:12] if v[i] >= ALIKE + self.up]
        ids = await s.fast(near)
        n = {}
        for g in (g for lst in (await s.stash.galleries_of(ids)).values() for g in lst) if ids else ():
            n.setdefault(g["id"], [0, g])[0] += 1
        k, g = max(n.values(), key=lambda v: v[0], default=(0, None))
        return g if k >= 3 else None

    async def do_own(self, q, only):
        """Galleries that pictures can be added to."""
        t = str(q.get("q") or "").strip().lower()
        lst = [g for g in await self.svc.stash.galleries() if t in g["title"].lower()]
        return {"list": sorted(lst, key=lambda g: (not g["title"].lower().startswith(t), -g["id"]))[:60]}

    async def do_save(self, q, only):
        """rows: the ticked pictures. A new gallery (title, perfs, tags) or more pictures for an own one (gallery).
        people: also name the performers on every picture; tag: also tag every picture."""
        s, b, rows = self.svc, self.svc.brain, [int(r) for r in q["rows"]]
        perfs, tags = [int(p) for p in q.get("perfs") or ()], [int(t) for t in q.get("tags") or ()]
        title, gid = " ".join(str(q.get("title") or "").split()), q.get("gallery")
        if not rows or not s.persons.visible(np.array(rows)).all():
            raise ValueError("choose at least one picture")
        if any(p not in s.people.info for p in perfs) or any(t not in b.tags for t in tags):
            raise ValueError("this performer or tag does not exist any more")
        ids = [int(b.id[r]) for r in rows]
        if gid:
            there = await s.stash.ids(0, {"galleries": {"value": [str(int(gid))], "modifier": "INCLUDES"}})
            g = await s.stash.gallery(int(gid))
            ids = [i for i in ids if i not in there]
            if g is None or not ids:
                raise ValueError("this gallery does not exist any more" if g is None else "all of these are in this gallery already")
            title, make = g["title"], [{"type": "images", "gallery": int(gid), "images": ids}]
        else:
            if not title:
                raise ValueError("a gallery needs a title")
            make = [{"type": "gallery", "title": title, "perfs": perfs, "tags": tags, "images": ids}]
        votes = [{"rows": [r], "perf": p, "yes": True} for p in perfs for r in rows if q.get("people") and p not in s.people.has.get(r, ())]
        votes += [{"rows": [r], "tag": t, "yes": True} for t in tags if q.get("tag") for r in rows]
        whole = [int(r) for r in self._of(int(q["key"]))["rows"]] if q.get("key") is not None else []
        r = await s.decide("sets", votes, (), "gallery \u201c%s\u201d: %d pictures" % (title, len(ids)), make=make, done={"sets": sorted(set(whole) | set(rows))})
        return dict(r, title=title, pictures=len(ids))

    async def do_no(self, q, only):
        """Not a set. Its pictures are not proposed again."""
        rows = [int(r) for r in self._of(int(q["key"]))["rows"]]
        return await self.svc.decide("sets", (), (), "not a set: %d pictures" % len(rows), done={"sets": rows})
