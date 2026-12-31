"""HTTP interface for the page in Stash. Only for browsers that are logged in to Stash."""

import asyncio
import collections
import ipaddress
import json
import logging
import os
import signal
import time
from urllib.parse import urlsplit

from aiohttp import web

from .config import read_version
from .filters import Gone
from .people import GENDERS
from .stash import StashError

log = logging.getLogger("tag-review")


def ints(v):
    return [int(x) for x in v or ()]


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


MODULES = ("persons", "check", "inbox", "markers", "galleries", "atlas", "swipe", "colors", "funscript")      # /api/inbox.page is do_page in inbox.py


class Server:
    def __init__(self, svc):
        self.svc, self.version = svc, read_version()
        self.frames, self.frame_gate = collections.OrderedDict(), asyncio.Semaphore(3)

    def app(self):
        app = web.Application(client_max_size=8 << 20, middlewares=[self.guard])
        app.router.add_route("*", "/api/{name}", self.api)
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
        """Plugin updated on disk: end, systemd starts the new version (a running scan goes on afterwards)."""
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
        origin, cors = req.headers.get("Origin"), {}
        if origin:
            if urlsplit(origin).hostname != urlsplit("//" + (req.host or "")).hostname:
                return web.json_response({"error": "wrong origin"}, status=403)
            cors = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Credentials": "true", "Vary": "Origin"}
        if req.method == "OPTIONS":
            return web.Response(headers=dict(cors, **{"Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET, POST",
                                                      "Access-Control-Max-Age": "600"}))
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
        except (ValueError, KeyError, TypeError) as exc:
            log.info("%s: %r", req.path, exc)
            res = web.json_response({"error": str(exc) if isinstance(exc, ValueError) else "bad request: %r" % exc}, status=400)
        except web.HTTPException as exc:
            res = web.json_response({"error": exc.reason}, status=exc.status)
        except Exception as exc:  # noqa: BLE001
            log.exception("%s failed", req.path)
            res = web.json_response({"error": "%s: %s" % (type(exc).__name__, exc)}, status=500)
        res.headers.update(cors)
        res.headers.setdefault("Cache-Control", "no-store")
        return res

    async def api(self, req):
        mod, _, name = req.match_info["name"].rpartition(".")
        fn = getattr(self if not mod else getattr(self.svc, mod) if mod in MODULES else None, "do_" + name, None)
        if fn is None:
            raise web.HTTPNotFound()
        if req.method == "GET" and req.match_info["name"] not in ("state", "frame", "tags", "history", "folders", "atlas.tile", "funscript.view"):
            raise web.HTTPMethodNotAllowed("GET", ["POST"])
        if req.match_info["name"] in ("frame", "atlas.tile", "funscript.view") and req.cookies.get("beta_safe") == "1":
            raise web.HTTPForbidden(reason="censoring is on")         # Beta Safe censors this browser: these pictures would bypass it
        if not self.svc.brain.ready and req.match_info["name"] not in ("state", "seen"):
            raise ValueError("still loading, please wait a moment")
        q = await req.json() if req.method == "POST" else dict(req.query)
        if mod:
            self.svc.viewer.seen()
        r = await fn(q, await self.only(q) if mod else req)
        if isinstance(r, bytes):
            jpeg = r[:2] == b"\xff\xd8"
            return web.Response(body=r, content_type="image/jpeg" if jpeg else "application/octet-stream", headers={"Cache-Control": "private, max-age=86400"} if jpeg else None)
        return r if isinstance(r, web.StreamResponse) else web.json_response(r, dumps=lambda o: json.dumps(o, default=float))

    async def only(self, q):
        """What the chosen filters match, without the pictures of genders that are not shown (None: everything)."""
        m, see = await self.svc.filters.pick([str(k) for k in q.get("filter") or ()]), await self.svc.fast(self.svc.shown)
        if m is None or see is None:
            return see if m is None else m
        n = min(len(m), len(see))
        return m[:n] & see[:n]

    # ---------------------------------------------------------------- reading
    async def do_state(self, q, req):
        return dict(await self.svc.fast(self.svc.state), version=self.version)

    async def do_seen(self, q, req):
        self.svc.viewer.seen()
        return {"ok": True, "inbox": self.svc.inbox.count() if self.svc.brain.ready else None}

    async def do_batch(self, q, req):
        self.svc.viewer.seen()
        q["tags"], q["perf"] = ints(q.get("tags")), q.get("perf") or None
        if not q["tags"] and not q["perf"]:
            raise ValueError("choose a tag or a performer")
        return await self.svc.fast(self.svc.page, q, await self.only(q))

    async def do_next(self, q, req):
        self.svc.viewer.seen()
        r = await self.svc.fast(self.svc.next, q, await self.only(q))
        if r["item"] and q.get("details"):
            r["item"]["details"] = await self.svc.details_of(r["item"]["row"])
        return r

    async def do_describe(self, q, req):
        """A description for the picture on the screen, now. yes and no: the tags as they are ticked at the moment."""
        self.svc.viewer.seen()
        return await self.svc.describe_now(int(q["row"]), ints(q.get("yes")), ints(q.get("no")), str(q.get("size") or "normal"), bool(q.get("again")))

    async def do_filters(self, q, req):
        """Stash's saved filters."""
        return {"list": await self.svc.filters.table()}

    async def do_filter(self, q, req):
        """How much do these filters match? fresh: ask Stash again about these; age: about those asked longer ago (seconds).
        Filters that no longer exist are left out."""
        keys, fresh, gone = [str(k) for k in q.get("keys") or ()], q.get("fresh") or (), []
        while True:
            try:
                await self.svc.filters.use([k for k in keys if k in fresh], 0)
                await self.svc.filters.use(keys, q.get("age"))
                break
            except Gone as exc:
                gone.append(exc.key)
                keys.remove(exc.key)
        return dict(await self.svc.fast(self.svc.filters.info, keys), gone=gone)

    async def do_stats(self, q, req):
        self.svc.viewer.seen()
        return await self.svc.stats.get(bool(q.get("fresh")))

    async def do_tags(self, q, req):
        return {"tags": await self.svc.fast(self.svc.brain.table)}

    async def do_labels(self, q, req):
        """JoyTag labels containing a text, for editing what a tag looks for."""
        from .recipes import BAD_LABELS
        t = str(q.get("q", "")).strip().lower().replace(" ", "_")
        lst = [n for n in self.svc.brain.names if t and t in n and n not in BAD_LABELS]
        return {"labels": sorted(lst, key=lambda n: (not n.startswith(t), len(n)))[:20]}

    async def do_people(self, q, req):
        if q.get("face"):
            return {"list": await self.svc.fast(self.svc.people.more, int(q["face"]), int(q.get("skip", 0)), int(q.get("n", 6)))}
        return {"list": await self.svc.fast(self.svc.people.search, str(q.get("q", "")), min(500, int(q.get("n", 60))), int(q.get("skip", 0)), bool(q.get("waiting")))}

    async def do_find(self, q, req):
        self.svc.viewer.seen()
        if len(str(q.get("q", "")).strip()) < 2:
            raise ValueError("type at least two letters")
        return await self.svc.fast(self.svc.find, str(q["q"]))

    async def do_history(self, q, req):
        return {"list": await self.svc.fast(self.svc.history)}

    async def do_frame(self, q, req):
        """A frame of a scene."""
        row, t = int(q["row"]), round(float(q.get("t", 0)), 2)
        if self.svc.brain.kind[row] != 1 or self.svc.brain.skip[row]:
            raise web.HTTPNotFound()
        key = (row, t)
        if key not in self.frames:
            async with self.frame_gate:
                self.frames[key] = await asyncio.to_thread(self.svc.frame, row, t)
            while len(self.frames) > 300:
                self.frames.popitem(last=False)
        return web.Response(body=self.frames[key], content_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    # ---------------------------------------------------------------- deciding
    async def do_save(self, q, req):
        """Batch mode: yes and no are lists of stacks ([first, near copies...])."""
        b, tags, perf = self.svc.brain, ints(q.get("tags")), q.get("perf") or None
        votes, rest = [], []
        for g in q.get("yes") or ():
            votes += [{"rows": ints(g), "tag": t, "yes": True} for t in tags]
            if perf:
                votes.append({"rows": ints(g), "perf": perf, "yes": True})
        for g in q.get("no") or ():
            if len(tags) + bool(perf) == 1:
                votes.append(dict({"rows": ints(g), "yes": False}, **({"tag": tags[0]} if tags else {"perf": perf})))
            else:                                     # only "not all of these", nothing about any single one
                rest.append({"rows": ints(g), "keys": ["t%d" % t for t in tags] + (["p%d" % perf] if perf else [])})
        names = [b.tags[t].name for t in tags] + ([self.svc.people.info[perf]["name"]] if perf else [])
        n = sum(len(g) for g in q.get("yes") or ())
        return await self.svc.decide("batch", votes, rest, "%s: %d yes, %d no" % (" + ".join(names), n, sum(len(g) for g in q.get("no") or ())))

    async def do_solo(self, q, req):
        """One picture and its near copies. desc: {text, how: "set" or "add" (below what is there), was: what the page saw there,
        mine: written or changed by the user} or {no: true}; copies get the text only where nothing is there yet."""
        rows, d, texts = ints(q["rows"]), q.get("desc"), {}
        if d and d.get("no"):
            texts = {r: None for r in rows}
        elif d and str(d.get("text") or "").strip():
            text, was = str(d["text"]).strip()[:20000], str(d.get("was") or "")
            for i, r in enumerate(rows):
                old = "" if i else was
                texts[r] = {"text": text, "was": old, "mine": bool(d.get("mine")), "new": old.rstrip() + "\n\n" + text if d.get("how") == "add" and old.strip() else text}
        votes = [{"rows": rows, "tag": int(t), "yes": True} for t in q.get("yes") or ()] + [{"rows": rows, "tag": int(t), "yes": False} for t in q.get("no") or ()]
        votes += [{"rows": rows, "perf": int(p["perf"]), "face": p.get("face"), "yes": bool(p.get("yes", True))} for p in q.get("people") or ()]
        n = {"tag": len(q.get("yes") or ()), "name": sum(bool(p.get("yes", True)) for p in q.get("people") or ())}
        label = ["%d %s%s" % (k, what, "" if k == 1 else "s") for what, k in n.items() if k] + ["description"] * bool(texts.get(rows[0]))
        return await self.svc.decide("solo", votes, (), "one by one: " + (", ".join(label) or "nothing fits"), seen=rows, texts=texts)

    async def do_delete(self, q, req):
        """Delete one picture or scene for good, with its file. The page asks before."""
        return await self.svc.delete(int(q["row"]))

    async def do_person(self, q, req):
        """Correct a name right in the grid."""
        rows, info = ints(q["rows"]), self.svc.people.info
        votes, drop, label = [], [], ""
        if q.get("no"):
            votes.append({"rows": rows, "perf": int(q["no"]), "face": q.get("face"), "yes": False})
            label = "not " + info[int(q["no"])]["name"]
        if q.get("yes"):
            votes.append({"rows": rows, "perf": int(q["yes"]), "face": q.get("face"), "yes": True})
            label = info[int(q["yes"])]["name"]
        if q.get("drop"):
            drop.append({"rows": rows, "perf": int(q["drop"])})
            votes.append({"rows": rows, "perf": int(q["drop"]), "yes": False})
            label = (label + " instead of " if label else "removed ") + info[int(q["drop"])]["name"]
        r = await self.svc.decide("name", votes, (), label, drop)
        r["who"] = self.svc.people.faces(rows[0], 1)
        return r

    async def do_rest(self, q, req):
        """Accept everything that is left in the range. First call: only what it would do."""
        tags, perf, only = ints(q.get("tags")), q.get("perf") or None, await self.only(q)
        rows, est = await self.svc.fast(lambda: self.svc.brain.rest(tags, perf, self.svc.pp(perf), q.get("kind"), q.get("lo", 60), q.get("hi", 100), only))
        if not q.get("go"):
            return est
        if q["go"] != est["count"]:
            raise ValueError("the number has changed meanwhile, please look again")
        name = " + ".join([self.svc.brain.tags[t].name for t in tags] + ([self.svc.people.info[perf]["name"]] if perf else []))
        return self.svc.start_job("rest", len(rows), lambda job: self.svc.accept(job, tags, perf, rows.tolist(), name))

    async def do_undo(self, q, req):
        s, act = self.svc, q.get("id")
        if s.job and s.job["what"] == "rest":
            await s.end_job()
        if len(q.get("ids") or ()) > 1:                                # swipes, shown as one step
            async def each(job):
                for i in sorted(ints(q["ids"]), reverse=True):
                    await s.undo(i)
                    job["done"] += 1
            return s.start_job("undo", len(q["ids"]), each)
        n = s.undo_size(act)
        if n > 300:
            return s.start_job("undo", n, lambda job: s.undo(act, lambda k: job.update(done=job["done"] + k)))
        return await s.undo(act)

    async def do_job(self, q, req):
        """Stop a long save. What it has done so far stays (and can be undone)."""
        if self.svc.job and self.svc.job["what"] != "undo":
            self.svc.job["stop"] = True
        return {"job": self.svc.job}

    # ---------------------------------------------------------------- settings
    async def do_tag(self, q, req):
        b = self.svc.brain
        if q.get("ids") is not None:
            if self.svc.busy:
                raise ValueError("still working on the tags")
            return {"changed": await self.svc.switch([i for i in ints(q["ids"]) if i in b.tags], bool(q.get("on")))}
        tid = int(q["id"])
        if "allow" in q:
            await self.svc.allow(tid, bool(q["allow"]))
            return {"id": tid, "on": b.tags[tid].on, "never": b.tags[tid].never}
        await self.svc.slow(b.set_tag, tid, q.get("on"), q.get("recipe"))
        t = b.tags[tid]
        return {"id": tid, "on": t.on, "recipe": t.recipe, "own": t.own}

    async def do_settings(self, q, req):
        s, old = self.svc.settings, list(self.svc.settings["leave_out"])
        if "words_off" in q or "words_own" in q:
            await self.svc.words(q.get("words_off", s["words_off"]), q.get("words_own", s["words_own"]))
        if "leave_out" in q:
            s["leave_out"] = sorted({str(x).strip() for x in q["leave_out"] if str(x).strip()}, key=str.lower)
        for k in ("faces", "rush"):
            if k in q:
                s[k] = bool(q[k])
        if s["rush"]:
            self.svc.inbox.hurry()
        if "details" in q:
            s["details"] = bool(q["details"])
            self.svc.details_now()
        if "mute" in q or "hide" in q:
            new = {k: {str(x) for x in q.get(k, s[k])} for k in ("mute", "hide")}
            if not (new["mute"] | new["hide"]) <= GENDERS.keys():
                raise ValueError("no such gender")
            await self.svc.fast(self.svc.genders, new["mute"], new["hide"])
        if "idle_minutes" in q:
            s["idle_minutes"] = min(120, max(1, int(q["idle_minutes"])))
            self.svc.viewer.minutes = s["idle_minutes"]
        self.svc.store.put("settings", s)
        if s["leave_out"] != old:
            await self.svc.sync()
        return s

    async def do_sync(self, q, req):
        if self.svc.sync_lock.locked():
            raise ValueError("already running")
        await self.svc.sync(bool(q.get("full")))
        self.svc.inbox.hurry()
        return self.svc.sync_state

    async def do_scan(self, q, req):
        if q.get("stop"):
            await self.svc.scan.stop()
        elif q.get("again"):                                      # try failed items once more
            with self.svc.brain.lock:
                self.svc.brain.state[self.svc.brain.state == 2] = 0
            self.svc.store.x("UPDATE items SET state=0, err=NULL WHERE state=2")
        else:
            if not self.svc.brain.ready:
                raise ValueError("still loading")
            await self.svc.scan.start(q.get("opts"))
        return self.svc.scan.status()

    async def do_details(self, q, req):
        if "all" in q:                                # true: every description into its details field; false: all of ours out again
            return self.svc.details_job(bool(q["all"]))
        return await self.svc.write_details(ints(q["rows"]))
