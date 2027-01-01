"""Makes one film, in a process of its own with low priority: the page stays quick meanwhile, and the memory is free again afterwards.

Runs as "python -m cwg.filmer FILE". The service sends a head, then the planes or the pictures one after the other (pipe.py). The answer is a
line of JSON after every few pictures, and one at the end: {"done": true} or {"error": "why not"}."""

import collections
import io
import json
import sys
import threading

from PIL import Image

from . import motion as M
from . import pipe


class Later:
    """The pictures of a story, each opened when its turn comes: sixty large ones at once would need gigabytes."""

    def __init__(self, files):
        self.files, self.kept, self.lock = files, collections.OrderedDict(), threading.Lock()

    def __getitem__(self, i):
        with self.lock:
            if i not in self.kept:
                self.kept[i] = Image.open(io.BytesIO(self.files[i])).convert("RGB")
            self.kept.move_to_end(i)
            while len(self.kept) > 3:
                self.kept.popitem(last=False)
            return self.kept[i]


def main():
    path, into, out = sys.argv[1], sys.stdin.buffer, sys.stdout
    sys.stdout = sys.stderr                              # nothing else may get into the answers

    def say(**k):
        print(json.dumps(k), file=out, flush=True)
    q, _ = pipe.read(into)
    got = [pipe.read(into) for _ in range(q["n"])]
    if None in got:                                      # the service does not want it any more
        return
    try:
        if q["kind"] == "planes":
            p = [M.Plane(Image.frombytes(h["mode"], (h["w"], h["h"]), data), h["x"], h["y"], h["deep"], h["still"]) for h, data in got]
            pictures = M.frames(p, q["w"], q["h"], q["seconds"], q["way"], q["k"], threads=q["threads"])
        else:
            pictures = M.slides(Later([data for _, data in got]), q["seconds"], q["fade"], q["zoom"], threads=q["threads"])
        M.film(pictures, path, q["w"], q["h"], step=lambda n: n % 5 == 0 and say(n=n))
        say(done=True)
    except ImportError:
        say(error="the package for films (PyAV) is not there: the log of the service says why it could not be installed")
    except Exception as exc:  # noqa: BLE001  - the page shows it
        say(error=str(exc) or type(exc).__name__)


if __name__ == "__main__":
    main()
