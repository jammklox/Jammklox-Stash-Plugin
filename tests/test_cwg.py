"""Tests for CWG: which pictures it may use, who may use the port, cutouts, drawing, the generator, captions, the gallery.
No Stash, no models and no photos needed: a made-up library, painted pictures, a stand-in for the models.

Needs numpy, Pillow, aiohttp and fonttools. Run from the repo root:
    python -m pytest tests/test_cwg.py -q      or      python tests/test_cwg.py
"""

import asyncio
import base64
import datetime
import http.server
import importlib.util
import io
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from contextlib import asynccontextmanager, contextmanager

import aiohttp
import numpy as np
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, ImageDraw

PLUGIN = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "cwg"))
sys.path.insert(0, os.path.join(PLUGIN, "service"))

from cwg import colors, cuts, gallery, layouts, masks, models, neighbors, render, rules, server  # noqa: E402
from cwg import recipe as recipes  # noqa: E402
from cwg import text as textlib  # noqa: E402
from cwg.captions import parse as parse_file  # noqa: E402
from cwg.config import Config, read_version  # noqa: E402
from cwg.maker import Empty  # noqa: E402
from cwg.server import Server  # noqa: E402
from cwg.service import Service, inside  # noqa: E402
from cwg.sources import Blocked, Sources  # noqa: E402
from cwg.stash import StashError  # noqa: E402
from cwg.store import Store  # noqa: E402

_spec = importlib.util.spec_from_file_location("cwg_task", os.path.join(PLUGIN, "task.py"))
task = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(task)


def refused(kind, fn, *a, **k):
    try:
        fn(*a, **k)
    except kind as exc:
        return str(exc) or "refused"
    raise AssertionError("not refused")


async def arefused(kind, what):
    try:
        await what
    except kind as exc:
        return str(exc) or "refused"
    raise AssertionError("not refused")


# ------------------------------------------------------------------ what may never be used
def test_words():
    for name in ("Teen", "teens", "Schoolgirl", "school uniform", "Young", "18 years old", "Barely Legal", "Barely-Legal", "Little_Girl", "Loli", "Underage", "babysitter", "19 yo"):
        assert rules.tag_reason(name) == "minors", name
    for name in ("Candid", "My Candids", "Spy", "Voyeurism", "Leaked", "Hidden Cam", "upskirt", "revenge porn", "Deepfake", "spycams"):
        assert rules.tag_reason(name) == "unaware", name
    for name in ("Bikini", "Femdom", "Canteen", "Spyder", "Candida", "MILF", "Mature", "College", "4K", "2019", "Thirteen", "Old School"[:3], "Minority Report"[:3]):
        assert rules.tag_reason(name) is None, name
    assert rules.tag_reason("Clothes", ["school uniform"]) == "minors" and rules.tag_reason("X", ["leaks"]) == "unaware"
    for name in ("Schulmädchen", "minderjährige", "Highschool", "17-jährig", "18 Jahre", "Kinder"):
        assert rules.tag_reason(name) == "minors", name
    for text in ("She is only 17.", "I'm 16 and bored", "a 17-year-old", "*17* years old", "sixteen years old", "Sie ist erst 15", "ich bin 16!", "ein 14-jähriges Mädchen", "17 Jahre alt", "the school girl", "in high school", "Kinder", "*te*ens", "you are 12\nsecond line"):
        assert rules.text_reason(text) == "minors", text
    for text in ("You are 10 times better.", "Only 5 minutes", "I am 25.", "She is 18 years old", "I was 7 minutes late", "Be kind, *baby*", "17 reasons", "Ein nettes Mädchen", "You are a 10", "It is 5.", "Forever young", "ten steps ahead", "Schulter an Schulter", "He is 1.90 m", "mankind", "There were 17."):
        assert rules.text_reason(text) is None, text


def test_folders_and_files():
    for path in ("/m/Teens/a.jpg", "/m/my_teen_pics/1.jpg", "/m/x/barely-legal 3.png", "/m/Schoolgirl2/a.jpg", "/m/a/17yo.jpg", "/m/16 years old/a.jpg"):
        assert rules.path_reason(path) == "minors", path
    for path in ("/m/candid/a.jpg", "/m/MyVoyeurPics/a.jpg", "/m/leaked_set/a.jpg", "/m/spycam-01.jpg"):
        assert rules.path_reason(path) == "unaware", path
    for path in ("/m/Kim Young/a.jpg", "/m/Lisa Childs/1.jpg", "/m/2017/a.jpg", "/m/25 years old/a.jpg", "/m/Candida/a.jpg", "/m/canteen/x.jpg", "/m/set 17/02.jpg", ""):
        assert rules.path_reason(path) is None, path


def test_below_a_blocked_tag():
    tags = [(1, "Voyeur", [], []), (2, "Beach", [], []), (3, "Window", [], [1]), (4, "Curtain", [], [3]), (5, "Feet", [], []), (6, "Toes", [], [5]), (7, "Loop A", [], [8]), (8, "Loop B", [], [7])]
    assert rules.blocked_tags(tags) == {1: "unaware", 3: "unaware", 4: "unaware"}
    assert rules.blocked_tags(tags, ["feet "]) == {1: "unaware", 3: "unaware", 4: "unaware", 5: "left_out", 6: "left_out"}


def test_age_on_the_day():
    u, today = rules.underage, "2026-12-31"
    assert u("2000-06-15", "2018-06-14", today) and not u("2000-06-15", "2018-06-15", today)
    assert u("2000", "2018", today) and u("2000", "2018-12-30", today) and not u("2000", "2019", today)      # not known exactly: rather out
    assert u("2010-01-01", "", today) and not u("2008-12-31", "", today) and not u("", "2001-01-01", today) and not u(None, None, today)
    r = rules.Rules(today=today)
    r.born = {1: "2000-06-15"}
    assert r.why({"id": 1, "perfs": [1], "date": "2017-01-01"}) == "minors" and r.why({"id": 1, "perfs": [1], "date": "2020-01-01"}) is None


def test_order_and_own_work():
    r = rules.Rules({5: "left_out", 6: "minors"}, {9: "private"}, private={3}, mine={4}, folder="/m/CWG", today="2026-12-31")
    assert r.why({"id": 1, "path": "/m/a.jpg"}) is None and r.why({"id": 3}) == "private" and r.why({"id": 1, "perfs": [9]}) == "private"
    assert r.why({"id": 3, "tags": [5, 6]}) == "minors" and r.why({"id": 1, "gallery_tags": [6]}) == "minors" and r.why({"id": 1, "tags": [5]}) == "left_out"
    assert r.why({"id": 4}) == "mine" and r.why({"id": 1, "path": "/m/CWG/x.png"}) == "mine" and r.why({"id": 1, "path": "/m/CWG2/x.png"}) is None
    assert r.why({"id": 1, "titles": ["Leaked set"]}) == "unaware" and r.why({"id": 1, "clip": True}) == "clip"


# ------------------------------------------------------------------ a small made-up library
BODY, SECOND = (220, 180, 150), (150, 205, 225)        # the colors of painted people


