"""Body Quiz: game presets, players, sessions, rounds, scoring and stats.

The browser never learns which image or performer is behind a picture before
it answered: pictures are served under random per-round tokens and answers are
checked here.
"""

import asyncio
import collections
import json
import logging
import math
import os
import random
import re
import time
import unicodedata
import uuid

from . import presets as P
from . import worker
from .stash import StashError

log = logging.getLogger("beta-safe")

MODES = {
    "who": "Who's this?",
    "match": "Match-up",
    "find": "Find theirs",
    "train": "Training",
    "zoom": "Zoom-out",
    "odd": "Odd one out",
    "same": "Same or not?",
    "story": "Strip round",
}
WRAPPERS = ["none", "time_attack", "sudden_death"]
EFFECTS_RIGHT = ["confetti", "spray", "balloons", "fireworks", "hearts", "sparkles", "emoji", "stickers"]
EFFECTS_WRONG = ["rain", "glass", "shake", "deflate", "wilt", "thumbs", "stickers"]
STICKER_SETS = ("right", "wrong", "both", "censor")   # censor: Beta Safe "Sticker" effect
MILESTONES = (5, 10, 25, 50, 100)

FEEDBACK = {
    "right": {
        "message": True,
        "messages": ["Correct!", "Nailed it!", "You know them well", "Spot on!", "Yes!"],
        "reveal": "original",          # original | censored | none
        "performer": True,
        "clip": False,
        "sound": True,
        "effects": ["confetti", "spray", "balloons", "hearts", "sparkles", "stickers"],
        "intensity": 60,
        "milestones_only": False,
    },
    "wrong": {
        "message": True,
        "messages": ["Wrong!", "Nope.", "Not even close", "Try again", "Ouch"],
        "reveal": "censored",
        "performer": True,
        "clip": False,
        "sound": True,
        "effects": ["rain", "shake", "deflate", "thumbs"],
        "intensity": 50,
        "milestones_only": False,
        "train": True,                  # wrong answers come back sooner in training
    },
}

GAME_DEFAULTS = {
    "name": "Preset",
    "mode": "who",
    "wrapper": "none",
    "practice": False,
    "rounds": 10,                 # 0 = endless (ends by lives, time or sudden death)
    # pool
    "parts": ["feet", "breasts", "ass", "pussy", "cock", "armpits"],
    "covered": False,
    "performer_ids": [],
    "performer_tag_ids": [],
    "image_tag_ids": [],
    "exclude_tag_ids": [],
    "favorites_only": False,
    "genders": [],
    "max_performers": 2,
    "strict_faces": True,
    "min_img_px": 0,
    "min_part_px": 100,
    "min_score": 0.45,
    "min_rating": 0,
    "min_images": 3,
    "repeat_games": 3,
    "pick": "performer",          # performer (each performer equally) | image
    # display
    "view": "part",               # part | full
    "context": 40,
    "shape": "rect",
    "feather": 30,
    "full_effect": "blur",
    "full_strength": 80,
    "multi": "auto",              # auto | union | composite | largest
    "mirror": True,
    "jitter": True,
    "show_performer_img": True,
    # difficulty
    "answer": "choice",           # choice | text
    "autocomplete": True,
    "choices": 4,
    "distractors": "gender",      # random | gender | similar
    "hints": True,
    "group_size": 4,
    # timer
    "time_limit": 15,
    "speed_bonus": True,
    "auto_next": 3,
    "total_time": 60,
    "zoom_step": 3,
    # streak options
    "on_fire": True,
    "shield": False,
    "ladder": False,
    "lives": 0,
    "life_back": 15,
    "comeback": True,
    "milestones": True,
    # strip round
    "story_id": 0,
    "story_question": "who",
    "story_pool": "story",        # story (only the story performer's parts) | pool
    "story_up": 1,
    "story_down": 1,
    "story_shrink": 10,           # % less time per level above 0
    "story_max_questions": 0,
    "story_sound": False,
    # feedback
    "right": FEEDBACK["right"],
    "wrong": FEEDBACK["wrong"],
}

ENUMS = {
    "mode": list(MODES), "wrapper": WRAPPERS, "pick": ["performer", "image"], "view": ["part", "full"],
    "shape": ["tight", "rect", "rounded", "ellipse", "circle", "soft", "heart", "star", "keyhole"],
    "full_effect": ["blur", "pixelate", "black"], "multi": ["auto", "union", "composite", "largest"],
    "answer": ["choice", "text"], "distractors": ["random", "gender", "similar"],
    "story_question": ["who", "find", "odd", "same"], "story_pool": ["story", "pool"],
}
RANGES = {
    "rounds": (0, 500), "max_performers": (1, 10), "min_img_px": (0, 20000), "min_part_px": (0, 5000),
    "min_score": (0.3, 0.99), "min_rating": (0, 100), "min_images": (1, 1000), "repeat_games": (0, 100),
    "context": (0, 300), "feather": (0, 100), "full_strength": (1, 100), "choices": (2, 8),
    "group_size": (2, 6), "time_limit": (0, 600), "auto_next": (0, 60), "total_time": (10, 3600),
    "zoom_step": (1, 30), "lives": (0, 20), "life_back": (1, 100), "story_id": (0, 10 ** 9),
    "story_up": (1, 5), "story_down": (1, 5), "story_shrink": (0, 50), "story_max_questions": (0, 1000),
}

DEFAULT_GAME_PRESETS = {
    "classic": {"name": "Classic: who's this?"},
    "spotlight": {"name": "Spotlight (full picture)", "view": "full", "shape": "soft", "context": 20},
    "hard-text": {"name": "Hard: type the name", "answer": "text", "context": 15, "shape": "tight",
                  "time_limit": 20, "distractors": "similar"},
    "match": {"name": "Match-up", "mode": "match", "group_size": 4, "time_limit": 40, "rounds": 8},
    "find": {"name": "Find theirs", "mode": "find", "group_size": 4},
    "train": {"name": "Training", "mode": "train", "time_limit": 0, "practice": True, "rounds": 25,
              "right": {"reveal": "original", "effects": ["sparkles"]}},
    "zoom": {"name": "Zoom-out", "mode": "zoom", "context": 0, "time_limit": 30, "shape": "tight"},
    "odd": {"name": "Odd one out", "mode": "odd"},
    "same": {"name": "Same or not?", "mode": "same", "time_limit": 6, "rounds": 20, "auto_next": 1},
    "attack": {"name": "Time attack 60 s", "wrapper": "time_attack", "rounds": 0, "time_limit": 0,
               "total_time": 60, "auto_next": 0, "right": {"reveal": "none", "message": False},
               "wrong": {"reveal": "none"}},
    "death": {"name": "Sudden death", "wrapper": "sudden_death", "rounds": 0, "shield": True},
    "marathon": {"name": "Marathon (3 lives)", "rounds": 0, "lives": 3, "ladder": True},
}


def clean_game_preset(data):
    """Merge onto the defaults and coerce every value to the default's type."""
    data = data if isinstance(data, dict) else {}
    out = {}
    for key, default in GAME_DEFAULTS.items():
        value = data.get(key, default)
        if key in ("right", "wrong"):
            out[key] = _clean_feedback(key, value)
            continue
        try:
            if isinstance(default, bool):
                value = bool(value)
            elif isinstance(default, int):
                value = int(float(value))
            elif isinstance(default, float):
                value = float(value)
            elif isinstance(default, list):
                value = [v for v in (value if isinstance(value, list) else [])
                         if isinstance(v, (str, int)) and not isinstance(v, bool)]
                if key in ("performer_ids", "performer_tag_ids", "image_tag_ids", "exclude_tag_ids"):
                    value = [int(v) for v in value if str(v).isdigit()]
                elif key == "parts":
                    value = [v for v in value if v in P.PARTS]
                elif key == "genders":
                    value = [str(v) for v in value][:10]
            else:
                value = str(value)[:120]
        except (TypeError, ValueError):
            value = default
        if key in ENUMS and value not in ENUMS[key]:
            value = default
        if key in RANGES:
            lo, hi = RANGES[key]
            value = max(lo, min(hi, value))
        out[key] = value
    if not out["parts"]:
        out["parts"] = list(GAME_DEFAULTS["parts"])
    out["name"] = out["name"].strip() or "Preset"
    return out


