"""Beta Safe censor effects 'zoom' (bulge) and 'sticker'. No Stash needed.

Run from the repo root, in a venv with pytest and the helper requirements:
    python -m pytest tests -q
"""

import os
import sys

import numpy as np
from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins", "beta-safe", "helper"))

from beta_safe_helper import presets as P  # noqa: E402
from beta_safe_helper import render as R  # noqa: E402

BOX = ["FACE_FEMALE", 0.9, 0.3, 0.25, 0.4, 0.5]          # x, y, w, h normalised


def picture(w=800, h=600):
    img = Image.new("RGB", (w, h), (30, 90, 160))
    d = ImageDraw.Draw(img)
    for i in range(0, w, 40):                               # a grid makes distortion visible
        d.line((i, 0, i, h), fill=(240, 240, 240), width=3)
    for j in range(0, h, 40):
        d.line((0, j, w, j), fill=(240, 240, 240), width=3)
    return img


def preset(effect, **extra):
    return P.clean_preset({"name": "t", "shape": "rect",
                           "rules": {"FACE_FEMALE": dict({"effect": effect, "strength": 70, "padding": 0.2}, **extra)}})


def changed_bbox(a, b):
    return ImageChops.difference(a, b).getbbox()


def test_presets_accept_new_effects():
    assert preset("zoom")["rules"]["FACE_FEMALE"]["effect"] == "zoom"
    assert preset("sticker")["rules"]["FACE_FEMALE"]["effect"] == "sticker"


def test_zoom_only_changes_the_area_and_keeps_its_edge():
    img = picture()
    out, n = R.censor(img, [BOX], preset("zoom"))
    assert n == 1
    box = changed_bbox(img, out)
    assert box is not None
    # padding 0.2 -> area 0.26..0.74 x 0.2..0.8 of the picture; nothing outside it changes
    assert box[0] >= int(0.26 * 800) - 1 and box[2] <= int(0.74 * 800) + 2
    assert box[1] >= int(0.2 * 600) - 1 and box[3] <= int(0.8 * 600) + 2
    # the middle is magnified: fewer grid lines cross the centre row than in the original
    def lines(im):
        row = [im.getpixel((x, 300))[0] > 200 for x in range(300, 500)]
        return sum(1 for i in range(1, len(row)) if row[i] and not row[i - 1])
    assert lines(out) < lines(img)


def test_sticker_default_heart_and_custom_sticker(tmp_path):
    img = picture()
    out, n = R.censor(img, [BOX], preset("sticker"))
    assert n == 1
    a = np.asarray(out.crop((300, 200, 500, 400))).astype(int)
    pink = int(((a[..., 0] > 200) & (a[..., 1] < 100) & (a[..., 2] > 100)).sum())
    assert pink > 2000                                      # the built-in heart covers the middle

    folder = tmp_path / "censor"
    folder.mkdir()
    st = Image.new("RGBA", (100, 60), (0, 0, 0, 0))
    ImageDraw.Draw(st).rectangle((5, 5, 95, 55), fill=(0, 255, 0, 255))
    st.save(folder / "green.png")
    p = dict(preset("sticker"), sticker_dir=str(folder), sticker_fp="1")
    out2, _ = R.censor(img, [BOX], p)
    b = np.asarray(out2.crop((300, 200, 500, 400))).astype(int)
    green = int(((b[..., 1] > 200) & (b[..., 0] < 80) & (b[..., 2] < 80)).sum())
    assert green > 5000


def test_sticker_is_the_same_on_thumbnail_and_full_image(tmp_path):
    folder = tmp_path / "censor"
    folder.mkdir()
    for name, colour in (("a.png", (255, 0, 0, 255)), ("b.png", (0, 255, 0, 255)), ("c.png", (0, 0, 255, 255))):
        Image.new("RGBA", (80, 80), colour).save(folder / name)
    p = dict(preset("sticker", strength=1), sticker_dir=str(folder), sticker_fp="x")
    small, _ = R.censor(picture(400, 300), [BOX], p)
    big, _ = R.censor(picture(1600, 1200), [BOX], p)
    a = small.getpixel((200, 150))
    b = big.getpixel((800, 600))
    assert max(abs(a[i] - b[i]) for i in range(3)) < 40     # same colour = same sticker
