"""Entry point for the Image Duplicate Checker (Stash raw plugin interface).

Stash writes {"server_connection": {...}, "args": {...}} to stdin and reads
{"output": ...} or {"error": "..."} from stdout.

Modes:
  scan          task "Find duplicate images": load every image phash, group, save
  env           status, settings, summary of the last search (UI polls this while a search runs)
  groups        one page of open groups, sorted
  merge         copy metadata into the kept image, delete the others
  delete        delete images (no merge)
  ignore        mark a group "not duplicates"
  clear_ignored forget every "not duplicates" decision
  generate      start Stash's generate task for missing image phashes
"""

import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import grouping  # noqa: E402
import i18n  # noqa: E402
import merge  # noqa: E402
import plog  # noqa: E402
from i18n import tr  # noqa: E402
from stash_api import Stash, StashError  # noqa: E402
from store import Store, default_data_dir, group_key, open_groups  # noqa: E402

VERSION = "0.1.0"
DEFAULT_DISTANCE = 4
MAX_DISTANCE = 16


def _bool(value, default=False):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _distance(value, default=DEFAULT_DISTANCE):
    try:
        d = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(0, min(MAX_DISTANCE, d))


def suggested_keep(ids, info):
    """Best image of a group: most pixels, then biggest file, then oldest (lowest id)."""
    def rank(i):
        w, h, size = info[str(i)][:3]
        return (w * h, size, -i)
    return max(ids, key=rank)


def savings(ids, info):
    keep = suggested_keep(ids, info)
    return sum(info[str(i)][2] for i in ids if i != keep and not info[str(i)][3])


# ------------------------------------------------------------------ search
def scan(stash, store, args, settings):
    distance = _distance(args.get("distance"), _distance(settings.get("defaultDistance")))
    skip_same_gallery = _bool(args.get("skip_same_gallery"), _bool(settings.get("skipSameGallery")))
    path = str(args.get("path") or "").strip() or None
    options = {"distance": distance, "skip_same_gallery": skip_same_gallery, "path": path}
    started = time.time()
    plog.info("Searching duplicates: distance %d, skip same gallery %s, path %s"
              % (distance, skip_same_gallery, path or "-"))

    def status(phase, progress, **extra):
        store.set_status(state="running", phase=phase, progress=round(progress, 4),
                         started=started, options=options, **extra)
        plog.progress(progress)

    status("fetch", 0.0)
    last = [0.0]

    def fetch_progress(seen, total):
        if time.time() - last[0] > 1.5 or seen >= total:
            last[0] = time.time()
            status("fetch", 0.5 * seen / max(total, 1), seen=seen, total=total)

    items, info, galleries = [], {}, {}
    n_images = n_without = n_clips = 0
    for img in stash.iter_image_hashes(path=path, with_galleries=skip_same_gallery,
                                       progress=fetch_progress):
        n_images += 1
        image_id = int(img["id"])
        files = img["files"]
        if not files:
            n_clips += 1
            continue
        hashes = [grouping.parse_phash(f[1]) for f in files]
        hashes = [h for h in hashes if h is not None]
        if not hashes:
            n_without += 1
            continue
        for h in hashes:
            items.append((image_id, h))
        first = files[0]
        info[str(image_id)] = [first[2], first[3], sum(f[4] for f in files),
                               1 if any(f[5] for f in files) else 0,
                               "%016x" % hashes[0], len(files)]
        if skip_same_gallery and img["galleries"]:
            galleries[image_id] = img["galleries"]
    fetched = time.time()
    plog.info("Loaded %d images (%d with phash, %d without, %d clips) in %.1fs"
              % (n_images, len(info), n_without, n_clips, fetched - started))

    def group_progress(p):
        if time.time() - last[0] > 1.5:
            last[0] = time.time()
            status("group", 0.5 + 0.5 * p, seen=n_images, total=n_images)

    status("group", 0.5, seen=n_images, total=n_images)
    groups = grouping.find_groups(items, distance, galleries=galleries,
                                  skip_same_gallery=skip_same_gallery,
                                  ignored=store.ignored(), progress=group_progress)
    grouped = {i for g in groups for i in g}
    info = {k: v for k, v in info.items() if int(k) in grouped}
    total_savings = sum(savings(g, info) for g in groups)
    finished = time.time()
    stats = {
        "images": n_images, "with_phash": n_images - n_without - n_clips,
        "without_phash": n_without, "clips": n_clips,
        "groups": len(groups), "images_in_groups": len(grouped),
        "savings": total_savings,
        "fetch_seconds": round(fetched - started, 1),
        "group_seconds": round(finished - fetched, 1),
    }
    store.save_results({"version": 1, "created": finished, "options": options, "stats": stats,
                        "groups": groups, "info": info, "done": [], "removed": []})
    store.set_status(state="done", finished=finished, options=options, stats=stats)
    plog.info("Found %d groups with %d images in %.1fs" % (len(groups), len(grouped), finished - started))
    return stats


