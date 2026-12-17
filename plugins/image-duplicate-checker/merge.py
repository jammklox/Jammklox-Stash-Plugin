"""Merging duplicate images into the one that is kept, then deleting the others."""

import plog
from i18n import tr

# What a merge copies from the removed images into the kept one.
DEFAULT_OPTIONS = {
    "tags": True,        # union of tags
    "performers": True,  # union of performers
    "galleries": True,   # kept image joins the manual galleries of the removed ones
    "urls": True,        # union of URLs
    "rating": True,      # highest rating
    "organized": True,   # organized if any was organized
    "fill": True,        # title, code, details, photographer, date, studio: only where the kept one is empty
    "o_counter": True,   # add the O-counts of the removed images
}

FILL_FIELDS = ("title", "code", "details", "photographer", "date")

IMAGE_FIELDS = """
  id title code details photographer date rating100 organized o_counter urls
  studio { id } tags { id } performers { id } galleries { id folder { id } files { id } }
  visual_files { ... on ImageFile { id path zip_file { id } }
                 ... on VideoFile { id path zip_file { id } } }
"""


def _ids(obj, key):
    return [str(x["id"]) for x in (obj.get(key) or []) if x and x.get("id") is not None]


def manual_galleries(image):
    """Gallery ids an image can be added to. Folder- and zip-based galleries follow the
    files on disk, and Stash refuses to change them ("cannot change contents of
    folder-based gallery", verified v0.32)."""
    return [str(g["id"]) for g in image.get("galleries") or []
            if g and g.get("id") is not None and not g.get("folder") and not g.get("files")]


def _union(*lists):
    out, seen = [], set()
    for lst in lists:
        for v in lst:
            if v not in seen:
                seen.add(v)
                out.append(v)
    return out


def merge_payload(keep, others, options=None):
    """Build the ImageUpdateInput for `keep`. Pure function.

    Returns (payload, o_count_to_add). Only fields that change are in the payload.
    """
    opts = dict(DEFAULT_OPTIONS)
    opts.update(options or {})
    payload = {"id": str(keep["id"])}

    for opt, key, field in (("tags", "tags", "tag_ids"),
                            ("performers", "performers", "performer_ids")):
        if not opts.get(opt):
            continue
        mine = _ids(keep, key)
        merged = _union(mine, *[_ids(o, key) for o in others])
        if merged != mine:
            payload[field] = merged

    if opts.get("galleries"):
        # gallery_ids replaces the list, so the kept image's own galleries (also the
        # folder-based ones) stay in it; only manual galleries of the others are added
        mine = _ids(keep, "galleries")
        merged = _union(mine, *[manual_galleries(o) for o in others])
        if merged != mine:
            payload["gallery_ids"] = merged

    if opts.get("urls"):
        mine = list(keep.get("urls") or [])
        merged = _union(mine, *[o.get("urls") or [] for o in others])
        if merged != mine:
            payload["urls"] = merged

    if opts.get("rating"):
        ratings = [r for r in [keep.get("rating100")] + [o.get("rating100") for o in others] if r]
        if ratings and max(ratings) != (keep.get("rating100") or 0):
            payload["rating100"] = max(ratings)

    if opts.get("organized") and not keep.get("organized"):
        if any(o.get("organized") for o in others):
            payload["organized"] = True

    if opts.get("fill"):
        for field in FILL_FIELDS:
            if keep.get(field):
                continue
            for o in others:
                if o.get(field):
                    payload[field] = o[field]
                    break
        if not keep.get("studio"):
            for o in others:
                if o.get("studio") and o["studio"].get("id"):
                    payload["studio_id"] = str(o["studio"]["id"])
                    break

    o_add = 0
    if opts.get("o_counter"):
        o_add = sum(int(o.get("o_counter") or 0) for o in others)
    return payload, o_add


def in_zip(image):
    return any((f or {}).get("zip_file") for f in image.get("visual_files") or [])


def load_images(stash, ids):
    data = stash.query("""
        query IDCLoad($ids: [ID!]) {
          findImages(ids: $ids, filter: {per_page: -1}) { images { %s } }
        }""" % IMAGE_FIELDS, {"ids": [str(i) for i in ids]})
    found = {str(img["id"]): img for img in (data.get("findImages") or {}).get("images") or []}
    missing = [str(i) for i in ids if str(i) not in found]
    if missing:
        raise ValueError(tr("These images no longer exist in Stash: ",
                            "Diese Bilder gibt es in Stash nicht mehr: ") + ", ".join(missing))
    return found


def destroy(stash, ids, delete_file):
    if not ids:
        return
    stash.query("""
        mutation IDCDestroy($i: ImagesDestroyInput!) { imagesDestroy(input: $i) }""",
                {"i": {"ids": [str(i) for i in ids], "delete_file": bool(delete_file),
                       "delete_generated": True, "destroy_file_entry": True}})


def merge(stash, keep_id, remove_ids, options=None, delete_file=True):
    """Copy metadata into keep_id, then delete remove_ids. Returns a summary dict."""
    keep_id = str(keep_id)
    remove_ids = [str(i) for i in remove_ids if str(i) != keep_id]
    if not remove_ids:
        raise ValueError(tr("Nothing to remove.", "Nichts zu entfernen."))
    images = load_images(stash, [keep_id] + remove_ids)
    keep = images[keep_id]
    others = [images[i] for i in remove_ids]
    payload, o_add = merge_payload(keep, others, options)
    changed = [k for k in payload if k != "id"]
    if changed:
        stash.query("""
            mutation IDCUpdate($i: ImageUpdateInput!) { imageUpdate(input: $i) { id } }""",
                    {"i": payload})
    for _ in range(min(o_add, 1000)):
        stash.query("mutation IDCO($id: ID!) { imageIncrementO(id: $id) }", {"id": keep_id})
    destroy(stash, remove_ids, delete_file)
    zipped = [i for i in remove_ids if in_zip(images[i])]
    skipped = sorted({str(g["id"]) for o in others for g in o.get("galleries") or []
                      if g and str(g["id"]) not in manual_galleries(o)})
    plog.info("Merged images %s into %s (%s), deleted files: %s" % (
        ",".join(remove_ids), keep_id, ",".join(changed) or "no metadata changes", bool(delete_file)))
    return {"kept": keep_id, "removed": remove_ids, "changed": changed,
            "o_added": min(o_add, 1000), "zip_kept_files": zipped,
            "folder_galleries_skipped": skipped}
