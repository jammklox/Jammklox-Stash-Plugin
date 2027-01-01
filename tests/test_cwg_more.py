"""Tests for what came with CWG 0.2: taste, designs around a chosen picture, parts cut out by hand, copied styles, mosaics, sets and stories,
things that move, the wallpaper of the day, texts from a language model at home.

The made-up library and the helpers are in test_cwg.py. Run from the repo root:
    python -m pytest tests/test_cwg_more.py -q
"""

import asyncio
import base64
import http.server
import io
import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
import types
from contextlib import contextmanager

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_cwg import (  # noqa: E402
    FakeStash, _config, arefused, beta_safe_db, body, page, photo, png, recipe, refused, run, service, svc_recipe, task, words)

from cwg import colors, daily, layouts, mimic, mosaic, motion, render, sources, taste, writer  # noqa: E402
from cwg import recipe as recipes  # noqa: E402
from cwg.films import even  # noqa: E402
from cwg.jobs import Jobs  # noqa: E402
from cwg.maker import Empty  # noqa: E402
from cwg.neighbors import PARTS  # noqa: E402
from cwg.service import Service  # noqa: E402
from cwg.sources import Blocked  # noqa: E402
from cwg.store import Store  # noqa: E402


async def finished(svc, job, seconds=60):
    """Waits for a job and returns what the page would see."""
    i = job["id"] if isinstance(job, dict) else job.id
    end = time.time() + seconds
    while svc.jobs.get(i).state in ("waiting", "running"):
        assert time.time() < end, "takes too long"
        await asyncio.sleep(0.02)
    return svc.jobs.get(i).row()


async def learned(svc):
    """The taste after everything that was clicked until now."""
    svc.taste.stale = True
    await asyncio.to_thread(svc.taste.learn, svc.cfg.db_path, svc.sources.version)
    return svc.taste


# ------------------------------------------------------------------ an update from 0.1
OLD = """CREATE TABLE cuts (pic INTEGER, who INTEGER, box TEXT, points TEXT, area REAL, edges TEXT, neat REAL, perf INTEGER, made REAL, used REAL, bytes INTEGER, own INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL DEFAULT 1,
    hidden INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (pic, who)) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);"""


def test_update_of_the_database():
    """A database of 0.1 gets the new column and tables, and keeps what is in it. Twice is as good as once."""
    async def go(d):
        path = _config(d).db_path
        db = sqlite3.connect(path)
        db.executescript(OLD)
        db.execute("INSERT INTO cuts (pic, who, box, points, area, edges, neat, perf) VALUES (7, 0, '[0.3, 0.1, 0.7, 0.9]', NULL, 0.3, '[0.0, 0.0, 0.0, 0.0]', 0.9, 1)")
        db.execute("INSERT INTO meta VALUES ('settings', ?)", (json.dumps({"tag": "Mine", "quality": 88}),))
        db.commit()
        db.close()
        for _ in range(2):
            s = Store(path)
            assert s.q("SELECT pic, neat, part FROM cuts") == [(7, 0.9, None)] and s.q("SELECT count(*) FROM votes") == [(0,)]
            s.db.close()
        svc = Service(_config(d), FakeStash(8))
        assert svc.settings["tag"] == "Mine" and svc.settings["credit"] is False and svc.settings["daily"]["on"] is svc.settings["writer"]["on"] is False and svc.settings["taste"]["votes"]
        assert svc.cuts.get(7, 0)["part"] is None
        await svc.stop()
    run(go)


def test_large_files_elsewhere():
    """CWG_STORE: cutouts, films and tiles lie on another disk, the database does not."""
    async def go(d):
        env = {"CWG_DATA": os.path.join(d, "data"), "CWG_STORE": os.path.join(d, "big"), "CWG_STASH_CONFIG": os.path.join(d, "none.yml"), "CWG_BETA_SAFE_DB": "", "CWG_TAG_REVIEW": os.path.join(d, "tr"), "CWG_API_KEY": "x"}
        from cwg.config import Config
        svc = Service(Config(env), FakeStash(4))
        assert svc.settings["cut_gb"] == 100 and svc.state()["elsewhere"] == env["CWG_STORE"]
        assert svc.cuts.file(3, 0).startswith(env["CWG_STORE"]) and svc.films.file(1).startswith(env["CWG_STORE"]) and os.path.exists(os.path.join(d, "big", "tiles.db")) and os.path.exists(os.path.join(d, "data", "cwg.db"))
        # 0.1 stored its limit for the small disk with every other setting. It counts only if the user has chosen it.
        svc.store.put("settings", dict(svc.settings, cut_gb=10, quality=88))
        await svc.stop()
        svc = Service(Config(env), FakeStash(4))
        assert svc.settings["cut_gb"] == 100 and svc.settings["quality"] == 88
        svc.set({"cut_gb": 10})
        await svc.stop()
        svc = Service(Config(env), FakeStash(4))
        assert svc.settings["cut_gb"] == 10
        await svc.stop()
    run(go)


def test_right_after_a_start_of_the_machine(monkeypatch):
    """The clock that only goes forward begins at 0 then: nothing may look as if it had been asked minutes ago."""
    async def go(d):
        async with service(d, FakeStash(6)) as svc:
            svc.sources.fresh.clear()
            monkeypatch.setattr(sources, "time", types.SimpleNamespace(monotonic=lambda: 5.0, time=time.time))
            assert await svc.sources.allowed([1, 2], 600) == {1, 2} and await svc.sources.allowed([1, 2, 3]) == {1, 2, 3}
            monkeypatch.undo()
    run(go)


# ------------------------------------------------------------------ taste
def test_taste_of_pictures():
    async def go(d):
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 41))
        s = FakeStash(40)
        for i in range(2, 41, 2):                                  # performer 1, tag 1
            s.pics[i]["rating"] = 100 if i < 16 else 0
        for i in (1, 3, 5, 7, 9):                                  # performer 2, tag 2
            s.pics[i]["rating"] = 20
        s.pics[11]["o"] = 3
        async with service(d, s) as svc:
            t = await learned(svc)
            assert t.n == {"votes": 0, "stash": 13} and t.on()
            p = dict(zip(range(1, 41), t.of(np.arange(1, 41))))
            assert min(p[i] for i in range(2, 41, 2)) > 0.1 > -0.1 > max(p[i] for i in range(1, 41, 2)), p
            up, down = [{(k, n) for k, _, n, _ in t.table()[x]} for x in ("up", "down")]
            assert ("perf", "Ann") in up and ("tag", "Bikini") in up and ("perf", "Bea") in down and not up & down
            t.forget("perf", 1)                                    # this one is no reason any more
            await learned(svc)
            assert ("perf", "Ann") not in {(k, n) for k, _, n, _ in t.table()["up"]} and t.table()["off"] == [["perf", 1, "Ann", 0]] and t.of(np.array([2]))[0] > 0
            t.forget("perf", 1)
            await learned(svc)
            assert ("perf", "Ann") in {(k, n) for k, _, n, _ in t.table()["up"]}
            svc.set({"taste": {"votes": True, "stash": False, "tags": [], "k": 1}})
            await learned(svc)
            assert not t.of(np.arange(1, 41)).any()
            svc.set({"taste": {"votes": True, "stash": False, "tags": [2], "k": 1}})                     # pictures with this tag are liked; the tag itself is no news
            await learned(svc)
            assert t.of(np.array([1]))[0] > 0.1 > t.of(np.array([2]))[0] and ("tag", 2) not in {(k, i) for k, i, _, _ in t.table()["up"]}
            svc.set({"taste": {"votes": True, "stash": True, "tags": [2], "k": 0}})
            assert not t.on()
    run(go)


