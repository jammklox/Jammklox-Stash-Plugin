"""The color filter in the sidebar of Stash's own pages: how much of every picture and scene has which color.

Every picture becomes a histogram, one byte for each of BINS groups of similar colors. "How much of it is about this red?"
is then a sum over the groups near that red, for the whole library at once, and needs no new scan.

Colors are compared in OKLab, where distances fit what the eye sees, but with the saturation measured relative to the
brightness: a red dress in the shade is still red. The page draws what a deviation covers with the same formula
(space() and reach() in ui/color-filter.js). Change both or none.
"""

import asyncio
import io
import json
import logging
import multiprocessing
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections import OrderedDict
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageFile, ImageOps

from .stash import KIND, StashError

ImageFile.LOAD_TRUNCATED_IMAGES = True
log = logging.getLogger("tag-review")

FIELD = "Color"                          # the name of the condition in Stash's filter
DEVIATION, LEAST = 40, 20                # what counts if a filter does not say it, in percent
VERSION = 1                              # another way to count: everything is looked at again
RINGS, HUES, LEVELS = (0.02, 0.045, 0.08, 0.13, 0.2, 0.3), (1, 12, 18, 30, 30, 30, 30), 6
TILES, TILE = 9, 24                      # a scene's sprite has 9 x 9 moments
PART, WORKERS = 64, 2
GOOD, POOR, FAILED = 1, 2, 3             # POOR: a scene without a sprite, only its cover was looked at
AGAIN = 86400                            # POOR and FAILED are tried again once a day
KEEP = 900                               # seconds an order of Stash's is used
STEADY = re.compile(r"(id|path|title|created_at|date|file_mod_time|filesize|file_count|resolution|duration|random_\d+)?$")      # an edit rarely changes these


# ------------------------------------------------------------------ colors
def space(rgb):
    """sRGB 0 to 255 -> brightness and two coordinates for the color; the distance from their centre is the saturation."""
    c = np.asarray(rgb, np.float32) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.cbrt(c @ np.array([[0.4122215, 0.2119035, 0.0883025], [0.5363325, 0.6806995, 0.2817188], [0.0514460, 0.1073970, 0.6299787]], np.float32))
    lab = m @ np.array([[0.2104543, 1.9779985, 0.0259040], [0.7936178, -2.4285922, 0.7827718], [-0.0040720, 0.4505937, -0.8086758]], np.float32)
    s = np.hypot(lab[..., 1], lab[..., 2]) / (lab[..., 0] + 0.15)
    r, a = 0.15 * np.log1p(s / 0.04), np.arctan2(lab[..., 2], lab[..., 1])
    return np.stack([lab[..., 0], r * np.cos(a), r * np.sin(a)], -1)


def reach(deviation):
    return 0.02 + 0.2 * min(100, max(0, deviation)) / 100


def _table():
    """All colors in steps of 4: where they are in space(), and to which group they belong."""
    v = np.arange(64) * 4 + 2
    P = space(np.stack(np.meshgrid(v, v, v, indexing="ij"), -1).reshape(-1, 3)).astype(np.float32)
    ring = np.digitize(0.04 * np.expm1(np.hypot(P[:, 1], P[:, 2]) / 0.15), RINGS)
    first = np.cumsum((0,) + HUES)
    hue = ((np.arctan2(P[:, 2], P[:, 1]) / (2 * np.pi) + 0.5) * np.array(HUES)[ring]).astype(int) % np.array(HUES)[ring]
    level = np.clip((P[:, 0] * LEVELS).astype(int), 0, LEVELS - 1)
    _, group = np.unique((first[ring] + hue) * LEVELS + level, return_inverse=True)      # only those that exist
    return P, group.reshape(-1).astype(np.uint16)


POINTS, GROUP = _table()
SIZE = np.bincount(GROUP)
BINS = len(SIZE)
SHARE = (np.arange(256, dtype=np.float32) / 255) ** 2      # stored as a square root: small areas stay exact


