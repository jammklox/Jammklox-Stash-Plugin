"""Live test of Stroker: a real Stash, real browsers and two machines that do not exist (tests/stroker_fakes.js).

    python tests/test_stroker.py make FOLDER                              makes the videos and scripts for it (needs ffmpeg)
    python tests/test_stroker.py http://localhost:9977 [part ...]         parts: settings script stroker limits beat sound session safety ports page remote

Needs a throwaway Stash (see docs/stash-plugin-lessons-learned.md) with those videos and this plugin, Edge, Opera or Chrome, Firefox for "remote",
and the Python package websocket-client. BROWSER=edge|opera|chrome|firefox picks one, SHOTS=folder also saves pictures of the pages.
"settings", "page" and "remote" change the plugin's settings, so they have to run one after another. The other parts save nothing and can run at
the same time, each in its own process.
What the machines did is measured, not asked: the simulated OSSM has the planning of the official firmware and a carriage that can only do what a
stepper motor can, and both write down where they were at every moment.
"""
import base64, bisect, json, os, random, shutil, statistics, subprocess, sys, tempfile, time, urllib.parse, urllib.request

HERE, NAME = os.path.dirname(os.path.abspath(__file__)), "stash.test"       # this name leads to the test Stash, in these browsers only: plain http and not "localhost", like at home
HOME = os.path.expanduser("~")
EXE = {"edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "/usr/bin/microsoft-edge"], "opera": [HOME + r"\AppData\Local\Programs\Opera\opera.exe", r"C:\Program Files\Opera\opera.exe", "/usr/bin/opera"],
       "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"], "firefox": [r"C:\Program Files\Mozilla Firefox\firefox.exe", "/usr/bin/firefox"]}
HELP = """
window.sleep = ms => new Promise(r => setTimeout(r, ms));
window.shown = b => b.offsetParent !== null || b.getClientRects().length > 0;
window.btn = (t, r) => [...(r ? document.querySelector(r) : document).querySelectorAll('.stk button, .stk a, .stk summary, .stk-nav, .stk-vjs, .stk-page a')].filter(b => shown(b) && [b.textContent.trim(), b.title, b.getAttribute('aria-label')].includes(t))[0];
window.press = (t, r) => { const b = btn(t, r); if (!b) throw new Error('no button: ' + t); if (b.disabled) throw new Error('button is off: ' + t); b.click(); return true; };
window.field = (label, i, r) => { const x = [...(r ? document.querySelector(r) : document).querySelectorAll('.stk input, .stk select')].filter(n => shown(n) && (n.getAttribute('aria-label') || n.closest('label') && n.closest('label').textContent || '').startsWith(label))[i || 0]; if (!x) throw new Error('no field: ' + label); return x; };
window.put = (label, v, i, r) => { const x = field(label, i, r), p = x.tagName === 'SELECT' ? HTMLSelectElement : HTMLInputElement; if (x.type === 'checkbox') { if (x.checked !== v) x.click(); return true; } Object.getOwnPropertyDescriptor(p.prototype, 'value').set.call(x, v); x.dispatchEvent(new Event(x.tagName === 'SELECT' ? 'change' : 'input', {bubbles: true})); return true; };
window.vid = () => document.getElementById('VideoJsPlayer').player;
window.dev = id => Stroker.engine.devices.filter(d => d.id === id)[0];
window.till = async (f, ms) => { const t = performance.now(); while (!f()) { if (performance.now() - t > (ms || 8000)) throw new Error('did not happen: ' + f); await sleep(15); } return performance.now() - t; };
window.machines = async (...k) => { const E = Stroker.engine; if (k.includes('ossm')) { await E.add(await Stroker.connect.ossm()); E.do('ready', 'ossm'); await till(() => dev('ossm').driver.status === 'ready'); fake.ossm.knob = 100; } if (k.includes('tcode')) await E.add(await Stroker.connect.usb()); return true; };
window.set = (dev, o) => { for (const k in o) Stroker.engine.do('profile', {dev, key: k, value: o[k]}); };
window.opt = o => { for (const k in o) Stroker.engine.do('option', {key: k, value: o[k]}); };
window.plain = () => { set('ossm', {speed: 100, acc: 80, soft: 0, range: [20, 80]}); set('tcode', {speed: 100, acc: 90, soft: 0, range: [0, 100]}); ['R0', 'R1', 'R2'].forEach(id => set('tcode', {axis: {id, set: {on: false}}})); };
window.play = async at => { const p = vid(); p.muted(true); if (at !== undefined) p.currentTime(at); await p.play(); await till(() => !p.seeking() && !p.paused()); };
window.clockLog = [];
window.note = async ms => { const t = performance.now(), p = vid(); let last = p.currentTime(); while (performance.now() - t < ms) { const c = p.currentTime(); if (c !== last) clockLog.push([performance.now(), c * 1000]); last = c; await sleep(5); } return true; };
window.data = from => { fake.ossm.run(); return {o: fake.ossm.trace.filter(x => x[0] >= from), t: fake.tcode.trace.filter(x => x[0] === 'L0' && x[1] >= from - 2000), c: clockLog.filter(x => x[0] >= from)}; };
"""


