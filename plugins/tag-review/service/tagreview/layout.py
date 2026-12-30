"""From "these pictures look alike" to a map: positions in the plane where similar items are close, then a cell of its own for everyone.

The method is t-SNE with stronger attraction, which gives clear islands (Böhm, Berens, Kobak 2022), and a second, looser part, in which
neighbours find each other again: with real galleries, 78 % of the ten nearest cells are from the same gallery then, instead of 49 %.
The pushing apart of everything from everything goes through a density grid and FFT (Linderman et al. 2019), so 260,000 items take
about two minutes with numpy alone.
"""

import numpy as np

from . import near

WIDE = 1.8                   # how much wider than high a map is: screens are, too
STEP = 0.5                   # width of a cell of the density grid; 1 is the distance at which attraction and repulsion change
SIZES = [2 ** a * b for a in range(4, 11) for b in (4, 5, 6, 7)]


class _Push:
    """How strongly every item is pushed away by all others."""

    def __init__(self):
        self.g = 0

    def _kernels(self, g):
        d = np.fft.fftfreq(2 * g, 1 / (2 * g)).astype(np.float32) * STEP
        q = 1 / (1 + d[:, None] ** 2 + d[None] ** 2)
        self.g, self.K = g, [np.fft.rfft2(k.astype(np.float32)) for k in (q, q * q * d[None], q * q * d[:, None])]

    def __call__(self, Y, mass):
        low = Y.min(0) - STEP
        P = (Y - low) / STEP
        need = int(P.max()) + 3
        g = next((s for s in SIZES if s >= need), need)
        if g != self.g:
            self._kernels(g)
        I = P.astype(np.int64)
        f = P - I
        at, wx, wy = I[:, 1] * g + I[:, 0], f[:, 0], f[:, 1]
        spots = ((at, (1 - wx) * (1 - wy)), (at + 1, wx * (1 - wy)), (at + g, (1 - wx) * wy), (at + g + 1, wx * wy))
        D = sum(np.bincount(a, w * mass, g * g) for a, w in spots).reshape(g, g).astype(np.float32)
        F = np.fft.rfft2(D, (2 * g, 2 * g))
        out = []
        for K in self.K:
            R = np.fft.irfft2(F * K, (2 * g, 2 * g))[:g, :g].ravel()
            out.append(sum(R[a] * w for a, w in spots))
        return out[0], np.stack(out[1:], 1)


def pull(nb, Y, rounds, tight=4.0, early=0, mass=None, tell=lambda x: None):
    """Move the items: neighbours pull, everything else pushes. tight: how much stronger the pull is than in plain t-SNE; early: rounds with three times that."""
    n, k = nb.shape
    mass = np.ones(n, np.float32) if mass is None else (mass * n / mass.sum()).astype(np.float32)
    total, flat, push = float(mass.sum()), nb.ravel(), _Push()
    Y, V = Y.astype(np.float32).copy(), np.zeros((n, 2), np.float32)
    for r in range(rounds):
        A = np.zeros((n, 2), np.float32)
        for a in range(0, n, 65536):                                    # in parts: these arrays are large
            b = nb[a:a + 65536]
            d = Y[b] - Y[a:a + 65536, None]
            d /= (2 * k) * (1 + np.einsum("ijk,ijk->ij", d, d))[..., None]
            A[a:a + 65536] += d.sum(1)
            for c in (0, 1):
                A[:, c] -= np.bincount(b.ravel(), d[..., c].ravel(), n)
        q, R = push(Y, mass)
        z = float((q * mass).sum()) - float((mass * mass).sum())
        s = tight * (3 if r < early else 1)
        V = (0.5 if r < 20 else 0.8) * V + A + (total / (s * max(z, 1e-3))) * R.astype(np.float32)
        step = np.linalg.norm(V, axis=1, keepdims=True)
        V *= np.minimum(1, 5 / np.maximum(step, 1e-6))
        Y += V
        tell((r + 1) / rounds)
    return Y - Y.mean(0)


