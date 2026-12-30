"""The Inbox: what has come into Stash lately. It is looked at right away, and what the AI is sure about waits here to be confirmed."""

import time

import numpy as np

from .brain import FULL, pct

SURE, LIKELY = 0.75, 0.3     # ticked at the start | offered as well, not ticked
MORE = 5                     # how many of the likely ones per card
AT_ONCE = 3000               # new items that are looked at in one go; the next ones follow after the next sync


class Inbox:
    def __init__(self, svc):
        self.svc, self.kept, self.tried = svc, (0, None, None), set()

    def start(self):
        """The first time this version runs: everything from now on is new."""
        s = self.svc
        if not s.settings["inbox_from"]:
            s.settings["inbox_from"] = time.time()
            s.store.put("settings", s.settings)

    def rows(self, only=None):
        """New items nobody has dealt with, the newest first."""
        s, b = self.svc, self.svc.brain
        with b.lock:
            n = b.n
            m = (b.created[:n] >= (s.settings["inbox_from"] or np.inf)) & ~b.gone[:n] & ~b.skip[:n]      # without a start nothing is new
            m[[r for r in s.done["inbox"] if r < n]] = False
            r = np.flatnonzero(b.both(m, only))
            return r[np.lexsort((-b.id[r], -b.created[r]))]

    def ids(self):
        """For the quick filter: {kind: ids}."""
        b, r = self.svc.brain, self.rows()
        return {k: {int(i) for i in b.id[r[b.kind[r] == k]]} for k in (0, 1)}

    def hurry(self):
        """Have a look at what is new, at once."""
        s, b = self.svc, self.svc.brain
        if not s.settings["rush"]:
            return
        r = self.rows()
        r = r[b.state[r] == 0][:AT_ONCE]
        faces = {(i, img) for i, img in s.missing_references()} - self.tried if s.settings["faces"] else set()
        if len(faces) <= 60:                                          # more: right after the installation, that is done by the first scan
            self.tried |= faces
        else:
            faces = set()
        if len(r) or faces:
            s.scan.hurry([int(x) for x in r], anyway=bool(faces))

    def _sure(self, rows):
        """Which of these have at least one sure suggestion?"""
        s, b, out = self.svc, self.svc.brain, np.zeros(len(rows), bool)
        with b.lock:
            for t in b.on_tags():
                out |= (t.P[rows] >= SURE * FULL) & ~t.has[rows] & (t.ans[rows] == 0)
        p = s.people
        with p.lock:
            at = [(i, j) for i, r in enumerate(rows.tolist()) for j in p.by_row.get(r, ()) if p.perf[j] == 0]
            if at:
                i, j = np.array(at).T
                for k in np.flatnonzero(p.prob(p.sim[j])[:, 0] >= SURE):
                    r, who = int(rows[i[k]]), int(p.top[j[k], 0])
                    if p.asks(who) and who not in p.has.get(r, ()) and r not in p.deny.get(who, ()):
                        out[i[k]] = True
        return out

    def count(self):
        """For the menu: how many are new, how many of them have something sure to confirm, how many still have to be looked at."""
        b = self.svc.brain
        if time.time() - self.kept[0] > 3 or self.kept[1] != b.version:
            v, r = b.version, self.rows(self.svc.shown())
            seen = r[b.fc[r] > 0]
            self.kept = time.time(), v, {"new": len(r), "clear": int(self._sure(seen).sum()), "waiting": int((b.state[r] == 0).sum())}
        return self.kept[2]

    def page(self, q, only=None):
        """Cards: a picture (with its near copies), what the AI is sure about, and some of what it thinks likely."""
        s, b, p = self.svc, self.svc.brain, self.svc.people
        r = self.rows(only)
        waiting, r = int((b.state[r] == 0).sum()), r[b.fc[r] > 0]
        if q.get("kind") in (0, 1):
            r = r[b.kind[r] == q["kind"]]
        r = r[~np.isin(r, [int(x) for x in q.get("skip") or ()])]
        sure = self._sure(r)
        if q.get("order") == "clear":
            r = r[np.argsort(~sure, kind="stable")]
        with b.lock:
            st, tags = b.stack[r], b.on_tags()
            first = np.sort(np.unique(st, return_index=True)[1])
            lead = [(int(r[i]), [int(x) for x in r[st == st[i]] if x != r[i]]) for i in first[:min(200, int(q.get("n") or 40))]]
            cards = []
            for row, more in lead:
                open_ = sorted(((int(t.P[row]), t) for t in tags if t.P[row] >= LIKELY * FULL and not t.has[row] and not t.ans[row]), key=lambda x: -x[0])
                k = sum(1 for v, _ in open_ if v >= SURE * FULL)
                cards.append(dict(b.item(row), row=row, more=more, created=float(b.created[row]),
                                  tags=[{"id": t.id, "name": t.name, "p": pct(v)} for v, t in open_[:k + MORE]], left=max(0, len(open_) - k - MORE)))
        for x in cards:
            x["who"] = p.faces(x["row"], 3)
            x["has"] = [n for (n,) in s.store.q("SELECT t.name FROM item_tags i JOIN tags t ON t.id=i.tag WHERE i.row=? ORDER BY t.name", (x["row"],))]
        return {"items": cards, "stacks": int(len(first)), "count": int(len(r)), "clear": int(sure.sum()), "waiting": waiting, "from": s.settings["inbox_from"]}

    async def do_page(self, q, only):
        return await self.svc.fast(self.page, q, only)

    async def do_save(self, q, only):
        """cards: [{rows: [first, near copies], yes: tags, no: tags that were unticked, people: [{perf, face, yes}]}]"""
        votes, rows, n = [], [], [0, 0]
        for c in q["cards"]:
            g = [int(r) for r in c["rows"]]
            rows += g
            votes += [{"rows": g, "tag": int(t), "yes": ok} for ok, key in ((True, "yes"), (False, "no")) for t in c.get(key) or ()]
            votes += [{"rows": g, "perf": int(p["perf"]), "face": p.get("face"), "yes": bool(p.get("yes", True))} for p in c.get("people") or ()]
            n[0] += len(c.get("yes") or ())
            n[1] += sum(bool(p.get("yes", True)) for p in c.get("people") or ())
        return await self.svc.decide("inbox", votes, (), "inbox: %d pictures and scenes, %d tags, %d names" % (len(rows), *n), done={"inbox": rows})

    async def do_empty(self, q, only):
        """Nothing in the inbox is new any more. Without go: only how many that would be."""
        r = [int(x) for x in self.rows(only)]
        if not q.get("go"):
            return {"count": len(r)}
        return await self.svc.decide("inbox", (), (), "inbox emptied: %d" % len(r), done={"inbox": r})

    async def do_since(self, q, only):
        """What counts as new: everything from the last so many days (0: from now on)."""
        s = self.svc
        s.settings["inbox_from"], self.kept = time.time() - 86400 * max(0, float(q.get("days") or 0)), (0, None, None)
        s.store.put("settings", s.settings)
        self.hurry()
        return {"from": s.settings["inbox_from"]}
