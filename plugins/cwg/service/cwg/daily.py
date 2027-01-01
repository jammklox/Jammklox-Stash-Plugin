"""The wallpaper of the day: every screen has a fixed address, and a PC or a phone fetches the current picture from there.

Off until the user switches it on. A wallpaper program cannot log in to Stash, so the address contains a secret word. It works only inside
the own network, gives out nothing but this one picture, and ends at once when the user makes a new secret or switches it off.
"""

import asyncio
import hmac
import json
import logging
import random
import re
import secrets
import time

from . import recipe as P
from . import render as R
from .gallery import encode
from .maker import Empty
from .media import NoPicture
from .sources import Blocked

log = logging.getLogger("cwg")
EVERY = {"hour": 1, "6h": 6, "12h": 12, "day": 24}       # hours until there is a new one
KEEP = 40                                                # so many old ones per screen are remembered


def secret():
    return secrets.token_urlsafe(18)


def slot(every, now=None):
    """The name of the time that is running: it changes when a new picture is due."""
    t = time.localtime(now)
    n = EVERY.get(every, 24)
    return time.strftime("%Y-%m-%d", t) + ("" if n == 24 else "T%02d" % (t.tm_hour // n * n))


def checked(v, old):
    """The settings as they come from the page."""
    out = {"on": bool(v.get("on")), "token": old.get("token") or "", "screens": []}
    if v.get("new") or out["on"] and not out["token"]:
        out["token"] = secret()
    for x in (v.get("screens") or ())[:8]:
        w, h = P.size(x["w"], x["h"])
        k = re.sub(r"[^a-z0-9]+", "-", str(x.get("key") or x.get("name") or "").lower()).strip("-")[:24] or "screen"
        while k in [s["key"] for s in out["screens"]]:
            k += "2"
        q = {a: b for a, b in (x.get("q") or {}).items() if a not in ("keep", "seeds", "take")}
        if len(json.dumps(q)) > 20000:
            raise ValueError("too much")
        out["screens"].append({"key": k, "name": str(x.get("name") or k).strip()[:40], "w": w, "h": h, "n": max(1, min(4, int(x.get("n") or 1))), "every": x.get("every") if x.get("every") in EVERY else "day",
                               "from": x.get("from") if x.get("from") in ("make", "gallery", "series") else "make", "series": int(x.get("series") or 0), "label": str(x.get("label") or "")[:60], "q": q, "with": str(x.get("with") or "")})
    keys = [s["key"] for s in out["screens"]]
    for i, s in enumerate(out["screens"]):               # only one that comes before: no circles
        s["with"] = s["with"] if s["with"] in keys[:i] else ""
        if s["with"]:                                    # both change at the same time
            s["every"] = out["screens"][keys.index(s["with"])]["every"]
    return out


class Daily:
    def __init__(self, store, sources, maker, gallery, settings):
        self.store, self.sources, self.maker, self.gallery, self.settings = store, sources, maker, gallery, settings
        self.locks, self.data, self.later = {}, {}, {}          # data: screen -> (time of the recipe, finished picture); later: not before

    def right(self, token):
        d = self.settings["daily"]
        return bool(d["on"] and d["token"]) and hmac.compare_digest(str(token).encode(), d["token"].encode())

    def screen(self, key):
        s = next((s for s in self.settings["daily"]["screens"] if s["key"] == key), None)
        if s is None:
            raise ValueError("there is no such screen")
        return s

    def _forget(self, s):
        """What a screen shows now is made again, and what goes with it as well."""
        self.store.x("DELETE FROM days WHERE screen=? AND slot=?", (s["key"], slot(s["every"])))
        self.data.pop(s["key"], None)
        for o in self.settings["daily"]["screens"]:
            if o["with"] == s["key"]:
                self._forget(o)

    def changed(self, old):
        """The user has changed the screens. old: how they were."""
        was = {s["key"]: s for s in old["screens"]}
        for s in self.settings["daily"]["screens"]:
            o = was.pop(s["key"], None)
            if o is None or any(o[k] != s[k] for k in ("w", "h", "n", "from", "series", "q", "with")):
                self._forget(s)
        for k in was:
            self.store.x("DELETE FROM days WHERE screen=?", (k,))
            self.data.pop(k, None)
        self.later.clear()

    async def today(self, key, again=False):
        """(recipe, its time) for what is running now. It is made if there is none yet. again: another one."""
        s = self.screen(key)
        async with self.locks.setdefault(key, asyncio.Lock()):
            now = slot(s["every"])
            r = self.store.one("SELECT recipe, at FROM days WHERE screen=? AND slot=?", (key, now))
            if r and not again:
                try:
                    await self.sources.check(R.pictures(json.loads(r[0])))
                    return json.loads(r[0]), r[1]
                except Blocked:                          # no longer allowed: a new one
                    pass
            new = await self._new(s)
            at = time.time()
            self._forget(s)                              # also what goes with the old one
            self.store.x("INSERT OR REPLACE INTO days VALUES (?, ?, ?, ?)", (key, now, json.dumps(new), at))
            self.store.x("DELETE FROM days WHERE screen=? AND slot NOT IN (SELECT slot FROM days WHERE screen=? ORDER BY at DESC LIMIT ?)", (key, key, KEEP))
            return new, at

    async def _new(self, s):
        if s["from"] != "make" and not s["with"]:
            return await self._kept(s)
        q = dict(s["q"], w=s["w"], h=s["h"], screens=s["n"])
        if q.get("type") == "mosaic" and not s["with"]:
            return await self.maker.mosaic(q, self.gallery.tiles)
        q["type"] = q.get("type") if q.get("type") == "caption" else "wallpaper"
        if s["with"]:                                    # goes with another screen: its pictures, colors and style
            o, _ = await self.today(s["with"])
            m = o.get("made") or {}
            if o["bg"].get("kind") == "mosaic":
                return await self.maker.mosaic(dict(self.screen(s["with"])["q"], w=s["w"], h=s["h"], screens=s["n"], take=R.pictures(o)[:1]), self.gallery.tiles)
            keep = {"palette": o["palette"], "style": m.get("style"), "text": m.get("text") or "", "cat": m.get("cat"), "caption": m.get("caption")}
            q.update(take=R.pictures(o), type=o["type"], keep={k: v for k, v in keep.items() if k != "style" or v})
            q["from"] = [{"perfs": sorted({p for i in R.pictures(o) for p in self.maker.people(i)})}]
            try:
                return await self.maker.make(q)
            except Empty:                                # those pictures do not work in this shape
                return await self.maker.make(dict(q, take=(), **{"from": s["q"].get("from")}))
        return await self.maker.make(q)

    async def _kept(self, s):
        """One of the saved designs: favorites, or those of a set. Those that were shown lately wait."""
        if s["from"] == "series":
            rows = self.store.q("SELECT d.id, d.recipe FROM series_designs x JOIN designs d ON d.id=x.design WHERE x.series=? ORDER BY x.pos", (s["series"],))
        else:
            rows = self.store.q("SELECT id, recipe FROM designs WHERE fav=1")
        rows = [(i, json.loads(r)) for i, r in rows]
        rows = [(i, r) for i, r in rows if abs(r["w"] / r["h"] / (s["w"] / s["h"]) - 1) < 0.03]
        ok = self.sources.usable({p for _, r in rows for p in R.pictures(r)})
        rows = [(i, r) for i, r in rows if set(R.pictures(r)) <= ok]
        if not rows:
            raise Empty("none", "there is no saved design in the shape of this screen")
        shown = [json.loads(r[0]).get("design") for r in self.store.q("SELECT recipe FROM days WHERE screen=? ORDER BY at DESC LIMIT ?", (s["key"], KEEP))]
        fresh = [x for x in rows if x[0] not in shown[:min(len(rows) - 1, KEEP)]] or rows
        i, r = random.choice(fresh)
        await self.sources.check(R.pictures(r))
        return dict(r, design=i)

    async def picture(self, key):
        """(JPEG in the size of the screen, time of its recipe)"""
        s = self.screen(key)
        for go in range(3):
            r, at = await self.today(key)
            await self.sources.check(R.pictures(r))
            hit = self.data.get(key)
            if hit and hit[0] == (at, s["w"], s["h"]):
                return hit[1], at
            try:
                im = await self.gallery.draw(r, s["w"], s["h"])
            except (Blocked, NoPicture, ValueError) as exc:          # one of its pictures or cutouts is gone: another design
                log.info("the wallpaper for %s has to be made again: %s", key, exc)
                if go == 2:
                    raise
                await self.today(key, True)
                continue
            data = await asyncio.to_thread(encode, im, "jpeg", 93)
            self.data[key] = (at, s["w"], s["h"]), data
            return data, at

    async def prepare(self):
        """Once a minute: what is due is made before somebody asks for it."""
        d = self.settings["daily"]
        for s in d["screens"] if d["on"] else ():
            if time.monotonic() < self.later.get(s["key"], 0) or self.store.one("SELECT 1 FROM days WHERE screen=? AND slot=?", (s["key"], slot(s["every"]))):
                continue
            try:
                await self.today(s["key"])
            except (ValueError, Blocked) as exc:
                self.later[s["key"]] = time.monotonic() + 900
                log.info("no wallpaper for %s: %s", s["key"], exc)

    def drop(self, pics):
        """These pictures may not be used any more."""
        pics = set(pics)
        for key, now, r in self.store.q("SELECT screen, slot, recipe FROM days"):
            if pics & set(R.pictures(json.loads(r))):
                self.store.x("DELETE FROM days WHERE screen=? AND slot=?", (key, now))
                self.data.pop(key, None)
            elif pics & set(R.tiles(json.loads(r))):
                self.data.pop(key, None)
