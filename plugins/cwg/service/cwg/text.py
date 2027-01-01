"""Fonts, line breaks and fitting text into a box.

All measuring happens in units of the font size, so a text breaks the same way in a small preview and in the finished picture.
In a text, "# " at the start of a line makes a headline, *words between stars* get the accent color, an empty line is a gap.
"""

import functools
import os
import re
import threading
import unicodedata

from PIL import Image, ImageDraw, ImageFont

from .config import FONT_DIR

BIG = 512                        # font size for measuring
# key: (file, name, kind, weight of a variable font, line height, only capitals look good)
BUILT_IN = {
    "poppins": ("Poppins.ttf", "Poppins", "sans", None, 1.28, False), "oswald": ("Oswald.ttf", "Oswald", "sans", 600, 1.26, False),
    "anton": ("Anton.ttf", "Anton", "poster", None, 1.16, True), "bebas": ("BebasNeue.ttf", "Bebas Neue", "poster", None, 0.98, True),
    "righteous": ("Righteous.ttf", "Righteous", "poster", None, 1.2, False), "bangers": ("Bangers.ttf", "Bangers", "poster", None, 1.08, False),
    "monoton": ("Monoton.ttf", "Monoton", "neon", None, 1.25, True), "dmserif": ("DMSerifDisplay.ttf", "DM Serif Display", "serif", None, 1.18, False),
    "abril": ("AbrilFatface.ttf", "Abril Fatface", "serif", None, 1.2, False), "cinzel": ("Cinzel.ttf", "Cinzel", "serif", 700, 1.2, True),
    "elite": ("SpecialElite.ttf", "Special Elite", "typewriter", None, 1.24, False), "dancing": ("DancingScript.ttf", "Dancing Script", "script", 700, 1.12, False),
    "marker": ("PermanentMarker.ttf", "Permanent Marker", "hand", None, 1.22, False), "shadows": ("ShadowsIntoLight.ttf", "Shadows Into Light", "hand", None, 1.3, False),
}
EMOJI = "NotoEmoji.ttf"
DROP = {0xFE0E, 0xFE0F, 0x200D, *range(0x1F3FB, 0x1F400)}      # signs that only change an emoji: the font cannot do that


class Face:
    def __init__(self, key, path, name, kind="own", weight=None, line=1.25, caps=False):
        self.key, self.path, self.name, self.kind, self.weight, self.line, self.caps = key, path, name, kind, weight, line, caps
        self.sizes, self.wide, self.lock, self._tt = {}, {}, threading.RLock(), None
        big = self.at(BIG)
        self.cap = -big.getbbox("H", anchor="ls")[1] / BIG              # height of capitals, in font sizes
        self.deep = max(0.0, big.getbbox("gjpq", anchor="ls")[3] / BIG)
        self.space = max(0.2, self.width(" "))

    def at(self, size):
        """The font in this size (in pixels, may be a fraction)."""
        size = max(1.0, round(size, 2))                  # below one pixel FreeType gives up; that happens in tiny previews
        with self.lock:
            f = self.sizes.get(size)
            if f is None:
                f = ImageFont.truetype(self.path, size, layout_engine=ImageFont.Layout.BASIC)
                if self.weight:
                    f.set_variation_by_axes([self.weight])
                if len(self.sizes) > 24:
                    self.sizes.clear()
                self.sizes[size] = f
            return f

    # ------------------------------------------------- what the font knows: which letters it has, and how pairs move together
    def _open(self):
        with self.lock:
            if self._tt is None:
                from fontTools.ttLib import TTFont
                tt = TTFont(self.path, lazy=True)
                pairs = []
                try:
                    g = tt["GPOS"].table
                    use = sorted({i for f in g.FeatureList.FeatureRecord if f.FeatureTag == "kern" for i in f.Feature.LookupListIndex})
                    for i in use:
                        subs = [getattr(s, "ExtSubTable", s) for s in g.LookupList.Lookup[i].SubTable]
                        pairs.append([(s, {n: k for k, n in enumerate(s.Coverage.glyphs)}) for s in subs if s.LookupType == 2])
                except (KeyError, AttributeError):
                    pass
                self._tt = (tt.getBestCmap() or {}, pairs, tt["head"].unitsPerEm)
            return self._tt

    def has(self, ch):
        return ord(ch[0]) in self._open()[0]

    def width(self, ch):
        w = self.wide.get(ch)
        if w is None:
            w = self.wide[ch] = self.at(BIG).getlength(ch) / BIG
        return w

    @functools.lru_cache(maxsize=20000)      # noqa: B019  - faces live as long as the service
    def kern(self, a, b):
        """How much closer (negative) b is set to a, in font sizes."""
        names, lookups, em = self._open()
        a, b, out = names.get(ord(a[0])), names.get(ord(b[0])), 0
        for subs in lookups:
            for s, at in subs:
                if a not in at:
                    continue
                if s.Format == 1:
                    r = next((r for r in s.PairSet[at[a]].PairValueRecord if r.SecondGlyph == b), None)
                    if r is None:
                        continue
                    v = r.Value1
                else:
                    v = s.Class1Record[s.ClassDef1.classDefs.get(a, 0)].Class2Record[s.ClassDef2.classDefs.get(b, 0)].Value1
                out += getattr(v, "XAdvance", 0) or 0 if v else 0
                break
        return out / em


