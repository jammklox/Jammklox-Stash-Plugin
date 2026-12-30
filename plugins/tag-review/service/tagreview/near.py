"""Which pictures look alike? One short fingerprint per item for the Map and the Galleries tab.

Measured with 5,000 pictures of 300 real galleries: of the ten most similar pictures, 79 % are from the same gallery with SigLIP's half
of the fingerprint, reduced to 192 numbers of equal weight. JoyTag's half finds 46 %, both together 72 to 77 %.
"""

import asyncio
import logging
import os

import numpy as np

from .brain import FULL
from .feats import SIG

log = logging.getLogger("tag-review")

DIMS, K = 192, 10
SAMPLE = 60000


def unit(X):
    return X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-9)


def basis(X, dims=DIMS):
    """Where the middle is, and the directions in which these fingerprints differ: (mean, mean of the directions, matrix).
    In a large library all directions get the same weight. From a few hundred items that would only amplify noise, so there
    the strong directions stay stronger."""
    mu = X.mean(0)
    U = unit(X - mu)
    nu = U.mean(0)
    w, V = np.linalg.eigh(np.cov((U - nu).T).astype(np.float32))
    w = np.maximum(w[::-1][:dims], 1e-6)
    return mu, nu, (V[:, ::-1][:, :dims] / np.sqrt(w + w[0] * min(1, 4 * (dims / len(X)) ** 2))).astype(np.float32)


def project(X, base):
    mu, nu, V = base
    return unit((unit(X - mu) - nu) @ V)


def middles(Z, c, seed=0, rounds=12):
    """k-means on the sphere: c directions around which the vectors gather."""
    rng = np.random.default_rng(seed)
    S = Z[rng.choice(len(Z), min(len(Z), 60 * c), replace=False)]
    C = S[rng.choice(len(S), c, replace=False)].copy()
    for _ in range(rounds):
        a = nearest(S, C)
        o = np.argsort(a, kind="stable")
        cnt = np.bincount(a, minlength=c)
        full = np.flatnonzero(cnt)
        C[full] = np.add.reduceat(S[o], np.concatenate([[0], np.cumsum(cnt[full])[:-1]]), axis=0)
        if len(full) < c:
            C[cnt == 0] = S[rng.choice(len(S), c - len(full), replace=False)]
        C = unit(C)
    return C


def nearest(Z, C, block=8192):
    return np.concatenate([np.argmax(Z[a:a + block] @ C.T, 1) for a in range(0, len(Z), block)]) if len(Z) else np.zeros(0, int)


def _best(S, k):
    """The k highest per line, sorted: (places, values)."""
    p = np.argpartition(-S, k - 1, axis=1)[:, :k] if k < S.shape[1] else np.tile(np.arange(S.shape[1]), (len(S), 1))
    v = np.take_along_axis(S, p, 1)
    o = np.argsort(-v, 1, kind="stable")
    return np.take_along_axis(p, o, 1), np.take_along_axis(v, o, 1)


def neighbours(Z, k=K, probe=14, seed=0, tell=lambda x: None):
    """The k most similar others of every vector: (n x k numbers, n x k similarities). Exact up to 20,000; beyond that only the most promising groups are compared."""
    n = len(Z)
    k = min(k, n - 1)
    if k < 1:
        return np.zeros((n, 0), np.int32), np.zeros((n, 0), np.float32)
    nb, sim = np.zeros((n, k), np.int32), np.zeros((n, k), np.float32)
    if n <= 20000:
        for a in range(0, n, 2048):
            S = Z[a:a + 2048] @ Z.T
            S[np.arange(len(S)), np.arange(a, a + len(S))] = -9
            nb[a:a + 2048], sim[a:a + 2048] = _best(S, k)
            tell(a / n)
        return nb, sim
    c = int(2 * np.sqrt(n))
    C = middles(Z, c, seed)
    g = nearest(Z, C)
    o = np.argsort(g, kind="stable")
    end = np.cumsum(np.bincount(g, minlength=c))
    start = end - np.bincount(g, minlength=c)
    Zo, close = Z[o], np.argpartition(-(C @ C.T), probe, axis=1)[:, :probe]
    for j in range(c):
        here = np.arange(start[j], end[j])
        cand = np.concatenate([np.arange(start[i], end[i]) for i in close[j]])
        if not len(here):
            continue
        W = Zo[cand].T
        for a in range(0, len(here), 1024):
            part = here[a:a + 1024]
            S = Zo[part] @ W
            S[part[:, None] == cand[None]] = -9
            p, v = _best(S, min(k, len(cand)))
            nb[o[part], :p.shape[1]], sim[o[part], :p.shape[1]] = o[cand[p]], v
        tell(j / c)
    return nb, sim


