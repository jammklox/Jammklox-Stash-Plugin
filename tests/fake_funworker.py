"""Stands in for tagreview.funworker in test_funscript.py. The name of the video says what happens."""

import json
import os
import signal
import sys
import time

a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
at, stop = a["--job"], []
signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
with open(os.path.join(at, "job.json"), encoding="utf-8") as fh:
    job = json.load(fh)


def tell(**what):
    print(json.dumps(what), flush=True)


def went(k):
    with open(os.path.join(at, "rows.i8"), "ab") as f:
        f.write(b"x" * k)
    return os.path.getsize(os.path.join(at, "rows.i8"))


if "dies at once" in job["name"]:
    print("Segmentation fault", file=sys.stderr, flush=True)
    os._exit(11)
if "dies later" in job["name"]:
    went(1)
    os._exit(11)
if "broken" in job["name"]:
    tell(step="failed", err="there is no video in this file", card=False, fault="video")
    sys.exit()
if "card" in job["name"] and not os.path.exists(os.path.join(at, "..", "repaired")):
    tell(step="failed", err="the graphics card failed: lost", card=False, fault="card")
    sys.exit()
tell(step="copy", p=0.5, card=False)
while went(1) < 40:                                   # 40 steps of 10 ms
    tell(step="read", done=os.path.getsize(os.path.join(at, "rows.i8")), of=40, sec=0.01, card=True)
    if stop:
        tell(step="stopped", card=False)
        sys.exit()
    time.sleep(0.01)
with open(os.path.join(at, "script.json"), "w", encoding="utf-8") as fh:
    json.dump({"actions": [[0, 50], [40, 90], [400, 10], [800, 90]], "sure": 0.8, "pack": "x", "conf": [80], "vr": job["vr"], "shots": 1, "parts": 1}, fh)
tell(step="done", card=False)
