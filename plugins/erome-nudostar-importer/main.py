"""Entry point for the Erome & NudoStar Importer (Stash raw plugin interface).

Stash writes {"server_connection": {...}, "args": {...}} to stdin and reads
{"output": ...} or {"error": "..."} from stdout.
"""

import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import importer  # noqa: E402
import migrate  # noqa: E402
import i18n  # noqa: E402
import plog  # noqa: E402
import watchlist  # noqa: E402
from sites import SiteError, erome, nudostar  # noqa: E402
from stash_api import Stash, StashError  # noqa: E402
from store import Store, default_data_dir  # noqa: E402

VERSION = "0.5.0"
CHECK_TASK = "Check watchlist"


def _items_for(config, site, info, selected):
    if site == "nudostar":
        items = nudostar.model_items(info)
    else:
        items = info["items"]
    if selected:
        wanted = set(selected)
        items = [i for i in items if i["key"] in wanted]
    return items


def _enqueue_entry(stash, store, config, client, site, key, selected, reviewed,
                   organized=False, exclude=None, watch=False):
    """Create one queue entry from a reviewed import. Returns (entry_id, file count)."""
    if site == "nudostar":
        info = nudostar.fetch_model(client, key)
        if not info["count"]:
            info["count"] = nudostar.probe_count(client, key, 1)
        w = store.watch_get("nudostar", info["slug"])
        info["folder"] = (w or {}).get("folder") or info["slug"]
    else:
        info = erome.fetch_album(client, key)
    items = _items_for(config, site, info, selected)
    if not items:
        raise ValueError(i18n.tr("No files selected.", "Keine Dateien ausgewählt."))
    reviewed = dict(reviewed)
    studio = reviewed.get("studio")
    if studio and studio.get("per_album"):
        # "uploader per album" (multi-album import): each album gets its own uploader
        reviewed["studio"] = None
        if studio.get("action") != "skip" and info.get("user"):
            st = importer._status(stash, store, "studio", info["user"])
            reviewed["studio"] = None if st["action"] == "skip" else st  # skip = "always ignore"
    importer.remember_mappings(store, reviewed)
    payload = importer.build_payload(config, site, info, items, reviewed,
                                     organized=organized, exclude=exclude)
    # unique queue key per manual import (several partial imports of one model/album)
    source = "%s#manual-%d" % (payload["source_url"], int(time.time() * 1000))
    entry_id = store.enqueue(site, source, payload["title"], payload)
    if watch and site == "nudostar":
        store.watch_upsert("nudostar", info["slug"], label=info["name"])
    return entry_id, len(items)


