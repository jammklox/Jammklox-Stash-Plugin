"""The People tab: persons nobody has named yet, the most frequent first, and performers the AI cannot recognize yet."""

import asyncio
import io
import json

import numpy as np
from PIL import Image, ImageOps

from .people import SAME, similar

MAYBE = 0.36                 # a little less alike: shown below the others, not ticked
MOST = 400                   # tiles for one person at once
CLEAR = 0.4                  # faces of one performer more alike than this support each other


class Persons:
    def __init__(self, svc):
        self.svc = svc

    # ---------------------------------------------------------------- helpers
    def visible(self, rows, only=None):
        b = self.svc.brain
        with b.lock:
            m = ~b.gone[rows] & ~b.skip[rows]
        for x in (only, self.svc.shown()):
            if x is not None:
                m &= np.append(x, False)[np.minimum(rows, len(x))]
        return m

    def _tiles(self, idx):
        """Data for the page about these faces: {place in the arrays: {...}}."""
        p, b, q = self.svc.people, self.svc.brain, {}
        ids = [int(i) for i in p.fid[idx]]
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            q.update({k: (json.loads(bx), t) for k, bx, t in self.svc.store.q("SELECT id, box, t FROM faces WHERE id IN (%s)" % ",".join("?" * len(part)), part)})
        return {int(j): dict(b.item(int(p.row[j])), row=int(p.row[j]), face=i, box=q.get(i, ([0, 0, 1, 1], 0))[0], t=q.get(i, (0, 0))[1]) for j, i in zip(idx, ids)}

    def _names(self, v, n=3, least=1.0):
        """Performers a face looks like."""
        p = self.svc.people
        with p.lock:
            bk = p.book
            if not len(bk[0]):
                return []
            s = similar(v[None], bk)
            o = np.argsort(-s[0])[:n]
            pr = p.prob(s[0][o][None])[0]
            return [{"id": int(bk[0][i]), "name": p.info[int(bk[0][i])]["name"], "p": round(100 * float(q), 1)} for i, q in zip(o, pr) if p.asks(int(bk[0][i])) and 100 * q >= least]

    # -------------------------------------------------- what performers look like
    def _typical(self, pid):
        """The place of a scanned face that shows this performer well, or None."""
        p, b = self.svc.people, self.svc.brain
        own = np.flatnonzero(p.perf[:p.F] == pid)                      # confirmed by the user
        if len(own):
            like = p.emb[own].astype(np.float32).sum(0)
            like = like / (np.linalg.norm(like) + 1e-9)
            idx, s = own, p.emb[own].astype(np.float32) @ like
        else:                                                          # alone in an item with her name, and like the other references
            R = p.refs.get(pid)
            idx = np.array([j for j in p.keys.get(pid, (0, (), ()))[2] if j < p.F and pid in p.has.get(int(p.row[j]), ())], np.int64)
            if R is None or not len(idx):
                return None
            s = (p.emb[idx].astype(np.float32) @ R.T).max(1)
            idx, s = idx[s >= SAME], s[s >= SAME]
        ok = self.visible(p.row[idx])
        idx, s = idx[ok], s[ok]
        if not len(idx):
            return None
        still = np.where(b.kind[p.row[idx]] == 0, 1.0, 0.3)            # a frame of a scene has to be cut out first
        return int(idx[np.argmax(np.clip(s - 0.3, 0.01, None) * np.clip(p.px[idx], 20, 200) * still)])

    def looks(self, ids):
        """A face for each performer: {id: {img, box}} from the profile picture, or a scanned face (as in _tiles).
        {img} alone: a picture without a known face. Private performers and those without any picture are missing."""
        p, out, at = self.svc.people, {}, {}
        box = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            box.update(self.svc.store.q("SELECT id, ref_box FROM perfs WHERE ref_img=img AND id IN (%s)" % ",".join("?" * len(part)), part))
        with p.lock:
            for i in ids:
                v = p.info.get(i)
                if not v or v["private"]:
                    continue
                b = json.loads(box.get(i) or "[]")
                j = None if v["img"] and b else self._typical(i)
                if j is not None:
                    at[i] = j
                elif v["img"]:
                    out[i] = {"img": v["img"], "box": b} if b else {"img": v["img"]}
        tiles = self._tiles(np.array(list(at.values()), np.int64)) if at else {}
        out.update({i: tiles[j] for i, j in at.items()})
        return out

    async def do_looks(self, q, only):
        return {"looks": await self.svc.fast(self.looks, [int(i) for i in (q.get("ids") or ())[:500]])}

    # -------------------------------------------------------- unknown persons
    def table(self, least=2, skip=0, n=60, hidden=False, only=None):
        """The unknown persons. hidden: those marked as not interesting."""
        p = self.svc.people
        with p.lock:
            F, G = p.F, p.G
            gid, perf, row, px, un = p.gid[:F].copy(), p.perf[:F].copy(), p.row[:F].copy(), p.px[:F].copy(), p.cluster[:F] > 0
        off = np.zeros(G + 1, bool)                                    # the last place: no person
        off[gid[(perf == -1) & (gid >= 0)]] = True
        m = (gid >= 0) & (off[gid] & (un | (perf == -1)) if hidden else un & ~off[gid]) & self.visible(row, only)
        size = np.bincount(gid[m], minlength=G + 1)
        order = np.argsort(-size, kind="stable")
        order = order[size[order] >= max(1, least)]
        out, best = [], []
        at = np.flatnonzero(m)
        at = at[np.argsort(gid[at], kind="stable")]
        cut = np.searchsorted(gid[at], order[skip:skip + n]), np.searchsorted(gid[at], order[skip:skip + n], "right")
        for g, a, z in zip(order[skip:skip + n], *cut):
            idx = at[a:z][:400]
            X = p.emb[idx].astype(np.float32)
            c = X.sum(0) / (np.linalg.norm(X.sum(0)) + 1e-9)
            j = int(idx[np.argmax(np.clip(X @ c - 0.3, 0.01, None) * np.clip(px[idx], 20, 200))])       # typical and large
            best.append(j)
            out.append((j, int(size[g]), self._names(c, 1, 8)))
        tiles = self._tiles(np.array(best, np.int64)) if best else {}
        return {"list": [dict(tiles[j], n=k, guess=g) for j, k, g in out], "total": int(len(order)), "faces": int(size[order].sum()), "hidden": int(off.sum()), "sorting": bool(p.dirty)}

    def _like(self, j0):
        """Everybody without a name who looks like this face: (places, similarity), the most similar first."""
        p = self.svc.people
        with p.lock:
            F, g = p.F, int(p.gid[j0])
            free = np.flatnonzero((p.cluster[:F] > 0) | (p.gid[:F] == g) & (p.perf[:F] == -1) if g >= 0 else p.cluster[:F] > 0)
            c = p.sums[g] / p.size[g] if g >= 0 and p.size[g] > 0.5 else p.emb[j0].astype(np.float32)
        free = np.union1d(free, [j0])
        free = free[self.visible(p.row[free]) | (free == j0)]
        for _ in range(2):                                             # the second time with the centre of those that were found
            s = np.concatenate([p.emb[free[i:i + 20000]].astype(np.float32) @ c for i in range(0, len(free), 20000)])
            X = p.emb[free[s >= SAME]].astype(np.float32)
            if not len(X):
                break
            c = X.sum(0) / (np.linalg.norm(X.sum(0)) + 1e-9)
        o = np.argsort(-s, kind="stable")
        return free[o], s[o], c

    def one(self, fid):
        """One person: a tile per picture (near copies together), and below those who are perhaps the same."""
        p, b = self.svc.people, self.svc.brain
        with p.lock:
            j0 = np.flatnonzero(p.fid == fid)
        if not len(j0):
            raise ValueError("this face no longer exists")
        j, s, c = self._like(int(j0[0]))
        j, s = j[s >= MAYBE], s[s >= MAYBE]
        with b.lock:
            st = b.stack[p.row[j]]
        _, first = np.unique(st, return_index=True)                    # the most similar face stands for its near copies
        first = np.sort(first)
        same = first[s[first] >= SAME][:MOST]
        maybe = first[s[first] < SAME][:80]
        total = int((s[first] >= SAME).sum())
        show = np.concatenate([same, maybe]).astype(np.int64)
        tiles = self._tiles(j[show]) if len(show) else {}
        out = [dict(tiles[int(j[i])], faces=[int(f) for f in p.fid[j[st == st[i]]]], sure=bool(s[i] >= SAME), s=round(float(s[i]), 2)) for i in show]
        best = max(out, key=lambda x: (x["s"] - 0.3) * min(300, float(p.px[np.flatnonzero(p.fid == x["face"])[0]])) if x["sure"] else -1, default=None)
        return {"list": out, "total": total, "pictures": int((s >= SAME).sum()), "guess": self._names(c, 4), "best": best and best["face"],
                "hidden": bool((p.perf[j0] == -1).any())}

    def hide(self, fid, on):
        """ "Not interesting": this person is not listed any more."""
        p = self.svc.people
        with p.lock:
            j0 = np.flatnonzero(p.fid == fid)
            g = int(p.gid[j0[0]]) if len(j0) else -1
            if g < 0:
                raise ValueError("this face no longer exists")
            j = np.flatnonzero((p.gid == g) & ((p.perf == 0) & (p.cluster > 0) if on else p.perf == -1))
        with self.svc.store:
            self.svc.store.db.executemany("UPDATE faces SET perf=? WHERE id=?", [(-1 if on else None, int(i)) for i in p.fid[j]])
        with p.lock:
            p.perf[j] = -1 if on else 0
            p.cluster[j] = 0 if on else len(j)
        return {"faces": len(j)}

    # ------------------------------------------------ performers without a face
    def _by_perf(self):
        """Performer -> items that have only this performer."""
        out, p = {}, self.svc.people
        with p.lock:
            for r, ps in p.has.items():
                if len(ps) == 1:
                    out.setdefault(next(iter(ps)), []).append(r)
        return out

    def unseen(self):
        """Performers nobody has shown us a face of, or without a picture in Stash: [(id, can be recognized)]."""
        p = self.svc.people
        with p.lock:
            seen = set(p.refs) | set(np.unique(p.perf[:p.F]).tolist())      # also those whose face was confirmed a moment ago
            return [(i, i in seen) for i, v in p.info.items() if p.asks(i) and (i not in seen or not v["img"])]

    def faceless(self, skip=0, n=20):
        """These performers, those with the most pictures first, and faces from their own pictures that could show them."""
        p, rows = self.svc.people, self._by_perf()
        with p.lock:
            lst = sorted(self.unseen(), key=lambda x: (-p.info[x[0]]["used"], p.info[x[0]]["name"].lower()))
        found, show = [], []
        for pid, known in lst:
            rs = rows.get(pid, [])
            with p.lock:
                idx = np.array([j for r in rs for j in p.by_row.get(r, ()) if p.perf[j] in (0, pid)], np.int64)
            if len(idx):
                idx = idx[self.visible(p.row[idx])]
            if len(idx) > 300:
                idx = idx[np.linspace(0, len(idx) - 1, 300).astype(int)]
            pick, sure = [], False
            if len(idx):
                X = p.emb[idx].astype(np.float32)
                S = X @ X.T
                k = int(np.argmax((S >= CLEAR).sum(1)))                 # the one most others look like
                sure = len(idx) >= 3 and float((S[k] >= CLEAR).mean()) >= 0.5
                near = np.argsort(-(np.clip(S[k], 0.05, None) * np.clip(p.px[idx], 20, 200)), kind="stable")
                pick, seen = [], set()
                for i in near:
                    st = int(self.svc.brain.stack[p.row[idx[i]]])
                    if st not in seen and len(pick) < 8:
                        seen.add(st)
                        pick.append(int(idx[i]))
            show.append((pid, known, len(rs), pick, sure))
        show.sort(key=lambda x: not len(x[3]))                          # those with something to choose from first, otherwise as before
        with self.svc.brain.lock:
            scanned = self.svc.brain.fc
            for pid, known, own, pick, sure in show[skip:skip + n]:
                found.append({"id": pid, "name": p.info[pid]["name"], "used": p.info[pid]["used"], "img": p.info[pid]["img"], "known": known, "sure": sure, "pick": pick,
                              "scanned": int((scanned[rows.get(pid, [])] > 0).sum()) if own else 0})
        tiles = self._tiles(np.array([j for x in found for j in x["pick"]], np.int64)) if any(x["pick"] for x in found) else {}
        for x in found:
            x["faces"] = [tiles[j] for j in x.pop("pick")]
        return {"list": found, "total": len(show), "ready": sum(1 for x in show if len(x[3])), "all": len(p.info), "sorting": bool(p.dirty)}

    def waiting(self):
        """Items of these performers that have not been scanned: for the quick filter."""
        b, out = self.svc.brain, {0: set(), 1: set()}
        for pid in [i for i, known in self.unseen() if not known]:
            for (r,) in self.svc.store.q("SELECT row FROM item_perfs WHERE perf=?", (pid,)):
                if not b.gone[r]:
                    out[int(b.kind[r])].add(int(b.id[r]))
        return out

    async def portrait(self, fid, high=900):
        """A face and what is around it, cut from the original, in the shape of Stash's performer cards (2:3)."""
        s = self.svc
        r = s.store.one("SELECT row, box, t FROM faces WHERE id=?", (int(fid),))
        if not r:
            raise ValueError("this face no longer exists")
        row, box, t = r[0], json.loads(r[1]), r[2]

        def original():
            with Image.open(s.store.one("SELECT path FROM items WHERE row=?", (row,))[0]) as im:
                im.seek(0)
                return ImageOps.exif_transpose(im).convert("RGB")
        if s.brain.kind[row] == 1:
            im = await asyncio.to_thread(s.still, row, t, 4000)
        else:
            try:
                im = await s.fast(original)
            except Exception:  # noqa: BLE001  - a format that Pillow cannot read: then Stash's preview
                im = Image.open(io.BytesIO(await s.stash.fetch("/image/%d/thumbnail" % s.brain.id[row]) or b"")).convert("RGB")
        W, H = im.size
        fw, fh, cx, cy = (box[2] - box[0]) * W, (box[3] - box[1]) * H, (box[0] + box[2]) / 2 * W, (box[1] + box[3]) / 2 * H
        h = min(H, 1.5 * W, max(3.2 * fh, 4 * fw))
        w, x, y = h / 1.5, 0, 0
        x, y = min(max(0, cx - w / 2), W - w), min(max(0, cy - 0.4 * h), H - h)
        im = im.crop((int(x), int(y), int(x + w), int(y + h)))
        if im.height > high:
            im = im.resize((int(high / 1.5), high), Image.LANCZOS)
        o = io.BytesIO()
        im.save(o, "JPEG", quality=90)
        return o.getvalue()

    # ------------------------------------------------------------ for the page
    async def do_table(self, q, only):
        return await self.svc.fast(self.table, int(q.get("least") or 2), int(q.get("skip") or 0), min(200, int(q.get("n") or 60)), bool(q.get("hidden")), only)

    async def do_one(self, q, only):
        return await self.svc.fast(self.one, int(q["face"]))

    async def do_hide(self, q, only):
        return await self.svc.write(self.hide, int(q["face"]), bool(q.get("on", True)))

    async def do_name(self, q, only):
        """yes, no: faces that are this person or not. perf: a performer from Stash, or name: a new one. picture: the face for her profile."""
        s, p, make, pid = self.svc, self.svc.people, [], q.get("perf")
        yes, no = [int(i) for i in q.get("yes") or ()], [int(i) for i in q.get("no") or ()]
        if not yes:
            raise ValueError("tick at least one picture")
        jpeg = await self.portrait(q["picture"]) if q.get("picture") else None
        if pid:
            pid = int(pid)
            if jpeg and not p.info[pid]["img"]:
                make.append({"type": "picture", "perf": pid, "jpeg": jpeg})
        else:
            name = " ".join(str(q.get("name") or "").split())
            if not name:
                raise ValueError("type a name")
            if any(v["name"].lower() == name.lower() for v in p.info.values()):
                raise ValueError("%s is already in Stash, please choose it from the list" % name)
            make.append({"type": "performer", "name": name, "jpeg": jpeg})
        votes = []
        for lst, ok in ((yes, True), (no, False)):
            for i in range(0, len(lst), 500):
                part = lst[i:i + 500]
                votes += [{"rows": [r], "perf": pid or "new", "face": f, "yes": ok} for f, r in s.store.q("SELECT id, row FROM faces WHERE id IN (%s) ORDER BY id" % ",".join("?" * len(part)), part)]
        name = p.info[pid]["name"] if pid else make[0]["name"]
        n = len({v["rows"][0] for v in votes if v["yes"]})
        r = await s.decide("person", votes, (), "%s: %d pictures named at once%s" % (name, n, "" if pid else ", new performer"), make=make)
        r.update(perf={"id": pid or next(x["id"] for x in r["made"] if x["type"] == "performer"), "name": name}, named=n)
        return r

    async def do_faceless(self, q, only):
        return await self.svc.fast(self.faceless, int(q.get("skip") or 0), min(100, int(q.get("n") or 20)))

    async def do_faces(self, q, only):
        """list: [{perf, face}]: this is what they look like. picture: "empty" = also as profile picture where Stash has none, "always", "no"."""
        s, p, votes, make = self.svc, self.svc.people, [], []
        how = q.get("picture") or "empty"
        for x in q["list"]:
            pid, f = int(x["perf"]), int(x["face"])
            row = s.store.one("SELECT row FROM faces WHERE id=?", (f,))
            if not row:
                raise ValueError("this face no longer exists")
            votes.append({"rows": [row[0]], "perf": pid, "face": f, "yes": True})
            if how == "always" or how == "empty" and not p.info[pid]["img"]:
                make.append({"type": "picture", "perf": pid, "jpeg": await self.portrait(f)})
        names = [p.info[int(x["perf"])]["name"] for x in q["list"]]
        return await s.decide("face", votes, (), "face of %s" % (names[0] if len(names) == 1 else "%d performers" % len(names)), make=make)


