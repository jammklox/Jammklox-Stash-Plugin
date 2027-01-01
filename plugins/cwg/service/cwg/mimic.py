"""The style of a picture the user likes, as numbers: colors, light, frame, grain, how many panels. No AI, and no pixel of it is kept.

  study(picture)  -> {palette, tone, grain, vignette, border, line, panels, row}
  tone is what render._like() needs: brightness at a few steps, the tint from dark to bright, how strong the colors are.
"""

import json
import math
import time

import numpy as np
from PIL import Image

from . import colors as C
from . import masks as K
from . import recipe as P
from . import render as R

USE = ("colors", "tone", "frame", "layout")              # what of a style can be taken over


def study(im):
    im = im.convert("RGB")
    k = min(1.0, 640 / max(im.size))
    small = im.resize((max(8, round(im.width * k)), max(8, round(im.height * k))), Image.LANCZOS, None, 3.0)
    a = np.asarray(small, np.float32) / 255
    b, line = frame(a)
    a = a[b:a.shape[0] - b, b:a.shape[1] - b]
    inner = Image.fromarray((a * 255).astype(np.uint8))
    n, row = panels(a)
    return {"palette": palette(a, inner), "tone": tone(inner), "grain": grain(im), "vignette": vignette(a) if n == 1 else 0, "border": round(b / min(small.size), 4), "line": line, "panels": n, "row": row}


def frame(a):
    """(width in pixels, color) of a plain frame around the picture. (0, None): there is none."""
    h, w = a.shape[:2]
    most, wide, color = int(0.14 * min(h, w)), [], []
    for side in (a, a[::-1], a.transpose(1, 0, 2), a[:, ::-1].transpose(1, 0, 2)):
        first, n = side[0].mean(0), 0
        while n <= most and side[n].std(0).max() < 0.025 and np.abs(side[n].mean(0) - first).max() < 0.035:
            n += 1
        wide.append(n)
        color.append(first)
    if min(wide) < max(2, 0.006 * min(h, w)) or max(wide) > most or max(np.abs(c - color[0]).max() for c in color) > 0.07:
        return 0, None                                   # no frame, or just a plain ground
    return min(wide), C.hexa(255 * np.mean(color, 0))


def panels(a, deep=0):
    """(how many pictures this one consists of, are they all next to each other?): looks for straight lines from border to border."""
    h, w = a.shape[:2]
    if deep > 2 or min(h, w) < 50:
        return 1, True
    g = a.mean(2)
    for axis, n in ((1, w), (0, h)):
        jump = (np.abs(np.diff(g, axis=axis)) > 0.06).mean(1 - axis)
        at, last = [], 0.1 * n
        for x in np.flatnonzero(jump > 0.7):
            if x < 0.9 * n:
                if x - last > 0.1 * n or not at and x >= last:
                    at.append([x, x + 1])
                elif at:
                    at[-1][1] = x + 1                    # the other side of the gap between two pictures
                last = x
        if at:
            edges = [0, *(v for p in at for v in p), n]
            parts = [panels(a[:, p:q] if axis else a[p:q], deep + 1) for p, q in zip(edges[::2], edges[1::2])]
            return sum(p[0] for p in parts), axis == 1 and all(p[0] == 1 for p in parts)
    return 1, True


def tone(im):
    """What render._like() gives to other pictures."""
    y, cb, cr = im.convert("YCbCr").split()
    l_, c = np.asarray(y, np.float32).ravel() / 255, np.stack([np.asarray(v, np.float32).ravel() / 255 - 128 / 255 for v in (cb, cr)], 1)
    c[np.abs(c).max(1) < 1.5 / 255] = 0                  # JPEG gives gray pictures a hint of color
    mid = np.linspace(0, 1, 5)
    w = np.maximum(0, 1 - np.abs(l_[:, None] - mid[None]) * 4) + 1e-6            # every pixel counts for the two nearest steps
    n = w.sum(0)
    run = (w.T @ c) / n[:, None]
    share = np.minimum(1, n / (0.02 * len(l_)))[:, None]                          # hardly any pixel that dark or bright: rather the average
    run = run * share + c.mean(0) * (1 - share)
    at = np.stack([np.interp(l_, mid, run[:, j]) for j in range(2)], 1)
    return P.tone({"y": R.brightness(y.histogram()), "c": run.tolist(), "s": math.sqrt(float(((c - at) ** 2).sum(1).mean()))})


