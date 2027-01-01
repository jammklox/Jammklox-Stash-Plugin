"""What the user likes. Learned from hearts and thumbs in CWG and from what Stash knows (stars, o-counter, tags the user chooses).

Nothing of it leaves this machine. It is plain counting, so the page can show what was learned, and every point can be taken out:

  pictures   every tag, performer, body part and pose gets a weight: how much more often it is in liked pictures than by chance.
             A few examples say little. The taste of a picture comes from the weights of everything in it, from -1 to 1.
  designs    every layout, color scheme, background, look, finish, font and category gets a factor from hearts and thumbs.
"""

import json
import math
import sqlite3
import threading
import time

import numpy as np

from . import neighbors as N
from . import render as R

WEIGH = {"tag": 1.0, "perf": 0.8, "part": 0.6, "pose": 0.5}                  # kinds of points of a picture, and how much they count
SURE = 2                         # as if everything had been liked this often before: one or two clicks say little
LEAST, MOST = 0.35, 2.5          # limits of a factor for designs
OPEN = 0.2                       # share of the suggestions that ignore the taste, so that it does not become narrower and narrower
UP = {"fav": 1.5, "heart": 1.0, "like": 1.0, "download": 0.6, "dislike": -1.0}              # what a click says


class Taste:
    def __init__(self, store, settings):
        self.store, self.settings, self.lock = store, settings, threading.Lock()
        self.lib = None                                  # the library as arrays, read again only when it has changed
        self.ids, self.points, self.weights, self.factors = np.zeros(0, np.int64), np.zeros(0, np.float32), {}, {}
        self.n, self.at, self.stale = {"votes": 0, "stash": 0}, 0.0, True

    def on(self):
        t = self.settings["taste"]
        return t["k"] > 0 and bool(t["votes"] or t["stash"] or t["tags"])

    # ------------------------------------------------------------------ what was clicked
    def vote(self, r, what):
        """A click on a design. Everybody may change their mind: of each design only the last opinion counts. what = None: none any more."""
        m = r.get("made") or {}
        pics, st = sorted(R.pictures(r)), m.get("style") or {}
        facts = {"layout": m.get("layout"), "scheme": (r.get("palette") or {}).get("scheme"), "pattern": (r.get("bg") or {}).get("kind"), "look": st.get("look"), "edit": st.get("edit"), "font": st.get("head"), "cat": m.get("cat")}
        sign = json.dumps([pics, facts, m.get("caption")], sort_keys=True)
        if what == "download" and self.store.one("SELECT 1 FROM votes WHERE sign=?", (sign,)):
            return                                       # there is a clearer opinion already
        with self.store as s:
            s.x("DELETE FROM votes WHERE sign=?", (sign,))
            if what in UP:
                s.x("INSERT INTO votes (at, sign, up, pics, facts) VALUES (?, ?, ?, ?, ?)", (time.time(), sign, UP[what], json.dumps(pics), json.dumps({k: v for k, v in facts.items() if v})))
        self.stale = True

    def forget(self, kind=None, key=None):
        """Everything that was clicked. With a point: this one never counts any more; the same call again takes that back."""
        if kind is None:
            self.store.x("DELETE FROM votes")
            self.store.put("taste_off", [])
        else:
            off, x = [list(v) for v in self.store.get("taste_off") or ()], [kind, key]
            self.store.put("taste_off", [v for v in off if v != x] if x in off else [*off, x])
        self.stale = True

    # ------------------------------------------------------------------ learning
    def liked(self):
        """({picture: how much}, where that comes from)"""
        t, q, out, stash = self.settings["taste"], self.store.q, {}, set()

        def add(rows):
            for p, v in rows:
                out[p] = out.get(p, 0.0) + v
                stash.add(p)
        if t["stash"]:
            add((p, 1.0 if r >= 90 else 0.6 if r >= 80 else -0.7) for p, r in q("SELECT id, rating FROM pics WHERE out IS NULL AND rating>0 AND (rating>=80 OR rating<=40)"))
            add((p, min(1.5, 0.5 + 0.35 * n)) for p, n in q("SELECT h.pic, h.n FROM hot h JOIN pics p ON p.id=h.pic WHERE p.out IS NULL"))
        if t["tags"]:
            add((p, 1.0) for p, in q("SELECT DISTINCT x.pic FROM pic_tags x JOIN pics p ON p.id=x.pic WHERE p.out IS NULL AND x.tag IN (%s)" % ",".join("?" * len(t["tags"])), t["tags"]))
        votes = q("SELECT pics, up FROM votes")
        for pics, up in votes if t["votes"] else ():
            for p in json.loads(pics):
                out[p] = out.get(p, 0.0) + up
        return out, {"votes": len(votes), "stash": len(stash)}

    def learn(self, path, version):
        """Counts everything again. In a thread, with a connection of its own: it may have to read every tag of every picture."""
        self.stale = False
        try:
            liked, n = self.liked()
            off, got = {(k, v) for k, v in self.store.get("taste_off") or ()}, ({}, np.zeros(0, np.int64), np.zeros(0, np.float32))
            if liked and self.on():
                if self.lib is None or self.lib["v"] != version:
                    self.lib = dict(self._library(path), v=version)
                got = self._pictures(self.lib, liked, off)
            factors = self._designs(off) if self.settings["taste"]["votes"] else {}
        except Exception:
            self.stale = True
            raise
        with self.lock:
            self.weights, self.ids, self.points = got
            self.factors, self.n, self.at = factors, n, time.time()

    @staticmethod
    def _library(path):
        """Who and what is in which picture: {kind: (place of the picture in ids, number of the point, names of the points)}
        SQLite writes the numbers into texts, which numpy reads at once: a big library has millions of rows, and one by one they take much longer."""
        db = sqlite3.connect("file:%s?mode=ro" % path.replace("?", "%3f").replace("#", "%23"), uri=True, timeout=30)

        def numbers(text):
            return np.fromstring(text, np.int64, sep=",") if text else np.zeros(0, np.int64)

        def pairs(table, what):
            rows = db.execute("SELECT pic, count(*), group_concat(%s) FROM %s GROUP BY pic" % (what, table)).fetchall()
            return np.stack([np.repeat(np.array([r[0] for r in rows], np.int64), np.array([r[1] for r in rows], np.int64)), numbers(",".join(r[2] for r in rows))], 1)

        def column(sql, args=()):
            return np.sort(numbers(db.execute("SELECT group_concat(x) FROM (%s)" % sql, args).fetchone()[0]))
        try:
            ids = column("SELECT id AS x FROM pics WHERE out IS NULL")
            shut = {r[0] for r in db.execute("SELECT id FROM tags WHERE out IS NOT NULL")}
            out, sets = {"ids": ids}, {"tag": pairs("pic_tags", "tag"), "perf": pairs("pic_perfs", "perf"), "pose": pairs("poses", "coalesce(own, bits)")}
            parts = [(p, c) for p in N.PARTS for c in (0, 1)]
            rows = [column("SELECT DISTINCT pic AS x FROM parts WHERE part=? AND covered=?", x) for x in parts]
            sets["part"] = np.concatenate([np.stack([x, np.full(len(x), j)], 1) for j, x in enumerate(rows)])
            b = sets["pose"]
            sets["pose"] = np.concatenate([np.stack([b[:, 0][on], np.full(int(on.sum()), j)], 1) for j in range(len(N.POSES)) for on in [(b[:, 1] >> j & 1).astype(bool)]])
        finally:
            db.close()
        words = {"part": [p + ("+" if c else "") for p, c in parts], "pose": list(N.POSES)}
        for kind, x in sets.items():
            at = np.minimum(np.searchsorted(ids, x[:, 0]), max(0, len(ids) - 1))
            ok = ids[at] == x[:, 0] if len(ids) else np.zeros(len(x), bool)
            if kind == "tag" and shut:
                ok &= ~np.isin(x[:, 1], np.fromiter(shut, np.int64))
            keys, key = np.unique(x[ok, 1], return_inverse=True)
            out[kind] = at[ok].astype(np.int32), key.astype(np.int32), [words[kind][k] if kind in words else int(k) for k in keys]
        return out

    def _pictures(self, lib, liked, off):
        ids = lib["ids"]
        up, total, weights = np.zeros(len(ids)), np.zeros(len(ids)), {}
        if not len(ids):
            return {}, ids, total.astype(np.float32)
        p = np.fromiter(liked, np.int64)
        at = np.minimum(np.searchsorted(ids, p), len(ids) - 1)
        good = ids[at] == p
        up[at[good]] = np.clip(np.fromiter(liked.values(), float), -2, 3)[good]
        more, less = np.maximum(up, 0), np.maximum(-up, 0)
        chosen = {("tag", t) for t in self.settings["taste"]["tags"]}          # a tag that says "I like this" says nothing about the picture itself
        for kind, k in WEIGH.items():
            at, key, names = lib[kind]
            if not len(key):
                continue
            n = np.bincount(key, minlength=len(names)) / len(ids)
            w = self.weight(*(v for x in (more, less) for v in (np.bincount(key, x[at], minlength=len(names)), n * x.sum())))
            w[[j for j, x in enumerate(names) if (kind, x) in off or (kind, x) in chosen]] = 0
            w[np.abs(w) < 0.08] = 0
            weights[kind] = {names[j]: round(float(w[j]), 3) for j in np.flatnonzero(w)}
            # Many weak points must not beat a strong one: their sum is divided by the root of how many there are.
            hit = w[key] != 0
            total += k * np.bincount(at[hit], w[key][hit], minlength=len(ids)) / np.sqrt(np.maximum(1, np.bincount(at[hit], minlength=len(ids))))
        return weights, ids, np.tanh(1.3 * total).astype(np.float32)

    @staticmethod
    def weight(liked, usual, disliked, usually):
        """-1 to 1: how often something was liked and disliked, compared with how often that would have happened by chance."""
        return np.clip(0.5 * np.log((liked + SURE) * (usually + SURE) / ((usual + SURE) * (disliked + SURE))), -1, 1)

    def _designs(self, off):
        seen = {}
        for facts, v in self.store.q("SELECT facts, up FROM votes"):
            for k, x in json.loads(facts).items():
                a = seen.setdefault(k, {}).setdefault(x, [0.0, 0.0])
                a[v < 0] += abs(v)
        # As if everything had been liked and disliked four times before: one click moves it a little, ten clicks a lot.
        return {k: {x: round(min(MOST, max(LEAST, (up + 4) / (down + 4))), 3) for x, (up, down) in d.items() if (k, x) not in off} for k, d in seen.items()}

    # ------------------------------------------------------------------ using it
    def of(self, pics):
        """The taste of these pictures (an array of numbers), -1 to 1; 0 for those it knows nothing about."""
        with self.lock:
            ids, points = self.ids, self.points
        if not len(ids) or not len(pics):
            return np.zeros(len(pics), np.float32)
        at = np.minimum(np.searchsorted(ids, pics), len(ids) - 1)
        return np.where(ids[at] == pics, points[at], 0)

    def factor(self, kind, key):
        """How much more often (or less often) something should come. 1: no opinion."""
        f = self.factors.get(kind, {}).get(key, 1.0) if self.on() else 1.0
        return f if f == 1.0 else math.exp(math.log(f) * self.settings["taste"]["k"])

    def choose(self, rng, kind, options):
        """One of the options by chance, those the user likes more often."""
        options = list(options)
        return rng.choices(options, [self.factor(kind, x) for x in options])[0]

    def table(self, n=16):
        """For the page: what was learned, the strongest first: [kind, key, name, 0 to 1]"""
        name = {"tag": dict(self.store.q("SELECT id, name FROM tags WHERE out IS NULL")), "perf": dict(self.store.q("SELECT id, name FROM perfs WHERE out IS NULL"))}
        all_ = [(kind, k, v * WEIGH[kind]) for kind, w in self.weights.items() for k, v in w.items()]
        all_ += [(kind, k, math.log(v) / math.log(MOST)) for kind, w in self.factors.items() for k, v in w.items() if abs(v - 1) > 0.2]
        rows = sorted(([kind, k, name[kind].get(k) if kind in name else str(k), round(v, 3)] for kind, k, v in all_), key=lambda x: -abs(x[3]))
        rows = [x for x in rows if x[2]]
        off = [[k, v, name[k].get(v, "#%s" % v) if k in name else str(v), 0] for k, v in self.store.get("taste_off") or ()]
        return {"n": self.n, "at": self.at, "up": [x for x in rows if x[3] > 0][:n], "down": [x for x in rows if x[3] < 0][:n], "off": off}
