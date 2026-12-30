"""Stash's saved filters, applied to the pictures and scenes here.

The page sends keys: the number of a saved filter, or a quick one like "-tags" (without tags). Stash itself decides
what matches, so a filter means the same here as on Stash's own pages. It is asked once, when a filter is chosen, and
the answer stays until the filter is chosen again. That is on purpose: a picture that gets its first tag here would
otherwise drop out of "without tags" before the next tag has been checked.
"""

import asyncio
import re
import time

import numpy as np

from .colors import split

QUICK = {"-tags": {"is_missing": "tags"}, "-performers": {"is_missing": "performers"}, "-galleries": {"is_missing": "galleries"},
         "-studio": {"is_missing": "studio"}, "-organized": {"organized": False}}
# Quick ones that only this plugin can answer ("=inbox", "=faceless") are functions in Filters.local.
# What a saved filter was made for -> the type of its conditions, in the order in which the page lists them.
MODES = {"IMAGES": "ImageFilterType", "SCENES": "SceneFilterType", "PERFORMERS": "PerformerFilterType", "GALLERIES": "GalleryFilterType", "STUDIOS": "StudioFilterType",
         "TAGS": "TagFilterType", "GROUPS": "GroupFilterType", "MOVIES": "GroupFilterType", "SCENE_MARKERS": "SceneMarkerFilterType"}
# With a filter for performers (tags, ...), Stash is asked for them first and then for the pictures and scenes that belong to them. Its
# performers_filter would do that in one step, but there Stash 0.32 finds nothing with some conditions (born after ...).
FIRST = {"PERFORMERS": ("findPerformers", "performer_filter", "performers"), "GALLERIES": ("findGalleries", "gallery_filter", "galleries"),
         "STUDIOS": ("findStudios", "studio_filter", "studios"), "TAGS": ("findTags", "tag_filter", "tags"),
         "GROUPS": ("findGroups", "group_filter", "groups"), "MOVIES": ("findGroups", "group_filter", "groups"),
         "SCENE_MARKERS": ("findSceneMarkers", "scene_marker_filter", "scene_markers")}
MANY = 2000                  # ids in one question
TWICE = ("DuplicationCriterionInput", "PHashDuplicationCriterionInput")
RESOLUTION = {"144p": "VERY_LOW", "240p": "LOW", "360p": "R360P", "480p": "STANDARD", "540p": "WEB_HD", "720p": "STANDARD_HD", "1080p": "FULL_HD",
              "1440p": "QUAD_HD", "1920p": "VR_HD", "4k": "FOUR_K", "5k": "FIVE_K", "6k": "SIX_K", "7k": "SEVEN_K", "8k": "EIGHT_K", "huge": "HUGE"}
LANGUAGE = {"Deutsche": "de", "English": "en", "Espa\u00f1ol": "es", "Fran\u00e7ais": "fr", "Italiano": "it", "\u65e5\u672c": "ja", "\ud55c\uad6d\uc778": "ko",
            "Holand\u00e9s": "nl", "Portugu\u00eas": "pt", "\u0420\u0443\u0441\u0441\u043a\u0438\u0439": "ru", "Unknown": "00"}


def _ids(v):
    return [str(x["id"] if isinstance(x, dict) else x) for x in v or ()]


def _enums(v):
    """"Transgender Female" -> TRANSGENDER_FEMALE"""
    return [re.sub(r"[ -]", "_", str(x)).upper() for x in (v if isinstance(v, list) else [v]) if x]


