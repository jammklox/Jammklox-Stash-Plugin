"""Who is it? Faces found by the scanner are compared with pictures of the performers in Stash.

References of a performer: the profile picture, faces the user confirmed, and faces from items that
Stash already lists under exactly this performer. Items left out on purpose (private people) have no
faces here, and performers who appear in them are never suggested.

With 250,000 faces a full comparison takes half a minute. So only what changed is compared again, the
result is kept for the next start, and nothing long happens while the lock is held: pages never wait.
load, add, rebuild and group_unknown run in one background thread, answer and forget may run beside it.
"""

import json
import logging
import os
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import learn as L

log = logging.getLogger("tag-review")
FULL = 60000
TOP = 8                      # candidates kept per face
SLOPE, HALF = 26.0, 0.25     # similarity -> probability before there are answers (measured: 0.35 is almost always right)
SAME = 0.45                  # two unknown faces this alike are the same person
REFS = 6                     # references kept per performer
PART = 8000                  # faces compared at once
FIELDS = (("fid", np.int64, (), 0), ("row", np.int64, (), 0), ("perf", np.int64, (), 0), ("px", np.float32, (), 0), ("emb", np.float16, (512,), 0),
          ("top", np.int64, (TOP,), 0), ("sim", np.float32, (TOP,), -1),
          ("gid", np.int32, (), -1), ("cluster", np.int32, (), 0))        # number of the unknown person, how often it was seen


def spread(fn, parts):
    if len(parts) < 3:
        return [fn(i) for i in parts]
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(fn, parts))


def best(S, k):
    """The k highest values per row: (their columns, the values), highest first."""
    o = np.argpartition(S, S.shape[1] - k, axis=1)[:, -k:]
    v = np.take_along_axis(S, o, 1)
    s = np.argsort(-v, axis=1)
    return np.take_along_axis(o, s, 1), np.take_along_axis(v, s, 1)


def book(refs):
    """All references in one matrix: (performers, where each one starts, vectors)."""
    ps = sorted(refs)
    at = np.cumsum([0] + [len(refs[p]) for p in ps])[:-1]
    return np.array(ps, np.int64), at.astype(np.int64), np.concatenate([refs[p] for p in ps]) if ps else np.zeros((0, 512), np.float32)


def similar(E, bk):
    """Similarity of faces to performers (their best reference counts): faces x performers."""
    return np.maximum.reduceat(E.astype(np.float32) @ bk[2].T, bk[1], axis=1)


GENDERS = {"female": ("FEMALE",), "male": ("MALE",), "trans": ("TRANSGENDER_FEMALE", "TRANSGENDER_MALE"), "other": ("INTERSEX", "NON_BINARY"), "none": ("",)}     # as set in Stash; none: nothing is set


def gender(g):
    return next((k for k, v in GENDERS.items() if (g or "") in v), "other")


