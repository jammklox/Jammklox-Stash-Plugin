"""SQLite store: media + detections, presets, settings, sync watermarks.

Used from the asyncio thread only (queries are tiny and indexed).
"""

import json
import sqlite3
import time

from . import presets as P

SCHEMA = """
CREATE TABLE IF NOT EXISTS media (
    kind TEXT NOT NULL,
    id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | backlog | done | error
    priority INTEGER NOT NULL DEFAULT 0,
    stash_updated TEXT,
    source_sha TEXT,
    model TEXT,
    width INTEGER,
    height INTEGER,
    dets TEXT,                                -- JSON [[label, score, x, y, w, h], ...] normalised
    detected_at REAL,
    error TEXT,
    batch TEXT,                               -- id of the task batch that queued it
    PRIMARY KEY (kind, id)
);
CREATE INDEX IF NOT EXISTS media_queue ON media (status, priority DESC, id DESC);
CREATE INDEX IF NOT EXISTS media_batch ON media (batch);

-- Body Quiz: what Stash knows about images and performers
CREATE TABLE IF NOT EXISTS img_index (
    image_id INTEGER PRIMARY KEY,
    w INTEGER, h INTEGER,
    is_video INTEGER NOT NULL DEFAULT 0,
    rating INTEGER,
    perf_count INTEGER NOT NULL DEFAULT 0,
    path TEXT,
    updated TEXT
);
CREATE TABLE IF NOT EXISTS img_perf (image_id INTEGER, performer_id INTEGER, PRIMARY KEY (image_id, performer_id));
CREATE INDEX IF NOT EXISTS img_perf_p ON img_perf (performer_id);
CREATE TABLE IF NOT EXISTS img_tag (image_id INTEGER, tag_id INTEGER, PRIMARY KEY (image_id, tag_id));
CREATE INDEX IF NOT EXISTS img_tag_t ON img_tag (tag_id);
CREATE TABLE IF NOT EXISTS performers (
    id INTEGER PRIMARY KEY,
    name TEXT, aliases TEXT, gender TEXT, favorite INTEGER,
    ethnicity TEXT, hair_color TEXT, eye_color TEXT, country TEXT, birth_year INTEGER,
    tag_ids TEXT, updated TEXT
);
-- one row per image and part: the parts the game can use
CREATE TABLE IF NOT EXISTS candidates (
    image_id INTEGER, part TEXT, covered INTEGER,
    performer_id INTEGER, n_perf INTEGER, extra_faces INTEGER,
    boxes TEXT, part_px INTEGER, score REAL,
    PRIMARY KEY (image_id, part, covered, performer_id)
);
CREATE INDEX IF NOT EXISTS cand_pp ON candidates (performer_id, part);
CREATE INDEX IF NOT EXISTS cand_part ON candidates (part, covered);

-- Body Quiz: players, presets, results
CREATE TABLE IF NOT EXISTS players (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, created REAL,
    xp INTEGER NOT NULL DEFAULT 0, data TEXT);
CREATE TABLE IF NOT EXISTS game_presets (id TEXT PRIMARY KEY, data TEXT NOT NULL, created REAL);
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY, player_id INTEGER, preset_id TEXT, mode TEXT, practice INTEGER,
    started REAL, ended REAL, score INTEGER, correct INTEGER, total INTEGER, best_streak INTEGER,
    result TEXT, data TEXT
);
CREATE INDEX IF NOT EXISTS games_pp ON games (preset_id, score DESC);
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT, game_id TEXT, player_id INTEGER, ts REAL, mode TEXT,
    image_id INTEGER, part TEXT, performer_id INTEGER, chosen_id INTEGER, correct INTEGER, ms INTEGER
);
CREATE INDEX IF NOT EXISTS answers_player ON answers (player_id, ts);
CREATE TABLE IF NOT EXISTS mastery (
    player_id INTEGER, performer_id INTEGER, part TEXT,
    box INTEGER NOT NULL DEFAULT 0, correct INTEGER NOT NULL DEFAULT 0, wrong INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0, best_streak INTEGER NOT NULL DEFAULT 0, last_ts REAL, due_ts REAL,
    PRIMARY KEY (player_id, performer_id, part)
);
CREATE TABLE IF NOT EXISTS achievements (player_id INTEGER, key TEXT, ts REAL, PRIMARY KEY (player_id, key));

-- Strip round stories
CREATE TABLE IF NOT EXISTS stories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, performer_ids TEXT,
    source TEXT, settings TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS story_steps (id INTEGER PRIMARY KEY AUTOINCREMENT, story_id INTEGER, level TEXT,
    kind TEXT, media_id INTEGER, start REAL, end REAL, sort INTEGER);
CREATE INDEX IF NOT EXISTS story_steps_s ON story_steps (story_id, level);
CREATE TABLE IF NOT EXISTS presets (
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    hash TEXT NOT NULL,
    created REAL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class DB:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        cols = [r[1] for r in self.db.execute("PRAGMA table_info(media)")]
        if cols and "batch" not in cols:
            self.db.execute("ALTER TABLE media ADD COLUMN batch TEXT")
        self.db.executescript(SCHEMA)
        if not self.db.execute("SELECT 1 FROM presets LIMIT 1").fetchone():
            for pid, data in P.DEFAULT_PRESETS.items():
                self.save_preset(pid, data)

    # ------------------------------------------------------------ settings
    def settings(self):
        out = dict(P.DEFAULT_SETTINGS)
        for row in self.db.execute("SELECT key, value FROM settings"):
            if row["key"] in out:
                out[row["key"]] = json.loads(row["value"])
        if out["active_preset"] not in self.preset_ids():
            ids = self.preset_ids()
            out["active_preset"] = ids[0] if ids else ""
        return out

    def set_settings(self, values):
        defaults = P.DEFAULT_SETTINGS
        for key, value in values.items():
            if key not in defaults:
                continue
            want = type(defaults[key])
            if want is bool:
                value = bool(value)
            elif want is int:
                value = int(float(value))
            else:
                value = str(value)
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))

    def get_meta(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    # ------------------------------------------------------------- presets
    def preset_ids(self):
        return [r["id"] for r in self.db.execute("SELECT id FROM presets ORDER BY created, id")]

    def presets(self):
        out = []
        for r in self.db.execute("SELECT id, data, hash FROM presets ORDER BY created, id"):
            data = json.loads(r["data"])
            data.update(id=r["id"], hash=r["hash"])
            out.append(data)
        return out

    def preset(self, pid):
        r = self.db.execute("SELECT data, hash FROM presets WHERE id=?", (pid,)).fetchone()
        if not r:
            return None
        data = json.loads(r["data"])
        data.update(id=pid, hash=r["hash"])
        return data

    def save_preset(self, pid, data):
        clean = P.clean_preset(data)
        h = P.preset_hash(clean)
        row = self.db.execute("SELECT created FROM presets WHERE id=?", (pid,)).fetchone()
        created = row["created"] if row else time.time()
        self.db.execute("INSERT OR REPLACE INTO presets VALUES (?, ?, ?, ?)",
                        (pid, json.dumps(clean), h, created))
        clean.update(id=pid, hash=h)
        return clean

    def delete_preset(self, pid):
        self.db.execute("DELETE FROM presets WHERE id=?", (pid,))

    def preset_hashes(self):
        return {r["hash"] for r in self.db.execute("SELECT hash FROM presets")}

    # --------------------------------------------------------------- media
    def media(self, kind, mid):
        return self.db.execute("SELECT * FROM media WHERE kind=? AND id=?", (kind, mid)).fetchone()

    def upsert_seen(self, kind, mid, stash_updated, status="pending"):
        """Register an item reported by Stash; queue it (or put it into the backlog) if it changed."""
        row = self.media(kind, mid)
        if row is None:
            self.db.execute("INSERT INTO media (kind, id, stash_updated, status) VALUES (?, ?, ?, ?)",
                            (kind, mid, stash_updated, status))
            return True
        if row["stash_updated"] != stash_updated:
            new = status if row["status"] in ("done", "error", "backlog") else row["status"]
            self.db.execute("UPDATE media SET stash_updated=?, status=? WHERE kind=? AND id=?",
                            (stash_updated, new, kind, mid))
            return True
        return False

    def bulk_seen(self, items, status="pending"):
        if not items:
            return 0
        changed = 0
        self.db.execute("BEGIN")
        try:
            for kind, mid, updated in items:
                changed += self.upsert_seen(kind, mid, updated, status)
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        return changed

    def store_detection(self, kind, mid, sha, model, width, height, dets):
        self.db.execute(
            """INSERT INTO media (kind, id, status, source_sha, model, width, height, dets, detected_at)
               VALUES (?, ?, 'done', ?, ?, ?, ?, ?, ?)
               ON CONFLICT(kind, id) DO UPDATE SET status='done', priority=0, source_sha=excluded.source_sha,
                 model=excluded.model, width=excluded.width, height=excluded.height,
                 dets=excluded.dets, detected_at=excluded.detected_at, error=NULL""",
            (kind, mid, sha, model, width, height, json.dumps(dets), time.time()))

    def mark_unchanged(self, kind, mid):
        self.db.execute("UPDATE media SET status='done', priority=0, error=NULL WHERE kind=? AND id=?",
                        (kind, mid))

    def mark_error(self, kind, mid, error):
        self.db.execute(
            """INSERT INTO media (kind, id, status, error) VALUES (?, ?, 'error', ?)
               ON CONFLICT(kind, id) DO UPDATE SET status='error', priority=0, error=excluded.error""",
            (kind, mid, str(error)[:300]))

    def next_pending(self, limit, kinds):
        marks = ",".join("?" * len(kinds))
        return self.db.execute(
            "SELECT kind, id, priority FROM media WHERE status='pending' AND kind IN (%s) "
            "ORDER BY priority DESC, id DESC LIMIT ?" % marks, (*kinds, limit)).fetchall()

    def requeue(self, where="1=1", params=()):
        cur = self.db.execute("UPDATE media SET status='pending' WHERE " + where, params)
        return cur.rowcount

    def reset_all(self):
        """Put everything into the backlog. Old boxes stay usable until the new ones exist."""
        cur = self.db.execute("UPDATE media SET status='backlog', priority=0, model='-' "
                              "WHERE status IN ('done', 'error', 'pending')")
        return cur.rowcount

    # ------------------------------------------------------------- batches
    def backlog_count(self, kinds, model):
        marks = ",".join("?" * len(kinds))
        return self.db.execute(
            "SELECT count(*) FROM media WHERE kind IN (%s) AND (status='backlog' OR "
            "(status='done' AND model IS NOT ?))" % marks, (*kinds, model)).fetchone()[0]

    def queue_batch(self, batch, limit, kinds, model, candidates_only=False):
        """Move up to `limit` backlog items (and items detected with another model) into the queue.
        Images the game can use come first. Returns the number queued."""
        marks = ",".join("?" * len(kinds))
        todo = "(m.status='backlog' OR (m.status='done' AND m.model IS NOT ?))"
        game = ("m.kind='image' AND EXISTS (SELECT 1 FROM img_index i WHERE i.image_id=m.id "
                "AND i.perf_count > 0 AND i.is_video=0)")
        where = "m.kind IN (%s) AND %s" % (marks, todo)
        if candidates_only:
            where += " AND " + game
        sql = ("SELECT m.kind, m.id FROM media m WHERE %s ORDER BY (CASE WHEN %s THEN 1 ELSE 0 END) DESC, "
               "m.id DESC" % (where, game))
        params = [*kinds, model]
        if limit and limit > 0:
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = self.db.execute(sql, params).fetchall()
        self.db.execute("BEGIN")
        try:
            for r in rows:
                self.db.execute("UPDATE media SET status='pending', priority=2, batch=? WHERE kind=? AND id=?",
                                (batch, r["kind"], r["id"]))
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        return len(rows)

    def park_background(self):
        """Move items queued by the background poll (not by a task batch) into the backlog."""
        cur = self.db.execute("UPDATE media SET status='backlog', priority=0 "
                              "WHERE status='pending' AND batch IS NULL AND priority < 2")
        return cur.rowcount

    def batch_counts(self, batch):
        out = {}
        for r in self.db.execute("SELECT status, count(*) n FROM media WHERE batch=? GROUP BY status", (batch,)):
            out[r["status"]] = r["n"]
        return out

    def cancel_batch(self, batch=None):
        """Put queued items of a batch (or of every task batch) back into the backlog."""
        if batch:
            cur = self.db.execute("UPDATE media SET status='backlog', priority=0 WHERE status='pending' AND batch=?",
                                  (batch,))
        else:
            cur = self.db.execute("UPDATE media SET status='backlog', priority=0 "
                                  "WHERE status='pending' AND batch IS NOT NULL")
        return cur.rowcount

    def counts(self):
        out = {}
        for r in self.db.execute("SELECT kind, status, count(*) n FROM media GROUP BY kind, status"):
            out.setdefault(r["kind"], {})[r["status"]] = r["n"]
        return out

    def done_ids(self, kind, after_id, limit):
        return [r["id"] for r in self.db.execute(
            "SELECT id FROM media WHERE kind=? AND status='done' AND id>? ORDER BY id LIMIT ?",
            (kind, after_id, limit))]

    def recent_errors(self, limit=10):
        return [dict(r) for r in self.db.execute(
            "SELECT kind, id, error FROM media WHERE status='error' ORDER BY rowid DESC LIMIT ?", (limit,))]
