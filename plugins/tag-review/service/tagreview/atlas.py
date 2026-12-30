"""The Map tab: every picture and scene has its place, similar ones are neighbours. Whole areas can be tagged at once."""

import asyncio
import hashlib
import io
import json
import os
import struct
import time
from collections import OrderedDict

import numpy as np
from PIL import Image, ImageOps

from . import layout, near
from .brain import FULL
from .near import Work, common

SIDE = 8                     # cells per side of a picture tile
SIZES = (48, 96, 192)        # pixels per cell in a tile
BACK = (21, 24, 28)          # color of an empty cell, as in tag-review.css
SURE = 0.6                   # from here on a suggestion counts as "has it"
CACHE = 96 << 20             # bytes of tiles kept in memory
LATER = 0.15                 # up to this share of new items find a place on the old map
KEEP = 4                     # maps of a part of the library kept in memory
PLAIN, SCALE, MARK = 1, 2, 110      # values for the page: shown | 2 to 102: 0 to 100 % | 110, 111, 112: colors one to three; 0 = not shown


def inside(x, y, poly):
    """Which points lie in the polygon?"""
    out, P = np.zeros(len(x), bool), np.asarray(poly, np.float64)
    for (x1, y1), (x2, y2) in zip(P, np.roll(P, -1, 0)):
        if y1 != y2:
            k = (y1 > y) != (y2 > y)
            out[k] ^= x[k] < (x2 - x1) * (y[k] - y1) / (y2 - y1) + x1
    return out


def _sum3(a):
    p = np.pad(a, 1)
    return sum(p[1 + i: p.shape[0] - 1 + i, 1 + j: p.shape[1] - 1 + j] for i in (-1, 0, 1) for j in (-1, 0, 1))