class Browser:
    """Headless Edge, Opera or Chrome over the DevTools protocol, or Firefox over WebDriver BiDi."""
    def __init__(self, kind=None, trusted=True, size=(1400, 1000), phone=False, more=None):
        import websocket
        kind = kind or os.environ.get("BROWSER") or next(k for k in ("edge", "opera", "chrome") if any(map(os.path.exists, EXE[k])))
        exe = next((x for x in EXE[kind] if os.path.exists(x)), None)
        if not exe:
            sys.exit("%s was not found" % kind)
        self.kind, self.fox, self.n, self.errors, self.bad = kind, kind == "firefox", 0, [], []
        self.dir, port, at = tempfile.mkdtemp(prefix="stk-"), random.randint(20000, 40000), urllib.parse.urlparse(URL)
        self.root = "http://%s:%s" % (NAME, at.port or 80)
        if self.fox:
            prefs = {"browser.shell.checkDefaultBrowser": False, "datareporting.policy.dataSubmissionEnabled": False, "app.update.enabled": False, "remote.active-protocols": 1, "network.dns.localDomains": NAME,
                     "media.autoplay.default": 0, "media.volume_scale": "0.0"}
            if trusted:
                prefs["dom.securecontext.allowlist"] = NAME
            prefs.update(more or {})
            with open(os.path.join(self.dir, "user.js"), "w") as f:
                f.writelines("user_pref(%s, %s);\n" % (json.dumps(k), json.dumps(v)) for k, v in prefs.items())
            args, to = [exe, "-headless", "-no-remote", "-profile", self.dir, "--remote-debugging-port=%d" % port, "about:blank"], "ws://127.0.0.1:%d/session" % port
        else:
            args, to = [exe, "--headless=new", "--remote-debugging-port=%d" % port, "--remote-allow-origins=*", "--user-data-dir=" + self.dir, "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--mute-audio",
                        "--autoplay-policy=no-user-gesture-required", "--host-resolver-rules=MAP %s %s" % (NAME, "[::1]" if os.name == "nt" and at.hostname == "localhost" else at.hostname)], None
            if trusted:
                args.append("--unsafely-treat-insecure-origin-as-secure=" + self.root)
            args.append("about:blank")
        self.port, self.seen = port, []
        self.p, self.ws = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), None
        for _ in range(120):
            try:
                to = to or next(x for x in json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=2)) if x["type"] == "page")["webSocketDebuggerUrl"]
                self.ws = websocket.create_connection(to, timeout=70, **({"suppress_origin": True} if self.fox else {}))
                break
            except Exception:
                time.sleep(0.25)
        assert self.ws, "no connection to " + kind
        if self.fox:
            self.cmd("session.new", capabilities={})
            self.ctx = self.cmd("browsingContext.getTree")["contexts"][0]["context"]
            self.cmd("session.subscribe", events=["log.entryAdded"])
        else:
            for m in ("Page.enable", "Runtime.enable"):
                self.cmd(m)
        self.size(*size, phone=phone)

    def cmd(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("method") == "Runtime.exceptionThrown":
                d = m["params"]["exceptionDetails"]
                self.errors.append((d.get("exception", {}).get("description") or d.get("text", ""))[:400])
            elif m.get("method") == "log.entryAdded" and m["params"].get("type") == "javascript" and m["params"].get("level") == "error":
                self.errors.append((m["params"].get("text") or "")[:400])
            elif m.get("method") and "id" not in m:
                self.seen.append(m)
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError("%s: %s" % (method, m.get("message") or m["error"]))
                return m["result"]

    def js(self, code):
        if self.fox:
            r = self.cmd("script.evaluate", expression="(async () => JSON.stringify(await (0, eval)(%s)) || 'null')()" % json.dumps(code), target={"context": self.ctx}, awaitPromise=True, userActivation=True)
            if r["type"] != "success":
                raise RuntimeError(r["exceptionDetails"].get("text", "?")[:500])
            return json.loads(r["result"]["value"])
        r = self.cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True, userGesture=True)
        if "exceptionDetails" in r:
            raise RuntimeError((r["exceptionDetails"].get("exception", {}).get("description") or "?")[:500])
        return r["result"].get("value")

    def run(self, code):
        return self.js("(async () => { %s })()" % code)

    def until(self, code, t=10):
        end, last = time.time() + t, None
        while time.time() < end:
            try:
                last = self.js("!!(%s)" % code)
                if last:
                    return
            except RuntimeError as x:
                last = x
            time.sleep(0.05)
        raise AssertionError("did not happen: %s (%s)" % (code, last))

    def early(self, code):
        if self.fox:
            self.cmd("script.addPreloadScript", functionDeclaration="() => { %s }" % code)
        else:
            self.cmd("Page.addScriptToEvaluateOnNewDocument", source=code)

    def go(self, path):
        if self.fox:
            self.cmd("browsingContext.navigate", context=self.ctx, url=self.root + path, wait="complete")
        else:
            self.cmd("Page.navigate", url=self.root + path)
            time.sleep(0.2)
        self.until("document.readyState === 'complete' && location.origin === %s" % json.dumps(self.root))
        self.until("window.Stroker && Stroker.engine && Stroker.engine.loaded && document.querySelector('.stk-nav')")
        if "scenes/" in path:
            self.until("document.getElementById('VideoJsPlayer') && document.getElementById('VideoJsPlayer').player && Stroker.engine.scene")

    def size(self, w, h, phone=False):
        if self.fox:
            self.cmd("browsingContext.setViewport", context=self.ctx, viewport={"width": w, "height": h})
        else:
            self.cmd("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=phone)
            self.cmd("Emulation.setTouchEmulationEnabled", enabled=phone)

    def key(self, key, text=None, shift=False):
        if self.fox:
            v = {"Escape": "\ue00c"}.get(key, key)
            return self.cmd("input.performActions", context=self.ctx, actions=[{"type": "key", "id": "k", "actions": [{"type": "keyDown", "value": v}, {"type": "keyUp", "value": v}]}])
        vk = {"Escape": 27}.get(key, ord(key.upper()[0]))
        for t in ("keyDown" if text else "rawKeyDown", "keyUp"):
            self.cmd("Input.dispatchKeyEvent", type=t, key=key, code=key if len(key) > 1 else "Key" + key.upper(), windowsVirtualKeyCode=vk, modifiers=8 if shift else 0, **({"text": text} if text and t == "keyDown" else {}))

    def drag(self, a, b, steps=8):
        """The mouse, really: from one place to another."""
        def ev(kind, x, y, **k):
            self.cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, **k)
        ev("mouseMoved", *a)
        ev("mousePressed", *a, button="left", buttons=1, clickCount=1)
        for i in range(1, steps + 1):
            ev("mouseMoved", a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps, button="left", buttons=1)
        ev("mouseReleased", *b, button="left", clickCount=1)

    def shot(self, name):
        if os.environ.get("SHOTS"):
            d = self.cmd("browsingContext.captureScreenshot", context=self.ctx)["data"] if self.fox else self.cmd("Page.captureScreenshot", format="png")["data"]
            open(os.path.join(os.environ["SHOTS"], name + ".png"), "wb").write(base64.b64decode(d))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        try:
            self.ws.close()
        except Exception:
            pass
        if os.name == "nt":
            subprocess.call(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # Firefox and Opera hand over to a second process. It is found by the profile folder, so no other browser is touched
            subprocess.call(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains('%s') -and $_.Name -match 'firefox|opera|msedge|chrome' } | "
                             "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" % os.path.basename(self.dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            self.p.kill()
        for _ in range(10):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not os.path.exists(self.dir):
                break
            time.sleep(0.3)


def ask(q, v=None):
    r = urllib.request.Request(URL + "/graphql", json.dumps({"query": q, "variables": v or {}}).encode(), {"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(r, timeout=60))
    assert not d.get("errors"), d["errors"]
    return d["data"]


def scene(name):
    s = ask("{ findScenes(filter: {per_page: 1000}) { scenes { id files { path } } } }")["findScenes"]["scenes"]
    return next(x["id"] for x in s if x["files"][0]["path"].replace("\\", "/").endswith("/%s.mp4" % name))


def settings(new=None):
    """The plugin's settings in Stash."""
    if new is not None:
        ask('mutation($m: Map!) { configurePlugin(plugin_id: "stroker", input: $m) }', {"m": new})
    return ask('{ configuration { plugins(include: ["stroker"]) } }')["configuration"]["plugins"].get("stroker") or {}


def errors(*browsers):
    """What went wrong in the pages, without two errors that Stash 0.32 makes itself when somebody leaves the page of a scene."""
    return [x for b in browsers for x in b.errors if not ("/assets/ScenePlayer-" in x or "CustomElementRegistry" in x)]


def opened(path, kind=None, saves=False, **k):
    b = Browser(kind, **k)
    b.early(open(os.path.join(HERE, "stroker_fakes.js"), encoding="utf-8").read())
    b.early(HELP)
    b.go(path)
    if not saves:
        b.js("Stroker.engine.save = function () {}")
    return b


# ---------------------------------------------------------------- where the machines were
class Way:
    def __init__(self, d):
        self.o, self.t, self.c = d["o"], d["t"], d["c"]
        self.ko, self.kt = [x[0] for x in self.o], [x[1] for x in self.t]
        self.a = max(self.ko[0], self.c[0][0] if self.c else 0)
        self.z = self.ko[-1]
        if len(self.c) > 20:                                             # the video's clock is jumpy: a straight line through it
            n, mx, my = len(self.c), statistics.fmean(x[0] for x in self.c), statistics.fmean(x[1] for x in self.c)
            self.rate = sum((x[0] - mx) * (x[1] - my) for x in self.c) / sum((x[0] - mx) ** 2 for x in self.c)
            self.wall = lambda m: mx + (m - my) / self.rate
            self.video = lambda t: my + (t - mx) * self.rate

    def ossm(self, t):
        i = min(max(bisect.bisect(self.ko, t), 1), len(self.o) - 1)
        a, b = self.o[i - 1], self.o[i]
        return a[1] + (b[1] - a[1]) * (t - a[0]) / max(1e-6, b[0] - a[0])

    def tcode(self, t):
        i = bisect.bisect(self.kt, t) - 1
        if i < 0:
            return 0.5
        _, t0, p0, p1, t1 = self.t[i]
        return p1 if t >= t1 else p0 + (p1 - p0) * (t - t0) / max(1e-6, t1 - t0)

    def all(self, f, a=None, z=None, step=5):
        a, z = self.a if a is None else a, self.z if z is None else z
        return [(a + i * step, f(a + i * step)) for i in range(int((z - a) / step))]

    def span(self, f, a=None, z=None):
        v = [x for _, x in self.all(f, a, z)]
        return min(v), max(v)

    def speed(self, f, a=None, z=None):
        """the highest speed over 20 ms, travels per second"""
        v = self.all(f, a, z, 10)
        return max((abs(v[i + 2][1] - v[i][1]) / 0.02 for i in range(len(v) - 2)), default=0)

    def turns(self, f, a=None, z=None, least=0.05):
        """turning points: [(time, position)]"""
        out, d, best = [], 0, None
        for t, x in self.all(f, a, z):
            if best is None:
                best = (t, x)
            elif not d:
                if abs(x - best[1]) > least:
                    d, best = (1 if x > best[1] else -1), (t, x)
            elif (x - best[1]) * d > 0:
                best = (t, x)
            elif (best[1] - x) * d > least:
                out.append(best)
                d, best = -d, (t, x)
        return out


def near(a, b, d, what):
    assert abs(a - b) <= d, "%s: %.3f, expected %.3f ± %.3f" % (what, a, b, d)


def script_points():
    return [(500 * i + 1000, i % 2) for i in range(30)]                    # the first part of script.funscript, see make()


def follows(w, f, lo, hi, points, what, most=0.03, at=0):
    """At every turning point of the script, the machine has to be there. One hiccup of a busy computer is forgiven."""
    err = sorted(abs(f(w.wall(t + at)) - (lo + (hi - lo) * p)) for t, p in points if w.a + 60 < w.wall(t + at) < w.z - 60)
    assert len(err) > 3, what + ": too few points"
    print("    %-34s %3d turning points, off by %.3f of the travel at most, %.3f without the worst one" % (what, len(err), err[-1], err[-2]))
    assert err[-2] < most and err[-1] < 6 * most, what


# ---------------------------------------------------------------- the parts
def test_script():
    """Both machines follow the script in a playing video, also after a jump, a pause and at another speed."""
    with opened("/scenes/" + scene("script")) as b:
        b.run("await machines('ossm', 'tcode'); plain(); await till(() => Stroker.engine.script)")
        assert b.js("[Stroker.engine.source, Stroker.engine.run, fake.ossm.moves || 0]") == ["script", False, 0], "nothing moves before Start"
        a = b.run("Stroker.engine.do('start'); await play(0); await sleep(2600); const t = performance.now(); await note(11500); return t")
        w = Way(b.js("data(%f)" % a))
        follows(w, w.ossm, .2, .8, script_points(), "OSSM, 20-80 %")
        follows(w, w.tcode, 0, 1, script_points(), "OSR2+, 0-100 %")
        lo, hi = w.span(w.ossm)
        assert lo > 0.195 and hi < 0.805, (lo, hi)
        assert b.js("[fake.ossm.shortened, fake.ossm.clash || 0, (fake.tcode.bad || []).length]") == [0, 0, 0]

        # the page is busy for a moment, again and again: no jump, and back in time after a few strokes
        a = b.run("""for (const ms of [120, 260, 400]) { const t = performance.now(); while (performance.now() - t < ms); await sleep(1100); }
                     const t = performance.now(); clockLog.length = 0; await note(4200); return t""")
        w = Way(b.js("data(%f)" % a))
        w.a = a + 900
        follows(w, w.ossm, .2, .8, [(16000 + 250 * i, .2 + .6 * (i % 2)) for i in range(40)], "OSSM after a busy page", 0.05)
        follows(w, w.tcode, 0, 1, [(16000 + 250 * i, .2 + .6 * (i % 2)) for i in range(40)], "OSR2+ after a busy page", 0.09)

        a = b.run("await play(42); const t = performance.now(); await sleep(1500); clockLog.length = 0; await note(6500); return t")
        w = Way(b.js("data(%f)" % a))
        slow = [(40040 + 900 * i, i % 2) for i in range(12)]              # strokes of 900 ms after the pause of the script
        follows(w, w.ossm, .2, .8, slow, "OSSM after a jump")
        follows(w, w.tcode, 0, 1, slow, "OSR2+ after a jump")
        v = w.speed(w.ossm, a + 450, a + 1500), w.speed(w.tcode, a + 200, a + 1500)      # a stroke of the OSSM that is nearly over may end
        print("    on the way there: %.1f and %.1f travels a second" % v)
        assert max(v) < 1.7, "a jump in the video must not become a jump of the machine"

        a = b.run("const t = performance.now(); vid().pause(); await sleep(1300); return t")
        w = Way(b.js("data(%f)" % a))
        assert w.speed(w.ossm, a + 350) < 0.03 and w.speed(w.tcode, a + 350) < 0.03, "a pause of the video is a pause of the machines"
        a = b.run("clockLog.length = 0; vid().playbackRate(1.5); await play(17); await sleep(1800); const t = performance.now(); await note(5000); return t")
        w = Way(b.js("data(%f)" % a))
        near(w.rate, 1.5, 0.02, "video speed")
        follows(w, w.tcode, 0, 1, [(16000 + 250 * i, .2 + .6 * (i % 2)) for i in range(40)], "OSR2+ at 1.5 times", 0.09)

        # slower limits: strokes get shorter, but stay in time
        a = b.run("vid().playbackRate(1); set('ossm', {speed: 25, range: [40, 80]}); set('tcode', {speed: 30, range: [30, 60]}); clockLog.length = 0; await play(3); await sleep(1500); const t = performance.now(); await note(5000); return t")
        w = Way(b.js("data(%f)" % a))
        v, r, s = (w.speed(w.ossm), w.speed(w.tcode)), w.span(w.ossm), w.span(w.tcode)
        print("    with limits 25 %% and 30 %%: %.2f and %.2f travels a second, OSSM in %.2f-%.2f, OSR2+ in %.2f-%.2f" % (*v, *r, *s))
        assert v[0] <= 1.27 and v[1] <= 1.80 and r[0] > .395 and r[1] < .805 and s[0] > .295 and s[1] < .605
        n = [len(w.turns(f, least=0.03)) for f in (w.ossm, w.tcode)]
        assert all(abs(x - 10) <= 1 for x in n), "still one stroke per 500 ms: %s" % n
        assert not errors(b), errors(b)


def test_stroker():
    """Own strokes without any video: tempo, limits, every pattern, changes while it runs."""
    with opened("/images") as b:
        b.run("await machines('ossm', 'tcode'); plain(); opt({'stroker.vary': 0, 'stroker.tempo': 60})")
        a = b.run("Stroker.engine.do('source', 'stroker'); Stroker.engine.do('start'); await sleep(2500); const t = performance.now(); await sleep(8000); return t")
        w = Way(b.js("data(%f)" % a))
        for f, lo, hi in ((w.ossm, .2, .8), (w.tcode, 0, 1)):
            t = w.turns(f)
            near(30000 * (len(t) - 1) / (t[-1][0] - t[0][0]), 60, 1.5, "tempo")
            near(w.span(f)[0], lo, 0.02, "deepest")
            near(w.span(f)[1], hi, 0.02, "outermost")
        both = [min(abs(t - u) for u, _ in w.turns(w.tcode)) for t, _ in w.turns(w.ossm)][1:-1]
        print("    60 a minute, and both machines turn around together: %.0f ms apart at most" % max(both))
        assert max(both) < 40

        # a new tempo in the middle of a slow stroke, a smaller range, a lower limit
        a = b.run("opt({'stroker.tempo': 6}); await sleep(6000); const t = performance.now(); opt({'stroker.tempo': 90}); await sleep(2500); return t")
        w = Way(b.js("data(%f)" % a))
        t = [x[0] - a for x in w.turns(w.ossm)]
        print("    from 6 to 90 a minute: first turn after %.0f ms, then every %.0f ms" % (t[0], (t[-1] - t[0]) / (len(t) - 1)))
        assert t[0] < 1300 and len(t) >= 4
        a = b.run("set('ossm', {range: [50, 70]}); set('tcode', {range: [40, 50]}); const t = performance.now(); await sleep(3000); return t")
        w = Way(b.js("data(%f)" % a))
        r, s = w.span(w.ossm, a + 700), w.span(w.tcode, a + 450)
        print("    smaller range: OSSM %.3f-%.3f, OSR2+ %.3f-%.3f" % (*r, *s))
        assert r[0] > .495 and r[1] < .705 and s[0] > .395 and s[1] < .505

        a = b.run("set('ossm', {range: [10, 90], speed: 20}); set('tcode', {range: [10, 90], speed: 50}); opt({'stroker.tempo': 180}); await sleep(4000); const t = performance.now(); await sleep(4000); return t")
        w, s = Way(b.js("data(%f)" % a)), b.js("Stroker.engine.state()")
        real = 30000 * (len(w.turns(w.ossm)) - 1) / (w.turns(w.ossm)[-1][0] - w.turns(w.ossm)[0][0])
        print("    180 a minute with a limit of 20 %%: %.0f a minute, the page says %d, %.2f travels a second" % (real, s["real"], w.speed(w.ossm)))
        assert w.speed(w.ossm) <= 1.02 and abs(real - s["real"]) < 5 and abs(s["devices"][0]["fastest"] - real) < 5

        assert not errors(b), errors(b)


def test_limits():
    """Acceleration, every pattern, the slow start."""
    with opened("/images") as b:
        b.run("await machines('ossm', 'tcode'); plain(); opt({'stroker.vary': 0}); Stroker.engine.do('source', 'stroker'); Stroker.engine.do('start'); await sleep(500)")
        # soft acceleration: how hard they turn around
        def turn(acc):
            a = b.run("set('ossm', {range: [20, 80], speed: 100, acc: %d}); set('tcode', {range: [20, 80], speed: 100, acc: %d}); opt({'stroker.tempo': 120}); await sleep(2200); const t = performance.now(); await sleep(3600); return t" % (acc, acc))
            w = Way(b.js("data(%f)" % a))
            return [statistics.median(abs(f(t - 40) + f(t + 40) - 2 * x) / 0.0016 for t, x in w.turns(f)[1:-1]) for f in (w.ossm, w.tcode)]
        hard, soft = turn(90), turn(15)
        print("    turning around with %.0f and %.0f travels/s² at 90 %%, with %.1f and %.1f at 15 %%" % (*hard, *soft))
        assert min(hard) > 25 and soft[0] < 50000 / 200 * .15 ** 2 * 1.15 and soft[1] < 30000 / 120 * .15 ** 2 * 1.25

        b.run("set('ossm', {acc: 60}); set('tcode', {acc: 60}); opt({'stroker.tempo': 90, 'stroker.vary': 60, 'stroker.feel': 40}); await sleep(500)")
        for p in b.js("Object.keys(StrokerMotion.PATTERNS)"):
            a = b.run("const t = performance.now(); opt({'stroker.pattern': '%s'}); await sleep(3300); return t" % p)
            w = Way(b.js("data(%f)" % a))
            r, s = w.span(w.ossm), w.span(w.tcode)
            assert r[0] > .195 and r[1] < .805 and s[0] > .195 and s[1] < .805 and r[1] - r[0] > .2 and len(w.turns(w.tcode, least=0.03)) >= 3, (p, r, s)
        print("    all patterns stay inside the limits")

        # the slow start, and "only while a video plays"
        a = b.run("Stroker.engine.do('stop'); await sleep(400); opt({'stroker.pattern': 'steady', 'stroker.vary': 0, 'stroker.tempo': 180, 'stroker.feel': 0}); set('ossm', {soft: 4, speed: 60}); set('tcode', {soft: 4}); await sleep(2600); const t = performance.now(); Stroker.engine.do('start'); await sleep(7000); return t")
        w = Way(b.js("data(%f)" % a))
        v = [w.speed(w.ossm, a + x, a + x + 700) for x in (200, 5200)]
        print("    slow start: %.2f, later %.2f travels a second" % tuple(v))
        assert v[0] < v[1] * 0.62 and v[1] > 2.8
        b.run("opt({'stroker.video': true}); await sleep(900)")
        assert not b.js("Stroker.engine.any"), "no video, no strokes"
        assert not errors(b), errors(b)


def test_beat():
    """Strokes on the beat of the music."""
    with opened("/scenes/" + scene("music")) as b:
        b.run("await machines('ossm', 'tcode'); plain(); opt({'beat.loud': 0}); Stroker.engine.do('source', 'beat'); Stroker.engine.do('start'); await play(0)")
        b.until("Stroker.engine.beat && Stroker.engine.beat.sure !== null", 20)
        s = b.js("Stroker.engine.state().beat")
        print("    %d beats a minute, sure: %s" % (s["bpm"], s["sure"]))
        assert s["sure"] is True and not s["trouble"]

        def on_beat(at, first, step, every, what):
            a = b.run("clockLog.length = 0; opt({'beat.every': '%s'}); await play(%f); await sleep(2600); const t = performance.now(); await note(6500); return t" % (every, at))
            w = Way(b.js("data(%f)" % a))
            for name, f in (("OSSM", w.ossm), ("OSR2+", w.tcode)):
                deep = [w.video(t) for t, x in w.turns(f) if x < 0.4][1:-1]
                off = [(t - first) / step - round((t - first) / step) for t in deep]
                gap = statistics.median(y - x for x, y in zip(deep, deep[1:]))
                print("    %-24s %-6s in every %4.0f ms, beside the beat: %3.0f ms at most" % (what, name, gap, max(map(abs, off)) * step))
                assert max(map(abs, off)) * step < 75, off
                near(gap, step * float(every), 25, "time between strokes")
        on_beat(8, 0, 500, "1", "120 beats, every one")
        on_beat(8, 0, 500, "2", "120 beats, every other")
        on_beat(46, 40000, 625, "1", "after the tempo change")
        assert not errors(b), errors(b)


def test_sound():
    """No beat, no sound at all, and the scripts for further axes."""
    with opened("/scenes/" + scene("noise")) as b:
        b.run("await machines('tcode'); plain(); opt({'beat.from': 30, 'beat.to': 90}); Stroker.engine.do('source', 'beat'); Stroker.engine.do('start'); await play(0)")
        b.until("Stroker.engine.beat && Stroker.engine.beat.sure !== null", 20)
        a = b.run("await sleep(1500); const t = performance.now(); await sleep(5000); return t")
        w, s = Way(b.js("data(%f)" % a)), b.js("Stroker.engine.state()")
        n = 30000 * (len(w.turns(w.tcode)) - 1) / (w.turns(w.tcode)[-1][0] - w.turns(w.tcode)[0][0])
        print("    noise has no beat, by the loudness: %.0f strokes a minute" % n)
        assert s["beat"]["sure"] is False and s["beat"]["loud"] and 30 <= n <= 92
    with opened("/scenes/" + scene("axes")) as b:
        b.run("await machines('tcode'); Stroker.engine.do('source', 'beat'); Stroker.engine.do('start'); await play(0)")
        b.until("Stroker.engine.beat && Stroker.engine.beat.trouble", 20)
        assert "no sound" in b.js("Stroker.engine.beat.trouble") and not b.js("Stroker.engine.any")
        # the scripts for further axes of this scene
        b.run("await till(() => Object.keys(Stroker.engine.script.axes).length === 3); Stroker.engine.do('source', 'script'); set('tcode', {soft: 0, axis: {id: 'R1', set: {on: true, amount: 50}}}); set('tcode', {axis: {id: 'R0', set: {on: true, amount: 50}}}); await play(0); await sleep(6000)")
        r = b.js("['R0', 'R1', 'R2'].map(k => { const p = fake.tcode.trace.filter(x => x[0] === k && x[1] > performance.now() - 4000).map(x => x[3]); return [Math.min(...p), Math.max(...p)]; })")
        print("    axes from their own scripts: twist %.2f-%.2f, roll %.2f-%.2f" % (*r[0], *r[1]))
        near(r[0][0], 0, 0.06, "twist"), near(r[0][1], 1, 0.06, "twist"), near(r[1][0], .2, 0.05, "roll"), near(r[1][1], .8, 0.05, "roll")
        assert not errors(b), errors(b)


def test_session():
    """A program from step to step, and the break when somebody is close."""
    with opened("/images") as b:
        b.run("""await machines('ossm', 'tcode'); plain(); Stroker.engine.programs.push({id: 't1', name: 'Test', steps: [{n: 'One', s: 5, a: 40}, {n: 'Two', s: 5, a: 80, lo: 50, hi: 100}, {n: 'Three', s: 5, a: 30, b: 90, pat: 'waves'}]});
                 opt({program: 't1', 'ease.hold': 5, 'ease.ramp': 5}); Stroker.engine.do('source', 'session')""")
        a = b.run("Stroker.engine.do('start'); const t = performance.now(); await sleep(9500); return t")
        w, s = Way(b.js("data(%f)" % a)), b.js("Stroker.engine.state().prog")
        assert s["step"] == "Two" and s["next"] == "Three", s
        one, two = w.span(w.tcode, a + 1500, a + 4800), w.span(w.tcode, a + 6500, a + 9400)
        print("    step 1 in %.2f-%.2f, step 2 in %.2f-%.2f" % (*one, *two))
        near(one[0], 0, .02, "step 1"), near(one[1], 1, .02, "step 1"), near(two[0], .5, .03, "step 2"), near(two[1], 1, .02, "step 2")
        near(30000 * (len(w.turns(w.tcode, a + 6500, a + 9500)) - 1) / (w.turns(w.tcode, a + 6500, a + 9500)[-1][0] - w.turns(w.tcode, a + 6500, a + 9500)[0][0]), 80, 4, "tempo of step 2")

        a = b.run("const t = performance.now(); Stroker.engine.do('close'); await sleep(4900); return t")
        s = b.js("Stroker.engine.state()")
        b.run("await sleep(3300)")
        w, late = Way(b.js("data(%f)" % a)), b.js("Stroker.engine.state()")
        still = w.speed(w.ossm, a + 350, a + 4900), w.speed(w.tcode, a + 350, a + 4900)
        back = w.speed(w.tcode, a + 5200, a + 8200)
        print("    \"I'm close\": %.2f and %.2f travels a second after 0.35 s, coming back with %.2f, the clock stood at %.1f s" % (*still, back, s["prog"]["done"]))
        assert max(still) < 0.03 and 0.1 < back < 1.6 and s["prog"]["step"] == "Two" and 0.3 < late["ease"]["back"] < 0.9 and late["prog"]["step"] == "Three"
        b.run("Stroker.engine.do('close'); await sleep(600); Stroker.engine.do('goon'); await sleep(900)")
        assert b.js("Stroker.engine.any"), "going on before the time is over"
        b.run("Stroker.engine.do('step', -1); Stroker.engine.do('step', 1); Stroker.engine.do('more', 3)")
        assert b.js("Stroker.engine.state().prog.step") == "Three" and b.js("Stroker.engine.state().prog.done") < -2
        b.run("await till(() => !Stroker.engine.run, 11000); await sleep(400)")
        s = b.js("Stroker.engine.state()")
        assert s["prog"] is None and "over" in s["note"] and not s["moving"], s
        b.run("Stroker.engine.do('start'); await sleep(300); Stroker.engine.do('finish'); await sleep(6500)")
        assert b.js("Stroker.engine.state().prog.step") == "One" and b.js("Stroker.engine.run"), "to the end: it goes on until somebody stops it"
        b.run("Stroker.engine.do('end'); await sleep(500)")
        assert not b.js("Stroker.engine.any || Stroker.engine.run") and not errors(b), errors(b)


def test_safety():
    """Whatever happens: it stops, and nothing starts by itself."""
    with opened("/images") as b:
        # the way into the streaming mode: homing first, then the knob
        b.run("fake.ossm.homed = false; fake.ossm.knob = 40; await Stroker.engine.add(await Stroker.connect.ossm()); await sleep(1500)")
        assert b.js("[fake.ossm.state, dev('ossm').driver.status]") == ["menu.idle", "idle"], "it drives nowhere before somebody asks for it"
        b.run("Stroker.engine.do('ready', 'ossm'); await till(() => dev('ossm').driver.status === 'homing'); await till(() => dev('ossm').driver.status === 'knob0', 9000)")
        assert "zero" in b.js("dev('ossm').driver.note")
        b.run("fake.ossm.knob = 0; await till(() => dev('ossm').driver.status === 'ready'); await Stroker.engine.add(await Stroker.connect.usb()); plain(); await sleep(1500)")
        assert b.js("[fake.ossm.moves || 0, fake.tcode.trace.length, fake.tcode.asks > 0, dev('tcode').driver.version]") == [0, 0, True, "TCode v0.3"], "ready, and still nothing moves"
        b.run("Stroker.engine.do('source', 'stroker'); opt({'stroker.tempo': 70, 'stroker.vary': 0}); Stroker.engine.do('start'); await till(() => /knob/.test(dev('ossm').driver.note))")
        assert not b.js("fake.ossm.moves"), "knob at zero"
        b.run("fake.ossm.knob = 50; await till(() => fake.ossm.moves > 3, 6000); await sleep(1500)")
        s = b.js("Stroker.engine.state().devices[0]")
        assert s["note"] == "" and 0.4 < s["share"] < 0.6, s
        assert b.js("Math.max(...fake.tcode.trace.filter(x => x[0] === 'L0').slice(0, 1).map(x => Math.abs(x[3] - x[2]) / (x[4] - x[1]) * 1000))") < 0.8, "the first movement of the OSR2+ is a slow one"

        # Esc, also while somebody types, the button, and a lost connection
        for how in ("key", "typing", "button"):
            b.run("fake.ossm.knob = 100; Stroker.engine.do('start'); await till(() => Stroker.engine.any); await sleep(1800)")
            if how == "typing":
                b.js("(document.querySelector('.query-text-field, input.form-control') || document.body).focus()")
            a = b.js("performance.now()")
            if how == "button":
                b.js("press('Stop')")
            else:
                b.key("Escape")
            b.run("await sleep(1200)")
            w = Way(b.js("data(%f)" % a))
            still = [next((t - a for t, _ in w.all(f, a, w.z - 100) if w.speed(f, t, w.z) < 0.02), 9e9) for f in (w.ossm, w.tcode)]
            print("    stop by %-7s OSSM stands after %3.0f ms, OSR2+ after %3.0f ms" % (how, *still))
            assert still[0] < 260 and still[1] < 120 and not b.js("Stroker.engine.run")
            assert b.js("fake.ossm.heard.filter(x => x[0] > %f + 60 && /^stream/.test(x[1])).length" % a) == 0, "no more movements after the stop"
            if how == "typing":
                b.js("document.activeElement.blur()")
        b.run("Stroker.engine.do('start'); await sleep(900); new BroadcastChannel('stroker').postMessage('stop'); await sleep(300)")
        assert not b.js("Stroker.engine.run || Stroker.engine.any"), "Esc in another tab"
        b.run("Stroker.engine.do('start'); await sleep(1500); fake.ossm.drop(); await sleep(700)")
        assert b.js("[dev('ossm').driver.status, dev('tcode').driver.status, Stroker.engine.run]") == ["lost", "ready", True], "the other machine goes on"
        b.run("fake.tcode.pull(); await sleep(500)")
        assert b.js("[dev('tcode').driver.status, Stroker.engine.run]") == ["lost", False]
        b.run("await dev('ossm').driver.again(); await dev('tcode').driver.again(); await sleep(1200)")
        assert b.js("[dev('ossm').driver.status, dev('tcode').driver.status, Stroker.engine.run, Stroker.engine.any]") == ["idle", "ready", False, False], "connected again, and nothing starts by itself"

        # somebody uses the knob of the machine to leave, an error, a machine that refuses, an answer that is cut off
        b.run("fake.ossm.knob = 0; Stroker.engine.do('ready', 'ossm'); await till(() => dev('ossm').driver.status === 'ready'); fake.ossm.knob = 100; await Stroker.engine.remove(dev('tcode')); Stroker.engine.do('start'); await till(() => fake.ossm.running, 9000); fake.ossm.state = 'menu.idle'; await sleep(1500)")
        s = b.js("Stroker.engine.state().devices[0]")
        assert s["status"] == "idle" and "left" in s["note"] and not s["moving"], s
        b.run("fake.ossm.state = 'error'; await sleep(1300)")
        assert b.js("dev('ossm').driver.status") == "error"
        b.run("Stroker.engine.do('stop'); fake.ossm.state = 'menu.idle'; fake.ossm.refuse = true; await sleep(1200); Stroker.engine.do('ready', 'ossm'); await till(() => /streaming mode/.test(dev('ossm').driver.note), 14000)")
        b.run("fake.ossm.refuse = false; fake.ossm.cut = 100; fake.ossm.knob = 0; Stroker.engine.do('ready', 'ossm'); await till(() => dev('ossm').driver.status === 'ready', 6000)")

        # own limits inside the machine as well: with other software in between it could not leave them either
        d = b.run("set('ossm', {range: [30, 60], speed: 40, acc: 50}); fake.ossm.knob = 100; Stroker.engine.do('start'); await till(() => fake.ossm.running); await sleep(300); fake.ossm.run(); const o = fake.ossm; return [o.travel * (1 - o.depth / 100), o.travel * o.depth / 100 * o.stroke / 100, o.speed, o.sens]")
        print("    limits inside the OSSM: from %.0f mm on, %.0f mm long, speed %.0f %%" % tuple(d[:3]))
        near(d[0], 60, 2.1, "deepest point"), near(d[1], 60, 2.1, "stroke"), near(d[2], 40, 0.6, "speed")
        assert b.js("fake.ossm.clash || 0") == 0 and not errors(b), errors(b)

        # all the way out, and measuring the travel
        b.run("Stroker.engine.do('stop'); await sleep(500); set('ossm', {travel: 150}); Stroker.engine.do('park', {dev: 'ossm', where: 'out'}); await till(() => !dev('ossm').park, 12000)")
        near(b.js("(fake.ossm.run(), fake.ossm.trace.at(-1)[1])"), 1, 0.01, "all the way out")
        assert b.run("return Stroker.engine.measure(dev('ossm'))") == 200, "the travel of the simulated machine"
        b.run("Stroker.engine.do('park', {dev: 'ossm', where: 'out'}); await sleep(700)")
        b.key("Escape")
        b.run("await sleep(700)")
        assert not b.js("fake.ossm.running || !!dev('ossm').park"), "Esc also stops this"


def test_settings():
    """What one browser saves, the other one has, and none undoes the other's work."""
    before = settings()
    settings({})
    sid = scene("script")
    try:
        with opened("/scenes/" + sid, saves=True) as a, opened("/images", saves=True) as b:
            a.run("await machines('ossm'); set('ossm', {range: [30, 65], speed: 44, acc: 22}); await sleep(1500)")
            b.run("await machines('tcode'); set('tcode', {range: [15, 85], speed: 55}); opt({'stroker.tempo': 77}); await sleep(1500)")
            a.run("opt({'ease.hold': 33}); await sleep(1500)")
            s = settings()
            p, o = {x["id"]: x for x in json.loads(s["profiles"])}, json.loads(s["options"])
            assert (p["dildo"]["lo"], p["dildo"]["hi"], p["dildo"]["speed"], p["dildo"]["acc"]) == (30, 65, 44, 22), p["dildo"]
            assert (p["sleeve"]["lo"], p["sleeve"]["hi"], p["sleeve"]["speed"]) == (15, 85, 55) and "milker" in p, p
            assert o["stroker"]["tempo"] == 77 and o["ease"]["hold"] == 33, o
            # values that make no sense, as they could come from a broken page
            b.run("set('tcode', {range: [90, 20], speed: 999, acc: -5, lo: 7, travel: 'x'}); opt({'stroker.tempo': 'x', 'nothing.here': 1}); await sleep(100)")
            q = b.js("Stroker.engine.profileOf(dev('tcode'))")
            assert q["lo"] < q["hi"] <= 100 and q["speed"] == 100 and q["acc"] == 5 and q["travel"] == 120 and b.js("Stroker.engine.options.stroker.tempo") == 77, q
            # the port of the last time is taken without asking, but only if a machine has answered there
            n = b.run("""const E = Stroker.engine, out = [fake.tcode.chosen]; fake.tcode.known = true;
                         for (const mute of [false, true, false, false]) { fake.tcode.mute = mute; await E.add(await Stroker.connect.usb()); out.push(fake.tcode.chosen); await E.remove(dev('tcode')); await sleep(50); }
                         return out""")
            assert [x - n[0] for x in n] == [0, 1, 1, 2, 2], n
            # only for one scene
            a.run("Object.assign(Stroker.engine.scene.own, {offset: -120, lo: 10, hi: 90, speed: 80, source: 'stroker'}); await Stroker.engine.keepOwn()")
            c = ask("query($i: ID!) { findScene(id: $i) { custom_fields } }", {"i": sid})["findScene"]["custom_fields"]
            assert c == {"stroker": "offset=-120 range=10-90 speed=80 source=stroker"}, c
            a.go("/scenes/" + sid)
            a.until("Stroker.engine.script")
            assert a.js("[Stroker.engine.scene.own.offset, Stroker.engine.scene.own.hi, Stroker.engine.source, Stroker.engine.profile('dildo').speed]") == [-120, 90, "stroker", 44]
            a.run("Stroker.engine.scene.own = {}; await Stroker.engine.keepOwn()")
            assert ask("query($i: ID!) { findScene(id: $i) { custom_fields } }", {"i": sid})["findScene"]["custom_fields"] == {}
            assert not errors(a, b), errors(a, b)
        print("    two browsers, one set of settings")
    finally:
        settings(before)


def test_page():
    """The interface, by its buttons: panel, player, tab of a scene, page, keys, fullscreen, both languages, desktop and phone."""
    before = settings()
    settings({})
    try:
        with opened("/scenes/" + scene("script"), saves=True) as b:
            b.until("document.querySelector('.stk-vjs')")
            b.js("press('Stroker', '.navbar')")
            b.until("btn('USB')")
            b.js("press('Bluetooth', '.stk-dock')")
            b.until("btn('Get ready')")
            b.shot("panel-idle")
            b.run("press('Get ready'); await till(() => dev('ossm').driver.status === 'ready'); fake.ossm.knob = 100; press('Connect another machine'); await sleep(100); press('USB'); await till(() => dev('tcode') && dev('tcode').driver.status === 'ready')")
            b.run("press('OSSM', '.stk-dock .stk-seg:not(.four)'); await sleep(80); put('Stroke: in', 35); put('Stroke: out', 70); put('Speed limit', 60); put('Acceleration', 50); await sleep(150)")
            assert b.js("(p => [p.lo, p.hi, p.speed, p.acc])(Stroker.engine.profile('dildo'))") == [35, 70, 60, 50]
            b.run("press('OSR2+', '.stk-dock .stk-seg:not(.four)'); await sleep(80); put('Stroke: out', 80); await sleep(100)")
            assert b.js("[Stroker.engine.profile('sleeve').hi, Stroker.engine.profile('dildo').hi]") == [80, 70]
            if not b.fox:                                                  # with the real mouse: both handles, and the panel by its title
                r = b.js("(r => [r.left, r.top, r.width, r.height])(document.querySelector('.stk-dock .stk-two').getBoundingClientRect())")
                at = lambda x: (r[0] + 10 + (r[2] - 20) * x, r[1] + r[3] / 2)
                b.drag(at(.80), at(.60)), b.drag(at(.05), at(.30))
                q = b.js("(p => [p.lo, p.hi])(Stroker.engine.profile('sleeve'))")
                near(q[0], 30, 2, "lower handle"), near(q[1], 60, 2, "upper handle")
                b.drag((r[0] + 60, 82), (300, 200))
                assert b.js("document.querySelector('.stk-dock').getBoundingClientRect().left") < 400, "the panel can be moved"
            b.run("press('Start'); await play(2); await sleep(1500)")
            assert b.js("Stroker.engine.any")
            b.js("[...document.querySelectorAll('.nav-tabs a')].filter(a => a.textContent === 'Stroker')[0].click()")
            b.until("document.querySelector('.stk-tab .stk-l2') && document.querySelector('.stk-tab canvas')")
            b.run("await sleep(500)")
            b.shot("scene-tab")
            t = b.js("document.querySelector('.stk-tab').innerText")
            assert "105 strokes" in t and "too fast for your limits" in t, t
            b.run("const p = document.querySelector('.stk-plot'), r = p.getBoundingClientRect(); p.dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + 9})); await sleep(700)")
            near(b.js("vid().currentTime()"), 45.6, 1.2, "a click into the chart jumps there")

            # keys: x, b, t, and they do nothing while somebody types
            b.js("document.activeElement.blur()")
            v = b.js("Stroker.engine.profile('dildo').speed")
            b.key("t", "t"), b.key("t", "t"), b.key("T", "T", True)
            assert b.js("Stroker.engine.profile('dildo').speed") == v + 5
            b.key("x", "x")
            assert not b.js("Stroker.engine.run")
            b.key("x", "x"), b.run("await sleep(300)"), b.key("b", "b")
            assert b.js("Stroker.engine.run && !!Stroker.engine.ease")
            b.key("b", "b")
            b.js("(document.querySelector('.stk-tab select')).focus()")
            b.key("x", "x")
            assert b.js("Stroker.engine.run"), "typing is no command"
            b.js("document.activeElement.blur()")

            # fullscreen: the panel comes along, and leaving it by Esc stops everything
            # (browsers without a window allow no fullscreen, so the test says that it is there)
            b.run("""window.full = null; Object.defineProperty(document, 'fullscreenElement', {configurable: true, get: () => full});
                     window.toFull = on => { full = on ? vid().el() : null; vid().el().classList.toggle('vjs-fullscreen', on); document.dispatchEvent(new Event('fullscreenchange')); }; toFull(true); await sleep(200)""")
            assert b.js("vid().el().contains(document.querySelector('.stk-dock'))")
            c = b.js("getComputedStyle(btn('Stop', '.stk-dock')).backgroundColor + ' ' + getComputedStyle(document.querySelector('.stk-dock')).fontSize")
            assert c == "rgb(194, 48, 48) 14px", c
            b.js("vid().userActive(true)")
            b.shot("fullscreen")
            b.js("window.dispatchEvent(new KeyboardEvent('keydown', {key: 'f'})), toFull(false)")
            assert b.js("Stroker.engine.run"), "leaving fullscreen by a key or a button is no stop"
            b.run("toFull(true); await sleep(800); toFull(false); await sleep(200)")
            assert not b.js("Stroker.engine.run") and b.js("document.querySelector('.stk-float').parentNode === document.body"), "leaving it by Esc is one"
            b.run("press('Close. It goes on running.'); await sleep(100); Stroker.engine.do('source', 'stroker'); Stroker.engine.do('start'); await sleep(400)")
            assert b.js("!document.querySelector('.stk-dock') && !!btn('Stop', '.stk-pill')"), "closed, but the stop button stays"
            b.shot("pill")
            b.js("press('Stop', '.stk-pill')")
            assert not b.js("Stroker.engine.run")

            # an own script, only opened
            b.run("""const f = document.querySelector('.stk-tab input[type=file]'), d = new DataTransfer(); d.items.add(new File([JSON.stringify({actions: [{at: 0, pos: 0}, {at: 1000, pos: 100}, {at: 2000, pos: 0}]})], 'mine.funscript'));
                     f.files = d.files; f.dispatchEvent(new Event('change', {bubbles: true})); await till(() => Stroker.engine.script.name === 'mine.funscript')""")
            assert not b.js("btn('Keep it next to the video')"), "this video has a script already"
            b.run("""const f = document.querySelector('.stk-tab input[type=file]'), d = new DataTransfer(); d.items.add(new File(['hello'], 'x.funscript')); f.files = d.files; f.dispatchEvent(new Event('change', {bubbles: true})); await till(() => /not a funscript/.test(document.querySelector('.stk-tab').innerText))""")

            # the page
            b.run("press('Stroker', '.navbar'); await sleep(200); press('All settings'); await till(() => document.querySelector('.stk-page'))")
            assert b.js("location.pathname").endswith("/stroker") and not b.js("!!document.querySelector('.stk-dock')")
            b.run("press('Machines'); await sleep(200); press('Milker · OSSM'); await sleep(100); press('Copy'); await sleep(200); put('Name', 'Mine'); await sleep(150)")
            assert b.js("Stroker.engine.profiles.filter(p => p.name === 'Mine' && p.milker && p.kind === 'ossm').length") == 1
            b.run("press('go out'); await sleep(100)")
            assert "slip off" in b.js("document.querySelector('.stk-page').innerText")
            b.run("press('Delete this profile'); await sleep(100); press('Programs'); await sleep(150); press('Edging'); await sleep(100); press('Copy'); await sleep(150); put('Step', 'First'); press('Add a step'); await sleep(1300)")
            g = json.loads(settings()["programs"])
            assert len(g) == 1 and g[0]["steps"][0]["n"] == "First" and len(g[0]["steps"]) == 15, g
            b.shot("programs")
            b.run("press('Delete this program'); await sleep(900)")
            assert json.loads(settings()["programs"]) == [] and "Mine" not in settings()["profiles"]
            for lang in ("en", "de"):
                for w, h, phone in ((1400, 1000, False), (390, 844, True)):
                    b.size(w, h, phone)
                    for i in range(5):
                        b.run("Stroker.german = %s; document.querySelectorAll('.stk-page .nav-link')[%d].click(); Stroker.engine.changed(); await sleep(170)" % (json.dumps(lang == "de"), i))
                        wide = b.js("document.documentElement.scrollWidth")
                        assert wide <= w, "page %d is %d wide on a screen of %d" % (i, wide, w)
                        b.shot("%s-%s-%d" % (lang, "phone" if phone else "desktop", i))
            assert not errors(b), errors(b)
        print("    every button, both languages, both sizes")
        for kind in ("edge", "opera", "chrome", "firefox"):                 # without the setting: the way to it is shown
            if any(map(os.path.exists, EXE[kind])):
                with Browser(kind, trusted=False) as b:
                    b.early(HELP)
                    b.go("/stroker?tab=setup")
                    s, t = b.js("Stroker.support()"), b.js("document.querySelector('.stk-page').innerText")
                    assert s["browser"] == kind and not (s["secure"] or s["serial"] or s["bluetooth"]), s
                    assert ("dom.securecontext.allowlist" in t and "dom.webserial.gated" in t and NAME in t) if kind == "firefox" else (kind + "://flags/#unsafely-treat" in t and b.root in t), t
                with Browser(kind) as b:
                    b.early(HELP)
                    b.go("/stroker?tab=setup")
                    s = b.js("Stroker.support()")
                    print("    %-8s with the setting: USB %s, Bluetooth %s" % (kind, s["serial"], s["bluetooth"]))
                    assert s["secure"] and s["serial"] and s["bluetooth"] == (kind != "firefox"), s
    finally:
        settings(before)


class Radio:
    """Bluetooth devices below the real Web Bluetooth of Chrome (the DevTools domain BluetoothEmulation, on the target of the browser itself)."""
    def __init__(self, b, name, service, chars, answer):
        import threading, websocket
        self.b, self.answer, self.ids, self.n, self.on, self.lock = b, answer, {}, 0, True, threading.Lock()
        self.name, self.service, self.chars, self.at = name, service, chars, "0A:0A:0A:0A:0A:0A"
        self.ws = websocket.create_connection(json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % b.port))["webSocketDebuggerUrl"], timeout=0.2)
        self.cmd("enable", state="powered-on", leSupported=True)
        self.cmd("simulatePreconnectedPeripheral", address=self.at, name=name, manufacturerData=[], knownServiceUuids=[service])
        self.trouble = []
        threading.Thread(target=self.loop, daemon=True).start()

    def cmd(self, method, wait=True, **params):
        import websocket
        self.n += 1
        n = self.n
        self.ws.send(json.dumps({"id": n, "method": "BluetoothEmulation." + method, "params": params}))
        while wait:
            try:
                m = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            if m.get("id") == n:
                assert "error" not in m, (method, m)
                return m["result"]
            self.late = getattr(self, "late", []) + [m]

    def loop(self):
        import websocket
        while self.on:
            try:
                m = self.late.pop(0) if getattr(self, "late", None) else json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            except Exception:
                return
            try:
                self.event(m.get("method", "").split(".")[-1], m.get("params", {}))
            except Exception as x:
                self.trouble.append(repr(x))

    def event(self, kind, q):
        if kind == "gattOperationReceived":
            if q["type"] == "discovery" and not self.ids:
                s = self.cmd("addService", address=self.at, serviceUuid=self.service)["serviceId"]
                for uuid, props in self.chars.items():
                    c = self.cmd("addCharacteristic", serviceId=s, characteristicUuid=uuid, properties={k: True for k in props})["characteristicId"]
                    self.ids[c] = uuid
                    if "notify" in props:
                        self.cmd("addDescriptor", characteristicId=c, descriptorUuid="00002902-0000-1000-8000-00805f9b34fb")
            self.cmd("simulateGATTOperationResponse", address=self.at, type=q["type"], code=0)
        elif kind == "characteristicOperationReceived":
            data = self.answer(self.ids[q["characteristicId"]], q["type"], base64.b64decode(q.get("data") or ""), q.get("writeType"))
            if q.get("writeType") != "write-without-response":
                self.cmd("simulateCharacteristicOperationResponse", characteristicId=q["characteristicId"], type=q["type"], code=0, **({"data": base64.b64encode(data).decode()} if data is not None else {}))

    def choose(self, do):
        """Presses something that opens the browser's list of devices, and takes the first one there."""
        self.b.cmd("DeviceAccess.enable")
        self.b.seen.clear()
        self.b.js("window.chosen = null, (%s).then(d => chosen = d, e => chosen = String(e)), true" % do)
        for _ in range(100):
            q = next((m["params"] for m in self.b.seen if m["method"] == "DeviceAccess.deviceRequestPrompted" and m["params"]["devices"]), None)
            if q:
                break
            self.b.run("await sleep(50)")
        assert q, "no list of devices"
        self.b.cmd("DeviceAccess.selectPrompt", id=q["id"], deviceId=q["devices"][0]["id"])
        self.b.until("window.chosen")
        assert not self.b.js("typeof chosen === 'string' && chosen"), self.b.js("chosen")
        return [d["name"] for d in q["devices"]]


def test_ports():
    """The real Web Bluetooth and Web Serial instead of the ones from stroker_fakes.js: Chrome and Firefox can put a device below them."""
    if any(map(os.path.exists, EXE["chrome"])):
        o = {"state": "menu.idle", "speed": 0, "stroke": 50, "sensation": 50, "depth": 50, "buffer": 100, "pattern": 0, "position": -60.0, "sessionId": ""}
        heard, u = [], lambda n: "522b443a-4f53-534d-%s-420badbabe69" % n

        def ossm(uuid, kind, data, how):
            if kind == "write":
                text = data.decode()
                heard.append((text, how))
                w = text.split(":")
                if text == "go:streaming":
                    o["state"] = "streaming.idle"
                elif w[0] == "set":
                    o[w[1]] = int(w[2])
            elif kind == "read":
                return json.dumps(o).encode()
        with Browser("chrome") as b:
            b.early(HELP)
            # there is no way to send a notification from below. A read is the same event for the page, so the test reads instead
            b.early("""const C = BluetoothRemoteGATTCharacteristic.prototype, start = C.startNotifications; C.startNotifications = async function () { await start.call(this); setInterval(() => window.quiet || this.readValue().catch(e => (window.clash = window.clash || []).push(String(e))), 60); return this; };""")
            b.go("/images")
            r = Radio(b, "OSSM", u("0001"), {u("1000"): ["read", "write", "writeWithoutResponse"], u("1010"): ["read", "write"], u("2000"): ["read", "notify"]}, ossm)
            names = r.choose("Stroker.connect.ossm()")
            b.run("Stroker.engine.save = function () {}; await Stroker.engine.add(chosen); Stroker.engine.do('ready', 'ossm'); await till(() => dev('ossm').driver.status === 'ready')")
            b.run("set('ossm', {speed: 50, range: [20, 80], soft: 0}); Stroker.engine.do('source', 'stroker'); Stroker.engine.do('start'); await sleep(3500); Stroker.engine.do('stop'); await sleep(400)")
            text = [t for t, _ in heard]
            print("    Chrome shows %s and gets: %s ..." % (names, " ".join(text[:9])))
            print("    %d commands, all without waiting for an answer except the knob: %s" % (len(text), sorted(set(h for _, h in heard if h))))
            assert text[:2] == ["true", "go:streaming"] and heard[0][1] == "write-with-response" and set(h for _, h in heard[1:]) == {"write-without-response"}, heard[:6]
            assert "set:speed:50" in text and len([t for t in text if t.startswith("stream:")]) >= 3 and text[-1] == "set:speed:0", text
            r.cmd2 = b.run("window.quiet = true; await Stroker.engine.remove(dev('ossm')); await sleep(300); return Stroker.engine.devices.length")
            assert r.cmd2 == 0 and not r.trouble and not errors(b), (r.trouble, errors(b), b.js("window.clash"))
            r.on = False
        lines = []
        with Browser("chrome") as b:
            b.early(HELP)
            b.go("/images")
            r = Radio(b, "TCODE-ESP32", "ff1b451d-3070-4276-9c81-5dc5ea1043bc", {"c5f1543e-338d-47a0-8525-01e3c621359d": ["read", "write", "writeWithoutResponse", "notify"]}, lambda uuid, kind, data, how: lines.append(data.decode()) if kind == "write" else b"")
            names = r.choose("Stroker.connect.radio()")
            b.run("Stroker.engine.save = function () {}; await Stroker.engine.add(chosen); Stroker.engine.do('source', 'stroker'); Stroker.engine.do('start'); await sleep(3000); Stroker.engine.do('stop'); await sleep(300)")
            print("    Chrome shows %s, %d lines in 3 s, the longest has %d characters: %s" % (names, len(lines), max(map(len, lines)), lines[-3].strip()))
            assert len(lines) > 30 and all(x.endswith("\n") for x in lines) and "DSTOP\n" in lines[-2:] and not r.trouble and not errors(b), (lines[-3:], r.trouble)
            r.on = False
    if any(map(os.path.exists, EXE["firefox"])):
        with Browser("firefox") as b:                         # only the first of its two settings: it refuses at once, and the panel must say why
            b.early(HELP)
            b.go("/images")
            b.run("Stroker.show(true); await sleep(200); press('USB', '.stk-dock'); await till(() => document.querySelector('.stk-dock .stk-say.bad'), 3000)")
            assert "second setting" in b.js("document.querySelector('.stk-dock .stk-say.bad').textContent")
            b.run("press('Show me', '.stk-dock'); await till(() => location.search === '?tab=setup')")
        with Browser("firefox", more={"dom.webserial.testing.enabled": True, "dom.webserial.gated": False}) as b:
            b.early(HELP)
            b.go("/images")
            b.run("Stroker.engine.save = function () {}; await navigator.serial.resetToDefaultMockDevices(); navigator.serial.autoselectPorts = true; await sleep(300)")
            r = []
            for _ in range(2):
                r += b.run("""const E = Stroker.engine, d = await Stroker.connect.usb(), out = []; await E.add(d); E.do('source', 'stroker'); E.do('start'); await sleep(2000);
                              out.push([d.status, d.note, E.any]); E.do('stop'); await E.remove(E.devices[0]); out.push(d.status); return out""")
            print("    Firefox opens the port, writes, closes it and opens it again")
            assert r[0][0] == "ready" and "right port" in r[0][1] and r[0][2] and r[1] == "closed" and r[2] == r[0], r      # its test device speaks no TCode, and that is what the page says
            assert not errors(b), errors(b)


def test_remote():
    """Another browser as remote control: directly, and through Stash's log where that is not possible."""
    before = settings()
    host = next(k for k in ("opera", "edge", "chrome") if any(map(os.path.exists, EXE[k])))
    guest = "firefox" if any(map(os.path.exists, EXE["firefox"])) else host
    try:
        with opened("/images", host) as h, opened("/stroker?tab=phone", guest, size=(390, 844)) as g:
            h.run("await machines('ossm', 'tcode'); plain(); Stroker.engine.do('source', 'stroker'); opt({'stroker.tempo': 50}); Stroker.remote.serve(true)")
            for way in ("direct", "slow"):
                if way == "slow":
                    g.js("(Stroker.remote.leave(), window.RTCPeerConnection = undefined, true)")
                    g.run("press('Phone'); await sleep(100)")
                g.until("btn('Control', '.stk-page .stk-card')", 12)
                g.run("press('Control', '.stk-page .stk-card'); await till(() => Stroker.remote.view && Stroker.remote.view.state(), 9000)")
                g.until("Stroker.remote.link === '%s'" % way, 9)
                g.until("btn('Start')", 4)
                g.shot("remote-" + way)

                def took(do, happened):
                    t0 = time.time()
                    g.js(do)
                    h.until(happened, 6)
                    return 1000 * (time.time() - t0)
                t = [took("press('Start')", "Stroker.engine.run"), took("put('Tempo', %d)" % (70 if way == "direct" else 80), "Stroker.engine.options.stroker.tempo === %d" % (70 if way == "direct" else 80)),
                     took("put('Stroke: out', 66)" if way == "direct" else "put('Stroke: out', 60)", "Stroker.engine.profileOf(dev('ossm')).hi === %d" % (66 if way == "direct" else 60))]
                g.until("Stroker.remote.view.state().moving && btn('Pause')", 5)
                t.append(took("press('Stop')", "!Stroker.engine.run"))
                print("    %s to %s, %-6s start %.0f ms, tempo %.0f ms, range %.0f ms, stop %.0f ms" % (guest, host, way + ":", *t))
                assert max(t) < (400 if way == "direct" else 2600) and max(t[0], t[3]) < 500             # start and stop never wait for the log
                # a command comes on several ways, but counts only once: the last one wins, not the late copy of the one before
                g.run("await till(() => btn('Start'), 4000); press('Start'); await till(() => btn('Pause'), 4000); press('Stop'); await till(() => btn('Start'), 4000); press('Start')")
                h.until("Stroker.engine.run", 3)
                h.run("await sleep(2200)")
                assert h.js("Stroker.engine.run")
                g.js("press('Stop')")
                h.until("!Stroker.engine.run", 3)
            h.run("await sleep(1600)")
            assert not [j for j in ask("{ jobQueue { status } }")["jobQueue"] or [] if j["status"] in ("READY", "RUNNING")]      # nothing stays in Stash's list of tasks
            # nobody can send commands without the word from the settings, which one has to be logged in for
            h.run("Stroker.engine.do('stop')")
            word = settings()["word"]
            for w in ("", "wrong:", "undefined:", word + ":"):
                for i, q in enumerate(("query($h: String) { findSceneByHash(input: {checksum: $h}) { id } }", "mutation($h: String) { runPluginTask(plugin_id: \"stroker\", description: $h, args_map: {op: \"say\", m: \"\"}) }")):
                    x = base64.urlsafe_b64encode(json.dumps({"i": w + str(i), "f": h.js("Object.keys(Stroker.remote.peers).join() || 'x'"), "k": "gone" if w == word + ":" else "do", "d": {"n": "start"}}).encode()).decode().rstrip("=")
                    ask(q, {"h": "stk1:" + w + x})
            h.run("await sleep(1300)")
            assert not h.js("Stroker.engine.run") and len(word) == 12
            # the phone is gone
            h.run("Stroker.engine.do('option', {key: 'remoteStop', value: true}); Stroker.engine.do('start')")
            g.js("(clearInterval(0), Stroker.remote.leave = function () {}, true)")
            g.go("/images")
            h.until("!Stroker.engine.run", 20)
            assert "phone is gone" in h.js("Stroker.engine.note")
            assert not errors(h, g), errors(h, g)
    finally:
        settings(before)


def make(folder):
    """The videos: one with a script, one with scripts for three axes, music with a beat, noise, an upright one."""
    os.makedirs(folder, exist_ok=True)
    beat = "0.8*sin(2*PI*(55+60*exp(-30*mod(%s,%s)))*mod(%s,%s))*exp(-9*mod(%s,%s))"
    music = "%s*lt(t,40)+%s*gte(t,40)+0.08*sin(2*PI*440*t)+0.05*(random(0)-0.5)" % (beat % (("t", "0.5") * 3), beat % (("t-40", "0.625") * 3))
    for name, picture, sound in (("script", "testsrc2=s=640x360:r=30:d=90", "sine=220:d=90"), ("axes", "testsrc2=s=640x360:r=30:d=40", None), ("music", "color=c=navy:s=640x360:r=25:d=70", "aevalsrc='%s':d=70:s=44100" % music),
                                 ("noise", "color=c=maroon:s=640x360:r=25:d=40", "anoisesrc=d=40:c=pink:a=0.3"), ("upright", "testsrc=s=360x640:r=30:d=40", "sine=330:d=40")):
        subprocess.check_call(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", picture] + (["-f", "lavfi", "-i", sound, "-c:a", "aac"] if sound else []) + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", os.path.join(folder, name + ".mp4")])

    def save(name, points):
        json.dump({"version": "1.0", "inverted": False, "range": 100, "actions": [{"at": int(t), "pos": int(p)} for t, p in points]}, open(os.path.join(folder, name + ".funscript"), "w"))
    t, a = 1000, []
    for seconds, step, lo, hi in ((15, 500, 0, 100), (10, 250, 20, 80), (8, 120, 0, 100), (6, 0, 0, 0), (12, 900, 0, 100), (10, 333, 40, 60), (12, 400, 10, 90)):
        end = t + 1000 * seconds
        for i in range(10 ** 6 if step else 0):
            if t >= end:
                break
            a.append((t, hi if i % 2 else lo))
            t += step
        t = max(t, end) if not step else t
    save("script", a)
    save("axes", [(500 * i, 100 * (i % 2)) for i in range(2, 70)])
    save("axes.roll", [(1000 * i, 20 + 60 * (i % 2)) for i in range(1, 35)])
    save("axes.twist", [(1500 * i, 100 * (i % 2)) for i in range(1, 24)])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        sys.exit(print(__doc__))
    if sys.argv[1] == "make":
        sys.exit(make(sys.argv[2]))
    URL = sys.argv[1].rstrip("/")
    for name in sys.argv[2:] or ("settings", "script", "stroker", "limits", "beat", "sound", "session", "safety", "ports", "page", "remote"):
        t0 = time.time()
        print(name, flush=True)
        globals()["test_" + name]()
        print("  ok, %.0f s" % (time.time() - t0), flush=True)
