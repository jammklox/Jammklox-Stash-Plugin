"""Import the old NudoStar scraper DB and Firefox bookmarks into the watchlist.

Accepted uploads:
  * accounts.db / accounts_v2.db  (table accounts: acc, folder, num, newnum)
  * Firefox bookmarks export: bookmarks.html or bookmarks-*.json
  * Firefox places.sqlite (copy it while Firefox is closed)
  * any text file containing URLs
"""

import base64
import json
import os
import re
import sqlite3
import tempfile

import watchlist
from i18n import tr
from sites import erome, nudostar

URL_RE = re.compile(r"https?://[^\s\"'<>\\]+", re.I)


def _from_urls(urls, result):
    for url in urls:
        detected = erome.parse_url(url) if "erome.com" in url.lower() else None
        if detected:
            if detected["type"] == "album":
                result["erome_albums"].setdefault(detected["id"], url)
            elif detected["type"] == "user":
                result["erome_users"].setdefault(detected["user"], url)
            continue
        detected = nudostar.parse_url(url) if "nudostar.tv" in url.lower() else None
        if detected:
            slug = detected["slug"]
            entry = result["nudostar"].setdefault(
                slug, {"slug": slug, "folder": slug, "num": 0, "source": "bookmark"})
            if detected.get("num"):
                entry["bookmark_num"] = max(entry.get("bookmark_num", 0), detected["num"])


def _from_sqlite(path, result):
    db = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "accounts" in tables:
            cols = [r[1] for r in db.execute("PRAGMA table_info(accounts)")]
            acc_col = "acc" if "acc" in cols else ("account" if "account" in cols else None)
            if not acc_col:
                raise ValueError(tr("Table 'accounts' has no column acc/account",
                                    "Tabelle 'accounts' ohne Spalte acc/account"))
            folder_col = "folder" if "folder" in cols else acc_col
            num_col = "num" if "num" in cols else None
            new_col = "newnum" if "newnum" in cols else None
            sql = "SELECT %s, %s, %s, %s FROM accounts" % (
                acc_col, folder_col, num_col or "0", new_col or "0")
            for acc, folder, num, newnum in db.execute(sql):
                if not acc:
                    continue
                slug = str(acc).strip().lower()
                result["nudostar"][slug] = {
                    "slug": slug,
                    "folder": (folder or slug).strip().replace("\\", "/"),
                    "num": int(num or 0),
                    "pending_until": int(newnum or 0),
                    "source": "accounts-db",
                }
            result["kind"] = "accounts-db"
        if "moz_places" in tables:
            urls = [r[0] for r in db.execute(
                "SELECT p.url FROM moz_bookmarks b JOIN moz_places p ON p.id = b.fk "
                "WHERE p.url LIKE '%erome.com%' OR p.url LIKE '%nudostar.tv%'")]
            _from_urls(urls, result)
            result["kind"] = "firefox-places"
    finally:
        db.close()


def analyze(data_dir, filename, data_b64):
    raw = base64.b64decode(data_b64)
    result = {"kind": "text", "filename": filename, "nudostar": {},
              "erome_users": {}, "erome_albums": {}}
    if raw[:16] == b"SQLite format 3\x00":
        fd, path = tempfile.mkstemp(suffix=".sqlite")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            _from_sqlite(path, result)
        finally:
            os.remove(path)
    else:
        text = raw.decode("utf-8", errors="replace")
        if filename.lower().endswith(".json") or text.lstrip().startswith("{"):
            result["kind"] = "firefox-json"
        elif "NETSCAPE-Bookmark-file" in text[:500]:
            result["kind"] = "firefox-html"
        urls = [u.rstrip(").,;") for u in URL_RE.findall(text.replace("\\/", "/"))]
        _from_urls(urls, result)

    with open(os.path.join(data_dir, "migration_preview.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    return summarize(result)


def summarize(result):
    return {
        "kind": result["kind"],
        "filename": result.get("filename"),
        "nudostar": sorted(result["nudostar"].values(), key=lambda e: e["slug"]),
        "erome_users": sorted(result["erome_users"]),
        "erome_albums": sorted(result["erome_albums"]),
    }


def apply(store, data_dir, options):
    """Only records entries in the plugin's list - downloads nothing.

    NudoStar: everything not yet imported into Stash counts as "new", i.e. all
    images are offered again from #1. The old scraper's progress (num) is kept
    as information only (last_num).
    erome: users and bookmarked albums become list entries.
    """
    path = os.path.join(data_dir, "migration_preview.json")
    if not os.path.exists(path):
        raise ValueError(tr("No preview available - please upload the file again.",
                            "Keine Vorschau vorhanden - Datei bitte erneut hochladen."))
    with open(path, encoding="utf-8") as fh:
        result = json.load(fh)
    only_new_users = bool(options.get("onlyNew"))
    use_models = bool(options.get("watchModels", True))
    use_users = bool(options.get("watchUsers", True))
    use_albums = bool(options.get("albums", True))
    stats = {"nudostar_added": 0, "nudostar_updated": 0, "erome_users_added": 0,
             "erome_albums_added": 0, "skipped": 0}

    def count(status, key):
        if status == "added":
            stats[key] += 1
        elif status == "updated" and key == "nudostar_added":
            stats["nudostar_updated"] += 1
        else:
            stats["skipped"] += 1

    if use_models:
        for e in result["nudostar"].values():
            status = store.watch_upsert("nudostar", e["slug"], folder=e["folder"],
                                        last_num=e.get("num") or None)
            count(status, "nudostar_added")
    if use_users:
        for user in result["erome_users"]:
            count(store.watch_upsert("erome", user, baseline_pending=only_new_users),
                  "erome_users_added")
    if use_albums:
        for album_id in result["erome_albums"]:
            count(store.watch_upsert(watchlist.ALBUM_SITE, album_id), "erome_albums_added")

    os.remove(path)
    return stats
