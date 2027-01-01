"""Live test of Remote Control: a real Stash, one browser as the TV and another one as the phone.

    python tests/test_remote.py make FOLDER                          makes the videos and pictures for it (needs ffmpeg)
    python tests/test_remote.py http://localhost:9977 [part ...]     parts: link video queue stashtv slides page phone touch edit find cards doubles stroker tabs sound update login

Needs a throwaway Stash (see docs/stash-plugin-lessons-learned.md) that has that folder as its library, the plugins of this repo and Stash TV, two of
Edge, Opera, Chrome and Firefox, and the Python package websocket-client. The first run scans the folder and fills in performers, tags and so on.
BROWSER=edge|opera|chrome|firefox is the TV, PHONE=... the phone (default: Edge and Firefox), SHOTS=folder also saves pictures of the pages.
The parts can run at the same time, each in its own process, except "login" (it sets a password and removes it). "doubles" merges one group of pictures
each time; "make" brings them back.
Tag Review, Body Quiz and Beta Safe get their answers from tests/remote_fakes.js, Stroker its machines from tests/stroker_fakes.js.
"""
import json, os, random, string, subprocess, sys, tempfile, threading, time
import test_stroker as ts                                                # its browsers

HERE = os.path.dirname(os.path.abspath(__file__))
FAKES = lambda: "window.film = %s; " % scene("Long film") + open(os.path.join(HERE, "remote_fakes.js"), encoding="utf-8").read()
F = "document.getElementById('stash').contentWindow"                     # the page inside the page for the TV
V = F + ".document.getElementById('VideoJsPlayer').player"
ask, some = ts.ask, lambda n=8: "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))
KNOWN = ("9996", "beta-safe-api", "ws://", "e.el() is null", "e.el(...) is null", "reading 'querySelector'", "The play() request was interrupted", "The fetching process for the media resource was aborted", "ResizeObserver loop")
# no Tag Review service here, no Beta Safe; a connection that needs a second try; and the players of Stash and Stash TV themselves, when a page or a video changes quickly