def plane(Z, nb, seed=0, tell=lambda x: None):
    """Positions (n x 2) for the vectors Z with neighbours nb. First a rough map of groups, then every item starts at its group."""
    n, rng, nb = len(Z), np.random.default_rng(seed), nb[:, :8]
    c = min(int(2 * np.sqrt(n)), 1200)
    if n < 3000:
        if n < 4:
            return np.arange(2 * n, dtype=np.float32).reshape(n, 2) % 3
        w, V = np.linalg.eigh(np.cov(Z.T).astype(np.float64))
        P = Z @ V[:, -2:].astype(np.float32)
        P = pull(nb, P / max(float(P.std()), 1e-6) + rng.standard_normal((n, 2)).astype(np.float32) * 0.01, 500, early=150, tell=lambda x: tell(0.7 * x))
        return pull(nb, P, 250, tight=1.5, tell=lambda x: tell(0.7 + 0.3 * x))
    C = near.middles(Z, c, seed)
    g = near.nearest(Z, C)
    size = np.bincount(g, minlength=c).astype(np.float32) + 0.1
    w, V = np.linalg.eigh(np.cov(C.T).astype(np.float64))
    P = C @ V[:, -2:].astype(np.float32)
    R = pull(near.neighbours(C, 10)[0], P / P.std() + rng.standard_normal((c, 2)).astype(np.float32) * 0.01, 900, early=200, mass=size, tell=lambda x: tell(0.05 * x))
    # start between the two or three groups that are most alike, not exactly on one
    Y = np.zeros((n, 2), np.float32)
    for a in range(0, n, 8192):
        p, v = near._best(Z[a:a + 8192] @ C.T, 3)
        v = np.exp(12 * (v - v[:, :1]))
        Y[a:a + 8192] = (R[p] * v[..., None]).sum(1) / v.sum(1)[:, None]
    Y = pull(nb, Y + rng.standard_normal((n, 2)).astype(np.float32) * 0.3, 240, early=40, tell=lambda x: tell(0.05 + 0.5 * x))
    return pull(nb, Y, 180, tight=1.5, tell=lambda x: tell(0.55 + 0.45 * x))


def loosen(Y, fill=0.4, full=1.0, rounds=44):
    """Positions in units of map cells, with room for everyone: where more items sit than there are cells, they flow apart and push their
    surroundings outwards, like water that is added there. Islands keep their shape and stay apart."""
    n = len(Y)
    P = Y - np.median(Y, 0)
    wide = np.percentile(np.abs(P), 99) * 2
    P = P * (np.sqrt(n / fill) * 0.8 / max(wide, 1e-6))
    for r in range(rounds):
        h = max(1.5, float(np.ptp(P, 0).max()) / (96, 192, 384, 700)[4 * r // rounds])
        low = P.min(0) - h
        Q = (P - low) / h
        g = int(Q.max()) + 3
        I = Q.astype(np.int64)
        f = Q - I
        at, wx, wy = I[:, 1] * g + I[:, 0], f[:, 0], f[:, 1]
        spots = ((at, (1 - wx) * (1 - wy)), (at + 1, wx * (1 - wy)), (at + g, (1 - wx) * wy), (at + g + 1, wx * wy))
        D = sum(np.bincount(a, w, g * g) for a, w in spots).reshape(g, g) / (full * h * h)
        E = np.clip(2 * (np.sqrt(np.maximum(D, 1)) - 1), 0, 0.5)         # share by which this place grows in this round
        if E.max() < 0.02:
            continue
        d = np.fft.fftfreq(2 * g, 1 / (2 * g)).astype(np.float32)
        K = 1 / (2 * np.pi * np.maximum(d[:, None] ** 2 + d[None] ** 2, 0.5))
        F = np.fft.rfft2(E.astype(np.float32), (2 * g, 2 * g))
        for c, k in ((0, K * d[None]), (1, K * d[:, None])):
            U = np.fft.irfft2(F * np.fft.rfft2(k), (2 * g, 2 * g))[:g, :g].ravel() * h
            P[:, c] += sum(U[a] * w for a, w in spots)
    return P


def widen(P):
    """The longer side lies flat, and the map becomes as wide as WIDE says. Everyone keeps the same amount of room."""
    if len(P) < 3:
        return P
    w, V = np.linalg.eigh(np.cov(P.T))
    s = np.sqrt(WIDE / np.sqrt(max(w[1], 1e-9) / max(w[0], 1e-9)))
    return P @ V[:, ::-1] * np.clip([s, 1 / s], 0.4, 2.5)


def cells(Y):
    """A cell of its own for every item, as close as possible to its position: (columns, rows, width of the map in cells).

    Halve the map again and again. Where one half holds more items than it has cells, the ones nearest to the border move over."""
    P, n = widen(loosen(Y)), len(Y)
    lo, hi = P.min(0), P.max(0)
    level = max(1, int(np.ceil(np.log2(max(float((hi - lo).max()) + 2, np.sqrt(n / 0.7))))))
    P = (P - (lo + hi) / 2) / 2 ** level + 0.5
    node = np.zeros((n, 2), np.int64)                                    # column and row at the depth reached so far
    for d in range(level):
        room = 4 ** (level - d) // 2
        for axis in (0, 1):
            key = (node[:, 0] << 32) | node[:, 1]
            o = np.lexsort((P[:, axis], key))
            first = np.flatnonzero(np.concatenate([[True], np.diff(key[o]) != 0]))
            cnt = np.diff(np.concatenate([first, [n]]))
            grp = np.repeat(np.arange(len(first)), cnt)
            mid = (node[o[first], axis] + 0.5) / 2 ** d
            left = np.add.reduceat((P[o, axis] < mid[grp]).astype(np.int64), first)
            cap = room if axis == 0 else room // 2
            left = np.clip(left, cnt - cap, cap)
            node[o, axis] = node[o, axis] * 2 + (np.arange(n) - first[grp] >= left[grp])
    node -= node.min(0)                                                  # without the empty border
    return node[:, 0].astype(np.uint16), node[:, 1].astype(np.uint16), int(node.max()) + 1
