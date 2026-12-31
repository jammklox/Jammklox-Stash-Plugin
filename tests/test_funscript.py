"""Tests for the funscripts of Tag Review: strokes, parts of the picture, VR, the queue and its times, writing next to the videos.
No Stash, no models and no graphics card needed. Without ffmpeg the tests that need a video are skipped.

Needs what test_tag_review.py needs. Run from the repo root:
    python -m pytest tests/test_funscript.py -q      or      python tests/test_funscript.py
"""

import asyncio
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "..", "plugins", "tag-review")
sys.path[:0] = [os.path.join(PLUGIN, "service"), PLUGIN]
os.environ["PYTHONPATH"] = HERE                               # fake_funworker.py
os.environ["TAG_REVIEW_FUNSCRIPT_DEVICE"] = "cpu"

import task  # noqa: E402
from tagreview import brain as B  # noqa: E402
from tagreview import filters, funscript, funworker  # noqa: E402
from tagreview.goblin import crop, model, style, video  # noqa: E402
from tagreview.stash import StashError  # noqa: E402
from tagreview.store import Store  # noqa: E402

funscript.WORKER, funscript.TICK = "fake_funworker", 0.02


# ------------------------------------------------------------------ the strokes
def lifelike(seed, n):
    """Tracks like the model's: strokes that get faster, slower, longer and shorter, pauses, noise. The same numbers on every computer."""
    at = [seed * 100003]

    def draw(k, lo=0.0, hi=1.0):
        at[0] += k
        return lo + (hi - lo) * style.base_draw(np.arange(at[0] - k, at[0]), 7, 1.0)

    def slow(step, lo, hi):
        x = np.arange(0, n + step, step)
        return np.interp(np.arange(n), x, draw(len(x), lo, hi))
    speed, amp, level = slow(300, 0.3, 4.5), np.clip(slow(200, -15, 95), 0, 100), slow(400, 20, 80)
    s = np.sin(2 * np.pi * np.cumsum(speed) / 30)
    pos = np.clip(level + amp / 2 * s, 0, 100)
    top, bottom = draw(n, 0, 0.04), draw(n, 0, 0.04)
    for i in range(1, n - 1):
        for x, up in ((top, s[i] >= s[i - 1] and s[i] > s[i + 1]), (bottom, s[i] <= s[i - 1] and s[i] < s[i + 1])):
            if up and amp[i] > 4:
                x[i - 1:i + 2] += draw(3, 0.1, 0.3) + [0, 0.35, 0]
    t = {"velocity": np.gradient(pos) * 30 + draw(n, -15, 15), "level": level + draw(n, -5, 5), "env": np.clip(2 * amp * speed + draw(n, -20, 20), 0, None),
         "ext_lo": np.clip(level - amp / 2 - 5, 0, 100), "ext_hi": np.clip(level + amp / 2 + 5, 0, 100), "rev_top": np.clip(top, 0, 0.98), "rev_bot": np.clip(bottom, 0, 0.98),
         "plat_top": slow(25, 0, 0.6) ** 2 * 2, "plat_bot": slow(25, 0, 0.6) ** 2 * 2}
    return {k: v.astype(np.float32).astype(np.float64) for k, v in t.items()}


def _cases():
    with open(os.path.join(HERE, "funscript_style.json"), encoding="utf-8") as fh:
        return json.load(fh)


def test_strokes_are_those_of_the_original():
    """funscript_style.json: what goblintrain/jepa_infer.py itself makes of these tracks."""
    d = _cases()
    assert len(d["cases"]) >= 4
    for c in d["cases"]:
        assert [list(a) for a in style.script(lifelike(c["seed"], c["n"]), c["shots"], d["pack"])] == c["actions"], c["seed"]


def test_no_device_is_asked_for_too_much():
    d = _cases()
    for seed in range(20, 26):
        n, shots = 700, [0, 211, 212, 480, 700]
        a = np.array(style.script(lifelike(seed, n), shots, d["pack"]))
        assert (np.diff(a[:, 0]) > 0).all() and a[:, 1].min() >= 0 and a[:, 1].max() <= 100 and a[-1, 0] <= n / 30 * 1000
        assert (np.abs(np.diff(a[:, 1])) <= style.MAX_RATE * np.diff(a[:, 0]) / 1000 + 1e-6).all()


