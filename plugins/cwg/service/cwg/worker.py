"""Child process that finds outlines: python -m cwg.worker <folder with the models> [--threads n]

Jobs come on stdin, answers go to stdout (see pipe.py). The payload of a job is the picture as RGB bytes.
  {do: "look", w, h}                             -> {people: [{points, score}], bytes: [..]}   one mask (PNG) per person
  {do: "click", key, w, h, points, box}          -> {bytes: [..]}                              the mask of what was clicked on; points: [[x, y, 1 = yes or 0 = no]]
Everything in parts of the picture (0 to 1). A crash ends this process only; the service starts a new one.
"""

import argparse
import collections
import io
import os
import sys
import time

from . import masks as K
from . import pipe          # cwg/__init__ switches onnxruntime's telemetry off

import numpy as np
import onnxruntime as ort
from PIL import Image


def png(a):
    out = io.BytesIO()
    Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)).save(out, "PNG", compress_level=4)
    return out.getvalue()


class Eyes:
    def __init__(self, folder, threads):
        self.folder, self.threads, self.open = folder, threads, {}
        self.seen = collections.OrderedDict()            # what MobileSAM has made of the last pictures, for the next click

    def run(self, name, feed):
        s = self.open.get(name)
        if s is None:
            o = ort.SessionOptions()
            o.log_severity_level, o.intra_op_num_threads = 3, self.threads
            s = self.open[name] = ort.InferenceSession(os.path.join(self.folder, name + ".onnx"), o, providers=["CPUExecutionProvider"])
        return s.run(None, feed)

    def people(self, im, least=0.5):
        """[{box, points, score}] in pixels, the biggest first. Without the small ones in the background."""
        k, c = 640 / max(im.size), Image.new("RGB", (640, 640), (114, 114, 114))
        c.paste(im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BILINEAR))
        boxes, points = self.run("rtmo-s", {"input": np.ascontiguousarray(np.asarray(c, np.float32)[:, :, ::-1].transpose(2, 0, 1)[None])})
        out = [{"score": float(b[4]), "box": b[:4] / k, "points": np.concatenate([p[:, :2] / k, p[:, 2:]], 1)} for b, p in zip(boxes[0], points[0]) if b[4] > least]
        size = lambda q: float((q["box"][2] - q["box"][0]) * (q["box"][3] - q["box"][1]))  # noqa: E731
        out.sort(key=size, reverse=True)
        return [q for q in out if size(q) >= 0.12 * size(out[0])][:8]

    def embed(self, im, key=None):
        if key is not None and key in self.seen:
            self.seen.move_to_end(key)
            return self.seen[key]
        k = 1024 / max(im.size)
        e = self.run("sam-encoder", {"input_image": np.asarray(im.resize((round(im.width * k), round(im.height * k)), Image.BILINEAR), np.float32)})[0]
        if key is not None:
            self.seen[key] = e
            while len(self.seen) > 4:
                self.seen.popitem(last=False)
        return e

    def mask(self, e, size, points, labels, whole=True):
        """MobileSAM's answer (above 0: belongs to it). whole: the best of its three answers of different size, for somebody as a whole.
        Otherwise its first one, the only one that is made for clicks: measured on faces, the others were useless in every third case."""
        w, h = size
        k = 1024 / max(w, h)
        m, iou = self.run("sam-decoder", {"image_embeddings": e, "point_coords": (np.asarray(points, np.float32) * k)[None], "point_labels": np.asarray(labels, np.float32)[None],
                                          "mask_input": np.zeros((1, 1, 256, 256), np.float32), "has_mask_input": np.zeros(1, np.float32), "orig_im_size": np.array([h, w], np.float32)})[:2]
        return m[0, int(iou[0][1:].argmax()) + 1 if whole else 0]

    def edges(self, im, people):
        """MODNet's mask of everybody together: it wants to see little else, so it gets the part of the picture with the people."""
        w, h = im.size
        b = np.array([q["box"] for q in people])
        lo, hi = b[:, :2].min(0), b[:, 2:].max(0)
        m = 0.1 * float((hi - lo).max())
        box = int(max(0, lo[0] - m)), int(max(0, lo[1] - 1.5 * m)), int(min(w, hi[0] + m)), int(min(h, hi[1] + m))
        c = im.crop(box)
        k = min(512 / min(c.size), 1024 / max(c.size))
        a, b = (max(32, round(v * k / 32) * 32) for v in c.size)
        y = self.run("modnet", {"input": ((np.asarray(c.resize((a, b), Image.BILINEAR), np.float32) / 255 - 0.5) / 0.5).transpose(2, 0, 1)[None]})[0][0, 0]
        out = np.zeros((h, w), np.float32)
        out[box[1]:box[3], box[0]:box[2]] = K.scaled(y, c.width, c.height)
        return out

    def look(self, im, job):
        people = self.people(im)
        if not people:
            return {"people": [], "bytes": []}, b""
        e, logits = self.embed(im), []
        for i, q in enumerate(people):
            good, b = q["points"][q["points"][:, 2] > 0.5][:, :2], q["box"]
            other = [o["points"][o["points"][:, 2] > 0.6][:, :2] for j, o in enumerate(people) if j != i]
            other = np.concatenate(other) if other else np.zeros((0, 2))
            other = other[((other > b[:2]) & (other < b[2:])).all(1)][:6]
            logits.append(self.mask(e, im.size, np.concatenate([good, other, b.reshape(2, 2)]), np.r_[np.ones(len(good)), np.zeros(len(other)), 2, 3]))
        out = [png(a) for a in K.fuse(K.gray(im), logits, self.edges(im, people), people)]
        size = np.array([im.width, im.height, 1], np.float32)
        return {"people": [{"score": round(q["score"], 3), "points": [[round(float(v), 4) for v in p] for p in q["points"] / size]} for q in people], "bytes": [len(x) for x in out]}, b"".join(out)

    def click(self, im, job):
        size = np.array(im.size, np.float32)
        clicks, labels = [np.array(p[:2]) * size for p in job["points"]], [int(bool(p[2])) for p in job["points"]]
        mine, b = [p for p, y in zip(clicks, labels) if y], np.array(job["box"]).reshape(2, 2) * size if job.get("box") else None
        if b is not None and any((p < b[0] - 0.1 * (b[1] - b[0])).any() or (p > b[1] + 0.1 * (b[1] - b[0])).any() for p in mine):
            b = None                                     # the user shows that it is somewhere else
        if b is None:
            points, labels = [*clicks, np.zeros(2)], [*labels, -1]                       # "no box", as the model was trained
        elif clicks:
            points, labels = [*clicks, *b], [*labels, 2, 3]
        else:                                            # the middle helps a lot when the box is a bit off
            points, labels = [b.mean(0), *b], [1, 2, 3]
        L = self.mask(self.embed(im, job.get("key")), im.size, points, labels, whole=False)
        S, body = 1 / (1 + np.exp(-np.clip(L, -20, 20))), max(1.0, float(np.sqrt((L > 0).sum())))
        a = K.step(K.fit_edges(K.gray(im), S, max(2, round(0.012 * body))), 0.25, 0.75)
        a = K.tidy(np.where(K.shrink(L > 0, max(1, round(0.018 * body))), 1, a), [(p[0], p[1], 1.0) for p in mine])
        out = png(a)
        return {"bytes": [len(out)]}, out


def main():
    p = argparse.ArgumentParser(prog="cwg.worker")
    p.add_argument("models")
    p.add_argument("--threads", type=int, default=3)
    a = p.parse_args()
    eyes, out = Eyes(a.models, a.threads), sys.stdout.buffer
    sys.stdout = sys.stderr                              # nothing else may get into the answers
    while True:
        job = pipe.read(sys.stdin.buffer)
        if job is None:
            return
        head, data = job
        t = time.time()
        try:
            im = Image.frombytes("RGB", (head["w"], head["h"]), data)
            res, payload = {"look": eyes.look, "click": eyes.click}[head["do"]](im, head)
            res["ms"] = round(1000 * (time.time() - t))
        except Exception as exc:  # noqa: BLE001  - this picture fails, the next one may work
            res, payload = {"error": "%s: %s" % (type(exc).__name__, exc)}, b""
        out.write(pipe.pack(res, payload))
        out.flush()


if __name__ == "__main__":
    main()