# ---------------------------------------------------------------- the two sides
class Browser(ts.Browser):
    gesture = False                                                      # nothing here pretends that somebody has clicked

    def __init__(self, kind, silent=False, **k):
        """silent: the browser asks for a click before it plays sound, like at home."""
        real = subprocess.Popen
        if silent:
            ts.subprocess.Popen = lambda a, **o: real([x for x in a if not x.startswith("--autoplay-policy")], **o)
            k["more"] = {"media.autoplay.default": 1}
        try:
            super().__init__(kind, **{"trusted": False, **k})
        finally:
            ts.subprocess.Popen = real

    def cmd(self, method, **p):
        for k in ("userActivation", "userGesture"):
            if k in p:
                p[k] = self.gesture
        return super().cmd(method, **p)

    def until(self, code, t=10):
        try:
            super().until(code, t)
        except AssertionError:
            self.shot("failed-" + self.kind)                             # with SHOTS: what it looked like
            raise

    def open(self, path, ready="document.readyState === 'complete'"):
        if self.fox:
            self.cmd("browsingContext.navigate", context=self.ctx, url=self.root + path, wait="complete")
        else:
            self.cmd("Page.navigate", url=self.root + path)
            time.sleep(0.25)
        self.until("document.readyState === 'complete' && location.origin === %s" % json.dumps(self.root), 20)
        self.until(ready, 20)

    def click(self, x, y):
        """The mouse, really."""
        if self.fox:
            self.cmd("input.performActions", context=self.ctx, actions=[{"type": "pointer", "id": "m", "actions": [{"type": "pointerMove", "x": int(x), "y": int(y)}, {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]}])
        else:
            for t in ("mouseMoved", "mousePressed", "mouseReleased"):
                self.cmd("Input.dispatchMouseEvent", type=t, x=x, y=y, **({} if t == "mouseMoved" else {"button": "left", "clickCount": 1}))

    def box(self, sel, n=0):
        self.until("document.querySelectorAll(%s)[%d]" % (json.dumps(sel), n), 5)
        return self.js("(() => { const r = document.querySelectorAll(%s)[%d].getBoundingClientRect(); return [r.left, r.top, r.width, r.height] })()" % (json.dumps(sel), n))

    def on(self, sel, n=0):
        x, y, w, h = self.box(sel, n)
        self.click(x + w / 2, y + h / 2)

    def finger(self, *ways, ms=140):
        """Fingers on the glass: each way is a list of places. One place only: a tap."""
        n = max(len(w) for w in ways)
        ways = [w + [w[-1]] * (n - len(w)) for w in ways]
        if self.fox:
            self.cmd("input.performActions", context=self.ctx, actions=[{"type": "pointer", "id": "finger%d" % i, "parameters": {"pointerType": "touch"}, "actions":
                     [{"type": "pointerMove", "x": int(w[0][0]), "y": int(w[0][1])}, {"type": "pointerDown", "button": 0}] + [{"type": "pointerMove", "x": int(x), "y": int(y), "duration": int(ms / n)} for x, y in w[1:]] + [{"type": "pointerUp", "button": 0}]} for i, w in enumerate(ways)])
            return
        for k in range(n):
            self.cmd("Input.dispatchTouchEvent", type="touchMove" if k else "touchStart", touchPoints=[{"x": w[k][0], "y": w[k][1], "id": i} for i, w in enumerate(ways)])
            if n > 1:
                time.sleep(ms / n / 1000)
        self.cmd("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def wrong(self):
        return [e for e in self.errors if "/plugin/remote/" in e or not any(k in e for k in KNOWN)]


def way(a, b, steps=8):
    return [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps) for i in range(steps + 1)]


def kinds():
    """The browser of the TV and the one of the phone."""
    there = [k for k in ("edge", "firefox", "opera", "chrome") if any(map(os.path.exists, ts.EXE[k]))]
    a = os.environ.get("BROWSER") or there[0]
    return a, os.environ.get("PHONE") or next((k for k in there if k != a), a)


def tv(part, path="", start=True, early=(), kind=None, **k):
    """A browser with the page for the TV."""
    b = Browser(kind or kinds()[0], **k)
    b.name = "%s %s" % (part, some(4))
    b.early("try { if (!localStorage.getItem('rmt-name')) localStorage.setItem('rmt-name', JSON.stringify(%s)); } catch (e) { }" % json.dumps(b.name))
    for x in early:
        b.early(x)
    b.open("/plugin/remote/assets/tv.html" + ("#" + path if path else ""), "window.StashRemoteTV && StashRemote.link.up")
    if start:
        b.on("#go")
        b.until("!StashRemoteTV.gate()")
    return b


GERMAN = """(() => { const f = window.fetch; window.fetch = function (u, o) { return f.apply(this, arguments).then(r => o && /language/.test(o.body || '') ? r.text().then(t => new Response(t.replace(/"language":"[^"]*"/g, '"language":"de-DE"'), {status: r.status, headers: {'Content-Type': 'application/json'}})) : r); }; })()"""
HELP = """
window.sleep = ms => new Promise(r => setTimeout(r, ms));
window.till = async (f, ms) => { const t = performance.now(); let x; while (!(x = f())) { if (performance.now() - t > (ms || 6000)) throw new Error('did not happen: ' + f); await sleep(20); } return x; };
window.seen = b => b.getClientRects().length > 0;
window.names = b => [b.textContent.trim(), b.title, b.getAttribute('aria-label')];
window.btn = (t, r) => [...document.querySelectorAll((r || '#app') + ' button')].filter(b => seen(b) && names(b).includes(t))[0];
window.press = async (t, r) => { const b = await till(() => btn(t, r), 5000).catch(() => { throw new Error('no button ' + t + ' in ' + [...document.querySelectorAll('button')].filter(seen).map(b => names(b).filter(Boolean)[0]).join(' | ')); }); if (b.disabled) throw new Error('button is off: ' + t); b.click(); await sleep(60); };
window.write = (sel, v) => { const i = document.querySelector(sel); i.focus(); i.value = v; i.dispatchEvent(new Event('input', {bubbles: true})); };
window.rows = p => [...document.querySelectorAll((p || '#pane-find') + ' .row b')].map(b => b.textContent);
window.send = (n, v) => StashRemote.link.send('do', {n, v: v === undefined ? null : v}, JSON.parse(localStorage.getItem('rmt-tv')).id);
"""


def phone(b, kind=None, size=(390, 780), early=(), **k):
    """Another browser with the page for the phone, connected with the TV b."""
    kind = kind or kinds()[1]
    p = Browser(kind, size=size, phone=kind != "firefox", **k)
    for x in (HELP,) + tuple(early):
        p.early(x)
    if b:
        p.early("try { if (!localStorage.getItem('rmt-tv')) localStorage.setItem('rmt-tv', JSON.stringify({id: 'x', name: %s})); } catch (e) { }" % json.dumps(b.name))
    p.open("/plugin/remote/assets/", "document.querySelector('.dot.good')" if b else "document.querySelector('.lost')")
    return p


class Phone:
    """A phone without a page: what is sent and what comes back, directly."""
    def __init__(self, b, name="Test phone", word=None):
        import websocket
        self.word = word or (ask('{ configuration { plugins(include: ["remote"]) } }')["configuration"]["plugins"].get("remote") or {})["word"]
        self.b, self.me, self.name, self.st, self.tvs, self.to, self.n = b, "p" + some(), name, None, {}, None, 0
        self.ws = websocket.create_connection(ts.URL.replace("http", "ws", 1) + "/graphql", subprotocols=["graphql-transport-ws"])
        self.ws.send('{"type":"connection_init"}')
        assert json.loads(self.ws.recv())["type"] == "connection_ack"
        self.ws.send(json.dumps({"id": "1", "type": "subscribe", "payload": {"query": "subscription { jobsSubscribe { type job { id description } } }"}}))
        self.go = True
        threading.Thread(target=self.read, daemon=True).start()
        time.sleep(0.15)
        self.send("hi")
        end = time.time() + 6
        while not self.to and time.time() < end:
            time.sleep(0.02)
            self.to = next((k for k, x in self.tvs.items() if x["name"] == b.name), None)
        assert self.to, "the TV does not answer"
        self.send("on", {"name": name}, self.to)
        threading.Thread(target=self.alive, daemon=True).start()

    def read(self):
        seen = set()                                                                                   # a message may come twice, see link.js
        while self.go:
            try:
                m = json.loads(self.ws.recv())
            except Exception:
                return
            if m["type"] == "ping":
                self.ws.send('{"type":"pong"}')
                continue
            j = ((m.get("payload") or {}).get("data") or {}).get("jobsSubscribe") if m["type"] == "next" else None
            mark = "rmt1:%s:" % self.word
            if not j or j["type"] != "ADD" or mark not in j["job"]["description"]:
                continue
            o = json.loads(j["job"]["description"].split(mark, 1)[1])
            if o["i"] in seen:
                continue
            seen.add(o["i"])
            for x in o["m"] if o["f"] != self.me else []:
                if x.get("t") and x["t"] != self.me or x["k"] in ("st", "stk") and o["f"] != self.to:
                    continue
                if x["k"] == "tv":
                    self.tvs[o["f"]] = x["d"]
                elif x["k"] == "gone":
                    self.tvs.pop(o["f"], None)
                elif x["k"] == "st":
                    self.st, self.n = x["d"], self.n + 1

    def alive(self):
        while self.go:
            time.sleep(6)
            if self.go:
                self.send("on", {"name": self.name}, self.to)

    def send(self, kind, data=None, to=None, word=None):
        d = "rmt1:%s:%s" % (word or self.word, json.dumps({"i": some(16), "f": self.me, "m": [dict({"k": kind, "d": data}, **({"t": to} if to else {}))]}))
        return ask('mutation($d: String) { runPluginTask(plugin_id: "remote", description: $d, args_map: {}) }', {"d": d})["runPluginTask"]

    def do(self, n, v=None, **k):
        return self.send("do", {"n": n, "v": v}, self.to, **k)

    def card(self, n, v=None):
        self.do("card", {"do": n, "v": v} if v is not None else {"do": n})

    def wait(self, f, what, t=9):
        end = time.time() + t
        while time.time() < end:
            try:
                if self.st and f(self.st):
                    return self.st
            except (KeyError, IndexError, TypeError):
                pass
            time.sleep(0.02)
        self.b.shot("failed-" + self.b.kind)
        raise AssertionError("did not happen: %s\nthe TV says: %s" % (what, json.dumps(self.st)[:1800]))

    def plays(self, id=None, t=14, **k):
        return self.wait(lambda s: s["play"]["on"] and s["play"]["d"] > 0 and (id is None or s["play"]["scene"] == str(id)), "scene %s plays" % (id or ""), t)

    def close(self):
        self.go = False
        self.send("off", None, self.to)
        self.ws.close()

    __enter__ = lambda self: self
    __exit__ = lambda self, *a: self.close()


def ok(*x):
    print("   ", *x, flush=True)


def scene(name):
    return ts.scene(name)


def anew(*ids):
    """Stash starts a scene where somebody has left it, so an 8 s long one could be over at once."""
    for i in ids:
        ask("mutation($i: ID!) { sceneResetActivity(id: $i, reset_resume: true) }", {"i": i})


def clean(*l):
    for b in l:
        assert not b.wrong(), (b.kind, b.wrong()[:4])


# ---------------------------------------------------------------- the parts
def test_link():
    """Messages are quick, arrive in order, also behind a long task and after a lost connection, count only with the word, and leave no trace."""
    spy = "window.sockets = []; { const W = window.WebSocket; window.WebSocket = class extends W { constructor(...a) { super(...a); sockets.push(this); } }; }"
    log = "{ const S = StashRemote.screen, f = S.do; window.got = []; S.do = function (n, v) { got.push([Date.now(), n, v]); return f.apply(this, arguments); }; }"
    with tv("link", early=[spy]) as b, tv("other") as c, Phone(b) as p:
        for x in (b, c):
            x.run(log)

        def took(n=1):
            l = []
            for i in range(n):
                t, k = time.time(), len(b.js("got"))
                p.do("every", 5 + i % 3)
                b.until("got.length > %d" % k, 5)
                l.append(b.js("got[%d][0]" % k) - 1000 * t)
            return sorted(l)
        a = took(15)
        ok("a command takes %.0f ms, at most %.0f" % (a[7], a[-1]))
        assert a[7] < 120                                                                                # 15 ms if nothing else runs on this computer
        # many at once, as from a slider
        b.js("got.length = 0")
        th = [p.do("every", i) for i in range(1, 41)]
        b.until("got.length === 40", 5)
        assert b.js("got.map(x => x[2])") == list(range(1, 41)) and not c.js("got.length")          # in order, and only this TV
        # behind a long task of Stash
        j = ask("mutation { metadataGenerate(input: {previews: true, sprites: true, overwrite: true, previewOptions: {previewPreset: veryslow}}) }")["metadataGenerate"]
        state = lambda: (ask("query($i: ID!) { findJob(input: {id: $i}) { status } }", {"i": j})["findJob"] or {}).get("status")
        t = time.time()
        while state() == "READY" and time.time() - t < 20:
            time.sleep(0.1)
        a = took(9)
        assert state() == "RUNNING", state()
        ok("while Stash is busy: %.0f ms, at most %.0f" % (a[4], a[-1]))
        assert a[4] < 120
        b.js("[1, 2, 3, 4, 5].forEach(() => StashRemote.link.send('hi')) || true")
        pages, q = [x.js("StashRemote.link.me") for x in (b, c)], []
        for _ in range(2):
            time.sleep(1.5)
            q.append({x["id"]: x["description"] for x in ask("{ jobQueue { id description } }")["jobQueue"] if any('"f":"%s"' % m in x["description"] for m in pages)})
        ask("mutation($j: ID!) { stopJob(job_id: $j) }", {"j": j})
        assert not set(q[0]) & set(q[1]), q                                                           # the pages take their messages out of the queue again
        # without the right word nothing happens
        b.js("got.length = 0")
        for w in ("x", "undefined", "", p.word[:-1], p.word + "x"):
            if w:
                p.do("every", 77, word=w)
        time.sleep(0.4)
        assert not b.js("got.length")
        # the connection breaks, or dies without a word (a computer that was asleep)
        n = b.js("sockets.length")
        b.js("sockets[sockets.length - 1].close()")
        b.until("StashRemote.link.up && sockets.length > %d" % n, 5)
        took()
        n = b.js("sockets.length")
        b.js("(sockets[sockets.length - 1].onmessage = null, StashRemote.screen.DO.hello(), StashRemote.link.wake(), true)")
        t = time.time()
        b.until("StashRemote.link.up && sockets.length > %d" % n, 8)
        took()
        ok("a dead connection is replaced after %.1f s" % (time.time() - t))
        clean(b, c)
        b.open("/plugin/remote/assets/app.json", "true")
        time.sleep(0.6)
        assert p.to not in p.tvs                                                                      # it said goodbye
    t, mine = time.time(), (p.me, p.to)
    while time.time() - t < 20 and any(k in x["description"] for x in ask("{ jobQueue { description } }")["jobQueue"] or [] for k in mine):
        time.sleep(0.2)
    assert time.time() - t < 20, "messages stay in the queue"


def test_video():
    """A scene: play, seek, sound, speed, loops, subtitles, black, sleep, and what the TV shows of it."""
    long, morning, short = scene("Long film"), scene("Beach morning"), scene("Short loop")
    with tv("video", "/scenes/" + morning, start=False) as b, Phone(b) as p:
        p.wait(lambda s: s.get("gate"), "the TV waits for a click")
        b.on("#go")
        b.until("!StashRemoteTV.gate()")
        p.wait(lambda s: s["kind"] == "video" and s["play"]["d"] > 0, "the player is there")
        b.until(F + ".document.documentElement.classList.contains('rmt-fill')")
        r = b.js("(r => [Math.round(r.left), Math.round(r.top), r.width >= innerWidth - 1, r.height >= innerHeight - 1])(%s.el().getBoundingClientRect())" % V)
        assert r == [0, 0, True, True], r                                                             # it fills the window
        p.do("toggle")
        p.plays(morning)
        p.do("seek", 20)
        p.wait(lambda s: 19 < s["play"]["t"] < 22, "seek")
        for _ in range(3):
            p.do("skip", 10)
        p.wait(lambda s: 49 < s["play"]["t"] < 53, "three skips add up")
        p.do("vol", 35)
        p.wait(lambda s: s["play"]["vol"] == 35, "volume")
        for on in (True, False):
            p.do("mute")
            p.wait(lambda s: s["play"]["mute"] is on, "mute %s" % on)
        p.do("rate", 1.5)
        p.wait(lambda s: s["play"]["rate"] == 1.5, "speed")
        p.do("rate", 1)
        for on in (True, False):
            p.do("loop", on)
            p.wait(lambda s: s["play"]["loop"] is on, "repeat %s" % on)
        assert p.st["play"]["cc"], p.st["play"]
        for i in (0, -1):
            p.do("cc", i)
            p.wait(lambda s: any(x["on"] for x in s["play"]["cc"]) is (i == 0), "subtitles %d" % i)
        ok("play, seek, sound, speed, repeat, subtitles")
        # a part again and again: A, then B, and the part of a marker
        p.do("seek", 10)
        p.wait(lambda s: 9.5 < s["play"]["t"] < 12, "seek")
        p.do("ab", "a")
        p.wait(lambda s: s["play"]["ab"][0] >= 9.5 and not s["play"]["ab"][2], "A")
        p.do("skip", 5)
        time.sleep(0.5)
        p.do("ab", "b")
        s = p.wait(lambda s: s["play"]["ab"][2], "B")
        a, z = s["play"]["ab"][:2]
        p.do("seek", z - 0.7)
        time.sleep(0.4)
        p.wait(lambda s: s["play"]["t"] < z - 1.5 and s["play"]["on"], "it jumps back to A")
        p.do("ab", "off")
        p.wait(lambda s: "ab" not in s["play"], "loop off")
        p.do("part", [41, 43])
        p.wait(lambda s: s["play"]["ab"][:2] == [41, 43] and s["play"]["ab"][2] and s["play"]["t"] >= 41, "the part of a marker")
        ok("parts from %.1f to %.1f s, and of a marker" % (a, z))
        # black and back
        p.do("dark")
        p.wait(lambda s: s.get("dark") and not s["play"]["on"], "dark")
        b.until("getComputedStyle(document.querySelector('.rmt-black')).opacity === '1'", 3)
        b.shot("dark")
        p.do("dark")
        p.wait(lambda s: not s.get("dark") and s["play"]["on"], "light again, and it plays")
        # good night: after this video, with the sound fading out, and with the old volume next time
        p.do("open", {"id": short, "ids": []})
        p.plays(short)
        p.do("sleep", "end")
        p.wait(lambda s: s["sleep"]["end"], "off after this video")
        low = []
        t = time.time()
        while not p.st.get("dark") and time.time() - t < 14:
            low.append(b.js("%s.volume()" % V))
            time.sleep(0.1)
        assert p.st.get("dark") and min(low) < 0.15 and not p.st["play"]["on"], (low[-5:], p.st)
        assert abs(b.js("%s.volume()" % V) - 0.35) < 0.02
        p.do("dark", False)
        p.wait(lambda s: not s.get("dark") and s["play"]["vol"] == 35, "the volume is as before")
        ok("dark, sleep after this video, volume as before")
        # minutes: the clock is turned forward
        p.do("open", {"id": long})
        p.plays(long)
        p.do("sleep", 10)
        p.wait(lambda s: s["sleep"]["left"] == 10, "10 minutes")
        b.js("StashRemote.screen.sleep.at = Date.now() + 300")
        p.wait(lambda s: s.get("dark") and "sleep" not in s, "asleep", 12)
        p.do("toggle")
        p.wait(lambda s: not s.get("dark"), "any button wakes it")
        # "back" makes the video small, then leaves the page, but never the page for the TV
        p.do("open", {"id": morning})
        p.plays(morning)
        p.do("back")
        p.wait(lambda s: s["play"]["small"], "small")
        b.until("!%s.document.documentElement.classList.contains('rmt-fill')" % F)
        for _ in range(9):
            p.do("back")
            time.sleep(0.3)
        assert b.js("!!window.StashRemoteTV && StashRemote.link.up")
        p.do("open", {"id": long, "t": 100})
        p.wait(lambda s: s["play"]["scene"] == long and s["play"]["on"] and s["play"]["t"] >= 100, "opens at 100 s", 14)
        ok("back never leaves the TV page")
        clean(b)


def test_queue():
    """What comes next: Stash's own queue, given as a list or from a filter, with everything the phone can change in it."""
    ids = [scene(n) for n in ("Beach morning", "City walk", "Forest trail", "Garden party", "Harbour lights", "Short loop", "Kitchen dance")]
    a, c, d, e, f, short, k = ids
    line = lambda s: s["line"]["ids"][s["line"]["i"]:]
    with tv("queue") as b, Phone(b) as p:
        anew(*ids)
        p.do("open", {"id": a, "ids": [c, d], "t": 5})
        p.plays(a)
        p.wait(lambda s: line(s) == [a, c, d], "queue")
        b.until("%s.currentTime() > 5" % V)
        t = b.js(V + ".currentTime()")
        p.do("add", {"ids": [short], "next": True})
        p.wait(lambda s: line(s) == [a, short, c, d], "play next")
        p.do("add", {"ids": [e]})
        p.wait(lambda s: line(s) == [a, short, c, d, e], "at the end")
        p.do("place", {"id": e, "before": c})
        p.wait(lambda s: line(s) == [a, short, e, c, d], "moved")
        p.do("drop", d)
        p.wait(lambda s: line(s) == [a, short, e, c], "removed")
        b.until("!%s.paused() && %s.currentTime() > %f && %s.currentTime() < %f" % (V, V, t, V, t + 9), 4)        # the video did not notice any of this
        anew(short, e)
        p.do("next")
        p.plays(short)
        p.wait(lambda s: line(s) == [short, e, c], "next")
        p.do("seek", 6.5)
        p.plays(e, 12)                                                                                # goes on by itself
        ok("a list: next, end, move, remove, goes on by itself")
        p.do("prev")
        p.plays(short)
        p.do("auto", False)
        p.wait(lambda s: s["line"]["auto"] is False, "does not go on")
        p.do("seek", 6.8)
        time.sleep(3)
        assert p.st["play"]["scene"] == short and not p.st["play"]["on"], p.st
        p.do("auto", True)
        p.wait(lambda s: s["line"]["auto"], "goes on again")
        p.do("jump", c)
        p.plays(c)
        p.do("add", {"ids": [k, f, d, a]})
        p.do("mix")
        p.wait(lambda s: sorted(line(s)[1:]) == sorted([k, f, d, a]), "mixed")
        # a filter: the way Stash opens a scene from its list
        p.do("go", "/scenes?sortby=title&sortdir=asc")
        b.until("%s.document.querySelectorAll('.scene-card a[href*=\"/scenes/\"]').length > 10" % F, 10)
        time.sleep(0.5)
        b.js("(%s.document.querySelectorAll('.scene-card a.scene-card-link')[2].click(), true)" % F)
        s = p.wait(lambda s: s["kind"] == "video" and s["play"]["d"] and len(s["line"]["ids"]) > 9, "queue of the list", 12)
        l = line(s)
        assert "qfp=" in s["at"] and s["line"]["at"] == 2, s
        p.do("next")
        p.plays(l[1])
        s = p.wait(lambda s: line(s)[:2] == l[1:3] and s["line"]["at"] == 3, "next in the filter")
        p.do("add", {"ids": [short], "next": True})
        p.wait(lambda s: line(s)[:3] == [l[1], short, l[2]], "added into the queue of a filter")
        p.do("jump", l[4])
        p.plays(l[4])
        p.wait(lambda s: line(s)[1:3] == l[5:7], "jump")
        # another scene now: what was next stays next
        p.do("open", {"id": c})
        p.plays(c)
        p.wait(lambda s: [x for x in line(s) if x != c][:2] == [x for x in l[5:] if x != c][:2], "the queue stays")
        ok("a filter: next, add, jump, and another scene in between")
        clean(b)


def test_stashtv():
    """Stash TV: next, back, jump, info, a list of one's own, and scenes put in between."""
    long, c, d, short, up = (scene(n) for n in ("Long film", "City walk", "Forest trail", "Short loop", "Upright phone clip"))
    with tv("stashtv") as b, Phone(b) as p:
        p.wait(lambda s: s["kind"] == "page" and s["at"] == "/remote", "the quiet page")
        p.do("tv")
        s = p.wait(lambda s: s["kind"] == "tv" and s.get("play"), "Stash TV", 20)
        if s.get("guide"):
            p.do("ok")
            p.wait(lambda s: not s.get("guide"), "its introduction is closed")
        p.plays()
        s = p.wait(lambda s: len(s["line"]["ids"]) > 5, "its list", 15)
        at = s["line"]["at"]
        assert s["line"]["n"] > 10, s["line"]
        ids = s["line"]["ids"]
        p.do("next")
        p.wait(lambda s: s["line"]["at"] == at + 1 and s["play"]["scene"] == ids[1] and s["play"]["on"], "next")
        p.do("arrow", "down")
        p.wait(lambda s: s["line"]["at"] == at + 2, "arrow down")
        p.do("prev")
        s = p.wait(lambda s: s["line"]["at"] == at + 1, "back")
        j = s["line"]["ids"][3]
        # Stash TV can lose a step if several come at once. Here it surely loses one.
        b.js("(() => { const S = StashRemote.screen, f = S.act; let n = 0; S.act = function (w, id) { if (id === 'next' && ++n === 2) { S.act = f; return; } return f.call(S, w, id); }; return true; })()")
        p.do("jump", j)
        p.wait(lambda s: s["play"]["scene"] == j and s["line"]["at"] == at + 4, "jump")
        time.sleep(1)
        assert p.st["play"]["scene"] == j, p.st["line"]
        p.do("vol", 40)
        p.wait(lambda s: s["play"]["vol"] == 40, "volume")
        time.sleep(0.4)
        was = p.st["play"]["loop"]                                                                    # Stash TV remembers it from the last time
        for on in (not was, was) + ((False,) if was else ()):
            p.do("loop")
            p.wait(lambda s: s["play"]["loop"] is on and ("ab" in s["play"]) is on, "repeat %s" % on)
        p.do("act", "toggle-scene-info")
        time.sleep(0.4)
        b.shot("stashtv")
        ok("feed of %d: next, back, jump, sound, repeat, info" % p.st["line"]["n"])
        # a list of one's own, and something in between
        p.do("open", {"id": long, "ids": [c, d]})
        p.plays(long, 20)
        assert p.st["kind"] == "tv" and p.st["line"]["ids"] == [long, c, d], p.st["line"]
        p.do("add", {"ids": [short, up], "next": True})
        p.wait(lambda s: s["line"]["ids"] == [long, short, up, c, d] and s["line"]["mine"] == 2, "put in between")
        p.do("place", {"id": up, "before": short})
        p.wait(lambda s: s["line"]["ids"] == [long, up, short, c, d], "moved")
        p.do("drop", up)
        p.wait(lambda s: s["line"]["ids"] == [long, short, c, d], "removed")
        p.do("seek", 598.5)
        p.plays(short, 15)                                                                            # comes by itself when the video ends
        p.wait(lambda s: s["line"]["ids"] == [short, c, d] and s["line"]["mine"] == 0, "and the rest follows")
        p.do("open", {"id": c, "how": "page", "t": 12})
        s = p.wait(lambda s: s["kind"] == "video" and s["play"]["on"] and s["play"]["t"] >= 12, "as a normal page at 12 s", 15)
        ok("own list, in between, goes on by itself, and as a normal page")
        clean(b)


def test_slides():
    """Pictures: a slideshow over several pages of the filter, by hand and by itself."""
    n = ask('{ findImages(image_filter: {path: {value: "many", modifier: INCLUDES}}) { count } }')["findImages"]["count"]
    many = {"path": {"value": "many", "modifier": "INCLUDES"}}
    with tv("slides") as b, Phone(b) as p:
        p.do("every", 2)
        p.do("images", {"filter": many, "sort": "path", "start": 0})
        s = p.wait(lambda s: s["kind"] == "images" and s["img"]["id"], "slideshow", 15)
        assert (s["img"]["i"], s["img"]["n"], s["img"]["run"]) == (1, n, True), s["img"]
        t = time.time()
        p.wait(lambda s: s["img"]["i"] == 3, "goes on by itself")
        assert 2.5 < time.time() - t < 7, time.time() - t
        p.do("slides", False)
        i = p.wait(lambda s: not s["img"]["run"], "stops")["img"]["i"]
        p.do("next")
        p.wait(lambda s: s["img"]["i"] == i + 1, "next")
        p.do("arrow", "left")
        p.wait(lambda s: s["img"]["i"] == i, "back")
        b.shot("slides")
        p.do("back")
        p.wait(lambda s: s["kind"] == "page", "closed")
        # the 40th, then into the second page of the filter and back again; and before the first one comes the last one
        want = [x["id"] for x in ask('{ findImages(image_filter: {path: {value: "many", modifier: INCLUDES}}, filter: {per_page: -1, sort: "path"}) { images { id } } }')["findImages"]["images"]]
        p.do("images", {"filter": many, "sort": "path", "start": 38, "run": False})
        p.wait(lambda s: s["img"]["id"] == want[38], "the 39th", 15)
        for k in (39, 40, 41, 40, 39):
            p.do("next" if k > want.index(p.st["img"]["id"]) else "prev")
            p.wait(lambda s: s["img"]["id"] == want[k], "picture %d" % (k + 1))
        ok("%d pictures: by itself, by hand, from page to page" % n)
        # from any other place: from a video, and from one list to another
        p.do("open", {"id": scene("City walk")})
        p.plays()
        p.do("images", {"filter": {}, "sort": "path", "run": True})
        first = p.wait(lambda s: s["kind"] == "images" and s["img"]["id"], "from a video", 15)["img"]["id"]
        p.do("images", {"filter": many, "sort": "path", "run": False})
        p.wait(lambda s: s["img"]["id"] == want[0] != first and s["img"]["n"] == n, "another list", 15)
        p.do("dark")
        p.wait(lambda s: s.get("dark"), "dark")
        p.do("next")
        p.wait(lambda s: not s.get("dark"), "light")
        clean(b)


NEWS = """try { if (!sessionStorage.getItem('news')) { const f = window.fetch; window.fetch = async function (u, o) {
    const q = String(o && o.body); if (/^{"operationName":"Configure/.test(q) && q.includes('lastNoteSeen')) sessionStorage.setItem('news', 1);                        // somebody has closed them
    const r = await f.apply(this, arguments); if (!q.includes('"operationName":"Configuration"') || sessionStorage.getItem('news')) return r;
    const j = await r.json(); j.data.configuration.ui = Object.assign({}, j.data.configuration.ui, { lastNoteSeen: 0 });
    return new Response(JSON.stringify(j), { headers: { 'Content-Type': 'application/json' } }); }; } } catch (e) { }"""                 # Stash shows its release notes, as after an update


def test_page():
    """Every other page: pointer, arrows, OK, text, dialogs, and the gate of Beta Safe."""
    a, c, d, e = (scene(n) for n in ("Beach morning", "City walk", "Forest trail", "Garden party"))
    with tv("page", "/scenes?q=100%25%20of", early=[NEWS]) as b, Phone(b) as p:
        p.wait(lambda s: s.get("hint"), "the phone says that the release notes are open", 12)
        assert p.st["hint"]["hint"].endswith("Release Notes"), p.st["hint"]
        time.sleep(0.4)
        p.card(p.st["hint"]["do"])
        b.until("!%s.document.querySelector('.modal.show')" % F, 5)
        p.wait(lambda s: not s.get("hint"), "they are closed")
        ok("release notes")
        b.until("%s.location.search.startsWith('?q=100%%25%%20of') && !%s.document.querySelector('.scene-card')" % (F, F), 12)      # the address after the # reaches Stash as it is
        p.do("go", "/scenes?sortby=title&sortdir=asc")
        b.until("%s.document.querySelectorAll('.scene-card').length > 10" % F, 12)
        time.sleep(0.6)
        b.run("window.mark = " + F)                                                                   # the same window later: Stash's page was not loaded again
        p.do("arrow", "down")
        b.until("document.querySelector('.rmt-ring.on')", 3)
        time.sleep(0.3)
        p.do("arrow", "right")
        time.sleep(0.3)
        hit = b.js("""(() => { const r = document.querySelector('.rmt-ring').getBoundingClientRect(), l = [...%s.document.querySelectorAll('.scene-card')].map(x => x.getBoundingClientRect());
            return l.findIndex(x => Math.abs(x.left - r.left - 5) < 3 && Math.abs(x.top - r.top - 5) < 3); })()""" % F)
        assert hit == 1, "the frame is at card %s" % hit
        b.shot("arrows")
        want = b.js("%s.document.querySelectorAll('.scene-card')[1].querySelector('a[href*=\"/scenes/\"]').getAttribute('href')" % F).split("?")[0]
        p.do("ok")
        s = p.wait(lambda s: s["kind"] == "video" and s["play"]["d"], "OK opens the card", 12)
        assert s["at"].startswith(want), (s["at"], want)
        p.do("back")
        p.wait(lambda s: s["play"]["small"], "small")
        p.do("back")
        p.wait(lambda s: s["at"].startswith("/scenes?"), "back to the list")
        assert b.js("window.mark === " + F)
        # the pointer: to a card, a click there
        b.until("%s.document.querySelectorAll('.scene-card').length > 10" % F, 12)
        time.sleep(0.6)
        x, y, w, h = b.js("[innerWidth / 2, innerHeight / 2, innerWidth, innerHeight]")
        r = b.js("(r => [r.left + r.width / 2, r.top + 60])(%s.document.querySelectorAll('.scene-card')[2].getBoundingClientRect())" % F)
        for i in range(10):
            p.do("move", [(r[0] - x) / 10, (r[1] - y) / 10])
        time.sleep(0.3)
        assert b.js("!!%s.document.elementFromPoint(%f, %f).closest('.scene-card')" % (F, *r)) and b.js("document.querySelector('.rmt-point').classList.contains('on')")
        b.shot("pointer")
        p.do("scroll", [0, 200])
        time.sleep(0.3)
        assert b.js(F + ".scrollY") > 100
        p.do("scroll", [0, -400])
        time.sleep(0.3)
        p.do("tap")
        p.wait(lambda s: s["kind"] == "video", "the click opened the card", 12)
        ok("arrows, OK, back, pointer, scroll, click")
        # text: the field on the TV can be written on the phone
        p.do("go", "/scenes")
        field = F + ".document.querySelector('input.search-term-input, .search-container input, input[placeholder]')"
        b.until(field, 12)
        time.sleep(0.4)
        b.run(field + ".focus()")
        p.wait(lambda s: s.get("type"), "a text field")
        p.do("text", "beach")
        p.wait(lambda s: s["type"]["value"] == "beach", "typed")
        p.do("enter")
        p.wait(lambda s: "beach" in s["at"], "searched")
        b.until("%s.document.querySelectorAll('.scene-card').length === 2" % F, 8)
        p.do("leave")
        p.wait(lambda s: not s.get("type"), "left the field")
        ok("text")
        # a dialog: the arrows stay in it, back closes it and not the page
        p.do("open", {"id": a, "ids": [c, d]})
        p.plays(a)
        p.do("move", [40, 30])
        time.sleep(0.4)
        assert p.st["line"]["ids"] == [a, c, d], p.st["line"]                                          # the pointer moves nothing in the queue
        p.do("back")
        time.sleep(0.4)
        b.run("""const d = %s.document; [...d.querySelectorAll('button')].find(x => x.id === 'operation-menu' || /operations/i.test(x.title)).click(); await new Promise(r => setTimeout(r, 400));
            [...d.querySelectorAll('.dropdown-menu.show .dropdown-item')].find(x => /delete/i.test(x.textContent)).click();""" % F)
        b.until(F + ".document.querySelector('.modal.show')", 5)
        p.wait(lambda s: s.get("hint"), "the phone says that a dialog is open")
        time.sleep(0.4)
        for i in ("down", "down", "right"):
            p.do("arrow", i)
            time.sleep(0.3)
            assert b.js("""(() => { const r = document.querySelector('.rmt-ring').getBoundingClientRect(), m = %s.document.querySelector('.modal.show .modal-content').getBoundingClientRect();
                return r.width > 0 && r.left >= m.left - 8 && r.right <= m.right + 8 && r.top >= m.top - 8; })()""" % F), "the arrow left the dialog"
        b.shot("dialog")
        p.do("back")
        b.until("!%s.document.querySelector('.modal.show')" % F, 5)
        assert "/scenes/" + a in p.st["at"]
        ok("dialog")
        # Beta Safe hides the player until somebody reveals it: that is possible from the phone, too
        b.js(F + ".document.cookie = 'beta_safe=1; path=/'")
        p.do("jump", c)
        s = p.wait(lambda s: s.get("hint") and s["play"].get("none") and s["play"]["scene"] == c, "hidden", 12)
        assert s["safe"] and s["line"]["ids"] == [a, c, d], s
        p.card(s["hint"]["do"])
        p.wait(lambda s: not s.get("hint") and s["play"]["on"], "revealed", 12)
        ok("Beta Safe: hidden, revealed, plays")
        clean(b)


def test_phone():
    """The page for the phone: connect, search while the video goes on, play, queue, suggestions, sheets."""
    evening, d, e, f = (scene(n) for n in ("Beach evening", "Forest trail", "Garden party", "Harbour lights"))
    for german in (False, True):
        W = (lambda en, de: de) if german else (lambda en, de: en)
        with tv("phone") as b, phone(b, early=[GERMAN] if german else [], size=(390, 780)) as p:
            now, nxt, find, pad = W("Now", "Jetzt"), W("Next", "Danach"), W("Find", "Suchen"), "Pad"
            p.shot("phone-start" + W("", "-de"))
            p.run("send('open', {id: '%s', ids: ['%s', '%s']})" % (d, e, f))
            b.until("%s && !%s.paused() && %s.currentTime() > 5.5" % (V, V, V), 20)
            p.until("document.querySelector('h1.title').textContent === 'Forest trail' && btn('Pause')", 5)
            p.shot("phone-now" + W("", "-de"))
            # search, and the video does not notice
            p.run("await press('%s', '.tabs'); await till(() => rows().length > 10); write('#q', 'beach'); await till(() => rows().length === 2)" % find)
            t = b.js(V + ".currentTime()")
            assert sorted(p.js("rows()")) == ["Beach evening", "Beach morning"] and b.js("!%s.paused()" % V) and t > 5.5
            p.until("document.querySelector('#mini b').textContent === 'Forest trail'", 3)
            p.shot("phone-find" + W("", "-de"))
            # play next: comes after this one, and the list on the phone shows it
            p.run("[...document.querySelectorAll('#pane-find .row')].find(r => /evening/.test(r.textContent)).querySelector('button[title=\"%s\"]').click()" % W("Play next", "Als Nächstes"))
            p.run("await press('%s', '.tabs'); await till(() => rows('#line')[0] === 'Beach evening' && rows('#line').length === 3)" % nxt)
            p.until("document.querySelectorAll('#pane-next .shelf').length >= 3 && [...document.querySelectorAll('#pane-next .h span')].some(x => x.textContent === '%s')" % W("Like this one", "Ähnlich wie dieses"), 8)
            p.shot("phone-next" + W("", "-de"))
            # remove it again
            p.run("await press('%s', '#line'); await till(() => rows('#line').join() === 'Garden party,Harbour lights')" % W("Remove", "Entfernen"))
            b.until("%s.location.search.includes('qs=%s') && !%s.location.search.includes('qs=%s')" % (F, e, F, evening), 5)
            # play something else, then bring back what was on, at the same place
            p.run("await press('%s', '.tabs'); [...document.querySelectorAll('#pane-find .row')].find(r => /evening/.test(r.textContent)).querySelector('.hit').click()" % find)
            b.until("%s.location.pathname === '/scenes/%s' && %s && !%s.paused()" % (F, evening, V, V), 14)
            p.run("await press('%s', '.toast')" % W("Bring back", "Zurückholen"))
            b.until("%s.location.pathname === '/scenes/%s' && %s && !%s.paused() && %s.currentTime() > %f" % (F, d, V, V, V, t - 1), 14)
            ok(W("English", "German") + ": search while it plays, play next, remove, bring back at %.0f s" % b.js(V + ".currentTime()"))
            # sheets: the back button of the phone closes them, one by one
            p.run("await press('%s', '.tabs'); document.querySelector('.top .who').click(); await till(() => document.querySelector('.sheet')); history.back(); await till(() => !document.querySelector('.sheet'))" % now)
            p.run("await press('%s', '.top'); await press('20 min', '.sheet'); await till(() => !document.querySelector('.sheet'))" % W("Turn dark later", "Später ausgehen"))
            p.until("btn('%s', '.top').textContent.trim() === '20′'" % W("Turn dark later", "Später ausgehen"), 4)
            p.run("await press('1×', '#pane-now'); await press('1.5×', '.sheet')")
            b.until(V + ".playbackRate() === 1.5", 4)
            p.run("document.querySelector('.top .who').click(); await press('%s', '.sheet'); write('.sheet input', 'Salon'); await press('OK', '.sheet')" % W("Rename", "Umbenennen"))
            p.until("document.querySelector('.top .who').textContent.includes('Salon')", 4)
            assert b.js("StashRemote.screen.name()") == "Salon"
            # the arrows
            p.run("await press('%s', '.tabs'); await press('%s', '#pane-pad'); await press('%s', '#pane-pad')" % (pad, W("Arrows", "Pfeile"), W("Pause", "Pause")))
            b.until(V + ".paused()", 4)
            p.shot("phone-pad" + W("", "-de"))
            assert p.js("document.documentElement.scrollWidth <= innerWidth"), "the page is wider than the phone"
            clean(b, p)
    # two TVs, and the one from last time is off
    with tv("one") as b, tv("two") as c, phone(b) as p:
        assert b.name in p.js("document.querySelector('.top .who').textContent")
        b.open("/plugin/remote/assets/app.json", "true")
        p.until("document.querySelector('.lost') && document.querySelector('.lost').textContent.includes(%s)" % json.dumps(c.name), 9)
        p.shot("phone-which")
        p.run("[...document.querySelectorAll('.lost .opt')].find(x => x.textContent.includes(%s)).click()" % json.dumps(c.name))
        p.until("document.querySelector('.dot.good') && document.querySelector('.top .who').textContent.includes(%s)" % json.dumps(c.name), 5)
        p.run("send('go', '/tags')")
        c.until(F + ".location.pathname === '/tags'", 5)
        ok("asks which TV, if the one from last time is off")
        clean(p)


def test_touch():
    """Real fingers: on the picture, the time bar, the volume, the queue and the touchpad."""
    ids = [scene(n) for n in ("Long film", "City walk", "Forest trail", "Garden party")]
    with tv("touch") as b, phone(b) as p:
        p.run("send('open', {id: '%s', ids: %s})" % (ids[0], json.dumps(ids[1:])))
        b.until("%s && !%s.paused() && %s.currentTime() > 0.5" % (V, V, V), 20)
        p.until("document.querySelector('.stage') && document.querySelector('#t')", 5)
        time.sleep(0.4)
        at = lambda: b.js(V + ".currentTime()")
        x, y, w, h = p.box(".stage")
        mid = (x + w / 2, y + h / 2)
        p.finger([mid])
        b.until(V + ".paused()", 3)
        p.finger([mid])
        b.until("!%s.paused()" % V, 3)
        for _ in range(2):
            p.finger([(x + w * 0.85, y + h / 2)])                                                     # twice at the right: 10 s on
            time.sleep(0.09)
        b.until(V + ".currentTime() > 10", 3)
        assert b.js("!%s.paused()" % V)
        t = at()
        p.finger(way(mid, (mid[0] + w * 0.3, mid[1])), ms=300)                                        # pull sideways: through the video
        b.until("%s.currentTime() > %f" % (V, t + 25), 3)
        ok("tap, double tap, pull: %.0f s, then %.0f s" % (t, at()))
        x, y, w, h = p.box(".seek")
        p.finger(way((x + w * 0.3, y + h / 2), (x + w * 0.5, y + h / 2)), ms=300)
        b.until("Math.abs(%s.currentTime() - 300) < 12" % V, 3)
        x, y, w, h = p.box(".vol .seek")
        p.finger(way((x + w * 0.9, y + h / 2), (x + w * 0.25, y + h / 2)), ms=350)
        b.until("Math.abs(%s.volume() - 0.25) < 0.03" % V, 3)
        ok("time bar, volume")
        # up on the picture: the next one
        x, y, w, h = p.box(".stage")
        p.finger(way((mid[0], y + h * 0.8), (mid[0], y + h * 0.15)), ms=180)
        b.until("%s.location.pathname === '/scenes/%s'" % (F, ids[1]), 8)
        # the queue: the last one by its handle to the top
        p.run("await press('Next', '.tabs'); await till(() => rows('#line').length === 2)")
        x, y, w, h = p.box("#line .grip", 1)
        x2, y2, w2, h2 = p.box("#line .grip", 0)
        p.finger(way((x + w / 2, y + h / 2), (x2 + w2 / 2, y2 + h2 / 2 - 6)), ms=400)
        p.run("await till(() => rows('#line').join() === 'Garden party,Forest trail')")
        b.until("(l => l.indexOf('%s') < l.indexOf('%s'))(new URLSearchParams(%s.location.search).getAll('qs'))" % (ids[3], ids[2], F), 5)
        ok("next with a swipe, order of the queue")
        # the touchpad: move, scroll with two fingers, tap
        p.run("send('go', '/scenes?sortby=title&sortdir=asc'); await press('Pad', '.tabs'); await press('Touchpad', '#pane-pad')")
        b.until("%s.document.querySelectorAll('.scene-card').length > 10" % F, 12)
        time.sleep(0.6)
        x, y, w, h = p.box(".touch")
        c = (x + w / 2, y + h / 2)
        p.finger(way(c, (c[0] - 60, c[1] - 50), 12), ms=260)
        b.until("document.querySelector('.rmt-point').classList.contains('on')", 3)
        time.sleep(0.4)
        q = b.js("(r => [r.left, r.top])(document.querySelector('.rmt-point').getBoundingClientRect())")
        assert q[0] < b.js("innerWidth / 2") - 60 and q[1] < b.js("innerHeight / 2") - 50, q
        p.finger(way((c[0] - 30, c[1] + 60), (c[0] - 30, c[1] - 60), 12), way((c[0] + 30, c[1] + 60), (c[0] + 30, c[1] - 60), 12), ms=300)
        b.until(F + ".scrollY > 80", 3)
        same = b.js("(r => [r.left, r.top])(document.querySelector('.rmt-point').getBoundingClientRect())")
        assert same == q, (q, same)                                                                    # two fingers do not move the pointer
        b.run("""const r = document.querySelector('.rmt-point').getBoundingClientRect(), d = %s.document; window.hits = 0; d.addEventListener('click', e => { hits++; e.preventDefault(); e.stopPropagation(); }, true);""" % F)
        p.finger([c])
        b.until("hits === 1", 3)
        ok("touchpad: moves, scrolls with two fingers, clicks")
        # an arrow that is held repeats
        p.run("await press('Arrows', '#pane-pad')")
        b.run("const S = StashRemote.screen, f = S.do; window.got = 0; S.do = function (n) { if (n === 'arrow') got++; return f.apply(this, arguments); }")
        x, y, w, h = p.box(".cross button[aria-label=Down]")
        p.finger([(x + w / 2, y + h / 2)] * 10, ms=1300)
        time.sleep(0.5)
        n = b.js("got")
        assert 4 <= n <= 12, n
        time.sleep(0.5)
        assert b.js("got") == n                                                                        # and stops with the finger
        # a card of Tag Review: to the right is yes
        clean(b, p)
    with tv("touchcard", early=[FAKES()]) as b, phone(b) as p:
        p.run("send('go', '/tag-review?tab=swipe'); await till(() => /Beach/.test((document.querySelector('#pane-now h1') || {}).textContent), 15000); await sleep(500)")
        for to, right, title in ((1, True, "Is this Anna"), (-1, False, "Sunset?")):
            x, y, w, h = p.box(".stage")
            p.finger(way((x + w / 2, y + h / 2), (x + w / 2 + to * w * 0.42, y + h / 2 + 5)), ms=220)
            p.until("document.querySelector('#pane-now h1').textContent.startsWith(%s)" % json.dumps(title), 5)
            time.sleep(0.9)
        x, y, w, h = p.box(".stage")
        p.finger(way((x + w / 2, y + h / 2), (x + w / 2 + 40, y + h / 2)), ms=500)                     # too short, too slow: nothing
        time.sleep(0.5)
        assert p.js("document.querySelector('#pane-now h1').textContent") == "Sunset?"
        a = [x for x in b.js(F + ".asked") if x[0] == "swipe.save"]
        assert [y["yes"] for x in a for y in x[1]["answers"]] == [True] or [bool(y["yes"]) for x in a for y in x[1]["answers"]][:2] == [True, False], a
        ok("cards: right is yes, left is no, a short pull is nothing")
        clean(b, p)


def test_edit():
    """What the phone changes in Stash: rating, O, organized, tags, markers, and the page on the TV shows it."""
    id = scene("Jazz night")
    get = lambda: ask("query($i: ID!) { findScene(id: $i) { rating100 o_counter organized tags { id name } scene_markers { id seconds end_seconds primary_tag { name } } } }", {"i": id})["findScene"]
    was = get()
    try:
        with tv("edit") as b, phone(b) as p:
            p.run("send('open', {id: '%s'}); await till(() => (document.querySelector('h1.title') || {}).textContent === 'Jazz night' && document.querySelector('.stars'), 15000)" % id)
            p.run("await press('4 stars', '.rate')")
            p.until("document.querySelectorAll('.stars .on').length === 4", 3)
            b.until("%s.document.querySelectorAll('.rating-stars .set, .rating-stars [class*=set]').length >= 1" % F, 5)
            assert get()["rating100"] == 80
            p.run("await press('4 stars', '.rate')")                                                   # the same star again: no rating
            p.until("document.querySelectorAll('.stars .on').length === 0", 3)
            time.sleep(0.3)
            assert get()["rating100"] is None
            p.run("await press('Count an O', '.rate'); await till(() => document.querySelector('.toast')); await press('Undo', '.toast')")
            time.sleep(0.6)
            assert get()["o_counter"] == was["o_counter"]
            p.run("await press('Count an O', '.rate')")
            time.sleep(0.5)
            assert get()["o_counter"] == was["o_counter"] + 1
            p.run("await press('Organized', '.rate')")
            time.sleep(0.5)
            assert get()["organized"] is True
            ok("rating, O, organized")
            # tags: one more, one less
            p.run("await press('Change', '#pane-now'); await till(() => document.querySelector('.sheet input')); write('.sheet input', 'portr'); await press('Portrait', '.sheet'); await sleep(500)")
            assert "Portrait" in [t["name"] for t in get()["tags"]]
            b.until("[...%s.document.querySelectorAll('.tag-item')].some(x => /Portrait/.test(x.textContent))" % F, 6)      # the TV shows it without a reload
            p.run("await press('Portrait', '.sheet'); await sleep(500); history.back(); await sleep(200)")
            assert sorted(t["name"] for t in get()["tags"]) == sorted(t["name"] for t in was["tags"])
            # a marker at this place, with an end
            p.run("send('pause'); send('seek', 12); await sleep(700); await press('Marker here', '#pane-now'); await till(() => document.querySelector('.sheet input')); send('seek', 18); await sleep(700); await press('Ends now', '.sheet'); write('.sheet input', 'danc'); await press('Dancing', '.sheet'); await press('Save as Dancing', '.sheet')")
            p.until("[...document.querySelectorAll('#pane-now .chip')].some(x => /0:12/.test(x.textContent))", 5)
            m = [x for x in get()["scene_markers"] if x["id"] not in [y["id"] for y in was["scene_markers"]]]
            assert len(m) == 1 and 11 <= m[0]["seconds"] <= 13 and 17 <= m[0]["end_seconds"] <= 20 and m[0]["primary_tag"]["name"] == "Dancing", m
            p.shot("phone-edit")
            p.run("[...document.querySelectorAll('#pane-now .chip')].find(x => /0:12/.test(x.textContent)).click(); await till(() => document.querySelector('.sheet')); [...document.querySelectorAll('.sheet .opt')].find(x => /^Repeat this part/.test(x.textContent)).click()")
            b.until("(o => o.enabled && Math.abs(o.start - 12) < 1.5)(%s.abLoopPlugin.getOptions())" % V, 4)
            ok("tags and markers")
            # a picture
            n = ask('{ findImages(filter: {per_page: 1, sort: "path"}) { images { id rating100 o_counter } } }')["findImages"]["images"][0]
            p.run("send('images', {filter: {}, sort: 'path', run: false}); await till(() => document.querySelector('.stage.pics img'), 15000); await press('3 stars', '.rate'); await press('Count an O', '.rate'); await sleep(600)")
            i = ask("query($i: ID!) { findImage(id: $i) { rating100 o_counter } }", {"i": n["id"]})["findImage"]
            assert i == {"rating100": 60, "o_counter": (n["o_counter"] or 0) + 1}, i
            ask("mutation($i: ImageUpdateInput!) { imageUpdate(input: $i) { id } }", {"i": {"id": n["id"], "rating100": n["rating100"]}})
            ask("mutation($i: ID!) { imageDecrementO(id: $i) }", {"i": n["id"]})
            ok("picture: rating, O")
            clean(b, p)
    finally:
        now = get()
        ask("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }", {"i": {"id": id, "rating100": was["rating100"], "organized": was["organized"], "tag_ids": [t["id"] for t in was["tags"]]}})
        for _ in range(now["o_counter"] - was["o_counter"]):
            ask("mutation($i: ID!) { sceneDeleteO(id: $i) { count } }", {"i": id})
        for x in now["scene_markers"]:
            if x["id"] not in [y["id"] for y in was["scene_markers"]]:
                ask("mutation($i: ID!) { sceneMarkerDestroy(id: $i) }", {"i": x["id"]})


def test_find():
    """The search: every kind, inside of a performer or tag, saved filters the way Stash stores them, and whole lists on the TV."""
    T = {t["name"]: t["id"] for t in ask("{ findTags(filter: {per_page: -1}) { tags { id name } } }")["findTags"]["tags"]}
    P = {t["name"]: t["id"] for t in ask("{ findPerformers(filter: {per_page: -1}) { performers { id name } } }")["findPerformers"]["performers"]}
    S = {t["name"]: t["id"] for t in ask("{ findStudios(filter: {per_page: -1}) { studios { id name } } }")["findStudios"]["studios"]}
    item = lambda d, *n: [{"id": d[x], "label": x} for x in n]
    # as Stash's page saves a filter, and the same question to the server
    PAIRS = [
        ({"tags": {"modifier": "INCLUDES", "value": {"items": item(T, "Outdoor"), "excluded": item(T, "Beach"), "depth": 0}}}, {"tags": {"value": [T["Outdoor"]], "excludes": [T["Beach"]], "modifier": "INCLUDES", "depth": 0}}),
        ({"tags": {"modifier": "INCLUDES_ALL", "value": {"items": item(T, "Outdoor", "Slow"), "excluded": [], "depth": -1}}}, {"tags": {"value": [T["Outdoor"], T["Slow"]], "modifier": "INCLUDES_ALL", "depth": -1}}),
        ({"performers": {"modifier": "INCLUDES", "value": {"items": item(P, "Anna Test", "Dora Dummy"), "excluded": item(P, "Clara Example")}}}, {"performers": {"value": [P["Anna Test"], P["Dora Dummy"]], "excludes": [P["Clara Example"]], "modifier": "INCLUDES"}}),
        ({"studios": {"modifier": "INCLUDES", "value": {"items": item(S, "Studio South"), "excluded": [], "depth": 0}}}, {"studios": {"value": [S["Studio South"]], "modifier": "INCLUDES", "depth": 0}}),
        ({"studios": {"modifier": "IS_NULL", "value": {"items": [], "excluded": [], "depth": 0}}}, {"studios": {"value": [], "modifier": "IS_NULL"}}),
        ({"rating100": {"modifier": "GREATER_THAN", "value": {"value": 50}}}, {"rating100": {"value": 50, "modifier": "GREATER_THAN"}}),
        ({"rating100": {"modifier": "BETWEEN", "value": {"value": 30, "value2": 70}}}, {"rating100": {"value": 30, "value2": 70, "modifier": "BETWEEN"}}),
        ({"rating100": {"modifier": "IS_NULL", "value": {}}}, {"rating100": {"value": 0, "modifier": "IS_NULL"}}),
        ({"duration": {"modifier": "LESS_THAN", "value": {"value": 35}}}, {"duration": {"value": 35, "modifier": "LESS_THAN"}}),
        ({"has_markers": {"modifier": "EQUALS", "value": "true"}}, {"has_markers": "true"}),
        ({"organized": {"modifier": "EQUALS", "value": "false"}}, {"organized": False}),
        ({"is_missing": {"modifier": "EQUALS", "value": "studio"}}, {"is_missing": "studio"}),
        ({"resolution": {"modifier": "EQUALS", "value": "360p"}}, {"resolution": {"value": "R360P", "modifier": "EQUALS"}}),
        ({"orientation": {"modifier": "INCLUDES", "value": ["Portrait"]}}, {"orientation": {"value": ["PORTRAIT"]}}),
        ({"path": {"modifier": "MATCHES_REGEX", "value": "(night|dance)"}}, {"path": {"value": "(night|dance)", "modifier": "MATCHES_REGEX"}}),
        ({"title": {"modifier": "EXCLUDES", "value": "e"}}, {"title": {"value": "e", "modifier": "EXCLUDES"}}),
        ({"performer_count": {"modifier": "EQUALS", "value": {"value": 0}}}, {"performer_count": {"value": 0, "modifier": "EQUALS"}}),
        ({"created_at": {"modifier": "GREATER_THAN", "value": {"value": "2020-01-01 00:00"}}}, {"created_at": {"value": "2020-01-01 00:00", "modifier": "GREATER_THAN"}}),
        ({"date": {"modifier": "IS_NULL", "value": {}}}, {"date": {"value": "", "modifier": "IS_NULL"}}),
    ]
    with tv("find") as b, phone(b) as p:
        for saved, server in PAIRS:
            r = p.run("const D = StashRemote.data, f = await D.convert('scenes', %s); return (await D.list('scenes', {filter: f, ids: true, per: 100, sort: 'title'})).l.map(x => x.id)" % json.dumps(saved))
            want = [x["id"] for x in ask("query($f: SceneFilterType) { findScenes(scene_filter: $f, filter: {per_page: 100, sort: \"title\"}) { scenes { id } } }", {"f": server})["findScenes"]["scenes"]]
            assert r == want and 0 < len(want) <= 13, (saved, r, want)
        ok("%d kinds of saved conditions" % len(PAIRS))
        # every kind of thing, with the right number
        p.run("await press('Find', '.tabs'); await till(() => rows().length > 5)")
        for name, q in (("Performers", "findPerformers"), ("Tags", "findTags"), ("Studios", "findStudios"), ("Galleries", "findGalleries"), ("Markers", "findSceneMarkers"), ("Pictures", "findImages"), ("Scenes", "findScenes")):
            n = ask("{ r: %s { count } }" % q)["r"]["count"]
            p.run("await press('%s', '.search'); await till(() => document.querySelector('.sortby .num').textContent === '%d')" % (name, n))
        p.run("const s = document.querySelector('.sortby select'); s.value = 'title'; s.dispatchEvent(new Event('change')); await till(() => rows()[0] === 'Beach evening')")
        # into a performer, from there into the pictures, and back with the button of the phone: everything as it was
        p.run("await press('Performers', '.search'); write('#q', 'anna'); await till(() => rows().join() === 'Anna Test'); document.querySelector('#pane-find .row .hit').click(); await till(() => rows().length === 4)")
        p.shot("phone-performer")
        p.run("history.back(); await till(() => rows().join() === 'Anna Test' && document.querySelector('#q').value === 'anna')")
        # a saved filter, and all of it on the TV
        p.run("await press('Saved filters', '.search'); write('#q', 'night'); await till(() => rows().join() === 'Night'); document.querySelector('#pane-find .row .hit').click(); await till(() => rows().length === 3)")
        l = p.js("rows()")
        p.run("await press('Play all', '#pane-find')")
        b.until("%s.location.pathname === '/scenes/%s' && new URLSearchParams(%s.location.search).getAll('qs').length === 3" % (F, scene(l[0]), F), 10)
        p.run("await press('Stash TV', '#pane-find')")
        b.until("%s.location.pathname.startsWith('/plugin/stash-tv/') && %s.location.search.includes('scene=')" % (F, F), 10)
        ok("performer, back, saved filter: %s, on the TV and in Stash TV" % ", ".join(l))
        # a picture of a list: the viewer starts with it
        p.run("history.back(); await sleep(300); await press('Pictures', '.search'); write('#q', ''); const s = document.querySelector('.sortby select'); s.value = 'path'; s.dispatchEvent(new Event('change')); await till(() => document.querySelectorAll('#pane-find .grid button').length > 20); await sleep(300); document.querySelectorAll('#pane-find .grid button')[6].click()")
        p.run("await press('Now', '.tabs'); await till(() => /^7 \\//.test((document.querySelector('.stage .count') || {}).textContent), 15000)")
        ok("a picture out of the list")
        # further down the list loads more
        p.run("await press('Find', '.tabs'); const e = document.getElementById('pane-find'), n = document.querySelectorAll('#pane-find .grid button').length; e.scrollTop = 1e6; await till(() => document.querySelectorAll('#pane-find .grid button').length > n)")
        clean(b, p)


def test_cards():
    """Pages that describe themselves: Tag Review (swipe, one by one, page of pictures) and Body Quiz."""
    with tv("cards", early=[FAKES(), "try { localStorage.setItem('tag-review-batch', JSON.stringify({tags: [101]})); } catch (e) { }"]) as b, Phone(b) as p:
        asked = lambda k: [x[1] for x in b.js(F + ".asked") if x[0] == k]
        title = lambda t, w=None, s=8: p.wait(lambda s: s["card"]["title"].startswith(t), w or t, s)
        # one question after another
        p.do("go", "/tag-review?tab=swipe")
        c = title("Beach?", s=15)["card"]
        assert c["pic"]["pic"] == "/image/1/thumbnail" and c["swipe"]["right"]["label"] == "Yes" and c["foot"][0]["off"], c
        t = time.time()
        p.card("act", "yes")
        title("Is this Anna")
        t = time.time() - t
        p.do("arrow", "left")
        s = title("Sunset?")
        assert "1 yes, 1 no" in s["card"]["count"], s["card"]
        p.card("look")
        p.wait(lambda s: s["card"].get("video") and s["play"]["on"], "the scene plays")
        p.card("back")
        title("Is this Anna", "back closes it and takes the last answer back")
        ok("Swipe: next question after %.2f s, no with the arrow, scene, back" % t)
        # one by one
        p.do("go", "/tag-review?tab=single")
        c = p.wait(lambda s: s["card"]["name"] == "One by one" and s["card"].get("list"), "one by one")["card"]
        on = [x["label"] for x in c["list"] if x["on"]]
        assert "Anna" in on and "Beach" in on and c["note"].startswith("Two people"), c
        p.card("tag", 104)
        p.wait(lambda s: next(x for x in s["card"]["list"] if x["label"] == "Dog")["on"], "tick a tag")
        p.card("who", [5, 1])
        p.wait(lambda s: [x["label"] for x in s["card"]["list"] if x["do"] == "who"] == ["Anna", "Berta"], "another name")
        p.card("find", "la")
        p.wait(lambda s: s["card"]["ask"]["suggest"], "suggestions")
        p.card("add", 202)
        p.wait(lambda s: any(x["label"] == "Lake" and x["on"] for x in s["card"]["list"]), "a tag from all")
        p.card("save")
        p.wait(lambda s: s["card"]["id"] == 2, "saved, next one")
        assert set(asked("solo")[-1]["yes"]) >= {101, 104, 202}, asked("solo")
        p.card("skip")
        p.wait(lambda s: s["card"]["id"] == 3 and s["card"]["video"], "a scene")
        p.card("look")
        p.wait(lambda s: s["play"]["on"], "plays")
        p.do("skip", 10)
        p.wait(lambda s: s["play"]["t"] > 9, "10 s on")
        p.card("delete")
        title("Delete this scene?")
        p.card("button", 0)
        p.wait(lambda s: s["card"]["id"] == 3, "not deleted")
        assert not asked("delete")
        p.card("undo")
        p.wait(lambda s: s["card"]["id"] == 1, "undo")
        ok("Single: tags, names, another tag, save, scene, delete asks first, undo")
        # a page of pictures for one tag: the arrows go from picture to picture, OK changes a tick
        p.do("go", "/tag-review?tab=batch")
        s = p.wait(lambda s: s["card"]["id"] == "batch" and s["card"]["title"] == "Beach", "page of pictures", 12)
        n = int(s["card"]["text"].split()[0])
        time.sleep(0.4)
        for i in ("down", "down", "down", "right"):
            p.do("arrow", i)
            time.sleep(0.25)
            if b.js("(r => [...%s.document.querySelectorAll('.tgr-tile')].some(x => Math.abs(x.getBoundingClientRect().left - r.left - 5) < 3 && Math.abs(x.getBoundingClientRect().top - r.top - 5) < 3))(document.querySelector('.rmt-ring').getBoundingClientRect())" % F):
                break
        b.shot("batch")
        b.js("(w => { w.old = w.document.querySelector('.tgr-tile'); w.dispatchEvent(new w.Event('resize')); return true; })(%s)" % F)
        b.until("!%s.old.isConnected && %s.document.querySelector('.tgr-tile')" % (F, F), 4)           # it builds its pictures anew, and the frame stays where it is
        p.do("ok")
        n = p.wait(lambda s: abs(int(s["card"]["text"].split()[0]) - n) == 1, "one tick more or less")["card"]["text"]
        for _ in range(2):
            p.card("flip")
            time.sleep(0.4)
            if p.st["card"]["text"] == "4 fit, 0 don't":
                break
        p.wait(lambda s: s["card"]["text"] == "4 fit, 0 don't", "all of them")
        p.card("save")
        t = time.time()
        while not asked("save") and time.time() - t < 5:
            time.sleep(0.05)
        assert sorted(x for y in asked("save")[-1]["yes"] for x in (y if isinstance(y, list) else [y])) == [1, 2, 3, 4], asked("save")
        ok("Batch: arrows and OK, all or none, save")
        # the quiz, all five kinds of questions
        p.do("go", "/body-quiz")
        p.wait(lambda s: s["card"].get("id") == "start", "quiz")
        p.card("preset", "easy")
        p.wait(lambda s: s["card"]["list"][1]["on"], "preset")
        p.card("start")
        c = title("Who is this?")["card"]
        assert [x["label"] for r in c["rows"][:2] for x in r] == ["Anna", "Berta", "Carla", "Dora"], c
        p.card("hint")
        p.wait(lambda s: s["card"].get("text") == "Blond", "hint")
        p.card("who", 1)
        title("Correct")
        p.card("next")
        p.wait(lambda s: s["card"].get("ask"), "a name to type")
        p.card("names", "ber")
        p.wait(lambda s: s["card"]["ask"].get("suggest"), "names")
        p.card("text", "Ber")
        title("Correct")
        p.do("ok")
        p.wait(lambda s: s["card"]["swipe"]["left"]["label"] == "Different", "the same?")
        p.do("arrow", "left")
        title("Wrong")
        p.card("next")
        title("Who is who?")
        for v in (2, 1, 3):
            p.card("name", v)
            time.sleep(0.15)
        p.wait(lambda s: not s["card"]["foot"][0]["off"] and [x["label"] for x in s["card"]["tiles"]] == ["Berta", "Anna", "Carla"], "names given")
        p.card("check")
        title("Correct")
        p.card("next")
        p.wait(lambda s: "Carla" in s["card"]["title"] and len(s["card"]["tiles"]) == 4, "find her")
        p.card("pick", 0)
        s = title("Wrong")
        assert [x["tone"] for x in s["card"]["tiles"]] == ["bad", "", "good", ""], s["card"]
        p.card("next")
        s = p.wait(lambda s: s["card"]["id"] == "end", "summary")
        p.card("close")
        p.wait(lambda s: s["card"]["id"] == "start", "start page")
        ok("Body Quiz: %s, %s" % (s["card"]["title"], s["card"]["text"]))
        clean(b)


def test_doubles():
    """The duplicate checker with its real backend: compare, keep the other one, skip, undo, merge."""
    done(ask("mutation { metadataScan(input: {}) }")["metadataScan"])
    done(ask("mutation { metadataGenerate(input: {imagePhashes: true, overwrite: true}) }")["metadataGenerate"])
    done(ask('mutation($a: Map) { runPluginTask(plugin_id: "image-duplicate-checker", task_name: "Find duplicate images", args_map: $a) }', {"a": {"mode": "scan", "distance": "4", "skip_same_gallery": False, "path": "dups"}})["runPluginTask"])
    left = lambda: ask('{ findImages(image_filter: {path: {value: "dups", modifier: INCLUDES}}) { count } }')["findImages"]["count"]
    with tv("doubles") as b, Phone(b) as p:
        p.do("go", "/image-duplicates")
        s = p.wait(lambda s: s["card"]["id"] == "list", "list: if there is none, run make again", 15)
        n, seen = left(), set()
        ok("%s, %d pictures" % (s["card"]["title"], n))
        p.card("enter")
        for _ in range(9):
            c = p.wait(lambda s: s["card"]["id"] == "sheet" or s["card"].get("pics") or s["card"]["id"] == "none" and s["card"].get("foot"), "a group")["card"]
            if c["id"] == "none" or len(seen) == 2:
                break
            if c["id"] == "sheet":                                                                    # its explanation, the first time
                p.card("sheet")
                p.wait(lambda s: s["card"]["id"] != "sheet", "go")
                continue
            big, other = c["pics"][0]["label"], c["rows"][0][0]
            assert big.startswith("KEEP") and c["pics"][1]["label"].startswith("REMOVE"), c
            if c.get("tiles") and "three" not in seen:                                                # more than two: all of them as small pictures
                seen.add("three")
                assert sorted(x["label"] for x in c["tiles"]) == ["KEEP", "REMOVE", "REMOVE"] and [x["on"] for x in c["tiles"]].count(True) == 2, c["tiles"]
                b.shot("doubles-three")
                hidden = next(x for x in c["tiles"] if not x["on"])
                p.card(hidden["do"], hidden["v"])
                p.wait(lambda s: next(x for x in s["card"]["tiles"] if x["v"] == hidden["v"])["on"], "the third one comes next to the first")
                ok("three copies: each can be looked at")
            elif not c.get("tiles") and "two" not in seen:
                seen.add("two")
                p.card("look", 1)
                b.until("%s.document.querySelectorAll('.idc-rv-pane').length === 1" % F, 4)           # one alone, large
                p.card("look", 1)
                p.card(other["do"], other["v"])
                s = p.wait(lambda s: s["card"]["pics"][0]["label"].startswith("REMOVE"), "keep the other one")
                p.card("keep", s["card"]["rows"][0][0]["v"])
                p.wait(lambda s: s["card"]["pics"][0]["label"] == big, "and back")
                p.do("arrow", "left")
                p.wait(lambda s: s["card"]["id"] != c["id"], "skip")
                p.card("undo")
                p.wait(lambda s: s["card"]["id"] == c["id"], "undo")
                p.do("arrow", "right")
                p.wait(lambda s: s["card"]["id"] != c["id"], "merge")
                ok("a pair: %s; one alone, the other one, skip, undo, merge" % big)
                continue
            p.card("decide", "skip")
            p.wait(lambda s: s["card"]["id"] != c["id"], "skip")
        assert "two" in seen, "no pair was there: run make again"
        p.do("back")
        p.wait(lambda s: s["kind"] == "page" or s["card"]["id"] == "list", "back to the list", 12)
        t = time.time()
        while left() == n and time.time() - t < 15:
            time.sleep(0.2)
        assert left() == n - 1, (n, left())
        ok("%d pictures left" % left())
        clean(b)


def test_stroker():
    """Two machines at the TV, driven from the phone with Stroker's own page."""
    with tv("stroker", "/scenes/" + scene("Beach morning"), early=[open(os.path.join(HERE, "stroker_fakes.js"), encoding="utf-8").read(), ts.HELP], trusted=True) as b:
        b.until("%s.Stroker && %s.Stroker.engine.loaded" % (F, F), 15)
        inside = lambda c: b.run("await %s.eval(%s)" % (F, json.dumps("(async () => { %s })()" % c)))
        inside("Stroker.engine.save = function () {}; await machines('ossm', 'tcode'); plain(); Stroker.engine.do('source', 'stroker'); opt({'stroker.tempo': 50})")
        with phone(b) as p:
            run, W = F + ".Stroker.engine.run", "document.querySelector('.sheet.whole iframe').contentWindow"
            p.run("await press('Stroker', '.top'); await till(() => (document.querySelector('.sheet.whole iframe') || {}).contentWindow && %s.document.querySelector('.stk-control .stk-go'), 15000)" % W)
            p.run("window.its = t => [...%s.document.querySelectorAll('.stk-page button')].filter(b => b.textContent.trim() === t)[0]" % W)
            p.shot("phone-stroker")

            def took(do, happened):
                t = time.time()
                p.js("(%s, true)" % do)
                b.until(happened, 6)
                return 1000 * (time.time() - t)
            a = [took("its('Start').click()", run)]
            p.until("its('Pause')", 5)
            a.append(took("""(() => { const w = %s, i = [...w.document.querySelectorAll('.stk input[type=range]')].filter(i => i.getAttribute('aria-label') === 'Tempo')[0], s = Object.getOwnPropertyDescriptor(w.HTMLInputElement.prototype, 'value').set;
                for (let v = 51; v <= 80; v++) { s.call(i, v); i.dispatchEvent(new w.Event('input', {bubbles: true})); } })()""" % W, F + ".Stroker.engine.options.stroker.tempo === 80"))
            a.append(took("document.querySelector('.sheet.whole .stop').click()", "!" + run))
            ok("start %.0f ms, a slider over 30 steps %.0f ms, stop %.0f ms" % tuple(a))
            assert max(a[0], a[2]) < 400
            # an earlier message does not get through for a while: the stop overtakes it, and then it is still the last word
            p.until("its('Start')", 5)
            p.run("""const f = window.fetch, g = WebSocket.prototype.send; window.air = 'good';
                const late = (x, go) => air === 'slow' && /runPluginTask/.test(x) && /start/.test(x) ? setTimeout(go, 2500) : air === 'none' ? 0 : go();
                WebSocket.prototype.send = function (x) { late(x, () => g.call(this, x)); };
                window.fetch = (u, o) => air === 'none' ? Promise.reject(new TypeError('no network')) : new Promise(r => late((o || {}).body || '', r)).then(() => f.call(window, u, Object.assign({}, o, {signal: undefined})));
                air = 'slow';""")
            b.js("(() => { const w = %s; window.ran = []; window.did = []; const E = w.Stroker.engine, f = E.do; E.do = function (n) { did.push([n, Date.now()]); return f.apply(this, arguments); }; return true; })()" % F)
            p.js("(its('Start').click(), true)")
            time.sleep(0.3)
            t = 1000 * time.time()
            p.js("(document.querySelector('.sheet.whole .stop').click(), true)")
            b.until("did.length === 3", 8)
            d = b.js("did")
            assert [x[0] for x in d] == ["stop", "start", "stop"] and d[0][1] - t < 400 and d[2][1] - d[1][1] < 400 and not b.js(run), (t, d)
            ok("the stop overtakes a message that hangs: %.0f ms, and comes %.0f ms after it" % (d[0][1] - t, d[2][1] - d[1][1]))
            # no network: it is tried until it gets through
            p.js("(air = 'good', true)")
            took("its('Start').click()", run)
            p.js("(air = 'none', document.querySelector('.sheet.whole .stop').click(), setTimeout(() => { air = 'good'; window.back = Date.now(); }, 7000), true)")
            time.sleep(1)
            assert b.js(run)
            b.until("!" + run, 14)
            d = b.js("did")[-1][1] - p.js("back")
            ok("without a network the stop comes %.0f ms after it is back" % d)
            assert d < 1000
            # the sheet is closed, the machine runs: the red button stays on every tab
            p.until("its('Start')", 5)
            took("its('Start').click()", run)
            p.run("history.back(); await till(() => !document.querySelector('.sheet.whole')); await press('Find', '.tabs')")
            p.until("document.querySelector('.top .stop')", 5)
            a = took("document.querySelector('.top .stop').click()", "!" + run)
            ok("stop from any tab %.0f ms" % a)
            # the phone is gone while it drives a machine: pause, if Stroker is set to
            inside("opt({remoteStop: true})")
            p.run("await press('Stroker', '.top'); await till(() => (document.querySelector('.sheet.whole iframe') || {}).contentWindow && %s.document.querySelector('.stk-control .stk-go'), 15000); await till(() => its('Start')); its('Start').click()" % W)
            b.until(run, 5)
            clean(p)
        b.js("Object.keys(StashRemote.screen.phones).forEach(k => StashRemote.screen.phones[k].at -= 24000)")
        b.until("!" + run, 6)
        ok("the phone is gone: it stops")
        clean(b)


def test_tabs():
    """Without the page for the TV: a normal page of Stash that can be controlled, "Play on the TV" from another browser, and Browse on the phone."""
    a, c, d = (scene(n) for n in ("Beach morning", "City walk", "Forest trail"))
    kind, other = kinds()
    with Browser(kind) as b:
        b.name = "Tab " + some(4)
        b.early("try { localStorage.setItem('rmt-tabs', 'true'); localStorage.setItem('rmt-name', JSON.stringify(%s)); } catch (e) { }" % json.dumps(b.name))
        b.open("/scenes/%s?qs=%s&qs=%s" % (a, a, c), "window.StashRemote && StashRemote.link.up && document.getElementById('VideoJsPlayer')")
        with Phone(b) as p:
            p.wait(lambda s: s["kind"] == "video" and s["play"]["d"], "a normal page")
            assert not p.st["shell"] and p.st["play"]["small"]                                         # it does not change how the page looks
            p.do("toggle")
            p.plays(a)
            p.do("next")
            p.plays(c)
            p.do("add", {"ids": [d], "next": True})
            p.wait(lambda s: s["line"]["ids"][-1] == d, "queue")
            p.do("go", "/tags")
            p.wait(lambda s: s["at"] == "/tags", "another page")
            ok("a normal tab: play, next, queue, other pages")
        clean(b)
    with tv("cast") as b, Browser(other) as c2:
        # another computer: the button in the player sends the scene to the TV
        c2.early("try { localStorage.setItem('rmt-tv', JSON.stringify({id: 'x', name: %s})); } catch (e) { }" % json.dumps(b.name))
        c2.open("/scenes/%s?qs=%s&qs=%s" % (a, a, d), "document.querySelector('.rmt-cast')")
        c2.run("const p = document.getElementById('VideoJsPlayer').player; p.muted(true); p.currentTime(21); await new Promise(r => setTimeout(r, 400)); document.querySelector('.rmt-cast').click()")
        b.until("%s.location.pathname === '/scenes/%s' && %s && !%s.paused() && %s.currentTime() >= 21" % (F, a, V, V, V), 15)
        assert b.js("new URLSearchParams(%s.location.search).getAll('qs')" % F) == [a, d] and c2.js("document.getElementById('VideoJsPlayer').player.paused()")
        ok("Play on the TV: same place, same queue, pause here")
        clean(c2)
    with tv("browse") as b, phone(b) as p:
        W = "document.getElementById('web').contentWindow"
        p.run("await press('Browse', '.tabs'); await till(() => document.getElementById('web') && %s.document.querySelectorAll('.scene-card').length > 5, 15000)" % W)
        assert not p.js("!!%s.document.querySelector('.rmt-entry')" % W)                               # no remote control inside of the remote control
        p.run("%s.location.assign('/scenes/%s'); await till(() => %s.document.querySelector('.rmt-take button'), 15000); await sleep(300)" % (W, c, W))
        p.shot("phone-browse")
        assert not p.js("!!%s.document.querySelector('video')" % W)                                    # no video starts on the phone
        p.run("[...%s.document.querySelectorAll('.rmt-take button')].find(x => x.textContent === 'Play on the TV').click()" % W)
        b.until("%s.location.pathname === '/scenes/%s' && %s && !%s.paused()" % (F, c, V, V), 15)
        p.run("%s.location.assign('/performers'); await till(() => %s.location.pathname === '/performers' && %s.document.querySelector('.performer-card'), 15000); await press('Show on the TV', '#pane-browse')" % (W, W, W))
        b.until(F + ".location.pathname === '/performers'", 6)
        ok("Browse: play from there, show the page on the TV")
        clean(b, p)
        # the page for the TV in Stash's menu, with the video one is watching
        b.open("/scenes/%s?t=15" % a, "document.querySelector('.rmt-entry') && document.getElementById('VideoJsPlayer') && document.getElementById('VideoJsPlayer').player.duration() > 0")
        b.run("const p = document.getElementById('VideoJsPlayer').player; p.muted(true); await p.play(); p.currentTime(15); await new Promise(r => setTimeout(r, 600)); p.pause(); document.querySelector('.rmt-entry').click()")
        b.until("location.pathname.endsWith('/tv.html') && window.StashRemoteTV && StashRemote.link.up", 10)
        if b.js("StashRemoteTV.gate()"):                                                              # a window without a frame that may play sound starts by itself
            b.on("#go")
        b.until("%s.location.pathname === '/scenes/%s' && %s && %s.currentTime() >= 14 && !%s.paused()" % (F, a, V, V, V), 15)
        ok("the phone in the menu opens the TV page with the same video at the same place")


def test_sound():
    """The browser wants a click before it allows sound. One is enough, also for later pages. Without it the video runs without sound, and the phone says so."""
    a, c = scene("Beach morning"), scene("City walk")
    with tv("sound", silent=True) as b, Phone(b) as p:
        for id in (a, c, a):
            p.do("open", {"id": id})
            s = p.plays(id, 20)
            assert not s["play"]["mute"] and not s["play"].get("quiet"), s["play"]
            time.sleep(3)                                                                             # longer than a click counts as "just now"
        p.do("tv")
        s = p.wait(lambda s: s["kind"] == "tv" and s["play"]["on"] and s["play"]["d"], "Stash TV", 25)
        assert not s["play"].get("quiet"), s["play"]
        ok("one click: sound on every page")
        clean(b)
    with tv("silent", start=False, silent=True) as b, Phone(b) as p:
        p.wait(lambda s: s.get("gate"), "waits for the click")
        p.do("begin")
        p.wait(lambda s: not s.get("gate"), "without a click")
        p.do("open", {"id": a})
        s = p.wait(lambda s: s["play"]["on"], "plays anyway", 20)
        if not s["play"]["mute"]:
            ok("this browser allows sound without a click")
        else:
            assert p.wait(lambda s: s["play"].get("quiet"), "the phone knows why"), s
            b.click(500, 400)
            p.do("mute", False)
            p.wait(lambda s: not s["play"]["mute"] and s["play"]["on"] and not s["play"].get("quiet"), "a click later there is sound")
            ok("no click: without sound, the phone says why, and a click brings it")
        # Stash's own player does not catch it when the browser refuses its autoplay (ScenePlayer.tsx). That happens if it is quicker than the switch to "no sound".
        bad = [e for e in b.wrong() if not e.startswith("NotAllowedError")]
        assert not bad, bad[:4]


def test_update():
    """A browser that still has the files of an older version gets the new ones, once."""
    newer = """let mine = window === top; try { mine = mine && !!sessionStorage; } catch (e) { mine = false; } if (mine) { sessionStorage.setItem('loads', 1 + +(sessionStorage.getItem('loads') || 0)); const f = window.fetch; window.fetch = function (u, o) {
        if (o && o.cache === 'reload') sessionStorage.setItem('new', (sessionStorage.getItem('new') || '') + ' ' + String(u).split('/').pop());
        return f.apply(this, arguments).then(r => o && /version enabled/.test(o.body || '') ? r.text().then(t => new Response(t.replace(/("id":"remote","version":")[^"]*/, (x, a) => a + '9.9.9'), {status: r.status, headers: {'Content-Type': 'application/json'}})) : r); }; }"""
    for kind, page, files in zip(kinds(), ("tv.html", ""), ({"tv.html", "tv.js", "tv.css"}, {"phone.js", "phone.css", "data.js"})):
        with Browser(kind) as b:
            b.early(newer)
            b.open("/plugin/remote/assets/" + page, "sessionStorage.getItem('loads') === '2' && window.StashRemote && StashRemote.link.up")
            time.sleep(1.5)
            l = b.js("sessionStorage.getItem('new')").split()
            assert b.js("sessionStorage.getItem('loads')") == "2" and files | {"base.js", "link.js"} <= set(l), l
            clean(b)
    ok("both pages fetch their new files and start again once")


def test_login():
    """Stash with a password: both pages lead to the login and come back, also when the login ends in between."""
    who = {"username": "test", "password": "test-" + some()}
    lost = "document.querySelector('input[name=username]')"
    into = "const f = document.querySelector('form'); for (const [k, v] of Object.entries(%s)) { const i = document.querySelector('input[name=' + k + ']'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(i, v); i.dispatchEvent(new Event('input', {bubbles: true})); } (document.querySelector('button[type=submit], input[type=submit]') || {click() { f.submit(); }}).click()" % json.dumps(who)
    with Browser(kinds()[0]) as b, Browser(kinds()[1], size=(390, 780)) as p:
        b.name = "login " + some(4)
        for x in (b, p):
            x.early("try { localStorage.setItem('rmt-name', %s); localStorage.setItem('rmt-tv', %s); } catch (e) { }" % (json.dumps(json.dumps(b.name)), json.dumps(json.dumps({"id": "x", "name": b.name}))))
        ask("mutation($i: ConfigGeneralInput!) { configureGeneral(input: $i) { username } }", {"i": who})
        try:
            for x, path in ((b, "tv.html"), (p, "")):
                x.cmd("browsingContext.navigate", context=x.ctx, url=x.root + "/plugin/remote/assets/" + path, wait="none") if x.fox else x.cmd("Page.navigate", url=x.root + "/plugin/remote/assets/" + path)
                x.until(lost, 12)
                x.run(into)
                x.until("location.pathname === '/plugin/remote/assets/%s' && window.StashRemote && StashRemote.link.up" % path, 15)
            b.on("#go")
            p.until("document.querySelector('.dot.good')", 10)
            ok("both lead to the login and back")
            # the phone's login ends while it is open
            p.run("for (let i = 0; i < 20; i++) { await fetch('/logout'); await new Promise(r => setTimeout(r, 250)); if ((await fetch('/graphql', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{\"query\": \"{ version { version } }\"}'})).status === 401) break; }")       # an answer that was still on its way brings the cookie back
            p.run("const b = [...document.querySelectorAll('.tabs button')][2]; if (b) b.click()")
            p.until(lost, 12)
            p.run(into)
            p.until("document.querySelector('.dot.good')", 15)
            ok("a login that has ended")
        finally:
            b.run("await fetch('/graphql', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({query: 'mutation { configureGeneral(input: {username: \"\", password: \"\"}) { username } }'})})")
        assert ask("{ version { version } }")["version"]["version"]                                    # open again


# ---------------------------------------------------------------- what the test Stash needs
def make(folder):
    """Videos with a clock in the picture, one with subtitles, one upright, one long; pictures in several folders; and pictures of which there are two or three."""
    def ff(*a):
        if not os.path.exists(str(a[-1]).replace("%02d", "01")):                                      # what is there stays: a second run brings back only what the test has merged
            subprocess.check_call(["ffmpeg", "-v", "error", "-nostdin"] + [str(x) for x in a])
    at = lambda *p: os.path.join(folder, *p)
    for d in ("videos", "images", "gallery", "many", "dups"):
        os.makedirs(at(d), exist_ok=True)
    for i, (n, s, size, picture) in enumerate([(n, 60, "640x360", "testsrc2") for n in ("Beach morning", "Beach evening", "City walk", "Forest trail", "Garden party", "Harbour lights")] + [(n, 40, "640x360", "testsrc") for n in ("Island hopping", "Jazz night", "Kitchen dance", "Lake house")]
                                              + [("Upright phone clip", 30, "360x640", "testsrc2"), ("Short loop", 8, "640x360", "smptebars"), ("Long film", 600, "320x180", "testsrc2")]):
        ff("-f", "lavfi", "-i", "%s=size=%s:rate=25" % (picture, size), "-f", "lavfi", "-i", "sine=frequency=%d:sample_rate=44100" % (200 + 40 * i), "-t", s, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", 25, "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", at("videos", n + ".mp4"))
    open(at("videos", "Beach morning.en.vtt"), "w").write("WEBVTT\n\n00:00.500 --> 00:20.000\nThis is a subtitle\n\n00:20.500 --> 00:50.000\nAnd another one\n")
    for k in range(1, 13):
        ff("-f", "lavfi", "-i", "color=c=0x%02x%02x%02x:size=800x%d" % (k * 20, 255 - k * 18, 60 + k * 10, 500 + k * 20), "-frames:v", 1, at("images", "pic%d.jpg" % k))
    for k in range(1, 9):
        ff("-f", "lavfi", "-i", "testsrc=size=%dx400" % (300 + k * 40), "-frames:v", 1, at("gallery", "g%d.jpg" % k))
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=1", "-frames:v", 50, at("many", "m%02d.jpg"))
    with tempfile.TemporaryDirectory() as raw:                            # the same picture in several sizes
        for k in range(1, 6):
            one = os.path.join(raw, "%d.png" % k)
            ff("-f", "lavfi", "-i", "mandelbrot=size=900x600:start_scale=%f:start_x=%f:start_y=%f" % (1.6 / k ** 2, -0.74 - k * 0.004, 0.1 + k * 0.02), "-frames:v", 1, one)
            for name, size, q in (("large", "450:300", 4), ("small", "300:200", 7)) + ((("tiny", "240:160", 8),) if k == 5 else ()):
                ff("-i", one, "-vf", "scale=" + size, "-q:v", q, at("dups", "d%d-%s.jpg" % (k, name)))


def done(job):
    for _ in range(900):
        j = ask("query($i: ID!) { findJob(input: {id: $i}) { status error } }", {"i": job})["findJob"]
        if not j or j["status"] in ("FINISHED", "CANCELLED", "FAILED"):
            assert not j or j["status"] != "FAILED", j
            return
        time.sleep(0.2)
    raise AssertionError("the task takes too long")


def fill():
    """Performers, tags, studios, ratings, markers and saved filters, if they are not there yet."""
    if ask("{ findPerformers { count } }")["findPerformers"]["count"]:
        return
    ask('mutation { configureUISetting(key: "lastNoteSeen", value: 99999999) }')
    done(ask("mutation { metadataScan(input: {scanGenerateCovers: true, scanGenerateThumbnails: true}) }")["metadataScan"])
    make_ = lambda what, names: {n: ask("mutation($i: %sCreateInput!) { r: %sCreate(input: $i) { id } }" % (what, what.lower()), {"i": {"name": n}})["r"]["id"] for n in names}
    P, T, S = make_("Performer", ("Anna Test", "Berta Sample", "Clara Example", "Dora Dummy")), make_("Tag", ("Beach", "City", "Night", "Dancing", "Outdoor", "Portrait", "Slow", "Fast")), make_("Studio", ("Studio North", "Studio South"))
    A, B, C, D, N, Z = "Anna Test", "Berta Sample", "Clara Example", "Dora Dummy", "Studio North", "Studio South"
    for name, who, tags, studio, rating in (("Beach morning", (A, B), ("Beach", "Outdoor", "Slow"), N, 80), ("Beach evening", (A,), ("Beach", "Outdoor", "Night"), N, 60), ("City walk", (B,), ("City", "Outdoor"), Z, None), ("Forest trail", (C,), ("Outdoor", "Slow"), Z, 100),
                                            ("Garden party", (A, C, D), ("Outdoor", "Dancing"), N, None), ("Harbour lights", (D,), ("Night", "City"), Z, 40), ("Island hopping", (B,), ("Beach", "Outdoor", "Fast"), N, None), ("Jazz night", (C,), ("Night", "Dancing"), None, None),
                                            ("Kitchen dance", (D,), ("Dancing", "Fast"), None, 20), ("Lake house", (), ("Outdoor", "Slow"), None, None), ("Upright phone clip", (A,), ("Portrait",), None, None), ("Short loop", (), (), None, None), ("Long film", (), (), None, None)):
        ask("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }", {"i": {"id": scene(name), "title": name, "performer_ids": [P[x] for x in who], "tag_ids": [T[x] for x in tags], "studio_id": studio and S[studio], "rating100": rating}})
    for name in ("Beach morning", "City walk"):
        for title, a, z, tag in (("Waves", 5, 9, "Beach"), ("", 20, None, "Slow"), ("The dance", 41, 50, "Dancing")):
            ask("mutation($i: SceneMarkerCreateInput!) { sceneMarkerCreate(input: $i) { id } }", {"i": {"title": title, "seconds": a, "end_seconds": z, "scene_id": scene(name), "primary_tag_id": T[tag], "tag_ids": []}})
    for name, tag, sort, way_ in (("Outdoor, best first", "Outdoor", "rating", "DESC"), ("Night", "Night", "title", "ASC")):
        ask("mutation($i: SaveFilterInput!) { saveFilter(input: $i) { id } }", {"i": {"mode": "SCENES", "name": name, "find_filter": {"sort": sort, "direction": way_, "per_page": 40}, "object_filter": {"tags": {"modifier": "INCLUDES", "value": {"items": [{"id": T[tag], "label": tag}], "excluded": [], "depth": 0}}}}})
    done(ask("mutation { metadataGenerate(input: {sprites: true}) }")["metadataGenerate"])


PARTS = ("link", "video", "queue", "stashtv", "slides", "page", "phone", "touch", "edit", "find", "cards", "doubles", "stroker", "tabs", "sound", "update", "login")
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        sys.exit(print(__doc__))
    if sys.argv[1] == "make":
        sys.exit(make(sys.argv[2]))
    ts.URL = sys.argv[1].rstrip("/")
    fill()
    for name in sys.argv[2:] or PARTS:
        t0 = time.time()
        print(name, *kinds(), flush=True)
        globals()["test_" + name]()
        print("  ok, %.0f s" % (time.time() - t0), flush=True)
