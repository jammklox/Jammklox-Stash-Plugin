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
            img = p.get("image_path") or ""
            img = "" if "default=true" in img else "/" + img.split("://", 1)[-1].split("/", 1)[-1]
            name = p["name"] + (" (%s)" % p["disambiguation"] if p.get("disambiguation") else "")
            out.append((int(p["id"]), name, p.get("alias_list") or [], p.get("gender") or "", img, (p.get("image_count") or 0) + (p.get("scene_count") or 0)))
        return out

    async def current(self, kind, ids):
        """What the items have right now: {id: (tags, performers, details)}. Deleted ones are missing."""
        fn, _, _, field = KIND[kind][:4]
        out = {}
        for i in range(0, len(ids), 500):
            d = await self.gql("query($i: [ID!]) { %s(ids: $i, filter: {per_page: -1}) { %s { id details tags { id } performers { id } } } }" % (fn, field),
                               {"i": [str(x) for x in ids[i:i + 500]]})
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

    async def details(self, kind, texts):
        m, inp = (("imagesUpdate", "ImageUpdateInput"), ("scenesUpdate", "SceneUpdateInput"))[kind]
        lst = [{"id": str(i), "details": t} for i, t in texts.items()]
        for i in range(0, len(lst), PART):
            await self.gql("mutation($i: [%s!]!) { %s(input: $i) { id } }" % (inp, m), {"i": lst[i:i + PART]})

    async def slow_plugins(self):
        """Plugins that start a program whenever a picture or scene changes. They make every save slow."""
        d = await self.gql("{ plugins { name enabled hooks { hooks } } }")
        return [p["name"] for p in d.get("plugins") or [] if p["enabled"] and
                {"Image.Update.Post", "Scene.Update.Post"} & {x for h in p.get("hooks") or [] for x in h.get("hooks") or []}]
