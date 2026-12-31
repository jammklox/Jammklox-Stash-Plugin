"""When and what to scan: amount, order, time window, "only while nobody is viewing".

Two things do not wait for that: new imports (rush) and scenes that somebody wants to set markers in (close). They jump the
queue of a running or paused scan, and without a scan they get a short run of their own (an errand).
"""

import asyncio
import collections
import datetime
import glob
import json
import logging
import os
import shutil
import struct
import sys
import time

import numpy as np

from .config import SERVICE_DIR
from .feats import DIM
from .filters import Gone
from .stash import StashError

log = logging.getLogger("tag-review")
DEFAULTS = {"what": "both", "order": "new", "limit": 0, "from": "", "until": "", "daily": False, "idle": True, "look": True, "describe": False,
            "device": "auto", "cores": 3, "folder": "", "filter": []}
ORDERS = ("new", "old", "random", "views", "untagged")
CLOSE, STEP = 240, 2.0       # a close look at a scene: a frame every two seconds, but not more than so many ...
PATIENCE = 90                # ... and not longer than about so many seconds
LINGER = 120                 # so long the scanner stays ready after a close look: the next one usually follows


def clock(text, after):
    """Next time the clock shows HH:MM after the given moment."""
    if not text:
        return None
    h, m = (int(x) for x in text.split(":"))
    d = datetime.datetime.fromtimestamp(after)
    t = d.replace(hour=h, minute=m, second=0, microsecond=0)
    return (t if t > d else t + datetime.timedelta(days=1)).timestamp()


def check(o):
    """Options from the page, cleaned. Raises ValueError."""
    out = dict(DEFAULTS)
    for k, v in (o or {}).items():
        if k in out:
            out[k] = type(out[k])(v) if v is not None else out[k]
    for k in ("from", "until"):
        if out[k]:
            clock(out[k], time.time())
    if out["what"] not in ("pictures", "scenes", "both") or out["order"] not in ORDERS:
        raise ValueError("unknown option")
    if out["daily"] and not (out["from"] and out["until"]):
        raise ValueError("every day needs a start and an end time")
    if not (out["look"] or out["describe"]):
        raise ValueError("choose what the scan should do")
    out["limit"], out["cores"] = max(0, out["limit"]), min(max(1, out["cores"]), os.cpu_count() or 4)
    out["filter"] = [str(k) for k in out["filter"]]
    return out


class Viewer:
    """Somebody is viewing as long as an open, visible Stash tab reports in."""

    def __init__(self, minutes=5):
        self.minutes, self.last = minutes, None

    def seen(self):
        self.last = time.time()

    def active(self):
        return self.last is not None and time.time() - self.last < self.minutes * 60


class LookEngine:
    """The worker process: fingerprints and faces. Jobs are rows, or -1 - row for a close look at a scene."""
    name = "look"

    def __init__(self, svc, opts):
        self.svc, self.o, self.proc, self.device, self.jobs = svc, opts, None, None, {}

    room = property(lambda self: 12)

    def cost(self, row):
        return self.room if row < 0 else 4 if self.svc.brain.kind[row] == 1 else 1

    async def start(self):
        if self.proc and self.proc.returncode is None:
            return
        self.jobs = {}
        if self.svc.describer.running():                      # both together are too much for a small graphics card
            for _ in range(120):
                if not self.svc.describer.asked:              # somebody waits for a text: let it finish
                    break
                await asyncio.sleep(0.5)
            await self.svc.describer.stop()
        await self.svc.funscript.room(self)
        dev = self.o["device"]
        if dev == "auto":
            dev = self.svc.store.get("device") or "auto"
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "tagreview.worker", "--models", self.svc.cfg.model_dir, "--device", dev, "--threads", str(self.o["cores"]),
            cwd=SERVICE_DIR, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=1 << 26)
        head, _ = await asyncio.wait_for(self._read(), 300)
        self.device = head["device"]
        if self.o["device"] == "auto":
            self.svc.store.put("device", self.device)
        log.info("scanner runs on %s", self.device)

    async def _read(self):
        a, b = struct.unpack("<II", await self.proc.stdout.readexactly(8))
        return json.loads(await self.proc.stdout.readexactly(a)), await self.proc.stdout.readexactly(b)

    async def submit(self, key):
        b, c, row = self.svc.brain, self.svc.cfg, key if key >= 0 else -1 - key
        kind, mid = int(b.kind[row]), int(b.id[row])
        path = self.svc.store.one("SELECT path FROM items WHERE row=?", (row,))[0]
        job = {"row": key, "kind": kind, "full": path, "faces": self.svc.settings["faces"], "key": c.api_key, "frames": 24}
        if key < 0:
            job.update(faces=False, frames=CLOSE, step=STEP, biggest=480, limit=PATIENCE)
        if kind == 0:
            job["url"] = "%s/image/%d/thumbnail" % (c.stash_url, mid)
        self.jobs[key] = job
        self.proc.stdin.write((json.dumps(job) + "\n").encode())
        await self.proc.stdin.drain()

    async def reference(self, pid, img):
        self.proc.stdin.write((json.dumps({"ref": pid, "url": self.svc.cfg.stash_url + img, "key": self.svc.cfg.api_key}) + "\n").encode())
        await self.proc.stdin.drain()

    async def next(self):
        """(row, error or None, result)"""
        head, pay = await self._read()
        if head.get("ref") is not None:
            return None, head.get("err"), (head["ref"], np.frombuffer(pay, "<f2") if head.get("n") else None, head.get("box"))
        self.jobs.pop(head["row"], None)
        if head.get("err"):
            return head["row"], head["err"], None
        n = head["n"]
        X = np.frombuffer(pay[:n * DIM * 2], "<f2").reshape(n, DIM)
        E = np.frombuffer(pay[n * DIM * 2:], "<f2").reshape(-1, 512)
        return head["row"], None, (head, X, E)

    async def stop(self):
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 10)
            except TimeoutError:
                self.proc.kill()
        self.proc = None
        self.svc.funscript.guests.discard(self)


