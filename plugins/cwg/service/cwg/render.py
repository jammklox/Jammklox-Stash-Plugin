"""A recipe becomes a picture. The preview and the finished picture come from the same code, only the size differs.

A recipe says what is where, never in pixels: x, y, w, h are parts of the picture's width and height, every other length (borders,
radius, blur, size of the letters) is a part of its short side.

  {w, h, bg: {...}, layers: [...], grade: {...}, palette: {...}}

  photo   {t, pic, x, y, w, h, fx, fy, zoom, rot, flip, shape, r, border, line, shadow, look, op, blend}
          fills its box; fx, fy (parts of the source picture) is what is in the middle of the box
  cut     {t, pic, who, x, y, w, h, region, shape, soft, rot, flip, outline, line, shadow, glow, look, op, blend}
          a body or a part of it (region: x0, y0, x1, y1 in parts of the source picture); w and h belong together
  text    {t, text, x, y, w, h, font, head, size, k, align, valign, color, accent, fx, plate, plate_color, upper, tracking, leading, rot, op}
  shape   {t, shape, x, y, w, h, r, color, line, rot, op}          line > 0: only the outline
  veil    {t, kind: blur, pixel or bar, shape, x, y, w, h, k, color}     hides what is below it
  shade   {t, side, x, y, w, h, color, op}                                a color that gets stronger towards one side

The only thing that is ever done to a source picture: cut, mirror, turn, resize, and change its colors.
"""

import math

import numpy as np
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps

from . import colors as C
from . import masks as K
from . import shapes as G
from . import text as T

LOOKS = ("none", "bw", "noir", "duo", "duo2", "poster", "sepia", "warm", "cool", "faded", "vivid", "film", "dream")
COPY = "copy"                    # the look of another picture, its numbers are in the palette (tone, see mimic.py)
BLENDS = ("normal", "multiply", "screen", "overlay", "soft")
FX = ("none", "shadow", "outline", "neon", "long", "hollow")
PLATES = ("none", "box", "lines", "band")
WHITE, BLACK = (255, 255, 255), (0, 0, 0)


# ------------------------------------------------------------------ geometry
def window(L, pw, ph, W, H):
    """Which part of a source picture (pw x ph) a photo layer shows: (x0, y0, x1, y1) in its pixels."""
    a = L["w"] * W / (L["h"] * H)
    cw = min(pw, ph * a) / max(1.0, L.get("zoom") or 1.0)
    ch = cw / a
    x, y = L.get("fx", 0.5) * pw - cw / 2, L.get("fy", 0.5) * ph - ch / 2
    x, y = max(0.0, min(x, pw - cw)), max(0.0, min(y, ph - ch))          # in this order: pw - cw can be -1e-13
    return x, y, min(pw, x + cw), min(ph, y + ch)


def percent(L, size, W, H):
    """How many pixels the source has for each pixel that is needed, in percent (along one side). 100 and more: sharp."""
    pw, ph = size
    if L["t"] == "photo":
        b = window(L, pw, ph, W, H)
        return 100 * (b[2] - b[0]) / max(1.0, L["w"] * W)
    r = L["region"]
    return 100 * (r[3] - r[1]) * ph / max(1.0, L["h"] * H)


def pictures(recipe):
    """The numbers of all source pictures. Without them there is no design. The tiles of a mosaic are not among them: see tiles()."""
    out = [L["pic"] for L in recipe["layers"] if L["t"] in ("photo", "cut")]
    return list(dict.fromkeys(out + ([recipe["bg"]["pic"]] if recipe["bg"].get("kind") in ("blur", "mosaic") else [])))


def tiles(recipe):
    """The pictures a mosaic is made of. Each of them can be replaced by another one."""
    return list(dict.fromkeys(abs(t) for t in recipe["bg"]["tiles"])) if recipe["bg"].get("kind") == "mosaic" else []


def everybody(recipe):
    """All pictures of which something can be seen in a design."""
    return list(dict.fromkeys([*pictures(recipe), *tiles(recipe)]))


def bodies(recipe):
    return list(dict.fromkeys((L["pic"], L["who"]) for L in recipe["layers"] if L["t"] == "cut"))


def needs(recipe, W, H, size_of):
    """How big every source picture has to be read: {picture: long side in pixels}"""
    out = {}
    for L in recipe["layers"]:
        if L["t"] in ("photo", "cut"):
            size = size_of(L["pic"])
            out[L["pic"]] = max(out.get(L["pic"], 0), min(max(size), math.ceil(max(size) * 100 / max(1e-6, percent(L, size, W, H)))))
    if recipe["bg"].get("kind") in ("blur", "mosaic"):
        out[recipe["bg"]["pic"]] = max(out.get(recipe["bg"]["pic"], 0), 640)
    return out


# ------------------------------------------------------------------ colors of a picture
def _lut(f):
    return [int(min(255, max(0, round(255 * f(i / 255))))) for i in range(256)]


def _s(x, k):
    """More contrast: k = 0 nothing, 1 a lot."""
    return x + k * (x * x * (3 - 2 * x) - x)


