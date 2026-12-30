"""The Markers tab: from when to when does a scene show something?

The scan has looked at up to 24 moments of every scene. That is enough to propose markers, but in a long scene these moments
are minutes apart. So a scene that is opened here gets a close look (scan.py): a moment every two seconds, up to 240.
"""

import asyncio
import json
import os
import time

import numpy as np

from . import learn as L
from .brain import FULL
from .feats import DIM

ON, HOLD = 0.5, 0.25         # shows it | a single moment like this in between does not end it
ALONE = 0.6                  # a single moment must be this sure
WHOLE = 0.85                 # what fits this much of the scene is no marker, but a tag for all of it
KEEP = 400                   # close looks kept on the disk (0.1 to 0.7 MB each)


def runs(p, t, dur):
    """Stretches that show it: [[start, end, probability, best moment]]. p: probability at the moments t. A change is assumed halfway between two moments."""
    on, n = p >= ON, len(p)
    if n > 2:
        on[1:-1] |= on[:-2] & on[2:] & (p[1:-1] >= HOLD)
    edge = np.flatnonzero(np.diff(np.concatenate([[False], on, [False]]).astype(int)))
    out = []
    for a, z in zip(edge[::2], edge[1::2] - 1):
        q = p[a:z + 1]
        if a == z and q[0] < ALONE and n > 3:
            continue
        s, e = 0.0 if a == 0 else (t[a - 1] + t[a]) / 2, dur if z == n - 1 else (t[z] + t[z + 1]) / 2
        out.append([round(float(s), 1), round(float(max(e, s + 0.5)), 1), round(100 * float(q[q >= ON].mean())), round(float(t[a + int(q.argmax())]), 2)])
    return out


