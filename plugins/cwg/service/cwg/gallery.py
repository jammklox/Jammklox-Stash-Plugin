"""Saved designs: the recipe is what counts, the picture can be made again in any size. And the way into Stash, on click only."""

import asyncio
import base64
import io
import json
import logging
import re
import time
import unicodedata

from . import recipe as P
from . import render as R
from .cuts import OWN
from .motion import reading
from .rules import text_reason
from .stash import StashError
from .store import low
from .text import plain

log = logging.getLogger("cwg")
TYPES = {"jpeg": ("JPEG", "jpg", "image/jpeg"), "png": ("PNG", "png", "image/png"), "webp": ("WEBP", "webp", "image/webp")}
ALLOWED = "d.id NOT IN (SELECT x.design FROM design_pics x LEFT JOIN pics p ON p.id=x.pic WHERE p.id IS NULL OR p.out IS NOT NULL)"        # for designs d
CHUNK = 700_000                  # bytes of a file in one call of the plugin: Stash passes them on as one line


def encode(im, kind="jpeg", quality=93):
    out = io.BytesIO()
    k = TYPES[kind][0]
    im.save(out, k, **({"quality": quality, "subsampling": 0 if quality > 90 else 2, "optimize": True} if k == "JPEG" else {"quality": quality, "method": 4} if k == "WEBP" else {"compress_level": 6}))
    return out.getvalue()


def file_name(title, i, w, h, ext):
    t = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()[:40].strip("-")
    return "cwg-%05d%s-%dx%d.%s" % (i, "-" + t if t else "", w, h, ext)


def named(title):
    t = str(title or "").strip()[:120]
    if text_reason(t):
        raise ValueError("texts about minors are not possible here")
    return t


def words(r):
    """What is written in a design, without the marks and without the line with the names."""
    return "\n".join(dict.fromkeys(plain(L["text"]) for L in r["layers"] if L["t"] == "text" and not L.get("credit")))