class Fonts:
    """The fonts that come with CWG, and those the user puts into <data>/fonts."""

    def __init__(self, own=""):
        self.faces, self.own, self.bad = {}, own, []
        for key, (file, name, kind, weight, line, caps) in BUILT_IN.items():
            path = os.path.join(FONT_DIR, file)
            if os.path.exists(path):
                self.faces[key] = Face(key, path, name, kind, weight, line, caps)
        path = os.path.join(FONT_DIR, EMOJI)
        self.emoji = Face("emoji", path, "Noto Emoji", "emoji", 600) if os.path.exists(path) else None
        self.look()

    def look(self):
        """Reads the user's own folder again."""
        for k in [k for k in self.faces if k.startswith("own:")]:
            del self.faces[k]
        self.bad = []
        try:
            files = sorted(f for f in os.listdir(self.own) if f.lower().endswith((".ttf", ".otf"))) if self.own else []
        except OSError:
            files = []
        for f in files[:200]:
            try:
                x = Face("own:" + f, os.path.join(self.own, f), re.sub(r"[-_]+", " ", os.path.splitext(f)[0]))
                x._open()
                self.faces[x.key] = x
            except Exception:  # noqa: BLE001  - a damaged file must not stop the others
                self.bad.append(f)

    def get(self, key):
        return self.faces.get(key) or self.faces.get("poppins") or next(iter(self.faces.values()))

    def table(self):
        return [{"key": f.key, "name": f.name, "kind": f.kind, "caps": f.caps} for f in self.faces.values()]

    def pick(self, face, ch):
        """The font that has this sign: the chosen one, one of ours, or the one with the emoji."""
        if face.has(ch):
            return face
        for f in (self.faces.get("poppins"), self.emoji, self.faces.get("oswald")):
            if f and f.has(ch):
                return f
        return None


def signs(s):
    """Text -> what is drawn at once: a letter with its accents, an emoji."""
    out = []
    for c in unicodedata.normalize("NFC", s):
        if ord(c) in DROP:
            continue
        if out and unicodedata.combining(c):
            out[-1] += c
        else:
            out.append(c)
    return out


class Word:
    """signs: [(sign, face, x, accent)] with x in font sizes from the start of the word."""
    __slots__ = ("signs", "width")

    def __init__(self, fonts, face, chars, tracking):
        self.signs, x, before = [], 0.0, None
        for ch, accent in chars:
            f = fonts.pick(face, ch)
            if f is None:
                continue
            if before and before[1] is f:
                x += f.kern(before[0], ch)
            self.signs.append((ch, f, x, accent))
            x += f.width(ch) + tracking
            before = (ch, f)
        self.width = max(0.0, x - tracking) if self.signs else 0.0


def plain(text):
    """The text without its marks."""
    return re.sub(r"(?m)^#\s+", "", re.sub(r"\\(\*)|\*", r"\1", text)).strip()


def parse(text, fonts, face, head=None, upper=False, tracking=0.0):
    """[(kind, [words])], kind: text, head or gap"""
    out, accent = [], False
    for line in text.replace("\r", "").strip("\n").split("\n"):
        kind = "text"
        if re.match(r"#\s+", line):
            kind, line = "head", re.sub(r"^#\s+", "", line)
        f = head if kind == "head" and head else face
        words, chars, k = [], [], 0
        line = line.strip()
        if not line:
            if out and out[-1][0] != "gap":
                out.append(("gap", []))
            continue
        line = line.replace("\\*", "\0")
        while k < len(line):
            c = line[k]
            k += 1
            if c == "*":
                accent = not accent
            elif c.isspace() and c not in "\u00a0\u202f":                 # these two keep words together
                words, chars = [*words, chars] if chars else words, []
            else:
                c = "*" if c == "\0" else c
                j = k
                while j < len(line) and (unicodedata.combining(line[j]) or ord(line[j]) in DROP):
                    j += 1
                for s in signs((c + line[k:j]).upper() if upper or f.caps and f.kind == "neon" else c + line[k:j]):
                    chars.append((s, accent))
                k = j
        words = [*words, chars] if chars else words
        accent = False                                   # a star that was not closed counts for its line only
        words = [w for w in (Word(fonts, f, w, tracking) for w in words) if w.signs]
        if words:
            out.append((kind, words))
    while out and out[-1][0] == "gap":
        out.pop()
    return out


