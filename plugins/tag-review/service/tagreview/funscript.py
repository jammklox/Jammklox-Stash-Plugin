"""Funscripts for chosen scenes: the queue, when it works, and how a finished script gets to its video.

funworker.py does the work, one process for one scene. It needs the graphics card for hours and keeps everything it has finished, so
it can stop at any moment and go on later. That is why it only works in the night hours (or after "start now"), and never together
with a scan or the describing model: in its time a scan makes a pause, and whoever needs the card for a moment gets it first (room).

The finished script goes next to the video at once. Stash writes it (task.py in the plugin's folder), because this service may write
into its own folder only. A script that somebody else has made is never touched.
"""

import asyncio
import glob
import json
import logging
import os
import shutil
import sys
import time

import numpy as np

from .config import PLUGIN_DIR, SERVICE_DIR
from .filters import Gone
from .goblin import model, video
from .scan import clock
from .stash import StashError

log = logging.getLogger("tag-review")
WAITING, BEGUN, DONE, FAILED = range(4)
NAMES = ("waiting", "begun", "done", "failed")
DEFAULTS = {"night": True, "from": "01:00", "until": "07:00", "idle": True, "fill": [], "order": "new"}      # fill: the filters for the nights ("filter" in a request means something else)
ORDERS = ("new", "old", "views", "short", "random")
PASS = 4.0                   # seconds for one pass of the big model, until it has been measured on this card
ROW = 36864 * video.FPS      # bytes that a second of video needs while it is in work, without the copy
CRASHES = 3                  # so often in a row without any progress: it is the video's fault
WORKER, TICK = "tagreview.funworker", 1.0      # what does the work; seconds from one look at the situation to the next


def seconds(dur, sec):
    """How long a video of this length takes, about: the passes with a seventh for finding the part of the picture, and the processor's share."""
    return dur * (video.FPS / 16 * 1.14 * sec + 0.8)


