"""The Swipe tab: one picture, one question, yes or no. Made for the phone."""

import numpy as np

from .brain import FULL

RUN = 8                      # so many times the same question before another one comes
RANGE = {"mix": (0.35, 1.01), "easy": (0.75, 1.01), "teach": (0.3, 0.7)}


class Swipe:
    def __init__(self, svc):
        self.svc = svc

    def _open(self, what, lo, hi, base):
        """Items for one question, near copies only once: (rows, likelihood)."""
        s, b = self.svc, self.svc.brain
        if "tag" in what:
            t = b.tags[what["tag"]]
            m = base & (t.ans[:b.n] == 0) & ~t.has[:b.n]
            P = t.P[:b.n]
        else:
            P, sat, no = s.pp(what["perf"])
            m = base & ~sat & ~no
        r = np.flatnonzero(m & (P >= lo * FULL) & (P < hi * FULL))
        r = r[np.unique(b.stack[r], return_index=True)[1]]
        return r, P[r].astype(np.float32) / FULL

    def cards(self, q, only=None):
        """The next questions: for one tag, for one performer, or a mix of both in small groups."""
        s, b, rng = self.svc, self.svc.brain, np.random.default_rng(int(q.get("seed") or 0))
        n, (lo, hi) = min(60, int(q.get("n") or 24)), RANGE.get(q.get("level"), RANGE["mix"])
        base = b.both((b.fc[:b.n] > 0) & ~b.gone[:b.n] & ~b.skip[:b.n], only)
        if q.get("kind") is not None:
            base &= b.kind[:b.n] == int(q["kind"])
        skip = [r for r in q.get("skip") or () if r < b.n]
        base[skip] = False
        if q.get("tag") or q.get("perf"):
            ask = [{"tag": int(q["tag"])} if q.get("tag") else {"perf": int(q["perf"])}]
            if "tag" in ask[0] and (ask[0]["tag"] not in b.tags or b.tags[ask[0]["tag"]].P is None):
                raise ValueError("this tag is switched off")
        else:
            some = [{"tag": t.id} for t in b.on_tags()]
            who = [{"perf": p} for p, k in s.people.open().items() if k >= 3 and p in s.people.info and not s.people.info[p]["private"]]
            # every tag as often as others, but questions about names in between
            ask = [some[i] for i in rng.permutation(len(some))]
            for k, i in enumerate(rng.permutation(len(who))):
                ask.insert(min(len(ask), 3 * k + 2), who[i])
        out, left, todo = [], 0, list(ask)
        while todo and len(out) < n:
            w = todo.pop(0)
            r, p = self._open(w, lo, hi, base)
            if not len(r):
                continue
            left = max(left, len(r))
            k = n - len(out) if len(ask) == 1 else min(RUN, n - len(out))
            if len(ask) == 1 and q.get("level") != "teach":
                o = np.argsort(-(p + rng.random(len(p)) * 0.25))              # the likely ones first, but not only the same shoot
            else:
                o = rng.permutation(len(r))
            for i in o[:k]:
                out.append(self._card(int(r[i]), w, float(p[i])))
                base[r[i]] = False
            if len(ask) > 1:
                todo.append(w)                                              # its turn comes again
        return {"cards": out, "left": left if len(ask) == 1 else None}

    def _card(self, row, what, p):
        s, b = self.svc, self.svc.brain
        with b.lock:
            st = b.stack[row]
            more = [int(r) for r in np.flatnonzero((b.stack[:b.n] == st) & ~b.gone[:b.n] & ~b.skip[:b.n]) if r != row]
        c = dict(b.item(row), row=row, more=more, p=round(100 * p), **what)
        if "tag" in what:
            t = b.tags[what["tag"]]
            c["name"] = t.name
            if c["kind"] == 1:
                c["at"] = b.moments(row, [t])[t.id]
        else:
            i = s.people.info[what["perf"]]
            c.update(name=i["name"], img=i["img"])
            f = [f for f in s.people.faces(row, 9)["faces"] if not f["perf"]]
            f.sort(key=lambda f: -next((x["p"] for x in f["cand"] if x["id"] == what["perf"]), 0))
            if f:
                c.update(face=f[0]["face"], box=f[0]["box"], t=f[0]["t"])
        return c

    async def do_cards(self, q, only):
        return await self.svc.fast(self.cards, q, only)

    async def do_save(self, q, only):
        """answers: [{rows: [first, near copies...], tag or perf, face, yes}]. Every answer is a step of its own, so each can be taken back."""
        s, out = self.svc, []
        for a in q.get("answers") or ():
            rows, w = [int(r) for r in a["rows"]], {"tag": int(a["tag"])} if a.get("tag") else {"perf": int(a["perf"]), "face": a.get("face")}
            name = s.brain.tags[w["tag"]].name if "tag" in w else s.people.info[w["perf"]]["name"]
            r = await s.decide("swipe", [dict(w, rows=rows, yes=bool(a["yes"]))], (), "%s: %s" % (name, "yes" if a["yes"] else "no"))
            out.append(r["action"])
        return {"actions": out}
