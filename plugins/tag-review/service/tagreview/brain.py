"""Everything in memory: scores of every tag for every item, filters, order, stacks, learning.

A page is a few array operations over the whole library, so it takes milliseconds, not minutes.
row = index of an item in all arrays. P = percent * 600 as uint16.
"""

import io
import logging
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import learn as L
from . import models, recipes
from .feats import DIM, JOY, SIG

log = logging.getLogger("tag-review")
FULL = 60000                 # 100 %
STACK = 0.95                 # pictures of one folder more alike than this form a stack
SAMPLE = 4000                # random fingerprints that stand for "a typical picture"
STEPS = (150, 1000, 5000, 25000, 100000)     # library sizes at which that sample is drawn again
LEAST, MOST = 4, 60                     # tags listed for one picture in single mode: from this percentage on, and how many
BASE_TEXTS = ("a photo of a woman", "a photo of a person", "a photo")
NUDE = ("FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED", "FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED", "ANUS_EXPOSED",
        "FEET_EXPOSED", "FEET_COVERED", "ARMPITS_EXPOSED", "BELLY_EXPOSED", "FACE_FEMALE", "FACE_MALE")
ARRAYS = {"kind": (np.uint8, 0), "id": (np.int64, 0), "state": (np.uint8, 0), "skip": (bool, False), "gone": (bool, False),
          "w": (np.int32, 0), "h": (np.int32, 0), "dur": (np.float32, 0), "created": (np.float64, 0), "views": (np.int32, 0),
          "folder": (np.int32, -1), "fs": (np.int64, -1), "fc": (np.int32, 0), "stack": (np.int32, -1), "solo": (bool, False),
          "tagged": (bool, False)}


def pct(p):
    return round(p / 600.0, 1)


class Tag:
    def __init__(self, tid, name, aliases, used, on, recipe, own):
        self.id, self.name, self.aliases, self.used, self.on, self.recipe, self.own = tid, name, aliases, used, on, recipe, own
        self.never = ""                                       # why it is not suggested, see Brain.judge()
        self.model, self.stats = L.default_model(), None      # stats: mean and spread of the text score
        self.raw, self.c0 = None, None                        # for raw fingerprints: learned weights, then the directions that tell how unsure it is
        self.seen = (np.zeros(0), np.zeros(0), np.zeros(0, int))   # answered items: honest probability, answer, folder
        self.alone = np.zeros(0)                              # the same items: what the AI thought before it had any answer
        self.P = self.ans = self.has = None                   # per item; only for tags that are switched on
        self.new = 0                                          # answers since the last training


