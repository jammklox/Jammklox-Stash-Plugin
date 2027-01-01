"""Puts the parts together: settings, regular looks at Stash, cutouts at night, suggestions that are kept in memory."""

import asyncio
import collections
import itertools
import json
import logging
import os
import random
import time

from . import colors, layouts, models
from . import recipe as P
from . import render as R
from . import shapes as G
from .captions import Captions
from .cuts import Cuts
from .gallery import Gallery, encode
from .maker import EDITS, Maker
from .media import Media
from .neighbors import PARTS, POSES
from .sources import GENDERS, Sources
from .stash import Stash, StashError
from .store import Store
from .text import Fonts

log = logging.getLogger("cwg")
DEFAULTS = {
    "filters": [],                       # saved filters of Stash whose pictures may be used as well
    "leave_out": [],                     # tags whose pictures are never used
    "hide": None,                        # genders not to show; None = as in Tag Review
    "folder": "", "tag": "CWG", "add_people": True, "link": "", "format": "jpeg", "quality": 93,          # "Add to Stash"
    "cut_gb": 10, "threads": max(1, min(6, (os.cpu_count() or 4) - 1)),
    "night": {"on": False, "from": 1, "to": 6, "fav": True, "perfs": []},
    "you": "",                           # what {you} stands for in captions
    "sizes": [],                         # the user's own formats: [[name, w, h]]
    "presets": [],                       # named choices of the page "Create": [[name, choices]]
}
EVERY = 900                              # seconds between two looks at Stash


