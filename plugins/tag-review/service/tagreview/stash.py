"""Access to Stash: GraphQL, login checks, reading the library, writing tags."""

import asyncio
import json
import ssl
import time
from collections import defaultdict

import aiohttp

IMG = ("id created_at updated_at o_counter tags { id } performers { id } visual_files { __typename "
       "... on ImageFile { path width height } ... on VideoFile { path width height duration } }")
SCN = "id created_at updated_at play_count o_counter tags { id } performers { id } files { path width height duration }"
KIND = (   # query, filter argument, filter type, field, fields, bulk mutation, its input
    ("findImages", "image_filter", "ImageFilterType", "images", IMG, "bulkImageUpdate", "BulkImageUpdateInput"),
    ("findScenes", "scene_filter", "SceneFilterType", "scenes", SCN, "bulkSceneUpdate", "BulkSceneUpdateInput"),
)


PART = 100                       # items per change: with a slow plugin that is already half a minute


class StashError(Exception):
    pass


class Stash:
    def __init__(self, cfg):
        self.cfg, self.base, self.http = cfg, cfg.stash_url, None
        self._auth, self._open = {}, (0.0, None)

    async def open(self):
        ctx = False
        if self.base.startswith("https"):
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        self.http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=16, ssl=ctx), cookie_jar=aiohttp.DummyCookieJar(),
                                          timeout=aiohttp.ClientTimeout(total=600, connect=10), headers={"User-Agent": "tag-review"})

    async def close(self):
        if self.http:
            await self.http.close()

    async def gql(self, query, variables=None, retry=True):
        h = {"ApiKey": self.cfg.api_key} if self.cfg.api_key else {}
        try:
            async with self.http.post(self.base + "/graphql", headers=h, allow_redirects=False,
                                      json={"query": query, "variables": variables or {}}) as r:
                if r.status in (301, 302, 303, 307, 401) and retry:
                    self.cfg.reload_api_key()
                    return await self.gql(query, variables, False)
                if r.status != 200:
                    text = (await r.text())[:300]
                    raise StashError("Stash answered HTTP %d%s" % (r.status, " (no API key? Settings > Security)" if r.status in (302, 401) else ": " + text))
                data = json.loads(await r.read())
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise StashError("Stash does not answer: %s" % (exc or type(exc).__name__)) from exc
        if data.get("errors"):
            raise StashError("; ".join(e.get("message", "?") for e in data["errors"]))
        return data.get("data") or {}

    # ----------------------------------------------------------------- login
    async def authorized(self, req):
        """Is this browser logged in to Stash? (cached for a minute)"""
        session, key = req.cookies.get("session", ""), req.headers.get("ApiKey", "")
        if not session and not key:
            return await self.login_disabled()
        now, hit = time.monotonic(), self._auth.get((session, key))
        if hit and hit[0] > now:
            return hit[1]
        h = {"Cookie": "session=" + session} if session else {}
        if key:
            h["ApiKey"] = key
        ok = await self._probe(h)
        if len(self._auth) > 1000:
            self._auth.clear()
        self._auth[(session, key)] = (now + (60 if ok else 3), ok)
        return ok

    async def login_disabled(self):
        """True while Stash needs no login at all. Checked again every 10 s: a login can be set any time."""
        now = time.monotonic()
        if self._open[1] is None or self._open[0] <= now:
            self._open = (now + 10, await self._probe({}))
        return self._open[1]

    async def _probe(self, headers):
        try:
            async with self.http.post(self.base + "/graphql", headers=headers, allow_redirects=False,
                                      json={"query": "{ version { version } }"}) as r:
                await r.read()
                return r.status == 200
        except (aiohttp.ClientError, TimeoutError):
            return False

    # ---------------------------------------------------------------- reading
    async def pages(self, kind, since=None, size=1000):
        """Items by time of change, page by page."""
        fn, arg, ftype, field, fields = KIND[kind][:5]
        q = "query($f: FindFilterType, $c: %s) { %s(filter: $f, %s: $c) { count %s { %s } } }" % (ftype, fn, arg, field, fields)
        c, page = ({"updated_at": {"value": since, "modifier": "GREATER_THAN"}} if since else {}), 1
        while True:
            d = (await self.gql(q, {"f": {"page": page, "per_page": size, "sort": "updated_at", "direction": "ASC"}, "c": c}))[fn]
            yield d["count"], [self._item(kind, x) for x in d[field]]
            if len(d[field]) < size:
                return
            page += 1

    @staticmethod
    def _item(kind, x):
        f = ((x.get("visual_files") if kind == 0 else x.get("files")) or [{}])[0] or {}
        path = f.get("path") or ""
        return {"kind": kind, "id": int(x["id"]), "path": path, "folder": path.replace("\\", "/").rpartition("/")[0],
                "w": f.get("width") or 0, "h": f.get("height") or 0, "dur": f.get("duration") or 0,
                "created": x.get("created_at") or "", "updated": x.get("updated_at") or "",
                "views": (x.get("play_count") or 0) + (x.get("o_counter") or 0),
                "tags": [int(t["id"]) for t in x.get("tags") or []], "perfs": [int(p["id"]) for p in x.get("performers") or []]}

    async def ids(self, kind, criteria=None, text=None, size=10000):
        """Ids of everything that matches. In pages, three at a time: Stash's own effort grows with the square of what is
        asked at once (177,000 pictures: 9 s in one go, 1.7 s like this)."""
        fn, arg, ftype, field = KIND[kind][:4]
        gate = asyncio.Semaphore(3)

        async def page(n, extra=""):
            async with gate:
                f = {"per_page": -1} if n == 0 else {"page": n, "per_page": size, "sort": "id", "direction": "ASC"}
                d = await self.gql("query($c: %s, $f: FindFilterType) { %s(filter: $f, %s: $c) { %s %s { id } } }" % (ftype, fn, arg, extra, field),
                                   {"c": criteria or {}, "f": dict(f, q=text) if text else f})
                return d[fn].get("count"), {int(x["id"]) for x in d[fn][field]}
        for _ in range(2):
            count, out = await page(1, "count")
            for _, more in await asyncio.gather(*(page(n) for n in range(2, (count - 1) // size + 2))):
                out |= more
            if len(out) == count:
                return out
        return (await page(0))[1]                       # something is added or deleted all the time: then all at once

    async def ordered(self, kind, criteria=None, text=None, sort=None, direction=None, size=60000):
        """The same as a list in Stash's own order. Stash sorts everything again for every page, so these are big ones
        (237,000 pictures by path: 23 s in pages of 10,000, 8 s like this)."""
        fn, arg, ftype, field = KIND[kind][:4]
        gate = asyncio.Semaphore(3)

        async def page(n, extra="", size=size):
            async with gate:
                f = {k: v for k, v in (("page", n), ("per_page", size), ("q", text), ("sort", sort), ("direction", direction)) if v is not None}
                d = await self.gql("query($c: %s, $f: FindFilterType) { %s(filter: $f, %s: $c) { %s %s { id } } }" % (ftype, fn, arg, extra, field), {"c": criteria or {}, "f": f})
                return d[fn].get("count"), [int(x["id"]) for x in d[fn][field]]
        count, out = await page(1, "count")
        for _, more in await asyncio.gather(*(page(n) for n in range(2, (count - 1) // size + 2))):
            out += more
        if len(out) == count and len(set(out)) == count:
            return out
        return (await page(1, size=-1))[1]              # something was added or deleted in between: then all at once

    async def count(self, kind):
        fn = KIND[kind][0]
        return (await self.gql("{ %s(filter: {per_page: 1}) { count } }" % fn))[fn]["count"]

    async def by_ids(self, kind, ids):
        fn, _, _, field, fields = KIND[kind][:5]
        d = await self.gql("query($i: [ID!]) { %s(ids: $i, filter: {per_page: -1}) { %s { %s } } }" % (fn, field, fields), {"i": [str(x) for x in ids]})
        return [self._item(kind, x) for x in d[fn][field]]

    async def with_tags(self, kind, tag_ids):
        """Items with one of these tags, directly or through a gallery."""
        c = {"value": [str(t) for t in tag_ids], "modifier": "INCLUDES", "depth": -1}
        return await self.ids(kind, {"tags": c}) | await self.ids(kind, {"galleries_filter": {"tags": c}})

    async def tags(self):
        d = await self.gql("{ findTags(filter: {per_page: -1}) { tags { id name aliases image_count scene_count } } }")
        return [(int(t["id"]), t["name"], t.get("aliases") or [], (t.get("image_count") or 0) + (t.get("scene_count") or 0)) for t in d["findTags"]["tags"]]

    async def performers(self):
        d = await self.gql("{ findPerformers(filter: {per_page: -1}) { performers { id name disambiguation alias_list gender image_path "
                           "image_count scene_count } } }")
        out = []
        for p in d["findPerformers"]["performers"]:
            img = self._img(p.get("image_path"))
            name = p["name"] + (" (%s)" % p["disambiguation"] if p.get("disambiguation") else "")
            out.append((int(p["id"]), name, p.get("alias_list") or [], p.get("gender") or "", img, (p.get("image_count") or 0) + (p.get("scene_count") or 0)))
        return out

    async def current(self, kind, ids):
        """What the items have right now: {id: (tags, performers, details)}. Deleted ones are missing."""
        fn, _, _, field = KIND[kind][:4]
        out = {}
        parts = [ids[i:i + 500] for i in range(0, len(ids), 500)]
        while parts:
            part = parts.pop()
            try:
                d = await self.gql("query($i: [ID!]) { %s(ids: $i, filter: {per_page: -1}) { %s { id details tags { id } performers { id } } } }" % (fn, field),
                                   {"i": [str(x) for x in part]})
            except StashError as exc:                                  # one deleted item, and Stash gives none of them: look for it by halves
                if "not found" not in str(exc):
                    raise
                if len(part) > 1:
                    parts += [part[:len(part) // 2], part[len(part) // 2:]]
                continue
            for x in d[fn][field]:
                out[int(x["id"])] = ({int(t["id"]) for t in x["tags"]}, {int(p["id"]) for p in x["performers"]}, x.get("details") or "")
        return out

    # ---------------------------------------------------------------- writing
    async def change(self, changes, mode, tell=None, texts=None):
        """changes: [{kind, field: tag_ids or performer_ids, value, ids}]; mode: ADD or REMOVE; texts: {(kind, id): new details}.
        Everything for one item goes into one change, because some plugins start a program every time an item changes."""
        per, groups, texts = defaultdict(set), defaultdict(list), texts or {}
        for c in changes:
            for i in c["ids"]:
                per[(c["kind"], i)].add((c["field"], c["value"]))
        for key in per.keys() | texts.keys():
            groups[(key[0], frozenset(per.get(key, ())), texts.get(key))].append(key[1])
        for (kind, what, text), ids in groups.items():
            m, inp = KIND[kind][5:7]
            new = {f: {"ids": [str(v) for g, v in sorted(what) if g == f], "mode": mode} for f in {g for g, _ in what}}
            if text is not None:
                new["details"] = text
            for a in range(0, len(ids), PART):
                part = ids[a:a + PART]
                await self.gql("mutation($i: %s!) { %s(input: $i) { id } }" % (inp, m), {"i": dict(new, ids=[str(x) for x in part])})
                if tell:
                    tell(len(part))

    async def destroy(self, kind, i):
        """Delete a picture or scene for good, with its file. Files inside zip archives stay there."""
        m, inp = (("imageDestroy", "ImageDestroyInput"), ("sceneDestroy", "SceneDestroyInput"))[kind]
        await self.gql("mutation($i: %s!) { %s(input: $i) }" % (inp, m), {"i": {"id": str(i), "delete_file": True, "delete_generated": True}})

    async def details(self, kind, texts):
        m, inp = (("imagesUpdate", "ImageUpdateInput"), ("scenesUpdate", "SceneUpdateInput"))[kind]
        lst = [{"id": str(i), "details": t} for i, t in texts.items()]
        for i in range(0, len(lst), PART):
            await self.gql("mutation($i: [%s!]!) { %s(input: $i) { id } }" % (inp, m), {"i": lst[i:i + PART]})

    # ------------------------------------------------- markers, galleries, performers
    async def markers(self, scenes):
        """The markers of these scenes: {scene: [{id, title, start, end, tag, name}]}."""
        d = await self.gql("query($i: [ID!]) { findScenes(ids: $i, filter: {per_page: -1}) { scenes { id scene_markers { id title seconds end_seconds primary_tag { id name } } } } }",
                           {"i": [str(i) for i in scenes]})
        return {int(s["id"]): [{"id": int(m["id"]), "title": m["title"], "start": m["seconds"], "end": m.get("end_seconds"), "tag": int(m["primary_tag"]["id"]), "name": m["primary_tag"]["name"]}
                               for m in s["scene_markers"]] for s in d["findScenes"]["scenes"]}

    async def marker_add(self, scene, tag, start, end=None):
        """No title: Stash then shows the name of the tag."""
        i = dict({"title": "", "seconds": start, "scene_id": str(scene), "primary_tag_id": str(tag)}, **({} if end is None else {"end_seconds": end}))
        return int((await self.gql("mutation($i: SceneMarkerCreateInput!) { sceneMarkerCreate(input: $i) { id } }", {"i": i}))["sceneMarkerCreate"]["id"])

    async def marker_del(self, ids):
        await self.gql("mutation($i: [ID!]!) { sceneMarkersDestroy(ids: $i) }", {"i": [str(i) for i in ids]})

    async def galleries(self):
        """Galleries that pictures can be added to: not those made from a folder or a zip file."""
        d = await self.gql("{ findGalleries(filter: {per_page: -1}) { galleries { id title image_count folder { id } files { id } } } }")
        return [{"id": int(g["id"]), "title": g["title"] or "#" + g["id"], "count": g["image_count"]} for g in d["findGalleries"]["galleries"] if not g["folder"] and not g["files"]]

    async def galleries_of(self, ids):
        """The own galleries these pictures are in: {id: [{id, title}]}."""
        d = await self.gql("query($i: [ID!]) { findImages(ids: $i, filter: {per_page: -1}) { images { id galleries { id title folder { id } files { id } } } } }", {"i": [str(x) for x in ids]})
        return {int(x["id"]): [{"id": int(g["id"]), "title": g["title"] or "#" + g["id"]} for g in x["galleries"] if not g["folder"] and not g["files"]] for x in d["findImages"]["images"]}

    async def gallery(self, gid):
        g = (await self.gql("query($i: ID!) { findGallery(id: $i) { title image_count } }", {"i": str(gid)}))["findGallery"]
        return g and {"title": g["title"], "count": g["image_count"]}

    async def gallery_add(self, title, perfs=(), tags=()):
        i = {"title": title, "performer_ids": [str(p) for p in perfs], "tag_ids": [str(t) for t in tags]}
        return int((await self.gql("mutation($i: GalleryCreateInput!) { galleryCreate(input: $i) { id } }", {"i": i}))["galleryCreate"]["id"])

    async def gallery_images(self, gid, ids, add):
        m, inp = ("addGalleryImages", "GalleryAddInput") if add else ("removeGalleryImages", "GalleryRemoveInput")
        for i in range(0, len(ids), PART):
            await self.gql("mutation($i: %s!) { %s(input: $i) }" % (inp, m), {"i": {"gallery_id": str(gid), "image_ids": [str(x) for x in ids[i:i + PART]]}})

    async def gallery_del(self, gid):
        await self.gql("mutation($i: GalleryDestroyInput!) { galleryDestroy(input: $i) }", {"i": {"ids": [str(gid)], "delete_file": False, "delete_generated": False}})

    @staticmethod
    def _img(path):
        """The address of a performer's picture without the host; "" if there is only Stash's placeholder."""
        path = path or ""
        return "" if "default=true" in path or not path else "/" + path.split("://", 1)[-1].split("/", 1)[-1]

    async def performer(self, pid):
        p = (await self.gql("query($i: ID!) { findPerformer(id: $i) { name image_count scene_count gallery_count group_count } }", {"i": str(pid)}))["findPerformer"]
        return p and {"name": p["name"], "used": p["image_count"] + p["scene_count"] + p["gallery_count"] + p["group_count"]}

    async def performer_add(self, name, image=None):
        """Returns (id, address of the picture)."""
        i = dict({"name": name}, **({"image": image} if image else {}))
        p = (await self.gql("mutation($i: PerformerCreateInput!) { performerCreate(input: $i) { id image_path } }", {"i": i}))["performerCreate"]
        return int(p["id"]), self._img(p["image_path"])

    async def performer_image(self, pid, image):
        """Set a performer's picture (None: remove it). Returns its address."""
        p = (await self.gql("mutation($i: PerformerUpdateInput!) { performerUpdate(input: $i) { image_path } }", {"i": {"id": str(pid), "image": image}}))["performerUpdate"]
        return self._img(p["image_path"])

    async def performer_picture(self, pid):
        """The picture itself, as it is in Stash. None: there is none."""
        p = (await self.gql("query($i: ID!) { findPerformer(id: $i) { image_path } }", {"i": str(pid)}))["findPerformer"]
        return await self.fetch(self._img(p["image_path"])) if p and self._img(p["image_path"]) else None

    async def performer_del(self, pid):
        await self.gql("mutation($i: ID!) { performerDestroy(input: {id: $i}) }", {"i": str(pid)})

    async def fetch(self, path):
        """A picture from Stash. None if there is none."""
        h = {"ApiKey": self.cfg.api_key} if self.cfg.api_key else {}
        try:
            async with self.http.get(self.base + path, headers=h, allow_redirects=False) as r:
                return (await r.read() or None) if r.status == 200 and "svg" not in (r.headers.get("Content-Type") or "") else None
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise StashError("Stash does not answer: %s" % (exc or type(exc).__name__)) from exc

    async def slow_plugins(self):
        """Plugins that start a program whenever a picture or scene changes. They make every save slow."""
        d = await self.gql("{ plugins { name enabled hooks { hooks } } }")
        return [p["name"] for p in d.get("plugins") or [] if p["enabled"] and
                {"Image.Update.Post", "Scene.Update.Post"} & {x for h in p.get("hooks") or [] for x in h.get("hooks") or []}]