# ------------------------------------------------------------------ queries
def summary(store):
    res = store.results()
    if not res:
        return None
    groups = open_groups(res)
    info = res.get("info") or {}
    return {"created": res.get("created"), "options": res.get("options"), "stats": res.get("stats"),
            "open_groups": len(groups),
            "open_savings": sum(savings(ids, info) for _, ids in groups)}


def groups_page(store, args):
    res = store.results()
    if not res:
        return {"total": 0, "groups": []}
    info = res.get("info") or {}
    groups = open_groups(res)
    sort = args.get("sort") or "savings"
    if sort == "count":
        groups.sort(key=lambda g: (-len(g[1]), g[1][0]))
    elif sort == "newest":
        groups.sort(key=lambda g: -max(g[1]))
    elif sort == "oldest":
        groups.sort(key=lambda g: min(g[1]))
    else:
        groups.sort(key=lambda g: (-savings(g[1], info), g[1][0]))
    per_page = max(1, min(200, int(args.get("per_page") or 20)))
    page = max(1, int(args.get("page") or 1))
    chunk = groups[(page - 1) * per_page: page * per_page]
    out = []
    for key, ids in chunk:
        out.append({
            "key": key, "ids": ids, "keep": suggested_keep(ids, info),
            "savings": savings(ids, info),
            # [width, height, size, in_zip, phash, file_count]
            "info": {str(i): info[str(i)] for i in ids},
        })
    return {"total": len(groups), "page": page, "per_page": per_page, "groups": out}


# ------------------------------------------------------------------ dispatch
def handle(mode, args, stash, store, settings, data_dir):
    if mode == "scan":
        try:
            return scan(stash, store, args, settings)
        except Exception as exc:
            store.set_status(state="error", error=str(exc), finished=time.time())
            raise
    if mode in ("env", "ping", "status"):
        return {"version": VERSION, "data_dir": data_dir, "status": store.status(),
                "summary": summary(store), "ignored": len(store.ignored()),
                "settings": {"distance": _distance(settings.get("defaultDistance")),
                             "skip_same_gallery": _bool(settings.get("skipSameGallery"))}}
    if mode == "groups":
        return groups_page(store, args)
    if mode == "merge":
        result = merge.merge(stash, args.get("keep"), args.get("remove") or [],
                             options=args.get("options") or {},
                             delete_file=_bool(args.get("delete_file"), True))
        result["open_groups"] = store.mark_done(
            [args["key"]] if args.get("key") else [], result["removed"])
        return result
    if mode == "delete":
        ids = [str(i) for i in args.get("ids") or []]
        if not ids:
            raise ValueError(tr("No images selected.", "Keine Bilder ausgewählt."))
        merge.destroy(stash, ids, _bool(args.get("delete_file"), True))
        plog.info("Deleted images %s (files: %s)" % (",".join(ids), _bool(args.get("delete_file"), True)))
        keys = [args["key"]] if args.get("key") and _bool(args.get("close_group"), True) else []
        return {"removed": ids, "open_groups": store.mark_done(keys, ids)}
    if mode == "ignore":
        ids = args.get("ids") or []
        if len(ids) < 2:
            raise ValueError(tr("A group needs at least two images.", "Eine Gruppe braucht mindestens zwei Bilder."))
        store.add_ignored(ids)
        return {"open_groups": store.mark_done([args["key"]] if args.get("key") else [])}
    if mode == "dismiss":
        # hide a group for this search only
        return {"open_groups": store.mark_done([args["key"]] if args.get("key") else [])}
    if mode == "clear_ignored":
        return {"cleared": store.clear_ignored()}
    if mode == "generate":
        job = stash.generate_phashes(args.get("ids"))
        plog.info("Started image phash generation (job %s)" % job)
        return {"job": job}
    raise ValueError("Unknown mode: %s" % mode)


def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    args = payload.get("args") or {}
    mode = args.get("mode") or "env"
    try:
        stash = Stash(payload.get("server_connection") or {})
        try:
            env = stash.environment()
        except StashError as exc:
            plog.warning("Could not read settings: %s" % exc)
            env = {"settings": {}, "language": ""}
        i18n.set_language(env.get("language"))
        settings = env.get("settings") or {}
        data_dir = (settings.get("dataPath") or "").strip() or default_data_dir(stash.config_dir)
        store = Store(data_dir)
        output = handle(mode, args, stash, store, settings, data_dir)
        sys.stdout.write(json.dumps({"output": output}))
    except Exception as exc:  # noqa: BLE001 - report every error to Stash/the UI
        plog.error("%s: %s" % (mode, exc))
        plog.debug(traceback.format_exc())
        sys.stdout.write(json.dumps({"error": str(exc)}))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
