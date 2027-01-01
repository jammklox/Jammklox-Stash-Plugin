"""How long does a cutout take here? With a painted figure, so no picture is needed."""

import time

import numpy as np
from PIL import Image, ImageDraw

from . import masks as K
from .worker import Eyes


def measure(folder, threads=3):
    im = Image.new("RGB", (960, 1280), (90, 120, 160))
    d = ImageDraw.Draw(im)
    for box in ((400, 120, 560, 320), (340, 330, 620, 800), (360, 790, 470, 1240), (500, 790, 610, 1240), (250, 340, 340, 780), (620, 340, 710, 780)):
        d.rounded_rectangle(box, 60, fill=(224, 184, 152))
    eyes, best, people = Eyes(folder, threads), 1e9, [{"box": np.array([240.0, 110, 720, 1250]), "points": np.array([[480, 200 + 60 * i, 0.9] for i in range(17)])}]
    for _ in range(2):                                   # the first time loads the models
        t = time.time()
        eyes.people(im)
        L = eyes.mask(eyes.embed(im), im.size, people[0]["points"][:, :2], np.ones(17))
        K.fuse(K.gray(im), [L], eyes.edges(im, people), people)
        best = min(best, time.time() - t)
    return best
