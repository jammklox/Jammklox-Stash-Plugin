"""Work that takes longer than a page should wait for: with progress, and it can be stopped. Each kind has a line of its own."""

import asyncio
import collections
import itertools
import logging
import threading
import time

log = logging.getLogger("cwg")


class Stopped(Exception):
    pass


class Job:
    def __init__(self, i, kind, name, sign=None):
        self.id, self.kind, self.name, self.sign, self.state = i, kind, name, sign, "waiting"          # waiting, running, done, error or stopped
        self.done, self.total, self.result, self.error, self.code = 0, 0, None, "", None
        self.halt, self.task, self.began = threading.Event(), None, None

    def step(self, done=None, total=None):
        """Called by the work, also from a thread: how far it is. Raises Stopped if nobody wants it any more."""
        if self.halt.is_set():
            raise Stopped
        self.done = self.done + 1 if done is None else done
        self.total = self.total if total is None else total

    def row(self):
        left = None
        if self.state == "running" and self.done and self.total and self.began:
            left = round((time.monotonic() - self.began) / self.done * (self.total - self.done))
        return {"id": self.id, "kind": self.kind, "name": self.name, "state": self.state, "done": self.done, "total": self.total, "result": self.result, "error": self.error, "code": self.code, "left": left}


class Jobs:
    def __init__(self):
        self.all, self.n, self.lines = collections.OrderedDict(), itertools.count(int(time.time()) % 10 ** 6 * 100), {}

    def start(self, kind, work, name="", sign=None):
        """work(job) is a coroutine function; what it returns is the result for the page. sign: what makes it the same work. As long as that is
        being done, it is not begun a second time, for example after a double click."""
        for x in self.all.values() if sign else ():
            if (x.kind, x.sign) == (kind, sign) and x.state in ("waiting", "running") and not x.halt.is_set():
                return x
        j = Job(next(self.n), kind, name, sign)
        self.all[j.id] = j
        for i in [i for i, x in self.all.items() if x.state in ("done", "error", "stopped")][:-40]:
            del self.all[i]
        j.task = asyncio.create_task(self._run(j, work))
        return j

    async def _run(self, j, work):
        try:
            async with self.lines.setdefault(j.kind, asyncio.Lock()):
                j.step(0)
                j.state, j.began = "running", time.monotonic()
                j.result = await work(j)
                j.state = "done"
        except (Stopped, asyncio.CancelledError):
            j.state = "stopped"
        except Exception as exc:  # noqa: BLE001
            (log.info if isinstance(exc, ValueError) else log.exception)("%s: %s", j.kind, exc)
            j.state, j.error, j.code = "error", str(exc) or type(exc).__name__, getattr(exc, "code", None)

    def get(self, i):
        if int(i) not in self.all:
            raise ValueError("this job no longer exists")
        return self.all[int(i)]

    def stop(self, i):
        """It ends at its next step; the work inside a thread cannot be stopped from outside."""
        j = self.get(i)
        j.halt.set()
        if j.state == "waiting":
            j.task.cancel()
            j.state = "stopped"                          # it may never have begun, then nothing else says so

    def table(self, kinds=None):
        return [j.row() for j in self.all.values() if not kinds or j.kind in kinds]

    async def end(self):
        for j in self.all.values():
            j.halt.set()
            if j.task and not j.task.done():
                j.task.cancel()
        await asyncio.gather(*(j.task for j in self.all.values() if j.task), return_exceptions=True)
        for j in self.all.values():
            j.state = "stopped" if j.state in ("waiting", "running") else j.state
