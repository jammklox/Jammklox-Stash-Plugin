"""The collection of texts: categories with their own look, import and export, and choosing one."""

import csv
import datetime
import io
import json
import re
import time

from .rules import text_reason
from .store import low
from .text import plain

LONGEST = 4000
# key: (English, German, look). A look only says which colors, patterns, fonts and layouts are likely; every field may be missing.
CATEGORIES = {
    "motivation": ("Motivation", "Motivation", {}),
    "humor": ("Humor", "Humor", {"schemes": ["candy", "peach", "mint", "neon", "picture"], "patterns": ["halftone", "dots", "rays", "stripes"], "fonts": ["bangers", "righteous", "anton"]}),
    "calm": ("Calm", "Ruhe", {"schemes": ["ocean", "forest", "paper", "lavender", "picture"], "patterns": ["mesh", "waves", "bokeh", "glow", "paper"], "fonts": ["dmserif", "dancing", "poppins", "shadows"]}),
    "flirt": ("Flirting", "Flirten", {"schemes": ["wine", "candy", "sunset", "picture"], "patterns": ["bokeh", "hearts", "glow", "mesh"], "fonts": ["dancing", "abril", "dmserif"]}),
    "gooning": ("Gooning", "Gooning", {"schemes": ["neon", "royal", "night", "sunset"], "patterns": ["spiral", "rings", "rays", "waves", "glow"], "fonts": ["anton", "bebas", "monoton", "righteous"], "looks": ["duo", "vivid", "dream", "none"], "fx": ["neon", "outline", "shadow"]}),
    "sissification": ("Sissification", "Sissification", {"schemes": ["candy", "pastel", "lavender", "peach"], "patterns": ["hearts", "dots", "stars", "stripes", "bokeh"], "fonts": ["dancing", "righteous", "abril", "poppins"], "looks": ["none", "dream", "vivid"]}),
    "femdom": ("Femdom", "Femdom", {"schemes": ["noir", "wine", "gold", "royal"], "patterns": ["glow", "stripes", "plain", "gradient", "paper"], "fonts": ["cinzel", "abril", "bebas", "dmserif"], "looks": ["none", "bw", "noir", "film"], "upper": True}),
    "worship": ("Worship", "Anbetung", {"schemes": ["gold", "royal", "wine", "picture"], "patterns": ["rays", "glow", "mesh"], "fonts": ["cinzel", "dmserif", "abril"]}),
    "teasing": ("Teasing and denial", "Reizen und Verweigern", {"schemes": ["wine", "neon", "night", "sunset"], "patterns": ["glow", "rings", "stripes", "bokeh"], "fonts": ["bebas", "marker", "oswald"]}),
    "chastity": ("Chastity", "Keuschheit", {"schemes": ["ice", "gray", "royal", "candy"], "patterns": ["grid", "checker", "plain", "gradient"], "fonts": ["bebas", "elite", "oswald"]}),
    "hypno": ("Hypnosis", "Hypnose", {"schemes": ["neon", "royal", "ocean", "night"], "patterns": ["spiral", "rings", "waves"], "fonts": ["righteous", "monoton", "bebas"], "fx": ["neon", "shadow"]}),
    "praise": ("Praise", "Lob", {"schemes": ["peach", "gold", "pastel", "picture_light"], "patterns": ["rays", "bokeh", "hearts", "mesh"], "fonts": ["dancing", "poppins", "abril"]}),
    "stories": ("Short stories", "Kurzgeschichten", {"fonts": ["dmserif", "elite", "poppins"], "patterns": ["paper", "gradient", "mesh", "plain"]}),
    "own": ("Other", "Andere", {}),
}
# Harmless examples, so that captions can be tried at once.
SAMPLES = {
    "en": {"motivation": ["# KEEP GOING\nSmall steps still *move you forward*.", "Start before you feel ready.", "# ONE MORE\nYou are *stronger* than your excuses.", "Progress, not *perfection*.",
                          "# TODAY\nDo one thing your future self will *thank you* for.", "Don't stop", "Discipline is remembering *what you want*.", "The view is better *from the top*.",
                          "# {Monday|Tuesday|Any day}\nis a good day to begin.", "Slow is *smooth*.\nSmooth is *fast*."],
           "humor": ["I am not late.\nI am *building suspense*.", "Coffee first.\n*Then the world.*", "When nothing goes right, *go left*.", "# PLAN B\nis also a plan.", "Running late is my *cardio*.",
                     "Me: only five minutes.\nAlso me: *three hours later*"],
           "calm": ["Breathe.", "# LET IT GO\nNot every thought deserves an answer.", "The sea does not hurry, and still *everything arrives*.", "Rest is part *of the work*.", "Quiet is a *place, too*.",
                    "Inhale the evening.\nExhale *the day*."],
           "flirt": ["You had me at *hello*.", "Is it warm in here,\nor is it *you*?", "Stay a little longer.", "Somewhere between *maybe* and *absolutely*."],
           "stories": ["The train was late.\nNobody on the platform seemed to mind.\n---\nSomeone began to hum, and soon *everybody knew the song*.\n---\nWhen the train finally came, *no one got in*."]},
    "de": {"motivation": ["# WEITER\nAuch kleine Schritte *bringen dich voran*.", "Fang an, bevor du dich *bereit* fühlst.", "Fortschritt statt *Perfektion*.", "# HEUTE\nTu etwas, wofür du dir morgen *dankst*."],
           "humor": ["Ich komme nicht zu spät.\nIch *erhöhe die Spannung*.", "Erst Kaffee.\n*Dann die Welt.*", "Plan A hat *Verspätung*."],
           "calm": ["Atme.", "Das Meer hat keine Eile,\nund doch *kommt alles an*.", "Auch Pause ist *Teil der Arbeit*."]},
}


