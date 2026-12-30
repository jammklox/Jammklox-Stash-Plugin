"""Live test of the Aspect Ratio Filter: a real Stash, a real browser, and the answers compared with Stash's own and with a second calculation here.

    python tests/test_aspect_ratio_filter.py http://localhost:9977 [rules] [orders | orders=images orders=scenes] [others] [page]

Needs a throwaway Stash (see docs/stash-plugin-lessons-learned.md) with pictures and scenes of many sizes and this plugin, Edge or Chrome
(BROWSER=path if it is not found) and the Python package websocket-client. It only reads, except "page", which saves and deletes one filter
and changes the rating of one picture and back. Without an address there is nothing to test, and it says so.
"""
import json, os, random, shutil, subprocess, sys, tempfile, time, urllib.request
from fractions import Fraction

FIELD = "Aspect ratio"
KINDS = {"images": ("FindImages", "findImages", "image_filter", "ImageFilterType", "image_ids", "megapixels filesize"),
         "scenes": ("FindScenes", "findScenes", "scene_filter", "SceneFilterType", "scene_ids", "filesize duration")}
SORTS = {"images": "created_at date file_count file_mod_time filesize id o_counter path performer_age performer_count random_12345678 rating resolution tag_count title updated_at",
         "scenes": "bitrate created_at code date production_date file_count filesize duration file_mod_time framerate id interactive interactive_speed last_o_at last_played_at "
                   "o_counter organized performer_count play_count play_duration resume_time path perceptual_similarity random_99912345678 rating resolution studio tag_count title updated_at performer_age"}