def condition(field, typ, c, types, star=20):
    """One condition as Stash's pages save it -> as Stash's server wants it. Mirrors ui/v2.5/src/models/list-filter/criteria."""
    c = c if isinstance(c, dict) else {"value": c}
    v, m = c.get("value"), c.get("modifier")
    a, b = (v.get("value"), v.get("value2")) if isinstance(v, dict) else (v, c.get("value2"))
    if typ == "Boolean":
        return str(v).lower() == "true"
    if typ == "String":
        return "" if v is None else str(v)
    if typ in ("IntCriterionInput", "FloatCriterionInput", "HierarchicalCountInput"):
        a, b = (None if x in (None, "") else float(x) if typ[0] == "F" else int(float(x)) for x in (a, b))
        if field == "rating100" and not isinstance(v, dict):           # saved before Stash 0.24: stars, not percent
            a, b = (a or 0) * star, None
        return dict({"modifier": m, "value": a or 0}, **({} if b is None else {"value2": b}))
    if typ in ("DateCriterionInput", "TimestampCriterionInput"):
        a, b = (re.sub(r"^(\d{4}-\d\d-\d\d) (\d\d:\d\d)", r"\1T\2", str(x or "").strip()) for x in (a, b))
        return dict({"modifier": m, "value": a}, **({"value2": b} if b else {}))
    if typ == "StringCriterionInput":
        return {"modifier": m, "value": LANGUAGE.get(v, v) if field == "captions" else "" if v is None else str(v)}
    if typ in ("MultiCriterionInput", "HierarchicalMultiCriterionInput"):
        v = v if isinstance(v, dict) else {"items": v}
        out, no = {"modifier": m, "value": _ids(v.get("items"))}, _ids(v.get("excluded"))
        if no and m in ("INCLUDES", "INCLUDES_ALL", "EXCLUDES"):
            out["excludes"] = no
        if typ[0] == "H":
            out["depth"] = 0 if m == "EQUALS" else v.get("depth") or 0
        return out
    if typ == "GenderCriterionInput":
        return {"modifier": m, "value_list": _enums(v)}
    if typ == "CircumcisionCriterionInput":
        return {"modifier": m, "value": _enums(v)}
    if typ == "OrientationCriterionInput":
        return {"value": _enums(v)}
    if typ == "ResolutionCriterionInput":
        return {"modifier": m, "value": RESOLUTION.get(str(v).lower(), v)}
    if typ == "PhashDistanceCriterionInput":
        return dict({"modifier": m, "value": str(a or "")}, **({"distance": int(v["distance"])} if isinstance(v, dict) and v.get("distance") else {}))
    if typ == "StashIDCriterionInput":
        v = v if isinstance(v, dict) else {"stashID": v}
        return {"modifier": m, "endpoint": v.get("endpoint") or "", "stash_id": v.get("stashID") or v.get("stash_id") or ""}
    if typ in TWICE:
        v = v if isinstance(v, dict) else {"phash": str(v).lower() == "true"} if v is not None else {k: x for k, x in c.items() if k not in ("value", "modifier")}
        if "phash" in v and "phash" not in types.get(typ, ()):
            v = dict(v, duplicated=v["phash"])                         # Stash before 0.31
        return {k: x for k, x in v.items() if k in types.get(typ, ()) and x is not None}
    raise ValueError(typ)


def convert(types, typ, saved, star=20):
    """Conditions of a saved filter as input of type typ, and the names of those this Stash does not know (its own pages ignore them too)."""
    out, unknown, fields = {}, [], types[typ]
    for name, c in (saved or {}).items():
        if name == "movies" and "groups" in fields:
            name = "groups"
        try:
            if name == "custom_fields" and name in fields:
                out[name] = c
            elif name == "folder":
                out.setdefault("files_filter", {})["parent_folder"] = condition(name, "HierarchicalMultiCriterionInput", c, types)
            else:
                out[name] = condition(name, fields[name], c, types, star)
        except (KeyError, ValueError, TypeError):
            unknown.append(name)
    return out, unknown


class Gone(ValueError):
    """Somebody has deleted this filter in Stash."""

    def __init__(self, key):
        super().__init__("this filter no longer exists in Stash")
        self.key = key


