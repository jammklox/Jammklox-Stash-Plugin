"""What Beta Safe and Tag Review already know about the pictures. Their files are only ever read.

  Beta Safe     which part of the body is where (NudeNet boxes), and whose it is
  Tag Review    faces, poses (from its fingerprints), what is private, which genders the user does not want to see
"""

import json
import logging
import os
import sqlite3

import numpy as np

log = logging.getLogger("cwg")

PART_OF = {"FACE_FEMALE": "face", "FACE_MALE": "face", "BUTTOCKS_EXPOSED": "ass", "BUTTOCKS_COVERED": "ass", "FEMALE_BREAST_EXPOSED": "breasts", "FEMALE_BREAST_COVERED": "breasts",
           "FEMALE_GENITALIA_EXPOSED": "pussy", "FEMALE_GENITALIA_COVERED": "pussy", "MALE_BREAST_EXPOSED": "chest", "MALE_GENITALIA_EXPOSED": "cock", "ANUS_EXPOSED": "anus", "ANUS_COVERED": "anus",
           "FEET_EXPOSED": "feet", "FEET_COVERED": "feet", "BELLY_EXPOSED": "belly", "BELLY_COVERED": "belly", "ARMPITS_EXPOSED": "armpits", "ARMPITS_COVERED": "armpits"}      # NudeNet's names
# The names Beta Safe uses in its table candidates (presets.PARTS).
PARTS = ("face", "breasts", "belly", "ass", "feet", "armpits", "pussy", "anus", "chest", "cock")
# pose -> JoyTag labels. Several may be true for one picture. The place in this list is the bit in poses.bits: only ever add at the end.
POSES = {"standing": ("standing",), "sitting": ("sitting",), "lying": ("lying", "on_back", "on_stomach", "on_side", "reclining"), "kneeling": ("kneeling",), "all_fours": ("all_fours",),
         "squatting": ("squatting",), "bent_over": ("bent_over", "leaning_forward"), "from_behind": ("from_behind",), "from_side": ("from_side",), "arms_up": ("arms_up",), "looking_back": ("looking_back",),
         "looking_at_you": ("looking_at_viewer",), "full_body": ("full_body",), "upper_body": ("upper_body", "portrait"), "selfie": ("selfie",), "alone": ("solo",)}
SURE = 0.4                       # JoyTag's own recommendation


class Unreadable(Exception):
    """The file is there but does not answer."""


def read(path):
    """A read-only connection. With nobody writing (no -wal file) SQLite cannot open a WAL database in a folder that we may not write to,
    unless we promise that it does not change meanwhile; the connection is closed again at once, so that holds."""
    uri = "file:%s?mode=ro%s" % (path.replace("?", "%3f").replace("#", "%23"), "" if os.path.exists(path + "-wal") else "&immutable=1")
    db = sqlite3.connect(uri, uri=True, timeout=20)
    db.execute("PRAGMA query_only=ON")
    return db


def parts_of(path, ids, since=0.0):
    """Boxes of body parts for these pictures: (rows for the table parts, number of the newest detection). Without Beta Safe: no rows."""
    if not os.path.exists(path):
        return [], since
    want = set(ids)
    try:
        db = read(path)
        try:
            cols = {r[1] for r in db.execute("PRAGMA table_info(candidates)")}
            if not {"image_id", "part", "covered", "performer_id", "n_perf", "extra_faces", "boxes", "score"} <= cols:
                return [], since
            rows = [(p, part, int(cov), perf or 0, int(not extra and n == 1), boxes, score) for p, part, cov, perf, n, extra, boxes, score in
                    db.execute("SELECT image_id, part, covered, performer_id, n_perf, extra_faces, boxes, score FROM candidates") if p in want and part in PARTS]
            newest = db.execute("SELECT max(detected_at) FROM media WHERE kind='image'").fetchone()[0] or 0
            have = {r[0] for r in rows}
            for p, dets in db.execute("SELECT id, dets FROM media WHERE kind='image' AND dets IS NOT NULL"):       # pictures without a performer have no candidates
                if p in want and p not in have:
                    rows += _loose(p, json.loads(dets))
        finally:
            db.close()
    except (sqlite3.Error, ValueError) as exc:
        log.info("no body parts from Beta Safe: %s", exc)
        return [], since
    return rows, newest


def _loose(pic, dets):
    """Parts of a picture nobody has named: performer 0."""
    group = {}
    for label, score, x, y, w, h in dets:
        part = PART_OF.get(label)
        if part and score >= 0.3:
            group.setdefault((part, int(label.endswith("_COVERED"))), []).append((score, [x, y, w, h]))
    faces = len(group.get(("face", 0), ()))
    return [(pic, part, cov, 0, int(faces <= 1), json.dumps([b for _, b in sorted(v, key=lambda t: -t[0])[:4]]), max(s for s, _ in v)) for (part, cov), v in group.items()]


