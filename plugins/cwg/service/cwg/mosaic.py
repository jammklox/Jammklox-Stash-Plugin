"""Mosaics: one picture out of hundreds or thousands of others. Every tile is a whole small picture of the library.

tiles.db keeps a small copy of every picture that was ever wanted as a tile, and what its colors are like (3 x 3 fields, for three shapes
of tiles), so that only the first mosaic has to read them. It is a file of its own, which may lie on another disk.
"""

import asyncio
import io
import math
import sqlite3
import threading

import numpy as np
from PIL import Image

from . import colors as C
from . import render as R
from .media import NoPicture, decode

SHORT = 160                      # short side of a kept copy
SHAPES = {"square": 1.0, "wide": 1.5, "tall": 2 / 3}     # width by height of a tile
FEWEST, MOST = 200, 6000         # tiles in a mosaic
FRESH = 600                      # seconds for which the answer "may be used" counts here: a tile is small, but there are thousands
MANY, NEW = 12000, 300           # so many pictures at most are compared, and so many get their first small copy with every mosaic
WEIGHT = np.sqrt(np.tile([1.0, 1.7, 1.7], 9) / 9).astype(np.float32)             # brightness, two axes of color


def fields(im, box):
    """The colors of 3 x 3 fields of a picture as 27 small numbers."""
    a = np.asarray(im.resize((3, 3), Image.BOX, box), np.float64) / 255
    return np.clip(np.round(C.oklab(a) * [127, 254, 254]), -127, 127).astype(np.int8).ravel()


def grid(n, a, shape):
    """About n tiles of this shape on a picture with the shape a: (columns, rows)"""
    n = max(FEWEST, min(MOST, int(n)))
    cols = max(2, round(math.sqrt(n * a / SHAPES[shape])))
    return cols, max(2, round(cols / a * SHAPES[shape]))


def match(goal, ids, signs, cols, rows, seed=0, near=2):
    """Which picture goes where. goal: the picture to form, 3 x 3 pixels for every tile; signs: what fields() says about the pictures with
    these ids. Returns one number per tile, a negative one is mirrored. The most striking places choose first; a picture comes twice only if there
    is no other good one, and never close to itself."""
    M, rng = len(ids), np.random.default_rng(seed)
    X = signs.astype(np.float32) / np.tile([127, 254, 254], 9).astype(np.float32)
    A = np.concatenate([X, X.reshape(M, 3, 3, 3)[:, :, ::-1].reshape(M, 27)]) * WEIGHT
    G = C.oklab(np.asarray(goal, np.float64) / 255).astype(np.float32).reshape(rows, 3, cols, 3, 3).transpose(0, 2, 1, 3, 4).reshape(rows * cols, 27)
    special = np.abs(G - G.mean(0)).sum(1) + 2 * G.reshape(-1, 9, 3).std(1).sum(1)
    G = G * WEIGHT
    length, often, out = (A * A).sum(1), np.zeros(2 * M, np.float32), np.full((rows, cols), -1)
    for k in np.argsort(-special - 0.3 * rng.random(len(G)), kind="stable"):
        y, x = divmod(int(k), cols)
        d = length - 2 * (A @ G[k]) + often
        close = out[max(0, y - near):y + near + 1, max(0, x - near):x + near + 1]
        close = close[close >= 0] % M
        d[close] += 9
        d[close + M] += 9
        i = int(np.argmin(d))
        out[y, x] = i
        often[[i % M, i % M + M]] += 0.006
    ids = np.concatenate([np.asarray(ids, np.int64), -np.asarray(ids, np.int64)])
    return ids[out.ravel()].tolist()


