"""Numbers for the Statistics tab: what the AI finds, how often it is right, what the answers have changed, what is still open."""

import asyncio
import datetime
import json
import logging
import time
from collections import Counter

import numpy as np

from . import learn as L
from . import people as P_
from .brain import FULL
from .stash import KIND, StashError

log = logging.getLogger("tag-review")
SURE, LIKELY = int(FULL * .75), FULL // 2
KEEP = 60                    # seconds until everything is counted again
PAUSE = 180                  # a longer gap between two saves was a break
MINE = "SELECT %s FROM answers WHERE src != 'rest' UNION SELECT %s FROM person_answers WHERE src != 'rest' UNION SELECT %s FROM not_all"


def acc(right, margin, n):
    return {"right": int(round(100 * right)), "margin": int(np.ceil(100 * margin)), "n": int(n)}


def steps(p, yes):
    """Said and true, in steps of 10 %: [[mean of what the AI said, share that was right, answers], ...]"""
    k = np.minimum((p * 10).astype(int), 9)
    return [[round(100 * float(p[k == i].mean()), 1), round(100 * float(yes[k == i].mean()), 1), int((k == i).sum())] for i in np.unique(k)]


class Stats:
    def __init__(self, svc):
        self.svc, self.last, self.lock = svc, None, asyncio.Lock()

    async def get(self, fresh=False):
        async with self.lock:
            if self.last is None or time.time() - self.last["at"] > (3 if fresh else KEEP):
                d = await self.svc.fast(self._all)
                for k, lib in enumerate(d["library"]):
                    lib["texts"] = await self._described(k, lib["total"])
                self.last = d
            return self.last

    async def _described(self, kind, total):
        """Items with something in Stash's details field. None: unknown."""
        fn, arg = KIND[kind][:2]
        try:
            d = await self.svc.stash.gql('{ %s(%s: {details: {value: "", modifier: NOT_NULL}}, filter: {per_page: 1}) { count } }' % (fn, arg))
            return min(total, d[fn]["count"])
        except StashError as exc:
            log.info("no number of descriptions: %s", exc)
            return None

    def _all(self):
        t0, b, store = time.time(), self.svc.brain, self.svc.store
        with b.lock:
            n = b.n
            there = ~b.gone[:n] & ~b.skip[:n]
            ok, kind, stack, tagged = there & (b.fc[:n] > 0), b.kind[:n].copy(), b.stack[:n].copy(), b.tagged[:n].copy()
        tags, sure, now = self._tags(n, ok, stack)
        people, trust, sure_names, named = self._people(n)
        tagged |= now
        texts = np.zeros(n, bool)
        texts[[r for (r,) in store.q("SELECT row FROM descs WHERE written IN (0, 3)") if r < n]] = True
        lib = []
        for k in (0, 1):
            m = there & (kind == k)
            lib.append(dict({"total": m, "scanned": ok & m, "tagged": m & tagged, "tagged_then": m & (tagged | sure), "named": m & named, "named_then": m & (named | sure_names),
                             "texts_here": m & texts}))
            lib[-1] = {a: int(v.sum()) for a, v in lib[-1].items()}
        rows = np.array([r for (r,) in store.q(MINE % (("row",) * 3)) if r < n], int)
        a = np.array(store.q("SELECT p, yes FROM answers WHERE rep=1 AND src != 'rest' AND p IS NOT NULL ORDER BY id"), float).reshape(-1, 2)
        top = a[a[:, 0] >= .75, 1]
        learned = [t for t in tags if "before" in t]
        weight = sum(t["yes"] + t["no"] for t in learned)
        d = {"at": time.time(), "tags": tags, "people": people, "library": lib, "days": self._days(stack), "unknown": self._unknown(ok),
             "decided": {"items": len(rows), "stacks": len(np.unique(stack[rows])), "week": self._since(stack, 7 * 86400)},
             "added": self._added(), "right": {"tags": [int(top.sum()), len(top)], "names": trust.pop("sure")}, "run": self._run(top),
             "trust": {"tags": steps(a[:, 0], a[:, 1]), "names": trust["names"]},
             "learned": {"tags": len(learned), "answers": weight, "before": round(sum(t["before"] * (t["yes"] + t["no"]) for t in learned) / weight, 1),
                         "now": round(sum(t["now"] * (t["yes"] + t["no"]) for t in learned) / weight, 1)} if weight else None}
        d["waiting"] = {"tags": sum(t["open"] for t in tags), "names": sum(p["open"] for p in people), "items": int((ok & (sure | sure_names)).sum()), "stacks": sum(t["stacks"] for t in tags)}
        d["speed"] = self._speed()
        d["ms"] = round(1000 * (time.time() - t0))
        return d

    def _tags(self, n, ok, stack):
        b, out, sure, now = self.svc.brain, [], np.zeros(n, bool), np.zeros(n, bool)
        said = {t: (y, k - y) for t, y, k in self.svc.store.q("SELECT tag, SUM(yes), COUNT(*) FROM answers WHERE rep=1 AND src != 'rest' GROUP BY tag")}
        for t in b.on_tags():
            with b.lock:                                       # one tag at a time: a page that is asked for meanwhile does not wait
                if t.P is None:
                    continue
                P, has, ans, seen, alone, (yes, no) = t.P[:n], t.has[:n], t.ans[:n], t.seen, t.alone, said.get(t.id, (0, 0))
                hit, own = ok & (P >= SURE), ok & has & (ans == 0)       # own: tagged by somebody who had not seen the AI's opinion
                rows = np.flatnonzero(hit & ~has & (ans == 0))
                p, found = P[rows] / FULL, int(hit.sum())
                own, again = int(own.sum()), int((own & (P >= LIKELY)).sum())
                now |= has | (ans > 0)                       # the second: said yes here, not yet read back from Stash
            sure[rows] = True
            d = dict({"id": t.id, "name": t.name, "found": found, "open": len(rows), "stacks": int(np.count_nonzero(np.bincount(stack[rows]))) if len(rows) else 0,
                      "yes": yes, "no": no, "own": own, "again": again}, **b.quality(t, p))
            y = seen[1] > .5
            if len(y) >= 10 and len(alone) == len(y):          # how many of the same answers would it have got right, without and with learning?
                d["before"], d["now"] = (round(100 * float(((x >= .5) == y).mean()), 1) for x in (alone, seen[0]))
            out.append(d)
        return out, sure, now

    def _people(self, n):
        p, b, store = self.svc.people, self.svc.brain, self.svc.store
        row, perf, prob, sim, known = p.guesses(.5)
        ans = store.q("SELECT row, perf, yes, sim FROM person_answers WHERE src != 'rest' ORDER BY id")
        said = [(r, q, y, L.sigmoid(p.a * P_.SLOPE * (s - P_.HALF) + p.b)) for r, q, y, s in ans if s is not None]
        mine = {(r, q) for r, q, y, _ in ans if y}
        own, named = Counter(), np.zeros(n, bool)
        with p.lock:
            info = {i: v["name"] for i, v in p.info.items() if p.asks(i)}
            for r, ps in p.has.items():
                if ps and r < n:
                    named[r] = True
                    if len(ps) == 1 and p.by_row.get(r):       # one name, and a face to compare it with
                        q = next(iter(ps))
                        own[q] += (r, q) not in mine
        # faces that serve as references find themselves, that proves nothing
        self_ = sim > .995
        fair = np.array([(r, q) not in mine for r, q in zip(row.tolist(), perf.tolist())], bool) & (known == 2)
        again, refs = Counter(perf[fair & ~self_].tolist()), Counter(perf[fair & self_].tolist())
        yes, no = Counter(q for _, q, y, _ in ans if y), Counter(q for _, q, y, _ in ans if not y)
        A = np.array([(r, q, y, float(x)) for r, q, y, x in said], float).reshape(-1, 4)
        with b.lock:
            folder = b.folder[A[:, 0].astype(int)] if len(A) else np.zeros(0, int)
        out, sure = [], prob >= .75
        found = Counter(perf[sure].tolist())
        for q in sorted((set(found) | set(yes) | set(no) | {q for q, c in own.items() if c >= 10}) & info.keys()):
            op, m = prob[sure & (perf == q) & (known == 0)], A[:, 1] == q
            have = own[q] - refs[q]
            d = {"id": int(q), "name": info[q], "found": found[q], "open": len(op), "yes": yes[q], "no": no[q], "own": max(have, again[q]), "again": again[q], "right": None, "margin": None, "n": 0}
            if len(op):
                d.update(acc(*L.quality(op, A[m, 3], A[m, 2], folder[m])))
            out.append(d)
        wait = np.zeros(n, bool)
        wait[[r for r in row[sure & (known == 0) & np.isin(perf, list(info))].tolist() if r < n]] = True
        top = A[A[:, 3] >= .75, 2]
        return out, {"names": steps(A[:, 3], A[:, 2]), "sure": [int(top.sum()), len(top)]}, wait, named

    def _unknown(self, ok, most=12, least=3):
        """People without a name who turn up again and again, each with the biggest picture of the face."""
        p, b = self.svc.people, self.svc.brain
        with p.lock:
            i = np.flatnonzero(p.cluster >= least)
            i = i[self.svc.persons.visible(p.row[i])]
            i = i[ok[np.minimum(p.row[i], len(ok) - 1)]] if len(ok) else i[:0]
            gid, fid = p.gid[i], p.fid[i]
        g, c = np.unique(gid, return_counts=True)
        out = []
        for k in np.argsort(-c, kind="stable")[:most]:
            ids = fid[gid == g[k]][:200].tolist()
            f = self.svc.store.one("SELECT row, box, t FROM faces WHERE id IN (%s) ORDER BY px DESC LIMIT 1" % ",".join("?" * len(ids)), ids)
            if f and c[k] >= least:
                with b.lock:
                    out.append(dict(b.item(f[0]), row=f[0], n=int(c[k]), face={"box": json.loads(f[1]), "t": f[2]}))
        return out

    def _added(self):
        """What this page has put into Stash (and what is still there, as far as undo goes)."""
        q = self.svc.store.q
        c = dict(q("SELECT json_extract(c.value, '$.field'), SUM(json_array_length(c.value, '$.ids')) FROM actions, json_each(actions.changes, '$.add') c "
                   "WHERE undone IS NULL GROUP BY 1"))
        return {"tags": c.get("tag_ids", 0), "names": c.get("performer_ids", 0), "texts": q("SELECT COUNT(*) FROM descs WHERE written=1")[0][0]}

    @staticmethod
    def _run(yes):
        """The longest run of sure suggestions that were all right."""
        cut = np.concatenate([[-1], np.flatnonzero(yes < .5), [len(yes)]])
        return int(np.diff(cut).max() - 1) if len(yes) else 0

    def _since(self, stack, seconds):
        t = time.time() - seconds
        rows = self.svc.store.q("SELECT row FROM answers WHERE src != 'rest' AND ts > ? UNION SELECT row FROM person_answers WHERE src != 'rest' AND ts > ? "
                                "UNION SELECT n.row FROM not_all n JOIN actions a ON a.id=n.act WHERE a.ts > ?", (t, t, t))
        return len(np.unique(stack[[r for (r,) in rows if r < len(stack)]])) if rows else 0

    def _days(self, stack, days=30):
        """Pictures decided on per day; near copies count once."""
        today = datetime.date.today()
        t = time.mktime((today - datetime.timedelta(days=days - 1)).timetuple())
        by = {(today - datetime.timedelta(days=i)).isoformat(): set() for i in range(days - 1, -1, -1)}
        for d, r in self.svc.store.q("SELECT date(ts, 'unixepoch', 'localtime'), row FROM answers WHERE src != 'rest' AND ts >= ? UNION "
                                     "SELECT date(ts, 'unixepoch', 'localtime'), row FROM person_answers WHERE src != 'rest' AND ts >= ? UNION "
                                     "SELECT date(a.ts, 'unixepoch', 'localtime'), n.row FROM not_all n JOIN actions a ON a.id=n.act WHERE a.ts >= ?", (t, t, t)):
            if d in by and r < len(stack):
                by[d].add(int(stack[r]))
        return [[d, len(s)] for d, s in by.items()]

    def _speed(self):
        """Pictures per minute in batch mode, without the breaks. None: not enough to tell."""
        q = self.svc.store.q
        n = Counter(a for a, _ in q("SELECT act, row FROM answers WHERE rep=1 AND src='batch' UNION SELECT act, row FROM person_answers WHERE src='batch' UNION SELECT act, row FROM not_all"))
        last, secs, items = None, 0.0, 0
        for i, ts in q("SELECT id, ts FROM actions WHERE undone IS NULL AND src='batch' ORDER BY id"):
            if last and 0 < ts - last <= PAUSE:
                secs, items = secs + ts - last, items + n[i]
            last = ts
        return round(60 * items / secs, 1) if secs >= 60 and items >= 50 else None
