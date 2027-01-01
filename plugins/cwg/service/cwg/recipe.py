"""Checks a recipe that comes from the page: only known fields, numbers in their limits. render.py describes the fields."""

import math

from . import render as R
from . import shapes as G
from .colors import rgb
from .rules import text_reason

MOST_LAYERS, MOST_TEXT, MOST_TILES = 200, 4000, 8000
MOST_PIXELS, SMALLEST, LONGEST = 40_000_000, 240, 12000
COLORS = ("bg", "bg2", "fg", "accent", "accent2")
LOOKS = (*R.LOOKS, R.COPY)
SPOT = {"x": (-2, 3), "y": (-2, 3), "w": (0.004, 4), "h": (0.004, 4), "rot": (-360, 360), "op": (0, 1)}
SOFT = {"shadow": (0, 1.5), "glow": (0, 1.5), "outline": (0, 0.06)}
FIELDS = {   # per kind of layer: numbers (lowest, highest), one of a list, colors, switches
    "photo": (dict(SPOT, fx=(0, 1), fy=(0, 1), zoom=(1, 30), r=(0, 0.5), border=(0, 0.1), seed=(0, 1e9), look_k=(0, 1), blur=(0, 0.2), dark=(0, 1), shadow=(0, 1.5)),
              {"shape": G.SHAPES, "look": LOOKS, "blend": R.BLENDS}, ("line",), ("flip", "off")),
    "cut": (dict(SPOT, **SOFT, soft=(0, 3), r=(0, 0.5), seed=(0, 1e9), look_k=(0, 1)), {"shape": G.SHAPES, "look": LOOKS, "blend": R.BLENDS}, ("line", "glow_color"), ("flip", "off")),
    "text": (dict(SPOT, size=(0, 0.8), most=(0.01, 0.8), k=(0.4, 4), tracking=(-0.08, 0.6), leading=(0.6, 2.5), plate_op=(0, 1)),
             {"align": ("left", "center", "right"), "valign": ("top", "middle", "bottom"), "fx": R.FX, "plate": R.PLATES}, ("color", "accent", "stroke", "plate_color"), ("upper", "off", "credit")),
    "shape": (dict(SPOT, r=(0, 0.5), line=(0, 0.1), seed=(0, 1e9), shadow=(0, 1.5), glow=(0, 1.5)), {"shape": G.SHAPES, "blend": R.BLENDS}, ("color", "glow_color"), ("off",)),
    "shade": (dict(SPOT), {"side": ("top", "right", "bottom", "left")}, ("color",), ("off",)),
    "veil": (dict(SPOT, k=(0.1, 4), r=(0, 0.5)), {"kind": ("blur", "pixel", "bar"), "shape": G.SHAPES}, ("color",), ("off",)),
}
GROUND = ({"size": (0.2, 5), "angle": (-360, 360), "seed": (0, 1e9), "k": (0, 1), "fx": (0, 1), "fy": (0, 1), "zoom": (1, 10), "blur": (0.002, 0.2), "dark": (0, 1), "mix": (0, 1)},
          {"kind": (*G.PATTERNS, "words", "blur", "mosaic"), "look": LOOKS}, ("a", "b", "c", "tint"), ("hollow",))
GRADE = ({"k": (0, 1), "grain": (0, 1), "vignette": (0, 1), "bloom": (0, 1)}, {"look": LOOKS}, (), ())


def number(v, lo, hi):
    v = float(v)
    if not math.isfinite(v):
        raise ValueError("this is no number")
    return round(min(hi, max(lo, v)), 5)


def color(v):
    v = str(v)
    if v in COLORS:
        return v
    return "#%02x%02x%02x" % rgb(v)                      # raises ValueError for anything else


def fields(x, rules):
    nums, lists, cols, flags = rules
    out = {k: number(x[k], *lim) for k, lim in nums.items() if x.get(k) is not None}
    if "seed" in out:
        out["seed"] = int(out["seed"])
    for k, allowed in lists.items():
        if x.get(k) is not None:
            if x[k] not in allowed:
                raise ValueError("unknown %s: %s" % (k, str(x[k])[:40]))
            out[k] = x[k]
    out.update({k: color(x[k]) for k in cols if x.get(k)})
    out.update({k: True for k in flags if x.get(k)})
    return out


def tone(t):
    """The numbers of a copied look: brightness, tints from dark to bright, strength of the colors."""
    y, c = [number(v, 0, 1) for v in t["y"]], [[number(v, -0.5, 0.5) for v in x] for x in t["c"]]
    if len(y) != len(R.STEPS) or not 2 <= len(c) <= 9 or any(len(x) != 2 for x in c):
        raise ValueError("this is no look")
    return {"y": y, "c": c, "s": number(t["s"], 0, 1)}