# ------------------------------------------------------------------ the part of the picture
def _gate(x, y):
    """The model looks at one place."""
    v, u = np.mgrid[0:24, 0:24]
    return np.repeat(np.exp(-((u - x) ** 2 + (v - y) ** 2) / 8.0)[None], 8, 0).astype(np.float32)


def test_part_of_the_picture():
    whole = (0.0, 1.0, 0.0, 1.0)
    left = np.array([crop.vote(_gate(5, 12))] * 20)
    r = crop.part(left, whole)
    assert r[0] == 0 and abs(r[2] - crop.LEAST) < 1e-9 and 0.1 < r[1] < 0.25, r
    both = np.array([crop.vote(_gate(2, 2))[:4] + [1.0], crop.vote(_gate(21, 21))[:4] + [1.0]] * 10)
    assert crop.part(both, whole) == crop.FULL, "too far apart: everything"
    assert crop.crop_filter(crop.FULL, 854, 480) == "" and crop.crop_filter((0.0, 0.1, 0.7, 0.7), 854, 480) == "crop=598:336:0:48"
    x, y, w, h = crop.part(left, (0.0, 1.0, 0.25, 0.95))
    assert y >= 0.25 - 1e-9 and y + h <= 0.95 + 1e-9, "never into a black bar"
    assert len(crop.places(r, whole)) >= 3 and all(p[2:] == r[2:] for p in crop.places(r, whole))


def test_every_shot_has_its_own_part():
    a, b = np.array([crop.vote(_gate(4, 12))] * 30), np.array([crop.vote(_gate(19, 12))] * 30)
    votes, frames = np.concatenate([a, b, b[:3]]), np.r_[np.arange(30), np.arange(100, 130), np.arange(200, 203)]
    rects = crop.decide(votes, frames, [0, 100, 200], (0.0, 1.0, 0.0, 1.0))
    assert rects[0][0] < 0.05 and rects[1][0] > 0.3 and rects[2] == crop.part(votes, (0.0, 1.0, 0.0, 1.0)), "too few samples: what the whole video wants"
    assert crop.merge([(1,), (1,), (2,)], [0, 50, 90]) == [(0, (1,)), (90, (2,))]
    assert crop.shots([0.0, 1.0, 99.0], 300) == [0, 30] and crop.samples(50) == [0] and crop.samples(1000) == [0, 448, 896]


# ------------------------------------------------------------------ videos
def test_what_is_a_vr_video():
    def g(w, h, name="", **k):
        return video.vr_guess(dict({"w": w, "h": h, "stereo": None, "spherical": False}, **k), name)
    assert g(1920, 1080) is None and g(1080, 1920) is None and g(3840, 2160, "nice.mp4") is None and g(720, 720) is None
    assert g(5760, 2880, "x_180_sbs.mp4") == {"layout": "sbs", "lens": "180"} and g(7680, 3840) == {"layout": "sbs", "lens": "180"}
    assert g(5760, 2880, "Studio_MKX200_8K.mp4") == {"layout": "sbs", "lens": "fish200"}
    assert g(4096, 4096, "x_360_TB.mp4") == {"layout": "tb", "lens": "360"}
    assert g(1280, 720, stereo="side by side") == {"layout": "sbs", "lens": "180"}, "what the file itself says counts, whatever its size"
    assert g(1280, 720, "holiday_lr.mp4") is None, "too small for VR, whatever its name"


FFMPEG = shutil.which("ffmpeg")


def _clip(path, size="320x180", dur=4, rate=25, *more):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=%s:r=%d:d=%g" % (size, rate, dur), *more, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", path], check=True)


