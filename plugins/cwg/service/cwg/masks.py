"""Whose pixels are these? From three small models to one clean mask per person.

  RTMO        finds people and 17 points of each body
  MobileSAM   fills exactly this body, prompted with the box and the points, but its edges are coarse
  MODNet      knows fine edges and hair, but not whose they are, and sometimes it loses an arm

fuse() takes the body from MobileSAM and the edges from MODNet. Everything here works on arrays (height, width) from 0 to 1.
Only numpy and Pillow, so the tests need no models.
"""

import numpy as np
from PIL import Image

NOSE, EYES, EARS, SHOULDERS, ELBOWS, WRISTS, HIPS, KNEES, ANKLES = 0, (1, 2), (3, 4), (5, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 16)
SEEN = 0.45                      # a point of the body counts from this score on
HAIR = -6.0                      # hair is something MobileSAM is not sure about (this or more), other things it rules out
WORK = 1280                      # masks are made and stored with this long side; the renderer fits them to the original's edges
CLEAN = 0.35                     # what neat() and touching() have to leave of a cutout so that the generator uses it


# ------------------------------------------------------------------ arrays
def box_mean(a, r):
    """Mean over a square of 2 r + 1 pixels, at the border over what is there."""
    r, out = int(r), np.asarray(a, np.float32)
    if r < 1:
        return out
    for ax in (1, 0):
        n, c = out.shape[ax], np.cumsum(out, ax, dtype=np.float32)
        k = min(r, n - 1)
        s, at = np.empty_like(c), (lambda x, y: (slice(x, y), slice(None)) if ax == 0 else (slice(None), slice(x, y)))
        if n > 2 * k + 1:
            s[at(0, k + 1)] = c[at(k, 2 * k + 1)]
            s[at(k + 1, n - k)] = c[at(2 * k + 1, n)] - c[at(0, n - 2 * k - 1)]
            s[at(n - k, n)] = c[at(n - 1, n)] - c[at(n - 2 * k - 1, n - k - 1)]
        else:
            i = np.arange(n)
            s[...] = c.take(np.minimum(i + k, n - 1), ax)
            low = i - k - 1
            s[at(int((low < 0).sum()), n)] -= c.take(low[low >= 0], ax)
        i = np.arange(n)
        count = (np.minimum(i + k, n - 1) - np.maximum(i - k, 0) + 1).astype(np.float32)
        out = s / (count[:, None] if ax == 0 else count)
    return out


def grow(m, r):
    return box_mean(m > 0.5, r) > 0.5 / (2 * int(r) + 1) ** 2 if r >= 1 else m > 0.5


def shrink(m, r):
    return ~grow(~(m > 0.5), r)