class TextEngine:
    """The describing model; a few requests at the same time."""
    name = "describe"

    def __init__(self, svc, opts):
        self.svc, self.o, self.done, self.tasks = svc, opts, asyncio.Queue(), set()
        self.jobs, self.device = {}, None

    room = property(lambda self: self.svc.describer.slots)

    def cost(self, row):
        return 1

    async def start(self):
        dev = self.o["device"] if self.o["device"] != "auto" else self.svc.store.get("device") or "gpu"
        self.svc.describer.scan = True
        await self.svc.funscript.room(self)
        await self.svc.describer.start(dev != "cpu", self.o["cores"])
        self.device = "cpu" if dev == "cpu" else "gpu"

    async def submit(self, row):
        self.jobs[row] = True

        async def run():
            try:
                text = await self.svc.describe_row(row)
                await self.done.put((row, None if text else "empty answer", text))
            except Exception as exc:  # noqa: BLE001
                await self.done.put((row, "%s: %s" % (type(exc).__name__, str(exc)[:160]), None))
        t = asyncio.create_task(run())
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    async def next(self):
        r = await self.done.get()
        self.jobs.pop(r[0], None)
        return r

    async def stop(self):
        for t in list(self.tasks):
            t.cancel()
        self.svc.describer.scan = False
        if self.svc.describer.idle():                         # otherwise the page still needs it
            await self.svc.describer.stop()
        self.svc.funscript.guests.discard(self)


