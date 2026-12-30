"""Tests for Tag Review: what is never suggested, AND / "not all of these", learning, saved filters, descriptions, statistics, scan rules,
who may use the port. No Stash, no models needed.

Needs numpy, Pillow, aiohttp, onnxruntime and tokenizers. Run from the repo root:
    python -m pytest tests/test_tag_review.py -q      or      python tests/test_tag_review.py
"""

import asyncio
import datetime
import json
import os
import sys
import tempfile
import threading
import time
import types

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "tag-review", "service"))

from tagreview import brain as B  # noqa: E402
from tagreview import describe, feats, filters, learn, people, recipes, scan  # noqa: E402
from tagreview.service import Service  # noqa: E402
from tagreview.stash import StashError  # noqa: E402
from tagreview.store import Store  # noqa: E402


# ------------------------------------------------------------------ what is never suggested
def test_never_suggested():
    for name in ("Teen", "18 years old", "Asian", "Latina", "Ebony", "Girlfriend", "Wife", "Mom", "MILF", "4K", "Candid"):
        assert recipes.why_never(name), name
    for name in ("Bikini", "Beach", "Short Hair", "Doggy Style", "Blowjob", "Red Dress"):
        assert not recipes.why_never(name), name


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
        return [(1, "Ann", [], "", "", 0), (2, "Bea", [], "", "", 0)]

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
                self._ok()
                if self.fail is not None:
                    self.fail -= 1
                    if self.fail < 0:
                        self.fail = None
                        raise StashError("Stash does not answer")
                s = self.items[i]["tags" if c["field"] == "tag_ids" else "perfs"]
                (s.add if mode == "ADD" else s.discard)(c["value"])
                if tell:
                    tell(1)

    async def details(self, kind, texts):
        for i, t in texts.items():
            self.items[i]["text"] = t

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
    import io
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
        self.describer = types.SimpleNamespace(available=lambda: False, running=lambda: False)
        self.people = types.SimpleNamespace(rebuild=lambda: None)
        self.order, self.bad = [], []

    def missing_references(self):
        return []

    async def looked(self, row, res):
        self.brain.state[row] = 1
        self.order.append(row)

    async def failed(self, row, err):
        self.brain.state[row] = 2
        self.bad.append(row)

    async def scan_flush(self, phase):
        pass


class FakeEngine:
    """5 ms per item. Dies when one of the POISON rows is in work, or always if DEAD names its device."""
    name, room = "look", 12
    POISON, DEAD, stops = set(), "", 0

    def __init__(self, svc, o):
        self.o, self.device, self.jobs, self.up = o, None, {}, False

    def cost(self, row):
        return 1

    async def start(self):
        if not self.up:
            self.up, self.jobs, self.device = True, {}, "cpu" if self.o["device"] == "cpu" else "gpu:0"

    async def submit(self, row):
        self.jobs[row] = 1

    async def next(self):
        await asyncio.sleep(0.005)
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
                                    brain=types.SimpleNamespace(ready=True), viewer=types.SimpleNamespace(seen=lambda: used.append(1)))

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
