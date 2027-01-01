"""Colors: harmonies in a space that matches the eye (OKLCH), schemes, what a picture consists of, and what can be read on what."""

import math

import numpy as np
from PIL import Image

_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566], [0.0883024619, 0.2817188376, 0.6299787005]])
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099], [0.0259040371, 0.7827717662, -0.8086757660]])
_I1, _I2 = np.linalg.inv(_M1), np.linalg.inv(_M2)


def linear(c):
    c = np.asarray(c, float)
    return np.where(c <= 0.04045, c / 12.92, ((np.maximum(c, 0) + 0.055) / 1.055) ** 2.4)


def oklab(rgb):
    """Colors 0 to 1, last axis r g b -> L a b"""
    return np.cbrt(linear(rgb) @ _M1.T) @ _M2.T


def from_oklab(lab):
    c = (np.asarray(lab, float) @ _I2.T) ** 3 @ _I1.T
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.maximum(c, 0) ** (1 / 2.4) - 0.055)


def rgb(h):
    """"#e0309a" -> (224, 48, 154)"""
    h = h.lstrip("#")
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hexa(c):
    return "#%02x%02x%02x" % tuple(int(min(255, max(0, round(float(v))))) for v in c)


def lch(h):
    """Lightness 0 to 1, colorfulness 0 to about 0.33, hue in degrees"""
    L, a, b = oklab(np.array(rgb(h)) / 255)
    return float(L), float(math.hypot(a, b)), math.degrees(math.atan2(b, a)) % 360


def make(L, C, hue):
    """The color with this lightness and hue, as colorful as a screen can show it (C at most)."""
    t, L = math.radians(hue), min(1.0, max(0.0, L))
    lo, hi = 0.0, C
    for k in range(12):
        c = hi if k == 0 else (lo + hi) / 2
        x = from_oklab([L, c * math.cos(t), c * math.sin(t)])
        if (x > -0.002).all() and (x < 1.002).all():
            if k == 0:
                break
            lo = c
        else:
            hi, c = c, lo
    return hexa(255 * np.clip(from_oklab([L, c * math.cos(t), c * math.sin(t)]), 0, 1))


def mix(a, b, k):
    """k = 0: a, k = 1: b"""
    x, y = oklab(np.array(rgb(a)) / 255), oklab(np.array(rgb(b)) / 255)
    return hexa(255 * np.clip(from_oklab(x + (y - x) * k), 0, 1))


def luminance(h):
    return float(linear(np.array(rgb(h)) / 255) @ [0.2126, 0.7152, 0.0722])


def contrast(a, b):
    """1 to 21. 4.5 and more is easy to read, 3 is enough for large letters."""
    x, y = sorted((luminance(a), luminance(b)))
    return (y + 0.05) / (x + 0.05)


def readable(c, ground, least=4.5):
    """This color, made lighter or darker until it can be read on the ground."""
    if contrast(c, ground) >= least:
        return c
    L, C, hue = lch(c)
    up = contrast("#ffffff", ground) >= contrast("#000000", ground)
    for k in range(1, 21):
        n = make(L + (1 - L) * k / 20 if up else L * (1 - k / 20), C, hue)
        if contrast(n, ground) >= least:
            return n
    return "#ffffff" if up else "#000000"