class Scan:
    def __init__(self, svc):
        self.svc, self.task, self.engine = svc, None, None
        self.opts, self.s = dict(DEFAULTS), {"state": "idle"}
        self.halt = False
        self.rush, self.close, self.refs = {}, {}, False         # rows that do not wait, the first one first | new profile pictures are waiting
        self.errand, self.give = None, False                     # a run only for them; give: a scan starts and takes over
        self.quick = {"total": 0, "done": 0, "failed": 0}

    def status(self):
        s = dict(self.s, opts=self.opts, only=[self.svc.filters.sets[k]["name"] for k in self.opts["filter"] if k in self.svc.filters.sets])
        t = self.times if self.s["state"] in ("running", "paused") else ()
        if len(t) > 3 and t[-1] > t[0]:
            s["per_min"] = round(60 * (len(t) - 1) / (t[-1] - t[0]), 1)
            s["left_s"] = round((s["total"] - s["done"] - s["failed"]) * (t[-1] - t[0]) / (len(t) - 1))
        s["temp"] = self.temperature()
        s["quick"] = dict(self.quick, left=self.quick["total"] - self.quick["done"] - self.quick["failed"])
        s["close"] = len(self.close) + sum(k < 0 for k in (self.engine.jobs if self.engine else ()))
        return s

    times = ()

    @staticmethod
    def temperature():
        for f in glob.glob("/sys/class/drm/card*/device/hwmon/hwmon*/temp1_input"):
            try:
                return round(int(open(f).read()) / 1000)
            except (OSError, ValueError):
                pass
        return None

    async def start(self, opts, left=None):
        if self.task and not self.task.done():
            raise ValueError("a scan is already running")
        self.opts = check(opts)
        if self.opts["describe"] and not self.svc.describer.available():
            raise ValueError("the describing model is not installed")
        self.svc.store.put("scan", dict(self.opts, active=True))
        self.left = {} if left is None else left                 # amount still allowed per phase
        self.svc.store.put("scan_left", self.left)
        self.halt = False
        self.s = {"state": "starting", "done": 0, "failed": 0, "total": 0, "phase": "look", "started": time.time()}
        self.task = asyncio.create_task(self._guard())

    async def stop(self):
        self.halt = True
        self.svc.store.put("scan", dict(self.opts, active=False))
        if self.task:
            await asyncio.wait([self.task], timeout=30)

    async def resume(self):
        """After a restart of the service: go on with a scan that was not finished."""
        o = self.svc.store.get("scan") or {}
        if o.pop("active", False):
            if o.get("until") and not o.get("daily"):
                end = self.svc.store.get("scan_until")
                if end and end < time.time():
                    return
            await self.start(o, self.svc.store.get("scan_left") if o.get("limit") else None)

    def hurry(self, rows=(), close=(), anyway=False):
        """Look at these at once, whatever else is going on: new imports, or some scenes closely. anyway: new profile pictures are waiting."""
        busy = self.engine.jobs if self.engine else {}
        if not self.quick["total"] > self.quick["done"] + self.quick["failed"]:
            self.quick = {"total": 0, "done": 0, "failed": 0}
        for r in rows:
            if r not in self.rush and r not in busy:
                self.rush[r] = True
                self.quick["total"] += 1
        self.close.update({r: True for r in close if -1 - r not in busy})
        self.refs = self.refs or anyway
        if self._waiting() and not any(t and not t.done() for t in (self.task, self.errand)):
            self.errand = asyncio.create_task(self._errand())

    def _waiting(self):
        return bool(self.rush or self.close or self.refs)

    def _calm(self):
        self.rush, self.close, self.refs = {}, {}, False

    async def _errand(self):
        try:
            await self._phase("look", LookEngine, errand=True, linger=LINGER)
        except asyncio.CancelledError:                               # the service ends
            self._calm()
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("could not look at the urgent ones: %r", exc)
            self.quick.update(error=str(exc)[:300], total=self.quick["done"] + self.quick["failed"])
            for r in self.close:
                await self.svc.closeup(r, None, str(exc)[:300])
            self._calm()                                         # not again and again: the next import or click tries it once more
        finally:
            if self.engine:
                await self.engine.stop()
                self.engine = None
            self._again()

    def _again(self):
        """Something urgent came in while the scanner was being put away: hurry() did not start anything then, because this run was not over yet."""
        if self._waiting():
            asyncio.get_running_loop().call_later(0.1, self.hurry)

    async def lend(self):
        """The page wants to use the graphics card for a moment. A scanner that only waits makes room; False: it is at work."""
        e = self.engine
        if self.s["state"] in ("starting", "running") and self.s.get("phase") == "look" or self.rush or self.close:
            return False
        if e and e.name == "look" and e.jobs:
            return False
        if e and e.name == "look" and not e.jobs:
            await e.stop()
        return True

    def rows(self, phase, only=None):
        """What is still to do, in the wanted order. only: what the chosen filters match."""
        b, o = self.svc.brain, self.opts
        have = [r for (r,) in self.svc.store.q("SELECT row FROM descs")] if phase == "describe" else []
        with b.lock:
            n = b.n
            m = ~b.gone[:n] & ~b.skip[:n]
            if o["what"] != "both":
                m &= b.kind[:n] == (0 if o["what"] == "pictures" else 1)
            if phase == "look":
                m &= b.state[:n] == 0
            else:
                m &= b.state[:n] == 1
                m[have] = False
            if o["folder"]:
                m &= np.isin(b.folder[:n], [i for p, i in b.folders.items() if p.startswith(o["folder"])])
            r = np.flatnonzero(b.both(m, only))
            key = {"new": lambda: -b.created[r], "old": lambda: b.created[r], "views": lambda: -b.views[r].astype(float),
                   "random": lambda: np.random.default_rng(5).random(len(r)), "untagged": lambda: b.tagged[r] * 1e12 - b.created[r]}[o["order"]]()
            r = r[np.argsort(key, kind="stable")]
        return r[:self.left.get(phase, o["limit"])] if o["limit"] else r

    async def _guard(self):
        try:
            if self.errand and not self.errand.done():               # it finishes what it has in work, the rest is done here
                self.give = True
                await asyncio.wait([self.errand])
            self.give = False
            for phase, eng in (("look", LookEngine), ("describe", TextEngine)):
                if self.opts[phase] and not self.halt and self.s.get("why") != "time":
                    await self._phase(phase, eng)
            self.s["state"] = "stopped" if self.halt else "done"
            if not self.halt:
                self.svc.store.put("scan", dict(self.opts, active=False))
        except asyncio.CancelledError:                               # the service ends
            self._calm()
            raise
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, (Gone, StashError)):
                log.warning("scan stopped: %s", exc)
            else:
                log.exception("scan failed")
            self.s.update(state="error", why=str(exc)[:300])
        finally:
            if self.engine:
                await self.engine.stop()
                self.engine = None
            self.s["ended"] = time.time()
            self._again()

    async def _phase(self, phase, Eng, errand=False, linger=0):
        """Work through everything that is to do in one phase. errand: only the urgent ones, without the rules of a scan."""
        look, s = phase == "look", {} if errand else self.s
        o = dict(DEFAULTS, idle=False, cores=self.opts["cores"], device=self.opts["device"]) if errand else self.opts
        rows = []
        if not errand:
            only = await self.svc.filters.pick(o["filter"], 0)            # asked now, not when the scan was planned
            rows = [int(r) for r in await asyncio.to_thread(self.rows, phase, only)]
            s.update(phase=phase, total=len(rows), done=0, failed=0)
        if look:
            await self._references(o, s, errand)
        if not rows and not (look and (self.rush or self.close)):
            return
        todo, tries, streak = collections.deque(rows), collections.Counter(), 0
        suspect, guilty = set(), []             # in work when the scanner died: tried again alone | died alone twice
        now = time.time()
        begin = clock(o["from"], now) if o["from"] else now
        end = clock(o["until"], begin if o["from"] else now)
        if o["from"] and o["until"]:                                    # already inside today's window?
            e = clock(o["until"], now)
            b0 = clock(o["from"], e - 86400)
            if b0 <= now < e:
                begin, end = now, e
        if not errand:
            self.svc.store.put("scan_until", end)
            self.times = collections.deque(maxlen=120)
        eng = self.engine = Eng(self.svc, o)
        idle_since, got, urgent, ready = None, None, set(), 0.0          # urgent: those in work that jumped the queue; ready: stay until then
        faces = 0                                                        # profile pictures in work

        def first(wait):
            """What comes next: (where it waits, its number for the scanner)."""
            if look and self.close:
                return self.close, -1 - next(iter(self.close))
            if look and self.rush:
                return self.rush, next(iter(self.rush))
            while todo and not wait:
                if todo[0] not in eng.jobs and not (look and self.svc.brain.state[todo[0]]):
                    return todo, todo[0]
                todo.popleft()                                         # it was urgent and is done already
                s["done"] += 1
            return None, None

        async def fill(wait):
            """Give the scanner as much as it can take. What was in work when it died is tried alone."""
            while sum(eng.cost(r) for r in eng.jobs) < eng.room:
                src, key = first(wait)
                if src is None or eng.jobs and (key in suspect or suspect & eng.jobs.keys()):
                    return
                if src is todo:
                    todo.popleft()
                else:
                    del src[key if key >= 0 else -1 - key]
                    urgent.add(key)
                await eng.submit(key)

        def back(keys):
            for k in reversed(keys):
                if k not in urgent:
                    todo.appendleft(k)
                elif k < 0:
                    self.close = {-1 - k: True, **self.close}
                else:
                    self.rush = {k: True, **self.rush}
        try:
            while True:
                now = time.time()
                wait = ""
                if self.give if linger else self.halt:
                    break
                hurry = self._waiting()
                if not (todo or eng.jobs or faces or look and hurry):
                    if now >= ready:
                        break
                    await asyncio.sleep(0.3)
                    continue
                if now < begin:
                    wait = "time"
                elif end and now >= end:
                    if not o["daily"]:
                        s["why"] = "time"
                        break
                    begin, end = clock(o["from"], now), None
                    end = clock(o["until"], begin)
                    self.svc.store.put("scan_until", end)
                    wait = "time"
                elif self.svc.funscript.wants:
                    wait = "funscript"
                elif o["idle"] and self.svc.viewer.active():
                    wait = "viewer"
                elif shutil.disk_usage(self.svc.cfg.data_dir).free < 2e9:
                    raise RuntimeError("less than 2 GB free on the disk with the data folder")
                if hurry and not look:                                    # descriptions make room for them
                    if not eng.jobs:
                        await eng.stop()
                        await self._phase("look", LookEngine, errand=True)
                        self.engine = eng
                        continue
                elif wait and not eng.jobs and not faces and not hurry:
                    s.update(state="paused", why=wait, begin=begin if wait == "time" else None)
                    self.times.clear()
                    idle_since = idle_since or now
                    if now - idle_since > (600 if wait == "viewer" else 5):
                        await eng.stop()                                  # give the memory back
                    await asyncio.sleep(1)
                    continue
                try:
                    if hurry or not wait if look else not (wait or hurry):
                        await eng.start()
                        if not wait:
                            idle_since = None
                            s.update(state="running", why="", device=eng.device)
                        await fill(wait)
                        if look and self.refs:
                            self.refs = False
                            lst = await asyncio.to_thread(self.svc.missing_references) if self.svc.settings["faces"] else []
                            for pid, img in lst[:60]:
                                await eng.reference(pid, img)
                                faces += 1
                    if not eng.jobs and not faces and not got:           # there was nothing to do after all
                        await asyncio.sleep(0.3)
                        continue
                    got = got or asyncio.ensure_future(eng.next())
                    d, _ = await asyncio.wait([got], timeout=2)
                    if not d:
                        continue
                    row, err, res = got.result()
                    got = None
                except (asyncio.IncompleteReadError, BrokenPipeError, ConnectionResetError):
                    got, faces = None, 0                                 # the process died: find the guilty item
                    streak += 1
                    lost = list(eng.jobs)
                    log.warning("the scanner stopped unexpectedly (%d items in work), starting it again", len(lost))
                    await eng.stop()
                    eng.jobs.clear()
                    if len(lost) == 1:
                        tries[lost[0]] += 1
                    if len(lost) == 1 and tries[lost[0]] >= 2:
                        guilty += lost
                    else:
                        suspect.update(lost)
                        back(lost)
                    if streak >= 4 and phase == "look" and str(eng.device).startswith("gpu"):      # nothing works any more: not the files' fault
                        log.warning("the graphics card seems unreliable, going on with the processor")
                        self.opts["device"] = eng.o["device"] = "cpu"
                        back(guilty)
                        guilty, streak = [], 0
                        tries.clear()
                    elif streak >= 10:
                        guilty = []
                        raise RuntimeError("the scanner crashes again and again, see the log")
                    continue
                streak = 0
                suspect.discard(row)
                await self._skip(guilty, s, urgent)
                count = self.quick if row in urgent else s
                urgent.discard(row)
                if row is None:
                    faces -= 1
                    await self.svc.got_reference(*res, err)
                    self.svc.people.dirty = True                         # compares all faces with it soon
                elif row < 0:
                    ready = time.time() + linger
                    await self.svc.closeup(-1 - row, res, err)
                elif err:
                    count["failed"] += 1
                    await (self.svc.failed(row, err) if look else asyncio.sleep(0))
                else:
                    count["done"] += 1
                    if count is s:
                        self.times.append(time.time())
                    if o["limit"]:
                        self.left[phase] = len(rows) - s["done"] - s["failed"]
                        if s["done"] % 20 == 0 or not todo:
                            self.svc.store.put("scan_left", self.left)
                    await (self.svc.looked(row, res) if look else self.svc.described(row, res))
                    if look and not (todo or eng.jobs or self.rush) and linger:
                        await self.svc.scan_flush(phase)                  # nobody should have to wait until the scanner is put away
            await self._skip(guilty, s, urgent)
        finally:
            if got:
                got.cancel()
            back(list(eng.jobs))
            await eng.stop()
            await self.svc.scan_flush(phase)

    async def _skip(self, guilty, s, urgent):
        while guilty:
            k = guilty.pop()
            if k < 0:
                await self.svc.closeup(-1 - k, None, "crashed the scanner")
                continue
            (self.quick if k in urgent else s)["failed"] += 1
            await self.svc.failed(k, "crashed the scanner")

    async def _references(self, o, s, errand):
        """Profile pictures that are new or changed. All of them at once (after the installation) are left to a scan."""
        self.refs = False
        lst = await asyncio.to_thread(self.svc.missing_references, not errand)
        if not lst or not self.svc.settings["faces"] or errand and len(lst) > 60:
            return
        eng = LookEngine(self.svc, o)
        s.update(state="running", why="profiles")
        try:
            await eng.start()
            s["device"] = eng.device
            for i in range(0, len(lst), 20):
                s["refs"] = [i, len(lst)]
                if self.halt and not errand:
                    break
                for pid, img in lst[i:i + 20]:
                    await eng.reference(pid, img)
                for _ in lst[i:i + 20]:
                    _, err, res = await asyncio.wait_for(eng.next(), 120)
                    await self.svc.got_reference(*res, err)
        finally:
            await eng.stop()
        await self.svc.slow(self.svc.people.rebuild)
        s["why"] = ""