def test_reading_a_video():
    if not FFMPEG:
        return
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "a.mp4"), os.path.join(d, "b.mp4")
        _clip(src)
        p = video.probe(src)
        assert (p["w"], p["h"], p["start"], p["spherical"]) == (320, 180, 0.0, False) and abs(p["dur"] - 4) < 0.05
        video.make_copy(src, dst, p["dur"], video.copy_lines(p))
        assert not os.path.exists(dst + ".part.mp4") and video.probe(dst)["h"] == 480
        with video.Frames(dst, 64, 64) as f:
            every = []
            while (x := f.read()) is not None:
                every.append(x)
        assert len(every) == 120, "30 frames a second"
        assert (video.window(dst, 64, 77, 5) == np.stack(every[77:82])).all(), "a frame has the same number everywhere"
        assert video.window(dst, 64, 118, 5) is None
        parts, got = video.Parts(dst, 64, [(0, ""), (50, "crop=400:400:0:0")], 48), []
        while (x := parts.read()) is not None:
            got.append(x)
        assert len(got) == 72 and (got[1] == every[49]).all() and not (got[2] == every[50]).all()
        for bad in (b"no video", b""):
            with open(os.path.join(d, "c.mp4"), "wb") as fh:
                fh.write(bad)
            try:
                video.probe(os.path.join(d, "c.mp4"))
                raise AssertionError("must fail")
            except video.Unreadable:
                pass


def test_looking_around_in_a_vr_video():
    """Every kind of VR gives a picture, and turning the head changes it."""
    if not FFMPEG:
        return
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "vr.mp4")
        _clip(src, "1280x640", 1)

        def look(**k):
            return np.asarray(Image.open(io.BytesIO(video.view(src, 0.5, dict({"layout": "sbs", "lens": "180", "yaw": 0.0, "pitch": -30.0}, **k)))).convert("RGB"), float)
        ahead = look()
        assert ahead.shape == (360, 640, 3) and ahead.std() > 10
        for lens in video.LENSES:
            assert look(lens=lens).shape == ahead.shape, lens
        assert np.abs(look(yaw=30.0) - ahead).mean() > 5 and np.abs(look(pitch=-55.0) - ahead).mean() > 5 and np.abs(look(layout="mono") - ahead).mean() > 5
        assert funscript.Funscripts._vr({"layout": "sbs", "lens": "180", "yaw": 500, "pitch": -200}) == {"layout": "sbs", "lens": "180", "yaw": 180.0, "pitch": -90.0}
        for bad in ({"layout": "sbs", "lens": "180,drawtext=x"}, {"layout": "x", "lens": "180"}):
            try:
                funscript.Funscripts._vr(bad)
                raise AssertionError("must fail")
            except ValueError:
                pass


def test_what_the_big_model_gets():
    f = funworker.sample()
    x = model.frames(f)
    assert x.shape == (16, 6, 384, 384) and x.dtype == np.float32
    assert np.allclose(x[3, 2 * 1 + 1, 7, 9], (f[7, 7, 9, 1] - model.MEAN[1]) / model.STD[1]), "color, then first or second frame of a pair"
    many = np.zeros((66, 2, 2, 3), np.uint8) + np.arange(66, dtype=np.uint8)[:, None, None, None]
    seen = []
    old, model.frames = model.frames, lambda q: seen.append(q) or q
    try:
        for j in range(4):
            funworker.quarter(many, j)
    finally:
        model.frames = old
    rows = np.empty((64, 2), int)
    for j, q in enumerate(seen):
        for i in range(16):
            rows[4 * i + j] = [q[2 * i + m, 0, 0, 0] for m in (0, 1)]
    assert (rows == np.stack([np.arange(64), np.arange(64) + 2], 1)).all(), "row i is frame i and the next but one"


# ------------------------------------------------------------------ next to the video
@contextlib.contextmanager
def _folder():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        yield d


def _task(path, **args):
    """task.py as Stash runs it."""
    old = task.video_of, sys.stdin
    task.video_of, sys.stdin = lambda conn, scene: path, io.StringIO(json.dumps({"server_connection": {}, "args": dict({"scene": 1}, **args)}))
    try:
        return task.main()
    finally:
        task.video_of, sys.stdin = old


