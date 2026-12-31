"""Reading videos with ffmpeg the way GoblinScript does (Copyright (c) 2026 ofs69, MIT, see LICENSE).

Every video is first copied to 30 frames a second and 480 to 576 lines. That is what the model has learned from, and in the
copy every frame can be found again exactly. All later steps read the copy.
"""

import collections
import json
import math
import os
import re
import subprocess
import threading

import numpy as np

FPS = 30
LINES, MOST_LINES = 480, 576             # the copy's height: what the model knows, and what a cropped part still needs
DEAD = 26                                # darker than this everywhere: a black bar
FOV = 90.0                               # what is cut out of a VR picture, in degrees


class Unreadable(ValueError):
    """The video itself cannot be used."""


def _run(cmd, timeout=180):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    if r.returncode:
        raise Unreadable("%s: %s" % (cmd[0], " | ".join(r.stderr.decode("utf-8", "replace").strip().splitlines()[-3:])[:300] or "failed"))
    return r.stdout


def probe(path):
    """{w, h, dur, start, stereo, spherical} of a video; w and h as it is shown. start: so much later than the sound the picture begins."""
    d = json.loads(_run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                         "stream=width,height,duration,start_time:stream_side_data=side_data_type,type,rotation:stream_disposition=attached_pic:format=duration,start_time",
                         "-of", "json", path]))
    s = next((s for s in d.get("streams") or () if s.get("width") and s.get("height") and not (s.get("disposition") or {}).get("attached_pic")), None)
    if s is None:
        raise Unreadable("there is no video in this file")
    f = d.get("format") or {}
    late = float(s.get("start_time") or 0) - float(f.get("start_time") or 0)
    out = {"w": int(s["width"]), "h": int(s["height"]), "dur": float(f.get("duration") or s.get("duration") or 0),
           "start": round(late * FPS) / FPS if 0 < late < 10 else 0.0, "stereo": None, "spherical": False}
    for x in s.get("side_data_list") or ():
        kind = str(x.get("side_data_type") or "").lower()
        if kind == "stereo 3d":
            out["stereo"] = str(x.get("type") or "").lower()
        if "spherical" in kind:
            out["spherical"] = True
        if abs(int(float(x.get("rotation") or 0))) % 180 == 90:
            out["w"], out["h"] = out["h"], out["w"]
    return out


# ------------------------------------------------------------------ VR
def vr_guess(p, name=""):
    """{layout, lens} of a VR video, None if it is an ordinary one. What the file says about itself counts first, then its name, then its shape."""
    ratio, st, name = p["w"] / p["h"], p["stereo"] or "", re.sub(r"[^a-z0-9]+", "_", "_%s_" % name.lower())
    big = p["w"] >= 2160
    layout = "sbs" if st.startswith("side by side") else "tb" if st == "top and bottom" else None
    if layout is None and big:
        if re.search(r"_(tb|ou|3dv|topbottom|overunder)_", name):
            layout = "tb"
        elif re.search(r"_(sbs|lr|3dh|180_?x_?180)_", name) and ratio >= 1.7:
            layout = "sbs"
        elif p["spherical"]:
            layout = "sbs" if ratio >= 1.9 else "tb"
        elif 1.9 <= ratio <= 2.1 and p["w"] >= 2560:
            layout = "sbs"
        elif 0.95 <= ratio <= 1.05:
            layout = "tb"
    if layout is None:
        return None
    fish = re.search(r"_(?:fisheye|mkx|vrca|rf|f)_?(180|190|200|220|52)_", name)
    eye = ratio / 2 if layout == "sbs" else ratio * 2                    # a half sphere is square, a whole one twice as wide as high
    return {"layout": layout, "lens": "fish" + fish[1].replace("52", "190") if fish else "360" if eye > 1.5 else "180"}


def _v_fov():
    return round(math.degrees(2 * math.atan(math.tan(math.radians(FOV / 2)) * 9 / 16)), 3)


AHEAD = (0.0, round(-_v_fov() / 2, 3))   # where it usually happens: straight ahead, below the horizon


