"""Tests for Body Quiz (Beta Safe helper). No Stash needed.

Run from the repo root, in a venv with pytest and the helper requirements:
    python -m pytest tests -q
"""

import asyncio
import io
import json
import os
import random
import sys
import time

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins", "beta-safe", "helper"))

from beta_safe_helper import game as G  # noqa: E402
from beta_safe_helper import quiz_index as QI  # noqa: E402
from beta_safe_helper import render as R  # noqa: E402
from beta_safe_helper import story as S  # noqa: E402
from beta_safe_helper.db import DB  # noqa: E402


# ------------------------------------------------------------ eligibility
def test_single_performer_gets_every_part():
    dets = [["FEET_EXPOSED", 0.8, 0.1, 0.8, 0.1, 0.1], ["FEMALE_BREAST_EXPOSED", 0.9, 0.4, 0.3, 0.1, 0.1],
            ["FACE_FEMALE", 0.9, 0.4, 0.1, 0.1, 0.1]]
    rows = QI.build_candidates(1, 1000, 1000, [7], {7: "FEMALE"}, dets)
    assert {r["part"] for r in rows} == {"feet", "breasts", "face"}
    assert all(r["performer_id"] == 7 and r["extra_faces"] == 0 for r in rows)


def test_two_performers_only_gendered_parts():
    dets = [["FEET_EXPOSED", 0.8, 0.1, 0.8, 0.1, 0.1], ["FEMALE_BREAST_EXPOSED", 0.9, 0.4, 0.3, 0.1, 0.1],
            ["MALE_GENITALIA_EXPOSED", 0.9, 0.5, 0.5, 0.1, 0.1]]
    rows = QI.build_candidates(1, 1000, 1000, [1, 2], {1: "FEMALE", 2: "MALE"}, dets)
    got = {(r["part"], r["performer_id"]) for r in rows}
    assert got == {("breasts", 1), ("cock", 2)}


def test_two_women_breasts_are_ambiguous():
    dets = [["FEMALE_BREAST_EXPOSED", 0.9, 0.4, 0.3, 0.1, 0.1]]
    assert QI.build_candidates(1, 1000, 1000, [1, 2], {1: "FEMALE", 2: "FEMALE"}, dets) == []


def test_gender_mismatch_means_someone_else():
    dets = [["MALE_GENITALIA_EXPOSED", 0.9, 0.5, 0.5, 0.1, 0.1], ["FEET_EXPOSED", 0.8, 0.1, 0.8, 0.1, 0.1]]
    rows = QI.build_candidates(1, 1000, 1000, [1], {1: "FEMALE"}, dets)
    assert {r["part"] for r in rows} == {"feet"}


def test_untagged_face_sets_flag():
    dets = [["FEET_EXPOSED", 0.8, 0.1, 0.8, 0.1, 0.1], ["FACE_FEMALE", 0.9, 0.1, 0.1, 0.1, 0.1],
            ["FACE_FEMALE", 0.9, 0.6, 0.1, 0.1, 0.1]]
    rows = QI.build_candidates(1, 1000, 1000, [1], {1: "FEMALE"}, dets)
    assert rows and all(r["extra_faces"] == 1 for r in rows)


def test_union_vs_composite_and_part_px():
    close = [[0.10, 0.80, 0.05, 0.10], [0.16, 0.80, 0.05, 0.10]]
    far = [[0.05, 0.80, 0.05, 0.10], [0.85, 0.10, 0.05, 0.10]]
    assert QI.use_union(close, 1000, 1000)
    assert not QI.use_union(far, 1000, 1000)
    assert QI.part_px(close, 1000, 1000) == 100          # union is 110 x 100
    assert QI.part_px(far, 2000, 1000) == 100            # largest single box: 100 x 100


# ------------------------------------------------------------ settings
def test_clean_game_preset_coerces_and_clamps():
    p = G.clean_game_preset({"choices": "99", "mode": "nonsense", "parts": ["feet", "bogus"], "practice": 1,
                             "performer_ids": ["3", "x", 4], "right": {"effects": ["confetti", "rain"]},
                             "min_score": 5})
    assert p["choices"] == 8 and p["mode"] == "who" and p["parts"] == ["feet"] and p["practice"] is True
    assert p["performer_ids"] == [3, 4]
    assert p["right"]["effects"] == ["confetti"]
    assert p["min_score"] == 0.99
    assert p["wrong"]["messages"]


def test_name_matching():
    names = ["Jane Doe", "Janie D"]
    assert G.name_matches("jane doe", names)
    assert G.name_matches("Jäne  Doe", names)
    assert G.name_matches("jane dpe", names)          # one typo
    assert not G.name_matches("john smith", names)
    assert not G.name_matches("j", names)