class Funscripts:
    def __init__(self, svc):
        self.svc, self.dir = svc, os.path.join(svc.cfg.data_dir, "funscripts")
        self.o = dict(DEFAULTS, **(svc.store.get("funscript") or {}))
        self.proc, self.at, self.row = None, {}, None               # the process in work, its last news, its scene
        self.guests = set()                                         # who needs the card right now
        self.now, self.off = False, 0.0                             # "start now"; not before then ("stop")
        self.wants = False                                          # it is its time, and there is something to do: a scan makes a pause
        self.trouble, self.again = None, 0.0                        # {text, at}: not the fault of a scene; try again then
        self.nothing = 0.0                                          # the filter had nothing left; do not ask before then
        self.crashes, self.size = {}, 0

    # -------------------------------------------------------------- the table
    def put(self, rows, who="you", vr=None, front=False):
        """Into the queue, at its end or its front. What was there about these scenes is forgotten."""
        s, t = self.svc.store, time.time()
        with s:
            p = s.one("SELECT COALESCE(MIN(place), 0) FROM funscripts")[0] - len(rows) - 1 if front else s.one("SELECT COALESCE(MAX(place), 0) FROM funscripts")[0]
            for i, r in enumerate(rows, 1):
                s.x("INSERT OR REPLACE INTO funscripts (row, state, place, who, vr, asked) VALUES (?, 0, ?, ?, ?, ?)", (int(r), p + i, who, json.dumps(vr), t))
        for r in rows:
            shutil.rmtree(self.folder(r), ignore_errors=True)
            self.crashes.pop(int(r), None)

    def get(self, row):
        r = self.svc.store.one("SELECT row, state, place, who, vr, asked, ended, took, err, info FROM funscripts WHERE row=?", (row,))
        return r and dict(zip(("row", "state", "place", "who", "vr", "asked", "ended", "took", "err", "info"), r), vr=json.loads(r[4] or "null"), info=json.loads(r[9] or "null"))

    def set(self, row, **v):
        if "info" in v:
            v["info"] = json.dumps(v["info"])
        self.svc.store.x("UPDATE funscripts SET %s WHERE row=?" % ", ".join("%s=?" % k for k in v), (*v.values(), row))

    def folder(self, row):
        return os.path.join(self.dir, str(int(self.svc.brain.id[row])))

    def next(self):
        """What has been begun comes first: it fills the disk until it is finished."""
        r = self.svc.store.one("SELECT row FROM funscripts WHERE state < 2 ORDER BY state DESC, place LIMIT 1")
        return r and r[0]

    async def _more(self):
        """The queue is empty: the next scene that matches the chosen filter and has no script."""
        b, keys = self.svc.brain, [f["id"] for f in self.o["fill"]]
        if not keys or time.time() < self.nothing:
            return None
        try:
            m = b.both(await self.svc.filters.pick(keys, 600), await self.svc.fast(self.svc.shown))
        except Gone:
            self.o["fill"] = []
            self.svc.store.put("funscript", self.o)
            return self._trouble("the filter for the nights no longer exists in Stash", 600)
        have = await self.svc.stash.ids(1, {"interactive": True})
        r = await asyncio.to_thread(self._choose, m, have)
        if r is None:
            self.nothing = time.time() + 900
            return None
        self.put([r], "filter")
        return r

    def _choose(self, m, have):
        b, room = self.svc.brain, (shutil.disk_usage(self.svc.cfg.data_dir).free - 4e9) / ROW / 1.4
        known = {r for (r,) in self.svc.store.q("SELECT row FROM funscripts")}
        dur = dict(self.svc.store.q("SELECT row, dur FROM items WHERE kind=1 AND gone=0 AND dur >= 5"))
        with b.lock:
            n = min(b.n, len(m))
            r = np.array([x for x in np.flatnonzero(m[:n] & (b.kind[:n] == 1) & ~b.gone[:n] & ~b.skip[:n]) if x not in known and int(b.id[x]) not in have and 5 <= dur.get(int(x), 0) < room], int)
            if not len(r):
                return None
            key = {"new": lambda: -b.created[r], "old": lambda: b.created[r], "views": lambda: -b.views[r].astype(float), "short": lambda: np.array([dur[int(x)] for x in r]),
                   "random": lambda: np.random.default_rng().random(len(r))}[self.o["order"]]()
        return int(r[np.argsort(key, kind="stable")[0]])

    # ------------------------------------------------------------------- when
    def night(self, now):
        """(begin, end) of the night that is now, or of the next one. Without times it is always night."""
        f, u = self.o["from"], self.o["until"]
        if not (f and u):
            return now, None
        end = clock(u, now)
        begin = clock(f, end - 86400)
        return (begin, end) if begin <= now < end else (clock(f, now), clock(u, clock(f, now)))

    def may(self):
        """Is this its time?"""
        now = time.time()
        if now < self.again:
            return False
        return self.now or self.o["night"] and now >= self.off and self.night(now)[0] <= now and not (self.o["idle"] and self.svc.viewer.active())

    async def room(self, who):
        """Somebody needs the graphics card now: end the work on it. It goes on when all guests have left."""
        self.guests.add(who)
        p = self.proc
        if p and p.returncode is None:
            p.terminate()
            await asyncio.sleep(TICK)                                # what it says now comes from after the signal
            while p.returncode is None and self.at.get("card", True):
                await asyncio.sleep(TICK / 5)

    def _trouble(self, text, wait=3600):
        log.warning("funscripts: %s", text)
        self.trouble, self.again = {"text": text, "at": time.time()}, time.time() + wait

    async def run(self):
        """For ever: is there something to do, and is it allowed now?"""
        while True:
            await asyncio.sleep(TICK)
            try:
                if not self.svc.brain.ready or not self.may():
                    self.wants = False
                    continue
                row = self.next()
                if row is None and self.now:
                    self.now = False                                 # "start now" is for the queue; the filter only fills the nights
                    continue
                if row is None:
                    row = await self._more()
                self.wants = row is not None
                if row is None or self.guests or self.svc.describer.running():
                    continue                                         # a scan makes room within seconds
                await self._make(row)
            except StashError as exc:
                self._trouble(str(exc), 120)
            except Exception as exc:  # noqa: BLE001
                log.exception("funscripts")
                self._trouble("%s: %s" % (type(exc).__name__, str(exc)[:200]), 600)

    async def close(self):
        """The service ends. Nothing is lost."""
        p, self.again = self.proc, float("inf")
        if p and p.returncode is None:
            p.terminate()
            try:
                await asyncio.wait_for(p.wait(), 25)
            except TimeoutError:
                p.kill()

    # --------------------------------------------------------------- one scene
    async def _make(self, row):
        x, b = self.get(row), self.svc.brain
        there = await self._stash("look", row)
        if there is None:
            return self._forget(row)                                 # deleted in Stash
        if there["there"] == "other":
            return self.set(row, state=FAILED, ended=time.time(), err="there is a script already that Tag Review has not made")
        if not there["writable"]:
            return self.set(row, state=FAILED, ended=time.time(), err="Stash may not write into the folder of this video")
        at = self.folder(row)
        if not os.path.exists(os.path.join(at, "script.json")):
            dur = self.svc.store.one("SELECT dur FROM items WHERE row=?", (row,))[0] or 0
            free, need = shutil.disk_usage(self.svc.cfg.data_dir).free + size_of(at), dur * ROW * 1.4 + 2e9
            if free < need:
                return self.set(row, state=FAILED, ended=time.time(), err="this needs %d GB of free disk space for a while, there are only %d" % (need / 1e9 + 1, free / 1e9))
            os.makedirs(at, exist_ok=True)
            with open(os.path.join(at, "job.json"), "w", encoding="utf-8") as fh:
                json.dump({"path": there["path"], "name": os.path.basename(there["path"]), "vr": x["vr"]}, fh)
            self.set(row, state=BEGUN)
            if not await self._work(row, at):
                return
        await self.deliver(row)
        self.trouble = None
        log.info("made the funscript of scene %d", b.id[row])

    async def _work(self, row, at):
        """One stretch of work. True: the script is finished."""
        dev = os.environ.get("TAG_REVIEW_FUNSCRIPT_DEVICE") or self.svc.store.get("device") or "gpu:0"
        if dev == "cpu" and not os.environ.get("TAG_REVIEW_FUNSCRIPT_DEVICE"):
            return self._trouble("this needs a graphics card, and there is no usable one in this computer", 86400)
        if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
            return self._trouble("ffmpeg is not installed on the computer with the service (sudo apt install ffmpeg)")
        t0, before, asked, end = time.time(), size_of(at), False, None
        with open(os.path.join(self.svc.cfg.data_dir, "funscript.log"), "wb") as err:
            p = self.proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", WORKER, "--job", at, "--models", self.svc.cfg.model_dir, "--device", dev, "--threads", str(self.svc.scan.opts["cores"]),
                cwd=SERVICE_DIR, stdout=asyncio.subprocess.PIPE, stderr=err, limit=1 << 20)
        self.row, self.at = row, {"step": "start", "card": True}
        try:
            while True:
                try:
                    line = await asyncio.wait_for(p.stdout.readline(), TICK)
                    if not line:
                        break
                    self.at = dict(json.loads(line), t=time.time())
                    end = self.at if self.at["step"] in ("done", "failed", "stopped") else None
                    if self.at.get("sec") and self.at.get("done", 0) % 40 == 0:
                        self.svc.store.put("funscript_pass", self.at["sec"])
                except TimeoutError:
                    pass
                self.wants = self.may()                              # only finishing its copy: a scan does not have to wait for that
                gone = self.get(row) is None                         # taken out of the queue
                if not asked and (gone or self.guests or not self.wants):
                    asked = True
                    (p.kill if gone else p.terminate)()
            await p.wait()
        finally:
            if p.returncode is None:                                 # the service ends
                p.kill()
            self.proc, self.row, self.at = None, None, {}
        self.svc.store.x("UPDATE funscripts SET took=took+? WHERE row=?", (time.time() - t0, row))
        if self.get(row) is None:
            shutil.rmtree(at, ignore_errors=True)
            return False
        if end and end["step"] == "done":
            self.crashes.pop(row, None)
            return True
        if end and end["step"] == "failed" and end["fault"] == "video":
            self.set(row, state=FAILED, ended=time.time(), err=end["err"])
        elif end and end["step"] == "failed":
            self._trouble(end["err"])
        elif not end and not asked:                                  # it died
            self.crashes[row] = 1 if size_of(at) > before else self.crashes.get(row, 0) + 1
            why = self._last()
            log.warning("the funscript worker stopped unexpectedly: %s", why)
            if self.crashes[row] >= CRASHES:
                self.set(row, state=FAILED, ended=time.time(), err="the work broke off several times: " + why)
            else:
                self.again = time.time() + 60
        return False

    def _last(self):
        try:
            with open(os.path.join(self.svc.cfg.data_dir, "funscript.log"), "rb") as fh:
                fh.seek(max(0, os.fstat(fh.fileno()).st_size - 4000))
                return (fh.read().decode("utf-8", "replace").strip().splitlines() or ["no reason given"])[-1][:200]
        except OSError:
            return "no reason given"

    # ------------------------------------------------------------------- Stash
    async def _stash(self, mode, row, **more):
        """What task.py answers. None: the scene is gone."""
        i = int(self.svc.brain.id[row])
        d = await self.svc.stash.gql("query($i: ID!) { findScene(id: $i) { id } }", {"i": str(i)})
        if not d["findScene"]:
            return None
        d = await self.svc.stash.gql("mutation($p: ID!, $a: Map!) { runPluginOperation(plugin_id: $p, args: $a) }",
                                     {"p": os.path.basename(PLUGIN_DIR), "a": dict(more, mode=mode, scene=i)})
        return d["runPluginOperation"]

    def script(self, row):
        """The strokes as they were made: {actions, sure, vr, ...}, or None."""
        try:
            with open(os.path.join(self.folder(row), "script.json"), encoding="utf-8") as fh:
                return json.load(fh)
        except OSError:
            return None

    async def deliver(self, row, shift=0):
        """Next to the video, and Stash finds it and draws its heatmap. shift: milliseconds, + is later."""
        s = self.script(row)
        r = await self._stash("save", row, actions=[[t + shift, p] for t, p in s["actions"] if t + shift >= 0])
        if r is None:
            raise ValueError("this scene no longer exists in Stash")
        self.set(row, state=DONE, ended=time.time(), err=None, info={"points": len(s["actions"]), "sure": s["sure"], "shift": shift, "vr": s["vr"], "parts": s["parts"], "shots": s["shots"]})
        await self._found(row, r["path"], True)

    async def _found(self, row, path, there):
        await self.svc.stash.gql("mutation($p: [String!]) { metadataScan(input: {paths: $p}) }", {"p": [path]})
        if there:
            await self.svc.stash.gql("mutation($i: [ID!]) { metadataGenerate(input: {sceneIDs: $i, interactiveHeatmapsSpeeds: true, overwrite: true}) }", {"i": [str(self.svc.brain.id[row])]})

    # ------------------------------------------------------------------- pages
    def _progress(self):
        """How far the scene in work is: {step, share, left}. Reading takes nearly all of the time, so the rest counts little."""
        a = self.at
        if not a:
            return None
        sec, now = self.svc.store.get("funscript_pass") or PASS, {"step": a["step"]}
        if a["step"] == "read":
            now.update(share=round(a["done"] / max(1, a["of"]), 4), left=round((a["of"] - a["done"]) * (a.get("sec") or sec)))
        elif "p" in a:
            now["share"] = a["p"]
        return now

    def _entry(self, x):
        b, r = self.svc.brain, x["row"]
        path, dur = self.svc.store.one("SELECT path, dur FROM items WHERE row=?", (r,)) or ("", 0)
        return {"id": int(b.id[r]), "row": r, "file": os.path.basename(path or ""), "dur": dur, "state": NAMES[x["state"]], "who": x["who"], "took": x["took"], "ended": x["ended"], "err": x["err"],
                "info": x["info"], "cost": round(seconds(dur or 0, self.svc.store.get("funscript_pass") or PASS)), "now": self._progress() if r == self.row else None}

    def brief(self):
        """For the page's head."""
        n = dict(self.svc.store.q("SELECT state, COUNT(*) FROM funscripts GROUP BY state"))
        return {"open": n.get(WAITING, 0) + n.get(BEGUN, 0), "done": n.get(DONE, 0), "failed": n.get(FAILED, 0), "working": self.row is not None, "now": self._progress(), "trouble": self.trouble}

    async def do_state(self, q, only):
        return await self.svc.fast(self._state)

    def _state(self):
        for (r,) in self.svc.store.q("SELECT f.row FROM funscripts f JOIN items i ON i.row = f.row WHERE i.gone = 1"):
            if r != self.row:                                        # deleted in Stash
                self._forget(r)

        def rows(where, n):
            return [self._entry(self.get(r)) for (r,) in self.svc.store.q("SELECT row FROM funscripts WHERE %s LIMIT %d" % (where, n))]
        t, wait = time.time(), rows("state < 2 ORDER BY state DESC, place", 300)
        begin, end = self.night(max(t, self.off))                    # after "stop": the next one
        return dict(self.brief(), queue=wait, last=rows("state > 1 ORDER BY ended DESC", 60), settings=self.o, ready=model.ready(self.svc.cfg.model_dir), begin=begin, end=end, on=self.now,
                    may=bool(self.may()), viewer=self.svc.viewer.active(), measured=self.svc.store.get("funscript_pass"), cost=sum(x["cost"] for x in wait), guests=bool(self.guests or self.svc.describer.running()))

    async def _rows(self, ids):
        """Scenes -> our rows. New ones are fetched from Stash first."""
        of = self.svc.brain.rowof
        if any((1, i) not in of for i in ids) and not self.svc.sync_lock.locked():
            await self.svc.sync()
        return {i: of[(1, i)] for i in ids if (1, i) in of}

    async def do_ask(self, q, only):
        """Before scenes are put into the queue: which are new, which have a script of ours, how many others, and how long will it take?"""
        ids = list(dict.fromkeys(int(i) for i in q["ids"]))
        rows, have = await self._rows(ids), await self.svc.stash.ids(1, {"interactive": True})      # asked by id, one deleted scene would spoil it all
        known = dict(self.svc.store.q("SELECT row, state FROM funscripts"))
        out = {"new": [], "ours": [], "open": 0, "other": 0, "unknown": len(ids) - len(rows)}
        for i, r in rows.items():
            s = known.get(r)
            if s in (WAITING, BEGUN):
                out["open"] += 1
            elif s == DONE and i in have:
                out["ours"].append(i)
            elif i in have:
                out["other"] += 1
            else:
                out["new"].append(i)
        sec = self.svc.store.get("funscript_pass")
        for k in ("new", "ours"):
            dur = [self.svc.store.one("SELECT dur FROM items WHERE row=?", (rows[i],))[0] or 0 for i in out[k]]
            out["dur_" + k], out["cost_" + k] = sum(dur), round(sum(seconds(d, sec or PASS) for d in dur))
        begin, end = self.night(max(time.time(), self.off))
        return dict(out, measured=bool(sec), before=self.brief()["open"], settings=self.o, begin=begin, end=end)

    async def do_add(self, q, only):
        """Put scenes into the queue. Those that have a script of somebody else stay out; those with one of ours come in only with "again"."""
        a = await self.do_ask(q, only)
        rows = list((await self._rows(a["new"] + (a["ours"] if q.get("again") else []))).values())
        self.put(rows, vr=self._vr(q.get("vr")), front=bool(q.get("front")))
        self.trouble, self.again = None, 0.0
        if q.get("now"):
            self.now = True
        return dict(a, added=len(rows))

    @staticmethod
    def _vr(v):
        """A choice from the page, cleaned. None: find out."""
        if not v or v == "no":
            return v or None
        out = {"layout": str(v["layout"]), "lens": str(v["lens"])}
        if out["layout"] not in ("sbs", "tb", "mono") or out["lens"] not in video.LENSES:
            raise ValueError("no such kind of video")
        if v.get("yaw") is not None:
            out.update(yaw=min(180.0, max(-180.0, float(v["yaw"]))), pitch=min(90.0, max(-90.0, float(v.get("pitch") or 0))))
        return out

    async def do_scene(self, q, only):
        """Everything about one scene, for its page."""
        i = int(q["id"])
        row = (await self._rows([i])).get(i)
        if row is None:
            raise ValueError("Tag Review does not know this scene yet")
        s = (await self.svc.stash.gql("query($i: ID!) { findScene(id: $i) { interactive } }", {"i": str(i)}))["findScene"]
        return dict(await self.svc.fast(self._scene, row), interactive=bool(s and s["interactive"]))

    def _scene(self, row):
        db, x = self.svc.store, self.get(row)
        w, h, dur, path = db.one("SELECT w, h, dur, path FROM items WHERE row=?", (row,))
        sec, (begin, end) = db.get("funscript_pass"), self.night(max(time.time(), self.off))
        out = {"entry": x and self._entry(x), "vr": x and x["vr"], "found": None, "place": None, "script": None, "dur": dur, "upright": bool(w and h and h > w),
               "guess": video.vr_guess({"w": w, "h": h, "stereo": None, "spherical": False}, os.path.basename(path or "")) if w and h else None,
               "cost": round(seconds(dur or 0, sec or PASS)), "measured": bool(sec), "settings": self.o, "begin": begin, "end": end, "on": self.now}
        if x and x["state"] < DONE:
            out["place"] = db.one("SELECT COUNT(*) FROM funscripts WHERE state < 2 AND (state > ? OR state = ? AND place < ?)", (x["state"], x["state"], x["place"]))[0]
        s = self.script(row) if x and x["state"] == DONE else None
        if s:
            out.update(script=s["actions"], conf=s["conf"], found=s["vr"])
        return out

    async def do_view(self, q, only):
        """What the model would see of a VR video in this direction (a picture)."""
        row = self.svc.brain.rowof.get((1, int(q["id"])))
        vr = self._vr({k: q.get(k) for k in ("layout", "lens", "yaw", "pitch")})
        if row is None or vr is None or "yaw" not in vr:
            raise ValueError("no such picture")
        path = self.svc.store.one("SELECT path FROM items WHERE row=?", (row,))[0]
        return await asyncio.to_thread(video.view, path, max(0.0, float(q.get("t") or 0)), vr)

    async def do_drop(self, q, only):
        """Out of the queue, or out of the list of finished and failed ones. Scripts stay where they are."""
        for r in (await self._rows([int(i) for i in q["ids"]])).values():
            self._forget(r)
        return await self.do_state({}, None)

    def _forget(self, row):
        self.svc.store.x("DELETE FROM funscripts WHERE row=?", (row,))
        if row != self.row:                                          # otherwise the worker is asked to stop, and then it is deleted
            shutil.rmtree(self.folder(row), ignore_errors=True)

    async def do_first(self, q, only):
        """To the front of the queue."""
        row = (await self._rows([int(q["id"])]))[int(q["id"])]
        self.set(row, place=(self.svc.store.one("SELECT MIN(place) FROM funscripts WHERE state=0")[0] or 0) - 1)
        return await self.do_state({}, None)

    async def do_go(self, q, only):
        """Start now, or stop until the next night."""
        self.now, t = bool(q.get("on")), time.time()
        if self.now:
            self.trouble, self.again = None, 0.0
        else:
            begin, end = self.night(t)
            self.off = (end or t + 6 * 3600) if begin <= t else 0.0
        return await self.do_state({}, None)

    async def do_settings(self, q, only):
        new = dict(self.o)
        for k in ("night", "idle"):
            if k in q:
                new[k] = bool(q[k])
        for k in ("from", "until"):
            if k in q:
                new[k] = str(q[k] or "")
                clock(new[k], time.time())
        if "order" in q:
            if q["order"] not in ORDERS:
                raise ValueError("unknown order")
            new["order"] = q["order"]
        if "fill" in q:
            new["fill"] = [{k: str(f.get(k) or "") for k in ("id", "name", "mode")} for f in q["fill"] or ()]      # as the page shows them
        self.o, self.off, self.nothing = new, 0.0, 0.0
        self.svc.store.put("funscript", new)
        return await self.do_state({}, None)

    async def _mine(self, q):
        """A finished one: (scene, row, entry)."""
        i = int(q["id"])
        row = (await self._rows([i])).get(i)
        x = None if row is None else self.get(row)
        if not x or x["state"] != DONE:
            raise ValueError("there is no finished script of Tag Review for this scene")
        return row, x

    async def do_shift(self, q, only):
        """Write the script again, so many milliseconds later (or earlier) than the model said."""
        row, _ = await self._mine(q)
        if not self.script(row):
            raise ValueError("the strokes are no longer there, please make the script again")
        await self.deliver(row, min(2000, max(-2000, int(q["ms"]))))
        return await self.do_scene(q, None)

    async def do_delete(self, q, only):
        """The script next to the video goes away, if it is still the one from us."""
        row, _ = await self._mine(q)
        r = await self._stash("delete", row)
        self._forget(row)
        if r:
            await self._found(row, r["path"], False)
        return dict(await self.do_scene(q, None), interactive=False)      # Stash itself notices it a moment later


def size_of(folder):
    return sum(os.path.getsize(f) for f in glob.glob(os.path.join(folder, "*")) if os.path.isfile(f))