def vr_filter(vr, lines):
    """One eye, and of that a flat 16:9 picture in the direction (yaw, pitch). vr: {layout, lens, yaw, pitch}."""
    crop = {"sbs": "crop=iw/2:ih:0:0,", "tb": "crop=iw:ih/2:0:0,"}.get(vr["layout"], "")
    lens = "input=hequirect:output=flat" if vr["lens"] == "180" else "input=equirect:output=flat" if vr["lens"] == "360" else \
        "input=fisheye:output=flat:ih_fov=%g:iv_fov=%g" % (int(vr["lens"][4:]), int(vr["lens"][4:]))
    return "%sv360=%s:h_fov=%g:v_fov=%g:w=%d:h=%d:yaw=%.4f:pitch=%.4f:roll=0" % (
        crop, lens, FOV, _v_fov(), int(round(lines * 16 / 9)) & ~1, lines, vr["yaw"], vr["pitch"])


LENSES = ("180", "360", "fish180", "fish190", "fish200", "fish220")


def view(path, t, vr, lines=360):
    """What this direction shows at one moment, as JPEG."""
    b = _run(["ffmpeg", "-v", "error", "-nostdin", "-ss", "%.2f" % t, "-i", path, "-map", "0:v:0", "-frames:v", "1", "-vf", vr_filter(vr, lines), "-c:v", "mjpeg", "-pix_fmt", "yuvj420p",
              "-q:v", "4", "-f", "image2pipe", "-"], 60)
    if not b:
        raise Unreadable("the video ends before that")
    return b


