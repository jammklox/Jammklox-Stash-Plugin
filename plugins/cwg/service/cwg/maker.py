"""The generator: picks a layout, pictures, colors, letters and a text, and puts a recipe together.

Four random numbers ("seeds") decide: l = layout, p = pictures, c = colors and look, t = text. The same numbers give the same result
as long as the library stays the same. To keep a part of a suggestion, the page sends that part back (keep).
"""

import asyncio
import collections
import json
import logging
import math
import random
import time

import numpy as np
from PIL import Image

from . import colors as C
from . import layouts as Y
from . import masks as K
from . import mosaic as M
from . import recipe as P
from . import render as R
from . import text as T
from .captions import fill, plain
from .cuts import ALL
from .media import NoPicture
from .neighbors import PARTS
from .sources import NEAR, Blocked
from .taste import OPEN

log = logging.getLogger("cwg")
WARM = 0.2                       # how much chance: 0 = always the best one
DARK_PATTERNS = ("plain", "gradient", "glow", "mesh", "rays", "rings", "spiral", "stripes", "dots", "halftone", "waves", "bokeh", "paper", "stars", "hearts", "checker", "grid", "words")
# How pictures and cutouts are finished: frame, edge of a cutout, and the whole picture at the end.
EDITS = {
    "clean": {"frame": {}, "cut": {"shadow": 0.7}, "grade": {}},
    "border": {"frame": {"border": 0.007, "line": "fg"}, "cut": {"outline": 0.006, "line": "fg", "shadow": 0.8}},
    "round": {"frame": {"r": 0.035}, "cut": {"shadow": 1}},
    "sticker": {"frame": {"border": 0.011, "line": "#ffffff", "r": 0.02}, "cut": {"outline": 0.012, "line": "#ffffff", "shadow": 1}},
    "glow": {"frame": {"border": 0.004, "line": "accent"}, "cut": {"glow": 0.95, "glow_color": "accent"}, "grade": {"bloom": 0.3}},
    "paper": {"frame": {"shape": "torn"}, "cut": {"outline": 0.01, "line": "#f7f2e6", "shadow": 1}, "grade": {"grain": 0.22}},
    "film": {"grade": {"grain": 0.42, "vignette": 0.5}},
    "dream": {"frame": {"r": 0.03}, "cut": {"glow": 0.5, "glow_color": "fg"}, "grade": {"bloom": 0.55, "vignette": 0.15}},
}
GRAPHIC = ("rays", "rings", "spiral", "stripes", "dots", "checker", "waves", "hearts", "stars", "grid", "words")


