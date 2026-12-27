"""Detection queue of the Beta Safe helper (engine.py). No Stash, no model needed.

Run from the repo root, in a venv with pytest and the helper requirements:
    python -m pytest tests -q
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins", "beta-safe", "helper"))

from beta_safe_helper.db import DB  # noqa: E402
from beta_safe_helper.engine import Engine, is_placeholder  # noqa: E402


class ListStash:
    """list_changed returns the given items; later calls only the ones in `new`."""

    def __init__(self, items):
        self.items = items

    async def list_changed(self, group, since):
        for it in self.items:
            if it[0] == group and (since is None or it[2] > since):
                yield it


class Cfg:
    model_dir = "/nonexistent"


def make_engine(tmp_path, stash=None, **settings):
    db = DB(str(tmp_path / "e.db"))
    db.set_settings(dict({"workers": 2, "auto_detect": True, "censor_performers": False,
                          "censor_galleries": False, "censor_groups": False}, **settings))
    eng = Engine(Cfg(), db, stash or ListStash([]))
    eng.model_name = db.settings()["model"]      # skip the model download in apply_settings
    eng.model_path = "x"
    return db, eng


def stub_detect(eng, db, seconds=0.03, cancel_ids=()):
    seen = []

    async def detect_item(kind, mid, data=None):
        seen.append(mid)
        await asyncio.sleep(seconds)
        if mid in cancel_ids and seen.count(mid) == 1:
            raise asyncio.CancelledError()       # like a future of a pool that was shut down
        db.store_detection(kind, mid, "sha", eng.model_name, 10, 10, [])

    eng.detect_item = detect_item
    return seen


def done_count(db):
    return db.db.execute("SELECT count(*) FROM media WHERE status='done'").fetchone()[0]


def test_worker_change_while_detecting_does_not_hang(tmp_path):
    async def run():
        db, eng = make_engine(tmp_path)
        db.bulk_seen([("image", i, "t") for i in range(1, 41)], status="pending")
        await eng.apply_settings()
        stub_detect(eng, db, cancel_ids={30})
        loop_task = asyncio.get_running_loop().create_task(eng._detect_loop())
        await asyncio.sleep(0.1)
        db.set_settings({"workers": 3})
        await eng.apply_settings()                # used to leave the loop waiting forever
        await asyncio.sleep(0.05)
        db.set_settings({"workers": 1})
        await eng.apply_settings()
        for _ in range(200):
            if done_count(db) == 40:
                break
            await asyncio.sleep(0.05)
        loop_task.cancel()
        eng.pool.shutdown(wait=False)
        assert done_count(db) == 40               # the cancelled item was picked up again
        assert not eng.bg_running

    asyncio.run(run())


def test_auto_detect_off_parks_background_items_but_runs_batches(tmp_path):
    async def run():
        db, eng = make_engine(tmp_path, auto_detect=False)
        db.bulk_seen([("image", i, "t") for i in range(1, 11)], status="pending")
        await eng.apply_settings()
        assert db.backlog_count(["image"], eng.model_name) == 10      # visible to the batch tasks
        assert db.queue_batch("b1", 3, ["image"], eng.model_name) == 3
        seen = stub_detect(eng, db)
        loop_task = asyncio.get_running_loop().create_task(eng._detect_loop())
        for _ in range(100):
            if done_count(db) == 3:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.2)
        loop_task.cancel()
        eng.pool.shutdown(wait=False)
        assert done_count(db) == 3 and len(set(seen)) == 3           # only the batch ran
        assert db.batch_counts("b1") == {"done": 3}

    asyncio.run(run())


def test_first_listing_goes_to_backlog_later_changes_to_queue(tmp_path):
    async def run():
        stash = ListStash([("image", i, "2026-01-01T00:00:0%d" % i) for i in range(1, 6)])
        db, eng = make_engine(tmp_path, stash=stash)
        await eng.sync_changed()                                     # fresh install
        counts = db.counts()["image"]
        assert counts == {"backlog": 5}
        stash.items.append(("image", 6, "2026-01-02T00:00:00"))      # new picture later
        await eng.sync_changed()
        counts = db.counts()["image"]
        assert counts == {"backlog": 5, "pending": 1}

    asyncio.run(run())


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M0 0h10v10z"/></svg>'


class PictureStash(ListStash):
    def __init__(self, data):
        super().__init__([])
        self.data = data

    async def fetch_source(self, kind, mid, full=False):
        return self.data


def test_silhouette_counts_as_done_and_real_picture_is_detected_later(tmp_path):
    async def run():
        stash = PictureStash(SVG)
        db, eng = make_engine(tmp_path, stash)
        eng.config.cache_dir = str(tmp_path / "cache")
        calls = []

        async def fake_run(fn, *args):
            calls.append(fn.__name__)
            return (100, 200, [{"label": "x"}]) if fn.__name__ == "detect" else b"censored"

        eng._run = fake_run
        await eng._bg_one(("performer", 1))
        row = db.media("performer", 1)
        assert (row["status"], row["width"], calls) == ("done", 0, [])
        assert await eng.censored("performer", 1) == (SVG, None)
        stash.data = b"\xff\xd8 a real jpeg"          # picture added, not yet reported by a poll
        path, key = await eng.censored("performer", 1)
        assert calls == ["detect", "render_censored"] and key
        with open(path, "rb") as fh:
            assert fh.read() == b"censored"

    asyncio.run(run())


def test_placeholder_never_matches_pictures():
    assert is_placeholder("performer", SVG)
    assert not is_placeholder("image", SVG)            # library images are always checked
    assert not is_placeholder("performer", SVG.replace(b"<path", b'<image href="/x.jpg"/><path'))
    assert not is_placeholder("performer", b"\xff\xd8\xff\xe0 <svg")
    assert not is_placeholder("performer", b"")
