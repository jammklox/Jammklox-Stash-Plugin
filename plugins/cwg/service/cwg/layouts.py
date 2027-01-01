"""How pictures and text are arranged. Every layout is a function that asks for pictures (yield), gets them, and returns the layers.

What a layout asks for:   Want("photo", w, h)  a picture for a box of this size       Want("cut", w, h)  a body for a place of this size
What it gets:             a Got for each: the picture, its faces, the chosen part, the cutout
Sizes are parts of the picture's width and height. k.u(x) and k.v(y) turn a length in short sides into such a part.
"""

import math
import re

from . import render as R
from . import text as T

LAYOUTS = {}                     # name -> (function, facts)
PAIRS = (("anton", "oswald"), ("bebas", "poppins"), ("abril", "poppins"), ("dmserif", "dmserif"), ("righteous", "poppins"), ("oswald", "oswald"), ("poppins", "poppins"),
         ("bangers", "poppins"), ("cinzel", "dmserif"), ("marker", "marker"), ("elite", "elite"), ("dancing", "poppins"), ("shadows", "shadows"), ("monoton", "righteous"))


def layout(name, *types, cuts=0, photos=0, letters=(0, 9999), lines=1, aspect=(0.3, 6.0), weight=1.0, panels=False):
    """letters: how long the text should be; lines: how many it needs; aspect: width by height; cuts, photos: how many it needs at least."""
    def add(f):
        LAYOUTS[name] = f, {"types": types, "cuts": cuts, "photos": photos, "letters": letters, "lines": lines, "aspect": aspect, "weight": weight, "panels": panels}
        return f
    return add


class Want:
    def __init__(self, kind, w, h, whole=False, at="bottom", like=None, free=False, least=0.42):
        """whole: from head to feet; at: which border of the picture a cut-off body may touch; like: the performer of the Want with this
        number; free: any shape of picture is fine (the box is made to fit); least: how much of the height a body has to fill."""
        self.kind, self.w, self.h, self.whole, self.at, self.like, self.free, self.least = kind, w, h, whole, at, like, free, least


class Got:
    """A picture for a Want: pic, w, h (its real size), faces, roi (the chosen part) and cut (who, box, edges, points ...)."""

    def __init__(self, pic, w, h, faces=(), roi=None, cut=None, region=None, perf=0, small=None):
        self.pic, self.w, self.h, self.faces, self.roi, self.cut, self.perf, self.small = pic, w, h, list(faces), roi, cut, perf, small
        self.region = region or (cut["box"] if cut else None)

    @property
    def aspect(self):
        return self.w / self.h

    def shape(self):
        """Width by height of the body."""
        r = self.region
        return (r[2] - r[0]) * self.w / ((r[3] - r[1]) * self.h)

    def looks(self):
        """-1: to the left, 1: to the right, 0: at us or not known."""
        p = (self.cut or {}).get("points")
        if not p or p[0][2] < 0.45:
            return 0
        ears = [q for q in (p[3], p[4]) if q[2] > 0.45]
        if len(ears) == 2:
            d = (p[0][0] - (ears[0][0] + ears[1][0]) / 2) / max(1e-4, abs(ears[0][0] - ears[1][0]))
            return 0 if abs(d) < 0.25 else 1 if d > 0 else -1
        return 0 if not ears else 1 if p[0][0] > ears[0][0] else -1


def faces(L, g, W, H):
    """Where the faces of a picture are in the design, with a little room around them: [(x0, y0, x1, y1)]"""
    x0, y0, x1, y1 = L["region"] if L["t"] == "cut" else [v / s for v, s in zip(R.window(L, g.w, g.h, W, H), (g.w, g.h) * 2)]
    out = []
    for f in g.faces:
        mx, my = 0.25 * (f[2] - f[0]), 0.25 * (f[3] - f[1])
        a = max(0, (f[0] - mx - x0) / (x1 - x0)), max(0, (f[1] - my - y0) / (y1 - y0)), min(1, (f[2] + mx - x0) / (x1 - x0)), min(1, (f[3] + my - y0) / (y1 - y0))
        if a[0] < a[2] and a[1] < a[3]:                  # otherwise it is not in view
            out.append((L["x"] + a[0] * L["w"], L["y"] + a[1] * L["h"], L["x"] + a[2] * L["w"], L["y"] + a[3] * L["h"]))
    return out


