"""aiohttp server: transparent proxy in front of Stash + censored media + plugin API."""

import asyncio
import ipaddress
import logging
import os
import re
import signal
import time
import uuid

import aiohttp
from aiohttp import web

from . import presets as P
from .config import read_version
from .engine import is_placeholder
from .stash import StashError

log = logging.getLogger("beta-safe")

SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"   # like Stash itself
COOKIE = "beta_safe"
REVEAL_COOKIE = "beta_safe_reveal"
API = "/beta-safe-api/"

HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
              "trailers", "transfer-encoding", "upgrade"}

R_IMAGE = re.compile(r"^/image/([^/]+)/(thumbnail|image|preview)$")
R_SCENE_SHOT = re.compile(r"^/scene/(\d+)/screenshot$")
R_SCENE_PREVIEW = re.compile(r"^/scene/(\d+)/(preview|webp)$")
R_SCENE_SPRITE = re.compile(r"^/scene/(?:\d+/vtt/sprite|[^/]+_sprite\.jpg)$")
R_SCENE_STREAM = re.compile(r"^/scene/(\d+)/stream(?:\.[A-Za-z0-9]+)?(?:/.*)?$")
R_MARKER = re.compile(r"^/scene/(\d+)/scene_marker/(\d+)/(stream|preview|screenshot)$")
R_PERFORMER = re.compile(r"^/performer/(\d+)/image$")
R_GALLERY_COVER = re.compile(r"^/gallery/(\d+)/cover$")
R_GALLERY_PREVIEW = re.compile(r"^/gallery/(\d+)/preview/(\d+)$")
R_GROUP = re.compile(r"^/group/(\d+)/(frontimage|backimage)$")
MEDIA = (R_IMAGE, R_SCENE_SHOT, R_SCENE_PREVIEW, R_SCENE_SPRITE, R_SCENE_STREAM, R_MARKER,
         R_PERFORMER, R_GALLERY_COVER, R_GALLERY_PREVIEW, R_GROUP)


def is_media(path):
    return any(r.match(path) for r in MEDIA)


def censor_on(request):
    return request.cookies.get(COOKIE) == "1"


def revealed(request, scene_id):
    return scene_id in (request.cookies.get(REVEAL_COOKIE) or "").split(".")