def step(a, lo, hi):
    """0 below lo, 1 above hi, smooth in between."""
    t = np.clip((a - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def fit_edges(guide, a, r, eps=1e-4):
    """Guided filter: the mask follows the edges of the picture (guide: its brightness)."""
    g, a = guide.astype(np.float32), a.astype(np.float32)
    mg, ma = box_mean(g, r), box_mean(a, r)
    k = (box_mean(g * a, r) - mg * ma) / (box_mean(g * g, r) - mg * mg + eps)
    return np.clip(box_mean(k, r) * g + box_mean(ma - k * mg, r), 0, 1)


def scaled(a, w, h, how=Image.BILINEAR):
    return np.asarray(Image.fromarray(np.asarray(a, np.float32)).resize((w, h), how), np.float32) if a.shape != (h, w) else a


def gray(im):
    return np.asarray(im.convert("L"), np.float32) / 255


def islands(m):
    """Connected areas of a mask: (labels, sizes), 0 = not in the mask. Row by row over runs, so it is quick without scipy."""
    m = np.asarray(m, bool)
    up, runs, last = [], [], []

    def root(i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i
    for y in range(m.shape[0]):
        d = np.flatnonzero(np.diff(np.concatenate([[0], m[y].astype(np.int8), [0]])))
        now = []
        for a, b in zip(d[::2].tolist(), d[1::2].tolist()):
            i = len(up)
            up.append(i)
            for a2, b2, j in last:
                if a2 < b and b2 > a:
                    up[root(j)] = root(i)
            now.append((a, b, i))
            runs.append((y, a, b, i))
        last = now
    names, out = {}, np.zeros(m.shape, np.int32)
    for y, a, b, i in runs:
        out[y, a:b] = names.setdefault(root(i), len(names) + 1)
    return out, np.bincount(out.reshape(-1), minlength=len(names) + 1)


# ------------------------------------------------------------------ bodies
def head_of(points):
    """Middle and size of the head in pixels, or None. points: 17 x (x, y, score)."""
    p = np.asarray(points, np.float32)
    ok = p[:, 2] > SEEN
    top = [i for i in (NOSE, *EYES, *EARS) if ok[i]]
    if not top:
        return None
    mid = p[top, :2].mean(0)
    size = [0.0]
    if ok[EARS[0]] and ok[EARS[1]]:
        size.append(float(np.hypot(*(p[EARS[0], :2] - p[EARS[1], :2]))))
    if ok[NOSE]:
        size += [1.6 * float(np.hypot(*(p[e, :2] - p[NOSE, :2]))) for e in EARS if ok[e]]
    if ok[SHOULDERS[0]] and ok[SHOULDERS[1]]:
        size.append(0.42 * float(np.hypot(*(p[SHOULDERS[0], :2] - p[SHOULDERS[1], :2]))))
    return (float(mid[0]), float(mid[1]), max(size)) if max(size) > 2 else None


def fuse(guide, logits, edges, people):
    """guide: brightness; logits: MobileSAM's answer per person; edges: MODNet's mask or None; people: [{box, points}] in pixels.
    Returns one mask per person."""
    h, w = guide.shape
    out = []
    for i, (L, who) in enumerate(zip(logits, people)):
        whole = np.zeros((h, w), np.float32)
        out.append(whole)
        b = bounds(L, 0.0)                                                               # only around the body: less to calculate
        if b is None:
            continue
        head = head_of(who["points"]) if edges is not None else None
        x0, y0, x1, y1 = b[0] * w, b[1] * h, b[2] * w, b[3] * h
        if head:
            x0, y0, x1, y1 = min(x0, head[0] - 2.4 * head[2]), min(y0, head[1] - 2.4 * head[2]), max(x1, head[0] + 2.4 * head[2]), max(y1, head[1] + 2.4 * head[2])
        m = 8 + 0.06 * max(x1 - x0, y1 - y0)
        x0, y0, x1, y1 = int(max(0, x0 - m)), int(max(0, y0 - m)), int(min(w, x1 + m)), int(min(h, y1 + m))
        cut = (slice(y0, y1), slice(x0, x1))
        pts = np.asarray(who["points"], np.float32).copy()
        pts[:, :2] -= (x0, y0)
        whole[cut] = _one(guide[cut], [x[cut] for x in logits], i, None if edges is None else edges[cut], pts, head and (head[0] - x0, head[1] - y0, head[2]))
    return out


def _one(guide, logits, i, edges, points, head):
    h, w = guide.shape
    P = [1 / (1 + np.exp(-np.clip(x, -20, 20))) for x in logits]
    L, S = logits[i], P[i]
    body = S > 0.5
    size = float(np.sqrt(body.sum()))
    inner, outer = max(2, round(0.018 * size)), max(3, round(0.03 * size))
    a = snug = step(fit_edges(guide, S, max(3, round(0.012 * size))), 0.25, 0.75)        # MobileSAM's own edge, fitted to the picture
    core, near = shrink(body, inner), grow(body, outer)
    if edges is not None:
        # Where MODNet agrees that there is a person right behind the edge, its edge is the better one.
        weight = core.astype(np.float32)
        there = box_mean(weight, 2 * outer)
        trust = step(box_mean(edges * weight, 2 * outer) / (there + 1e-4), 0.55, 0.9) * (there > 0.004)
        a = trust * edges + (1 - trust) * snug
    sure = step(box_mean(L, 2), 0.0, 3.0)                                                # half-sure areas are things in front of the body
    a = np.where(core, np.maximum(a, sure), a) * near
    if head:                                                                             # hair: may reach further than MobileSAM thinks
        y, x = np.ogrid[:h, :w]
        zone = 1 - step(np.hypot(x - head[0], y - head[1]) / head[2], 1.7, 2.3)
        a = np.maximum(a, edges * zone * step(box_mean(L, 2), HAIR - 3, HAIR))
    for j, other in enumerate(P):
        if j != i:
            a = a * (1 - step(other - S, 0.0, 0.5))                                      # the pixels of somebody else
    return tidy(a, points)


def tidy(a, points=(), least=0.03):
    """Without crumbs: keeps what is big or has a point of the body in it, and fills pinholes."""
    h, w = a.shape
    k = max(1, round(max(h, w) / 400))
    small = a[::k, ::k] > 0.5
    lab, n = islands(small)
    if len(n) < 2:
        return a
    good = np.flatnonzero(n >= least * n[1:].max())
    keep = np.zeros(len(n), bool)
    keep[good] = True
    for x, y, s in points:
        if s > SEEN and 0 <= y < h and 0 <= x < w:
            keep[lab[min(int(y) // k, lab.shape[0] - 1), min(int(x) // k, lab.shape[1] - 1)]] = True
    keep[0] = False
    want = scaled(box_mean(keep[lab], 2), w, h)                                         # also the soft edge around what is kept
    a = a * step(want, 0.0, 0.08)
    lab, n = islands(~(a[::k, ::k] > 0.5))
    if len(n) > 2:                                                                       # holes smaller than half a percent of the body
        hole = np.flatnonzero(n < 0.0015 * small.sum())
        hole = hole[hole > 0]
        if len(hole):
            a = np.maximum(a, step(scaled(np.isin(lab, hole).astype(np.float32), w, h), 0.3, 0.7))
    return a.astype(np.float32)


def neat(a):
    """How clean does a mask look? 1 = one body with a crisp edge; loose pieces, wide half-transparent areas and frayed edges cost."""
    b = bounds(a, 0.3)
    if b is None:
        return 0.0
    h, w = a.shape
    a = a[int(b[1] * h):int(b[3] * h) + 1, int(b[0] * w):int(b[2] * w) + 1]
    m = a > 0.5
    rim = float((m[1:] != m[:-1]).sum() + (m[:, 1:] != m[:, :-1]).sum()) + 1
    n = islands(m[::2, ::2])[1][1:]
    loose = 1 - n.max() / n.sum() if len(n) else 1.0
    soft, frayed = float(((a > 0.12) & (a < 0.88)).sum()) / rim, rim / float(np.sqrt(m.sum()) + 1)
    return round(float(np.clip(1 - 6 * loose - 0.3 * np.clip((soft - 3) / 4, 0, 1) - 0.3 * np.clip((frayed - 11) / 6, 0, 1), 0, 1)), 3)


def touching(a, others):
    """Which part of this body's outline runs along somebody else (0 to 1)? There it is cut through things in front of it or behind it."""
    m = a > 0.5
    rim = np.zeros(m.shape, bool)
    rim[1:] |= m[1:] != m[:-1]
    rim[:, 1:] |= m[:, 1:] != m[:, :-1]
    if not len(others) or not rim.any():
        return 0.0
    return float((rim & grow(np.max(others, 0), max(2, round(0.008 * float(m.sum()) ** 0.5)))).sum() / rim.sum())


def bounds(a, least=0.1):
    """The box (x0, y0, x1, y1), in parts of the picture, around everything in the mask. None: it is empty."""
    ys, xs = np.flatnonzero((a > least).any(1)), np.flatnonzero((a > least).any(0))
    if not len(ys):
        return None
    h, w = a.shape
    return [round(float(xs[0]) / w, 4), round(float(ys[0]) / h, 4), round(float(xs[-1] + 1) / w, 4), round(float(ys[-1] + 1) / h, 4)]
