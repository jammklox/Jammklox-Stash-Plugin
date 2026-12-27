"""Model server for the plugin "Stash AI (local)".

POST /tags or /markers with {"image": data URL of the sprite, "vtt": data URL or text, "threshold": 0.4}
returns {"result": ...}. One picture at a time, nothing is stored, no outgoing connections.
"""

import base64
import io
import json
import os
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import numpy as np
import onnxruntime as ort
from PIL import Image

MODEL = os.environ.get("MODEL", "/app/model.onnx")
THREADS = int(os.environ.get("THREADS", "3"))
PORT = int(os.environ.get("PORT", "7860"))
MAX_BODY = 40 * 1024 * 1024
MAX_FRAMES = 1000
BATCH = 8           # keeps the memory use small and constant
CLASSES = ["69", "Anal", "Ass Licking", "Ball Licking", "Blow Job", "Butter Churner", "Cowgirl", "Cumshot", "Dildo",
           "Doggy Style", "Double Penetration", "Face Fuck", "Face Sitting", "Fingering", "Flatiron", "Gape", "Hand Job",
           "Kissing", "Kneeling", "Missionary", "Pussy Licking", "Reverse Cowgirl", "Scissoring", "Seashell", "Side Fuck",
           "Table Top", "Tit Job", "Vaginal Penetration"]
Image.MAX_IMAGE_PIXELS = 100_000_000


class BadRequest(Exception):
    pass


def from_data_url(value):
    if not isinstance(value, str) or not value.startswith("data:") or "," not in value:
        raise BadRequest("expected a data URL")
    try:
        return base64.b64decode(value.split(",", 1)[1])
    except ValueError:
        raise BadRequest("broken data URL")


def parse_vtt(text):
    """[(x, y, width, height, seconds)] for every picture of the sprite."""
    frames, seconds = [], 0.0
    for line in text.splitlines():
        if "-->" in line:
            seconds = 0.0
            for part in line.split("-->")[0].strip().split(":"):
                seconds = seconds * 60 + float(part)
            continue
        found = re.search(r"xywh=(\d+),(\d+),(\d+),(\d+)", line)
        if found:
            frames.append(tuple(int(n) for n in found.groups()) + (seconds,))
    return frames


def to_input(sprite, frame):
    x, y, w, h = frame[:4]
    picture = sprite.crop((x, y, x + w, y + h)).resize((224, 224), Image.BILINEAR)
    data = np.asarray(picture, dtype=np.float32) / 255.0
    data = (data - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    return data.transpose(2, 0, 1)


def tags(frames, scores, threshold):
    """Best picture of every tag."""
    out = {}
    for c, name in enumerate(CLASSES):
        best = int(scores[:, c].argmax())
        if scores[best, c] > threshold:
            out[name] = {"prob": float(scores[best, c]), "frame": best, "offset": list(frames[best][:4]), "time": frames[best][4]}
    return out


def markers(frames, scores, threshold):
    """A marker where a tag starts that at least two pictures in a row show."""
    hits = [i for i in range(len(frames)) if (scores[i] > threshold).any()]
    out, last = [], set()
    for here, following in zip(hits, hits[1:]):
        both = {c for c in range(len(CLASSES)) if scores[here, c] > threshold and scores[following, c] > threshold}
        if not both or both & last:
            continue
        last = both
        best = max(both, key=lambda c: scores[here, c])
        out.append({"id": str(uuid.uuid4()), "frame": here, "offset": list(frames[here][:4]), "time": frames[here][4],
                    "tag": {"label": CLASSES[best], "prob": float(scores[here, best])}})
    return out


class Model:
    def __init__(self, path):
        options = ort.SessionOptions()
        options.intra_op_num_threads = THREADS
        self.session = ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        self.lock = threading.Lock()

    def scores(self, sprite, frames):
        out = []
        with self.lock:
            for i in range(0, len(frames), BATCH):
                batch = np.stack([to_input(sprite, f) for f in frames[i:i + BATCH]]).astype(np.float32)
                out.append(self.session.run(None, {self.input: batch})[0])
        return 1 / (1 + np.exp(-np.concatenate(out)))


def predict(model, kind, body):
    try:
        request = json.loads(body)
        threshold = float(request.get("threshold", 0.4))
        vtt = request.get("vtt") or ""
        text = from_data_url(vtt).decode("utf-8", "replace") if vtt.startswith("data:") else vtt
        frames = parse_vtt(text)
        sprite = Image.open(io.BytesIO(from_data_url(request.get("image")))).convert("RGB")
    except (ValueError, AttributeError, OSError, Image.DecompressionBombError) as exc:
        raise BadRequest("unreadable sprite or VTT file (%s)" % type(exc).__name__)
    frames = [f for f in frames if f[2] and f[3] and f[0] + f[2] <= sprite.width and f[1] + f[3] <= sprite.height]
    if not frames or len(frames) > MAX_FRAMES:
        raise BadRequest("the sprite and the VTT file do not match")
    started = time.time()
    result = (markers if kind == "/markers" else tags)(frames, model.scores(sprite, frames), threshold)
    print("%s: %d pictures in %.1f s, %d results" % (kind, len(frames), time.time() - started, len(result)), flush=True)
    return result


class Handler(BaseHTTPRequestHandler):
    model = None
    timeout = 60

    def log_message(self, *args):
        pass

    def answer(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        # only pages from the same host (Stash on another port) may read the answer
        origin = self.headers.get("Origin") or ""
        if origin and urlsplit(origin).hostname == urlsplit("//" + (self.headers.get("Host") or "")).hostname:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.answer(200, {})

    def do_GET(self):
        self.answer(200, {"status": "ok"}) if self.path == "/" else self.answer(404, {"error": "not found"})

    def do_POST(self):
        try:
            if self.path not in ("/tags", "/markers"):
                return self.answer(404, {"error": "not found"})
            # a JSON type forces the browser to ask first, so foreign pages cannot start work
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                raise BadRequest("expected application/json")
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= MAX_BODY:
                raise BadRequest("the sprite is too big")
            self.answer(200, {"result": predict(self.model, self.path, self.rfile.read(size))})
        except BadRequest as exc:
            self.answer(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            print("error: %r" % exc, flush=True)
            self.answer(500, {"error": "the model server failed (%s)" % type(exc).__name__})


if __name__ == "__main__":
    Handler.model = Model(MODEL)
    print("ready on port %d, %d threads" % (PORT, THREADS), flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