def test_only_our_own_scripts_are_touched():
    with _folder() as d:
        path, at = os.path.join(d, "My video. 1.mp4"), os.path.join(d, "My video. 1.funscript")
        assert _task(path, mode="look") == {"path": path, "there": None, "writable": True}
        assert _task(path, mode="save", actions=[[0, 50], [400, 120], [-5, 3], [800, 7]])["there"] == "ours"
        s = json.load(open(at, encoding="utf-8"))
        assert s["actions"] == [{"at": 0, "pos": 50}, {"at": 400, "pos": 100}, {"at": 800, "pos": 7}] and s["range"] == 100 and s["inverted"] is False
        assert _task(path, mode="save", actions=[[0, 1]])["there"] == "ours", "our own one is replaced"
        text = open(at, encoding="utf-8").read()
        for other in (text.replace('"pos":1', '"pos":2'), text.replace("Tag Review", "me"), text + " ", '{"actions":[]}', "", "\udcff"):
            with open(at, "w", encoding="utf-8", errors="surrogateescape") as fh:
                fh.write(other)
            assert _task(path, mode="look")["there"] == "other", other[:60]
            for mode in ("save", "delete"):
                try:
                    _task(path, mode=mode, actions=[[0, 1]])
                    raise AssertionError("must fail")
                except ValueError:
                    pass
            assert open(at, encoding="utf-8", errors="surrogateescape").read() == other, "not a byte is changed"
        os.remove(at)
        _task(path, mode="save", actions=[[0, 1]])
        assert _task(path, mode="delete") == {"path": path, "there": None, "writable": True} and os.listdir(d) == []
        assert _task(path, mode="delete")["there"] is None, "twice does no harm"


# ------------------------------------------------------------------ the queue
class Clock:
    off = 0.0

    def time(self):
        return time.time() + self.off


CLOCK = Clock()


class FakeStash:
    """Scene i + 100 is the video names[i] in the folder. The plugin operation is the real one."""

    def __init__(self, folder, names):
        self.paths, self.found, self.drawn, self.down = {100 + i: os.path.join(folder, n) for i, n in enumerate(names)}, [], [], False

    def has(self, i):
        return os.path.exists(os.path.splitext(self.paths[i])[0] + ".funscript")

    async def ids(self, kind, criteria=None, text=None):
        assert kind == 1 and criteria == {"interactive": True}
        return {i for i in self.paths if self.has(i)}

    async def gql(self, q, v=None):
        if self.down:
            raise StashError("Stash does not answer: away")
        if "findScene(" in q:
            i = int(v["i"])
            return {"findScene": {"id": str(i), "interactive": self.has(i)} if i in self.paths else None}
        if "runPluginOperation" in q:
            assert v["p"] == "tag-review"
            try:
                return {"runPluginOperation": json.loads(json.dumps(_task(self.paths[v["a"]["scene"]], **{k: x for k, x in v["a"].items() if k != "scene"})))}
            except ValueError as exc:
                raise StashError(str(exc)) from exc
        (self.found if "metadataScan" in q else self.drawn).append(list(v.values())[0])
        return {}


class FakeFilters:
    gone = False

    async def pick(self, keys, age=None):
        if self.gone:
            raise filters.Gone(keys[0])
        return None if not keys else np.arange(self.n) % 2 == 0


class FakeService:
    def __init__(self, folder, names):
        n = len(names)
        self.cfg = types.SimpleNamespace(data_dir=os.path.join(folder, "data"), model_dir=os.path.join(folder, "models"))
        os.makedirs(self.cfg.data_dir, exist_ok=True)
        self.store, self.stash = Store(os.path.join(self.cfg.data_dir, "t.db")), FakeStash(folder, names)
        self.brain = types.SimpleNamespace(ready=True, lock=threading.RLock(), n=n, id=np.arange(100, 100 + n), kind=np.ones(n, int), gone=np.zeros(n, bool), skip=np.zeros(n, bool),
                                           created=np.arange(n, dtype=float), views=np.arange(n)[::-1].copy(), rowof={(1, 100 + i): i for i in range(n)}, both=B.Brain.both)
        for i, x in enumerate(names):
            self.store.x("INSERT INTO items (row, kind, id, path, w, h, dur) VALUES (?, 1, ?, ?, 1920, 1080, ?)", (i, 100 + i, self.stash.paths[100 + i], 60 + i))
        self.filters, self.viewer = FakeFilters(), types.SimpleNamespace(on=False, active=lambda: self.viewer.on)
        self.filters.n, self.scan, self.sync_lock = n, types.SimpleNamespace(opts={"cores": 2}), asyncio.Lock()
        self.describer = types.SimpleNamespace(on=False, running=lambda: self.describer.on)
        self.funscript = funscript.Funscripts(self)

    def shown(self):
        return None

    async def sync(self):
        pass

    async def fast(self, fn, *a):
        return await asyncio.get_running_loop().run_in_executor(None, lambda: fn(*a))


