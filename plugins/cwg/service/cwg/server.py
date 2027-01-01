"""HTTP interface for the page in Stash. Only for browsers that are logged in to Stash."""

import asyncio
import base64
import io
import ipaddress
import json
import logging
import os
import random
import signal
import tempfile
import time
import zipfile
from urllib.parse import quote, urlsplit

import numpy as np
from aiohttp import web
from PIL import Image

from . import colors as C
from . import masks as K
from . import mimic
from . import recipe as P
from . import render as R
from . import text as T
from .captions import fill, parse
from .config import read_version
from .cuts import cut_out
from .gallery import encode
from .maker import Empty
from .media import NoPicture, decode
from .neighbors import bits_of
from .sources import Blocked
from .stash import StashError

log = logging.getLogger("cwg")
GET = ("state", "preview", "design", "cut", "mask", "photo", "sample", "file", "zip", "plane", "page", "film", "today")       # everything else changes something or has a long question: POST
IMAGES = ("preview", "design", "cut", "mask", "photo", "file", "zip", "draw", "click", "plane", "page", "film", "today")      # show pixels of somebody: not while Beta Safe censors this browser


def public(req):
    """Does this come from the internet? Also looks at the addresses a reverse proxy passes on, like Stash does."""
    for a in [req.remote or "127.0.0.1"] + [x for x in req.headers.get("X-Forwarded-For", "").split(",") if x.strip()]:
        try:
            ip = ipaddress.ip_address(a.strip().split("%")[0])
        except ValueError:
            return True
        if (getattr(ip, "ipv4_mapped", None) or ip).is_global:
            return True
    return False


def side(v, default=480, most=2600):
    return max(40, min(most, int(v or default)))


