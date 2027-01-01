"""Tests for Tag Review: what is never suggested, AND / "not all of these", learning, saved filters, descriptions, statistics, scan rules,
who may use the port. No Stash, no models needed.

Needs numpy, Pillow, aiohttp, onnxruntime and tokenizers. Run from the repo root:
    python -m pytest tests/test_tag_review.py -q      or      python tests/test_tag_review.py
"""

import asyncio
import base64
import datetime
import io
import json
import os
import re
import struct
import sys
import tempfile
import threading
import time
import types

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "tag-review", "service"))

from tagreview import brain as B  # noqa: E402
from tagreview import colors, describe, feats, filters, learn, people, recipes, scan  # noqa: E402
from tagreview.service import Service  # noqa: E402
from tagreview.stash import Stash, StashError  # noqa: E402
from tagreview.store import Store  # noqa: E402


# ------------------------------------------------------------------ what is never suggested
def test_never_suggested():
    for name in ("Teen", "18 years old", "Asian", "Latina", "Ebony", "Girlfriend", "Wife", "Mom", "MILF", "4K", "Candid"):
        assert recipes.why_never(name), name
    for name in ("Bikini", "Beach", "Short Hair", "Doggy Style", "Blowjob", "Red Dress"):
        assert not recipes.why_never(name), name


def test_what_can_be_allowed():
    for name in ("Candid", "my candid", "Amateur", "4K", "Softcore", "Asian", "Latina", "Ebony", "MILF", "Mature", "Wife", "Mom", "Stepmom",
                 "Girlfriend", "Trans", "Gay", "College"):
        assert recipes.why_never(name) in ("who", "work") and recipes.can_allow(name), name
    for name in ("Teen", "18 years old", "Schoolgirl", "Loli", "Preteen", "Barely Legal", "Little Girl", "Teen Candid", "Asian Teen", "Young Amateur"):
        assert recipes.why_never(name) == "locked" and not recipes.can_allow(name), name
    assert not recipes.can_allow("Candid", ["schoolgirl"]) and recipes.can_allow("Candid", ["street photo"])


def test_recipes_about_minors_are_refused():
    vocab = {n: i for i, n in enumerate(["bikini", "loli", "child", "school_uniform"])}
    for bad in ({"text": "a photo of a teenage girl"}, {"text": "a child"}, {"labels": ["loli"]}, {"labels": ["child"]}):
        try:
            r = recipes.check(bad, vocab)
        except ValueError:
            continue
        assert not r["labels"] and not r["text"], (bad, r)


# ------------------------------------------------------------------ a small made-up library
LABELS = ["bikini", "beach", "feet"]
N = 3000


def _models(folder, rng):
    os.makedirs(folder + "/models")
    HW = rng.standard_normal((3, 768)).astype(np.float32)
    HW /= np.linalg.norm(HW, axis=1, keepdims=True)
    with open(folder + "/models/joytag-tags.txt", "w") as fh:
        fh.write("\n".join(LABELS))
    np.savez(folder + "/models/joytag-head.npz", W=HW, b=np.zeros(3, np.float32))
    return HW