def test_taste_of_designs():
    async def go(d):
        async with service(d, FakeStash(40)) as svc, page(svc) as ask:
            q = {"type": "wallpaper", "w": 800, "h": 600, "cuts": "no", "layout": ["full", "strips", "mosaic"], "scheme": ["gold", "neon"], "edit": "border"}
            made = []
            for n in range(24):
                code, out, _ = await ask("make", {"q": dict(q, seeds={"l": n + 1, "p": 50 + n, "c": 90 + n, "t": 7})})
                assert code == 200 and out["recipe"]["made"]["style"]["edit"] == "border"
                made.append(out)
            good = [x for x in made if x["recipe"]["made"]["layout"] == "full"]
            bad = [x for x in made if x["recipe"]["made"]["layout"] == "strips"]
            assert len(good) > 2 and len(bad) > 2
            for x in good:
                assert (await ask("vote", {"d": x["d"], "up": "like"}))[0] == 200
            for x in bad:
                await ask("vote", {"recipe": x["recipe"], "up": "dislike"})
            t = await learned(svc)
            assert t.n["votes"] == len(good) + len(bad) and t.factor("layout", "full") > 1.3 and t.factor("layout", "strips") < 0.8 and t.factor("layout", "mosaic") == 1
            await ask("vote", {"d": good[0]["d"], "up": "like"})   # twice is once
            await ask("vote", {"d": good[1]["d"], "up": None})     # taken back
            await ask("vote", {"d": good[2]["d"], "up": "dislike"})                                      # changed their mind
            await learned(svc)
            assert t.n["votes"] == len(good) + len(bad) - 1 and svc.store.one("SELECT count(*) FROM votes WHERE up<0")[0] == len(bad) + 1
            i = (await ask("save", {"recipe": made[0]["recipe"]}))[1]["i"]                              # hearts, favorites and downloads count as well
            up = lambda: svc.store.q("SELECT up FROM votes ORDER BY id DESC LIMIT 1")[0][0]  # noqa: E731
            assert up() == taste.UP["heart"]
            await ask("change", {"i": i, "fav": True})
            assert up() == taste.UP["fav"]
            n = svc.store.one("SELECT count(*) FROM votes")[0]
            await ask("file?i=%d" % i)
            assert up() == taste.UP["fav"] and svc.store.one("SELECT count(*) FROM votes")[0] == n       # a download says less than that
            await ask("delete", {"ids": [i]})
            assert svc.store.one("SELECT count(*) FROM votes")[0] == n, "tidying up is no opinion"
            # What is liked comes more often, and a part of the suggestions ignores that.
            svc.store.x("DELETE FROM votes")
            await learned(svc)
            count = {}
            for k in (0, 1):
                if k:
                    for j in range(40):
                        svc.taste.vote(recipe(photo(1000 + j), made={"layout": "full"}), "like")
                        svc.taste.vote(recipe(photo(1000 + j), made={"layout": "strips"}), "dislike")
                    await learned(svc)
                svc.maker.recent.clear()
                count[k] = [(await svc.maker.make(dict(q, seeds={"l": n + 1, "p": 300 + n, "c": 1, "t": 1})))["made"]["layout"] for n in range(60)]
            assert count[1].count("full") > count[0].count("full") + 8 and count[1].count("strips") < count[0].count("strips") and "strips" in count[1]
            code, out, _ = await ask("taste", {"off": ["layout", "full"]})
            assert code == 200 and ["layout", "full", "full", 0] in out["off"] and ("layout", "strips") in {(x[0], x[1]) for x in out["down"]}
            code, out, _ = await ask("taste", {"forget": True})
            assert not out["up"] and not out["down"] and not out["off"] and out["n"]["votes"] == 0
    run(go)


def test_taste_of_a_big_library():
    """The sums for many pictures: what was liked weighs more, and it stays quick."""
    async def go(d):
        async with service(d, FakeStash(4)) as svc:
            rng, n = np.random.default_rng(1), 60000
            with svc.store:
                svc.store.db.executemany("INSERT INTO pics (id, w, h, rating) VALUES (?, 1, 1, 0)", [(1000 + i,) for i in range(n)])
                svc.store.db.executemany("INSERT OR IGNORE INTO pic_tags VALUES (?, ?)", [(1000 + i, 100 + int(t)) for i in range(n) for t in rng.integers(0, 50, 4)])
            liked = [r[0] for r in svc.store.q("SELECT pic FROM pic_tags WHERE tag=107 ORDER BY pic LIMIT 30")]
            for p in liked:
                svc.taste.vote(recipe(photo(p), made={"layout": "full"}), "like")
            t = time.perf_counter()
            await learned(svc)
            assert time.perf_counter() - t < 8
            ids = np.array([r[0] for r in svc.store.q("SELECT DISTINCT pic FROM pic_tags WHERE tag=107")])
            other = np.array([r[0] for r in svc.store.q("SELECT id FROM pics WHERE id>=1000 AND id NOT IN (SELECT pic FROM pic_tags WHERE tag=107)")])
            assert svc.taste.of(ids).mean() > svc.taste.of(other).mean() + 0.3
    run(go)


# ------------------------------------------------------------------ a design around a chosen picture, and the line with the names
def test_take():
    async def go(d):
        s = FakeStash(40)
        async with service(d, s) as svc:
            q = {"w": 1600, "h": 900, "from": [{"perfs": [1]}], "take": [8]}
            for n in range(12):
                for kind, more in (("wallpaper", {}), ("caption", {"text": "A short text for this picture"})):
                    r = await svc.maker.make(dict(q, type=kind, seeds={"l": n + 1, "p": n, "c": 1, "t": 1}, **more))
                    pics = render.pictures(r)
                    assert 8 in pics and all(1 in s.pics[p]["perfs"] for p in pics), (n, kind, r["made"]["layout"])
            r = await svc.maker.make(dict(q, type="wallpaper", layout="strips", take=[8, 10, 12]))         # as many of them as there is room for
            assert {8, 10, 12} <= set(render.pictures(r))
            r = await svc.maker.make(dict(q, type="wallpaper", w=3840, h=2160, layout="full", take=[4]))         # 1200 x 800: too small, but it is what the user wants
            assert render.pictures(r) == [4]
            r = await svc.maker.make(dict(q, type="wallpaper", w=3200, h=900, screens=2, layout="full", take=[8, 10]))
            assert sorted(render.pictures(r)) == [8, 10]
            r = await svc.maker.make(dict(q, type="wallpaper", layout="cutout"))
            assert render.bodies(r) == [(8, 0)]
            s.touch(8, tags={4})
            svc.sources.fresh.clear()
            assert await arefused(Empty, svc.maker.make(dict(q, type="wallpaper", layout="full"))) == "this picture may not be used"
            r = await svc.maker.make(dict(q, type="wallpaper", layout="full", take=[8, 10]))
            assert render.pictures(r) == [10]
    run(go)


def test_line_with_the_names():
    """Off by default. If it is on, it is a text of its own: small, never a part of the caption."""
    async def go(d):
        s = FakeStash(20)
        s.pics[6]["perfs"] = {1, 2}
        async with service(d, s) as svc:
            q = {"type": "caption", "w": 1200, "h": 900, "layout": "side", "text": "Nothing but *this*", "take": [6], "from": [{"perfs": [1]}]}
            credit = lambda r: [L for L in r["layers"] if L.get("credit")]  # noqa: E731
            assert not credit(await svc.maker.make(q))
            svc.set({"credit": True})
            r = await svc.maker.make(q)
            c, = credit(r)
            assert c["text"] == "Ann · Bea" and c["size"] < 0.03 and c == credit(recipes.check(r))[0]
            i = svc.gallery.save(r)
            assert svc.store.one("SELECT words FROM designs WHERE id=?", (i,))[0] == "Nothing but this", "names are not what the caption says"
            assert not credit(await svc.maker.make(dict(q, credit=False)))
            svc.set({"credit": False})
            r = await svc.maker.make(dict(q, type="wallpaper", layout="cutout", text="", take=[8], credit=True))
            assert [L["text"] for L in credit(r)] == ["Ann"]
            im = np.asarray(await svc.gallery.draw(r, 1200, 900), np.int16)
            box = credit(r)[0]
            y, x = int(box["y"] * 900), int(box["x"] * 1200)
            r["layers"] = [L for L in r["layers"] if not L.get("credit")]
            diff = np.abs(im - np.asarray(await svc.gallery.draw(r, 1200, 900), np.int16)).max(2) > 20
            assert diff.any() and not diff[:max(0, y - 20)].any() and not diff[min(899, y + int(box["h"] * 900) + 20):].any() and not diff[:, :max(0, x - 30)].any()
    run(go)


