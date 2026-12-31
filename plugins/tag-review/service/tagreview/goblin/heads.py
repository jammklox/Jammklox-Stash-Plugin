"""The small models of GoblinScript, on the processor: what the encoder saw -> the tracks that style.py turns into strokes.

After src/heads.rs of GoblinScript (Copyright (c) 2026 ofs69, MIT, see LICENSE). The pieces and what is read around them are
part of how the models were trained and measured, not a free choice.
"""

import os

import numpy as np

from . import model, style

NAMES = ("vmarg", "level", "ext_lo", "ext_hi", "plat_top", "plat_bot", "rev_top", "rev_bot", "conf")


def session(path, threads):
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.log_severity_level = 3
    o.intra_op_num_threads = threads
    return ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])


class Heads:
    def __init__(self, model_dir, threads):
        self.c = model.manifest(model_dir)["packs"][model.PACK]
        at = os.path.join(model.folder(model_dir), "packs", model.PACK)
        self.head, self.mask = (session(os.path.join(at, f), threads) for f in ("head.onnx", "mask.onnx"))
        self.step = session(os.path.join(at, "env_step.onnx"), 1)

    def gate(self, row):
        """Where the model looks in one row: 8 x 24 x 24."""
        return self.mask.run(["gate"], {"x_i8": row[None]})[0][0]

    def sure(self, rows):
        """How sure the model is about some rows in a row, 0 to 1."""
        c = self.head.run(["conf"], {"x_i8": rows[None], "cut": np.zeros((1, len(rows)), np.float32)})[0]
        return float(np.mean(c[np.isfinite(c)])) if np.isfinite(c).any() else 0.0

    def _piece(self, x, cut, first, off, keep):
        out = dict(zip(NAMES + ("h",), self.head.run(list(NAMES) + ["h"], {"x_i8": x[None], "cut": cut[None]})))
        h, state = out.pop("h")[0].T[:, None, :, None], np.zeros((1, self.c["env_state"]), np.float32)
        e0 = style.base_draw(np.arange(first, first + len(x)), self.c["env_seed"], self.c["env_base_hi"]).astype(np.float32)[:, None, None]
        env, run, flow = np.zeros(keep, np.float32), self.step.run, self.c["env_flow"]
        for i in range(off + keep):
            q = {"h_t": h[i], "state": state}
            if flow:
                q["e0"] = e0[i]
            e, state = run(["env", "state_next"], q)
            if i >= off:
                env[i - off] = e.reshape(-1)[0]
        return dict({k: v[0, off:off + keep] for k, v in out.items()}, env=env)

    def tracks(self, rows, shots, tell=None):
        """rows: n x 64 x 24 x 24 bytes; shots: from style's point of view. Gives one number per row and track."""
        n, size, ctx, least = len(rows), self.c["chunk"], self.c["ctx"], self.c["min_chunk"]
        cut = np.zeros(n, np.float32)
        cut[shots[1:-1]] = 1.0
        out = {k: np.full(n, np.nan, np.float32) for k in NAMES + ("env",)}
        s = 0
        while s < n:
            e = min(n, s + size)
            a = max(0, s - max(least, ctx), s - max(0, least - (e - s)) - ctx)
            b = n if e == n else min(n, e + ctx)
            if e - a >= least:                                  # less than two seconds in the whole video: nothing to see
                for k, v in self._piece(np.asarray(rows[a:b]), cut[a:b], a, s - a, e - s).items():
                    out[k][s:e] = v
            s = e
            if tell:
                tell(s / n)
        v = out.pop("vmarg").astype(np.float64)
        for a, b in zip(shots[:-1], shots[1:]):                 # the last row of a shot sees two equal frames: go on as before
            if b - a >= 2 and np.isfinite(v[b - 2]):
                v[b - 1] = v[b - 2]
        out["velocity"] = (np.nan_to_num(v) * self.c["v_std"]).astype(np.float32)
        out["env"] = out["env"] * np.float32(self.c["v_std"])
        return out


def script(tracks, shots, pack_settings):
    return style.script({k: v.astype(np.float64) for k, v in tracks.items()}, shots, pack_settings)