class Kit:
    """What a layout works with."""

    def __init__(self, W, H, rng, style, text="", reserve=None, rule=1.0, fonts=None):
        self.W, self.H, self.A, self.rng, self.style, self.rule, self.fonts = W, H, W / H, rng, style, rule, fonts
        self.parts = [p.strip() for p in re.split(r"\n-{3,}[ \t]*\n", text or "") if p.strip()]      # the parts of a story
        self.text = "\n\n".join(self.parts)
        m, r = min(W, H), reserve or {}
        self.ux, self.uy = m / W, m / H
        pad = style.get("margin", 0.05)
        self.free = [r.get("left", 0) + pad * self.ux, r.get("top", 0) + pad * self.uy, 1 - r.get("right", 0) - pad * self.ux, 1 - r.get("bottom", 0) - pad * self.uy]
        self.wide, self.high = self.A > 1.15, self.A < 0.87
        self.bg = None                                    # a layout may set its own background
        self.pad = pad

    def u(self, x):
        return x * self.ux

    def v(self, y):
        return y * self.uy

    # ---------------------------------------------------------------- layers
    def photo(self, g, x, y, w, h, close=1.0, **more):
        """A picture that fills a box. It shows the chosen part as close as the resolution allows, or keeps the faces in view."""
        a = w * self.W / (h * self.H)
        cw = min(g.w, g.h * a)
        ch = cw / a
        zoom, limit = 1.0, max(1.0, cw / (w * self.W * self.rule)) if self.rule else 8.0
        if g.roi:
            x0, y0, x1, y1 = g.roi[0] * g.w, g.roi[1] * g.h, g.roi[2] * g.w, g.roi[3] * g.h
            zoom = min(limit, max(1.0, cw / (max(x1 - x0, (y1 - y0) * a) * 1.5 / close)), 8.0)
            fx, fy = (g.roi[0] + g.roi[2]) / 2, (g.roi[1] + g.roi[3]) / 2
        elif g.faces:
            f = g.faces[:3]
            fx = (min(b[0] for b in f) + max(b[2] for b in f)) / 2
            top, low = min(b[1] for b in f), max(b[3] for b in f)
            fy = (top + low) / 2 + 0.13 * ch / g.h
        else:
            fx, fy = (g.region[0] + g.region[2]) / 2 if g.region else 0.5, 0.42 if g.h > g.w else 0.5
        s = self.style
        out = {"t": "photo", "pic": g.pic, "x": x, "y": y, "w": w, "h": h, "fx": round(min(1, max(0, fx)), 4), "fy": round(min(1, max(0, fy)), 4), "zoom": round(zoom, 3)}
        if s.get("look") and s["look"] != "none":
            out["look"] = s["look"]
        out.update(more)
        return out

    def framed(self, g, x, y, w, h, **more):
        """A picture with the frame of this design."""
        f = self.style.get("frame") or {}
        return self.photo(g, x, y, w, h, **dict(f, **more))

    def person(self, g, x, y, w, h, ax=0.5, ay=1.0, flush=True, **more):
        """A body in a box: as big as it fits and as the resolution allows. ax, ay: where in the box (0 = left or top).
        flush: a body that is cut off by the border of its own picture moves to the border of ours."""
        a = g.shape() * self.H / self.W
        hh = min(h, w / a)
        if self.rule:
            hh = min(hh, (g.region[3] - g.region[1]) * g.h / (self.H * self.rule))
        ww = hh * a
        px, py = x + (w - ww) * ax, y + (h - hh) * ay
        if flush and g.cut:
            e, r, b = g.cut["edges"], g.region, g.cut["box"]
            if e[3] > 0.04 and r[3] >= b[3] - 0.004:
                py = 1 - hh
            elif e[1] > 0.04 and r[1] <= b[1] + 0.004:
                py = 0
            if e[0] > 0.04 and r[0] <= b[0] + 0.004 and e[2] <= 0.04 and px + ww / 2 < 0.45:
                px = 0
            elif e[2] > 0.04 and r[2] >= b[2] - 0.004 and e[0] <= 0.04 and px + ww / 2 > 0.55:
                px = 1 - ww
        out = {"t": "cut", "pic": g.pic, "who": g.cut["who"], "region": list(g.region), "x": px, "y": py, "w": ww, "h": hh}
        s = self.style
        if s.get("look") and s["look"] not in ("none", "dream"):
            out["look"] = s["look"]
        out.update({k: v for k, v in (s.get("cut") or {}).items() if v})
        out.update(more)
        return out

    def words(self, x, y, w, h, text=None, **more):
        """The text of this design in a box."""
        s = self.style
        out = {"t": "text", "text": self.text if text is None else text, "x": x, "y": y, "w": w, "h": h, "font": s["font"], "head": s["head"], "align": "center", "valign": "middle", "color": "fg", "accent": "accent"}
        if s.get("upper"):
            out["upper"] = True
        if s.get("fx") and s["fx"] != "none":
            out["fx"] = s["fx"]
        out.update(more)
        return out

    def own(self):
        """An own text on a wallpaper, with the places where it may stand (the maker takes the calmest one)."""
        x0, y0, x1, y1 = self.free
        n = self.letters()
        w, h = (x1 - x0) * (0.42 if self.wide else 1), (y1 - y0) * (0.2 if n < 40 else 0.28 if n < 120 else 0.45 if n < 400 else 1)
        spots = [(x, y, w, h, v if h < 0.5 or not self.wide else a, {"align": a, "valign": v}) for a, x in ((("left", x0), ("right", x1 - w)) if self.wide else (("center", x0),)) for v, y in (("bottom", y1 - h), ("top", y0))]
        return dict(self.words(*spots[0][:4], most=min(0.13, self.most(n)), fx="shadow"), spots=spots)

    def credit(self, names):
        """A small line in a corner that says who is to be seen. It is no part of the caption."""
        x0, y0, x1, y1 = self.free
        w, h, text = (x1 - x0) * (0.46 if self.wide else 1), self.v(0.03), " · ".join(names[:6])
        spots = [(x, y, w, h, side, {"align": a}) for side, y in (("bottom", y1 - h), ("top", y0)) for a, x in ((("right", x1 - w), ("left", x0)) if self.wide else (("right", x0), ("left", x0)))]
        return {"t": "text", "text": text, "credit": True, "x": spots[0][0], "y": spots[0][1], "w": w, "h": h, "font": "poppins", "align": "right", "valign": "middle", "size": 0.018, "color": "fg", "accent": "fg", "fx": "shadow", "op": 0.85, "spots": spots}

    def lines(self, L):
        """Where the lines of a text really stand: [(top, bottom)], from the first to the last."""
        b, x, y, w, h = R.block(L, self.fonts, 1 / self.ux, 1 / self.uy)
        return [(self.v(base - line[3].cap * line[2]), self.v(base)) for line, _, base in T.spots(b, x, y, w, h, L["align"], L["valign"])]

    def rect(self, x, y, w, h, color="bg", **more):
        return dict({"t": "shape", "shape": "rect", "x": x, "y": y, "w": w, "h": h, "color": color}, **more)

    def most(self, n):
        """The biggest letters that suit a text of this length."""
        return 0.24 if n < 14 else 0.17 if n < 40 else 0.115 if n < 90 else 0.08 if n < 200 else 0.06

    def letters(self):
        return len(T.plain(self.text))

    def side(self, g):
        """Where a body should stand (0 = left, 1 = right), so that it looks into the picture and not out of it."""
        d = g.looks()
        e = g.cut["edges"] if g.cut else [0, 0, 0, 0]
        if (e[0] > 0.04) != (e[2] > 0.04):               # cut off on one side: that is where it has to stand
            return 0 if e[0] > 0.04 else 1
        return 1 if d < 0 else 0 if d > 0 else self.rng.choice((0, 1))

    def light(self, x, y, w, h, op=0.55):
        """A soft dark (or light) area below a text."""
        return {"t": "shape", "shape": "ellipse", "x": x, "y": y, "w": w, "h": h, "color": "bg", "op": op}