async def _until(f, sec=15):
    end = time.time() + sec
    while time.time() < end:
        if f():
            return True
        await asyncio.sleep(0.01)
    return False


def _queue(names, coro, **settings):
    """coro(service, its Funscripts), while the queue is at work."""
    async def go(d):
        s = FakeService(d, names)
        f = s.funscript
        f.o.update(dict({"night": False}, **settings))
        t = asyncio.create_task(f.run())
        try:
            await coro(s, f)
        finally:
            t.cancel()
            await f.close()
            s.store.db.close()
    old = funscript.time
    funscript.time = CLOCK
    try:
        with _folder() as d:
            asyncio.run(go(d))
    finally:
        funscript.time, CLOCK.off = old, 0.0


def _states(f):
    return {r: funscript.NAMES[s] for r, s in f.svc.store.q("SELECT row, state FROM funscripts")}


def test_from_the_queue_to_the_video():
    async def go(s, f):
        a = await f.do_add({"ids": ["100", "101", "999"]}, None)
        assert (a["added"], a["unknown"], a["new"]) == (2, 1, [100, 101]) and a["cost_new"] > a["dur_new"] == 121
        await asyncio.sleep(0.2)
        assert _states(f) == {0: "waiting", 1: "waiting"} and not f.wants, "nothing starts by itself while the nights are off"
        await f.do_go({"on": True}, None)
        assert await _until(lambda: f.row == 0 and f.at.get("step") == "read") and f.wants
        x = (await f.do_state({}, None))
        assert x["working"] and x["queue"][0]["state"] == "begun" and x["queue"][0]["now"]["step"] == "read" and 0 < x["now"]["share"] < 1
        assert await _until(lambda: _states(f) == {0: "done", 1: "done"})
        assert await _until(lambda: not f.now and not f.wants), "start now is over when the queue is empty"
        assert s.stash.found == [[s.stash.paths[100]], [s.stash.paths[101]]] and s.stash.drawn == [["100"], ["101"]], "Stash finds it and draws the heatmap"
        x = await f.do_scene({"id": 100}, None)
        assert x["interactive"] and x["script"] == [[0, 50], [40, 90], [400, 10], [800, 90]] and x["entry"]["info"]["points"] == 4 and x["conf"] == [80]
        a = await f.do_ask({"ids": [100, 101]}, None)
        assert a["ours"] == [100, 101] and not a["new"] and (await f.do_add({"ids": [100]}, None))["added"] == 0 and (await f.do_add({"ids": [100], "again": True}, None))["added"] == 1
        assert _states(f)[0] == "waiting" and s.stash.has(100), "the old script stays until the new one is there"
    _queue(["a.mp4", "b.mp4"], go)


