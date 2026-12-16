"""Async access to Stash: GraphQL, media sources and login checks."""

import ssl
import time

import aiohttp

# media kind -> Stash URL of the picture NudeNet looks at
SOURCES = {
    "image": "/image/%d/thumbnail",
    "scene": "/scene/%d/screenshot",
    "performer": "/performer/%d/image",
    "gallery": "/gallery/%d/cover",
    "group_front": "/group/%d/frontimage",
    "group_back": "/group/%d/backimage",
}

_LIST = {
    "image": ("findImages", "image_filter", "ImageFilterType", "images", ""),
    "scene": ("findScenes", "scene_filter", "SceneFilterType", "scenes", ""),
    "performer": ("findPerformers", "performer_filter", "PerformerFilterType", "performers", ""),
    "gallery": ("findGalleries", "gallery_filter", "GalleryFilterType", "galleries", ""),
    "group": ("findGroups", "group_filter", "GroupFilterType", "groups", "back_image_path"),
}


class StashError(Exception):
    pass


class Stash:
    def __init__(self, config):
        self.config = config
        self.base = config.stash_url
        self.session = None
        self._auth_cache = {}
        self._open_login = (0.0, None)

    async def open(self):
        """Create the HTTP session (must run inside the event loop)."""
        ctx = None
        if self.base.startswith("https"):
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        self.session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=64, ssl=ctx if ctx else False),
            auto_decompress=False,
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=600),
        )

    async def close(self):
        if self.session is not None:
            await self.session.close()

    def _headers(self):
        h = {"User-Agent": "beta-safe-helper", "Accept-Encoding": "identity"}
        if self.config.api_key:
            h["ApiKey"] = self.config.api_key
        return h

    # --------------------------------------------------------------- graphql
    async def gql(self, query, variables=None, retry=True):
        async with aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=False), cookie_jar=aiohttp.DummyCookieJar(),
                timeout=aiohttp.ClientTimeout(total=120)) as s:
            async with s.post(self.base + "/graphql", headers=self._headers(), allow_redirects=False,
                              json={"query": query, "variables": variables or {}}) as resp:
                if resp.status in (301, 302, 303, 307, 401) and retry:
                    self.config.reload_api_key()
                    return await self.gql(query, variables, retry=False)
                if resp.status != 200:
                    raise StashError("Stash GraphQL HTTP %d (API key missing? see README)" % resp.status)
                data = await resp.json(content_type=None)
        if data.get("errors"):
            raise StashError("; ".join(e.get("message", "?") for e in data["errors"]))
        return data.get("data") or {}

    async def fetch_source(self, kind, mid, full=False):
        path = "/image/%d/image" % mid if full else SOURCES[kind] % mid
        return await self.fetch_url(path)

    async def fetch_url(self, path_qs, retry=True):
        """GET a Stash URL with the helper's own credentials (never follows the login redirect)."""
        async with self.session.get(self.base + path_qs, headers=self._headers(), allow_redirects=False) as resp:
            if resp.status in (301, 302, 303, 307, 401) and retry:
                await resp.read()
                self.config.reload_api_key()
                return await self.fetch_url(path_qs, retry=False)
            if resp.status in (301, 302, 303, 307, 401):
                raise StashError("Stash wants a login for %s - create an API key in Stash "
                                 "(Settings > Security)" % path_qs)
            if resp.status != 200:
                raise StashError("HTTP %d for %s" % (resp.status, path_qs))
            if resp.headers.get("Content-Encoding"):
                return await _decoded(resp)
            return await resp.read()

    # ----------------------------------------------------------------- auth
    async def authorized(self, request):
        """Ask Stash whether the browser's credentials are valid (cached 60 s)."""
        cookie = request.headers.get("Cookie", "")
        session = request.cookies.get("session", "")
        apikey = request.headers.get("ApiKey", "") or request.query.get("apikey", "")
        if not session and not apikey:
            # no credentials: only fine while Stash itself has no login (checked every 10 s)
            return await self.login_disabled()
        key = (session, apikey)
        now = time.monotonic()
        hit = self._auth_cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        if apikey:
            headers["ApiKey"] = apikey
        ok = False
        try:
            async with self.session.post(self.base + "/graphql", headers=headers,
                                         json={"query": "{ version { version } }"},
                                         allow_redirects=False) as resp:
                ok = resp.status == 200
                await resp.read()
        except aiohttp.ClientError:
            ok = False
        if len(self._auth_cache) > 2000:
            self._auth_cache.clear()
        self._auth_cache[key] = (now + (60 if ok else 5), ok)
        return ok

    async def login_disabled(self):
        """True if Stash answers without any credentials (no username/password set)."""
        now = time.monotonic()
        if self._open_login[1] is not None and self._open_login[0] > now:
            return self._open_login[1]
        try:
            async with self.session.post(self.base + "/graphql", json={"query": "{ version { version } }"},
                                         headers={"Content-Type": "application/json"},
                                         allow_redirects=False) as resp:
                result = resp.status == 200
                await resp.read()
        except aiohttp.ClientError:
            result = False
        self._open_login = (now + 10, result)
        return result

    # --------------------------------------------------------------- listing
    async def list_changed(self, group, since):
        """Yield (kind, id, updated_at) of items updated after `since` (or all)."""
        fn, arg, ftype, field, extra = _LIST[group]
        query = ("query BSList($f: FindFilterType, $c: %s) { %s(filter: $f, %s: $c) "
                 "{ count %s { id updated_at %s } } }" % (ftype, fn, arg, field, extra))
        page = 1
        criteria = {"updated_at": {"value": since, "modifier": "GREATER_THAN"}} if since else {}
        while True:
            data = await self.gql(query, {
                "f": {"page": page, "per_page": 500, "sort": "updated_at", "direction": "ASC"},
                "c": criteria,
            })
            items = (data.get(fn) or {}).get(field) or []
            for item in items:
                mid = int(item["id"])
                if group == "group":
                    yield "group_front", mid, item["updated_at"]
                    if item.get("back_image_path"):
                        yield "group_back", mid, item["updated_at"]
                else:
                    yield group, mid, item["updated_at"]
            if len(items) < 500:
                return
            page += 1

    # ------------------------------------------------------------ Body Quiz
    async def _paged(self, fn, arg, ftype, field, fields, since, per_page=500):
        query = ("query BSPaged($f: FindFilterType, $c: %s) { %s(filter: $f, %s: $c) { count %s { %s } } }"
                 % (ftype, fn, arg, field, fields))
        criteria = {"updated_at": {"value": since, "modifier": "GREATER_THAN"}} if since else {}
        page = 1
        while True:
            data = await self.gql(query, {
                "f": {"page": page, "per_page": per_page, "sort": "updated_at", "direction": "ASC"},
                "c": criteria,
            })
            items = (data.get(fn) or {}).get(field) or []
            for item in items:
                yield item
            if len(items) < per_page:
                return
            page += 1

    async def list_image_index(self, since):
        """Yield image dicts with size, rating, performers and tags (for the game index)."""
        fields = ("id updated_at rating100 performers { id } tags { id } "
                  "visual_files { __typename ... on ImageFile { width height path } "
                  "... on VideoFile { width height path } }")
        async for item in self._paged("findImages", "image_filter", "ImageFilterType", "images", fields, since):
            files = item.get("visual_files") or [{}]
            f = files[0] or {}
            yield {
                "id": int(item["id"]),
                "updated": item.get("updated_at"),
                "w": f.get("width") or 0,
                "h": f.get("height") or 0,
                "is_video": 1 if f.get("__typename") == "VideoFile" else 0,
                "path": f.get("path") or "",
                "rating": item.get("rating100"),
                "performers": [int(p["id"]) for p in item.get("performers") or []],
                "tags": [int(t["id"]) for t in item.get("tags") or []],
            }

    async def list_performer_index(self, since):
        fields = ("id name alias_list gender favorite ethnicity hair_color eye_color country birthdate "
                  "updated_at tags { id }")
        async for item in self._paged("findPerformers", "performer_filter", "PerformerFilterType", "performers",
                                      fields, since):
            birth = item.get("birthdate") or ""
            yield {
                "id": int(item["id"]),
                "name": item.get("name") or "",
                "aliases": item.get("alias_list") or [],
                "gender": item.get("gender") or "",
                "favorite": 1 if item.get("favorite") else 0,
                "ethnicity": item.get("ethnicity") or "",
                "hair_color": item.get("hair_color") or "",
                "eye_color": item.get("eye_color") or "",
                "country": item.get("country") or "",
                "birth_year": int(birth[:4]) if birth[:4].isdigit() else None,
                "updated": item.get("updated_at"),
                "tags": [int(t["id"]) for t in item.get("tags") or []],
            }

    async def random_scene(self, performer_id):
        """A random scene of the performer: {id, title, preview} or None."""
        data = await self.gql(
            "query($f: FindFilterType, $c: SceneFilterType) { findScenes(filter: $f, scene_filter: $c) "
            "{ scenes { id title } } }",
            {"f": {"per_page": 1, "sort": "random"},
             "c": {"performers": {"value": [str(performer_id)], "modifier": "INCLUDES"}}})
        scenes = (data.get("findScenes") or {}).get("scenes") or []
        return scenes[0] if scenes else None

    async def performer_media(self, performer_id, kind, page=1, per_page=60):
        """Images or scenes (with markers) of a performer for the story editor."""
        perf = {"performers": {"value": [str(performer_id)], "modifier": "INCLUDES"}}
        if kind == "scene":
            data = await self.gql(
                "query($f: FindFilterType, $c: SceneFilterType) { findScenes(filter: $f, scene_filter: $c) "
                "{ count scenes { id title files { duration } scene_markers { id title seconds end_seconds "
                "primary_tag { name } } } } }",
                {"f": {"page": page, "per_page": per_page, "sort": "date", "direction": "DESC"}, "c": perf})
            res = data.get("findScenes") or {}
            return {"count": res.get("count", 0), "items": [{
                "id": int(s["id"]), "title": s.get("title") or "",
                "duration": ((s.get("files") or [{}])[0] or {}).get("duration") or 0,
                "markers": [{"id": int(m["id"]), "title": m.get("title") or (m.get("primary_tag") or {}).get("name", ""),
                             "start": m.get("seconds") or 0, "end": m.get("end_seconds")}
                            for m in s.get("scene_markers") or []]} for s in res.get("scenes") or []]}
        data = await self.gql(
            "query($f: FindFilterType, $c: ImageFilterType) { findImages(filter: $f, image_filter: $c) "
            "{ count images { id title } } }",
            {"f": {"page": page, "per_page": per_page, "sort": "date", "direction": "DESC"}, "c": perf})
        res = data.get("findImages") or {}
        return {"count": res.get("count", 0),
                "items": [{"id": int(i["id"]), "title": i.get("title") or ""} for i in res.get("images") or []]}

    async def media_under_path(self, fragment):
        """Images and scenes whose file path contains `fragment` (story folders)."""
        out = []
        for fn, arg, ftype, field, files in (
                ("findImages", "image_filter", "ImageFilterType", "images",
                 "visual_files { ... on ImageFile { path } ... on VideoFile { path } }"),
                ("findScenes", "scene_filter", "SceneFilterType", "scenes", "files { path }")):
            page = 1
            while True:
                data = await self.gql(
                    "query($f: FindFilterType, $c: %s) { %s(filter: $f, %s: $c) { %s { id performers { id name } %s } } }"
                    % (ftype, fn, arg, field, files),
                    {"f": {"page": page, "per_page": 500}, "c": {"path": {"value": fragment, "modifier": "INCLUDES"}}})
                items = (data.get(fn) or {}).get(field) or []
                for it in items:
                    # Stash merges identical files into one item with several files: every
                    # path counts, so the same picture can sit in several story levels.
                    perfs = [(int(p["id"]), p["name"]) for p in it.get("performers") or []]
                    for f in it.get("visual_files") or it.get("files") or []:
                        path = (f or {}).get("path") or ""
                        if fragment.lower() in path.lower().replace("\\", "/"):
                            out.append({"kind": "image" if field == "images" else "scene", "id": int(it["id"]),
                                        "path": path, "performers": perfs})
                if len(items) < 500:
                    break
                page += 1
        return out

    async def performer_scenes(self, performer_id, n=3):
        data = await self.gql(
            "query($f: FindFilterType, $c: SceneFilterType) { findScenes(filter: $f, scene_filter: $c) "
            "{ scenes { id } } }",
            {"f": {"per_page": n, "sort": "random"},
             "c": {"performers": {"value": [str(performer_id)], "modifier": "INCLUDES"}}})
        return [int(s["id"]) for s in (data.get("findScenes") or {}).get("scenes") or []]

    async def find_tags(self, q, limit=20, of="images"):
        """Tags matching q, most used first: by images, or by performers for performer-tag filters."""
        sort = "performers_count" if of == "performers" else "images_count"
        data = await self.gql(
            "query($f: FindFilterType) { findTags(filter: $f) { tags { id name image_count performer_count } } }",
            {"f": {"q": q, "per_page": limit, "sort": sort, "direction": "DESC"}})
        return (data.get("findTags") or {}).get("tags") or []

    async def ensure_tag(self, name):
        data = await self.gql(
            "query($c: TagFilterType) { findTags(tag_filter: $c, filter: {per_page: 1}) { tags { id } } }",
            {"c": {"name": {"value": name, "modifier": "EQUALS"}}})
        tags = (data.get("findTags") or {}).get("tags") or []
        if tags:
            return tags[0]["id"]
        data = await self.gql("mutation($i: TagCreateInput!) { tagCreate(input: $i) { id } }", {"i": {"name": name}})
        return data["tagCreate"]["id"]

    async def tag_image(self, image_id, tag_id, add=True):
        await self.gql(
            "mutation($i: BulkImageUpdateInput!) { bulkImageUpdate(input: $i) { id } }",
            {"i": {"ids": [str(image_id)], "tag_ids": {"ids": [str(tag_id)], "mode": "ADD" if add else "REMOVE"}}})

    async def image_tag_ids(self, image_id):
        data = await self.gql("query($id: ID!) { findImage(id: $id) { tags { id } } }", {"id": str(image_id)})
        return [t["id"] for t in ((data.get("findImage") or {}).get("tags") or [])]


async def _decoded(resp):
    import gzip
    import zlib

    raw = await resp.read()
    enc = resp.headers.get("Content-Encoding", "").lower()
    if enc == "gzip":
        return gzip.decompress(raw)
    if enc == "deflate":
        return zlib.decompress(raw)
    if enc == "br":
        import brotli  # optional

        return brotli.decompress(raw)
    return raw
