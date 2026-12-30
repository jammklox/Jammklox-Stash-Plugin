"""Fingerprints on disk: one float16 record per picture or scene frame, appended, never changed.

First 768 numbers: SigLIP 2 (length 1). Last 768: JoyTag's last layer before its 5,813 labels.
Because the raw fingerprint is kept, a tag added next year needs no new scan.
"""

import os
import threading

import numpy as np

SIG = JOY = 768
DIM = SIG + JOY


class Feats:
    def __init__(self, path, n):
        """n = number of records the database knows; anything behind it is a leftover of a crash."""
        self.path, self.n, self.lock = path, n, threading.Lock()
        if not os.path.exists(path):
            open(path, "wb").close()
        have = os.path.getsize(path) // (DIM * 2)
        if have < n:
            raise RuntimeError("%s has %d records, the database expects %d" % (path, have, n))
        self.fh = open(path, "r+b")
        self.fh.truncate(n * DIM * 2)
        self.map = None

    def append(self, x):
        x = np.ascontiguousarray(x, dtype="<f2").reshape(-1, DIM)
        with self.lock:
            at = self.n
            self.fh.seek(at * DIM * 2)
            self.fh.write(x.tobytes())
            self.fh.flush()
            self.n += len(x)
            return at

    def _view(self):
        with self.lock:
            if self.n and (self.map is None or len(self.map) != self.n):
                self.map = np.memmap(self.path, dtype="<f2", mode="r", shape=(self.n, DIM))
            return self.map

    def block(self, a, b):
        m = self._view()
        return np.zeros((0, DIM), np.float32) if m is None else np.asarray(m[a:b], dtype=np.float32)

    def rows(self, idx):
        m = self._view()
        idx = np.asarray(idx, dtype=np.int64)
        return np.zeros((0, DIM), np.float32) if m is None or not len(idx) else np.asarray(m[idx], dtype=np.float32)