def dominant(im, n=5):
    """What a picture consists of: [(color, share)], the biggest first. k-means over a tiny copy, always with the same result."""
    a = oklab(np.asarray(im.convert("RGB").resize((48, 48), Image.BOX), float).reshape(-1, 3) / 255)
    order = np.argsort(a[:, 0], kind="stable")
    mid = a[order[(np.arange(n) * 2 + 1) * len(a) // (2 * n)]].copy()
    for _ in range(12):
        near = ((a[:, None] - mid[None]) ** 2).sum(2).argmin(1)
        for k in range(n):
            if (near == k).any():
                mid[k] = a[near == k].mean(0)
    count = np.bincount(near, minlength=n)
    return [(hexa(255 * np.clip(from_oklab(mid[k]), 0, 1)), round(float(count[k]) / len(a), 3)) for k in np.argsort(-count, kind="stable") if count[k]]


# ------------------------------------------------------------------ schemes
# hue, colorfulness and lightness of ground and accent; "any": a hue by chance
SCHEMES = {
    "night": dict(bg=(0.17, 0.03, "any"), bg2=(0.30, 0.09, 0), accent=(0.72, 0.20, 0), accent2=(0.80, 0.15, 60)),
    "neon": dict(bg=(0.14, 0.05, 300), bg2=(0.30, 0.17, 300), accent=(0.70, 0.27, 340), accent2=(0.86, 0.16, 200)),
    "noir": dict(bg=(0.13, 0.0, 0), bg2=(0.32, 0.0, 0), accent=(0.58, 0.23, 27), accent2=(0.90, 0.0, 0)),
    "gold": dict(bg=(0.16, 0.012, 80), bg2=(0.33, 0.04, 75), accent=(0.80, 0.13, 85), accent2=(0.92, 0.06, 95)),
    "wine": dict(bg=(0.23, 0.09, 15), bg2=(0.38, 0.14, 15), accent=(0.88, 0.05, 80), accent2=(0.70, 0.17, 25)),
    "royal": dict(bg=(0.22, 0.10, 305), bg2=(0.38, 0.16, 305), accent=(0.84, 0.14, 88), accent2=(0.76, 0.14, 320)),
    "ocean": dict(bg=(0.24, 0.06, 240), bg2=(0.44, 0.10, 225), accent=(0.84, 0.12, 190), accent2=(0.80, 0.14, 75)),
    "forest": dict(bg=(0.24, 0.05, 155), bg2=(0.42, 0.09, 150), accent=(0.86, 0.15, 115), accent2=(0.78, 0.12, 60)),
    "sunset": dict(bg=(0.27, 0.10, 330), bg2=(0.60, 0.19, 30), accent=(0.84, 0.15, 75), accent2=(0.74, 0.17, 10)),
    "candy": dict(bg=(0.93, 0.05, 350), bg2=(0.82, 0.12, 350), accent=(0.58, 0.25, 355), accent2=(0.62, 0.18, 300)),
    "pastel": dict(bg=(0.94, 0.03, "any"), bg2=(0.86, 0.07, 40), accent=(0.55, 0.15, 0), accent2=(0.62, 0.13, 120)),
    "lavender": dict(bg=(0.92, 0.04, 305), bg2=(0.80, 0.09, 300), accent=(0.48, 0.18, 300), accent2=(0.60, 0.17, 350)),
    "peach": dict(bg=(0.94, 0.04, 60), bg2=(0.85, 0.10, 45), accent=(0.58, 0.19, 30), accent2=(0.52, 0.10, 200)),
    "mint": dict(bg=(0.94, 0.04, 170), bg2=(0.84, 0.09, 175), accent=(0.48, 0.10, 185), accent2=(0.62, 0.19, 15)),
    "ice": dict(bg=(0.95, 0.015, 230), bg2=(0.82, 0.06, 235), accent=(0.46, 0.13, 250), accent2=(0.60, 0.11, 210)),
    "paper": dict(bg=(0.94, 0.02, 85), bg2=(0.87, 0.035, 80), accent=(0.50, 0.17, 28), accent2=(0.42, 0.06, 60)),
    "gray": dict(bg=(0.24, 0.0, 0), bg2=(0.42, 0.0, 0), accent=(0.86, 0.0, 0), accent2=(0.66, 0.0, 0)),
}
LIGHT = ("candy", "pastel", "lavender", "peach", "mint", "ice", "paper")
AUTO = ("picture", "picture_light", "own")               # from the pictures in the design, or from a color of the user's choice


def _shade(s, base):
    L, C, h = s
    return make(L, C, base if h == "any" else (base + h) % 360 if base is not None else h)


def palette(name, rng, found=(), own=None):
    """{scheme, bg, bg2, fg, accent, accent2}. found: colors of the pictures [(color, share)], own: the user's color. rng: random.Random"""
    turn = rng.random() * 360                                              # always drawn, so that everything after it stays the same
    if name in AUTO:
        if name == "own" and own:
            L, C, hue = lch(own)
        else:
            c = [(share * (0.02 + lch(h)[1]) * (0.3 + rng.random()), lch(h)) for h, share in found]
            L, C, hue = max(c)[1] if c else (0.5, 0.1, turn)
        k = min(1.0, C / 0.12)                                             # a gray picture gets a gray scheme
        light = name == "picture_light" or name == "own" and L > 0.8
        second = hue + rng.choice((30, -30, 180, 150, 210))
        if light:
            p = [make(0.93, 0.045 * k, hue), make(0.82, 0.10 * k, hue), make(0.50, 0.19 * k, hue), make(0.56, 0.17 * k, second)]
        else:
            p = [make(0.20, 0.06 * k, hue), make(0.36, 0.11 * k, hue), make(0.80, 0.17 * k, hue), make(0.80, 0.16 * k, second)]
        if name == "own" and own:
            p[2] = readable(own, p[0], 3)
    else:
        s = SCHEMES.get(name) or SCHEMES["night"]
        base = turn if s["bg"][2] == "any" else None
        p = [_shade(s[k], base) for k in ("bg", "bg2", "accent", "accent2")]
        light = name in LIGHT
    L, C, hue = lch(p[0])
    fg = make(0.24, min(0.05, C), hue) if light else make(0.97, min(0.012, C), hue)
    return {"scheme": name, "bg": p[0], "bg2": p[1], "fg": readable(fg, p[0], 7), "accent": readable(p[2], p[0], 3.2), "accent2": readable(p[3], p[0], 3)}
