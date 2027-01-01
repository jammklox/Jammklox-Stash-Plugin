"""Shapes with smooth edges at any size, and patterns for backgrounds. Everything is calculated from distances, nothing is a picture.

Sizes are parts of the short side of the picture, so a small preview looks like the big one.
"""

import math

import numpy as np
from PIL import Image

SHAPES = ("rect", "round", "ellipse", "circle", "hexagon", "diamond", "arch", "heart", "star", "slant", "slant2", "blob", "ticket", "torn")
EXACT = ("rect", "round", "circle", "hexagon", "diamond", "slant", "slant2")       # distance() is right everywhere, not only near the edge
PATTERNS = ("plain", "gradient", "glow", "mesh", "rays", "rings", "spiral", "stripes", "dots", "halftone", "checker", "grid", "waves", "hearts", "stars", "bokeh", "paper")


# ------------------------------------------------------------------ shapes
def _polygon(x, y, points, r=0.0):
    """Distance to a convex polygon with rounded corners (points in order)."""
    d = np.full(np.broadcast(x, y).shape, -1e9, np.float32)
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
        nx, ny = y1 - y0, x0 - x1
        k = math.hypot(nx, ny) or 1
        d = np.maximum(d, ((x - x0) * nx + (y - y0) * ny) / k)
    if r <= 0:
        return d
    inner = d + r                                        # round the corners: distance to the polygon that is smaller by r
    out = np.zeros_like(d)
    near = inner > 0
    if near.any():
        X, Y = np.broadcast_arrays(x, y)
        X, Y = X[near], Y[near]
        small = _smaller(points, r)
        best = np.full(X.shape, 1e18, np.float32)
        for (x0, y0), (x1, y1) in zip(small, small[1:] + small[:1]):
            ux, uy = x1 - x0, y1 - y0
            t = np.clip(((X - x0) * ux + (Y - y0) * uy) / max(1e-6, ux * ux + uy * uy), 0, 1)
            best = np.minimum(best, (X - x0 - t * ux) ** 2 + (Y - y0 - t * uy) ** 2)
        out[near] = np.sqrt(best)
    return np.where(near, out, inner) - r


def _smaller(points, r):
    out, n = [], len(points)
    for i in range(n):
        lines = []
        for (x0, y0), (x1, y1) in ((points[i - 1], points[i]), (points[i], points[(i + 1) % n])):
            nx, ny = y1 - y0, x0 - x1
            k = math.hypot(nx, ny) or 1
            lines.append((nx / k, ny / k, (x0 * nx + y0 * ny) / k - r))
        (a, b, c), (d, e, f) = lines
        det = a * e - b * d
        out.append(((c * e - b * f) / det, (a * f - c * d) / det) if abs(det) > 1e-9 else points[i])
    return out


def _heart(x, y):
    """A heart in the box from -1 to 1: a square on its tip with a round cap on both upper sides."""
    u, v = np.abs(x) * 0.854, 0.0735 - y * 0.7805
    return np.minimum(np.maximum((u + np.abs(v)) / math.sqrt(2), 0) - 0.5, np.hypot(u - 0.3536, v - 0.3536) - 0.5) / 0.854