def test_shift_and_delete():
    async def go(s, f):
        await f.do_add({"ids": [100], "now": True}, None)
        assert await _until(lambda: _states(f) == {0: "done"})
        at = os.path.splitext(s.stash.paths[100])[0] + ".funscript"
        x = await f.do_shift({"id": 100, "ms": -100}, None)
        assert [a["at"] for a in json.load(open(at))["actions"]] == [300, 700] and x["entry"]["info"]["shift"] == -100 and len(x["script"]) == 4
        await f.do_shift({"id": 100, "ms": 50}, None)
        assert [a["at"] for a in json.load(open(at))["actions"]] == [50, 90, 450, 850], "always from the original"
        text = open(at).read().replace('"pos":10', '"pos":11')
        open(at, "w").write(text)
        for name in ("shift", "delete"):
            try:
                await getattr(f, "do_" + name)({"id": 100, "ms": 0}, None)
                raise AssertionError("must fail")
            except StashError:
                assert open(at).read() == text and _states(f) == {0: "done"}, "changed by hand: it stays"
        os.remove(at)
        await f.do_shift({"id": 100, "ms": 0}, None)
        x = await f.do_delete({"id": 100}, None)
        assert not os.path.exists(at) and _states(f) == {} and x["entry"] is None and not x["interactive"] and not os.path.exists(f.folder(0)) and s.stash.found[-1] == [s.stash.paths[100]]
    _queue(["a.mp4"], go)


def test_scripts_of_others_and_broken_videos():
    async def go(s, f):
        at = os.path.splitext(s.stash.paths[100])[0] + ".funscript"
        open(at, "w").write('{"actions":[]}')
        a = await f.do_add({"ids": [100, 101, 102, 103], "again": True}, None)
        assert a["other"] == 1 and a["added"] == 3
        f.put([0], front=True)                                         # it came only after the question
        await f.do_go({"on": True}, None)
        assert await _until(lambda: _states(f) == {0: "failed", 1: "failed", 2: "failed", 3: "done"}, 30), _states(f)
        assert open(at).read() == '{"actions":[]}' and "Tag Review has not made" in f.get(0)["err"]
        assert "no video" in f.get(1)["err"] and "Segmentation fault" in f.get(2)["err"] and f.trouble is None
    async def quick(s, f):                                             # a crash waits a minute before the next try
        async def forward():
            while True:
                await asyncio.sleep(0.02)
                CLOCK.off += 5
        t = asyncio.create_task(forward())
        try:
            await go(s, f)
        finally:
            t.cancel()
    _queue(["a.mp4", "broken.mp4", "dies at once.mp4", "d.mp4"], quick)


def test_going_on_after_crashes():
    async def go(s, f):
        await f.do_add({"ids": [100], "now": True}, None)
        for _ in range(5):                                             # it gets further every time, so it is not given up
            k = funscript.size_of(f.folder(0)) if os.path.isdir(f.folder(0)) else 0
            assert await _until(lambda: f.again > CLOCK.time() and f.row is None and funscript.size_of(f.folder(0)) > k)
            f.again = 0.0
        assert _states(f) == {0: "begun"}
    _queue(["dies later.mp4"], go)


def test_trouble_with_the_card_is_not_the_videos_fault():
    async def go(s, f):
        await f.do_add({"ids": [100], "now": True}, None)
        assert await _until(lambda: f.trouble) and "graphics card failed" in f.trouble["text"] and _states(f) == {0: "begun"} and not f.may()
        open(os.path.join(f.dir, "repaired"), "w").close()
        CLOCK.off += 3700
        assert await _until(lambda: _states(f) == {0: "done"}) and f.trouble is None
        which, shutil.which = shutil.which, lambda name: None
        try:
            await f.do_add({"ids": [100], "again": True, "now": True}, None)
            assert await _until(lambda: f.trouble) and "ffmpeg is not installed" in f.trouble["text"] and _states(f) == {0: "begun"}
        finally:
            shutil.which = which
    _queue(["card.mp4"], go)


def test_who_needs_the_card_gets_it():
    async def go(s, f):
        await f.do_add({"ids": [100], "now": True}, None)
        assert await _until(lambda: f.at.get("step") == "read")
        await f.room("a new import")
        assert f.proc is None or f.proc.returncode is not None or not f.at.get("card"), "the card is free"
        assert await _until(lambda: f.proc is None)
        k = funscript.size_of(f.folder(0))
        await asyncio.sleep(0.3)
        assert f.proc is None and funscript.size_of(f.folder(0)) == k and f.wants, "waits for the guest, and a scan still waits for us"
        s.describer.on = True
        f.guests.clear()
        await asyncio.sleep(0.2)
        assert f.proc is None, "the describing model has it"
        s.describer.on = False
        assert await _until(lambda: _states(f) == {0: "done"}) and funscript.size_of(f.folder(0)) > k
    _queue(["a.mp4"], go)