def _library(folder):
    """3,000 pictures: label 0 on every 5th, label 1 on every 10th, label 2 hidden from the first guess."""
    rng = np.random.default_rng(0)
    HW = _models(folder, rng)
    truth = np.stack([np.arange(N) % 5 == 0, np.arange(N) % 10 == 0, rng.random(N) < 0.3], 1)
    st = Store(folder + "/t.db")
    st.many("INSERT INTO items (row, kind, id, folder, w, h, dur, created, views, state, skip) VALUES (?, 0, ?, ?, 600, 800, 0, ?, 0, 1, ?)",
            [(i, i + 1, "/m/%d" % (i // 20), 1e9 + i, int(i % 100 == 0)) for i in range(N)])
    st.many("INSERT INTO frames VALUES (?, ?, 0)", [(i, i) for i in range(N)])
    st.many("INSERT INTO tags (id, name, aliases, used, on_, recipe, own) VALUES (?, ?, '', 0, 1, ?, 1)",
            [(1, "Bikini", '{"labels": ["bikini"], "text": "", "nude": []}'), (2, "Beach", '{"labels": ["beach"], "text": "", "nude": []}'),
             (3, "Feet", '{"labels": ["feet"], "text": "", "nude": []}')])
    X = np.zeros((N, 1536), np.float32)
    s = rng.standard_normal((N, 768)).astype(np.float32)
    X[:, :768] = s / np.linalg.norm(s, axis=1, keepdims=True)
    X[:, 768:] = 0.25 * rng.standard_normal((N, 768))
    for k in (0, 1):
        X[:, 768:] += np.outer(np.where(truth[:, k], 5.0, -5.0) + rng.standard_normal(N), HW[k])
    hidden = rng.standard_normal(768).astype(np.float32)                       # "feet" can only be learned
    X[:, 768:] += np.outer(np.where(truth[:, 2], 2.5, -2.5) + rng.standard_normal(N), hidden / np.linalg.norm(hidden))
    fe = feats.Feats(folder + "/p.f16", 0)
    fe.append(X)
    b = B.Brain(st, fe, folder + "/models")
    b.load()
    return b, st, truth


def _rows(b, tags, **k):
    return [x["row"] for x in b.batch(tags, **dict({"lo": 0, "n": 100000, "stacks": False}, **k))["items"]]


def test_batch_rules_and_learning():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        b, st, truth = _library(d)
        both = _rows(b, [1, 2], lo=60)
        assert len(both) > 200 and truth[both, 0].all() and truth[both, 1].all(), "AND: every picture has both"
        assert not any(r % 100 == 0 for r in _rows(b, [1])), "left-out pictures are never shown"

        x = both[0]
        b.not_all[frozenset(["t1", "t2"])].add(x)
        assert x not in _rows(b, [1, 2]) and x not in _rows(b, [1, 2, 3]), "not all of these: gone for this and every bigger choice"
        assert x in _rows(b, [1]) and x in _rows(b, [2]), "but nothing is said about a single tag"

        t = b.tags[3]
        free = np.flatnonzero(~b.skip[:N])
        look = np.random.default_rng(1).choice(free, 400, replace=False)
        st.many("INSERT INTO answers (act, ts, row, tag, yes, p, src) VALUES (1, 0, ?, 3, ?, 0, 'batch')", [(int(r), int(truth[r, 2])) for r in look])
        b.answered(3, look, True)
        b.train([t])
        p, rest = t.P[:N] / B.FULL, np.setdiff1d(free, look)
        hi = rest[p[rest] >= 0.75]
        right = truth[hi, 2].mean()
        assert len(hi) > 300 and right > 0.85, (len(hi), right)
        q = b.quality(t, p[hi])
        assert abs(q["right"] - 100 * right) <= q["margin"] + 3, "the page tells the truth: %s, really %.0f %%" % (q, 100 * right)

        b2 = B.Brain(st, b.feats, d + "/models")
        b2.load()
        assert np.abs(b2.tags[3].P[:N].astype(int) - t.P[:N].astype(int)).max() <= 3, "same scores after a restart (steps of 1 in 60,000 are rounding)"
        st.db.close()


def test_only_yes_answers_do_not_make_it_overconfident():
    rng = np.random.default_rng(0)
    X = rng.standard_normal((300, 64)).astype(np.float32) / 8
    m, _ = learn.train(np.full(30, 1.0), X[:30], np.ones(30), np.arange(30.0), rng.normal(-3, 1, 200), X[30:230])
    p = learn.apply(m, rng.normal(-3, 1, 70), X[230:])
    assert p.mean() < 0.5, p.mean()


def test_margin_is_honest():
    """The page says "right 86 % +- 12", and for made-up tags with a known truth that has to be so. The hard case: the
    first guess is good at the top, so the first pages are nearly all "yes", but "no" begins higher than it thinks."""
    n, inside, too_sure = 20000, [], []
    for seed in range(20):
        rng = np.random.default_rng(seed)
        folder = np.repeat(np.arange(n // 20), 20)
        X = (rng.standard_normal((n // 20, 48))[folder] * 0.7 + rng.standard_normal((n, 48)) * 0.7).astype(np.float32) / np.sqrt(48)
        prior = -2.5 + 1.7 * (X @ rng.standard_normal(48))
        y = rng.random(n) < learn.sigmoid(3 * (prior - 1.2) + 4 * (X @ rng.standard_normal(48)))
        mine, seen, p = folder < n // 40, np.zeros(n, bool), learn.sigmoid(prior)
        for _ in range(1 + seed % 2):                                      # one or two pages with the surest ones are answered
            a = np.flatnonzero(mine & ~seen)
            seen[a[np.argsort(-p[a])][:50]] = True
            r, bg = np.flatnonzero(seen), rng.choice(np.flatnonzero(~seen), 200, replace=False)
            m, oof = learn.train(prior[r], X[r], y[r].astype(float), folder[r], prior[bg], X[bg])
            p = learn.apply(m, prior, X)
        o = np.flatnonzero(~mine & (p >= 0.75))
        if len(o) >= 15:
            right, margin, _ = learn.quality(p[o], oof, y[r].astype(float), folder[r])
            inside.append(abs(right - y[o].mean()) <= margin)
            too_sure.append(right - y[o].mean())
    assert len(inside) >= 12 and np.mean(inside) >= 0.8 and np.mean(too_sure) < 0.04, (len(inside), np.mean(inside), np.mean(too_sure))


# ------------------------------------------------------------------ names
def test_names_shortcut_equals_full_comparison():
    rng = np.random.default_rng(0)
    U = rng.standard_normal((60, 512)).astype(np.float32)

    def look(k):
        v = U[k] / np.linalg.norm(U[k]) + rng.standard_normal(512).astype(np.float32) * 0.9 / np.sqrt(512)
        return v / np.linalg.norm(v)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        st = Store(d + "/t.db")
        st.many("INSERT INTO perfs (id, name, aliases, gender, private, ref) VALUES (?, ?, '', '', 0, ?)", [(i + 1, "P%d" % i, look(i).astype("<f2").tobytes()) for i in range(30)])
        who = rng.integers(0, 60, 1500)                                    # 0 to 29 are performers, the others strangers
        st.many("INSERT INTO faces (row, box, emb) VALUES (?, '[0,0,1,1]', ?)", [(r, look(k).astype("<f2").tobytes()) for r, k in enumerate(who)])
        p = people.People(st, None, d + "/people.npz")
        p.load()
        sure = p.prob(p.sim)[:, 0] > 0.75
        assert sure[who < 30].mean() > 0.95 and sure[who >= 30].mean() < 0.01
        assert (p.top[sure & (who < 30), 0] == who[sure & (who < 30)] + 1).mean() > 0.99
        r = int(np.flatnonzero(who == 45)[0])
        assert abs(int(p.cluster[r]) - int((who == 45).sum())) <= 2, "a stranger is counted"

        with st:
            p.answer(r, 7, True)                                           # a face becomes a reference of performer 7
            p.answer(int(np.flatnonzero(who == 2)[0]), 3, False)
        p.add(2000, [(0, [0, 0, 1, 1], 99, 1, look(45)), (0, [0, 0, 1, 1], 99, 1, look(3))])
        p.rebuild()
        p.group_unknown()
        p.save()
        kept, new = people.People(st, None, d + "/people.npz"), people.People(st, None)
        kept.load()
        new.load()
        for other in (kept, new):
            assert (other.top[:, :5] == p.top[:, :5]).all() and np.abs(other.sim[:, :5] - p.sim[:, :5]).max() < 1e-5

        gone = int(p.by_row[2000][0])
        p.drop([2000])                                                     # left out from now on
        assert not p.emb[gone].any() and not p.faces(2000)["faces"], "nothing remains of a face in a left-out picture"
        st.db.close()


# ------------------------------------------------------------------ saving, undo and sync with a simulated Stash
class FakeStash:
    """Items in memory. fail: number of the write that breaks; dead: nothing works any more."""

    def __init__(self, n):
        self.items = {i: {"tags": set(), "perfs": set(), "at": 1000} for i in range(1, n + 1)}
        self.fail, self.dead, self.hide = None, False, set()
        self.perf, self.marks, self.sets, self.no = {1: {"name": "Ann", "img": None}, 2: {"name": "Bea", "img": None}}, {}, {}, 100

    def _step(self):
        self._ok()
        if self.fail is not None:
            self.fail -= 1
            if self.fail < 0:
                self.fail = None
                raise StashError("Stash does not answer")
        self.no += 1
        return self.no

    def _ok(self):
        if self.dead:
            raise StashError("Stash does not answer")

    def _item(self, i):
        x = self.items[i]
        return {"kind": 0, "id": i, "path": "/m/%d.jpg" % i, "folder": "/m", "w": 6, "h": 8, "dur": 0, "created": "2026-01-01T00:00:00Z",
                "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(x["at"])), "views": 0, "tags": sorted(x["tags"]), "perfs": sorted(x["perfs"])}

    async def tags(self):
        self._ok()
        return [(1, "Bikini", [], 0), (2, "Beach", [], 0), (3, "Candid", [], 0)]

    async def performers(self):
        return [(i, p["name"], [], "", "/performer/%d/image" % i if p["img"] else "", self._used(i)) for i, p in self.perf.items()]

    def _used(self, i):
        return sum(i in x["perfs"] for x in self.items.values())

    async def with_tags(self, kind, ids):
        return {i for i, x in self.items.items() if x["tags"] & set(ids)} if kind == 0 else set()

    async def pages(self, kind, since=None):
        lst = [self._item(i) for i in sorted(self.items, key=lambda i: self.items[i]["at"]) if i not in self.hide] if kind == 0 else []
        yield len(lst), [x for x in lst if not since or x["updated"] > since.replace("+00:00", "Z")]

    async def ids(self, kind):
        return set(self.items) if kind == 0 else set()

    async def gql(self, query, values=None):                               # only the statistics ask like this: how many have a description?
        return {"findImages": {"count": sum(bool(x.get("text")) for x in self.items.values())}, "findScenes": {"count": 0}}

    async def count(self, kind):
        return len(self.items) if kind == 0 else 0

    async def by_ids(self, kind, ids):
        return [self._item(i) for i in ids]

    async def current(self, kind, ids):
        self._ok()
        return {i: (set(self.items[i]["tags"]), set(self.items[i]["perfs"]), self.items[i].get("text", "")) for i in ids if i in self.items}

    async def slow_plugins(self):
        return []

    async def change(self, changes, mode, tell=None, texts=None):
        for (_, i), t in (texts or {}).items():
            self._ok()
            self.items[i]["text"] = t
        for c in changes:
            for i in c["ids"]:                                             # one by one, so that it can break anywhere
                self._step()
                s = self.items[i]["tags" if c["field"] == "tag_ids" else "perfs"]
                (s.add if mode == "ADD" else s.discard)(c["value"])
                if tell:
                    tell(1)

    async def destroy(self, kind, i):
        self._step()
        del self.items[i]

    async def details(self, kind, texts):
        for i, t in texts.items():
            self.items[i]["text"] = t

    async def markers(self, scenes):
        return {i: [dict(m) for m in self.marks.values() if m["scene"] == i] for i in scenes}

    async def marker_add(self, scene, tag, start, end=None):
        i = self._step()
        self.marks[i] = {"id": i, "title": "", "scene": scene, "tag": tag, "name": "", "start": start, "end": end}
        return i

    async def marker_del(self, ids):
        for i in ids:
            del self.marks[i]

    async def gallery(self, gid):
        return self.sets.get(gid) and {"title": self.sets[gid]["title"], "count": len(self.sets[gid]["has"])}

    async def gallery_add(self, title, perfs=(), tags=()):
        i = self._step()
        self.sets[i] = {"title": title, "perfs": set(perfs), "tags": set(tags), "has": set()}
        return i

    async def gallery_images(self, gid, ids, add):
        self._step()
        (self.sets[gid]["has"].update if add else self.sets[gid]["has"].difference_update)(ids)

    async def gallery_del(self, gid):
        del self.sets[gid]

    async def performer(self, pid):
        return pid in self.perf and {"name": self.perf[pid]["name"], "used": self._used(pid)} or None

    async def performer_add(self, name, image=None):
        i = self._step()
        self.perf[i] = {"name": name, "img": image and base64.b64decode(image.split(",")[1])}
        return i, "/performer/%d/image" % i if image else ""

    async def performer_image(self, pid, image):
        self._step()
        self.perf[pid]["img"] = image and base64.b64decode(image.split(",")[1])
        return "/performer/%d/image" % pid if image else ""

    async def performer_picture(self, pid):
        return pid in self.perf and self.perf[pid]["img"] or None

    async def performer_del(self, pid):
        del self.perf[pid]

    def having(self, tag):
        return {i for i, x in self.items.items() if tag in x["tags"]}


def _service(folder, stash):
    s = Service(types.SimpleNamespace(db_path=folder + "/t.db", feat_path=folder + "/p.f16", model_dir=folder + "/models", data_dir=folder, stash_url="", api_key="", nudenet_db="/none"))
    s.stash = stash
    s.brain.load()
    s.people.load()
    return s


def _votes(rows, tag, yes=True):
    return [{"rows": rows, "tag": tag, "yes": yes}]


def test_saving_undo_and_sync():
    async def go(d):
        _models(d, np.random.default_rng(0))
        S = FakeStash(12)
        S.items[3]["tags"].add(1)
        s = _service(d, S)
        await s.sync()
        row = {i: s.brain.rowof[(0, i)] for i in S.items}
        some = [row[i] for i in (1, 2, 3, 4, 5)]

        await s.decide("batch", _votes(some, 1))
        assert S.having(1) == {1, 2, 3, 4, 5}
        await s.undo()
        assert S.having(1) == {3}, "undo removes only what this step has added"

        S.fail = 2                                                         # Stash breaks in the middle, then works again
        try:
            await s.decide("batch", _votes(some, 1))
            raise AssertionError("no error")
        except StashError:
            pass
        assert S.having(1) == {3} and s.store.get("half") is None and not s.store.q("SELECT 1 FROM answers"), "nothing half done"

        S.fail, change = None, S.change                                     # Stash dies in the middle and stays away

        async def dies(changes, mode, tell=None, texts=None):
            await change([dict(c, ids=c["ids"][:2]) for c in changes], mode)
            S.dead = True
            raise StashError("gone")
        S.change = dies
        try:
            await s.decide("batch", _votes(some, 1))
            raise AssertionError("no error")
        except StashError:
            pass
        assert S.having(1) == {1, 2, 3}
        S.change, S.dead = change, False
        s = _service(d, S)                                                  # even after a restart it is put right
        await s.sync()
        assert S.having(1) == {3} and s.store.get("half") is None

        await s.decide("batch", [], [{"rows": [row[7]], "keys": ["t1", "t2"]}])
        assert not S.items[7]["tags"] and not s.store.q("SELECT 1 FROM answers"), "not all of these: nothing about a single tag"

        await s.decide("solo", (), (), "", seen=[row[8]])                   # looked at, nothing ticked
        await s.decide("solo", _votes([row[9]], 2), (), "", seen=[row[9]])
        assert s.brain.solo[row[8]] and _service(d, S).brain.solo[[row[8], row[9]]].all(), "does not come back after a restart"
        await s.undo()
        assert not s.brain.solo[row[9]] and not S.having(2)

        S.items[13] = {"tags": set(), "perfs": {1}, "at": 1000}             # created in the second in which the last sync had read
        await s.sync()
        assert (0, 13) in s.brain.rowof
        del S.items[12]
        await s.sync()
        assert s.brain.gone[row[12]], "deleted in Stash"
        S.items[14] = {"tags": {3}, "perfs": {2}, "at": 500}
        S.hide = {14}                                                      # slipped through while the pages were read
        s.settings["leave_out"] = ["Candid"]
        await s.sync()
        assert s.brain.skip[s.brain.rowof[(0, 14)]] and s.people.info[2]["private"] and not s.people.info[1]["private"], "left out"
        assert s.people.has[s.brain.rowof[(0, 13)]] == {1}
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_a_deleted_scene_does_not_hide_the_others():
    async def go():
        s, asked = Stash(types.SimpleNamespace(stash_url="", api_key="")), []

        async def gql(query, v):
            asked.append(v["i"])
            if "7" in v["i"] or "20" in v["i"]:
                raise StashError("scene with id 7 not found")
            return {"findScenes": {"scenes": [{"id": i, "details": None, "tags": [], "performers": []} for i in v["i"]]}}
        s.gql = gql
        assert set(await s.current(1, list(range(1, 41)))) == set(range(1, 41)) - {7, 20}
        assert len(asked) < 30 and await s.current(1, [7]) == {}

        async def dead(query, v):
            raise StashError("Stash does not answer")
        s.gql = dead
        try:
            await s.current(1, [1, 2])
            raise AssertionError("an error of Stash was swallowed")
        except StashError:
            pass
    asyncio.run(go())


def test_deleting_one():
    async def go(folder):
        _models(folder, np.random.default_rng(0))
        stash = FakeStash(4)
        s = _service(folder, stash)
        await s.sync()
        b = s.brain
        row = {i: b.rowof[(0, i)] for i in range(1, 5)}
        saved = await s.decide("solo", _votes([row[1], row[2]], 1), seen=[row[1], row[2]])
        stash.fail = 0
        try:
            await s.delete(row[1])
            raise AssertionError("an error of Stash was swallowed")
        except StashError:
            assert 1 in stash.items and not b.gone[row[1]]
        old, asked = stash._item(1), time.time() - 1                       # a sync has read it just before
        await s.delete(row[1])
        assert set(stash.items) == {2, 3, 4} and b.gone[row[1]] and not b.gone[row[2]]
        s._save_items([old], set(), asked)
        assert b.gone[row[1]] and s.store.one("SELECT gone FROM items WHERE row=?", (row[1],))[0] == 1
        await s.delete(row[1])                                             # already gone: no error
        await s.undo(saved["action"])                                      # the copy gets its tag taken back, the deleted one stays gone
        assert not stash.having(1) and set(stash.items) == {2, 3, 4}
        b.skip[row[3]] = True
        for bad in (row[3], -1, b.n):                                      # left out, or no such row
            try:
                await s.delete(bad)
                raise AssertionError(bad)
            except ValueError:
                pass
        assert set(stash.items) == {2, 3, 4}
        await s.sync(True)
        assert b.gone[row[1]]
    with tempfile.TemporaryDirectory() as f:
        asyncio.run(go(f))


def test_created_things_and_removed_tags_can_be_undone():
    async def go(d):
        _models(d, np.random.default_rng(0))
        S = FakeStash(12)
        S.items[3]["tags"].add(1)
        s = _service(d, S)
        await s.sync()
        row = {i: s.brain.rowof[(0, i)] for i in S.items}

        def cleo():
            return dict(votes=[{"rows": [row[1], row[2]], "perf": "new", "yes": True}], make=[{"type": "performer", "name": "Cleo", "jpeg": b"face"}])
        r = await s.decide("person", **cleo())
        new = r["made"][0]["id"]
        assert S.perf[new] == {"name": "Cleo", "img": b"face"} and S.items[1]["perfs"] == {new} == S.items[2]["perfs"] and s.people.info[new]["name"] == "Cleo"
        await s.undo()
        assert new not in S.perf and not S.items[1]["perfs"] and new not in s.people.info, "the new performer is gone as well"
        r = await s.decide("person", **cleo())
        S.items[5]["perfs"].add(r["made"][0]["id"])                         # in the meantime she was used in Stash as well
        await s.undo()
        assert r["made"][0]["id"] in S.perf and not S.items[1]["perfs"], "then she stays"

        S.fail = 2                                                         # the second picture breaks: performer 101, picture 1, picture 2
        try:
            await s.decide("person", **cleo())
            raise AssertionError("no error")
        except StashError:
            pass
        assert [p["name"] for p in S.perf.values()] == ["Ann", "Bea", "Cleo"] and not S.items[1]["perfs"] and s.store.get("half") is None, "nothing half done"

        await s.decide("face", make=[{"type": "picture", "perf": 1, "jpeg": b"one"}, {"type": "picture", "perf": 2, "jpeg": b"two"}])
        S.perf[2]["img"] = b"another one"
        await s.undo()
        assert S.perf[1]["img"] is None and S.perf[2]["img"] == b"another one", "a picture the user has set since then stays"

        await s.decide("markers", make=[{"type": "marker", "scene": 5, "tag": 1, "start": 1.5, "end": 9}, {"type": "marker", "scene": 5, "tag": 2, "start": 3, "end": None}])
        assert [(m["tag"], m["start"], m["end"]) for m in S.marks.values()] == [(1, 1.5, 9), (2, 3, None)]
        next(iter(S.marks.values()))["start"] = 2.5
        await s.undo()
        assert [m["start"] for m in S.marks.values()] == [2.5], "a marker the user has moved stays"

        for touched in (False, True):
            await s.decide("sets", make=[{"type": "gallery", "title": "Set", "images": [1, 2, 3], "perfs": [1], "tags": [2]}], done={"sets": [row[1], row[2], row[3]]})
            g = next(iter(S.sets.values()))
            assert g == {"title": "Set", "perfs": {1}, "tags": {2}, "has": {1, 2, 3}} and s.done["sets"] == {row[1], row[2], row[3]} == _service(d, S).done["sets"]
            if touched:
                g["has"].add(9)
            await s.undo()
            assert (len(S.sets) == 1 and g["has"] == {9}) if touched else not S.sets, "a gallery with other pictures in it stays"
            assert not s.done["sets"] and not s.store.q("SELECT 1 FROM done")
        S.sets.clear()
        S.fail = 1                                                         # the gallery exists, the pictures do not get in
        try:
            await s.decide("sets", make=[{"type": "gallery", "title": "Set", "images": [1, 2, 3]}])
            raise AssertionError("no error")
        except StashError:
            pass
        assert not S.sets and s.store.get("half") is None

        await s.decide("check", _votes([row[3]], 1, False), drop=[{"rows": [row[3], row[4]], "tag": 1}])
        assert not S.having(1) and not s.store.q("SELECT 1 FROM item_tags"), "a wrong tag is taken away"
        await s.undo()
        assert S.having(1) == {3} and s.store.q("SELECT row FROM item_tags") == [(row[3],)], "and undo gives it back, only there"
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def _faces(s, rng, who, spread=0.7):
    """Faces for these rows: {row: number of the person}. The same person always looks similar. Returns {row: face}."""
    U = np.random.default_rng(7).standard_normal((50, 512)).astype(np.float32)
    U /= np.linalg.norm(U, axis=1, keepdims=True)
    out = {}
    for r, k in who.items():
        v = U[k] + rng.standard_normal(512).astype(np.float32) * spread / np.sqrt(512)
        out[r] = s.store.x("INSERT INTO faces (row, box, px, emb) VALUES (?, '[0.4,0.2,0.6,0.4]', ?, ?)", (r, 100 + r, (v / np.linalg.norm(v)).astype("<f2").tobytes()))
    s.people.load()
    return out


def test_people_tab():
    from PIL import Image

    async def go(d):
        rng = np.random.default_rng(0)
        _models(d, rng)
        S = FakeStash(40)
        for i in (21, 22, 23, 24):
            S.items[i]["perfs"].add(1)                                      # Ann has pictures, but none of herself
        s = _service(d, S)
        await s.sync()
        row = {i: s.brain.rowof[(0, i)] for i in S.items}
        who = {row[i]: 0 if i < 11 else 1 if i < 16 else 2 if i < 25 else 3 for i in [*range(1, 16), 21, 22, 23, 24, 30]}
        f = _faces(s, rng, who)

        t = s.persons.table()
        assert [x["n"] for x in t["list"]] == [10, 5] and t["total"] == 2, "the most frequent first, one who was seen once is not listed"
        x = s.persons.one(t["list"][0]["face"])
        assert sorted(y["row"] for y in x["list"]) == [row[i] for i in range(1, 11)] and all(y["sure"] for y in x["list"]) and x["total"] == 10

        yes = [f[row[i]] for i in range(1, 10)]
        for bad in ({"name": "ann"}, {"name": "  "}, {"name": "Cleo", "yes": []}):
            try:
                await s.persons.do_name(dict({"face": yes[0], "yes": yes}, **bad), None)
                raise AssertionError(bad)
            except ValueError:
                pass
        r = await s.persons.do_name({"face": yes[0], "yes": yes, "no": [f[row[10]]], "name": " Cleo  Smith "}, None)
        cleo = r["perf"]["id"]
        assert S.perf[cleo]["name"] == "Cleo Smith" and r["named"] == 9 and all(S.items[i]["perfs"] == {cleo} for i in range(1, 10)) and not S.items[10]["perfs"]
        s.people.rebuild()
        s.people.group_unknown()
        P, sat, no = s.people.for_performer(cleo, s.brain.n)
        assert sat.sum() == 9 and no[row[10]], "the unticked one is not suggested again"
        assert [x["n"] for x in s.persons.table()["list"]] == [5]
        f.update(_faces(s, rng, {row[35]: 0}))
        assert s.people.for_performer(cleo, s.brain.n)[0][row[35]] > 0.9 * B.FULL, "she is recognized in the next picture"

        other = s.persons.table()["list"][0]["face"]
        s.persons.hide(other, True)
        assert not s.persons.table()["list"] and [x["n"] for x in s.persons.table(hidden=True)["list"]] == [5]
        _faces(s, rng, {row[36]: 1})
        assert not s.persons.table()["list"], "not even when the same person turns up again"
        s.persons.hide(other, False)
        assert [x["n"] for x in s.persons.table()["list"]] == [6]

        x = s.persons.faceless(skip=2, n=1)
        assert x["total"] == 3 and x["ready"] == 2 and len(x["list"]) == 1 and x["list"][0]["faces"] == [], ("the last one has no picture that could show the face", x)
        x = next(x for x in s.persons.faceless()["list"] if x["id"] == 1)
        assert x["sure"] and x["scanned"] == 0 and {y["row"] for y in x["faces"]} == {row[i] for i in range(21, 25)}, x
        Image.new("RGB", (900, 1200), "gray").save(d + "/face.jpg")
        s.store.x("UPDATE items SET path=?", (d + "/face.jpg",))
        await s.persons.do_faces({"list": [{"perf": 1, "face": x["faces"][0]["face"]}]}, None)
        im = Image.open(io.BytesIO(S.perf[1]["img"]))
        assert abs(im.height / im.width - 1.5) < 0.02 and im.height <= 900, im.size
        assert not any(x["id"] == 1 for x in s.persons.faceless()["list"]), "done"
        await s.undo()
        assert S.perf[1]["img"] is None and any(x["id"] == 1 for x in s.persons.faceless()["list"])

        # saved while a sync is reading: what it brings is older than what was just saved
        real, todo = s.slow, {s._save_items: lambda: s.persons.do_name({"yes": [f[row[i]] for i in range(11, 15)], "name": "Dora"}, None),
                              s._save_perfs: lambda: s.persons.do_name({"yes": [f[row[15]]], "name": "Early"}, None)}

        async def slow(fn, *a):
            if fn in todo:
                await todo.pop(fn)()
            return await real(fn, *a)
        s.slow = slow
        await s.sync(True)
        ids = {v["name"]: i for i, v in s.people.info.items()}
        assert not todo and all(s.people.has[row[i]] == {ids["Dora"]} for i in range(11, 15)) and s.people.has[row[15]] == {ids["Early"]}, "the older data did not win"
        todo[s._save_perfs], todo[s._save_items] = s.undo, s.undo
        await s.sync(True)
        assert not todo and "Dora" not in {v["name"] for v in s.people.info.values()} and "Early" not in {v["name"] for v in s.people.info.values()}
        assert not any(s.people.has[row[i]] for i in range(11, 16)) and not s.store.q("SELECT 1 FROM item_perfs WHERE row IN (%s)" % ",".join(str(row[i]) for i in range(11, 16)))
        s.slow = real

        S.items[1]["perfs"].add(2)                                          # two names, two faces: one is Cleo's, the other one nobody we know
        await s.sync(True)
        _faces(s, rng, {row[1]: 9, row[2]: 9})
        assert s.people._explained(s.people.F).sum() == 1, "with one name for two faces, the other face is somebody unknown; with two names it is not"
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_what_performers_look_like():
    async def go(d):
        rng = np.random.default_rng(0)
        _models(d, rng)
        S = FakeStash(30)
        S.perf.update({3: {"name": "Cleo", "img": b"x"}, 4: {"name": "Dora", "img": None}, 5: {"name": "Eve", "img": b"x"}})
        for i in (1, 2, 3, 4):
            S.items[i]["perfs"].add(1)                                      # Ann: no picture, but alone in four items
        S.items[20]["perfs"].add(5)
        S.items[20]["tags"].add(3)                                          # Eve is on something private
        s = _service(d, S)
        s.settings["leave_out"] = ["Candid"]
        await s.sync()
        assert s.people.info[5]["private"]
        row = {i: s.brain.rowof[(0, i)] for i in S.items}
        f = _faces(s, rng, {row[i]: 0 if i < 5 else 1 for i in range(1, 9)})
        see = lambda: s.persons.looks([1, 2, 3, 4, 5, 99])  # noqa: E731

        x = see()
        assert set(x) == {1, 3}, "nobody without a picture, nobody private, nobody unknown"
        assert x[1]["face"] in [f[row[i]] for i in range(1, 5)] and x[1]["box"] == [0.4, 0.2, 0.6, 0.4] and x[1]["kind"] == 0, "a scanned face of hers"
        assert x[3] == {"img": "/performer/3/image"}, "nobody knows yet where the face is"
        assert s.missing_references() == s.missing_references(True) == [(3, "/performer/3/image")]
        await s.got_reference(3, np.ones(512, np.float32), [0.1, 0.2, 0.3, 0.4], None)
        assert see()[3] == {"img": "/performer/3/image", "box": [0.1, 0.2, 0.3, 0.4]} and not s.missing_references(True)
        s.store.x("UPDATE perfs SET ref_box=NULL")                          # as after the update from 0.4.0
        assert not s.missing_references() and s.missing_references(True), "only a scan looks for these, new pictures do not wait for them"
        await s.got_reference(3, None, None, None)
        assert see()[3] == {"img": "/performer/3/image"} and not s.missing_references(True), "no face in it: not asked again"

        await s.decide("face", [{"rows": [row[6]], "perf": 2, "face": f[row[6]], "yes": True}], (), "Bea")
        assert see()[2]["face"] == f[row[6]], "a confirmed face counts at once"
        s.brain.gone[row[6]] = True
        assert 2 not in see(), "a deleted picture is not shown"
        s.store.db.close()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_allow_a_blocked_tag():
    from tagreview.server import Server

    async def go(d):
        _models(d, np.random.default_rng(0))
        S = FakeStash(12)
        names = {1: ("Bikini", []), 3: ("Candid", []), 4: ("Teen", []), 5: ("Amateur", ["schoolgirl"])}

        async def tags():
            return [(i, n, al, 0) for i, (n, al) in names.items()]
        S.tags = tags
        s = _service(d, S)
        s.brain.text = types.SimpleNamespace(encode=lambda t: np.ones((len(t), 768), np.float32))
        await s.sync()
        server = Server(s)

        def line(i, x=None):
            return next(t for t in (x or s).brain.table() if t["id"] == i)

        async def refused(q):
            try:
                await server.do_tag(q, None)
            except ValueError:
                return True
        assert line(3)["never"] == "who" and line(3)["can_allow"] and not line(3)["allowed"]
        assert not line(4)["can_allow"] and not line(5)["can_allow"] and not line(1)["can_allow"]
        assert await refused({"id": 3, "on": True}) and await refused({"id": 4, "allow": True}) and await refused({"id": 5, "allow": True})
        await server.do_tag({"ids": [1, 3, 4], "on": True}, None)
        assert line(1)["on"] and not line(3)["on"] and not line(4)["on"]           # "Switch on all" skips them

        r = await server.do_tag({"id": 3, "allow": True}, None)
        assert r == {"id": 3, "on": False, "never": ""} and line(3)["allowed"]     # allowed is not switched on
        await server.do_tag({"id": 3, "on": True}, None)
        assert line(3)["on"] and s.brain.tags[3].P is not None
        await s.decide("batch", _votes([0, 1], 3))
        await s.sync()
        again = _service(d, S)
        assert line(3, again)["on"] and line(3, again)["allowed"] and again.brain.tags[3].ans[0] == 1

        await server.do_tag({"id": 3, "allow": False}, None)
        assert not line(3)["on"] and line(3)["never"] == "who" and s.settings["allowed"] == []
        assert s.store.one("SELECT COUNT(*) FROM answers WHERE tag=3")[0] == 2       # the answers stay

        await server.do_tag({"id": 3, "allow": True}, None)
        await server.do_tag({"id": 3, "on": True}, None)
        names[3] = ("Teen Candid", [])
        await s.sync()
        assert line(3)["never"] == "locked" and not line(3)["on"] and not line(3)["allowed"]
        assert s.store.one("SELECT on_ FROM tags WHERE id=3")[0] == 0 and line(1)["on"]
    with tempfile.TemporaryDirectory() as d:
        asyncio.run(go(d))


def test_words_can_be_changed():
    R = recipes.Rules
    assert not recipes.why_never("Candid", (), R(["candid"])) and recipes.why_never("Candid Asian", (), R(["candid"])) == "who"
    assert recipes.why_never("Beach", (), R((), ["beach"])) == "own" and recipes.why_never("Feetish", (), R((), ["feet*"])) == "own"
    assert not recipes.why_never("Feetish", (), R((), ["feet"]))
    everything = R([w for k in recipes.WORDS.values() for w in k])
    for w in recipes.FIXED:                                                      # no setting reaches these
        assert recipes.why_never(w.replace("*", ""), (), everything) == "locked", w
    assert recipes.why_never("18 years old", (), everything) == "locked"
    assert recipes.why_never("Candid", ["schoolgirl"], everything) == "locked" and not recipes.why_never("Candid", (), everything)
    assert recipes.clean_words([" Foo  Bar ", "foo bar", "wor*"]) == ["foo bar", "wor*"]
    for bad in ("*", "a", "a*", "", "x*y", "x" * 41):
        try:
            recipes.clean_words([bad])
        except ValueError:
            continue
        raise AssertionError(bad)


def test_words_setting():
    from tagreview.server import Server

    async def go(d):
        _models(d, np.random.default_rng(0))
        S = FakeStash(12)

        async def tags():
            return [(1, "Bikini", [], 0), (3, "Candid", [], 0), (4, "Teen", [], 0)]
        S.tags = tags
        s = _service(d, S)
        s.brain.text = types.SimpleNamespace(encode=lambda t: np.ones((len(t), 768), np.float32))
        await s.sync()
        server, T = Server(s), s.brain.tags
        await server.do_settings({"words_off": ["candid", "teen", "teens"]}, None)
        assert s.settings["words_off"] == ["candid"] and T[3].never == "" and T[4].never == "locked"
        await server.do_tag({"ids": [1, 3, 4], "on": True}, None)
        assert T[1].on and T[3].on and not T[4].on
        await s.decide("batch", _votes([0, 1], 1))
        try:
            await server.do_settings({"words_own": ["*"]}, None)
            raise AssertionError("accepted")
        except ValueError:
            assert T[1].on and s.settings["words_own"] == []
        await server.do_settings({"words_own": ["Bikini"]}, None)
        assert T[1].never == "own" and not T[1].on and T[3].on
        assert s.store.one("SELECT COUNT(*) FROM answers WHERE tag=1")[0] == 2       # the answers stay
        again = _service(d, S)
        assert again.brain.tags[1].never == "own" and again.brain.tags[3].on and not again.brain.tags[3].never
        await server.do_tag({"id": 1, "allow": True}, None)
        assert T[1].never == ""                                                     # one tag beats the word
        await server.do_settings({"words_off": []}, None)
        assert T[3].never == "who" and not T[3].on and s.settings["words_own"] == ["bikini"]
        s.describer = types.SimpleNamespace(available=lambda: False)
        assert "teen*" in s.state()["words"]["fixed"]
    with tempfile.TemporaryDirectory() as d:
        asyncio.run(go(d))


def test_genders_not_asked_about_and_not_shown():
    from tagreview.server import Server

    async def go(d):
        rng = np.random.default_rng(0)
        _models(d, rng)
        S = FakeStash(40)
        S.perf = {i: {"name": n, "img": None, "gender": g} for i, (n, g) in enumerate([("Ann", "FEMALE"), ("Bob", "MALE"), ("Tia", "TRANSGENDER_FEMALE"), ("Uma", "")], 1)}
        every = S.performers

        async def performers():
            return [(i, n, al, S.perf[i]["gender"], img, u) for i, n, al, _, img, u in await every()]
        S.performers = performers
        for i in range(1, 21):
            S.items[i]["perfs"].add((i - 1) // 5 + 1)                       # 1-5 Ann, 6-10 Bob, 11-15 Tia, 16-20 Uma
        S.items[1]["perfs"].add(2)                                          # Bob is on one of Ann's pictures
        s = _service(d, S)
        await s.sync()
        row = {i: s.brain.rowof[(0, i)] for i in S.items}
        # 21-24 Ann, 25-28 Bob, 29-32 Tia, 33-36 Uma: only recognized
        _faces(s, rng, {row[i]: (i - 1) // 5 if i < 21 else (i - 21) // 4 for i in range(2, 37)}, 0.4)
        server = Server(s)

        def cand(i):
            f = s.people.faces(row[i], 9)["faces"]
            return f and f[0]["cand"] and f[0]["cand"][0]["name"]
        assert [cand(i) for i in (21, 25, 29, 33)] == ["Ann", "Bob", "Tia", "Uma"] and s.shown() is None and await server.only({}) is None
        s.describer = types.SimpleNamespace(available=lambda: False)
        assert s.state()["genders"] == {"female": 1, "male": 1, "trans": 1, "none": 1}

        await server.do_settings({"mute": ["male", "none"]}, None)
        assert [cand(i) for i in (21, 25, 29, 33)] == ["Ann", [], "Tia", []], "their faces are gone too, nobody asks who that is"
        assert [x["name"] for x in s.people.search("", 10)] == ["Ann", "Tia"] and [x["name"] for x in s.people.search("", 10, waiting=True)] == ["Ann", "Tia"]
        assert not s.people.search("bo") and [x["name"] for x in s.people.search("bob")] == ["Bob"], "the whole name still finds him"
        face = s.people.faces(row[21], 1)["faces"][0]["face"]
        assert {x["name"] for x in s.people.more(face, 0, 20)} <= {"Ann", "Tia"}
        assert {c["name"] for c in s.persons._names(s.people.emb[0].astype(np.float32), 9, 0)} <= {"Ann", "Tia"}
        assert {x[0] for x in s.persons.unseen()} <= {1, 3}
        assert s.shown() is None and s.persons.visible(np.array(list(row.values()))).all(), "nothing is hidden by that"
        assert not s.persons.table(1)["list"], "and he does not turn up as an unknown person"

        await server.do_settings({"mute": [], "hide": ["male"]}, None)
        assert cand(25) == "Bob"
        see = await server.only({})
        assert {i for i in S.items if not see[row[i]]} == {1, *range(6, 11), *range(25, 29)}, "in Stash or recognized, also together with somebody else"
        assert not s.persons.visible(np.array([row[25]]))[0]
        s.settings["inbox_from"] = 1
        assert set(s.inbox.rows(s.shown()).tolist()) == {r for r in row.values() if see[r]}
        await s.decide("name", [{"rows": [row[25]], "perf": 2, "yes": False}], (), "not Bob")
        s._shown = None
        assert s.shown()[row[25]], "not him after all"
        s.filters.pick = lambda keys: asyncio.sleep(0, np.arange(s.brain.n) < 20)
        both = await server.only({"filter": ["x"]})
        assert both.tolist() == [bool(a and r < 20) for r, a in enumerate(s.shown())]

        await server.do_settings({"hide": ["male", "trans", "none"]}, None)
        assert s.store.get("settings")["hide"] == ["male", "none", "trans"] and s.settings["mute"] == []
        try:
            await server.do_settings({"mute": ["x"]}, None)
            raise AssertionError("must be refused")
        except ValueError:
            pass
        s.store.db.close()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_an_older_database_gets_the_new_column():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        st = Store(d + "/t.db")
        st.x("ALTER TABLE perfs DROP COLUMN ref_box")
        st.x("INSERT INTO perfs (id, name) VALUES (1, 'Ann')")
        st.db.close()
        for _ in range(2):
            st = Store(d + "/t.db")
            assert st.q("SELECT name, ref_box FROM perfs") == [("Ann", None)]
            st.db.close()


def test_check_and_inbox():
    async def go(d):
        b, st, truth = _library(d)
        st.db.close()
        S, wrong = FakeStash(N), [i for i in range(7, 700, 25) if not truth[i - 1, 0] and (i - 1) % 100]
        for i in range(1, N + 1):
            if truth[i - 1, 0] and i <= 1500 or i in wrong:
                S.items[i]["tags"].add(1)
        s = _service(d, S)
        await s.sync()
        b = s.brain
        t = s.check.table()["tags"][0]
        assert t["id"] == 1 and t["again"] > 80 and len(wrong) * 0.7 <= t["doubt"] <= len(wrong) * 1.3, (t, len(wrong))
        page = s.page({"tags": [1], "old": True, "lo": 0, "hi": 20, "sort": "doubt", "n": 500, "stacks": False})
        ids = [int(b.id[x["row"]]) for x in page["items"]]
        assert len(set(ids) & set(wrong)) > 0.7 * len(wrong) and page["items"][0]["p"][1] <= page["items"][-1]["p"][1] < 21 and not page["items"][0]["have"]
        bad, good = [i for i in ids if i in wrong], [i for i in ids if i not in wrong] + [6]
        r = await s.check.do_save({"tag": 1, "keep": [[b.rowof[(0, i)]] for i in good], "drop": [[b.rowof[(0, i)]] for i in bad]}, None)
        assert r["removed"] == len(bad) and not S.having(1) & set(bad) and set(good) <= S.having(1)
        assert not any(int(b.id[x]) in bad + good for x in b.old(1)[0]), "both are settled"
        assert not any(int(b.id[x]) in bad for x in _rows(b, [1])), "and the removed ones are not suggested again"
        await s.undo()
        assert set(bad) <= S.having(1) and {b.rowof[(0, i)] for i in bad + good} <= set(b.old(1)[0].tolist())

        # ---- the inbox
        b.created[:], b.skip[2100] = 0, True
        s.settings["inbox_from"] = 0
        assert not s.inbox.count()["new"], "right after the installation nothing is new, not everything"
        s.inbox.start()
        new = [b.rowof[(0, i)] for i in (2001, 2002, 2006, 2011, 2016, 2101)]      # 2101 is a left-out one
        b.created[new] = time.time() + 5
        b.stack[new[1]] = b.stack[new[0]]                                  # a near copy
        s.inbox.kept = (0, None, None)
        assert s.inbox.rows().tolist()[::-1] == new[:5] and s.inbox.count()["new"] == 5, "new ones only, the left-out one is not there"
        p = s.inbox.page({"n": 40})
        first = next(x for x in p["items"] if x["row"] in new[:2])
        assert p["stacks"] == 4 and len(first["more"]) == 1 and p["clear"] >= 3, p
        await s.inbox.do_save({"cards": [{"rows": [first["row"]] + first["more"], "yes": [1], "no": [2], "people": [{"perf": 1, "yes": True}]}]}, None)
        assert {2001, 2002} <= S.having(1) and S.items[2001]["perfs"] == {1} and s.inbox.count()["new"] == 3 and b.tags[2].ans[new[0]] == -1
        assert (await s.inbox.do_empty({}, None))["count"] == 3
        await s.inbox.do_empty({"go": 3}, None)
        assert s.inbox.count()["new"] == 0 and s.filters.local["=inbox"]() == {0: set(), 1: set()}
        await s.undo()
        await s.undo()
        assert s.inbox.count()["new"] == 5 and not S.having(1) & {2002}, "both can be taken back, and the number in the menu is right at once"

        asked = []
        s.scan.hurry = lambda rows=(), close=(), anyway=False: asked.append(list(rows))
        b.state[new] = 0
        s.inbox.hurry()
        assert sorted(asked[0]) == sorted(new[:5]), "what is new is looked at right away"
        s.settings["rush"] = False
        s.inbox.hurry()
        assert len(asked) == 1
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_markers():
    from tagreview import markers
    t = np.arange(10) * 4.0 + 2
    p = np.array([.1, .9, .8, .3, .9, .1, .1, .55, .1, .7])
    assert markers.runs(p, t, 40) == [[4.0, 20.0, 87, 6.0], [36.0, 40, 70, 38.0]], "a short dip is bridged, a single weak moment is no marker, changes are halfway"
    assert markers.runs(np.full(5, .9), np.arange(5.0), 5) == [[0.0, 5, 90, 0.0]] and markers.runs(np.zeros(4), np.arange(4.0), 4) == []

    async def go(d):
        HW = _models(d, np.random.default_rng(0))
        S = FakeStash(3)

        async def ids(kind, criteria=None):
            return {52} if criteria else set(S.items) if kind == 0 else {51, 52, 53}
        S.ids = ids
        S.items.update({i: {"tags": set(), "perfs": set(), "at": 1000} for i in (51, 52, 53)})
        s = Service(types.SimpleNamespace(db_path=d + "/t.db", feat_path=d + "/p.f16", model_dir=d + "/models", data_dir=d, stash_url="", api_key="", nudenet_db="/none"))
        s.stash = S
        rng, st, f = np.random.default_rng(1), s.store, 0
        st.many("INSERT INTO tags (id, name, aliases, used, on_, recipe, own) VALUES (?, ?, '', 0, 1, ?, 1)",
                [(1, "Bikini", '{"labels": ["bikini"], "text": "", "nude": []}'), (2, "Beach", '{"labels": ["beach"], "text": "", "nude": []}'), (3, "Feet", '{"labels": ["feet"], "text": "", "nude": []}')])

        def prints(show):
            X = rng.standard_normal((len(show), 1536)).astype(np.float32) * 0.01
            for k in range(3):
                X[:, 768:] += np.outer(np.where([k in x for x in show], 5.0, -5.0), HW[k])
            return X
        for r, i in enumerate((51, 52, 53)):                               # 80 s, a look every 4 s: the bikini from 20 to 60 s, the beach all the time
            show = [{1} | ({0} if 5 <= k < 15 else set()) for k in range(20)] if i != 53 else [set()] * 20
            st.x("INSERT INTO items (row, kind, id, path, folder, w, h, dur, created, views, state) VALUES (?, 1, ?, ?, '/v', 600, 400, 80, 0, 0, 1)", (r, i, "/v/%d.mp4" % i))
            a = s.feats.append(prints([show[0], show[5]]))                 # only two different frames were kept
            st.many("INSERT INTO frames VALUES (?, ?, ?)", [(a, r, 2.0), (a + 1, r, 22.0)])
            if i != 51:
                st.x("INSERT INTO samples VALUES (?, ?)", (r, json.dumps([[4.0 * k + 2, int(5 <= k < 15)] for k in range(20)])))
        st.many("INSERT INTO items (row, kind, id, folder, w, h, dur, created, views, state) VALUES (?, 0, ?, '/m', 6, 8, 0, 0, 0, 1)", [(3 + i, i + 1) for i in range(20)])
        a = s.feats.append(prints([set()] * 20))
        st.many("INSERT INTO frames VALUES (?, ?, 0)", [(a + i, 3 + i) for i in range(20)])
        s.brain.load()
        s.people.load()
        b = s.brain

        x = s.markers.scene(1)
        assert [(l["name"], [r[:2] for r in l["runs"]]) for l in x["lanes"]] == [("Bikini", [[20.0, 60.0]])] and [w["name"] for w in x["whole"]] == ["Beach"] and not x["close"], x
        assert len(x["lanes"][0]["curve"]) == 20 and x["gap"] == 4
        assert s.markers.scene(0)["lanes"][0]["runs"][0][:2] == [20.0, 80.0], "scanned by an older version: until something else is seen"
        n = await s.markers.do_next({"least": 60}, None)
        assert n["item"]["id"] == 51 and n["left"] == 1, "52 has markers already, in 53 is nothing"
        assert (await s.markers.do_next({"least": 60, "having": True, "skip": [0]}, None))["item"]["id"] == 52
        assert (await s.markers.do_next({"least": 90}, None))["item"] is None and (await s.markers.do_next({"tags": [3]}, None))["item"] is None

        def scanner(rows=(), close=(), anyway=False):                       # a close look: every second, the bikini from 19 s to 58 s
            at = [[k + .5, int(19 <= k < 58)] for k in range(80)]
            res = {"at": at, "n": 2}, prints([{1}, {0, 1}]), None
            asyncio.get_running_loop().create_task(s.closeup(close[0], res, None))
        s.scan.hurry = scanner
        x = (await s.markers.do_scene({"row": 0, "close": True}, None))["item"]
        assert x["close"] and x["lanes"][0]["runs"][0][:2] == [19.0, 58.0] and x["gap"] == 1

        await s.markers.do_save({"row": 0, "tag": True, "no": [3], "whole": [2], "add": [{"tag": 1, "start": 19, "end": 58}, {"tag": 1, "start": 61.234, "end": None}]}, None)
        assert [(m["scene"], m["tag"], m["start"], m["end"]) for m in S.marks.values()] == [(51, 1, 19, 58), (51, 1, 61.23, None)]
        assert b.tags[1].ans[0] == 1 and b.tags[2].ans[0] == 1 and b.tags[3].ans[0] == -1 and (await s.markers.do_next({}, None))["item"] is None, "done"
        await s.undo()
        assert not S.marks and b.tags[1].ans[0] == 0 and (await s.markers.do_next({}, None))["item"]["id"] == 51
        for bad in ({"tag": 1, "start": 9, "end": 5}, {"tag": 77, "start": 1, "end": 5}):
            try:
                await s.markers.do_save({"row": 0, "add": [bad]}, None)
                raise AssertionError(bad)
            except ValueError:
                pass
        assert (await s.markers.do_never({"tag": 1}, None))["no_markers"] == [{"id": 1, "name": "Bikini"}] and (await s.markers.do_next({}, None))["item"] is None
        assert (await s.markers.do_next({"tags": [1]}, None))["item"]["id"] == 51, "unless somebody asks for it"
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_neighbours_and_the_layout():
    from tagreview import layout, near
    rng = np.random.default_rng(0)
    C = near.unit(rng.standard_normal((400, 64)).astype(np.float32))
    g = rng.integers(400, size=24000)
    Z = near.unit(C[g] + 0.6 * rng.standard_normal((24000, 64)).astype(np.float32) / 8)
    nb, sim = near.neighbours(Z, 8)                                         # more than 20,000: not everything with everything
    q = rng.choice(24000, 200, replace=False)
    S = Z[q] @ Z.T
    S[np.arange(200), q] = -9
    best = near._best(S, 8)[0]
    assert np.mean([len(set(a) & set(b)) for a, b in zip(best.tolist(), nb[q].tolist())]) > 7 and (np.diff(sim, axis=1) <= 0).all() and (nb != np.arange(24000)[:, None]).all()
    X = rng.standard_normal((500, 768)).astype(np.float32)
    P = near.project(X, near.basis(X, 32))
    assert P.shape == (500, 32) and np.allclose(np.linalg.norm(P, axis=1), 1, atol=1e-3)

    pick = np.flatnonzero(g < 40)[:2000]
    Z, g = Z[pick], g[pick]
    x, y, G = layout.cells(layout.plane(Z, near.neighbours(Z)[0]))
    assert len({*zip(x.tolist(), y.tolist())}) == len(Z) and x.max() == G - 1 and G < 190, "a cell of its own for everybody"
    assert 1.2 < G / (y.max() + 1) < 2.6, "wider than high, like screens"
    M = np.stack([x, y], 1).astype(float)
    d = ((M[:, None] - M[None]) ** 2).sum(-1)
    np.fill_diagonal(d, 1e9)
    assert np.mean(g[np.argsort(d, 1)[:, :5]] == g[:, None]) > 0.9, "similar ones are neighbours"
    for n in (1, 2, 3, 5, 12):
        x, y, G = layout.cells(layout.plane(Z[:n], near.neighbours(Z[:n])[0]))
        assert len({*zip(x.tolist(), y.tolist())}) == n and G >= 1, n


async def _calm(work):
    assert await _until(lambda: not work.busy, 60)
    assert not work.now, work.now


def test_galleries_from_loose_pictures():
    from tagreview import galleries
    assert [galleries.stem(x) for x in ("Beach 04.jpg", "beach (12).jpg", "0012.jpg", "a_1.png", "portrait.jpg")] == ["beach", "beach", None, None, None]

    async def go(d):
        rng = np.random.default_rng(0)
        _models(d, rng)
        S, C = FakeStash(400), rng.standard_normal((60, 1536)).astype(np.float32)
        s = _service(d, S)
        await s.sync()
        b, st = s.brain, s.store
        # 1-30 one set, 31-60 single pictures, 61-140: two sets saved in turns, 141-148 in a gallery already and like 61, 63, 65 ...
        which = {i: 0 if i <= 30 else 1 + i % 2 if 61 <= i <= 140 else 1 if 141 <= i <= 148 else None for i in range(1, 401)}
        for i, w in which.items():
            v = C[w] if w is not None else rng.standard_normal(1536)
            f = s.feats.append((v + 0.8 * rng.standard_normal(1536))[None])
            r = b.rowof[(0, i)]
            st.x("INSERT INTO frames VALUES (?, ?, 0)", (f, r))
            st.x("UPDATE items SET state=1, path=? WHERE row=?", ("/m/%s %d.jpg" % ("Beach" if w == 0 else "x", i), r))
        b.load()
        s.people.load()
        full = set(range(141, 149))

        async def ids(kind, criteria=None):
            return set(S.items) - full - {i for g in S.sets.values() for i in g["has"]} if criteria == {"is_missing": "galleries"} else {i for g in S.sets.values() for i in g["has"]} if criteria else set(S.items) if kind == 0 else set()

        async def of(ids):
            return {i: [{"id": 77, "title": "Old one"}] for i in ids if i in full}
        S.ids, S.galleries_of = ids, of
        G = s.galleries
        await G.do_list({}, None)
        await _calm(G.work)
        t = await G.do_list({}, None)
        got = sorted(sorted(int(b.id[r]) for r in x["rows"]) for x in G.sets)
        assert got == sorted([list(range(1, 31)), [i for i in range(61, 141) if i % 2 == 0], [i for i in range(61, 141) if i % 2]]), [len(x) for x in got]
        assert t["total"] == 3 and t["pictures"] == 110 and [x["n"] for x in t["list"]] == [40, 40, 30] and len(t["list"][0]["show"]) == 5
        key = b.rowof[(0, 1)]
        x = await G.do_one({"key": key}, None)
        assert len(x["items"]) == 30 and x["title"].startswith("beach") and x["like"] is None and not x["more"], x["title"]
        x = await G.do_one({"key": b.rowof[(0, 62)]}, None)
        y = await G.do_one({"key": b.rowof[(0, 61)]}, None)
        assert sorted([x["like"] and x["like"]["title"] or "", y["like"] and y["like"]["title"] or ""]) == ["", "Old one"], "there is a gallery with pictures like that"

        for bad in ({"rows": [], "title": "x"}, {"rows": [key], "title": " "}):
            try:
                await G.do_save(dict(bad, key=key), None)
                raise AssertionError(bad)
            except ValueError:
                pass
        rows = [b.rowof[(0, i)] for i in range(1, 29)]
        r = await G.do_save({"key": key, "rows": rows, "title": "Ann  at the beach", "perfs": [1], "tags": [], "people": True}, None)
        g = next(iter(S.sets.values()))
        assert g["title"] == "Ann at the beach" and g["has"] == set(range(1, 29)) and g["perfs"] == {1} and r["pictures"] == 28 and all(S.items[i]["perfs"] == {1} for i in range(1, 29)) and not S.items[29]["perfs"]
        assert (await G.do_list({}, None))["total"] == 2
        await G.do_no({"key": b.rowof[(0, 61)]}, None)
        assert (await G.do_list({}, None))["total"] == 1
        G.begin(True)
        await _calm(G.work)
        assert len(G.open()) == 1, "nor after looking again"
        gid = next(iter(S.sets))
        r = await G.do_save({"key": b.rowof[(0, 62)], "rows": [b.rowof[(0, i)] for i in (27, 62, 64)], "gallery": gid}, None)
        assert r["pictures"] == 2 and {62, 64} <= S.sets[gid]["has"]
        await s.undo()
        assert S.sets[gid]["has"] == set(range(1, 29)), "only what this step had added"
        await s.undo()
        await s.undo()
        assert not S.sets and not S.items[1]["perfs"] and not s.done["sets"]
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_the_map():
    from tagreview import atlas

    async def go(d):
        b, st, truth = _library(d)
        st.db.close()
        S = FakeStash(N)
        s = _service(d, S)
        await s.sync()
        b, A = s.brain, s.atlas

        def read(raw):
            k = struct.unpack("<I", raw[:4])[0]
            return json.loads(raw[4:4 + k]), raw[4 + k:]
        h, _ = read(await A.do_map({}, None))
        assert h["n"] == 0
        await _calm(A.work)
        h, raw = read(await A.do_map({}, None))
        n, xy = h["n"], np.frombuffer(raw, "<u2")
        x, y = xy[:h["n"]], xy[h["n"]:]
        vis = int(((b.fc[:b.n] > 0) & ~b.skip[:b.n]).sum())
        assert n == vis == len({*zip(x.tolist(), y.tolist())}) and max(x.max(), y.max()) < h["G"] and h["missing"] == 0
        m = A.get()
        assert _service(d, S).atlas.get()["rows"].tolist() == m["rows"].tolist(), "kept on the disk"
        assert not b.skip[m["rows"]].any(), "private ones are not on it"

        # filters and colors
        head, v = read(await A.do_paint({}, None))
        assert head["n"] == n and set(v) == {atlas.PLAIN}
        S.items[6]["tags"].add(1)
        await s.sync(True)
        rows = m["rows"]
        head, v = read(await A.do_paint({"color": {"by": "tag", "id": 1}}, None))
        v = np.frombuffer(v, np.uint8)
        sure = b.tags[1].P[rows] >= 0.6 * B.FULL
        assert v[rows.tolist().index(b.rowof[(0, 6)])] == atlas.MARK and head["colors"][0] == 1 and np.mean((v >= 62) == sure) > 0.98
        head, _ = read(await A.do_paint({"tags": [1], "kind": 0}, None))
        assert abs(head["n"] - int((sure & (b.kind[rows] == 0)).sum())) <= 2
        assert read(await A.do_paint({"tags": [1], "how": "has"}, None))[0]["n"] == 1
        only = np.zeros(b.n, bool)
        only[rows[:50]] = True
        assert read(await A.do_paint({}, only))[0]["n"] == 50

        # draw around an area and tag it
        box = [[0, 0], [h["G"] / 2, 0], [h["G"] / 2, h["G"]], [0, h["G"]]]
        r = await A.do_pick({"poly": box}, None)
        left = rows[x + 0.5 < h["G"] / 2]
        assert r["n"] == len(left) and len(r["show"]) == 24 and s.filters.local["=map"]()[0] == {int(b.id[i]) for i in left if b.kind[i] == 0}
        r = await A.do_pick({"poly": [[0, 0], [h["G"], 0], [0, h["G"]]], "tags": [1]}, None)
        assert r["n"] == int((A.mask({"tags": [1]})[rows] & (x + y + 1 < h["G"])).sum()) and r["tags"][0]["id"] == 1 and r["tags"][0]["share"] == 100
        t = await A.do_tag({"tags": [2]}, None)
        assert t["count"] == t["of"] == r["n"] and not S.having(2)
        try:
            await A.do_tag({"tags": [2], "go": t["count"] + 1}, None)
            raise AssertionError("no error")
        except ValueError:
            pass
        await A.do_tag({"tags": [2], "go": t["count"]}, None)
        await s.job_task
        assert s.job["state"] == "done" and len(S.having(2)) == t["count"] and b.tags[2].new == 0, "tagged without looking: nothing to learn from"
        await s.undo()
        assert not S.having(2)

        # what is in a cell, small pictures
        k = rows.tolist().index(b.rowof[(0, 6)])
        i = (await A.do_item({"x": int(x[k]), "y": int(y[k])}, None))["item"]
        assert i["id"] == 6 and i["tags"] == [b.tags[1].name]
        assert (await A.do_item({"x": h["G"], "y": 0}, None))["item"] is None
        from PIL import Image
        f = io.BytesIO()
        Image.new("RGB", (300, 400), (200, 30, 30)).save(f, "JPEG")
        asked = []

        async def fetch(path):
            asked.append(path)
            return f.getvalue()
        S.fetch = fetch
        t = await A.do_tile({"m": "", "s": "48", "x": int(x[k]) // 8, "y": int(y[k]) // 8}, None)
        im = Image.open(io.BytesIO(t))
        assert im.size == (384, 384) and im.getpixel((x[k] % 8 * 48 + 24, y[k] % 8 * 48 + 24))[0] > 180 and "/image/6/thumbnail" in asked
        k = len(asked)
        await A.do_tile({"m": "", "s": "48", "x": int(x[0]) // 8, "y": int(y[0]) // 8}, None) and await A.do_tile({"m": "", "s": "48", "x": int(x[0]) // 8, "y": int(y[0]) // 8}, None)
        assert len(asked) - k <= 64, "kept in memory"
        row = b.rowof[(0, 6)]
        k, other = rows.tolist().index(row), next(r for r in rows.tolist() if r != row)
        spot = {"m": "", "s": "48", "x": int(x[k]) // 8, "y": int(y[k]) // 8}
        b.skip[other] = True
        await A.do_tile(spot, None)
        b.skip[other], b.skip[row] = False, True
        im = Image.open(io.BytesIO(await A.do_tile(spot, None)))
        assert im.getpixel((x[k] % 8 * 48 + 24, y[k] % 8 * 48 + 24))[0] < 60, "became private: not on the map any more"
        b.skip[row] = False

        # a map of a part, and new pictures on the old map
        r = await A.do_build({"part": True, "tags": [1]}, None)
        await _calm(A.work)
        h2, _ = read(await A.do_map({"map": r["map"]}, None))
        assert h2["n"] == r["n"] < n and h2["G"] < h["G"]
        m = A.get()
        some = np.random.default_rng(0).permutation(len(m["rows"]))
        keep, out = some[60:], some[:60]
        A._keep("", {"rows": m["rows"][keep], "x": m["x"][keep], "y": m["y"][keep], "G": m["G"], "at": m["at"]})
        assert A.settle() == 0
        m2 = A.get()
        assert sorted(m2["rows"].tolist()) == sorted(m["rows"].tolist()) and len({*zip(m2["x"].tolist(), m2["y"].tolist())}) == n
        best = np.argmax(s.near.of(m2["rows"][-60:]) @ s.near.of(m2["rows"][:-60]).T, 1)
        spot = np.stack([m2["x"], m2["y"]], 1).astype(int)
        assert np.median(np.abs(spot[-60:] - spot[best]).max(1)) <= 3, "next to the most similar one"
        A._keep("", {"rows": m["rows"][keep[:200]], "x": m["x"][keep[:200]], "y": m["y"][keep[:200]], "G": m["G"], "at": m["at"]})
        assert A.settle() == n - 200, "too many: they wait until everything is arranged anew"
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))
    y, x = np.mgrid[0:60, 0:60].reshape(2, -1)
    lab = atlas.territories(x, y, 60, [("left", np.flatnonzero(x < 20)), ("spot", np.flatnonzero((x > 40) & (y > 40) & (x < 52) & (y < 52))), ("all", np.arange(3600))], 12)
    assert [w for w, *_ in lab] == ["left", "spot"] and abs(lab[0][1] - 10) < 4 and abs(lab[1][1] - 46.5) < 2 and abs(lab[1][2] - 46.5) < 2, lab
    assert atlas.inside(np.array([1.0, 5, 9]), np.array([1.0, 5, 1]), [[0, 0], [10, 0], [10, 10]]).tolist() == [True, True, True]
    assert atlas.inside(np.array([1.0]), np.array([5.0]), [[0, 0], [10, 0], [10, 10]]).tolist() == [False]


def test_swipe():
    async def go(d):
        b, st, truth = _library(d)
        st.db.close()
        S = FakeStash(N)
        s = _service(d, S)
        s.brain.allowed.add(3)                                              # FakeStash calls it "Candid"
        await s.sync()
        b, W = s.brain, s.swipe
        r = await W.do_cards({"n": 30}, None)
        ask = [c["tag"] for c in r["cards"]]
        assert len(ask) == 30 and len({c["row"] for c in r["cards"]}) == 30 and len(set(ask[:8])) == 1 and len(set(ask)) >= 3, ("one question eight times, then another one", ask)
        r = await W.do_cards({"n": 40, "tag": 1, "level": "easy", "kind": 0}, None)
        assert all(c["p"] >= 75 and c["tag"] == 1 and c["kind"] == 0 for c in r["cards"]) and r["left"] >= 40
        a = r["cards"][:3]
        x = await W.do_save({"answers": [{"rows": [a[0]["row"]] + a[0]["more"], "tag": 1, "yes": True}, {"rows": [a[1]["row"]], "tag": 1, "yes": False}]}, None)
        await W.do_save({"answers": [{"rows": [a[2]["row"]], "tag": 1, "yes": True}]}, None)
        assert a[0]["id"] in S.having(1) and a[1]["id"] not in S.having(1) and b.tags[1].ans[a[1]["row"]] == -1 and len(x["actions"]) == 2
        again = {c["row"] for c in (await W.do_cards({"n": 60, "tag": 1, "skip": [r["cards"][5]["row"]]}, None))["cards"]}
        assert not again & {a[0]["row"], a[1]["row"], a[2]["row"], r["cards"][5]["row"]}
        await s.decide("batch", _votes([a[0]["row"]], 2))
        h = s.history()
        assert [x["src"] for x in h[:2]] == ["batch", "swipe"] and len(h[1]["ids"]) == 3 and h[1]["changed"] == len(S.having(1)) and "3 answers" in h[1]["label"]
        for i in h[1]["ids"]:
            await s.undo(i)
        assert not S.having(1) and a[0]["row"] in {c["row"] for c in (await W.do_cards({"n": 60, "tag": 1, "level": "easy", "kind": 0}, None))["cards"]}
        s.store.db.close()

        # is this Ann?
        rng = np.random.default_rng(0)
        S = FakeStash(40)
        os.mkdir(d + "/p")
        _models(d + "/p", rng)
        s = _service(d + "/p", S)
        await s.sync()
        row = {i: s.brain.rowof[(0, i)] for i in S.items}
        f = _faces(s, rng, {row[i]: 0 for i in range(1, 11)})
        s.brain.fc[:40] = 1
        await s.decide("solo", [{"rows": [row[i]], "perf": 1, "face": f[row[i]], "yes": True} for i in (1, 2, 3)])
        s.people.rebuild()
        c = (await s.swipe.do_cards({"perf": 1}, None))["cards"]
        assert {x["id"] for x in c} == set(range(4, 11)) and c[0]["name"] == "Ann" and c[0]["face"] == f[c[0]["row"]] and "img" in c[0], c
        await s.swipe.do_save({"answers": [{"rows": [c[0]["row"]], "perf": 1, "face": c[0]["face"], "yes": True}, {"rows": [c[1]["row"]], "perf": 1, "face": c[1]["face"], "yes": False}]}, None)
        assert S.items[c[0]["id"]]["perfs"] == {1} and not S.items[c[1]["id"]]["perfs"]
        assert {x["id"] for x in (await s.swipe.do_cards({"perf": 1}, None))["cards"]} == set(range(4, 11)) - {c[0]["id"], c[1]["id"]}
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_descriptions_one_by_one():
    async def go(d):
        def text(new, was="", ours=None):
            return {"text": ours or new, "new": new, "was": was, "mine": False}
        _models(d, np.random.default_rng(0))
        S = FakeStash(6)
        s = _service(d, S)
        await s.sync()
        row = {i: s.brain.rowof[(0, i)] for i in S.items}
        S.items[2]["text"] = "by the user"

        r = await s.decide("solo", _votes([row[1], row[2]], 1), seen=[row[1], row[2]], texts={row[1]: text("One cat."), row[2]: text("One cat.")})
        assert r["texts"] == [row[1]] and S.items[1]["text"] == "One cat." and S.items[2]["text"] == "by the user", "never over a text that the page has not shown"
        assert S.having(1) == {1, 2}, "the tags are saved all the same"
        await s.undo()
        assert S.items[1]["text"] == "" and S.items[2]["text"] == "by the user" and not S.having(1)

        both = "by the user\n\nOne cat."
        await s.decide("solo", (), texts={row[2]: text(both, "by the user", "One cat.")})
        assert S.items[2]["text"] == both and s.store.one("SELECT text, written FROM descs WHERE row=?", (row[2],)) == ("One cat.", 2)
        S.items[2]["text"] = "changed later"
        await s.undo()
        assert S.items[2]["text"] == "changed later", "undo leaves what somebody has changed since then"

        S.fail = 1                                                         # Stash breaks after the text and the first tag
        try:
            await s.decide("solo", _votes([row[3], row[4]], 1), texts={row[3]: text("Two cats.")})
            raise AssertionError("no error")
        except StashError:
            pass
        assert not S.having(1) and not S.items[3].get("text") and s.store.get("half") is None, "text and tags belong together"

        s.store.x("INSERT INTO descs (row, text) VALUES (?, 'not this one')", (row[5],))
        await s.decide("solo", (), seen=[row[5]], texts={row[5]: None})
        s.details_job(True)
        await s.job_task
        assert not S.items[5].get("text"), "a text the user does not want is not written later either"
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_performers_to_choose_from():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        st = Store(d + "/t.db")
        p = people.People(st, None)
        p.info = {i: {"name": n, "aliases": a, "used": u, "private": n == "Eve", "ref": ""} for i, (n, a, u) in enumerate([("Ann", [], 5), ("Bea", ["Hanna"], 9), ("Joanna", [], 1), ("Eve", [], 50)], 1)}
        p._open = time.time(), {1: 3, 3: 40, 4: 70}
        assert [x["name"] for x in p.search("", 10)] == ["Eve", "Bea", "Ann", "Joanna"], "the most used first"
        assert [(x["name"], x["open"]) for x in p.search("", 10, waiting=True)] == [("Joanna", 40), ("Ann", 3), ("Bea", 0)], "most to do first, private ones never"
        assert [x["name"] for x in p.search("ann", 10)] == ["Ann", "Bea", "Joanna"], "the beginning of a name first, aliases count too"
        assert [x["name"] for x in p.search("", 2, 1)] == ["Bea", "Ann"], "the next part of the list"
        st.db.close()


def test_statistics():
    async def go(d):
        b, st, truth = _library(d)
        st.db.close()
        S = FakeStash(N)
        S.items[9]["text"] = "a text"
        s = _service(d, S)
        b = s.brain
        sure = _rows(b, [1], lo=75)
        look = sure[:60] + _rows(b, [1], lo=0, hi=30)[:20]
        await s.decide("batch", [{"rows": [r], "tag": 1, "yes": bool(truth[r, 0])} for r in look])
        x = await s.stats.get()
        t = next(t for t in x["tags"] if t["id"] == 1)
        good = int(truth[look, 0].sum())
        assert (t["yes"], t["no"]) == (good, 80 - good) and t["open"] == t["found"] - 60 and t["found"] == len(sure), t
        assert x["right"]["tags"] == [int(truth[look[:60], 0].sum()), 60] and x["run"] <= 60
        assert x["decided"] == {"items": 80, "stacks": 80, "week": 80} and sum(n for _, n in x["days"][-2:]) == 80 and len(x["days"]) == 30
        assert x["added"] == {"tags": good, "names": 0, "texts": 0}
        lib, there = x["library"][0], int((~b.skip[:N]).sum())
        assert (lib["total"], lib["scanned"], lib["texts"]) == (there, there, 1) and good <= lib["tagged"] < lib["tagged_then"], lib
        assert sum(n for _, _, n in x["trust"]["tags"]) == 80 and x["people"] == [] == x["unknown"]
        again = await s.stats.get()
        assert again is x, "not counted twice within a minute"
        await s.undo()
        x = s.stats._all()
        assert x["decided"]["items"] == 0 and x["added"]["tags"] == 0 and not any(n for _, n in x["days"]), "taken back, so it never happened"
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


def test_every_tab_redraws_itself():
    """kit.draw(tab) only draws when that tab is open. With no name, or another one, new numbers stay invisible until the user switches tabs."""
    ui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "tag-review", "ui")
    seen = 0
    for name in sorted(os.listdir(ui)):
        with open(os.path.join(ui, name), encoding="utf-8") as fh:
            calls = re.findall(r"kit\.draw\(([^)]*)\)", fh.read())
        assert all(c == '"%s"' % name[:-3] for c in calls), (name, calls)
        seen += len(calls)
    assert seen


# ------------------------------------------------------------------ Stash's saved filters
IMAGE = {"organized": "Boolean", "tags": "HierarchicalMultiCriterionInput", "performers": "MultiCriterionInput", "galleries": "MultiCriterionInput", "rating100": "IntCriterionInput",
         "is_missing": "String", "created_at": "TimestampCriterionInput", "resolution": "ResolutionCriterionInput"}


def test_saved_filters_become_what_stash_wants():
    none, empty = {"modifier": "IS_NULL", "value": {"items": [], "excluded": []}}, {"modifier": "IS_NULL", "value": []}
    for saved, want in (
            ({"organized": {"modifier": "EQUALS", "value": "false"}, "performers": none, "galleries": none, "tags": none}, {"organized": False, "performers": empty, "galleries": empty, "tags": dict(empty, depth=0)}),
            ({"tags": {"modifier": "INCLUDES_ALL", "value": {"items": [{"id": "5", "label": "Beach"}], "excluded": [{"id": "7", "label": "Snow"}], "depth": -1}}},
             {"tags": {"modifier": "INCLUDES_ALL", "value": ["5"], "excludes": ["7"], "depth": -1}}),
            ({"is_missing": {"modifier": "EQUALS", "value": "tags"}}, {"is_missing": "tags"}),
            ({"rating100": {"modifier": "GREATER_THAN", "value": {"value": 60}}}, {"rating100": {"modifier": "GREATER_THAN", "value": 60}}),
            ({"rating100": {"modifier": "EQUALS", "value": 4}}, {"rating100": {"modifier": "EQUALS", "value": 80}}),                       # saved long ago, in stars
            ({"created_at": {"modifier": "BETWEEN", "value": {"value": "2026-01-01 10:30", "value2": "2026-02-01"}}}, {"created_at": {"modifier": "BETWEEN", "value": "2026-01-01T10:30", "value2": "2026-02-01"}}),
            ({"resolution": {"modifier": "GREATER_THAN", "value": "1080p"}}, {"resolution": {"modifier": "GREATER_THAN", "value": "FULL_HD"}})):
        assert filters.convert({"ImageFilterType": IMAGE}, "ImageFilterType", saved) == (want, []), saved
    assert filters.convert({"ImageFilterType": IMAGE}, "ImageFilterType", {"aura": {"value": "1"}, "is_missing": {"value": "tags"}}) == ({"is_missing": "tags"}, ["aura"]), "named, not hidden"


def test_filters_choose_pictures_and_scenes():
    class Answers:
        saved = [{"id": "1", "mode": "IMAGES", "name": "good", "find_filter": None, "object_filter": {"rating100": {"modifier": "GREATER_THAN", "value": {"value": 60}}}},
                 {"id": "2", "mode": "SCENES", "name": "loose", "find_filter": {"q": "x"}, "object_filter": {"organized": {"value": "false"}}},
                 {"id": "3", "mode": "SOMETHING_NEW", "name": "not for us", "find_filter": None, "object_filter": {}}]
        match = {(0, "is_missing"): {1, 2, 99}, (1, "is_missing"): {4}, (0, "rating100"): {2, 3}, (1, "organized"): {1, 4}}

        async def gql(self, query, values=None):
            if "findSavedFilters" in query:
                return {"findSavedFilters": self.saved}
            return dict({"configuration": {"ui": {}}}, **{n: {"inputFields": [{"name": f, "type": {"name": t}} for f, t in IMAGE.items()]} for n in ("ImageFilterType", "SceneFilterType")})

        async def ids(self, kind, criteria, text=None):
            assert text == ("x" if criteria == {"organized": False} else None)
            return self.match[(kind, next(iter(criteria)))]

    async def go():
        S = Answers()
        z = np.zeros(8, bool)                                              # rows 0 to 3 are pictures 1 to 4, rows 4 to 7 scenes 1 to 4
        b = types.SimpleNamespace(lock=threading.RLock(), n=8, kind=np.arange(8) // 4, id=np.arange(8) % 4 + 1, gone=z, skip=z.copy(), fc=np.array([1, 0, 1, 1, 1, 1, 1, 1]))
        f = filters.Filters(S, b)

        async def rows(*keys, age=None):
            return np.flatnonzero(await f.pick(list(keys), age)).tolist()
        assert await f.pick([]) is None and [x["key"] for x in await f.table()] == ["1", "2"]
        assert await rows("-tags") == [0, 1, 7]
        assert await rows("1") == [1, 2], "a filter for pictures leaves out the scenes"
        assert await rows("1", "2") == [1, 2, 4, 7], "one for each"
        assert await rows("-tags", "1") == [1] and await rows("-tags", "1", "2") == [1, 7], "all of them must match"
        i = f.info(["-tags"])
        assert (i["match"], i["scanned"]) == (3, 2)

        S.match[(0, "is_missing")] = {2}                                   # picture 1 has got a tag meanwhile
        assert await rows("-tags") == [0, 1, 7], "it stays until the filter is asked again"
        assert await rows("-tags", age=0) == [1, 7]
        S.saved = S.saved[1:]
        try:
            await rows("1", age=0)
            raise AssertionError("no error")
        except filters.Gone as exc:
            assert exc.key == "1"
    asyncio.run(go())


# ------------------------------------------------------------------ the color filter in Stash's own lists
def _picture(*parts, size=(96, 96), sprite=False):
    """Parts of the width as (share, color); sprite: the same picture in all 81 places."""
    from PIL import Image
    im, x = Image.new("RGB", size), 0
    for share, c in parts:
        im.paste(c, (x, 0, x + round(share * size[0]), size[1]))
        x += round(share * size[0])
    if sprite:
        big = Image.new("RGB", (size[0] * 9, size[1] * 9))
        for i in range(81):
            big.paste(im, (i % 9 * size[0], i // 9 * size[1]))
        im = big
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _much(h, color, dev=40):
    return float(colors.SHARE[h] @ colors.weights(color, dev))


RED, BLUE, GRAY, SKIN, GREEN = "#d62828", "#2358d0", "#808080", "#e0ac8b", "#2e9e44"


def test_how_much_of_a_color():
    for c in (RED, BLUE, GRAY, SKIN, GREEN, "#000000", "#ffffff"):
        h = colors.look(_picture((1, c)))
        assert _much(h, c) > 0.95, c
        others = [_much(h, o) for o in (RED, BLUE, GRAY, GREEN, "#000000", "#ffffff") if o != c]
        assert max(others) < 0.05, (c, others)
    h = colors.look(_picture((0.5, RED), (0.3, BLUE), (0.2, GRAY)))
    assert abs(_much(h, RED) - 0.5) < 0.03 and abs(_much(h, BLUE) - 0.3) < 0.03 and _much(h, GREEN) == 0
    h = colors.look(_picture((1, "#7a1717")))                              # the same red in the shade, and a pale one
    assert _much(h, RED, 40) > 0.9 > 0.1 > _much(h, RED, 5)
    many = [colors.weights(RED, d).sum() for d in range(0, 101, 10)]
    assert many == sorted(many) and many[0] < many[-1] / 10, "more deviation never finds less"
    assert _much(colors.look(_picture((1, SKIN))), RED, 55) < 0.05, "skin is not red"


def test_black_borders_do_not_count():
    wide = _picture((0.25, "#000000"), (0.5, GREEN), (0.25, "#000000"))
    assert _much(colors.look(wide), GREEN) > 0.95
    assert _much(colors.look(_picture((0.25, "#000000"), (0.5, GREEN), (0.25, "#000000"), size=(160, 90), sprite=True), True), GREEN) > 0.95
    assert _much(colors.look(_picture((1, "#000000"))), "#000000") > 0.95, "a black picture is still black"


def test_the_color_condition():
    mine = {"field": "Color", "modifier": "INCLUDES", "value": ["#D62828 \u00b125", "#2358d0", "\u226535%", "most first"]}
    other = {"field": "Camera", "modifier": "EQUALS", "value": ["x"]}
    assert colors.split({"organized": True, "custom_fields": [other, mine]}) == (
        {"organized": True, "custom_fields": [other]}, {"groups": [[(RED, 25), (BLUE, 40)]], "least": 0.35, "first": True})
    assert colors.split({"custom_fields": [mine]})[0] == {}, "nothing of it reaches Stash"
    assert colors.split({"custom_fields": [other]}) == ({"custom_fields": [other]}, None) and colors.split(None) == ({}, None)
    try:
        colors.split({"custom_fields": [dict(mine, value=["nonsense"])]})
        raise AssertionError("no error")
    except ValueError:
        pass


def test_color_filter_from_scan_to_page():
    shots = {1: ((1, RED),), 2: ((0.6, RED), (0.4, BLUE)), 3: ((1, BLUE),), 4: ((0.3, RED), (0.7, GRAY)), 5: ((1, GREEN),), 6: ((0.9, BLUE), (0.1, RED))}

    class Stash(FakeStash):
        asked = 0

        async def ordered(self, kind, criteria=None, text=None, sort=None, direction=None):
            self._ok()
            self.asked += 1
            return sorted((i for i in self.items if (criteria or {}).get("organized") is None or i % 2), reverse=direction == "DESC")

        async def ids(self, kind, criteria=None, text=None):
            return set(await self.ordered(kind, criteria)) if kind == 0 else set()

    async def go(d):
        _models(d, np.random.default_rng(0))
        st = Stash(6)
        s = _service(d, st)
        c, looked = s.colors, []

        async def ask(jobs):                                               # instead of the other process and Stash's pictures
            looked.extend(j[1] for j in jobs)
            return [(colors.FAILED, None) if j[1] == 5 and len(looked) <= 6 else (colors.GOOD, colors.look(_picture(*shots[j[1]]))) for j in jobs]
        c._ask = ask
        await s.sync()
        await c._do(c._open)
        await c.scan()
        assert sorted(looked) == [1, 2, 3, 4, 5, 6] and c.s["state"] == "ok" and c.s["done"] == c.s["total"] == 6

        async def find(*groups, least=20, first=False, page=1, size=40, **k):
            end = ["\u2265%d%%" % least] + ["most first"] * first
            f = {"kind": 0, "find": {"page": page, "per_page": size, "sort": k.pop("sort", "path"), "direction": k.pop("way", "ASC")}, "fresh": k.pop("fresh", 0),
                 "object": dict(k, custom_fields=[{"field": "Color", "modifier": "INCLUDES", "value": list(g) + end} for g in groups])}
            r = await c.do_find(f)
            return r["count"], r["ids"]
        assert await find([RED]) == (3, [1, 2, 4])
        assert await find([RED], way="DESC") == (3, [4, 2, 1]), "Stash's order stays"
        assert await find([RED], least=50) == (2, [1, 2])
        assert await find([RED, BLUE]) == (5, [1, 2, 3, 4, 6]), "one of them"
        assert await find([RED], [BLUE]) == (1, [2]), "all of them"
        assert await find([RED], least=5, first=True) == (4, [1, 2, 4, 6]) and await find([BLUE], first=True) == (3, [3, 6, 2])
        assert await find([RED], page=2, size=2) == (3, [4]) and await find([RED], page=9) == (3, []) and await find([RED], size=-1) == (3, [1, 2, 4])
        assert await find([RED], organized=True) == (1, [1]), "together with another condition"
        assert await find([GREEN]) == (0, []), "5 could not be read"

        n = st.asked
        await find([BLUE], least=70)
        assert st.asked == n, "Stash's order is kept"
        del st.items[1]
        assert (await find([RED], fresh=1))[1] == [1, 2, 4] and (await find([RED], fresh=2))[1] == [2, 4], "after deleting something it is asked again"

        looked.clear()
        st.items[7] = {"tags": set(), "perfs": set(), "at": 2000}
        shots[7] = ((1, GREEN),)
        await s.sync()
        await c.scan()
        assert looked == [7], "only what is new"
        looked.extend([0] * 9)
        await c.scan(True)
        assert looked[-1] == 5 and len(looked) == 11 and await find([GREEN], fresh=2) == (2, [5, 7]), "failed ones get another chance"

        again = colors.Colors(s)
        await again._do(again._open)
        assert (again.ok[:s.brain.n] == c.ok[:s.brain.n]).all() and (again.value({"groups": [[(RED, 40)]]}) == c.value({"groups": [[(RED, 40)]]})).all(), "the same after a restart"

        s.filters.stash = st
        s.filters.types = {"ImageFilterType": dict(IMAGE, custom_fields="CustomFieldCriterionInput")}
        s.filters.saved = lambda: _soon({"9": {"name": "red", "mode": "IMAGES", "object_filter": {"custom_fields": [{"field": "Color", "modifier": "INCLUDES", "value": [RED]}]}}})
        rows = np.flatnonzero(await s.filters.pick(["9"]))
        assert sorted(s.brain.id[rows].tolist()) == [2, 4], "saved filters work in Batch and Single too"

        st.dead = True
        try:
            await find([RED], fresh=2)
            raise AssertionError("no error")
        except StashError:
            st.dead = False
        assert (await find([RED]))[0] == 2, "an error is not kept"
        s.store.db.close()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


async def _soon(x):
    return x


def test_pictures_that_stash_cannot_give():
    """An empty thumbnail: the original. No sprite: the cover. Stash away: nobody is blamed."""
    import http.server
    gives = {"/image/1/thumbnail": _picture((1, RED)), "/image/2/thumbnail": b"", "/image/3/thumbnail": b"no picture", "/scene/1/vtt/sprite": _picture((1, BLUE), size=(16, 9), sprite=True),
             "/scene/2/vtt/sprite": b"", "/scene/2/screenshot": _picture((1, GREEN))}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            b = gives.get(self.path)
            self.send_response(404 if b is None else 200)
            self.end_headers()
            self.wfile.write(b or b"")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d" % srv.server_port
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        with open(d + "/2.png", "wb") as fh:
            fh.write(_picture((1, GRAY)))
        r = colors.analyse(url, "", [(0, 1, ""), (0, 2, d + "/2.png"), (0, 3, d + "/none.png"), (1, 1, ""), (1, 2, ""), (1, 3, "")])
    assert [x[0] for x in r] == [colors.GOOD, colors.GOOD, colors.FAILED, colors.GOOD, colors.POOR, colors.FAILED]
    assert min(_much(r[i][1], c) for i, c in ((0, RED), (1, GRAY), (3, BLUE), (4, GREEN))) > 0.95
    srv.shutdown()
    srv.server_close()
    try:
        colors.analyse(url, "", [(0, 1, "")])
        raise AssertionError("no error")
    except colors.Down:
        pass


# ------------------------------------------------------------------ the describing model, used by the page and by a scan
LLAMA = """#!%s
import http.server, json, sys
open(sys.argv[0] + ".starts", "a").write("x")
class H(http.server.BaseHTTPRequestHandler):
    def answer(self, d):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(json.dumps(d).encode())
    def do_GET(self): self.answer({})
    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.answer({"choices": [{"message": {"content": "<think>hm</think>Description: %%s tokens. One cat. It sle" %% q["max_tokens"]}}]})
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
"""


def test_describing_model_is_shared():
    if not hasattr(os, "nice"):
        return                                                             # the service runs on Linux
    import socket

    import aiohttp
    from PIL import Image

    async def go(d):
        for name in ("describe.gguf", "describe-mm.gguf"):
            open(d + "/" + name, "w").close()
        x = describe.Describer(types.SimpleNamespace(llama=d, model_dir=d, data_dir=d), None)
        assert not x.available() and not x.running()
        with open(x.exe, "w") as fh:
            fh.write(LLAMA % sys.executable)
        os.chmod(x.exe, 0o755)
        jpeg = io.BytesIO()
        Image.new("RGB", (640, 480)).save(jpeg, "JPEG")
        async with aiohttp.ClientSession() as x.http:
            assert x.available()
            await asyncio.gather(x.start(), x.start())                     # both at the same moment
            await x.start()
            assert os.path.getsize(x.exe + ".starts") == 1, "started once"
            assert os.getpriority(os.PRIO_PROCESS, x.proc.pid) == min(19, os.nice(0) + 10), "the model itself gives way to everything else"
            assert await x.ask(jpeg.getvalue(), "cat", size="short") == "%d tokens. One cat." % describe.SIZES["short"][1], "without thoughts, introduction and half sentences"
            assert describe.clean("1. A cat on 2 chairs. 2. It has 4 legs.\n3) Size: 10. 4. Red") == "A cat on 2 chairs. It has 4 legs. Size: 10.", "a list becomes a text"
            for said, left in (("A cat with the number 7. It sleeps.", None), ("One cat. No nudity is present.", "One cat."), ("A cat; there is no sexual act, and no nudity.", "A cat."),
                               ("No nudity is visible; both cats are asleep.", "Both cats are asleep."), ("Two cats. There are no people in the picture. Nudity is not present.", "Two cats."),
                               ("She wears no clothes. No clothing is visible.", None), ("No people are visible except a woman.", None), ("There are no people.", None),
                               ("One cat in a studio, with no sexual act depicted. It sleeps.", "One cat in a studio. It sleeps."), ("One cat with no sexual act, in a red hat.", None)):
                assert describe.clean(said) == (left or said), said
            x.until = time.time() + 60
            assert not x.idle(), "the page has just used it"
            x.until, x.scan = 0, True
            assert not x.idle(), "a scan needs it"
            x.scan = False
            assert x.idle()
            await x.stop()
            assert not x.running() and not x.idle()

    port = describe.PORT
    with socket.socket() as free, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        free.bind(("127.0.0.1", 0))
        describe.PORT = free.getsockname()[1]
        free.close()
        try:
            asyncio.run(go(d))
        finally:
            describe.PORT = port


def test_no_code_between_fork_and_exec():
    """preexec_fn copies the service with the locks of its threads: on 2027-01-01 the copy waited for one forever, and the service with it."""
    here = os.path.dirname(describe.__file__)
    for folder, _, names in os.walk(here):
        for name in names:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    assert "preexec_fn=" not in fh.read(), name


def test_long_saves():
    """Accept the rest: in parts, one step in the history, can be stopped and taken back. Descriptions: only into empty fields."""
    async def go(d):
        _models(d, np.random.default_rng(0))
        S = FakeStash(250)
        s = _service(d, S)
        await s.sync()
        rows = [s.brain.rowof[(0, i)] for i in S.items]
        S.items[7]["tags"].add(1)

        s.start_job("rest", 250, lambda job: s.accept(job, [1, 2], None, rows, "Bikini + Beach"))
        try:
            s.start_job("rest", 1, None)
            raise AssertionError("two at once")
        except ValueError:
            pass
        await s.job_task
        assert s.job["state"] == "done" and s.job["done"] == 250 and s.job["changed"] == 499 and len(S.having(1) & S.having(2)) == 250, s.job
        assert [h["label"] for h in s.history()] == ["Bikini + Beach: accepted 250 without looking"], "one step"
        assert all(not n for (n,) in s.store.q("SELECT rep FROM answers")), "nothing to learn from"
        await s.undo()
        assert S.having(1) == {7} and not S.having(2) and not s.store.q("SELECT 1 FROM answers")

        slow = s.decide

        async def stops(*a, **k):                                           # the user presses stop during the first part
            s.job["stop"] = True
            return await slow(*a, **k)
        s.decide = stops
        s.start_job("rest", 250, lambda job: s.accept(job, [2], None, rows, "Beach"))
        await s.job_task
        assert s.job["state"] == "stopped" and len(S.having(2)) == 100
        s.decide = slow
        await s.undo()
        assert not S.having(2)

        S.fail = 130                                                        # Stash breaks in the second part: the first one stays, and can be undone
        s.start_job("rest", 250, lambda job: s.accept(job, [2], None, rows, "Beach"))
        await s.job_task
        assert s.job["state"] == "error" and len(S.having(2)) == 100, (s.job, len(S.having(2)))
        await s.undo()
        assert not S.having(2) and S.having(1) == {7}

        s.store.many("INSERT INTO descs (row, text) VALUES (?, ?)", [(r, "text %d" % r) for r in rows[:150]])
        S.items[3]["text"] = "written by the user"
        s.details_job(True)
        await s.job_task
        assert s.job["changed"] == 149 and S.items[3]["text"] == "written by the user" and S.items[4]["text"] == "text %d" % rows[3], s.job
        S.items[5]["text"] = "changed by the user"
        s.details_job(False)
        await s.job_task
        assert S.items[5]["text"] == "changed by the user" and S.items[4]["text"] == "" and s.store.one("SELECT COUNT(*) FROM descs WHERE written=0")[0] == 148
        s.store.db.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        asyncio.run(go(d))


# ------------------------------------------------------------------ scan rules with a simulated scanner and clock
class Clock:
    off = 0

    def time(self):
        return time.time() + self.off


CLOCK = Clock()


class FakeStore(dict):
    def put(self, k, v):
        self[k] = v

    def q(self, *a):
        return []


class FakeBrain:
    both = staticmethod(B.Brain.both)

    def __init__(self, n):
        self.lock, self.n = threading.RLock(), n
        self.gone, self.skip, self.tagged = np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool)
        self.skip[3] = True
        self.kind, self.state, self.folder, self.folders = (np.arange(n) % 5 == 0).astype(int), np.zeros(n, int), np.zeros(n, int), {"/m": 0}
        self.created, self.views, self.id = np.arange(n, dtype=float), np.arange(n) % 7, np.arange(n)


class FakeFilters:
    """One filter, "even": every second item. asked: how often Stash was asked."""

    def __init__(self, n):
        self.n, self.asked, self.sets = n, 0, {"even": {"name": "Even ones"}}

    async def pick(self, keys, age=None):
        if not keys:
            return None
        if keys != ["even"]:
            raise filters.Gone(keys[0])
        self.asked += 1
        return np.arange(self.n) % 2 == 0


class FakeService:
    def __init__(self, n):
        self.filters = FakeFilters(n)
        self.brain, self.store, self.viewer = FakeBrain(n), FakeStore(), scan.Viewer(5)
        self.settings, self.cfg = {"faces": False}, types.SimpleNamespace(data_dir=tempfile.gettempdir())
        self.describer = types.SimpleNamespace(available=lambda: False, running=lambda: False, asked=0)
        self.funscript = types.SimpleNamespace(wants=False)
        self.close = []
        self.people = types.SimpleNamespace(rebuild=lambda: None)
        self.order, self.bad, self.missing, self.known = [], [], [], []

    def missing_references(self, boxes=False):
        return [(i, "/p%d" % i) for i in self.missing]

    async def got_reference(self, pid, emb, box, err):
        self.missing.remove(pid)
        self.known.append(pid)

    async def looked(self, row, res):
        self.brain.state[row] = 1
        self.order.append(row)

    async def failed(self, row, err):
        self.brain.state[row] = 2
        self.bad.append(row)

    async def scan_flush(self, phase):
        pass

    async def closeup(self, row, res, err):
        self.close.append((row, err))


class FakeEngine:
    """5 ms per item. Dies when one of the POISON rows is in work, or always if DEAD names its device."""
    name, room = "look", 12
    POISON, DEAD, stops = set(), "", 0

    def __init__(self, svc, o):
        self.o, self.device, self.jobs, self.up, self.refs = o, None, {}, False, []

    def cost(self, row):
        return 1

    async def start(self):
        if not self.up:
            self.up, self.jobs, self.device = True, {}, "cpu" if self.o["device"] == "cpu" else "gpu:0"

    async def submit(self, row):
        self.jobs[row] = 1

    async def reference(self, pid, img):
        self.refs.append(pid)

    async def next(self):
        await asyncio.sleep(0.005)
        if self.refs:
            return None, None, (self.refs.pop(0), "face", [0, 0, 1, 1])
        if self.device in FakeEngine.DEAD.split() or FakeEngine.POISON & self.jobs.keys():
            self.up = False
            raise asyncio.IncompleteReadError(b"", 8)
        row = next(iter(self.jobs))
        del self.jobs[row]
        return row, None, ("result",)

    async def stop(self):
        FakeEngine.stops += self.up
        self.up = False


async def _until(f, sec=10):
    end = time.time() + sec
    while time.time() < end:
        if f():
            return True
        await asyncio.sleep(0.01)
    return False


def _hm(sec):
    return datetime.datetime.fromtimestamp(CLOCK.time() + sec).strftime("%H:%M")


async def _run(n, opts, svc=None, wait=True):
    s = svc or FakeService(n)
    c = scan.Scan(s)
    await c.start(dict({"idle": False}, **opts))
    if wait:
        assert await _until(lambda: c.s["state"] in ("done", "error")), c.s
    return s, c


def _with_fakes(coro):
    old = scan.time, scan.LookEngine
    scan.time, scan.LookEngine = CLOCK, FakeEngine
    try:
        asyncio.run(coro())
    finally:
        scan.time, scan.LookEngine = old
        FakeEngine.POISON, FakeEngine.DEAD, CLOCK.off = set(), "", 0


def test_amount_and_order():
    async def go():
        s, c = await _run(60, {"limit": 20})
        assert s.order[:3] == [59, 58, 57] and len(s.order) == 20
        await _run(60, {"what": "scenes"}, s)
        assert all(s.brain.kind[r] == 1 for r in s.order[20:]) and len(s.order) > 20
        await _run(60, {}, s)
        assert sorted(s.order) == [r for r in range(60) if r != 3], "everything once, the left-out one never"
    _with_fakes(go)


def test_a_scan_makes_room_for_funscripts():
    async def go():
        s = FakeService(60)
        s.funscript.wants = True
        _, c = await _run(60, {}, s, wait=False)
        assert await _until(lambda: c.s["state"] == "paused") and c.s["why"] == "funscript" and not s.order
        c.hurry([7])                                                  # new imports still do not wait
        assert await _until(lambda: s.order == [7])
        CLOCK.off += 10
        assert await _until(lambda: not c.engine.up), "the scanner gives the graphics card back"
        s.funscript.wants = False
        assert await _until(lambda: c.s["state"] == "done") and len(s.order) == 59
    _with_fakes(go)


def test_only_what_matches_a_filter():
    async def go():
        s, c = await _run(60, {"filter": ["even"], "limit": 0})
        assert sorted(s.order) == list(range(0, 60, 2)) and s.filters.asked == 1 and c.status()["only"] == ["Even ones"]
        s, c = await _run(60, {"filter": ["deleted"]})
        assert c.s["state"] == "error" and "no longer exists" in c.s["why"] and not s.order, "a filter that is gone does not mean everything"
    _with_fakes(go)


def test_pauses_while_somebody_is_viewing():
    async def go():
        s, c = await _run(2000, {"idle": True}, wait=False)
        assert await _until(lambda: len(s.order) > 20)
        s.viewer.seen()
        assert await _until(lambda: c.s["state"] == "paused" and c.s["why"] == "viewer")
        n = len(s.order)
        CLOCK.off += 4 * 60
        await asyncio.sleep(1.2)
        assert len(s.order) == n
        CLOCK.off += 70
        assert await _until(lambda: len(s.order) > n), "goes on after 5 minutes without a viewer"
        await c.stop()
        assert c.s["state"] == "stopped" and not s.store["scan"]["active"]
    _with_fakes(go)


def test_times():
    async def go():
        s, c = await _run(5000, {"until": _hm(3600)}, wait=False)
        assert await _until(lambda: len(s.order) > 10)
        CLOCK.off += 3700
        assert await _until(lambda: c.s["state"] == "done") and c.s["why"] == "time" and len(s.order) < 5000

        s, c = await _run(5000, {"from": _hm(-1800), "until": _hm(1800), "daily": True}, wait=False)
        assert await _until(lambda: len(s.order) > 10), "inside today's window: starts at once"
        CLOCK.off += 1900
        assert await _until(lambda: c.s["state"] == "paused")
        assert 22 * 3600 < c.s["begin"] - CLOCK.time() < 24 * 3600, "next start is tomorrow"
        n = len(s.order)
        CLOCK.off += 23 * 3600 + 1800
        assert await _until(lambda: len(s.order) > n)
        await c.stop()
    _with_fakes(go)


def test_crashes():
    async def go():
        FakeEngine.POISON = {30, 12}
        s, c = await _run(40, {})
        assert sorted(s.bad) == [12, 30] and len(s.order) == 37 and c.s["failed"] == 2, "only the bad files are skipped"
        assert c.opts["device"] == "auto", "the graphics card is not blamed for them"
        FakeEngine.POISON, FakeEngine.DEAD = set(), "gpu:0"
        s, c = await _run(30, {})
        assert c.s["state"] == "done" and not s.bad and len(s.order) == 29, "dying card: the processor takes over"
        FakeEngine.DEAD = "gpu:0 cpu"
        s, c = await _run(30, {})
        assert c.s["state"] == "error" and not s.bad, "nothing works: a message, no file is blamed"
    _with_fakes(go)


def test_urgent_ones_do_not_wait():
    async def go():
        s = FakeService(60)
        c = scan.Scan(s)
        c.hurry([5, 7], [10])
        assert await _until(lambda: len(s.order) == 2 and s.close) and s.close == [(10, None)] and s.order == [5, 7] and c.s["state"] == "idle", "without a scan"
        assert c.quick == {"total": 2, "done": 2, "failed": 0}
        await c.start({"idle": False})                                      # the errand still stays ready for more close looks: the scan does not wait for that
        assert await _until(lambda: c.s["state"] == "done", 5) and sorted(s.order) == [r for r in range(60) if r != 3], "everything once"

        s, c = await _run(400, {"idle": True}, wait=False)
        assert await _until(lambda: len(s.order) > 20)
        s.viewer.seen()
        assert await _until(lambda: c.s["state"] == "paused")
        n = len(s.order)
        c.hurry([5, 7], [10])
        assert await _until(lambda: len(s.order) == n + 2 and s.close) and s.order[n:] == [5, 7] and c.s["state"] == "paused", "a paused scan lets them through, and only them"
        await asyncio.sleep(0.3)
        assert len(s.order) == n + 2
        CLOCK.off += 400
        FakeEngine.POISON = {9, 1}
        c.hurry([9, 11])
        assert await _until(lambda: c.s["state"] in ("done", "error"), 30), c.s
        assert sorted(s.order) == [r for r in range(400) if r not in (1, 3, 9)] and sorted(s.bad) == [1, 9], "everything once, only the bad files are skipped"
        assert c.s["done"] + c.s["failed"] == c.s["total"] and c.quick["failed"] == 1, (c.s, c.quick)

        FakeEngine.POISON = set()
        s = FakeService(60)
        c = scan.Scan(s)

        async def tidy(phase, asked=[]):                                    # with a large library this takes a while
            if not c.engine.up and not asked:
                asked.append(1)
                c.hurry([], [12])                                           # somebody opens a scene in just this moment
        s.scan_flush = tidy
        c.hurry([5])
        assert await _until(lambda: s.close == [(12, None)], 3), "what comes in while the scanner is put away is not forgotten"

        FakeEngine.DEAD = "gpu:0 cpu"
        s = FakeService(60)
        c = scan.Scan(s)
        c.hurry([5], [6])
        assert await _until(lambda: c.errand.done()) and not c.rush and not c.close and s.close and s.close[0][1], "nothing works: given up with a message, not tried for ever"
    _with_fakes(go)


def test_new_profile_pictures_do_not_wait_for_the_end_of_a_scan():
    async def go():
        s = FakeService(400)
        s.settings["faces"] = True
        s, c = await _run(400, {"idle": True}, s, wait=False)
        assert await _until(lambda: len(s.order) > 20)
        s.missing = [7, 8]
        c.hurry(anyway=True)
        assert await _until(lambda: s.known == [7, 8]) and c.s["state"] == "running" and s.people.dirty, "in between, by the scanner that is running"
        s.viewer.seen()
        assert await _until(lambda: c.s["state"] == "paused")
        n, s.missing = len(s.order), [9]
        c.hurry(anyway=True)
        assert await _until(lambda: s.known == [7, 8, 9]), "also while the scan is paused"
        await asyncio.sleep(0.2)
        assert len(s.order) == n and c.s["state"] == "paused", "and nothing else"
        CLOCK.off += 400
        assert await _until(lambda: c.s["state"] == "done", 30) and sorted(s.order) == [r for r in range(400) if r != 3]

        c.hurry([], [10])
        assert await _until(lambda: s.close == [(10, None)]) and not c.errand.done()
        s.missing = [11]
        c.hurry(anyway=True)
        assert await _until(lambda: s.known[-1] == 11, 3), "while the scanner waits for the next close look"
        FakeEngine.stops, CLOCK.off = 0, CLOCK.off + 400
        assert await _until(lambda: c.errand.done()) and FakeEngine.stops == 1 and not c.refs
    _with_fakes(go)


def test_resume_after_restart():
    async def go():
        s, c = await _run(400, {"limit": 100}, wait=False)
        assert await _until(lambda: len(s.order) >= 45)
        c.task.cancel()
        await asyncio.sleep(0.05)
        c = scan.Scan(s)
        await c.resume()
        assert await _until(lambda: c.s["state"] == "done")
        assert 100 <= len(s.order) <= 120, len(s.order)
    _with_fakes(go)


def test_bad_options():
    for bad in ({"order": "x"}, {"daily": True}, {"look": False}, {"from": "25:99"}, {"what": "all"}):
        try:
            scan.check(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


# ------------------------------------------------------------------ who may use the port
def test_only_with_a_stash_login():
    import aiohttp
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from tagreview.server import Server
    from tagreview.stash import Stash

    async def go():
        login, used = [True], []

        async def graphql(req):
            ok = not login[0] or req.cookies.get("session") == "good" or req.headers.get("ApiKey") == "key"
            return web.json_response({"data": {}}) if ok else web.Response(status=401)

        async def nothing():
            pass

        async def fast(fn, *a):
            return fn(*a)
        fake = web.Application()
        fake.router.add_post("/graphql", graphql)
        up = TestServer(fake)
        await up.start_server()
        stash = Stash(types.SimpleNamespace(stash_url=str(up.make_url("/")).rstrip("/"), api_key="key"))
        await stash.open()
        svc = types.SimpleNamespace(stash=stash, start=nothing, stop=nothing, fast=fast, state=lambda: used.append(1) or {},
                                    brain=types.SimpleNamespace(ready=True), viewer=types.SimpleNamespace(seen=lambda: used.append(1)), inbox=types.SimpleNamespace(count=lambda: None))

        def forget():
            stash._auth.clear()
            stash._open = (0.0, None)

        async with TestClient(TestServer(Server(svc).app()), cookie_jar=aiohttp.DummyCookieJar()) as c:
            async def check(status, method, name, **head):
                head = {k.replace("_", "-"): v for k, v in head.items()}
                used.clear()
                async with c.request(method, "/api/" + name, headers=head, data=b"{}" if method == "POST" else None) as r:
                    assert r.status == status, (r.status, status, method, name, head)
                    assert bool(used) == (status == 200), "nothing is done for a refused request"
                    return r.headers.get("Access-Control-Allow-Origin")

            good, js, page, evil = "session=good", "application/json", "http://%s:9999" % c.host, "http://evil.example"
            await check(401, "GET", "state")
            await check(401, "GET", "state", Cookie="session=bad")
            await check(401, "GET", "state", ApiKey="bad")
            await check(401, "POST", "seen", Content_Type=js)
            await check(200, "GET", "state", Cookie=good)
            await check(200, "GET", "state", ApiKey="key")
            await check(200, "POST", "seen", Cookie=good, Content_Type=js)

            assert await check(200, "GET", "state", Cookie=good, Origin=page) == page, "the page in Stash, on another port"
            for origin in (evil, "null"):                                  # another website in a browser that is logged in
                assert await check(403, "GET", "state", Cookie=good, Origin=origin) is None
                await check(403, "POST", "seen", Cookie=good, Content_Type=js, Origin=origin)
            await check(415, "POST", "seen", Cookie=good, Content_Type="text/plain")
            await check(405, "GET", "seen", Cookie=good)

            await check(200, "GET", "state", Cookie=good, X_Forwarded_For="8.8.8.8")
            login[0] = False                                               # Stash without a login: open at home, closed to the internet
            forget()
            await check(200, "GET", "state")
            await check(200, "GET", "state", X_Forwarded_For="192.168.1.7, 100.64.0.9, fe80::1%eth0")
            for a in ("8.8.8.8", "192.168.1.7, 8.8.8.8", "2001:4860:4860::8888", "::ffff:8.8.8.8", "unknown"):
                await check(403, "GET", "state", X_Forwarded_For=a)
            login[0] = True
            forget()
            await check(401, "GET", "state")

            await up.close()                                               # Stash is gone: nobody gets in
            forget()
            await check(401, "GET", "state")
            await check(401, "GET", "state", Cookie=good)
        await stash.close()
    asyncio.run(go())


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            t0 = time.time()
            fn()
            print("ok  %-58s %.1f s" % (name, time.time() - t0))