def palette(a, im):
    """Ground, second ground, text and two accents out of the colors of a picture."""
    found = [(h, s, *C.lch(h)) for h, s in C.dominant(im, 6)]
    lab = C.oklab(a[::2, ::2].reshape(-1, 3))
    dark = float(np.median(lab[:, 0])) < 0.62
    low = [f for f in found if (f[2] < 0.55) == dark] or found
    _, _, L, col, hue = max(low, key=lambda f: f[1])
    bg = C.make(min(0.34, max(0.10, L)) if dark else max(0.86, min(0.985, L)), col, hue)
    rest = [f for f in found if abs(f[2] - L) + abs(f[3] - col) > 0.07]
    _, _, L2, col2, hue2 = max(rest, key=lambda f: f[1] * (1.5 if (f[2] < 0.7) == dark else 1)) if rest else (0, 0, L + (0.14 if dark else -0.1), col, hue)
    bg2 = C.make(min(0.58, max(0.2, L2)) if dark else max(0.68, min(0.93, L2)), col2, hue2)
    # The strongest colors are often in few pixels only: a sign, a lip, a lamp.
    strong = np.hypot(lab[:, 1], lab[:, 2])
    top = lab[strong >= np.quantile(strong, 0.96)]
    first = top.mean(0)
    far = np.abs((np.degrees(np.arctan2(top[:, 2], top[:, 1]) - math.atan2(first[2], first[1])) + 180) % 360 - 180)
    spots = [(0.05, first)] + ([(0.03, top[far > 45].mean(0))] if (far > 45).mean() > 0.12 else [])
    hot = [(s, L, c, h) for _, s, L, c, h in found] + [(s, float(v[0]), float(math.hypot(v[1], v[2])), math.degrees(math.atan2(v[2], v[1])) % 360) for s, v in spots]
    _, L3, c3, h3 = max(hot, key=lambda f: f[2] * (0.35 + math.sqrt(f[0])))
    if c3 < 0.035:                                       # no color at all
        accent, accent2 = C.make(0.86 if dark else 0.34, 0, 0), C.make(0.68 if dark else 0.5, 0, 0)
    else:
        accent = C.make(min(0.85, max(0.58, L3)) if dark else min(0.62, max(0.4, L3)), c3, h3)
        other = [f for f in hot if f[2] > 0.05 and abs((f[3] - h3 + 180) % 360 - 180) > 35]
        o = max(other, key=lambda f: f[2] * (0.35 + math.sqrt(f[0]))) if other else None
        accent2 = C.make(min(0.88, max(0.6, o[1])) if dark else min(0.6, max(0.42, o[1])), o[2], o[3]) if o else C.mix(accent, "#ffffff" if dark else "#101014", 0.45)
    fg = C.make(0.97, min(0.012, col), hue) if dark else C.make(0.22, min(0.05, col), hue)
    return {"scheme": "copy", "bg": bg, "bg2": bg2, "fg": C.readable(fg, bg, 7), "accent": C.readable(accent, bg, 3.2), "accent2": C.readable(accent2, bg, 3)}


def grain(im):
    """0 to 0.6: fine noise in the calm places of the picture, in its real size."""
    w, h, s = im.width, im.height, 640
    im = im.crop((max(0, (w - s) // 2), max(0, (h - s) // 2), min(w, (w + s) // 2), min(h, (h + s) // 2)))
    g = np.asarray(im.convert("L"), np.float32)
    if min(g.shape) < 64:
        return 0
    fine = g - K.box_mean(g, 1)
    n, m = g.shape[0] // 16, g.shape[1] // 16
    cut = lambda v: v[:n * 16, :m * 16].reshape(n, 16, m, 16)  # noqa: E731
    std, mean = cut(fine).std((1, 3)).ravel(), cut(g).mean((1, 3)).ravel()
    std = std[(mean > 40) & (mean < 215)]
    return round(min(0.6, max(0.0, (float(np.percentile(std, 20)) - 1.6) / 15)), 2) if len(std) > 20 else 0


def vignette(a):
    """0 to 0.7: are all four corners darker than the middle?"""
    g, (h, w) = a.mean(2), a.shape[:2]
    y, x = np.ogrid[:h, :w]
    d = np.hypot((x + 0.5) / w - 0.5, (y + 0.5) / h - 0.5) / 0.7071
    mid = float(g[(d > 0.3) & (d < 0.6)].mean()) + 1e-3
    far = d > 0.86
    corners = [float(g[far & (((x < w / 2) == left) & ((y < h / 2) == top))].mean()) / mid for left in (True, False) for top in (True, False)]
    return round(min(0.7, 0.9 * (1 - sum(corners) / 4)), 2) if max(corners) < 0.85 else 0


class Manners:
    """The copied styles the user has kept."""

    def __init__(self, store):
        self.store = store

    def table(self):
        return [dict(json.loads(s), id=i, name=n) for i, n, s in self.store.q("SELECT id, name, style FROM manners ORDER BY id DESC")]

    def get(self, i):
        r = self.store.one("SELECT name, style FROM manners WHERE id=?", (int(i),))
        return dict(json.loads(r[1]), id=int(i), name=r[0]) if r else None

    def save(self, name, style, i=None):
        """style: what study() has found, and use: what of it counts."""
        name = str(name or "").strip()[:60] or "?"
        p = {k: P.color(style["palette"][k]) for k in P.COLORS}
        s = {"palette": dict(p, scheme="copy"), "tone": P.tone(style["tone"]), "grain": P.number(style.get("grain") or 0, 0, 1), "vignette": P.number(style.get("vignette") or 0, 0, 1),
             "border": P.number(style.get("border") or 0, 0, 0.1), "line": P.color(style["line"]) if style.get("line") else None, "panels": max(1, min(99, int(style.get("panels") or 1))), "row": bool(style.get("row")),
             "use": {k: bool((style.get("use") or {}).get(k, True)) for k in USE}}
        if i:
            self.store.x("UPDATE manners SET name=?, style=? WHERE id=?", (name, json.dumps(s), int(i)))
            return int(i)
        return self.store.x("INSERT INTO manners (name, style, made) VALUES (?, ?, ?)", (name, json.dumps(s), time.time()))

    def remove(self, i):
        self.store.x("DELETE FROM manners WHERE id=?", (int(i),))