class Brain:
    def __init__(self, store, feats, model_dir):
        self.store, self.feats, self.dir = store, feats, model_dir
        self.lock = threading.RLock()
        self.n, self.cap = 0, 0
        self.rowof = {}                       # (kind, id) -> row
        self.folders = {}                     # path -> number
        self.tags = {}
        self.allowed = set()                  # tags the user has allowed although recipes.why_never() blocks them
        self.rules = recipes.DEFAULT          # words in a name that keep a tag from being suggested
        self.not_all = defaultdict(set)       # frozenset of keys -> rows
        self.nude = None                      # items x NUDE, 255 = not known
        self.names, self.HW, self.hb = models.labels(model_dir)
        self.vocab = {n: i for i, n in enumerate(self.names)}
        self.text = models.TextModel(model_dir)
        self.version = 0                      # changes whenever scores or answers change
        self.bg, self.mu, self.sc, self.bg_rows, self.bg_at = None, None, None, None, 0
        self._queue, self._base = {}, None
        self.ready = False

    # ---------------------------------------------------------------- memory
    def _room(self, n):
        if n <= self.cap:
            return
        cap = max(n + 5000, int(n * 1.15))
        for k, (dt, fill) in ARRAYS.items():
            new = np.full(cap, fill, dt)
            if self.cap:
                new[:self.n] = getattr(self, k)[:self.n]
            setattr(self, k, new)
        nude = np.full((cap, len(NUDE)), 255, np.uint8)
        if self.nude is not None:
            nude[:self.n] = self.nude[:self.n]
        self.nude = nude
        for t in self.tags.values():
            if t.P is not None:
                for k in ("P", "ans", "has"):
                    old = getattr(t, k)
                    new = np.zeros(cap, old.dtype)
                    new[:self.n] = old[:self.n]
                    setattr(t, k, new)
        self.cap = cap

    def count(self, kind):
        with self.lock:
            return int(((self.kind[:self.n] == kind) & ~self.gone[:self.n]).sum())

    def folder_no(self, path):
        return self.folders.setdefault(path or "", len(self.folders))

    def load(self):
        """Read the database into memory (a few seconds for a big library)."""
        with self.store.lock, self.lock:                # always the database first, so that two threads never block each other
            rows = self.store.q("SELECT row, kind, id, state, skip, gone, w, h, dur, created, views, folder FROM items ORDER BY row")
            self._room(len(rows) + 1000)
            self.n = len(rows)
            if rows:
                c = list(zip(*rows))
                for i, k in enumerate(("kind", "id", "state", "skip", "gone", "w", "h", "dur"), 1):
                    getattr(self, k)[:self.n] = [v or 0 for v in c[i]]
                self.created[:self.n] = [float(v or 0) for v in c[9]]
                self.views[:self.n] = c[10]
                self.folder[:self.n] = [self.folder_no(f) for f in c[11]]
                self.rowof = {(k, i): r for r, k, i in zip(c[0], c[1], c[2])}
            self.stack[:self.n] = np.arange(self.n)
            for r, a, b in self.store.q("SELECT row, MIN(f), COUNT(*) FROM frames GROUP BY row"):
                self.fs[r], self.fc[r] = a, b
            for (r,) in self.store.q("SELECT DISTINCT row FROM item_tags"):
                self.tagged[r] = True
            for (r,) in self.store.q("SELECT row FROM seen"):
                self.solo[r] = True
            for r, keys in self.store.q("SELECT row, keys FROM not_all"):
                self.not_all[frozenset(keys.split())].add(r)
            for tid, name, al, used, on, rec, own in self.store.q("SELECT id, name, aliases, used, on_, recipe, own FROM tags WHERE gone=0"):
                self.tags[tid] = Tag(tid, name, [a for a in (al or "").split("\n") if a], used, bool(on), _load(rec), bool(own))
                self.judge(self.tags[tid])
            try:
                st = np.load(self.dir + "/../stacks.npy")
                m = min(len(st), self.n)
                self.stack[:m] = np.where(st[:m] < self.n, st[:m], np.arange(m))
            except (OSError, ValueError):
                pass
        self._sample(force=True)
        on = [t for t in self.tags.values() if t.on]
        for t in on:
            self._fill(t)
        self.rescore(on)
        self.ready = True

    # ------------------------------------------------------------------ tags
    def _fill(self, t):
        """Give a tag its arrays: who has it, what was answered, the stored model."""
        with self.store.lock, self.lock:
            t.P, t.ans, t.has = np.zeros(self.cap, np.uint16), np.zeros(self.cap, np.int8), np.zeros(self.cap, bool)
            for (r,) in self.store.q("SELECT row FROM item_tags WHERE tag=?", (t.id,)):
                t.has[r] = True
            for r, y in self.store.q("SELECT row, yes FROM answers WHERE tag=? ORDER BY id", (t.id,)):
                t.ans[r] = 1 if y else -1
        if t.recipe is None:
            t.recipe = recipes.auto(t.name, t.aliases, self.vocab)
        self.text_vector(t.recipe["text"])
        r = self.store.one("SELECT data FROM tag_models WHERE tag=?", (t.id,)) if t.model["n"] == 0 else None
        z = np.load(io.BytesIO(r[0])) if r else {}
        if "cov" in z:
            t.model = dict(L.default_model(), **{k: float(z[k]) for k in ("a", "b", "A", "B")}, n=int(z["n"]), yes=int(z["yes"]), u=z["u"], cov=z["cov"].tolist())
            t.raw, t.c0 = (z["raw"], z["c0"]) if len(z["raw"]) else (None, None)
            t.seen, t.alone = (z["oof"], z["y"], z["g"]), z["alone"] if "alone" in z else np.zeros(0)
            t.stats = tuple(z["stats"]) if len(z["stats"]) else None
        have = self.store.one("SELECT COUNT(DISTINCT row) FROM answers WHERE tag=? AND rep=1", (t.id,))[0]
        t.new = abs(have - t.model["n"]) if len(t.alone) == t.model["n"] else have       # learned by version 0.1: once more

    def text_vector(self, text):
        """SigLIP vector of a sentence minus "just a photo of somebody", cached in the database."""
        if not text:
            return None
        r = self.store.one("SELECT vec FROM texts WHERE text=?", (text,))
        if r:
            return np.frombuffer(r[0], np.float32)
        if self._base is None:
            self._base = self.text.encode(list(BASE_TEXTS)).mean(0)
        v = self.text.encode([text])[0] - self._base
        self.store.x("INSERT OR REPLACE INTO texts VALUES (?, ?)", (text, v.astype(np.float32).tobytes()))
        return v

    def judge(self, t):
        """May this tag be suggested? Again after every new name: a word that is locked beats what the user has allowed."""
        t.never = "" if t.id in self.allowed and recipes.can_allow(t.name, t.aliases) else recipes.why_never(t.name, t.aliases, self.rules)

    def allow(self, tid, yes):
        """Allow a blocked tag, or block it again. The answers stay."""
        t = self.tags[tid]
        if yes and not recipes.can_allow(t.name, t.aliases):
            raise ValueError("This tag cannot be allowed.")
        (self.allowed.add if yes else self.allowed.discard)(tid)
        self.judge(t)
        if t.never and t.on:
            self.set_tags([tid], False)

    def set_rules(self, rules):
        """Other words. Tags that are blocked now are switched off, their answers stay. Returns how many."""
        with self.lock:
            self.rules = rules
            for t in self.tags.values():
                self.judge(t)
            stop = [t.id for t in self.tags.values() if t.on and t.never]
        return self.set_tags(stop, False) if stop else 0

    def set_tag(self, tid, on=None, recipe=None):
        """Switch a tag on or off, or change what it looks for. Slow part of the work, call it in a thread."""
        t = self.tags[tid]
        if t.never and on:
            raise ValueError("The AI never suggests this tag.")
        if recipe is not None:
            t.recipe = recipes.check(recipe, self.vocab) if recipe else recipes.auto(t.name, t.aliases, self.vocab)
            t.own, t.stats = bool(recipe), None
            self.store.x("UPDATE tags SET recipe=?, own=? WHERE id=?", (_dump(t.recipe) if recipe else None, int(t.own), tid))
        if on is not None and bool(on) != t.on:
            self.set_tags([tid], on)
        elif t.on:
            self.train([t])
            self.version += 1

    def set_tags(self, ids, on, progress=None):
        """Switch tags on or off. The library is scored only once, no matter how many they are. Returns how many changed."""
        todo = [t for t in (self.tags[i] for i in ids) if (t.on or t.P is not None) != bool(on) and not (on and t.never)]
        for k, t in enumerate(todo if on else ()):
            if progress and k % 5 == 0:
                progress(k, len(todo))
            self._fill(t)
        if on:
            self.train(todo)
        with self.store.lock, self.lock:
            for t in todo:
                t.on = bool(on)
                if not on:
                    t.P = t.ans = t.has = None
        self.store.many("UPDATE tags SET on_=? WHERE id=?", [(int(bool(on)), t.id) for t in todo])
        self.version += 1
        return len(todo)

    def on_tags(self):
        return [t for t in self.tags.values() if t.on and t.P is not None]

    # ---------------------------------------------------------------- scores
    def _sample(self, force=False):
        """A random sample of the library: the yardstick for text scores and the weak "no" examples."""
        n = self.feats.n
        if n < 20 or (not force and not any(self.bg_at < s <= n for s in STEPS)):
            return False
        with self.lock:
            rows = np.flatnonzero((self.fc[:self.n] > 0) & ~self.skip[:self.n])
        rng = np.random.default_rng(1)
        rows = np.sort(rng.choice(rows, min(SAMPLE, len(rows)), replace=False))
        f = self.fs[rows] + (rng.random(len(rows)) * self.fc[rows]).astype(np.int64)
        X = self.feats.rows(f)
        mu = X.mean(0)
        d = X - mu
        sc = np.ones(DIM, np.float32)
        sc[:SIG] = 1 / np.sqrt(2 * max(1e-9, float((d[:, :SIG] ** 2).sum(1).mean())))
        sc[SIG:] = 1 / np.sqrt(2 * max(1e-9, float((d[:, SIG:] ** 2).sum(1).mean())))
        with self.lock:
            self.bg, self.mu, self.sc, self.bg_rows, self.bg_at = X, mu, sc, rows, n
            for t in self.tags.values():
                t.stats = None
        return True

    def _stats(self, t):
        if t.stats is None and self.bg is not None and t.recipe and t.recipe["text"]:
            s = self.bg[:, :SIG] @ self.text_vector(t.recipe["text"])
            t.stats = (float(s.mean()), float(s.std() + 1e-6))
        return t.stats or (0.0, 1.0)

    def _plan(self, tags):
        """What has to be multiplied for these tags: labels (JoyTag half), sentences (SigLIP half), learned weights (both)."""
        lab, text, raw, c0, at, plan = [], [], [], [], 0, []
        with self.lock:
            learned = [(t.raw, t.c0) for t in tags]
        for t, (w, c) in zip(tags, learned):
            own = [self.vocab[x] for x in t.recipe["labels"] if x in self.vocab]
            v, k = self.text_vector(t.recipe["text"]), 0 if w is None else w.shape[1]
            plan.append((len(lab), len(lab) + len(own), None if v is None else (len(text), *self._stats(t)), slice(at, at + k) if k else None))
            lab += own
            text += [] if v is None else [v]
            raw, c0, at = raw + ([w] if k else []), c0 + ([c] if k else []), at + k
        return (plan, self.HW[lab].T, self.hb[lab], np.stack(text, 1).astype(np.float32) if text else np.zeros((SIG, 0), np.float32),
                np.concatenate(raw, 1) if raw else np.zeros((DIM, 0), np.float32), np.concatenate(c0) if c0 else np.zeros(0, np.float32))

    def _logits(self, plan, X):
        """For raw fingerprints X, per tag: guess of the picture models ("prior") and the learned part
        (None, or: w.x, directions, squared length)."""
        plan, HW, hb, V, W, c0 = plan
        A, B, C, x2 = X[:, SIG:] @ HW + hb, X[:, :SIG] @ V, X @ W + c0, None
        if W.shape[1]:
            d = (X - self.mu) * self.sc
            x2 = np.einsum("ij,ij->i", d, d)
        prior, learned = np.zeros((len(X), len(plan)), np.float32), []
        # The numbers come from 600 suggestions of a real library, each judged by a larger model. With a label the
        # guess is honest like this. A sentence alone says less: 50 % is right for a picture four deviations above average.
        for k, (a, b, text, w) in enumerate(plan):
            z = None if text is None else (B[:, text[0]] - text[1]) / text[2]     # how far above the library's average
            if b > a:
                g = A[:, a:b].max(1)
                prior[:, k] = g if z is None else (g + 1.7 * (z - 2.0)) / 2
            elif z is not None:
                prior[:, k] = 0.8 * z - 3.2
            learned.append(None if w is None else (C[:, w.start], C[:, w.start + 1:w.stop], x2))
        return prior, learned

    @staticmethod
    def _eta(m, prior, learned, soft=True):
        """Logit of one tag."""
        e, v = m["a"] * prior + m["b"], 0.0
        if learned is None:
            v = L.variance(m, prior) if soft else 0.0
        else:
            e = e + learned[0]
            v = L.variance(m, prior, learned[2], learned[1]) if soft else 0.0
        return L.soften(e, v)

    def _with_nude(self, t, rows, prior):
        """NudeNet's opinion, where Beta Safe has one (pictures only)."""
        idx = [NUDE.index(c) for c in t.recipe["nude"] if c in NUDE]
        if not idx or self.nude is None:
            return prior
        v = self.nude[rows][:, idx].astype(np.float32)
        known = (v[:, 0] != 255) & (self.kind[rows] == 0)
        z = np.clip((np.where(v == 255, 0, v).max(1) - 45) / 8, -4, 4)
        return np.where(known, 0.5 * prior + 0.5 * z, prior)

    def _reduce(self, rows, E):
        """Frames -> items: pictures have one frame, for scenes the best frames count (one alone may be a mistake)."""
        c = self.fc[rows]
        if (c == 1).all():
            return E
        start = np.concatenate([[0], np.cumsum(c)[:-1]])
        out = np.empty((len(rows), E.shape[1]), np.float32)
        one = c == 1
        out[one] = E[start[one]]
        for k in np.unique(c[~one]):                 # scenes with the same number of frames together
            i = np.flatnonzero(c == k)
            M = E[start[i][:, None] + np.arange(k)]
            top = 1 if k < 8 else 2 if k < 16 else 3
            out[i] = np.partition(M, k - top, axis=1)[:, k - top:].mean(1)
        return out

    def _score(self, tags, plan, rows):
        """Probability (rows x tags) as uint16."""
        c = self.fc[rows]
        f = np.repeat(self.fs[rows], c) + (np.arange(c.sum()) - np.repeat(np.concatenate([[0], np.cumsum(c)[:-1]]), c))
        contiguous = len(f) and f[-1] - f[0] + 1 == len(f) and (np.diff(f) == 1).all()
        X = self.feats.block(f[0], f[-1] + 1) if contiguous else self.feats.rows(f)
        prior, learned = self._logits(plan, X)
        fr, models = np.repeat(rows, c), [t.model for t in tags]
        E = np.stack([self._eta(m, self._with_nude(t, fr, prior[:, k]), learned[k]) for k, (t, m) in enumerate(zip(tags, models))], 1)
        E = self._reduce(rows, E)
        A, B = np.array([m["A"] for m in models]), np.array([m["B"] for m in models])
        return np.round(L.sigmoid(E * A + B) * FULL).astype(np.uint16)

    def rescore(self, tags, rows=None):
        """New scores for some tags: all items, or only the given rows."""
        tags = [t for t in tags if t.P is not None]
        if not tags or self.bg is None:
            return
        with self.lock:
            if rows is None:
                rows = np.flatnonzero(self.fc[:self.n] > 0)
        rows = rows[np.argsort(self.fs[rows])]
        for a in range(0, len(tags), 400):              # reading the fingerprints costs more than a few hundred tags
            part = tags[a:a + 400]
            plan = self._plan(part)

            def one(i):
                r = rows[i:i + 6000]
                P = self._score(part, plan, r)
                with self.lock:
                    for k, t in enumerate(part):
                        if t.P is not None:
                            t.P[r] = P[:, k]
            parts = range(0, len(rows), 6000)
            if len(parts) < 3:
                for i in parts:
                    one(i)
            else:
                with ThreadPoolExecutor(3) as pool:
                    list(pool.map(one, parts))
        self.version += 1

    # -------------------------------------------------------------- learning
    def _best_frames(self, t, rows):
        """Fingerprint and guess of the frame that shows the tag best."""
        c = self.fc[rows]
        f = np.repeat(self.fs[rows], c) + (np.arange(c.sum()) - np.repeat(np.concatenate([[0], np.cumsum(c)[:-1]]), c))
        X = self.feats.rows(f)
        prior, learned = self._logits(self._plan([t]), X)
        p = self._with_nude(t, np.repeat(rows, c), prior[:, 0])
        e = self._eta(t.model, p, learned[0], soft=False)
        start = np.concatenate([[0], np.cumsum(c)[:-1]]).astype(np.int64)
        best = np.array([s + int(np.argmax(e[s:s + k])) for s, k in zip(start, c)], np.int64)
        return X[best], p[best]

    def train(self, tags):
        """Learn tags from all their answers, then score the whole library once for all of them."""
        tags = [t for t in tags if t.P is not None]
        if self.bg is None or not tags:
            return
        for t in tags:
            try:
                self._learn(t)
            except Exception:
                log.exception("learning %s failed", t.name)
        self.rescore(tags)

    def _learn(self, t):
        t.new = 0
        rows = self.store.q("SELECT row, yes FROM answers WHERE id IN (SELECT MAX(id) FROM answers WHERE tag=? AND rep=1 GROUP BY row)", (t.id,))
        with self.lock:
            rows = [(r, y) for r, y in rows if self.fc[r] > 0]
        if not rows:
            with self.lock:
                t.model, t.raw, t.c0, t.seen, t.alone = L.default_model(), None, None, (np.zeros(0), np.zeros(0), np.zeros(0, int)), np.zeros(0)
        else:
            r, y = np.array([x[0] for x in rows]), np.array([x[1] for x in rows], float)
            X, prior = self._best_frames(t, r)
            mu, sc, bg, bgr = self.mu, self.sc, self.bg, self.bg_rows
            pick = np.random.default_rng(len(r)).choice(len(bg), min(200, len(bg)), replace=False)
            pick = pick[(t.ans[bgr[pick]] == 0) & ~t.has[bgr[pick]]]
            bp = self._with_nude(t, bgr[pick], self._logits(self._plan([t]), bg[pick])[0][:, 0]) if len(pick) else None
            g = np.unique(self.folder[r] * 2 + self.kind[r], return_inverse=True)[1]
            m, oof = L.train(prior, (X - mu) * sc, y, g, bp, (bg[pick] - mu) * sc if len(pick) else None)
            raw = c0 = None
            w, U = m.pop("w"), m.pop("U")
            if w is not None:                              # so that it can be multiplied with fingerprints as they are stored
                raw = (np.column_stack([w, U]) * sc[:, None]).astype(np.float32)
                c0 = (np.concatenate([[0], m["u"][1]]) - mu @ raw).astype(np.float32)
                m["u"] = np.stack([m["u"][0], 0 * m["u"][1]])
            with self.lock:
                t.model, t.raw, t.c0, t.seen, t.alone = m, raw, c0, (oof, y, g), L.apply(L.default_model(), prior)
        b, m, none = io.BytesIO(), t.model, np.zeros(0)
        np.savez(b, raw=none if t.raw is None else t.raw, c0=none if t.raw is None else t.c0, u=none if m["u"] is None else m["u"], cov=np.array(m["cov"]),
                 oof=t.seen[0], y=t.seen[1], g=t.seen[2], alone=t.alone, stats=np.array(t.stats or ()), **{k: m[k] for k in ("a", "b", "A", "B", "n", "yes")})
        self.store.x("INSERT OR REPLACE INTO tag_models VALUES (?, ?)", (t.id, b.getvalue()))

    def quality(self, t, p):
        """How right is the AI about these open items (p = their probabilities, 0..1)?
        Returns {right, margin, n}: percent, 90 % margin in points, answers behind it."""
        if not len(p):
            return {"right": None, "margin": None, "n": 0}
        right, margin, n = L.quality(p, *t.seen)
        return {"right": int(round(100 * right)), "margin": int(np.ceil(100 * margin)), "n": n}

    # --------------------------------------------------------------- new items
    def upsert(self, items):
        """Items from Stash: dicts with kind, id, w, h, dur, created, views, folder, skip, tags. Returns their rows."""
        out = []
        with self.lock:
            self._room(self.n + len(items))
            on = {t.id: t for t in self.on_tags()}
            for x in items:
                key = (x["kind"], x["id"])
                r = self.rowof.get(key)
                if r is None:
                    r = self.rowof[key] = self.n
                    self.n += 1
                    self.stack[r] = r
                    self.kind[r], self.id[r] = key
                    self.skip[r] = x["skip"]
                for k in ("w", "h", "dur", "created", "views"):
                    getattr(self, k)[r] = x[k] or 0
                self.gone[r] = False
                self.folder[r] = self.folder_no(x["folder"])
                self.tagged[r] = bool(x["tags"])
                has = set(x["tags"])
                for tid, t in on.items():
                    t.has[r] = tid in has
                out.append(r)
            self.version += 1
        return out

    def scanned(self, results):
        """[(row, first frame, count)] fresh from the scanner."""
        rows = np.array([r for r, _, _ in results])
        with self.lock:
            for r, a, c in results:
                self.fs[r], self.fc[r], self.state[r] = a, c, 1
        if self._sample():
            self.train(self.on_tags())
        else:
            self.rescore(self.on_tags(), rows)

    def few(self):
        """The scan ends with less than the first sample size: judge with what there is."""
        if self.bg is None and self._sample(force=True):
            self.train(self.on_tags())

    def restack(self, folders=None, rows=None):
        """Group near-identical pictures of one folder. The first one leads. rows: only these are new, so only the parts with them are compared."""
        with self.lock:
            n = self.n
            ok = np.flatnonzero((self.fc[:n] > 0) & (self.kind[:n] == 0) & ~self.gone[:n])
            fo, ids = self.folder[ok].copy(), self.id[ok].copy()
        order = np.lexsort((ids, fo))
        ok, fo = ok[order], fo[order]
        new, fresh = np.arange(n, dtype=np.int32), np.full(n, rows is None)
        if rows is not None:
            fresh[rows] = True
        cut = np.flatnonzero(np.diff(fo)) + 1
        for part in np.split(ok, cut):
            if folders is not None and len(part) and int(self.folder[part[0]]) not in folders:
                new[part] = self.stack[part]
                continue
            for i in range(0, len(part), 1500):
                p = part[i:i + 1500]
                if not fresh[p].any():
                    new[p] = self.stack[p]
                    continue
                if len(p) < 2:
                    continue
                X = self.feats.rows(self.fs[p])[:, :SIG]
                C = X @ X.T >= STACK
                lead = np.full(len(p), -1)
                for k in range(len(p)):
                    if lead[k] < 0:
                        lead[np.flatnonzero(C[k] & (lead < 0))] = k
                new[p] = p[lead]
        with self.lock:
            self.stack[:n] = new
            self.version += 1
        np.save(self.dir + "/../stacks.npy", new)

    # ---------------------------------------------------------------- pages
    def _choice(self, tags, perf, pp):
        """(likelihood, still to decide, already denied) for "all of these"."""
        n = self.n
        like, todo, no = np.full(n, FULL, np.uint16), np.zeros(n, bool), np.zeros(n, bool)
        for t in tags:
            sat = t.has[:n] | (t.ans[:n] > 0)
            like = np.minimum(like, np.where(sat, FULL, t.P[:n]).astype(np.uint16))
            todo |= ~sat
            no |= (t.ans[:n] < 0) & ~t.has[:n]
        if perf is not None:
            p, sat, denied = pp
            like = np.minimum(like, np.where(sat[:n], FULL, p[:n]).astype(np.uint16))
            todo |= ~sat[:n]
            no |= denied[:n]
        keys = frozenset(["t%d" % t.id for t in tags] + (["p%d" % perf] if perf is not None else []))
        for s, rows in self.not_all.items():
            if s <= keys and rows:
                no[[r for r in rows if r < n]] = True
        return like, todo, no

    @staticmethod
    def both(m, only):
        """m, but only where the saved filters match as well. What was added after Stash had been asked does not."""
        if only is not None:
            k = min(len(m), len(only))
            m[:k] &= only[:k]
            m[k:] = False
        return m

    def candidates(self, tids, perf=None, pp=None, kind=None, only=None):
        """All open items for a choice: (rows, likelihood)."""
        if any(i not in self.tags for i in tids):          # never just leave it out: that would choose far more pictures
            raise ValueError("one of the chosen tags is switched off, please choose again")
        tags = [self.tags[i] for i in tids]
        with self.lock:
            n = self.n
            like, todo, no = self._choice(tags, perf, pp)
            m = self.both((self.fc[:n] > 0) & ~self.gone[:n] & ~self.skip[:n] & todo & ~no, only)
            if kind in (0, 1):
                m &= self.kind[:n] == kind
            if perf is not None:
                m &= like > 0
            rows = np.flatnonzero(m)
            return rows, like[rows]

    def old(self, tid, only=None):
        """Items that had this tag already and nobody has confirmed it here: (rows, what the AI thinks of it)."""
        t = self.tags.get(tid)
        if t is None or t.P is None:
            raise ValueError("this tag is switched off, so the AI has no opinion about it")
        with self.lock:
            n = self.n
            rows = np.flatnonzero(self.both((self.fc[:n] > 0) & ~self.gone[:n] & ~self.skip[:n] & t.has[:n] & (t.ans[:n] == 0), only))
            return rows, t.P[rows]

    def batch(self, tids, perf=None, pp=None, kind=None, lo=60, hi=100, sort="sure", n=60, stacks=True, seed=0, only=None, pool=None):
        """One page: stacks of items where all chosen tags (and the performer) seem to fit. pool: (rows, likelihood) of items to check instead."""
        t0, old = time.time(), pool is not None
        rows, like = pool if old else self.candidates(tids, perf, pp, kind, only)
        if old and kind in (0, 1):
            m = self.kind[rows] == kind
            rows, like = rows[m], like[m]
        hist = np.bincount(np.minimum(like // (FULL // 20), 19), minlength=20) if len(rows) else np.zeros(20, int)
        m = (like >= lo * 600 - 300) & (like <= hi * 600 + 300)
        rows, like = rows[m], like[m].astype(np.int64)
        with self.lock:
            acc = {} if old else {i: self.quality(self.tags[i], self._open(self.tags[i], rows)) for i in tids}
            st = self.stack[rows] if stacks else rows
            key = {"sure": lambda: -like, "doubt": lambda: like, "unsure": lambda: np.abs(like - FULL // 2), "new": lambda: -self.created[rows],
                   "views": lambda: -self.views[rows].astype(np.int64), "random": lambda: np.random.default_rng(seed).permutation(len(rows)),
                   "stack": lambda: -np.bincount(st, minlength=self.n)[st] if len(st) else st}.get(sort, lambda: -like)()
            o = np.lexsort((-self.id[rows], -like, key)) if sort != "sure" else np.lexsort((-self.id[rows], key))
            rows, like, st = rows[o], like[o], st[o]
            first = np.sort(np.unique(st, return_index=True)[1])
            total = len(first)
            first = first[:n]
            lead = {int(st[i]): k for k, i in enumerate(first)}
            groups = [[] for _ in first]
            for i in np.flatnonzero(np.isin(st, list(lead))) if len(first) else []:
                groups[lead[int(st[i])]].append(int(rows[i]))
            tags = [self.tags[i] for i in tids]
            items = [{"row": g[0], "more": g[1:], "p": {t.id: 100.0 if not old and (t.has[g[0]] or t.ans[g[0]] > 0) else pct(t.P[g[0]]) for t in tags},
                      "have": [t.id for t in tags if not old and (t.has[g[0]] or t.ans[g[0]] > 0)], "like": pct(int(like[i])), **self.item(g[0])}
                     for g, i in zip(groups, first)]
        return {"items": items, "stacks": total, "count": int(len(rows)), "open": int(hist.sum()), "hist": hist.tolist(),
                "acc": acc, "ms": round(1000 * (time.time() - t0), 1)}

    def _open(self, t, rows):
        """Probabilities of the rows that do not have the tag yet."""
        r = rows[~t.has[rows] & (t.ans[rows] == 0)]
        return t.P[r] / FULL

    def item(self, r):
        return {"kind": int(self.kind[r]), "id": int(self.id[r]), "w": int(self.w[r]), "h": int(self.h[r]), "dur": round(float(self.dur[r]), 1)}

    def rest(self, tids, perf, pp, kind, lo, hi, only=None):
        """What "accept the rest" would do: rows and an honest estimate of the mistakes."""
        rows, like = self.candidates(tids, perf, pp, kind, only)
        m = (like >= lo * 600 - 300) & (like <= hi * 600 + 300)
        rows = rows[m]
        wrong, most, n = 0.0, 0.0, []
        for i in tids:
            with self.lock:
                p = self._open(self.tags[i], rows)
            q = self.quality(self.tags[i], p)
            if len(p):
                n.append(q["n"])
                wrong += len(p) * (100 - q["right"]) / 100
                most += len(p) * min(100, 100 - q["right"] + q["margin"]) / 100
        if perf is not None:
            p = pp[0][rows][~pp[1][rows]] / FULL
            wrong += float((1 - p).sum())
            most += 1.3 * float((1 - p).sum())
        k = len(rows)
        return rows, {"count": k, "wrong": min(k, int(round(wrong))), "wrong_max": min(k, int(np.ceil(most))), "answers": min(n) if n else 0}

    # --------------------------------------------------------------- one by one
    ORDERS = ("gain", "unsure", "quick", "stack", "rare", "face", "new", "views", "random")

    def queue(self, order, kind=None, only=None, seed=0, extra=None, later=None, fresh=False):
        """Rows in the order in which single mode shows them. extra: per-row array for order "face".
        later: with many tags a new order takes a second, so the old one is used and later(fn) makes the new one."""
        key = (order, kind, None if only is None else hash(only.tobytes()), seed)
        hit = self._queue.get(key)
        if hit and not fresh and (hit[0] == self.version or time.time() - hit[1] < 20):
            return hit[2]
        if hit and later:
            self._queue[key] = (hit[0], time.time(), hit[2])
            later(lambda: self.queue(order, kind, only, seed, extra, fresh=True))
            return hit[2]
        with self.lock:
            n, tags = self.n, self.on_tags()
            m = (self.fc[:n] > 0) & ~self.gone[:n] & ~self.skip[:n] & ~self.solo[:n]
            if kind in (0, 1):
                m &= self.kind[:n] == kind
            rows = np.flatnonzero(self.both(m, only))
            size = np.bincount(self.stack[rows], minlength=n)[self.stack[rows]].astype(np.float32) if len(rows) else np.zeros(0)
            v = np.zeros(len(rows), np.float32)
            if order in ("gain", "unsure", "quick", "rare"):
                for t in tags:
                    p, op = t.P[rows].astype(np.float32) / FULL, (t.ans[rows] == 0) & ~t.has[rows]
                    if order == "gain":
                        v += op & (p >= .75)
                    elif order == "unsure":
                        v += op & (p > .3) & (p < .7)
                    elif order == "quick":
                        v += op * np.abs(p - .5)
                    else:
                        v = np.maximum(v, op * p / np.sqrt(20 + t.used))
                if order == "gain":
                    v *= np.sqrt(size)
            elif order == "stack":
                v = size
            elif order == "new":
                v = self.created[rows]
            elif order == "views":
                v = self.views[rows].astype(np.float32)
            elif order == "face" and extra is not None:
                v = extra[rows]
            elif order == "random":
                v = np.random.default_rng(seed).random(len(rows))
            o = rows[np.lexsort((-self.id[rows], -v))]
            if order in ("gain", "unsure", "face"):
                o = o[:int((v > 0).sum())]
            _, first = np.unique(self.stack[o], return_index=True)
            o = o[np.sort(first)]
        if len(self._queue) > 12:
            self._queue.clear()
        self._queue[key] = (self.version, time.time(), o)
        return o

    def single(self, row, most=0):
        """The open tags of one item, likeliest first, with margins; for scenes with the moment that shows it best.
        most: how many. 0: all that are not quite unlikely."""
        with self.lock:
            tags = [t for t in self.on_tags()]
            p, known = {t.id: t.P[row] / FULL for t in tags}, {t.id: t.seen for t in tags}
            have = {t.id for t in tags if t.has[row] or t.ans[row] > 0}
            deny = {t.id for t in tags if t.ans[row] < 0 and not t.has[row]}
        lst = sorted((t for t in tags if t.id not in have | deny), key=lambda t: -p[t.id])
        at = self.moments(row, lst) if self.kind[row] == 1 and lst else {}
        likely = lst[:most] if most else [t for t in lst if 100 * p[t.id] >= LEAST][:MOST]
        out = [{"id": t.id, "name": t.name, "p": round(100 * p[t.id], 1), "m": L.margin_at(p[t.id], *known[t.id]), "n": t.model["n"],
                "at": at.get(t.id)} for t in likely]
        return {"tags": out, "low": len(lst) - len(out)}

    def moments(self, row, tags):
        c = int(self.fc[row])
        X = self.feats.block(int(self.fs[row]), int(self.fs[row]) + c)
        prior, learned = self._logits(self._plan(tags), X)
        ts = [t for (t,) in self.store.q("SELECT t FROM frames WHERE row=? ORDER BY f", (int(row),))]
        return {t.id: ts[int(np.argmax(self._eta(t.model, prior[:, k], learned[k], soft=False)))] for k, t in enumerate(tags)}

    # ---------------------------------------------------------------- answers
    def answered(self, tid, rows, yes, learn=True):
        t = self.tags[tid]
        with self.lock:
            if t.ans is not None:
                t.ans[rows] = 1 if yes else -1
                t.new += len(rows) if learn else 0
            self.version += 1

    def refresh(self, tids, rows):
        """After an undo: read the answers of these rows again."""
        with self.store.lock, self.lock:
            for tid in tids:
                t = self.tags.get(tid)
                if t is None or t.ans is None:
                    continue
                for r in rows:
                    a = self.store.one("SELECT yes FROM answers WHERE tag=? AND row=? ORDER BY id DESC LIMIT 1", (tid, int(r)))
                    t.ans[r] = 0 if a is None else 1 if a[0] else -1
                t.new += len(rows)
            self.version += 1

    def table(self):
        """One line per tag for the Tags tab."""
        out = []
        with self.lock:
            n = self.n
            vis = (self.fc[:n] > 0) & ~self.gone[:n] & ~self.skip[:n]
            for t in self.tags.values():
                d = {"id": t.id, "name": t.name, "used": t.used, "on": t.on, "never": t.never, "own": t.own, "n": t.model["n"], "yes": t.model["yes"]}
                if t.recipe is None and not t.never:
                    t.recipe = recipes.auto(t.name, t.aliases, self.vocab)
                d["recipe"] = t.recipe
                d["allowed"] = t.id in self.allowed and not t.never
                d["can_allow"] = bool(t.never) and recipes.can_allow(t.name, t.aliases)
                if t.P is not None:
                    op = vis & (t.ans[:n] == 0) & ~t.has[:n]
                    op &= t.P[:n] >= 45000
                    d["open"] = int(op.sum())
                    d["acc"] = self.quality(t, t.P[:n][op] / FULL)
                out.append(d)
        return out


def _load(s):
    import json
    return json.loads(s) if s else None


def _dump(o):
    import json
    return json.dumps(o)