class Filters:
    def __init__(self, stash, brain):
        self.stash, self.brain, self.lock = stash, brain, asyncio.Lock()
        self.types, self.star = {}, 20               # input types of this Stash: {type: {field: type}}; percent per star
        self.sets, self.kept = {}, (None, None)      # key -> {"name", "mode", "at", "unknown", "has": {kind: bool per id}}
        self.colors = None                           # knows how much of which color everything has
        self.local = {}                              # key -> function that gives {kind: ids}

    async def _types(self):
        if not self.types:
            names = sorted(set(MODES.values())) + list(TWICE)
            d = await self.stash.gql("{ configuration { ui } %s }" % " ".join('%s: __type(name: "%s") { inputFields { name type { name ofType { name } } } }' % (n, n) for n in names))
            self.star = 10 if ((d["configuration"]["ui"] or {}).get("ratingSystemOptions") or {}).get("type") == "decimal" else 20
            self.types = {n: {f["name"]: f["type"]["name"] or (f["type"].get("ofType") or {}).get("name") for f in d[n]["inputFields"] or ()} for n in names if d.get(n)}
        return self.types

    async def saved(self):
        """Stash's saved filters that say something about pictures or scenes: {key: filter}."""
        d = await self.stash.gql("{ findSavedFilters { id mode name find_filter { q } object_filter } }")
        return {str(f["id"]): f for f in d["findSavedFilters"] if f["mode"] in MODES}

    async def table(self):
        order = list(MODES)
        lst = [{"key": k, "name": f["name"], "mode": f["mode"]} for k, f in (await self.saved()).items()]
        return sorted(lst, key=lambda x: (order.index(x["mode"]), x["name"].lower()))

    async def _ask(self, key, saved):
        """Ask Stash what one filter matches."""
        if key in self.local:
            return self._keep(key, "", [], await asyncio.to_thread(self.local[key]))
        if key in QUICK:
            return self._keep(key, "", [], {k: await self.stash.ids(k, QUICK[key]) for k in (0, 1)})
        types, f = await self._types(), saved[key]
        name, mode, text = f["name"], f["mode"], (f.get("find_filter") or {}).get("q") or None
        if MODES[mode] not in types:
            raise ValueError("this version of Stash cannot use the filter \u201c%s\u201d" % name)
        c, unknown = convert(types, MODES[mode], f["object_filter"], self.star)
        if mode not in FIRST:
            kind = int(mode == "SCENES")
            c, colors = split(c)                                       # from the color filter in the sidebar: Stash does not know it
            ids = await self.stash.ids(kind, c, text)
            if colors:
                ids = await asyncio.to_thread(self.colors.matching, kind, ids, colors)
            return self._keep(name, mode, unknown, {kind: ids})
        query, arg, field = FIRST[mode]
        d = await self.stash.gql("query($c: %s, $q: String) { %s(filter: {per_page: -1, q: $q}, %s: $c) { %s { %s } } }" % (
            MODES[mode], query, arg, field, "scene { id }" if mode == "SCENE_MARKERS" else "id"), {"c": c, "q": text})
        if mode == "SCENE_MARKERS":
            return self._keep(name, mode, unknown, {1: {int(x["scene"]["id"]) for x in d[query][field]}})
        own, ids = [str(x["id"]) for x in d[query][field]], {k: set() for k in (0, 1) if field in types[MODES[("IMAGES", "SCENES")[k]]]}
        for k in ids:
            for i in range(0, len(own), MANY):
                ids[k] |= await self.stash.ids(k, {field: {"modifier": "INCLUDES", "value": own[i:i + MANY]}})
        return self._keep(name, mode, unknown, ids)

    @staticmethod
    def _keep(name, mode, unknown, ids):
        has = {}
        for k, s in ids.items():
            has[k] = np.zeros(max(s, default=0) + 2, bool)             # the last place stands for all higher numbers
            has[k][list(s)] = True
        return {"name": name, "mode": mode, "unknown": unknown, "has": has, "at": time.time()}

    async def use(self, keys, age=None):
        """Find out what matches these filters, if that is not known yet or was found out more than age seconds ago."""
        async with self.lock:
            need = [k for k in keys if k not in self.sets or age is not None and time.time() - self.sets[k]["at"] >= age]
            quick = QUICK.keys() | self.local.keys()
            saved = await self.saved() if any(k not in quick for k in need) else {}
            for k in need:
                if k not in quick and k not in saved:
                    self.sets.pop(k, None)
                    raise Gone(k)
                self.sets[k] = await self._ask(k, saved)

    async def pick(self, keys, age=None):
        """The rows that match these filters. None: no filter chosen."""
        if not keys:
            return None
        await self.use(keys, age)
        return await asyncio.to_thread(self.mask, keys)

    def mask(self, keys):
        """Which rows match all of them (None: no filter chosen). A filter for pictures leaves out the scenes, unless one for
        scenes is chosen as well: then the pictures have to match the first and the scenes the second."""
        if not keys:
            return None
        b, sets = self.brain, [self.sets[k] for k in keys]
        with b.lock:
            n = b.n
            sig = (n, tuple(sorted((k, s["at"]) for k, s in zip(keys, sets))))
            if self.kept[0] == sig:
                return self.kept[1]
            kind, ids, out = b.kind[:n], b.id[:n], np.zeros(n, bool)
            for k in {k for s in sets if len(s["has"]) == 1 for k in s["has"]} or (0, 1):
                m = kind == k
                for s in sets:
                    if k in s["has"]:
                        has = s["has"][k]
                        m &= has[np.minimum(ids, len(has) - 1)]
                out |= m
        self.kept = (sig, out)
        return out

    def info(self, keys):
        """For the page: what is chosen, how much matches, and how much of that has been scanned."""
        b, m = self.brain, self.mask(keys)
        out = {"used": [{"key": k, "name": self.sets[k]["name"], "mode": self.sets[k]["mode"], "at": self.sets[k]["at"], "unknown": self.sets[k]["unknown"]} for k in keys]}
        if m is not None:
            with b.lock:
                m = m & ~b.gone[:len(m)] & ~b.skip[:len(m)]
                out.update(match=int(m.sum()), scanned=int((m & (b.fc[:len(m)] > 0)).sum()))
        return out
