"""SQLite: what Stash has, what was scanned, every answer, every change made (for undo)."""

import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (            -- one picture or scene; row = its place in all arrays
    row INTEGER PRIMARY KEY,
    kind INTEGER NOT NULL,                    -- 0 picture, 1 scene
    id INTEGER NOT NULL,
    path TEXT, folder TEXT, w INTEGER, h INTEGER, dur REAL,
    created TEXT, updated TEXT, views INTEGER NOT NULL DEFAULT 0,
    state INTEGER NOT NULL DEFAULT 0,         -- 0 new, 1 scanned, 2 failed
    skip INTEGER NOT NULL DEFAULT 0,          -- 1 = left out completely (private people)
    gone INTEGER NOT NULL DEFAULT 0,
    err TEXT, scanned REAL,
    UNIQUE (kind, id)
);
CREATE TABLE IF NOT EXISTS item_tags (row INTEGER, tag INTEGER, PRIMARY KEY (row, tag)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS item_tags_t ON item_tags (tag);
CREATE TABLE IF NOT EXISTS item_perfs (row INTEGER, perf INTEGER, PRIMARY KEY (row, perf)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS item_perfs_p ON item_perfs (perf);
CREATE TABLE IF NOT EXISTS frames (f INTEGER PRIMARY KEY, row INTEGER NOT NULL, t REAL NOT NULL);   -- f = record in prints.f16
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY, name TEXT, aliases TEXT, used INTEGER NOT NULL DEFAULT 0,
    on_ INTEGER NOT NULL DEFAULT 0, recipe TEXT, own INTEGER NOT NULL DEFAULT 0, gone INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS perfs (
    id INTEGER PRIMARY KEY, name TEXT, aliases TEXT, gender TEXT, img TEXT, used INTEGER NOT NULL DEFAULT 0,
    private INTEGER NOT NULL DEFAULT 0, ref_img TEXT, ref BLOB, gone INTEGER NOT NULL DEFAULT 0,
    ref_box TEXT                              -- where the face is in the profile picture ref_img; [] = none found, NULL = not known yet
);
CREATE TABLE IF NOT EXISTS faces (
    id INTEGER PRIMARY KEY, row INTEGER NOT NULL, t REAL NOT NULL DEFAULT 0, box TEXT, px REAL, seen INTEGER NOT NULL DEFAULT 1,
    emb BLOB NOT NULL, perf INTEGER          -- perf: confirmed by the user, -1 = "nobody I know"
);
CREATE INDEX IF NOT EXISTS faces_row ON faces (row);
CREATE TABLE IF NOT EXISTS answers (          -- yes/no for one tag on one item, only from decisions the user looked at
    id INTEGER PRIMARY KEY, act INTEGER NOT NULL, ts REAL NOT NULL, row INTEGER NOT NULL, tag INTEGER NOT NULL,
    yes INTEGER NOT NULL, p REAL, src TEXT, rep INTEGER NOT NULL DEFAULT 1   -- rep 0: near copy, decided through its stack
);
CREATE INDEX IF NOT EXISTS answers_tag ON answers (tag, row);
CREATE TABLE IF NOT EXISTS person_answers (
    id INTEGER PRIMARY KEY, act INTEGER NOT NULL, ts REAL NOT NULL, row INTEGER NOT NULL, face INTEGER, perf INTEGER NOT NULL,
    yes INTEGER NOT NULL, sim REAL, src TEXT
);
CREATE TABLE IF NOT EXISTS not_all (          -- "not all of these": says nothing about any single one
    id INTEGER PRIMARY KEY, act INTEGER NOT NULL, row INTEGER NOT NULL, keys TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen (row INTEGER PRIMARY KEY, act INTEGER NOT NULL);    -- done in single mode, even if nothing was ticked
CREATE TABLE IF NOT EXISTS done (              -- dealt with in one of the tabs, so it does not come up there again
    what TEXT NOT NULL, row INTEGER NOT NULL, act INTEGER NOT NULL, PRIMARY KEY (what, row)      -- what: inbox, markers, sets
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS done_act ON done (act);
CREATE TABLE IF NOT EXISTS samples (row INTEGER PRIMARY KEY, at TEXT NOT NULL);    -- a scene: every moment that was looked at and which kept frame it looks like
CREATE TABLE IF NOT EXISTS closeups (row INTEGER PRIMARY KEY, ts REAL NOT NULL, at TEXT NOT NULL, x BLOB NOT NULL);     -- the same from a close look, with its fingerprints
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, src TEXT NOT NULL, label TEXT, changes TEXT NOT NULL, undone REAL
);
CREATE TABLE IF NOT EXISTS tag_models (tag INTEGER PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS texts (text TEXT PRIMARY KEY, vec BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS descs (row INTEGER PRIMARY KEY, text TEXT NOT NULL, model TEXT, ts REAL, written INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS descs_w ON descs (written);     -- 0 not in Stash, 1 in Stash's details field, 2 another text is there (or ours below it), 3 the user does not want it
CREATE VIRTUAL TABLE IF NOT EXISTS descs_fts USING fts5 (text, content='', contentless_delete=1, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS funscripts (        -- scenes whose funscript was asked for
    row INTEGER PRIMARY KEY,
    state INTEGER NOT NULL DEFAULT 0,          -- 0 waiting, 1 begun, 2 done, 3 failed
    place REAL NOT NULL,                       -- in the queue, the smallest first
    who TEXT NOT NULL,                         -- "you", or "filter": it came by itself
    vr TEXT NOT NULL DEFAULT 'null',           -- null: find out, "no", or {layout, lens, yaw, pitch}
    asked REAL NOT NULL, ended REAL, took REAL NOT NULL DEFAULT 0, err TEXT,
    info TEXT                                  -- of a finished one: {points, sure, shift, ...}
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    """One connection behind a lock. Every statement is short; long loops commit in between."""

    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        with self.lock:
            self.db.executescript(SCHEMA)
            if "ref_box" not in {r[1] for r in self.db.execute("PRAGMA table_info(perfs)")}:      # made before 0.5.0
                self.db.execute("ALTER TABLE perfs ADD COLUMN ref_box TEXT")

    def q(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def x(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).lastrowid

    def many(self, sql, rows):
        with self.lock, self:
            self.db.executemany(sql, rows)

    # "with store:" = one transaction (can be nested, the outermost one counts)
    _depth = 0

    def __enter__(self):
        self.lock.acquire()
        if self._depth == 0:
            self.db.execute("BEGIN IMMEDIATE")
        self._depth += 1
        return self

    def __exit__(self, kind, exc, tb):
        self._depth -= 1
        try:
            if self._depth == 0:
                self.db.execute("ROLLBACK" if kind else "COMMIT")
        finally:
            self.lock.release()

    def get(self, key, default=None):
        r = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return default if r is None else json.loads(r[0])

    def put(self, key, value):
        self.x("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value)))

    def action(self, src, label, changes, act=None):
        """A new step in the history, or more of an earlier one (act). Returns its number."""
        if act is not None:
            old = json.loads(self.one("SELECT changes FROM actions WHERE id=?", (act,))[0])
            for k in ("text", "made"):
                old[k] = old.get(k, []) + changes.get(k, [])
            for k in ("add", "del"):
                for c in changes[k]:
                    same = next((o for o in old[k] if (o["kind"], o["field"], o["value"]) == (c["kind"], c["field"], c["value"])), None)
                    if same:
                        same["ids"] += c["ids"]
                    else:
                        old[k].append(c)
            self.x("UPDATE actions SET label=?, changes=? WHERE id=?", (label, json.dumps(old), act))
            return act
        return self.x("INSERT INTO actions (ts, src, label, changes) VALUES (?, ?, ?, ?)",
                      (time.time(), src, label, json.dumps(changes)))