class People:
    def __init__(self, store, brain, path=None):
        self.store, self.brain, self.path, self.lock = store, brain, path, threading.RLock()
        self.info = {}                                     # performer id -> {name, aliases, gender, private, used}
        self.mute = set()                                  # kinds of GENDERS that are never asked about
        self._open = (0.0, {})
        self._empty()

    def _empty(self):
        self.F, self._all = 0, None
        self._room(0)
        self.done = 0                                      # faces before this one are compared with all references
        self.refs, self.keys, self.book = {}, {}, book({})  # performer -> reference vectors, and what they were made of
        self.G, self.sums, self.size = 0, np.zeros((0, 512), np.float32), np.ones(0, np.float32)   # unknown persons
        self.by_row = defaultdict(list)
        self.has = defaultdict(set)                        # row -> performers in Stash
        self.deny = defaultdict(set)                       # performer -> rows ("no, that is not her")
        self.said = defaultdict(set)                       # performer -> rows ("yes, that is her")
        self.a, self.b = 1.0, 0.0
        self.dirty = False

    def _room(self, n):
        """Arrays with space to grow; the attributes show the part in use."""
        if self._all is None or n > len(self._all["fid"]):
            cap, new = max(n + 1000, int(n * 1.3)), {}
            for k, dt, shape, fill in FIELDS:
                new[k] = np.full((cap, *shape), fill, dt)
                if self.F:
                    new[k][:self.F] = self._all[k][:self.F]
            self._all = new
        for k, *_ in FIELDS:
            setattr(self, k, self._all[k][:n])
        self.F = n

    # ---------------------------------------------------------------- loading
    def load(self):
        self.load_names()
        has, f, ans = (self.store.q(s) for s in ("SELECT row, perf FROM item_perfs", "SELECT id, row, perf, emb, px FROM faces ORDER BY id",
                                                 "SELECT row, perf, yes FROM person_answers ORDER BY id"))
        with self.lock:
            old = self._state() if self.F else self._read()
            self._empty()
            for r, p in has:
                self.has[r].add(p)
            self._grow(f)
            if old:
                self._restore(old)
            for r, p, y in ans:
                (self.deny[p].discard if y else self.deny[p].add)(r)
                (self.said[p].add if y else self.said[p].discard)(r)
        self.rebuild()
        self.group_unknown()

    def load_names(self):
        private = {i for i, v in self.info.items() if v["private"]}
        self.info = {i: {"name": n, "aliases": [a for a in (al or "").split("\n") if a], "gender": g, "private": bool(pr), "used": u, "img": img or "",
                         "mute": gender(g) in self.mute}
                     for i, n, al, g, pr, u, img in self.store.q("SELECT id, name, aliases, gender, private, used, img FROM perfs WHERE gone=0")}
        if private != {i for i, v in self.info.items() if v["private"]}:
            self.dirty = True

    def asks(self, perf):
        """May this performer be suggested, listed and asked about?"""
        v = self.info.get(perf)
        return bool(v) and not v["private"] and not v.get("mute")

    def silent(self, j, p):
        """This face (place j, best probability p) belongs to somebody who is never asked about, so the face is not shown either."""
        who, row = int(self.perf[j]), int(self.row[j])
        if who > 0:
            return self.info.get(who, {}).get("mute", False)
        who = int(self.top[j][0])
        return p >= 0.5 and self.info.get(who, {}).get("mute", False) and row not in self.deny.get(who, ())

    def drop(self, rows):
        """These items are left out from now on: nothing remains of the faces in them."""
        with self.lock:
            idx = np.array([j for r in rows for j in self.by_row.pop(r, ())], np.int64)
            if len(idx):
                groups = np.unique(self.gid[idx])
                self.perf[idx], self.top[idx], self.sim[idx], self.gid[idx], self.cluster[idx], self.emb[idx] = -1, 0, -1, -1, 0, 0
                for g in groups[groups >= 0]:
                    self.sums[g] = self.emb[self.gid == g].astype(np.float32).sum(0)
                    self.size[g] = np.linalg.norm(self.sums[g]) + 1e-6
                self.dirty = True

    def _state(self):
        n = self.done
        return dict({k: getattr(self, k)[:n].copy() for k in ("fid", "top", "sim", "gid")}, ps=self.book[0], at=self.book[1], R=self.book[2])

    def save(self):
        """Keep the comparison for the next start. If the file is lost, everything is calculated again."""
        if self.path:
            with self.lock:
                z = self._state()
            with open(self.path + ".new", "wb") as fh:
                np.savez(fh, **z)
            os.replace(self.path + ".new", self.path)

    def _read(self):
        try:
            with np.load(self.path) as z:
                return {k: z[k] for k in z.files}
        except (OSError, ValueError, TypeError, KeyError, EOFError):
            return None

    def _restore(self, old):
        """Take over what was already compared. Faces may have been added or deleted since then."""
        if not self.F or not len(old["fid"]):
            return
        at = np.minimum(np.searchsorted(old["fid"], self.fid), len(old["fid"]) - 1)
        same = old["fid"][at] == self.fid
        n = self.F if same.all() else int(same.argmin())
        for k in ("top", "sim", "gid"):
            getattr(self, k)[:n] = old[k][at[:n]]
        ends = np.append(old["at"], len(old["R"]))
        self.refs = {int(p): old["R"][ends[i]:ends[i + 1]] for i, p in enumerate(old["ps"])}
        self.book, self.done = book(self.refs), n
        self.G = int(self.gid.max(initial=-1)) + 1
        self.sums = np.zeros((self.G, 512), np.float32)
        for a in range(0, n, 20000):
            j = a + np.flatnonzero(self.gid[a:min(n, a + 20000)] >= 0)
            j = j[np.argsort(self.gid[j], kind="stable")]
            if len(j):
                g, s = np.unique(self.gid[j], return_index=True)
                self.sums[g] += np.add.reduceat(self.emb[j].astype(np.float32), s, axis=0)
        self.size = np.linalg.norm(self.sums, axis=1) + 1e-6

    def _grow(self, faces):
        a = self.F
        self._room(a + len(faces))
        if faces:
            self.fid[a:], self.row[a:] = [x[0] for x in faces], [x[1] for x in faces]
            self.perf[a:] = [x[2] or 0 for x in faces]
            self.emb[a:] = np.stack([np.frombuffer(x[3], "<f2") for x in faces])
            self.px[a:] = [x[4] or 0 for x in faces]
            for j, x in enumerate(faces, a):
                self.by_row[x[1]].append(j)

    def add(self, row, faces):
        """Faces of one freshly scanned item: [(t, box, px, seen, emb)]. Same person in several frames = one entry."""
        merged = []
        for t, box, px, seen, e in faces:
            e = np.asarray(e, np.float32)
            e = e / (np.linalg.norm(e) + 1e-9)
            for m in merged:
                if float(m["sum"] @ e) / np.linalg.norm(m["sum"]) >= SAME:
                    m["sum"] += e
                    m["n"] += seen
                    if px > m["px"]:
                        m.update(t=t, box=box, px=px)
                    break
            else:
                merged.append({"sum": e.copy(), "n": seen, "t": t, "box": box, "px": px})
        new = []
        with self.store:
            self.store.x("DELETE FROM faces WHERE row=? AND perf IS NULL", (int(row),))
            for m in merged:
                e = (m["sum"] / np.linalg.norm(m["sum"])).astype("<f2").tobytes()
                i = self.store.x("INSERT INTO faces (row, t, box, px, seen, emb) VALUES (?, ?, ?, ?, ?, ?)",
                                 (int(row), m["t"], json.dumps(m["box"]), m["px"], m["n"], e))
                new.append((i, int(row), None, e, m["px"]))
        with self.lock:
            a = self.F
            self._grow(new)
        self._match(a, self.F)
        self.done = self.F

    # ------------------------------------------------------------- references
    def rebuild(self):
        """Collect the references again. Only performers whose references changed are compared again."""
        prof = dict(self.store.q("SELECT id, ref FROM perfs WHERE gone=0 AND private=0 AND ref IS NOT NULL"))
        with self.lock:
            self.dirty = False
            F, E, row, perf = self.F, self.emb, self.row, self.perf.copy()
            one = {r: next(iter(ps)) for r, ps in self.has.items() if len(ps) == 1}
            known = {p for p, v in self.info.items() if not v["private"]}
        own, cand = defaultdict(list), defaultdict(list)
        for j in np.flatnonzero(perf > 0).tolist():
            own[int(perf[j])].append(j)
        if F:
            for j, r in enumerate(np.where(np.bincount(row)[row] == 1, row, -1).tolist()):     # items with a single face
                if r in one:
                    cand[one[r]].append(j)
        refs, keys = {}, {}
        for p in (prof.keys() | own.keys() | cand.keys()) & known:
            keys[p] = k = (prof.get(p), own.get(p, [])[-400:], cand.get(p, [])[:400])
            v = self.refs.get(p) if self.keys.get(p) == k else self._references(E, *k)
            if v is not None:
                refs[p] = v
        old = self.refs
        changed = [p for p in refs.keys() | old.keys() if p not in refs or p not in old or not np.array_equal(refs[p], old[p])]
        self.refs, self.keys, self.book = refs, keys, book(refs)
        if len(changed) * 4 > len(refs):
            self._match(0, F)
        else:
            if changed:
                self._swap(changed, self.done)
            self._match(self.done, F)
        self.done = F
        self.learn()

    @staticmethod
    def _references(E, prof, own, cand):
        if len(own) > REFS:                                             # many are confirmed: a typical one and those that differ most from it
            X = E[own].astype(np.float32)
            m = X @ (X.sum(0) / np.linalg.norm(X.sum(0)))
            take = [int(m.argmax())]
            while len(take) < REFS:
                far = (X @ X[take].T).max(1)
                far[m < SAME] = 9                                       # blurred ones, or a wrong click
                if far.min() >= 9:
                    break
                take.append(int(far.argmin()))
            own = [own[i] for i in take]
        out = ([np.frombuffer(prof, "<f2").astype(np.float32)] if prof else []) + [E[j].astype(np.float32) for j in own]
        if cand:
            X = E[cand].astype(np.float32)
            if out:
                good = (X @ np.stack(out).T).max(1) >= 0.35              # must look like what we know
            else:                                                       # no profile picture: the majority decides
                S = X @ X.T
                good = S[int(np.argmax((S >= 0.4).sum(1)))] >= 0.4
                if len(cand) < 3 or good.mean() < 0.5:
                    good[:] = False
            X = X[good]
            while len(X) and len(out) < REFS:                            # add what is most different from the rest
                k = 0 if not out else int(np.argmin((X @ np.stack(out).T).max(1)))
                out.append(X[k])
                X = np.delete(X, k, 0)
        return np.stack([v / (np.linalg.norm(v) + 1e-9) for v in out]) if out else None

    def _match(self, a, b):
        """The most similar performers for the faces a to b."""
        bk, E = self.book, self.emb
        k = min(TOP, len(bk[0]))

        def part(i):
            j = min(b, i + PART)
            top, sim = np.zeros((j - i, TOP), np.int64), np.full((j - i, TOP), -1, np.float32)
            if k:
                o, sim[:, :k] = best(similar(E[i:j], bk), k)
                top[:, :k] = bk[0][o]
            with self.lock:
                self.top[i:j], self.sim[i:j] = top, sim
        spread(part, range(a, b, PART))

    def _swap(self, changed, b):
        """New references for a few performers: only their places in the lists change."""
        bk, E, gone = book({p: self.refs[p] for p in changed if p in self.refs}), self.emb, np.array(changed)

        def part(i):
            j = min(b, i + PART)
            top, sim = self.top[i:j].copy(), self.sim[i:j].copy()
            sim[np.isin(top, gone)] = -1
            if len(bk[0]):
                S = similar(E[i:j], bk)
                top, sim = np.concatenate([top, np.broadcast_to(bk[0], S.shape)], 1), np.concatenate([sim, S], 1)
            o, sim = best(sim, TOP)
            top = np.take_along_axis(top, o, 1)
            top[sim <= -1] = 0
            with self.lock:
                self.top[i:j], self.sim[i:j] = top, sim
        spread(part, range(0, b, PART))

    def learn(self):
        """Do the percentages for names hold? Adjusts them once there are enough answers."""
        a = self.store.q("SELECT sim, yes FROM person_answers WHERE sim IS NOT NULL AND src != 'rest'")
        if len(a) >= 20:
            z = SLOPE * (np.array([x[0] for x in a]) - HALF)
            self.a, self.b = L._platt_big(z, np.array([x[1] for x in a], float), 8.0, 0.5)

    # ---------------------------------------------------------- probabilities
    def prob(self, sim):
        """Probability per candidate; lookalikes share it."""
        z = self.a * SLOPE * (sim - HALF) + self.b
        q = np.exp(z - z.max(-1, keepdims=True)) * (sim > -1)
        return L.sigmoid(z.max(-1, keepdims=True)) * q / np.maximum(q.sum(-1, keepdims=True), 1e-9)

    def for_performer(self, perf, n):
        """For "performer = X": (P per row, already in Stash, denied)."""
        sat, no = np.zeros(n, bool), np.zeros(n, bool)
        with self.lock:
            P = np.zeros(max(n, int(self.row.max(initial=0)) + 1), np.uint16)
            hit = np.flatnonzero((self.top == perf).any(1) & (self.perf == 0))
            if len(hit):
                p = (self.prob(self.sim[hit]) * (self.top[hit] == perf)).max(1)
                np.maximum.at(P, self.row[hit], np.round(p * FULL).astype(np.uint16))
            c = self.row[self.perf == perf]
            P[c] = FULL
            sat[[r for r, ps in self.has.items() if perf in ps and r < n]] = True
            no[[r for r in self.deny.get(perf, ()) if r < n]] = True
        return P[:n], sat, no & ~sat

    def faces(self, row, n=3, least=0):
        """For the page: performers Stash knows, and every face with its best candidates."""
        with self.lock:
            has = [{"id": p, "name": self.info[p]["name"]} for p in sorted(self.has.get(row, ())) if p in self.info]
            idx = list(self.by_row.get(row, ()))
            out = []
            if idx:
                pr = self.prob(self.sim[idx])
                known = self.has.get(row, set())
                for k, j in enumerate(idx):
                    if self.silent(j, pr[k][0]):
                        continue
                    c = [{"id": int(p), "name": self.info[p]["name"], "p": round(100 * float(q), 1)} for p, q in zip(self.top[j], pr[k])
                         if p in self.info and not self.info[p].get("mute") and p not in known and row not in self.deny.get(int(p), ()) and self.sim[j][0] > -1]
                    is_known = next((int(p) for p, q, s in zip(self.top[j], pr[k], self.sim[j]) if int(p) in known and s > .2), None)
                    if is_known and self.info.get(is_known, {}).get("mute"):
                        continue
                    out.append({"face": int(self.fid[j]), "perf": int(self.perf[j]) or is_known, "seen": int(self.cluster[j]), "cand": c[:n]})
        if out:
            q = {i: (json.loads(b), t) for i, b, t in self.store.q("SELECT id, box, t FROM faces WHERE row=?", (int(row),))}
            for f in out:
                f["box"], f["t"] = q.get(f["face"], ([0, 0, 0, 0], 0))
        return {"has": has, "faces": out}

    def more(self, face, skip=0, n=6):
        """The next candidates for one face, from all performers."""
        with self.lock:
            j, bk = np.flatnonzero(self.fid == face), self.book
            if not len(j) or not len(bk[0]):
                return []
            ps, S, row = bk[0], similar(self.emb[j[:1]], bk), int(self.row[j[0]])
            o = np.argsort(-S[0])
            pr = self.prob(S[0][o][None])[0]
            lst = [{"id": int(ps[i]), "name": self.info[int(ps[i])]["name"], "p": round(100 * float(q), 1)} for i, q in zip(o, pr)
                   if int(ps[i]) in self.info and not self.info[int(ps[i])].get("mute") and int(ps[i]) not in self.has.get(row, ()) and row not in self.deny.get(int(ps[i]), ())]
            return lst[skip:skip + n]

    def guesses(self, least=0.5):
        """Whom the AI recognizes where: (row, performer, probability, similarity, what is known), once per item and performer.
        Known: 0 still open, 1 the user said no, 2 already in Stash."""
        with self.lock:
            p = self.prob(self.sim)[:, 0] if self.F else np.zeros(0)
            i = np.flatnonzero(p >= least)
            row, perf, p, sim = self.row[i], self.top[i, 0], p[i], self.sim[i, 0]
            known = np.array([2 if q in self.has.get(r, ()) else 1 if r in self.deny.get(q, ()) else 0 for r, q in zip(row.tolist(), perf.tolist())], np.uint8)
        b = self.brain
        with b.lock:
            ok = ~b.gone[row] & ~b.skip[row]
        o = np.flatnonzero(ok)
        o = o[np.argsort(-p[o], kind="stable")]                       # the surest face counts
        o = o[np.unique(row[o] * (1 << 32) + perf[o], return_index=True)[1]]
        return row[o], perf[o], p[o], sim[o], known[o]

    def open(self):
        """How many items wait for each performer: {id: number}. Kept for half a minute."""
        if time.time() - self._open[0] > 30:
            _, perf, _, _, known = self.guesses()
            self._open = time.time(), dict(zip(*(x.tolist() for x in np.unique(perf[known == 0], return_counts=True))))
        return self._open[1]

    def search(self, text, n=12, skip=0, waiting=False):
        """Names and aliases containing the text, best known first; waiting: first those with the most open suggestions.
        Those who are never asked about are only found by their whole name, so that they can still be entered by hand."""
        t, op = text.strip().lower(), self.open() if waiting else {}
        with self.lock:
            hit = [(bool(t) and not v["name"].lower().startswith(t), -op.get(i, 0), -v["used"], v["name"], i) for i, v in self.info.items()
                   if (t in v["name"].lower() or any(t in a.lower() for a in v["aliases"])) and not (waiting and v["private"])
                   and (not v.get("mute") or not waiting and t == v["name"].lower())]
        return [{"id": i, "name": nm, "used": -u, "open": -o} for _, o, u, nm, i in sorted(hit)[skip:skip + n]]

    def answer(self, row, perf, yes, face=None):
        """Remember a decision (the database entry is made by the caller). Returns the similarity it was based on."""
        with self.lock:
            idx = [j for j in self.by_row.get(row, ()) if face is None or self.fid[j] == face]
            top, sim = None, None
            for j in idx:
                s = self.sim[j][self.top[j] == perf]
                if top is None or (len(s) and s[0] > (sim if sim is not None else -1)):
                    top, sim = j, float(s[0]) if len(s) else None
            if yes:
                self.deny[perf].discard(row)
                self.said[perf].add(row)
                self.has[row].add(perf)
                # the face becomes a reference only if it is clear which face was meant
                if top is not None and (face is not None or len(idx) == 1 or (sim or 0) >= 0.35):
                    self.perf[top], self.cluster[top] = perf, 0
                    self.store.x("UPDATE faces SET perf=? WHERE id=?", (int(perf), int(self.fid[top])))
                    self.dirty = True
            else:
                self.deny[perf].add(row)
                self.said[perf].discard(row)
                for j in idx:
                    if self.perf[j] == perf:
                        self.perf[j] = 0
                        self.store.x("UPDATE faces SET perf=NULL WHERE id=?", (int(self.fid[j]),))
                        self.dirty = True
        return sim, (int(self.fid[top]) if top is not None else None)

    def forget(self, rows, perf, added):
        """Undo: drop the decision again."""
        with self.store, self.lock:                      # always the database first, so that two threads never block each other
            for r in rows:
                self.deny[perf].discard(r)
                self.said[perf].discard(r)
                if r in added:
                    self.has[r].discard(perf)
                for j in self.by_row.get(r, ()):
                    if self.perf[j] == perf:
                        self.perf[j] = 0
                        self.store.x("UPDATE faces SET perf=NULL WHERE id=?", (int(self.fid[j]),))
            self.dirty = True

    def likeness(self, perf, idx):
        """How likely are these faces this one performer? None: nobody has shown us the face yet."""
        v = self.refs.get(perf)
        if v is None:
            return None
        return L.sigmoid(self.a * SLOPE * ((self.emb[idx].astype(np.float32) @ v.T).max(1) - HALF) + self.b)

    def doubt(self, perfs=None):
        """Names that Stash has and nobody has confirmed here: does a face in the picture look like this performer?
        {performer: (rows, probability)}. Items with fewer faces than names say nothing: she may be turned away."""
        with self.lock:
            rows = defaultdict(list)
            for r, ps in self.has.items():
                if ps and len(self.by_row.get(r, ())) >= len(ps):
                    for p in ps if perfs is None else ps & perfs:
                        if p in self.refs and r not in self.said[p]:
                            rows[p].append(r)
            idx = {p: np.array([j for r in rs for j in self.by_row[r]], np.int64) for p, rs in rows.items()}
        out = {}
        for p, rs in rows.items():
            q = self.likeness(p, idx[p])
            at = np.repeat(np.arange(len(rs)), [len(self.by_row[r]) for r in rs])
            best = np.zeros(len(rs), np.float32)
            np.maximum.at(best, at, q)
            out[p] = np.array(rs, np.int64), best
        return out

    # --------------------------------------------------------- unknown people
    def _explained(self, ok):
        """Items whose names do not explain all faces: somebody else is there as well. Returns the faces that are left over."""
        left = []
        with self.lock:
            for r, ps in self.has.items():
                idx = self.by_row.get(r)
                if not ps or not idx or len(idx) <= len(ps):
                    continue
                free, rest = set(ps), []
                for j in sorted(idx, key=lambda j: -float(self.sim[j][0])):
                    who = int(self.perf[j]) if self.perf[j] > 0 else next((int(q) for q, s in zip(self.top[j], self.sim[j]) if int(q) in free and s >= 0.35), None)
                    if who in free:
                        free.discard(who)
                    else:
                        rest.append(j)
                if not free:
                    left += rest
        out = np.zeros(ok, bool)
        out[[j for j in left if j < ok]] = True
        return out

    def group_unknown(self):
        """Sort unknown faces by person and count how often each one shows up. Only new faces cost time."""
        with self.lock:
            F, E = self.F, self.emb
            if not F:
                return
            named = np.zeros(int(self.row.max()) + 1, bool)
            named[[r for r, ps in self.has.items() if ps and r < len(named)]] = True
            un = (self.perf == 0) & (self.prob(self.sim)[:, 0] < 0.5) & (~named[self.row] | self._explained(F))
            new = np.flatnonzero(un & (self.gid < 0))
        for a in range(0, len(new), 1000):
            j = new[a:a + 1000]
            X = E[j].astype(np.float32)
            n = len(X)
            who, sim = np.zeros(n, np.int64), np.full(n, -1.0, np.float32)
            if self.G:
                S = X @ self.sums[:self.G].T / self.size[:self.G]
                who, sim = S.argmax(1), S.max(1)
            first = []
            for k in np.flatnonzero(sim < SAME):                     # nobody seen before, or somebody from this very batch
                s = X[first] @ X[k] if first else np.full(1, -1.0)
                if s.max() >= SAME:
                    who[k] = self.G + int(s.argmax())
                else:
                    who[k] = self.G + len(first)
                    first.append(k)
            g = self.G + len(first)
            if g > len(self.sums):
                self.sums = np.concatenate([self.sums[:self.G], np.zeros((g // 3 + 1000 + len(first), 512), np.float32)])
                self.size = np.concatenate([self.size[:self.G], np.ones(len(self.sums) - self.G, np.float32)])
            o = np.argsort(who, kind="stable")
            ids, at = np.unique(who[o], return_index=True)
            self.sums[ids] += np.add.reduceat(X[o], at, axis=0)
            self.size[ids] = np.linalg.norm(self.sums[ids], axis=1) + 1e-6
            self.G = g
            with self.lock:
                self.gid[j] = who
        with self.lock:
            un[new] = True
            c = np.zeros(F, np.int32)
            c[un] = np.bincount(self.gid[:F][un], minlength=1)[self.gid[:F][un]]
            self.cluster[:F] = c

    def unknown_per_row(self, n):
        v = np.zeros(n, np.float32)
        with self.lock:
            m = self.cluster > 0
            np.maximum.at(v, self.row[m], self.cluster[m].astype(np.float32))
        return v
