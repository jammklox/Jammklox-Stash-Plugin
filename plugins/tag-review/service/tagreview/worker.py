"""Child process that looks at pictures. One JSON job per line on stdin, framed results on stdout.

A broken file or a crashing graphics driver ends this process only; the service starts a new one.
Result: <I head length> <I payload length> head (JSON) payload (float16 fingerprints, then float16 faces)
"""

import argparse
import collections
import io
import json
import os
import struct
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import feats, models   # noqa: F401  (tagreview/__init__ switches onnxruntime's telemetry off)

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageFile, ImageOps

ImageFile.LOAD_TRUNCATED_IMAGES = True
Image.MAX_IMAGE_PIXELS = 400_000_000
BATCH = 4
REF = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]])
SMALL_FACE = 90          # narrower than this in the thumbnail: take the face from the original file
MIN_FACE = 28            # narrower than this even there: not usable
SAME_FRAME = 0.97        # frames of a scene more alike than this count once
FEWEST = 48              # frames of a close look, however slow the computer is


# ------------------------------------------------------------------ devices
def gpu_ep():
    try:
        import onnxruntime_ep_webgpu as w
        ort.register_execution_provider_library("webgpu", w.get_library_path())
        return next((d for d in ort.get_ep_devices() if d.ep_name == w.get_ep_name()), None)
    except Exception as exc:  # noqa: BLE001  - no package, no Vulkan, no card: the processor does it
        print("no graphics card for this: %s" % str(exc)[:200], file=sys.stderr)
        return None


def session(path, threads, ep=None, adapter=None):
    o = ort.SessionOptions()
    o.log_severity_level = 3
    o.intra_op_num_threads = threads
    if ep is None:
        return ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
    o.add_provider_for_devices([ep], {"adapterIndex": str(adapter)})
    return ort.InferenceSession(path, sess_options=o)


def pick_device(want, model_dir, threads):
    """Returns (ep, adapter, ms per picture). A card is used only if it is right *and* clearly faster."""
    path = os.path.join(model_dir, "siglip2-vision.onnx")
    ep = None if want == "cpu" else gpu_ep()
    x = np.random.default_rng(0).standard_normal((BATCH, 3, 256, 256)).astype(np.float32) * 0.5

    def timed(s, k=2, limit=1e9):
        t = time.time()
        y = s.run(["pooler_output"], {"pixel_values": x})[0]
        if 1000 * (time.time() - t) / BATCH > limit:                    # a software renderer: do not wait for more of it
            return y, None
        t = time.time()
        for _ in range(k):
            y = s.run(["pooler_output"], {"pixel_values": x})[0]
        return y, 1000 * (time.time() - t) / k / BATCH

    if ep is None:
        return None, None, 0
    ref, cpu_ms = timed(session(path, threads), 1)
    best = (None, None, cpu_ms)
    for a in ([int(want[4:])] if want.startswith("gpu:") else range(4)):
        try:
            y, ms = timed(session(path, threads, ep, a), limit=max(6000.0, 8 * cpu_ms))
        except Exception as exc:  # noqa: BLE001
            print("adapter %d: %s" % (a, str(exc)[:160]), file=sys.stderr)
            break
        if ms is None:
            print("adapter %d: far too slow" % a, file=sys.stderr)
            continue
        same = float((y * ref).sum() / np.sqrt((y * y).sum() * (ref * ref).sum()))
        print("adapter %d: %.0f ms per picture (processor %.0f), same result %.5f" % (a, ms, cpu_ms, same), file=sys.stderr)
        if same > 0.999 and ms < best[2] * 0.75:
            best = (ep, a, ms)
            if ms < cpu_ms / 2:
                break
    return best