def size(w, h):
    w, h = int(w), int(h)
    if min(w, h) < SMALLEST or max(w, h) > LONGEST or w * h > MOST_PIXELS:
        raise ValueError("sizes from %d to %d pixels and up to %d megapixels are possible" % (SMALLEST, LONGEST, MOST_PIXELS // 10 ** 6))
    return w, h


def check(r, people=None):
    """The recipe with known fields only. people(pic, who or None) -> set of performers; needed for the outline rule."""
    w, h = size(r["w"], r["h"])
    out = {"v": 1, "type": "caption" if r.get("type") == "caption" else "wallpaper", "w": w, "h": h, "layers": []}
    p = r.get("palette") or {}
    out["palette"] = dict({k: color(p.get(k) or d) for k, d in (("bg", "#14161c"), ("bg2", "#2b3040"), ("fg", "#ffffff"), ("accent", "#ff5c8a"), ("accent2", "#5cc8ff"))}, scheme=str(p.get("scheme") or "")[:20])
    if any(not v.startswith("#") for k, v in out["palette"].items() if k != "scheme"):
        raise ValueError("a palette needs real colors")
    if p.get("tone"):
        out["palette"]["tone"] = tone(p["tone"])
    b = r.get("bg") or {}
    out["bg"] = fields(b, GROUND)
    if out["bg"].get("kind") in ("blur", "mosaic"):
        out["bg"]["pic"] = int(b["pic"])
    if out["bg"].get("kind") == "mosaic":
        n, m, t = int(b["cols"]), int(b["rows"]), [int(v) for v in b["tiles"]]
        if min(n, m) < 2 or n * m > MOST_TILES or len(t) != n * m:
            raise ValueError("a mosaic needs a picture for every tile, %d at most" % MOST_TILES)
        out["bg"].update(cols=n, rows=m, tiles=t)
    if out["bg"].get("kind") == "words":
        out["bg"].update(text=str(b.get("text") or "")[:200], font=str(b.get("font") or "")[:80])
        if text_reason(out["bg"]["text"]):
            raise ValueError("texts about minors are not possible here")
    if b.get("at"):
        out["bg"]["at"] = [number(v, -0.5, 1.5) for v in b["at"][:2]]
    out["grade"] = fields(r.get("grade") or {}, GRADE)
    if len(r["layers"]) > MOST_LAYERS:
        raise ValueError("%d layers at most" % MOST_LAYERS)
    for L in r["layers"]:
        if L.get("t") not in FIELDS:
            raise ValueError("unknown kind of layer")
        n = dict(fields(L, FIELDS[L["t"]]), t=L["t"])
        if any(k not in n for k in "xywh"):
            raise ValueError("a layer has no place")
        if L["t"] in ("photo", "cut"):
            n["pic"] = int(L["pic"])
        if L["t"] == "cut":
            n["who"], g = int(L["who"]), [number(v, 0, 1) for v in L["region"]]
            if len(g) != 4 or g[2] - g[0] < 0.002 or g[3] - g[1] < 0.002:
                raise ValueError("a cutout without an area")
            n["region"] = g
        if L["t"] == "text":
            n["text"] = str(L.get("text") or "")[:MOST_TEXT]
            if text_reason(n["text"]):
                raise ValueError("texts about minors are not possible here")
            n.update({k: str(L[k])[:80] for k in ("font", "head") if L.get(k)})
        out["layers"].append(n)
    s = r.get("screens")
    if s:
        out["screens"] = [[number(v, 0, 1) for v in x[:4]] for x in s[:6]]
    if isinstance(r.get("reserve"), dict):
        out["reserve"] = {k: number(r["reserve"].get(k) or 0, 0, 0.45) for k in ("top", "right", "bottom", "left")}
    if isinstance(r.get("made"), dict):
        m = r["made"]
        out["made"] = {k: m[k] for k in ("layout", "picks", "text", "cat", "caption", "style") if k in m}
        if isinstance(m.get("seeds"), dict):             # for variations later on
            out["made"]["seeds"] = {k: int(number(m["seeds"].get(k) or 0, 0, 1e12)) for k in "lpct"}
    if people:
        stickers(out, people)
    return out


def stickers(r, people, least=0.005):
    """Bodies of different people in one design always keep a visible outline, so that nobody takes them for one photo or one body."""
    who = []
    for L in r["layers"]:
        if L["t"] in ("photo", "cut"):
            who.append((L, frozenset(people(L["pic"], L.get("who"))) or frozenset({-L["pic"]})))
    for L, p in who:
        if L["t"] == "cut" and any(o is not L and o["pic"] != L["pic"] and not p & q for o, q in who):
            L["outline"] = max(L.get("outline") or 0, least)
    return r