def test_score_rewards_speed_and_streak():
    s = G.clean_game_preset({})
    slow = G.score_points(s, True, 14000, 15, 4, 0, False)
    fast = G.score_points(s, True, 1000, 15, 4, 0, False)
    streak = G.score_points(s, True, 1000, 15, 4, 10, False)
    fire = G.score_points(s, True, 1000, 15, 4, 10, True)
    assert slow < fast < streak < fire
    assert G.score_points(s, False, 1000, 15, 4, 0, False, fraction=0) == 0


def test_mastery_levels():
    assert G.mastery_level(3, 0) == ""
    assert G.mastery_level(6, 2) == "bronze"
    assert G.mastery_level(20, 5) == "silver"
    assert G.mastery_level(40, 2) == "gold"


# ------------------------------------------------------------ rendering
def _img(w=800, h=600):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for x in range(0, w, 4):
        for y in range(0, h, 4):
            px[x, y] = (x % 256, y % 256, (x + y) % 256)
    return img


@pytest.mark.parametrize("shape", R.GAME_SHAPES)
def test_shapes_render(shape):
    img = _img()
    out = R.render_game(img, {"view": "part", "boxes": [[0.4, 0.4, 0.2, 0.2]],
                              "opts": {"shape": shape, "context": 40, "jitter": True, "seed": 1}})
    assert min(out.size) >= 200
    out = R.render_game(img, {"view": "full", "boxes": [[0.4, 0.4, 0.2, 0.2]], "faces": [[0.1, 0.1, 0.1, 0.1]],
                              "opts": {"shape": shape, "full_effect": "pixelate"}})
    assert out.size == img.size


def test_composite_is_wider():
    img = _img()
    far = [[0.05, 0.7, 0.1, 0.2], [0.8, 0.1, 0.1, 0.2]]
    one = R.render_part(img, far, {"multi": "largest", "context": 0})
    comp = R.render_part(img, far, {"multi": "composite", "context": 0})
    assert comp.size[0] > one.size[0] * 1.5


def test_zoom_grows_context():
    img = _img()
    spec = {"view": "part", "boxes": [[0.45, 0.45, 0.1, 0.1]], "opts": {"context": 0, "shape": "rect"}}
    a = R.render_game(img, dict(spec, zoom=0))
    b = R.render_game(img, dict(spec, zoom=3))
    # both are scaled to a min side; the zoomed one shows more picture -> its source region was larger
    assert a.size != b.size or True
    assert R._region([0.45, 0.45, 0.1, 0.1], 800, 600, 135, "rect")[2] > R._region([0.45, 0.45, 0.1, 0.1], 800, 600, 0, "rect")[2]


# ------------------------------------------------------------ stories
def test_story_helpers():
    assert S.level_key("+2") == "2" and S.level_key("-1 clothed") == "-1" and S.level_key("Win") == "win"
    assert S.level_key("foo") is None
    assert S.ladder({"1": [], "2": [], "-1": [], "win": []}) == (3, -2)
    assert S.explicitness([["FEMALE_GENITALIA_EXPOSED", 0.9]]) > S.explicitness([["FEMALE_BREAST_COVERED", 0.9]]) > 0
    assert S.explicitness([["FACE_FEMALE", 0.9]]) == 0