def test_stop_and_drop():
    async def go(s, f):
        await f.do_add({"ids": [100, 101], "now": True}, None)
        assert await _until(lambda: f.at.get("step") == "read")
        await f.do_go({"on": False}, None)
        assert await _until(lambda: f.proc is None and not f.wants) and _states(f) == {0: "begun", 1: "waiting"}
        k = funscript.size_of(f.folder(0))
        await f.do_go({"on": True}, None)
        assert await _until(lambda: f.at.get("step") == "read") and funscript.size_of(f.folder(0)) > k, "goes on where it was"
        await f.do_drop({"ids": [100]}, None)
        assert await _until(lambda: _states(f) == {1: "done"}) and not os.path.exists(f.folder(0)) and not s.stash.has(100)
    _queue(["a.mp4", "b.mp4"], go)


def test_order_of_the_queue():
    async def go(s, f):
        await f.do_add({"ids": [100, 101, 102]}, None)
        await f.do_first({"id": 102}, None)
        assert [x["id"] for x in (await f.do_state({}, None))["queue"]] == [102, 100, 101] and (await f.do_scene({"id": 101}, None))["place"] == 2
        await f.do_add({"ids": [103], "front": True}, None)
        assert f.next() == 3
        f.set(1, state=funscript.BEGUN)
        assert f.next() == 1, "what has been begun first"
        a = await f.do_ask({"ids": [100, 101, 104]}, None)
        assert a["open"] == 2 and a["new"] == [104] and a["before"] == 4
    _queue(["%d.mp4" % i for i in range(5)], go)


def test_a_deleted_scene_and_a_silent_stash():
    async def go(s, f):
        await f.do_add({"ids": [100, 101], "now": True}, None)
        del s.stash.paths[100]
        assert await _until(lambda: _states(f) == {1: "done"}), "deleted in Stash: forgotten"
        assert [x["id"] for x in (await f.do_state({}, None))["last"]] == [101] and os.path.exists(f.folder(1))
        s.store.x("UPDATE items SET gone=1 WHERE row=1")
        assert not (await f.do_state({}, None))["last"] and not os.path.exists(f.folder(1)), "deleted after it was finished"
        await f.do_add({"ids": [102]}, None)
        s.stash.down, f.now = True, True
        assert await _until(lambda: f.trouble) and "does not answer" in f.trouble["text"] and _states(f)[2] == "waiting"
        s.stash.down = False
        CLOCK.off += 130
        assert await _until(lambda: _states(f) == {2: "done"})
        await f.do_add({"ids": [102], "again": True, "now": True}, None)
        assert await _until(lambda: f.at.get("step") == "read")
        s.stash.down = True
        assert await _until(lambda: f.trouble) and f.script(2), "finished, but there is nobody to give it to"
        s.stash.down = False
        CLOCK.off += 130
        assert await _until(lambda: _states(f)[2] == "done" and f.trouble is None)
    _queue(["a.mp4", "b.mp4", "c.mp4"], go)


# ------------------------------------------------------------------ when
def _ts(day, hm):
    h, m = map(int, hm.split(":"))
    return datetime.datetime(2026, 12, day, h, m).timestamp()


def test_nights():
    f = funscript.Funscripts.__new__(funscript.Funscripts)
    f.o = dict(funscript.DEFAULTS, **{"from": "23:30", "until": "07:00"})
    assert f.night(_ts(5, "12:00")) == (_ts(5, "23:30"), _ts(6, "07:00"))
    assert f.night(_ts(5, "23:45")) == f.night(_ts(6, "06:59")) == (_ts(5, "23:30"), _ts(6, "07:00"))
    assert f.night(_ts(6, "07:00")) == (_ts(6, "23:30"), _ts(7, "07:00"))
    f.o.update({"from": "01:00"})
    assert f.night(_ts(5, "00:30")) == (_ts(5, "01:00"), _ts(5, "07:00")) and f.night(_ts(5, "03:00"))[0] == _ts(5, "01:00") and f.night(_ts(5, "09:00"))[0] == _ts(6, "01:00")
    f.o.update({"until": ""})
    assert f.night(5.0) == (5.0, None), "no times: always"