class Markers:
    def __init__(self, svc):
        self.svc, self.wait, self.having = svc, {}, (0, frozenset())

    # ----------------------------------------------------------------- scenes
    def look(self, row):
        """What the AI has seen of a scene: (moments, which fingerprint each one looks like, fingerprints, was it a close look)."""
        s, b = self.svc, self.svc.brain
        r = s.store.one("SELECT at, x FROM closeups WHERE row=?", (row,))
        if r:
            at, X = json.loads(r[0]), np.frombuffer(r[1], "<f2").reshape(-1, DIM).astype(np.float32)
        else:
            X = s.feats.block(int(b.fs[row]), int(b.fs[row]) + int(b.fc[row]))
            q = s.store.one("SELECT at FROM samples WHERE row=?", (row,))
            if q:
                at = json.loads(q[0])
            else:                                                       # scanned before version 0.3: moments like an earlier one were not noted
                ts = np.array([t for (t,) in s.store.q("SELECT t FROM frames WHERE row=? ORDER BY f", (row,))])
                n = int(np.clip(round(float(b.dur[row]) / 4), 3, 24))
                gap = float(b.dur[row]) / n
                at = [[(i + 0.5) * gap, int(max(0, np.searchsorted(ts, (i + 1) * gap) - 1))] for i in range(n)]
        at = [a for a in at if a[1] < len(X)]
        return np.array([a[0] for a in at]), np.array([a[1] for a in at], int), X, bool(r)

    def chances(self, X, tags):
        """Probability per fingerprint and tag."""
        b = self.svc.brain
        prior, learned = b._logits(b._plan(tags), X)
        return np.stack([L.sigmoid(b._eta(t.model, prior[:, k], learned[k]) * t.model["A"] + t.model["B"]) for k, t in enumerate(tags)], 1)

    def choose(self, ids=()):
        """The tags that may become markers."""
        never = set(self.svc.settings["no_markers"])
        return [t for t in self.svc.brain.on_tags() if (t.id in ids if ids else t.id not in never)]

    def lanes(self, row, tags):
        """One lane per tag that shows up in parts of the scene, and the tags that fit nearly all of it."""
        t, k, X, close = self.look(row)
        dur = float(self.svc.brain.dur[row])
        if not len(t) or not tags:
            return [], [], t, close
        P = self.chances(X, tags)[k]
        lanes, whole = [], []
        for i, tag in enumerate(tags):
            r = runs(P[:, i], t, dur)
            if not r:
                continue
            d = {"id": tag.id, "name": tag.name, "p": max(x[2] for x in r)}
            if sum(x[1] - x[0] for x in r) >= WHOLE * dur:
                whole.append(d)
            else:
                lanes.append(dict(d, runs=r, curve=np.round(100 * P[:, i]).astype(int).tolist()))
        lanes.sort(key=lambda x: (-x["p"], x["runs"][0][0]))
        return lanes, sorted(whole, key=lambda x: -x["p"]), t, close

    def scene(self, row, ids=()):
        s, b = self.svc, self.svc.brain
        lanes, whole, t, close = self.lanes(row, self.choose(ids))
        path = s.store.one("SELECT path FROM items WHERE row=?", (row,))[0]
        has = {i: n for i, n in s.store.q("SELECT t.id, t.name FROM item_tags i JOIN tags t ON t.id=i.tag WHERE i.row=?", (row,))}
        for x in lanes + whole:
            x["have"] = x["id"] in has
        return dict(b.item(row), row=row, file=os.path.basename(path or ""), lanes=lanes, whole=whole, times=[round(float(x), 2) for x in t], close=close,
                    gap=round(float(np.median(np.diff(t))) if len(t) > 1 else float(b.dur[row]), 1), has=sorted(has.values()), who=s.people.faces(row, 1)["has"])

    def queue(self, q, only=None):
        """Scenes to go through, the best first."""
        s, b, ids = self.svc, self.svc.brain, [int(t) for t in q.get("tags") or ()]
        tags = self.choose(ids)
        with b.lock:
            n = b.n
            m = (b.kind[:n] == 1) & (b.fc[:n] > 1) & ~b.gone[:n] & ~b.skip[:n] & (b.dur[:n] >= float(q.get("least", 60)))
            m[[r for r in s.done["markers"] if r < n]] = False
            m[[r for r in q.get("skip") or () if r < n]] = False
            if not q.get("having"):
                m[[r for r in (b.rowof.get((1, i)) for i in self.having[1]) if r is not None]] = False
            if q.get("perf"):
                P, sat, _ = s.pp(q["perf"])
                m &= (P >= FULL // 2) | sat
            rows = np.flatnonzero(b.both(m, only))
            gain = np.zeros(len(rows), np.float32)
            for t in tags:
                gain += (t.P[rows] >= 0.6 * FULL) | (t.has[rows] & (t.P[rows] >= 0.4 * FULL))
        rows, gain = rows[gain > 0], gain[gain > 0]
        key = {"gain": lambda: -gain, "new": lambda: -b.created[rows], "views": lambda: -b.views[rows].astype(float), "long": lambda: -b.dur[rows], "short": lambda: b.dur[rows],
               "random": lambda: np.random.default_rng(int(q.get("seed") or 0)).random(len(rows))}[q.get("order") or "gain"]()
        return rows[np.lexsort((-b.id[rows], key))], ids

    def next(self, q, only=None):
        rows, ids = self.queue(q, only)
        for i, r in enumerate(rows[:300]):
            x = self.scene(int(r), ids)
            if x["lanes"]:
                return {"item": x, "left": len(rows) - i}
        return {"item": None, "left": max(0, len(rows) - 300)}

    # ------------------------------------------------------------- close looks
    async def closed(self, row, res, err):
        """A close look has ended."""
        s = self.svc
        if not err:
            head, X, _ = res

            def keep():
                with s.store:
                    s.store.x("INSERT OR REPLACE INTO closeups (row, ts, at, x) VALUES (?, ?, ?, ?)", (row, time.time(), json.dumps(head["at"]), np.ascontiguousarray(X, "<f2").tobytes()))
                    s.store.x("DELETE FROM closeups WHERE row NOT IN (SELECT row FROM closeups ORDER BY ts DESC LIMIT ?)", (KEEP,))
            await s.slow(keep)
        f = self.wait.pop(row, None)
        if f and not f.done():
            f.set_result(err)

    # ------------------------------------------------------------ for the page
    async def _having(self):
        """Scenes that have markers already. Asked again after ten minutes."""
        if time.time() - self.having[0] > 600:
            self.having = time.time(), await self.svc.stash.ids(1, {"has_markers": "true"})

    async def do_next(self, q, only):
        await self._having()
        r = await self.svc.fast(self.next, q, only)
        if r["item"]:
            await self._marks(r["item"])
        return r

    async def _marks(self, x):
        x["marks"] = (await self.svc.stash.markers([x["id"]])).get(x["id"], [])

    async def do_scene(self, q, only):
        """One scene. close: look at it closely first; if that takes longer, the answer is {"waiting": true} and the page asks again."""
        s, b, row = self.svc, self.svc.brain, int(q["row"])
        if b.kind[row] != 1 or b.skip[row] or b.gone[row]:
            raise ValueError("no scene")
        if q.get("close") and not s.store.one("SELECT 1 FROM closeups WHERE row=?", (row,)):
            f = self.wait.get(row)
            if f is None:
                f = self.wait[row] = asyncio.get_running_loop().create_future()
                s.scan.hurry(close=[row])
            done, _ = await asyncio.wait([f], timeout=float(q.get("patience") or 20))
            if not done:
                return {"waiting": True}
            if f.result():
                raise ValueError("no close look: %s" % f.result())
        x = await s.fast(self.scene, row, [int(t) for t in q.get("tags") or ()])
        await self._marks(x)
        return {"item": x}

    async def do_ahead(self, q, only):
        """Look at a scene closely that will be opened soon."""
        s, row = self.svc, int(q["row"])
        if s.brain.kind[row] == 1 and row not in self.wait and not s.store.one("SELECT 1 FROM closeups WHERE row=?", (row,)):
            self.wait[row] = asyncio.get_running_loop().create_future()
            s.scan.hurry(close=[row])
        return {"ok": True}

    async def do_save(self, q, only):
        """add: [{tag, start, end or null}]; tag: also give the scene these tags; no: tags that are not in this scene; whole: tags without a marker."""
        s, b, row = self.svc, self.svc.brain, int(q["row"])
        make, tags, dur = [], [], round(float(b.dur[row]), 2) or 1e9
        for x in q.get("add") or ():
            t, a, e = int(x["tag"]), max(0.0, float(x["start"])), x.get("end")
            if t not in b.tags or b.tags[t].never or a >= dur or e is not None and float(e) <= a:
                raise ValueError("this marker is not possible")
            make.append({"type": "marker", "scene": int(b.id[row]), "tag": t, "start": round(a, 2), "end": None if e is None else min(dur, round(float(e), 2))})
            tags.append(t)
        votes = [{"rows": [row], "tag": t, "yes": True} for t in dict.fromkeys((tags if q.get("tag") else []) + [int(t) for t in q.get("whole") or ()])]
        votes += [{"rows": [row], "tag": int(t), "yes": False} for t in q.get("no") or () if int(t) not in tags]
        name = os.path.basename(s.store.one("SELECT path FROM items WHERE row=?", (row,))[0] or "")
        r = await s.decide("markers", votes, (), "%d marker%s: %s" % (len(make), "" if len(make) == 1 else "s", name), make=make, done={"markers": [row]})
        return dict(r, markers=len(make))

    async def do_never(self, q, only):
        """This tag is never proposed as a marker (or is again)."""
        s, t = self.svc.settings, int(q["tag"])
        s["no_markers"] = sorted((set(s["no_markers"]) | {t}) if q.get("on", True) else set(s["no_markers"]) - {t})
        self.svc.store.put("settings", s)
        return {"no_markers": [{"id": i, "name": self.svc.brain.tags[i].name} for i in s["no_markers"] if i in self.svc.brain.tags]}
