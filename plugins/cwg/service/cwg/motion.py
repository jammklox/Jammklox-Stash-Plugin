"""Moving wallpapers with depth, and stories as a film.

A design is a pile of layers anyway. Here they become a few planes at different depths (ground, pictures, every body, text) that drift against
each other, in a loop without a seam. Nothing is invented: if a body moves away from the picture it was cut out of, the place behind it shows the
blurred colors around it.

  planes()     recipe -> [Plane]: painted once on black and once on white, the difference is how opaque a plane is
  frames()     planes -> the pictures of one loop
  page()       planes -> one HTML file that moves by itself and with the mouse (Lively Wallpaper, Wallpaper Engine, a browser)
  film()       pictures -> MP4 (H.264)
"""

import base64
import collections
import io
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageFilter

from . import render as R
from .text import plain

WAYS = ("drift", "sway", "push")                         # how it moves: a small ellipse, left and right, slowly closer and back
DEEP = {"ground": 0.0, "pictures": 0.35, "body": 1.0, "text": 0.62}
APART = ("polaroids", "hexes", "shapes", "row")          # layouts whose pieces do not touch: they may lie at different depths
REACH = 0.034                    # the longest way of a plane at full strength, in short sides
GROW = {"drift": 0.25, "sway": 0.15, "push": 2.2}        # how much it comes closer on the way
RATE = 30


class Plane:
    """im: picture with its opacity (already multiplied), x, y: where its corner is, deep: 0 = far away, 1 = near, still: does not grow with the others"""

    def __init__(self, im, x, y, deep, still=False):
        self.im, self.x, self.y, self.deep, self.still = im, x, y, deep, still


# ------------------------------------------------------------------ from layers to planes
def covers(L):
    """Does this picture fill (nearly) everything?"""
    w, h = min(1, L["x"] + L["w"]) - max(0, L["x"]), min(1, L["y"] + L["h"]) - max(0, L["y"])
    return L["t"] == "photo" and not L.get("rot") and (L.get("shape") or "rect") == "rect" and w > 0 and h > 0 and w * h > 0.55 and L.get("op", 1) > 0.95 and not L.get("blur")


def body_in(L, c, size, W, H):
    """The layer for a cutout c that lies exactly above its own picture in the photo layer L. None: hardly anything of it can be seen there."""
    x0, y0, x1, y1 = (v / s for v, s in zip(R.window(L, *size, W, H), (*size, *size)))
    b = c["box"]
    g = [max(b[0], x0), max(b[1], y0), min(b[2], x1), min(b[3], y1)]
    if g[2] - g[0] < 0.02 or g[3] - g[1] < 0.02 or (g[2] - g[0]) * (g[3] - g[1]) > 0.97 * (x1 - x0) * (y1 - y0):
        return None
    u, v = L["w"] / (x1 - x0), L["h"] / (y1 - y0)
    x = L["x"] + ((x1 - g[2]) if L.get("flip") else (g[0] - x0)) * u
    out = {"t": "cut", "pic": L["pic"], "who": c["who"], "region": g, "x": x, "y": L["y"] + (g[1] - y0) * v, "w": (g[2] - g[0]) * u, "h": (g[3] - g[1]) * v, "soft": 0}
    return dict(out, **{k: L[k] for k in ("flip", "look", "look_k") if L.get(k)})


