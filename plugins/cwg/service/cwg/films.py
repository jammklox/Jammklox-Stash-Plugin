"""Designs that move: the planes for the preview in the page, MP4 files made in the background, and the HTML file for live wallpapers."""

import asyncio
import collections
import itertools
import json
import os
import re
import sys
import time

from PIL import Image, ImageEnhance, ImageFilter

from . import masks as K
from . import motion as M
from . import pipe
from . import render as R
from .config import SERVICE_DIR
from .cuts import ALL
from .gallery import encode, named, words

SIDES = (720, 1080, 1440, 2160)  # short side of a film


def even(w, h, short=None):
    """The size for a film: even numbers, the short side at most "short"."""
    k = min(1.0, short / min(w, h)) if short else 1.0
    k = min(k, 4096 / max(w, h)) if max(w, h) * k > 4096 and min(w, h) * k > 1100 else k          # more than that is played by few devices
    return max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2)


def how(q):
    """The choices for a movement, checked."""
    return {"way": q.get("way") if q.get("way") in M.WAYS else "drift", "k": max(0.1, min(1.5, float(q.get("k") or 0.6))), "seconds": max(3.0, min(40.0, float(q.get("seconds") or 12)))}


class Films:
    def __init__(self, cfg, store, sources, cuts, fonts, gallery, jobs, settings):
        self.cfg, self.store, self.sources, self.cuts, self.fonts, self.gallery, self.jobs, self.settings = cfg, store, sources, cuts, fonts, gallery, jobs, settings
        self.kept, self.n = collections.OrderedDict(), itertools.count(int(time.time()) % 10 ** 6 * 100)          # number -> (planes, W, H, pictures)
        self.remove([r[0] for r in store.q("SELECT id FROM films WHERE bytes IS NULL")])                          # not finished before a restart

    def file(self, i):
        return os.path.join(self.cfg.film_dir, "%d.mp4" % i)

    # ------------------------------------------------------------------ planes
    async def planes(self, r, W, H, step=None):
        pics, masks = await self.gallery.material(r, W, H)
        bodies = {}
        for L in r["layers"]:
            if M.covers(L) and L["pic"] not in bodies:    # the people in it become a plane of their own
                cuts = [c for c in await self.cuts.of(L["pic"]) if not c["part"]]
                good = [c for c in cuts if c["neat"] >= K.CLEAN]
                c = next((c for c in cuts if c["who"] == ALL), None) if len(good) > 1 else good[0] if good else None
                if c:
                    bodies[L["pic"]] = c
                    masks[(L["pic"], c["who"])] = (self.cuts.mask(L["pic"], c["who"]), c)
                break
        async with self.gallery.gate:
            return await asyncio.to_thread(M.planes, r, W, H, pics, masks, self.fonts, bodies, step)

    async def show(self, r, side=1500):
        """For the page: where every plane is. Their pictures are fetched one by one (plane)."""
        k = min(1.0, side / max(r["w"], r["h"]))
        W, H = max(16, round(r["w"] * k)), max(16, round(r["h"] * k))
        p, n = await self.planes(r, W, H), next(self.n)
        self.kept[n] = [await asyncio.to_thread(M.webp, x) for x in p], frozenset(R.everybody(r))
        while len(self.kept) > 4:
            self.kept.popitem(last=False)
        return {"key": n, "w": W, "h": H, "reach": M.REACH, "grow": M.GROW, "planes": [{"x": x.x / W, "y": x.y / H, "w": x.im.width / W, "h": x.im.height / H, "deep": x.deep, "still": x.still} for x in p]}

    async def plane(self, key, n):
        if key not in self.kept:
            raise ValueError("this preview no longer exists")
        data, ids = self.kept[key]
        await self.sources.check(ids)
        return data[n]

    async def page(self, r, q, title=""):
        """The HTML file with everything in it."""
        h = how(q)
        W, H = even(r["w"], r["h"], 1440)
        p = await self.planes(r, W, H)
        return await asyncio.to_thread(M.page, p, W, H, title or words(r).split("\n")[0], h["way"], h["k"], h["seconds"])

    # ------------------------------------------------------------------ MP4
    def threads(self):
        return max(1, min(6, self.settings["threads"]))

    def begin(self, r, q, title=""):
        """Starts a film of one design."""
        h, (W, H) = how(q), even(r["w"], r["h"], int(q.get("short") or 1080))
        title = named(title) or words(r).split("\n")[0][:60]

        async def work(job):
            p = await self.planes(r, W, H, job.step)
            job.step(0, round(h["seconds"] * M.RATE))

            async def parts():
                for x in p:
                    yield {"x": x.x, "y": x.y, "w": x.im.width, "h": x.im.height, "mode": x.im.mode, "deep": x.deep, "still": x.still}, x.im.tobytes()
            return await self._write(job, dict(h, kind="planes", n=len(p)), parts(), title, "wallpaper", R.everybody(r), W, H, h["seconds"])
        return self.jobs.start("film", work, title, json.dumps([r, h, W, H], sort_keys=True))

    def tell(self, recipes, q, title=""):
        """Starts the film of a story. recipes: in their order. q: short, shape (width by height), speed, fade, move"""
        speed, shape = max(0.3, min(4.0, float(q.get("speed") or 1))), recipes[0]["w"] / recipes[0]["h"]
        W, H = even(recipes[0]["w"], recipes[0]["h"], int(q.get("short") or 1080))
        secs = [round(M.reading(words(r)) / speed, 2) for r in recipes]
        if sum(secs) > 900:
            raise ValueError("a film can be 15 minutes long at most")
        ids = list(dict.fromkeys(i for r in recipes for i in R.everybody(r)))

        async def work(job):
            job.step(0, round(sum(secs) * M.RATE))

            async def parts():
                for r in recipes:
                    if abs(r["w"] / r["h"] / shape - 1) < 0.02:
                        im = await self.gallery.draw(r, W, H)
                    else:                                # another shape: all of it, in front of its own blurred copy
                        k = min(W / r["w"], H / r["h"])
                        im = await self.gallery.draw(r, max(2, round(r["w"] * k)), max(2, round(r["h"] * k)))
                        im = await asyncio.to_thread(before_blur, im, W, H)
                    yield {}, await asyncio.to_thread(encode, im, "jpeg", 96)
            head = {"kind": "slides", "n": len(recipes), "seconds": secs, "fade": 0 if q.get("fade") == "cut" else 0.7, "zoom": 0.045 if q.get("move", True) else 0}
            return await self._write(job, head, parts(), title, "story", ids, W, H, sum(secs))
        return self.jobs.start("film", work, title, json.dumps([recipes, secs, q.get("fade"), q.get("move", True), W, H], sort_keys=True))

    async def _write(self, job, head, parts, title, kind, ids, W, H, seconds):
        """Gives the planes or pictures to filmer.py and waits until the film is there."""
        i = self.store.x("INSERT INTO films (title, kind, pics, w, h, seconds, made) VALUES (?, ?, ?, ?, ?, ?, ?)", (title, kind, json.dumps(ids), W, H, round(seconds, 1), time.time()))
        p, said, nice = None, {}, ["nice", "-n", "15"] if os.name == "posix" else []          # everything else comes first, also the outline finder
        try:
            p = await asyncio.create_subprocess_exec(*nice, sys.executable, "-m", "cwg.filmer", self.file(i), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, env=dict(os.environ, PYTHONPATH=SERVICE_DIR, PYTHONDONTWRITEBYTECODE="1"))
            try:
                p.stdin.write(pipe.pack(dict(head, w=W, h=H, threads=self.threads())))
                async for h, data in parts:
                    job.step(0)
                    p.stdin.write(pipe.pack(h, data))
                    await p.stdin.drain()
                async for line in p.stdout:
                    said = json.loads(line)
                    job.step(said.get("n", job.done))
            except ConnectionError:
                pass                                      # it has ended too early
            await p.wait()
            if not said.get("done"):
                raise ValueError(said.get("error") or "the program that makes films has stopped, perhaps the memory was full")
            await self.sources.check(ids)                 # perhaps somebody has become private meanwhile
            self.store.x("UPDATE films SET bytes=? WHERE id=?", (os.path.getsize(self.file(i)), i))
        except BaseException:
            if p and p.returncode is None:
                try:
                    p.kill()
                except ProcessLookupError:
                    pass
                await p.wait()
            self.remove([i])
            raise
        return {"film": i}

    def table(self):
        """Finished films whose pictures may all be used."""
        rows = self.store.q("SELECT id, title, kind, pics, w, h, seconds, bytes, made FROM films WHERE bytes IS NOT NULL ORDER BY id DESC")
        ok = self.sources.usable({i for r in rows for i in json.loads(r[3])})
        return [dict(zip(("id", "title", "kind", "w", "h", "seconds", "bytes", "made"), r[:3] + r[4:])) for r in rows if set(json.loads(r[3])) <= ok]

    async def get(self, i):
        """(path, file name)"""
        r = self.store.one("SELECT title, pics, w, h FROM films WHERE id=? AND bytes IS NOT NULL", (i,))
        if r is None or not os.path.exists(self.file(i)):
            raise ValueError("this film no longer exists")
        await self.sources.check(json.loads(r[1]))
        t = re.sub(r"[^A-Za-z0-9]+", "-", r[0] or "").strip("-").lower()[:40].strip("-")
        return self.file(i), "cwg-film-%d%s-%dx%d.mp4" % (i, "-" + t if t else "", r[2], r[3])

    def remove(self, ids):
        for i in ids:
            self.store.x("DELETE FROM films WHERE id=?", (int(i),))
            for f in (self.file(int(i)), self.file(int(i)) + ".part", self.file(int(i)) + ".jpg"):
                if os.path.exists(f):
                    os.remove(f)

    def drop(self, pics):
        """These pictures may not be used any more: films with them are deleted."""
        pics = set(pics)
        for k in [k for k, v in self.kept.items() if v[1] & pics]:
            del self.kept[k]
        self.remove([i for i, p in self.store.q("SELECT id, pics FROM films") if pics & set(json.loads(p))])


def before_blur(im, W, H):
    k = max(W / im.width, H / im.height)
    s = im.resize((max(1, round(im.width * k / 8)), max(1, round(im.height * k / 8))), Image.BOX).filter(ImageFilter.GaussianBlur(min(W, H) / 120))
    x, y = (s.width - W // 8) // 2, (s.height - H // 8) // 2
    out = ImageEnhance.Brightness(s.crop((x, y, x + W // 8, y + H // 8)).resize((W, H), Image.BICUBIC)).enhance(0.45)
    out.paste(im, ((W - im.width) // 2, (H - im.height) // 2))
    return out
