"""The Check tab: tags and names that Stash has already, and where the AI does not agree."""

import numpy as np

from .brain import FULL

DOUBT = 0.2                  # below this the AI does not agree


class Check:
    def __init__(self, svc):
        self.svc = svc

    def pool(self, tags, perf, only=None):
        """What there is to check for one tag or one performer: (rows, likelihood as in Brain)."""
        s, b = self.svc, self.svc.brain
        if tags:
            return b.old(tags[0], only)
        rows, p = s.people.doubt({perf}).get(perf, (np.zeros(0, np.int64), np.zeros(0)))
        m = s.persons.visible(rows, only) & (b.fc[rows] > 0)
        return rows[m], np.round(p[m] * FULL).astype(np.uint16)

    def table(self, only=None):
        """How many of the user's own tags and names does the AI doubt? again: the share it would have found itself. If that is low, its doubt means little."""
        s, b, tags, names = self.svc, self.svc.brain, [], []

        def line(i, name, p):
            return {"id": i, "name": name, "own": len(p), "doubt": int((p < DOUBT).sum()), "again": round(100 * float((p >= 0.5).mean()))}
        for t in b.on_tags():
            rows, p = b.old(t.id, only)
            if len(rows):
                tags.append(line(t.id, t.name, p / FULL))
        for i, (rows, p) in s.people.doubt().items():
            p = p[s.persons.visible(rows, only)]
            if len(p) and i in s.people.info:
                names.append(line(i, s.people.info[i]["name"], p))
        return {k: sorted(v, key=lambda x: (x["again"] < 50, -x["doubt"], -x["own"])) for k, v in (("tags", tags), ("people", names))}

    async def do_table(self, q, only):
        return await self.svc.fast(self.table, only)

    async def do_save(self, q, only):
        """keep: stacks where the tag (or name) is right. drop: it is removed there. The AI learns from both."""
        s, tag, perf = self.svc, q.get("tag"), q.get("perf")
        what = {"tag": int(tag)} if tag else {"perf": int(perf)}
        groups = {k: [[int(r) for r in g] for g in q.get(k) or ()] for k in ("keep", "drop")}
        votes = [dict(what, rows=g, yes=k == "keep") for k in groups for g in groups[k]]
        drop = [dict(what, rows=g) for g in groups["drop"]]
        name = s.brain.tags[int(tag)].name if tag else s.people.info[int(perf)]["name"]
        return await s.decide("check", votes, (), "%s checked: %d right, %d removed" % (name, *(sum(len(g) for g in groups[k]) for k in ("keep", "drop"))), drop)