def groups(r, bodies, sizes):
    """[[kind, deep, layers, hole]] from the back to the front. bodies: {picture: its best cutout}, hole: the layer of a body that is cut out of
    this group, so that the place behind it gets closed."""
    W, H, apart = r["w"], r["h"], (r.get("made") or {}).get("layout") in APART
    out, L = [["ground", DEEP["ground"], [], None]], [x for x in r["layers"] if not x.get("off")]
    last = max([i for i, x in enumerate(L) if x["t"] == "veil" or (x.get("blend") or "normal") != "normal"], default=-1)       # needs what is below it
    for i, x in enumerate(L):
        if i <= last:
            out[0][2].append(x)
            continue
        following = L[i + 1] if i + 1 < len(L) else {}
        if covers(x) and len(out) == 1 and out[0][3] is None:
            out[0][2].append(x)
            c = bodies.get(x["pic"])
            b = body_in(x, c, sizes[x["pic"]], W, H) if c else None
            if b:
                out[0][3] = b
                out.append(["body", 0.85, [b], None])
        elif x["t"] == "cut":
            out.append(["body", DEEP["body"], [x], None])
        elif x["t"] in ("text", "shade") or x["t"] == "shape" and following.get("t") == "text" and abs(following["y"] - x["y"]) < 0.12 and following["h"] < 1.5 * x["h"] + 0.1:          # a bubble and what is in it
            if out[-1][0] != "text":
                out.append(["text", DEEP["text"], [], None])
            out[-1][2].append(x)
        else:
            pair = out[-1][0] == "pictures" and x["t"] == "photo" and out[-1][2][-1]["t"] == "shape" and out[-1][2][-1].get("rot") == x.get("rot")
            if out[-1][0] != "pictures" or apart and not pair:
                out.append(["pictures", DEEP["pictures"], [], None])
            out[-1][2].append(x)
    many = [g for g in out if g[0] in ("pictures", "body")]
    if apart or len(many) > 2:                           # several pieces: each a bit nearer than the one before
        for k, g in enumerate(many):
            lo, hi = (0.2, 0.75) if g[0] == "pictures" else (0.5, 1.0)
            g[1] = lo + (hi - lo) * (k % 4) / 3 if apart else lo + (hi - lo) * k / (len(many) - 1)
    while len(out) > 9:                                  # every plane costs time: join neighbors of the same depth, otherwise the last ones
        k = next((k for k in range(1, len(out) - 1) if out[k][0] == out[k + 1][0]), len(out) - 2)
        out[k][2] += out.pop(k + 1)[2]
    return [g for i, g in enumerate(out) if i == 0 or g[2]]