def wrap(words, space, limit):
    """Words -> lines no wider than the limit, all about equally long."""
    def greedy(limit):
        lines, now, x = [], [], 0.0
        for w in words:
            if now and x + space + w.width > limit:
                lines.append((now, x))
                now, x = [], 0.0
            x += (space if now else 0) + w.width
            now.append(w)
        return [*lines, (now, x)] if now else lines
    lines = greedy(limit)
    if len(lines) > 1:                                   # as narrow as possible with the same number of lines
        lo, hi = max(w.width for w in words), limit
        for _ in range(9):
            mid = (lo + hi) / 2
            if len(greedy(mid)) > len(lines):
                lo = mid
            else:
                hi = mid
        lines = greedy(hi)
    return lines


class Block:
    """A text that is broken into lines. Sizes in parts of the short side of the picture."""

    def __init__(self, paras, face, head, size, width, height, k=1.7, leading=1.0, tracking=0.0):
        self.face, self.head, self.size, self.lines = face, head or face, size, []       # lines: (words, width, size, face, baseline)
        y, first, gap, before, self.fits = 0.0, True, False, None, True
        for kind, words in paras:
            if kind == "gap":
                gap = True
                continue
            f, s = (self.head, size * k) if kind == "head" else (face, size)
            space = f.space + tracking
            if max(w.width for w in words) * s > width * 1.0001:
                self.fits = False
            for line, w in wrap(words, space, max(width / s, max(x.width for x in words))):
                y += f.cap * s if first else f.line * leading * s
                if gap and not first:
                    y += 0.55 * size
                elif not first and kind != before:       # from a headline to the text
                    y += 0.18 * size
                first, gap, before = False, False, kind
                self.lines.append((line, w * s, s, f, y))
        self.width = max((x[1] for x in self.lines), default=0.0)
        last = self.lines[-1] if self.lines else None
        self.deep = last[3].deep * last[2] if last and any(ch[0] in "gjpqyQJ,;ç" or ch[0] == "|" for w in last[0] for ch, *_ in w.signs) else 0.0
        self.height = y + self.deep * 0.8
        self.fits = self.fits and self.height <= height * 1.0001


def fit(paras, face, head, width, height, size=0.0, least=0.012, most=0.35, **k):
    """The biggest size at which everything fits. size > 0: exactly this one."""
    if size:
        return Block(paras, face, head, size, width, height, **k)
    best, lo, hi = None, least, most
    for _ in range(14):
        mid = (lo * hi) ** 0.5
        b = Block(paras, face, head, mid, width, height, **k)
        if b.fits:
            best, lo = b, mid
        else:
            hi = mid
    return best or Block(paras, face, head, least, width, height, **k)


def spots(block, x, y, w, h, align="center", valign="middle"):
    """Where the lines are: [(line, x, baseline)] in parts of the short side, for a box at x, y."""
    top = {"top": 0.0, "middle": (h - block.height) / 2, "bottom": h - block.height}[valign]
    k = {"left": 0.0, "center": 0.5, "right": 1.0}[align]
    return [(line, x + (w - line[1]) * k, y + top + line[4]) for line in block.lines]


def ink(places, size, m, ox, oy, stroke=0.0, accent=None, space=0.0):
    """Draws lines into a mask of this size. m: pixels of the short side; ox, oy: where the mask starts. accent: only these words (True) or the others (False)."""
    out = Image.new("L", size, 0)
    d = ImageDraw.Draw(out)
    for (words, _, s, face, _), x, y in places:
        gap = face.space + space
        for w in words:
            for ch, f, dx, acc in w.signs:
                if accent is None or acc == accent:
                    d.text(((x + dx * s) * m - ox, y * m - oy), ch, fill=255, font=f.at(s * m), anchor="ls", stroke_width=stroke * s * m)
            x += (w.width + gap) * s
    return out
