"""Child process that makes one funscript. Its folder holds everything it has finished, so it can be ended at any moment and
goes on there the next time: a long scene takes several nights.

  job.json    from the service: path, name, vr (null: find out, "no", or {layout, lens, yaw, pitch})
  state.json  what is decided: size, VR direction, cuts, brightness, parts of the picture
  copy.mp4    the video with 30 frames a second
  scout.bin   samples of the whole video, for the choice of the parts
  rows.i8     what the big model saw: 36,864 bytes for every frame, the longest part of the work
  tracks.npz  what the small models made of it. Stays, so that another way of writing the strokes needs no new pass
  script.json the result

One JSON object per line on stdout tells how far it is, and whether the graphics card is in use. SIGTERM: stop after the step in hand
(seconds; only the copy, which needs no graphics card, is finished first).
"""

import argparse
import json
import os
import queue
import signal
import sys
import threading
import time

from . import feats   # noqa: F401  (tagreview/__init__ switches onnxruntime's telemetry off)

import numpy as np

from .goblin import crop, heads, model, video

SCALE = 8 / 127
ROW = (model.DIM, model.GRID, model.GRID)
BYTES = model.DIM * model.GRID * model.GRID
GROUP, WINDOW = 64, 66                   # rows from one window, and the frames it needs
AIMS = [(yaw, pitch) for yaw in (0, -30, 30) for pitch in (video.AHEAD[1], -55.0, -5.0)]
MOMENTS = 4                              # of a VR video, to compare directions
SAME = 0.9999                            # so well a graphics card has to agree with the processor before it may work


class Stopped(Exception):
    pass


class Wrong(RuntimeError):
    """The graphics card, not the video."""


class Encoder:
    """The big model on the card (or the processor). Loaded when it is needed first."""

    def __init__(self, model_dir, device, threads, check):
        self.dir, self.device, self.threads, self.check, self.s, self.times = model_dir, device, threads, check, None, []

    def _session(self, device):
        from . import worker
        path = os.path.join(model.folder(self.dir), "encoder.onnx")
        if device == "cpu":
            return worker.session(path, self.threads)
        ep = worker.gpu_ep()
        if ep is None:
            raise Wrong("no graphics card found")
        return worker.session(path, self.threads, ep, int(device[4:]) if device.startswith("gpu:") else 0)

    def load(self):
        self.check()
        if self.device == "cpu":
            self.s = self._session(self.device)
            return
        at, x = os.path.join(model.folder(self.dir), "check.npy"), model.frames(sample())
        if not os.path.exists(at):                                      # what the processor makes of a test picture: once, a minute or two
            tell(step="check", card=False)
            np.save(at + ".part.npy", self._session("cpu").run(None, {"x": x})[0])
            os.replace(at + ".part.npy", at)
            self.check()
        tell(step="load", card=True)
        self.s = self._session(self.device)
        ref, y = np.load(at).ravel(), self._run(x).ravel()
        same = float(np.corrcoef(ref, y)[0, 1]) if np.isfinite(y).all() else 0.0
        print("the graphics card and the processor agree to %.7f" % same, file=sys.stderr, flush=True)
        if same < SAME:
            raise Wrong("the graphics card makes mistakes with this model (%.5f)" % same)

    def _run(self, x):
        try:
            return self.s.run(None, {"x": x})[0]
        except Exception as exc:  # noqa: BLE001  - out of memory, or the driver gave up
            raise Wrong("the graphics card failed: %s" % str(exc)[:200]) from exc

    def run(self, x):
        if self.s is None:
            self.load()
        t = time.time()
        y = self._run(x)
        self.times = self.times[-19:] + [time.time() - t]
        if not np.isfinite(y).all():
            raise Wrong("the graphics card returned nonsense")
        return np.clip(np.sign(y) * np.floor(np.abs(y / SCALE) + 0.5), -127, 127).astype(np.int8)

    def rows(self, frames):
        """66 frames -> 64 rows."""
        out = np.empty((GROUP,) + ROW, np.int8)
        for j in range(4):
            out[j::4] = self.run(quarter(frames, j))
        return out

    def drop(self):
        self.s = None