class Service:
    def __init__(self, cfg, stash=None):
        self.cfg, self.store = cfg, Store(cfg.db_path)
        self.settings = {k: json.loads(json.dumps(v)) for k, v in DEFAULTS.items()}
        self.settings.update({k: v for k, v in (self.store.get("settings") or {}).items() if k in DEFAULTS})
        self.stash = stash or Stash(cfg)
        self.sources = Sources(cfg, self.store, self.stash, self.settings)
        self.media = Media(self.stash, self.store)
        self.cuts = Cuts(cfg, self.store, self.sources, self.media, self.settings)
        self.captions, self.fonts = Captions(self.store), Fonts(os.path.join(cfg.data_dir, "fonts"))
        self.maker = Maker(self.store, self.sources, self.media, self.cuts, self.captions, self.fonts, self.settings)
        self.gallery = Gallery(cfg, self.store, self.stash, self.sources, self.media, self.cuts, self.fonts, self.settings)
        self.drafts, self.count = collections.OrderedDict(), itertools.count(int(time.time()) % 10 ** 6 * 1000)      # suggestions: number -> recipe
        self.pictures, self.room = collections.OrderedDict(), 0                                                      # small finished previews
        self.seen, self.loop, self.wake = time.monotonic(), None, asyncio.Event()
        self.tonight = 0                                  # not before this moment the next try to make cutouts at night
        self.sources.on_out, self.sources.on_news = self.out, self.wake.set
        os.makedirs(os.path.join(cfg.data_dir, "fonts"), exist_ok=True)

    async def start(self):
        if hasattr(self.stash, "open") and callable(self.stash.open):
            await self.stash.open()
        self.loop = asyncio.create_task(self._loop())

    async def stop(self):
        if self.loop:
            self.loop.cancel()
        for t in self.gallery.jobs.values():
            t.cancel()
        await self.cuts.halt()
        await self.cuts.stop()
        if hasattr(self.stash, "close"):
            await self.stash.close()
        self.store.db.close()

    # ------------------------------------------------------------------ in the background
    async def _loop(self):
        full = not self.store.get("since")
        while True:
            try:
                await self.sources.sync(full)
                full = False
                wait = min(EVERY, 300) if self.sources.trouble else EVERY
            except StashError as exc:                     # Stash is not there yet: soon again
                log.warning("no look at Stash: %s", exc)
                wait = 20
            except Exception:  # noqa: BLE001
                log.exception("looking at Stash failed")
                wait = 300
            end = time.monotonic() + wait
            while time.monotonic() < end and not self.wake.is_set():
                try:
                    await asyncio.wait_for(self.wake.wait(), min(60, max(0.1, end - time.monotonic())))
                except TimeoutError:
                    pass
                try:
                    await self.tidy()
                except Exception as exc:  # noqa: BLE001  - Stash is away or the disk is full: this loop has to go on
                    log.warning("the work of this minute failed: %s", exc, exc_info=not isinstance(exc, StashError))
            self.wake.clear()

    def look(self, least=90):
        """Somebody opened the page: look at Stash again if the last time was a while ago."""
        st = self.sources.state
        if st["state"] != "running" and time.time() - (st["at"] or 0) > least:
            self.wake.set()

    async def tidy(self):
        """Once a minute: cutouts at night, room on the disk and in memory."""
        n, now = self.settings["night"], time.localtime()
        night = n["on"] and inside(now.tm_hour, n["from"], n["to"])
        busy = self.cuts.task and not self.cuts.task.done()
        if night and not busy and time.monotonic() > self.tonight and models.there(self.cfg.model_dir):
            self.tonight = time.monotonic() + 600        # if Stash does not answer now: again in ten minutes
            await self.sources.sync()
            self.tonight = time.monotonic() + 3600       # finished early: look for new pictures once an hour
            self.cuts.begin(self.night_people(), lambda: not inside(time.localtime().tm_hour, n["from"], n["to"]))
        await asyncio.to_thread(self.cuts.trim)
        if time.monotonic() - self.seen > 600 and not night:
            self.media.forget(list(self.media.kept))
            self.pictures.clear()
            self.room = 0

    def night_people(self):
        n = self.settings["night"]
        fav = [r[0] for r in self.store.q("SELECT id FROM perfs WHERE fav=1 AND out IS NULL")] if n.get("fav") else []
        return list(dict.fromkeys([*map(int, n.get("perfs") or ()), *fav]))

    async def out(self, ids):
        """These pictures may not be used any more: nothing of them stays here, apart from the recipes of designs that wait for them."""
        ids = set(ids)
        self.media.forget(ids)
        await asyncio.to_thread(self.cuts.drop, ids)
        for k in [k for k, v in self.pictures.items() if v[1] & ids]:
            self.room -= len(self.pictures.pop(k)[0])
        for d in [d for d, r in self.drafts.items() if ids & set(R.pictures(r))]:
            del self.drafts[d]

    # ------------------------------------------------------------------ settings
    def set(self, new):
        """Takes over settings from the page after checking them. Returns whether Stash has to be looked at again."""
        s, old = self.settings, json.dumps(self.settings, sort_keys=True)
        for k, v in new.items():
            if k not in DEFAULTS:
                raise ValueError("unknown setting: %s" % str(k)[:40])
            if k in ("filters", "leave_out"):
                v = [str(x).strip()[:200] for x in v if str(x).strip()][:200]
            elif k == "hide":
                v = None if v is None else [x for x in v if x in GENDERS]
            elif k == "folder":
                v = str(v or "").strip().rstrip("/")
                if v and not v.startswith("/") or "/../" in v + "/":
                    raise ValueError("the folder has to start with /")
            elif k in ("tag", "you", "link"):
                v = str(v or "").strip()[:200]
                if k == "link" and v and not v.startswith(("http://", "https://")):
                    raise ValueError("the address has to start with http")
            elif k == "add_people":
                v = bool(v)
            elif k == "format":
                v = v if v in ("jpeg", "png", "webp") else "jpeg"
            elif k == "quality":
                v = max(60, min(100, int(v)))
            elif k == "cut_gb":
                v = max(0.1, min(500.0, float(v)))
            elif k == "threads":
                v = max(1, min(32, int(v)))
            elif k == "night":
                v = {"on": bool(v.get("on")), "from": int(v.get("from", 1)) % 24, "to": int(v.get("to", 6)) % 24, "fav": bool(v.get("fav")), "perfs": [int(x) for x in v.get("perfs") or ()][:2000]}
            elif k == "sizes":
                v = [[str(x[0]).strip()[:40] or "%dx%d" % (int(x[1]), int(x[2])), *P.size(x[1], x[2])] for x in v][:30]
            elif k == "presets":
                v = [[str(x[0]).strip()[:60] or "?", dict(x[1])] for x in v][:100]
                if len(json.dumps(v)) > 400_000:
                    raise ValueError("too much")
            s[k] = v
        self.store.put("settings", s)
        return any(k in new for k in ("filters", "leave_out", "hide", "folder", "tag")) and json.dumps(s, sort_keys=True) != old

    def state(self):
        s = self.sources
        return {"settings": self.settings, "sync": s.state, "trouble": s.trouble, "counts": s.counts(), "hide": s.hide, "gone": s.gone, "cuts": dict(self.cuts.size(), speed=self.cuts.speed), "night": self.cuts.night,
                "working": bool(self.cuts.task and not self.cuts.task.done()), "models": models.there(self.cfg.model_dir), "beta_safe": os.path.exists(self.cfg.beta_safe_db), "tag_review": s.tr.there(),
                "designs": self.store.one("SELECT count(*) FROM designs")[0]}

    def lists(self):
        """Everything the page offers to choose from."""
        return {"layouts": layouts.facts(), "schemes": {k: colors.palette(k, random.Random(1)) for k in colors.SCHEMES}, "auto": list(colors.AUTO), "patterns": [*G.PATTERNS, "words"], "looks": list(R.LOOKS),
                "shapes": list(G.SHAPES), "blends": list(R.BLENDS), "fx": list(R.FX), "plates": list(R.PLATES), "edits": list(EDITS), "fonts": self.fonts.table(), "bad_fonts": self.fonts.bad, "parts": list(PARTS), "poses": list(POSES), "genders": list(GENDERS),
                "cats": self.captions.cats(), "fontdir": os.path.join(self.cfg.data_dir, "fonts")}

    # ------------------------------------------------------------------ suggestions
    def keep(self, r):
        d = str(next(self.count))
        self.drafts[d] = r
        while len(self.drafts) > 800:
            self.drafts.popitem(last=False)
        return d

    async def small(self, key, r, side, kind="jpeg"):
        """A finished preview, kept for a while. key: number of the draft or design and its version."""
        key, ids = (key, side, self.cuts.revs(R.bodies(r))), R.pictures(r)
        hit = self.pictures.get(key)
        if hit:
            await self.sources.check(ids)
            self.pictures.move_to_end(key)
            return hit[0]
        k = min(1.0, side / max(r["w"], r["h"]))
        im = await self.gallery.draw(r, max(16, round(r["w"] * k)), max(16, round(r["h"] * k)))
        data = await asyncio.to_thread(encode, im, kind, 86)
        self.pictures[key] = (data, frozenset(ids))
        self.room += len(data)
        while self.room > 80_000_000:
            self.room -= len(self.pictures.popitem(last=False)[1][0])
        return data


def inside(h, a, b):
    """Is it between a and b o'clock? Also over midnight."""
    return a <= h < b if a < b else h >= a or h < b if a != b else False