def distance(kind, w, h, r=0.0, seed=0):
    """How far every pixel of a w x h box is outside of the shape (negative: inside). r: radius of the corners in pixels."""
    y, x = np.ogrid[:h, :w]
    x, y = (x + 0.5 - w / 2).astype(np.float32), (y + 0.5 - h / 2).astype(np.float32)
    a, b = w / 2, h / 2
    r = min(r, a, b)
    if kind in ("rect", "round"):
        r = r if kind == "rect" else min(a, b)
        qx, qy = np.abs(x) - a + r, np.abs(y) - b + r
        return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
    if kind == "circle":
        return np.hypot(x, y) - min(a, b)
    if kind == "ellipse":
        k = np.sqrt((x / a) ** 2 + (y / b) ** 2)
        return (k - 1) * k / np.maximum(1e-6, np.sqrt((x / (a * a)) ** 2 + (y / (b * b)) ** 2))
    if kind == "hexagon":                                # pointed at the top if it is high, at the sides if it is wide; fills the box
        p = [(0, -b), (a, -b / 2), (a, b / 2), (0, b), (-a, b / 2), (-a, -b / 2)] if h >= w else [(-a / 2, -b), (a / 2, -b), (a, 0), (a / 2, b), (-a / 2, b), (-a, 0)]
        return _polygon(x, y, p, r)
    if kind == "diamond":
        return _polygon(x, y, [(0, -b), (a, 0), (0, b), (-a, 0)], r)
    if kind in ("slant", "slant2"):
        s = min(0.22 * w, 0.18 * h) * (1 if kind == "slant" else -1)
        s0, s1 = max(0, s), max(0, -s)
        return _polygon(x, y, [(-a + s0, -b), (a - s1, -b), (a - s0, b), (-a + s1, b)], r)
    if kind == "arch":
        t = -b + min(a, 1.1 * b)                         # up to here round
        k = np.hypot(x / a, np.minimum(y - t, 0) / max(1.0, t + b))
        top = (k - 1) * min(a, t + b)
        return np.maximum(np.where(y < t, top, np.abs(x) - a), y - b)
    if kind == "ticket":
        d = np.maximum(np.abs(x) - a, np.abs(y) - b)
        c = 0.12 * min(w, h)
        return np.maximum(d, c - np.hypot(np.abs(x) - a, np.abs(y) - b))
    if kind == "heart":
        return _heart(x / a, y / b) * min(a, b)
    if kind == "star":
        t = np.arctan2(x / a, -y / b)
        k = np.abs((t / (2 * math.pi) * 5 + 0.5) % 1 - 0.5) * 2          # 0 at a tip, 1 in a notch
        inner = 0.46
        ang = math.pi / 5
        rim = inner * math.sin(ang) / (np.sin(ang * k) + inner * np.sin(ang * (1 - k)))
        return (np.hypot(x / a, y / b) - rim) * min(a, b) * 0.8
    if kind == "blob":
        g = np.random.default_rng(seed)
        t = np.arctan2(y / b, x / a)
        rim = 0.86 + sum(float(g.uniform(0.02, 0.075)) / k ** 0.5 * np.cos(k * t + float(g.uniform(0, 6.3))) for k in (2, 3, 4))
        return (np.hypot(x / a, y / b) - np.minimum(rim, 1)) * min(a, b)
    if kind == "torn":
        g, d = np.random.default_rng(seed), np.maximum(np.abs(x) - a, np.abs(y) - b).copy()
        m = 0.02 * min(w, h)

        def ragged(n):
            u = np.linspace(0, 1, n, dtype=np.float32)
            return sum(np.interp(u, np.linspace(0, 1, k), g.uniform(-1, 1, k)) / f for k, f in ((9, 1), (40, 1.6), (180, 3))).astype(np.float32)
        d = np.maximum(d, (np.abs(x) - a + m + 0.5 * m * np.where(x < 0, ragged(h)[:, None], ragged(h)[:, None])))
        return np.maximum(d, (np.abs(y) - b + m + 0.5 * m * np.where(y < 0, ragged(w)[None], ragged(w)[None])))
    raise ValueError("unknown shape: %s" % kind)


def cover(d, width=1.0):
    """Distance -> how much of the pixel is covered (0 to 1)."""
    return np.clip(0.5 - d / width, 0, 1)


def mask(kind, w, h, r=0.0, seed=0):
    if kind == "rect" and r < 0.5:
        return Image.new("L", (w, h), 255)
    return Image.fromarray((cover(distance(kind, w, h, r, seed)) * 255 + 0.5).astype(np.uint8))


# ------------------------------------------------------------------ patterns
def _tile(x, y, s, turn=0.0):
    """Coordinates within cells of size s, every second row shifted, and the number of the cell."""
    row = np.floor(y / s)
    x = x / s + 0.5 * (row % 2)
    return x - np.floor(x) - 0.5, y / s - row - 0.5, np.floor(x), row