class Server:
    def __init__(self, svc):
        self.svc, self.version, self.watch = svc, read_version(), None

    def app(self):
        app = web.Application(client_max_size=24 << 20, middlewares=[self.guard])
        app.router.add_route("*", "/api/{name}", self.api)
        app.router.add_route("*", "/day/{token}/{screen}", self.day)
        app.on_startup.append(self._up)
        app.on_cleanup.append(self._down)
        return app

    async def _up(self, _):
        await self.svc.start()
        self.watch = asyncio.create_task(self._watch_update())

    async def _down(self, _):
        self.watch.cancel()
        await self.svc.stop()

    async def _watch_update(self):
        """Plugin updated on disk: end, systemd starts the new version."""
        while True:
            await asyncio.sleep(20)
            v = read_version()
            if v not in (self.version, "0"):
                log.info("plugin updated %s -> %s, restarting", self.version, v)
                os.kill(os.getpid(), signal.SIGTERM)
                return

    @web.middleware
    async def guard(self, req, handler):
        """The page comes from Stash's port, so the browser sends an Origin: accept it only from the same host."""
        if req.path.startswith("/day/"):                                  # has its own way to find out who may see it
            return await handler(req)
        origin, cors = req.headers.get("Origin"), {}
        if origin:
            if urlsplit(origin).hostname != urlsplit("//" + (req.host or "")).hostname:
                return web.json_response({"error": "wrong origin"}, status=403)
            cors = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Credentials": "true", "Access-Control-Expose-Headers": "X-Info", "Vary": "Origin"}
        if req.method == "OPTIONS":
            return web.Response(headers=dict(cors, **{"Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET, POST", "Access-Control-Max-Age": "600"}))
        if req.method == "POST" and "application/json" not in req.headers.get("Content-Type", ""):
            return web.json_response({"error": "JSON expected"}, status=415, headers=cors)
        try:
            if public(req) and await self.svc.stash.login_disabled():     # Stash refuses this itself, but to Stash we look local
                res = web.json_response({"error": "Stash has no login, so requests from the internet are refused"}, status=403)
            elif not await self.svc.stash.authorized(req):
                res = web.json_response({"error": "login", "login": True}, status=401)
            else:
                res = await handler(req)
        except StashError as exc:
            res = web.json_response({"error": str(exc)}, status=502)
        except Blocked as exc:
            res = web.json_response({"error": str(exc), "code": "blocked"}, status=403)
        except NoPicture as exc:
            res = web.json_response({"error": str(exc), "code": "picture"}, status=404)
        except Empty as exc:
            res = web.json_response({"error": str(exc), "code": exc.code})
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            log.info("%s: %r", req.path, exc)
            res = web.json_response({"error": str(exc) if isinstance(exc, ValueError) else "bad request: %r" % exc}, status=400)
        except web.HTTPException as exc:
            res = web.json_response({"error": exc.reason}, status=exc.status)
        except Exception as exc:  # noqa: BLE001
            log.exception("%s failed", req.path)
            res = web.json_response({"error": "%s: %s" % (type(exc).__name__, exc)}, status=500)
        if not res.prepared:
            res.headers.update(cors)
            res.headers.setdefault("Cache-Control", "no-store")
        return res

    async def day(self, req):
        """The wallpaper of the day, for programs that cannot log in: with the secret address, from the own network, and nothing but this picture.
        Whatever is wrong, the answer is the same, so that nobody can learn anything from it."""
        nothing = web.Response(status=404, headers={"Cache-Control": "no-store"})
        try:
            if not self.svc.daily.right(req.match_info["token"]) or req.method not in ("GET", "HEAD") or public(req) or req.headers.get("Origin") or req.cookies.get("beta_safe") == "1":
                return nothing
            key = req.match_info["screen"].rsplit(".", 1)[0]
            data, at = await self.svc.daily.picture(key)
        except web.HTTPException:
            return nothing
        except Exception as exc:  # noqa: BLE001
            log.info("no wallpaper of the day for this address: %s", exc)
            return nothing
        return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "no-store", "ETag": '"%d"' % round(at), "Content-Disposition": "inline; filename=cwg-%s.jpg" % key, "X-Content-Type-Options": "nosniff"})

    async def api(self, req):
        name = req.match_info["name"]
        fn = getattr(self, "do_" + name, None)
        if fn is None:
            raise web.HTTPNotFound()
        if req.method != ("GET" if name in GET else "POST"):
            raise web.HTTPMethodNotAllowed(req.method, ["GET" if name in GET else "POST"])
        if name in IMAGES and req.cookies.get("beta_safe") == "1":
            raise web.HTTPForbidden(reason="censoring is on")             # these pictures would bypass Beta Safe
        self.svc.seen = time.monotonic()
        r = await fn(await req.json() if req.method == "POST" else dict(req.query), req)
        if isinstance(r, bytes):
            kind = "image/jpeg" if r[:2] == b"\xff\xd8" else "image/webp" if r[8:12] == b"WEBP" else "image/png"
            return web.Response(body=r, content_type=kind, headers={"Cache-Control": "private, max-age=3600"} if req.method == "GET" else None)
        return r if isinstance(r, web.StreamResponse) else web.json_response(r, dumps=lambda o: json.dumps(o, default=float))

    # ------------------------------------------------------------------ state and settings
    async def do_state(self, q, req):
        if q.get("open"):
            self.svc.look()
        out = dict(await asyncio.to_thread(self.svc.state), version=self.version)
        return dict(out, lists=await asyncio.to_thread(self.svc.lists)) if q.get("lists") else out

    async def do_set(self, q, req):
        if self.svc.set(q["settings"]):
            self.svc.wake.set()
        return {"settings": self.svc.settings}

    async def do_sync(self, q, req):
        if q.get("full"):
            self.svc.store.put("since", None)
        self.svc.wake.set()
        return {"ok": True}

    async def do_forget(self, q, req):
        """The user has removed Tag Review for good."""
        self.svc.sources.forget_tag_review()
        self.svc.wake.set()
        return {"ok": True}

    async def do_fonts(self, q, req):
        await asyncio.to_thread(self.svc.fonts.look)
        return {"fonts": self.svc.fonts.table(), "bad": self.svc.fonts.bad}

    async def do_sample(self, q, req):
        """What a font, a pattern or a look is like: a small picture, made without anything from the library."""
        if q.get("pattern") or q.get("look") or q.get("manner"):
            return await asyncio.to_thread(self._swatch, q)
        f, text, h = self.svc.fonts.get(q.get("font")), str(q.get("text") or "")[:60], side(q.get("h"), 40, 160)

        def draw():
            w = T.parse(text or f.name, self.svc.fonts, f)
            b = T.Block(w, f, None, 0.62, 1e9, 1e9)
            size = max(8, round(b.width * h) + h // 3), h
            out = Image.new("RGBA", size, C.rgb(q["color"]) + (0,) if q.get("color") else (255, 255, 255, 0))
            out.putalpha(T.ink(T.spots(b, h / 6 / h, 0, b.width, 1, "left"), size, h, 0, 0))
            return encode(out, "webp", 90)
        return await asyncio.to_thread(draw)

    def _swatch(self, q):
        """A pattern, or a look on a painted landscape, in the colors of a scheme."""
        pal = C.palette(q.get("scheme") if q.get("scheme") in C.SCHEMES else "sunset", random.Random(3))
        if q.get("manner"):                               # a copied style
            m = self.svc.manners.get(q["manner"])
            if m is None:
                raise ValueError("this style no longer exists")
            pal, q = dict(m["palette"], tone=m["tone"]), {"look": R.COPY}
        if q.get("pattern"):
            r = {"w": 1920, "h": 1080, "palette": pal, "layers": [], "bg": {"kind": q["pattern"], "seed": 11, "k": 0.7, "text": "CWG", "font": "anton"}}
            return encode(R.render(P.check(r), 192, 108, {}, {}, self.svc.fonts), "webp", 80)
        y, x = np.mgrid[0:108, 0:192] / 108
        sky = np.array([250, 196, 128]) * (1 - y[..., None]) + np.array([232, 120, 104]) * y[..., None]
        for edge, color in ((0.62 + 0.1 * np.sin(4 * x + 1), (96, 92, 140)), (0.76 + 0.08 * np.sin(5 * x + 3.5), (52, 84, 88)), (0.9 + 0.05 * np.sin(7 * x), (30, 44, 48))):
            if color[0] == 96:
                sky = np.where((np.hypot(x - 1.2, y - 0.42) < 0.16)[..., None], (255, 240, 200), sky)
            sky = np.where((y > edge)[..., None], color, sky)
        return encode(R.tone(Image.fromarray(sky.astype(np.uint8)), q["look"] if q["look"] in P.LOOKS else "none", pal), "webp", 84)

    # ------------------------------------------------------------------ choosing
    async def do_people(self, q, req):
        if q.get("ids"):
            ids = [int(i) for i in q["ids"]]
            face = await asyncio.to_thread(self.svc.sources.faces, ids)
            return {"people": [{"id": i, "name": n, "face": face.get(i)} for i, n in self.svc.store.within("SELECT id, name FROM perfs WHERE out IS NULL AND id IN (%s)", ids)]}
        return {"people": await asyncio.to_thread(self.svc.sources.people, str(q.get("text") or ""), min(200, int(q.get("n") or 40)), int(q.get("skip") or 0))}

    async def do_tags(self, q, req):
        if q.get("ids"):
            return {"tags": [{"id": i, "name": n} for i, n in self.svc.store.within("SELECT id, name FROM tags WHERE id IN (%s)", [int(i) for i in q["ids"]])]}
        return {"tags": await asyncio.to_thread(self.svc.sources.tags, str(q.get("text") or ""), min(200, int(q.get("n") or 40)))}

    async def do_filters(self, q, req):
        return {"filters": await self.svc.sources.filters.table()}

    async def do_pics(self, q, req):
        """Pictures to choose from: {q: like a row of "from", sort: new, rating or random, skip, n}"""
        src, n, skip = self.svc.sources, max(0, min(120, int(q.get("n", 60)))), int(q.get("skip") or 0)
        pool = await asyncio.to_thread(src.pool, q.get("q") or {})
        ids, sort = pool["id"], q.get("sort") or "new"
        key = -ids if sort == "new" else -pool["rating"] * 10 ** 9 - ids if sort == "rating" else np.random.default_rng(int(q.get("seed") or 1)).permutation(len(ids))
        order = list(dict.fromkeys(ids[np.argsort(key, kind="stable")].tolist()))
        page = order[skip:skip + n]
        if not n:                                         # only how many there are
            return {"n": len(order), "pics": []}
        ok = await src.allowed(page)
        about = await asyncio.to_thread(src.about, [i for i in page if i in ok])
        cuts = self.svc.cuts.list(list(about))
        return {"n": len(order), "pics": [dict(about[i], cuts=len(cuts.get(i, ()))) for i in page if i in about]}

    async def do_about(self, q, req):
        """Everything about a few pictures, for the editor."""
        ids = [int(i) for i in q["ids"]][:60]
        ok = await self.svc.sources.allowed(ids)
        about = await asyncio.to_thread(self.svc.sources.about, list(ok))
        face = await asyncio.to_thread(self.svc.sources.faces, {p["id"] for a in about.values() for p in a["perfs"]})
        for i, a in about.items():
            a["perfs"] = [dict(p, face=face.get(p["id"])) for p in a["perfs"]]
            try:
                a["w"], a["h"] = (await self.svc.media.open(i, 64))[1]
            except NoPicture:
                pass
        return {"pics": list(about.values()), "blocked": [i for i in ids if i not in ok]}

    async def do_pose(self, q, req):
        """Corrects what is known about the pose in a picture."""
        await self.svc.sources.check([int(q["pic"])])
        own = None if q.get("poses") is None else bits_of(q["poses"])
        self.svc.store.x("INSERT INTO poses (pic, bits, own) VALUES (?, 0, ?) ON CONFLICT (pic) DO UPDATE SET own=excluded.own", (int(q["pic"]), own))
        self.svc.sources.pools.clear()
        return {"ok": True}

    # ------------------------------------------------------------------ suggestions and drawing
    async def do_make(self, q, req):
        if self.svc.sources.rules is None:
            raise ValueError("still loading, please wait a moment")
        t = time.monotonic()
        r = await self.svc.maker.make(q["q"])
        return {"d": self.svc.keep(r), "recipe": r, "sharp": await self.svc.gallery.sharpness(r), "ms": round(1000 * (time.monotonic() - t))}

    def _checked(self, r):
        return P.check(r, self.svc.maker.people)

    def _design(self, q):
        """What the page means: d = a suggestion, i = a saved design, recipe = what is in the editor. Returns (recipe, title, number or 0)."""
        if q.get("recipe"):
            return self._checked(q["recipe"]), str(q.get("title") or ""), 0
        if q.get("d"):
            r = self.svc.drafts.get(str(q["d"]))
            if r is None:
                raise web.HTTPNotFound(reason="this suggestion is gone")
            return r, "", 0
        d = self.svc.gallery.get(int(q["i"]))
        return d["recipe"], d["title"], d["id"]

    # ------------------------------------------------------------------ work in the background
    async def do_job(self, q, req):
        return self.svc.jobs.get(q["i"]).row()

    async def do_job_stop(self, q, req):
        self.svc.jobs.stop(q["i"])
        return {"ok": True}

    async def do_mosaic(self, q, req):
        """A mosaic may need many small pictures first, so it is a job. Its result is like the answer of make."""
        if self.svc.sources.rules is None:
            raise ValueError("still loading, please wait a moment")

        async def work(job):
            r = await self.svc.maker.mosaic(q["q"], self.svc.tiles, job)
            return {"d": self.svc.keep(r), "recipe": r, "sharp": []}
        return self.svc.jobs.start("mosaic", work).row()

    # ------------------------------------------------------------------ taste
    async def do_vote(self, q, req):
        """{d, i or recipe, up: like, dislike or nothing}"""
        r, _, _ = self._design(q)
        self.svc.vote(r, q.get("up") if q.get("up") in ("like", "dislike") else None)
        return {"ok": True}

    async def do_taste(self, q, req):
        """What was learned. {off: [kind, key]}: this point does not count any more, or counts again; {forget: true}: everything that was clicked."""
        t = self.svc.taste
        if q.get("off"):
            t.forget(str(q["off"][0]), q["off"][1])
        elif q.get("forget"):
            t.forget()
        self.svc.learn()
        for _ in range(40):                               # mostly it takes less than a second
            if not self.svc.learning or self.svc.learning.done():
                break
            await asyncio.sleep(0.1)
        return await asyncio.to_thread(t.table)

    # ------------------------------------------------------------------ copied styles
    async def do_study(self, q, req):
        """What makes the style of a picture: {pic} or {data: a file as base64}. The file is not kept."""
        if q.get("pic"):
            await self.svc.sources.check([int(q["pic"])])
            im = (await self.svc.media.open(int(q["pic"]), 1600))[0]
        else:
            im = (await asyncio.to_thread(decode, io.BytesIO(base64.b64decode(str(q["data"]).split(",", 1)[-1])), 1600))[0]
        return {"style": await asyncio.to_thread(mimic.study, im)}

    async def do_manner(self, q, req):
        """Keeps or changes a style {i, name, style}, or deletes it {i, gone: true}."""
        m = self.svc.manners
        i = m.remove(q["i"]) if q.get("gone") else m.save(q.get("name"), q["style"], q.get("i"))
        return {"i": i, "manners": m.table()}

    # ------------------------------------------------------------------ sets, stories, things that move
    async def do_groups(self, q, req):
        return {"groups": await asyncio.to_thread(self.svc.gallery.groups, int(q["i"]) if q.get("i") else None)}

    async def do_group(self, q, req):
        """Stores a set or a story {ids, title, kind, play, i}, or takes it apart {i, gone: true}."""
        g = self.svc.gallery
        if q.get("gone"):
            g.ungroup(q["i"])
            return {"ok": True}
        return {"i": g.group(q["ids"], q.get("title") or "", q.get("kind"), q.get("play"), q.get("i"))}

    async def do_motion(self, q, req):
        """The planes of a design for the preview that moves."""
        r, _, _ = self._design(q)
        return await self.svc.films.show(r, side(q.get("w"), 1500, 2200))

    async def do_plane(self, q, req):
        return await self.svc.films.plane(int(q["key"]), int(q["n"]))

    async def do_page(self, q, req):
        """A design as one HTML file that moves, for programs that show live wallpapers."""
        r, title, i = self._design(q)
        data = await self.svc.films.page(r, q, title)
        return web.Response(body=data, content_type="text/html", charset="utf-8", headers={"Content-Disposition": "attachment; filename=cwg-%d.html" % i, "Content-Security-Policy": "sandbox", "Cache-Control": "no-store"})

    async def do_film_make(self, q, req):
        """Starts a film: of one design {d or i, way, k, seconds, short}, or of a story {ids, title, play, short}."""
        if q.get("ids"):
            await self.svc.sources.check({p for i in q["ids"][:200] for p in R.pictures(self.svc.gallery.get(int(i))["recipe"])})
            d = [self.svc.gallery.get(int(i))["recipe"] for i in q["ids"][:200]]
            return self.svc.films.tell(d, dict(q.get("play") or {}, short=q.get("short")), q.get("title") or "").row()
        r, title, _ = self._design(q)
        return self.svc.films.begin(r, q, title).row()

    async def do_films(self, q, req):
        return {"films": await asyncio.to_thread(self.svc.films.table)}

    async def do_film(self, q, req):
        path, name = await self.svc.films.get(int(q["i"]))
        if q.get("poster"):                               # its first picture, small
            if not os.path.exists(path + ".jpg"):
                raise web.HTTPNotFound()
            return web.FileResponse(path + ".jpg", headers={"Content-Type": "image/jpeg", "Cache-Control": "private, max-age=3600"})
        return web.FileResponse(path, headers={"Content-Type": "video/mp4", "Content-Disposition": "%s; filename=%s" % ("inline" if q.get("show") else "attachment", name), "Cache-Control": "no-store"})

    async def do_film_delete(self, q, req):
        self.svc.films.remove(q["ids"])
        return {"ok": True}

    # ------------------------------------------------------------------ wallpaper of the day
    async def do_today(self, q, req):
        """What a screen shows now, small."""
        r, at = await self.svc.daily.today(str(q["screen"]))
        return await self.svc.small("t%s.%s" % (q["screen"], at), r, side(q.get("w")))

    async def do_day(self, q, req):
        """{screen, again: another one} -> its recipe"""
        r, at = await self.svc.daily.today(str(q["screen"]), bool(q.get("again")))
        return {"recipe": r, "at": at}

    # ------------------------------------------------------------------ texts from a language model
    async def do_models(self, q, req):
        """Which models there are at an address that is not saved yet."""
        return {"models": await self.svc.writer.models({"kind": "openai" if q.get("kind") == "openai" else "ollama", "url": q["url"], "via": q.get("via")})}

    async def do_write(self, q, req):
        return self.svc.writer.begin(q).row()

    async def do_ideas(self, q, req):
        return {"ideas": self.svc.writer.ideas(), "jobs": self.svc.jobs.table(("writer",))[-1:]}

    async def do_idea(self, q, req):
        """{take: [{id, text, cat}]} or {drop: [id]}"""
        out = self.svc.writer.take(q["take"]) if q.get("take") else {}
        if q.get("drop"):
            self.svc.writer.drop(q["drop"])
        return dict(out, cats=self.svc.captions.cats())

    async def do_draw(self, q, req):
        """A recipe from the editor as a picture. What the check has changed comes back in the header."""
        r, w = self._checked(q["recipe"]), side(q.get("w"), 900)
        k = min(1.0, w / max(r["w"], r["h"]))
        im = await self.svc.gallery.draw(r, max(16, round(r["w"] * k)), max(16, round(r["h"] * k)))
        data = await asyncio.to_thread(encode, im, "jpeg", 78 if w < 700 else 88)
        return web.Response(body=data, content_type="image/jpeg", headers={"X-Info": json.dumps({"sharp": await self.svc.gallery.sharpness(r), "outline": [x.get("outline") for x in r["layers"]]})})

    async def do_preview(self, q, req):
        r = self.svc.drafts.get(q["d"])
        if r is None:
            raise web.HTTPNotFound(reason="this suggestion is gone")
        return await self.svc.small("d" + q["d"], r, side(q.get("w")))

    async def do_palette(self, q, req):
        """Another color scheme for a design: {scheme, own, pics}"""
        found = []
        pics = [int(i) for i in q.get("pics") or ()][:4]
        if q["scheme"] in C.AUTO and pics:
            await self.svc.sources.check(pics)
            for i in pics:
                found += [(c, s / len(pics)) for c, s in await asyncio.to_thread(C.dominant, await self.svc.media.small(i, 200))]
        return {"palette": C.palette(q["scheme"], random.Random(q.get("seed") or random.random()), found, q.get("own"))}

    # ------------------------------------------------------------------ gallery
    async def do_designs(self, q, req):
        return await asyncio.to_thread(self.svc.gallery.table, q, min(200, int(q.get("n") or 48)), int(q.get("skip") or 0))

    async def do_open(self, q, req):
        d = self.svc.gallery.get(int(q["i"]))
        await self.svc.sources.check(R.pictures(d["recipe"]))
        return dict(d, sharp=await self.svc.gallery.sharpness(d["recipe"]))

    async def do_design(self, q, req):
        d = self.svc.gallery.get(int(q["i"]))
        return await self.svc.small("s%d.%s" % (d["id"], d["changed"]), d["recipe"], side(q.get("w")))

    async def do_save(self, q, req):
        r = self._checked(q["recipe"])
        await self.svc.sources.check(R.pictures(r))
        for pic, who in R.bodies(r):
            self.svc.cuts.mask(pic, who)
        i = self.svc.gallery.save(r, q.get("title") or "", int(q["i"]) if q.get("i") else None)
        if not q.get("i") and not q.get("quiet"):         # quiet: another one of a set that is saved as a whole
            self.svc.vote(r, "heart")
        return {"i": i}

    async def do_change(self, q, req):
        self.svc.gallery.change(int(q["i"]), q.get("title"), q.get("fav"))
        if q.get("fav") is not None:
            self.svc.vote(self.svc.gallery.get(int(q["i"]))["recipe"], "fav" if q["fav"] else "heart")
        return {"ok": True}

    async def do_delete(self, q, req):
        """{ids, undo}: undo = the heart was a mistake, otherwise somebody is only tidying up"""
        for i in q["ids"] if q.get("undo") else ():
            try:
                self.svc.vote(self.svc.gallery.get(int(i))["recipe"], None)
            except ValueError:                            # deleted in another window
                pass
        self.svc.gallery.remove(q["ids"])
        return {"ok": True}

    async def do_add(self, q, req):
        """Adds designs to Stash, one after the other. The answer has the numbers of those that are not there yet."""
        if not self.svc.settings["folder"]:
            raise ValueError("choose a folder in the settings first")
        return {"ids": [i for i in map(int, q["ids"][:100]) if self.svc.gallery.add(i, q.get("format"))]}

    async def do_status(self, q, req):
        return {"designs": {int(i): self.svc.gallery.get(int(i))["stash"] for i in q["ids"][:100]}}

    async def do_folders(self, q, req):
        return {"folders": await self.svc.stash.libraries()}

    async def do_file(self, q, req):
        """A finished picture as a download: i = saved design or d = suggestion."""
        r, title, i = self._design(q)
        if not q.get("show"):
            self.svc.vote(r, "download")
        size = (int(q["w"]), int(q["h"])) if q.get("w") and q.get("h") else None
        if size and abs(size[0] / size[1] / (r["w"] / r["h"]) - 1) > 0.02:
            raise ValueError("another shape needs another design")
        data, name, kind = await self.svc.gallery.file(r, q.get("kind") or self.svc.settings["format"], q.get("quality") or self.svc.settings["quality"], size, int(q["screen"]) if q.get("screen") else None, title, i)
        return web.Response(body=data, content_type=kind, headers={"Content-Disposition": "%s; filename*=UTF-8''%s" % ("inline" if q.get("show") else "attachment", quote(name)), "Cache-Control": "no-store"})

    async def do_zip(self, q, req):
        """Several saved designs in one file."""
        ids = [int(i) for i in q["ids"].split(",")][:100]
        kind = q.get("kind") or self.svc.settings["format"]
        res = web.StreamResponse(headers={"Content-Type": "application/zip", "Content-Disposition": "attachment; filename=cwg.zip", "Cache-Control": "no-store"})
        with tempfile.TemporaryFile(dir=self.svc.cfg.data_dir) as fh:
            with zipfile.ZipFile(fh, "w", zipfile.ZIP_STORED) as z:
                for i in ids:
                    d = self.svc.gallery.get(i)
                    data, name, _ = await self.svc.gallery.file(d["recipe"], kind, self.svc.settings["quality"], title=d["title"], i=i)
                    await asyncio.to_thread(z.writestr, name, data)
            res.content_length = fh.tell()
            fh.seek(0)
            await res.prepare(req)
            while True:
                b = await asyncio.to_thread(fh.read, 1 << 20)
                if not b:
                    break
                await res.write(b)
        await res.write_eof()
        return res

    # ------------------------------------------------------------------ cutouts
    async def do_cuts(self, q, req):
        """The cutouts of a picture; they are made now if there are none yet."""
        pic = int(q["pic"])
        await self.svc.sources.check([pic])
        if q.get("again"):
            await asyncio.to_thread(self.svc.cuts.again, pic)
        cuts = await self.svc.cuts.of(pic, make=q.get("make", True))
        looked = self.svc.store.one("SELECT n, err FROM looked WHERE pic=?", (pic,))
        return {"cuts": cuts, "looked": bool(looked), "error": looked[1] if looked else None}

    async def do_browse(self, q, req):
        out = await asyncio.to_thread(self.svc.cuts.browse, q, min(200, int(q.get("n") or 60)), int(q.get("skip") or 0))
        ok = await self.svc.sources.allowed({c["pic"] for c in out["cuts"]})
        out["cuts"] = [c for c in out["cuts"] if c["pic"] in ok]
        names = dict(self.svc.store.within("SELECT id, name FROM perfs WHERE id IN (%s)", {c["perf"] for c in out["cuts"]}))
        return dict(out, names=names)

    async def do_cut(self, q, req):
        """A cutout with a clear ground."""
        pic, who, n = int(q["pic"]), int(q["who"]), side(q.get("w"), 320, 1600)
        await self.svc.sources.check([pic])
        c, m = self.svc.cuts.get(pic, who), self.svc.cuts.mask(pic, who)
        im, _ = await self.svc.media.open(pic, min(2600, round(n / max(0.05, max(c["box"][2] - c["box"][0], c["box"][3] - c["box"][1])))))
        return await asyncio.to_thread(lambda: encode(cut_out(im, m, c["box"], n), "webp", 86))

    async def do_mask(self, q, req):
        pic = int(q["pic"])
        await self.svc.sources.check([pic])
        out = io.BytesIO()
        self.svc.cuts.mask(pic, int(q["who"])).save(out, "PNG", compress_level=3)
        return out.getvalue()

    async def do_photo(self, q, req):
        pic = int(q["pic"])
        await self.svc.sources.check([pic])
        return await asyncio.to_thread(encode, await self.svc.media.small(pic, side(q.get("w"), K.WORK)), "jpeg", 88)

    async def do_click(self, q, req):
        """What belongs to these clicks: a mask as PNG. {pic, points: [[x, y, 1 or 0]], box}"""
        points = [[float(p[0]), float(p[1]), int(bool(p[2]))] for p in q.get("points") or ()][:60]
        box = [float(v) for v in q["box"]] if q.get("box") else None
        if not points and not box:
            raise ValueError("click on something first")
        return await self.svc.cuts.click(int(q["pic"]), points, box)

    async def do_cut_save(self, q, req):
        """A mask that was painted or clicked. who: the cutout to replace, none for a new one."""
        data = base64.b64decode(str(q["mask"]).split(",", 1)[-1])
        who = await self.svc.cuts.save(int(q["pic"]), int(q["who"]) if q.get("who") is not None else None, data, int(q.get("perf") or 0), q.get("part"))
        return {"who": who, "cuts": self.svc.cuts.list([int(q["pic"])]).get(int(q["pic"]), [])}

    async def do_cut_change(self, q, req):
        """{pic, who, do: back, hide, part or who, perf, part}"""
        pic, who, what = int(q["pic"]), int(q["who"]), q["do"]
        await self.svc.sources.check([pic])
        if what == "back":
            self.svc.cuts.back(pic, who)
        elif what == "hide":
            self.svc.cuts.hide(pic, who)
        elif what == "who":
            self.svc.store.x("UPDATE cuts SET perf=?, rev=rev+1 WHERE pic=? AND who=?", (int(q.get("perf") or 0), pic, who))
        elif what == "part":
            self.svc.cuts.name(pic, who, q.get("part") or "")
        else:
            raise ValueError("unknown: %s" % what)
        return {"cuts": self.svc.cuts.list([pic]).get(pic, [])}

    async def do_collect(self, q, req):
        """The next pictures from which a part can be cut out by hand: {part, q: like a row of "from", skip: [pictures]}"""
        part = self.svc.cuts.named(q["part"])
        if not part:
            raise ValueError("choose a part first")
        got = await asyncio.to_thread(self.svc.cuts.collect, part, q.get("q") or {}, q.get("skip") or ())
        ok = await self.svc.sources.allowed([g["pic"] for g in got])
        return {"pics": [g for g in got if g["pic"] in ok], "n": self.svc.sources.exact().get(part, 0)}

    async def do_ahead(self, q, req):
        """Makes cutouts ahead of time, now: {go, perfs}"""
        if not q.get("go"):
            await self.svc.cuts.halt()
        else:
            perfs = [int(i) for i in q.get("perfs") or ()] or self.svc.night_people()
            if not perfs:
                raise ValueError("choose performers first")
            self.svc.cuts.begin(perfs)
            await asyncio.sleep(0)
        return {"night": self.svc.cuts.night}

    async def do_todo(self, q, req):
        """How many pictures of these performers have no cutout yet."""
        perfs = [int(i) for i in q.get("perfs") or ()] or self.svc.night_people()
        n = len(await asyncio.to_thread(self.svc.cuts.todo, perfs))
        return {"n": n, "people": len(perfs), "seconds": round(n * (self.svc.cuts.speed or 3))}

    # ------------------------------------------------------------------ captions
    async def do_captions(self, q, req):
        c = self.svc.captions
        return dict(c.table(q, min(300, int(q.get("n") or 60)), int(q.get("skip") or 0)), cats=c.cats(), tags=c.tags())

    async def do_caption_add(self, q, req):
        rows = q["rows"] if q.get("rows") else parse(q["data"], q.get("name") or "", q.get("cat") or "own")
        if not rows:
            raise ValueError("there is no text in it")
        if q.get("look"):                                 # only show what would be imported
            return {"n": len(rows), "rows": rows[:30]}
        out = self.svc.captions.add(rows, q.get("name"))
        if len(rows) == 1 and out["refused"]:
            raise ValueError("this text is empty, too long, or about minors")
        return dict(out, cats=self.svc.captions.cats())

    async def do_caption_change(self, q, req):
        self.svc.captions.change(int(q["i"]), q.get("text"), q.get("cat"), q.get("tags"), q.get("fav"))
        return {"ok": True, "cats": self.svc.captions.cats()}

    async def do_caption_delete(self, q, req):
        self.svc.captions.remove(q["ids"])
        return {"ok": True, "cats": self.svc.captions.cats()}

    async def do_caption_export(self, q, req):
        return {"text": self.svc.captions.export(q, q.get("kind") or "json")}

    async def do_caption_pick(self, q, req):
        """One text at random, with its placeholders filled in."""
        c = self.svc.captions.pick(q, random.Random())
        if c is None:
            raise Empty("text", "there is no text for this choice yet")
        return dict(c, text=fill(c["text"], random.Random(), self.svc.settings["you"]))

    async def do_samples(self, q, req):
        return {"added": self.svc.captions.samples(str(q.get("lang") or "en")), "cats": self.svc.captions.cats()}

    async def do_cat(self, q, req):
        """{name} creates a category; {key, name, style, gone} changes one."""
        c = self.svc.captions
        if q.get("key"):
            c.cat_set(str(q["key"]), q.get("name"), q.get("style"), q.get("gone"))
        else:
            c.cat(q["name"])
        return {"cats": c.cats()}