# ------------------------------------------------------------------ parts cut out by hand
def mask(x0, y0, x1, y1, w=960, h=1280):
    a = np.zeros((h, w), np.uint8)
    a[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = 255
    return png(a)


def test_exact_parts():
    async def go(d):
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 41))
        s = FakeStash(40)
        s.pics[7]["rating"] = 100
        async with service(d, s) as svc, page(svc) as ask:
            code, out, _ = await ask("collect", {"part": "feet", "q": {"perfs": [2]}})
            assert code == 200 and out["n"] == 0 and len(out["pics"]) == 6 and out["pics"][0]["pic"] == 7 and out["pics"][0]["perf"] == 2
            assert np.allclose(out["pics"][0]["box"], [0.4, 0.8, 0.6, 0.9])
            skip = [p["pic"] for p in out["pics"]]
            assert not set(skip) & {p["pic"] for p in (await ask("collect", {"part": "feet", "q": {"perfs": [2]}, "skip": skip}))[1]["pics"]}
            for i in (7, 9, 11, 13):
                code, out, _ = await ask("cut_save", {"pic": i, "mask": base64.b64encode(mask(0.41, 0.8, 0.59, 0.9)).decode(), "perf": 2, "part": " Feet "})
                assert code == 200 and out["who"] == 100 and [c["part"] for c in out["cuts"] if c["who"] == 100] == ["feet"]
            code, out, _ = await ask("collect", {"part": "feet", "q": {"perfs": [2]}})
            assert out["n"] == 4 and not {7, 9, 11, 13} & {p["pic"] for p in out["pics"]}, "never the same one twice"
            code, out, _ = await ask("collect", {"part": "left hand", "q": {"perfs": [2]}})              # a part nobody has looked for: pictures without a proposal
            assert code == 200 and out["pics"][0]["box"] is None and "left hand" not in PARTS
            assert (await ask("collect", {"part": "schoolgirl", "q": {}}))[0] == 400
            assert svc.sources.exact() == {"feet": 4} and (await ask("state"))[1]["exact"] == {"feet": 4}
            assert [c["pic"] for c in (await ask("browse", {"parts": ["feet"]}))[1]["cuts"]] and not (await ask("browse", {"parts": ["left hand"]}))[1]["cuts"]
            for i in (2, 7, 9, 15):
                await svc.cuts.of(i)
            q = {"type": "wallpaper", "w": 1000, "h": 800, "layout": "cutout", "rule": "warn", "cuts": "ready"}
            for n in range(6):                                     # who asks for a body gets a body, never just feet
                r = await svc.maker.make(dict(q, seeds={"l": n + 1, "p": n, "c": 1, "t": 1}))
                assert all(w < 100 for _, w in render.bodies(r))
            for n in range(6):
                r = await svc.maker.make(dict(q, seeds={"l": n + 1, "p": n, "c": 1, "t": 1}, **{"from": [{"exact": ["feet"], "perfs": [2]}]}))
                (pic, who), = render.bodies(r)
                cut = next(L for L in r["layers"] if L["t"] == "cut")
                assert who == 100 and pic in (7, 9, 11, 13) and np.allclose(cut["region"], svc.cuts.get(pic, 100)["box"])
            r = await svc.maker.make(dict(q, **{"from": [{"parts": ["feet"], "perfs": [2]}]}))            # asked for feet: the exact ones come first
            assert render.bodies(r)[0][1] == 100
            r = await svc.maker.make(dict(q, layout="full", **{"from": [{"exact": ["feet"]}]}))           # as a picture: close to this part
            assert render.pictures(r)[0] in (7, 9, 11, 13) and r["layers"][0]["zoom"] > 1.5
            assert (await arefused(Empty, svc.maker.make(dict(q, **{"from": [{"exact": ["feet"], "perfs": [1]}]})))).startswith("no picture")
            code, out, _ = await ask("cut_change", {"pic": 7, "who": 100, "do": "part", "part": ""})      # it is somebody as a whole after all
            assert code == 200 and svc.cuts.get(7, 100)["part"] is None and svc.sources.exact() == {"feet": 3}
            await ask("cut_save", {"pic": 9, "who": 100, "mask": base64.b64encode(mask(0.42, 0.8, 0.58, 0.9)).decode()})
            assert svc.cuts.get(9, 100)["part"] == "feet", "painting on it does not change what it is"
            s.touch(11, tags={4})
            await svc.sources.sync()
            assert svc.sources.exact() == {"feet": 2}
    run(go)