class TagReview:
    """folder: its data folder. there(): is it installed?"""

    def __init__(self, folder):
        self.folder, self.db, self.head = folder, os.path.join(folder, "tag-review.db"), None

    def there(self):
        return os.path.exists(self.db)

    def private(self):
        """What must stay out: {pictures, performers, leave_out: names of tags, hide: genders}. Raises Unreadable, never returns half of it."""
        try:
            db = read(self.db)
            try:
                s = db.execute("SELECT value FROM meta WHERE key='settings'").fetchone()
                s = json.loads(s[0]) if s else {}
                return {"pictures": {r[0] for r in db.execute("SELECT id FROM items WHERE kind=0 AND skip=1")}, "performers": {r[0] for r in db.execute("SELECT id FROM perfs WHERE private=1")},
                        "leave_out": [str(x) for x in s.get("leave_out") or ()], "hide": [str(x) for x in s.get("hide") or ()]}
            finally:
                db.close()
        except (sqlite3.Error, ValueError, OSError) as exc:
            raise Unreadable(str(exc)) from exc

    def looks(self):
        """Where the face is in the profile pictures: {(performer, address of the picture): box as text}"""
        try:
            db = read(self.db)
            try:
                return {(i, img): b for i, img, b in db.execute("SELECT id, ref_img, ref_box FROM perfs WHERE private=0 AND ref_img=img AND ref_box IS NOT NULL") if len(b) > 4}
            finally:
                db.close()
        except (sqlite3.Error, OSError) as exc:          # an older version does not know them
            log.info("no faces of performers from Tag Review: %s", exc)
            return {}

    def faces(self, ids):
        """[(picture, box as text, performer or 0)]"""
        want = set(ids)
        try:
            db = read(self.db)
            try:
                return [(p, b, f or 0) for p, b, f in db.execute("SELECT i.id, f.box, f.perf FROM faces f JOIN items i ON i.row=f.row WHERE i.kind=0 AND i.skip=0 AND i.gone=0 AND f.box IS NOT NULL") if p in want]
            finally:
                db.close()
        except (sqlite3.Error, OSError) as exc:
            log.info("no faces from Tag Review: %s", exc)
            return []

    def _labels(self):
        if self.head is None:
            with open(os.path.join(self.folder, "models", "joytag-tags.txt"), encoding="utf-8") as fh:
                names = [x.strip() for x in fh if x.strip()]
            z = np.load(os.path.join(self.folder, "models", "joytag-head.npz"))
            at = [[names.index(n) for n in v if n in names] for v in POSES.values()]
            self.head = at, z["W"], z["b"]
        return self.head

    def poses(self, ids):
        """[(picture, bits)] for every picture Tag Review has scanned."""
        want, dim = set(ids), 1536
        try:
            db = read(self.db)
            try:
                rows = [(p, f) for p, f in db.execute("SELECT i.id, f.f FROM items i JOIN frames f ON f.row=i.row WHERE i.kind=0 AND i.skip=0 AND i.gone=0") if p in want]
            finally:
                db.close()
            at, W, b = self._labels()
            path = os.path.join(self.folder, "prints.f16")
            n = os.path.getsize(path) // (dim * 2)
            prints = np.memmap(path, dtype="<f2", mode="r", shape=(n, dim)) if n else np.zeros((0, dim), "<f2")
            rows = sorted((r for r in rows if r[1] < n), key=lambda r: r[1])
            use = sorted({i for v in at for i in v})
            place, out = {k: j for j, k in enumerate(use)}, []
            for i in range(0, len(rows), 4096):
                part = rows[i:i + 4096]
                y = np.asarray(prints[[f for _, f in part], 768:], np.float32) @ W[use].T + b[use]
                y = 1 / (1 + np.exp(-y))
                bits = np.zeros(len(part), np.int64)
                for j, v in enumerate(at):
                    if v:
                        bits |= (y[:, [place[k] for k in v]].max(1) >= SURE).astype(np.int64) << j
                out += [(p, int(x)) for (p, _), x in zip(part, bits)]
            return out
        except (sqlite3.Error, OSError, ValueError, KeyError) as exc:
            log.info("no poses from Tag Review: %s", exc)
            return []


def bits_of(names):
    order = list(POSES)
    return sum(1 << order.index(n) for n in names if n in POSES)


def poses_of(bits):
    return [n for i, n in enumerate(POSES) if bits >> i & 1]
