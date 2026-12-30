"""The maths: one small model per tag, honest percentages and margins. numpy only.

A tag starts with a guess ("prior", a logit) from the picture models. Every answer moves it:
  logit = a * prior + b + w . x        p = sigmoid(A * logit + B)
w starts at zero and is held back by lam, so with few answers the guess stays in charge and with
many answers the tag learns what *this* library means by it.

Before the last step the logit is softened: it moves towards 0 (= 50 %) the less the answers say about
a picture like this one. Without that, a page of nothing but "yes" would make the AI sure of everything.
"""

import numpy as np

Z90 = 1.645                 # margins are 90 % margins
MAX_TRAIN = 1400            # answers used per training (plenty, and keeps it at a few seconds in the background)
LAMS = (0.12, 0.5, 0.03)    # how freely w may move; cross-validation picks one (or none)
FULL_FROM, FULL_MIN = 24, 5  # answers, and answers of each kind, before w is tried
RANK = 8                    # directions kept per tag to tell known pictures from unknown ones
RHO = 0.3                   # pictures of one folder are right or wrong together: this much
GUESS = 4.0                 # the prediction counts like this many answers


def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def logit(p):
    p = np.clip(p, 1e-5, 1 - 1e-5)
    return np.log(p / (1 - p))


def _logloss(y, eta, sw=None):
    v = np.logaddexp(0, np.where(y > 0.5, -eta, eta))
    return float(v.mean() if sw is None else (v * sw).sum() / sw.sum())


def _laplace(K, base, y, sw, iters=30):
    """Newton for logistic regression in the space of the examples: eta = base + K alpha."""
    n = len(y)
    alpha, eta = np.zeros(n), base.astype(np.float64).copy()

    def score(al, et):
        return -0.5 * al @ (et - base) - (sw * np.logaddexp(0, np.where(y > 0.5, -et, et))).sum()

    best = score(alpha, eta)
    for _ in range(iters):
        p = sigmoid(eta)
        s = np.maximum(sw * p * (1 - p), 1e-10)
        r = np.sqrt(s)
        rhs = s * (eta - base) + sw * (y - p)
        B = K * r[:, None] * r[None, :]
        B[np.diag_indices(n)] += 1.0
        step = rhs - r * np.linalg.solve(B, r * (K @ rhs)) - alpha
        t = 1.0
        while t > 1e-3:                                  # halve the step until it helps
            al = alpha + t * step
            et = base + K @ al
            now = score(al, et)
            if now >= best - 1e-9:
                break
            t /= 2
        else:
            break
        done = np.abs(et - eta).max() < 1e-4
        alpha, eta, best = al, et, now
        if done:
            break
    return alpha


PA, PB = 4.0, 0.2           # how firmly a stays at 1 and b at 0


def _fit(K, base, y, sw):
    """alpha, and how much every example says (its weight in the variance)."""
    al = _laplace(K, base, y, sw)
    p = sigmoid(base + K @ al)
    return al, np.maximum(sw * p * (1 - p), 1e-8)


def soften(eta, var):
    """The logit averaged over everything it could still be, not only its middle."""
    return eta / np.sqrt(1 + np.pi / 8 * np.maximum(var, 0))


def _platt_big(z, y, pa=PA, pb=PB):
    """The same for many points (2 x 2 Newton)."""
    a, b = 1.0, 0.0
    for _ in range(40):
        p = sigmoid(a * z + b)
        ga, gb = ((p - y) * z).sum() + pa * (a - 1), (p - y).sum() + pb * b
        s = p * (1 - p)
        haa, hab, hbb = (s * z * z).sum() + pa, (s * z).sum(), s.sum() + pb
        det = haa * hbb - hab * hab
        da, db = (hbb * ga - hab * gb) / det, (haa * gb - hab * ga) / det
        m = max(1.0, abs(da) / 0.5, abs(db) / 2.0)
        a, b = a - da / m, b - db / m
        if abs(da) + abs(db) < 1e-6:
            break
    return float(a), float(b)


def folds(groups, y, k=5, seed=0):
    """Fold per example; near-identical pictures (same group) always share a fold."""
    rng = np.random.default_rng(seed)
    u, inv = np.unique(groups, return_inverse=True)
    pos = np.bincount(inv, weights=y, minlength=len(u))
    neg = np.bincount(inv, weights=1 - y, minlength=len(u))
    load, f = np.zeros((k, 2)), np.zeros(len(u), int)
    for g in sorted(range(len(u)), key=lambda g: (-(pos[g] + neg[g]), rng.random())):
        want = pos[g] >= neg[g]
        j = int(np.argmin(load[:, 0 if want else 1] * 1000 + load.sum(1)))
        f[g] = j
        load[j] += (pos[g], neg[g])
    return f[inv]