class Tiles:
    def __init__(self, path, stash, sources, media):
        self.stash, self.sources, self.media, self.lock = stash, sources, media, threading.Lock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS tiles (pic INTEGER PRIMARY KEY, signs BLOB NOT NULL, data BLOB NOT NULL)")

    def _read(self, what, ids):
        out, ids = {}, list(ids)
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            with self.lock:
                out.update(self.db.execute("SELECT pic, %s FROM tiles WHERE pic IN (%s)" % (what, ",".join("?" * len(part))), part).fetchall())
        return out

    def signs(self, ids, shape):
        """(ids that have a copy, their fields for tiles of this shape)"""
        k, have = list(SHAPES).index(shape) * 27, self._read("signs", ids)
        return list(have), np.array([np.frombuffer(b, np.int8)[k:k + 27] for b in have.values()], np.int8).reshape(-1, 27)

    def choose(self, ids, n, seed):
        """Which of these pictures are compared for a mosaic. n: so many are enough. Reading small copies takes long in a big library, so those
        that have one come first. Some new ones are always among them, otherwise it would be the same pictures again and again."""
        if len(ids) <= n:
            return ids
        with self.lock:
            have = np.array(self.db.execute("SELECT pic FROM tiles").fetchall(), np.int64).ravel()
        rng, there = np.random.default_rng(seed), np.isin(ids, have)
        old, new = rng.permutation(ids[there]), rng.permutation(ids[~there])
        k = min(len(new), max(NEW, n - len(old)))
        return np.sort(np.concatenate([old[:MANY - k], new[:k]]))

    def size(self):
        with self.lock:
            n, b = self.db.execute("SELECT count(*), total(length(data)) FROM tiles").fetchone()
        return {"n": n, "bytes": int(b)}

    def drop(self, ids):
        with self.lock:
            self.db.executemany("DELETE FROM tiles WHERE pic=?", [(int(i),) for i in ids])

    @staticmethod
    def shrink(data):
        """A file -> (fields for every shape, small copy as JPEG)"""
        im, _ = decode(io.BytesIO(data), 480)
        k = SHORT / min(im.size)
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS, None, 3.0) if k < 1 else im
        im = im.crop([int(v) for v in R.crop(*im.size, max(0.5, min(2.0, im.width / im.height)))])         # the far ends of a panorama are never seen
        out = io.BytesIO()
        im.save(out, "JPEG", quality=82)
        return np.concatenate([fields(im, R.crop(*im.size, a)) for a in SHAPES.values()]).tobytes(), out.getvalue()

    async def make(self, ids, job=None):
        """Small copies of these pictures, those that are missing. Pictures that may not be used, or that nobody can read, get none."""
        have = self._read("1", ids)
        todo, gate = [i for i in ids if i not in have], asyncio.Semaphore(6)
        if job:
            job.step(0, len(todo))

        async def one(i):
            async with gate:
                if job:
                    job.step()
                try:
                    data = await self.stash.fetch("/image/%d/thumbnail" % i) or await self.stash.fetch("/image/%d/image" % i)
                    return (i, *await asyncio.to_thread(self.shrink, data)) if data else None
                except (NoPicture, ValueError):
                    return None
        for k in range(0, len(todo), 120):
            part = todo[k:k + 120]
            ok = await self.sources.allowed(part, FRESH)
            rows = [r for r in await asyncio.gather(*(one(i) for i in part if i in ok)) if r]
            with self.lock:
                self.db.execute("BEGIN")
                self.db.executemany("INSERT OR REPLACE INTO tiles VALUES (?, ?, ?)", rows)
                self.db.execute("COMMIT")

    async def get(self, b, W, H):
        """The small pictures for a mosaic (b: the ground of a recipe) in this size. One that may not be used any more is replaced by another
        one of the same mosaic; only the painter sees the difference, the recipe stays as it is."""
        ids = R.tiles({"bg": b})
        ok = await self.sources.allowed(ids, FRESH)
        await self.make([i for i in ids if i in ok])
        px = max(W / b["cols"], H / b["rows"])
        data = await asyncio.to_thread(self._read, "data", [i for i in ids if i in ok])
        out = await asyncio.to_thread(lambda: {i: decode(io.BytesIO(x), px * 1.5)[0] for i, x in data.items()})
        if px > 1.3 * SHORT:                             # large tiles: from the originals
            gate = asyncio.Semaphore(4)

            async def better(i):
                async with gate:
                    try:
                        out[i] = await self.media.once(i, px)
                    except NoPicture:
                        pass
            await asyncio.gather(*(better(i) for i in list(out)))
        good = sorted(out)
        for i in ids:
            if i not in out and good:
                out[i] = out[good[i % len(good)]]
        return out