def clean(text):
    """One caption in its stored form. Raises ValueError if it cannot be used."""
    t = re.sub(r"[\x00-\x08\x0b-\x1f]", "", str(text).replace("\r\n", "\n").replace("\r", "\n"))
    t = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", t)).strip()
    if not plain(t):
        raise ValueError("there is no text")
    if len(t) > LONGEST:
        raise ValueError("a text can have %d letters" % LONGEST)
    if text_reason(t):
        raise ValueError("texts about minors are not possible here")
    return t


def fill(text, rng, you="", now=None):
    """Replaces {you}, {weekday}, {weekday_de}, and {a|b|c} by one of them."""
    now = now or datetime.datetime.now()
    day = now.weekday()
    names = {"you": you or "you", "weekday": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[day],
             "weekday_de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")[day]}
    for _ in range(20):                                  # from the inside to the outside, for {a|{b|c}}
        text, n = re.subn(r"\{([^{}]*)\}", lambda m: rng.choice(m[1].split("|")) if "|" in m[1] else names.get(m[1].strip().lower(), m[1]), text)
        if not n:
            break
    return text


def parse(data, name="", cat="own"):
    """A file -> [{text, cat, tags, fav}]. JSON, CSV or plain text; what it is shows the content, not the name."""
    s = data.decode("utf-8-sig", "replace") if isinstance(data, bytes) else data
    s = s.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not s:
        return []
    if s[0] in "[{":
        try:
            j = json.loads(s)
        except ValueError:
            j = None
        if j is not None:
            out = []
            for x in j.get("captions", []) if isinstance(j, dict) else j:
                x = {"text": x} if isinstance(x, str) else x
                if isinstance(x, dict) and (x.get("text") or x.get("caption")):
                    t = x.get("tags") or []
                    out.append({"text": x.get("text") or x["caption"], "cat": x.get("category") or x.get("cat") or cat, "tags": t if isinstance(t, list) else str(t).split(","), "fav": bool(x.get("favorite") or x.get("fav"))})
            return out
    first = s.split("\n", 1)[0]
    if name.lower().endswith((".csv", ".tsv")) or re.match(r'^"?(text|caption)"?\s*[,;\t]', first, re.I):
        rows = list(csv.reader(io.StringIO(s), delimiter=max(",;\t", key=first.count)))
        head = [h.strip().lower() for h in rows[0]]
        known = "text" in head or "caption" in head
        at = {k: next((i for i, h in enumerate(head) if h in v), None) for k, v in (("text", ("text", "caption")), ("cat", ("category", "cat")), ("tags", ("tags", "tag")), ("fav", ("favorite", "fav")))} if known else {"text": 0, "cat": 1, "tags": 2, "fav": None}
        get = lambda r, k: r[at[k]].strip() if at[k] is not None and at[k] < len(r) else ""  # noqa: E731
        return [{"text": get(r, "text"), "cat": get(r, "cat") or cat, "tags": get(r, "tags").split(","), "fav": get(r, "fav").lower() in ("1", "true", "yes", "x")} for r in rows[1 if known else 0:] if get(r, "text")]
    out, tags, block = [], [], []

    def end():
        if block:
            out.append({"text": "\n".join(block), "cat": cat, "tags": list(tags), "fav": False})
            block.clear()
    blocks = bool(re.search(r"\n[ \t]*\n", s))           # without empty lines every line is a text of its own
    for line in s.split("\n"):
        m = re.match(r"@(category|tags?)\s*:?\s*(.*)$", line.strip(), re.I)
        if m:
            end()
            if m[1].lower() == "category":
                cat = m[2].strip() or cat
            else:
                tags = m[2].split(",")
        elif not line.strip():
            end()
        else:
            block.append(line.rstrip())
            if not blocks:
                end()
    end()
    return out