def pattern(kind, w, h, seed=0, size=1.0, angle=0.0, at=(0.5, 0.5)):
    """A picture (h, w) of numbers from 0 (first color) to 1 (second color). size: 1 = normal, 2 = twice as coarse. at: the middle of rays, rings ..."""
    if kind in ("glow", "mesh", "bokeh") and max(w, h) > 1280:          # soft ones: small and enlarged looks the same and is much quicker
        k = 1280 / max(w, h)
        return np.asarray(Image.fromarray(pattern(kind, round(w * k), round(h * k), seed, size, angle, at).astype(np.float32)).resize((w, h), Image.BICUBIC))
    m, g = min(w, h), np.random.default_rng(seed)
    y, x = np.ogrid[:h, :w]
    x, y = ((x + 0.5) / m).astype(np.float32), ((y + 0.5) / m).astype(np.float32)
    W, H, px = w / m, h / m, 1.0 / m
    cx, cy = at[0] * W, at[1] * H
    t = math.radians(angle)
    c, s = math.cos(t), math.sin(t)

    def edge(v, soft=1.0):                               # v in parts of the short side: 0 below, 1 above, one pixel in between
        return np.clip(v / (px * soft) + 0.5, 0, 1)
    if kind == "plain":
        return np.zeros((h, w), np.float32)
    if kind == "gradient":
        reach = abs(W * s) + abs(H * c)
        return np.clip(((x - W / 2) * s + (y - H / 2) * c) / reach + 0.5, 0, 1) * np.ones((h, w), np.float32)
    if kind == "glow":
        d = np.hypot(x - cx, y - cy) / (0.75 * math.hypot(W, H))
        return np.clip(1 - d, 0, 1) ** 1.6
    if kind == "mesh":
        a, b = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32) + 1e-3
        for _ in range(6):
            px_, py_, v, r = g.uniform(0, W), g.uniform(0, H), g.uniform(0, 1), g.uniform(0.25, 0.6) * max(W, H)
            k = np.exp(-((x - px_) ** 2 + (y - py_) ** 2) / (r * r))
            a, b = a + v * k, b + k
        return np.clip((a / b - 0.15) * 1.4, 0, 1)
    X, Y = x - cx, y - cy
    if kind == "rays":
        n = max(4, round(14 / size))
        r, a = np.hypot(X, Y), np.arctan2(Y, X) + t
        k = np.abs((a * n / (2 * math.pi)) % 1 - 0.5) - 0.25
        return edge(k * 2 * math.pi / n * np.maximum(r, px), 1.0)
    if kind in ("rings", "spiral"):
        r, p = np.hypot(X, Y), 0.16 * size
        turns = np.arctan2(Y, X) / (2 * math.pi) * (1 if kind == "spiral" else 0) * 2
        if kind == "spiral":                             # gets wider to the outside, two arms
            r = np.sqrt(np.maximum(r, 0)) * 0.75
        k = np.abs((r / p + turns) % 1 - 0.5) - 0.25
        grow = p if kind == "rings" else p * 2 * np.maximum(r, 0.02) / 0.75 ** 2
        return edge(k * grow, 1.0)
    u, v = X * c + Y * s, -X * s + Y * c
    if kind == "stripes":
        p = 0.09 * size
        return edge((np.abs(u / p % 1 - 0.5) - 0.25) * p)
    if kind == "waves":
        p = 0.10 * size
        return edge((np.abs((v + 0.025 * size * np.sin(u * 2 * math.pi / (0.32 * size))) / p % 1 - 0.5) - 0.27) * p)
    if kind == "checker":
        p = 0.11 * size
        a, b = (np.abs(u / p % 2 - 1) - 0.5) * p, (np.abs(v / p % 2 - 1) - 0.5) * p
        a, b = edge(a), edge(b)
        return a * (1 - b) + b * (1 - a)
    if kind == "grid":
        p = 0.085 * size
        return np.maximum(edge(0.0016 * size + px / 2 - np.abs((u / p + 0.5) % 1 - 0.5) * p), edge(0.0016 * size + px / 2 - np.abs((v / p + 0.5) % 1 - 0.5) * p))
    if kind == "dots":
        a, b, _, _ = _tile(u, v, 0.06 * size)
        return edge((0.24 - np.hypot(a, b)) * 0.06 * size)
    if kind == "halftone":                               # big dots on one side, small ones on the other
        p = 0.034 * size
        a, b, _, _ = _tile(u, v, p)
        k = np.clip((y - 0.25 * H) / (0.75 * H), 0, 1)
        return edge((0.62 * k - np.hypot(a, b)) * p)
    if kind in ("hearts", "stars"):
        p = 0.13 * size
        a, b, i, j = _tile(u, v, p)
        k = 0.24 + 0.10 * np.sin(i * 12.9898 + j * 78.233)
        a, b = a / k, b / k
        if kind == "hearts":
            return np.clip(0.5 - _heart(a, b) * k * p / px, 0, 1)
        q = np.abs(a) + np.abs(b) + 3.2 * np.minimum(np.abs(a), np.abs(b))      # four rays
        return np.clip(0.5 - (q - 0.95) / (px / p / k * 2.5), 0, 1)
    if kind == "bokeh":
        out = np.zeros((h, w), np.float32)
        for _ in range(26):
            r = g.uniform(0.02, 0.13) * size
            d = np.hypot(x - g.uniform(0, W), y - g.uniform(0, H))
            b = g.uniform(0.004, 0.02)
            out += g.uniform(0.15, 0.5) * np.clip((r - d) / b + 0.5, 0, 1) * (0.7 + 0.3 * np.clip(d / r, 0, 1) ** 4)
        return np.clip(out, 0, 1)
    if kind == "paper":
        k = max(1, round(m / 540))
        n = g.normal(0, 1, (h // k + 2, w // k + 2)).astype(np.float32)
        soft = np.asarray(Image.fromarray(n[::6, ::6]).resize((n.shape[1], n.shape[0]), Image.BICUBIC))
        return np.clip(0.5 + 0.10 * np.asarray(Image.fromarray(n + 1.6 * soft).resize((w, h), Image.BILINEAR)), 0, 1)
    raise ValueError("unknown pattern: %s" % kind)