def weights(color, deviation):
    """How much of every group is close enough to this color ("#rrggbb"), 0 to 1."""
    c = space([int(color[i:i + 2], 16) for i in (1, 3, 5)])
    bright = 0.35 + 0.15 * np.exp(-np.hypot(c[1], c[2]) / 0.05)            # for black, gray and white brightness is all there is
    d = (POINTS - c) * np.array([bright, 1, 1], np.float32)
    return (np.bincount(GROUP, (d * d).sum(1) <= reach(deviation) ** 2, BINS) / SIZE).astype(np.float32)


def histogram(a):
    """Pixels (…, 3) uint8 -> one byte per group."""
    a = a.reshape(-1, 3).astype(np.int32) >> 2
    n = np.bincount(GROUP[(a[:, 0] << 12) | (a[:, 1] << 6) | a[:, 2]], minlength=BINS)
    return np.round(255 * np.sqrt(n / max(1, len(a)))).astype(np.uint8)


def _inside(dark):
    """From where to where a side is not just a black border."""
    k = np.flatnonzero(dark < 0.98)
    return (k[0], k[-1] + 1) if len(k) and (k[-1] + 1 - k[0]) >= 0.2 * len(dark) else (0, len(dark))


def look(data, sprite=False):
    """A picture (bytes or path), or all moments of a scene at once, without black borders."""
    im = Image.open(io.BytesIO(data) if isinstance(data, bytes) else data)
    im.draft("RGB", (192, 192))
    im = ImageOps.exif_transpose(im).convert("RGB")
    n, t = (TILES, TILE) if sprite else (1, 96)
    a = np.asarray(im.resize((n * t, n * t), Image.BOX)).reshape(n, t, n, t, 3).transpose(0, 2, 1, 3, 4).reshape(n * n, t, t, 3)
    dark = a.max(-1) <= 16
    (y, y2), (x, x2) = _inside(dark.mean((0, 2))), _inside(dark.mean((0, 1)))
    return histogram(a[:, y:y2, x:x2])


# ------------------------------------------------------------------ child process
class Down(Exception):
    """Stash does not answer. Says nothing about the picture."""


def _fetch(url, key):
    ctx = ssl._create_unverified_context() if url.startswith("https") else None
    req = urllib.request.Request(url, headers=dict({"User-Agent": "tag-review"}, **({"ApiKey": key} if key else {})))
    try:
        with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
            if "/login" in r.url:
                raise Down("login")
            return b"" if "svg" in (r.headers.get("Content-Type") or "") else r.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 502, 503, 504):
            raise Down(str(exc)) from None
        return b""
    except OSError as exc:
        raise Down(str(exc)) from None


def analyse(url, key, jobs):
    """jobs: [(kind, id, path)] -> [(how it went, histogram or None)]"""
    out = []
    for kind, mid, path in jobs:
        ways = ((GOOD, "/scene/%d/vtt/sprite"), (POOR, "/scene/%d/screenshot")) if kind else ((GOOD, "/image/%d/thumbnail"), (GOOD, None))
        res = (FAILED, None)
        for how, way in ways:
            try:                                             # Stash sometimes keeps an empty thumbnail: then the original
                data = _fetch(url + way % mid, key) if way else path if path and os.path.isfile(path) else b""
                if data:
                    res = how, look(data, way is not None and way.endswith("sprite"))
                    break
            except Down:
                raise
            except Exception:  # noqa: BLE001  - a broken file: the next way, or none
                continue
        out.append(res)
    return out


def _calm():
    os.nice(19)