def territories(x, y, G, names, L, least=0.5, few=15):
    """Divide the map into L x L fields and give each the name that says most about it. Neighbouring fields with the same name share one.
    names: [(what, places of the items in x)]. Returns [(what, column, row, items)]."""
    n, f = len(x), (y.astype(np.int64) * L // G) * L + x.astype(np.int64) * L // G
    tot = _sum3(np.bincount(f, minlength=L * L).reshape(L, L))
    best, name, own = np.zeros((L, L)), np.full((L, L), -1), {}
    for i, (_, at) in enumerate(names):
        c = np.bincount(f[at], minlength=L * L).reshape(L, L)
        share = _sum3(c) / np.maximum(tot, 1)
        s = np.where((share >= least) & (tot >= few) & (c > 0), share * np.log2(np.maximum(share * n / len(at), 1)), 0)
        k = (s > best) & (s >= 0.8)
        best[k], name[k], own[i] = s[k], i, c
    out, seen = [], np.zeros((L, L), bool)
    for r0, c0 in zip(*np.nonzero(name >= 0)):
        if seen[r0, c0]:
            continue
        i, todo, cells = name[r0, c0], [(r0, c0)], []
        seen[r0, c0] = True
        while todo:
            r, c = todo.pop()
            cells.append((r, c))
            for a, b in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= a < L and 0 <= b < L and not seen[a, b] and name[a, b] == i:
                    seen[a, b] = True
                    todo.append((a, b))
        w = np.array([own[i][p] for p in cells], float)
        if w.sum() >= max(4, few / 2):
            r, c = (np.array(cells) + 0.5).T @ w / w.sum()
            out.append((names[i][0], float(c * G / L), float(r * G / L), int(w.sum())))
    return sorted(out, key=lambda t: -t[3])


class Atlas:
    def __init__(self, svc):
        self.svc, self.work = svc, Work()
        self.file = os.path.join(svc.cfg.data_dir, "map.npz")
        self.maps, self.tiles, self.weight = OrderedDict(), OrderedDict(), 0
        self.gate = asyncio.Semaphore(3)
        self.picked = np.zeros(0, int)

    # ---------------------------------------------------------------- the maps
    def get(self, key=""):
        """A map: {rows, x, y, G: its width in cells, grid: number of the item in every cell, at, v}. "" is the one of the whole library."""
        key = key or ""
        if key not in self.maps:
            try:
                if key:
                    raise ValueError
                z = np.load(self.file)
                self._keep("", {"rows": z["rows"], "x": z["x"], "y": z["y"], "G": int(z["G"]), "at": float(z["at"])})
            except (OSError, ValueError, KeyError):
                return None
        return self.maps[key]

    def _keep(self, key, m):
        m["grid"] = np.full((m["G"], m["G"]), -1, np.int32)
        m["grid"][m["y"], m["x"]] = np.arange(len(m["rows"]))
        m["v"] = "%x" % (int(m["at"] * 1000) & 0xFFFFFFFFFF) + "-%d" % len(m["rows"])
        self.maps[key] = m
        while len(self.maps) > KEEP + 1:
            del self.maps[next(k for k in self.maps if k)]
        return m

    def sign(self, m):
        """In the address of every tile. Other genders are hidden: another address, so the browser does not take the old tiles."""
        return m["v"] + "".join("-" + g for g in self.svc.settings["hide"])

    def items(self):
        """Everything that has been scanned and is not private."""
        b = self.svc.brain
        with b.lock:
            n = b.n
            return np.flatnonzero((b.fc[:n] > 0) & ~b.gone[:n] & ~b.skip[:n])

    def build(self, rows, key=""):
        """Arrange these items. Near copies count once and are put side by side."""
        s, w = self.svc, self.work
        s.near.update(w.tell("fingerprints", 0, 0.1))
        Z = s.near.of(rows)
        ok = Z.any(1)
        rows, Z = rows[ok], Z[ok]
        if len(rows) < 2:
            raise ValueError("nothing has been scanned yet" if not key else "too few of these have been scanned")
        _, first, back = np.unique(s.brain.stack[rows], return_index=True, return_inverse=True)
        Z = Z[first]
        nb, _ = near.neighbours(Z, tell=w.tell("looking for similar ones", 0.1, 0.25))
        Y = layout.plane(Z, nb, tell=w.tell("arranging", 0.25, 0.97))
        w.tell("a place for everyone", 0.97)
        Y = Y[back.ravel()] + np.random.default_rng(0).standard_normal((len(rows), 2)).astype(np.float32) * 0.02
        x, y, G = layout.cells(Y)
        m = {"rows": rows.astype(np.int32), "x": x, "y": y, "G": G, "at": time.time()}
        if not key:
            self._write(m)
        return self._keep(key, m)

    def _write(self, m):
        np.savez(self.file + ".new.npz", **{k: m[k] for k in ("rows", "x", "y", "G", "at")})
        os.replace(self.file + ".new.npz", self.file)

    def settle(self):
        """Give new items a place next to the most similar one. Returns how many are not on the map because they are too many."""
        s, m = self.svc, self.get()
        if m is None:
            return 0
        new = np.setdiff1d(self.items(), m["rows"])
        if not len(new) or len(new) > max(50, LATER * len(m["rows"])):
            return len(new)
        s.near.update()
        Z = s.near.of(new)
        new, Z = new[Z.any(1)], Z[Z.any(1)]
        O = s.near.of(m["rows"])
        best = np.concatenate([np.argmax(Z[a:a + 1024] @ O.T, 1) for a in range(0, len(new), 1024)]) if len(new) else np.zeros(0, int)
        edge = 6                                                            # room at the border
        G = m["G"] + 2 * edge
        x, y = m["x"].astype(int) + edge, m["y"].astype(int) + edge
        used = np.ones((G + 2, G + 2), bool)
        used[1:-1, 1:-1] = False
        used[y + 1, x + 1] = True
        px, py = [], []
        for j in best:
            cx, cy = x[j], y[j]
            for r in range(1, G):
                a, b, c, d = max(0, cy - r), min(G, cy + r + 1), max(0, cx - r), min(G, cx + r + 1)
                free = np.argwhere(~used[a + 1:b + 1, c + 1:d + 1])
                if len(free):
                    q = free[np.argmin(((free + [a - cy, c - cx]) ** 2).sum(1))]
                    break
            px.append(c + q[1])
            py.append(a + q[0])
            used[py[-1] + 1, px[-1] + 1] = True
        if len(new):
            x, y = np.concatenate([x, px]), np.concatenate([y, py])
            x, y = x - x.min(), y - y.min()
            m = {"rows": np.concatenate([m["rows"], new]).astype(np.int32), "x": x.astype(np.uint16), "y": y.astype(np.uint16), "G": int(max(x.max(), y.max())) + 1, "at": m["at"]}
            self._write(m)
            self._keep("", m)
        return 0

    # -------------------------------------------------------- filters and colors
    def having(self, tid):
        """Items that have this tag in Stash."""
        s, t = self.svc, self.svc.brain.tags[tid]
        m = np.zeros(s.brain.n, bool)
        if t.has is not None:
            m[:] = t.has[:len(m)]
        else:
            r = np.array([r for (r,) in s.store.q("SELECT row FROM item_tags WHERE tag=?", (tid,))], int)
            m[r[r < len(m)]] = True
        return m

    def member(self, what, how="any"):
        """Items with this tag or performer. how: any (in Stash, or the AI is sure), has (in Stash), ai (sure, but not in Stash yet), no (neither)."""
        s, b = self.svc, self.svc.brain
        if "perf" in what:
            has, ai = np.zeros(b.n, bool), np.zeros(b.n, bool)
            r = np.array([r for (r,) in s.store.q("SELECT row FROM item_perfs WHERE perf=?", (int(what["perf"]),))], int)
            has[r[r < b.n]] = True
            if int(what["perf"]) in s.people.info:
                ai = (s.pp(int(what["perf"]))[0] >= SURE * FULL) & ~has
        else:
            t = b.tags[int(what["tag"])]
            has = self.having(t.id)
            ai = np.zeros(len(has), bool) if t.P is None else (t.P[:len(has)] >= SURE * FULL) & (t.ans[:len(has)] >= 0) & ~has
        return {"has": has, "ai": ai, "no": ~has & ~ai}.get(how, has | ai)

    def mask(self, q, only=None):
        b = self.svc.brain
        m = ~b.gone[:b.n] & ~b.skip[:b.n]
        if q.get("kind") is not None:
            m &= b.kind[:b.n] == int(q["kind"])
        for w in [{"tag": t} for t in q.get("tags") or ()] + [{"perf": p} for p in q.get("perfs") or ()]:
            a = self.member(w, q.get("how") or "any")
            m[:len(a)] &= a[:len(m)]
        return b.both(m, only)

    def paint(self, q, only=None):
        """One byte per item of the map (see PLAIN), and how many there are of each color."""
        s, b, m = self.svc, self.svc.brain, self.get(q.get("map"))
        if m is None:
            return {"n": 0, "colors": []}, b""
        rows, c = m["rows"], q.get("color") or {}
        by, v = c.get("by"), np.full(b.n, PLAIN, np.uint8)
        if by == "tag" and int(c["id"]) in b.tags:
            t = b.tags[int(c["id"])]
            if t.P is not None:
                v[:] = SCALE + np.where(t.ans[:b.n] < 0, 0, np.round(t.P[:b.n] / (FULL / 100))).astype(np.uint8)
            v[self.having(t.id)] = MARK
        elif by == "perfs":
            for k, p in reversed(list(enumerate(c.get("ids", ())[:3]))):
                v[self.member({"perf": p})] = MARK + k
        elif by == "tagged":
            v[:] = MARK + 1
            r = np.array([r for (r,) in s.store.q("SELECT DISTINCT row FROM item_tags")], int)
            v[r[r < b.n]] = MARK
        elif by == "kind":
            v[:] = MARK + (b.kind[:b.n] == 1)
        v = np.where(self.mask(q, only), v, 0)[rows]
        return {"n": int((v > 0).sum()), "all": len(rows), "v": self.sign(m), "sure": int(((v >= SCALE + 60) & (v < MARK)).sum()), "colors": [int((v == MARK + k).sum()) for k in range(3)]}, v.tobytes()

    def labels(self, m):
        """Names for areas, for three distances: [[text, "tag" or "perf", id, column, row, items], ...] each."""
        s, b = self.svc, self.svc.brain
        if m.get("named", (0, -1))[1] == b.version or time.time() - m.get("named", (0, -1))[0] < 300:
            return m["labels"]
        rows, names = m["rows"], []
        for t in b.on_tags():
            at = np.flatnonzero(t.has[rows] | (t.P[rows] >= SURE * FULL) & (t.ans[rows] >= 0))
            if len(at) >= 8:
                names.append(((t.name, "tag", t.id), at))
        with s.people.lock:
            who = {}
            for k, r in enumerate(rows.tolist()):
                for p in s.people.has.get(r, ()):
                    who.setdefault(p, []).append(k)
            names += [((s.people.info[p]["name"], "perf", p), np.array(at)) for p, at in who.items() if len(at) >= 8 and s.people.asks(p)]
        small = 15 if len(rows) > 3000 else 5
        m["labels"] = [[[*w, round(x, 1), round(y, 1), n] for w, x, y, n in territories(m["x"], m["y"], m["G"], names, L, few=small)][:300] for L in (10, 24, 56) if L <= m["G"]]
        m["named"] = time.time(), b.version
        return m["labels"]

    # ------------------------------------------------------------ small pictures
    async def _picture(self, row, gate):
        b, st = self.svc.brain, self.svc.stash
        async with gate:
            try:
                return row, await st.fetch("/%s/%d/%s" % (("scene", int(b.id[row]), "screenshot") if b.kind[row] else ("image", int(b.id[row]), "thumbnail")))
            except Exception:  # noqa: BLE001     one missing picture must not empty the whole tile
                return row, None

    def _compose(self, cells, pics, px):
        out = Image.new("RGB", (SIDE * px, SIDE * px), BACK)
        for (r, c), row in cells:
            try:
                data = pics.get(row)
                if not data:                                               # empty thumbnail in Stash: the original
                    if self.svc.brain.kind[row]:
                        continue
                    data = open(self.svc.store.one("SELECT path FROM items WHERE row=?", (row,))[0], "rb").read()
                im = Image.open(io.BytesIO(data))
                im.draft("RGB", (px * 2, px * 2))
                im = ImageOps.exif_transpose(im).convert("RGB")
                out.paste(ImageOps.fit(im, (px - 2, px - 2), Image.BILINEAR, centering=(0.5, 0.3)), (c * px + 1, r * px + 1))
            except Exception:  # noqa: BLE001
                continue
        f = io.BytesIO()
        out.save(f, "JPEG", quality=80)
        return f.getvalue()

    async def tile(self, key, px, tx, ty):
        m, b = self.get(key), self.svc.brain
        if m is None or px not in SIZES or not (0 <= tx <= m["G"] // SIDE and 0 <= ty <= m["G"] // SIDE):
            raise ValueError("no such tile")
        g = m["grid"][ty * SIDE:(ty + 1) * SIDE, tx * SIDE:(tx + 1) * SIDE]
        cells = [((int(r), int(c)), int(m["rows"][g[r, c]])) for r, c in zip(*np.nonzero(g >= 0))]
        see = await self.svc.fast(self.svc.persons.visible, np.array([r for _, r in cells], np.int64))
        cells = [c for c, ok in zip(cells, see) if ok]
        name = (m["v"], px, tx, ty, tuple(r for _, r in cells))                   # one that has become private is not in the next one
        if name not in self.tiles:
            async with self.gate:
                if name not in self.tiles:
                    gate = asyncio.Semaphore(6)
                    pics = dict(await asyncio.gather(*(self._picture(r, gate) for _, r in cells)))
                    self.tiles[name] = await asyncio.to_thread(self._compose, cells, pics, px)
                    self.weight += len(self.tiles[name])
            while self.weight > CACHE:
                self.weight -= len(self.tiles.popitem(last=False)[1])
        self.tiles.move_to_end(name)
        return self.tiles[name]

    # ----------------------------------------------------------- for the page
    async def do_tile(self, q, only):
        """8 x 8 cells with their pictures as one JPEG."""
        return await self.tile(q.get("m"), int(q["s"]), int(q["x"]), int(q["y"]))

    @staticmethod
    def _pack(head, *parts):
        h = json.dumps(head).encode()
        h += b" " * (-len(h) % 4)
        return struct.pack("<I", len(h)) + h + b"".join(parts)

    async def do_map(self, q, only):
        """The map: header as JSON, then all columns, then all rows (16 bits each)."""
        s, key = self.svc, str(q.get("map") or "")
        missing = 0 if key or self.work.busy else await s.long(self.settle)
        m = self.get(key)
        if not key and not self.work.busy and (m is None or missing > 0.5 * len(m["rows"])) and len(self.items()) >= 2 and not (self.work.now or {}).get("error"):
            self.work.start(lambda: s.long(self.build, self.items()))
        if m is None:
            return self._pack({"n": 0, "work": self.work.now, "gone": bool(key)})
        lab = await s.long(self.labels, m) if not self.work.busy else m.get("labels") or []
        return self._pack({"n": len(m["rows"]), "G": m["G"], "v": self.sign(m), "at": m["at"], "labels": lab, "missing": missing, "work": self.work.now, "side": SIDE, "sizes": SIZES}, m["x"].tobytes(), m["y"].tobytes())

    async def do_paint(self, q, only):
        head, v = await self.svc.fast(self.paint, q, only)
        return self._pack(head, v)

    async def do_state(self, q, only):
        return {"work": self.work.now}

    async def do_build(self, q, only):
        """Arrange everything anew, or (part) only what matches the filters: a map of its own."""
        s = self.svc
        if self.work.busy:
            raise ValueError("still arranging")
        if not q.get("part"):
            self.work.start(lambda: s.long(self.build, self.items()))
            return {"map": "", "work": self.work.now}
        rows = np.flatnonzero(await s.fast(self.mask, q, only))
        rows = np.intersect1d(rows, self.items())
        if len(rows) < 5:
            raise ValueError("too few of these have been scanned")
        key = hashlib.sha1(json.dumps([rows.tolist()]).encode()).hexdigest()[:12]
        if key not in self.maps:
            self.work.start(lambda: s.long(self.build, rows, key))
        return {"map": key, "n": len(rows), "work": self.work.now}

    async def do_item(self, q, only):
        """What is in this cell?"""
        s, b, m, x, y = self.svc, self.svc.brain, self.get(q.get("map")), int(q["x"]), int(q["y"])
        k = -1 if m is None or not (0 <= x < m["G"] and 0 <= y < m["G"]) else int(m["grid"][y, x])
        if k < 0 or not (await s.fast(s.persons.visible, m["rows"][k:k + 1].astype(np.int64)))[0]:
            return {"item": None}
        r = int(m["rows"][k])

        def look():
            has = [n for (n,) in s.store.q("SELECT t.name FROM item_tags i JOIN tags t ON t.id=i.tag WHERE i.row=? ORDER BY t.name LIMIT 12", (r,))]
            ai = sorted(((float(t.P[r]) / FULL, t.name) for t in b.on_tags() if not t.has[r] and t.ans[r] == 0 and t.P[r] >= SURE * FULL), reverse=True)[:6]
            return dict(b.item(r), row=r, tags=has, ai=[{"name": n, "p": round(100 * p)} for p, n in ai], who=[w["name"] for w in s.people.faces(r, 1)["has"]])
        return {"item": await s.fast(look)}

    async def do_pick(self, q, only):
        """Everything within a line drawn on the map (poly: [[column, row], ...]; without: everything that is shown)."""
        s, b, m = self.svc, self.svc.brain, self.get(q.get("map"))
        if m is None:
            raise ValueError("this map does not exist any more")

        def pick():
            k = self.mask(q, only)[m["rows"]]
            if q.get("poly"):
                P = np.asarray(q["poly"], float)[:2000]
                x, y = m["x"] + 0.5, m["y"] + 0.5
                i = np.flatnonzero(k & (x >= P[:, 0].min()) & (x <= P[:, 0].max()) & (y >= P[:, 1].min()) & (y <= P[:, 1].max()))
                i = i[inside(x[i], y[i], P)]
            else:
                i = np.flatnonzero(k)
            self.picked = r = m["rows"][i].astype(int)
            show = np.random.default_rng(len(r)).permutation(len(r))[:24]
            c = common(s, r if len(r) <= 20000 else r[np.random.default_rng(1).choice(len(r), 20000, replace=False)], 14)
            return dict(c, n=len(r), stacks=len(np.unique(b.stack[r])), show=[dict(b.item(j), row=int(j)) for j in r[np.sort(show)]])
        r = await s.fast(pick)
        s.filters.sets.pop("=map", None)
        return r

    def ids(self):
        """For the quick filter "the selection on the map": {kind: ids}."""
        b, r = self.svc.brain, self.picked
        return {k: {int(i) for i in b.id[r[b.kind[r] == k]]} for k in (0, 1)}

    async def do_tag(self, q, only):
        """Give everything in the selection these tags and this name. First call: how many do not have it yet."""
        s, b = self.svc, self.svc.brain
        tags, perf = [int(t) for t in q.get("tags") or ()], q.get("perf") or None
        if any(t not in b.tags or b.tags[t].P is None for t in tags) or perf and perf not in s.people.info or not (tags or perf):
            raise ValueError("choose a tag that is switched on, or a performer")
        r = self.picked[s.persons.visible(self.picked)]
        need = np.zeros(len(r), bool)
        for t in tags:
            need |= ~b.tags[t].has[r]
        if perf:
            need |= np.array([perf not in s.people.has.get(int(i), ()) for i in r], bool)
        rows = [int(i) for i in r[need]]
        name = " + ".join([b.tags[t].name for t in tags] + ([s.people.info[perf]["name"]] if perf else []))
        if not q.get("go"):
            return {"count": len(rows), "of": len(r), "name": name, "pace": s.pace}
        if q["go"] != len(rows):
            raise ValueError("the number has changed meanwhile, please look again")
        return s.start_job("rest", len(rows), lambda job: s.accept(job, tags, perf, rows, name))
