"""SQLite: the index of usable pictures, cutouts, captions, saved designs, settings."""

import json
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS pics (             -- every picture that has a performer or matches a chosen filter
    id INTEGER PRIMARY KEY,
    w INTEGER NOT NULL, h INTEGER NOT NULL, path TEXT, date TEXT, rating INTEGER, phash TEXT,
    created TEXT, updated TEXT,
    who INTEGER NOT NULL DEFAULT 0,           -- 1 = it has a performer
    out TEXT                                  -- why it may not be used (rules.py), NULL = it may
);
CREATE TABLE IF NOT EXISTS pic_perfs (pic INTEGER, perf INTEGER, PRIMARY KEY (pic, perf)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS pic_perfs_p ON pic_perfs (perf);
CREATE TABLE IF NOT EXISTS pic_tags (pic INTEGER, tag INTEGER, PRIMARY KEY (pic, tag)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS pic_tags_t ON pic_tags (tag);
CREATE TABLE IF NOT EXISTS pic_via (pic INTEGER, filter TEXT, PRIMARY KEY (pic, filter)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS perfs (id INTEGER PRIMARY KEY, name TEXT, aliases TEXT, gender TEXT, born TEXT, img TEXT, fav INTEGER NOT NULL DEFAULT 0, out TEXT, box TEXT);      -- box: the face in img
CREATE TABLE IF NOT EXISTS tags (id INTEGER PRIMARY KEY, name TEXT, out TEXT);
CREATE TABLE IF NOT EXISTS parts (            -- from Beta Safe: which part is where
    pic INTEGER, part TEXT, covered INTEGER, perf INTEGER, alone INTEGER, boxes TEXT, score REAL,
    PRIMARY KEY (pic, part, covered, perf)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS parts_p ON parts (part, covered);
CREATE TABLE IF NOT EXISTS faces (pic INTEGER, box TEXT, perf INTEGER, PRIMARY KEY (pic, box)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS poses (pic INTEGER PRIMARY KEY, bits INTEGER NOT NULL, own INTEGER);      -- own: corrected by the user
CREATE TABLE IF NOT EXISTS cuts (             -- one mask per person and picture; the file is <pic>_<who>.png
    pic INTEGER, who INTEGER, box TEXT, points TEXT, area REAL, edges TEXT, neat REAL,
    perf INTEGER, made REAL, used REAL, bytes INTEGER, own INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL DEFAULT 1, hidden INTEGER NOT NULL DEFAULT 0,
    part TEXT,                                -- cut out by hand: which part of the body it is, NULL = somebody as a whole
    PRIMARY KEY (pic, who)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS looked (pic INTEGER PRIMARY KEY, n INTEGER, at REAL, err TEXT);            -- cutouts were tried: how many people
CREATE TABLE IF NOT EXISTS captions (
    id INTEGER PRIMARY KEY, text TEXT NOT NULL, cat TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '', fav INTEGER NOT NULL DEFAULT 0,
    used INTEGER NOT NULL DEFAULT 0, at REAL, pack TEXT, added REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS captions_t ON captions (cat, text);
CREATE TABLE IF NOT EXISTS designs (
    id INTEGER PRIMARY KEY, title TEXT, type TEXT NOT NULL, cat TEXT, recipe TEXT NOT NULL, words TEXT NOT NULL DEFAULT '', w INTEGER, h INTEGER,      -- words: what is written in it, for the search
    made REAL NOT NULL, changed REAL NOT NULL, fav INTEGER NOT NULL DEFAULT 0, stash TEXT       -- stash: {state, image, path, error}
);
CREATE TABLE IF NOT EXISTS design_pics (design INTEGER, pic INTEGER, PRIMARY KEY (design, pic)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS design_pics_p ON design_pics (pic);
CREATE TABLE IF NOT EXISTS uses (pic INTEGER PRIMARY KEY, n INTEGER NOT NULL DEFAULT 0, at REAL);      -- so that the same pictures do not come again and again
CREATE TABLE IF NOT EXISTS mine (image INTEGER PRIMARY KEY, design INTEGER);                          -- pictures in Stash that CWG has made: never a source
CREATE TABLE IF NOT EXISTS hot (pic INTEGER PRIMARY KEY, n INTEGER NOT NULL);                          -- Stash's o-counter, only those above 0
CREATE TABLE IF NOT EXISTS votes (            -- hearts and thumbs: what taste.py learns from
    id INTEGER PRIMARY KEY, at REAL, sign TEXT, up REAL, pics TEXT, facts TEXT
);
CREATE INDEX IF NOT EXISTS votes_s ON votes (sign);
CREATE TABLE IF NOT EXISTS series (           -- designs that belong together, in an order. kind: set or story; play: how it is shown
    id INTEGER PRIMARY KEY, title TEXT, kind TEXT NOT NULL, play TEXT NOT NULL DEFAULT '{}', made REAL NOT NULL, changed REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS series_designs (series INTEGER, pos INTEGER, design INTEGER, PRIMARY KEY (series, design)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS days (screen TEXT, slot TEXT, recipe TEXT NOT NULL, at REAL, PRIMARY KEY (screen, slot)) WITHOUT ROWID;      -- wallpapers of the day
CREATE TABLE IF NOT EXISTS ideas (id INTEGER PRIMARY KEY, text TEXT NOT NULL, cat TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '', at REAL);      -- written by the language model, wait for a yes or no
CREATE TABLE IF NOT EXISTS manners (id INTEGER PRIMARY KEY, name TEXT NOT NULL, style TEXT NOT NULL, made REAL);                         -- styles copied from pictures: numbers only
CREATE TABLE IF NOT EXISTS films (            -- animations and stories: the file is films/<id>.mp4. bytes: NULL until it is finished
    id INTEGER PRIMARY KEY, title TEXT, kind TEXT NOT NULL, pics TEXT NOT NULL, w INTEGER, h INTEGER, seconds REAL, bytes INTEGER, made REAL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""
LATER = {"cuts": {"part": "TEXT"}}        # columns that came with a later version: {table: {name: type}}


def low(text):
    """For searches, in Python and as a function in SQL: capitals do not matter, also not in words like "Über"."""
    return str(text or "").casefold()


class Store:
    """One connection behind a lock. Every statement is short; long loops commit in between."""

    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.create_function("low", 1, low, deterministic=True)
        with self.lock:
            self.db.executescript(SCHEMA)
            for table, more in LATER.items():
                have = {r[1] for r in self.db.execute("PRAGMA table_info(%s)" % table)}
                for name, kind in more.items():
                    if name not in have:
                        self.db.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, kind))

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

    def within(self, sql, ids, size=900):
        """A query with "IN (%s)" for any number of ids."""
        ids, out = list(ids), []
        for i in range(0, len(ids), size):
            part = ids[i:i + size]
            out += self.q(sql % ",".join("?" * len(part)), part)
        return out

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