def _saturate(im, k):
    r, g, b = 0.2126 * (1 - k), 0.7152 * (1 - k), 0.0722 * (1 - k)
    return im.convert("RGB", (r + k, g, b, 0, r, g + k, b, 0, r, g, b + k, 0))


def _ramp(im, stops, k=0.45):
    """Brightness -> a run of colors."""
    x, c = np.linspace(0, 1, len(stops)), C.oklab(np.array([C.rgb(s) for s in stops]) / 255)
    t = np.array([_s(i / 255, k) for i in range(256)])
    run = np.clip(C.from_oklab(np.stack([np.interp(t, x, c[:, j]) for j in range(3)], 1)), 0, 1) * 255
    g = im.convert("L")
    return Image.merge("RGB", [g.point([int(round(v)) for v in run[:, j]]) for j in range(3)])


def tone(im, look, pal, k=1.0):
    """One of the LOOKS. k: how strong."""
    if not look or look == "none" or k <= 0:
        return im
    if look == "bw":
        out = im.convert("L").point(_lut(lambda x: _s(x, 0.35))).convert("RGB")
    elif look == "noir":
        out = im.convert("L").point(_lut(lambda x: _s(_s(x, 0.9), 0.5) * 0.98)).convert("RGB")
    elif look in ("duo", "duo2"):
        a, b = (pal["bg"], pal["accent"]) if look == "duo" else (pal["bg2"], pal["accent2"])
        a, b = (a, b) if C.luminance(a) < C.luminance(b) else (b, a)
        out = _ramp(im, [C.make(min(0.2, C.lch(a)[0]), C.lch(a)[1], C.lch(a)[2]), C.mix(a, b, 0.55), C.make(max(0.9, C.lch(b)[0]), min(0.09, C.lch(b)[1]), C.lch(b)[2])])
    elif look == "poster":
        s = sorted((pal["bg"], pal["bg2"], pal["accent"], pal["fg"]), key=C.luminance)
        g = np.asarray(im.convert("L").filter(ImageFilter.GaussianBlur(max(0.6, min(im.size) / 700))), np.float32) / 255
        lo, hi = np.percentile(g, (3, 97))
        g = np.clip((g - lo) / max(0.05, hi - lo), 0, 1) * 3.98 - 0.5
        n = np.clip(np.floor(g), 0, 2)
        soft = np.clip((g - n - 0.5) * 14 + 0.5, 0, 1)[:, :, None]
        c, n = np.array([C.rgb(x) for x in s], np.float32), n.astype(int)
        out = Image.fromarray((c[n] * (1 - soft) + c[n + 1] * soft).astype(np.uint8))
    elif look == "sepia":
        out = _ramp(im, ["#1c120b", "#8a6a4a", "#f6e9d2"], 0.3)
    elif look in ("warm", "cool"):
        w = 0.07 if look == "warm" else -0.07
        out = im.point(_lut(lambda x: _s(x, 0.12) * (1 + w) + 0.01) + _lut(lambda x: _s(x, 0.12) * (1 + 0.15 * w)) + _lut(lambda x: _s(x, 0.12) * (1 - w)))
    elif look == "faded":
        out = _saturate(im, 0.72).point(_lut(lambda x: 0.10 + 0.84 * _s(x, -0.15)) + _lut(lambda x: 0.09 + 0.84 * _s(x, -0.15)) + _lut(lambda x: 0.12 + 0.82 * _s(x, -0.15)))
    elif look == "vivid":
        out = _saturate(im, 1.32).point(_lut(lambda x: _s(x, 0.4)) * 3)
    elif look == "film":
        out = _saturate(im, 0.9).point(_lut(lambda x: 0.015 + 0.97 * _s(x, 0.35) + 0.035 * x * x) + _lut(lambda x: 0.025 + 0.95 * _s(x, 0.35)) + _lut(lambda x: 0.05 + 0.90 * _s(x, 0.3) - 0.03 * x * x))
    elif look == "dream":
        s = im.resize([max(1, v // 4) for v in im.size], Image.BOX).filter(ImageFilter.GaussianBlur(max(1, min(im.size) / 160))).resize(im.size, Image.BILINEAR)
        out = Image.blend(im, ImageChops.screen(im, s.point(_lut(lambda x: x * x * 0.8) * 3)), 0.75)
        out = _saturate(out, 1.08)
    elif look == COPY and pal.get("tone"):
        out = _like(im, pal["tone"])
    else:
        return im
    return out if k >= 1 else Image.blend(im, out, k)


STEPS = (2, 10, 25, 50, 75, 90, 98)                       # how bright a picture is: so many percent of it are darker than ...


def brightness(hist):
    """A histogram of 256 numbers -> the brightness (0 to 1) at each of the STEPS."""
    c = np.cumsum(np.asarray(hist, float))
    return [float(np.searchsorted(c, c[-1] * s / 100)) / 255 for s in STEPS]


def _like(im, t):
    """Brightness, tint and strength of the colors as in another picture. t: {y: brightness at the STEPS, c: tints (blue, red) from dark to
    bright, s: how far the colors are from that tint}"""
    y, *color = im.convert("YCbCr").split()
    have = brightness(y.histogram())
    at, to = [0.0], [0.0]
    for a, b in zip(have, t["y"]):                       # not all the way, and always rising
        b = a + 0.75 * (b - a)
        if a > at[-1] + 0.02:
            at.append(a)
            to.append(min(1.0, max(b, to[-1] + 0.01)))
    if at[-1] < 0.985:
        at.append(1.0)
        to.append(max(to[-1], min(1.0, to[-1] + 0.9 * (1 - at[-2]))))
    y = y.point(_lut(lambda x: np.interp(x, at, to)))
    small = [np.asarray(c.resize((48, 48), Image.BOX), np.float32) / 255 - 128 / 255 for c in color]
    mean, spread = [float(c.mean()) for c in small], math.sqrt(sum(float(c.var()) for c in small))
    k = 0.0 if t["s"] < 0.012 else min(1.5, max(0.3, t["s"] / max(0.01, spread)))
    for j, c in enumerate(color):
        tint = [x[j] for x in t["c"]]
        own = c.point([int(min(255, max(0, round(128 + k * (i - 128 - 0.7 * 255 * mean[j]))))) for i in range(256)])
        run = y.point([int(min(255, max(0, round(128 + 255 * 0.9 * float(np.interp(i / 255, np.linspace(0, 1, len(tint)), tint)))))) for i in range(256)])
        color[j] = ImageChops.add(own, run, 1, -128)
    return Image.merge("YCbCr", (y, *color)).convert("RGB")


# ------------------------------------------------------------------ small helpers
def blurred(m, sigma):
    """Gaussian blur of a mask or a picture; big ones in a smaller copy, which looks the same."""
    if sigma < 0.3:
        return m
    k = max(1, int(sigma / 6))
    if k == 1:
        return m.filter(ImageFilter.GaussianBlur(sigma))
    s = m.resize([max(1, round(v / k)) for v in m.size], Image.BOX).filter(ImageFilter.GaussianBlur(sigma / k))
    return s.resize(m.size, Image.BICUBIC)


def wider(m, r):
    """A mask that reaches r pixels further, with round corners."""
    if r < 0.4:
        return m
    s = r / 1.5
    g = np.asarray(blurred(m.point(lambda v: 255 if v > 127 else 0), s), np.float32) / 255
    far, near = (0.5 * math.erfc((r + d) / (math.sqrt(2) * s)) for d in (0.8, -0.8))
    return ImageChops.lighter(m, Image.fromarray((np.clip((g - far) / (near - far), 0, 1) * 255).astype(np.uint8)))


def fade(m, op):
    return m if op >= 0.999 else m.point([round(i * max(0.0, op)) for i in range(256)])


def flat(color, size):
    return Image.new("RGB", size, color if isinstance(color, tuple) else C.rgb(color))


def clean(im, m):
    """At the soft edge of a body shines what was behind it. Replaces that by the color of the body next to it."""
    a = np.asarray(m, np.float32) / 255
    edge = (a > 0.004) & (a < 0.992)
    if not edge.any():
        return im
    k = max(1.0, max(im.size) / 700)
    s = max(1, round(im.width / k)), max(1, round(im.height / k))
    x, y = np.asarray(im.resize(s, Image.BOX), np.float32), np.asarray(m.resize(s, Image.BOX), np.float32)[:, :, None] / 255
    r = max(2, round(max(s) * 0.012))
    fa, ba = np.concatenate([x * y, y], 2), np.concatenate([x * (1 - y), 1 - y], 2)
    fa, ba = (np.stack([K.box_mean(v[:, :, j], r) for j in range(4)], 2) for v in (fa, ba))
    F, B = (Image.fromarray(np.clip(v[:, :, :3] / (v[:, :, 3:] + 1e-4), 0, 255).astype(np.uint8)).resize(im.size, Image.BILINEAR) for v in (fa, ba))
    out, e = np.array(im), a[edge][:, None]
    F, B, I = np.asarray(F)[edge].astype(np.float32), np.asarray(B)[edge].astype(np.float32), out[edge].astype(np.float32)
    out[edge] = np.clip(F + e * (I - e * F - (1 - e) * B), 0, 255).astype(np.uint8)
    return Image.fromarray(out)


def body(im, mask, region, size, soft=(0, 0, 0, 0), shape=None):
    """A cutout in its final size: (picture, mask). region: in parts of the source; soft: how far the sides fade out (left, top, right, bottom, in parts)."""
    w, h = size
    b = [region[0] * im.width, region[1] * im.height, region[2] * im.width, region[3] * im.height]
    p = im.resize(size, Image.LANCZOS, b, 3.0)
    c = [region[0] * mask.width, region[1] * mask.height, region[2] * mask.width, region[3] * mask.height]
    f = h / max(1.0, c[3] - c[1])
    m = mask.resize(size, Image.BICUBIC if f > 1 else Image.LANCZOS, c, 3.0)
    if f > 1.3:                                          # bigger than the stored mask: let it follow the edges of the original
        a = K.fit_edges(K.gray(p), np.asarray(m, np.float32) / 255, max(2, round(2.2 * f)), 2e-4)
        m = Image.fromarray((K.step(a, 0.06, 0.94) * 255).astype(np.uint8))
    p = clean(p, m)
    if any(soft):
        x, y = (np.arange(w) + 0.5) / w, (np.arange(h) + 0.5) / h
        k = np.ones((h, w), np.float32)
        for d, s, col in ((x, soft[0], 1), (y, soft[1], 0), (1 - x, soft[2], 1), (1 - y, soft[3], 0)):
            if s:
                t = K.step(d, 0.0, s).astype(np.float32)
                k *= t[None] if col else t[:, None]
        m = Image.fromarray((np.asarray(m, np.float32) * k).astype(np.uint8))
    if shape:
        m = ImageChops.multiply(m, shape)
    return p, m


# ------------------------------------------------------------------ painting
def block(L, fonts, W, H):
    """The broken text of a layer, and its box in parts of the short side. W, H: the whole picture in the same unit."""
    f, pad = fonts.get(L.get("font")), {"box": 0.03, "band": 0.03, "lines": 0.014}.get(L.get("plate"), 0.0)
    head, up, tr = fonts.get(L["head"]) if L.get("head") else f, bool(L.get("upper")), L.get("tracking") or 0.0
    paras = T.parse(L.get("text") or "", fonts, f, head, up, tr)
    x, y, w, h = L["x"] * W + pad, L["y"] * H + pad, L["w"] * W - 2 * pad, L["h"] * H - 2 * pad
    b = T.fit(paras, f, head, max(0.02, w), max(0.02, h), L.get("size") or 0.0, most=L.get("most") or 0.35, k=L.get("k") or 1.7, leading=L.get("leading") or 1.0, tracking=tr)
    return b, x, y, w, h


class Painter:
    def __init__(self, recipe, W, H, pics, masks, fonts):
        """pics: {picture: (image, real size)}, "tiles": {picture: image}; masks: {(picture, who): (mask, cutout)}"""
        self.r, self.W, self.H, self.m = recipe, W, H, min(W, H)
        self.pics, self.masks, self.fonts = pics, masks, fonts
        self.pal, self.c = recipe["palette"], None

    def color(self, v, default="fg"):
        """"accent" -> the color from the palette, "#rrggbb" stays"""
        v = v or default
        return self.pal.get(v, v) if not v.startswith("#") else v

    def paint(self, grade=True):
        self.c = self.ground()
        for L in self.r["layers"]:
            self.layer(L)
        return self.grade(self.c) if grade else self.c

    def layer(self, L):
        if not L.get("off"):
            getattr(self, "_" + L["t"])(L)

    # ---------------------------------------------------------------- background
    def ground(self):
        b, W, H = self.r["bg"], self.W, self.H
        if b.get("kind") == "blur":
            im, real = self.pics[b["pic"]]
            box = window({"w": 1, "h": 1, "fx": b.get("fx", 0.5), "fy": b.get("fy", 0.5), "zoom": b.get("zoom", 1.1)}, *im.size, W, H)
            k = min(1.0, 480 / max(W, H))
            s = max(1, round(W * k)), max(1, round(H * k))
            im = im.resize(s, Image.LANCZOS, box, 3.0).filter(ImageFilter.GaussianBlur(max(0.1, b.get("blur", 0.04) * min(s))))
            im = ImageEnhance.Brightness(tone(im, b.get("look"), self.pal)).enhance(1 - b.get("dark", 0.35))
            if b.get("tint"):
                im = Image.blend(im, flat(self.color(b["tint"]), s), b.get("k", 0.3))
            a = np.asarray(im.resize((W, H), Image.BICUBIC), np.float32)
        elif b.get("kind") == "mosaic":
            return mosaic(b, self.pics[b["pic"]][0], self.pics["tiles"], W, H)
        else:
            lo, hi = (np.array(C.rgb(self.color(b.get(k), d)), np.float32) for k, d in (("a", "bg"), ("b", "bg2")))
            kind = b.get("kind") or "plain"
            if b.get("c"):                                # the first color runs into a third one
                g = G.pattern("gradient", W, H)[:, :, None]
                end = np.array(C.rgb(self.color(b["c"])), np.float32)
                lo = lo * (1 - g) + end * g
            if kind == "words":
                m = np.asarray(self.words(b), np.float32)[:, :, None] / 255
            elif kind in G.PATTERNS:
                m = G.pattern(kind, W, H, b.get("seed", 0), b.get("size", 1), b.get("angle", 0), b.get("at") or (0.5, 0.5))[:, :, None]
            else:
                raise ValueError("unknown background: %s" % kind)
            m = m * b.get("k", 1.0)
            a = lo * (1 - m) + hi * m
        noise = np.random.default_rng(1).random((min(H, 512), min(W, 512), 1), np.float32)          # against visible steps in soft runs
        noise = np.tile(noise, (H // noise.shape[0] + 1, W // noise.shape[1] + 1, 1))[:H, :W]
        return Image.fromarray(np.clip(a + noise, 0, 255).astype(np.uint8))

    def words(self, b):
        """The background "words": one text again and again, in rows."""
        f, s = self.fonts.get(b.get("font")), 0.13 * b.get("size", 1)
        paras = T.parse(T.plain(b.get("text") or "CWG").replace("\n", " ") + " ", self.fonts, f, upper=True)
        m, words = self.m, [w for _, ws in paras for w in ws]
        gap = f.width("  ") + 0.12
        row = T.Block([("text", words)], f, None, s, 1e9, 1e9)
        step, wide = f.cap * s * 1.35, row.width + gap * s
        reach = math.hypot(self.W, self.H) / m
        size = [math.ceil(reach * m)] * 2
        places, y, k = [], 0.0, 0
        while y < reach + step:
            x = -((k * 0.37) % 1) * wide
            while x < reach and len(places) < 3000:
                places.append((row.lines[0], x, y))
                x += wide
            y, k = y + step, k + 1
        full = T.ink(places, size, m, 0, 0)
        if b.get("hollow"):
            full = ImageChops.subtract(T.ink(places, size, m, 0, 0, stroke=0.02), full)
        full = full.rotate(-b.get("angle", 0), Image.BICUBIC)
        x, y = (size[0] - self.W) // 2, (size[1] - self.H) // 2
        return full.crop((x, y, x + self.W, y + self.H))

    # ---------------------------------------------------------------- putting things on it
    def put(self, im, m, x, y, op=1.0, blend="normal"):
        """A picture (or a color) through a mask, its corner at pixel x, y."""
        x0, y0, x1, y1 = max(0, x), max(0, y), min(self.W, x + m.width), min(self.H, y + m.height)
        if x1 <= x0 or y1 <= y0 or op <= 0:
            return
        part = (x0 - x, y0 - y, x1 - x, y1 - y)
        m = fade(m.crop(part), op)
        im = im.crop(part) if isinstance(im, Image.Image) else flat(im, m.size)
        if blend and blend != "normal":
            base = self.c.crop((x0, y0, x1, y1))
            im = {"multiply": ImageChops.multiply, "screen": ImageChops.screen, "overlay": ImageChops.overlay, "soft": ImageChops.soft_light}[blend](base, im)
        self.c.paste(im, (x0, y0), m)

    def box(self, L):
        """Left, top, width, height in whole pixels, so that neighbours leave no gap."""
        x0, y0, x1, y1 = round(L["x"] * self.W), round(L["y"] * self.H), round((L["x"] + L["w"]) * self.W), round((L["y"] + L["h"]) * self.H)
        return x0, y0, max(1, x1 - x0), max(1, y1 - y0)

    def turned(self, L, im, m, x, y):
        """Turned around its middle: (picture, mask, x, y)"""
        rot = (L.get("rot") or 0) % 360
        if not rot:
            return im, m, x, y
        cx, cy = x + m.width / 2, y + m.height / 2
        if im is not None:                               # two pixels more around it, otherwise the turned edges get steps
            im = Image.fromarray(np.pad(np.asarray(im), ((2, 2), (2, 2), (0, 0)), "edge")).rotate(-rot, Image.BICUBIC, expand=True)
        m = ImageOps.expand(m, 2, 0).rotate(-rot, Image.BICUBIC, expand=True)
        return im, m, round(cx - m.width / 2), round(cy - m.height / 2)

    def around(self, L, m, x, y):
        """Shadow, glow and outline of a layer with this mask."""
        s, g, o = L.get("shadow") or 0, L.get("glow") or 0, (L.get("outline") or 0) * self.m
        if not (s or g or o):
            return
        far = math.ceil(o + self.m * max(0.10 * bool(g), 0.075 * bool(s))) + 2
        big = Image.new("L", (m.width + 2 * far, m.height + 2 * far), 0)
        big.paste(m, (far, far))
        out = wider(big, o) if o else big
        if s:                                             # two shadows: a wide soft one and a close one
            self.put(BLACK, blurred(out, 0.022 * self.m), x - far + round(0.008 * self.m), y - far + round(0.016 * self.m), 0.62 * s)
            self.put(BLACK, blurred(out, 0.005 * self.m), x - far + round(0.002 * self.m), y - far + round(0.004 * self.m), 0.35 * s)
        if g:
            c = self.color(L.get("glow_color"), "accent")
            self.put(C.rgb(c), blurred(out, 0.03 * self.m).point([min(255, round(i * 1.5)) for i in range(256)]), x - far, y - far, min(1.0, 0.8 * g), "normal")
            self.put(C.rgb(c), blurred(out, 0.008 * self.m), x - far, y - far, min(1.0, 0.5 * g), "screen")
        if o:
            self.put(C.rgb(self.color(L.get("line"), "fg")), out, x - far, y - far, L.get("op", 1.0))

    def _photo(self, L):
        x, y, w, h = self.box(L)
        im, _ = self.pics[L["pic"]]
        p = im.resize((w, h), Image.LANCZOS, window(L, *im.size, self.W, self.H), 3.0)
        p = p.transpose(Image.FLIP_LEFT_RIGHT) if L.get("flip") else p
        p = tone(p, L.get("look"), self.pal, L.get("look_k", 1.0))
        if L.get("blur"):
            p = blurred(p, L["blur"] * self.m)
        if L.get("dark"):
            p = ImageEnhance.Brightness(p).enhance(1 - L["dark"])
        kind, r, b = L.get("shape") or "rect", (L.get("r") or 0) * self.m, (L.get("border") or 0) * self.m
        if kind == "rect" and r < 0.5:
            m = Image.new("L", (w, h), 255)
            if b >= 0.5:
                n = max(1, round(b))
                edge = flat(self.color(L.get("line")), (w, h))
                if w > 2 * n and h > 2 * n:
                    edge.paste(p.crop((n, n, w - n, h - n)), (n, n))
                p = edge
        else:
            d = G.distance(kind, w, h, r, L.get("seed", 0))
            m = Image.fromarray((G.cover(d) * 255 + 0.5).astype(np.uint8))
            if b >= 0.5:
                ring = Image.fromarray((G.cover(-d - b) * 255).astype(np.uint8)) if kind in G.EXACT else wider(ImageOps.expand(ImageChops.invert(m), math.ceil(b) + 1, 255), b).crop((math.ceil(b) + 1, math.ceil(b) + 1, math.ceil(b) + 1 + w, math.ceil(b) + 1 + h))
                p.paste(flat(self.color(L.get("line")), (w, h)), (0, 0), ring)
        p, m, x, y = self.turned(L, p, m, x, y)
        self.around(dict(L, outline=0), m, x, y)
        self.put(p, m, x, y, L.get("op", 1.0), L.get("blend"))

    def _cut(self, L):
        x, y, w, h = self.box(L)
        im, _ = self.pics[L["pic"]]
        mask, cut = self.masks[(L["pic"], L["who"])]
        shape = L.get("shape")
        p, m = body(im, mask, L["region"], (w, h), (0, 0, 0, 0) if shape else self.soft(L, cut), G.mask(shape, w, h, (L.get("r") or 0) * self.m, L.get("seed", 0)) if shape else None)
        if L.get("flip"):
            p, m = p.transpose(Image.FLIP_LEFT_RIGHT), m.transpose(Image.FLIP_LEFT_RIGHT)
        p = tone(p, L.get("look"), self.pal, L.get("look_k", 1.0))
        p, m, x, y = self.turned(L, p, m, x, y)
        self.around(L, m, x, y)
        self.put(p, m, x, y, L.get("op", 1.0), L.get("blend"))

    def soft(self, L, cut):
        """Where a body does not end by itself (at the border of its picture, or because only a part is shown) it fades out, except at the
        border of our picture. L.soft: 0 = never, 1 = normal, 2 = far."""
        k = L.get("soft", 1)
        if not k:
            return 0, 0, 0, 0
        r, b, e = L["region"], cut["box"], cut["edges"]
        open_ = [r[0] > b[0] + 0.004 or e[0] > 0.04, r[1] > b[1] + 0.004 or e[1] > 0.04, r[2] < b[2] - 0.004 or e[2] > 0.04, r[3] < b[3] - 0.004 or e[3] > 0.04]
        if L.get("flip"):                                 # the sides as they are seen
            open_[0], open_[2] = open_[2], open_[0]
        at_border = [L["x"] <= 0.003, L["y"] <= 0.003, L["x"] + L["w"] >= 0.997, L["y"] + L["h"] >= 0.997]
        out = [min(0.5, 0.16 * k) if o and not (a and not L.get("rot")) else 0 for o, a in zip(open_, at_border)]
        if L.get("flip"):
            out[0], out[2] = out[2], out[0]
        return out

    def _shape(self, L):
        x, y, w, h = self.box(L)
        d = G.distance(L.get("shape") or "rect", w, h, (L.get("r") or 0) * self.m, L.get("seed", 0))
        a = G.cover(d)
        m, n = Image.fromarray((a * 255 + 0.5).astype(np.uint8)), max(1.0, (L.get("line") or 0) * self.m)
        if L.get("line") and (L.get("shape") or "rect") in G.EXACT:
            m = Image.fromarray((a * (1 - G.cover(d + n)) * 255 + 0.5).astype(np.uint8))
        elif L.get("line"):
            k = math.ceil(n) + 1
            m = ImageChops.multiply(m, wider(ImageOps.expand(ImageChops.invert(m), k, 255), n).crop((k, k, k + w, k + h)))
        _, m, x, y = self.turned(L, None, m, x, y)
        self.around(dict(L, outline=0), m, x, y)
        self.put(C.rgb(self.color(L.get("color"), "accent")), m, x, y, L.get("op", 1.0), L.get("blend"))

    def _shade(self, L):
        x, y, w, h = self.box(L)
        side = L.get("side") or "bottom"
        t = K.step(((np.arange(w if side in ("left", "right") else h) + 0.5) / (w if side in ("left", "right") else h)).astype(np.float32), 0, 1)
        t = t if side in ("right", "bottom") else t[::-1]
        m = np.broadcast_to(t[None] if side in ("left", "right") else t[:, None], (h, w))
        self.put(C.rgb(self.color(L.get("color"), "bg")), Image.fromarray((m * 255).astype(np.uint8)), x, y, L.get("op", 0.8))

    def _veil(self, L):
        x, y, w, h = self.box(L)
        m = G.mask(L.get("shape") or "rect", w, h, (L.get("r") or 0) * self.m)
        if L.get("kind") == "bar":
            p = flat(self.color(L.get("color") or "#000000"), (w, h))
        else:
            p, n = self.c.crop((x, y, x + w, y + h)), max(0.004, 0.03 * L.get("k", 1.0)) * self.m
            p = blurred(p, n) if L.get("kind") != "pixel" else p.resize((max(1, round(w / n)), max(1, round(h / n))), Image.BOX).resize((w, h), Image.NEAREST)
        self.put(p, m, x, y)

    # ---------------------------------------------------------------- text
    def block(self, L):
        return block(L, self.fonts, self.W / self.m, self.H / self.m)

    def _text(self, L):
        b, x, y, w, h = self.block(L)
        if not b.lines:
            return
        m, fx, plate = self.m, L.get("fx") or "none", L.get("plate") or "none"
        places, tr = T.spots(b, x, y, w, h, L.get("align") or "center", L.get("valign") or "middle"), L.get("tracking") or 0.0
        far = math.ceil(m * (0.05 + 0.35 * b.size)) + 2
        lo = min(p[1] for p in places), min(p[2] - q[0][3].cap * q[0][2] for p, q in zip(places, places))
        hi = max(p[1] + p[0][1] for p in places), max(p[2] + p[0][3].deep * p[0][2] for p in places)
        ox, oy = math.floor(lo[0] * m) - far, math.floor(lo[1] * m) - far
        size = math.ceil(hi[0] * m) + far - ox, math.ceil(hi[1] * m) + far - oy
        if size[0] * size[1] > 120_000_000:
            raise ValueError("this text is too big")
        color, accent = C.rgb(self.color(L.get("color"))), C.rgb(self.color(L.get("accent"), "accent"))
        fill, hot = (T.ink(places, size, m, ox, oy, accent=a, space=tr) for a in (False, True))
        both, steps = ImageChops.lighter(fill, hot), []
        if plate != "none":
            pm, r, back = Image.new("L", size, 0), 0.018 * m, C.rgb(self.color(L.get("plate_color"), "bg"))
            if plate == "band":                           # right across the picture
                y0, y1 = round((lo[1] - 0.03) * m), round((hi[1] + 0.02) * m)
                self.put(back, Image.new("L", (self.W, max(1, y1 - y0)), 255), 0, y0, L.get("plate_op", 0.82) * L.get("op", 1.0))
            else:
                p = 0.03 if plate == "box" else 0.014
                rows = [(lo[0], lo[1], hi[0], hi[1])] if plate == "box" else [(px, py - q[3].cap * q[2], px + q[1], py + 0.06 * q[2]) for q, px, py in places]
                for x0, y0, x1, y1 in rows:
                    q = [round((x0 - p) * m) - ox, round((y0 - p) * m) - oy, round((x1 + p) * m) - ox, round((y1 + p) * m) - oy]
                    s = G.mask("rect", max(1, q[2] - q[0]), max(1, q[3] - q[1]), r if plate == "box" else 0.5 * r)
                    pm.paste(ImageChops.lighter(pm.crop((q[0], q[1], q[0] + s.width, q[1] + s.height)), s), (q[0], q[1]))
                steps.append((back, pm, L.get("plate_op", 0.82), "normal"))
        dark = C.luminance(self.color(L.get("color"))) > 0.35
        back = BLACK if dark else WHITE
        if fx == "shadow":
            steps += [(back, blurred(both, 0.10 * b.size * m).point([min(255, round(i * 1.35)) for i in range(256)]), 0.62, "normal"), (back, blurred(ImageChops.offset(both, round(0.012 * b.size * m), round(0.03 * b.size * m)), 0.022 * b.size * m), 0.55, "normal")]
        elif fx == "outline":
            steps.append((C.rgb(self.color(L.get("stroke"))) if L.get("stroke") else back, T.ink(places, size, m, ox, oy, stroke=0.065, space=tr), 1.0, "normal"))
        elif fx == "neon":
            for sigma, op in ((0.22, 0.75), (0.07, 0.8)):
                g = [blurred(v, sigma * b.size * m).point([min(255, round(i * 1.7)) for i in range(256)]) for v in (fill, hot)]
                steps += [(color, g[0], op, "screen"), (accent, g[1], op, "screen")]
        elif fx == "long":
            n, deep = max(1, round(0.11 * b.size * m)), both
            k = 1
            while k < n:                                  # doubles the length of the shadow with every step
                deep = ImageChops.lighter(deep, ImageChops.offset(deep, k, k))
                k *= 2
            steps.append((C.rgb(self.color(L.get("stroke"), "bg2")), deep, 1.0, "normal"))
        if fx == "neon":                                  # the tubes themselves are nearly white
            color, accent = (tuple(round(v + (255 - v) * 0.72) for v in c) for c in (color, accent))
        if fx == "hollow":
            line = ImageChops.subtract(T.ink(places, size, m, ox, oy, stroke=0.028, space=tr, accent=False), fill)
            fill = line
        steps += [(color, fill, 1.0, "normal"), (accent, hot, 1.0, "normal")]
        rot = (L.get("rot") or 0) % 360
        cx, cy = (L["x"] + L["w"] / 2) * self.W - ox, (L["y"] + L["h"] / 2) * self.H - oy
        for c, a, op, blend in steps:
            px, py = ox, oy
            if rot:                                       # around the middle of the box
                t = math.radians(rot)
                a2 = a.rotate(-rot, Image.BICUBIC, expand=True)
                dx, dy = a.width / 2 - cx, a.height / 2 - cy
                px = round(ox + cx + dx * math.cos(t) - dy * math.sin(t) - a2.width / 2)
                py = round(oy + cy + dx * math.sin(t) + dy * math.cos(t) - a2.height / 2)
                a = a2
            self.put(c, a, px, py, op * L.get("op", 1.0), blend)

    # ---------------------------------------------------------------- the whole picture
    def grade(self, im):
        g, W, H, m = self.r.get("grade") or {}, self.W, self.H, self.m
        im = tone(im, g.get("look"), self.pal, g.get("k", 1.0))
        if g.get("bloom"):
            s = im.resize((max(1, W // 4), max(1, H // 4)), Image.BOX).point(_lut(lambda x: max(0.0, x - 0.55) * 1.9) * 3)
            im = ImageChops.screen(im, fade_rgb(blurred(s, 0.006 * m).resize((W, H), Image.BICUBIC), g["bloom"]))
        v, n = g.get("vignette") or 0, g.get("grain") or 0
        if not v and not n:
            return im
        a = np.asarray(im, np.float32)
        if v:
            y, x = np.ogrid[:H, :W]
            d = np.hypot((x + 0.5) / W - 0.5, (y + 0.5) / H - 0.5) / 0.7071
            a = a * (1 - v * 0.75 * K.step(d, 0.45, 1.05))[:, :, None].astype(np.float32)
        if n:                                             # the grain grows with the picture, so that the preview looks right
            k = m / 1080
            s = max(8, round(W / k)), max(8, round(H / k))
            z = np.random.default_rng(7).normal(0, 1, s[::-1]).astype(np.float32)
            z = np.asarray(Image.fromarray(z).resize((W, H), Image.BICUBIC if k > 1 else Image.BOX))
            light = a.mean(2, keepdims=True) / 255
            a = a + z[:, :, None] * 26 * n * (0.35 + 1.3 * light * (1 - light) * 2)
        return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def fade_rgb(im, k):
    return im.point([round(i * min(1.0, k)) for i in range(256)] * 3)


def crop(w, h, a):
    """The part of a picture (w x h) that fills a tile with the shape a (width by height). Rather the upper part: that is where faces are."""
    cw = min(w, h * a)
    ch = cw / a
    return (w - cw) / 2, (h - ch) * 0.35, (w + cw) / 2, (h - ch) * 0.35 + ch


def mosaic(b, target, tiles, W, H):
    """One picture out of many: every tile is a whole small picture. tiles: {picture: a small copy of it}, a missing one becomes a plain tile.
    b.mix: how far the colors of the tiles move towards the picture they form, 0 to 1."""
    n, m, size = b["cols"], b["rows"], target.size
    box = window({"w": 1, "h": 1, "fx": b.get("fx", 0.5), "fy": b.get("fy", 0.5), "zoom": b.get("zoom", 1)}, *size, W, H)
    goal = np.asarray(target.resize((3 * n, 3 * m), Image.BOX if (box[2] - box[0]) > 3 * n else Image.BILINEAR, box), np.float32)
    xs, ys = [round(i * W / n) for i in range(n + 1)], [round(i * H / m) for i in range(m + 1)]
    out, done = Image.new("RGB", (W, H)), {}
    for k, t in enumerate(b["tiles"]):
        i, j = k % n, k // n
        w, h = xs[i + 1] - xs[i], ys[j + 1] - ys[j]
        if w < 1 or h < 1:
            continue
        p = done.get((t, w, h))
        if p is None:
            im = tiles.get(abs(t))
            if im is None:
                p = Image.new("RGB", (w, h), tuple(int(v) for v in goal[3 * j:3 * j + 3, 3 * i:3 * i + 3].mean((0, 1))))
            else:
                p = im.resize((w, h), Image.LANCZOS if min(w, h) > 24 else Image.BOX, crop(*im.size, W / n / (H / m)), 2.0)
                p = p.transpose(Image.FLIP_LEFT_RIGHT) if t < 0 else p
                done[(t, w, h)] = p
        out.paste(p, (xs[i], ys[j]))
    k = b.get("mix", 0.35)
    if k <= 0:
        return out
    have = np.asarray(out.resize((3 * n, 3 * m), Image.BOX), np.float32)
    a = np.asarray(out, np.float32)
    more = np.stack([np.asarray(Image.fromarray(k * (goal - have)[:, :, c]).resize((W, H), Image.BICUBIC)) for c in range(3)], 2)
    return Image.fromarray(np.clip(a + more, 0, 255).astype(np.uint8))


def render(recipe, W, H, pics, masks, fonts):
    return Painter(recipe, W, H, pics, masks, fonts).paint()
