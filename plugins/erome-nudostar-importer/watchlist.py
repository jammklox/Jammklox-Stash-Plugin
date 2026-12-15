"""Watchlist ("Meine Liste"): NudoStar models, erome users and bookmarked erome albums.

check()    - count only: total / already imported / new per entry. Downloads nothing.
download() - optional bulk mode (separate Stash task): queue everything not yet
             imported and download it with automatic metadata (no review).
"""

import time

import importer
import plog
from i18n import tr
from sites import SiteError, erome, nudostar

ALBUM_SITE = "erome-album"


def _select(store, config, only):
    entries = [w for w in store.watch_list() if w["enabled"]]
    if only:
        wanted = {(o["site"], o["key"]) for o in only}
        return [w for w in entries if (w["site"], w["key"]) in wanted]
    entries.sort(key=lambda w: w["last_checked"] or 0)  # least recently checked first
    if config.watch_batch > 0 and len(entries) > config.watch_batch:
        plog.info("Checking %d of %d entries this run (setting 'Watchlist entries per run')."
                  % (config.watch_batch, len(entries)))
        entries = entries[:config.watch_batch]
    return entries


def _user_album_ids(client, user):
    ids = []
    for album_id in erome.iter_user_album_ids(client, user):
        if album_id not in ids:
            ids.append(album_id)
    return ids


# ------------------------------------------------------------------- count
def _count_nudostar(store, client, w):
    slug = w["key"]
    model = nudostar.fetch_model(client, slug)
    total = model["count"] or nudostar.probe_count(client, slug, 1)
    imported = store.count_history("nudostar:%s:" % slug)
    fields = {"total_count": total, "imported_count": imported,
              "new_count": max(0, total - imported)}
    if model["name"] and (not w["label"] or w["label"] == slug):
        fields["label"] = model["name"]
    store.watch_set("nudostar", slug, **fields)
    return tr("%d images, %d imported, %d new", "%d Bilder, %d importiert, %d neu") % (
        total, imported, fields["new_count"])


def _count_erome_user(store, client, w, imported_ids):
    user = w["key"]
    ids = _user_album_ids(client, user)
    seen = set(w["seen"])
    if w["baseline_pending"]:
        seen |= set(ids)
        store.watch_set("erome", user, seen=list(seen), baseline_pending=0)
    imported = sum(1 for i in ids if i in imported_ids)
    new = sum(1 for i in ids if i not in imported_ids and i not in seen)
    store.watch_set("erome", user, total_count=len(ids), imported_count=imported,
                    new_count=new)
    return tr("%d albums, %d imported, %d new", "%d Alben, %d importiert, %d neu") % (
        len(ids), imported, new)


def _count_album(store, client, w, imported_ids):
    if w["key"] in imported_ids:
        store.watch_set(ALBUM_SITE, w["key"], total_count=1, imported_count=1, new_count=0)
        return tr("imported", "importiert")
    album = erome.fetch_album(client, w["key"])  # raises SiteError if removed
    if album["title"] and (not w["label"] or w["label"] == w["key"]):
        store.watch_set(ALBUM_SITE, w["key"], label=album["title"])
    if not album["items"]:
        store.watch_set(ALBUM_SITE, w["key"], total_count=0, imported_count=0, new_count=0)
        return tr("empty or not readable (maybe private / login needed)",
                  "leer oder nicht lesbar (evtl. privat / Login nötig)")
    store.watch_set(ALBUM_SITE, w["key"], total_count=1, imported_count=0, new_count=1)
    return tr("not imported yet (%d images, %d videos)",
              "noch nicht importiert (%d Bilder, %d Videos)") % (album["images"], album["videos"])


def check(store, config, only=None):
    client = config.client()
    entries = _select(store, config, only)
    imported_ids = store.imported_album_ids()
    results = []
    for n, w in enumerate(entries, 1):
        try:
            if w["site"] == "nudostar":
                result = _count_nudostar(store, client, w)
            elif w["site"] == "erome":
                result = _count_erome_user(store, client, w, imported_ids)
            else:
                result = _count_album(store, client, w, imported_ids)
        except Exception as exc:  # one broken entry must not stop the whole run
            result = tr("Error: %s", "Fehler: %s") % exc
            plog.warning("%s/%s: %s" % (w["site"], w["key"], exc))
        store.watch_set(w["site"], w["key"], last_checked=time.time(), last_result=result)
        plog.info("%s %s: %s" % (w["site"], w["label"] or w["key"], result))
        results.append({"site": w["site"], "key": w["key"], "result": result})
        plog.progress(n / max(1, len(entries)))
    return {"checked": len(results), "results": results}


# ---------------------------------------------------------------- download
def download(stash, store, config, only=None):
    """Bulk mode: queue all not-yet-imported content of the selected entries."""
    config.require()
    client = config.client()
    entries = _select(store, config, only)
    imported_ids = store.imported_album_ids()
    queued_ids = []
    for n, w in enumerate(entries, 1):
        try:
            if w["site"] == "nudostar":
                model = nudostar.fetch_model(client, w["key"])
                if not model["count"]:
                    model["count"] = nudostar.probe_count(client, w["key"], 1)
                items = nudostar.model_items(model)
                done = store.imported_keys(i["key"] for i in items)
                items = [i for i in items if i["key"] not in done]
                if items:
                    draft = nudostar.draft_metadata(model)
                    draft["auto"] = True
                    reviewed = importer.review(stash, store, config, draft)
                    info = dict(model, folder=w["folder"] or w["key"])
                    payload = importer.build_payload(config, "nudostar", info, items, reviewed)
                    queued_ids.append(store.enqueue(
                        "nudostar", model["page_url"] + "#auto",
                        tr("%s (%d new)", "%s (%d neu)") % (model["name"], len(items)), payload))
                result = tr("%d images queued", "%d Bilder eingereiht") % len(items)
            elif w["site"] == "erome":
                seen = set(w["seen"])
                new = [i for i in _user_album_ids(client, w["key"])
                       if i not in imported_ids and i not in seen]
                for album_id in reversed(new):
                    queued_ids.append(importer.enqueue_lazy_erome(
                        store, album_id, watch={"site": "erome", "key": w["key"],
                                                "seen_add": [album_id]}))
                result = tr("%d albums queued", "%d Alben eingereiht") % len(new)
            else:
                if w["key"] in imported_ids:
                    result = tr("already imported", "bereits importiert")
                else:
                    queued_ids.append(importer.enqueue_lazy_erome(store, w["key"]))
                    result = tr("queued", "eingereiht")
        except Exception as exc:  # one broken entry must not stop the whole run
            result = tr("Error: %s", "Fehler: %s") % exc
        store.watch_set(w["site"], w["key"], last_checked=time.time(), last_result=result)
        plog.info("%s %s: %s" % (w["site"], w["label"] or w["key"], result))
        plog.progress(n / max(1, len(entries)) * 0.2)
    processed = importer.process_queue(stash, store, config, entry_ids=queued_ids) \
        if queued_ids else {"processed": 0}
    return {"queued": len(queued_ids), "queue": processed}
