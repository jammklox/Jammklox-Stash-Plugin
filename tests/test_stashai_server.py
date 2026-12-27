"""Model server of "Stash AI (local)" with a fake model. Needs numpy, pillow and onnxruntime."""

import base64
import io
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("onnxruntime")
from PIL import Image  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "stashai-local", "server"))
import server  # noqa: E402

VTT = "WEBVTT\n\n" + "\n".join("00:0%d:%02d.500 --> 00:09:00.000\nx_sprite.jpg#xywh=%d,%d,40,30\n" % (i // 2, i % 2 * 30, i % 3 * 40, i // 3 * 30) for i in range(6))
COWGIRL, KISSING = server.CLASSES.index("Cowgirl"), server.CLASSES.index("Kissing")


class FakeModel:
    def scores(self, sprite, frames):
        s = np.zeros((len(frames), len(server.CLASSES)))
        s[0:3, KISSING] = [.9, .6, .7]
        s[4:6, COWGIRL] = [.8, .95]
        s[3, 0] = .9            # only one picture: a tag, but no marker
        return s


@pytest.fixture(scope="module")
def url():
    server.Handler.model = FakeModel()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % httpd.server_port
    httpd.shutdown()


def sprite():
    out = io.BytesIO()
    Image.new("RGB", (120, 60), "red").save(out, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def post(url, body, headers=None):
    request = urllib.request.Request(url, json.dumps(body).encode(), dict({"Content-Type": "application/json"}, **(headers or {})))
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, json.loads(r.read()), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), e.headers


def test_vtt_keeps_the_first_column():
    frames = server.parse_vtt(VTT)
    assert len(frames) == 6
    assert frames[0] == (0, 0, 40, 30, 0.5) and frames[3] == (0, 30, 40, 30, 90.5)


def test_tags_and_markers(url):
    vtt = "data:text/vtt;base64," + base64.b64encode(VTT.encode()).decode()
    code, out, _ = post(url + "/tags", {"image": sprite(), "vtt": vtt, "threshold": 0.4})
    assert code == 200 and out["result"]["Kissing"] == {"prob": .9, "frame": 0, "offset": [0, 0, 40, 30], "time": 0.5}
    assert set(out["result"]) == {"Kissing", "Cowgirl", "69"}
    code, out, _ = post(url + "/markers", {"image": sprite(), "vtt": VTT, "threshold": 0.4})
    assert [(m["tag"]["label"], m["time"]) for m in out["result"]] == [("Kissing", 0.5), ("Cowgirl", 120.5)]


def test_bad_input(url):
    for body in ({}, {"image": "http://192.0.2.1/x.jpg", "vtt": VTT}, {"image": "data:image/jpeg;base64,AAAA", "vtt": VTT}, {"image": sprite(), "vtt": "nothing"}, [1]):
        code, out, _ = post(url + "/tags", body)
        assert code == 400 and out["error"]
    assert post(url + "/other", {})[0] == 404
    assert post(url + "/tags", {}, {"Content-Type": "text/plain"})[0] == 400


def test_only_the_same_host_may_read(url):
    same = post(url + "/tags", {}, {"Origin": "http://127.0.0.1:9999"})[2]
    other = post(url + "/tags", {}, {"Origin": "http://evil.example"})[2]
    assert same["Access-Control-Allow-Origin"] == "http://127.0.0.1:9999"
    assert other["Access-Control-Allow-Origin"] is None