class Server:
    def __init__(self, config, db, stash, engine, game=None):
        self.config = config
        self.db = db
        self.stash = stash
        self.engine = engine
        self.game = game
        self.version = read_version()
        self.started = time.time()
        self._cache_size = (0.0, 0)

    def app(self):
        app = web.Application(client_max_size=0, middlewares=[self.guard])
        app.router.add_route("*", "/{tail:.*}", self.dispatch)
        app.on_startup.append(self._on_startup)
        app.on_cleanup.append(self._on_cleanup)
        return app

    async def _on_startup(self, _app):
        await self.stash.open()
        await self.engine.start()
        self._watch = asyncio.get_running_loop().create_task(self._watch_update())

    async def _on_cleanup(self, _app):
        self._watch.cancel()
        await self.engine.stop()
        await self.stash.close()

    async def _watch_update(self):
        """Restart (systemd brings us back) when the plugin was updated on disk."""
        while True:
            await asyncio.sleep(20)
            disk = read_version()
            if disk != self.version and disk != "0":
                log.info("plugin updated %s -> %s, restarting helper", self.version, disk)
                os.kill(os.getpid(), signal.SIGTERM)
                return

    # --------------------------------------------------------------- guard
    @web.middleware
    async def guard(self, request, handler):
        """Stash refuses unauthenticated internet access when no login is set.
        Behind this proxy every request looks local, so repeat that check here."""
        try:
            remote = ipaddress.ip_address((request.remote or "127.0.0.1").split("%")[0])
            public = not (remote.is_private or remote.is_loopback or remote.is_link_local)
        except ValueError:
            public = True
        if public and await self.stash.login_disabled():
            return web.Response(status=403, text="Beta Safe: Stash has no login configured - "
                                                 "access from public addresses is refused.")
        return await handler(request)

    # ------------------------------------------------------------ dispatch
    async def dispatch(self, request):
        path = request.path
        if path.startswith(API):
            return await self.api(request, path[len(API):])
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self.proxy_ws(request)
        media = is_media(path)
        if media and censor_on(request) and request.method in ("GET", "HEAD") \
                and request.query.get("default") != "true":
            if await self.stash.authorized(request):
                try:
                    resp = await self.media(request, path)
                except StashError as exc:
                    log.info("media %s: %s", path, exc)
                    resp = web.Response(status=404, text="not found")
                if resp is not None:
                    return resp
        return await self.proxy(request, media=media)

    # --------------------------------------------------------------- media
    async def media(self, request, path):
        """Censored answer for a media route, or None to pass the original through."""
        s = self.db.settings()
        eng = self.engine

        m = R_IMAGE.match(path)
        if m:
            ident, what = m.groups()
            if not ident.isdigit():          # checksum URLs: never seen in the UI, just obscure
                return self._img(await eng.obscured_url(request.path_qs))
            if what == "preview" and s["preview_uncensored"]:
                return None
            return await self._censored(request, "image", int(ident), full=(what == "image"))

        m = R_SCENE_SHOT.match(path)
        if m:
            return await self._censored(request, "scene", int(m.group(1)))

        m = R_SCENE_PREVIEW.match(path)
        if m:
            return None if s["preview_video_uncensored"] else web.Response(status=204, headers=_nocache())

        if R_SCENE_SPRITE.match(path):
            return None if s["preview_video_uncensored"] else self._img(await eng.obscured_url(request.path_qs))

        m = R_SCENE_STREAM.match(path)
        if m:
            if not s["block_streams"] or revealed(request, m.group(1)):
                return None
            return web.Response(status=403, headers=_nocache(),
                                text="Beta Safe: video is hidden - click 'Reveal video' on the scene page.")

        m = R_MARKER.match(path)
        if m:
            scene_id, _marker, what = m.groups()
            if what == "screenshot":
                return self._img(await eng.obscured_url(request.path_qs))
            if what == "stream" and (not s["block_streams"] or revealed(request, scene_id)):
                return None
            if what == "preview" and s["preview_video_uncensored"]:
                return None
            return web.Response(status=204, headers=_nocache())

        m = R_PERFORMER.match(path)
        if m:
            return await self._censored(request, "performer", int(m.group(1))) if s["censor_performers"] else None

        m = R_GALLERY_COVER.match(path)
        if m:
            return await self._censored(request, "gallery", int(m.group(1))) if s["censor_galleries"] else None

        m = R_GALLERY_PREVIEW.match(path)
        if m:
            return self._img(await eng.obscured_url(request.path_qs)) if s["censor_galleries"] else None

        m = R_GROUP.match(path)
        if m:
            if not s["censor_groups"]:
                return None
            kind = "group_front" if m.group(2) == "frontimage" else "group_back"
            return await self._censored(request, kind, int(m.group(1)))
        return None

    async def _censored(self, request, kind, mid, full=False):
        result, key = await self.engine.censored(kind, mid, full=full)
        if isinstance(result, (bytes, bytearray)):
            return self._img(result)
        etag = '"bs-%s"' % key
        headers = {"Cache-Control": "private, no-cache", "ETag": etag, "X-Beta-Safe": "censored"}
        if request.headers.get("If-None-Match") == etag:
            return web.Response(status=304, headers=headers)
        return web.FileResponse(result, headers=dict(headers, **{"Content-Type": "image/jpeg"}))

    @staticmethod
    def _img(data):
        if not data:
            return web.Response(status=204, headers=_nocache())
        if is_placeholder("", data):         # Stash's silhouette for "no picture"
            return web.Response(body=data, content_type="image/svg+xml",
                                headers=dict(_nocache(), **{"X-Beta-Safe": "placeholder",
                                                            "Content-Security-Policy": SVG_CSP}))
        return web.Response(body=data, content_type="image/jpeg",
                            headers=dict(_nocache(), **{"X-Beta-Safe": "obscured"}))

    # --------------------------------------------------------------- proxy
    async def proxy(self, request, media=False):
        url = self.stash.base + request.raw_path
        headers = [(k, v) for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP]
        data = request.content if request.body_exists else None
        try:
            upstream = await self.stash.session.request(
                request.method, url, headers=headers, data=data, allow_redirects=False)
        except aiohttp.ClientError as exc:
            return web.Response(status=502, text="Beta Safe: Stash not reachable at %s (%s)" % (self.stash.base, exc))
        try:
            out = web.StreamResponse(status=upstream.status, reason=upstream.reason)
            for k, v in upstream.headers.items():
                if k.lower() not in HOP_BY_HOP:
                    out.headers.add(k, v)
            if media:
                # make the browser revalidate, so toggling Beta Safe never shows a cached original
                out.headers["Cache-Control"] = "private, no-cache"
                out.headers.popall("Expires", None)
            await out.prepare(request)
            if request.method != "HEAD":
                async for chunk in upstream.content.iter_chunked(1 << 16):
                    await out.write(chunk)
            await out.write_eof()
            return out
        except (ConnectionResetError, asyncio.CancelledError, aiohttp.ClientPayloadError):
            raise
        finally:
            upstream.release()

    async def proxy_ws(self, request):
        protocols = [p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]
        headers = {k: request.headers[k] for k in ("Cookie", "Origin", "ApiKey", "User-Agent", "Authorization")
                   if k in request.headers}
        headers["Host"] = request.host
        url = self.stash.base.replace("http", "ws", 1) + request.raw_path
        try:
            client = await self.stash.session.ws_connect(url, protocols=protocols, headers=headers,
                                                         max_msg_size=0, autoping=True)
        except aiohttp.ClientError as exc:
            return web.Response(status=502, text="websocket upstream failed: %s" % exc)
        server = web.WebSocketResponse(protocols=[client.protocol] if client.protocol else (), max_msg_size=0)
        await server.prepare(request)

        async def pump(src, dst):
            async for msg in src:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await dst.send_str(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await dst.send_bytes(msg.data)
                else:
                    break

        tasks = [asyncio.ensure_future(pump(server, client)), asyncio.ensure_future(pump(client, server))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await client.close()
            await server.close()
        return server

    # ----------------------------------------------------------------- api
    async def api(self, request, route):
        if not await self.stash.authorized(request):
            return web.json_response({"error": "not logged in to Stash"}, status=401)
        try:
            return await self._api(request, route)
        except (ValueError, KeyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except StashError as exc:
            return web.json_response({"error": str(exc)}, status=502)

    async def _api(self, request, route):
        method = request.method
        if route == "status":
            return web.json_response(await self.status())
        if route == "settings" and method == "POST":
            self.db.set_settings(await request.json())
            await self.engine.apply_settings()
            return web.json_response(self.db.settings())
        if route == "presets" and method == "GET":
            return web.json_response({"presets": self.db.presets(), "labels": P.LABELS})
        if route == "presets" and method == "POST":
            body = await request.json()
            pid = body.get("id") or _new_id(body.get("name"))
            old = self.db.preset(pid)
            preset = self.db.save_preset(pid, body)
            if old and old["hash"] != preset["hash"]:
                await self.engine.delete_preset_files(old["hash"])
            if body.get("activate"):
                self.db.set_settings({"active_preset": pid})
            return web.json_response(preset)
        if route.startswith("presets/") and method == "DELETE":
            pid = route.split("/", 1)[1]
            if len(self.db.preset_ids()) <= 1:
                raise ValueError("the last preset cannot be deleted")
            old = self.db.preset(pid)
            self.db.delete_preset(pid)
            if old:
                await self.engine.delete_preset_files(old["hash"])
            return web.json_response({"deleted": pid, "settings": self.db.settings()})
        if route == "preview" and method == "POST":
            body = await request.json()
            preset = P.clean_preset(body.get("preset") or {})
            data = await self.engine.preview(body.get("kind", "image"), int(body["id"]), preset)
            return web.Response(body=data, content_type="image/jpeg", headers=_nocache())
        if route.startswith("jobs/") and method == "POST":
            parts = route.split("/")
            if len(parts) == 3 and parts[2] == "ping":
                job = self.engine.ping(parts[1])
                return web.json_response({"job": _job_public(job)})
            body = await request.json() if request.body_exists else {}
            return web.json_response(await self.engine.run_job(parts[1], body if isinstance(body, dict) else {}))
        if route.startswith("game/") and self.game is not None:
            return await self._game(request, route[5:])
        if route == "restart" and method == "POST":
            asyncio.get_running_loop().call_later(0.5, os.kill, os.getpid(), signal.SIGTERM)
            return web.json_response({"restarting": True})
        return web.json_response({"error": "unknown endpoint"}, status=404)

    async def status(self):
        now = time.time()
        if now - self._cache_size[0] > 120:
            self._cache_size = (now, await asyncio.to_thread(self.engine.cache_size))
        settings = self.db.settings()
        return {
            "version": self.version,
            "disk_version": read_version(),
            "uptime": int(now - self.started),
            "model": self.engine.model_name,
            "model_error": self.engine.model_error,
            "workers": self.engine.workers,
            "paused": self.engine._paused(settings),
            "counts": self.db.counts(),
            "running": len(self.engine.bg_running),
            "jobs": {k: _job_public(v) for k, v in self.engine.jobs.items()},
            "backlog": self.db.backlog_count(self.engine.kinds(settings), self.engine.model_name),
            "rate": {"items": self.engine.rate[0], "seconds": round(self.engine.rate[1], 1)},
            "quiz": self.game.index.ready_counts() if self.game is not None else None,
            "last_poll": self.engine.last_poll,
            "errors": self.db.recent_errors(),
            "cache_bytes": self._cache_size[1],
            "stash_url": self.stash.base,
            "api_key": bool(self.config.api_key),
            "settings": settings,
        }


    # ------------------------------------------------------------ body quiz
    async def _game(self, request, route):
        g = self.game
        method = request.method
        q = request.query
        parts = route.split("/")
        head = parts[0]

        async def body():
            if not request.body_exists:
                return {}
            data = await request.json()
            return data if isinstance(data, dict) else {}

        def jpeg(data):
            if not data:
                return web.Response(status=404, text="no picture", headers=_nocache())
            return web.Response(body=data, content_type="image/jpeg", headers=_nocache())

        if head == "meta":
            return web.json_response(await asyncio.to_thread(g.meta))
        if head == "presets":
            if method == "GET":
                return web.json_response({"presets": g.presets()})
            if method == "POST":
                return web.json_response(g.save_preset(await body()))
            if method == "DELETE" and len(parts) == 2:
                g.delete_preset(parts[1])
                return web.json_response({"deleted": parts[1]})
        if head == "pool-info" and method == "POST":
            return web.json_response(await asyncio.to_thread(g.pool_info, await body()))
        if head == "players":
            if method == "GET":
                return web.json_response({"players": g.players()})
            if method == "POST" and len(parts) == 1:
                return web.json_response(g.add_player((await body()).get("name")))
            if method == "POST" and len(parts) == 2:
                g.rename_player(int(parts[1]), (await body()).get("name"))
                return web.json_response({"players": g.players()})
            if method == "DELETE" and len(parts) == 2:
                g.delete_player(int(parts[1]))
                return web.json_response({"players": g.players()})
        if head == "performers":
            return web.json_response({"performers": g.search_performers(q.get("q", ""))})
        if head == "tags":
            return web.json_response({"tags": await self.stash.find_tags(q.get("q", ""), of=q.get("of", "images"))})
        if head == "start" and method == "POST":
            return web.json_response(await g.start(await body()))
        if head == "s" and len(parts) == 3:
            sid, action = parts[1], parts[2]
            if action == "next":
                rnd = await g.next_round(sid)
                sess = g.sessions.get(sid)
                return web.json_response({"round": rnd, "state": sess.state() if sess else None,
                                          "summary": sess.summary if sess else None})
            if action == "answer" and method == "POST":
                return web.json_response(await g.answer(sid, await body()))
            if action == "hint" and method == "POST":
                return web.json_response(await g.hint(sid))
            if action == "end" and method == "POST":
                summary = await g.end(sid)
                return web.json_response({"summary": summary, "state": g.sessions[sid].state()})
            if action == "names":
                return web.json_response({"names": g.names(sid, q.get("q", ""))})
            if action == "clip":
                data = await g.clip(sid)
                if not data:
                    return web.Response(status=404, text="no clip", headers=_nocache())
                return web.Response(body=data, content_type="video/mp4", headers=_nocache())
        if head == "img" and len(parts) == 2:
            return jpeg(await g.image(parts[1], int(q.get("zoom", "0") or 0)))
        if head == "reveal" and len(parts) == 2:
            return jpeg(await g.reveal(parts[1]))
        if head == "fav" and len(parts) == 2 and method == "POST":
            return web.json_response(await g.favorite(parts[1]))
        if head == "stats" and len(parts) == 2:
            return web.json_response(await asyncio.to_thread(g.stats, int(parts[1])))
        if head == "leaderboard" and len(parts) == 2:
            return web.json_response(await asyncio.to_thread(g.leaderboard, parts[1]))
        if head == "stickers":
            if method == "GET":
                return web.json_response({"stickers": g.stickers()})
            if method == "POST":
                which = q.get("set", "both")
                saved = []
                reader = await request.multipart()
                while True:
                    part = await reader.next()
                    if part is None:
                        break
                    if not part.filename:
                        continue
                    # part.read() honours client_max_size, which is 0 here (unlimited for the
                    # proxy) and newer aiohttp treats 0 literally: read chunks, cap at 4 MB.
                    data = bytearray()
                    while True:
                        chunk = await part.read_chunk()
                        if not chunk:
                            break
                        data.extend(chunk)
                        if len(data) > 4 * 1024 * 1024:
                            return web.json_response({"error": "sticker too big (max 4 MB)"}, status=413)
                    saved.append(await g.add_sticker(which, part.filename, bytes(data)))
                return web.json_response({"saved": saved, "stickers": g.stickers()})
            if method == "DELETE" and len(parts) == 3:
                g.delete_sticker(parts[1], parts[2])
                return web.json_response({"stickers": g.stickers()})
        if head == "sticker" and len(parts) == 3:
            path = g.sticker_path(parts[1], parts[2])
            if not os.path.exists(path):
                return web.Response(status=404)
            return web.FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})
        st = g.story
        if head == "stories" and st is not None:
            if method == "GET" and len(parts) == 1:
                return web.json_response({"stories": await asyncio.to_thread(st.list)})
            if method == "GET" and len(parts) == 2:
                return web.json_response(st.get(int(parts[1])))
            if method == "POST" and len(parts) == 1:
                return web.json_response(st.save(await body()))
            if method == "POST" and parts[1] == "import":
                return web.json_response(await st.import_folders())
            if method == "POST" and parts[1] == "generate":
                b = await body()
                return web.json_response(await st.generate(
                    b.get("performer_id"), int(b.get("up") or 5), int(b.get("down") or 3),
                    b.get("clothed_tag_id") or None))
            if method == "DELETE" and len(parts) == 2:
                st.delete(int(parts[1]))
                return web.json_response({"deleted": int(parts[1])})
        if head == "story-media" and st is not None:
            return web.json_response(await self.stash.performer_media(
                int(q.get("performer_id", "0")), q.get("kind", "image"), int(q.get("page", "1"))))
        if head == "story-img" and len(parts) == 2 and st is not None:
            return jpeg(await st.image(parts[1]))
        return web.json_response({"error": "unknown endpoint"}, status=404)


def _job_public(job):
    if not job:
        return None
    return {k: v for k, v in job.items() if k not in ("cancel",)}


def _nocache():
    return {"Cache-Control": "no-store"}


def _new_id(name):
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "preset").lower()).strip("-")[:24] or "preset"
    return "%s-%s" % (slug, uuid.uuid4().hex[:6])