def default_model():
    return {"a": 1.0, "b": 0.0, "A": 1.0, "B": 0.0, "w": None, "lam": None, "n": 0, "yes": 0, "U": None, "u": None, "cov": (0.0, 0.0, 0.0, 0.0)}


def variance(m, prior, x2=0.0, XU=None):
    """How unsure the logit still is. x2: squared length of x, XU: x . U (n x RANK)."""
    il, aa, ab, bb = m["cov"]
    v = il * x2 + aa * prior ** 2 + 2 * ab * prior + bb
    if XU is not None and m["u"] is not None:
        v = v - ((XU + np.outer(prior, m["u"][0]) + m["u"][1]) ** 2).sum(1)
    return v


def train(prior, X, y, groups, bg_prior=None, bg_X=None, bg_w=0.15, seed=0):
    """Learn from answers. prior (n,), X (n, d), y 0/1, groups (n,).
    bg_*: random unseen pictures, used as weak "probably not" examples.
    Returns (model, oof) - oof is the honest probability of every answered item: predicted by a
    model that had not seen that item (or its near copies)."""
    prior, y = np.asarray(prior, np.float64), np.asarray(y, np.float64)
    n = len(y)
    m = default_model()
    m.update(n=int(n), yes=int(y.sum()))
    if n == 0:
        return m, np.zeros(0)
    rng = np.random.default_rng(seed)
    keep = np.arange(n)
    if n > MAX_TRAIN:                                    # keep the rarer answer complete if possible
        pos, neg = np.flatnonzero(y > 0.5), np.flatnonzero(y < 0.5)
        a, b = (pos, neg) if len(pos) < len(neg) else (neg, pos)
        a = rng.permutation(a)[:max(MAX_TRAIN // 2, MAX_TRAIN - len(b))]
        keep = np.sort(np.concatenate([a, rng.permutation(b)[:MAX_TRAIN - len(a)]]))
    pr, yy, gg = prior[keep], y[keep], np.asarray(groups)[keep]
    # Unseen pictures as weak "no": without them, a run of nothing but "yes" would lift every picture.
    # The likelier the tag looks on one of them, the less it counts.
    nb = 0 if bg_prior is None else len(bg_prior)
    bp = np.asarray(bg_prior, np.float64) if nb else np.zeros(0)
    bs = bg_w * (1 - sigmoid(bp))
    few = min(yy.sum(), len(yy) - yy.sum())
    f = folds(gg, yy, min(5 if len(yy) < 700 else 3, len(np.unique(gg))), seed)
    many_groups = len(np.unique(f)) > 1

    P = np.concatenate([pr, bp])
    Y = np.concatenate([yy, np.zeros(nb)])
    S = np.concatenate([np.ones(len(yy)), bs])
    fold = np.concatenate([f, np.full(nb, -1)])
    flat = np.outer(P, P) / PA + 1 / PB

    def unseen(K):
        """Every answer predicted without it and without its folder."""
        out = np.zeros(len(yy))
        for k in np.unique(f):
            tr, te = np.flatnonzero(fold != k), np.flatnonzero(f == k)
            if not len(tr):
                out[te] = P[te]
                continue
            T, N = K[np.ix_(tr, tr)], K[np.ix_(te, tr)]
            al, s = _fit(T, P[tr], Y[tr], S[tr])
            var = K[te, te] - (N * np.linalg.solve(T + np.diag(1 / s), N.T).T).sum(1)
            out[te] = soften(P[te] + N @ al, var)
        return out

    best = (None, unseen(flat))
    best_ll = _logloss(yy, best[1])
    if len(yy) >= FULL_FROM and few >= FULL_MIN and many_groups and X is not None:
        XX = np.asarray(X, np.float64)[keep]
        if nb:
            XX = np.vstack([XX, np.asarray(bg_X, np.float64)])
        G = XX @ XX.T
        for lam in LAMS:
            if lam == LAMS[2] and best[0] == LAMS[1]:
                break                                    # holding back more helped, so holding back less will not
            out = unseen(G / lam + flat)
            ll = _logloss(yy, out)
            if ll < best_ll - 0.002:
                best, best_ll = (lam, out), ll
    lam = best[0]
    K = flat if lam is None else G / lam + flat
    al, s = _fit(K, P, Y, S)
    m["a"], m["b"], m["lam"] = 1 + float(P @ al) / PA, float(al.sum()) / PB, lam
    if lam is None:
        c = np.linalg.inv(np.array([[PA + (s * P * P).sum(), (s * P).sum()], [(s * P).sum(), PB + s.sum()]]))
        m["cov"] = (0.0, float(c[0, 0]), float(c[0, 1]), float(c[1, 1]))
    else:
        m["w"] = (XX.T @ al / lam).astype(np.float32)
        r = np.sqrt(s)
        e, Q = np.linalg.eigh(K * r[:, None] * r[None, :])
        C = Q * r[:, None] / np.sqrt(1 + np.maximum(e, 0))
        C = C[:, np.argsort(-((K @ C) ** 2).mean(0))[:RANK]]          # the directions that explain most
        m["cov"] = (1 / lam, 1 / PA, 0.0, 1 / PB)
        m["U"], m["u"] = (XX.T @ C / lam).astype(np.float32), np.stack([P @ C / PA, C.sum(0) / PB])
    z = best[1]
    m["A"], m["B"] = _platt_big(z, yy) if few >= 3 else (1.0, 0.0)
    oof = np.full(n, np.nan)
    oof[keep] = sigmoid(m["A"] * z + m["B"])
    rest = np.isnan(oof)                                 # answers left out of the training: normal prediction
    if rest.any():
        oof[rest] = apply(m, prior[rest], None if m["w"] is None else np.asarray(X)[rest])
    return m, oof


def apply(m, prior, X=None):
    """Probability from the prior logit and the (scaled) fingerprints."""
    if m["w"] is None:
        e, v = m["a"] * prior + m["b"], variance(m, prior)
    else:
        e, v = m["a"] * prior + m["b"] + X @ m["w"], variance(m, prior, (X ** 2).sum(1), X @ m["U"])
    return sigmoid(m["A"] * soften(e, v) + m["B"])


def worth(groups):
    """How many independent answers these are: ten from one folder count less than ten from ten folders."""
    n = len(groups)
    return n / (1 + RHO * ((np.unique(groups, return_counts=True)[1] ** 2).sum() / n - 1)) if n else 0.0


def quality(p, oof, y, groups):
    """How right is the AI about open items (p = their probabilities)? Returns (right, margin, answers behind it), 0..1.

    The answers alone would flatter it, because people answer the surest pictures first. So every
    5 % step is judged by the answers in that step, weighted with the open items it still holds.
    Where answers are missing, the prediction counts like GUESS answers. If it is wrong, it is wrong in
    all steps at once, so that part of the margin adds up; only the part from the answers averages out.
    Added to that: the luck of the draw, which only matters when few items are open."""
    k, ka = np.minimum((p * 20).astype(int), 19), np.minimum((np.nan_to_num(oof) * 20).astype(int), 19)
    c = np.bincount(k, minlength=20).astype(float)
    mean = np.bincount(k, weights=p, minlength=20) / np.maximum(c, 1)
    n, yes = np.zeros(20), np.zeros(20)
    for b in np.unique(ka[c[ka] > 0]):
        i = ka == b
        n[b] = worth(groups[i])
        yes[b] = n[b] * y[i].mean()
    r = (yes + GUESS * mean) / (n + GUESS)
    sd = np.sqrt(np.maximum(r * (1 - r), 0.02) / (n + GUESS + 1))
    w, guess = c / c.sum(), GUESS / (n + GUESS)
    right = float((w * r).sum())
    var = (w * sd * np.sqrt(guess)).sum() ** 2 + (w * w * sd * sd * (1 - guess)).sum() + right * (1 - right) / len(p)
    return right, Z90 * float(np.sqrt(var)), int((c[ka] > 0).sum())


def margin_at(p, oof, y, groups, width=0.15):
    """Margin (in points) for one percentage: how well do the answers around p pin it down?"""
    near = np.abs(oof - p) <= width if len(oof) else np.zeros(0, bool)
    n = worth(groups[near]) if near.any() else 0
    q = (n * float(y[near].mean()) + GUESS * p) / (n + GUESS) if n else p
    q = min(max(q, 0.02), 0.98)
    return int(round(100 * Z90 * np.sqrt(max(q * (1 - q), 0.02) / (n + GUESS))))