class Empty(ValueError):
    """Nothing fits. code: none (no such picture), small (not enough pixels), cuts (no good cutout), text (no such caption), layout,
    take (the picture the user wants in it has no place there)."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def bits(a, b):
    """In how many bits two fingerprints differ."""
    x = np.bitwise_xor(a, b).view(np.uint8).reshape(-1, 8)
    return np.unpackbits(x, axis=1).sum(1)


class Maker:
    def __init__(self, store, sources, media, cuts, captions, fonts, settings, taste, manners=None):
        """manners: a function that gives the numbers of a copied style (mimic.py)"""
        self.store, self.sources, self.media, self.cuts, self.captions, self.fonts, self.settings = store, sources, media, cuts, captions, fonts, settings
        self.taste, self.manners = taste, manners or (lambda i: None)
        self.recent = collections.deque(maxlen=400)      # pictures in the last suggestions: not again at once
        self.ready = None                                # all stored cutouts as arrays

    # ------------------------------------------------------------------ one suggestion
    async def make(self, q):
        """q: {type, w, h, layout, from, same, rule, k, scheme, own, pattern, look, edit, font, cuts, text, cats, tags, fav, reserve, screens, seeds, keep}
        take: pictures that have to be in it (one at least, as many as there is room for); manner: the number of a copied style;
        credit: a small line with the names of the performers"""
        w, h = P.size(q["w"], q["h"])
        take = list(dict.fromkeys(int(p) for p in q.get("take") or ()))[:40]
        if take:
            ok = await self.sources.allowed(take)
            take = [p for p in take if p in ok]
            if not take:
                raise Empty("take", "this picture may not be used")
        q = dict(q, take=take, manner=self.manners(q["manner"]) if q.get("manner") else None)
        seeds = {k: int((q.get("seeds") or {}).get(k) or random.randrange(1, 10 ** 9)) for k in "lpct"}
        n = max(1, min(4, int(q.get("screens") or 1)))
        if n == 1:
            return await self._one(q, w, h, seeds)
        out, keep = None, dict(q.get("keep") or {})      # several screens: one design for each, in the same colors
        picks = keep.pop("picks", None)
        for i in range(n):
            k = dict(keep, **({"palette": out["palette"], "style": out["made"]["style"]} if out else {}))
            if i and q.get("type") != "caption":
                k["text"] = ""                           # an own text stands on the first screen only
            left = [p for p in q["take"] if out is None or p not in {x[0] for x in out["made"]["picks"]}]
            one = await self._one(dict(q, keep=k, screens=1, take=left), w // n, h, {a: s + 7919 * i * (a in "lpt") for a, s in seeds.items()}, screen=i, picks=picks)
            picks = picks and picks[len(one["made"]["picks"]):]
            out = self._beside(out, one, i, n, w, h)
        out["made"]["seeds"] = seeds
        return out

    async def mosaic(self, q, tiles, job=None):
        """One picture out of many. q as for make(), and tiles: about how many, shape: of a tile, mix: how far their colors are adapted.
        take or keep.picks: the picture that is formed; from: where the tiles come from."""
        w, h = P.size(q["w"], q["h"])
        seeds = {k: int((q.get("seeds") or {}).get(k) or random.randrange(1, 10 ** 9)) for k in "lpct"}
        keep, take = q.get("keep") or {}, [int(p) for p in q.get("take") or ()]
        rows = [r for r in q.get("from") or () if isinstance(r, dict)] or [{}]
        want = Y.Want("photo", 1, 1)
        g = await self._kept(want, keep["picks"][0], rows[0]) if keep.get("picks") else None
        if g is None and take:
            g = await self._given(want, take, rows[0], w, h, 0, True)
            if g is None:
                raise Empty("take", "this picture may not be used")
        if g is None:
            g = (await self.find([want], dict(q, take=(), lean=0), w, h, 0, seeds["p"], [], set(), None))[0]
        self.recent.append(g.pic)
        ids = np.unique(np.concatenate([(await asyncio.to_thread(self.sources.pool, r))["id"] for r in rows]))
        shape = q.get("shape") if q.get("shape") in M.SHAPES else "square"
        cols, lines = M.grid(q.get("tiles") or 1200, w / h, shape)
        ids = await asyncio.to_thread(tiles.choose, ids, min(M.MANY, max(1500, 4 * cols * lines)), seeds["p"])
        await tiles.make([int(i) for i in ids if i != g.pic], job)
        have, signs = await asyncio.to_thread(tiles.signs, [int(i) for i in ids if i != g.pic], shape)
        if len(have) < 12:
            raise Empty("none", "a mosaic needs more pictures than fit this choice")
        style = {"font": "poppins", "head": "poppins", "look": "none", "margin": 0.045}
        text, cat, caption = self._text(q, keep, "wallpaper", seeds)
        kit = Y.Kit(w, h, random.Random(seeds["l"]), style, text, q.get("reserve"), 0, self.fonts)
        p = kit.photo(g, 0, 0, 1, 1)
        bg = {"kind": "mosaic", "pic": g.pic, "fx": p["fx"], "fy": p["fy"], "zoom": p["zoom"], "cols": cols, "rows": lines, "mix": 0.4 if q.get("mix") is None else q["mix"]}
        im = await self.media.same(g.pic, max(640, 3 * max(cols, lines)))
        goal = await asyncio.to_thread(im.resize, (3 * cols, 3 * lines), Image.LANCZOS, R.window({"w": 1, "h": 1, "fx": p["fx"], "fy": p["fy"], "zoom": p["zoom"]}, *im.size, w, h), 3.0)
        bg["tiles"] = await asyncio.to_thread(M.match, goal, have, signs, cols, lines, seeds["l"])
        names = self.names([g]) if q.get("credit", self.settings.get("credit")) else ()
        layers = [*([kit.own()] if kit.letters() else []), *([kit.credit(names)] if names else [])]
        r = {"type": "wallpaper", "w": w, "h": h, "bg": bg, "layers": layers, "grade": {}, "palette": keep.get("palette") or C.palette("picture", random.Random(seeds["c"]), await asyncio.to_thread(C.dominant, g.small)), "reserve": q.get("reserve") or {},
             "made": {"layout": "tiles", "picks": [[g.pic, None, None]], "text": text, "cat": cat, "caption": caption, "style": style}}
        await asyncio.to_thread(self.letters, r, {g.pic: (g.small, (g.w, g.h)), "tiles": {}}, {}, [g])
        r = P.check(r, self.people)
        r["made"]["seeds"] = seeds
        return r

    def _beside(self, out, one, i, n, w, h):
        """Puts the design for one screen next to the others."""
        if out is None:
            out = dict(one, w=w, h=h, layers=[], screens=[[round(j / n, 5), 0, round(1 / n, 5), 1] for j in range(n)], bg=one["bg"] if one["bg"].get("kind") != "blur" else {"kind": "plain"})
            out["made"] = dict(one["made"], layout="screens", picks=[])
        out["made"]["picks"] += one["made"]["picks"]
        if one["bg"].get("kind") == "blur":
            b = one["bg"]
            out["layers"].append({"t": "photo", "pic": b["pic"], "x": i / n, "y": 0, "w": 1 / n, "h": 1, "fx": b.get("fx", 0.5), "fy": b.get("fy", 0.5), "zoom": b.get("zoom", 1), "blur": b.get("blur", 0.05), "dark": b.get("dark", 0.4)})
        for L in one["layers"]:
            x0, x1 = L["x"], L["x"] + L["w"]
            if L["t"] == "photo" and not L.get("rot") and (L.get("shape") or "rect") == "rect":
                x0, x1 = max(0, x0), min(1, x1)           # stays on its screen, other things may reach over to the next one
            out["layers"].append(dict(L, x=(i + x0) / n, w=(x1 - x0) / n))
        return P.check(out, self.people)

    async def _one(self, q, w, h, seeds, screen=0, picks=None):
        keep, kind = q.get("keep") or {}, "caption" if q.get("type") == "caption" else "wallpaper"
        text, cat, caption = self._text(q, keep, kind, seeds)
        look = self.captions.style(cat) if cat else {}
        # Some suggestions ignore the taste, so that there is always something new.
        q = dict(q, lean=0.45 * self.settings["taste"]["k"] if self.taste.on() and random.Random(seeds["p"] + 5).random() >= OPEN else 0)
        names = [keep["layout"]] if keep.get("layout") in Y.LAYOUTS else None
        if names is None:
            want = q.get("layout") or "any"
            want = None if want == "any" else [want] if isinstance(want, str) else list(want)
            rng = random.Random(seeds["l"])
            odds = {k: Y.suits(k, kind, w / h, text or "", q.get("cuts") != "no") for k in Y.LAYOUTS if want is None or k in want}
            if want and len(want) == 1 and want[0] in Y.LAYOUTS and not odds.get(want[0]) and kind in Y.LAYOUTS[want[0]][1]["types"]:
                odds[want[0]] = 1.0                      # asked for by name
            liked = [k for k in look.get("layouts") or () if odds.get(k)]
            odds = {k: v * (3 if k in liked else 1) * (1.6 if q.get("cuts") == "yes" and Y.LAYOUTS[k][1]["cuts"] else 1) * self.room(k, q) * (self.taste.factor("layout", k) if q["lean"] else 1) for k, v in odds.items() if v > 0}
            if not odds:
                raise Empty("layout", "no layout fits this format and text")
            names = []
            while odds and len(names) < 5:
                k = rng.choices(list(odds), list(odds.values()))[0]
                names.append(k)
                del odds[k]
        for again in (False, True):                      # again: too few pictures fit, so one may come twice
            why = None
            for name in names:
                try:
                    return await self._build(name, dict(q, again=again), w, h, kind, seeds, text, cat, caption, look, keep, picks if picks is not None else keep.get("picks"))
                except Empty as exc:
                    why = why or exc
            if why.code != "none" and not q["take"]:
                break
        raise why

    @staticmethod
    def room(name, q):
        """How well the number of pictures in a layout goes with what the user wants to see in it."""
        f, n = Y.LAYOUTS[name][1], len(q["take"])
        need, k = f["photos"] + f["cuts"], 1.0
        if n:
            k *= 2.5 if need == n or name == "popout" and n == 1 else 1.0 if need <= n + 2 else 0.5
        m = q.get("manner")
        if m and m["use"].get("layout"):
            k *= 4.0 if (need > 1) == (m["panels"] > 1) else 1.0
            k *= 2.0 if m["panels"] > 2 and name == ("strips" if m["row"] else "mosaic") else 1.0
        return k

    def _text(self, q, keep, kind, seeds):
        """(text, category, number of the caption)"""
        rng = random.Random(seeds["t"])
        if keep.get("text") is not None:
            return keep["text"], keep.get("cat"), keep.get("caption")
        cats = [str(c) for c in q.get("cats") or ()]
        if q.get("text"):
            return fill(str(q["text"])[:4000], rng, self.settings.get("you") or ""), cats[0] if kind == "caption" and len(cats) == 1 else None, None
        if kind != "caption":
            return "", None, None
        c = self.captions.pick({"cats": cats, "tags": q.get("tags") or (), "fav": q.get("fav")}, rng)
        if c is None:
            raise Empty("text", "there is no text for this choice yet")
        return fill(c["text"], rng, self.settings.get("you") or ""), c["cat"], c["id"]

    async def _build(self, name, q, w, h, kind, seeds, text, cat, caption, look, keep, picks):
        rng = random.Random(seeds["l"] + 1)
        style = keep.get("style") or self.style(random.Random(seeds["c"]), q, kind, text, look, name)
        rule = float(q.get("k") or 1.0) if (q.get("rule") or "need") == "need" else 0.0
        kit = Y.Kit(w, h, rng, style, text, q.get("reserve"), rule, self.fonts)
        run = Y.LAYOUTS[name][0](kit)
        got, taken = [], set()
        layers, wants = None, next(run)
        while layers is None:
            more = await self.find(wants, q, w, h, rule, seeds["p"] + len(got), got, taken, picks)
            got += more
            try:
                wants = run.send(more)
            except StopIteration as end:
                layers = end.value
        there = len({g.pic for g in got} & set(q["take"]))
        if there < (min(1, len(q["take"])) if q.get("again") else min(len(got), len(q["take"]))):         # first all there is room for, as sharp as they should be
            raise Empty("take", "this picture does not fit into this layout")
        if kind == "wallpaper" and kit.letters():
            layers = [*layers, kit.own()]
        if q.get("credit", self.settings.get("credit")):
            names = self.names(got)
            layers = [*layers, kit.credit(names)] if names else layers
        pal = keep.get("palette") or await self.palette(random.Random(seeds["c"] + 1), q, look, got)
        bg = kit.bg or dict(style["bg"])
        r = {"type": kind, "w": w, "h": h, "bg": bg, "layers": layers, "grade": dict(style["grade"]), "palette": pal, "reserve": q.get("reserve") or {},
             "made": {"layout": name, "picks": [[g.pic, g.cut["who"] if g.cut else None, list(g.roi) if g.roi else None] for g in got], "text": text, "cat": cat, "caption": caption, "style": style}}
        small = {g.pic: (g.small, (g.w, g.h)) for g in got}
        masks = {(g.pic, g.cut["who"]): (self.cuts.mask(g.pic, g.cut["who"]), g.cut) for g in got if g.cut}
        await asyncio.to_thread(self.visible, r, small, masks)
        await asyncio.to_thread(self.letters, r, small, masks, got)
        r = P.check(r, self.people)
        r["made"]["seeds"] = seeds
        self.recent.extend(g.pic for g in got)
        return r

    def names(self, got):
        """The performers that can be seen in a design, in the order of its pictures."""
        ids = list(dict.fromkeys(p for g in got for p in ([g.cut["perf"]] if g.cut and g.cut["perf"] else sorted(self.people(g.pic)))))
        name = dict(self.store.within("SELECT id, name FROM perfs WHERE out IS NULL AND id IN (%s)", ids))
        return [name[i] for i in ids if i in name]

    # ------------------------------------------------------------------ look
    def choose(self, q, rng, kind, options):
        """One of them by chance, what the user likes more often (unless this suggestion ignores the taste)."""
        return self.taste.choose(rng, kind, options) if q.get("lean") else rng.choice(list(options))

    def style(self, rng, q, kind, text, look, name):
        """Everything about the look that does not depend on the pictures."""
        def some(key, given, default):
            """What the user wants, otherwise what suits the category, otherwise anything."""
            v = q.get(given) or "any"
            if v != "any":
                v = [v] if isinstance(v, str) else list(v)
                return self.choose(q, rng, given, [x for x in v if x in default] or default)
            return self.choose(q, rng, given, [x for x in look.get(key) or () if x in default] or default)
        faces = self.fonts.faces
        pairs = [p for p in Y.PAIRS if p[0] in faces and p[1] in faces] or [(next(iter(faces)),) * 2]
        f = q.get("font") or "any"
        long = len(plain(text)) if text else 0
        if f != "any" and f in faces:
            head, font = f, next((p[1] for p in pairs if p[0] == f), f)
        else:
            good = [p for p in pairs if p[0] in (look.get("fonts") or ())] or pairs
            if kind == "wallpaper" or name in ("over", "story", "list", "quote"):         # thin lines get lost on a photo and in small letters
                good = [p for p in good if faces[p[0]].kind != "neon"] or good
            if long > 160:                               # much text needs letters that are easy to read
                good = [p for p in good if p[1] in ("poppins", "oswald", "dmserif", "elite")] or good
            head = self.choose(q, rng, "font", [p[0] for p in good])
            font = next(p[1] for p in good if p[0] == head)
        x = self.fonts.get(head)
        upper = bool(look.get("upper")) and long < 120 or x.caps and rng.random() < 0.75 and long < 160
        if "#" not in (text or "")[:1] and long < 90:    # a short text in the font for headlines
            font = head
        fx = rng.choice([v for v in look.get("fx") or ("none", "none", "shadow", "shadow", "long") if v in R.FX])
        fx = "neon" if x.kind == "neon" else fx if long < 120 else "none"
        patterns = [p for p in (look.get("patterns") or DARK_PATTERNS) if p != "words" or kind == "caption" and long < 60]
        pattern = some("patterns", "pattern", tuple(patterns) if (q.get("pattern") or "any") == "any" else DARK_PATTERNS)
        if pattern == "plain" and (q.get("pattern") or "any") == "any" and "plain" not in (look.get("patterns") or ()) and rng.random() < 0.75:
            pattern = rng.choice(("glow", "mesh", "gradient"))
        if pattern == "words" and not text:
            pattern = "mesh"
        bg = {"kind": pattern, "seed": rng.randrange(10 ** 6), "size": rng.choice((0.8, 1, 1, 1.3, 1.8)), "k": round(rng.uniform(0.35, 0.8) if pattern in GRAPHIC else rng.uniform(0.75, 1), 2)}
        if pattern in ("stripes", "dots", "checker", "gradient", "words", "waves"):
            bg["angle"] = rng.choice((0, -30, 30, 45, -12, 90))
        if pattern in ("rays", "rings", "spiral", "glow"):
            bg["at"] = [rng.choice((0.5, 0.3, 0.7)), rng.choice((0.5, 0.4, 0.62))]
        if pattern in GRAPHIC and rng.random() < 0.5:
            bg["c"] = rng.choice(("bg2", "accent2")) if rng.random() < 0.3 else "bg2"
            bg["b"] = "accent" if bg["c"] == "bg2" else "bg2"
            bg["k"] = round(min(bg["k"], 0.28), 2)
        if pattern == "words":
            bg.update(text=plain(text).replace("\n", " ")[:80], font=rng.choice([k for k in ("anton", "bebas", "righteous") if k in faces] or [head]), k=0.3, hollow=rng.random() < 0.5)
        looks = [k for k in (look.get("looks") or R.LOOKS) if k in R.LOOKS]
        photo = some("looks", "look", tuple(looks)) if (q.get("look") or "any") != "any" or rng.random() < 0.4 else "none"
        frame = rng.choice(({}, {"border": 0.006, "line": "fg"}, {"r": 0.022}, {"r": 0.03, "border": 0.006, "line": "fg"}, {"border": 0.009, "line": "accent"}, {"shape": "torn"}))
        cut = rng.choice(({"shadow": 1}, {"shadow": 1}, {"outline": 0.008, "line": "fg", "shadow": 0.9}, {"outline": 0.011, "line": "#ffffff", "shadow": 1}, {"glow": 0.8, "glow_color": "accent"}, {"outline": 0.005, "line": "accent", "shadow": 0.6}))
        grade = {}
        if rng.random() < 0.4:
            grade["grain"] = round(rng.uniform(0.12, 0.35), 2)
        if rng.random() < 0.4:
            grade["vignette"] = round(rng.uniform(0.2, 0.55) * (0.6 if kind == "caption" else 1), 2)        # text in the corners must stay bright
        if rng.random() < 0.12:
            grade["bloom"] = round(rng.uniform(0.2, 0.5), 2)
        edit = q.get("edit") or "any"
        if edit == "any":                                # one of the finishes with a name, or what was drawn above
            edit = self.choose(q, rng, "edit", list(EDITS)) if rng.random() < 0.45 else None
        else:
            edit = self.choose(q, rng, "edit", [x for x in ([edit] if isinstance(edit, str) else list(edit)) if x in EDITS] or ["clean"])
        if edit:
            e = EDITS[edit]
            frame, cut, grade = dict(e.get("frame", frame)), dict(e.get("cut", cut)), dict(e.get("grade", grade))
        m = q.get("manner")
        if m and m["use"].get("tone"):
            photo, grade = "copy", {k: m[k] for k in ("grain", "vignette") if m.get(k)}
        if m and m["use"].get("frame"):
            frame = dict({k: v for k, v in frame.items() if k == "r"}, **({"border": m["border"], "line": m["line"]} if m.get("border") else {}))
        return {"font": font, "head": head, "upper": upper, "fx": fx, "bg": bg, "look": photo, "edit": edit, "frame": frame, "cut": cut, "grade": grade, "margin": 0.055 if kind == "caption" else 0.045}

    async def palette(self, rng, q, look, got):
        m = q.get("manner")
        if not m:
            return await self._palette(rng, q, look, got)
        p = dict(m["palette"], scheme="copy") if m["use"].get("colors") else await self._palette(rng, q, look, got)
        return dict(p, tone=m["tone"]) if m["use"].get("tone") else p

    async def _palette(self, rng, q, look, got):
        v = q.get("scheme") or "any"
        every = [*C.SCHEMES, "picture", "picture", "picture_light"]
        if v == "any":
            v = self.choose(q, rng, "scheme", [s for s in look.get("schemes") or () if s in every] or every)
        elif not isinstance(v, str):
            v = self.choose(q, rng, "scheme", [s for s in v if s in C.SCHEMES or s in C.AUTO] or every)
        found = []
        if v in C.AUTO:
            for g in got[:4]:
                found += [(c, share / len(got[:4])) for c, share in await asyncio.to_thread(C.dominant, g.small)]
        return C.palette(v, rng, found, q.get("own"))

    # ------------------------------------------------------------------ pictures
    def people(self, pic, who=None):
        """Who is in a picture (or: who is this cutout)."""
        if who is not None:
            c = self.cuts.get(pic, who)
            if c and c["perf"]:
                return {c["perf"]}
        return {r[0] for r in self.store.q("SELECT perf FROM pic_perfs WHERE pic=?", (pic,))}

    async def find(self, wants, q, W, H, rule, seed, before, taken, picks):
        """A picture for every Want. before: what this design has already."""
        rows = [r for r in q.get("from") or () if isinstance(r, dict)] or [{}]
        out = []
        for j, want in enumerate(wants):
            k = len(before) + j
            rng = np.random.default_rng([seed, j])
            row = dict(rows[k % len(rows)])
            same = before[0] if q.get("same") and before else out[0] if q.get("same") and out else out[want.like] if want.like is not None and want.like < len(out) else None
            if same is not None and same.perf:
                row["perfs"] = [same.perf]
            pick = picks[k] if picks and k < len(picks) else None
            g = await self._kept(want, pick, row) if pick else None
            left = [p for p in q.get("take") or () if p not in taken] if g is None else ()
            if left:
                g = await self._given(want, left, row, W, H, rule, q.get("again"))
            if g is None:
                g = await (self._photo if want.kind == "photo" else self._body)(want, row, q, W, H, rule, rng, taken, [*before, *out])
            taken.add(g.pic)
            out.append(g)
        return out

    async def _kept(self, want, pick, row):
        """The same picture as before, if it is still possible."""
        pic, who, roi = int(pick[0]), pick[1] if len(pick) > 1 else None, pick[2] if len(pick) > 2 else None
        if pic not in await self.sources.allowed([pic]):
            return None
        if want.kind == "cut":
            cuts = await self.cuts.of(pic)
            c = next((c for c in cuts if c["who"] == who), cuts[0] if cuts else None)
            return await self._got(pic, roi, c, row) if c else None
        return await self._got(pic, roi, None, row)

    async def _given(self, want, left, row, W, H, rule, again):
        """The one of these pictures that suits the place best. None: none of them does. again: then also one that is too small or loses a lot."""
        ok, best, part = await self.sources.allowed(left), None, [str(x) for x in (*(row.get("exact") or ()), *(row.get("parts") or ()))]
        for pic in [p for p in left if p in ok][:10]:
            try:
                size = (await self.media.open(pic, 64))[1]
                if want.kind == "photo":
                    sharp, lost = (float(v) for v in self.place(want, float(size[0]), float(size[1]), W, H))
                    if not again and (rule and sharp < rule * 0.999 or lost > 0.6):
                        continue
                    found = [(0.1 * min(2, sharp) - 2 * lost, None)]
                else:
                    cuts = await self.cuts.of(pic)
                    cuts = [c for c in cuts if c["part"] in part] or [c for c in cuts if not c["part"]]
                    found = [(float(self.suits(Y.Want("cut", want.w, want.h, want.whole, want.at, least=0.2) if again else want, np.array([c["box"]], float), np.array([size], float), np.array([c["edges"]], float), np.array([max(c["neat"], K.CLEAN if c["own"] or again else 0)]),
                                               np.array([standing(c["points"])]), W, H, rule)[0]), c) for c in cuts[:4]]
                for v, c in found:
                    if np.isfinite(v) and (best is None or v > best[0]):
                        best = v, pic, c
            except (NoPicture, Blocked) as exc:
                log.info("picture %d is left out: %s", pic, exc)
        return await self._got(best[1], self._where(best[1], row) if not (best[2] and best[2]["part"]) else None, best[2], row) if best else None

    def _where(self, pic, row):
        """Where the chosen part of the body is in this picture, if somebody has looked for it."""
        for p in row.get("parts") or ():
            r = self.store.one("SELECT boxes FROM parts WHERE pic=? AND part=? ORDER BY covered", (pic, p))
            if r:
                b = json.loads(r[0])
                return [round(v, 5) for v in (min(x[0] for x in b), min(x[1] for x in b), max(x[0] + x[2] for x in b), max(x[1] + x[3] for x in b))]
        return None

    async def _got(self, pic, roi, cut, row, whose=0):
        """row: what was asked for; whose: the performer the chosen part belongs to."""
        a = self.sources.about([pic])[pic]
        small, size = await self.media.open(pic, 420)
        if max(small.size) > 640:
            small = await self.media.small(pic, 420)
        region = None
        if cut and roi:                                   # a part of the body: a bit more than its box, but not more than the body
            x0, y0, x1, y1 = roi
            mx, my, b = 0.3 * (x1 - x0), 0.3 * (y1 - y0), cut["box"]
            region = [max(b[0], x0 - mx), max(b[1], y0 - my), min(b[2], x1 + mx), min(b[3], y1 + my)]
            if region[2] - region[0] < 0.01 or region[3] - region[1] < 0.01:
                region = None
        names, asked = [p["id"] for p in a["perfs"]], {int(p) for p in row.get("perfs") or ()}
        perf = cut and cut["perf"] or whose or next((p for p in names if p in asked), names[0] if names else 0)          # others may be in the picture as well
        faces = a["faces"]
        if not faces:                                     # nobody has looked for faces, but the cutouts know where the heads are
            for c in self.cuts.list([pic]).get(pic, [])[:3]:
                head = K.head_of([[p[0] * size[0], p[1] * size[1], p[2]] for p in c["points"]]) if c["points"] else None
                if head:
                    faces.append([(head[0] - 0.6 * head[2]) / size[0], (head[1] - 0.9 * head[2]) / size[1], (head[0] + 0.6 * head[2]) / size[0], (head[1] + 0.8 * head[2]) / size[1]])
        return Y.Got(pic, size[0], size[1], faces, roi, cut, [round(v, 5) for v in region] if region else None, perf, small)

    def _base(self, pool, taken, got, q):
        """Points that do not depend on the place: rating, taste, not seen lately, no near copies of what is already in the design."""
        n = len(pool["id"])
        s = 0.25 * pool["rating"] / 100
        if q.get("lean"):
            s = s + q["lean"] * self.taste.of(pool["id"])
        if self.recent:
            s = s - 1.0 * np.isin(pool["id"], np.fromiter(self.recent, np.int64))
        used = self.sources.used()
        if used:
            now, at = time.time(), np.searchsorted(pool["id"], list(used)) if (np.diff(pool["id"]) >= 0).all() else None
            if at is not None:
                for (pic, (k, t)), i in zip(used.items(), at):
                    while i < n and pool["id"][i] == pic:
                        s[i] -= 0.5 * math.exp(-(now - (t or 0)) / (14 * 86400)) + 0.05 * min(k, 6)
                        i += 1
        _, where, count = np.unique(pool["perf"], return_inverse=True, return_counts=True)
        s = s - 0.5 * WARM * np.log(count[where])        # somebody with a thousand pictures must not push out somebody with ten
        bad = np.isin(pool["id"], np.fromiter(taken, np.int64)) if taken else np.zeros(n, bool)
        for g in got:
            i = np.flatnonzero(pool["id"] == g.pic)
            if len(i) and pool["phash"][i[0]]:
                bad |= (bits(pool["phash"], pool["phash"][i[0]]) <= NEAR) & (pool["phash"] != 0)
        return np.where(bad, s - 5 if q.get("again") else -np.inf, s)

    @staticmethod
    def place(want, pw, ph, W, H):
        """(how many pixels a picture has for each one of this box, which share of the picture is cut off). pw, ph: one size or arrays."""
        bw, bh = want.w * W, want.h * H
        if want.free:                                     # the box takes the shape of the picture
            return np.maximum(pw / bw, ph / bh), 0.25 * np.abs(np.log((pw / ph) / (bw / bh)))
        a = bw / bh
        cw = np.minimum(pw, ph * a)
        return cw / bw, 1 - cw * cw / a / (pw * ph)

    async def _photo(self, want, row, q, W, H, rule, rng, taken, got):
        pool = await asyncio.to_thread(self.sources.pool, row)
        if not pool["n"]:
            raise Empty("none", "no picture fits this choice")
        pw, ph = pool["w"].astype(float), pool["h"].astype(float)
        sharp, lost = self.place(want, pw, ph, W, H)
        s = self._base(pool, taken, got, q) - 2.0 * lost
        if "roi" in pool and not want.free:               # the chosen part has to be in the box, and big
            r, bw, a = pool["roi"], want.w * W, want.w * W / (want.h * H)
            cw = np.minimum(pw, ph * a)
            need = np.maximum((r[:, 2] - r[:, 0]) * pw, (r[:, 3] - r[:, 1]) * ph * a)
            seen = np.maximum(1.5 * need, bw * rule) if rule else 1.5 * need
            s = s + 2.0 * lost - 3.0 * np.maximum(0, need / cw - 1) + 1.6 * np.minimum(0.667, need / np.minimum(np.maximum(seen, need), cw))
        s = s + 0.06 * np.log2(np.clip(sharp, 0.25, 4))
        if rule:
            if not (sharp >= rule * 0.999).any():
                raise Empty("small", "no picture is big enough for this format")
            s = np.where(sharp >= rule * 0.999, s, -np.inf)
        s = s + WARM * rng.gumbel(size=len(s))
        for _ in range(12):
            i = int(np.argmax(s))
            if not np.isfinite(s[i]):
                break
            s[i] = -np.inf
            pic = int(pool["id"][i])
            try:
                if pic in await self.sources.allowed([pic]):
                    part = "roi" in pool
                    return await self._got(pic, [round(float(v), 5) for v in pool["roi"][i]] if part else None, None, row, int(pool["perf"][i]) if part else 0)
            except (NoPicture, Blocked) as exc:
                log.info("picture %d is left out: %s", pic, exc)
        raise Empty("none", "no picture fits this choice")

    # ------------------------------------------------------------------ bodies
    def _ready(self):
        """All stored cutouts as arrays, made again when something has changed."""
        sign = self.store.one("SELECT count(*), total(rev), total(hidden), max(made) FROM cuts")
        if self.ready is None or self.ready["sign"] != sign:
            rows = self.store.q("SELECT c.pic, c.who, c.box, c.edges, c.neat - CASE WHEN c.who=99 THEN 0.15 WHEN c.part IS NOT NULL THEN 0 ELSE 0.05 * (min(6, coalesce(l.n, 1)) - 1) END, c.perf, c.points, p.w, p.h, c.part FROM cuts c JOIN pics p ON p.id=c.pic LEFT JOIN looked l ON l.pic=c.pic WHERE c.hidden=0 ORDER BY c.pic, c.who")
            box, edge = [json.loads(r[2]) for r in rows], [json.loads(r[3]) for r in rows]
            self.ready = {"sign": sign, "pic": np.array([r[0] for r in rows], np.int64), "who": np.array([r[1] for r in rows], np.int64), "perf": np.array([r[5] or 0 for r in rows], np.int64),
                          "box": np.array(box, np.float64).reshape(-1, 4), "edges": np.array(edge, np.float64).reshape(-1, 4), "neat": np.array([r[4] or 0 for r in rows], np.float64),
                          "size": np.array([(r[7], r[8]) for r in rows], np.float64).reshape(-1, 2), "whole": np.array([standing(json.loads(r[6]) if r[6] else None) for r in rows], bool), "part": np.array([r[9] or "" for r in rows], str)}
        return self.ready

    @staticmethod
    def suits(want, region, size, edges, neat, whole, W, H, rule):
        """Points for bodies (arrays) in a place, -inf for those that do not work."""
        bw, bh = (region[:, 2] - region[:, 0]) * size[:, 0], (region[:, 3] - region[:, 1]) * size[:, 1]
        a = np.maximum(0.01, bw / np.maximum(1, bh))
        hh = np.minimum(want.h * H, want.w * W / a)       # how high it could stand there, in our pixels
        high = np.minimum(hh, bh / rule) if rule else hh
        fill_ = high / (want.h * H)
        s = 1.6 * np.minimum(1, fill_) - 1.5 * (1 - neat) - 1.2 * (edges[:, 1] > 0.04) - 0.55 * ((edges[:, 0] > 0.04) | (edges[:, 2] > 0.04)) - (0.1 if want.at == "bottom" else 0.5) * (edges[:, 3] > 0.04)
        if want.whole:
            s = s + 0.6 * whole
        return np.where((fill_ < want.least) | (neat < K.CLEAN), -np.inf, s)

    async def _body(self, want, row, q, W, H, rule, rng, taken, got):
        pool = await asyncio.to_thread(self.sources.pool, row)
        if not pool["n"]:
            raise Empty("none", "no picture fits this choice")
        exact = [str(x) for x in row.get("exact") or ()]
        part = "roi" in pool and not exact
        base = self._base(pool, taken, got, q)
        order = np.argsort(pool["id"], kind="stable")
        r = self._ready()
        at = order[np.minimum(np.searchsorted(pool["id"], r["pic"], sorter=order), len(order) - 1)] if len(r["pic"]) else np.zeros(0, int)
        in_pool = pool["id"][at] == r["pic"] if len(at) else np.zeros(0, bool)
        if row.get("perfs"):                              # somebody else may be in the picture as well
            in_pool &= np.isin(r["perf"], [0, *map(int, row["perfs"])])
        # Parts that were cut out by hand have their own outline. They are for those who ask for this part, never a body as a whole.
        own = np.isin(r["part"], exact or [x for x in row.get("parts") or () if x in PARTS]) & (r["part"] != "")
        in_pool &= own if exact else own | (r["part"] == "")
        region = r["box"]
        if part and len(at):
            o = pool["roi"][at].astype(np.float64)
            m = 0.3 * np.stack([o[:, 2] - o[:, 0], o[:, 3] - o[:, 1]], 1)
            region = np.where(own[:, None], region, np.stack([np.maximum(region[:, 0], o[:, 0] - m[:, 0]), np.maximum(region[:, 1], o[:, 1] - m[:, 1]), np.minimum(region[:, 2], o[:, 2] + m[:, 0]), np.minimum(region[:, 3], o[:, 3] + m[:, 1])], 1))
            in_pool &= (region[:, 2] - region[:, 0] > 0.01) & (region[:, 3] - region[:, 1] > 0.01)
        s = np.where(in_pool, self.suits(want, region, r["size"], r["edges"] * 0 if part or exact else r["edges"], r["neat"], r["whole"], W, H, rule) + 0.5 * own + (base[at] if len(at) else 0), -np.inf) if len(at) else np.zeros(0)
        good = np.isfinite(s)
        new = not exact and q.get("cuts") != "ready" and rng.random() < (1.0 if good.sum() < 3 else 0.6 if good.sum() < 20 else 0.25)
        if new:
            g = await self._fresh(want, row, pool, base, part, W, H, rule, rng)
            if g:
                return g
        s = s + WARM * rng.gumbel(size=len(s))
        for _ in range(8):
            if not len(s) or not np.isfinite(s.max()):
                break
            i = int(np.argmax(s))
            s[i] = -np.inf
            pic = int(r["pic"][i])
            try:
                if pic in await self.sources.allowed([pic]):
                    c = self.cuts.get(pic, int(r["who"][i]))
                    if c:
                        self.cuts.mask(pic, c["who"])
                        box = part and not own[i]
                        return await self._got(pic, [round(float(v), 5) for v in pool["roi"][at[i]]] if box else None, c, row, int(pool["perf"][at[i]]) if box else 0)
            except ValueError as exc:
                log.info("cutout of picture %d is left out: %s", pic, exc)
        if not new and not exact and q.get("cuts") != "ready":
            g = await self._fresh(want, row, pool, base, part, W, H, rule, rng)
            if g:
                return g
        raise Empty("cuts", "no good cutout for this choice")

    async def _fresh(self, want, row, pool, base, part, W, H, rule, rng):
        """Makes a new cutout: tries the most promising pictures, 2 to 3 seconds each."""
        seen = np.fromiter((x[0] for x in self.store.q("SELECT pic FROM looked")), np.int64)
        pw, ph = pool["w"].astype(float), pool["h"].astype(float)
        high = (pool["roi"][:, 3] - pool["roi"][:, 1]) * ph * 1.6 if part else 0.85 * ph
        # A body is about 0.45 times as wide as it is high.
        need = min(want.h * H, want.w * W / 0.45)
        s = base + 0.5 * np.minimum(1, high / need) + 0.35 * (ph > pw) + 0.4 * self._alone(pool) + WARM * rng.gumbel(size=len(base))
        if rule:
            s = np.where(high / rule < 0.5 * need, -np.inf, s)
        s = np.where(np.isin(pool["id"], seen), -np.inf, s)
        best = None
        for _ in range(4):
            i = int(np.argmax(s))
            if not np.isfinite(s[i]):
                break
            s[i] = -np.inf
            pic = int(pool["id"][i])
            try:
                cuts = await self.cuts.of(pic) if pic in await self.sources.allowed([pic]) else []
            except Blocked:
                continue
            roi = [round(float(v), 5) for v in pool["roi"][i]] if part else None
            cuts = [c for c in cuts if not c["part"]]
            for c in [*cuts[:3], *(c for c in cuts[3:] if c["who"] == ALL)]:
                if row.get("perfs") and c["perf"] and c["perf"] not in map(int, row["perfs"]):
                    continue
                g = await self._got(pic, roi, c, row, int(pool["perf"][i]) if part else 0)
                if part and g.region == c["box"]:
                    continue
                v = float(self.suits(want, np.array([g.region]), np.array([[g.w, g.h]], float), np.array([c["edges"]]) * (not part), np.array([c["neat"]]), np.array([standing(c["points"])]), W, H, rule)[0])
                if best is None or v > best[0]:
                    best = v, g
            if best and best[0] > 0.7:
                break
        return best[1] if best and np.isfinite(best[0]) else None

    def _alone(self, pool):
        """1 for pictures with one person, as far as we know."""
        if "alone" not in pool:
            two = {r[0] for r in self.store.q("SELECT pic FROM parts WHERE alone=0 UNION SELECT pic FROM pic_perfs GROUP BY pic HAVING count(*)>1")}
            pool["alone"] = ~np.isin(pool["id"], np.fromiter(two, np.int64))
        return pool["alone"]

    def visible(self, r, small, masks):
        """A dark body on a dark ground gets a light around it or an outline."""
        for i, L in enumerate(r["layers"]):
            if L["t"] != "cut" or L.get("outline") or L.get("glow") or L.get("op", 1) < 0.9:
                continue
            k = 240 / max(r["w"], r["h"])
            p = R.Painter(dict(r, layers=r["layers"][:i]), max(40, round(r["w"] * k)), max(40, round(r["h"] * k)), small, masks, self.fonts)
            p.paint(grade=False)
            back = np.asarray(p.c.convert("L"), np.float32) / 255
            p.layer(dict(L, shadow=0))
            a = np.asarray(p.c.convert("L"), np.float32) / 255
            on = np.abs(a - back) > 0.004
            x, y, w, h = p.box(L)
            area = on[max(0, y):y + h, max(0, x):x + w]
            if area.size and (np.abs(a - back)[max(0, y):y + h, max(0, x):x + w].sum() / max(1, 0.45 * area.size)) < 0.13:
                L.update({"glow": 0.9, "glow_color": "accent"} if C.luminance(r["palette"]["bg"]) < 0.2 else {"outline": 0.008, "line": "#ffffff"})

    # ------------------------------------------------------------------ text: where it goes, and whether it can be read
    def letters(self, r, small, masks, got):
        """Looks at a small version of the design without its text, and sets place, color and ground of every text."""
        if not any(L["t"] == "text" for L in r["layers"]):
            return
        k = 400 / max(r["w"], r["h"])
        W, H = max(40, round(r["w"] * k)), max(40, round(r["h"] * k))
        p = R.Painter(r, W, H, small, masks, self.fonts)
        p.c, out = p.ground(), []
        for L in r["layers"]:
            if L["t"] == "text" and "spots" in L:
                x, y, w, h, side, *more = self.calmest(L.pop("spots"), p, r, got)
                L.update(x=x, y=y, w=w, h=h, **(more[0] if more else {}))
                if not self.readable(L, p, r, False):     # first a shade from this side, which looks better than a box
                    wide = side in ("left", "right")
                    s = {"t": "shade", "side": side, "x": 0 if side != "right" else max(0, x - 0.2), "y": 0 if side != "bottom" else max(0, y - 0.2), "w": min(1, x + w + 0.2) if side == "left" else 1 - max(0, x - 0.2) if side == "right" else 1,
                         "h": 1 if wide else min(1, y + h + 0.2) if side == "top" else 1 - max(0, y - 0.2), "color": "bg" if C.luminance(r["palette"]["bg"]) < 0.25 else "#0c0c10", "op": 0.9}
                    out.append(s)
                    p.layer(s)
                    L["color"] = "fg" if s["color"] == "bg" else "#ffffff"
            if L["t"] == "text":
                self.readable(L, p, r)
            out.append(L)
            p.layer(L)
        r["layers"] = out

    @staticmethod
    def calmest(spots, p, r, got):
        """The place with the fewest details, without faces and rather not on a body."""
        g = np.asarray(p.c.convert("L"), np.float32) / 255
        busy = np.zeros_like(g)
        busy[1:] += np.abs(np.diff(g, axis=0))
        busy[:, 1:] += np.abs(np.diff(g, axis=1))
        busy = busy / (busy.mean() + 1e-4)
        known = {x.pic: x for x in got}
        for L in r["layers"]:
            g = known.get(L.get("pic"))
            if g is None:
                continue
            body = [((L["x"], L["y"], L["x"] + L["w"], L["y"] + L["h"]), 1)] if L["t"] == "cut" else []
            for b, more in body + [(f, 25) for f in Y.faces(L, g, r["w"], r["h"])]:
                xa, ya, xb, yb = (int(max(0, v * s)) for v, s in zip(b, (p.W, p.H) * 2))
                busy[ya:yb, xa:xb] += more
        cost = [float(busy[int(s[1] * p.H):max(int(s[1] * p.H) + 1, int((s[1] + s[3]) * p.H)), int(s[0] * p.W):max(int(s[0] * p.W) + 1, int((s[0] + s[2]) * p.W))].mean()) for s in spots]
        return spots[int(np.argmin(cost))]

    def readable(self, L, p, r, help_=True):
        """Checks the contrast between a text and what is really behind it, and helps where it is too low. help_ = False: only tells
        whether it can be read as it is."""
        pal, c = r["palette"], lambda v: p.color(v)
        ground = L.pop("ground", None)

        def dark_enough(v):                               # neon shines on dark ground only, elsewhere it is just pale
            if help_ and L.get("fx") == "neon" and v > 0.16:
                L["fx"] = "none"
        if L.get("color") == "auto":
            g = c(ground or "bg")
            dark_enough(C.luminance(g))
            L["color"] = L["accent"] = max((pal["fg"], pal["bg"], "#ffffff", "#111111"), key=lambda x: C.contrast(x, g) + (2 if x in (pal["fg"], pal["bg"]) else 0))
            return
        if L.get("plate", "none") != "none" or L.get("fx") == "outline" and L.get("stroke"):
            dark_enough(C.luminance(c(L.get("plate_color") or "bg")))
            return True
        b, x, y, w, h = p.block(L)
        places = T.spots(b, x, y, w, h, L.get("align") or "center", L.get("valign") or "middle")
        if not places:
            return True
        m = p.m
        box = [int(v) for v in (min(q[1] for q in places) * m, min(q[2] - q[0][3].cap * q[0][2] for q in places) * m, max(q[1] + q[0][1] for q in places) * m + 1, max(q[2] for q in places) * m + 1)]
        box = [max(0, box[0]), max(0, box[1]), min(p.W, box[2]), min(p.H, box[3])]
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            return True
        a = np.asarray(p.c.crop(box), np.float64).reshape(-1, 3) / 255
        lum = C.linear(a) @ [0.2126, 0.7152, 0.0722]
        lo, hi = np.percentile(lum, (8, 92))
        dark_enough((lo + hi) / 2)
        big = b.size > 0.07                               # large letters need less contrast
        least = 3.0 if big else 4.5

        def worst(color):
            v = C.luminance(c(color))
            return min((max(v, g) + 0.05) / (min(v, g) + 0.05) for g in (lo, hi))
        if L.get("fx") == "neon" and C.luminance(pal["bg"]) < 0.2:
            least = 2.0
        color = L.get("color") or "fg"
        if not help_:
            return max(worst("fg"), worst("bg"), worst("#ffffff")) >= least
        if worst(color) < least:
            color = max((color, "fg", "bg", "#ffffff", "#111111"), key=worst)
        if worst(color) < least:                          # nothing is good on this ground: put something below the text
            dark = (lo + hi) / 2 < 0.4
            g = pal["bg"] if (C.luminance(pal["bg"]) < 0.25) == dark else "#101014" if dark else "#fbf9f4"
            color = max((pal["fg"], pal["bg"], "#ffffff", "#111111"), key=lambda v: C.contrast(v, g) + (4 if v in (pal["fg"], pal["bg"]) else 0))
            box = len(b.lines) > 2
            L.update(plate="box" if box else "lines", plate_color=g, plate_op=0.66 if box else 0.84)
            if L.get("fx") in ("long", "neon"):
                L["fx"] = "none"
            L["accent"] = C.readable(c(L.get("accent") or "accent"), g, 3.5)
        elif worst(L.get("accent") or "accent") < min(least, 3.0):
            mid = C.hexa([255 * v for v in a.mean(0)])
            n = C.readable(c(L.get("accent") or "accent"), mid, 4)
            L["accent"] = n if worst(n) >= 2.2 else color
        L["color"] = color


def standing(points):
    """Is somebody to be seen from head to feet? points: 17 x (x, y, score)"""
    return bool(points and points[0][2] > 0.5 and max(points[15][2], points[16][2]) > 0.5 and max(points[15][1], points[16][1]) > points[0][1] + 0.3)