def tiles(rng, n, a, gap=0.0, low=0.62, high=1.7):
    """Cuts a box with the shape a (width by height) into n boxes that are neither too narrow nor too flat: [(x, y, w, h)]"""
    boxes = [(0.0, 0.0, 1.0, 1.0)]
    while len(boxes) < n:
        boxes.sort(key=lambda b: -b[2] * b[3])
        x, y, w, h = boxes.pop(0)
        s, across = w * a / h, None
        k = rng.choice((0.5, 0.5, 0.42, 0.58, 0.36, 0.64))
        good = [d for d, p in (("x", (s * k, s * (1 - k))), ("y", (s / k, s / (1 - k)))) if all(low <= v <= high for v in p)]
        across = rng.choice(good) if good else "x" if s > 1.05 else "y"
        k = k if good else 0.5
        boxes += [(x, y, w * k, h), (x + w * k, y, w * (1 - k), h)] if across == "x" else [(x, y, w, h * k), (x, y + h * k, w, h * (1 - k))]
    boxes.sort(key=lambda b: (round(b[1], 3), round(b[0], 3)))
    return boxes


def spaced(b, gx, gy):
    """The box with half a gap on every inner side."""
    x, y, w, h = b
    x0, y0 = x + (gx / 2 if x > 0.001 else 0), y + (gy / 2 if y > 0.001 else 0)
    x1, y1 = x + w - (gx / 2 if x + w < 0.999 else 0), y + h - (gy / 2 if y + h < 0.999 else 0)
    return x0, y0, x1 - x0, y1 - y0


# ==================================================================== wallpapers
@layout("full", "wallpaper", photos=1, weight=1.2)
def full(k):
    g, = yield [Want("photo", 1, 1)]
    out = [k.photo(g, 0, 0, 1, 1)]
    if k.rng.random() < 0.3:
        i = 0.028
        out.append(k.rect(k.u(i), k.v(i), 1 - 2 * k.u(i), 1 - 2 * k.v(i), "fg", line=0.0035, op=0.85))
    return out


@layout("focus", "wallpaper", photos=1, weight=1.2)
def focus(k):
    """A picture of any shape, all of it, in front of its own blurred copy."""
    g, = yield [Want("photo", 0.9 if k.high else 0.5, 0.5 if k.high else 0.9, free=True)]
    x0, y0, x1, y1 = k.free
    edge = k.rng.random() < 0.4 and g.aspect < k.A
    h = 1.0 if edge else y1 - y0
    w = h * g.aspect * k.H / k.W
    if w > (1 if edge else x1 - x0):
        w = x1 - x0
        h = w * k.W / k.H / g.aspect
    if k.rule:
        f = min(1.0, g.w / (w * k.W * k.rule))
        w, h, edge = w * f, h * f, edge and f == 1
    px = x0 + (x1 - x0 - w) * k.rng.choice((0.5, 0.5, 0.18, 0.82) if k.A > 1.5 else (0.5,))
    k.bg = {"kind": "blur", "pic": g.pic, "dark": 0.42, "blur": 0.05, "fx": 0.5, "fy": 0.45, "zoom": 1.15, **({"look": k.style["look"]} if k.style.get("look") not in (None, "none") else {})}
    return [k.framed(g, px, y0 + (y1 - y0 - h) / 2 if not edge else 0, w, h, shadow=1, **({"r": 0, "border": 0, "shape": "rect"} if edge else {}))]


@layout("strips", "wallpaper", photos=3, aspect=(0.3, 6), weight=1.2)
def strips(k):
    n = max(3, min(9, round(k.A / 0.62 + k.rng.choice((-1, 0, 0))))) if not k.high else k.rng.choice((3, 4))
    gap, slant = k.rng.choice((0.0, 0.012, 0.02)), k.rng.random() < 0.4 and not k.high
    if k.high:
        got = yield [Want("photo", 1, 1 / n) for _ in range(n)]
        return [k.photo(g, *spaced((0, i / n, 1, 1 / n), 0, k.v(gap))) for i, g in enumerate(got)]
    if not slant:
        got = yield [Want("photo", 1 / n, 1) for _ in range(n)]
        return [k.photo(g, *spaced((i / n, 0, 1 / n, 1), k.u(gap), 0)) for i, g in enumerate(got)]
    lean = 0.18 * k.H / k.W                              # as in shapes.py: 0.18 of the height
    w = (1 + lean * (n - 1) + lean) / n                  # they overlap by what they lean, and stick out left and right
    w = min(w, 0.98)
    got = yield [Want("photo", w, 1) for _ in range(n)]
    step = w - lean + k.u(gap)
    x0 = 0.5 - (step * (n - 1) + w) / 2
    return [k.photo(g, x0 + i * step, 0, w, 1, shape="slant") for i, g in enumerate(got)]


@layout("mosaic", "wallpaper", photos=4)
def mosaic(k):
    n = k.rng.choice((4, 5, 6, 7) if k.A < 2 else (6, 7, 8, 9))
    boxes, gap = tiles(k.rng, n, k.A), k.rng.choice((0.0, 0.01, 0.018))
    got = yield [Want("photo", b[2], b[3]) for b in boxes]
    out, edge = [], k.rng.random() < 0.5 and gap > 0
    for b, g in zip(boxes, got):
        x, y, w, h = spaced(b, k.u(gap), k.v(gap))
        if edge:
            x, y, w, h = x * (1 - 2 * k.u(gap)) + k.u(gap), y * (1 - 2 * k.v(gap)) + k.v(gap), w * (1 - 2 * k.u(gap)), h * (1 - 2 * k.v(gap))
        out.append(k.photo(g, x, y, w, h, **({"r": 0.012} if edge else {})))
    return out