class FakeStash:
    """Pictures in memory, with the methods of the real client. Two sizes of painted pictures, no real person anywhere."""

    def __init__(self, n=40):
        self.words = {1: ["Bikini", [], []], 2: ["Beach", [], []], 3: ["Candid", [], []], 4: ["Teen", [], []], 5: ["Kitchen", [], []], 6: ["Balcony", [], [3]]}
        self.perf = {i: {"id": i, "name": nm, "aliases": [], "gender": g, "born": b, "fav": i == 1, "img": "/performer/%d/image" % i, "tags": []} for i, nm, g, b in
                     ((1, "Ann", "FEMALE", "1990-01-01"), (2, "Bea", "FEMALE", ""), (3, "Carl", "MALE", ""), (4, "Dana", "", "2009-05-05"))}
        self.pics = {i: {"tags": {1 + i % 2}, "perfs": {1 + i % 2}, "path": "/m/set/%d.jpg" % i, "w": 3000 if i % 4 else 1200, "h": 4000 if i % 4 else 800, "at": 1000 + i, "date": "2020-01-01", "clip": False, "sets": []}
                     for i in range(1, n + 1)}
        self.sets, self.filters, self.dead, self.asked, self.done, self.now = {}, {}, False, [], [], 5000
        self.open, self.root, self.blind = False, None, False       # open: no login; root: a library on the disk; blind: a scan finds nothing

    def touch(self, i, **k):
        """Somebody changes a picture in Stash."""
        self.now += 1
        self.pics[i].update(k, at=self.now)

    def _ok(self, what=None):
        if self.dead:
            raise StashError("Stash does not answer")
        if what:
            self.asked.append(what)

    def _stamp(self, at):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))

    def _item(self, i):
        x = self.pics[i]
        return {"id": i, "path": x["path"], "w": x["w"], "h": x["h"], "clip": x["clip"], "phash": "%016x" % (i * 0x9E3779B97F4A7C15 % (1 << 64)), "date": x["date"], "rating": x.get("rating", 0),
                "created": self._stamp(1000), "updated": self._stamp(x["at"]), "tags": sorted(x["tags"]), "perfs": sorted(x["perfs"])}

    async def tags(self):
        self._ok()
        return [(i, *t) for i, t in self.words.items()]

    async def performers(self):
        self._ok()
        return [dict(p) for p in self.perf.values()]

    def _match(self, c):
        if not c:
            return set(self.pics)
        if "performer_count" in c:
            return {i for i, x in self.pics.items() if x["perfs"]}
        if "galleries_filter" in c:
            t = {int(v) for v in c["galleries_filter"]["tags"]["value"]}
            return {i for i, x in self.pics.items() if any(t & set(self.sets[g]["tags"]) for g in x["sets"])}
        if "tags" in c:
            return {i for i, x in self.pics.items() if x["tags"] & {int(v) for v in c["tags"]["value"]}}
        raise AssertionError(c)

    async def pages(self, criteria=None, since=None):
        self._ok()
        lst = [self._item(i) for i in sorted(self._match(criteria), key=lambda i: self.pics[i]["at"])]
        lst = [x for x in lst if not since or x["updated"] > since]
        yield len(lst), lst

    async def ids(self, criteria=None, text=None):
        self._ok()
        return self._match(criteria)

    async def by_ids(self, ids):
        self._ok()
        return [self._item(i) for i in ids if i in self.pics]

    async def loved(self):
        self._ok()
        return {i: x["o"] for i, x in self.pics.items() if x.get("o")}

    async def live(self, ids):
        self._ok(("live", len(ids)))
        out = {}
        for i in ids:
            if i in self.pics:
                x, g = self._item(i), [self.sets[g] for g in self.pics[i]["sets"]]
                out[i] = dict(x, gallery_tags=[t for y in g for t in y["tags"]], titles=[y["title"] for y in g],
                              people=[{"id": p, "born": self.perf[p]["born"], "tags": self.perf[p]["tags"]} for p in x["perfs"]])
        return out

    async def gql(self, query, values=None):
        self._ok()
        if "findSavedFilters" in query:
            return {"findSavedFilters": [dict({"id": k, "find_filter": {}}, **f) for k, f in self.filters.items()]}
        if "__type" in query:
            out = {"configuration": {"ui": {}}}
            for n in re.findall(r'(\w+): __type', query):
                out[n] = {"inputFields": [{"name": "tags", "type": {"name": "HierarchicalMultiCriterionInput"}}] if n == "ImageFilterType" else []}
            return out
        raise AssertionError(query)

    async def fetch(self, path):
        m = re.match(r"/image/(\d+)/(image|thumbnail)", path)
        x = self.pics.get(int(m[1])) if m else None
        if x and m[2] == "thumbnail":
            self.asked.append(("thumbnail", int(m[1])))
            x = dict(x, w=x["w"] // 8, h=x["h"] // 8)
        return painted(int(m[1]), x) if x and not x.get("lost") else None

    async def operation(self, args):
        self._ok()
        self.done.append(args["mode"])
        try:
            return task.write(args, [self.root])
        except ValueError as exc:
            raise StashError(str(exc)) from exc

    async def scan(self, path):
        with Image.open(path) as im:
            w, h = im.size
        if path not in [x["path"] for x in self.pics.values()]:
            self.now += 1
            self.pics[max(self.pics) + 1] = {"tags": set(), "perfs": set(), "path": path, "w": w, "h": h, "at": self.now, "date": "", "clip": False, "sets": []}
        return "1"

    async def job(self, i):
        return "FINISHED"

    async def by_path(self, path):
        return None if self.blind else next((i for i, x in self.pics.items() if x["path"] == path), None)

    async def tag(self, name):
        i = next((i for i, t in self.words.items() if t[0] == name), None) or max(self.words) + 1
        self.words.setdefault(i, [name, [], []])
        return i

    async def describe(self, image, title, perfs, tags, urls):
        self.done.append("describe")
        self.touch(image, title=title, perfs=set(perfs), tags=set(tags), urls=urls)

    async def authorized(self, req):
        return self.open or req.cookies.get("session") == "good"

    async def login_disabled(self):
        return self.open


def painted(i, x):
    """A picture as JPEG: a figure (a simple shape) on a colored ground. x["second"]: the box of another one behind it, x["nobody"]: none."""
    w, h = x["w"] // 4, x["h"] // 4
    im = Image.new("RGB", (w, h), ((i * 53) % 90 + 20, (i * 97) % 90 + 20, (i * 31) % 90 + 20))
    d = ImageDraw.Draw(im)
    for box, color in ((x.get("second"), SECOND), (None if x.get("nobody") else figure(i), BODY)):
        if box:
            d.rounded_rectangle([c * s for c, s in zip(box, (w, h, w, h))], 0.1 * w, fill=color)
    out = io.BytesIO()
    im.resize((x["w"], x["h"])).save(out, "JPEG", quality=80)
    return out.getvalue()


def figure(i):
    """Where the figure is in picture i."""
    return [0.3, 0.1 + 0.02 * (i % 5), 0.7, 1.0 if i % 3 == 0 else 0.92]


def beta_safe_db(path, pics):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE media (kind TEXT, id INTEGER, status TEXT, dets TEXT, detected_at REAL)")
    db.execute("CREATE TABLE candidates (image_id INTEGER, part TEXT, covered INTEGER, performer_id INTEGER, n_perf INTEGER, extra_faces INTEGER, boxes TEXT, part_px INTEGER, score REAL)")
    for i in pics:
        db.execute("INSERT INTO media VALUES ('image', ?, 'done', ?, ?)", (i, json.dumps([["FEET_EXPOSED", 0.8, 0.4, 0.8, 0.2, 0.1], ["FACE_FEMALE", 0.9, 0.45, 0.12, 0.1, 0.1]]), 1000 + i))
        db.execute("INSERT INTO candidates VALUES (?, 'feet', 0, ?, 1, 0, ?, 300, 0.8)", (i, 1 + i % 2, json.dumps([[0.4, 0.8, 0.2, 0.1]])))
        db.execute("INSERT INTO candidates VALUES (?, 'face', 0, ?, 1, 0, ?, 300, 0.9)", (i, 1 + i % 2, json.dumps([[0.45, 0.12, 0.1, 0.1]])))
    db.commit()
    db.close()


def tag_review_db(folder, pics, private=(), people=(), **settings):
    """The few tables and files CWG reads. Label 0 (standing) is true for even pictures, label 1 (sitting) for odd ones."""
    os.makedirs(os.path.join(folder, "models"), exist_ok=True)
    path = os.path.join(folder, "tag-review.db")
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE items (row INTEGER PRIMARY KEY, kind INTEGER, id INTEGER, skip INTEGER, gone INTEGER); CREATE TABLE perfs (id INTEGER, private INTEGER, gender TEXT);
        CREATE TABLE faces (row INTEGER, box TEXT, px REAL, perf INTEGER); CREATE TABLE frames (f INTEGER, row INTEGER, t REAL); CREATE TABLE meta (key TEXT, value TEXT)""")
    prints = np.zeros((len(pics), 1536), "<f2")
    for k, i in enumerate(pics):
        db.execute("INSERT INTO items VALUES (?, 0, ?, ?, 0)", (k, i, int(i in private)))
        db.execute("INSERT INTO faces VALUES (?, ?, 300, ?)", (k, json.dumps([0.44, 0.11, 0.56, 0.23]), 1 + i % 2))
        db.execute("INSERT INTO frames VALUES (?, ?, 0)", (k, k))
        prints[k, 768 + i % 2] = 1
    for p in (1, 2, 3, 4):
        db.execute("INSERT INTO perfs VALUES (?, ?, '')", (p, int(p in people)))
    db.execute("INSERT INTO meta VALUES ('settings', ?)", (json.dumps(settings),))
    db.commit()
    db.close()
    prints.tofile(os.path.join(folder, "prints.f16"))
    W = np.zeros((2, 768), np.float32)
    W[0, 0] = W[1, 1] = 8
    np.savez(os.path.join(folder, "models", "joytag-head.npz"), W=W, b=np.full(2, -4, np.float32))
    with open(os.path.join(folder, "models", "joytag-tags.txt"), "w") as fh:
        fh.write("standing\nsitting\n")


SETTINGS = {"leave_out": [], "filters": [], "folder": "/m/CWG", "tag": "CWG", "hide": None}


def _config(d):
    return Config({"CWG_DATA": os.path.join(d, "data"), "CWG_STASH_CONFIG": os.path.join(d, "none.yml"), "CWG_BETA_SAFE_DB": os.path.join(d, "bs.db"), "CWG_TAG_REVIEW": os.path.join(d, "tr"), "CWG_API_KEY": "x"})


def _sources(d, stash, **more):
    cfg = _config(d)
    return Sources(cfg, Store(cfg.db_path), stash, dict(SETTINGS, **more))


def run(go):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_index_and_every_way_out():
    async def go(d):
        s = FakeStash()
        s.pics[1]["tags"].add(3)                                   # candid
        s.pics[2]["tags"].add(6)                                   # below "Candid"
        s.pics[3]["tags"].add(4)                                   # teen
        s.pics[4]["path"] = "/m/leaked/4.jpg"
        s.pics[5]["clip"] = True
        s.pics[6]["path"] = "/m/CWG/6.png"
        s.pics[7]["perfs"] = {4}                                   # 11 years old in 2020
        s.pics[8]["perfs"] = set()
        s.sets[1] = {"title": "Holiday", "tags": [3]}
        s.pics[9]["sets"] = [1]
        s.sets[2] = {"title": "Voyeur set", "tags": []}
        s.pics[10]["sets"] = [2]
        s.pics[11]["tags"].add(5)
        s.pics[14]["date"] = ""
        s.pics[14]["perfs"] = {4}                                  # 17 today, no date
        tag_review_db(os.path.join(d, "tr"), range(1, 41), private={12, 13}, people={3}, leave_out=["Kitchen"], hide=["male"])
        s.pics[15]["perfs"] = {1, 3}                               # with a private performer
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 41))
        x = _sources(d, s)
        await x.sync()
        got = dict(x.store.q("SELECT id, out FROM pics"))
        assert got[1] == got[2] == "unaware" and got[3] == "minors" and got[4] == "unaware" and got[5] == "clip" and got[6] == "mine" and got[7] == got[14] == "minors"
        assert 8 not in got and got[9] == "unaware" and got[11] == "left_out" and got[12] == got[13] == got[15] == "private"
        assert got[10] is None and got[16] is None                 # the title of a gallery is only known when Stash is asked about the picture itself ...
        assert await x.allowed([10, 16, 17]) == {16, 17}           # ... and that happens before it is ever shown
        assert dict(x.store.q("SELECT id, out FROM pics"))[10] == "!unaware"
        await arefused(Blocked, x.check([16, 1]))
        await arefused(Blocked, x.check([8]))
        await arefused(Blocked, x.check([999]))
        await x.check([16, 17])
        await x.sync()
        assert dict(x.store.q("SELECT id, out FROM pics"))[10] == "!unaware", "still out after the next sync"
        ok = {i for i, o in got.items() if o is None} - {10}
        for q in ({}, {"parts": ["feet"]}, {"perfs": [1, 2]}, {"poses": ["standing", "sitting"]}, {"tags": [1, 2]}, {"orient": "portrait"}):
            assert set(x.pool(q)["id"].tolist()) <= ok, q
        assert set(x.pool({})["id"].tolist()) == ok and x.counts()["usable"] == len(ok)
        assert x.usable(range(1, 60)) == ok
    run(go)


def test_changes_in_stash():
    """A tag added now counts at once for the picture that is about to be used, and for the lists after the next sync."""
    async def go(d):
        s, lost = FakeStash(), []
        x = _sources(d, s)

        async def out(ids):
            lost.extend(ids)
        x.on_out = out
        await x.sync()
        await x.check([20, 21])
        asked = len(s.asked)
        await x.check([20, 21])
        assert len(s.asked) == asked, "within a minute Stash is not asked again"
        s.touch(20, tags={4})
        x.fresh.clear()                                            # a minute later
        await arefused(Blocked, x.check([20, 21]))
        assert lost == [20] and 20 not in x.pool({})["id"]
        s.touch(20, tags={1})                                      # it was a mistake
        x.fresh.clear()
        await x.check([20])
        await x.sync()
        assert 20 in x.pool({})["id"]
        s.perf[2]["tags"] = [3]                                    # the performer gets a blocked tag
        x.fresh.clear()
        await arefused(Blocked, x.check([21]))
        await x.sync()
        assert set(x.pool({})["id"].tolist()) == {i for i in s.pics if i % 2 == 0} and x.people()[0]["id"] == 1 and len(x.people()) == 1
        s.pics[22]["perfs"] = set()                                # without a new date
        del s.pics[24]
        s.pics[26]["perfs"] = {1, 2}
        x.fresh.clear()
        await arefused(Blocked, x.check([22]))
        await arefused(Blocked, x.check([24]))
        await arefused(Blocked, x.check([26]))
        await x.sync()
        assert not {22, 24} & {r[0] for r in x.store.q("SELECT id FROM pics")}
        s.dead = True
        x.fresh.clear()
        try:
            await x.check([28])
        except Exception as exc:
            assert "does not answer" in str(exc)
        else:
            raise AssertionError("used without asking")
    run(go)


def test_private_list_missing_or_broken():
    async def go(d):
        s, tr = FakeStash(), os.path.join(d, "tr")
        x = _sources(d, s)
        await x.sync()
        assert x.counts()["usable"] == 40 and not x.trouble        # Tag Review was never there
        tag_review_db(tr, range(1, 41), private={12}, people={2})
        await x.sync()
        assert set(x.pool({})["id"].tolist()) == {i for i in range(2, 41, 2)} - {12}
        path = os.path.join(tr, "tag-review.db")
        good = open(path, "rb").read()
        open(path, "wb").write(b"this is no database" * 100)
        await x.sync()
        assert x.trouble == "private" and not len(x.pool({})["id"]) and not x.usable([14]) and await x.allowed([14]) == set() and x.counts()["usable"] == 0
        await arefused(Blocked, x.check([14]))
        refused(ValueError, x.forget_tag_review)
        # During the sync as well: the index has just been judged without the private list.
        slow, tags = [], s.tags

        async def asked():
            slow.append((x.trouble, await x.allowed([12, 14]), x.pool({})["n"]))
            return await tags()
        s.tags = asked
        await x.sync()
        open(path, "wb").write(good)
        await x.sync()
        s.tags = tags
        assert slow == [("private", set(), 0)] * 2 and not x.trouble and await x.allowed([12, 14]) == {14}
        os.remove(path)
        await x.sync()
        assert x.trouble == "private", "it was there before: nothing is used until the user says that it is gone"
        open(path, "wb").write(good)
        await x.sync()
        assert not x.trouble and len(x.pool({})["id"]) == 19
        os.remove(path)
        x.forget_tag_review()
        await x.sync()
        assert not x.trouble and len(x.pool({})["id"]) == 40
        # Somebody becomes private between two syncs: counts after a minute, and a sync is asked for.
        news = []
        x.on_news = lambda: news.append(1)
        tag_review_db(tr, range(1, 41), private={16}, people={2})
        assert await x.allowed([14, 15, 16]) == {14, 15, 16}
        x.fresh.clear()
        x.read -= 61
        assert await x.allowed([14, 15, 16]) == {14} and news == [1]
        x.fresh.clear()
        x.read -= 61
        open(path, "wb").write(b"broken" * 300)
        assert await x.allowed([14]) == set() and x.trouble == "private" and news == [1, 1]
        assert await x.allowed([14]) == set() and news == [1, 1], "asked for once"
        os.remove(path)
        x.forget_tag_review()
        await x.sync()
        assert not x.trouble and len(x.pool({})["id"]) == 40
        y = _sources(d, s)                                         # after a restart nothing is used before the first look at Stash
        assert not y.usable([14]) and await y.allowed([14]) == set() and not len(y.pool({})["id"])
    run(go)


def test_other_databases_are_only_read():
    async def go(d):
        s, files = FakeStash(), [os.path.join(d, "bs.db"), os.path.join(d, "tr", "tag-review.db"), os.path.join(d, "tr", "prints.f16")]
        beta_safe_db(files[0], range(1, 41))
        tag_review_db(os.path.join(d, "tr"), range(1, 41))
        before = [(open(f, "rb").read(), sorted(os.listdir(os.path.dirname(f)))) for f in files]
        x = _sources(d, s)
        await x.sync()
        await x.sync(full=True)
        after = [(open(f, "rb").read(), sorted(os.listdir(os.path.dirname(f)))) for f in files]
        assert [b[0] for b in before] == [a[0] for a in after] and before[1][1] == after[1][1]
        db = neighbors.read(files[0])
        refused(sqlite3.OperationalError, db.execute, "DELETE FROM media")
        db.close()
        live = sqlite3.connect(files[0])                           # and while Beta Safe itself is writing
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("UPDATE media SET status='x'")
        live.commit()
        assert len(neighbors.parts_of(files[0], range(1, 41))[0]) == 80
        live.close()
    run(go)


def test_saved_filters_let_more_in():
    async def go(d):
        s = FakeStash()
        for i in (30, 31, 32):
            s.pics[i]["perfs"] = set()
        s.pics[31]["tags"] = {2, 3}
        s.filters = {"7": {"mode": "IMAGES", "name": "Beach", "object_filter": {"tags": {"value": {"items": [{"id": "2", "label": "Beach"}], "depth": 0}, "modifier": "INCLUDES"}}},
                     "8": {"mode": "IMAGES", "name": "Odd", "object_filter": {"custom_fields": [{"field": "Color", "modifier": "EQUALS", "value": ["red"]}], "nonsense": {"value": 1}}},
                     "9": {"mode": "SCENES", "name": "Scenes", "object_filter": {}}}
        s.pics[30]["tags"] = {2}
        x = _sources(d, s)
        assert [(f["key"], bool(f["bad"])) for f in await x.filters.table()] == [("7", False), ("8", True)]
        await x.sync()
        assert not {30, 31, 32} & set(x.pool({})["id"].tolist())
        x.settings["filters"] = ["7", "8"]
        await x.sync()
        got = set(x.pool({})["id"].tolist())
        assert 30 in got and not {31, 32} & got and x.gone == ["8"], "a filter that cannot be answered lets nothing in"
        assert set(x.pool({"via": ["7"]})["id"].tolist()) == {i for i in s.pics if 2 in s.pics[i]["tags"] and i != 31}
        await x.check([30])
        s.touch(30, tags={1})
        await x.sync()
        assert 30 not in x.pool({})["id"]
        s.touch(30, tags={2})
        await x.sync()
        assert 30 in x.pool({})["id"]
        x.settings["filters"] = []
        await x.sync()
        assert 30 not in x.pool({})["id"]
        await arefused(Blocked, x.check([30]))
    run(go)


def test_finding():
    async def go(d):
        s = FakeStash()
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 31))
        tag_review_db(os.path.join(d, "tr"), range(1, 36), hide=[])
        s.pics[2]["rating"] = 100
        s.perf[1]["aliases"] = ["Annabel"]
        x = _sources(d, s)
        await x.sync()
        f = x.pool({"parts": ["feet"], "perfs": [1]})
        assert set(f["id"].tolist()) == set(range(2, 31, 2)) and np.allclose(f["roi"], [0.4, 0.8, 0.6, 0.9])
        assert set(x.pool({"poses": ["standing"]})["id"].tolist()) == set(range(2, 36, 2)) and set(x.pool({"poses": ["sitting"]})["id"].tolist()) == set(range(1, 36, 2))
        assert x.pool({"rating": 80})["id"].tolist() == [2] and set(x.pool({"orient": "landscape"})["id"].tolist()) == set(range(4, 41, 4))
        assert set(x.pool({"tags": [2], "tags_not": [1]})["id"].tolist()) == set(range(1, 41, 2)) and not len(x.pool({"tags_all": [1, 2]})["id"])
        assert [p["name"] for p in x.people("anna")] == ["Ann"] and x.people("")[0]["n"] == 20 and [t["name"] for t in x.tags("b")] and x.tags("Can") == []
        a = x.about([2])[2]
        assert a["poses"] == ["standing"] and len(a["faces"]) == 1 and {p["part"] for p in a["parts"]} == {"feet", "face"} and a["perfs"][0]["name"] == "Ann"
        x.settings["hide"] = ["female"]                            # not shown: neither the people nor their pictures
        await x.sync()
        assert not len(x.pool({})["id"]) and x.people() == []
    run(go)


# ------------------------------------------------------------------ the whole service, with painted people and a stand-in for the models
POINTS = [(0.5, 0.08), (0.56, 0.06), (0.44, 0.06), (0.62, 0.07), (0.38, 0.07), (0.8, 0.2), (0.2, 0.2), (0.9, 0.35), (0.1, 0.35), (0.9, 0.5), (0.1, 0.5), (0.7, 0.52), (0.3, 0.52), (0.7, 0.75), (0.3, 0.75), (0.7, 0.97), (0.3, 0.97)]


def png(a):
    out = io.BytesIO()
    Image.fromarray(a).save(out, "PNG")
    return out.getvalue()


async def eyes(head, im, urgent=True):
    """What the worker process would answer: the painted figures as masks, with 17 points each. A click finds a circle around it."""
    a = np.asarray(im, np.int16)
    if head["do"] == "click":
        y, x = np.mgrid[:im.height, :im.width]
        px, py = head["points"][0][0] * im.width, head["points"][0][1] * im.height
        return {}, [png(((np.hypot(x - px, y - py) < 0.1 * im.width) * 255).astype(np.uint8))]
    people, files = [], []
    for color in (BODY, SECOND):
        m = np.abs(a - color).max(2) < 30
        if m.mean() > 0.01:
            b = masks.bounds(m.astype(np.float32))
            people.append({"score": 0.9, "points": [[b[0] + x * (b[2] - b[0]), b[1] + y * (b[3] - b[1]), 0.9] for x, y in POINTS]})
            files.append(png((m * 255).astype(np.uint8)))
    return {"people": people}, files


@asynccontextmanager
async def service(d, stash, sync=True, **settings):
    svc = Service(_config(d), stash)
    svc.settings.update(settings)
    svc.cuts._ask = eyes
    if sync:
        await svc.sources.sync()
    try:
        yield svc
    finally:
        await svc.stop()


@asynccontextmanager
async def page(svc):
    """A browser at the service: await ask(name, question) -> (status, answer, headers). A question makes it a POST."""
    async def nothing():
        pass
    svc.start, stop, svc.stop = nothing, svc.stop, nothing
    async with TestClient(TestServer(Server(svc).app()), cookie_jar=aiohttp.DummyCookieJar()) as c:
        async def ask(name, q=None, cookie="session=good", method=None, **head):
            head = dict({k.replace("_", "-"): v for k, v in head.items()}, **({"Cookie": cookie} if cookie else {}))
            async with c.request(method or ("GET" if q is None else "POST"), "/api/" + name, headers=head, **({} if q is None else {"json": q})) as r:
                return r.status, await r.json() if "json" in r.content_type else await r.read(), r.headers
        ask.host, ask.port = c.host, c.port
        yield ask
    svc.stop = stop


def recipe(*layers, w=1200, h=800, **more):
    return dict({"type": "wallpaper", "w": w, "h": h, "bg": {"kind": "plain"}, "layers": list(layers)}, **more)


def photo(pic, **k):
    return dict({"t": "photo", "pic": pic, "x": 0, "y": 0, "w": 1, "h": 1}, **k)


def body(pic, who=0, **k):
    return dict({"t": "cut", "pic": pic, "who": who, "region": [0.3, 0.1, 0.7, 0.9], "x": 0.2, "y": 0.1, "w": 0.3, "h": 0.8}, **k)


def words(text, **k):
    return dict({"t": "text", "text": text, "x": 0.1, "y": 0.1, "w": 0.8, "h": 0.5}, **k)


ROUTES = [n[3:] for n in dir(Server) if n.startswith("do_")]


def test_only_with_a_stash_login():
    async def go(d):
        s = FakeStash(4)
        async with service(d, s) as svc, page(svc) as ask:
            here = "http://%s:9999" % ask.host
            for n in ROUTES:
                q = None if n in server.GET else {}
                for cookie in ("", "session=bad"):
                    code, out, _ = await ask(n, q, cookie)
                    assert code == 401 and out == {"error": "login", "login": True}, n
                code, _, head = await ask(n, q, Origin="http://evil.example")
                assert code == 403 and "Access-Control-Allow-Origin" not in head, n
                assert (await ask(n, {} if q is None else None))[0] == 405, n
            code, out, head = await ask("state?lists=1", Origin=here)
            assert code == 200 and out["counts"]["usable"] == 4 and head["Access-Control-Allow-Origin"] == here and out["version"] == read_version()
            assert (await ask("state", method="OPTIONS", cookie="", Origin=here))[0] == 200 and (await ask("state", method="OPTIONS", cookie="", Origin="http://evil.example"))[0] == 403
            assert (await ask("nothing"))[0] == 404 and (await ask("__init__"))[0] == 404 and (await ask("set", method="POST"))[0] == 415
            s.open = True                                          # Stash without a login: fine at home, not from the internet
            assert (await ask("state", cookie=""))[0] == 200 and (await ask("state", cookie="", X_Forwarded_For="192.168.1.5"))[0] == 200
            assert (await ask("state", cookie="", X_Forwarded_For="192.168.1.5, 8.8.8.8"))[0] == 403 and (await ask("state", cookie="", X_Forwarded_For="nonsense"))[0] == 403
    run(go)


def test_every_answer_with_a_picture_respects_beta_safe():
    """A browser that Beta Safe censors gets no pixel of anybody, no matter how it asks."""
    async def go(d):
        async with service(d, FakeStash(12)) as svc, page(svc) as ask:
            await svc.cuts.of(1)
            d1 = svc.keep(svc_recipe(svc, photo(1)))
            i = svc.gallery.save(svc_recipe(svc, photo(1), body(1)))
            svc.set({"daily": {"on": True, "screens": [{"key": "pc", "w": 800, "h": 600, "q": {"layout": "full"}}]}})
            key = (await svc.films.show(svc.drafts[d1]))["key"]
            film = svc.store.x("INSERT INTO films (title, kind, pics, bytes, w, h) VALUES ('', 'story', '[1]', 4, 2, 2)")
            with open(svc.films.file(film), "wb") as fh:
                fh.write(b"film")
            right = {"preview": "preview?d=" + d1, "design": "design?i=%d" % i, "cut": "cut?pic=1&who=0", "mask": "mask?pic=1&who=0", "photo": "photo?pic=1", "sample": "sample?pattern=rays", "file": "file?i=%d" % i, "zip": "zip?ids=%d" % i, "state": "state?lists=1",
                     "draw": {"recipe": recipe(photo(1))}, "click": {"pic": 1, "points": [[0.5, 0.5, 1]]}, "plane": "plane?key=%d&n=0" % key, "page": "page?d=" + d1, "film": "film?i=%d" % film, "today": "today?screen=pc"}
            for n in ROUTES:
                q = right.get(n, {} if n not in server.GET else n)
                url, q = (q, None) if isinstance(q, str) else (n, q)
                code, out, head = await ask(url, q)
                if n in right:
                    assert code == 200 and out, (n, out)
                shows = code == 200 and isinstance(out, bytes)
                assert not shows or n in server.IMAGES or n == "sample", n
                code, out, _ = await ask(url, q, cookie="session=good; beta_safe=1")
                assert (code == 403 and "censoring" in out["error"]) == (n in server.IMAGES), n
                assert (await ask(url, q, cookie="session=good; beta_safe=0"))[0] != 403 or n not in server.IMAGES
    run(go)


def svc_recipe(svc, *layers, **more):
    return recipes.check(recipe(*layers, **more), svc.maker.people)


def test_no_way_to_a_blocked_picture():
    async def go(d):
        s = FakeStash(20)
        s.pics[5]["tags"].add(4)
        mask = "data:image/png;base64," + base64.b64encode(png(np.full((80, 60), 255, np.uint8))).decode()

        async def refused_everywhere(ask, pic):
            for n, q in (("photo?pic=%d" % pic, None), ("mask?pic=%d&who=0" % pic, None), ("cut?pic=%d&who=0" % pic, None), ("cuts", {"pic": pic}), ("click", {"pic": pic, "points": [[0.5, 0.5, 1]]}), ("cut_save", {"pic": pic, "mask": mask}),
                         ("cut_change", {"pic": pic, "who": 0, "do": "hide"}), ("pose", {"pic": pic, "poses": []}), ("palette", {"scheme": "picture", "pics": [1, pic]}), ("draw", {"recipe": recipe(photo(1), photo(pic))}), ("draw", {"recipe": recipe(body(pic))}),
                         ("draw", {"recipe": recipe(photo(pic, off=True))}), ("draw", {"recipe": recipe(bg={"kind": "blur", "pic": pic})}), ("save", {"recipe": recipe(photo(pic))}), ("save", {"recipe": recipe(bg={"kind": "blur", "pic": pic})})):
                code, out, _ = await ask(n, q)
                assert code == 403 and out["code"] == "blocked", (n, q, code, out)
            out = (await ask("about", {"ids": [1, pic]}))[1]
            assert out["blocked"] == [pic] and [p["id"] for p in out["pics"]] == [1]
            assert pic not in [p["id"] for p in (await ask("pics", {}))[1]["pics"]] and pic not in [c["pic"] for c in (await ask("browse", {"rough": True}))[1]["cuts"]]

        async with service(d, s, folder="/m/CWG") as svc, page(svc) as ask:
            await refused_everywhere(ask, 5)
            assert (await ask("photo?pic=999"))[0] == 403 and (await ask("photo?pic=1"))[0] == 200
            # Picture 6 is fine at first. It gets a cutout, a suggestion, a saved design - and then somebody adds a tag in Stash.
            assert [c["who"] for c in (await ask("cuts", {"pic": 6}))[1]["cuts"]] == [0]
            i = (await ask("save", {"recipe": recipe(photo(8), body(6)), "title": "Both"}))[1]["i"]
            j = (await ask("save", {"recipe": recipe(photo(8))}))[1]["i"]
            draft = svc.keep(svc_recipe(svc, photo(6)))
            assert (await ask("preview?d=" + draft))[0] == (await ask("design?i=%d" % i))[0] == (await ask("file?i=%d" % i))[0] == 200
            assert os.path.exists(svc.cuts.file(6, 0)) and 6 in svc.media.kept and (await ask("designs", {}))[1]["n"] == 2
            s.touch(6, tags={1, 3})
            svc.sources.fresh.clear()                              # a minute later
            assert (await ask("photo?pic=6"))[0] == 403
            assert not os.path.exists(svc.cuts.file(6, 0)) and not svc.store.q("SELECT 1 FROM cuts WHERE pic=6") and 6 not in svc.media.kept and not svc.cuts.kept
            assert all(6 not in ids for _, ids in svc.pictures.values()) and draft not in svc.drafts
            await refused_everywhere(ask, 6)
            assert (await ask("preview?d=" + draft))[0] == 404 and (await ask("file?d=" + draft))[0] == 404
            for n, q in (("design?i=%d" % i, None), ("file?i=%d" % i, None), ("file?i=%d&w=600&h=400" % i, None), ("zip?ids=%d,%d" % (j, i), None), ("open", {"i": i})):
                assert (await ask(n, q))[0] == 403, n
            out = (await ask("designs", {}))[1]
            assert out["n"] == 1 and out["hidden"] == 1 and [x["id"] for x in out["designs"]] == [j]
            await ask("add", {"ids": [i]})
            await svc.gallery.jobs[i]
            assert (await ask("status", {"ids": [i]}))[1]["designs"][str(i)]["state"] == "error" and not s.done
            # It was a mistake: the design is there again, its cutout is made again.
            s.touch(6, tags={1})
            svc.sources.fresh.clear()
            await svc.sources.sync()
            code, out, _ = await ask("design?i=%d" % i)
            assert code == 200 and os.path.exists(svc.cuts.file(6, 0)) and (await ask("designs", {}))[1]["n"] == 2
    run(go)


def test_a_suggestion_never_has_a_blocked_picture():
    """Also if the index still thinks that it may be used."""
    async def go(d):
        s = FakeStash(8)
        async with service(d, s) as svc:
            for i in (1, 2, 3, 4, 5):
                s.pics[i]["tags"] = {4}                            # without a new date: the index does not know it yet
            for _ in range(6):
                svc.sources.fresh.clear()
                r = await svc.maker.make({"type": "wallpaper", "w": 800, "h": 600, "layout": "full"})
                assert set(render.pictures(r)) <= {6, 7, 8}
            s.pics[6]["tags"] = s.pics[7]["tags"] = s.pics[8]["tags"] = {4}
            svc.sources.fresh.clear()
            assert (await arefused(Empty, svc.maker.make({"type": "wallpaper", "w": 800, "h": 600, "layout": "full"}))).startswith("no picture")
    run(go)


# ------------------------------------------------------------------ the generator
def test_same_numbers_same_design():
    async def go(d):
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 31))
        async with service(d, FakeStash(30)) as svc:
            q = {"type": "wallpaper", "w": 1600, "h": 900, "seeds": {"l": 11, "p": 12, "c": 13, "t": 14}}
            for i in svc.store.q("SELECT id FROM pics"):
                await svc.cuts.of(i[0])
            a = await svc.maker.make(q)
            svc.maker.recent.clear()
            b = await svc.maker.make(q)
            assert a == b and a["made"]["seeds"] == q["seeds"]
            svc.maker.recent.clear()
            pics = lambda r: [p[0] for p in r["made"]["picks"]]  # noqa: E731
            c = await svc.maker.make(dict(q, seeds=dict(q["seeds"], p=99)))
            assert c["palette"] == a["palette"] and c["made"]["layout"] == a["made"]["layout"] and pics(c) != pics(a)
            # Variations: what stays the same comes back from the page.
            m = a["made"]
            x = await svc.maker.make({"type": "wallpaper", "w": 1600, "h": 900, "layout": "strips", "keep": {"picks": m["picks"], "palette": a["palette"], "style": m["style"]}})
            assert pics(x)[:len(pics(a))] == pics(a)[:len(pics(x))] and x["palette"] == a["palette"] and x["made"]["style"] == m["style"]
            y = await svc.maker.make({"type": "wallpaper", "w": 1600, "h": 900, "keep": {"layout": "mosaic"}})
            assert y["made"]["layout"] == "mosaic"
            # A stored design still knows its numbers, so there are variations of it as well.
            i = svc.gallery.save(recipes.check(a))
            assert svc.gallery.get(i)["recipe"]["made"] == json.loads(json.dumps(m))
    run(go)


def test_enough_pixels():
    async def go(d):
        async with service(d, FakeStash(24)) as svc:               # 3000 x 4000, every fourth picture 1200 x 800
            sharp = lambda r: svc.gallery.sharpness(r)  # noqa: E731
            for lay in ("full", "strips", "mosaic", "cutout", "popout", "shapes"):
                r = await svc.maker.make({"type": "wallpaper", "w": 2560, "h": 1440, "layout": lay})
                v = [x for x in await sharp(r) if x is not None]
                assert v and min(v) >= 99, (lay, v)
            exc = await refusal(svc.maker.make({"type": "wallpaper", "w": 3840, "h": 2160, "layout": "full"}))
            assert exc.code == "small"
            r = await svc.maker.make({"type": "wallpaper", "w": 3840, "h": 2160, "layout": "full", "rule": "warn"})
            assert 0 < min(x for x in await sharp(r) if x is not None) < 100
            r = await svc.maker.make({"type": "wallpaper", "w": 1500, "h": 1000, "layout": "full", "k": 2})
            assert min(x for x in await sharp(r) if x is not None) >= 199
            assert (await refusal(svc.maker.make({"type": "wallpaper", "w": 1600, "h": 900, "layout": "full", "k": 2}))).code == "small"
    run(go)


async def refusal(what):
    try:
        await what
    except Empty as exc:
        return exc
    raise AssertionError("not refused")


def test_what_was_chosen():
    """Performer, part, pose, tag, one person everywhere, several choices, free borders, several screens, the kinds of "no"."""
    async def go(d):
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 41))
        tag_review_db(os.path.join(d, "tr"), range(1, 41))
        s = FakeStash(40)
        for i in (10, 11, 12, 13):
            s.pics[i]["tags"] = {5}
        async with service(d, s) as svc:
            make = lambda **q: svc.maker.make(dict({"type": "wallpaper", "w": 1200, "h": 800}, **q))  # noqa: E731
            who = lambda r: {p[0] for i in render.pictures(r) for p in svc.store.q("SELECT perf FROM pic_perfs WHERE pic=?", (i,))}  # noqa: E731
            assert who(await make(layout="mosaic", **{"from": [{"perfs": [2]}]})) == {2}
            assert len(who(await make(layout="mosaic", same=True))) == 1
            r = await make(layout="strips", **{"from": [{"tags": [5]}, {"poses": ["sitting"]}]})
            pics = [L["pic"] for L in r["layers"] if L["t"] == "photo"]
            assert set(pics[0::2]) <= {10, 11, 12, 13} and all(i % 2 for i in pics[1::2]) and len(set(pics)) == len(pics), pics
            r = await make(layout="full", **{"from": [{"parts": ["feet"]}]})      # the chosen part is in the picture, and bigger than before
            L = next(x for x in r["layers"] if x["t"] == "photo")
            a = svc.sources.about([L["pic"]])[L["pic"]]
            x0, y0, x1, y1 = render.window(L, a["w"], a["h"], 1200, 800)
            assert x0 <= 0.4 * a["w"] + 1 and x1 >= 0.6 * a["w"] - 1 and y0 <= 0.8 * a["h"] + 1 and y1 >= 0.9 * a["h"] - 1 and L["zoom"] > 1.2
            r = await make(type="caption", text="A few words", layout="below", reserve={"top": 0.3})
            t = next(x for x in r["layers"] if x["t"] == "text")
            assert r["reserve"]["top"] == 0.3 and t["y"] >= 0.29
            r = await make(w=3840, h=1080, screens=2, layout="full")
            assert len(r["screens"]) == 2 and len(render.pictures(r)) == 2 and r["layers"][0]["x"] + r["layers"][0]["w"] <= 0.5001
            assert (await refusal(make(**{"from": [{"tags": [2], "perfs": [1]}]}))).code == "none" and (await refusal(make(type="caption", cats=["femdom"]))).code == "text"
            assert (await refusal(make(type="caption", text="x" * 3000, layout=["meme", "poster"]))).code == "layout"
            assert (await refusal(make(cuts="ready", layout="cutout"))).code == "cuts"
            few = await make(layout="strips", **{"from": [{"tags": [5]}]})        # only four pictures: then one may come twice, but not earlier
            n = [L["pic"] for L in few["layers"] if L["t"] == "photo"]
            assert set(n) <= {10, 11, 12, 13} and len(set(n)) == min(4, len(n))
            s.words[7] = ["Garden", [], []]                        # the first picture also shows somebody else: the others are still of the one who was asked for
            for i in (21, 23):                                     # their feet belong to number 2
                s.touch(i, tags={7}, perfs={1, 2})
            await svc.sources.sync()
            for more in ({}, {"parts": ["feet"]}):
                r = await make(layout="mosaic", same=True, **{"from": [dict({"perfs": [2], "tags": [7]}, **more), {}]})
                assert set(render.pictures(r)) & {21, 23} and all(2 in {p[0] for p in svc.store.q("SELECT perf FROM pic_perfs WHERE pic=?", (i,))} for i in render.pictures(r)), more
    run(go)


def test_every_layout_can_be_drawn():
    """In all shapes, with short and long texts: no errors, the right size, letters inside the picture that can be read."""
    async def go(d):
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 13))
        async with service(d, FakeStash(12)) as svc:
            random.seed(5)
            texts = ("Go", "# Big\nsmall *words* here", "One line that is a little longer than the others, with a comma.", "a\n---\nb\n---\nc", "One thing\nanother thing\nand a third one", "", "*****", "# ", "supercalifragilistic " * 9)
            for f in layouts.facts():
                for kind in f["types"]:
                    for (w, h), text in zip(((1600, 900), (900, 1600), (1000, 1000), (3440, 1440), (360, 780)), random.sample(texts, 5)):
                        q = {"type": kind, "w": w, "h": h, "layout": f["name"], "text": text, "rule": "warn", "font": random.choice(["any", "monoton", "dancing"])}
                        try:
                            r = await svc.maker.make(q)
                        except Empty as exc:
                            assert exc.code in ("layout", "none", "cuts", "text"), (q, str(exc))
                            continue
                        r = recipes.check(json.loads(json.dumps(r)), svc.maker.people)
                        assert kind == "caption" or [L["text"] for L in r["layers"] if L["t"] == "text"] == [text.strip().replace("\n---\n", "\n\n")] * bool(textlib.plain(text.strip())), (q, r["layers"])
                        im = await svc.gallery.draw(r, max(40, w // 5), max(40, h // 5))
                        assert im.size == (max(40, w // 5), max(40, h // 5)) and im.mode == "RGB"
                        p = render.Painter(r, w, h, {}, {}, svc.fonts)
                        for L in r["layers"]:
                            if L["t"] == "text" and textlib.plain(L["text"]):
                                b, x, y, bw, bh = p.block(L)
                                spots = textlib.spots(b, x, y, bw, bh, L.get("align") or "center", L.get("valign") or "middle")
                                for line, px, base in spots:
                                    assert px >= -0.02 and px + line[1] <= w / p.m + 0.02 and base - line[3].cap * line[2] >= -0.02 and base <= h / p.m + 0.02, (q, L)
    run(go)


def test_an_own_text_on_a_wallpaper():
    """It stands where no face is and rather beside a body than on it, and with several screens only on the first."""
    async def go(d):
        async with service(d, FakeStash(6)) as svc:
            kit = layouts.Kit(1600, 900, random.Random(1), {"font": "anton", "head": "anton"}, "Two words", fonts=svc.fonts)
            face = {("left", "top"): [0.1, 0.05, 0.3, 0.2], ("right", "top"): [0.7, 0.05, 0.9, 0.2], ("left", "bottom"): [0.1, 0.8, 0.3, 0.95], ("right", "bottom"): [0.7, 0.8, 0.9, 0.95]}
            for free in face:
                g = layouts.Got(1, 1600, 900, [f for k, f in face.items() if k != free])
                r = recipe(photo(1), kit.own(), w=1600, h=900, palette=colors.palette("night", random.Random(1)))
                svc.maker.letters(r, {1: (Image.new("RGB", (160, 90), "#556677"), (1600, 900))}, {}, [g])
                L = next(x for x in r["layers"] if x["t"] == "text")
                assert (L["align"], L["valign"]) == free and "spots" not in L
            r = await svc.maker.make({"type": "wallpaper", "w": 1600, "h": 900, "layout": "cutout", "text": "Two words", "rule": "off"})
            L, b = (next(x for x in r["layers"] if x["t"] == t) for t in ("text", "cut"))
            assert L["text"] == "Two words" and r["made"]["text"] == "Two words" and min(L["x"] + L["w"], b["x"] + b["w"]) - max(L["x"], b["x"]) < 0.5 * b["w"], (L, b)
            r = await svc.maker.make({"type": "wallpaper", "w": 3200, "h": 900, "screens": 2, "text": "Two words"})
            assert [L["text"] for L in r["layers"] if L["t"] == "text"] == ["Two words"] and max(L["x"] + L["w"] for L in r["layers"] if L["t"] == "text") < 0.5
            again = await svc.maker.make({"type": "wallpaper", "w": 3200, "h": 900, "screens": 2, "keep": {"text": r["made"]["text"]}})
            assert [L["text"] for L in again["layers"] if L["t"] == "text"] == ["Two words"]
    run(go)


def test_messages_leave_faces_free():
    fonts = textlib.Fonts()
    for W, H, where in ((1600, 900, ([0.1, 0.35, 0.3, 0.7], [0.7, 0.35, 0.9, 0.7], [0.05, 0.2, 0.95, 0.45])), (900, 1600, ([0.3, 0.6, 0.7, 0.9], [0.3, 0.1, 0.7, 0.3]))):
        for face in where:
            for seed in range(6):
                kit = layouts.Kit(W, H, random.Random(seed), {"font": "poppins", "head": "poppins"}, "How are you?\nFine, and you?\nCome over here", fonts=fonts)
                run, g = layouts.LAYOUTS["bubbles"][0](kit), layouts.Got(1, W, H, [face])
                next(run)
                try:
                    run.send([g])
                except StopIteration as end:
                    boxes = [L for L in end.value if L["t"] == "shape"]
                assert len(boxes) == 3 and all(L["x"] >= face[2] or L["x"] + L["w"] <= face[0] or L["y"] >= face[3] or L["y"] + L["h"] <= face[1] for L in boxes), (W, face, seed, boxes)


def test_letters_can_be_read():
    """Dark and light pictures below the text: the contrast between letters and ground is high enough everywhere."""
    async def go(d):
        async with service(d, FakeStash(6)) as svc:
            for ground, scheme in (("#ffffff", "night"), ("#000000", "paper"), ("#808080", "candy"), ("#ffee00", "neon")):
                pal = colors.palette(scheme, random.Random(1))
                for fx in ("none", "neon", "shadow", "hollow"):
                    r = svc_recipe(svc, words("Some words", fx=fx, color="fg", w=0.9), palette=dict(pal, bg=ground), bg={"kind": "plain"})
                    svc.maker.letters(r, {}, {}, [])
                    L = r["layers"][0]
                    under = L["plate_color"] if L.get("plate", "none") != "none" else "bg"
                    at = lambda v: r["palette"].get(v, v)  # noqa: E731
                    assert colors.contrast(at(L.get("color", "fg")), at(under)) >= (2.9 if fx != "neon" or L["fx"] == "none" else 2.0), (ground, fx, L)
                    assert fx != "neon" or L["fx"] == "none" or colors.luminance(ground) < 0.2, "neon only shines in the dark"
    run(go)


# ------------------------------------------------------------------ recipes and drawing
def test_what_a_recipe_may_be():
    c = recipes.check
    r = c(recipe(photo(3, zoom=900, look="bw", evil="<script>", x=-50), words("Hi", font="../../etc/passwd", size=99), made={"layout": "x", "evil": 1, "seeds": {"l": "7", "p": 8.0, "evil": 9}}, evil=1))
    assert r["layers"][0] == {"t": "photo", "pic": 3, "x": -2, "y": 0, "w": 1, "h": 1, "zoom": 30, "look": "bw"} and r["made"] == {"layout": "x", "seeds": {"l": 7, "p": 8, "c": 0, "t": 0}} and "evil" not in r and r["layers"][1]["size"] == 0.8
    for bad in (recipe(photo(1, x=float("nan"))), recipe(photo(1, look="nude")), recipe({"t": "python"}), recipe(photo(1, line="red; }")), recipe(photo("1 OR 1")), recipe(photo(1), w=100), recipe(w=20000), recipe(w=9000, h=9000), recipe({"t": "photo", "pic": 1}),
                recipe(*[photo(1)] * 201), recipe(body(1, region=[0.5, 0.5, 0.5, 0.5])), recipe(words("barely legal teens")), recipe(words("she is 16 years old")), recipe(bg={"kind": "words", "text": "schoolgirl"}), recipe(palette={"bg": "accent"}), recipe(body(1, region=[0, 0]))):
        refused((ValueError, KeyError), c, bad)
    assert c(recipe(words("x" * 9000)))["layers"][0]["text"] == "x" * 4000


def test_different_people_keep_an_outline():
    """Nobody may take a design with several people for one photo: their cutouts get a visible outline, also if the page leaves it out."""
    who = {1: {7}, 2: {8}, 3: {7}, 4: set(), 5: set(), 6: {7, 8}}
    people = lambda pic, w=None: who[pic]  # noqa: E731
    line = lambda *L: [x.get("outline") for x in recipes.check(recipe(*L), people)["layers"]]  # noqa: E731
    assert line(body(1), body(2)) == [0.005, 0.005] and line(body(1, outline=0), body(2, outline=0.02)) == [0.005, 0.02]
    assert line(body(1), body(3)) == [None, None] and line(body(1), body(1)) == [None, None]
    assert line(photo(2), body(1)) == [None, 0.005] and line(photo(3), body(1)) == [None, None], "also in front of a photo of somebody else"
    assert line(body(4), body(5)) == [0.005, 0.005], "not known who it is: so they are different"
    assert line(body(6), body(1)) == [None, None]


def test_window_and_sharpness():
    for pw, ph, W, H in ((3000, 4000, 1920, 1080), (1201, 801, 333, 777), (100, 7000, 5120, 1440), (4031, 3023, 240, 240)):
        for z in (1, 1.37, 30):
            for f in (0, 0.123456, 0.5, 1):
                L = {"t": "photo", "w": 0.37, "h": 0.61, "fx": f, "fy": 1 - f, "zoom": z}
                x0, y0, x1, y1 = render.window(L, pw, ph, W, H)
                assert 0 <= x0 < x1 <= pw and 0 <= y0 < y1 <= ph and abs((x1 - x0) / (y1 - y0) - 0.37 * W / (0.61 * H)) < 0.01 * 0.37 * W / (0.61 * H)
    assert render.percent(photo(1), (3000, 2000), 1500, 1000) == 200 and render.percent(body(1), (3000, 4000), 1000, 800) == 100 * 0.8 * 4000 / (0.8 * 800)


def test_the_preview_shows_the_export():
    """Small and large come from the same code. Without grain (that is as fine as the pixels) they look the same."""
    async def go(d):
        async with service(d, FakeStash(6)) as svc:
            r = svc_recipe(svc, photo(1, x=0.05, y=0.1, w=0.4, h=0.8, r=0.05, border=0.01, shadow=1, rot=4), body(2, x=0.5, outline=0.01, glow=0.5), words("# Same\nin *every* size", x=0.55, y=0.05, w=0.4, h=0.3, fx="shadow"), w=1600, h=1000,
                           bg={"kind": "rays", "seed": 3}, grade={"vignette": 0.4, "look": "warm"})
            await svc.cuts.of(2)
            big, small = await svc.gallery.draw(r, 1600, 1000), await svc.gallery.draw(r, 400, 250)
            a, b = np.asarray(big.resize((400, 250), Image.BOX), np.float32), np.asarray(small, np.float32)
            assert np.abs(a - b).mean() < 3.5 and np.percentile(np.abs(a - b), 95) < 20
            assert np.array_equal(np.asarray(await svc.gallery.draw(r, 400, 250)), np.asarray(small))
            for side in (16, 24, 40):                              # tiny ones work as well (letters smaller than a pixel)
                assert (await svc.gallery.draw(r, side, side * 5 // 8)).size == (side, side * 5 // 8)
    run(go)


def test_a_cutout_has_the_pixels_of_the_original():
    """Nothing is invented: inside the body every pixel is the one of the source picture, outside of it the ground stays as it was."""
    async def go(d):
        async with service(d, FakeStash(6)) as svc:
            await svc.cuts.of(2)
            c = svc.cuts.get(2, 0)
            x0, y0, x1, y1 = c["box"]
            w, h = round((x1 - x0) * 3000 / 2) * 2, round((y1 - y0) * 4000 / 2) * 2
            r = svc_recipe(svc, body(2, region=c["box"], x=0, y=0, w=w / 2000, h=h / 4000), w=2000, h=4000, palette={"bg": "#00ff00"})
            im = np.asarray(await svc.gallery.draw(r, 2000, 4000), np.int16)
            src = np.asarray((await svc.media.open(2))[0].crop([round(x0 * 3000), round(y0 * 4000), round(x0 * 3000) + w, round(y0 * 4000) + h]), np.int16)
            cy, cx = slice(h // 4, 3 * h // 4), slice(w // 4, 3 * w // 4)
            assert np.abs(im[cy, cx] - src[cy, cx]).mean() < 2.5
            assert (im[h + 20:] == (0, 255, 0)).all() and (im[:, w + 20:] == (0, 255, 0)).all()
    run(go)


def test_breaking_lines():
    f = textlib.Fonts()
    face = f.get("anton")
    block = lambda t, w, h, **k: textlib.fit(textlib.parse(t, f, face, face), face, face, w, h, **k)  # noqa: E731
    say = lambda b: ["".join(s[0] for x in line[0] for s in x.signs) for line in b.lines]  # noqa: E731
    b = block("one two three four five six", 0.5, 0.4)
    assert b.fits and len(b.lines) >= 2 and b.width <= 0.5001 and b.height <= 0.4001
    assert len(block("let it go", 0.9, 0.9).lines) > 1 == len(block("let\u00a0it\u00a0go", 0.9, 0.9).lines)
    assert block("x", 1, 1).size > block("x" * 50, 1, 1).size and say(block("a\n\nb", 1, 1)) == ["a", "b"]
    assert textlib.plain("# Big\nsmall *words* and \\*stars\\*") == "Big\nsmall words and *stars*"
    own = f.look()
    assert not f.bad and len(f.faces) >= 14 and own is None
    for t in ("Ünïcödé “quotes” – and 😀 emoji ❤", "\u200b", "漢字", "a" * 3000):
        block(t, 0.8, 0.8)


# ------------------------------------------------------------------ cutouts
def spot(x0=300, y0=300, x1=480, y1=900, size=(960, 1280)):
    a = np.zeros(size[::-1], np.uint8)
    a[y0:y1, x0:x1] = 255
    return png(a)


@contextmanager
def with_models():
    """As if the models were there."""
    old, models.there = models.there, lambda folder: True
    try:
        yield
    finally:
        models.there = old


def test_cutouts_are_made_once():
    async def go(d):
        s, asked = FakeStash(12), []
        s.pics[3].update(second=[0.74, 0.2, 0.98, 0.95], perfs={1, 2})        # somebody else, a bit away
        s.pics[5].update(second=[0.2, 0.05, 0.8, 1.0], perfs={1, 2})          # somebody else, behind the first one
        s.pics[6]["nobody"] = True
        tag_review_db(os.path.join(d, "tr"), range(1, 13))
        async with service(d, s) as svc:
            c = svc.cuts

            async def count(head, im, urgent=True):
                asked.append(head["do"])
                return await eyes(head, im, urgent)
            c._ask = count
            (a,), (b,) = await asyncio.gather(c.of(1), c.of(1))
            assert a == b == (await c.of(1))[0] and asked == ["look"]
            assert a["who"] == 0 and a["perf"] == 2 and not a["own"] and np.allclose(a["box"], figure(1), atol=0.01) and len(a["points"]) == 17 and a["edges"] == [0, 0, 0, 0] and a["neat"] > 0.9
            m = np.asarray(c.mask(1, 0))
            assert m.shape == (1280, 960) and m[640, 480] == 255 and m[20, 20] == 0 and c.size()["n"] == 1 and c.size()["bytes"] == os.path.getsize(c.file(1, 0))
            # Two people: one each, and both together. Whose face is known has a name.
            three = await c.of(3)
            assert [x["who"] for x in three] == [0, 1, 99] and [x["perf"] for x in three] == [2, 0, 0] and three[0]["edges"][3] > 0.4 and [x["neat"] > 0.9 for x in three] == [True, True, False], "apart from each other they are no good cutout together"
            both = (np.asarray(c.mask(3, 0)) > 127) | (np.asarray(c.mask(3, 1)) > 127)
            assert (both == (np.asarray(c.mask(3, 99)) > 127)).all()
            five = {x["who"]: x["neat"] for x in await c.of(5)}
            assert five[1] < masks.CLEAN < five[99], "cut through somebody in front: only both together look clean"
            assert await c.of(6) == [] and await c.of(6) == [] and asked.count("look") == 4, "nobody in it: not looked at again"
            # What the page shows. The generator takes the clean ones only.
            shown = lambda **q: {(x["pic"], x["who"]) for x in c.browse(q)["cuts"]}  # noqa: E731
            assert (5, 1) not in shown() and (5, 1) in shown(rough=True) and shown(full=True) == {(1, 0), (3, 1)} and shown(perfs=[2]) >= {(1, 0), (3, 0)} and (3, 1) not in shown(perfs=[2]) and shown(own=True) == set()
            # Stash has lost the file of a picture: said once, not tried again and again.
            s.pics[7]["lost"] = True
            assert await c.of(7) == [] and svc.store.one("SELECT n, err FROM looked WHERE pic=7")[1] and asked.count("look") == 4
            # Somebody has emptied the folder: made again.
            c.kept.clear()
            os.remove(c.file(1, 0))
            refused(ValueError, c.mask, 1, 0)
            assert [x["who"] for x in await c.of(1)] == [0] and os.path.exists(c.file(1, 0)) and asked.count("look") == 5
    run(go)


def test_cutouts_by_hand():
    async def go(d):
        async with service(d, FakeStash(6)) as svc, page(svc) as ask:
            c = svc.cuts
            (a,) = await c.of(1)
            code, out, _ = await ask("cut_save", {"pic": 1, "who": 0, "mask": "data:image/png;base64," + base64.b64encode(spot()).decode()})
            b = out["cuts"][0]
            assert code == 200 and b["own"] and b["rev"] == a["rev"] + 1 and np.allclose(b["box"], [0.3125, 0.2344, 0.5, 0.7031], atol=0.001) and b["points"] == a["points"] and b["perf"] == a["perf"]
            b = (await ask("cut_change", {"pic": 1, "who": 0, "do": "back"}))[1]["cuts"][0]
            assert not b["own"] and b["box"] == a["box"] and b["rev"] == 3
            assert (await ask("cut_change", {"pic": 1, "who": 0, "do": "back"}))[0] == 400
            mask = (await ask("click", {"pic": 1, "points": [[0.5, 0.5, 1]]}))[1]
            assert Image.open(io.BytesIO(mask)).size == (960, 1280) and len(c.list([1])[1]) == 1, "a click stores nothing"
            assert await c.save(1, None, mask, perf=2) == 100 and await c.save(1, None, spot()) == 101
            assert {x["who"]: x["perf"] for x in c.list([1])[1]} == {0: 2, 100: 2, 101: 0}
            for bad in (b"nonsense", png(np.zeros((90, 60), np.uint8)), png(np.zeros((3000, 3000), np.uint8))):
                await arefused(ValueError, c.save(1, None, bad))
            await arefused(ValueError, c.save(1, 55, spot()))
            assert (await ask("cut_change", {"pic": 1, "who": 101, "do": "who", "perf": 1}))[1]["cuts"] and c.get(1, 101)["perf"] == 1
            out = (await ask("cuts", {"pic": 1, "again": True}))[1]
            assert {x["who"] for x in out["cuts"]} == {0, 100, 101}, "made again: only the automatic ones"
            path = c.file(1, 101)
            assert os.path.exists(path) and (await ask("cut_change", {"pic": 1, "who": 101, "do": "hide"}))[0] == 200 and not os.path.exists(path) and c.get(1, 101) is None
            assert (await ask("cut_change", {"pic": 1, "who": 0, "do": "nonsense"}))[0] == 400
    run(go)


def test_saved_designs_keep_their_cutouts():
    """Hidden, corrected or cleared away: a design that uses a cutout can still be drawn, and its preview is never an old one."""
    async def go(d):
        async with service(d, FakeStash(8)) as svc:
            c, g = svc.cuts, svc.gallery
            await c.of(1)
            own = await c.save(1, None, spot())
            r = svc_recipe(svc, body(1, 0), body(1, own, x=0.6))
            i, v = g.save(r), lambda: g.table({})["designs"][0]["v"]
            one, was = await svc.small("s1", r, 300), v()
            assert await svc.small("s1", r, 300) is one, "drawn once only"
            await c.save(1, 0, spot(200, 200, 700, 1000))
            assert v() != was and await svc.small("s1", r, 300) != one
            c.hide(1, 0)
            c.hide(1, own)
            assert c.list([1]) == {} and c.browse({})["n"] == 0 and await c.of(1) == [] and os.path.exists(c.file(1, own))
            exc = await refusal(svc.maker.make({"type": "wallpaper", "w": 900, "h": 600, "layout": "cutout", "cuts": "ready"}))
            assert exc.code == "cuts" and (await g.draw(g.get(i)["recipe"], 300, 200)).size == (300, 200)
            # Too little room: what was not used for a long time goes first. Corrected ones and those in saved designs stay.
            for k in (2, 3, 4, 5):
                await c.of(k)
                svc.store.x("UPDATE cuts SET used=? WHERE pic=?", (k, k))
            await c.save(2, 0, spot())
            g.save(svc_recipe(svc, body(3)))
            svc.settings["cut_gb"] = (c.size()["bytes"] - 1) / 1e9
            assert c.trim() == 1 and c.get(4, 0) is None and not os.path.exists(c.file(4, 0)) and c.get(5, 0) and not svc.store.q("SELECT 1 FROM looked WHERE pic=4")
            svc.settings["cut_gb"] = 0
            assert c.trim() == 1 and {p for p in range(1, 9) if c.list([p], 1)} == {1, 2, 3}
    run(go)


CHILD = """
import io, os, sys
sys.path.insert(0, %r)
from PIL import Image
from cwg import pipe
starts = %r
with open(starts, "a") as fh:
    fh.write("x")
while True:
    job = pipe.read(sys.stdin.buffer)
    if job is None:
        break
    head, data = job
    if head["do"] == "crash" or head["do"] == "once" and os.path.getsize(starts) == 1:
        os._exit(9)
    im = Image.frombytes("RGB", (head["w"], head["h"]), data)
    out = io.BytesIO()
    im.convert("L").save(out, "PNG")
    sys.stdout.buffer.write(pipe.pack({"error": "no memory"} if head["do"] == "bad" else {"people": [], "bytes": [out.tell(), 3]}, out.getvalue() + b"abc"))
    sys.stdout.buffer.flush()
"""


def test_the_worker_may_die():
    """A real child process: started again after a crash, ended when there is nothing to do."""
    async def go(d):
        async with service(d, FakeStash(2), sync=False) as svc:
            c, script, starts = svc.cuts, os.path.join(d, "child.py"), os.path.join(d, "starts")
            with open(script, "w") as fh:
                fh.write(CHILD % (os.path.dirname(os.path.dirname(os.path.abspath(rules.__file__))), starts))
            c.command, ask, im = lambda: [sys.executable, script], lambda what: type(c)._ask(c, {"do": what}, im), Image.new("RGB", (400, 300), (10, 20, 30))
            assert "models" in await arefused(ValueError, ask("look"))
            with with_models():
                res, files = await ask("once")
                assert res["people"] == [] and Image.open(io.BytesIO(files[0])).size == (400, 300) and files[1] == b"abc" and os.path.getsize(starts) == 2
                assert await arefused(ValueError, ask("bad")) == "no memory" and os.path.getsize(starts) == 2, "this picture failed, the process goes on"
                assert "has stopped" in await arefused(ValueError, ask("crash"))
                both = await asyncio.gather(ask("look"), ask("look"))
                assert all(len(x[1]) == 2 for x in both) and c.waiting == 0
                c.idle.cancel()
                old, cuts.IDLE = cuts.IDLE, 0.05
                try:
                    c.idle, p = asyncio.create_task(c._idle()), c.proc
                    await asyncio.wait_for(c.idle, 10)
                    assert c.proc is None and p.returncode is not None
                finally:
                    cuts.IDLE = old
    run(go)


def test_at_night():
    hours = lambda a, b: [h for h in range(24) if inside(h, a, b)]  # noqa: E731
    assert hours(1, 6) == [1, 2, 3, 4, 5] and hours(22, 3) == [0, 1, 2, 22, 23] and hours(5, 5) == []

    async def go(d):
        s = FakeStash(12)
        s.pics[2]["tags"].add(4)
        s.pics[8]["rating"] = 90
        async with service(d, s) as svc:
            c, seen = svc.cuts, []

            async def count(head, im, urgent=True):
                assert not urgent
                seen.append(1)
                return await eyes(head, im, urgent)
            c._ask = count
            n = svc.settings["night"]
            assert svc.night_people() == [1] and c.todo([1]) == [8, 6, 10, 4, 12] and c.todo([]) == [] and c.todo([3]) == []     # favorites; best rated, then biggest
            hour = time.localtime().tm_hour
            await svc.tidy()
            assert c.task is None, "switched off"
            with with_models():
                n.update(on=True, **{"from": (hour + 2) % 24, "to": (hour + 3) % 24})
                await svc.tidy()
                assert c.task is None, "not yet"
                n.update(**{"from": hour, "to": (hour + 2) % 24})
                s.dead = True                                      # Stash is away just then: again in ten minutes
                await arefused(StashError, svc.tidy())
                assert c.task is None and 0 < svc.tonight - time.monotonic() <= 600
                s.dead, svc.tonight = False, 0
                await svc.tidy()
                await c.task
                assert c.night == {"state": "off", "done": 5, "left": 0, "why": ""} and len(seen) == 5 and c.todo([1]) == []
                task = c.task
                await svc.tidy()
                assert c.task is task, "only once an hour"
            left = [3]
            c.begin([2], lambda: left.append(0) or len(left) > 4)
            await c.task
            assert c.night["why"] == "time" and 0 < c.night["done"] < 6 and c.night["left"]
            svc.settings["cut_gb"] = 0
            c.begin([2])
            await c.task
            assert c.night["why"] == "full"
            svc.settings["cut_gb"] = 10
            c.begin([2])
            await asyncio.sleep(0)
            await c.halt()
            assert c.night["state"] == "off" and c.task.done()
    run(go)


def test_night_work_stops_when_nothing_works():
    async def go(d):
        async with service(d, FakeStash(40)) as svc:
            async def broken(*a):
                raise ValueError("no memory")
            svc.cuts._ask = broken
            svc.cuts.begin([1])
            await svc.cuts.task
            assert svc.cuts.night["why"] == "no memory" and svc.store.one("SELECT count(*) FROM looked")[0] == 5
    run(go)


def test_masks():
    """From rough answers of the models to clean outlines."""
    w, h, im = 480, 640, Image.new("RGB", (480, 640), (60, 90, 140))
    d = ImageDraw.Draw(im)
    d.ellipse((90, 100, 230, 600), fill=BODY)
    d.ellipse((225, 120, 400, 610), fill=SECOND)
    a = np.asarray(im, np.int16)
    true = [np.abs(a - c).max(2) < 20 for c in (BODY, SECOND)]
    rough = [14 * (masks.box_mean(t.astype(np.float32), 9) - 0.5) for t in true]        # blurred edges, as from a small model
    people = [{"points": [[x, y, 0.9] for x, y in zip(np.linspace(140, 180, 17), np.linspace(140, 560, 17))]}, {"points": [[x, y, 0.9] for x, y in zip(np.linspace(290, 330, 17), np.linspace(160, 570, 17))]}]
    out = masks.fuse(masks.gray(im), rough, None, people)
    for o, t in zip(out, true):
        m = o > 0.5
        assert (m & t).sum() / (m | t).sum() > 0.97 and o.min() >= 0 and o.max() <= 1
    assert ((out[0] > 0.5) & (out[1] > 0.5)).sum() < 30, "no pixel belongs to both"
    clean = (true[0] * 1.0).astype(np.float32)
    crumbs = clean.copy()
    crumbs[10:20, 400:412] = 1
    crumbs[300:304, 150:154] = 0
    t = masks.tidy(crumbs, [])
    assert not t[10:20, 400:412].any() and t[300:304, 150:154].all() and masks.neat(clean) > 0.95
    edge = np.random.default_rng(1).random((h, w)) > 0.5
    assert masks.neat((np.roll(clean, 9, 0) > 0) & (clean > 0) | (clean > 0) & edge) < masks.neat(clean) and masks.neat(clean * 0) == 0
    assert masks.touching(clean, []) == 0 and masks.touching(clean, [np.roll(clean, 130, 1)]) > 0.05 and masks.touching(clean, [np.roll(clean, 160, 1)]) == 0 and masks.bounds(clean * 0) is None


# ------------------------------------------------------------------ texts
def test_texts():
    from cwg.captions import clean, fill, parse
    assert clean("  a \r\nb\n\n\n\nc \x07") == "a\nb\n\nc"
    for bad in ("", " * * ", "x" * 4001, "a schoolgirl", "barely legal", "she is only 17"):
        refused(ValueError, clean, bad)
    rng, day = random.Random(4), datetime.datetime(2027, 1, 1)
    assert fill("Hi {you}, it is {weekday} ({weekday_de}) {nothing}", rng, "Kim", day) == "Hi Kim, it is Friday (Freitag) nothing" and fill("{a|{b|c}}!", rng) in ("a!", "b!", "c!") and fill("{you}", rng) == "you"
    assert {fill("{a|b}", rng) for _ in range(40)} == {"a", "b"}
    got = lambda *a: [(x["text"], x["cat"], [t.strip() for t in x["tags"] if t.strip()], x["fav"]) for x in parse(*a)]  # noqa: E731
    assert got("one\ntwo\n") == [("one", "own", [], False), ("two", "own", [], False)]
    assert got("@category Calm\n@tags sea, blue\nfirst line\nsecond line\n\nnext\n@tags\n\nlast".encode(), "x.txt", "humor") == [("first line\nsecond line", "Calm", ["sea", "blue"], False), ("next", "Calm", ["sea", "blue"], False), ("last", "Calm", [], False)]
    assert got('text;category;tags;favorite\n"a; b";Calm;"x,y";1\nc;;;\n'.encode("utf-8-sig"), "a.csv") == [("a; b", "Calm", ["x", "y"], True), ("c", "own", [], False)]
    assert got("hello,Calm,x\nbye\n", "a.csv") == [("hello", "Calm", ["x"], False), ("bye", "own", [], False)]
    assert got('["a", {"caption": "b", "cat": "humor", "tags": "x,y"}, {"no": 1}, 5]') == [("a", "own", [], False), ("b", "humor", ["x", "y"], False)] and got("") == [] and got("[not json\nat all]") == [("[not json", "own", [], False), ("at all]", "own", [], False)]


def test_collection_of_texts():
    async def go(d):
        async with service(d, FakeStash(4)) as svc, page(svc) as ask:
            c = svc.captions
            assert c.table({})["n"] == c.table({"tags": ["en"]})["n"] > 20 and not [x for x in c.cats() if x["key"] in ("gooning", "sissification", "femdom") and x["n"]], "these start empty"
            out = (await ask("caption_add", {"rows": [{"text": "Über den *Wolken*", "cat": "Calm", "tags": ["Himmel", " himmel "], "fav": True}, {"text": "a teen"}, {"text": "New one", "cat": "My own"}, {"text": "New one", "cat": "my OWN"}]}))[1]
            assert (out["added"], out["there"], out["refused"]) == (2, 1, 1) and [x["name"] for x in out["cats"] if x["own"]] == ["My own"]
            assert (await ask("caption_add", {"rows": [{"text": "schoolgirls"}]}))[0] == 400
            out = (await ask("caption_add", {"data": "a\n\nb\n\nc", "name": "x.txt", "cat": "humor", "look": True}))[1]
            assert out["n"] == 3 and not c.table({"text": "c", "cats": ["humor"], "unused": True, "tags": ["x"]})["n"]
            assert [x["text"] for x in c.table({"text": "über DEN wolken"})["captions"]] == ["Über den *Wolken*"] and c.table({"text": "%"})["n"] == 0 and c.table({"fav": True})["n"] == 1 and c.table({"tags": ["himmel"]})["n"] == 1
            i = c.table({"fav": True})["captions"][0]["id"]
            assert (await ask("caption_change", {"i": i, "text": "Neu", "tags": [], "fav": False, "cat": "humor"}))[0] == 200 and (await ask("caption_change", {"i": i, "text": "underage"}))[0] == 400 and (await ask("caption_change", {"i": 999, "text": "x"}))[0] == 400
            x = c.table({"text": "neu", "cats": ["humor"]})["captions"][0]
            assert x["id"] == i and x["tags"] == [] and not x["fav"]
            # Out and in again: nothing is lost, nothing is there twice.
            c.change(i, tags=["a b", "c"], fav=True)
            for kind, name in (("json", "x.json"), ("csv", "x.csv")):
                text = (await ask("caption_export", {"kind": kind}))[1]["text"]
                with tempfile.TemporaryDirectory() as e:
                    o = Store(os.path.join(e, "x.db"))
                    o.put("samples", True)
                    other = type(c)(o)
                    other.add(parse_file(text, name))
                    rows = lambda y: {(r["text"], r["cat"], tuple(r["tags"]), r["fav"]) for r in y.table({}, 999)["captions"]}  # noqa: E731
                    assert rows(other) == rows(c), kind
                    o.db.close()
                assert c.add(parse_file(text, name))["added"] == 0
            assert parse_file(c.export({"cats": ["humor"]}, "txt"), "x.txt")[0]["cat"] == "Humor"
            # Used ones less often, favorites more often.
            svc.store.x("UPDATE captions SET used=50 WHERE cat='humor' AND id<>?", (i,))
            rng = random.Random(1)
            assert sum(c.pick({"cats": ["humor"]}, rng)["id"] == i for _ in range(50)) > 35 and c.pick({"cats": ["femdom"]}, rng) is None
            assert (await ask("caption_pick", {"cats": ["femdom"]}))[1]["code"] == "text" and (await ask("caption_pick", {"cats": ["humor"]}))[1]["text"]
            # Categories: a name, a look, and gone with all its texts.
            own = next(x["key"] for x in c.cats() if x["own"])
            assert (await ask("cat", {"key": own, "name": "Mine", "style": {"schemes": ["gold"], "evil": 1}}))[1]["cats"][-1] == {"key": own, "name": "Mine", "name_de": "Mine", "style": {"schemes": ["gold"]}, "own": True, "n": 1}
            assert (await ask("cat", {"name": "Teens"}))[0] == 400 and (await ask("cat", {"key": own, "name": "schoolgirls"}))[0] == 400 and (await ask("cat", {"key": "nothing", "gone": True}))[0] == 400
            r = await svc.maker.make({"type": "caption", "w": 900, "h": 900, "cats": [own], "layout": "poster"})
            assert r["made"]["cat"] == own and r["palette"]["scheme"] == "gold" and "New one" in gallery.words(r)
            c.cat_set(own, gone=True)
            c.cat_set("femdom", gone=True)
            assert not {own, "femdom"} & {x["key"] for x in c.cats()} and not c.table({"cats": [own]})["n"]
            n = c.table({})["n"]
            c.remove([i])
            assert c.table({})["n"] == n - 1 and (await ask("samples", {"lang": "de"}))[1]["added"] > 5 and c.samples("de") == 0
    run(go)


# ------------------------------------------------------------------ the gallery and the way into Stash
def test_gallery():
    async def go(d):
        beta_safe_db(os.path.join(d, "bs.db"), range(1, 11))
        async with service(d, FakeStash(10)) as svc, page(svc) as ask:
            g = svc.gallery
            text = svc.captions.table({"cats": ["calm"]})["captions"][0]
            r = recipe(photo(1), words("# GRÜßE\nvom *Meer*"), type="caption", w=1200, h=600, screens=[[0, 0, 0.5, 1], [0.5, 0, 0.5, 1]], made={"cat": "calm", "caption": text["id"]})
            i = (await ask("save", {"recipe": r, "title": "  Mein Bild  "}))[1]["i"]
            j = (await ask("save", {"recipe": recipe(photo(2))}))[1]["i"]
            assert svc.store.one("SELECT used FROM captions WHERE id=?", (text["id"],))[0] == 1 and dict(svc.sources.used()).keys() == {1, 2}
            find = lambda **q: [x["id"] for x in g.table(q)["designs"]]  # noqa: E731
            assert find() == [j, i] and find(text="grüsse") == [i] and find(text="MEIN") == [i] and find(text="photo") == [] and find(type="caption") == [i] and find(cat="calm") == [i] and find(perf=1) == [j] and find(fav=True) == []
            await ask("change", {"i": i, "fav": True})
            await ask("change", {"i": i, "title": "New"})
            assert (await ask("change", {"i": i, "title": "Schoolgirls"}))[0] == 400 and (await ask("save", {"recipe": r, "title": "17yo"}))[0] == 400
            assert find(fav=True) == [i] and g.get(i)["title"] == "New" and (await ask("open", {"i": i}))[1]["sharp"] == [250, None]
            assert (await ask("save", {"recipe": recipe(photo(3)), "i": j}))[1]["i"] == j and svc.store.q("SELECT pic FROM design_pics WHERE design=?", (j,)) == [(3,)] and (await ask("save", {"recipe": recipe(photo(3)), "i": 99}))[0] == 400
            # Files: type, name, another size, one screen only.
            code, data, head = await ask("file?i=%d" % i)
            im = Image.open(io.BytesIO(data))
            assert code == 200 and im.format == "JPEG" and im.size == (1200, 600) and "cwg-%05d-new-1200x600.jpg" % i in head["Content-Disposition"] and head["Content-Disposition"].startswith("attachment")
            for kind, name in (("png", "PNG"), ("webp", "WEBP")):
                _, data, head = await ask("file?i=%d&kind=%s&w=2400&h=1200&screen=1&show=1" % (i, kind))
                im = Image.open(io.BytesIO(data))
                assert im.format == name and im.size == (1200, 1200) and "new-2-1200x1200." + kind in head["Content-Disposition"] and head["Content-Type"] == "image/" + kind and head["Content-Disposition"].startswith("inline")
            assert (await ask("file?i=%d&w=900&h=900" % i))[0] == 400 and (await ask("file?i=%d&w=90000&h=45000" % i))[0] == 400 and (await ask("file?i=77"))[0] == 400 and (await ask("file?d=77"))[0] == 404
            _, data, head = await ask("zip?ids=%d,%d&kind=png" % (i, j))
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                assert len(z.namelist()) == 2 and z.testzip() is None and int(head["Content-Length"]) == len(data) and Image.open(z.open(z.namelist()[0])).size == (1200, 600)
            assert not [f for f in os.listdir(svc.cfg.data_dir) if f.startswith("tmp")]
            await ask("delete", {"ids": [j]})
            assert find() == [i] and not svc.store.q("SELECT 1 FROM design_pics WHERE design=?", (j,)) and (await ask("design?i=%d" % j))[0] == 400
            assert gallery.file_name("Ünï / ../ \"x\"", 3, 10, 20, "jpg") == "cwg-00003-uni-x-10x20.jpg" and gallery.file_name("漢字", 3, 10, 20, "png") == "cwg-00003-10x20.png"
    run(go)


def test_into_stash():
    async def go(d):
        s = FakeStash(8)
        s.root = os.path.join(d, "library")
        folder = os.path.join(s.root, "CWG")
        os.makedirs(s.root)
        gallery.CHUNK, old = 5_000, gallery.CHUNK
        try:
            async with service(d, s, folder=folder, link="http://stash:9999/", add_people=True) as svc, page(svc) as ask:
                g = svc.gallery

                async def add(i):
                    assert (await ask("add", {"ids": [i]}))[0] == 200
                    await g.jobs[i]
                    return (await ask("status", {"ids": [i]}))[1]["designs"][str(i)]
                i = (await ask("save", {"recipe": recipe(photo(1), photo(2, x=0.5), words("# First line\nsecond"))}))[1]["i"]
                out = await add(i)
                new = out["image"]
                assert out["state"] == "done" and new == 9 and os.path.dirname(out["path"]) == folder and os.listdir(folder) == ["cwg-%05d-1200x800.jpg" % i] and Image.open(out["path"]).size == (1200, 800)
                assert s.done[0] == "write" and s.done.count("write") > 3, "in several parts"
                assert s.pics[new]["title"] == "First line" and s.pics[new]["perfs"] == {1, 2} and s.pics[new]["urls"] == ["http://stash:9999/images/1", "http://stash:9999/images/2"] and [s.words[t][0] for t in s.pics[new]["tags"]] == ["CWG"]
                # It is never a source again: not at once, not after the next look at Stash, and also not without the folder rule.
                assert (await ask("photo?pic=%d" % new))[0] == 403
                svc.settings["folder"] = ""
                await svc.sources.sync(full=True)
                svc.sources.fresh.clear()
                assert new not in svc.sources.pool({})["id"] and (await ask("photo?pic=%d" % new))[0] == 403 and (await ask("add", {"ids": [i]}))[0] == 400
                svc.settings.update(folder=folder, add_people=False, link="")
                assert (await ask("add", {"ids": [i]}))[:2] == (200, {"ids": []}), "already there"
                # Changed after that: it can be added once more, next to the first file.
                before = open(out["path"], "rb").read()
                await ask("save", {"recipe": recipe(photo(3)), "title": "", "i": i})
                out = await add(i)
                assert out["state"] == "done" and out["path"].endswith("x800-2.jpg") and open(os.path.join(folder, "cwg-%05d-1200x800.jpg" % i), "rb").read() == before and s.pics[out["image"]]["title"] == "" and s.pics[out["image"]]["perfs"] == set()
                # Errors are told, and it can be tried again.
                j = (await ask("save", {"recipe": recipe(photo(4)), "title": "My title"}))[1]["i"]
                svc.settings["folder"] = os.path.join(d, "elsewhere")
                assert "not inside" in (await add(j))["error"] and not os.path.exists(os.path.join(d, "elsewhere"))
                svc.settings["folder"] = folder
                s.blind = True
                g_sleep, asyncio.sleep = asyncio.sleep, quick(asyncio.sleep)
                try:
                    assert "has not found it" in (await add(j))["error"]
                finally:
                    asyncio.sleep = g_sleep
                s.blind = False
                out = await add(j)
                assert out["state"] == "done" and s.pics[out["image"]]["title"] == "My title"
                k = (await ask("save", {"recipe": recipe(photo(2))}))[1]["i"]
                assert (await ask("add", {"ids": [j, k]}))[1] == {"ids": [k]}, "one of them is there already, the other one is added"
                await g.jobs[k]
                assert g.get(k)["stash"]["state"] == "done"
                # Changed while Stash takes it over: that was the version before, so the new one can still be added.
                k, scan = (await ask("save", {"recipe": recipe(photo(6))}))[1]["i"], s.scan

                async def meanwhile(path):
                    g.save(svc_recipe(svc, photo(7)), "", k)
                    return await scan(path)
                s.scan = meanwhile
                assert await add(k) is None
                s.scan = scan
                assert (await add(k))["state"] == "done"
                k = (await ask("save", {"recipe": recipe(photo(5))}))[1]["i"]
                g._note(k, state="running")                        # CWG ends in the middle of it
            async with service(d, s) as svc:
                st = svc.gallery.get(k)["stash"]
                assert st["state"] == "error" and "again" in st["error"] and svc.gallery.get(i)["stash"]["state"] == "done"
        finally:
            gallery.CHUNK = old
    run(go)


def quick(sleep):
    async def fast(t, *a):
        await sleep(0)
    return fast


def test_writing_into_the_library():
    """task.py runs inside Stash and may write there, so it trusts nobody."""
    with tempfile.TemporaryDirectory() as d:
        root, pic = os.path.join(d, "lib"), spot(size=(64, 64), x0=5, y0=5, x1=20, y1=20)
        os.makedirs(root)
        os.makedirs(os.path.join(d, "library2"))
        ask = lambda **k: task.write(dict({"folder": os.path.join(root, "CWG"), "name": "cwg-00001-64x64.png", "part": 0, "parts": 1, "size": len(pic), "data": base64.b64encode(pic).decode()}, **k), [root])  # noqa: E731
        for bad in ({"folder": d}, {"folder": os.path.join(root, "..", "library2")}, {"folder": os.path.join(d, "library2")}, {"folder": "CWG"}, {"folder": "/"}, {"name": "../cwg-00001.png"}, {"name": "cwg-1.sh"}, {"name": "x.png"}, {"name": "cwg-1.png\n"}, {"name": "cwg-1/../../x.png"}, {"part": 1},
                    {"size": 0}, {"size": 10 ** 9}, {"size": len(pic) + 1}, {"data": "!!"}, {"data": base64.b64encode(b"#!/bin/sh\n" * 9).decode(), "size": 90}):
            refused(ValueError, ask, **bad)
        assert not [f for _, _, files in os.walk(d) for f in files], "and nothing is left behind"
        if os.name == "posix":
            os.symlink(os.path.join(d, "library2"), os.path.join(root, "link"))
            refused(ValueError, ask, folder=os.path.join(root, "link"))
        path = os.path.join(root, "CWG", "cwg-00001-64x64.png")
        assert ask() == {"path": path} and open(path, "rb").read() == pic and ask()["path"] == path.replace(".png", "-2.png") and ask(folder=root)["path"] == os.path.join(root, "cwg-00001-64x64.png")
        half = len(pic) // 2
        assert ask(parts=2, size=len(pic), data=base64.b64encode(pic[:half]).decode(), name="cwg-00002-a.png") == {"ok": True}
        assert ask(part=1, parts=2, data=base64.b64encode(pic[half:]).decode(), name="cwg-00002-a.png")["path"].endswith("cwg-00002-a.png")

        # As Stash starts it: asks for the libraries with the session it was given, answers with one line of JSON.
        class Fake(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                assert b"stashes" in self.rfile.read(int(self.headers["Content-Length"]))
                ok = self.headers["Cookie"] == "session=abc"
                body = json.dumps({"data": {"configuration": {"general": {"stashes": [{"path": root, "excludeImage": False}, {"path": os.path.join(d, "library2"), "excludeImage": True}]}}}} if ok else {"errors": [{"message": "no login"}]}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        up = http.server.HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        try:
            def stash(folder, session="abc", mode="write"):
                q = {"server_connection": {"Scheme": "http", "Host": "0.0.0.0", "Port": up.server_port, "SessionCookie": {"Name": "session", "Value": session}},
                     "args": {"mode": mode, "folder": folder, "name": "cwg-00003-64x64.png", "part": 0, "parts": 1, "size": len(pic), "data": base64.b64encode(pic).decode()}}
                p = subprocess.run([sys.executable, task.__file__], input=json.dumps(q), capture_output=True, text=True, timeout=60)
                assert p.returncode == 0 and p.stdout.count("\n") == 1, p
                return json.loads(p.stdout)
            assert stash(root) == {"output": {"path": os.path.join(root, "cwg-00003-64x64.png")}}
            assert "not inside" in stash(os.path.join(d, "library2"))["error"] and stash(root, "bad") == {"error": "no login"} and "mode" in stash(root, mode="x")["error"]
        finally:
            up.shutdown()
            up.server_close()


# ------------------------------------------------------------------ settings and everything around
def test_settings():
    async def go(d):
        s = FakeStash(8)
        async with service(d, s) as svc, page(svc) as ask:
            put = lambda **k: ask("set", {"settings": k})  # noqa: E731
            for bad in ({"evil": 1}, {"folder": "relative"}, {"folder": "/m/../etc"}, {"link": "javascript:alert(1)"}, {"sizes": [["x", 10, 10]]}, {"quality": "x"}, {"presets": [["a", {"x": "y" * 400_001}]]}):
                assert (await put(**bad))[0] == 400, bad
            svc.wake.clear()
            out = (await put(quality=400, format="exe", cut_gb=0, threads=99, you=" Kim ", night={"on": 1, "from": 25, "to": 3, "perfs": ["1"]}, sizes=[["", 800, 600]], presets=[["P", {"type": "caption"}]]))[1]["settings"]
            assert (out["quality"], out["format"], out["cut_gb"], out["threads"], out["you"]) == (100, "jpeg", 0.1, 32, "Kim") and out["night"] == {"on": True, "from": 1, "to": 3, "fav": False, "perfs": [1]} and out["sizes"] == [["800x600", 800, 600]] and not svc.wake.is_set()
            assert (await put(leave_out=["Bikini"], folder="/m/CWG/"))[0] == 200 and svc.wake.is_set() and svc.settings["folder"] == "/m/CWG"
            await svc.sources.sync()
            assert set(svc.sources.pool({})["id"].tolist()) == {1, 3, 5, 7}
        async with service(d, s) as svc:                            # still there after a restart
            assert svc.settings["leave_out"] == ["Bikini"] and svc.settings["night"]["on"] and svc.settings["tag"] == "CWG" and svc.night_people() == [1]
    run(go)


def test_lists_for_the_page():
    async def go(d):
        s = FakeStash(12)
        tag_review_db(os.path.join(d, "tr"), range(1, 13), hide=[])
        s.perf[2]["img"] = ""                                      # without a picture of her own: a face from the library
        async with service(d, s) as svc, page(svc) as ask:
            people = {p["name"]: p for p in (await ask("people", {}))[1]["people"]}
            assert people["Ann"]["face"]["img"] == "/performer/1/image" and people["Bea"]["face"]["pic"] % 2 == 1 and people["Ann"]["n"] == 6 and (await ask("people", {"ids": [2, 4, 77]}))[1]["people"] == [{"id": 2, "name": "Bea", "face": people["Bea"]["face"]}], "Dana is a minor"
            a = (await ask("about", {"ids": [2, 1]}))[1]["pics"]
            assert {x["perfs"][0]["name"]: bool(x["perfs"][0]["face"]) for x in a} == {"Ann": True, "Bea": True} and a[0]["w"] == 3000
            s.pics[3]["rating"] = 80
            await svc.sources.sync(full=True)
            order = lambda out: [p["id"] for p in out[1]["pics"]]  # noqa: E731
            assert order(await ask("pics", {}))[:3] == [12, 11, 10] and order(await ask("pics", {"sort": "rating", "n": 2})) == [3, 12] and order(await ask("pics", {"skip": 10})) == [2, 1]
            x, y = order(await ask("pics", {"sort": "random", "seed": 5})), order(await ask("pics", {"sort": "random", "seed": 6}))
            assert x != y and sorted(x) == sorted(y) == list(range(1, 13)) and (await ask("pics", {"n": 0, "q": {"perfs": [1]}}))[1] == {"n": 6, "pics": []}
            assert [t["name"] for t in (await ask("tags", {"text": "bea"}))[1]["tags"]] == ["Beach"] and (await ask("tags", {"text": "candid"}))[1]["tags"] == []
            await ask("pose", {"pic": 1, "poses": ["lying"]})
            assert svc.sources.pool({"poses": ["lying"]})["id"].tolist() == [1] and 1 not in svc.sources.pool({"poses": ["sitting"]})["id"]
            await ask("pose", {"pic": 1, "poses": None})
            assert 1 in svc.sources.pool({"poses": ["sitting"]})["id"]
            lists = (await ask("state?lists=1"))[1]["lists"]
            assert {"bw", "duo"} <= set(lists["looks"]) and "feet" in lists["parts"] and "lying" in lists["poses"] and len(lists["fonts"]) >= 14 and len(lists["layouts"]) >= 15 and {c["key"] for c in lists["cats"]} >= {"gooning", "femdom", "calm"}
            for what in ("pattern=rays&scheme=gold", "look=bw", "font=anton&text=Hi", "font=nothing&color=%23ff0000"):
                code, data, _ = await ask("sample?" + what)
                assert code == 200 and Image.open(io.BytesIO(data)).width > 8, what
            own = (await ask("palette", {"scheme": "own", "own": "#00aa55", "pics": []}))[1]["palette"]
            assert own["scheme"] == "own" and len(own["bg"]) == 7 and (await ask("palette", {"scheme": "picture", "pics": [1, 2]}))[1]["palette"]["scheme"] == "picture"
            assert (await ask("todo", {"perfs": [1]}))[1]["n"] == 6 and (await ask("todo", {}))[1]["people"] == 1 and (await ask("ahead", {"go": True, "perfs": [2]}))[1]["night"]
            await svc.cuts.task
            assert (await ask("todo", {"perfs": [2]}))[1]["n"] == 0 and (await ask("ahead", {"go": False}))[1]["night"]["state"] == "off"
            assert (await ask("make", {"q": {"type": "wallpaper", "w": 800, "h": 600, "layout": "cutout", "from": [{"perfs": [2]}]}}))[1]["recipe"]["made"]["layout"] == "cutout"
    run(go)


def test_nothing_without_the_private_list():
    """Tag Review was there and its list can no longer be read: no picture, no cutout, no design, until it is back."""
    async def go(d):
        tr = os.path.join(d, "tr")
        tag_review_db(tr, range(1, 9), private={2})
        async with service(d, FakeStash(8)) as svc, page(svc) as ask:
            await svc.cuts.of(1)
            i = (await ask("save", {"recipe": recipe(photo(1), body(1))}))[1]["i"]
            good = open(os.path.join(tr, "tag-review.db"), "rb").read()
            open(os.path.join(tr, "tag-review.db"), "wb").write(b"broken" * 500)
            await svc.sources.sync()
            for n, q in (("photo?pic=1", None), ("cut?pic=1&who=0", None), ("design?i=%d" % i, None), ("file?i=%d" % i, None), ("draw", {"recipe": recipe(photo(1))}), ("cuts", {"pic": 1})):
                assert (await ask(n, q))[0] == 403, n
            out = (await ask("state"))[1]
            assert out["trouble"] == "private" and out["counts"]["usable"] == 0 and (await ask("browse", {}))[1]["cuts"] == [] and (await ask("designs", {}))[1]["designs"] == [] and (await ask("pics", {}))[1]["n"] == 0
            assert (await ask("make", {"q": {"type": "wallpaper", "w": 800, "h": 600, "layout": "full"}}))[1]["code"] == "none"
            open(os.path.join(tr, "tag-review.db"), "wb").write(good)
            await svc.sources.sync()
            assert (await ask("design?i=%d" % i))[0] == 200 and (await ask("photo?pic=2"))[0] == 403 and [c["pic"] for c in (await ask("browse", {}))[1]["cuts"]] == [1]
    run(go)


def test_start_and_later_looks():
    """The real start: nothing is used before the first look at Stash, and the page can ask for another look."""
    async def go(d):
        s = FakeStash(6)
        s.dead = True
        svc = Service(_config(d), s)
        beta_safe_db(svc.cfg.beta_safe_db, range(1, 7))
        await svc.start()
        try:
            await asyncio.sleep(0.05)
            assert svc.sources.rules is None and not svc.state()["counts"]["usable"] and "does not answer" in json.dumps(svc.state()["sync"])

            async def until(what):
                for _ in range(400):
                    if what():
                        return
                    await asyncio.sleep(0.01)
                raise AssertionError("did not happen")
            s.dead = False
            svc.wake.set()
            await until(lambda: svc.sources.state["state"] == "ok" and svc.state()["counts"]["usable"] == 6)          # look() does nothing while a sync is running
            s.touch(3, tags={4})
            svc.sources.state["at"] = time.time() - 100
            svc.look()
            await until(lambda: svc.state()["counts"]["usable"] == 5)

            async def again():
                at = svc.sources.state["at"]
                svc.wake.set()
                await until(lambda: svc.sources.state["at"] > at)
                return json.loads(svc.store.one("SELECT boxes FROM parts WHERE pic=1 AND part='face'")[0])[0][0]
            db = sqlite3.connect(svc.cfg.beta_safe_db)             # Beta Safe has looked again, but nothing tells that from outside
            db.execute("UPDATE candidates SET boxes='[[0.3, 0.1, 0.2, 0.2]]'")
            db.commit()
            db.close()
            assert await again() == 0.45
            await Server(svc).do_sync({"full": True}, None)        # "Read everything again" reads it as well
            assert await again() == 0.3 and svc.store.get("since") and await again() == 0.3

            async def broken():
                raise StashError("Stash does not answer")
            svc.tidy = broken                                      # the work for the night fails: the looks at Stash go on
            for _ in range(2):
                await again()
        finally:
            await svc.stop()
    run(go)


def test_the_plugin_itself():
    """Files and names that have to fit together: the manifest, the page and the service."""
    here = os.path.dirname(task.__file__)
    with open(os.path.join(here, "cwg.yml"), encoding="utf-8") as fh:
        yml = fh.read()
    files = re.findall(r"- (ui/\S+)", yml)
    assert sorted(files) == sorted("ui/" + f for f in os.listdir(os.path.join(here, "ui"))) and re.fullmatch(r"\d+\.\d+\.\d+", read_version())
    assert re.findall(r"- (ui/\S+\.js)", yml)[-1] == "ui/cwg.js", "the frame comes last: it starts the parts"
    assert ": " not in re.search(r"^description: (.*)$", yml, re.M)[1], "build_site.sh writes it without quotes"
    used = set()
    for f in files:
        if f.endswith(".js"):
            with open(os.path.join(here, f), encoding="utf-8") as fh:
                used |= set(re.findall(r"\b(?:api|url|call)\(\"([a-z_]+)\"", fh.read()))
    assert len(used) > 30 and used <= set(ROUTES), used - set(ROUTES)
    assert set(server.GET) <= set(ROUTES) and set(server.IMAGES) <= set(ROUTES)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            t = time.time()
            fn()
            print("ok  %-44s %5.1f s" % (name, time.time() - t))