# ------------------------------------------------------------------ the condition
def split(criteria):
    """Stash's filter -> (the filter without the colors, the colors or None).
    colors: {"groups": [[(color, deviation)]] - one of each group has to match, "least": 0 to 1, "first": most of it first}"""
    rest = dict(criteria or {})
    fields = rest.pop("custom_fields", None) or []
    other = [f for f in fields if f.get("field") != FIELD]
    if other:
        rest["custom_fields"] = other
    if len(other) == len(fields):
        return rest, None
    spec = {"groups": [], "least": LEAST / 100, "first": False}
    for f in fields:
        if f.get("field") != FIELD:
            continue
        group = []
        for v in f.get("value") or ():
            v = str(v).strip().lower()
            m, n = re.match(r"(#[0-9a-f]{6})(?:\s*±\s*(\d+))?$", v), re.match(r"≥\s*(\d+)\s*%$", v)
            if m:
                group.append((m[1], int(m[2] or DEVIATION)))
            elif n:
                spec["least"] = max(1, int(n[1])) / 100
            elif v == "most first":
                spec["first"] = True
        if group:
            spec["groups"].append(group[:12])
    if not spec["groups"]:
        raise ValueError("no color in the filter")
    return rest, spec


class Colors:
    def __init__(self, svc):
        self.svc, self.path = svc, os.path.join(svc.cfg.data_dir, "colors.u8")
        self.hand = ThreadPoolExecutor(1)                      # reads and writes our file
        self.F, self.ok = np.zeros((0, BINS), np.uint8), np.zeros(0, np.uint8)
        self.version, self.shares, self.orders, self.rows = 0, OrderedDict(), OrderedDict(), {}
        self.s, self.tried = {"state": "waiting", "done": 0, "total": 0}, 0.0
        self.news = 0                                          # counted up by the sync, also while a scan is running
        self.pool, self.lock = None, threading.Lock()

    async def _do(self, fn, *a):
        return await asyncio.get_running_loop().run_in_executor(self.hand, fn, *a)

    # ------------------------------------------------------------- the scan
    def _open(self):
        st = self.svc.store
        st.x("CREATE TABLE IF NOT EXISTS colors (row INTEGER PRIMARY KEY, sig INTEGER NOT NULL, ok INTEGER NOT NULL)")
        if st.get("colors_like") != [VERSION, BINS]:
            st.x("DELETE FROM colors")
            st.put("colors_like", [VERSION, BINS])
        self._room(self.svc.brain.n)
        have = os.path.getsize(self.path) // BINS
        for r, ok in st.q("SELECT row, ok FROM colors WHERE row < ?", (min(have, len(self.ok)),)):
            self.ok[r] = ok

    def _room(self, n):
        if n <= len(self.ok) and len(self.F):
            return
        n = (n // 20000 + 1) * 20000
        with open(self.path, "ab") as fh:
            if fh.tell() < n * BINS:
                fh.truncate(n * BINS)
        ok = np.zeros(n, np.uint8)
        ok[:len(self.ok)] = self.ok
        self.F, self.ok = np.memmap(self.path, np.uint8, "r+", shape=(n, BINS)), ok

    def _todo(self, again):
        """What is new or has another file than last time, the newest first, pictures before scenes."""
        st, b = self.svc.store, self.svc.brain
        old = {r: (s, ok) for r, s, ok in st.q("SELECT row, sig, ok FROM colors")}
        out, total = [], 0
        for r, kind, mid, path, w, h, d in st.q("SELECT row, kind, id, path, w, h, dur FROM items WHERE gone=0"):
            total += 1
            sig = zlib.crc32(("%s|%s|%s|%.1f" % (path, w, h, d or 0)).encode("utf-8", "replace"))
            was = old.get(r)
            if was is None or was[0] != sig or again and was[1] != GOOD:
                out.append((r, sig, kind, mid, path))
        self._room(b.n)
        out.sort(key=lambda x: (x[2], -b.created[x[0]]))
        return out, total

    def _keep(self, part, res):
        good = [(r, h) for (r, *_), (ok, h) in zip(part, res) if h is not None]
        if good:
            self.F[[r for r, _ in good]] = np.stack([h for _, h in good])
            self.F.flush()                                   # first the file, then the note that it is there
        self.svc.store.many("INSERT OR REPLACE INTO colors VALUES (?, ?, ?)", [(r, sig, ok) for (r, sig, *_), (ok, _) in zip(part, res)])
        for (r, *_), (ok, _) in zip(part, res):
            self.ok[r] = ok
        self.version += 1

    async def _ask(self, jobs):
        """In a process of its own, so that the pages never wait."""
        if self.pool is None:
            self.pool = ProcessPoolExecutor(WORKERS, multiprocessing.get_context("spawn"), _calm)
        c = self.svc.cfg
        return await asyncio.get_running_loop().run_in_executor(self.pool, analyse, c.stash_url, c.api_key, jobs)

    async def _part(self, part):
        jobs = [x[2:] for x in part]
        while True:
            try:
                res = await self._ask(jobs)
                break
            except Down as exc:
                self.s["error"] = "Stash does not answer: %s" % exc
                await asyncio.sleep(30)
                self.svc.cfg.reload_api_key()
            except BrokenExecutor:                           # a file that ends the process: find out which one
                self.pool = None
                if len(part) == 1:
                    res = [(FAILED, None)]
                    break
                for x in part:
                    await self._part([x])
                return
        self.s.pop("error", None)
        await self._do(self._keep, part, res)
        self.s["done"] += len(part)

    async def scan(self, again=False):
        todo, total = await self._do(self._todo, again)
        self.s.update(state="running" if todo else "ok", total=total, done=total - len(todo))
        if not todo:
            return
        t, parts = time.time(), iter([todo[i:i + PART] for i in range(0, len(todo), PART)])

        async def one():
            for p in parts:
                await self._part(p)
        await asyncio.gather(*(one() for _ in range(WORKERS)))
        self.s["state"] = "ok"
        self.close()
        log.info("colors: %d items in %.0f s", len(todo), time.time() - t)

    async def run(self):
        """In the background: after every sync that brought something new."""
        while not (self.svc.brain.ready and self.svc.sync_state["state"] == "ok"):
            await asyncio.sleep(1)
        await self._do(self._open)
        seen = None
        while True:
            again = time.time() - self.tried > AGAIN
            if again or self.news != seen:
                seen = self.news
                self.orders.clear()
                if again:
                    self.tried = time.time()
                try:
                    await self.scan(again)
                except Exception as exc:  # noqa: BLE001
                    log.exception("colors failed")
                    self.s.update(state="error", error=str(exc)[:200])
            await asyncio.sleep(3)

    def close(self):
        if self.pool:
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.pool = None

    # ------------------------------------------------------------- questions
    def share(self, color, deviation):
        """How much of every item has about this color, 0 to 1; -1: not looked at yet."""
        key = color, deviation
        with self.lock:
            hit = self.shares.pop(key, None)
            if hit and hit[0] == self.version:
                self.shares[key] = hit                       # to the end: the last one to be forgotten
                return hit[1]
        version, F, ok = self.version, self.F, self.ok
        w = weights(color, deviation)
        near = np.flatnonzero(w)
        out = np.empty(len(ok), np.float32)
        for i in range(0, len(ok), 8192):
            out[i:i + 8192] = SHARE[F[i:i + 8192][:, near]] @ w[near]
        out[(ok != GOOD) & (ok != POOR)] = -1
        with self.lock:
            self.shares[key] = (version, out)
            while len(self.shares) > 24:
                self.shares.popitem(last=False)
        return out

    def value(self, spec):
        """One number per item: what the weakest group reaches with its best color."""
        s = [[self.share(*c) for c in g] for g in spec["groups"]]
        n = min(len(x) for g in s for x in g)                # a scan may have made room for more in between
        return np.min([np.max([x[:n] for x in g], 0) for g in s], 0)

    def _values(self, kind, ids, spec):
        """The same for ids of Stash's."""
        b = self.svc.brain
        if self.rows.get("n") != b.n:
            with b.lock:
                n, kinds, all_ids = b.n, b.kind[:b.n].copy(), b.id[:b.n].copy()
            rows = {"n": n}
            for k in (0, 1):
                r = np.flatnonzero(kinds == k)
                rows[k] = np.full(int(all_ids[r].max(initial=0)) + 2, -1, np.int64)      # the last place stands for all higher numbers
                rows[k][all_ids[r]] = r
            self.rows = rows
        v, at = self.value(spec), self.rows[kind]
        r = at[np.minimum(ids, len(at) - 1)]
        return np.where((r >= 0) & (r < len(v)), v[np.clip(r, 0, max(0, len(v) - 1))], -1)

    def matching(self, kind, ids, spec):
        """For saved filters: which of these ids match."""
        ids = np.fromiter(ids, np.int64)
        return set(ids[self._values(kind, ids, spec) >= spec["least"]].tolist()) if len(ids) else set()

    def _page(self, kind, ids, spec, page, size):
        v = self._values(kind, ids, spec)
        hit = np.flatnonzero(v >= spec["least"])
        if spec["first"]:
            hit = hit[np.argsort(-v[hit], kind="stable")]
        at = slice(None) if size < 0 else slice((page - 1) * size, page * size)
        return {"count": len(hit), "ids": ids[hit[at]].tolist()}

    async def _order(self, kind, rest, find, first):
        """All ids that match the other conditions, in Stash's order. Takes seconds in a big library, so it is kept for a while."""
        text, sort = find.get("q") or None, None if first else find.get("sort") or None
        way = None if first else find.get("direction") or None
        key = json.dumps([kind, rest, text, sort, way], sort_keys=True)
        at, task = self.orders.get(key, (0, None))
        if task is None or time.time() - at > KEEP or task.done() and (task.cancelled() or task.exception()):
            async def ask():
                got = await self.svc.stash.ids(kind, rest, text) if first else await self.svc.stash.ordered(kind, rest, text, sort, way)
                return np.sort(np.fromiter(got, np.int64)) if first else np.array(got, np.int64)
            task = asyncio.create_task(ask())
            self.orders[key] = (time.time(), task)
        self.orders.move_to_end(key)
        while len(self.orders) > 12:
            self.orders.popitem(last=False)
        return await asyncio.shield(task)

    def _forget(self, fresh):
        """Something was changed on the page (1) or deleted (2) since the last question."""
        for key in list(self.orders):
            _, rest, text, sort, _ = json.loads(key)
            if fresh > 1 or rest or text or not STEADY.match(sort or ""):
                del self.orders[key]

    async def do_find(self, q, only=None):
        """One page of Stash's own list, but only what has the colors. find and object: what the page sends to Stash as filter and as
        image_filter or scene_filter ("filter" would mean the saved filters of the other tabs)."""
        kind, find = int(q["kind"]), q.get("find") or {}
        if kind not in range(len(KIND)):
            raise ValueError("kind")
        rest, spec = split(q.get("object"))
        if spec is None:
            raise ValueError("no color in the filter")
        self._forget(int(q.get("fresh") or 0))
        ids = await self._order(kind, rest, find, spec["first"])
        size = 25 if find.get("per_page") is None else int(find["per_page"])
        return await self.svc.fast(self._page, kind, ids, spec, max(1, int(find.get("page") or 1)), size)

    async def do_state(self, q, only=None):
        """How far the scan is. With a list (find, object): somebody has opened the section, so Stash's order will be needed soon."""
        if q.get("find"):
            async def warm():
                try:
                    await self._order(int(q["kind"]), split(q.get("object"))[0], q["find"], False)
                except (StashError, ValueError) as exc:
                    log.info("could not prepare the order: %s", exc)
            self.warming = asyncio.create_task(warm())
        return self.s