@layout("polaroids", "wallpaper", photos=4, weight=0.8)
def polaroids(k):
    n = max(4, min(11, round(5 * max(k.A, 1 / k.A) ** 0.8)))
    s = 0.52 if n < 7 else 0.46
    got = yield [Want("photo", k.u(s * 0.86), k.v(s * 0.86)) for _ in range(n)]
    out, cols = [], max(1, round((n * k.A) ** 0.5))
    rows = -(-n // cols)
    for i, g in enumerate(got):
        r, c = divmod(i, cols)
        inrow = min(cols, n - r * cols)
        cx, cy = (c + 0.5 + k.rng.uniform(-0.12, 0.12)) / inrow, (r + 0.5 + k.rng.uniform(-0.1, 0.1)) / rows
        out += polaroid(k, g, min(1 - k.u(s * 0.36), max(k.u(s * 0.36), cx)), min(1 - k.v(s * 0.4), max(k.v(s * 0.4), cy)), s, k.rng.uniform(-11, 11))
    return out


def polaroid(k, g, cx, cy, s, rot):
    """White paper, a picture on it. Turned together: the picture's middle moves around the middle of the paper."""
    w, h, p = s * 0.96, s * 1.14, s * 0.86
    t, d = math.radians(rot), -(h - w) / 2
    dx, dy = -d * math.sin(t), d * math.cos(t)
    return [{"t": "shape", "shape": "rect", "x": cx - k.u(w) / 2, "y": cy - k.v(h) / 2, "w": k.u(w), "h": k.v(h), "color": "#f7f5f0", "r": 0.004, "rot": round(rot, 2), "shadow": 1},
            k.photo(g, cx + k.u(dx) - k.u(p) / 2, cy + k.v(dy) - k.v(p) / 2, k.u(p), k.v(p), rot=round(rot, 2))]


@layout("hexes", "wallpaper", photos=5, weight=0.7)
def hexes(k):
    r = k.rng.choice((0.21, 0.25, 0.29))                 # half the height of a hexagon
    w, h, gap = r * 1.732, 2 * r, 0.012
    W, H = k.W / min(k.W, k.H), k.H / min(k.W, k.H)
    spots, row, y = [], 0, -0.12 * h
    while y < H + 0.4 * r:
        x = -w * (0.35 if row % 2 else 0.85)
        while x < W + 0.4 * w:
            spots.append((x, y))
            x += w + gap
        y, row = y + 1.5 * r + gap, row + 1
    spots = [s for s in spots if s[0] > -0.7 * w and s[0] < W - 0.3 * w and s[1] > -0.7 * h and s[1] < H - 0.3 * h]
    fill = [s for s in spots if k.rng.random() < 0.82][:24]
    got = yield [Want("photo", k.u(w), k.v(h)) for _ in fill]
    border = k.rng.choice((0, 0.005))
    out = [dict(k.photo(g, k.u(x), k.v(y), k.u(w), k.v(h), shape="hexagon"), **({"border": border, "line": "accent"} if border else {})) for (x, y), g in zip(fill, got)]
    return out + [{"t": "shape", "shape": "hexagon", "x": k.u(x), "y": k.v(y), "w": k.u(w), "h": k.v(h), "color": "accent", "op": 0.35, "line": 0.004} for x, y in [s for s in spots if s not in fill][:20]]


@layout("cutout", "wallpaper", cuts=1, weight=1.5)
def cutout(k):
    x0, y0, x1, y1 = k.free
    g, = yield [Want("cut", 0.55 if k.wide else 0.92, 0.95 if k.wide else 0.8)]
    s = k.side(g) if k.wide else 0.5
    w = 0.6 if k.wide else 0.94
    p = k.person(g, (1 - w) * s if k.wide else 0.03, 0.05 + k.free[1] * 0.5, w, 1 - 0.05 - k.free[1] * 0.5 - (1 - y1 - k.v(k.pad)), ax=0.5)
    return [*behind(k, p, k.rng.choice(("circle", "blob", "arch", "none", "ring", "bars"))), p]


def behind(k, p, kind):
    """A big simple shape behind a body, so that it stands out."""
    cx, cy, W, H = p["x"] + p["w"] / 2, p["y"] + p["h"] / 2, k.W / min(k.W, k.H), k.H / min(k.W, k.H)
    if kind == "circle" or kind == "blob":
        d = min(0.86, 1.1 * max(p["w"] * W, 0.62 * p["h"] * H))
        return [{"t": "shape", "shape": kind, "x": cx - k.u(d) / 2, "y": cy - k.v(d) * 0.56, "w": k.u(d), "h": k.v(d), "color": "accent", "seed": k.rng.randrange(999)}]
    if kind == "ring":
        d = min(0.9, 1.15 * max(p["w"] * W, 0.6 * p["h"] * H))
        return [{"t": "shape", "shape": "circle", "x": cx - k.u(e) / 2, "y": cy - k.v(e) * 0.56 - k.v(d - e) * 0.06, "w": k.u(e), "h": k.v(e), "color": c, "line": l_} for e, c, l_ in ((d, "accent", 0.022), (d * 0.86, "accent2", 0.006))]
    if kind == "arch":
        w, h = min(0.98, p["w"] + k.u(0.12)), min(1.0, p["h"] * 0.86)
        return [{"t": "shape", "shape": "arch", "x": cx - w / 2, "y": 1 - h, "w": w, "h": h + 0.01, "color": "accent", "op": 0.9}]
    if kind == "bars":
        return [{"t": "shape", "shape": "slant", "x": cx + k.u(d) - k.u(0.12), "y": -0.05, "w": k.u(w), "h": 1.1, "color": c, "op": 0.85} for d, w, c in ((-0.26, 0.2, "accent"), (0.02, 0.12, "accent2"), (0.2, 0.05, "accent"))]
    return []


@layout("popout", "wallpaper", "caption", cuts=1, weight=1.2, letters=(0, 0))
def popout(k):
    """The picture in a frame, and its body reaches out of the frame. Both have the same size and place, so they fit together."""
    x0, y0, x1, y1 = k.free
    g, = yield [Want("cut", 0.6 if k.wide else 0.9, 0.92)]
    b, H, W = g.region, k.H, k.W
    s = (y1 - y0) * H / ((b[3] - b[1]) * g.h)             # our pixels for one of the source's
    s = min(s, (x1 - x0) * 0.86 * W / ((b[2] - b[0]) * g.w), 1 / k.rule if k.rule else 9)
    bw, bh = (b[2] - b[0]) * g.w * s / W, (b[3] - b[1]) * g.h * s / H
    side = k.side(g) if k.A > 1.5 else 0.5
    cx = x0 + (x1 - x0) * (0.3 + 0.4 * side if k.A > 1.5 else 0.5)
    px, py = cx - bw / 2, y1 - bh
    zx, zy = px - b[0] * g.w * s / W, py - b[1] * g.h * s / H          # where the corner of the whole source picture would be
    top = py + bh * k.rng.uniform(0.2, 0.34)
    fx0, fx1 = max(x0, zx, px - k.u(0.16)), min(x1, zx + g.w * s / W, px + bw + k.u(0.16))
    fy1 = min(1.0 if y1 > 0.94 else y1, zy + g.h * s / H, py + bh - (k.v(0.03) if g.cut["edges"][3] <= 0.04 else 0))
    fw, fh = fx1 - fx0, fy1 - top
    look = k.style.get("look")
    frame = {"t": "photo", "pic": g.pic, "x": fx0, "y": top, "w": fw, "h": fh, "fx": (fx0 + fw / 2 - zx) * W / s / g.w, "fy": (top + fh / 2 - zy) * H / s / g.h,
             "zoom": max(1.0, min(g.w, g.h * fw * W / (fh * H)) / (fw * W / s)), "border": 0.008, "line": "fg", "shadow": 1, "look": k.rng.choice(("bw", "duo", look or "none", "faded"))}
    return [frame, dict(k.person(g, px, py, bw, bh, flush=False), x=px, y=py, w=bw, h=bh, outline=0, glow=0, shadow=0.7)]


@layout("halo", "wallpaper", cuts=1)
def halo(k):
    x0, y0, x1, y1 = k.free
    g, = yield [Want("cut", 0.7, 0.86)]
    p = k.person(g, 0.12, k.free[1] + k.v(0.07), 0.76, 1 - k.free[1] - k.v(0.07) - (1 - y1 - k.v(k.pad)))
    q = (g.cut.get("points") or [[0, 0, 0]])[0]
    r = g.region
    hx, hy = ((q[0] - r[0]) / (r[2] - r[0]), (q[1] - r[1]) / (r[3] - r[1])) if q[2] > 0.45 and r[1] <= q[1] <= r[3] else (0.5, 0.2)
    cx, cy = p["x"] + p["w"] * hx, p["y"] + p["h"] * hy
    k.bg = {"kind": k.rng.choice(("rays", "rings", "glow", "spiral")), "at": [round(cx, 3), round(cy, 3)], "seed": 1, "size": k.rng.choice((0.8, 1, 1.4))}
    d = 0.52 + 0.25 * k.rng.random()
    return [{"t": "shape", "shape": "circle", "x": cx - k.u(d) / 2, "y": cy - k.v(d) / 2, "w": k.u(d), "h": k.v(d), "color": "accent", "glow": 0.5, "glow_color": "accent"},
            {"t": "shape", "shape": "circle", "x": cx - k.u(d + 0.07) / 2, "y": cy - k.v(d + 0.07) / 2, "w": k.u(d + 0.07), "h": k.v(d + 0.07), "color": "fg", "line": 0.004, "op": 0.8}, p]


@layout("echo", "wallpaper", cuts=1, aspect=(1.2, 6), weight=0.8)
def echo(k):
    """The same body three times: bright in the middle, tinted and smaller at the sides."""
    g, = yield [Want("cut", 0.42, 0.95, whole=False)]
    p = k.person(g, 0.2, 0.05, 0.6, 0.95 - (1 - k.free[3] - k.v(k.pad)))
    out, f = [], k.rng.choice((0.8, 0.88, 1.0))
    far = min(0.36, max(0.2, p["w"] * 0.75))
    for d, look in ((-far, "duo"), (far, "duo2" if k.rng.random() < 0.5 else "duo")):
        w, h = p["w"] * f, p["h"] * f
        out.append(dict(p, x=p["x"] + p["w"] / 2 + d - w / 2, y=p["y"] + p["h"] - h, w=w, h=h, look=look, op=0.85, outline=0, glow=0, shadow=0.4))
    return [*out, p]


@layout("row", "wallpaper", cuts=3, aspect=(1.2, 6), weight=0.9)
def row(k):
    n = max(3, min(6, round(k.A * 1.9 + k.rng.choice((-0.6, 0, 0.6)))))
    x0, y0, x1, y1 = k.free
    got = yield [Want("cut", 1.25 / n, 0.84, whole=i == 0) for i in range(n)]
    order = sorted(range(n), key=lambda i: abs(i - (n - 1) / 2), reverse=True)       # the outer ones first, the middle one in front
    out = [None] * n
    for i, g in enumerate(got):
        h = (0.84 if i % 2 else 0.9) * (1 - y0 * 0.5)
        out[i] = k.person(g, x0 + (x1 - x0) * i / n - 0.12 / n, 1 - h - (1 - y1 - k.v(k.pad)), (x1 - x0) / n + 0.24 / n, h)
    return [out[i] for i in order]


@layout("split", "wallpaper", photos=1, cuts=1, aspect=(0.9, 6), weight=0.8)
def split(k):
    """Half a picture, half a color with a body in front of the seam."""
    s = k.rng.choice((0, 1))
    w = 0.6
    got = yield [Want("photo", w, 1), Want("cut", 0.5, 0.92, like=0)]
    lean = 0.18 * k.H / k.W
    a = k.photo(got[0], -lean if not s else 1 - w, 0, w + lean, 1, shape="slant" if k.rng.random() < 0.6 else "rect")
    return [a, k.person(got[1], 0.44 if not s else 0.06, 0.06, 0.5, 0.94 - (1 - k.free[3] - k.v(k.pad)), ax=0.12 if not s else 0.88, outline=0.008)]


@layout("shapes", "wallpaper", photos=3)
def shapes(k):
    """A row of pictures in one shape. Good for body parts."""
    x0, y0, x1, y1 = k.free
    shape = k.rng.choice(("circle", "arch", "hexagon", "round", "rect", "heart", "diamond"))
    if k.wide:
        n = max(3, min(7, round(k.A * (1.7 if shape in ("circle", "heart") else 2.0))))
        gap = 0.035 * (n - 1) * k.ux
        w = (x1 - x0 - gap) / n
        h = min(y1 - y0, w * k.W / k.H * (1.0 if shape in ("circle", "heart") else 1.5))
        boxes = [(x0 + i * (w + gap / (n - 1)), (y0 + y1 - h) / 2 + (0.05 if i % 2 else -0.05) * (h < 0.7), w, h) for i in range(n)]
    else:
        n, c = (6, 2) if k.high else (4, 2)
        r = n // c
        gx, gy = k.u(0.035), k.v(0.035)
        w, h = (x1 - x0 - gx) / c, (y1 - y0 - gy * (r - 1)) / r
        boxes = [(x0 + (i % c) * (w + gx), y0 + (i // c) * (h + gy), w, h) for i in range(n)]
    got = yield [Want("photo", b[2], b[3]) for b in boxes]
    return [k.photo(g, *b, shape=shape, r=0.02, border=k.style.get("frame", {}).get("border", 0.006) or 0.005, line="accent", shadow=0.8, close=1.25) for b, g in zip(boxes, got)]


# ==================================================================== captions
@layout("side", "caption", photos=1, letters=(20, 1500), weight=1.6)
def side(k):
    """The picture on one side with all of its height, the text next to it."""
    x0, y0, x1, y1 = k.free
    if k.high:
        g, = yield [Want("photo", 1, 0.62)]
        top = k.rng.random() < 0.65
        ph = 0.66 if k.letters() < 160 else 0.55
        a = k.photo(g, 0, 0 if top else 1 - ph, 1, ph)
        return [a, k.words(x0, (ph + k.v(0.035)) if top else y0, x1 - x0, (y1 - ph - k.v(0.035)) if top else 1 - ph - k.v(0.035) - y0, most=k.most(k.letters()))]
    n = k.letters()
    w = 0.56 if n < 160 else 0.48 if n < 420 else 0.4
    g, = yield [Want("photo", w, 1)]
    right = k.rng.random() < 0.5
    line = k.rng.random() < 0.5
    out = [k.photo(g, 1 - w if right else 0, 0, w, 1)]
    if line:
        out.append(k.rect((1 - w if right else w) - k.u(0.004), 0, k.u(0.008), 1, "accent"))
    m = k.u(0.05)
    tx, tw = (x0, 1 - w - m - x0) if right else (w + m, x1 - w - m)
    return [*out, k.words(tx, y0, tw, y1 - y0, align=k.rng.choice(("left", "center")), most=k.most(n))]


@layout("below", "caption", photos=1, letters=(0, 400), weight=1.4)
def below(k):
    """The whole picture, and the text in a band below (or above)."""
    x0, y0, x1, y1 = k.free
    n = k.letters()
    band = (0.23 if n < 60 else 0.31 if n < 160 else 0.4) * (1.0 if not k.high else 0.85)
    g, = yield [Want("photo", 0.96 if k.high else 0.6, 1 - band, free=True)]
    up = k.rng.random() < 0.3
    room = (0, band, 1, 1 - band) if up else (0, 0, 1, 1 - band)
    m = k.v(0.03)
    h = room[3] - m
    w = h * g.aspect * k.H / k.W
    if w > 1 - 2 * k.u(0.03):
        w = 1 - 2 * k.u(0.03) if k.wide else 1.0
        h = min(h, w * k.W / k.H / g.aspect) if g.aspect > k.A * 0.8 else h
    if k.rule:
        w = min(w, g.w / (k.W * k.rule))
        h = min(h, w * k.W / k.H / min(g.aspect, w * k.W / (h * k.H)))
    y = band if up else m
    ty = y0 if up else 1 - band
    return [k.framed(g, (1 - w) / 2, y + (room[3] - m - h) / 2, w, h, shadow=0.8), k.words(x0, ty + k.v(0.012), x1 - x0, (band - y0 if up else y1 - ty + k.v(0.02)) - k.v(0.024), most=k.most(n))]


@layout("over", "caption", photos=1, letters=(0, 320), weight=1.4)
def over(k):
    """A picture everywhere, the text where little happens in it (the maker finds the place)."""
    g, = yield [Want("photo", 1, 1)]
    x0, y0, x1, y1 = k.free
    n, W, H = k.letters(), x1 - x0, y1 - y0
    if k.wide:
        spots = [(x0, y0, W * 0.4, H, "left"), (x1 - W * 0.4, y0, W * 0.4, H, "right"), (x0, y1 - H * 0.34, W, H * 0.34, "bottom"), (x0, y0, W, H * 0.3, "top")]
    else:
        spots = [(x0, y1 - H * 0.32, W, H * 0.32, "bottom"), (x0, y0, W, H * 0.28, "top")]
    return [k.photo(g, 0, 0, 1, 1), dict(k.words(*spots[0][:4], most=k.most(n), fx="shadow"), spots=spots)]


@layout("meme", "caption", photos=1, letters=(0, 110), weight=0.9)
def meme(k):
    g, = yield [Want("photo", 1, 1)]
    x0, y0, x1, y1 = k.free
    words = T.plain(k.text).replace("\n", " ").split()
    cut = max(1, round(len(words) * 0.5)) if len(words) > 3 else 0
    st = {"font": "anton", "head": "anton", "upper": True, "fx": "outline", "color": "#ffffff", "accent": "#ffffff", "stroke": "#000000", "most": 0.13}
    out = [k.photo(g, 0, 0, 1, 1)]
    if cut:
        out.append(k.words(x0, y0, x1 - x0, (y1 - y0) * 0.24, " ".join(words[:cut]), valign="top", **st))
    return [*out, k.words(x0, y1 - (y1 - y0) * 0.24, x1 - x0, (y1 - y0) * 0.24, " ".join(words[cut:]), valign="bottom", **st)]


@layout("cutside", "caption", cuts=1, letters=(0, 700), weight=1.6)
def cutside(k):
    """A body on one side, the text on the other, a pattern behind both."""
    x0, y0, x1, y1 = k.free
    n = k.letters()
    if k.high:
        g, = yield [Want("cut", 0.95, 0.62)]
        p = k.person(g, 0.02, 0.36, 0.96, 0.64 - (1 - y1 - k.v(k.pad)))
        room = max(0.16, p["y"] - y0 - k.v(0.03))
        return [*behind(k, p, k.rng.choice(("circle", "blob", "none", "arch"))), p, k.words(x0, y0, x1 - x0, room, most=k.most(n))]
    w = 0.5 if n < 200 else 0.42
    g, = yield [Want("cut", w, 0.95)]
    s = k.side(g)
    p = k.person(g, 0.01 + (0.98 - w) * s, 0.05, w, 0.95 - (1 - y1 - k.v(k.pad)))
    m, back = k.u(0.05), behind(k, p, k.rng.choice(("none", "circle", "blob", "arch", "none")))
    for group in ([*back, p], [p]):                      # without the shape if it leaves too little room for the text
        lo, hi = min(L["x"] for L in group), max(L["x"] + L["w"] for L in group)
        tx, tw = (hi + m, x1 - hi - m) if s == 0 else (x0, lo - m - x0)
        if tw > 0.36:
            break
    return [*group, k.words(tx, y0, max(0.15, tw), y1 - y0, align=k.rng.choice(("left", "center")), most=k.most(n))]


def big_word(text):
    """(the few words that are worth being huge, the rest): the headline, otherwise a short text, otherwise what is marked with stars."""
    lines = text.split("\n")
    if lines[0].startswith("#") and len(T.plain(lines[0])) <= 18:
        return T.plain(lines[0]), "\n".join(lines[1:]).strip()
    if len(T.plain(text)) <= 18:
        return T.plain(text), ""
    hot = [m for m in re.findall(r"\*([^*\n]+)\*", text) if len(m) <= 18]
    return (hot[0], text) if hot else (None, text)


@layout("behind", "caption", cuts=1, letters=(1, 120), weight=1.3)
def behind_word(k):
    """A big word at the top, and a body in front of it: its head covers only the lower part of the last line, so that every letter can be
    read. The rest of the text stands below, where nothing covers it."""
    x0, y0, x1, y1 = k.free
    word, rest = big_word(k.text)
    word = word or " ".join(T.plain(rest).split()[:2])
    if k.wide and len(word) < 13:
        word = word.replace(" ", "\u00a0")               # one line
    g, = yield [Want("cut", 0.7 if k.wide else 0.94, 0.72 if k.wide else 0.68, least=0.62)]
    font, low = k.rng.choice(("anton", "bebas", "abril", "righteous")), (0.2 if len(rest) < 60 else 0.27) * (y1 - y0) if rest else 0          # low: the height of the rest
    t = k.words(x0 * 0.4, y0, 1 - 0.8 * x0, 0.5 if k.wide else 0.42, word, font=font, head=font, upper=True, color="accent", accent="fg", most=0.8, leading=0.92, fx="none", valign="top")
    a, b = (k.lines(t) or [(y0, y0)])[-1]
    top = b - (0.42 if k.wide else 0.3) * (b - a)
    p = k.person(g, 0.03, top, 0.94, 1 - top, ay=0)
    t["y"] += p["y"] - top                               # a body that is cut off stands on the border: the word comes down to it
    down = max(0, y1 - 0.5 * low - p["y"] - p["h"]) / 2
    t["y"], p["y"] = t["y"] + down, p["y"] + down
    out = [t, p]
    if rest:
        out += [{"t": "shade", "side": "bottom", "x": 0, "y": y1 - low * 1.7, "w": 1, "h": low * 1.7 + (1 - y1), "color": "bg", "op": 0.94}, k.words(x0, y1 - low, x1 - x0, low, rest, valign="bottom", most=min(0.085, k.most(len(rest))))]
    return out


@layout("poster", "caption", photos=1, letters=(0, 220), weight=1.1)
def poster(k):
    """Like a poster for a film: one picture, a frame, the text below."""
    g, = yield [Want("photo", 1, 1)]
    x0, y0, x1, y1 = k.free
    i = 0.03
    h = 0.3 if k.letters() < 90 else 0.42
    return [k.photo(g, 0, 0, 1, 1, look=k.rng.choice(("poster", "duo", "noir", "film", "bw"))),
            {"t": "shade", "side": "bottom", "x": 0, "y": 1 - h - 0.2, "w": 1, "h": h + 0.2, "color": "bg", "op": 0.92},
            k.rect(k.u(i), k.v(i), 1 - 2 * k.u(i), 1 - 2 * k.v(i), "fg", line=0.004), k.words(x0 + k.u(0.03), y1 - h * (y1 - y0), x1 - x0 - 2 * k.u(0.03), h * (y1 - y0) - k.v(0.03), valign="bottom", most=k.most(k.letters()), fx="shadow")]


@layout("polaroid", "caption", photos=1, letters=(0, 90), weight=0.7)
def one_polaroid(k):
    s = min(0.78, (k.free[3] - k.free[1]) / k.uy * 0.8)
    g, = yield [Want("photo", k.u(s * 0.86), k.v(s * 0.86))]
    cx, cy = (k.free[0] + k.free[2]) / 2, (k.free[1] + k.free[3]) / 2
    out = polaroid(k, g, cx, cy, s, 0)
    hand = k.rng.choice(("marker", "shadows", "dancing"))
    y = cy + k.v(s * 1.14) / 2
    return [*out, k.words(cx - k.u(s * 0.42), y - k.v(s * 0.2), k.u(s * 0.84), k.v(s * 0.17), font=hand, head=hand, color="#26262b", accent="#c2255c", fx="none", most=0.09, upper=False)]


@layout("quote", "caption", photos=1, letters=(20, 420), weight=0.9)
def quote(k):
    """The text in the middle, a round picture above it."""
    x0, y0, x1, y1 = k.free
    d = 0.36 if k.letters() < 200 else 0.28
    g, = yield [Want("photo", k.u(d), k.v(d))]
    if k.wide and k.A > 1.5:
        d = 0.62
        return [k.photo(g, x0, 0.5 - k.v(d) / 2, k.u(d), k.v(d), shape="circle", border=0.01, line="accent", shadow=1),
                k.words(x0 + k.u(d) * 0.8, 0.5 - k.v(d) * 0.52, k.u(0.2), k.v(0.17), "“", font="abril", head="abril", color="accent", most=0.5, fx="none", upper=False),
                k.words(x0 + k.u(d) + k.u(0.09), y0, x1 - x0 - k.u(d) - k.u(0.09), y1 - y0, align="left", most=k.most(k.letters()))]
    return [k.photo(g, 0.5 - k.u(d) / 2, y0, k.u(d), k.v(d), shape="circle", border=0.01, line="accent", shadow=1), k.words(x0, y0 + k.v(d) + k.v(0.05), x1 - x0, y1 - y0 - k.v(d) - k.v(0.05), most=k.most(k.letters()))]


@layout("diagonal", "caption", photos=1, letters=(0, 400), aspect=(1.0, 6))
def diagonal(k):
    """A picture with a slanted edge, the text on the color next to it."""
    x0, y0, x1, y1 = k.free
    w, lean = 0.6, 0.18 * k.H / k.W
    g, = yield [Want("photo", w + lean, 1)]
    right = k.rng.random() < 0.5
    a = k.photo(g, 1 - w if right else -lean, 0, w + lean, 1, shape="slant", border=0)
    edge = {"t": "shape", "shape": "slant", "x": a["x"] + (-k.u(0.02) if right else k.u(0.02)), "y": 0, "w": w + lean, "h": 1, "color": "accent"}
    m = k.u(0.03)
    tx, tw = (x0, 1 - w - m - x0) if right else (w + m, x1 - w - m)
    return [edge, a, k.words(tx, y0, tw, y1 - y0, align="left" if right else "right", most=k.most(k.letters()))]


@layout("story", "caption", photos=2, letters=(0, 1600), panels=True)
def story(k):
    """One picture for every part of the text (parts are separated by a line with ---)."""
    parts = k.parts[:6]
    n = len(parts)
    if k.wide:
        c = n if n <= 3 else (n + 1) // 2
        r = -(-n // c)
    else:
        c, r = (1, n) if n <= 3 else (2, -(-n // 2))
    x0, y0, x1, y1 = k.free
    gx, gy = k.u(0.03), k.v(0.03)
    w, h = (x1 - x0 - gx * (c - 1)) / c, (y1 - y0 - gy * (r - 1)) / r
    flat_ = w * k.W > 1.5 * h * k.H                      # wide boxes: the text beside the picture
    got = yield [Want("photo", w * 0.45 if flat_ else w, h if flat_ else h * 0.68, like=0 if i else None) for i in range(n)]
    out, most = [], min(0.075, 0.9 * k.most(max(len(p) for p in parts)))
    for i, (p, g) in enumerate(zip(parts, got)):
        x, y = x0 + (i % c) * (w + gx), y0 + (i // c) * (h + gy)
        if flat_:
            out += [k.framed(g, x, y, w * 0.45, h), k.words(x + w * 0.45 + gx, y, w * 0.55 - gx, h, p, align="left", most=most)]
        else:
            out += [k.framed(g, x, y, w, h * 0.68), k.words(x, y + h * 0.68 + gy * 0.5, w, h * 0.32 - gy * 0.5, p, valign="top", most=most)]
    return out


@layout("bubbles", "caption", photos=1, letters=(20, 500), lines=2, weight=0.7)
def bubbles(k):
    """Every line of the text is a message, left and right in turn. A bubble is as big as its text, and they stand where they cover the
    least of the faces."""
    x0, y0, x1, y1 = k.free
    rows = [s.strip().lstrip("# ") for s in k.text.split("\n") if s.strip()][:8]
    g, = yield [Want("photo", 1, 1)]
    a = k.photo(g, 0, 0, 1, 1)
    w, room = (min(0.46, x1 - x0), y1 - y0) if k.wide else (x1 - x0, (y1 - y0) * 0.62)

    def say(s, size, x=0.0, y=0.0, ww=0.84 * w, h=1.0, **more):
        return k.words(x + k.u(0.6 * size), y, ww - 2 * k.u(0.6 * size), h, s, align="left", fx="none", size=size, font="poppins", head="poppins", upper=False, **more)
    for size in (0.046, 0.041, 0.036, 0.031, 0.026, 0.021, 0.016, 0.012):          # one size for all of them
        blocks = [R.block(say(s, size), k.fonts, 1 / k.ux, 1 / k.uy)[0] for s in rows]
        boxes, gap = [(k.u(b.width + 1.2 * size + 0.004), k.v(b.height - 0.8 * b.deep + 1.1 * size)) for b in blocks], k.v(0.45 * size)
        high = sum(h for _, h in boxes) + gap * (len(rows) - 1)
        if high <= room:
            break

    def stack(x, y):
        """Where all messages are, if the first one begins here."""
        out = []
        for i, (ww, h) in enumerate(boxes):
            out.append((x + (w - ww if i % 2 else 0), y, ww, h))
            y += h + gap
        return out

    def covers(places):
        return sum(max(0, min(x + ww, f[2]) - max(x, f[0])) * max(0, min(y + h, f[3]) - max(y, f[1])) for x, y, ww, h in places for f in seen)
    seen, low, out = faces(a, g, k.W, k.H), y1 - high, [a]
    sides, tops = (k.rng.sample((x0, x1 - w), 2), ((y0 + low) / 2, low, y0)) if k.wide else ((x0,), (low, y0))
    for i, (s, b) in enumerate(zip(rows, min((stack(x, y) for y in tops for x in sides), key=covers))):
        c = "accent" if i % 2 else "fg"
        out += [k.rect(*b, c, r=0.026, shadow=0.6), say(s, size, *b, color="auto", ground=c)]
    return out


@layout("list", "caption", photos=1, letters=(40, 1400), lines=3, weight=1.5)
def points(k):
    """A list: every line gets its number."""
    x0, y0, x1, y1 = k.free
    rows = [s.strip() for s in k.text.split("\n") if s.strip()]
    head, rows = (rows[0], rows[1:]) if rows and rows[0].startswith("#") else ("", rows)
    rows = rows[:9]
    wide = not k.high
    g, = yield [Want("photo", 0.42 if wide else 1, 1 if wide else 0.42)]
    out = [k.photo(g, 0, 0, 0.42 if wide else 1, 1 if wide else 0.42)]
    bx, by, bw, bh = (0.42 + k.u(0.05), y0, x1 - 0.42 - k.u(0.05), y1 - y0) if wide else (x0, 0.42 + k.v(0.04), x1 - x0, y1 - 0.42 - k.v(0.04))
    if head:
        out.append(k.words(bx, by, bw, bh * 0.18, head, align="left", most=0.11))
        by, bh = by + bh * 0.21, bh * 0.79
    step = bh / max(1, len(rows))
    d = min(k.v(0.075), step * 0.66)
    for i, s in enumerate(rows):
        y = by + i * step
        out += [{"t": "shape", "shape": "circle", "x": bx, "y": y + (step - d) / 2, "w": d * k.H / k.W, "h": d, "color": "accent"},
                k.words(bx, y + (step - d) / 2, d * k.H / k.W, d, str(i + 1), color="auto", ground="accent", fx="none", most=0.6 * d / k.uy, font="poppins", head="poppins"),
                k.words(bx + d * k.H / k.W + k.u(0.025), y + step * 0.08, bw - d * k.H / k.W - k.u(0.025), step * 0.84, s, align="left", most=0.05)]
    return out


def suits(name, kind, A, text="", cuts=True):
    """How well a layout goes with this format and this text. 0: not at all."""
    f = LAYOUTS[name][1]
    if kind not in f["types"] or not f["aspect"][0] <= A <= f["aspect"][1] or not cuts and f["cuts"]:
        return 0.0
    if kind == "wallpaper":
        return f["weight"]
    (lo, hi), letters, lines = f["letters"], len(T.plain(text)), len([x for x in text.split("\n") if x.strip()])
    if len(re.split(r"\n-{3,}[ \t]*\n", text)) > 1:
        return 3.0 if f["panels"] else 0.0
    if f["panels"] or letters > hi * 1.2 or letters < lo or lines < f["lines"]:
        return 0.0
    if name == "popout" and letters or name == "behind" and big_word(text)[0] is None:
        return 0.0
    return f["weight"] * (1.0 if letters <= hi else 0.3)


def facts():
    """For the page: every layout, what it is for, how many pictures it needs."""
    return [{"name": n, "types": [t for t in f["types"] if t != "caption" or n != "popout"], "cuts": f["cuts"], "photos": f["photos"]} for n, (_, f) in LAYOUTS.items()]
