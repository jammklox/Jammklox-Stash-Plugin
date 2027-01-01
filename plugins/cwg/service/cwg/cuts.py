"""Cutouts: made once per picture, kept, corrected by hand if needed, and used again and again.

A cutout is only a mask (8 bit, PNG, long side 1280 at most). The pixels always come from the original, so a cutout costs little
space and has the full resolution. The mask is fitted to the original's edges when it is drawn (render.py).
"""

import asyncio
import collections
import io
import json
import logging
import os
import sys
import time

import numpy as np
from PIL import Image

from . import masks as K
from . import models, pipe
from .config import SERVICE_DIR
from .media import NoPicture
from .neighbors import PARTS
from .rules import text_reason
from .sources import Blocked, overlap

log = logging.getLogger("cwg")
IDLE = 180                       # seconds without work until the worker process ends (it needs about 1 GB)
ALL = 99                         # the number of the cutout with everybody in the picture, if there is more than one person
OWN = 100                        # numbers of cutouts the user has made with clicks start here


class Cuts:
    def __init__(self, cfg, store, sources, media, settings):
        self.cfg, self.store, self.sources, self.media, self.settings = cfg, store, sources, media, settings
        self.proc, self.gate, self.last = None, asyncio.Lock(), 0.0
        self.waiting, self.running = 0, {}               # people at the page come before the night job
        self.kept = collections.OrderedDict()            # (picture, who, rev) -> mask
        self.night = {"state": "off", "done": 0, "left": 0, "why": ""}
        self.task = self.idle = None
        self.speed = store.get("speed")                  # seconds per picture, measured

    # ------------------------------------------------------------------ worker
    async def _ask(self, head, im, urgent=True):
        """One job for the worker. Starts it if needed, once more if it has died."""
        if not models.there(self.cfg.model_dir):
            raise ValueError("the models are not there yet: run setup.sh again")
        self.waiting += urgent
        try:
            async with self.gate:
                for go in range(2):
                    if self.proc is None or self.proc.returncode is not None:
                        env = dict(os.environ, PYTHONPATH=SERVICE_DIR, PYTHONDONTWRITEBYTECODE="1", ORT_DISABLE_TELEMETRY="1")
                        self.proc = await asyncio.create_subprocess_exec(*self.command(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, env=env, limit=1 << 26)
                    try:
                        self.proc.stdin.write(pipe.pack(dict(head, w=im.width, h=im.height), im.tobytes()))
                        await self.proc.stdin.drain()
                        res, data = await asyncio.wait_for(pipe.receive(self.proc.stdout), 240)
                        break
                    except (OSError, asyncio.IncompleteReadError, TimeoutError) as exc:
                        await self._end()
                        if go:
                            raise ValueError("the outline finder has stopped (%s)" % (type(exc).__name__)) from exc
                self.last = time.monotonic()
                if self.idle is None or self.idle.done():
                    self.idle = asyncio.create_task(self._idle())
        finally:
            self.waiting -= urgent
        if res.get("error"):
            raise ValueError(res["error"])
        out, at = [], 0
        for n in res["bytes"]:
            out.append(data[at:at + n])
            at += n
        return res, out

    def command(self):
        nice = ["nice", "-n", "10"] if os.name == "posix" else []
        return [*nice, sys.executable, "-m", "cwg.worker", self.cfg.model_dir, "--threads", str(self.settings["threads"])]

    async def _end(self):
        p, self.proc = self.proc, None
        if p and p.returncode is None:
            try:
                p.kill()
            except ProcessLookupError:
                pass
            await p.wait()

    async def _idle(self):
        while self.proc is not None:
            await asyncio.sleep(max(1.0, self.last + IDLE - time.monotonic()))
            if time.monotonic() - self.last >= IDLE and not self.gate.locked():
                await self._end()

    async def stop(self):
        for t in (self.task, self.idle):
            if t:
                t.cancel()
        await self._end()

    # ------------------------------------------------------------------ files
    def file(self, pic, who, first=False):
        return os.path.join(self.cfg.cut_dir, "%03d" % (pic % 1000), "%d_%d%s.png" % (pic, who, "_first" if first else ""))

    def _write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "wb") as fh:
            fh.write(data)
        os.replace(path + ".part", path)

    def _row(self, pic, who, a, points=None, perf=0, own=0, data=b"", others=(), part=None):
        """Notes about one mask in the database. Returns False (and stores nothing) if there is nothing in it."""
        b = K.bounds(a, 0.3)
        if b is None or float(a.mean()) < 0.0005:
            return False
        h, w = a.shape
        x0, y0, x1, y1 = (int(round(v * s)) for v, s in zip(b, (w, h, w, h)))
        side = [float((a[y0:y1, 0] > 0.5).mean()) if x0 <= 1 else 0.0, float((a[0, x0:x1] > 0.5).mean()) if y0 <= 1 else 0.0,
                float((a[y0:y1, -1] > 0.5).mean()) if x1 >= w - 1 else 0.0, float((a[-1, x0:x1] > 0.5).mean()) if y1 >= h - 1 else 0.0]
        now = time.time()
        old = self.store.one("SELECT rev, points, perf, part FROM cuts WHERE pic=? AND who=?", (pic, who))
        self.store.x("INSERT OR REPLACE INTO cuts (pic, who, box, points, area, edges, neat, perf, made, used, bytes, own, rev, hidden, part) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
                     (pic, who, json.dumps(b), json.dumps(points) if points is not None else old[1] if old else None, round(float(a.mean()), 5), json.dumps([round(v, 3) for v in side]), 1.0 if own else round(K.neat(a) * (1 - min(0.9, 1.5 * K.touching(a, others))), 3),
                      perf or (old[2] if old else 0), now, now, len(data), own, old[0] + 1 if old else 1, part or (old[3] if old and part is None else None)))
        return True

    # ------------------------------------------------------------------ making
    async def of(self, pic, make=True, urgent=True):
        """The cutouts of a picture, biggest first, everybody together last. make: if nobody has looked at it yet, do it now (2 to 3 seconds)."""
        if self.store.one("SELECT 1 FROM looked WHERE pic=?", (pic,)) is None and make:
            t = self.running.get(pic)
            if t is None:
                t = self.running[pic] = asyncio.create_task(self._look(pic, urgent))
                t.add_done_callback(lambda _: self.running.pop(pic, None))
            await asyncio.shield(t)
        return self.list([pic]).get(pic, [])

    async def _look(self, pic, urgent):
        await self.sources.check([pic])
        try:
            im = await self.media.small(pic, K.WORK)
        except NoPicture as exc:
            self.store.x("INSERT OR REPLACE INTO looked VALUES (?, 0, ?, ?)", (pic, time.time(), str(exc)[:200]))
            return
        t, cold = time.monotonic(), self.proc is None or self.proc.returncode is not None
        res, files = await self._ask({"do": "look"}, im, urgent)
        t = time.monotonic() - t
        if not cold:                                     # the first one also loads the models
            self.speed = round(t if self.speed is None else 0.8 * self.speed + 0.2 * t, 2)
            self.store.put("speed", self.speed)
        perfs = self._whose(pic, res["people"], im.size)
        masks = [np.asarray(Image.open(io.BytesIO(d)), np.float32) / 255 for d in files]
        with self.store:
            n = 0
            for who, (q, data, a) in enumerate(zip(res["people"], files, masks)):
                if self._row(pic, who, a, q["points"], perfs[who], data=data, others=masks[:who] + masks[who + 1:]):
                    self._write(self.file(pic, who), data)
                    n += 1
            if n > 1:
                a, out = np.max(masks, 0), io.BytesIO()
                Image.fromarray((a * 255 + 0.5).astype(np.uint8)).save(out, "PNG", compress_level=4)
                self._row(pic, ALL, a, data=out.getvalue())
                self._write(self.file(pic, ALL), out.getvalue())
            self.store.x("INSERT OR REPLACE INTO looked VALUES (?, ?, ?, NULL)", (pic, n, time.time()))

    def _whose(self, pic, people, size):
        """Which performer is which body? By the faces the other plugins know, or because there is only one."""
        names = [r[0] for r in self.store.q("SELECT perf FROM pic_perfs WHERE pic=?", (pic,))]
        if len(names) == 1 and len(people) == 1:
            return names
        known = [(json.loads(b), p) for b, p in self.store.q("SELECT box, perf FROM faces WHERE pic=? AND perf>0", (pic,))]
        known += [([x, y, x + w, y + h], p) for b, p in self.store.q("SELECT boxes, perf FROM parts WHERE pic=? AND part='face' AND perf>0 AND alone=1", (pic,)) for x, y, w, h in json.loads(b)[:1]]
        out = []
        for q in people:
            head = K.head_of([[p[0] * size[0], p[1] * size[1], p[2]] for p in q["points"]])
            hit = 0
            if head:
                x, y, r = head[0] / size[0], head[1] / size[1], head[2]
                box = [x - 0.6 * r / size[0], y - 0.8 * r / size[1], x + 0.6 * r / size[0], y + 0.8 * r / size[1]]
                best = max(((overlap(box, b), p) for b, p in known if p in names), default=(0, 0))
                hit = best[1] if best[0] > 0.15 and best[1] not in out else 0
            out.append(hit)
        return out

    # ------------------------------------------------------------------ reading
    def list(self, pics, hidden=0):
        out = {}
        for r in self.store.within("SELECT pic, who, box, points, area, edges, perf, own, rev, neat, part FROM cuts WHERE hidden<=" + str(hidden) + " AND pic IN (%s) ORDER BY who=99, area DESC", pics):
            out.setdefault(r[0], []).append({"pic": r[0], "who": r[1], "box": json.loads(r[2]), "points": json.loads(r[3]) if r[3] else None, "area": r[4], "edges": json.loads(r[5]), "perf": r[6], "own": bool(r[7]), "rev": r[8], "neat": r[9], "part": r[10]})
        return out

    def get(self, pic, who):
        """One cutout, also a hidden one: saved designs may still use it."""
        return next((c for c in self.list([pic], 1).get(pic, ()) if c["who"] == who), None)

    def revs(self, pairs):
        """A number that is another one as soon as one of these cutouts has been changed."""
        have = {(p, w): r for p, w, r in self.store.within("SELECT pic, who, rev FROM cuts WHERE pic IN (%s)", {p for p, _ in pairs})}
        return sum(have.get(x, 0) for x in pairs)

    def mask(self, pic, who):
        """The mask as a picture in mode L. The caller must not change it."""
        r = self.store.one("SELECT rev FROM cuts WHERE pic=? AND who=?", (pic, who))
        if r is None:
            raise ValueError("there is no such cutout")
        key = (pic, who, r[0])
        m = self.kept.get(key)
        if m is None:
            try:
                with Image.open(self.file(pic, who)) as im:
                    m = im.convert("L")
            except OSError as exc:                       # somebody has emptied the folder: it is made again when it is needed
                self._delete([(pic, who)])
                self.store.x("DELETE FROM looked WHERE pic=? AND NOT EXISTS (SELECT 1 FROM cuts WHERE pic=? AND who<?)", (pic, pic, OWN))
                raise ValueError("the file of this cutout is missing") from exc
            self.kept[key] = m
            while len(self.kept) > 120:
                self.kept.popitem(last=False)
        return m

    def touch(self, pairs):
        self.store.many("UPDATE cuts SET used=? WHERE pic=? AND who=?", [(time.time(), p, w) for p, w in pairs])

    def browse(self, q, n=60, skip=0):
        """Stored cutouts for the page: q.perfs, q.own, q.parts (parts cut out by hand), q.full (nothing cut off by the picture's border),
        q.rough (also those that the generator does not use because they do not look clean)."""
        w, a = ["c.hidden=0", "p.out IS NULL"], []
        if q.get("perfs"):
            w.append("c.perf IN (%s)" % ",".join("?" * len(q["perfs"])))
            a += [int(x) for x in q["perfs"]]
        if not q.get("rough"):
            w.append("c.neat>=%s" % K.CLEAN)
        if q.get("own"):
            w.append("c.own=1")
        if q.get("parts"):
            w.append("c.part IN (%s)" % ",".join("?" * len(q["parts"])))
            a += [str(x) for x in q["parts"]]
        if q.get("full"):
            w.append("c.edges='[0.0, 0.0, 0.0, 0.0]'")
        if self.sources.trouble or self.sources.rules is None:
            w.append("0")
        sql = " FROM cuts c JOIN pics p ON p.id=c.pic WHERE " + " AND ".join(w)
        rows = self.store.q("SELECT c.pic, c.who" + sql + " ORDER BY c.made DESC, c.pic, c.who LIMIT ? OFFSET ?", [*a, n, skip])
        full = self.list({r[0] for r in rows})
        return {"n": self.store.one("SELECT count(*)" + sql, a)[0], "cuts": [c for p, who in rows for c in full.get(p, ()) if c["who"] == who]}

    # ------------------------------------------------------------------ by hand
    async def click(self, pic, points, box=None):
        """What MobileSAM finds at these points: the mask as PNG, nothing is stored."""
        await self.sources.check([pic])
        im = await self.media.small(pic, K.WORK)
        _, files = await self._ask({"do": "click", "key": pic, "points": points, "box": box}, im)
        return files[0]

    async def save(self, pic, who, data, perf=0, part=None):
        """A mask from the page (PNG): a corrected one, or a new one (who = None). part: which part of the body it is, "" = somebody as a
        whole, None = as before. Returns its number."""
        await self.sources.check([pic])
        im = await self.media.small(pic, K.WORK)
        try:
            with Image.open(io.BytesIO(data)) as m:
                if m.width * m.height > 4_000_000:
                    raise ValueError("this mask is too big")
                m = (m.getchannel("A") if m.mode == "RGBA" else m.convert("L")).resize(im.size, Image.BILINEAR)
        except (OSError, SyntaxError) as exc:
            raise ValueError("this is no mask") from exc
        if who is None:
            who = max(OWN - 1, *(r[0] for r in self.store.q("SELECT who FROM cuts WHERE pic=?", (pic,))), OWN - 1) + 1
        elif not self.store.one("SELECT 1 FROM cuts WHERE pic=? AND who=?", (pic, who)):
            raise ValueError("there is no such cutout")
        out = io.BytesIO()
        m.save(out, "PNG", compress_level=6)
        first, now = self.file(pic, who, True), self.file(pic, who)
        if who < OWN and not os.path.exists(first) and os.path.exists(now):
            self._write(first, open(now, "rb").read())                                  # to go back to what was found automatically
        if not self._row(pic, who, np.asarray(m, np.float32) / 255, perf=perf, own=1, data=out.getvalue(), part=self.named(part)):
            raise ValueError("there is nothing in this mask")
        self.sources.pools.clear()
        self._write(now, out.getvalue())
        return who

    @staticmethod
    def named(part):
        """The name of a part as it is stored."""
        if part is None:
            return None
        part = " ".join(str(part).lower().split())[:30]
        if text_reason(part):
            raise ValueError("this name is not possible")
        return part

    def name(self, pic, who, part):
        self.store.x("UPDATE cuts SET part=?, rev=rev+1 WHERE pic=? AND who=?", (self.named(part) or None, pic, who))
        self.sources.pools.clear()

    def collect(self, part, q, skip=(), n=6):
        """The next pictures from which this part can be cut out: [{pic, box, perf}]. Well rated and big ones first, one that has it already never.
        box: where Beta Safe has seen it; for a part it does not know, None."""
        known = part in PARTS
        pool = self.sources.pool(dict({k: v for k, v in q.items() if k not in ("parts", "exact")}, **({"parts": [part]} if known else {})))
        ids = pool["id"]
        if not len(ids):
            return []
        done = {r[0] for r in self.store.q("SELECT pic FROM cuts WHERE part=?", (part,))} | {int(i) for i in skip}
        high = (pool["roi"][:, 3] - pool["roi"][:, 1]) * pool["h"] if known else np.minimum(pool["w"], pool["h"])
        s = np.log2(np.maximum(1, high)) + pool["rating"] / 40 - 99 * np.isin(ids, np.fromiter(done, np.int64))
        out, seen = [], set()
        for i in np.argsort(-s, kind="stable")[:20 * n]:
            pic = int(ids[i])
            if s[i] < 0 or len(out) == n:
                break
            if pic not in seen:
                seen.add(pic)
                out.append({"pic": pic, "box": [round(float(v), 4) for v in pool["roi"][i]] if known else None, "perf": int(pool["perf"][i])})
        return out

    def back(self, pic, who):
        """The automatic cutout again."""
        first = self.file(pic, who, True)
        if not os.path.exists(first):
            raise ValueError("this cutout has not been changed")
        data = open(first, "rb").read()
        self._row(pic, who, np.asarray(Image.open(io.BytesIO(data)).convert("L"), np.float32) / 255, data=data)
        self._write(self.file(pic, who), data)
        os.remove(first)

    def hide(self, pic, who):
        """Not good enough: never offered again. An own one is deleted, unless a saved design may use it."""
        if who >= OWN and not self.store.one("SELECT 1 FROM design_pics WHERE pic=?", (pic,)):
            self._delete([(pic, who)])
        else:
            self.store.x("UPDATE cuts SET hidden=1, rev=rev+1 WHERE pic=? AND who=?", (pic, who))

    def again(self, pic):
        """Forget the automatic cutouts of a picture, so that they are made again."""
        self._delete([(pic, r[0]) for r in self.store.q("SELECT who FROM cuts WHERE pic=? AND who<?", (pic, OWN))])
        self.store.x("DELETE FROM looked WHERE pic=?", (pic,))

    def _delete(self, pairs):
        for p, w in pairs:
            for f in (self.file(p, w), self.file(p, w, True)):
                if os.path.exists(f):
                    os.remove(f)
        self.store.many("DELETE FROM cuts WHERE pic=? AND who=?", pairs)

    def drop(self, pics):
        """These pictures may not be used any more: nothing of them stays."""
        for p in pics:
            pairs = [(p, r[0]) for r in self.store.q("SELECT who FROM cuts WHERE pic=?", (p,))]
            if pairs:
                self._delete(pairs)
            self.store.x("DELETE FROM looked WHERE pic=?", (p,))
        for key in [k for k in list(self.kept) if k[0] in pics]:      # list(): this runs in a thread of its own
            self.kept.pop(key, None)

    # ------------------------------------------------------------------ room and night
    def size(self):
        n, b = self.store.one("SELECT count(*), total(bytes) FROM cuts")
        return {"n": n, "bytes": int(b)}

    def trim(self):
        """Keeps the store below its limit: what was not used for the longest time goes first. Corrected ones and those in saved designs stay."""
        over = self.size()["bytes"] - self.settings["cut_gb"] * 1e9
        if over <= 0:
            return 0
        gone = []
        for p, w, b in self.store.q("SELECT pic, who, bytes FROM cuts WHERE own=0 AND pic NOT IN (SELECT pic FROM design_pics) ORDER BY used"):
            gone.append((p, w))
            over -= b or 0
            if over <= 0:
                break
        self._delete(gone)
        self.store.many("DELETE FROM looked WHERE pic=?", [(p,) for p, _ in gone])
        return len(gone)

    def todo(self, perfs, limit=100000):
        """Pictures of these performers without a cutout: the best rated and biggest first."""
        if not perfs:
            return []
        w, a = self.sources._where({"perfs": perfs})
        return [r[0] for r in self.store.q("SELECT p.id FROM pics p WHERE %s AND p.id NOT IN (SELECT pic FROM looked) ORDER BY p.rating DESC, min(p.w, p.h) DESC LIMIT ?" % w, [*a, limit])]

    def begin(self, perfs, until=None):
        """The job that makes cutouts ahead of time. until: a function that says when to stop."""
        if self.task and not self.task.done():
            return
        self.task = asyncio.create_task(self._ahead(perfs, until or (lambda: False)))

    async def halt(self):
        if self.task and not self.task.done():
            self.night["state"] = "stopping"
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        self.night["state"] = "off"

    async def _ahead(self, perfs, until):
        st, bad = self.night, 0
        st.update(state="running", done=0, why="")
        try:
            todo = self.todo(perfs)
            for k, pic in enumerate(todo):
                st["left"] = len(todo) - k
                while self.waiting:
                    await asyncio.sleep(0.5)
                if until() or self.size()["bytes"] > self.settings["cut_gb"] * 1e9:
                    st["why"] = "time" if until() else "full"
                    break
                try:
                    await self.of(pic, urgent=False)
                    bad = 0
                except Blocked:
                    continue
                except ValueError as exc:
                    bad += 1
                    log.warning("no cutout for picture %d: %s", pic, exc)
                    self.store.x("INSERT OR REPLACE INTO looked VALUES (?, 0, ?, ?)", (pic, time.time(), str(exc)[:200]))
                    if bad >= 5:
                        st["why"] = str(exc)
                        break
                st["done"] += 1
            else:
                st["left"] = 0
        except Exception as exc:  # noqa: BLE001  - Stash is not there: tomorrow is another night
            log.warning("the cutouts for tonight have stopped: %s", exc)
            st["why"] = str(exc)
        finally:
            st["state"] = "off"


def cut_out(im, mask, box, side):
    """Picture + mask -> RGBA with this long side at most."""
    b = [box[0] * im.width, box[1] * im.height, box[2] * im.width, box[3] * im.height]
    k = min(1.0, side / max(b[2] - b[0], b[3] - b[1]))
    size = max(1, round((b[2] - b[0]) * k)), max(1, round((b[3] - b[1]) * k))
    out = im.resize(size, Image.LANCZOS, b, 3.0).convert("RGBA")
    out.putalpha(mask.resize(size, Image.LANCZOS, [box[0] * mask.width, box[1] * mask.height, box[2] * mask.width, box[3] * mask.height], 3.0))
    return out

