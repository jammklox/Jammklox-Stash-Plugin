"""Stash's saved filters: from the form in which its pages save them to what the server wants, and which pictures they match.

condition() and convert() are the same as in Tag Review (filters.py), which was compared with Stash's own pages. Here a filter
decides what CWG may use, so one with a condition that cannot be answered is refused, never used without it.
"""

import re

MODES = {"IMAGES": "ImageFilterType", "PERFORMERS": "PerformerFilterType", "GALLERIES": "GalleryFilterType", "STUDIOS": "StudioFilterType", "TAGS": "TagFilterType"}
# With a filter for performers (tags, ...), Stash is asked for them first and then for the pictures that belong to them.
FIRST = {"PERFORMERS": ("findPerformers", "performer_filter", "performers"), "GALLERIES": ("findGalleries", "gallery_filter", "galleries"),
         "STUDIOS": ("findStudios", "studio_filter", "studios"), "TAGS": ("findTags", "tag_filter", "tags")}
MANY = 2000                  # ids in one question
OURS = ("Color", "Aspect ratio")      # conditions of the filter plugins in this list: Stash itself cannot answer them
TWICE = ("DuplicationCriterionInput", "PHashDuplicationCriterionInput")
RESOLUTION = {"144p": "VERY_LOW", "240p": "LOW", "360p": "R360P", "480p": "STANDARD", "540p": "WEB_HD", "720p": "STANDARD_HD", "1080p": "FULL_HD",
              "1440p": "QUAD_HD", "1920p": "VR_HD", "4k": "FOUR_K", "5k": "FIVE_K", "6k": "SIX_K", "7k": "SEVEN_K", "8k": "EIGHT_K", "huge": "HUGE"}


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
        return {"modifier": m, "value": "" if v is None else str(v)}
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
    """Conditions of a saved filter as input of type typ, and the names of those that cannot be used."""
    out, unknown, fields = {}, [], types[typ]
    for name, c in (saved or {}).items():
        try:
            if name == "custom_fields" and name in fields:
                unknown += [f["field"] for f in c if f.get("field") in OURS]
                out[name] = c
            elif name == "folder":
                out.setdefault("files_filter", {})["parent_folder"] = condition(name, "HierarchicalMultiCriterionInput", c, types)
            else:
                out[name] = condition(name, fields[name], c, types, star)
        except (KeyError, ValueError, TypeError):
            unknown.append(name)
    return out, unknown


class Filters:
    def __init__(self, stash):
        self.stash, self.types, self.star = stash, {}, 20

    async def _types(self):
        if not self.types:
            names = sorted(set(MODES.values())) + list(TWICE)
            d = await self.stash.gql("{ configuration { ui } %s }" % " ".join('%s: __type(name: "%s") { inputFields { name type { name ofType { name } } } }' % (n, n) for n in names))
            self.star = 10 if ((d["configuration"]["ui"] or {}).get("ratingSystemOptions") or {}).get("type") == "decimal" else 20
            self.types = {n: {f["name"]: f["type"]["name"] or (f["type"].get("ofType") or {}).get("name") for f in d[n]["inputFields"] or ()} for n in names if d.get(n)}
        return self.types

    async def table(self):
        """Stash's saved filters that say something about pictures: [{key, name, mode, bad}]. bad: conditions that cannot be used."""
        types, out = await self._types(), []
        for f in (await self.stash.gql("{ findSavedFilters { id mode name object_filter } }"))["findSavedFilters"]:
            if f["mode"] in MODES and MODES[f["mode"]] in types:
                out.append({"key": str(f["id"]), "name": f["name"], "mode": f["mode"], "bad": convert(types, MODES[f["mode"]], f["object_filter"], self.star)[1]})
        order = list(MODES)
        return sorted(out, key=lambda x: (order.index(x["mode"]), x["name"].lower()))

    async def ids(self, key):
        """The pictures one saved filter matches. None: it no longer exists, or it has a condition that cannot be used."""
        types = await self._types()
        f = next((x for x in (await self.stash.gql("{ findSavedFilters { id mode name find_filter { q } object_filter } }"))["findSavedFilters"] if str(x["id"]) == str(key)), None)
        if f is None or f["mode"] not in MODES or MODES[f["mode"]] not in types:
            return None
        c, unknown = convert(types, MODES[f["mode"]], f["object_filter"], self.star)
        text = (f.get("find_filter") or {}).get("q") or None
        if unknown:
            return None
        if f["mode"] == "IMAGES":
            return await self.stash.ids(c, text)
        query, arg, field = FIRST[f["mode"]]
        d = await self.stash.gql("query($c: %s, $q: String) { %s(filter: {per_page: -1, q: $q}, %s: $c) { %s { id } } }" % (MODES[f["mode"]], query, arg, field), {"c": c, "q": text})
        own, out = [str(x["id"]) for x in d[query][field]], set()
        for i in range(0, len(own), MANY):
            out |= await self.stash.ids({field: {"modifier": "INCLUDES", "value": own[i:i + MANY]}})
        return out