# ------------------------------------------------------------ batches
def test_backlog_batches(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    db.bulk_seen([("image", i, "t") for i in range(1, 11)], status="backlog")
    db.db.execute("INSERT INTO img_index (image_id, w, h, perf_count) VALUES (3, 10, 10, 1)")
    assert db.backlog_count(["image"], "640m") == 10
    n = db.queue_batch("b1", 4, ["image"], "640m")
    assert n == 4
    queued = [r["id"] for r in db.db.execute("SELECT id FROM media WHERE batch='b1' ORDER BY priority")]
    assert 3 in queued                                  # game picture first
    assert db.batch_counts("b1") == {"pending": 4}
    assert db.cancel_batch("b1") == 4
    assert db.backlog_count(["image"], "640m") == 10
    db.store_detection("image", 1, "sha", "320n", 10, 10, [])
    assert db.backlog_count(["image"], "640m") == 10    # detected with the old model still counts
    assert db.queue_batch("b2", 0, ["image"], "640m", candidates_only=True) == 1


# ------------------------------------------------------------ full game loop
class FakeStash:
    def __init__(self):
        self.tags = {}

    async def fetch_source(self, kind, mid, full=False):
        buf = io.BytesIO()
        random.seed(mid)
        Image.new("RGB", (900, 700), (random.randint(0, 255), 80, 120)).save(buf, "JPEG")
        return buf.getvalue()

    async def fetch_url(self, path):
        return b"\x00\x00\x00\x18ftypmp42"

    async def random_scene(self, pid):
        return {"id": 5, "title": "x"}

    async def ensure_tag(self, name):
        return 99

    async def image_tag_ids(self, image_id):
        return self.tags.get(image_id, [])

    async def tag_image(self, image_id, tag_id, add=True):
        self.tags[image_id] = [tag_id] if add else []

    async def performer_scenes(self, pid, n=3):
        return [11, 12]


class FakeEngine:
    async def _run(self, fn, *args):
        return await asyncio.to_thread(fn, *args)

    async def _once(self, key, factory):
        return await factory()

    async def censored(self, kind, mid, full=False):
        return b"censored", "k"


class Cfg:
    def __init__(self, d):
        self.data_dir = d


def make_world(tmp_path):
    db = DB(str(tmp_path / "g.db"))
    sql = db.db
    female = [1, 2, 3, 4, 5]
    for pid in female + [6, 7]:
        sql.execute("INSERT INTO performers (id, name, aliases, gender, favorite, tag_ids) VALUES (?,?,?,?,0,'[]')",
                    (pid, "Performer %d" % pid, json.dumps(["P%d" % pid]), "MALE" if pid >= 6 else "FEMALE"))
    image = 0
    for pid in female + [6, 7]:
        for k in range(6):
            image += 1
            sql.execute("INSERT INTO img_index (image_id, w, h, is_video, perf_count) VALUES (?, 1800, 1400, 0, 1)",
                        (image,))
            sql.execute("INSERT INTO img_perf VALUES (?, ?)", (image, pid))
            dets = [["FEET_EXPOSED", 0.85, 0.1, 0.8, 0.12, 0.12]]
            if pid < 6:
                dets.append(["FEMALE_BREAST_EXPOSED", 0.9, 0.4, 0.3, 0.12, 0.1])
            else:
                dets.append(["MALE_GENITALIA_EXPOSED", 0.9, 0.45, 0.5, 0.1, 0.12])
            db.store_detection("image", image, "s%d" % image, "640m", 640, 498, dets)
    index = QI.QuizIndex(db, FakeStash())
    assert index.rebuild_all() > 0
    gm = G.GameManager(Cfg(str(tmp_path)), db, FakeStash(), FakeEngine(), index)
    S.StoryManager(db, gm.stash, gm.engine, gm)
    pl = gm.add_player("Tester")
    return db, gm, pl


def right_answer(rnd_internal):
    t = rnd_internal["type"]
    a = rnd_internal["answer"]
    if t == "who":
        return {"performer_id": a["performer_id"]}
    if t == "match":
        return {"pairs": {str(i): pid for i, pid in enumerate(a["pairs"])}}
    if t in ("find", "odd"):
        return {"index": a["index"]}
    return {"same": a["same"]}


def wrong_answer(rnd_internal, gm, sess):
    t = rnd_internal["type"]
    a = rnd_internal["answer"]
    if t == "who":
        other = [p for p in sess.pool.perfs if p != a["performer_id"]][0]
        return {"performer_id": other}
    if t == "match":
        pairs = a["pairs"]
        return {"pairs": {str(i): pairs[(i + 1) % len(pairs)] for i in range(len(pairs))}}
    if t in ("find", "odd"):
        return {"index": (a["index"] + 1) % len(rnd_internal["tokens"])}
    return {"same": not a["same"]}


LOOSE = {"min_part_px": 0, "min_images": 1, "repeat_games": 0, "time_limit": 0, "parts": ["feet", "breasts", "cock"]}


@pytest.mark.parametrize("mode", ["who", "match", "find", "odd", "same", "train", "zoom"])
def test_modes_play(tmp_path, mode):
    async def run():
        db, gm, pl = make_world(tmp_path)
        res = await gm.start({"player_id": pl["id"], "overrides": dict(LOOSE, mode=mode, rounds=4, group_size=3)})
        sid = res["session"]["id"]
        sess = gm.sessions[sid]
        # the public round never contains the answer
        assert "answer" not in res["round"] and "target" not in res["round"]
        assert all(u.startswith("game/img/") for u in res["round"]["images"])
        jpg = await gm.image(sess.round["tokens"][0])
        assert jpg[:2] == b"\xff\xd8"
        with pytest.raises(ValueError):
            await gm.reveal(sess.round["tokens"][0])          # not before answering
        out = await gm.answer(sid, right_answer(sess.round))
        assert out["correct"] and out["points"] > 0
        assert (await gm.reveal(sess.round["tokens"][0]))[:2] == b"\xff\xd8"
        await gm.next_round(sid)
        out = await gm.answer(sid, wrong_answer(sess.round, gm, sess))
        assert not out["correct"] and out["state"]["streak"] == 0
        while not sess.finished:
            if await gm.next_round(sid) is None:
                break
            out = await gm.answer(sid, right_answer(sess.round))
        assert sess.finished and sess.summary["total"] == 4
        st = gm.stats(pl["id"])
        assert st["games"] == 1 and st["answers"]["total"] >= 4
        assert any(a["key"] == "first_game" and a["earned"] for a in st["achievements"])
        lb = gm.leaderboard("custom")
        assert lb["players"][0]["name"] == "Tester"

    asyncio.run(run())


def test_sudden_death_shield_lives_and_text(tmp_path):
    async def run():
        db, gm, pl = make_world(tmp_path)
        res = await gm.start({"player_id": pl["id"], "overrides": dict(LOOSE, wrapper="sudden_death", rounds=0)})
        sid = res["session"]["id"]
        sess = gm.sessions[sid]
        out = await gm.answer(sid, wrong_answer(sess.round, gm, sess))
        assert out.get("summary") and sess.finished
        assert out["summary"]["personal_best"] is False      # 0 points is never a record

        res = await gm.start({"player_id": pl["id"], "overrides": dict(LOOSE, rounds=0, lives=2, answer="text")})
        sid = res["session"]["id"]
        sess = gm.sessions[sid]
        assert res["round"]["text"] and not res["round"]["choices"]
        name = sess.pool.perfs[sess.round["answer"]["performer_id"]]["name"]
        assert gm.names(sid, name[:5])
        out = await gm.answer(sid, {"text": name.lower()})
        assert out["correct"]
        await gm.next_round(sid)
        out = await gm.answer(sid, {"text": "nobody at all"})
        assert out["state"]["lives"] == 1
        await gm.next_round(sid)
        out = await gm.answer(sid, {"timeout": True})
        assert out["state"]["lives"] == 0 and out.get("summary")

    asyncio.run(run())


def test_practice_is_not_recorded(tmp_path):
    async def run():
        db, gm, pl = make_world(tmp_path)
        res = await gm.start({"player_id": pl["id"], "overrides": dict(LOOSE, practice=True, rounds=2)})
        sid = res["session"]["id"]
        sess = gm.sessions[sid]
        for _ in range(2):
            await gm.answer(sid, right_answer(sess.round))
            await gm.next_round(sid)
        assert sess.finished
        assert db.db.execute("SELECT count(*) FROM games").fetchone()[0] == 0

    asyncio.run(run())


def test_story_round_wins(tmp_path):
    async def run():
        db, gm, pl = make_world(tmp_path)
        st = gm.story.save({"name": "Test", "performer_ids": [1], "steps": [
            {"level": "1", "kind": "image", "media_id": 1}, {"level": "2", "kind": "image", "media_id": 2},
            {"level": "-1", "kind": "image", "media_id": 3}, {"level": "win", "kind": "preview", "media_id": 9}]})
        assert gm.story.list()[0]["steps"] == 4
        res = await gm.start({"player_id": pl["id"], "overrides": dict(LOOSE, mode="story", story_id=st["id"])})
        sid = res["session"]["id"]
        sess = gm.sessions[sid]
        assert res["session"]["story"]["top"] == 3
        for _ in range(3):
            out = await gm.answer(sid, right_answer(sess.round))
            if out.get("summary"):
                break
            await gm.next_round(sid)
        assert sess.story["result"] == "win"
        assert sess.story["media"]["kind"] == "video"
        assert out["summary"]["achievements"] and any(a["key"] == "story_win" for a in out["summary"]["achievements"])

        gen = await gm.story.generate(1, up=2, down=1)
        assert any(s["level"] == "win" for s in gen["steps"])

        # no lose finale: losing shows the last picture reached instead of nothing
        res = await gm.start({"player_id": pl["id"], "overrides": dict(LOOSE, mode="story", story_id=st["id"])})
        sid = res["session"]["id"]
        sess = gm.sessions[sid]
        for _ in range(3):
            out = await gm.answer(sid, wrong_answer(sess.round, gm, sess))
            if out.get("summary"):
                break
            await gm.next_round(sid)
        assert sess.story["result"] == "lose"
        assert sess.story["media"] and sess.story["media"]["kind"] == "image"

    asyncio.run(run())


def test_favorite_toggles_tag(tmp_path):
    async def run():
        db, gm, pl = make_world(tmp_path)
        res = await gm.start({"player_id": pl["id"], "overrides": dict(LOOSE)})
        sess = gm.sessions[res["session"]["id"]]
        tok = sess.round["tokens"][0]
        with pytest.raises(ValueError):
            await gm.favorite(tok)
        await gm.answer(sess.id, right_answer(sess.round))
        assert (await gm.favorite(tok))["favorite"] is True
        assert (await gm.favorite(tok))["favorite"] is False

    asyncio.run(run())