# ------------------------------------------------------------------ the copy
def copy_lines(p):
    """As many lines as a part of the picture needs, but not more than there are."""
    return max(LINES, min(MOST_LINES, p["h"] // 2 * 2))


def copy_command(src, dst, lines, vr=None, threads=0):
    chain = ["fps=%d" % FPS, "format=yuv420p|yuv420p10le"] + ([vr_filter(vr, lines)] if vr else []) + ["scale=-2:%d:flags=bicubic" % lines]
    return ["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-i", src, "-map", "0:v:0", "-vf", ",".join(chain), "-c:v", "libx264", "-crf", "23",
            "-preset", "medium", "-pix_fmt", "yuv420p", "-g", str(2 * FPS), "-keyint_min", str(2 * FPS), "-x264-params", "scenecut=0:open-gop=0",
            "-threads", str(threads), "-an", "-write_tmcd", "0", "-progress", "pipe:1", "-nostats", dst]


def make_copy(src, dst, dur, lines, vr=None, threads=0, tell=None):
    part = dst + ".part.mp4"
    p = subprocess.Popen(copy_command(src, part, lines, vr, threads), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    tail = collections.deque(maxlen=4)
    t = threading.Thread(target=lambda: tail.extend(x.decode("utf-8", "replace").strip() for x in p.stderr), daemon=True)
    t.start()
    try:
        for line in p.stdout:
            if tell and line.startswith(b"out_time_us=") and line[12:].strip().isdigit() and dur > 0:
                tell(min(1.0, int(line[12:]) / 1e6 / dur))
        p.wait()
    finally:
        if p.poll() is None:
            p.kill()
    t.join(5)
    if p.returncode:
        raise Unreadable("the video cannot be read: " + " | ".join(tail)[:300])
    os.replace(part, dst)


# ------------------------------------------------------------------ frames
class Frames:
    """Frames of the copy from number `start` on, as arrays (h, w, 3). A second process reads ahead."""

    def __init__(self, path, w, h, start=0, chain="", count=None):
        cmd = ["ffmpeg", "-v", "error", "-nostdin"]
        if start:
            cmd += ["-ss", "%.3f" % (start / FPS - 0.001)]
        cmd += ["-i", path, "-vf", "fps=%d,%sscale=%d:%d" % (FPS, chain + "," if chain else "", w, h)]
        if count:
            cmd += ["-frames:v", str(count)]
        self.shape, self.size = (h, w, 3), w * h * 3
        self.p = subprocess.Popen(cmd + ["-pix_fmt", "rgb24", "-f", "rawvideo", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, bufsize=self.size * 4)

    def read(self):
        """The next frame, or None at the end."""
        b = self.p.stdout.read(self.size)
        if len(b) == self.size:
            return np.frombuffer(b, np.uint8).reshape(self.shape)
        if self.p.wait() != 0:
            raise OSError("ffmpeg stopped in the middle of the copy")
        return None

    def close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.stdout.close()
        self.p.wait()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def window(path, res, start, count, chain=""):
    """Exactly `count` frames from `start` on, or None if the video ends before that."""
    with Frames(path, res, res, start, chain, count) as f:
        out = []
        while len(out) < count:
            x = f.read()
            if x is None:
                return None
            out.append(x)
    return np.stack(out)


class Parts:
    """All frames from `start` on; every part of the video with its own crop. parts: [(first frame, filter)]"""

    def __init__(self, path, res, parts, start=0):
        self.path, self.res, self.parts, self.at, self.cur = path, res, parts, start, None

    def read(self):
        k = max(i for i, p in enumerate(self.parts) if p[0] <= self.at)
        if self.cur is None or self.cur[0] != k:
            self.close()
            self.cur = (k, Frames(self.path, self.res, self.res, self.at, self.parts[k][1]))
        x = self.cur[1].read()
        if x is not None:
            self.at += 1
        elif k + 1 < len(self.parts):
            raise OSError("the copy ended at frame %d, before the next part" % self.at)
        return x

    def close(self):
        if self.cur:
            self.cur[1].close()
            self.cur = None


# ------------------------------------------------------------------ brightness
def gamma(path, n, res=384):
    """Much too dark or too bright videos are brought to the edge of what the model knows. 1.0: nothing to do."""
    found = []
    for i in range(9):
        x = window(path, res, int((0.02 + 0.96 * i / 8) * max(0, n - 1)), 1)
        if x is None:
            continue
        y = x[0].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
        y = y[(y > DEAD).any(1)][:, (y > DEAD).any(0)]
        if y.size:
            found.append(float(np.sort(y, None)[y.size // 2]) / 255)
    if not found:
        return 1.0
    m = min(0.99, max(0.01, sorted(found)[len(found) // 2]))
    to = min(0.65, max(0.28, m))
    g = min(2.0, max(0.5, math.log(m) / math.log(to)))
    return 1.0 if abs(g - 1) < 0.15 else g


def chain(*filters):
    return ",".join(f for f in filters if f)


def gamma_filter(g):
    return "" if abs(g - 1) <= 1e-3 else "eq=gamma=%.3f" % g


# ------------------------------------------------------------------ cuts
def cuts(path, net, tell=None):
    """(frames in the copy, seconds of all cuts). net: a function that gives 100 frames (27 x 48) their chance of a cut."""
    buf, prob, n, x = [], [], 0, None

    def look():
        while len(buf) >= 100:
            prob.append(net(np.stack(buf[:100]))[25:75])
            del buf[:50]
    with Frames(path, 48, 27) as f:
        while (y := f.read()) is not None:
            x, n = y, n + 1
            buf += [x] * (26 if n == 1 else 1)
            look()
            if tell and n % 1500 == 0:
                tell(n)
    if not n:
        raise Unreadable("there is no picture in this video")
    buf += [x] * (75 - (n % 50 or 50))
    look()
    prob, out, i = np.concatenate(prob)[:n], [], 0
    while i < n:
        if prob[i] <= 0.5:
            i += 1
            continue
        j = i
        while j < n and prob[j] > 0.5:
            j += 1
        t = (i + int(np.argmax(prob[i:j]))) / FPS
        if not out or t - out[-1] >= 0.5:
            out.append(t)
        i = j
    return n, out


def shot_rows(seconds, n):
    """Cuts -> the rows where a shot begins, and the end. A cut belongs to the first row at or after it (row i: (i + 1) / 30 s)."""
    rows = sorted({max(0, math.ceil(t * FPS - 1e-6) - 1) for t in seconds})
    return [0] + [r for r in rows if 0 < r < n] + [n]