def handle(mode, args, stash, store, config, data_dir):
    if mode in ("ping", "env"):
        return {
            "version": VERSION,
            "problems": config.problems(),
            "imagePath": config.image_path,
            "videoPath": config.video_path,
            "uploaderAs": config.uploader_as,
            "markerTag": config.marker_tag,
            "autoCreateTags": config.auto_create_tags,
            "skipVideos": config.skip_videos,
            "dataDir": data_dir,
            "queue": {s: n for s, n in store.db.execute(
                "SELECT status, count(*) FROM queue GROUP BY status")},
            "watchlist": store.db.execute("SELECT count(*) FROM watchlist").fetchone()[0],
            "history": store.db.execute("SELECT count(*) FROM history").fetchone()[0],
        }

    if mode == "preview":
        return importer.preview_url(stash, store, config, args.get("input", ""),
                                    int(args.get("page") or 1))

    if mode == "review":
        return importer.review(stash, store, config, args["draft"])

    if mode == "preview_many":
        return importer.preview_albums(store, config, args.get("keys") or [])

    if mode == "enqueue":
        config.require()
        entry_id, files = _enqueue_entry(
            stash, store, config, config.client(), args["site"], args["key"],
            args.get("selected"), args["reviewed"], organized=args.get("organized"),
            exclude=args.get("exclude"), watch=args.get("watch"))
        # process only this import, not everything else that may wait in the queue
        job = stash.run_task(importer.PROCESS_TASK, {"mode": "process", "ids": str(entry_id)})
        return {"entry_id": entry_id, "job_id": job, "files": files}

    if mode == "enqueue_many":
        # several erome albums reviewed together: one queue entry (= gallery) per album,
        # one download task for all of them (so Stash scans once)
        config.require()
        client = config.client()
        ids, files, errors = [], 0, []
        for a in args.get("albums") or []:
            try:
                entry_id, n = _enqueue_entry(
                    stash, store, config, client, args.get("site") or "erome", a["key"],
                    a.get("selected"), a["reviewed"], organized=a.get("organized"),
                    exclude=a.get("exclude"))
                ids.append(str(entry_id))
                files += n
            except (ValueError, SiteError) as exc:
                errors.append("%s: %s" % (a.get("key"), exc))
                plog.warning("Album %s: %s" % (a.get("key"), exc))
        if not ids:
            raise ValueError(i18n.tr("Nothing queued. ", "Nichts eingereiht. ") + "; ".join(errors[:3]))
        job = stash.run_task(importer.PROCESS_TASK, {"mode": "process", "ids": ",".join(ids)})
        return {"entry_ids": ids, "job_id": job, "files": files, "errors": errors}

    if mode == "start_queue":
        ids = [str(r["id"]) for r in store.queue_entries(["pending", "downloading"], 10000)]
        if not ids:
            raise ValueError(i18n.tr("No waiting entries.", "Keine wartenden Einträge."))
        return {"job_id": stash.run_task(importer.PROCESS_TASK,
                                         {"mode": "process", "ids": ",".join(ids)})}

    if mode == "queue_list":
        rows = store.queue_entries(limit=int(args.get("limit") or 200))
        for r in rows:
            p = r.pop("payload")
            r["files"] = len(p.get("items") or [])
            r["lazy"] = bool(p.get("lazy"))
            r["errors"] = len(p.get("errors") or [])
            r["excluded"] = len(p.get("exclude") or {})
        return rows

    if mode == "queue_delete":
        if args.get("id") is not None:
            store.delete_queue(entry_id=int(args["id"]))
        else:
            store.delete_queue(statuses=args.get("statuses") or ["done"])
        return {"ok": True}

    if mode == "queue_retry":
        ids = []
        for row in store.queue_entries(["failed", "downloading", "downloaded"], 10000):
            if args.get("id") is None or row["id"] == int(args["id"]):
                store.update_queue(row["id"], "pending", message="")
                ids.append(str(row["id"]))
        if not ids:
            return {"job_id": None}
        return {"job_id": stash.run_task(importer.PROCESS_TASK,
                                         {"mode": "process", "ids": ",".join(ids)})}

    if mode == "watch_list":
        rows = store.watch_list()
        for r in rows:
            r.pop("seen", None)  # can be thousands of album ids; UI only needs the count
        return rows

    if mode == "watch_add":
        site = args["site"]
        key = args["key"].strip()
        if site == "nudostar":
            key = nudostar.slugify(key)
        else:
            parsed = erome.parse_url(key)
            if parsed and parsed["type"] == "user":
                key = parsed["user"]
            elif parsed and parsed["type"] == "album":
                site, key = watchlist.ALBUM_SITE, parsed["id"]
        if not key:
            raise ValueError(i18n.tr("Empty name", "Leerer Name"))
        status = store.watch_upsert(site, key, label=args.get("label") or key,
                                    folder=args.get("folder") or key,
                                    last_num=args.get("lastNum"),
                                    baseline_pending=bool(args.get("onlyNew")))
        return {"status": status, "key": key}

    if mode == "watch_set":
        fields = {}
        for k in ("enabled", "folder", "label", "last_num"):
            if k in args:
                fields[k] = args[k]
        if "enabled" in fields:
            fields["enabled"] = 1 if fields["enabled"] else 0
        store.watch_set(args["site"], args["key"], **fields)
        return {"ok": True}

    if mode == "watch_remove":
        store.watch_delete(args["site"], args["key"])
        return {"ok": True}

    if mode == "watch_check_now":
        # count-only check of single entries, synchronous (no Stash job)
        return watchlist.check(store, config, args.get("only") or [])

    if mode == "watch_run":
        task_args = {"mode": "check_watchlist"}
        if args.get("only"):
            task_args["only"] = json.dumps(args["only"])
        return {"job_id": stash.run_task(CHECK_TASK, task_args)}

    if mode == "migrate_analyze":
        return migrate.analyze(data_dir, args.get("filename") or "upload", args["data"])

    if mode == "migrate_apply":
        return migrate.apply(store, data_dir, args.get("options") or {})

    if mode == "mappings_list":
        return store.list_mappings()

    if mode == "mapping_delete":
        store.delete_mapping(args["kind"], args["source"])
        return {"ok": True}

    # ------------------------------------------------------------ tasks
    if mode == "process":
        ids = [int(i) for i in str(args.get("ids") or "").split(",") if i.strip()]
        if not ids:
            # started by hand from Stash's task list: process all waiting entries
            ids = [r["id"] for r in store.queue_entries(["pending", "downloading"], 10000)]
        if not ids:
            return {"processed": 0}
        return importer.process_queue(stash, store, config, entry_ids=ids)

    if mode == "finalize":
        return importer.finalize(stash, store, config)

    if mode in ("check_watchlist", "download_watchlist"):
        only = args.get("only")
        if isinstance(only, str) and only:
            only = json.loads(only)
        if mode == "check_watchlist":
            return watchlist.check(store, config, only or None)
        return watchlist.download(stash, store, config, only or None)

    raise ValueError("Unknown mode: %s" % mode)


def main():
    raw = sys.stdin.read()
    data = json.loads(raw or "{}")
    args = data.get("args") or {}
    mode = args.get("mode") or "ping"
    store = None
    try:
        stash = Stash(data.get("server_connection") or {})
        env = stash.environment()
        i18n.set_language(env.get("language"))
        config = importer.Config(env)
        data_dir = (env["settings"].get("dataPath") or "").strip() or \
            default_data_dir(stash.config_dir, stash.plugin_dir)
        store = Store(data_dir)
        output = handle(mode, args, stash, store, config, data_dir)
        print(json.dumps({"output": output}))
    except (ValueError, SiteError, StashError) as exc:
        plog.error("%s: %s" % (mode, exc))
        print(json.dumps({"error": str(exc)}))
    except Exception as exc:  # unexpected: log the traceback too
        plog.error(traceback.format_exc())
        print(json.dumps({"error": "%s: %s" % (type(exc).__name__, exc)}))
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()