def _clean_feedback(which, value):
    base = FEEDBACK[which]
    value = value if isinstance(value, dict) else {}
    out = {}
    allowed = EFFECTS_RIGHT if which == "right" else EFFECTS_WRONG
    for key, default in base.items():
        v = value.get(key, default)
        if isinstance(default, bool):
            v = bool(v)
        elif isinstance(default, int):
            try:
                v = max(0, min(100, int(float(v))))
            except (TypeError, ValueError):
                v = default
        elif key == "messages":
            v = [str(x)[:80] for x in (v if isinstance(v, list) else []) if str(x).strip()][:30] or list(default)
        elif key == "effects":
            v = [x for x in (v if isinstance(v, list) else []) if x in allowed]
        elif key == "reveal":
            v = v if v in ("original", "censored", "none") else default
        out[key] = v
    return out


# ------------------------------------------------------------------ helpers
def norm_name(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def lev(a, b, cap=3):
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def name_matches(text, names):
    """Tolerant free-text check: case, accents, spaces, small typos."""
    t = norm_name(text)
    if len(t) < 2:
        return False
    for n in names:
        n = norm_name(n)
        if not n:
            continue
        if t == n:
            return True
        allowed = 0 if len(n) < 5 else (1 if len(n) < 10 else 2)
        if allowed and lev(t, n, allowed) <= allowed:
            return True
    return False


def score_points(s, ok, ms, limit_s, choices, streak, on_fire, zoom=0, hints=0, fraction=1.0):
    """Points for one answer (0 when wrong)."""
    if not ok and fraction <= 0:
        return 0
    diff = 1.6 if s["answer"] == "text" and s["mode"] in ("who", "zoom", "train", "story") \
        else max(0.6, math.log2(max(2, choices)) / 2.0)
    if s["view"] == "part":
        diff *= 1 + max(0, 60 - s["context"]) / 200.0
    speed = 1.0
    if s["speed_bonus"] and limit_s:
        speed += 0.5 * max(0.0, 1.0 - ms / (limit_s * 1000.0))
    mult = 1 + min(streak, 20) * 0.05
    if on_fire:
        mult *= 2
    pts = 100 * diff * speed * mult * max(0.3, 1 - 0.15 * zoom) * (0.7 ** hints) * fraction
    return int(round(pts))


LEITNER = [0, 3600, 86400, 3 * 86400, 7 * 86400, 21 * 86400]


def mastery_level(correct, wrong):
    total = correct + wrong
    acc = correct / total if total else 0
    if correct >= 30 and acc >= 0.9:
        return "gold"
    if correct >= 15 and acc >= 0.75:
        return "silver"
    if correct >= 5 and acc >= 0.6:
        return "bronze"
    return ""


def level_of(xp):
    return int(math.sqrt(max(0, xp) / 100.0)) + 1


ACHIEVEMENTS = [
    ("first_game", "First game", "Finish a game", lambda st: st["games"] >= 1),
    ("games_10", "Regular", "Finish 10 games", lambda st: st["games"] >= 10),
    ("games_100", "Addict", "Finish 100 games", lambda st: st["games"] >= 100),
    ("correct_100", "Connoisseur", "100 right answers", lambda st: st["correct"] >= 100),
    ("correct_1000", "Expert", "1000 right answers", lambda st: st["correct"] >= 1000),
    ("streak_10", "On a roll", "10 in a row", lambda st: st["best_streak"] >= 10),
    ("streak_25", "Unstoppable", "25 in a row", lambda st: st["best_streak"] >= 25),
    ("streak_50", "Legend", "50 in a row", lambda st: st["best_streak"] >= 50),
    ("perfect", "Perfect game", "A game of 10+ questions without a mistake", lambda st: st["perfect"] >= 1),
    ("feet_100", "Foot fetishist", "100 feet right", lambda st: st["parts"].get("feet", 0) >= 100),
    ("breasts_100", "Breast expert", "100 breasts right", lambda st: st["parts"].get("breasts", 0) >= 100),
    ("ass_100", "Ass man", "100 asses right", lambda st: st["parts"].get("ass", 0) >= 100),
    ("pussy_100", "Pussy patrol", "100 pussies right", lambda st: st["parts"].get("pussy", 0) >= 100),
    ("cock_100", "Cock connoisseur", "100 cocks right", lambda st: st["parts"].get("cock", 0) >= 100),
    ("armpits_100", "Pit stop", "100 armpits right", lambda st: st["parts"].get("armpits", 0) >= 100),
    ("gold_1", "Gold", "Gold mastery for one performer and part", lambda st: st["golds"] >= 1),
    ("gold_10", "Treasure", "Gold mastery 10 times", lambda st: st["golds"] >= 10),
    ("all_modes", "All-rounder", "Finish a game in every mode",
     lambda st: all(m in st["modes"] for m in ("who", "match", "find", "train", "zoom", "odd", "same"))),
    ("attack_20", "Speed run", "20 right in one time attack", lambda st: st["attack_best"] >= 20),
    ("death_15", "Survivor", "15 right in sudden death", lambda st: st["death_best"] >= 15),
    ("fast_10", "Speed demon", "10 answers under 2 s in one game", lambda st: st["fast_best"] >= 10),
    ("story_win", "Stripped", "Win a strip round", lambda st: st["story_wins"] >= 1),
    ("night_owl", "Night owl", "Finish a game between 2 and 5 am", lambda st: st["night"]),
]


# --------------------------------------------------------------------- pool
class Pool:
    """The candidate pictures a game may use, from the preset's filters."""

    def __init__(self, sql, s, player_id=None):
        self.sql = sql
        self.s = s
        where = []
        params = []
        parts = s["parts"]
        where.append("c.part IN (%s)" % ",".join("?" * len(parts)))
        params += parts
        if not s["covered"]:
            where.append("c.covered=0")
        where.append("c.n_perf <= ?")
        params.append(s["max_performers"])
        if s["strict_faces"]:
            where.append("c.extra_faces=0")
        where.append("c.score >= ?")
        params.append(s["min_score"])
        if s["min_part_px"]:
            where.append("c.part_px >= ?")
            params.append(s["min_part_px"])
        where.append("i.is_video=0")
        if s["min_img_px"]:
            where.append("min(i.w, i.h) >= ?")
            params.append(s["min_img_px"])
        if s["min_rating"]:
            where.append("i.rating >= ?")
            params.append(s["min_rating"])
        if s["genders"]:
            where.append("p.gender IN (%s)" % ",".join("?" * len(s["genders"])))
            params += s["genders"]
        if s["favorites_only"]:
            where.append("p.favorite=1")
        ids = list(s["performer_ids"])
        if s["performer_tag_ids"]:
            want = set(s["performer_tag_ids"])
            tagged = [r["id"] for r in sql.execute("SELECT id, tag_ids FROM performers")
                      if want & set(json.loads(r["tag_ids"] or "[]"))]
            ids = [i for i in ids if i in tagged] if ids else tagged
            if not ids:
                ids = [-1]
        if ids:
            where.append("c.performer_id IN (%s)" % ",".join(str(int(i)) for i in ids))
        if s["image_tag_ids"]:
            where.append("EXISTS (SELECT 1 FROM img_tag t WHERE t.image_id=c.image_id AND t.tag_id IN (%s))"
                         % ",".join(str(int(t)) for t in s["image_tag_ids"]))
        if s["exclude_tag_ids"]:
            where.append("NOT EXISTS (SELECT 1 FROM img_tag t WHERE t.image_id=c.image_id AND t.tag_id IN (%s))"
                         % ",".join(str(int(t)) for t in s["exclude_tag_ids"]))
        if player_id and s["repeat_games"]:
            where.append("c.image_id NOT IN (SELECT a.image_id FROM answers a WHERE a.game_id IN "
                         "(SELECT id FROM games WHERE player_id=? ORDER BY started DESC LIMIT ?))")
            params += [player_id, s["repeat_games"]]
        self.base = ("FROM candidates c JOIN img_index i ON i.image_id=c.image_id "
                     "JOIN performers p ON p.id=c.performer_id WHERE " + " AND ".join(where))
        self.params = params
        self.used = set()
        self.perfs = {}
        self.perf_parts = collections.defaultdict(dict)

    def load(self):
        """Eligible performers (enough pictures) and their pictures per part."""
        rows = self.sql.execute(
            "SELECT c.performer_id pid, c.part part, count(DISTINCT c.image_id) n %s GROUP BY c.performer_id, c.part"
            % self.base, self.params).fetchall()
        totals = collections.Counter()
        for r in rows:
            totals[r["pid"]] += r["n"]
            self.perf_parts[r["pid"]][r["part"]] = r["n"]
        keep = [pid for pid, n in totals.items() if n >= self.s["min_images"]]
        self.perf_parts = {pid: self.perf_parts[pid] for pid in keep}
        self.perfs = load_performers(self.sql, keep)
        return self

    def pick(self, pid=None, part=None, exclude_pids=(), n=1, pids=None):
        out = self._pick(pid, part, exclude_pids, n, pids, avoid_used=True)
        if len(out) < n and self.used:
            # every picture was shown already in this game: allow repeats rather than ending
            seen = {r["image_id"] for r in out}
            for r in self._pick(pid, part, exclude_pids, n, pids, avoid_used=False):
                if r["image_id"] not in seen and len(out) < n:
                    out.append(r)
                    seen.add(r["image_id"])
        return out

    def _pick(self, pid, part, exclude_pids, n, pids, avoid_used):
        cond, params = [], list(self.params)
        if pid is not None:
            cond.append("c.performer_id=?")
            params.append(pid)
        else:
            allowed = [p for p in (pids if pids is not None else self.perfs) if p not in set(exclude_pids)]
            if not allowed:
                return []
            cond.append("c.performer_id IN (%s)" % ",".join(str(int(p)) for p in allowed))
        if part:
            cond.append("c.part=?")
            params.append(part)
        if self.used and avoid_used:
            cond.append("c.image_id NOT IN (%s)" % ",".join(str(int(i)) for i in self.used))
        sql = "SELECT c.* %s%s ORDER BY random() LIMIT ?" % (self.base, "".join(" AND " + c for c in cond))
        params.append(n * 3)
        out, seen = [], set()
        for r in self.sql.execute(sql, params):
            if r["image_id"] in seen:
                continue
            seen.add(r["image_id"])
            out.append(dict(r))
            if len(out) >= n:
                break
        return out

    def random_performer(self, exclude=(), part=None, min_count=1):
        choices = [pid for pid, parts in self.perf_parts.items() if pid not in exclude
                   and (sum(parts.values()) if part is None else parts.get(part, 0)) >= min_count]
        return random.choice(choices) if choices else None


def load_performers(sql, ids):
    out = {}
    ids = list(ids)
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        if not chunk:
            continue
        for r in sql.execute("SELECT * FROM performers WHERE id IN (%s)" % ",".join("?" * len(chunk)), chunk):
            d = dict(r)
            d["aliases"] = json.loads(d.get("aliases") or "[]")
            out[d["id"]] = d
    return out


def similarity(a, b):
    score = 0
    for key, weight in (("ethnicity", 2), ("hair_color", 1), ("eye_color", 1), ("country", 1)):
        if a.get(key) and a.get(key) == b.get(key):
            score += weight
    if a.get("birth_year") and b.get("birth_year") and abs(a["birth_year"] - b["birth_year"]) <= 5:
        score += 1
    return score


def pick_distractors(target, pool_perfs, k, how, all_perfs=None):
    """k other performers for a multiple-choice question."""
    others = [p for pid, p in pool_perfs.items() if pid != target["id"]]
    if how in ("gender", "similar") and target.get("gender"):
        same = [p for p in others if p.get("gender") == target["gender"]]
        if len(same) < k and all_perfs:
            extra = [p for pid, p in all_perfs.items() if pid != target["id"] and p.get("gender") == target["gender"]
                     and pid not in pool_perfs]
            same += extra
        if len(same) >= k:
            others = same
    random.shuffle(others)
    if how == "similar":
        others.sort(key=lambda p: -similarity(target, p))
        top = others[:max(k * 3, k)]
        random.shuffle(top)
        others = sorted(top, key=lambda p: -similarity(target, p))
    return others[:k]


# ------------------------------------------------------------------ session
class Session:
    def __init__(self, player_id, preset_id, s, pool):
        self.id = uuid.uuid4().hex[:16]
        self.player_id = player_id
        self.preset_id = preset_id
        self.s = s
        self.pool = pool
        self.mode = s["mode"]
        self.score = 0
        self.streak = 0
        self.best_streak = 0
        self.correct = 0
        self.total = 0
        self.lives = s["lives"]
        self.shields = 0
        self.fast = 0
        self.fast_answers = 0
        self.on_fire = False
        self.broken = 0
        self.since_life = 0
        self.round_no = 0
        self.round = None
        self.started = time.time()
        self.deadline = self.started + s["total_time"] if s["wrapper"] == "time_attack" else None
        self.finished = False
        self.dead = False            # sudden death hit
        self.summary = None
        self.touched = time.time()
        self.story = None          # story state (strip round)

    @property
    def record(self):
        return bool(self.player_id) and not self.s["practice"]

    def level(self):
        return self.streak // 5 if self.s["ladder"] else 0

    def eff(self):
        """Settings with the survival ladder applied."""
        s = dict(self.s)
        lv = self.level()
        if lv:
            s["choices"] = min(8, s["choices"] + lv)
            s["context"] = max(0, s["context"] - 10 * lv)
            if lv >= 2:
                s["distractors"] = "similar"
        return s

    def time_limit(self):
        limit = self.s["time_limit"]
        if self.mode == "story" and self.story and limit:
            lv = max(0, self.story["level"])
            limit = limit * max(0.2, 1 - self.s["story_shrink"] / 100.0 * lv)
        if self.on_fire and limit:
            limit *= 0.7
        return round(limit, 1)

    def state(self):
        return {
            "id": self.id, "mode": self.mode, "score": self.score, "streak": self.streak,
            "best_streak": self.best_streak, "correct": self.correct, "total": self.total,
            "lives": self.lives if self.s["lives"] else None, "shields": self.shields if self.s["shield"] else None,
            "on_fire": self.on_fire, "round": self.round_no,
            "rounds": self.s["rounds"] if self.s["wrapper"] != "time_attack" else 0,
            "time_left": max(0, round(self.deadline - time.time(), 1)) if self.deadline else None,
            "level": self.level(), "finished": self.finished,
            "story": self.story_public() if self.story else None,
        }

    def story_public(self):
        st = self.story
        return {"level": st["level"], "top": st["top"], "bottom": st["bottom"], "name": st["name"],
                "media": st.get("media"), "result": st.get("result")}


class GameManager:
    def __init__(self, config, db, stash, engine, index):
        self.config = config
        self.db = db
        self.stash = stash
        self.engine = engine
        self.index = index
        self.sessions = {}
        self.tokens = collections.OrderedDict()
        self.images = collections.OrderedDict()
        self.sticker_dir = os.path.join(config.data_dir, "stickers")
        for name in STICKER_SETS:
            os.makedirs(os.path.join(self.sticker_dir, name), exist_ok=True)
        self.story = None        # set by story.StoryManager
        if not self.sql.execute("SELECT 1 FROM game_presets LIMIT 1").fetchone():
            for pid, data in DEFAULT_GAME_PRESETS.items():
                self.save_preset(dict(data, id=pid))

    @property
    def sql(self):
        return self.db.db

    # ------------------------------------------------------------ presets
    def presets(self):
        out = []
        for r in self.sql.execute("SELECT id, data FROM game_presets ORDER BY created, id"):
            d = clean_game_preset(json.loads(r["data"]))
            d["id"] = r["id"]
            out.append(d)
        return out

    def preset(self, pid):
        r = self.sql.execute("SELECT data FROM game_presets WHERE id=?", (pid,)).fetchone()
        if not r:
            return None
        d = clean_game_preset(json.loads(r["data"]))
        d["id"] = pid
        return d

    def save_preset(self, body):
        pid = str(body.get("id") or "")
        if not pid:
            slug = re.sub(r"[^a-z0-9]+", "-", str(body.get("name") or "preset").lower()).strip("-")[:24] or "preset"
            pid = "%s-%s" % (slug, uuid.uuid4().hex[:6])
        merged = dict(body)
        for key in ("right", "wrong"):
            if isinstance(body.get(key), dict):
                merged[key] = dict(FEEDBACK[key], **body[key])
        clean = clean_game_preset(merged)
        row = self.sql.execute("SELECT created FROM game_presets WHERE id=?", (pid,)).fetchone()
        created = row["created"] if row else time.time()
        self.sql.execute("INSERT OR REPLACE INTO game_presets VALUES (?, ?, ?)", (pid, json.dumps(clean), created))
        clean["id"] = pid
        return clean

    def delete_preset(self, pid):
        self.sql.execute("DELETE FROM game_presets WHERE id=?", (pid,))

    # ------------------------------------------------------------ players
    def players(self):
        out = []
        for r in self.sql.execute("SELECT id, name, xp, created FROM players ORDER BY name COLLATE NOCASE"):
            d = dict(r)
            d["level"] = level_of(d["xp"])
            out.append(d)
        return out

    def add_player(self, name):
        name = str(name or "").strip()[:40]
        if not name:
            raise ValueError("name missing")
        self.sql.execute("INSERT OR IGNORE INTO players (name, created) VALUES (?, ?)", (name, time.time()))
        return dict(self.sql.execute("SELECT id, name, xp FROM players WHERE name=?", (name,)).fetchone())

    def rename_player(self, pid, name):
        name = str(name or "").strip()[:40]
        if not name:
            raise ValueError("name missing")
        self.sql.execute("UPDATE players SET name=? WHERE id=?", (name, pid))

    def delete_player(self, pid):
        for table, col in (("players", "id"), ("games", "player_id"), ("answers", "player_id"),
                           ("mastery", "player_id"), ("achievements", "player_id")):
            self.sql.execute("DELETE FROM %s WHERE %s=?" % (table, col), (pid,))

    # --------------------------------------------------------------- meta
    def meta(self):
        return {
            "modes": MODES, "wrappers": WRAPPERS, "enums": ENUMS, "ranges": RANGES,
            "parts": {k: {"name": v["name"], "test": bool(v.get("test")), "covered": bool(v["covered"])}
                      for k, v in P.PARTS.items()},
            "effects": {"right": EFFECTS_RIGHT, "wrong": EFFECTS_WRONG},
            "defaults": GAME_DEFAULTS, "ready": self.index.ready_counts(),
            "achievements": [{"key": a[0], "name": a[1], "desc": a[2]} for a in ACHIEVEMENTS],
        }

    def pool_info(self, s):
        """How many performers/pictures a preset would use (shown in the setup)."""
        pool = Pool(self.sql, clean_game_preset(s)).load()
        pics = sum(sum(p.values()) for p in pool.perf_parts.values())
        return {"performers": len(pool.perfs), "pictures": pics}

    def search_performers(self, q, limit=15):
        q = "%" + str(q or "").strip() + "%"
        rows = self.sql.execute(
            "SELECT p.id, p.name, p.gender, (SELECT count(DISTINCT image_id) FROM candidates c "
            "WHERE c.performer_id=p.id) n FROM performers p WHERE p.name LIKE ? OR p.aliases LIKE ? "
            "ORDER BY n DESC, p.name LIMIT ?", (q, q, limit)).fetchall()
        return [dict(r) for r in rows]

    def names(self, sid, q, limit=10):
        """Autocomplete for the free-text answer, from the game's pool."""
        sess = self.sessions.get(sid)
        if not sess:
            return []
        t = norm_name(q)
        if not t:
            return []
        out = []
        for p in sess.pool.perfs.values():
            names = [p["name"]] + list(p.get("aliases") or [])
            best = None
            for n in names:
                nn = norm_name(n)
                if nn.startswith(t):
                    best = 0 if best is None else min(best, 0)
                elif t in nn:
                    best = 1 if best is None else min(best, 1)
            if best is not None:
                out.append((best, p["name"].lower(), {"id": p["id"], "name": p["name"]}))
        out.sort(key=lambda x: (x[0], x[1]))
        return [o[2] for o in out[:limit]]

    # -------------------------------------------------------------- game
    async def start(self, body):
        preset_id = str(body.get("preset_id") or "")
        base = self.preset(preset_id) if preset_id else None
        s = dict(base or GAME_DEFAULTS)
        overrides = body.get("overrides") or {}
        if overrides:
            s.update(overrides)
            if not body.get("ranked"):
                preset_id = preset_id + "*" if preset_id else "custom"
        s = clean_game_preset(s)
        player_id = int(body.get("player_id") or 0) or None
        pool = await asyncio.to_thread(lambda: Pool(self.sql, s, player_id).load())
        if player_id and s["repeat_games"] and len(pool.perfs) < 4:
            # "don't repeat recent pictures" left too little: play with repeats instead
            pool = await asyncio.to_thread(lambda: Pool(self.sql, s, None).load())
        sess = Session(player_id, preset_id, s, pool)
        if s["mode"] == "story":
            if not self.story:
                raise ValueError("strip round is not available")
            await self.story.attach(sess, body.get("story_id") or s["story_id"])
        need = {"who": 2, "zoom": 2, "train": 2, "match": s["group_size"], "find": s["group_size"],
                "odd": 2, "same": 2, "story": 1}.get(sess.mode, 2)
        if sess.mode == "story" and s["story_pool"] == "story":
            need = 1
        if len(pool.perfs) < need:
            raise ValueError("Not enough material: %d performer(s) with at least %d usable picture(s) match "
                             "this preset. Loosen the filters or detect more pictures." %
                             (len(pool.perfs), s["min_images"]))
        self._gc()
        self.sessions[sess.id] = sess
        if sess.record:
            self.sql.execute(
                "INSERT INTO games (id, player_id, preset_id, mode, practice, started, score, correct, total, "
                "best_streak, data) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (sess.id, player_id, preset_id, sess.mode, 0, sess.started, 0, 0, 0, 0,
                 json.dumps({"name": s["name"], "wrapper": s["wrapper"]})))
        rnd = await self.next_round(sess.id)
        return {"session": sess.state(), "settings": public_settings(s), "round": rnd}

    def _gc(self):
        now = time.time()
        for sid, sess in list(self.sessions.items()):
            if now - sess.touched > 4 * 3600:
                self.sessions.pop(sid, None)
        while len(self.tokens) > 4000:
            self.tokens.popitem(last=False)

    def _session(self, sid):
        sess = self.sessions.get(sid)
        if not sess:
            raise KeyError("game not found (the helper restarted?) - start a new one")
        sess.touched = time.time()
        return sess

    async def next_round(self, sid):
        sess = self._session(sid)
        if sess.finished:
            return None
        if sess.round and not sess.round["answered"]:
            return self._public_round(sess)
        if self._should_end(sess):
            await self.finish(sess)
            return None
        builder = {
            "who": self._r_who, "zoom": self._r_who, "train": self._r_train, "match": self._r_match,
            "find": self._r_find, "odd": self._r_odd, "same": self._r_same, "story": self._r_story,
        }[sess.mode]
        rnd = await asyncio.to_thread(builder, sess)
        if rnd is None:
            # nothing left (all pictures used)
            await self.finish(sess, reason="out of pictures")
            return None
        sess.round_no += 1
        rnd.update(no=sess.round_no, started=time.time(), answered=False, zoom=0, hints=0,
                   limit=sess.time_limit())
        sess.round = rnd
        for tok in rnd["tokens"]:
            asyncio.get_running_loop().create_task(self._prerender(tok))
        return self._public_round(sess)

    def _should_end(self, sess):
        s = sess.s
        if sess.dead:
            return True
        if sess.deadline and time.time() >= sess.deadline:
            return True
        if s["rounds"] and s["wrapper"] != "time_attack" and sess.round_no >= s["rounds"] and sess.mode != "story":
            return True
        if sess.mode == "story" and sess.story and sess.story.get("result"):
            return True
        if sess.mode == "story" and s["story_max_questions"] and sess.round_no >= s["story_max_questions"]:
            return True
        if s["lives"] and sess.lives <= 0:
            return True
        return False

    # ------------------------------------------------------ round builders
    def _token(self, sess, cand, round_ref):
        boxes = json.loads(cand["boxes"]) if isinstance(cand["boxes"], str) else cand["boxes"]
        faces = []
        if sess.s["view"] == "full" and cand["part"] != "face":
            row = self.db.media("image", cand["image_id"])
            if row and row["dets"]:
                faces = [d[2:] for d in json.loads(row["dets"]) if d[0] in P.FACE_LABELS and d[1] >= 0.3]
        e = sess.eff()
        tok = uuid.uuid4().hex
        self.tokens[tok] = {
            "sid": sess.id, "round": round_ref, "image_id": cand["image_id"], "performer_id": cand["performer_id"],
            "part": cand["part"], "view": e["view"], "boxes": boxes, "faces": faces,
            "opts": {"context": e["context"], "shape": e["shape"], "feather": e["feather"],
                     "full_effect": e["full_effect"], "full_strength": e["full_strength"], "multi": e["multi"],
                     "jitter": e["jitter"], "seed": random.randint(0, 1 << 30),
                     "mirror": bool(e["mirror"] and random.random() < 0.5)},
            "renders": {},
        }
        sess.pool.used.add(cand["image_id"])
        return tok

    def _choices(self, sess, target_pid):
        e = sess.eff()
        target = sess.pool.perfs[target_pid]
        if e["answer"] == "text":
            return None
        others = pick_distractors(target, sess.pool.perfs, e["choices"] - 1, e["distractors"])
        items = [target] + others
        random.shuffle(items)
        return [{"id": p["id"], "name": p["name"]} for p in items]

    def _pick_target(self, sess, part=None, exclude=()):
        pool = sess.pool
        if sess.s["pick"] == "image":
            got = pool.pick(part=part, exclude_pids=exclude)
            return got[0] if got else None
        for _ in range(6):
            pid = pool.random_performer(exclude=exclude, part=part)
            if pid is None:
                return None
            got = pool.pick(pid=pid, part=part)
            if got:
                return got[0]
            exclude = set(exclude) | {pid}
        return None

    def _r_who(self, sess, cand=None):
        cand = cand or self._pick_target(sess)
        if not cand:
            return None
        ref = uuid.uuid4().hex
        tok = self._token(sess, cand, ref)
        return {"ref": ref, "type": "who", "tokens": [tok], "target": cand,
                "answer": {"performer_id": cand["performer_id"]},
                "choices": self._choices(sess, cand["performer_id"])}

    def _r_train(self, sess):
        cand = None
        if sess.player_id and random.random() < 0.7:
            parts = sess.s["parts"]
            due = self.sql.execute(
                "SELECT performer_id, part FROM mastery WHERE player_id=? AND due_ts <= ? AND part IN (%s) "
                "ORDER BY due_ts LIMIT 60" % ",".join("?" * len(parts)),
                (sess.player_id, time.time(), *parts)).fetchall()
            due = [d for d in due if d["performer_id"] in sess.pool.perfs]
            random.shuffle(due)
            for d in due[:5]:
                got = sess.pool.pick(pid=d["performer_id"], part=d["part"])
                if got:
                    cand = got[0]
                    break
        rnd = self._r_who(sess, cand)
        if rnd:
            rnd["type"] = "who"
        return rnd

    def _r_match(self, sess):
        k = min(sess.s["group_size"], len(sess.pool.perfs))
        pids = random.sample(list(sess.pool.perfs), k)
        cands = []
        for pid in pids:
            got = sess.pool.pick(pid=pid)
            if got:
                cands.append(got[0])
        if len(cands) < 2:
            return None
        ref = uuid.uuid4().hex
        toks = [self._token(sess, c, ref) for c in cands]
        perfs = [{"id": c["performer_id"], "name": sess.pool.perfs[c["performer_id"]]["name"]} for c in cands]
        random.shuffle(perfs)
        return {"ref": ref, "type": "match", "tokens": toks, "target": cands[0],
                "answer": {"pairs": [c["performer_id"] for c in cands]}, "choices": perfs, "cands": cands}

    def _r_find(self, sess, pid=None):
        k = sess.s["group_size"]
        pid = pid or sess.pool.random_performer()
        if pid is None:
            return None
        mine = sess.pool.pick(pid=pid)
        if not mine:
            return None
        part = mine[0]["part"]
        target = sess.pool.perfs[pid]
        others_p = [p["id"] for p in pick_distractors(target, sess.pool.perfs, k - 1, sess.eff()["distractors"])]
        others = []
        for opid in others_p:
            got = sess.pool.pick(pid=opid, part=part) or sess.pool.pick(pid=opid)
            if got:
                others.append(got[0])
        if not others:
            return None
        cands = others + [mine[0]]
        random.shuffle(cands)
        ref = uuid.uuid4().hex
        toks = [self._token(sess, c, ref) for c in cands]
        idx = [c["image_id"] for c in cands].index(mine[0]["image_id"])
        return {"ref": ref, "type": "find", "tokens": toks, "target": mine[0], "cands": cands,
                "answer": {"index": idx}, "performer": {"id": pid, "name": target["name"]}}

    def _r_odd(self, sess):
        pool = sess.pool
        for _ in range(8):
            pid = pool.random_performer(min_count=3)
            if pid is None:
                return None
            parts = [p for p, n in pool.perf_parts[pid].items() if n >= 3]
            part = random.choice(parts) if parts else None
            same = pool.pick(pid=pid, part=part, n=3) if part else pool.pick(pid=pid, n=3)
            if len(same) < 3:
                continue
            target = pool.perfs[pid]
            other = None
            for o in pick_distractors(target, pool.perfs, 6, sess.eff()["distractors"]):
                got = pool.pick(pid=o["id"], part=same[0]["part"]) or pool.pick(pid=o["id"])
                if got:
                    other = got[0]
                    break
            if not other:
                continue
            cands = same + [other]
            random.shuffle(cands)
            ref = uuid.uuid4().hex
            toks = [self._token(sess, c, ref) for c in cands]
            idx = [c["image_id"] for c in cands].index(other["image_id"])
            return {"ref": ref, "type": "odd", "tokens": toks, "target": other, "cands": cands,
                    "answer": {"index": idx}}
        return None

    def _r_same(self, sess):
        pool = sess.pool
        same = random.random() < 0.5
        for _ in range(8):
            if same:
                pid = pool.random_performer(min_count=2)
                if pid is None:
                    same = False
                    continue
                pair = pool.pick(pid=pid, n=2)
                if len(pair) < 2:
                    continue
            else:
                a = self._pick_target(sess)
                if not a:
                    return None
                target = pool.perfs[a["performer_id"]]
                b = None
                for o in pick_distractors(target, pool.perfs, 5, sess.eff()["distractors"]):
                    got = pool.pick(pid=o["id"], part=a["part"]) or pool.pick(pid=o["id"])
                    if got:
                        b = got[0]
                        break
                if not b:
                    continue
                pair = [a, b]
            ref = uuid.uuid4().hex
            toks = [self._token(sess, c, ref) for c in pair]
            return {"ref": ref, "type": "same", "tokens": toks, "target": pair[1], "cands": pair,
                    "answer": {"same": same}}
        return None

    def _r_story(self, sess):
        q = sess.s["story_question"]
        st = sess.story
        story_pids = [p for p in st["performer_ids"] if p in sess.pool.perfs]
        if sess.s["story_pool"] == "story" and story_pids:
            pid = random.choice(story_pids)
            if q == "find" and len(sess.pool.perfs) > 1:
                rnd = self._r_find(sess, pid)
            else:
                got = sess.pool.pick(pid=pid)
                rnd = self._r_who(sess, got[0]) if got else None
        else:
            rnd = {"who": self._r_who, "find": self._r_find, "odd": self._r_odd, "same": self._r_same}[q](sess)
        return rnd

    def _public_round(self, sess):
        r = sess.round
        out = {
            "no": r["no"], "type": r["type"], "limit": r["limit"],
            "images": ["game/img/%s" % t for t in r["tokens"]],
            "choices": r.get("choices"), "text": r.get("choices") is None and r["type"] == "who",
            "zoomable": sess.mode == "zoom", "zoom_step": sess.s["zoom_step"],
            "hints": sess.s["hints"] and r["type"] == "who", "performer": r.get("performer"),
        }
        if r.get("performer") and sess.s["show_performer_img"]:
            out["performer"] = dict(r["performer"], image="/performer/%d/image" % r["performer"]["id"])
        if out["choices"] and sess.s["show_performer_img"]:
            out["choices"] = [dict(c, image="/performer/%d/image" % c["id"]) for c in out["choices"]]
        return out

    async def _prerender(self, tok):
        try:
            await self.image(tok, 0)
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------- answering
    async def hint(self, sid):
        sess = self._session(sid)
        r = sess.round
        if not r or r["answered"] or r["type"] != "who" or not sess.s["hints"]:
            raise ValueError("no hint available")
        r["hints"] += 1
        p = sess.pool.perfs[r["answer"]["performer_id"]]
        n = r["hints"]
        if n == 1:
            return {"hint": "Gender: %s" % (p.get("gender") or "unknown").lower().replace("_", " ")}
        if n == 2:
            return {"hint": "Name starts with %s" % (p["name"][:1].upper() or "?")}
        r["zoom"] = min(6, r["zoom"] + 1)
        return {"hint": "More context", "zoom": r["zoom"]}

    async def answer(self, sid, body):
        sess = self._session(sid)
        r = sess.round
        if sess.finished or not r or r["answered"]:
            raise ValueError("no open question")
        r["answered"] = True
        ms = int((time.time() - r["started"]) * 1000)
        limit = r["limit"]
        timeout = bool(body.get("timeout")) or (limit and ms > limit * 1000 + 1500)
        ok, fraction, chosen = False, 0.0, None
        ans = r["answer"]
        if not timeout:
            if r["type"] == "who":
                if body.get("performer_id") is not None:
                    chosen = int(body["performer_id"])
                    ok = chosen == ans["performer_id"]
                else:
                    p = sess.pool.perfs[ans["performer_id"]]
                    ok = name_matches(body.get("text", ""), [p["name"]] + list(p.get("aliases") or []))
                    chosen = ans["performer_id"] if ok else None
            elif r["type"] == "match":
                pairs = body.get("pairs") or {}
                right = sum(1 for i, pid in enumerate(ans["pairs"]) if str(pairs.get(str(i))) == str(pid))
                fraction = right / float(len(ans["pairs"]))
                ok = right == len(ans["pairs"])
            elif r["type"] in ("find", "odd"):
                try:
                    chosen_idx = int(body.get("index"))
                except (TypeError, ValueError):
                    chosen_idx = -1
                ok = chosen_idx == ans["index"]
                if 0 <= chosen_idx < len(r["cands"]):
                    chosen = r["cands"][chosen_idx]["performer_id"]
            elif r["type"] == "same":
                ok = bool(body.get("same")) == ans["same"]
        if ok:
            fraction = 1.0

        events = []
        prev_streak = sess.streak
        shield_used = False
        if ok:
            sess.correct += 1
            sess.streak += 1
            sess.best_streak = max(sess.best_streak, sess.streak)
            fast_limit = (limit * 1000 * 0.4) if limit else 4000
            if ms <= fast_limit:
                sess.fast += 1
            else:
                sess.fast = 0
            if ms < 2000:
                sess.fast_answers += 1
            if sess.s["on_fire"] and sess.fast >= 5 and not sess.on_fire:
                sess.on_fire = True
                events.append("on_fire")
            if sess.s["shield"] and sess.streak % 10 == 0:
                sess.shields += 1
                events.append("shield_gained")
            if sess.s["lives"]:
                sess.since_life += 1
                if sess.since_life >= sess.s["life_back"] and sess.lives < sess.s["lives"]:
                    sess.lives += 1
                    sess.since_life = 0
                    events.append("life_gained")
            if sess.s["milestones"] and sess.streak in MILESTONES:
                events.append("milestone_%d" % sess.streak)
        else:
            if sess.shields > 0:
                sess.shields -= 1
                shield_used = True
                events.append("shield_used")
            else:
                if sess.streak >= 10:
                    sess.broken = sess.streak
                if sess.on_fire:
                    events.append("fire_out")
                sess.streak = 0
                sess.fast = 0
                sess.on_fire = False
                if sess.s["lives"]:
                    sess.lives -= 1
                    sess.since_life = 0
                    events.append("life_lost")
        sess.total += 1

        pts = score_points(sess.eff(), ok, ms, limit, len(r.get("choices") or []) or 4, prev_streak,
                           sess.on_fire, r["zoom"], r["hints"], fraction) if fraction > 0 else 0
        if ok and sess.s["comeback"] and sess.broken >= 10 and prev_streak == 0:
            pts += 100
            events.append("comeback")
            sess.broken = 0
        sess.score += pts

        if sess.mode == "story" and self.story:
            events += self.story.move(sess, ok or shield_used)

        if sess.s["wrapper"] == "sudden_death" and not ok and not shield_used:
            sess.dead = True

        await asyncio.to_thread(self._record_answer, sess, r, ok, chosen, ms, body)

        target = r["target"]
        tp = sess.pool.perfs.get(target["performer_id"]) or {}
        solution = {"performer": {"id": tp.get("id"), "name": tp.get("name")}, "answer": ans}
        if r["type"] == "match":
            solution["pairs"] = [{"id": pid, "name": sess.pool.perfs[pid]["name"]} for pid in ans["pairs"]]
        if r["type"] in ("find", "odd", "same"):
            solution["performers"] = [{"id": c["performer_id"], "name": sess.pool.perfs[c["performer_id"]]["name"]}
                                      for c in r["cands"]]
        chosen_p = sess.pool.perfs.get(chosen) if chosen else None
        fb = sess.s["right" if ok else "wrong"]
        for t in r["tokens"]:
            if t in self.tokens:
                self.tokens[t]["reveal"] = fb["reveal"]
        out = {
            "correct": ok, "fraction": round(fraction, 3), "timeout": bool(timeout), "points": pts, "ms": ms,
            "events": events, "solution": solution,
            "chosen": {"id": chosen_p["id"], "name": chosen_p["name"]} if chosen_p and not ok else None,
            "reveal": ["game/reveal/%s" % t for t in r["tokens"]] if fb["reveal"] != "none" else [],
            "clip": "game/clip/%s" % sid if fb["clip"] else None,
            "state": sess.state(),
        }
        if self._should_end(sess) or sess.finished:
            out["summary"] = await self.finish(sess)
            out["state"] = sess.state()
        return out

    def _record_answer(self, sess, r, ok, chosen, ms, body):
        if not sess.player_id:
            return
        now = time.time()
        rows = []
        if r["type"] == "match":
            pairs = body.get("pairs") or {}
            for i, c in enumerate(r["cands"]):
                pick = pairs.get(str(i))
                good = str(pick) == str(c["performer_id"])
                rows.append((c, int(pick) if str(pick).isdigit() else None, good))
        elif r["type"] == "find":
            rows.append((r["target"], chosen, ok))
        else:
            rows.append((r["target"], chosen, ok))
        for cand, ch, good in rows:
            if sess.record:
                self.sql.execute(
                    "INSERT INTO answers (game_id, player_id, ts, mode, image_id, part, performer_id, chosen_id, "
                    "correct, ms) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (sess.id, sess.player_id, now, sess.mode, cand["image_id"], cand["part"], cand["performer_id"],
                     ch, 1 if good else 0, ms))
            if sess.record or sess.mode == "train":
                if r["type"] in ("odd", "same"):
                    continue
                self._mastery(sess.player_id, cand["performer_id"], cand["part"], good,
                              train_wrong=sess.s["wrong"].get("train", True))
        if sess.record:
            self.sql.execute("UPDATE games SET score=?, correct=?, total=?, best_streak=? WHERE id=?",
                             (sess.score, sess.correct, sess.total, sess.best_streak, sess.id))

    def _mastery(self, player_id, pid, part, good, train_wrong=True):
        row = self.sql.execute("SELECT * FROM mastery WHERE player_id=? AND performer_id=? AND part=?",
                               (player_id, pid, part)).fetchone()
        m = dict(row) if row else {"box": 0, "correct": 0, "wrong": 0, "streak": 0, "best_streak": 0}
        now = time.time()
        if good:
            m["box"] = min(len(LEITNER) - 1, m["box"] + 1)
            m["correct"] += 1
            m["streak"] += 1
            m["best_streak"] = max(m["best_streak"], m["streak"])
        else:
            m["box"] = 0 if train_wrong else max(0, m["box"] - 1)
            m["wrong"] += 1
            m["streak"] = 0
        self.sql.execute(
            "INSERT OR REPLACE INTO mastery VALUES (?,?,?,?,?,?,?,?,?,?)",
            (player_id, pid, part, m["box"], m["correct"], m["wrong"], m["streak"], m["best_streak"], now,
             now + LEITNER[m["box"]]))

    async def finish(self, sess, reason=None):
        if sess.finished:
            return sess.summary
        sess.finished = True
        summary = {"score": sess.score, "correct": sess.correct, "total": sess.total,
                   "best_streak": sess.best_streak, "reason": reason, "recorded": sess.record,
                   "story": sess.story_public() if sess.story else None}
        if sess.record:
            summary.update(await asyncio.to_thread(self._finish_record, sess))
        sess.summary = summary
        return summary

    def _finish_record(self, sess):
        now = time.time()
        result = (sess.story or {}).get("result") or ""
        self.sql.execute("UPDATE games SET ended=?, score=?, correct=?, total=?, best_streak=?, result=?, data=? "
                         "WHERE id=?",
                         (now, sess.score, sess.correct, sess.total, sess.best_streak, result,
                          json.dumps({"name": sess.s["name"], "wrapper": sess.s["wrapper"],
                                      "fast": sess.fast_answers}), sess.id))
        prev_best = self.sql.execute(
            "SELECT max(score) FROM games WHERE player_id=? AND preset_id=? AND id<>? AND ended IS NOT NULL",
            (sess.player_id, sess.preset_id, sess.id)).fetchone()[0]
        xp = max(0, sess.score // 10)
        old = self.sql.execute("SELECT xp FROM players WHERE id=?", (sess.player_id,)).fetchone()
        old_xp = old["xp"] if old else 0
        self.sql.execute("UPDATE players SET xp=xp+? WHERE id=?", (xp, sess.player_id))
        stats = self._ach_stats(sess.player_id)
        have = {r["key"] for r in self.sql.execute("SELECT key FROM achievements WHERE player_id=?",
                                                   (sess.player_id,))}
        new = []
        for key, name, desc, test in ACHIEVEMENTS:
            try:
                ok = test(stats)
            except Exception:  # noqa: BLE001
                ok = False
            if ok and key not in have:
                self.sql.execute("INSERT OR IGNORE INTO achievements VALUES (?,?,?)", (sess.player_id, key, now))
                new.append({"key": key, "name": name, "desc": desc})
        rank = self.sql.execute(
            "SELECT count(*) FROM (SELECT player_id, max(score) best FROM games WHERE preset_id=? AND ended IS NOT NULL "
            "GROUP BY player_id) WHERE best > ?", (sess.preset_id, sess.score)).fetchone()[0] + 1
        return {"xp": xp, "level": level_of(old_xp + xp), "level_up": level_of(old_xp + xp) > level_of(old_xp),
                "personal_best": sess.score > 0 and (prev_best is None or sess.score > prev_best),
                "previous_best": prev_best,
                "rank": rank, "achievements": new}

    def _ach_stats(self, player_id):
        q = self.sql.execute
        games = q("SELECT count(*) FROM games WHERE player_id=? AND ended IS NOT NULL", (player_id,)).fetchone()[0]
        correct = q("SELECT count(*) FROM answers WHERE player_id=? AND correct=1", (player_id,)).fetchone()[0]
        best = q("SELECT max(best_streak) FROM games WHERE player_id=?", (player_id,)).fetchone()[0] or 0
        perfect = q("SELECT count(*) FROM games WHERE player_id=? AND total>=10 AND correct=total AND ended IS NOT NULL",
                    (player_id,)).fetchone()[0]
        parts = {r[0]: r[1] for r in q("SELECT part, count(*) FROM answers WHERE player_id=? AND correct=1 "
                                       "GROUP BY part", (player_id,))}
        golds = sum(1 for r in q("SELECT correct, wrong FROM mastery WHERE player_id=?", (player_id,))
                    if mastery_level(r[0], r[1]) == "gold")
        modes = {r[0] for r in q("SELECT DISTINCT mode FROM games WHERE player_id=? AND ended IS NOT NULL",
                                 (player_id,))}
        attack = death = fast = 0
        wins = 0
        for r in q("SELECT correct, data, result FROM games WHERE player_id=? AND ended IS NOT NULL", (player_id,)):
            d = json.loads(r["data"] or "{}")
            if d.get("wrapper") == "time_attack":
                attack = max(attack, r["correct"] or 0)
            if d.get("wrapper") == "sudden_death":
                death = max(death, r["correct"] or 0)
            fast = max(fast, d.get("fast") or 0)
            if r["result"] == "win":
                wins += 1
        hour = time.localtime().tm_hour
        return {"games": games, "correct": correct, "best_streak": best, "perfect": perfect, "parts": parts,
                "golds": golds, "modes": modes, "attack_best": attack, "death_best": death, "fast_best": fast,
                "story_wins": wins, "night": 2 <= hour < 5}

    async def end(self, sid):
        sess = self._session(sid)
        return await self.finish(sess, reason="ended")

    # ------------------------------------------------------------- media
    async def _full_image(self, image_id):
        data = self.images.get(image_id)
        if data is not None:
            self.images.move_to_end(image_id)
            return data
        try:
            data = await self.stash.fetch_source("image", image_id, full=True)
        except StashError:
            self.index.forget_image(image_id)
            raise
        self.images[image_id] = data
        while len(self.images) > 8:
            self.images.popitem(last=False)
        return data

    async def image(self, tok, zoom=0):
        spec = self.tokens.get(tok)
        if not spec:
            raise KeyError("unknown picture")
        sess = self.sessions.get(spec["sid"])
        if sess and sess.round and sess.round["ref"] == spec["round"] and not sess.round["answered"]:
            # zoom-out: the server decides how far, and the score knows it
            if sess.mode == "zoom":
                zoom = min(6, int((time.time() - sess.round["started"]) / max(1, sess.s["zoom_step"])))
                sess.round["zoom"] = max(sess.round["zoom"], zoom)
            zoom = max(zoom, sess.round["zoom"])
        key = int(zoom)
        if key in spec["renders"]:
            return spec["renders"][key]

        async def work():
            data = await self._full_image(spec["image_id"])
            q = self.db.settings()["jpeg_quality"]
            out = await self.engine._run(worker.render_game, data,
                                         {"view": spec["view"], "boxes": spec["boxes"], "faces": spec["faces"],
                                          "opts": spec["opts"], "zoom": key}, q)
            spec["renders"][key] = out
            return out

        return await self.engine._once(("game", tok, key), work)

    def _answered(self, spec):
        sess = self.sessions.get(spec["sid"])
        return not (sess and sess.round and sess.round["ref"] == spec["round"] and not sess.round["answered"])

    async def reveal(self, tok):
        spec = self.tokens.get(tok)
        if not spec:
            raise KeyError("unknown picture")
        if not self._answered(spec):
            raise ValueError("answer first")
        mode = spec.get("reveal", "original")
        if mode == "none":
            raise ValueError("no reveal for this answer")
        if mode == "censored":
            result, _key = await self.engine.censored("image", spec["image_id"], full=True)
            if isinstance(result, (bytes, bytearray)):
                return bytes(result)
            with open(result, "rb") as fh:
                return fh.read()
        data = await self._full_image(spec["image_id"])
        q = self.db.settings()["jpeg_quality"]
        return await self.engine._run(worker.render_original, data, 2000, q)

    async def clip(self, sid):
        sess = self._session(sid)
        r = sess.round
        if not r or not r["answered"]:
            raise ValueError("answer first")
        if "clip" not in r:
            scene = await self.stash.random_scene(r["target"]["performer_id"])
            r["clip"] = scene
        if not r["clip"]:
            return None
        try:
            return await self.stash.fetch_url("/scene/%s/preview" % r["clip"]["id"])
        except StashError:
            return None

    async def favorite(self, tok, tag_name="Quiz ♥"):
        spec = self.tokens.get(tok)
        if not spec:
            raise KeyError("unknown picture")
        if not self._answered(spec):
            raise ValueError("answer first")
        tag_id = await self.stash.ensure_tag(tag_name)
        have = await self.stash.image_tag_ids(spec["image_id"])
        add = str(tag_id) not in [str(t) for t in have]
        await self.stash.tag_image(spec["image_id"], tag_id, add=add)
        return {"favorite": add, "image_id": spec["image_id"]}

    # ------------------------------------------------------------- stats
    def stats(self, player_id):
        q = self.sql.execute
        p = q("SELECT id, name, xp FROM players WHERE id=?", (player_id,)).fetchone()
        if not p:
            raise KeyError("player not found")
        out = {"player": dict(p, level=level_of(p["xp"]),
                              next_level_xp=(level_of(p["xp"])) ** 2 * 100)}
        tot = q("SELECT count(*) n, sum(correct) c, avg(ms) ms FROM answers WHERE player_id=?", (player_id,)).fetchone()
        out["answers"] = {"total": tot["n"], "correct": tot["c"] or 0, "avg_ms": int(tot["ms"] or 0)}
        out["games"] = q("SELECT count(*) FROM games WHERE player_id=? AND ended IS NOT NULL",
                         (player_id,)).fetchone()[0]
        out["best_streak"] = q("SELECT max(best_streak) FROM games WHERE player_id=?", (player_id,)).fetchone()[0] or 0
        out["parts"] = [dict(r) for r in q(
            "SELECT part, count(*) total, sum(correct) correct FROM answers WHERE player_id=? GROUP BY part "
            "ORDER BY total DESC", (player_id,))]
        perf = [dict(r) for r in q(
            "SELECT a.performer_id id, p.name name, count(*) total, sum(a.correct) correct FROM answers a "
            "LEFT JOIN performers p ON p.id=a.performer_id WHERE a.player_id=? GROUP BY a.performer_id "
            "HAVING total >= 3", (player_id,))]
        for x in perf:
            x["acc"] = round((x["correct"] or 0) / float(x["total"]), 3)
        perf.sort(key=lambda x: (-x["acc"], -x["total"]))
        out["best_performers"] = perf[:10]
        out["worst_performers"] = sorted(perf, key=lambda x: (x["acc"], -x["total"]))[:10]
        out["confusions"] = [dict(r) for r in q(
            "SELECT a.performer_id id, p1.name name, a.chosen_id chosen_id, p2.name chosen, count(*) n "
            "FROM answers a LEFT JOIN performers p1 ON p1.id=a.performer_id "
            "LEFT JOIN performers p2 ON p2.id=a.chosen_id WHERE a.player_id=? AND a.correct=0 "
            "AND a.chosen_id IS NOT NULL GROUP BY a.performer_id, a.chosen_id ORDER BY n DESC LIMIT 10",
            (player_id,))]
        mastery = []
        for r in q("SELECT m.*, p.name FROM mastery m LEFT JOIN performers p ON p.id=m.performer_id "
                   "WHERE m.player_id=?", (player_id,)):
            lv = mastery_level(r["correct"], r["wrong"])
            if lv:
                mastery.append({"id": r["performer_id"], "name": r["name"], "part": r["part"], "level": lv,
                                "correct": r["correct"], "wrong": r["wrong"], "best_streak": r["best_streak"]})
        order = {"gold": 0, "silver": 1, "bronze": 2}
        mastery.sort(key=lambda m: (order[m["level"]], -m["correct"]))
        out["mastery"] = mastery[:60]
        out["mastery_counts"] = dict(collections.Counter(m["level"] for m in mastery))
        out["part_streaks"] = [dict(r) for r in q(
            "SELECT part, max(best_streak) best FROM mastery WHERE player_id=? GROUP BY part ORDER BY best DESC",
            (player_id,))]
        have = {r["key"]: r["ts"] for r in q("SELECT key, ts FROM achievements WHERE player_id=?", (player_id,))}
        out["achievements"] = [{"key": a[0], "name": a[1], "desc": a[2], "earned": have.get(a[0])}
                               for a in ACHIEVEMENTS]
        out["due"] = q("SELECT count(*) FROM mastery WHERE player_id=? AND due_ts <= ?",
                       (player_id, time.time())).fetchone()[0]
        out["recent"] = [dict(r) for r in q(
            "SELECT id, preset_id, mode, score, correct, total, best_streak, ended, result, data FROM games "
            "WHERE player_id=? AND ended IS NOT NULL ORDER BY ended DESC LIMIT 15", (player_id,))]
        return out

    def leaderboard(self, preset_id):
        q = self.sql.execute
        best = [dict(r) for r in q(
            "SELECT g.player_id, p.name, max(g.score) score, count(*) games, max(g.best_streak) streak "
            "FROM games g JOIN players p ON p.id=g.player_id WHERE g.preset_id=? AND g.ended IS NOT NULL "
            "GROUP BY g.player_id ORDER BY score DESC", (preset_id,))]
        top = [dict(r) for r in q(
            "SELECT g.id, p.name, g.score, g.correct, g.total, g.best_streak, g.ended FROM games g "
            "JOIN players p ON p.id=g.player_id WHERE g.preset_id=? AND g.ended IS NOT NULL "
            "ORDER BY g.score DESC LIMIT 10", (preset_id,))]
        xp = [dict(r, level=level_of(r["xp"])) for r in q(
            "SELECT id, name, xp FROM players ORDER BY xp DESC LIMIT 20")]
        return {"preset_id": preset_id, "players": best, "top": top, "xp": xp}

    # ----------------------------------------------------------- stickers
    def stickers(self):
        out = []
        for name in STICKER_SETS:
            d = os.path.join(self.sticker_dir, name)
            for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                if f.lower().endswith((".png", ".webp", ".gif")) and not f.startswith("."):
                    out.append({"set": name, "name": f, "url": "game/sticker/%s/%s" % (name, f)})
        return out

    def sticker_path(self, which, name):
        if which not in STICKER_SETS or not re.match(r"^[A-Za-z0-9._ -]+$", name or "") or name.startswith("."):
            raise ValueError("bad sticker name")
        return os.path.join(self.sticker_dir, which, name)

    async def add_sticker(self, which, filename, data):
        if which not in STICKER_SETS:
            raise ValueError("bad sticker set")
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("sticker too large (max 2 MB)")
        # censor stickers cover areas of full-size pictures: keep them sharper
        png = await self.engine._run(worker.make_sticker, data, 1024 if which == "censor" else 256)
        base = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.splitext(filename or "sticker")[0])[:40] or "sticker"
        name = "%s-%s.png" % (base, uuid.uuid4().hex[:4])
        with open(self.sticker_path(which, name), "wb") as fh:
            fh.write(png)
        return {"set": which, "name": name, "url": "game/sticker/%s/%s" % (which, name)}

    def delete_sticker(self, which, name):
        path = self.sticker_path(which, name)
        if os.path.exists(path):
            os.remove(path)


def public_settings(s):
    """What the browser needs to run the game (no secrets in there anyway)."""
    keys = ("name", "mode", "wrapper", "practice", "rounds", "view", "answer", "autocomplete", "choices",
            "hints", "time_limit", "auto_next", "total_time", "zoom_step", "show_performer_img", "on_fire",
            "shield", "lives", "ladder", "milestones", "right", "wrong", "group_size", "story_sound")
    return {k: s[k] for k in keys}