# ------------------------------------------------------------------ copied styles
def scene(w=900, h=600, tint=(1.0, 0.85, 0.6), dark=1.0, noise=0, seed=1):
    """A painted landscape in a certain light."""
    y, x = np.mgrid[0:h, 0:w] / h
    a = np.stack([0.35 + 0.5 * y, 0.45 + 0.2 * y, 0.75 - 0.4 * y], 2)
    a[np.hypot(x - 0.9, y - 0.35) < 0.12] = (0.98, 0.95, 0.8)
    a[y > 0.7 + 0.06 * np.sin(6 * x)] = (0.15, 0.3, 0.18)
    a = a * np.array(tint) * dark + (np.random.default_rng(seed).normal(0, noise / 255, (h, w, 1)) if noise else 0)
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def test_study_of_a_style():
    warm, cold, gray = mimic.study(scene()), mimic.study(scene(tint=(0.6, 0.85, 1.0), dark=0.5)), mimic.study(scene().convert("L").convert("RGB"))
    for m in (warm, cold, gray):
        p = m["palette"]
        assert colors.contrast(p["fg"], p["bg"]) >= 7 and colors.contrast(p["accent"], p["bg"]) >= 3.1 and m["panels"] == 1 and not m["border"]
        assert recipes.tone(m["tone"]) == m["tone"]
    assert gray["tone"]["s"] < 0.012 <= warm["tone"]["s"] and colors.lch(gray["palette"]["accent"])[1] < 0.01 and cold["tone"]["y"][3] < warm["tone"]["y"][3]
    im = scene(seed=3)
    mean = lambda look, m: np.asarray(render.tone(im, look, dict(m["palette"], tone=m["tone"])), float).reshape(-1, 3).mean(0)  # noqa: E731
    a, b, c = mean("copy", warm), mean("copy", cold), mean("copy", gray)
    assert a[0] - a[2] > b[0] - b[2] + 15 and a.sum() > b.sum() + 60 and np.ptp(c) < 4, (a, b, c)
    assert np.abs(a - np.asarray(im, float).reshape(-1, 3).mean(0)).max() < 12, "its own style changes nothing much"
    # frame, panels, grain, dark corners
    framed = Image.new("RGB", (980, 680), "#fdfdfd")
    framed.paste(scene(), (40, 40))
    m = mimic.study(framed)
    assert 0.04 < m["border"] < 0.08 and colors.lch(m["line"])[0] > 0.95 and m["panels"] == 1
    three = Image.new("RGB", (1240, 600), "#101010")
    for k, x in enumerate((0, 420, 840)):
        three.paste(scene(400, 600, tint=((1, 0.8, 0.6), (0.6, 0.8, 1), (0.8, 1, 0.7))[k]), (x, 0))
    m = mimic.study(three)
    assert m["panels"] == 3 and m["row"]
    four = Image.new("RGB", (1200, 800))
    for k in range(4):
        four.paste(scene(600, 400, tint=((1, 0.8, 0.6), (0.5, 0.7, 1), (0.8, 1, 0.7), (1, 0.6, 0.9))[k], dark=(1, 0.5, 0.9, 0.45)[k]), (600 * (k % 2), 400 * (k // 2)))
    m = mimic.study(four)
    assert m["panels"] == 4 and not m["row"]
    assert mimic.study(scene(noise=14))["grain"] > 0.2 > 0.05 > warm["grain"]
    y, x = np.mgrid[0:600, 0:900]
    d = np.hypot(x / 900 - 0.5, y / 600 - 0.5) / 0.7071
    assert mimic.study(Image.fromarray((np.full((600, 900, 3), 170) * (1 - 0.7 * np.clip(d - 0.3, 0, 1))[:, :, None]).astype(np.uint8)))["vignette"] > 0.2 and not warm["vignette"]
    mimic.study(Image.new("RGB", (30, 20), "red"))
    mimic.study(Image.new("RGB", (2000, 90), "black"))


def test_copied_styles():
    async def go(d):
        s = FakeStash(20)
        s.pics[5]["tags"].add(4)
        async with service(d, s) as svc, page(svc) as ask:
            out = io.BytesIO()
            scene(tint=(0.5, 0.8, 1), noise=10).save(out, "PNG")
            code, one, _ = await ask("study", {"data": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()})
            assert code == 200 and (await ask("study", {"pic": 3}))[0] == 200 and (await ask("study", {"pic": 5}))[0] == 403 and (await ask("study", {"data": "bm90aGluZw=="}))[0] == 404
            files = [os.path.join(p, f) for p, _, fs in os.walk(d) for f in fs]
            assert not [f for f in files if open(f, "rb").read(8) == b"\x89PNG\r\n\x1a\n"], "the file is not kept"
            style = one["style"]
            i = (await ask("manner", {"name": "Cold sea", "style": style}))[1]["i"]
            assert (await ask("sample?manner=%d" % i))[0] == 200 and (await ask("sample?manner=99"))[0] == 400
            assert [m["name"] for m in (await ask("state?lists=1"))[1]["lists"]["manners"]] == ["Cold sea"]
            q = {"type": "wallpaper", "w": 900, "h": 600, "layout": "focus", "manner": i}
            r = await svc.maker.make(q)
            assert r["palette"]["bg"] == style["palette"]["bg"] and r["palette"]["tone"] == style["tone"] and r["made"]["style"]["look"] == "copy" and r["grade"]["grain"] == style["grain"]
            assert any(L.get("look") == "copy" for L in r["layers"]) and recipes.check(r)["palette"] == r["palette"]
            await svc.gallery.draw(r, 900, 600)
            await ask("manner", {"i": i, "name": "Cold sea", "style": dict(style, use={"colors": False, "tone": True, "frame": False, "layout": False})})
            r = await svc.maker.make(dict(q, scheme="gold"))
            assert r["palette"]["scheme"] == "gold" and r["palette"]["tone"] == style["tone"]
            await ask("manner", {"i": i, "name": "Cold sea", "style": dict(style, use={"colors": True, "tone": False, "frame": False, "layout": False})})
            r = await svc.maker.make(q)
            assert r["palette"]["bg"] == style["palette"]["bg"] and "tone" not in r["palette"] and r["made"]["style"]["look"] != "copy"
            assert (await ask("manner", {"name": "x", "style": dict(style, tone={"y": [1], "c": [], "s": 0})}))[0] == 400
            assert (await ask("manner", {"i": i, "gone": True}))[1]["manners"] == [] and (await svc.maker.make(q))["palette"]["scheme"] != "copy"
    run(go)


# ------------------------------------------------------------------ mosaics
def test_where_tiles_go():
    rng = np.random.default_rng(5)
    flat_ = [Image.new("RGB", (30, 30), tuple(int(v) for v in rng.integers(0, 256, 3))) for _ in range(300)]
    left = Image.new("RGB", (30, 30), "#000000")
    left.paste("#ffffff", (0, 0, 15, 30))                          # white on its left side
    signs = np.array([mosaic.fields(im, (0, 0, 30, 30)) for im in [*flat_, left]])
    ids = list(range(1, 302))
    goal = np.zeros((3 * 12, 3 * 16, 3), np.uint8) + np.uint8([200, 40, 40])
    goal[:, 24:] = (40, 60, 200)
    goal[15:18, 9:12] = [[0, 0, 0], [0, 0, 0], [255, 255, 255]]     # white on its right side: fits only mirrored
    t = np.array(mosaic.match(goal, ids, signs, 16, 12, seed=1)).reshape(12, 16)
    assert t[5, 3] == -301 and mosaic.match(goal, ids, signs, 16, 12, seed=1) == t.ravel().tolist()
    mean = lambda a: np.mean([np.asarray(flat_[abs(i) - 1].resize((1, 1)), float).ravel() for i in a.ravel() if abs(i) <= 300], 0)  # noqa: E731
    assert mean(t[:, :8])[0] > mean(t[:, :8])[2] + 40 and mean(t[:, 8:])[2] > mean(t[:, 8:])[0] + 40
    for y in range(12):
        for x in range(16):
            near = np.abs(t[max(0, y - 2):y + 3, max(0, x - 2):x + 3])
            assert (near == abs(t[y, x])).sum() == 1, "never twice close to each other"
    few = mosaic.match(goal, ids[:30], signs[:30], 16, 12)         # not enough pictures: then they have to come again
    assert len(few) == 192
    for n, a, shape in ((1200, 16 / 9, "square"), (1200, 9 / 20, "wide"), (300, 32 / 9, "tall"), (99999, 1, "square"), (1, 1, "square")):
        c, r = mosaic.grid(n, a, shape)
        assert mosaic.FEWEST * 0.85 < c * r < mosaic.MOST * 1.1 and abs(a * r / c / mosaic.SHAPES[shape] - 1) < 0.12


def test_pictures_for_a_mosaic(tmp_path):
    t = mosaic.Tiles(str(tmp_path / "t.db"), None, None, None)
    ids = np.arange(1, 30001)

    def copied(l):
        t.db.execute("BEGIN")
        t.db.executemany("INSERT OR IGNORE INTO tiles VALUES (?, '', '')", [(int(i),) for i in l])
        t.db.execute("COMMIT")
    first = t.choose(ids, 4800, 1)
    assert len(set(first)) == 4800 and np.array_equal(first, t.choose(ids, 4800, 1)) and not np.array_equal(first, t.choose(ids, 4800, 2))
    copied(first)
    assert len(set(t.choose(ids, 4800, 2)) - set(first)) == mosaic.NEW, "the next one reads only a few"
    copied(range(1, 20001))
    many = t.choose(ids, 4800, 3)
    assert len(many) == mosaic.MANY and (~np.isin(many, first) & (many > 20000)).sum() == mosaic.NEW, "what is there is used"
    copied(ids)
    assert len(t.choose(ids, 4800, 4)) == mosaic.MANY and np.array_equal(t.choose(ids[:900], 4800, 5), ids[:900])
    t.db.close()


def test_mosaic():
    async def go(d):
        s = FakeStash(60)
        s.pics[9]["tags"].add(4)
        async with service(d, s) as svc, page(svc) as ask:
            q = {"type": "mosaic", "w": 1600, "h": 1000, "tiles": 300, "take": [7], "from": [{}], "mix": 0.5, "seeds": {"l": 1, "p": 2, "c": 3, "t": 4}}
            code, job, _ = await ask("mosaic", {"q": q})
            out = await finished(svc, job)
            assert code == 200 and out["state"] == "done" and (await ask("job", {"i": job["id"]}))[1]["state"] == "done", out
            r, asked = out["result"]["recipe"], len([a for a in s.asked if a[0] == "thumbnail"])
            b, used = r["bg"], set(render.tiles(r))
            assert b["pic"] == 7 and len(b["tiles"]) == b["cols"] * b["rows"] and len(used) > 40 and not used & {7, 9} and render.pictures(r) == [7]
            assert r["made"]["layout"] == "tiles" and recipes.check(r)["bg"] == b and asked == 58
            big = await svc.gallery.draw(r, 1600, 1000)
            one = np.asarray(big.resize((8, 5), Image.BOX), float)
            goal = np.asarray((await svc.media.open(7))[0].crop([int(v) for v in render.window(dict(b, w=1, h=1), 3000, 4000, 1600, 1000)]).resize((8, 5), Image.BOX), float)
            assert np.corrcoef(one.ravel(), goal.ravel())[0, 1] > 0.8, "from far away it is the picture"
            small = np.asarray((await svc.gallery.draw(r, 400, 250)).resize((8, 5), Image.BOX), float)
            assert np.abs(small - one).mean() < 9, "the preview shows the same"
            again = await finished(svc, (await ask("mosaic", {"q": q}))[1])
            assert again["result"]["recipe"]["bg"]["tiles"] == b["tiles"] and len([a for a in s.asked if a[0] == "thumbnail"]) == asked, "the second time nothing has to be read"
            keep = await finished(svc, (await ask("mosaic", {"q": dict(q, take=[], seeds={"l": 9}, keep={"picks": r["made"]["picks"]})}))[1])
            assert keep["result"]["recipe"]["bg"]["pic"] == 7 and keep["result"]["recipe"]["bg"]["tiles"] != b["tiles"]
            i = (await ask("save", {"recipe": r}))[1]["i"]
            code, before, _ = await ask("design?i=%d" % i)
            assert code == 200 and svc.pictures and svc.store.q("SELECT pic FROM design_pics WHERE design=?", (i,)) == [(7,)]
            # One of the tiles becomes private: nothing of it stays, and the mosaic goes on with another picture in its place.
            gone = sorted(used)[0]
            s.touch(gone, tags={4})
            svc.sources.fresh.clear()
            code, after, _ = await ask("design?i=%d" % i)
            assert code == 200 and after != before and not svc.tiles.db.execute("SELECT 1 FROM tiles WHERE pic=?", (gone,)).fetchall()
            got = await svc.tiles.get(b, 800, 500)
            other = [k for k, v in got.items() if k != gone and v is got[gone]]
            assert other and other[0] != gone and (await ask("designs", {}))[1]["n"] == 1
            s.touch(7, tags={4})                                   # the picture it forms is no longer allowed: then there is no mosaic
            svc.sources.fresh.clear()
            assert (await ask("design?i=%d" % i))[0] == 403 and (await ask("designs", {}))[1]["n"] == 0
            out = await finished(svc, (await ask("mosaic", {"q": dict(q, take=[7])}))[1])
            assert out["state"] == "error" and out["code"] == "take"
            out = await finished(svc, (await ask("mosaic", {"q": dict(q, take=[], **{"from": [{"rating": 100}]})}))[1])
            assert out["state"] == "error" and out["code"] == "none"
            for bad in (dict(b, tiles=b["tiles"][1:]), dict(b, cols=1, rows=len(b["tiles"])), dict(b, cols=200, rows=100, tiles=[1] * 20000)):
                refused(ValueError, recipes.check, recipe(bg=bad))
    run(go)


def test_a_mosaic_can_be_stopped():
    async def go(d):
        s = FakeStash(300)
        for x in s.pics.values():
            x.update(w=900, h=1200)
        async with service(d, s) as svc, page(svc) as ask:
            job = (await ask("mosaic", {"q": {"w": 800, "h": 600}}))[1]
            while svc.jobs.get(job["id"]).done < 5:
                await asyncio.sleep(0.01)
            assert (await ask("state"))[1]["jobs"][0]["total"] == 299
            await ask("job_stop", {"i": job["id"]})
            out = await finished(svc, job)
            assert out["state"] == "stopped" and out["result"] is None and not (await ask("state"))[1]["jobs"]
    run(go)


# ------------------------------------------------------------------ things that move
def flat_join(planes, W, H):
    """All planes in their place, without any movement."""
    out = np.zeros((H, W, 3), np.float32)
    for p in planes:
        a = np.asarray(p.im, np.float32)
        part = out[p.y:p.y + a.shape[0], p.x:p.x + a.shape[1]]
        part[:] = a[:, :, :3] + (part * (255 - a[:, :, 3:]) / 255 if a.shape[2] == 4 else 0)
    return out


def test_planes_are_the_picture():
    """Without movement the planes together are what the painter paints."""
    async def go(d):
        async with service(d, FakeStash(40)) as svc:
            seen = set()
            for name in ("cutout", "halo", "row", "polaroids", "popout", "focus", "shapes", "behind", "bubbles", "list", "poster", "over"):
                kind = "caption" if "caption" in layouts.LAYOUTS[name][1]["types"] and name != "popout" else "wallpaper"
                text = "# BIG\nA few *words* more" if name == "behind" else "- one\n- two and more\n- and a third line here" if name in ("bubbles", "list") else "Some *words* for it"
                r = await svc.maker.make({"type": kind, "w": 960, "h": 600, "layout": name, "rule": "warn", "text": text if kind == "caption" else "", "seeds": {"l": 3, "p": 4, "c": 5, "t": 6}})
                r["grade"] = {"vignette": 0.4}
                p = await svc.films.planes(r, 960, 600)
                want = np.asarray(await svc.gallery.draw(r, 960, 600), np.float32)
                got = flat_join(p, 960, 600)
                # Where a body was cut out of its own picture the ground below it is closed, and the body lies above it again.
                off = np.abs(got - want).max(2)
                assert off.mean() < 2.5 and (off > 40).mean() < 0.01, (name, off.mean(), (off > 40).mean())
                assert p[0].deep == 0 and 2 <= len(p) <= 10 and p[-1].deep is None
                seen.add(len(p))
            assert len(seen) > 1
    run(go)


def test_a_person_steps_out_of_the_picture():
    """A single full picture gets depth too: its person is a plane, and behind it the colors around it are closed, without a new picture."""
    async def go(d):
        async with service(d, FakeStash(10)) as svc:
            r = svc_recipe(svc, photo(1, flip=True), w=900, h=1200)
            p = await svc.films.planes(r, 900, 1200)
            assert [round(q.deep, 2) for q in p] == [0, 0.85]
            ground, want = np.asarray(p[0].im, np.int16), np.asarray(await svc.gallery.draw(r, 900, 1200), np.int16)
            on = np.abs(want - np.int16([220, 180, 150])).max(2) < 30
            assert on.mean() > 0.2 and np.abs(ground[on] - np.int16([220, 180, 150])).max(1).min() > 25, "nothing of the person is left in the ground"
            assert np.abs(ground[~on] - want[~on]).mean() < 3
            a = list(motion.frames(p, 900, 1200, 0.5, "drift", 1.0, rate=12))
            assert len(a) == 6 and all(x.shape == (1200, 900, 3) for x in a) and np.abs(a[0].astype(int) - a[3]).mean() > 0.5
            assert (await svc.films.planes(svc_recipe(svc, photo(1, blur=0.02), w=900, h=1200), 900, 1200))[0].deep == 0
    run(go)


def test_no_border_comes_into_view():
    """A ground in one color, a body at the border: in every moment of every movement there is no gap."""
    W, H = 320, 180
    ground = motion.Plane(Image.new("RGB", (W, H), (200, 100, 50)), 0, 0, 0.0)
    near = motion.Plane(Image.new("RGBa", (80, 90), (0, 200, 0, 255)), 120, 90, 1.0)          # stands on the lower border
    for way in motion.WAYS:
        all_ = list(motion.frames([ground, near], W, H, 2, way, 1.5, rate=16))
        for a in all_:
            assert (a.max(2) > 60).all(), way
            assert (a[-1, 150:170, 1] > 150).all(), "the body still stands on the border"
        assert np.abs(all_[0].astype(int) - all_[-1]).mean() < np.abs(all_[0].astype(int) - all_[len(all_) // 2]).mean() + 1, "the end goes on into the beginning"


def test_closing_a_hole():
    im, hole = scene(400, 300), Image.new("L", (400, 300), 0)
    hole.paste(255, (150, 80, 260, 240))
    out = motion.closed(im, hole)
    a, b = np.asarray(im, int), np.asarray(out, int)
    assert (np.abs(a - b)[:, :140] < 2).all() and a[70:250, 140:270].min((0, 1)).tolist() <= (b[100:200, 170:240].min((0, 1)) + 12).tolist()
    assert np.abs(np.diff(b[90:230, 160:250].sum(2), axis=1)).max() < 40, "smooth"


def test_films():
    """One design and a story as MP4: right size, right length, and they can be read."""
    import av

    def facts(path):
        with av.open(path) as f:
            s = f.streams.video[0]
            n = [x.to_ndarray(format="rgb24") for x in f.decode(video=0)]
            c = s.codec_context
            return c.width, c.height, float(s.average_rate), len(n), n, c.pix_fmt

    async def go(d):
        s = FakeStash(20)
        async with service(d, s, threads=2) as svc, page(svc) as ask:
            r = svc_recipe(svc, photo(1), body(2, x=0.05), words("Hello *there*", x=0.5, w=0.45, y=0.3, h=0.3, plate="box"), w=700, h=451)
            n = svc.keep(r)
            code, job, _ = await ask("film_make", {"d": n, "way": "drift", "seconds": 3, "short": 300, "k": 1})
            assert (await ask("film_make", {"d": n, "way": "drift", "seconds": 3, "short": 300, "k": 1, "title": "Twice"}))[1]["id"] == job["id"], "a double click makes one film"
            out = await finished(svc, job)
            assert code == 200 and out["state"] == "done", out
            f = (await ask("films", {}))[1]["films"]
            assert [(x["id"], x["kind"], x["w"], x["h"], x["seconds"]) for x in f] == [(out["result"]["film"], "wallpaper", 466, 300, 3.0)] and f[0]["bytes"] > 5000 and f[0]["title"] == "Hello there"
            w, h, rate, frames, pics, fmt = facts(svc.films.file(f[0]["id"]))
            assert (w, h, rate, frames, fmt) == (466, 300, 30, 90, "yuv420p")
            still = np.asarray((await svc.gallery.draw(r, 466, 300)), int)
            assert np.abs(pics[0].astype(int) - still).mean() < 12 and np.abs(pics[0].astype(int) - pics[45]).mean() > 1 and np.abs(pics[0].astype(int) - pics[89]).mean() < 3
            code, data, head = await ask("film?i=%d&show=1" % f[0]["id"], Range="bytes=0-99")
            assert code == 206 and len(data) == 100 and head["Content-Type"] == "video/mp4" and "inline" in head["Content-Disposition"]
            assert "cwg-film-%d-hello-there-466x300.mp4" % f[0]["id"] in (await ask("film?i=%d" % f[0]["id"]))[2]["Content-Disposition"]
            code, data, head = await ask("film?i=%d&poster=1" % f[0]["id"])
            assert code == 200 and head["Content-Type"] == "image/jpeg" and np.abs(np.asarray(Image.open(io.BytesIO(data)), int) - still).mean() < 12, "its first picture"
            # a story: three designs, one of them in another shape
            ids = [(await ask("save", {"recipe": recipe(photo(k), words(t), w=w, h=h)}))[1]["i"] for k, t, w, h in ((3, "One", 800, 600), (5, "Two words", 800, 600), (7, "And the end of it", 600, 900))]
            q = {"ids": ids, "play": {"speed": 4, "fade": "fade"}, "short": 240, "title": "Night"}
            job, same, other = [(await ask("film_make", x))[1] for x in (q, q, dict(q, short=300))]
            assert same["id"] == job["id"] != other["id"]
            await ask("job_stop", {"i": other["id"]})
            out = await finished(svc, job)
            assert out["state"] == "done", out
            w, h, _, frames, pics, _ = facts(svc.films.file(out["result"]["film"]))
            secs = [motion.reading(t) / 4 for t in ("One", "Two words", "And the end of it")]
            assert (w, h) == (320, 240) and abs(frames / 30 - sum(secs)) < 0.2
            assert np.asarray(pics[-1])[:, :20].mean() < np.asarray(pics[-1])[:, 120:200].mean(), "another shape stands on its own dark copy"
            # stopped: nothing stays
            job = (await ask("film_make", {"d": n, "seconds": 30, "short": 440}))[1]
            while svc.jobs.get(job["id"]).done < 3 or svc.jobs.get(job["id"]).total < 100:
                await asyncio.sleep(0.02)
            await ask("job_stop", {"i": job["id"]})
            assert (await finished(svc, job))["state"] == "stopped"
            assert sorted(os.listdir(svc.cfg.film_dir)) == sorted("%d.mp4%s" % (x["id"], e) for x in (await ask("films", {}))[1]["films"] for e in ("", ".jpg")) and len(os.listdir(svc.cfg.film_dir)) == 4
            # a picture becomes private: its films are gone
            s.touch(2, tags={4})
            svc.sources.fresh.clear()
            assert (await ask("film?i=%d" % f[0]["id"]))[0] == 403 and not os.path.exists(svc.films.file(f[0]["id"])) and len((await ask("films", {}))[1]["films"]) == 1
            await ask("film_delete", {"ids": [out["result"]["film"]]})
            assert not os.listdir(svc.cfg.film_dir)
    run(go)


def test_sizes_of_films():
    assert even(1920, 1080, 1080) == (1920, 1080) and even(5120, 1440, 1080) == (3840, 1080) and even(1179, 2556, 1080) == (1080, 2342) and even(3441, 1441) == (3440, 1440)
    for w, h in ((240, 240), (12000, 3000), (999, 701)):
        a, b = even(w, h, 2160)
        assert a % 2 == b % 2 == 0 and abs(a / b / (w / h) - 1) < 0.02


def test_preview_and_page_that_move():
    async def go(d):
        s = FakeStash(10)
        async with service(d, s) as svc, page(svc) as ask:
            n = svc.keep(svc_recipe(svc, photo(1), body(3), words("</script><b>\"Hi\" & *you*", y=0.6, h=0.2), w=1200, h=800))
            code, out, _ = await ask("motion", {"d": n, "w": 600})
            assert code == 200 and out["w"] == 600 and len(out["planes"]) == 4 and [p["still"] for p in out["planes"]] == [False, False, False, True]
            for k in range(len(out["planes"])):
                code, data, _ = await ask("plane?key=%d&n=%d" % (out["key"], k))
                im = Image.open(io.BytesIO(data))
                assert code == 200 and im.format == "WEBP" and abs(im.width / 600 - out["planes"][k]["w"]) < 0.01
            assert (await ask("plane?key=1&n=0"))[0] == 400
            code, data, head = await ask("page?d=%s&k=1&way=sway" % n)
            text = data.decode()
            assert code == 200 and "attachment" in head["Content-Disposition"] and head["Content-Security-Policy"] == "sandbox" and text.count("data:image/webp") == 4 and not re.search(r"https?://", text), "needs nothing from outside"
            title = re.search(r"<title>(.*?)</title>", text)[1]
            assert "<" not in title and "Hi" in title and text.count("</script>") == 1
            s.touch(3, tags={4})
            svc.sources.fresh.clear()
            assert (await ask("plane?key=%d&n=0" % out["key"]))[0] == 403 and (await ask("plane?key=%d&n=0" % out["key"]))[0] == 400 and not svc.films.kept
    run(go)


# ------------------------------------------------------------------ sets and stories
def test_sets():
    async def go(d):
        s = FakeStash(20)
        async with service(d, s) as svc, page(svc) as ask:
            ids = [(await ask("save", {"recipe": recipe(photo(k), words("Text number %d" % k))}))[1]["i"] for k in (1, 2, 3, 4)]
            a, b, c, e = ids
            i = (await ask("group", {"ids": [c, a, b, a, 999], "title": "Three", "kind": "set"}))[1]["i"]
            j = (await ask("group", {"ids": [e, b], "title": "Tale", "kind": "story", "play": {"speed": 9, "fade": "slide", "loop": False}}))[1]["i"]
            g = {x["id"]: x for x in (await ask("groups", {}))[1]["groups"]}
            assert [x["id"] for x in g[i]["designs"]] == [c, a, b] and g[j]["kind"] == "story" and g[j]["play"] == {"speed": 4.0, "fade": "slide", "move": True, "loop": False, "shuffle": False} and g[j]["designs"][0]["seconds"] == motion.reading("Text number 4")
            assert [x["id"] for x in (await ask("designs", {"series": i}))[1]["designs"]] == [c, a, b]
            assert all(x["v"] > 0 for x in g[i]["designs"]) and svc.store.one("SELECT count(*) FROM votes")[0] == 4
            await ask("save", {"recipe": recipe(photo(6)), "quiet": True})
            assert svc.store.one("SELECT count(*) FROM votes")[0] == 4, "a set is one opinion, not ten"
            await ask("group", {"i": i, "ids": [b, c], "title": "Two"})
            g, = (await ask("groups", {"i": i}))[1]["groups"]
            assert g["title"] == "Two" and [x["id"] for x in g["designs"]] == [b, c]
            s.touch(3, tags={4})
            await svc.sources.sync()
            assert [x["id"] for x in (await ask("groups", {"i": i}))[1]["groups"][0]["designs"]] == [b], "what may not be shown is not in it"
            assert (await ask("group", {"ids": [], "title": "x"}))[0] == 400 and (await ask("group", {"ids": [a], "title": "Schoolgirl"}))[0] == 400 and (await ask("group", {"i": 999, "ids": [a]}))[0] == 400
            await ask("delete", {"ids": [e, b]})
            assert svc.store.q("SELECT id FROM series") == [(i,)], "a set without designs is gone"
            await ask("group", {"i": i, "gone": True})
            assert not svc.store.q("SELECT 1 FROM series UNION ALL SELECT 1 FROM series_designs") and [x for x, in svc.store.q("SELECT id FROM designs ORDER BY id")][:2] == [a, c]
    run(go)


# ------------------------------------------------------------------ the wallpaper of the day
def test_time_slots():
    at = lambda h, m=0: time.mktime((2027, 3, 5, h, m, 0, 0, 0, -1))  # noqa: E731
    assert daily.slot("day", at(0)) == daily.slot("day", at(23, 59)) == "2027-03-05" and daily.slot("6h", at(5, 59)) == "2027-03-05T00" and daily.slot("6h", at(18)) == "2027-03-05T18"
    assert daily.slot("12h", at(11)) != daily.slot("12h", at(12)) and daily.slot("hour", at(7)) == "2027-03-05T07" and daily.slot("nonsense", at(9)) == "2027-03-05"


def test_wallpaper_of_the_day():
    async def go(d):
        s = FakeStash(30)
        async with service(d, s) as svc, page(svc) as ask:
            async def day(path, method="GET", **head):
                import aiohttp
                async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as c, c.request(method, "http://%s:%d/day/%s" % (ask.host, ask.port, path), headers={k.replace("_", "-"): v for k, v in head.items()}) as r:
                    return r.status, await r.read(), r.headers
            screens = [{"name": "My PC", "w": 1280, "h": 720, "q": {"layout": "full", "seeds": {"l": 1}, "keep": {"picks": []}}, "label": "Mine"}, {"name": "Phone", "w": 540, "h": 1200, "with": "my-pc", "every": "6h", "q": {}}]
            assert (await day("/my-pc"))[0] == 404
            code, out, _ = await ask("set", {"settings": {"daily": {"on": True, "screens": screens}}})
            o = out["settings"]["daily"]
            token = o["token"]
            assert code == 200 and len(token) >= 24 and [x["key"] for x in o["screens"]] == ["my-pc", "phone"] and o["screens"][1]["with"] == "my-pc" and "seeds" not in o["screens"][0]["q"] and "keep" not in o["screens"][0]["q"]
            # Without any login, but only with the secret, only to look, only at home, and not for a browser that Beta Safe censors.
            code, data, head = await day(token + "/my-pc.jpg")
            im = Image.open(io.BytesIO(data))
            assert code == 200 and im.size == (1280, 720) and im.format == "JPEG" and head["Cache-Control"] == "no-store" and "Access-Control-Allow-Origin" not in head
            assert (await day(token + "/my-pc"))[1] == data and (await day(token + "/my-pc", "HEAD"))[0] == 200
            no = [await day(token[:-1] + "/my-pc.jpg"), await day(token + "x/my-pc.jpg"), await day(token + "/other.jpg"), await day(token + "/my-pc.jpg", "POST"), await day(token + "/my-pc.jpg", X_Forwarded_For="8.8.8.8"), await day(token + "/my-pc.jpg", Origin="http://evil.example"),
                  await day(token + "/my-pc.jpg", Cookie="beta_safe=1"), await day("%F0%9F/my-pc.jpg")]
            assert all(x[0] == 404 and x[1] == b"" for x in no), [x[:2] for x in no]
            # Both screens show the same pictures in the same colors.
            pc, phone = [(await ask("day", {"screen": k}))[1]["recipe"] for k in ("my-pc", "phone")]
            assert set(render.pictures(pc)) & set(render.pictures(phone)) and pc["palette"] == phone["palette"] and (phone["w"], phone["h"]) == (540, 1200)
            code, out, _ = await ask("day", {"screen": "my-pc", "again": True})
            assert code == 200 and out["recipe"] != pc and (await day(token + "/my-pc"))[1] != data and svc.store.one("SELECT count(*) FROM days WHERE screen='my-pc'")[0] == 1
            assert (await ask("today?screen=my-pc&w=300"))[0] == 200 and (await ask("today?screen=x"))[0] == 400
            # A picture that may not be used any more is never given out: there is another one at once.
            pic, = render.pictures(out["recipe"])
            s.touch(pic, tags={4})
            svc.sources.fresh.clear()
            code, data, _ = await day(token + "/my-pc.jpg")
            new = (await ask("day", {"screen": "my-pc"}))[1]["recipe"]
            assert code == 200 and pic not in render.pictures(new)
            # tomorrow
            svc.store.x("UPDATE days SET slot='2001-01-01' WHERE screen='my-pc'")
            await svc.daily.prepare()
            assert svc.store.one("SELECT count(*) FROM days WHERE screen='my-pc'")[0] == 2 and (await ask("day", {"screen": "my-pc"}))[1]["recipe"] != new
            # a new secret, and off
            await ask("set", {"settings": {"daily": dict(o, new=True)}})
            token2 = svc.settings["daily"]["token"]
            assert token2 != token and (await day(token + "/my-pc"))[0] == 404 and (await day(token2 + "/my-pc"))[0] == 200
            await ask("set", {"settings": {"daily": dict(o, on=False)}})
            assert svc.settings["daily"]["token"] == token2 and (await day(token2 + "/my-pc"))[0] == 404 and (await day("/my-pc"))[0] == 404
            assert (await ask("set", {"settings": {"daily": {"on": True, "screens": [{"w": 10, "h": 10}]}}}))[0] == 400
    run(go)


def test_changed_screens():
    """What a screen shows is made again as soon as its choices change, and what goes with it as well. Nothing else is."""
    async def go(d):
        s = FakeStash(40)
        async with service(d, s) as svc, page(svc) as ask:
            async def now(*keys):
                return [(await ask("day", {"screen": k}))[1]["recipe"] for k in keys]

            async def put(**p):
                o = svc.settings["daily"]
                code, out, _ = await ask("set", {"settings": {"daily": dict(o, screens=[dict(x, **p.get(x["key"], {})) for x in o["screens"]])}})
                assert code == 200
                return out["settings"]["daily"]["screens"]
            svc.set({"daily": {"on": True, "screens": [{"key": "pc", "w": 1280, "h": 720, "every": "6h"}, {"key": "phone", "w": 540, "h": 1200, "with": "pc", "every": "hour", "from": "gallery"}, {"key": "other", "w": 800, "h": 800}]}})
            assert [x["every"] for x in svc.settings["daily"]["screens"]] == ["6h", "6h", "day"], "what goes together changes together"
            a = await now("pc", "phone", "other")
            await put(pc={"name": "Desk", "label": "x"})
            assert await now("pc", "phone", "other") == a, "a name is no other picture"
            await put(pc={"w": 1000, "h": 1000})
            b = await now("pc", "phone", "other")
            assert (b[0]["w"], b[0]["h"]) == (1000, 1000) and b[1] != a[1] and b[1]["palette"] == b[0]["palette"] and b[2] == a[2]
            r = (await ask("day", {"screen": "pc", "again": True}))[1]["recipe"]
            c, = await now("phone")
            assert r != b[0] and c != b[1] and c["palette"] == r["palette"] and set(render.pictures(c)) & set(render.pictures(r)), "another one on the PC: another one on the phone"
            # a mosaic every day, and its partner shows the same picture
            await put(pc={"q": {"type": "mosaic", "tiles": 300, "mix": 0.5}})
            pc, phone = await now("pc", "phone")
            assert pc["bg"]["kind"] == phone["bg"]["kind"] == "mosaic" and pc["bg"]["pic"] == phone["bg"]["pic"] and (phone["w"], phone["h"]) == (540, 1200)
            # a screen that is taken away leaves nothing behind
            svc.set({"daily": dict(svc.settings["daily"], screens=svc.settings["daily"]["screens"][2:])})
            assert {k for k, in svc.store.q("SELECT screen FROM days")} == {"other"} and (await now("other")) == [a[2]]
    run(go)


def test_daily_from_the_gallery():
    async def go(d):
        s = FakeStash(30)
        async with service(d, s) as svc, page(svc) as ask:
            ids = [(await ask("save", {"recipe": recipe(photo(k), w=w, h=h)}))[1]["i"] for k, w, h in ((1, 1600, 900), (2, 1920, 1080), (3, 800, 450), (5, 900, 900))]
            svc.set({"daily": {"on": True, "screens": [{"key": "pc", "w": 1280, "h": 720, "from": "gallery"}, {"key": "sq", "w": 500, "h": 500, "from": "series", "series": 1}]}})
            assert (await ask("day", {"screen": "pc"}))[1]["code"] == "none"                             # there is no favorite yet
            for i in ids:
                await ask("change", {"i": i, "fav": True})
            seen = []
            for n in range(6):
                r = (await ask("day", {"screen": "pc", "again": n > 0}))[1]["recipe"]
                svc.store.x("UPDATE days SET slot=? WHERE slot NOT LIKE 'old%'", ("old%d" % n,))
                seen.append(r["design"])
            assert set(seen) == set(ids[:3]) and all(len(set(seen[k:k + 3])) == 3 for k in (0, 3)), (seen, "each of them once before one comes again")
            await ask("group", {"ids": ids, "title": "All"})
            assert (await ask("day", {"screen": "sq"}))[1]["recipe"]["design"] == ids[3]
            assert len(render.pictures((await ask("day", {"screen": "sq"}))[1]["recipe"])) == 1
    run(go)


# ------------------------------------------------------------------ a language model at home
@contextmanager
def model(answers):
    """A server that speaks like Ollama and like OpenAI. answers: what the model says, one after the other. Yields (address, what it was asked)."""
    asked = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _say(self, code, j):
            b = json.dumps(j).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            asked.append((self.path, None, dict(self.headers)))
            self._say(*{"/api/tags": (200, {"models": [{"name": "small:1b"}, {"name": "big:4b"}]}), "/v1/models": (200, {"data": [{"id": "one"}]})}.get(self.path, (404, {"error": "no"})))

        def do_POST(self):
            q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append((self.path, q, dict(self.headers)))
            a = answers.pop(0) if answers else ""
            self._say(*((500, {"error": "out of memory"}) if a is None else (200, {"message": {"content": a}} if self.path == "/api/chat" else {"choices": [{"message": {"content": a}}]})))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % srv.server_port, asked
    finally:
        srv.shutdown()
        srv.server_close()


def test_only_models_at_home():
    for url in ("http://127.0.0.1:11434", "http://192.168.1.5:1234/", "http://[::1]:80", "http://ollama:11434", "http://100.64.3.2:8080/v1", "http://10.0.0.9"):
        assert writer.checked(url).startswith("http://") and not writer.checked(url).endswith("/v1"), url
    for url in ("https://api.openai.com", "http://8.8.8.8:11434", "http://0.0.0.0:1", "ftp://192.168.1.5", "http://me:pw@192.168.1.5", "http://192.168.1.5/evil", "http://192.168.1.5?x=1", "", "file:///etc/passwd", "http://[2606:4700::1111]:80", "http://224.0.0.1"):
        if url:
            refused(ValueError, writer.checked, url)
    for a, ok in (("127.0.0.1", 1), ("192.168.0.9", 1), ("172.20.1.1", 1), ("fe80::1%eth0", 1), ("::ffff:10.1.1.1", 1), ("1.1.1.1", 0), ("::ffff:8.8.8.8", 0), ("0.0.0.0", 0)):
        assert writer.home(a) == bool(ok), a
    for a in ({"url": "http://127.0.0.1:1/api/delete"}, {"url": "http://8.8.8.8/api/tags"}, {"url": "https://127.0.0.1/api/tags"}, {"url": "http://127.0.0.1:1/api/tags?x"}, {"url": "http://127.0.0.1:1/api/tags"}):
        refused(ValueError, task.ask, a)

    async def go(d):
        async def names(host, port, **k):                          # a name that leads out of the house
            return [(2, 1, 6, "", ("93.184.216.34", port))]
        loop = asyncio.get_running_loop()
        loop.getaddrinfo = names
        async with service(d, FakeStash(2), False) as svc:
            assert "own network" in await arefused(ValueError, svc.writer.models({"kind": "ollama", "url": "http://my-model:11434", "via": "direct"}))
    run(go)


def test_what_the_model_answers():
    f = writer.texts
    assert f('{"texts": ["One *two*", " Three "]}') == ["One *two*", "Three"] and f('```json\n["A", "B"]\n```') == ["A", "B"] and f('Sure!\n{"captions": [{"text": "X y"}]}') == ["X y"]
    assert f('<think>hm {"texts": ["no"]}</think>{"texts": ["yes"]}') == ["yes"] and f('{"texts": ["whole", "broken of') == ["whole"]
    assert f("Here are some:\n1. First one\n2) \"Second one\"\n- Third **one** #tag #other") == ["First one", "Second one", "Third *one*"]
    assert f('{"texts": ["# HEAD\\nline"]}') == ["# HEAD\nline"] and f('{"texts": ["a\nb"]}') == ["a\nb"] and f("") == [] and f(None) == []


def test_texts_from_a_model():
    async def go(d):
        s = FakeStash(6)
        s.perf[1]["name"] = "Ann Example"
        good = json.dumps({"texts": ["Slow down and *look*", "slow down, and look!", "Ann Example says hello", "She is only 17 and bored", "", "# TONIGHT\nNo rush"]})
        with model([good, json.dumps({"texts": ["Stay for a *while*", "Slow down and *look*"]}), json.dumps({"texts": ["One more"]}), "nothing useful:", "", "", None]) as (url, asked):
            async with service(d, s) as svc, page(svc) as ask:
                assert (await ask("write", {"cat": "calm"}))[0] == 400, "off until somebody switches it on"
                code, out, _ = await ask("models", {"kind": "ollama", "url": url})
                assert code == 200 and out["models"] == ["small:1b", "big:4b"] and (await ask("models", {"kind": "openai", "url": url}))[1]["models"] == ["one"]
                assert (await ask("models", {"kind": "ollama", "url": "http://8.8.8.8"}))[0] == 400 and (await ask("set", {"settings": {"writer": {"on": True, "url": "http://1.1.1.1"}}}))[0] == 400
                await ask("set", {"settings": {"writer": {"on": True, "url": url + "/", "model": "small:1b"}}})
                code, job, _ = await ask("write", {"cat": "calm", "lang": "English", "length": "short", "wish": "about the evening", "n": 4, "like": True, "tags": "night"})
                out = await finished(svc, job)
                assert code == 200 and out["state"] == "done" and out["result"] == {"n": 4}, out
                ideas = (await ask("ideas", {}))[1]["ideas"]
                assert [x["text"] for x in reversed(ideas)] == ["Slow down and *look*", "# TONIGHT\nNo rush", "Stay for a *while*", "One more"], "no names, nobody young, nothing twice"
                path, q, head = asked[2]
                assert path == "/api/chat" and q["model"] == "small:1b" and q["stream"] is False and "adult" in q["messages"][0]["content"] and "about the evening" in q["messages"][1]["content"] and "Calm" in q["messages"][1]["content"]
                assert head["User-Agent"] == "cwg" and "Cookie" not in head and not any("Ann" in json.dumps(x[1]) for x in asked if x[1]), "no name from the library goes to the model"
                n = svc.store.one("SELECT count(*) FROM captions")[0]
                a, b, c, e = ideas
                code, out, _ = await ask("idea", {"take": [{"id": a["id"], "text": "One more *time*", "cat": "humor"}], "drop": [b["id"]]})
                assert code == 200 and out["added"] == 1 and svc.store.one("SELECT count(*) FROM captions")[0] == n + 1 and svc.store.one("SELECT cat, tags FROM captions WHERE text='One more *time*'") == ("humor", "ai")
                assert [x["id"] for x in (await ask("ideas", {}))[1]["ideas"]] == [c["id"], e["id"]] and (await ask("state"))[1]["ideas"] == 2
                out = await finished(svc, (await ask("write", {"cat": "calm", "text": "Some text", "change": "shorter", "n": 1}))[1])
                assert out["state"] == "error" and "nothing that can be used" in out["error"] and "fewer words" in asked[-1][1]["messages"][1]["content"]
                out = await finished(svc, (await ask("write", {"cat": "calm", "n": 1}))[1])
                assert out["state"] == "error" and "out of memory" in out["error"]
                assert (await ask("write", {"cat": "calm", "wish": "schoolgirls"}))[0] == 400
    run(go)


def test_a_model_behind_stash():
    """It answers only where Stash runs: the plugin's task passes the question on."""
    async def go(d):
        s = FakeStash(2)
        with model([json.dumps({"texts": ["From far away"]})]) as (url, asked):
            async def operation(args):
                s.done.append((args["mode"], args["url"]))
                return task.ask(args)
            s.operation = operation
            async with service(d, s, writer={"on": True, "kind": "openai", "url": url, "model": "one", "via": "stash"}) as svc:
                assert await svc.writer.models(svc.settings["writer"]) == ["one"]
                out = await finished(svc, svc.writer.begin({"cat": "calm", "n": 1}))
                assert out["state"] == "done" and s.done == [("ask", url + "/v1/models"), ("ask", url + "/v1/chat/completions")] and asked[1][1]["messages"]
    run(go)


# ------------------------------------------------------------------ work in the background
def test_jobs():
    async def go(d):
        j, order = Jobs(), []

        async def slow(job):
            for k in range(3):
                job.step(k, 3)
                order.append((job.name, k))
                await asyncio.sleep(0.01)
            return job.name

        async def bad(job):
            raise Empty("text", "no text")
        a, b, c, e = j.start("x", slow, "a"), j.start("x", slow, "b"), j.start("y", slow, "c"), j.start("x", bad)
        await asyncio.sleep(0.005)
        assert a.state == "running" and b.state == "waiting" and c.state == "running", "one line for each kind"
        j.stop(b.id)
        await asyncio.gather(*(x.task for x in (a, b, c, e)), return_exceptions=True)
        assert a.row()["result"] == "a" and b.state == "stopped" and e.row()["error"] == "no text" and e.code == "text" and ("b", 0) not in order and order.index(("c", 0)) < order.index(("a", 2))
        refused(ValueError, j.get, 1)
        for _ in range(60):
            j.start("z", bad)
        await asyncio.sleep(0.05)
        j.start("z", bad)
        assert len(j.all) < 60
        # the same work a second time, for example after a double click: only while nobody does it
        k = j.start("x", slow, "k", "sign")
        assert j.start("x", slow, "again", "sign") is k and j.start("x", slow, "other", "another sign") is not k and j.start("y", slow, "other line", "sign") is not k and j.start("x", slow, "k") is not k
        j.stop(k.id)
        n = j.start("x", slow, "n", "sign")
        assert n is not k, "the first one was stopped"
        await n.task
        assert n.state == "done" and j.start("x", slow, "n", "sign") is not n
        k = j.start("x", slow, "k")
        await j.end()
        assert k.state == "stopped"
    run(go)


def test_every_new_way_respects_private_pictures():
    """All routes that came with 0.2, with a picture that may not be used."""
    async def go(d):
        s = FakeStash(20)
        s.pics[5]["tags"].add(4)
        async with service(d, s) as svc, page(svc) as ask:
            i = svc.gallery.save(svc_recipe(svc, photo(1)))
            tiles = {"kind": "mosaic", "pic": 5, "cols": 2, "rows": 2, "tiles": [1, 2, 3, 4]}
            for n, q in (("study", {"pic": 5}), ("motion", {"recipe": recipe(photo(5))}), ("motion", {"recipe": recipe(photo(1), body(5))}), ("draw", {"recipe": recipe(bg=tiles)}), ("save", {"recipe": recipe(bg=tiles)})):
                code, out, _ = await ask(n, q)
                assert code == 403 and out["code"] == "blocked", (n, out)
            for q in ({"recipe": recipe(photo(5))}, {"recipe": recipe(bg=tiles)}):
                out = await finished(svc, (await ask("film_make", dict(q, seconds=3, short=240)))[1])
                assert out["state"] == "error" and "may not be used" in out["error"] and not os.listdir(svc.cfg.film_dir)
            assert 5 not in [p["pic"] for p in (await ask("collect", {"part": "hand", "q": {}, "skip": []}))[1]["pics"]]
            # As a tile it is replaced, and its picture is never read.
            r = recipe(bg={"kind": "mosaic", "pic": 1, "cols": 2, "rows": 2, "tiles": [5, 2, 3, 5]})
            code, data, _ = await ask("draw", {"recipe": r})
            assert code == 200 and ("thumbnail", 5) not in s.asked and not svc.tiles.db.execute("SELECT 1 FROM tiles WHERE pic=5").fetchall()
            svc.store.x("UPDATE designs SET recipe=? WHERE id=?", (json.dumps(recipe(photo(5))), i))
            n = len(svc.jobs.table(("film",)))
            code, out, _ = await ask("film_make", {"ids": [i]})
            assert code == 403 and out["code"] == "blocked" and len(svc.jobs.table(("film",))) == n
            await arefused(Blocked, svc.sources.check([5]))
    run(go)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            t = time.time()
            fn()
            print("ok  %-48s %5.1f s" % (name, time.time() - t))
    random.seed()