def closed(im, hole):
    """The picture without what is in the hole (255): its place is filled with the colors around it, smoothly. No AI, nothing is invented."""
    w = 1 - np.asarray(hole.filter(ImageFilter.MaxFilter(5)), np.float32)[:, :, None] / 255
    a, steps = np.asarray(im, np.float32), []
    c = np.concatenate([a * w, w], 2)
    while min(c.shape[:2]) > 2:
        steps.append(c)
        h, n = max(1, c.shape[0] // 2), max(1, c.shape[1] // 2)
        c = np.stack([np.asarray(Image.fromarray(c[:, :, j]).resize((n, h), Image.BOX)) for j in range(4)], 2)
    c = np.maximum(c, 1e-6)
    for s in reversed(steps):                            # from the coarsest to the finest: where nothing is known, the coarser one counts
        up = np.stack([np.asarray(Image.fromarray(c[:, :, j]).resize((s.shape[1], s.shape[0]), Image.BILINEAR)) for j in range(4)], 2)
        c = s + (1 - s[:, :, 3:]) * up / np.maximum(up[:, :, 3:], 1e-4)
    return Image.fromarray(np.clip(c[:, :, :3] / np.maximum(c[:, :, 3:], 1e-4) * (1 - w) + a * w, 0, 255).astype(np.uint8))


def planes(r, W, H, pics, masks, fonts, bodies=None, step=None):
    """The planes of a recipe in this size."""
    sizes = {i: v[1] for i, v in pics.items() if i != "tiles"}
    p, out, grade = R.Painter(r, W, H, pics, masks, fonts), [], r.get("grade") or {}
    for kind, deep, layers, hole in groups(r, bodies or {}, sizes):
        if step:
            step()
        if kind == "ground":
            p.c = p.ground()
            for L in layers:
                p.layer(L)
            im = p.c
            if hole:
                x, y, w, h = p.box(hole)
                _, m = R.body(pics[hole["pic"]][0], masks[(hole["pic"], hole["who"])][0], hole["region"], (w, h))
                m = m.transpose(Image.FLIP_LEFT_RIGHT) if hole.get("flip") else m
                full = Image.new("L", (W, H), 0)
                full.paste(m.point([min(255, 3 * i) for i in range(256)]), (x, y))
                im = closed(im, full)
            out.append(Plane(colored(im, grade, p), 0, 0, deep))
            continue
        on = []
        for ground in (0, 255):
            p.c = Image.new("RGB", (W, H), (ground,) * 3)
            for L in layers:
                p.layer(L)
            on.append(np.asarray(p.c, np.int16))
        a = np.clip(255 - (on[1] - on[0]).min(2), 0, 255).astype(np.uint8)          # light that is added (neon) covers each color differently: the most counts
        box = Image.fromarray(a).getbbox()
        if not box:
            continue
        box = max(0, box[0] - 2), max(0, box[1] - 2), min(W, box[2] + 2), min(H, box[3] + 2)
        rgb = np.minimum(on[0][box[1]:box[3], box[0]:box[2]], a[box[1]:box[3], box[0]:box[2], None]).astype(np.uint8)
        a = Image.fromarray(a[box[1]:box[3], box[0]:box[2]])
        im = Image.fromarray(rgb)
        if grade.get("look") or grade.get("bloom"):      # looks work on colors that are not multiplied
            x = np.asarray(im, np.float32) * 255 / np.maximum(1, np.asarray(a, np.float32))[:, :, None]
            x = np.asarray(colored(Image.fromarray(np.clip(x, 0, 255).astype(np.uint8)), grade, p), np.float32)
            im = Image.fromarray((x * np.asarray(a, np.float32)[:, :, None] / 255).astype(np.uint8))
        if kind == "text" and (box[0] == 0 or box[1] == 0 or box[2] == W or box[3] == H):
            deep = None                                  # a shade that ends at the border would show its end
        out.append(Plane(Image.merge("RGBa", (*im.split(), a)), box[0], box[1], deep, still=kind == "text"))
    v = grade.get("vignette") or 0
    if v:                                                # dark corners are a plane of their own, in front of everything
        y, x = np.ogrid[:H, :W]
        d = np.hypot((x + 0.5) / W - 0.5, (y + 0.5) / H - 0.5) / 0.7071
        a = Image.fromarray((255 * v * 0.75 * R.K.step(d, 0.45, 1.05)).astype(np.uint8))
        z = Image.new("L", (W, H), 0)
        out.append(Plane(Image.merge("RGBa", (z, z, z, a)), 0, 0, None, still=True))
    return out


def colored(im, grade, p):
    im = R.tone(im, grade.get("look"), p.pal, grade.get("k", 1.0))
    if grade.get("bloom"):
        s = im.resize([max(1, v // 4) for v in im.size], Image.BOX).point(R._lut(lambda x: max(0.0, x - 0.55) * 1.9) * 3)
        im = R.ImageChops.screen(im, R.fade_rgb(R.blurred(s, 0.006 * p.m).resize(im.size, Image.BICUBIC), grade["bloom"]))
    return im


# ------------------------------------------------------------------ movement
def place(plane, t, way, k, W, H):
    """Where a plane is at the time t (0 to 1, a loop): (scale, x, y), x and y in pixels. k: strength, 0 to 1."""
    if plane.deep is None:                               # does not move at all
        return 1.0, 0.0, 0.0
    m, a, d = min(W, H), 2 * math.pi * t, plane.deep - 0.5
    x, y = {"drift": (math.sin(a), 0.45 * math.sin(2 * a + 0.6) * 0.5 + 0.3 * math.cos(a)), "sway": (math.sin(a), 0.0), "push": (0.0, 0.0)}[way]
    near = 0.5 - 0.5 * math.cos(a)
    grow = GROW[way] * REACH * k * near * (0.5 + 1.3 * plane.deep)
    s = 1.0 + (grow * 0.35 if plane.still else 1.15 * REACH * k * (way != "push") + grow)          # big enough that no border comes into view
    return s, -REACH * k * d * x * m, -REACH * k * d * y * m


def frames(planes_, W, H, seconds, way="drift", k=0.6, rate=RATE, threads=4):
    """The pictures of one loop (numpy arrays), in their order."""
    n = max(2, round(seconds * rate))

    def one(i):
        out = None
        for q in planes_:
            s, dx, dy = place(q, i / n, way, k, W, H)
            x0, y0 = W / 2 + s * (q.x - W / 2) + dx, H / 2 + s * (q.y - H / 2) + dy
            bx, by = max(0, math.floor(x0) - 1), max(0, math.floor(y0) - 1)
            bw, bh = min(W, math.ceil(x0 + s * q.im.width) + 1) - bx, min(H, math.ceil(y0 + s * q.im.height) + 1) - by
            if bw < 1 or bh < 1:
                continue
            if s == 1 and not dx and not dy:
                im = np.asarray(q.im)
                bx, by, bw, bh = q.x, q.y, q.im.width, q.im.height
            else:
                im = np.asarray(q.im.transform((bw, bh), Image.AFFINE, (1 / s, 0, (bx - x0) / s, 0, 1 / s, (by - y0) / s), Image.BICUBIC))
            if out is None:
                out = np.array(im[:H, :W, :3])
                continue
            part = out[by:by + bh, bx:bx + bw]
            part[:] = im[:, :, :3] + ((255 - im[:, :, 3:].astype(np.uint16)) * part + 127) // 255
        return out
    with ThreadPoolExecutor(threads) as pool:
        waiting, i = collections.deque(), 0
        while i < n or waiting:
            while i < n and len(waiting) < threads + 2:
                waiting.append(pool.submit(one, i))
                i += 1
            yield waiting.popleft().result()


def slides(pictures, seconds, fade=0.7, zoom=0.045, rate=RATE, threads=4):
    """A story: one picture after the other, each for its own time, with a soft change and a slow movement. All pictures have the same size."""
    n = [max(2, round(s * rate)) for s in seconds]
    f, begin = min(round(fade * rate), min(n) // 2), [sum(n[:i]) for i in range(len(n))]
    W, H = pictures[0].size

    def moved(i, k):
        if not zoom:
            return np.asarray(pictures[i])
        t = min(1.0, max(0.0, (k + f) / (n[i] + f)))
        s = 1 + zoom * (t if i % 2 == 0 else 1 - t)
        return np.asarray(pictures[i].transform((W, H), Image.AFFINE, (1 / s, 0, W / 2 * (1 - 1 / s), 0, 1 / s, H / 2 * (1 - 1 / s)), Image.BICUBIC))

    def one(k):
        i = max(j for j, b in enumerate(begin) if b <= k)
        a, left = moved(i, k - begin[i]), begin[i] + n[i] - k
        if i + 1 < len(n) and left <= f:                 # the next one shines through already
            t = R.K.step(1 - left / (f + 1), 0, 1)
            a = (a * (1 - t) + moved(i + 1, k - begin[i + 1]) * t).astype(np.uint8)
        return a
    with ThreadPoolExecutor(threads) as pool:
        waiting, k, total = collections.deque(), 0, sum(n)
        while k < total or waiting:
            while k < total and len(waiting) < threads + 2:
                waiting.append(pool.submit(one, k))
                k += 1
            yield waiting.popleft().result()


def reading(text):
    """Seconds somebody needs for a text, with a look at the picture."""
    return round(min(22.0, max(3.5, 2.4 + 0.33 * len(text.split()))), 1)


def film(pictures, path, W, H, rate=RATE, quality=18, step=None):
    """Writes an MP4, and its first picture beside it (path.jpg). W and H have to be even."""
    import av                                            # only needed here
    part, n = path + ".part", 0
    try:
        with av.open(part, "w", format="mp4", options={"movflags": "+faststart"}) as out:
            s = out.add_stream("libx264", rate=rate, options={"crf": str(quality), "preset": "medium" if W * H < 4e6 else "fast"})
            c = s.codec_context
            c.width, c.height, c.pix_fmt, c.thread_type = W, H, "yuv420p", "AUTO"
            c.color_range, c.colorspace, c.color_primaries, c.color_trc = 1, 1, 1, 1        # says what the numbers mean: BT.709
            for a in pictures:
                if not n:
                    still = Image.fromarray(a)
                    still.thumbnail((640, 640))
                    still.save(path + ".jpg", "JPEG", quality=85)
                f = av.VideoFrame.from_ndarray(a, "rgb24").reformat(format="yuv420p", dst_colorspace="ITU709")
                f.pts = n
                for x in s.encode(f):
                    out.mux(x)
                n += 1
                if step:
                    step(n)
            for x in s.encode():
                out.mux(x)
        if not n:
            raise ValueError("there is nothing to show")
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return n


# ------------------------------------------------------------------ in a browser
def webp(plane, quality=88):
    out = io.BytesIO()
    im = plane.im if plane.im.mode == "RGB" else plane.im.convert("RGBA")
    im.save(out, "WEBP", quality=quality, method=3)
    return out.getvalue()


def page(planes_, W, H, title="CWG", way="drift", k=0.6, seconds=12):
    """A file that needs nothing else. It moves like the film, and with the mouse."""
    P = [{"x": q.x / W, "y": q.y / H, "w": q.im.width / W, "h": q.im.height / H, "deep": q.deep, "still": q.still, "src": "data:image/webp;base64," + base64.b64encode(webp(q)).decode()} for q in planes_]
    name = "".join(c for c in plain(title or "CWG") if c not in "<>&\"'")[:80]
    return (PAGE.replace("%TITLE%", name).replace("%PLANES%", json.dumps(P)).replace("%SIZE%", json.dumps([W, H])).replace("%HOW%", json.dumps({"way": way, "k": k, "seconds": seconds, "reach": REACH, "grow": GROW[way]}))).encode()


PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>%TITLE%</title><meta name="viewport" content="width=device-width, initial-scale=1">
<style>html,body{margin:0;height:100%;overflow:hidden;background:#000}#box{position:absolute;overflow:hidden}#box img{position:absolute;will-change:transform;user-select:none;pointer-events:none}</style></head>
<body><div id="box"></div><script>
var P = %PLANES%, S = %SIZE%, Q = %HOW%, box = document.getElementById("box"), at = [0, 0], now = [0, 0];
P.forEach(function (p) { var i = new Image(); i.src = p.src; i.style.cssText = "left:" + 100 * p.x + "%;top:" + 100 * p.y + "%;width:" + 100 * p.w + "%;height:" + 100 * p.h + "%"; i.style.transformOrigin = 100 * (0.5 - p.x) / p.w + "% " + 100 * (0.5 - p.y) / p.h + "%"; box.appendChild(p.el = i); });
function fit() { var k = Math.max(innerWidth / S[0], innerHeight / S[1]), w = S[0] * k, h = S[1] * k; box.style.cssText = "width:" + w + "px;height:" + h + "px;left:" + (innerWidth - w) / 2 + "px;top:" + (innerHeight - h) / 2 + "px"; }
addEventListener("resize", fit); fit();
addEventListener("mousemove", function (e) { at = [2 * e.clientX / innerWidth - 1, 2 * e.clientY / innerHeight - 1]; });
function draw(ms) {
  var a = 2 * Math.PI * ms / 1000 / Q.seconds, m = Math.min(box.clientWidth, box.clientHeight), near = 0.5 - 0.5 * Math.cos(a);
  now = [now[0] + 0.06 * (at[0] - now[0]), now[1] + 0.06 * (at[1] - now[1])];
  P.forEach(function (p) {
    if (p.deep === null) return;
    var d = p.deep - 0.5, x = Q.way === "push" ? 0 : 0.5 * Math.sin(a), y = Q.way === "drift" ? 0.11 * Math.sin(2 * a + 0.6) + 0.15 * Math.cos(a) : 0, grow = Q.grow * Q.reach * Q.k * near * (0.5 + 1.3 * p.deep);
    var s = 1 + (p.still ? 0.35 * grow : 1.15 * Q.reach * Q.k + grow);
    p.el.style.transform = "translate(" + -Q.reach * Q.k * d * (x + 0.5 * now[0]) * m + "px," + -Q.reach * Q.k * d * (y + 0.5 * now[1]) * m + "px) scale(" + s + ")";
  });
  requestAnimationFrame(draw);
}
requestAnimationFrame(draw);
</script></body></html>
"""