class Captions:
    def __init__(self, store):
        self.store = store
        if store.get("cats") is None:
            store.put("cats", {})
        if not store.get("samples"):
            self.samples()

    def samples(self, lang="en"):
        """The harmless examples. Those that are already there stay as they are."""
        n = 0
        for g in dict.fromkeys(("en", lang)):
            n += self.add([{"text": t, "cat": c, "tags": [g]} for c, v in SAMPLES.get(g, {}).items() for t in v], "samples")["added"]
        self.store.put("samples", True)
        return n

    # ------------------------------------------------------------------ categories
    def cats(self):
        """Built-in and own categories: [{key, name, name_de, style, own, n}]"""
        own, n = self.store.get("cats") or {}, dict(self.store.q("SELECT cat, count(*) FROM captions GROUP BY cat"))
        out = [{"key": k, "name": (own.get(k) or {}).get("name") or v[0], "name_de": (own.get(k) or {}).get("name") or v[1], "style": (own.get(k) or {}).get("style", v[2]), "own": False, "n": n.get(k, 0)}
               for k, v in CATEGORIES.items() if not (own.get(k) or {}).get("gone")]
        return out + [{"key": k, "name": v["name"], "name_de": v["name"], "style": v.get("style") or {}, "own": True, "n": n.get(k, 0)} for k, v in own.items() if k not in CATEGORIES and not v.get("gone")]

    def style(self, cat):
        return next((c["style"] for c in self.cats() if c["key"] == cat), {})

    def cat(self, name):
        """The key for a name; a category that does not exist yet is created."""
        name = str(name or "").strip()[:60]
        want = name.lower()
        for c in self.cats():
            if want in (c["key"], c["name"].lower(), c["name_de"].lower()):
                return c["key"]
        if not want:
            return "own"
        if text_reason(name):
            raise ValueError("texts about minors are not possible here")
        key = re.sub(r"\W+", "_", want).strip("_") or "own"
        own = self.store.get("cats") or {}
        own[key] = dict(own.get(key) or {}, name=name, gone=False)
        self.store.put("cats", own)
        return key

    def cat_set(self, key, name=None, style=None, gone=None):
        own = self.store.get("cats") or {}
        x = dict(own.get(key) or {})
        if key not in CATEGORIES and not x:
            raise ValueError("there is no such category")
        if name is not None:
            if not name.strip() or text_reason(name):
                raise ValueError("this name is not possible")
            x["name"] = name.strip()[:60]
        if style is not None:
            x["style"] = {k: v for k, v in style.items() if k in ("schemes", "patterns", "fonts", "looks", "layouts", "fx", "upper") and v}
        if gone is not None:
            x["gone"] = bool(gone)
            if gone:
                self.store.x("DELETE FROM captions WHERE cat=?", (key,))
        own[key] = x
        self.store.put("cats", own)

    # ------------------------------------------------------------------ texts
    def add(self, rows, pack=None):
        """[{text, cat, tags, fav}] -> {added, there, refused}"""
        out, keys = {"added": 0, "there": 0, "refused": 0}, {}
        with self.store as s:
            for r in rows:
                try:
                    t = clean(r["text"])
                    c = r.get("cat") or "own"
                    if c not in keys:
                        keys[c] = self.cat(c)
                    tags = ",".join(dict.fromkeys(x.strip().lower()[:40] for x in r.get("tags") or () if x.strip()))
                except ValueError:
                    out["refused"] += 1
                    continue
                n = s.db.execute("INSERT OR IGNORE INTO captions (text, cat, tags, fav, pack, added) VALUES (?, ?, ?, ?, ?, ?)", (t, keys[c], tags, int(bool(r.get("fav"))), pack, time.time())).rowcount
                out["added" if n else "there"] += 1
        return out

    def change(self, i, text=None, cat=None, tags=None, fav=None):
        r = self.store.one("SELECT text, cat, tags, fav FROM captions WHERE id=?", (i,))
        if r is None:
            raise ValueError("this text no longer exists")
        new = (clean(text) if text is not None else r[0], self.cat(cat) if cat is not None else r[1],
               ",".join(dict.fromkeys(t.strip().lower()[:40] for t in tags if t.strip())) if tags is not None else r[2], int(bool(fav)) if fav is not None else r[3])
        if self.store.one("SELECT 1 FROM captions WHERE text=? AND cat=? AND id<>?", (new[0], new[1], i)):
            raise ValueError("this text is already there")
        self.store.x("UPDATE captions SET text=?, cat=?, tags=?, fav=? WHERE id=?", (*new, i))

    def remove(self, ids):
        self.store.many("DELETE FROM captions WHERE id=?", [(int(i),) for i in ids])

    def _where(self, q):
        w, a = ["1"], []
        if q.get("cats"):
            w.append("cat IN (%s)" % ",".join("?" * len(q["cats"])))
            a += [str(c) for c in q["cats"]]
        if q.get("text"):
            w.append("instr(low(replace(text, '*', '')), ?)")
            a.append(low(q["text"]))
        for t in q.get("tags") or ():
            w.append("instr(',' || tags || ',', ?)")
            a.append("," + str(t).strip().lower() + ",")
        if q.get("fav"):
            w.append("fav=1")
        if q.get("unused"):
            w.append("used=0")
        return " AND ".join(w), a

    def table(self, q, n=60, skip=0):
        w, a = self._where(q)
        rows = self.store.q("SELECT id, text, cat, tags, fav, used, at FROM captions WHERE %s ORDER BY fav DESC, id DESC LIMIT ? OFFSET ?" % w, [*a, n, skip])
        return {"n": self.store.one("SELECT count(*) FROM captions WHERE " + w, a)[0], "captions": [{"id": i, "text": t, "cat": c, "tags": [x for x in g.split(",") if x], "fav": bool(f), "used": u, "at": at} for i, t, c, g, f, u, at in rows]}

    def tags(self):
        out = {}
        for (t,) in self.store.q("SELECT tags FROM captions WHERE tags<>''"):
            for x in t.split(","):
                out[x] = out.get(x, 0) + 1
        return sorted(out.items(), key=lambda x: (-x[1], x[0]))[:200]

    def pick(self, q, rng):
        """One text at random: favorites more often, used ones less often. None: there is none."""
        w, a = self._where(q)
        rows = self.store.q("SELECT id, text, cat, fav, used FROM captions WHERE %s ORDER BY id" % w, a)
        if not rows:
            return None
        r = rng.choices(rows, [(2.5 if f else 1.0) / (1 + 0.7 * u) for _, _, _, f, u in rows])[0]
        return {"id": r[0], "text": r[1], "cat": r[2]}

    def export(self, q, kind="json"):
        w, a = self._where(q)
        rows = self.store.q("SELECT text, cat, tags, fav FROM captions WHERE %s ORDER BY cat, id" % w, a)
        names = {c["key"]: c["name"] for c in self.cats()}
        if kind == "csv":
            out = io.StringIO()
            c = csv.writer(out)
            c.writerow(["text", "category", "tags", "favorite"])
            c.writerows([t, names.get(k, k), g, f] for t, k, g, f in rows)
            return out.getvalue()
        if kind == "txt":
            out, now = [], None
            for t, k, _, _ in rows:
                if k != now:
                    out.append("@category " + names.get(k, k))
                    now = k
                out.append(re.sub(r"\n\s*\n", "\n", t))
            return "\n\n".join(out) + "\n"
        return json.dumps({"captions": [{"text": t, "category": names.get(k, k), "tags": [x for x in g.split(",") if x], "favorite": bool(f)} for t, k, g, f in rows]}, ensure_ascii=False, indent=1)