class Near:
    """Short fingerprints of all items on disk (near.f16: one line per item, zeros = not there yet) and how to make them (near.npz)."""

    def __init__(self, svc):
        self.svc, d = svc, svc.cfg.data_dir
        self.file, self.how = os.path.join(d, "near.f16"), os.path.join(d, "near.npz")
        self.base, self.made = None, 0                                  # made: number of items the directions come from
        try:
            z = np.load(self.how)
            self.base, self.made = (z["mu"], z["nu"], z["V"]), int(z["made"])
        except Exception:
            pass

    def _there(self):
        n = os.path.getsize(self.file) // (2 * DIMS) if os.path.exists(self.file) else 0
        return np.memmap(self.file, "<f2", "r", shape=(n, DIMS)) if n else np.zeros((0, DIMS), np.float16)

    def update(self, tell=lambda x: None):
        """Bring the file up to date. New items are added quickly; when the library has grown by a third, everything is made anew."""
        b, feats = self.svc.brain, self.svc.feats
        with b.lock:
            n = b.n
            fs, fc = b.fs[:n].copy(), b.fc[:n].copy()
        got = np.flatnonzero(fc > 0)
        if not len(got):
            return False
        old = self._there()
        if self.base is None or len(got) > 1.33 * self.made or len(old) > n:
            pick = np.sort(fs[np.random.default_rng(0).choice(got, min(SAMPLE, len(got)), replace=False)])
            self.base, self.made, old = basis(feats.rows(pick)[:, :SIG]), len(got), old[:0]
            np.savez(self.how + ".new.npz", mu=self.base[0], nu=self.base[1], V=self.base[2], made=self.made)
            os.replace(self.how + ".new.npz", self.how)
        full = np.zeros((n, DIMS), np.float16)
        full[:len(old)] = old
        todo = got[~full[got].any(1)]
        if len(todo) or len(old) != n:
            todo = todo[np.argsort(fs[todo])]                            # in the order on the disk
            for a in range(0, len(todo), 4096):
                part = todo[a:a + 4096]
                cnt = fc[part]
                at = np.concatenate([[0], np.cumsum(cnt)])
                X = feats.rows(np.repeat(fs[part] - at[:-1], cnt) + np.arange(at[-1]))[:, :SIG]
                if at[-1] > len(part):                                   # scenes: the middle of their frames
                    X = np.add.reduceat(unit(X), at[:-1], axis=0)
                full[part] = project(X, self.base)
                tell(a / len(todo))
            full.tofile(self.file + ".new")
            os.replace(self.file + ".new", self.file)
        return True

    def of(self, rows):
        """Short fingerprints of these items (zeros if not there)."""
        m, rows = self._there(), np.asarray(rows, int)
        out = np.zeros((len(rows), DIMS), np.float32)
        ok = rows < len(m)
        out[ok] = m[rows[ok]]
        return out


class Work:
    """A calculation that takes minutes, in the background. The page asks how far it is."""

    def __init__(self):
        self.task, self.now, self.ended = None, None, False

    @property
    def busy(self):
        return self.task is not None and not self.task.done()

    def start(self, fn):
        """fn: gives something to wait for."""
        self.now = {"step": "", "part": 0.0}

        async def run():
            try:
                await fn()
                self.now = None
            except Exception as exc:  # noqa: BLE001
                if not isinstance(exc, ValueError):
                    log.exception("calculation failed")
                self.now = {"error": str(exc) or type(exc).__name__}
        self.task = asyncio.create_task(run())

    def tell(self, step, a=0.0, b=1.0):
        """For a part of the work that takes the total from a to b."""
        self.now.update(step=step, part=a)

        def at(x):
            if self.ended:                                                  # the service stops: do not keep it waiting
                raise ValueError("stopped")
            self.now.update(part=round(a + (b - a) * x, 3))
        return at


def common(svc, rows, n=8):
    """What do these items have in common? Tags most of them have or surely should have, and the performers.
    {"tags": [{id, name, has, ai, share}], "people": [{id, name, n, has}]}; has and ai: percent in Stash / only suggested."""
    b, p, rows = svc.brain, svc.people, np.asarray(rows, int)
    tags, seen, had = [], {}, {}
    if not len(rows):
        return {"tags": [], "people": []}
    with b.lock:
        for t in b.on_tags():
            h, a = t.has[rows], (t.P[rows] >= 0.6 * FULL) & (t.ans[rows] >= 0)
            share = float((h | a).mean())
            if share >= 0.1:
                P = t.P[: b.n][:: max(1, b.n // 20000)]
                tags.append((share * np.log2(1 + share / max(float((P >= 0.6 * FULL).mean()), 0.002)), share,
                             {"id": t.id, "name": t.name, "has": round(100 * float(h.mean())), "ai": round(100 * float((a & ~h).mean())), "share": round(100 * share)}))
    with p.lock:
        for r in rows.tolist():
            known = p.has.get(r, ())
            for i in known:
                had[i] = had.get(i, 0) + 1
            idx = p.by_row.get(r, ())
            if idx:
                pr = p.prob(p.sim[idx][:, :1])[:, 0]
                for i in {int(p.top[j][0]) for j, q in zip(idx, pr) if q >= 0.5 and p.sim[j][0] > -1} | set(known):
                    if r not in p.deny.get(i, ()):
                        seen[i] = seen.get(i, 0) + 1
            else:
                for i in known:
                    seen[i] = seen.get(i, 0) + 1
        who = [{"id": i, "name": p.info[i]["name"], "n": k, "has": had.get(i, 0)} for i, k in sorted(seen.items(), key=lambda x: -x[1]) if i in p.info and not p.info[i]["private"]]
    return {"tags": [x for _, _, x in sorted(tags, key=lambda x: -x[0])[:n]], "people": who[:n]}
