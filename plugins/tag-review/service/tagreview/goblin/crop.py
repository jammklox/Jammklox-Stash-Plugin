"""Where in the picture it happens: one steady part of the picture for every shot.

GoblinScript's automatic crop (Copyright (c) 2026 ofs69, MIT, see LICENSE). The model's own attention is sampled every few
seconds. It says how large the part is and roughly where; which of a few places nearby is best is decided by how sure the
model is there. A part is (x, y, width, height) as fractions of the picture, and changes only at a cut.
"""

import numpy as np

GRID, SUB = 24, 4                        # the attention has 24 x 24 cells; edges are read four times finer
FLOOR, MASS, SHARP, EDGE = 75.0, 0.6, 10, 10.0
LEAST, WHOLE = 0.6667, 0.88              # smallest part; from here on it stays the whole picture
VOTES = 16                               # rows a shot needs to decide for itself
MARGIN, SURE, STEP = 0.03, 0.88, 2.0 / GRID      # another place has to be so much better; so sure: do not search; how far away the others are
EVERY = 448                              # frames from one sample to the next (15 s), a multiple of 64: the main pass can use them again
FULL = (0.0, 0.0, 1.0, 1.0)


def vote(gate):
    """The attention (8 x 24 x 24) in one row -> [x0, x1, y0, y1, how sharp] of the smallest area with 60 % of it."""
    g = gate.astype(np.float64)
    g = g / (g.sum((1, 2), keepdims=True) + 1e-9)
    m = (g * np.sort(g.reshape(len(g), -1), 1)[:, -SHARP:].sum(1)[:, None, None]).sum(0)
    m = m / (m.sum() + 1e-9)
    m = np.clip(m - np.percentile(m, FLOOR), 0.0, None)
    m = m / (m.sum() + 1e-9)
    sharp = float(np.sort(m, None)[-SHARP:].sum())
    n = GRID * SUB
    f = np.clip((np.arange(n) + 0.5) / SUB - 0.5, 0.0, GRID - 1.0)
    i = np.floor(f).astype(int)
    j, t = np.minimum(i + 1, GRID - 1), f - i
    r = m[i] * (1 - t)[:, None] + m[j] * t[:, None]
    fine = r[:, i] * (1 - t) + r[:, j] * t
    if fine.max() <= 0:
        return [0.0, 1.0, 0.0, 1.0, sharp]
    fine = fine / fine.sum()
    s = np.sort(fine, None)[::-1]
    y, x = np.where(fine >= s[min(int((np.cumsum(s) < MASS).sum()), len(s) - 1)])
    return [x.min() / n, (x.max() + 1) / n, y.min() / n, (y.max() + 1) / n, sharp]


def bright(frame):
    """The brightest value in every line and in every column."""
    v = frame.max(2)
    return np.stack([v.max(1), v.max(0)])


def picture(lines):
    """The picture without black bars: (x0, x1, y0, y1). lines: what bright() gave for all samples, put together."""
    def span(v):
        k = np.flatnonzero(v > 26)
        return (k[0] / len(v), (k[-1] + 1) / len(v)) if len(k) else (0.0, 0.0)
    (y0, y1), (x0, x1) = span(lines[0]), span(lines[1])
    return (0.0, 1.0, 0.0, 1.0) if x1 - x0 < LEAST or y1 - y0 < LEAST else (x0, x1, y0, y1)


def _into(start, side, p0, p1):
    v = (p0 + p1 - side) / 2 if p1 - side < p0 else min(max(start, p0), p1 - side)
    return float(min(max(v, 0.0), max(1.0 - side, 0.0)))


def part(votes, pic):
    """The part that the sharper half of the votes wants."""
    b = votes[votes[:, 4] >= np.sort(votes[:, 4])[len(votes) // 2]]
    m = 1.0 / GRID
    x0, y0 = (max(float(np.percentile(b[:, k], EDGE)) - m, p) for k, p in ((0, pic[0]), (2, pic[2])))
    x1, y1 = (min(float(np.percentile(b[:, k], 100 - EDGE)) + m, p) for k, p in ((1, pic[1]), (3, pic[3])))
    side = min(max(x1 - x0, y1 - y0, LEAST), 1.0)
    if side >= WHOLE:
        return FULL
    return (_into((x0 + x1 - side) / 2, side, pic[0], pic[1]), _into((y0 + y1 - side) / 2, side, pic[2], pic[3]), side, side)


def places(rect, pic):
    """Other places for a part of the same size."""
    x, y, w, h = rect
    out = [rect]
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1)):
        c = (_into(x + dx * STEP, w, pic[0], pic[1]), _into(y + dy * STEP, h, pic[2], pic[3]), w, h)
        if not any(abs(o[0] - c[0]) < 1e-5 and abs(o[1] - c[1]) < 1e-5 for o in out):
            out.append(c)
    return out[1:]


def crop_filter(rect, w, h):
    """For ffmpeg, in a picture of w x h. "" for the whole picture."""
    if rect[2] >= 1 - 1e-6 and rect[3] >= 1 - 1e-6:
        return ""
    cw, ch = (min(max(int(np.floor(r * s / 2.0 + 0.5)) * 2, 2), s // 2 * 2) for r, s in ((rect[2], w), (rect[3], h)))
    return "crop=%d:%d:%d:%d" % (cw, ch, min(int(np.floor(rect[0] * w + 0.5)), w - cw), min(int(np.floor(rect[1] * h + 0.5)), h - ch))


def samples(n):
    """Frames where a sample of 66 frames begins."""
    return list(range(0, max(0, n - 66), EVERY)) or [0]


def shots(cuts, n):
    """Frames where a shot begins (cuts in seconds, 30 frames a second)."""
    return [0] + sorted({f for f in (int(np.floor(t * 30 + 0.5)) for t in cuts) if 0 < f < n})


def decide(votes, frames, starts, pic):
    """One part per shot. votes: a line per sampled row, frames: its frame, starts: where the shots begin. A shot with too few votes takes what the whole video wants."""
    of, every = np.searchsorted(starts, frames, "right") - 1, part(votes, pic)
    return [part(votes[of == s], pic) if (of == s).sum() >= VOTES else every for s in range(len(starts))]


def merge(rects, starts):
    """[(first frame, part)], without a new entry where nothing changes."""
    out = []
    for s, r in zip(starts, rects):
        if not out or out[-1][1] != r:
            out.append((s, r))
    return out