# ------------------------------------------------------------------ faces
class Faces:
    def __init__(self, model_dir, threads):
        self.det = session(os.path.join(model_dir, "face-det.onnx"), threads)
        self.rec = session(os.path.join(model_dir, "face-rec.onnx"), threads)
        self.di, self.ri = self.det.get_inputs()[0].name, self.rec.get_inputs()[0].name

    def find(self, im, limit=5, least=0.6):
        """[(score, box, 5 points)] in pixels of im, biggest first."""
        size, s = 640, 640 / max(im.size)
        c = Image.new("RGB", (size, size))
        c.paste(im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.BILINEAR), (0, 0))
        out = self.det.run(None, {self.di: ((np.asarray(c, np.float32) - 127.5) / 128).transpose(2, 0, 1)[None]})
        by = {k: sorted((o for o in out if o.shape[-1] == k), key=lambda o: -o.size) for k in (1, 4, 10)}
        S, B, K = [], [], []
        for st, a, b, k in zip((8, 16, 32), by[1], by[4], by[10]):
            a = a.reshape(-1)
            j = np.flatnonzero(a > least)
            if not len(j):
                continue
            g = size // st
            c0 = np.stack([(j // 2) % g * st, (j // 2) // g * st], 1).astype(np.float32)
            d = b.reshape(-1, 4)[j] * st
            S.append(a[j])
            B.append(np.concatenate([c0 - d[:, :2], c0 + d[:, 2:]], 1))
            K.append(k.reshape(-1, 5, 2)[j] * st + c0[:, None])
        if not S:
            return []
        S, B, K = np.concatenate(S), np.concatenate(B) / s, np.concatenate(K) / s
        keep = []
        for i in np.argsort(-S):
            w = np.minimum(B[i, 2:], B[keep, 2:]) - np.maximum(B[i, :2], B[keep, :2]) if keep else np.zeros((0, 2))
            inter = np.prod(np.clip(w, 0, None), axis=1)
            area = np.prod(B[:, 2:] - B[:, :2], axis=1)
            if not keep or (inter / (area[i] + area[keep] - inter)).max() < 0.4:
                keep.append(int(i))
        keep = sorted(keep, key=lambda i: -(B[i, 2] - B[i, 0]))[:limit]
        return [(float(S[i]), B[i], K[i]) for i in keep]

    def embed(self, im, pts):
        A, y = [], []
        for (u, v), (x0, y0) in zip(REF, pts):
            A += [[u, -v, 1, 0], [v, u, 0, 1]]
            y += [x0, y0]
        a, b, c, d = np.linalg.lstsq(np.array(A), np.array(y, dtype=np.float64), rcond=None)[0]
        crop = im.transform((112, 112), Image.AFFINE, (a, -b, c, b, a, d), Image.BILINEAR)
        e = self.rec.run(None, {self.ri: ((np.asarray(crop, np.float32) - 127.5) / 127.5).transpose(2, 0, 1)[None]})[0].reshape(-1)
        return e / np.linalg.norm(e)

    def all(self, im, full=None, limit=5):
        """Faces with fingerprint. full() gives the original for small faces."""
        res, big = [], None
        for s, b, k in self.find(im, limit):
            src, px = im, float(b[2] - b[0])
            if px < SMALL_FACE and full is not None:
                if big is None:
                    big = full() or im
                f = big.width / im.width
                if f > 1.3:
                    src, k, px = big, k * f, px * f
            if px >= MIN_FACE:
                res.append({"box": [round(float(v), 4) for v in (b / np.array([im.width, im.height] * 2)).clip(0, 1)],
                            "s": round(s, 3), "px": round(px), "e": self.embed(src, k)})
        return res


# ------------------------------------------------------------------ loading
def http(url, key):
    req = urllib.request.Request(url, headers=dict({"User-Agent": "tag-review"}, **({"ApiKey": key} if key else {})))
    with urllib.request.urlopen(req, timeout=60) as r:
        if "svg" in (r.headers.get("Content-Type") or "") or "/login" in r.url:
            raise ValueError("no picture")
        return r.read()


def open_image(src):
    im = Image.open(src)
    im.seek(0)
    return ImageOps.exif_transpose(im).convert("RGB")


def load_picture(job):
    p = job.get("full")
    try:
        im = open_image(io.BytesIO(http(job["url"], job.get("key"))))
    except Exception:  # noqa: BLE001  - Stash sometimes keeps an empty thumbnail: then the original has to do
        if not p or not os.path.isfile(p):
            raise
        im = open_image(p)
        im.thumbnail((1280, 1280))

    def full():
        try:
            if p and os.path.isfile(p):
                big = Image.open(p)
                if big.format == "JPEG" and max(big.size) > 3000:
                    big.draft("RGB", (big.width // 2, big.height // 2))
                big = ImageOps.exif_transpose(big).convert("RGB")
                if abs(big.width / big.height - im.width / im.height) < 0.03:
                    return big
        except Exception:  # noqa: BLE001  - then the thumbnail has to do
            pass
        return None
    return [(0.0, im)], full


def video_frames(path, want, biggest=960, step=4.0):
    """A frame every `step` seconds, but not more than `want`, as (second, picture)."""
    import av
    res = []
    with av.open(path) as c:
        s = c.streams.video[0]
        dur = float(c.duration / av.time_base) if c.duration else float((s.duration or 0) * s.time_base)
        n = int(np.clip(round(dur / step), 3, want))
        start = float((s.start_time or 0) * s.time_base)

        def take(fr):
            f = min(1.0, biggest / max(fr.width, fr.height))
            im = fr.to_image(width=max(2, int(fr.width * f) // 2 * 2), height=max(2, int(fr.height * f) // 2 * 2))
            rot = getattr(fr, "rotation", 0) or 0
            return im.rotate(rot, expand=True) if rot else im

        gap, last = dur / n, -1.0
        for i in range(n):
            t = (i + 0.5) * gap
            try:
                c.seek(int((t + start) / s.time_base), stream=s)            # lands on the key frame before t
                for k, fr in enumerate(c.decode(s)):
                    at = float(fr.pts * s.time_base) - start if fr.pts is not None else t
                    # far too early or the same key frame as before (long gaps, GIFs): go on, but not forever
                    if (at >= t - gap and at > last + 0.05) or k >= 240:
                        if at > last + 0.05:
                            res.append((round(max(0.0, at), 2), take(fr)))
                            last = at
                        break
            except (av.error.FFmpegError, OSError, ValueError):
                continue
    if len(res) < 2:                                   # files that cannot seek (many GIFs): read through once
        with av.open(path) as c:
            fr = [(float(f.time or 0), f) for _, f in zip(range(600), c.decode(video=0))]
            pick = fr[::max(1, len(fr) // max(3, min(want, len(fr))))][:want]
            res = [(round(t, 2), f.to_image()) for t, f in pick]
    if not res:
        raise ValueError("no frame could be read")
    return res


def load(job):
    if job["kind"] == 1:
        return video_frames(job["full"], job.get("frames") or 24, job.get("biggest") or 960, job.get("step") or 4.0), None
    return load_picture(job)


# ------------------------------------------------------------------ main
class Worker:
    def __init__(self, a):
        self.a = a
        self.fd = os.fdopen(os.dup(1), "wb", buffering=0)     # results go here; stray prints of libraries to stderr
        os.dup2(2, 1)
        self.lock = threading.Lock()
        ep, adapter, ms = pick_device(a.device, a.models, a.threads)
        self.gpu = ep is not None
        self.sig = session(os.path.join(a.models, "siglip2-vision.onnx"), a.threads, ep, adapter)
        joy = os.path.join(a.models, "joytag-feat.onnx")
        self.joy = session(joy, a.threads, ep, adapter)
        if self.gpu:                                              # the card must be right with this model too
            cpu, x = session(joy, a.threads), {"input": np.random.default_rng(1).standard_normal((1, 3, 448, 448)).astype(np.float32)}
            p, q = cpu.run(None, x)[0], self.joy.run(None, x)[0]
            if not np.isfinite(q).all() or float((p * q).sum() / np.sqrt((p * p).sum() * (q * q).sum())) < 0.999:
                print("the graphics card makes mistakes with JoyTag, the processor does that part", file=sys.stderr)
                self.joy = cpu
        k = max(1, a.threads if self.gpu else 1)
        self.faces = Faces(a.models, 1 if self.gpu else a.threads)
        self.fpool, self.lpool = ThreadPoolExecutor(k), ThreadPoolExecutor(3)
        self.send({"ready": True, "device": "gpu:%d" % adapter if self.gpu else "cpu", "ms": round(ms)})

    def send(self, head, *arrays):
        pay = b"".join(np.asarray(x, dtype="<f2").tobytes() for x in arrays)
        h = json.dumps(head).encode()
        with self.lock:
            data = struct.pack("<II", len(h), len(pay)) + h + pay
            while data:
                data = data[self.fd.write(data):]

    def run_sig(self, ims):
        out = []
        for i in range(0, len(ims), BATCH):
            x = np.stack([models.siglip_input(im) for im in ims[i:i + BATCH]])
            out.append(self.sig.run(["pooler_output"], {"pixel_values": x})[0])
        y = np.concatenate(out)
        if not np.isfinite(y).all():
            raise RuntimeError("the graphics card returned nonsense")
        return y / np.linalg.norm(y, axis=1, keepdims=True)

    def run_joy(self, ims):
        out = []
        for i in range(0, len(ims), BATCH):
            out.append(self.joy.run(None, {"input": np.stack([models.joytag_input(im) for im in ims[i:i + BATCH]])})[0])
        y = np.concatenate(out)
        if not np.isfinite(y).all():
            raise RuntimeError("the graphics card returned nonsense")
        return y

    def result(self, job, ts, sig, joy, faces, t0, at=None):
        head = {"row": job["row"], "n": len(ts), "t": ts, "ms": round(1000 * (time.time() - t0)),
                "faces": [{"f": f, "box": x["box"], "s": x["s"], "px": x["px"]} for f, x in faces]}
        if at:
            head["at"] = at
        self.send(head, np.concatenate([sig, joy], 1), np.stack([x["e"] for _, x in faces]) if faces else np.zeros((0, 512)))

    def pictures(self, items):
        t0 = time.time()
        ims = [fr[0][1] for _, fr, _ in items]
        fut = [self.fpool.submit(self.faces.all, im, full) if job.get("faces") else None for (job, _, full), im in zip(items, ims)]
        sig, joy = self.run_sig(ims), self.run_joy(ims)
        for i, (job, _, _) in enumerate(items):
            self.result(job, [0.0], sig[i:i + 1], joy[i:i + 1], [(0, x) for x in (fut[i].result() if fut[i] else [])], t0)

    def scene(self, job, fr):
        t0 = time.time()
        if job.get("limit") and len(fr) > FEWEST:         # seconds: a slow computer looks at fewer frames, so that nothing else has to wait for long
            some = [im for _, im in fr[::len(fr) // BATCH][:BATCH]]
            self.run_sig(some), self.run_joy(some)
            n = max(FEWEST, int(job["limit"] * BATCH / (time.time() - t0)))
            fr = [fr[i] for i in np.linspace(0, len(fr) - 1, n).astype(int)] if n < len(fr) else fr
        sig = self.run_sig([im for _, im in fr])
        keep, at = [], []                                 # at: every moment, and which of the kept frames it looks like
        for i, (t, _) in enumerate(fr):
            like = sig[keep] @ sig[i] if keep else np.zeros(1)
            if not keep or like.max() < SAME_FRAME:
                keep.append(i)
                at.append([t, len(keep) - 1])
            else:
                at.append([t, int(like.argmax())])
        fut = []
        if job.get("faces"):
            for i in sorted(set(keep[int(x)] for x in np.linspace(0, len(keep) - 1, min(8, len(keep))))):
                fut.append((keep.index(i), self.fpool.submit(self.faces.all, fr[i][1], None, 3)))
        joy = self.run_joy([fr[i][1] for i in keep])
        self.result(job, [fr[i][0] for i in keep], sig[keep], joy, [(f, x) for f, u in fut for x in u.result()], t0, at)

    def reference(self, job):
        """Profile picture of a performer: only the biggest face counts."""
        try:
            im = open_image(io.BytesIO(http(job["url"], job.get("key"))))
            if max(im.size) > 1000:
                im.thumbnail((1000, 1000))
            f = self.faces.all(im, None, 1)
        except Exception as exc:  # noqa: BLE001
            return self.send({"row": None, "ref": job["ref"], "err": ("%s: %s" % (type(exc).__name__, exc))[:200]})
        self.send({"ref": job["ref"], "n": len(f), "box": f[0]["box"] if f else []}, *([f[0]["e"]] if f else []))

    def loop(self):
        ahead, feed, end = collections.deque(), threading.Condition(), [False]

        def reader():
            for line in sys.stdin:
                job = json.loads(line)
                with feed:
                    ahead.append((job, None if "ref" in job else self.lpool.submit(load, job)))
                    feed.notify()
            with feed:
                end[0] = True
                feed.notify()
        threading.Thread(target=reader, daemon=True).start()
        while True:
            with feed:
                while not ahead and not end[0]:
                    feed.wait()
                if not ahead:
                    return
                batch = [ahead.popleft()]
                while (len(batch) < BATCH and ahead and "ref" not in batch[0][0] and batch[0][0]["kind"] == 0
                       and "ref" not in ahead[0][0] and ahead[0][0]["kind"] == 0):
                    batch.append(ahead.popleft())
            ready = []
            for job, fut in batch:
                try:
                    if fut is None:
                        self.fpool.submit(self.reference, job)
                    else:
                        fr, full = fut.result()
                        if job["kind"] == 1:
                            self.scene(job, fr)
                        else:
                            ready.append((job, fr, full))
                except (RuntimeError, MemoryError):          # the card or memory: let the service restart us
                    raise
                except Exception as exc:  # noqa: BLE001
                    self.send({"row": job.get("row"), "ref": job.get("ref"), "err": ("%s: %s" % (type(exc).__name__, exc))[:200]})
            if ready:
                self.pictures(ready)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--models", required=True)
    p.add_argument("--device", default="auto")       # auto, cpu, gpu:<n>
    p.add_argument("--threads", type=int, default=3)
    a = p.parse_args()
    try:
        os.nice(15)
        os.sched_setscheduler(0, os.SCHED_BATCH, os.sched_param(0))
    except (OSError, AttributeError):
        pass
    Worker(a).loop()


if __name__ == "__main__":
    main()
