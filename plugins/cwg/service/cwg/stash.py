"""Access to Stash: GraphQL, login checks, reading pictures, and what "Add to Stash" needs. Nothing else is ever written."""

import asyncio
import json
import ssl
import time

import aiohttp

FILE = "visual_files { __typename ... on ImageFile { path width height fingerprint(type: \"phash\") } ... on VideoFile { path width height } }"
IMG = "id date rating100 created_at updated_at tags { id } performers { id } " + FILE
LIVE = "id date tags { id } performers { id birthdate tags { id } } galleries { title folder { path } tags { id } } " + FILE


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
        self.http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=12, ssl=ctx), cookie_jar=aiohttp.DummyCookieJar(),
                                          timeout=aiohttp.ClientTimeout(total=600, connect=10), headers={"User-Agent": "cwg"})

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
    @staticmethod
    def _file(x):
        """The first real picture among the files: (file, is it a clip?)"""
        files = [f for f in x.get("visual_files") or [] if f]
        img = next((f for f in files if f.get("__typename") == "ImageFile"), None)
        return (img or (files or [{}])[0]), img is None

    @classmethod
    def _item(cls, x):
        f, clip = cls._file(x)
        return {"id": int(x["id"]), "path": f.get("path") or "", "w": f.get("width") or 0, "h": f.get("height") or 0, "clip": clip or (f.get("path") or "").lower().endswith(".gif"),
                "phash": f.get("fingerprint") or "", "date": x.get("date") or "", "rating": x.get("rating100") or 0, "created": x.get("created_at") or "", "updated": x.get("updated_at") or "",
                "tags": [int(t["id"]) for t in x.get("tags") or []], "perfs": [int(p["id"]) for p in x.get("performers") or []]}

    async def pages(self, criteria=None, since=None, size=1000):
        """Pictures by time of change, page by page: (how many there are, items)."""
        q = "query($f: FindFilterType, $c: ImageFilterType) { findImages(filter: $f, image_filter: $c) { count images { %s } } }" % IMG
        c, page = dict(criteria or {}, **({"updated_at": {"value": since, "modifier": "GREATER_THAN"}} if since else {})), 1
        while True:
            d = (await self.gql(q, {"f": {"page": page, "per_page": size, "sort": "updated_at", "direction": "ASC"}, "c": c}))["findImages"]
            yield d["count"], [self._item(x) for x in d["images"]]
            if len(d["images"]) < size:
                return
            page += 1

    async def ids(self, criteria=None, text=None, size=10000):
        """Ids of everything that matches. In pages, three at a time: Stash's own effort grows with the square of what is asked at once."""
        gate = asyncio.Semaphore(3)

        async def page(n, extra=""):
            async with gate:
                f = {"per_page": -1} if n == 0 else {"page": n, "per_page": size, "sort": "id", "direction": "ASC"}
                d = await self.gql("query($c: ImageFilterType, $f: FindFilterType) { findImages(filter: $f, image_filter: $c) { %s images { id } } }" % extra,
                                   {"c": criteria or {}, "f": dict(f, q=text) if text else f})
                return d["findImages"].get("count"), {int(x["id"]) for x in d["findImages"]["images"]}
        for _ in range(2):
            count, out = await page(1, "count")
            for _, more in await asyncio.gather(*(page(n) for n in range(2, (count - 1) // size + 2))):
                out |= more
            if len(out) == count:
                return out
        return (await page(0))[1]                       # something is added or deleted all the time: then all at once

    async def loved(self):
        """Stash's o-counter: {picture: number}, only those above 0. A new number does not change the date of a picture, so they are always read all."""
        d = await self.gql("{ findImages(image_filter: {o_counter: {value: 0, modifier: GREATER_THAN}}, filter: {per_page: -1}) { images { id o_counter } } }")
        return {int(x["id"]): int(x["o_counter"] or 0) for x in d["findImages"]["images"]}

    async def _by_ids(self, ids, fields, size=500):
        out, parts = [], [ids[i:i + size] for i in range(0, len(ids), size)]
        while parts:
            part = parts.pop()
            try:
                d = await self.gql("query($i: [ID!]) { findImages(ids: $i, filter: {per_page: -1}) { images { %s } } }" % fields, {"i": [str(x) for x in part]})
            except StashError as exc:                   # one deleted picture, and Stash gives none of them: look for it by halves
                if "not found" not in str(exc):
                    raise
                if len(part) > 1:
                    parts += [part[:len(part) // 2], part[len(part) // 2:]]
                continue
            out += d["findImages"]["images"]
        return out

    async def by_ids(self, ids):
        return [self._item(x) for x in await self._by_ids(list(ids), IMG)]

    async def live(self, ids):
        """What the rules need to know, as it is right now: {id: item}. Deleted pictures are missing."""
        ids, gate = list(ids), asyncio.Semaphore(3)

        async def part(k):
            async with gate:
                return await self._by_ids(ids[k:k + 100], LIVE, 100)
        out = {}
        for x in [x for p in await asyncio.gather(*(part(k) for k in range(0, len(ids), 100))) for x in p]:
            i = self._item(x)
            g = x.get("galleries") or []
            i["gallery_tags"] = [int(t["id"]) for y in g for t in y.get("tags") or []]
            i["titles"] = [v for y in g for v in (y.get("title"), (y.get("folder") or {}).get("path")) if v]
            i["people"] = [{"id": int(p["id"]), "born": p.get("birthdate") or "", "tags": [int(t["id"]) for t in p.get("tags") or []]} for p in x.get("performers") or []]
            out[i["id"]] = i
        return out

    async def tags(self):
        d = await self.gql("{ findTags(filter: {per_page: -1}) { tags { id name aliases parents { id } } } }")
        return [(int(t["id"]), t["name"], t.get("aliases") or [], [int(p["id"]) for p in t.get("parents") or []]) for t in d["findTags"]["tags"]]

    async def performers(self):
        d = await self.gql("{ findPerformers(filter: {per_page: -1}) { performers { id name disambiguation alias_list gender birthdate favorite image_path tags { id } } } }")
        return [{"id": int(p["id"]), "name": p["name"] + (" (%s)" % p["disambiguation"] if p.get("disambiguation") else ""), "aliases": p.get("alias_list") or [], "gender": p.get("gender") or "",
                 "born": p.get("birthdate") or "", "fav": bool(p.get("favorite")), "img": self._local(p.get("image_path")), "tags": [int(t["id"]) for t in p.get("tags") or []]}
                for p in d["findPerformers"]["performers"]]

    @staticmethod
    def _local(path):
        """The address of a performer's picture without the host; "" if there is only Stash's placeholder."""
        path = path or ""
        return "" if "default=true" in path or not path else "/" + path.split("://", 1)[-1].split("/", 1)[-1]

    async def fetch(self, path):
        """A file from Stash. None if there is none."""
        h = {"ApiKey": self.cfg.api_key} if self.cfg.api_key else {}
        try:
            async with self.http.get(self.base + path, headers=h, allow_redirects=False) as r:
                return (await r.read() or None) if r.status == 200 and "svg" not in (r.headers.get("Content-Type") or "") else None
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise StashError("Stash does not answer: %s" % (exc or type(exc).__name__)) from exc

    # ---------------------------------------------------- "Add to Stash"
    async def libraries(self):
        """Folders in which Stash looks for pictures."""
        d = await self.gql("{ configuration { general { stashes { path excludeImage } } } }")
        return [x["path"].rstrip("/\\") for x in d["configuration"]["general"]["stashes"] if not x["excludeImage"]]

    async def operation(self, args):
        """Runs this plugin's task.py inside Stash and returns what it says."""
        d = await self.gql("mutation($a: Map) { runPluginOperation(plugin_id: \"cwg\", args: $a) }", {"a": args})
        r = d.get("runPluginOperation")
        if not isinstance(r, dict):
            raise StashError("Stash could not run the plugin: %s" % str(r)[:200])
        if r.get("error"):
            raise StashError(r["error"])
        return r

    async def scan(self, path):
        return (await self.gql("mutation($p: [String!]) { metadataScan(input: {paths: $p, scanGenerateThumbnails: true}) }", {"p": [path]}))["metadataScan"]

    async def job(self, i):
        """READY, RUNNING, FINISHED ... None: Stash does not know it any more, so it is over."""
        j = (await self.gql("query($i: ID!) { findJob(input: {id: $i}) { status } }", {"i": str(i)}))["findJob"]
        return j and j["status"]

    async def by_path(self, path):
        d = await self.gql("query($p: String!) { findImages(image_filter: {path: {value: $p, modifier: EQUALS}}, filter: {per_page: 2}) { images { id } } }", {"p": path})
        return next((int(x["id"]) for x in d["findImages"]["images"]), None)

    async def tag(self, name):
        """The number of the tag with this name; it is created if there is none."""
        d = await self.gql("query($n: String!) { findTags(tag_filter: {name: {value: $n, modifier: EQUALS}}, filter: {per_page: 5}) { tags { id name } } }", {"n": name})
        hit = next((t for t in d["findTags"]["tags"] if t["name"].lower() == name.lower()), None)
        return int(hit["id"] if hit else (await self.gql("mutation($n: String!) { tagCreate(input: {name: $n}) { id } }", {"n": name}))["tagCreate"]["id"])

    async def describe(self, image, title, perfs, tags, urls):
        """Title, names, tags and links of a picture that CWG has just added."""
        i = {"id": str(image), "title": title, "performer_ids": [str(p) for p in perfs], "tag_ids": [str(t) for t in tags], "urls": urls, "organized": True}
        await self.gql("mutation($i: ImageUpdateInput!) { imageUpdate(input: $i) { id } }", {"i": i})