class Gallery:
    def __init__(self, cfg, store, stash, sources, media, cuts, fonts, settings, tiles):
        self.cfg, self.store, self.stash, self.sources, self.media, self.cuts, self.fonts, self.settings, self.tiles = cfg, store, stash, sources, media, cuts, fonts, settings, tiles
        self.gate, self.adding = asyncio.Semaphore(3), asyncio.Lock()
        self.jobs = {}                                   # design -> task that adds it to Stash
        for (i,) in store.q("SELECT id FROM designs WHERE stash LIKE '%\"running\"%'"):
            self._note(i, state="error", error="CWG was restarted meanwhile. Please try again.")

    # ------------------------------------------------------------------ drawing
    async def draw(self, r, W, H):
        """A checked recipe as a picture of this size. Raises Blocked if one of its sources may not be used any more."""
        pics, masks = await self.material(r, W, H)
        async with self.gate:
            return await asyncio.to_thread(R.render, r, W, H, pics, masks, self.fonts)

    async def material(self, r, W, H):
        """What the painter needs for a picture of this size: (pictures, masks)"""
        ids = R.pictures(r)
        await self.sources.check(ids)
        size, pics = {}, {}
        for i in ids:
            size[i] = (await self.media.open(i, 64))[1]
        need = R.needs(r, W, H, size.get)
        for i, x in zip(need, await asyncio.gather(*(self.media.open(i, n) for i, n in need.items()))):
            pics[i] = x
        masks = {}
        for pic, who in R.bodies(r):
            c = self.cuts.get(pic, who)
            if c is None and who < OWN:                  # the picture was blocked for a while, for example: made again
                await self.cuts.of(pic)
                c = self.cuts.get(pic, who)
            if c is None:
                raise ValueError("a cutout in this design no longer exists")
            masks[(pic, who)] = (self.cuts.mask(pic, who), c)
        if r["bg"].get("kind") == "mosaic":
            pics["tiles"] = await self.tiles.get(r["bg"], W, H)
        return pics, masks

    async def sharpness(self, r, W=None, H=None):
        """For every layer with a picture: how many percent of the needed pixels its source has."""
        W, H, out = W or r["w"], H or r["h"], []
        for L in r["layers"]:
            out.append(round(R.percent(L, (await self.media.open(L["pic"], 64))[1], W, H)) if L["t"] in ("photo", "cut") else None)
        return out

    # ------------------------------------------------------------------ designs
    def save(self, r, title="", i=None):
        """Stores a checked recipe: a new design, or a new version of design i. Returns its number."""
        now, title, pics = time.time(), named(title), R.pictures(r)
        cat = (r.get("made") or {}).get("cat")
        with self.store as s:
            if i is None:
                i = s.x("INSERT INTO designs (title, type, cat, recipe, words, w, h, made, changed) VALUES (?,?,?,?,?,?,?,?,?)", (title, r["type"], cat, json.dumps(r), words(r), r["w"], r["h"], now, now))
                caption = (r.get("made") or {}).get("caption")
                if caption:
                    s.x("UPDATE captions SET used=used+1, at=? WHERE id=?", (now, int(caption)))
                for p in pics:
                    s.x("INSERT INTO uses VALUES (?, 1, ?) ON CONFLICT (pic) DO UPDATE SET n=n+1, at=excluded.at", (p, now))
            elif s.one("SELECT 1 FROM designs WHERE id=?", (i,)):
                s.x("UPDATE designs SET title=?, type=?, cat=?, recipe=?, words=?, w=?, h=?, changed=?, stash=NULL WHERE id=?", (title, r["type"], cat, json.dumps(r), words(r), r["w"], r["h"], now, i))
            else:
                raise ValueError("this design no longer exists")
            s.x("DELETE FROM design_pics WHERE design=?", (i,))
            s.many("INSERT INTO design_pics VALUES (?, ?)", [(i, p) for p in pics])
        self.cuts.touch(R.bodies(r))
        return i

    def get(self, i):
        d = self.store.one("SELECT id, title, type, cat, recipe, w, h, made, changed, fav, stash FROM designs WHERE id=?", (i,))
        if d is None:
            raise ValueError("this design no longer exists")
        return {"id": d[0], "title": d[1], "type": d[2], "cat": d[3], "recipe": json.loads(d[4]), "w": d[5], "h": d[6], "made": d[7], "changed": d[8], "fav": bool(d[9]), "stash": json.loads(d[10]) if d[10] else None}

    def table(self, q, n=48, skip=0):
        """Designs whose sources may all be used. Others are not shown at all, only counted."""
        w, a = ["1"], []
        if q.get("type") in ("wallpaper", "caption"):
            w.append("d.type=?")
            a.append(q["type"])
        if q.get("cat"):
            w.append("d.cat=?")
            a.append(str(q["cat"]))
        if q.get("fav"):
            w.append("d.fav=1")
        if q.get("text"):
            w.append("instr(low(d.title || char(10) || d.words), ?)")
            a.append(low(q["text"]))
        if q.get("perf"):
            w.append("d.id IN (SELECT x.design FROM design_pics x JOIN pic_perfs y ON y.pic=x.pic WHERE y.perf=?)")
            a.append(int(q["perf"]))
        order = "d.changed DESC, d.id DESC"
        if q.get("series"):
            w.append("d.id IN (SELECT design FROM series_designs WHERE series=?)")
            a.append(int(q["series"]))
            order = "(SELECT pos FROM series_designs WHERE design=d.id AND series=%d)" % int(q["series"])
        ok = ALLOWED if self.sources.rules is not None and not self.sources.trouble else "0"
        w = " AND ".join(w)
        rows = self.store.q("SELECT d.id, d.title, d.type, d.cat, d.w, d.h, d.changed, d.fav, d.stash, d.recipe FROM designs d WHERE %s AND %s ORDER BY %s LIMIT ? OFFSET ?" % (w, ok, order), [*a, n, skip])
        return {"n": self.store.one("SELECT count(*) FROM designs d WHERE %s AND %s" % (w, ok), a)[0], "hidden": self.store.one("SELECT count(*) FROM designs d WHERE NOT (%s)" % ok)[0],
                "designs": [{"id": r[0], "title": r[1], "type": r[2], "cat": r[3], "w": r[4], "h": r[5], "fav": bool(r[7]), "stash": json.loads(r[8]) if r[8] else None, "v": "%s.%d" % (r[6], self.cuts.revs(R.bodies(json.loads(r[9]))))} for r in rows]}      # v: changes with the picture

    def change(self, i, title=None, fav=None):
        self.get(i)
        if title is not None:
            self.store.x("UPDATE designs SET title=? WHERE id=?", (named(title), i))
        if fav is not None:
            self.store.x("UPDATE designs SET fav=? WHERE id=?", (int(bool(fav)), i))

    def remove(self, ids):
        """Deletes designs here. What was added to Stash stays there."""
        for i in ids:
            with self.store as s:
                s.x("DELETE FROM designs WHERE id=?", (int(i),))
                s.x("DELETE FROM design_pics WHERE design=?", (int(i),))
                s.x("DELETE FROM series_designs WHERE design=?", (int(i),))
                s.x("DELETE FROM series WHERE id NOT IN (SELECT series FROM series_designs)")

    # ------------------------------------------------------------------ sets and stories: designs in an order
    def group(self, ids, title="", kind="set", play=None, i=None):
        """Stores a set or a story of saved designs, in this order. i: changes this one. Returns its number."""
        ids = [x for x in dict.fromkeys(int(x) for x in ids) if self.store.one("SELECT 1 FROM designs WHERE id=?", (x,))][:500]
        if not ids:
            raise ValueError("there is no design in it")
        play = play or {}
        play = {"speed": max(0.3, min(4.0, float(play.get("speed") or 1))), "fade": play.get("fade") if play.get("fade") in ("fade", "slide", "cut") else "fade", "move": bool(play.get("move", True)), "loop": bool(play.get("loop", True)), "shuffle": bool(play.get("shuffle"))}
        row = named(title), "story" if kind == "story" else "set", json.dumps(play), time.time()
        with self.store as s:
            if i is None:
                i = s.x("INSERT INTO series (title, kind, play, changed, made) VALUES (?, ?, ?, ?, ?)", (*row, time.time()))
            elif s.one("SELECT 1 FROM series WHERE id=?", (int(i),)):
                s.x("UPDATE series SET title=?, kind=?, play=?, changed=? WHERE id=?", (*row, int(i)))
            else:
                raise ValueError("this set no longer exists")
            s.x("DELETE FROM series_designs WHERE series=?", (int(i),))
            s.many("INSERT INTO series_designs VALUES (?, ?, ?)", [(int(i), k, d) for k, d in enumerate(ids)])
        return int(i)

    def groups(self, i=None):
        """All sets and stories with those of their designs that may be shown: [{id, title, kind, play, designs: [{id, seconds, w, h, v}]}]"""
        ok = ALLOWED if self.sources.rules is not None and not self.sources.trouble else "0"
        out = {r[0]: {"id": r[0], "title": r[1], "kind": r[2], "play": json.loads(r[3]), "designs": []} for r in self.store.q("SELECT id, title, kind, play FROM series WHERE ? IS NULL OR id=? ORDER BY changed DESC", (i, i))}
        for s, d, text, w, h, v in self.store.q("SELECT x.series, d.id, d.words, d.w, d.h, d.changed FROM series_designs x JOIN designs d ON d.id=x.design WHERE %s ORDER BY x.pos" % ok):
            if s in out:
                out[s]["designs"].append({"id": d, "seconds": reading(text or ""), "w": w, "h": h, "v": v})
        return [g for g in out.values() if g["designs"]]

    def ungroup(self, i):
        """The designs stay, only the set is gone."""
        with self.store as s:
            s.x("DELETE FROM series WHERE id=?", (int(i),))
            s.x("DELETE FROM series_designs WHERE series=?", (int(i),))

    # ------------------------------------------------------------------ files
    async def file(self, r, kind="jpeg", quality=93, size=None, screen=None, title="", i=0):
        """(bytes, name, content type) of a finished picture. size: another (w, h) with the same shape; screen: only this one of several."""
        W, H = P.size(*size) if size else (r["w"], r["h"])
        kind = kind if kind in TYPES else "jpeg"
        im = await self.draw(r, W, H)
        if screen is not None and r.get("screens"):
            x, y, w, h = r["screens"][int(screen)]
            im = im.crop((round(x * W), round(y * H), round((x + w) * W), round((y + h) * H)))
        data = await asyncio.to_thread(encode, im, kind, max(50, min(100, int(quality))))
        return data, file_name(title + ("-%d" % (int(screen) + 1) if screen is not None else ""), i, im.width, im.height, TYPES[kind][1]), TYPES[kind][2]

    # ------------------------------------------------------------------ into Stash
    def _note(self, i, **k):
        self.store.x("UPDATE designs SET stash=? WHERE id=?", (json.dumps(dict(k, at=time.time())), i))

    def add(self, i, kind=None):
        """Starts adding a design to Stash; its state is in the design. False: it is there already."""
        d = self.get(i)
        if i in self.jobs and not self.jobs[i].done():
            return True
        if d["stash"] and d["stash"].get("image"):
            return False
        self._note(i, state="running")
        self.jobs[i] = asyncio.create_task(self._add(i, d, kind or self.settings["format"]))
        return True

    async def _add(self, i, d, kind):
        try:
            async with self.adding:
                folder = self.settings["folder"].rstrip("/")
                if not folder:
                    raise ValueError("choose a folder in the settings first")
                r = P.check(d["recipe"])
                data, name, _ = await self.file(r, kind, self.settings["quality"], title=d["title"], i=i)
                path = folder + "/" + name
                n = -(-len(data) // CHUNK)
                for k in range(n):
                    res = await self.stash.operation({"mode": "write", "folder": folder, "name": name, "part": k, "parts": n, "size": len(data), "data": base64.b64encode(data[k * CHUNK:(k + 1) * CHUNK]).decode()})
                path = res.get("path") or path
                job = await self.stash.scan(path)
                for _ in range(600):
                    state = await self.stash.job(job)
                    if state in (None, "FINISHED", "FAILED", "CANCELLED"):
                        break
                    await asyncio.sleep(1)
                image = None
                for _ in range(10):
                    image = await self.stash.by_path(path)
                    if image:
                        break
                    await asyncio.sleep(1)
                if not image:
                    raise ValueError("the file is in the folder, but Stash has not found it: %s" % path)
                self.store.x("INSERT OR REPLACE INTO mine VALUES (?, ?)", (image, i))
                if self.sources.rules:
                    self.sources.rules.mine.add(image)
                ids = R.pictures(r)
                perfs = sorted({p for (p,) in self.store.within("SELECT perf FROM pic_perfs WHERE pic IN (%s)", ids)}) if self.settings["add_people"] else []
                urls = ["%s/images/%d" % (self.settings["link"].rstrip("/"), p) for p in ids] if self.settings["link"] else []
                tags = [await self.stash.tag(self.settings["tag"] or "CWG")]
                await self.stash.describe(image, d["title"] or words(r).split("\n")[0][:100], perfs, tags, urls)      # without a title Stash shows the name of the file
                if self.store.one("SELECT changed FROM designs WHERE id=?", (i,)) == (d["changed"],):          # if it was changed meanwhile, the new version is not in Stash
                    self._note(i, state="done", image=image, path=path)
        except (ValueError, StashError, OSError) as exc:
            log.warning("design %d was not added to Stash: %s", i, exc)
            self._note(i, state="error", error=str(exc)[:300])
        except Exception as exc:  # noqa: BLE001
            log.exception("adding design %d", i)
            self._note(i, state="error", error="%s: %s" % (type(exc).__name__, exc))