def test_when_it_may_work():
    with _folder() as d:
        async def go():
            s = FakeService(d, ["a.mp4"])
            f = s.funscript
            old, funscript.time = funscript.time, types.SimpleNamespace(time=lambda: now[0])
            try:
                now = [_ts(5, "12:00")]
                assert not f.may()
                now[0] = _ts(6, "01:00")
                assert f.may()
                s.viewer.on = True
                assert not f.may()
                await f.do_settings({"idle": False}, None)
                assert f.may() and s.store.get("funscript")["idle"] is False
                s.viewer.on = False
                x = await f.do_go({"on": False}, None)                 # "stop" lasts until the next night
                assert not f.may() and x["begin"] == _ts(7, "01:00")
                now[0] = _ts(6, "06:59")
                assert not f.may()
                now[0] = _ts(7, "01:01")
                assert f.may()
                await f.do_settings({"night": False}, None)
                assert not f.may()
                now[0] = _ts(7, "15:00")
                s.viewer.on = True
                await f.do_go({"on": True}, None)
                assert f.may(), "start now: also by day, and while somebody is there"
                for bad in ({"order": "best"}, {"from": "25:00"}):
                    try:
                        await f.do_settings(bad, None)
                        raise AssertionError("must fail")
                    except ValueError:
                        pass
            finally:
                funscript.time = old
                s.store.db.close()
        asyncio.run(go())


def test_the_filter_fills_the_nights():
    async def go(s, f):
        s.brain.skip[2] = s.brain.gone[4] = True
        s.store.x("UPDATE items SET dur=3 WHERE row=6")
        open(os.path.splitext(s.stash.paths[108])[0] + ".funscript", "w").write("{}")
        await f.do_go({"on": True}, None)
        assert await _until(lambda: not f.now) and _states(f) == {}, "start now is only for the queue"
        await f.do_settings({"night": True, "from": "", "until": "", "idle": False, "fill": [{"id": "even", "name": "Even ones", "mode": "SCENES"}]}, None)
        assert await _until(lambda: _states(f) == {10: "done", 0: "done"}), _states(f)       # not the left out, deleted, too short one, and the one with a script
        assert f.get(10)["who"] == "filter" and f.get(10)["ended"] < f.get(0)["ended"], "the newest first"
        assert await _until(lambda: not f.wants), "nothing left: a scan can go on"
        FakeFilters.gone, f.nothing = True, 0.0
        try:
            assert await _until(lambda: f.trouble) and s.store.get("funscript")["fill"] == [], "the filter was deleted in Stash"
        finally:
            FakeFilters.gone = False
    _queue(["%d.mp4" % i for i in range(12)], go)


def test_page_and_service_fit_together():
    """Everything the page asks for exists, and nothing in it is called "filter": the server takes that for the scenes to look at."""
    with open(os.path.join(PLUGIN, "ui", "funscripts.js"), encoding="utf-8") as fh:
        js = fh.read()
    names = set(re.findall(r'\b(?:ask|act)\("(\w+)"', js)) | set(re.findall(r"/api/funscript\.(\w+)", js))
    assert len(names) == 11 and all(hasattr(funscript.Funscripts, "do_" + n) for n in names), names
    assert "filter" not in funscript.DEFAULTS and not re.search(r"[{,]\s*filter:", js)


def test_orders():
    with _folder() as d:
        s = FakeService(d, ["%d.mp4" % i for i in range(8)])
        f, every = s.funscript, np.ones(8, bool)
        for order, row in (("new", 7), ("old", 0), ("views", 0), ("short", 0)):
            f.o["order"] = order
            assert f._choose(every, set()) == row, order
        assert f._choose(every, {100}) == 1 and f._choose(np.zeros(8, bool), set()) is None
        s.store.x("UPDATE items SET dur=1e7 WHERE row < 7")
        assert f._choose(every, set()) == 7, "no room on the disk for the others"
        s.store.db.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