class Browser:
    def __init__(self):
        exe = os.environ.get("BROWSER") or next((p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", shutil.which("microsoft-edge"), shutil.which("chromium"),
                                                             shutil.which("google-chrome")) if p and os.path.exists(p)), None)
        if not exe:
            sys.exit("No browser found, set BROWSER.")
        import websocket
        self.dir, port = tempfile.mkdtemp(prefix="arf-"), random.randint(20000, 40000)
        self.p = subprocess.Popen([exe, "--headless=new", "--remote-debugging-port=%d" % port, "--remote-allow-origins=*", "--user-data-dir=" + self.dir, "--no-first-run", "--disable-gpu", "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(80):
            try:
                tab = next(x for x in json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % port)) if x["type"] == "page")
                break
            except Exception:
                time.sleep(0.25)
        self.ws, self.n, self.errors = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=100), 0, []
        for m in ("Page.enable", "Runtime.enable"):
            self.cmd(m)
        self.cmd("Emulation.setDeviceMetricsOverride", width=1400, height=1300, deviceScaleFactor=1, mobile=False)

    def cmd(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("method") == "Runtime.exceptionThrown":
                self.errors.append(m["params"]["exceptionDetails"].get("exception", {}).get("description", "")[:300])
            if m.get("id") == self.n:
                return m.get("result", {})

    def js(self, code):
        r = self.cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "?")[:500])
        return r["result"].get("value")

    def until(self, code, t=8):
        end = time.time() + t
        while time.time() < end:
            try:
                if self.js("!!(%s)" % code):
                    return
            except RuntimeError:
                pass
            time.sleep(0.05)
        raise AssertionError("did not happen: " + code)

    def close(self):
        if os.name == "nt":
            subprocess.call(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            self.p.kill()
        self.p.wait()
        time.sleep(0.3)
        shutil.rmtree(self.dir, ignore_errors=True)


def ask(q, v=None):
    r = urllib.request.Request(URL + "/graphql", json.dumps({"query": q, "variables": v or {}}).encode(), {"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(r, timeout=100))
    assert not d.get("errors"), d["errors"]
    return d["data"]


def through(b, kind, flt, find, fields=None):
    """A list as the page asks for it, so it goes through the plugin."""
    op, name, arg, typ, ids, sums = KINDS[kind]
    fields = fields or "count %s { id }" % kind
    q = "query %s($filter: FindFilterType, $%s: %s, $%s: [Int!]) { %s(filter: $filter, %s: $%s, %s: $%s) { %s } }" % (op, arg, typ, ids, name, arg, arg, ids, ids, fields)
    body = json.dumps({"operationName": op + ("Metadata" if kind not in fields else ""), "variables": {"filter": find, arg: flt}, "query": q})
    d = b.js("fetch('/graphql', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: %s}).then(r => r.json())" % json.dumps(body))
    return d["data"][name] if not d.get("errors") else d["errors"][0]["message"]


def own(kind, flt, find, fields=None):
    op, name, arg, typ, ids, sums = KINDS[kind]
    return ask("query($f: FindFilterType, $o: %s) { %s(filter: $f, %s: $o) { %s } }" % (typ, name, arg, fields or "count %s { id }" % kind), {"f": find, "o": flt})[name]


def cond(*texts, mod="INCLUDES"):
    return {"field": FIELD, "modifier": mod, "value": list(texts)}


def fits(text, w, h):
    """The same rules once more, with exact fractions."""
    both, text = text.endswith(" ⇄"), text.replace(" ⇄", "")
    mode, eq, dev = "exact", False, 0
    for word in ("wider", "narrower"):
        if text.startswith(word + " than "):
            mode, text = word, text[len(word) + 6:]
        elif text.endswith(" or " + word):
            mode, eq, text = word, True, text[:-len(word) - 4]
    if "±" in text:
        mode, (text, dev) = "dev", text.rstrip("%").split(" ±")
    text = text.replace(" exact", "")
    a, z = (Fraction(x) for x in text.split(":"))
    r = a / z
    if both:
        w, h = (max(w, h), min(w, h)) if r >= 1 else (min(w, h), max(w, h))
    names = [r] + {"21:9": [Fraction(64, 27), Fraction(43, 18)], "9:21": [Fraction(27, 64), Fraction(18, 43)]}.get(text, [])
    is_, q, d = any(abs(w - h * n) <= Fraction(1, 2) or abs(h - w / n) <= Fraction(1, 2) for n in names), Fraction(w, h), 1 + Fraction(dev) / 100
    return {"exact": is_, "dev": is_ or r / d <= q <= r * d, "wider": eq if is_ else q > r, "narrower": eq if is_ else q < r}[mode]


def sizes(kind):
    """id -> size, by way of Stash's own API"""
    r, n, inner = {}, 1, "visual_files { ... on ImageFile { width height } ... on VideoFile { width height } }" if kind == "images" else "files { width height }"
    while True:
        x = own(kind, {}, {"per_page": 5000, "page": n, "sort": "id"}, "%s { id %s }" % (kind, inner))[kind]
        r.update({i["id"]: tuple((i.get("visual_files") or i.get("files"))[0][k] for k in ("width", "height")) for i in x})
        n += 1
        if len(x) < 5000:
            return r


RULES = ["16:9 exact", "9:16 exact", "21:9 exact", "9:21 exact", "4:3 exact", "3:2 ±1%", "3:2 ±3%", "2:3 ±12%", "1:1 ±5%", "2.39:1 ±2%", "wider than 16:9", "16:9 or wider", "narrower than 9:16", "9:16 or narrower",
         "16:9 exact ⇄", "9:16 ±3% ⇄", "wider than 2:1 ⇄", "narrower than 5:4 ⇄", "9:16 or narrower ⇄", "1.41:1 ±2% ⇄"]


def test_rules(b):
    """What is found is what a second calculation finds."""
    for kind in KINDS:
        known = sizes(kind) if SMALL else None
        dims = {}
        for w, h in (known.values() if SMALL else []):
            dims[w, h] = dims.get((w, h), 0) + 1
        if not SMALL:
            t = "image" if kind == "images" else "video"
            j = "images_files j on j.image_id = t.id" if kind == "images" else "scenes_files j on j.scene_id = t.id"
            dims = {(w, h): n for w, h, n in ask('mutation { querySQL(sql: "select width, height, count(*) from %s t join %s and j.\\"primary\\" = 1 join %s_files f on f.file_id = j.file_id group by 1, 2") { rows } }' % (kind, j, t))["querySQL"]["rows"]}
        def check(conds, want):
            got = through(b, kind, {"custom_fields": conds}, {"per_page": -1 if SMALL else 0, "sort": "id"})
            assert not isinstance(got, str), got
            n = sum(c for (w, h), c in dims.items() if want(w, h))
            assert got["count"] == n, (kind, conds, got["count"], n)
            if SMALL:
                assert [x["id"] for x in got[kind]] == sorted((i for i, s in known.items() if want(*s)), key=int), (kind, conds)
            return n
        found = [check([cond(t)], lambda w, h: fits(t, w, h)) for t in RULES]
        assert sum(1 for n in found if n) > len(RULES) / 3, "the library has too few different sizes for a test"
        check([cond("16:9 ±3%", "1:1 exact")], lambda w, h: fits("16:9 ±3%", w, h) or fits("1:1 exact", w, h))
        check([cond("wider than 4:3"), cond("narrower than 16:9")], lambda w, h: fits("wider than 4:3", w, h) and fits("narrower than 16:9", w, h))
        check([cond("16:9 ±3%", "4:3 ±3%", mod="EXCLUDES")], lambda w, h: not fits("16:9 ±3%", w, h) and not fits("4:3 ±3%", w, h))
        print("  %s: %d rules, %s" % (kind, len(RULES) + 3, dict(zip(RULES, found))))
    for bad, word in (("banana", "cannot read"), ("0:9", "cannot read"), ("16:9'); drop table images; --", "cannot read")):
        r = through(b, "images", {"custom_fields": [cond(bad)]}, {"per_page": 5})
        assert isinstance(r, str) and word in r, r
    r = through(b, "images", {"custom_fields": [cond("16:9 exact", mod="IS_NULL")]}, {"per_page": 5})
    assert isinstance(r, str), r


def test_orders(b, kinds="images,scenes"):
    """Every order that Stash offers, in both directions: with a rule that everything matches, the list is Stash's own list."""
    everything, off = {"custom_fields": [cond("1:50 or wider")]}, []
    for kind in kinds.split(","):
        n = own(kind, {}, {"per_page": 1}, "count")["count"]
        for sort in SORTS[kind].split():
            for direction in ("ASC", "DESC"):
                for page in (1, max(1, min(n // 50, 40))):
                    find = {"sort": sort, "direction": direction, "per_page": 50, "page": page, "q": ""}
                    t = time.time()
                    a, z = through(b, kind, everything, find), own(kind, {}, find)
                    if time.time() - t > 4:
                        print("  %s by %s took %.1f s" % (kind, sort, time.time() - t), flush=True)
                    assert not isinstance(a, str), (sort, a)
                    assert a["count"] == z["count"] == n, (kind, sort, a["count"], z["count"])
                    if [x["id"] for x in a[kind]] != [x["id"] for x in z[kind]]:
                        off.append((kind, sort, direction, page, sum(x != y for x, y in zip(a[kind], z[kind]))))
        s, t = through(b, kind, everything, {}, KINDS[kind][5] if kind == "images" else None), own(kind, {}, {}, KINDS[kind][5])
        if kind == "images":
            assert all(abs(s[k] - t[k]) <= t[k] * (0.02 if SMALL else 1e-3) + 1 for k in t), (s, t)       # Stash adds up every file of a picture, we only what is shown
    print("  different from Stash:", off or "nothing")
    # Stash itself mixes items with equal names (its comparison never says "equal"), so only these may differ
    assert all(x[1] in ("title", "code") for x in off), off


def test_others(b):
    """Together with other conditions, a search text, and for the other sections of the sidebar."""
    known = sizes("images") if SMALL else None
    def every(flt, find):                              # in pages, because -1 takes Stash half a minute for a whole library
        r, n = [], 1
        while len(r) == 10000 * (n - 1):
            r += [x["id"] for x in own("images", flt, dict(find, per_page=10000, page=n, sort="id"), "images { id }")["images"]]
            n += 1
        return r
    some = [("orientation", {"orientation": {"value": ["LANDSCAPE"]}}, {}), ("resolution", {"resolution": {"value": "FULL_HD", "modifier": "LESS_THAN"}}, {}), ("search", {}, {"q": "1920" if SMALL else "IMG_77"}),
            ("path", {"path": {"value": "0" if SMALL else '"Set 17"', "modifier": "INCLUDES"}}, {})]
    if not SMALL:
        some = some[2:] + [("performer", {"performers": {"modifier": "INCLUDES", "value": ["1003"]}}, {}), ("tag", {"tags": {"modifier": "INCLUDES", "value": ["1190"]}}, {}),
                           ("not organized (most of them)", {"organized": False}, {}), ("rating, with empty ones", {"rating100": {"modifier": "LESS_THAN", "value": 90}}, {})]
    for name, flt, find in some:
        ids = every(flt, find)
        if SMALL:
            want = [i for i in ids if fits("16:9 ±3% ⇄", *known[i])]
        else:
            rows = ask("mutation($a: [Any]) { querySQL(sql: \"select j.image_id, f.width, f.height from images_files j join image_files f on f.file_id = j.file_id where j.image_id in (select value from json_each(?))\", args: $a) { rows } }", {"a": [json.dumps([int(i) for i in ids])]})["querySQL"]["rows"]
            size = {str(r[0]): r[1:] for r in rows}
            want = [i for i in ids if fits("16:9 ±3% ⇄", *size[i])]
        t = time.time()
        got = through(b, "images", dict(flt, custom_fields=[cond("16:9 ±3% ⇄")]), {"per_page": 3000, "page": 2 if len(want) > 5000 else 1, "sort": "id", "q": find.get("q")})
        assert not isinstance(got, str), got
        assert want and [x["id"] for x in got["images"]] == (want[3000:6000] if len(want) > 5000 else want[:3000]) and got["count"] == len(want), (name, len(want), got["count"])
        print("  with %s: %d of %d, %.1f s" % (name, len(want), len(ids), time.time() - t), flush=True)
    # a real custom field next to ours still counts, and nothing at all is not "everything"
    got = through(b, "images", {"custom_fields": [cond("16:9 ±3%"), {"field": "nobody has this", "modifier": "NOT_NULL"}]}, {"per_page": 5})
    assert got == dict(got, count=0, images=[]), got
    # "which performers have such pictures?" must not come back empty
    q = 'query FindPerformersForSelect($f: PerformerFilterType) { findPerformers(performer_filter: $f, filter: {per_page: 5}) { count } }'
    ours, none = ({"images_filter": {"custom_fields": [cond("16:9 ±3%")]}}, {"image_count": {"value": 0, "modifier": "GREATER_THAN"}})
    n = b.js("fetch('/graphql', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: %s}).then(r => r.json())" % json.dumps(json.dumps({"operationName": "FindPerformersForSelect", "variables": {"f": ours}, "query": q})))
    assert n["data"]["findPerformers"]["count"] == ask(q, {"f": none})["findPerformers"]["count"], n


def open_list(b, path):
    b.cmd("Page.navigate", url=URL + path)
    b.until("document.querySelector('.arf-section')")
    time.sleep(0.8)
    b.js("(function () { var c = [].slice.call(document.querySelectorAll('.modal button')).pop(); if (c) c.click(); })()")
    time.sleep(0.6)
    if b.js("!!document.querySelector('.sidebar-pane.hide-sidebar')"):
        b.js("document.querySelector('.sidebar-toggle-button').click()")
        time.sleep(0.5)
    if not b.js("!!document.querySelector('.arf')"):
        b.js("document.querySelector('.arf-section button').click()")
    b.until("(document.querySelector('.arf-quick small') || {innerText: ''}).innerText.trim()")


def test_page(b):
    """The section itself: clicks, dragging, keys, labels, "back", a saved filter, the scene page."""
    press = lambda sel, t: b.js("[].find.call(document.querySelectorAll(%s), x => (x.querySelector('b') || x).innerText.trim() === %s).click()" % (json.dumps(sel), json.dumps(t)))
    label = lambda: b.js("(document.querySelector('.filter-tags') || {innerText: ''}).innerText.trim()")
    shown = lambda t: b.until("(document.querySelector('.filter-tags') || {innerText: ''}).innerText.includes(%s)" % json.dumps(t))
    total = lambda: int(b.js("(/ of ([\\d,]+)/.exec(document.querySelector('.item-list-container, .main').innerText) || [0, '0'])[1].replace(/,/g, '')"))
    def list_has(n):
        end = time.time() + 8
        while total() != n:
            assert time.time() < end, (label(), total(), n, b.js("document.querySelector('.main').innerText.slice(-300)"), b.errors)
            time.sleep(0.05)
    chips = lambda: b.js("[].map.call(document.querySelectorAll('.arf-c button:first-child'), x => x.innerText)")
    for path in ("/images", "/scenes"):
        open_list(b, path)
        # the numbers on the buttons are the numbers of the list
        for mode in ("Exact", "± %", "Wider"):
            press(".arf-any button", mode)
            for n in ("16:9", "21:9", "4:3"):
                press(".arf-quick button", n)
                shown({"Exact": n + " exact", "Wider": "wider than " + n}.get(mode, n + " ±3%"))
                want = int(b.js("[].find.call(document.querySelectorAll('.arf-quick button'), x => x.querySelector('b').innerText === '%s').title" % n).split("\n")[1].split(" ")[0].replace(",", ""))
                list_has(want)
        shown("wider than 4:3")
        press(".arf-any button", "Portrait")
        shown("narrower than 3:4")
        press(".arf-any button", "Both")
        shown("wider than 4:3 ⇄")
        press(".arf-any button", "Landscape")
        # a range out of two
        press(".arf-plus", "+ Ratio")
        press(".arf-any button", "Narrower")
        press(".arf-quick button", "16:9")
        shown("narrower than 16:9")
        assert chips() == ["> 4:3", "< 16:9"], chips()
        press(".arf-any button", "All")
        list_has(through(b, path[1:], {"custom_fields": [cond("wider than 4:3"), cond("narrower than 16:9")]}, {"per_page": 1})["count"])
        b.js("document.querySelector('.arf-c .x').click()")
        b.until("document.querySelectorAll('.arf-c').length === 1")
        press(".arf-any button", "Hide")
        shown("excludes")
    # reload, "back", the label's x
    here = b.js("location.href")
    open_list(b, here[len(URL):])
    assert chips() == ["< 16:9"] and "excludes" in label(), (chips(), label())
    b.js("document.querySelector('.filter-tags button').click()")
    b.until("!document.querySelector('.arf-c')")
    b.js("history.back()")
    b.until("document.querySelector('.arf-c')")
    # dragging: the corner goes to 45 degrees = square; keys; typing
    open_list(b, "/images")
    b.js("document.querySelector('.arf-fan').scrollIntoView({block: 'center'})")
    time.sleep(0.4)
    x, y, k = b.js("(function () { var r = document.querySelector('.arf-fan').getBoundingClientRect(); return [r.x, r.y, r.width / 196]; })()")
    mouse = lambda t, px, py: b.cmd("Input.dispatchMouseEvent", type=t, x=x + px * k, y=y + py * k, button="left", buttons=0 if t == "mouseReleased" else 1, clickCount=1)
    mouse("mousePressed", 120, 150); mouse("mouseMoved", 115, 100); mouse("mouseMoved", 106, 90); mouse("mouseReleased", 106, 90)
    b.until("(document.querySelector('.arf-c') || {innerText: ''}).innerText.startsWith('1:1')")
    shown("1:1 ±3%")
    b.js("document.querySelector('.arf-fan').focus()")
    page = b.js("location.href.includes('p=')")
    b.cmd("Input.dispatchKeyEvent", type="keyDown", key="ArrowRight", code="ArrowRight", windowsVirtualKeyCode=39)
    shown("5:4 ±3%")
    assert b.js("location.href.includes('p=')") == page
    b.js("document.querySelector('.arf-own input').focus(); document.querySelector('.arf-own input').select()")
    b.cmd("Input.insertText", text="1920x804")
    b.cmd("Input.dispatchKeyEvent", type="keyDown", key="Enter", code="Enter", windowsVirtualKeyCode=13)
    shown("160:67 ±3%")
    # a saved filter keeps it, and a rating given on the page shows up at once in a list by rating
    ask("mutation($i: SaveFilterInput!) { saveFilter(input: $i) { id } }", {"i": {"mode": "IMAGES", "name": "arf-test", "find_filter": {"sort": "path", "per_page": 40}, "object_filter": {"custom_fields": [cond("4:3 ±3%")]}}})
    f = next(x for x in ask("{ findSavedFilters { id name object_filter } }")["findSavedFilters"] if x["name"] == "arf-test")
    try:
        assert f["object_filter"]["custom_fields"][0]["value"] == ["4:3 ±3%"], f
        first = through(b, "images", {"custom_fields": [cond("4:3 ±3%")], "rating100": {"modifier": "IS_NULL", "value": 0}}, {"per_page": 1, "sort": "id"})
        i = first["images"][0]["id"]
        rate = lambda v: b.js("fetch('/graphql', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: %s}).then(r => r.json())" % json.dumps(json.dumps(
            {"operationName": "ImageUpdate", "variables": {"i": {"id": i, "rating100": v}}, "query": "mutation ImageUpdate($i: ImageUpdateInput!) { imageUpdate(input: $i) { id } }"})))
        rate(60)
        try:
            assert through(b, "images", {"custom_fields": [cond("4:3 ±3%")], "rating100": {"modifier": "IS_NULL", "value": 0}}, {"per_page": 1, "sort": "id"})["count"] == first["count"] - 1
        finally:
            rate(None)
    finally:
        ask("mutation($i: DestroyFilterInput!) { destroySavedFilter(input: $i) }", {"i": {"id": f["id"]}})
    assert not b.errors, b.errors


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        sys.exit(print(__doc__))
    URL = sys.argv[1].rstrip("/")
    SMALL = ask("{ findImages(filter: {per_page: 1}) { count } }")["findImages"]["count"] < 5000
    b = Browser()
    try:
        b.cmd("Page.navigate", url=URL + "/images")
        b.until("window.fetch.aspectRatio && document.querySelector('.main')", 15)
        for name in sys.argv[2:] or ("rules", "orders", "others", "page"):
            t = time.time()
            print(name)
            globals()["test_" + name.split("=")[0]](b, *name.split("=")[1:])
            print("  ok, %.1f s" % (time.time() - t))
    finally:
        b.close()