def quarter(frames, j):
    """Every fourth row, each from a frame and the next but one: what the model takes in one go."""
    a = np.arange(j, GROUP, 4)
    return model.frames(frames[np.stack([a, a + 2], 1).ravel()])


def sample():
    """A moving test picture."""
    y, x = np.mgrid[0:model.RES, 0:model.RES] / model.RES
    out = np.empty((model.CLIP, model.RES, model.RES, 3), np.uint8)
    for t in range(model.CLIP):
        ball = np.exp(-((x - 0.5) ** 2 + (y - 0.5 - 0.25 * np.sin(2 * np.pi * t / 15)) ** 2) / 0.02)
        for c, (a, b) in enumerate(((0.6, 0.9), (0.8, 0.6), (1.0, 0.5))):
            out[t, :, :, c] = np.clip((110 + 60 * np.sin(20 * x + 3) * np.cos(14 * y)) * a * (1 - ball) + 230 * b * ball, 0, 255)
    return out


out_lock = threading.Lock()


def tell(**what):
    with out_lock:
        sys.stdout.write(json.dumps(what) + "\n")
        sys.stdout.flush()


class Job:
    def __init__(self, folder, model_dir, device, threads):
        self.dir, self.models, self.threads, self.halt = folder, model_dir, threads, False
        self.o = json.load(open(self.at("job.json"), encoding="utf-8"))
        self.st = json.load(open(self.at("state.json"), encoding="utf-8")) if os.path.exists(self.at("state.json")) else {}
        self.enc, self.small, self.done, self.of = Encoder(model_dir, device, threads, self.check), None, 0, 0
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "halt", True))

    def at(self, name):
        return os.path.join(self.dir, name)

    def keep(self, **what):
        self.st.update(what)
        with open(self.at("state.json.part"), "w", encoding="utf-8") as fh:
            json.dump(self.st, fh)
        os.replace(self.at("state.json.part"), self.at("state.json"))

    def check(self):
        if self.halt:
            raise Stopped

    def passed(self, k=4):
        """So many passes of the big model are done."""
        self.done += k
        t = self.enc.times
        tell(step="read", done=self.done, of=max(self.of, self.done), sec=round(float(np.median(t)), 3) if t else None, card=self.enc.device != "cpu")
        self.check()

    def heads(self):
        self.small = self.small or heads.Heads(self.models, self.threads)
        return self.small

    # -------------------------------------------------------------- steps
    def run(self):
        if not model.ready(self.models):
            tell(step="models", card=False)
            model.prepare(self.models)
        if not os.path.exists(self.at("tracks.npz")):
            self.look()
        self.write()
        tell(step="done", card=False)

    def look(self):
        """Everything up to the tracks."""
        s, src = self.st, self.o["path"]
        if "size" not in s:
            tell(step="copy", p=0, card=False)
            self.keep(size=video.probe(src))
        size = s["size"]
        rough = int(size["dur"] * video.FPS)
        self.of = int(rough / 16 * 1.14)
        if "vr" not in s:
            v = self.o.get("vr")
            guess = None if v == "no" else v or video.vr_guess(size, self.o.get("name") or "")
            if guess and "yaw" not in guess:
                guess = self.aim(guess)
            self.keep(vr=guess)
        lines = video.copy_lines(size)
        if not os.path.exists(self.at("copy.mp4")):
            tell(step="copy", p=0, card=False)
            last = [0.0]

            def far(p):
                if time.time() - last[0] > 2:
                    last[0] = time.time()
                    tell(step="copy", p=round(p, 3), card=False)
            video.make_copy(src, self.at("copy.mp4"), size["dur"], lines, s["vr"], self.threads, far)
        self.check()
        if "cuts" not in s:
            tell(step="cuts", p=0, card=False)
            net = heads.session(os.path.join(model.folder(self.models), "transnet.onnx"), self.threads)

            def seen(k):
                tell(step="cuts", p=round(min(1, k / max(1, rough)), 3), card=False)
                self.check()
            n, cuts = video.cuts(self.at("copy.mp4"), lambda x: net.run(["prob"], {"frames": x[None]})[0][0], seen)
            c = video.probe(self.at("copy.mp4"))
            self.keep(frames=n, cuts=cuts, copy=[c["w"], c["h"]], gamma=video.gamma(self.at("copy.mp4"), n))
        if s["frames"] < 60:
            raise video.Unreadable("shorter than two seconds")
        self.check()
        if "parts" not in s:
            self.keep(parts=self.crop())
        self.read()
        self.enc.drop()
        self.tracks()

    def aim(self, vr):
        """Which direction of a VR video does the model understand best? First a few far apart, then around the best of them."""
        dur, src, known = self.st["size"]["dur"], self.o["path"], self.st.get("aims") or []
        times = [dur * (i + 0.5) / MOMENTS for i in range(MOMENTS)] if dur > 60 else [dur / 3]
        self.of += (len(AIMS) + 4) * len(times) * 4

        def sure(yaw, pitch):
            hit = next((a for a in known if a[:2] == [yaw, pitch]), None)
            if hit:
                self.done += 4 * len(times)
                return hit[2]
            c = []
            for t in times:
                f = video.window(src, model.RES, int(t * video.FPS), WINDOW, video.chain("format=yuv420p", video.vr_filter(dict(vr, yaw=yaw, pitch=pitch), video.LINES)))
                if f is not None:
                    c.append(self.heads().sure(self.enc.rows(f)))
                self.passed()
            known.append([yaw, pitch, float(np.mean(c)) if c else 0.0])
            self.keep(aims=known)
            return known[-1][2]

        def best(of, start):
            for a in of:
                c = sure(*a)
                if c > start[1] + (crop.MARGIN if start[0] == AIMS[0] else 0):
                    start = (a, c)
            return start
        first = best(AIMS[1:], (AIMS[0], sure(*AIMS[0])))
        (y, p), c = best([(first[0][0] + dy, max(-85.0, min(60.0, first[0][1] + dp))) for dy, dp in ((-15, 0), (15, 0), (0, -13), (0, 13))], (first[0], first[1] + 0.01))
        return dict(vr, yaw=y, pitch=p, sure=round(c, 3), found=True)

    def plain(self):
        """The filter for uncropped frames: a copy with more lines than the model knows is made smaller first."""
        return video.chain(video.gamma_filter(self.st["gamma"]), "scale=-2:%d:flags=bicubic" % video.LINES if self.st["copy"][1] > video.LINES else "")

    def cropped(self, rect):
        f = crop.crop_filter(rect, *self.st["copy"])
        return video.chain(video.gamma_filter(self.st["gamma"]), f) if f else self.plain()

    def crop(self):
        n, copy, starts = self.st["frames"], self.at("copy.mp4"), crop.samples(self.st["frames"])
        rec = GROUP * BYTES + GROUP * 5 * 8 + 2 * model.RES
        done = whole(self.at("scout.bin"), rec)
        self.of = len(starts) * 4 + 4 * -(-n // GROUP)
        self.done = 4 * done
        with open(self.at("scout.bin"), "ab") as fh:
            for i in range(done, len(starts)):
                f = video.window(copy, model.RES, starts[i], min(WINDOW, n), self.plain())
                if f is None:
                    raise OSError("the copy is shorter than it was")
                if len(f) < WINDOW:                                     # a very short video: its last frame stands still
                    f = np.concatenate([f, np.repeat(f[-1:], WINDOW - len(f), 0)])
                rows = self.enc.rows(f)
                if i == 0:
                    signal_there(rows)
                votes = np.array([crop.vote(self.heads().gate(r)) for r in rows], np.float64)
                fh.write(rows.tobytes() + votes.tobytes() + crop.bright(f[0]).tobytes())
                fh.flush()
                self.passed()
        raw = np.memmap(self.at("scout.bin"), np.uint8, "r", shape=(len(starts), rec))
        votes = np.frombuffer(raw[:, GROUP * BYTES:GROUP * BYTES + GROUP * 40].tobytes(), np.float64).reshape(-1, 5)
        pic = crop.picture(raw[:, -2 * model.RES:].max(0).reshape(2, model.RES))
        frames, shots = np.concatenate([np.arange(s, s + GROUP) for s in starts]), crop.shots(self.st["cuts"], n)
        inside = frames < n
        rects = crop.decide(votes[inside], frames[inside], shots, pic)
        ends = shots[1:] + [n]
        where = {s: [a for a in starts if shots[s] <= a < ends[s] and a + WINDOW <= n][:2] for s in range(len(shots))}
        todo = [s for s, r in enumerate(rects) if r != crop.FULL and where[s] and ends[s] - shots[s] >= 10 * video.FPS]      # shorter ones are not worth the time
        moved = self.st.get("moved") or {}
        self.of += sum(4 * len(where[s]) for s in todo)
        for s in todo:
            if str(s) not in moved:
                moved[str(s)] = list(self.place(rects[s], where[s], pic))
                self.keep(moved=moved)
            rects[s] = tuple(moved[str(s)])
        return [[f, list(r)] for f, r in crop.merge(rects, shots)]

    def place(self, rect, at, pic):
        """The same part a little further left, right, up or down, if the model is clearly surer there."""
        def sure(r):
            c = []
            for a in at:
                c.append(self.heads().sure(self.enc.rows(video.window(self.at("copy.mp4"), model.RES, a, WINDOW, self.cropped(r)))))
                self.passed()
            return float(np.mean(c))
        here = sure(rect)
        if here >= crop.SURE:
            return rect
        others = crop.places(rect, pic)
        self.of += 4 * len(at) * len(others)
        c, r = max(((sure(r), r) for r in others), key=lambda x: x[0], default=(0, rect))
        return r if c - here >= crop.MARGIN else rect

    def read(self):
        """The main pass: every frame gets its row."""
        n, path, parts = self.st["frames"], self.at("rows.i8"), [(f, self.cropped(tuple(r))) for f, r in self.st["parts"]]
        full, ends = [tuple(r) == crop.FULL for _, r in self.st["parts"]], [f for f, _ in parts[1:]] + [n]
        windows = max(0, (n - 2) // GROUP)
        done = min(whole(path, GROUP * BYTES), windows)
        if os.path.exists(path) and os.path.getsize(path) == n * BYTES:
            return
        cut(path, done * GROUP * BYTES)
        scout, rec = None, GROUP * BYTES + GROUP * 40 + 2 * model.RES
        if os.path.exists(self.at("scout.bin")):
            scout = np.memmap(self.at("scout.bin"), np.uint8, "r", shape=(whole(self.at("scout.bin"), rec), rec))

        def known(w):
            """The rows of a sample, if this window is one and the picture was not cropped here."""
            i, rest = divmod(w * GROUP, crop.EVERY)
            if scout is None or rest or i >= len(scout) or not all(k for (f, _), end, k in zip(parts, ends, full) if f < w * GROUP + WINDOW and end > w * GROUP):
                return None
            return scout[i, :GROUP * BYTES]
        self.done, self.of = 0, 4 * sum(known(w) is None for w in range(done, windows)) + 4 * (n > windows * GROUP)
        with open(path, "ab") as fh:
            for w, rows in self.ahead(windows, done, parts, known):
                if w == 0:
                    signal_there(rows)
                fh.write(rows.tobytes())
                fh.flush()
                self.passed(0)
            while (have := fh.tell() // BYTES) < n:                     # the rest: a window that ends with the last frame, which then stands still
                a = min(have, max(0, n - GROUP))
                p = video.Parts(self.at("copy.mp4"), model.RES, parts, a)
                try:
                    f = [p.read() for _ in range(n - a)]
                finally:
                    p.close()
                if any(x is None for x in f):
                    raise OSError("the copy is shorter than it was")
                rows = self.enc.rows(np.stack(f + [f[-1]] * (WINDOW - len(f))))
                fh.write(rows[have - a:min(GROUP, n - a)].tobytes())
                fh.flush()
                self.passed()

    def ahead(self, windows, first, parts, known):
        """Reading and preparing the frames goes on while the card calculates. Gives (window, its rows)."""
        q, over = queue.Queue(2), threading.Event()

        def put(x):
            while not over.is_set():
                try:
                    return q.put(x, timeout=1)
                except queue.Full:
                    pass

        def feed():
            p, buf = video.Parts(self.at("copy.mp4"), model.RES, parts, first * GROUP), []
            try:
                for w in range(first, windows):
                    while len(buf) < WINDOW:
                        x = p.read()
                        if x is None:
                            raise OSError("the copy is shorter than it was")
                        buf.append(x)
                    if known(w) is None:
                        f = np.stack(buf)
                        for j in range(4):
                            put((w, j, quarter(f, j)))
                    else:
                        put((w, None, None))
                    del buf[:GROUP]
                    if over.is_set():
                        return
                put(None)
            except Exception as exc:  # noqa: BLE001  - told to the main thread
                put(exc)
            finally:
                p.close()
        t = threading.Thread(target=feed, daemon=True)
        t.start()
        rows = np.empty((GROUP,) + ROW, np.int8)
        try:
            while (x := q.get()) is not None:
                if isinstance(x, Exception):
                    raise x
                w, j, x = x
                if j is None:
                    yield w, known(w)
                    continue
                rows[j::4] = self.enc.run(x)
                self.passed(1)
                if j == 3:
                    yield w, rows
        finally:
            over.set()

    def tracks(self):
        """The small models. After that nothing needs the video or the big files any more."""
        n, shots = self.st["frames"], video.shot_rows(self.st["cuts"], self.st["frames"])

        def far(p):
            tell(step="write", p=round(p, 3), card=False)
            self.check()
        t = self.heads().tracks(np.memmap(self.at("rows.i8"), np.int8, "r", shape=(n,) + ROW), shots, far)
        np.savez_compressed(self.at("tracks.part.npz"), shots=np.array(shots), **t)
        os.replace(self.at("tracks.part.npz"), self.at("tracks.npz"))
        for f in ("copy.mp4", "scout.bin", "rows.i8"):
            if os.path.exists(self.at(f)):
                os.remove(self.at(f))

    def write(self):
        """The strokes."""
        with np.load(self.at("tracks.npz")) as z:
            t = {k: z[k] for k in z.files}
        shots, late = t.pop("shots").tolist(), int(round(self.st["size"]["start"] * 1000))
        acts, conf = heads.script(t, shots, self.heads().c), t["conf"]
        with open(self.at("script.json.part"), "w", encoding="utf-8") as fh:
            json.dump({"actions": [[int(a) + late, int(p)] for a, p in acts], "sure": round(float(np.nanmean(conf)), 3), "pack": model.PACK,
                       "conf": [round(100 * float(np.nan_to_num(np.nanmean(conf[i:i + video.FPS])))) for i in range(0, len(conf), video.FPS)],      # for every second
                       "vr": self.st["vr"], "shots": len(shots) - 1, "parts": len(self.st["parts"])}, fh)
        os.replace(self.at("script.json.part"), self.at("script.json"))


def whole(path, size):
    """So many complete records are in a file; a half one at the end (we were killed) is cut off."""
    k = os.path.getsize(path) // size if os.path.exists(path) else 0
    cut(path, k * size)
    return k


def cut(path, size):
    if os.path.exists(path) and os.path.getsize(path) > size:
        os.truncate(path, size)


def signal_there(rows):
    if np.count_nonzero(rows) * 100 < rows.size:
        raise Wrong("the graphics card returned an empty result")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--job", required=True)
    p.add_argument("--models", required=True)
    p.add_argument("--device", default="gpu:0")       # cpu, gpu:<n>
    p.add_argument("--threads", type=int, default=3)
    a = p.parse_args()
    try:
        os.nice(15)
        os.sched_setscheduler(0, os.SCHED_BATCH, os.sched_param(0))
    except (OSError, AttributeError):
        pass
    job = Job(a.job, a.models, a.device, a.threads)
    try:
        job.run()
    except Exception as exc:  # noqa: BLE001
        if job.halt:                                    # also if ffmpeg was ended together with us
            tell(step="stopped", card=False)
        elif isinstance(exc, (video.Unreadable, Wrong)):
            tell(step="failed", err=str(exc)[:300], card=False, fault="card" if isinstance(exc, Wrong) else "video")
        else:
            raise


if __name__ == "__main__":
    main()
