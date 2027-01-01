/* Remote Control - the page for the phone. It shows what the TV says is on (see screen.js), sends commands there, and looks things up in
 * Stash by itself (data.js). view() makes the whole page from the state, R.paint() changes what differs. */
(function () {
  "use strict";
  var R = window.StashRemote, L = R.link, D = R.data, T = R.T, h = R.h, I = R.icon, app = document.getElementById("app");
  var tvs = {}, tv = R.keep("tv") || { id: "", name: "" }, st = null, at = 0, heard = 0, stk = null, since = Date.now(), choose = false;
  var V = { tab: R.keep("tab") || "now", sheet: null, seek: null, vol: null, toast: null, aim: null, pad: R.keep("pad") || "touch", shelf: {} };
  var F = V.find = { kind: "scenes", q: "", sort: {}, dirs: [], l: null, n: 0, page: 1, busy: false, mark: 0 };

  // ------------------------------------------------------------ the TV
  L.on.tv = function (d, from) {
    tvs[from] = { name: d.name, shell: d.shell, at: Date.now() };
    if (from === tv.id) { if (tv.name !== d.name) { tv.name = d.name; R.keep("tv", tv); } if (!alive()) join(from); }
    else if (!alive() && !choose) pick();
    draw();
  };
  L.on.gone = function (d, from) { delete tvs[from]; if (from === tv.id) { st = null; heard = 0; since = Date.now(); } draw(); };
  L.on.st = function (d, from) {
    if (from !== tv.id) return;
    var now = Date.now(), old = st, a, b;
    heard = now;
    if (d.kind === "wait" && st && !d.gate) { if (!V.gap) V.gap = now; if (now - V.gap < 3000) return; } else V.gap = 0;          // a page is loading there
    st = d; at = now;
    a = old && old.play && old.play.scene; b = d.play && d.play.scene;
    if (b && a !== b) { D.scene(b, true); V.shelf = {}; V.seek = null; }
    if (V.vol !== null && d.play && !V.volHeld) V.vol = null;
    D.safe(d.safe);
    draw();
  };
  L.on.stk = function (d, from) { if (from === tv.id) { stk = d; if (V.engine) try { V.engine.changed(); } catch (e) { V.engine = null; } } };
  function alive() { return !!st && Date.now() - heard < 15000; }
  function pick() {
    var ids = Object.keys(tvs), same = ids.filter(function (x) { return tvs[x].name === tv.name; });
    if (tvs[tv.id]) join(tv.id); else if (same.length) join(same[0]); else if (!tv.name && ids.length === 1 && Date.now() - since > 900) join(ids[0]);       // another one than last time only if somebody says so
  }
  function join(id) {
    if (tv.id && tv.id !== id && tvs[tv.id]) L.send("off", null, tv.id);
    tv = { id: id, name: tvs[id].name }; R.keep("tv", tv); choose = false; heard = 0; st = null;
    here(true); draw();
  }
  function here(now) { if (tv.id) L.send("on", { name: R.device(), stk: !!(V.sheet && V.sheet.id === "stroker"), now: now }, tv.id, "on"); }
  setInterval(function () {
    if (document.hidden) return;
    if (alive()) { if (Date.now() - (V.here || 0) > 8000) { V.here = Date.now(); here(); } }
    if (alive() && !(V.sheet && V.sheet.id === "tv")) return;
    Object.keys(tvs).forEach(function (x) { if (Date.now() - tvs[x].at > 6000) delete tvs[x]; });      // whoever is there answers every time
    L.send("hi", null, "", "hi"); if (!alive()) pick(); draw();
  }, 1500);
  function awake() { if (document.hidden) return; since = Date.now(); L.wake(); V.here = Date.now(); if (tv.id) here(true); L.send("hi", null, "", "hi"); }
  ["visibilitychange", "online"].forEach(function (t) { (t === "online" ? window : document).addEventListener(t, awake); });
  window.addEventListener("pageshow", function (e) { if (e.persisted) awake(); });
  window.addEventListener("pagehide", function () { if (tv.id) L.last("off"); });

  function buzz(n) { if (navigator.vibrate && R.keep("still") !== true) try { navigator.vibrate(n || 9); } catch (e) { /* not allowed */ } }
  function cmd(n, v, one) { if (!tv.id) return; buzz(); L.send("do", { n: n, v: v === undefined ? null : v }, tv.id, one || ""); }
  function playPause() { var p = st.play; p.t = clock(); at = Date.now(); p.on = !p.on; cmd("toggle"); draw(); }
  function clock() { var p = st && st.play; return p ? R.clamp(p.t + (p.on && !p.wait ? (Date.now() - at) / 1000 * (p.rate || 1) : 0), 0, p.d || 1e9) : 0; }

  // ------------------------------------------------------------ layers: the back button of the phone closes the topmost
  var layers = [];
  history.replaceState({ rmt: 0 }, "");
  function enter(close) { layers.push(close); history.pushState({ rmt: layers.length }, ""); }
  function leave() { if (layers.length) history.back(); }
  window.addEventListener("popstate", function (e) { var n = (e.state && e.state.rmt) || 0; while (layers.length > n) layers.pop()(); draw(); });
  function sheet(id, o) { V.sheet = Object.assign({ id: id }, o); enter(function () { V.sheet = null; V.engine = null; }); draw(); }
  function swap(id, o) { V.sheet = Object.assign({ id: id }, o); draw(); }
  function toast(text, act, bad) { V.toast = { text: text, act: act, bad: bad }; clearTimeout(V.toastAt); V.toastAt = setTimeout(function () { V.toast = null; draw(); }, act ? 6000 : 2600); draw(); }
  function fail(e) { toast(e.message || String(e), null, true); }
  function tab(id) { if (V.tab !== id) { V.tab = id; R.keep("tab", id); } if (id === "browse") V.web = true; if (id === "find" && !F.l) search(); draw(); }

  // ------------------------------------------------------------ playing something
  /* What ran before can be brought back with one tap: nobody should lose a video to a slip of the thumb. */
  function play(id, o) {
    var p = st && st.play, l = (st && st.line) || {}, was = p && p.scene && !p.none && clock() > 5 && p.scene !== String(id) ? { id: p.scene, t: Math.floor(clock()), ids: (l.ids || []).slice((l.i || 0) + 1).filter(function (x) { return !/^m/.test(x); }), how: st.kind === "tv" ? "tv" : "page" } : null;
    cmd("open", Object.assign({ id: String(id) }, o));
    toast(T("Plays on the TV", "Läuft auf dem Fernseher"), was && [T("Bring back", "Zurückholen"), function () { cmd("open", was); V.toast = null; }]);
  }
  function add(id, next) { cmd("add", { ids: [String(id)], next: !!next }); toast(next ? T("Plays next", "Kommt als Nächstes") : T("Added at the end", "Ans Ende gestellt")); }
  function mix(shelf) {                                     // a whole shelf at once
    var o = D.shelves[shelf].o();
    D.list("scenes", Object.assign({ ids: true, per: 60 }, o)).then(function (r) { var l = r.l.map(function (x) { return x.id; }); if (!l.length) return toast(T("There is nothing", "Da gibt es nichts")); play(l[0], { ids: l.slice(1), how: "page" }); }).catch(fail);
  }
  window.StashRemotePhone = { take: function (what, id, t) { if (what === "open") play(id, t ? { t: t } : undefined); else add(id, what === "next"); } };

  // ------------------------------------------------------------ pieces
  function b(icon, label, f, cls) { return h("button", { type: "button", cls: "b " + (cls || ""), title: label, "aria-label": label, onclick: f }, I(icon)); }
  function chip(icon, text, f, on, key) { return h("button", { type: "button", cls: "chip" + (on ? " on" : ""), onclick: f, key: key, "aria-pressed": on === undefined ? undefined : String(!!on) }, icon && I(icon), h("span", { cls: "cut", text: text })); }
  function opt(icon, text, f, on, sub, cls) { return h("button", { type: "button", cls: "opt" + (on ? " on" : "") + (cls ? " " + cls : ""), onclick: f }, icon && I(icon), h("span", null, text, sub && h("small", { text: sub })), on === true && I("check")); }
  function flip(text, on, f, sub) { return h("button", { type: "button", role: "switch", "aria-checked": String(!!on), cls: "opt" + (on ? " on" : ""), style: { color: "inherit" }, onclick: function () { f(!on); draw(); } }, h("span", null, text, sub && h("small", { text: sub })), h("i", { cls: "sw" })); }
  function img(src, alt) { return h("img", { src: src, alt: alt || "", loading: "lazy", decoding: "async" }); }
  function by(s) { return [s.studio && s.studio.name].concat((s.performers || []).map(function (p) { return p.name; })).filter(Boolean).join(" · "); }
  function thumb(s, cls) { var d = D.length(s); return h("span", { cls: "th " + (cls || "") }, s.paths && s.paths.screenshot && img(s.paths.screenshot), d > 0 && h("em", { text: R.time(d) }), s.resume_time > 5 && d > 0 && h("i", { style: { width: Math.min(100, s.resume_time / d * 100) + "%" } })); }
  function sceneRow(s, o) {
    o = o || {};
    return h("div", { cls: "row" + (o.on ? " on" : ""), key: (o.pre || "s") + s.id },
      h("button", { type: "button", cls: "hit", onclick: o.tap || function () { play(s.id); } }, thumb(s), h("span", { cls: "txt" }, h("b", { cls: "two", text: D.title(s) }), h("small", { cls: "cut", text: o.sub || by(s) || " " }))),
      o.end || [b("next", T("Play next", "Als Nächstes"), function () { add(s.id, true); }), b("more", T("More", "Mehr"), function () { sheet("scene", { s: s }); })]);
  }
  /* A bar one can pull: f(place from 0 to 1, whether the finger is up) */
  function pull(f) {
    function where(e) { var r = e.currentTarget.getBoundingClientRect(); return R.clamp((e.clientX - r.left) / r.width, 0, 1); }
    function end(e) { if (!e.currentTarget._pull) return; e.currentTarget._pull = false; f(e.type === "pointerup" ? where(e) : null, true); }
    return {
      onpointerdown: function (e) { e.currentTarget._pull = true; try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* a test finger */ } buzz(); f(where(e), false); },
      onpointermove: function (e) { if (e.currentTarget._pull) f(where(e), false); }, onpointerup: end, onpointercancel: end
    };
  }
  /* The picture as a place for the thumb. o: key, cls, kids, tap(), twice(side), left(), right(), up(), down(), scrub(dx, width, up) */
  var G = null;
  function stage(o) {
    function free(el, ms) { setTimeout(function () { var i = el.querySelector(".in"); el._held = false; el.classList.remove("held"); el.removeAttribute("data-way"); if (i) i.style.transform = ""; draw(); }, ms || 0); }
    return h("div", {
      cls: "stage " + (o.cls || ""), key: "stage" + o.key,
      onpointerdown: function (e) {
        if (G) return;
        G = { id: e.pointerId, x: e.clientX, y: e.clientY, t: Date.now(), el: e.currentTarget, m: 0, way: "", axis: "" };
        try { G.el.setPointerCapture(e.pointerId); } catch (x) { /* a test finger */ }
        G.el._held = true; G.el.classList.add("held");
      },
      onpointermove: function (e) {
        var g = G, dx, dy, i, side;
        if (!g || g.id !== e.pointerId) return;
        dx = e.clientX - g.x; dy = e.clientY - g.y;
        if (!g.axis && Math.hypot(dx, dy) > 10) { g.axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y"; if (g.axis === "x" && o.scrub) g.el._held = false; }
        if (!g.axis) return;
        if (g.axis === "x" && o.scrub) return o.scrub(dx, g.el.clientWidth, false);
        side = g.axis === "x"; g.m = side ? dx : dy; g.way = side ? (dx > 0 ? "right" : "left") : dy > 0 ? "down" : "up";
        i = g.el.querySelector(".in"); if (!o[g.way]) g.m *= 0.2;
        i.style.transform = side ? "translateX(" + g.m + "px)" + (o.turn ? " rotate(" + g.m / 28 + "deg)" : "") : "translateY(" + g.m + "px)";
        if (o[g.way] && Math.abs(g.m) > 50) g.el.setAttribute("data-way", g.way); else g.el.removeAttribute("data-way");
      },
      onpointerup: function (e) {
        var g = G, fast, i, r, two;
        if (!g || g.id !== e.pointerId) return;
        G = null;
        if (g.axis === "x" && o.scrub) { o.scrub(e.clientX - g.x, g.el.clientWidth, true); return free(g.el); }
        if (!g.axis) {
          free(g.el);
          if (Date.now() - g.t > 600) return;
          r = g.el.getBoundingClientRect(); two = e.clientX - r.left < r.width * 0.36 ? -1 : e.clientX - r.left > r.width * 0.64 ? 1 : 0;
          if (o.twice && two && V.tapped && V.tapped.side === two && Date.now() - V.tapped.at < 320) { clearTimeout(V.tapped.wait); V.tapped.at = Date.now(); return o.twice(two); }
          if (o.twice && two) V.tapped = { side: two, at: Date.now(), wait: setTimeout(function () { if (o.tap) o.tap(); }, 300) }; else if (o.tap) o.tap(R.clamp((e.clientX - r.left) / r.width, 0, 0.999));
          return;
        }
        fast = Math.abs(g.m) / Math.max(1, Date.now() - g.t) > 0.45;
        if (!o[g.way] || (Math.abs(g.m) < 80 && !(fast && Math.abs(g.m) > 24))) return free(g.el);
        i = g.el.querySelector(".in"); g.el.classList.remove("held"); g.el.setAttribute("data-way", g.way);
        i.style.transform = { right: "translateX(110%)", left: "translateX(-110%)", up: "translateY(-110%)", down: "translateY(110%)" }[g.way];
        o[g.way](); free(g.el, o.stay || 260);
      },
      onpointercancel: function (e) { var g = G; if (g && g.id === e.pointerId) { G = null; if (g.axis === "x" && o.scrub) o.scrub(0, 1, true, true); free(g.el); } }
    }, h("div", { cls: "in" }, o.kids), o.over);
  }

  // ------------------------------------------------------------ Now: the video
  function rating(r, set) {
    var c = ((R.config || {}).ui || {}).ratingSystemOptions || {}, i, l = [], v = (r || 0) / 20;
    if (c.type === "decimal") return h("button", { type: "button", cls: "dec", onclick: function () { sheet("rate", { v: r || 0, set: set }); } }, I("star"), h("span", { cls: "num", text: r ? (r / 10).toFixed(1) : T("Rate", "Bewerten") }));
    for (i = 1; i <= 5; i++) (function (n) {
      l.push(h("button", { type: "button", "aria-label": n + T(" stars", " Sterne"), cls: v >= n ? "on" : "", onclick: function () { buzz(); set(r === n * 20 ? null : n * 20); } }, I("star")));
    })(i);
    return h("div", { cls: "stars" }, l, v % 1 ? h("small", { cls: "num", style: { alignSelf: "center", marginLeft: "4px" }, text: v.toFixed(1) }) : null);
  }
  function change(id, what, done) {                         // here at once, then in Stash, then on the TV
    var s = D.scenes[id];
    if (s) Object.assign(s, what); draw();
    D.set(id, what).then(function () { cmd("fresh", { scene: id }); if (done) done(); }).catch(function (e) { D.scene(id, true); fail(e); });
  }
  function oh(id, less) { D.oh(id, less).then(function (n) { if (D.scenes[id]) D.scenes[id].o_counter = n; cmd("fresh", { scene: id }); if (!less) toast(T("Counted: ", "Gezählt: ") + n, [T("Undo", "Rückgängig"), function () { V.toast = null; oh(id, true); }]); else draw(); }).catch(fail); }
  function marks(s) { return (s.scene_markers || []).slice().sort(function (a, c) { return a.seconds - c.seconds; }); }

  function seekbar(p, s) {
    var d = p.d || D.length(s) || 0, t = V.seek === null ? clock() : V.seek;
    return h("div", null,
      h("div", Object.assign({ cls: "seek" + (V.seek !== null ? " held" : ""), key: "time", role: "slider", tabindex: 0, "aria-label": T("Time", "Zeit"), "aria-valuenow": Math.round(t), "aria-valuemax": Math.round(d), style: { "--p": (d ? t / d * 100 : 0) + "%" } }, pull(function (x, up) {
        if (x !== null) { V.seek = x * d; if (up) { cmd("seek", V.seek, "seek"); p.t = V.seek; at = Date.now(); } }
        if (up) V.seek = null;
        draw();
      })), h("div", { cls: "rail" }, h("div", { cls: "fill" }), p.ab && d ? h("div", { cls: "part", style: { left: p.ab[0] / d * 100 + "%", right: 100 - (p.ab[1] || d) / d * 100 + "%" } }) : null),
      d ? marks(s).slice(0, 80).map(function (m) { return h("span", { cls: "mk", style: { left: m.seconds / d * 100 + "%" } }); }) : null, h("div", { cls: "knob" })),
      h("div", { cls: "times num" }, h("span", { id: "t", text: R.time(t) }), h("span", { text: d ? R.time(d) : "" })));
  }
  function volume(p) {
    var v = V.vol === null ? (p.mute ? 0 : p.vol) : V.vol;
    return h("div", { cls: "vol" }, b(p.mute || !v ? "mute" : "loud", p.mute ? T("Sound on", "Ton an") : T("Sound off", "Ton aus"), function () { cmd("mute", !p.mute); }),
      h("div", Object.assign({ cls: "seek" + (V.volHeld ? " held" : ""), key: "vol", role: "slider", tabindex: 0, "aria-label": T("Volume", "Lautstärke"), "aria-valuenow": Math.round(v), "aria-valuemax": 100, style: { "--p": v + "%" } }, pull(function (x, up) {
        if (x !== null) { x = Math.round(x * 100); if (x !== V.vol || up) L.send("do", { n: "vol", v: x }, tv.id, "vol"); V.vol = x; }
        V.volHeld = !up; if (up) setTimeout(function () { if (!V.volHeld) { V.vol = null; draw(); } }, 1200);
        draw();
      })), h("div", { cls: "rail" }, h("div", { cls: "fill" })), h("div", { cls: "knob" })), h("output", { cls: "num", text: Math.round(v) }));
  }
  function jump(icon, label, by) { return h("button", { type: "button", cls: "b ten", title: label, "aria-label": label, onclick: function () { cmd("skip", by); } }, I(icon), h("span", { text: "10" })); }
  function aim(p, s) {                                      // where the finger is pulling to
    if (V.seek === null) return null;
    var f = D.frame(s, V.seek, 150);
    return h("div", { cls: "aim" }, f && h("div", { style: f }), h("span", { cls: "num", text: R.time(V.seek) }));
  }
  function videoView() {
    var p = st.play, s = D.scene(p.scene) || { id: "", files: [] }, l = st.line || { ids: [], i: 0 }, isTV = st.kind === "tv", next = isTV || l.i + 1 < l.ids.length || l.more, id = p.scene, from, m = p.marker && D.slim["m" + p.marker + ":" + p.scene];
    if (p.marker) D.need(["m" + p.marker + ":" + p.scene]);
    return [
      p.quiet && h("div", { cls: "note" }, I("mute"), h("span", { text: T("The browser on the TV wants one click there before it allows sound.", "Der Browser am Fernseher will dort einmal einen Klick, bevor er Ton erlaubt.") })),
      stage({
        key: "v", cls: isTV ? "tall" : "", tap: playPause,
        twice: function (side) { cmd("skip", 10 * side); }, up: next && function () { cmd("next"); }, down: function () { cmd("prev"); },
        scrub: function (dx, w, up, off) {
          var d = p.d || 0, go = R.clamp(d / 4, 20, 300);
          if (!d) return;
          if (V.seek === null) { from = clock(); V.from = from; }
          V.seek = R.clamp(V.from + dx / w * go, 0, d);
          if (up) { if (!off) { cmd("seek", V.seek, "seek"); p.t = V.seek; at = Date.now(); } V.seek = null; }
          draw();
        },
        kids: [s.paths && s.paths.screenshot && h("img", { src: s.paths.screenshot, alt: "" })],
        over: [!p.on && V.seek === null && h("div", { cls: "sym" }, I(p.wait || p.none ? "clock" : "pause")), aim(p, s), h("div", { cls: "tag up", text: T("Next", "Weiter") }), h("div", { cls: "tag down", text: T("Back", "Zurück") }), isTV && l.n ? h("div", { cls: "count num", text: l.at + 1 + " / " + l.n }) : null]
      }),
      s.id && h("h1", { cls: "title two", text: m ? D.title(m) + " · " + D.title(s) : p.other ? st.title : D.title(s) }),
      s.id && h("div", { cls: "by" }, s.studio && [h("button", { type: "button", onclick: function () { inside("studios", s.studio); } }, s.studio.name), (s.performers || []).length ? " · " : ""], (s.performers || []).map(function (x, i) { return [i ? ", " : "", h("button", { type: "button", onclick: function () { inside("performers", x); } }, x.name)]; })),
      s.id && s.organized !== undefined && h("div", { cls: "rate" }, rating(s.rating100, function (v) { change(id, { rating100: v }); }),
        h("button", { type: "button", cls: "oh" + (s.o_counter ? " on" : ""), title: "O", "aria-label": T("Count an O", "Ein O zählen"), onclick: function () { oh(id); } }, I("drop"), h("span", { cls: "num", text: s.o_counter || 0 })),
        h("button", { type: "button", cls: "oh" + (s.organized ? " done" : ""), title: T("Organized", "Geordnet"), "aria-label": T("Organized", "Geordnet"), "aria-pressed": String(!!s.organized), onclick: function () { change(id, { organized: !s.organized }); } }, I("check")),
        b("more", T("More", "Mehr"), function () { sheet("scene", { s: s, now: true }); })),
      p.none ? h("p", { cls: "hint", text: T("There is no player on this page yet.", "Auf dieser Seite ist noch kein Player.") }) : seekbar(p, s),
      h("div", { cls: "keys" }, b("prev", T("Previous", "Voriges"), function () { cmd("prev"); }), jump("back", T("10 seconds back", "10 Sekunden zurück"), -10),
        b(p.on ? "pause" : "play", p.on ? T("Pause", "Pause") : T("Play", "Abspielen"), playPause, "play"),
        jump("fwd", T("10 seconds on", "10 Sekunden vor"), 10), h("button", { type: "button", cls: "b", title: T("Next", "Nächstes"), "aria-label": T("Next", "Nächstes"), disabled: !next, onclick: function () { cmd("next"); } }, I("next"))),
      volume(p),
      h("div", { cls: "chips" },
        chip("speed", p.rate + "×", function () { sheet("speed"); }, p.rate !== 1), chip("loop", T("Repeat", "Wiederholen"), function () { cmd("loop", !p.loop); }, p.loop),
        !p.other && !isTV && chip("swap", p.ab ? p.ab[2] ? R.time(p.ab[0]) + "–" + R.time(p.ab[1]) : T("until here", "bis hier") : T("Loop from here", "Schleife ab hier"), function () { cmd("ab", p.ab ? p.ab[2] ? "off" : "b" : "a"); }, !!p.ab),
        p.cc && chip("cc", T("Subtitles", "Untertitel"), function () { sheet("cc"); }, p.cc.some(function (x) { return x.on; })), p.src && chip("film", T("Quality", "Qualität"), function () { sheet("src"); }),
        st.kind === "video" && chip(p.small ? "full" : "small", p.small ? T("Fill the screen", "Bild füllen") : T("Show the page", "Seite zeigen"), function () { cmd("fill", !!p.small); }),
        isTV && [chip("type", "Info", function () { cmd("act", "toggle-scene-info"); }), chip("full", "Zoom", function () { cmd("act", "cycle-zoom"); }), chip("swap", T("Turn", "Drehen"), function () { cmd("act", "toggle-viewport-rotation"); }), chip("list", T("Overview", "Übersicht"), function () { cmd("act", "feed-overview"); })]),
      s.id && !p.other && s.scene_markers && [h("div", { cls: "h" }, h("span", { text: T("Markers", "Marker") }), h("button", { type: "button", onclick: function () { sheet("mark", { from: Math.floor(clock()), to: null, q: "", l: null }); } }, T("Marker here", "Marker hier"))),
        marks(s).length ? h("div", { cls: "chips wrap" }, marks(s).map(function (x) { return chip(x.end_seconds ? "loop" : "mark", R.time(x.seconds) + "  " + D.title(x), function () { if (x.end_seconds) sheet("part", { m: x }); else cmd("seek", x.seconds); }, undefined, "m" + x.id); })) : h("p", { cls: "hint", text: T("None yet.", "Noch keine.") }),
        h("div", { cls: "h" }, h("span", { text: "Tags" }), h("button", { type: "button", onclick: function () { sheet("tags", { id: "tags", scene: id, q: "", l: null }); } }, T("Change", "Ändern"))),
        h("div", { cls: "chips wrap" }, (s.tags || []).map(function (x) { return chip(null, x.name, function () { inside("tags", x); }, undefined, "t" + x.id); }))]
    ];
  }

  // ------------------------------------------------------------ Now: pictures, pages of plugins, nothing
  function imagesView() {
    var i = st.img, x = V.img;
    if (i.id && (!x || x.id !== i.id)) { V.img = x = { id: i.id }; D.image(i.id).then(function (d) { if (V.img && V.img.id === i.id) { V.img = d; draw(); } }).catch(function () { }); }
    x = x || {};
    function set(v) { x.rating100 = v; draw(); D.setImage(x.id, { rating100: v }).then(function () { cmd("fresh", { image: x.id }); }).catch(fail); }
    return [
      stage({ key: "i", cls: "tall pics", tap: function () { cmd("slides"); }, left: function () { cmd("next"); }, right: function () { cmd("prev"); }, up: function () { cmd("next"); }, down: function () { cmd("prev"); }, kids: x.paths && [h("img", { src: x.paths.thumbnail || x.paths.image, alt: "" })],
        over: [h("div", { cls: "count num", text: i.i + " / " + i.n }), !i.run && h("div", { cls: "sym" }, I("pause"))] }),
      h("div", { cls: "rate" }, rating(x.rating100, set), h("button", { type: "button", cls: "oh" + (x.o_counter ? " on" : ""), "aria-label": T("Count an O", "Ein O zählen"), onclick: function () { D.ohImage(x.id).then(function (n) { x.o_counter = n; draw(); cmd("fresh", { image: x.id }); }).catch(fail); } }, I("drop"), h("span", { cls: "num", text: x.o_counter || 0 }))),
      h("div", { cls: "keys" }, b("prev", T("Previous", "Voriges"), function () { cmd("prev"); }), b(i.run ? "pause" : "play", T("Slideshow", "Diashow"), function () { cmd("slides", !i.run); }, "play"), b("next", T("Next", "Nächstes"), function () { cmd("next"); })),
      h("div", { cls: "h" }, h("span", { text: T("Seconds per picture", "Sekunden pro Bild") })),
      h("div", { cls: "chips" }, [3, 5, 8, 12, 20, 30, 60].map(function (n) { return chip(null, String(n), function () { cmd("every", n); }, i.every === n); })),
      h("div", { cls: "line" }, h("button", { type: "button", cls: "big", onclick: function () { cmd("back"); } }, I("x"), T("Close the pictures", "Bilder schließen")))
    ];
  }
  /* Pictures from the TV carry the address the TV uses. The phone may know the server under another name. */
  function mine(u) {
    try { var a = new URL(u, location.href); if (a.protocol === "data:" || a.protocol === "blob:") return u; if (st.host && a.hostname === st.host) a.hostname = location.hostname; return a.href; } catch (e) { return u; }
  }
  var broken = {};
  function pic(x) { return h("img", { src: mine(broken[x.pic] && x.or || x.pic), alt: "", draggable: "false", onerror: function () { if (x.or && !broken[x.pic]) { broken[x.pic] = 1; draw(); } } }); }
  function press(x) { if (x.sure) return sheet("sure", { x: x }); cmd("card", { do: x.do, v: x.v }); }
  function cardView(c) {
    var w = c.swipe || {}, pics = (c.pics || (c.pic ? [c.pic] : [])).map(function (x) { return x.pic ? x : { pic: x }; }), ways = {}, p = c.video && st.play;
    Object.keys(w).forEach(function (k) { ways[k] = function () { cmd("card", { do: w[k].do, v: w[k].v }); }; });
    return [
      h("div", { cls: "h", style: { margin: "4px 0 8px" } }, h("span", { text: c.name }), c.count && h("small", { cls: "num", text: c.count })),
      pics.length > 0 && stage(Object.assign({
        key: "c" + (c.id || c.title), cls: "tall card", turn: true, stay: 700, tap: c.tap && function (x) { press(pics.length > 1 ? { do: c.tap.do, v: Math.floor(x * pics.length) } : c.tap); },
        kids: h("div", { cls: "pair" }, pics.slice(0, 4).map(function (x) { return h("div", { cls: x.tone || "" }, pic(x), x.label && h("span", { cls: "two", text: x.label })); })),
        over: Object.keys(w).map(function (k) { return h("div", { cls: "tag " + k, text: w[k].label }); })
      }, ways)),
      p && h("div", { cls: "inline" }, b(p.on ? "pause" : "play", p.on ? T("Pause", "Pause") : T("Play", "Abspielen"), playPause), seekbar(p, {})),
      c.title && h("h1", { cls: "title", text: c.title }), c.text && h("p", { cls: "by" + (c.title ? "" : " first"), text: c.text }),
      c.note && h("div", { cls: "note", style: { marginTop: "10px" } }, h("span", { text: c.note })),
      c.tiles && h("div", { cls: "pics" }, c.tiles.map(function (x, i) { return h("button", { type: "button", key: "p" + i, disabled: !!x.off, cls: (x.on ? "on " : "") + (x.tone || ""), "aria-label": x.label || String(i + 1), onclick: function () { press(x); } }, pic(x), x.label && h("span", { cls: "two", text: x.label })); })),
      c.list && h("div", { cls: "chips wrap", style: { marginTop: "12px" } }, c.list.map(function (x) { return h("button", { type: "button", key: "l" + x.v, cls: "chip" + (x.on ? " on" : ""), "aria-pressed": String(!!x.on), onclick: function () { if (x.on !== undefined) { x.on = !x.on; draw(); } press(x); } }, x.on ? I("check") : x.on === false && !c.one && I("plus"), h("span", { cls: "cut", text: x.label }), x.note && h("small", { style: x.on ? { color: "inherit" } : {}, text: x.note })); })),
      c.ask && ask(c.ask, function (v) { cmd("card", { do: c.ask.do, v: v }); }, c.ask.live && function (v) { L.send("do", { n: "card", v: { do: c.ask.live, v: v } }, tv.id, "ask"); }),
      (c.rows || []).map(function (r) { return h("div", { cls: "line" }, r.map(cardButton)); }),
      p && volume(p)
    ];
  }
  function cardButton(x) {
    return h("button", { type: "button", key: "r" + x.do + (x.v === undefined ? "" : JSON.stringify(x.v)), disabled: !!x.off, cls: "big " + (x.tone || "") + (x.small ? " small" : ""), title: x.small && x.label, "aria-label": x.small && x.label, onclick: function () { press(x); } }, x.icon && I(x.icon), !x.small && h("span", { cls: "two", text: x.label }));
  }
  /* A field that writes on the TV. x: {label, value, secret, list, number, long, suggest: [..]} */
  function ask(x, done, live) {
    function end(t) { var a = document.activeElement; V.typed = undefined; done(t); if (a && a.className === "field") a.blur(); draw(); }
    var v = V.typed !== undefined && V.typing === x.label ? V.typed : x.value || "", o = { cls: "field", key: "ask" + x.label, value: v, placeholder: x.label, autocomplete: "off", autocapitalize: "off", enterkeyhint: "go",
      oninput: function (e) { V.typing = x.label; V.typed = e.target.value; if (live) live(V.typed); if (x.suggest) draw(); },
      onkeydown: function (e) { if (e.key === "Enter" && !x.long) { e.preventDefault(); end(e.target.value); } }, onblur: function () { var t = V.typed; setTimeout(function () { if (V.typed === t) { V.typed = undefined; draw(); } }, 500); } };
    if (x.secret) return h("p", { cls: "hint", text: T("Please type the password at the TV itself.", "Das Passwort bitte am Fernseher selbst eingeben.") });
    if (x.list) return h("select", { cls: "field", key: "ask" + x.label, value: x.value, onchange: function (e) { (live || done)(e.target.value); } }, x.list.map(function (y) { return h("option", { value: y[0], text: y[1] }); }));
    if (x.number) o.inputmode = "decimal";
    return h("div", { style: { marginTop: "10px" } }, x.long ? h("textarea", o) : h("div", { cls: "line", style: { marginTop: 0 } }, h("input", Object.assign({ type: "text" }, o)), h("button", { type: "button", cls: "b", style: { background: "var(--blue)", color: "#06141e" }, title: "OK", "aria-label": "OK", onclick: function () { end(V.typed !== undefined && V.typing === x.label ? V.typed : x.value || ""); } }, I("check"))),
      x.suggest && x.suggest.length > 0 && h("div", { cls: "chips", style: { margin: "8px -14px 0" } }, x.suggest.map(function (s) { return chip(null, s.label || s, function () { end(s.v === undefined ? s.label || s : s.v); }); })));
  }
  function pages() {                                        // pages worth a button, with what is installed
    var H = R.has || {}, l = [];
    if (H["tag-review"]) l.push(["tag", T("Tag Review: swipe", "Tag Review: wischen"), "/tag-review?tab=swipe"], ["check", T("Tag Review: one by one", "Tag Review: einzeln"), "/tag-review?tab=single"]);
    if (H["beta-safe"]) l.push(["people", "Body Quiz", "/body-quiz"]);
    if (H["image-duplicate-checker"]) l.push(["image", T("Duplicate pictures", "Doppelte Bilder"), "/image-duplicates"]);
    return l;
  }
  function quickView() {
    var H = R.has || {}, l = V.shelf.resume;
    if (!l) { V.shelf.resume = l = []; D.shelf("resume").then(function (x) { V.shelf.resume = x; draw(); }).catch(function () { }); }
    function tile(icon, text, f) { return h("button", { type: "button", cls: "tile", onclick: f }, I(icon), h("span", { text: text })); }
    return [
      st.type && typeBox(),
      h("div", { cls: "h" }, h("span", { text: st.at && !/^\/remote/.test(st.at) ? T("On the TV: ", "Auf dem Fernseher: ") + (st.title || "").replace(/ \| Stash$/, "") : T("What shall it be?", "Was darf es sein?") })),
      h("div", { cls: "tiles" }, H["stash-tv"] && tile("tv", "Stash TV", function () { cmd("tv"); }), tile("mix", T("Anything", "Irgendwas"), function () { mix("luck"); }), tile("clock", T("Not seen yet", "Noch nicht gesehen"), function () { mix("unseen"); }), tile("star", T("Best rated", "Am besten bewertet"), function () { mix("best"); }), tile("plus", T("New", "Neu"), function () { mix("fresh"); }),
        tile("image", T("Slideshow", "Diashow"), function () { cmd("images", { sort: "random_" + Math.floor(Math.random() * 1e8), run: true }); }), pages().map(function (x) { return tile(x[0], x[1], function () { cmd("go", x[2]); }); })),
      l.length > 0 && [h("div", { cls: "h" }, h("span", { text: D.shelves.resume.name() })), shelf(l, true)]
    ];
  }
  function shelf(l, resume) {
    return h("div", { cls: "shelf" }, l.map(function (s) {
      return h("div", { cls: "item", key: "i" + s.id }, h("button", { type: "button", cls: "hit", onclick: function () { play(s.id, resume && s.resume_time > 5 ? { t: Math.floor(s.resume_time) } : undefined); } }, thumb(s), h("b", { cls: "two", text: D.title(s) }), h("small", { cls: "cut", style: { display: "block" }, text: by(s) })), b("plus", T("Play next", "Als Nächstes"), function () { add(s.id, true); }));
    }));
  }
  function lostView() {
    var ids = Object.keys(tvs), ask = ids.length > 1 || ids.length && tv.name;
    return h("div", { cls: "lost" }, h("h1", { text: ask ? T("Which screen?", "Welcher Bildschirm?") : T("No TV found yet", "Noch kein Fernseher gefunden") }),
      ask && tv.name && h("p", { cls: "hint", text: tv.name + T(" does not answer.", " antwortet nicht.") }),
      ask ? ids.map(function (x) { return opt("tv", tvs[x].name, function () { join(x); }); }) : [h("ol", null, h("li", { text: T("Open Stash in the browser of the TV or the computer.", "Öffne Stash im Browser am Fernseher oder Computer.") }), h("li", { text: T("Click the small phone in the menu at the top right.", "Klick oben rechts im Menü auf das kleine Handy.") }), h("li", { text: T("Click Start. This page connects by itself.", "Klick auf Los geht's. Diese Seite verbindet sich von selbst.") })),
        h("p", { cls: "hint", text: T("You can already look around in Find.", "In Suchen kannst du dich schon umsehen.") })],
      L.trouble && h("div", { cls: "note" }, I("x"), h("span", { text: L.trouble })));
  }
  function nowView() {
    if (!alive()) return lostView();
    return [
      st.gate && h("div", { cls: "note" }, I("tv"), h("span", { text: T("On the TV, Start was not clicked yet. Sound and full screen need that click.", "Am Fernseher wurde noch nicht auf Los geht's geklickt. Ton und Vollbild brauchen diesen Klick.") }), h("button", { type: "button", onclick: function () { cmd("begin"); } }, T("Go on without", "Ohne weiter"))),
      st.dark && h("div", { cls: "note" }, I("moon"), h("span", { text: T("The TV is dark.", "Der Fernseher ist dunkel.") }), h("button", { type: "button", onclick: function () { cmd("dark", false); } }, T("Show again", "Wieder zeigen"))),
      st.guide && h("div", { cls: "note" }, I("type"), h("span", { text: T("Stash TV shows its introduction.", "Stash TV zeigt seine Einführung.") }), h("button", { type: "button", onclick: function () { cmd("ok"); } }, T("Close it", "Schließen"))),
      st.hint && h("div", { cls: "note" }, I(st.hint.icon || "type"), h("span", { text: st.hint.hint }), st.hint.do && h("button", { type: "button", onclick: function () { press(st.hint); } }, st.hint.label)),
      st.card ? cardView(st.card) : st.img ? imagesView() : st.play ? videoView() : quickView()
    ];
  }

  // ------------------------------------------------------------ Next
  function nextView() {
    if (!alive()) return lostView();
    var l = st.line, s = st.play && D.scene(st.play.scene), rest, isTV = st.kind === "tv", names;
    if (l) D.need(l.ids);
    rest = l ? l.ids.slice(l.i + 1) : [];
    names = (s && s.id ? ["similar"] : []).concat(["resume", "unseen", "best", "fresh", "old"]);
    return [
      h("div", { cls: "h", style: { marginTop: "6px" } }, h("span", { text: T("Up next", "Als Nächstes") }), rest.length > 1 && !isTV && h("button", { type: "button", onclick: function () { cmd("mix"); } }, T("Shuffle", "Mischen"))),
      l && !isTV && flip(T("Goes on by itself", "Geht von selbst weiter"), l.auto, function (x) { l.auto = x; cmd("auto", x); }),
      h("div", { id: "line" }, rest.slice(0, V.allNext ? 60 : 12).map(function (id, i) {
        var x = D.slim[id], can = !isTV || i < l.mine, sc = x && x.scene ? x.scene : x;
        if (!x) return h("div", { cls: "row", key: "n" + id }, h("span", { cls: "th" }), h("small", { style: { marginLeft: "12px" }, text: "…" }));
        return h("div", { cls: "row", key: "n" + id }, h("button", { type: "button", cls: "hit", onclick: function () { cmd("jump", id); } }, thumb(sc), h("span", { cls: "txt" }, h("b", { cls: "two", text: x.scene ? D.title(x) + " · " + D.title(sc) : D.title(x) }), h("small", { cls: "cut", text: isTV && i < l.mine ? T("Added by you", "Von dir") : by(sc) || " " }))),
          can && [b("x", T("Remove", "Entfernen"), function () { l.ids.splice(l.ids.indexOf(id), 1); draw(); cmd("drop", id); }), h("span", Object.assign({ cls: "b grip", title: T("Move", "Verschieben") }, grip(id, isTV ? l.mine : rest.length)), I("grip"))]);
      })),
      rest.length > 12 && !V.allNext && h("div", { cls: "line" }, h("button", { type: "button", cls: "big", onclick: function () { V.allNext = true; draw(); } }, T("Show all", "Alle zeigen"))),
      !rest.length && h("p", { cls: "hint", text: T("Nothing yet. With the plus on a picture, it comes next.", "Noch nichts. Mit dem Plus auf einem Bild kommt es als Nächstes.") }),
      names.map(function (n) {
        var x = V.shelf[n];
        if (!x) {
          if (n === "similar" && !s.tags) return null;      // not known yet
          V.shelf[n] = x = []; D.shelf(n, s).then(function (r) { V.shelf[n] = r; draw(); }).catch(function () { });
        }
        return x.length ? h("div", { key: "shelf" + n }, h("div", { cls: "h" }, h("span", { text: D.shelves[n].name() }), D.shelves[n].o && h("button", { type: "button", onclick: function () { mix(n); } }, T("Play all", "Alle abspielen"))), shelf(x, n === "resume")) : null;
      })
    ];
  }
  function grip(id, n) {                                    // pulls a row to another place
    var g = null;
    return {
      onpointerdown: function (e) {
        var row = e.currentTarget.closest(".row"), all = Array.prototype.slice.call(row.parentNode.children).slice(0, n);
        g = V.grip = { y: e.clientY, row: row, all: all, i: all.indexOf(row), to: all.indexOf(row), high: row.offsetHeight };
        try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* a test finger */ }
        row.classList.add("lift"); buzz(); document.getElementById("line")._held = true;
      },
      onpointermove: function (e) {
        g = V.grip; if (!g) return;
        var dy = e.clientY - g.y; g.row.style.transform = "translateY(" + dy + "px)";
        g.to = R.clamp(g.i + Math.round(dy / g.high), 0, g.all.length - 1);
        g.all.forEach(function (r, i) { if (r !== g.row) r.style.transform = i > g.i && i <= g.to ? "translateY(-" + g.high + "px)" : i < g.i && i >= g.to ? "translateY(" + g.high + "px)" : ""; });
      },
      onpointerup: function () { drop(true); }, onpointercancel: function () { drop(false); }
    };
    function drop(ok) {
      var l = st.line, line = document.getElementById("line"), from, ids;
      g = V.grip; V.grip = null; if (!g) return;
      line._held = false; g.row.classList.remove("lift"); g.all.forEach(function (r) { r.style.transform = ""; });
      if (ok && l && g.to !== g.i) { from = l.i + 1; ids = l.ids; ids.splice(ids.indexOf(id), 1); ids.splice(from + g.to, 0, id); cmd("place", { id: id, before: ids[from + g.to + 1] || null }); }
      draw();
    }
  }

  // ------------------------------------------------------------ Find
  var SORTS = {
    scenes: [["fresh", "created_at", "DESC", ["Newest", "Neueste"]], ["luck", "", "ASC", ["Mixed", "Gemischt"]], ["rating", "rating", "DESC", ["Best rated", "Beste Wertung"]], ["seen", "last_played_at", "DESC", ["Last seen", "Zuletzt gesehen"]], ["most", "play_count", "DESC", ["Most seen", "Am meisten gesehen"]], ["long", "duration", "DESC", ["Longest", "Längste"]], ["date", "date", "DESC", ["Date", "Datum"]], ["title", "title", "ASC", ["Title", "Titel"]]],
    images: [["fresh", "created_at", "DESC", ["Newest", "Neueste"]], ["luck", "", "ASC", ["Mixed", "Gemischt"]], ["rating", "rating", "DESC", ["Best rated", "Beste Wertung"]], ["path", "path", "ASC", ["File name", "Dateiname"]]],
    galleries: [["fresh", "created_at", "DESC", ["Newest", "Neueste"]], ["luck", "", "ASC", ["Mixed", "Gemischt"]], ["title", "path", "ASC", ["File name", "Dateiname"]]],
    markers: [["fresh", "created_at", "DESC", ["Newest", "Neueste"]], ["luck", "", "ASC", ["Mixed", "Gemischt"]], ["title", "title", "ASC", ["Title", "Titel"]]],
    other: [["most", "scenes_count", "DESC", ["Most scenes", "Meiste Szenen"]], ["name", "name", "ASC", ["A–Z", "A–Z"]], ["luck", "", "ASC", ["Mixed", "Gemischt"]]]
  };
  function sorts() { return SORTS[F.kind] || SORTS.other; }
  function top() { return F.dirs[F.dirs.length - 1]; }
  function question() {                                     // what the list on the page asks for
    var d = top(), k = SORTS[F.kind] ? F.kind : "other", s = sorts().filter(function (x) { return x[0] === F.sort[k]; })[0] || sorts()[0], own = d && d.sort && !F.sort.own;
    return { q: F.q.trim() || (d && d.q) || "", sort: own ? d.sort : s[1] || "random_" + F.luck, dir: own ? d.dir : s[2], filter: d ? d.filter : {} };
  }
  function search(more) {
    var mark = ++F.mark, page = more ? F.page + 1 : 1;
    if (!more && !F.luck) F.luck = Math.floor(Math.random() * 1e8);
    F.busy = true; draw();
    if (F.kind === "saved") return D.saved().then(function (l) { if (mark !== F.mark) return; F.busy = false; F.l = l.filter(function (x) { return x.name.toLowerCase().indexOf(F.q.trim().toLowerCase()) >= 0; }); F.n = F.l.length; draw(); }).catch(fail);
    D.list(F.kind, Object.assign(question(), { page: page, per: F.kind === "images" ? 60 : 30 })).then(function (r) {
      if (mark !== F.mark) return;
      F.busy = false; F.page = page; F.n = r.n; F.l = more ? F.l.concat(r.l) : r.l; draw();
    }).catch(function (e) { if (mark === F.mark) { F.busy = false; F.l = F.l || []; fail(e); } });
  }
  function kind(k) { if (F.kind === k) return; F.kind = k; F.l = null; delete F.sort.own; search(); }
  /* Goes into a performer, a tag, a studio, a group, a gallery or a saved filter. */
  function inside(k, x, go) {
    var was = { kind: F.kind, q: F.q, l: F.l, n: F.n, page: F.page, own: F.sort.own };
    F.dirs.push(go || { kind: k, x: x, name: D.title(x), filter: D.inside(k, x.id) });
    F.q = ""; F.kind = (go && go.show) || (k === "galleries" ? "images" : "scenes"); F.l = null; delete F.sort.own;
    enter(function () { F.dirs.pop(); F.mark++; F.busy = false; F.kind = was.kind; F.q = was.q; F.l = was.l; F.n = was.n; F.page = was.page; if (was.own) F.sort.own = true; if (!F.l) search(); });
    tab("find"); search();
  }
  function insideSaved(f) {
    var k = { SCENES: "scenes", IMAGES: "images", SCENE_MARKERS: "markers" }[f.mode], x = f.find_filter || {};
    D.convert(k, f.object_filter).then(function (o) { inside("saved", f, { kind: "saved", x: f, name: f.name, filter: o, show: k, q: x.q || "", sort: x.sort || "", dir: x.direction || "ASC" }); }).catch(fail);
  }
  function all(how, luck) {                                 // everything the list stands for, on the TV
    var q = question();
    if (luck) q.sort = "random_" + Math.floor(Math.random() * 1e8);
    if (F.kind === "images") { cmd("images", { filter: q.filter, q: q.q, sort: q.sort, dir: q.dir, start: 0, run: true }); return toast(T("Slideshow on the TV", "Diashow auf dem Fernseher")); }
    D.list("scenes", Object.assign(q, { ids: true, per: 120 })).then(function (r) { var l = r.l.map(function (x) { return x.id; }); if (l.length) play(l[0], { ids: l.slice(1), how: how }); else toast(T("There is nothing", "Da gibt es nichts")); }).catch(fail);
  }
  function findView() {
    var d = top(), q = question(), k = SORTS[F.kind] ? F.kind : "other", H = R.has || {}, cur = d && d.sort && !F.sort.own ? "own" : F.sort[k] || sorts()[0][0], kinds = Object.keys(D.kinds);
    if (d) kinds = d.kind === "saved" ? [d.show] : d.kind === "galleries" ? ["images"] : d.kind === "groups" ? ["scenes"] : ["scenes", "images", "galleries"].concat(d.kind === "studios" ? [] : ["markers"]);
    else kinds.splice(3, 0, "saved");
    return [
      h("div", { cls: "search" },
        d && h("div", { cls: "head" }, b("left", T("Back", "Zurück"), leave), d.x.image_path && !/default=true/.test(d.x.image_path) && h("span", { cls: "th who" }, img(d.x.image_path)), h("div", { cls: "txt" }, h("b", { cls: "two", text: d.name }), h("small", { text: F.busy && !F.l ? "…" : F.n + " " + D.kinds[F.kind].name() }))),
        h("div", { cls: "fieldbox" }, I("find"), h("input", { id: "q", type: "search", cls: "field", placeholder: d ? T("Search in here", "Hier drin suchen") : T("Search, the TV plays on", "Suchen, das Video läuft weiter"), value: F.q, autocomplete: "off", autocapitalize: "off", enterkeyhint: "search",
          oninput: function (e) { F.q = e.target.value; clearTimeout(F.wait); F.wait = setTimeout(function () { search(); }, 260); }, onkeydown: function (e) { if (e.key === "Enter") e.target.blur(); } }), F.q && b("x", T("Clear", "Leeren"), function () { var i = document.getElementById("q"); F.q = i.value = ""; i.focus(); search(); })),
        kinds.length > 1 && h("div", { cls: "chips" }, kinds.map(function (x) { return chip(null, x === "saved" ? T("Saved filters", "Gespeicherte Filter") : D.kinds[x].name(), function () { kind(x); }, F.kind === x, "k" + x); }))),
      F.kind !== "saved" && h("div", { cls: "sortby" }, h("span", { cls: "num", text: F.l && !d ? F.n + "" : "" }), h("select", { "aria-label": T("Order", "Reihenfolge"), value: cur, onchange: function (e) { F.sort.own = true; F.sort[k] = e.target.value; F.luck = 0; F.l = null; search(); } }, d && d.sort && h("option", { value: "own", text: T("As saved", "Wie gespeichert") }), sorts().map(function (x) { return h("option", { value: x[0], text: T(x[3][0], x[3][1]) }); }))),
      /scenes|images/.test(F.kind) && F.n > 1 && F.l && (d || q.q || F.kind === "images") && h("div", { cls: "chips" }, chip("play", F.kind === "images" ? T("Slideshow", "Diashow") : T("Play all", "Alle abspielen"), function () { all("page"); }), chip("mix", T("Mixed", "Gemischt"), function () { all("page", true); }), F.kind === "scenes" && H["stash-tv"] && chip("tv", "Stash TV", function () { all("tv"); })),
      F.l && (F.kind === "images" ? h("div", { cls: "grid", style: { marginTop: "8px" } }, F.l.map(function (x, i) { return h("button", { type: "button", key: "g" + x.id, "aria-label": D.title(x), onclick: function () { var y = question(); cmd("images", { filter: y.filter, q: y.q, sort: y.sort, dir: y.dir, start: i, run: false }); toast(T("On the TV", "Auf dem Fernseher")); } }, img(x.paths.thumbnail)); })) : F.l.map(found)),
      F.l && !F.l.length && !F.busy && h("div", { cls: "empty", text: T("Nothing found.", "Nichts gefunden.") }),
      F.busy && h("div", { cls: "empty", text: "…" })
    ];
  }
  function found(x) {
    var k = F.kind, pic = x.image_path || x.front_image_path || (x.paths && x.paths.cover), n;
    if (k === "scenes") return sceneRow(x, { on: st && st.play && st.play.scene === x.id });
    if (k === "saved") return h("div", { cls: "row", key: "f" + x.id }, h("button", { type: "button", cls: "hit", onclick: function () { insideSaved(x); } }, I("opts"), h("span", { cls: "txt" }, h("b", { cls: "two", text: x.name }), h("small", { text: D.kinds[{ SCENES: "scenes", IMAGES: "images", SCENE_MARKERS: "markers" }[x.mode]].name() })), I("right")));
    if (k === "markers") return h("div", { cls: "row", key: "m" + x.id }, h("button", { type: "button", cls: "hit", onclick: function () { play(x.scene.id, { t: Math.floor(x.seconds) }); } }, h("span", { cls: "th" }, x.screenshot && img(x.screenshot), h("em", { text: R.time(x.seconds) })), h("span", { cls: "txt" }, h("b", { cls: "two", text: D.title(x) }), h("small", { cls: "cut", text: D.title(x.scene) }))), b("more", T("More", "Mehr"), function () { sheet("scene", { s: x.scene, t: Math.floor(x.seconds) }); }));
    n = k === "galleries" ? x.image_count + T(" pictures", " Bilder") : [x.scene_count + T(" scenes", " Szenen"), x.image_count ? x.image_count + T(" pictures", " Bilder") : ""].filter(Boolean).join(" · ");
    return h("div", { cls: "row", key: k + x.id }, h("button", { type: "button", cls: "hit", onclick: function () { inside(k, x); } }, k === "tags" && (!pic || /default=true/.test(pic)) ? I("tag") : h("span", { cls: "th " + (k === "performers" || k === "groups" ? "who" : k === "galleries" ? "" : "sq") }, pic && img(pic)), h("span", { cls: "txt" }, h("b", { cls: "two", text: D.title(x) + (x.disambiguation ? " (" + x.disambiguation + ")" : "") }), h("small", { text: n })), I("right")));
  }

  // ------------------------------------------------------------ Browse and Pad
  function web() { try { var f = document.getElementById("web"), w = f && f.contentWindow; return w && w.location.origin === location.origin && w.location.href !== "about:blank" ? w : null; } catch (e) { return null; } }
  function browseView() {
    return [h("iframe", { cls: "web", id: "web", key: "web", fixed: true, src: "/scenes", title: "Stash" }),
      h("div", { cls: "under" }, b("left", T("Back", "Zurück"), function () { var w = web(); if (w) w.history.back(); }),
        h("button", { type: "button", cls: "big main", onclick: function () { var w = web(), m = w && /^\/scenes\/(\d+)/.exec(w.location.pathname); if (m) play(m[1]); else if (w) { cmd("go", w.location.pathname + w.location.search); toast(T("On the TV", "Auf dem Fernseher")); } } }, I("cast"), T("Show on the TV", "Auf dem Fernseher zeigen")),
        h("button", { type: "button", cls: "b", title: T("Open the TV's page here", "Seite vom Fernseher hier öffnen"), "aria-label": T("Open the TV's page here", "Seite vom Fernseher hier öffnen"), disabled: !(alive() && st.at && !/^\/(plugin|remote)/.test(st.at)), onclick: function () { var w = web(); if (w) w.location.assign(st.at.replace(/([?&])autoplay=true/, "$1")); } }, I("phone")))];
  }
  function typeBox() {
    var x = st.type;
    return h("div", { cls: "ask" }, h("small", { text: T("Text on the TV", "Text auf dem Fernseher") + (x.label ? ": " + x.label : "") }), ask(Object.assign({}, x, { label: x.label || T("Text", "Text") }), function (v) { L.send("do", { n: "text", v: v }, tv.id, "text"); cmd("enter"); }, function (v) { L.send("do", { n: "text", v: v }, tv.id, "text"); }));
  }
  var M = { x: 0, y: 0, sx: 0, sy: 0, t: 0, p: {}, far: 0, n: 0 };
  function flow() {                                         // what the finger did since the last message
    var k = Object.keys(M.p).length;
    if (!L.waiting("move") && (M.x || M.y)) { L.send("do", { n: "move", v: [Math.round(M.x), Math.round(M.y)] }, tv.id, "move"); M.x = M.y = 0; }
    if (!L.waiting("scroll") && (M.sx || M.sy)) { L.send("do", { n: "scroll", v: [Math.round(M.sx), Math.round(M.sy)] }, tv.id, "scroll"); M.sx = M.sy = 0; }
    if (k || M.x || M.y || M.sx || M.sy) setTimeout(flow, 24); else M.run = false;
  }
  function pad() {
    return h("div", {
      cls: "touch", key: "touch",
      onpointerdown: function (e) { try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* a test finger */ } if (!Object.keys(M.p).length) { M.t = Date.now(); M.far = 0; M.n = 0; } M.p[e.pointerId] = [e.clientX, e.clientY]; M.n = Math.max(M.n, Object.keys(M.p).length); e.currentTarget.classList.add("hot"); if (!M.run) { M.run = true; flow(); } },
      onpointermove: function (e) {
        var p = M.p[e.pointerId], dx, dy, k;
        if (!p) return;
        dx = e.clientX - p[0]; dy = e.clientY - p[1]; p[0] = e.clientX; p[1] = e.clientY; M.far += Math.hypot(dx, dy);
        if (M.far < 7) return;
        if (M.n > 1) { M.sx -= dx * 1.6; M.sy -= dy * 1.6; return; }
        k = 1.7 + Math.min(3, Math.hypot(dx, dy) / 9);      // a quick finger goes further
        M.x += dx * k; M.y += dy * k;
      },
      onpointerup: up, onpointercancel: up
    }, T("Move with one finger, tap to click, scroll with two fingers", "Mit einem Finger bewegen, tippen klickt, mit zwei Fingern rollen"));
    function up(e) { delete M.p[e.pointerId]; if (Object.keys(M.p).length) return; e.currentTarget.classList.remove("hot"); if (e.type === "pointerup" && M.far < 7 && Date.now() - M.t < 450 && M.n === 1) cmd("tap"); }
  }
  function padView() {
    if (!alive()) return h("div", { cls: "pane" }, lostView());
    function a(icon, dir, label) { return h("button", { type: "button", "aria-label": label, onpointerdown: function (e) { e.preventDefault(); hold(dir); }, onpointerup: hold, onpointercancel: hold, onpointerleave: hold, onclick: function (e) { if (!e.detail) cmd("arrow", dir); } }, I(icon)); }
    function k(icon, text, f) { return h("button", { type: "button", onclick: f }, I(icon), text); }
    return [
      h("div", { cls: "padbar" }, chip("pad", T("Touchpad", "Touchpad"), function () { V.pad = "touch"; R.keep("pad", "touch"); draw(); }, V.pad === "touch"), chip("full", T("Arrows", "Pfeile"), function () { V.pad = "arrows"; R.keep("pad", "arrows"); draw(); }, V.pad === "arrows")),
      st.type && typeBox(),
      V.pad === "touch" ? pad() : h("div", { cls: "cross" }, h("i"), a("up", "up", T("Up", "Hoch")), h("i"), a("left", "left", T("Left", "Links")), h("button", { type: "button", cls: "ok", onclick: function () { cmd("ok"); } }, "OK"), a("right", "right", T("Right", "Rechts")), h("i"), a("down", "down", T("Down", "Runter")), h("i")),
      h("div", { cls: "padkeys" }, k("left", T("Back", "Zurück"), function () { cmd("back"); }), k("home", T("Home", "Start"), function () { cmd("go", "/"); }), st.play ? k(st.play.on ? "pause" : "play", st.play.on ? T("Pause", "Pause") : T("Play", "Weiter"), function () { cmd("toggle"); }) : k("undo", T("Reload", "Neu laden"), function () { cmd("reload"); }), k("list", T("Pages", "Seiten"), function () { sheet("pages"); }))
    ];
  }
  function hold(dir) {                                      // an arrow that is held down repeats
    clearInterval(V.hold); clearTimeout(V.holdAt);
    if (typeof dir !== "string") return;
    cmd("arrow", dir);
    V.holdAt = setTimeout(function () { V.hold = setInterval(function () { if (!L.waiting("arrow")) L.send("do", { n: "arrow", v: dir }, tv.id, "arrow"); }, 130); }, 420);
  }

  // ------------------------------------------------------------ sheets
  function close(f) { return function () { f(); leave(); }; }
  function tagPicker(x, pickTag) {
    function get() { D.list("tags", { q: x.q, per: 14, sort: x.q ? "name" : "scenes_count", dir: x.q ? "ASC" : "DESC" }).then(function (r) { x.l = r.l; draw(); }).catch(fail); }
    if (!x.l) { x.l = []; get(); }
    return [h("input", { type: "text", cls: "field", key: "tagq", placeholder: T("Search a tag", "Tag suchen"), value: x.q, autocomplete: "off", autocapitalize: "off", oninput: function (e) { x.q = e.target.value; clearTimeout(x.wait); x.wait = setTimeout(get, 220); } }),
      h("div", { cls: "chips wrap", style: { marginTop: "12px" } }, x.l.map(function (t) { return chip(null, t.name, function () { pickTag(t); }, x.tag && x.tag.id === t.id, "p" + t.id); }))];
  }
  var SHEETS = {
    tv: function () {
      return [h("h2", { text: T("Screen", "Bildschirm") }), Object.keys(tvs).map(function (x) { return opt("tv", tvs[x].name, close(function () { join(x); }), x === tv.id && alive()); }), !Object.keys(tvs).length && h("p", { cls: "hint", text: T("None found.", "Keiner gefunden.") }),
        alive() && [opt("type", T("Rename", "Umbenennen"), function () { swap("name", { v: tv.name }); }), opt("tv", T("Show its name there", "Seinen Namen dort zeigen"), function () { cmd("hello"); }), opt("undo", T("Reload the page there", "Seite dort neu laden"), close(function () { cmd("reload"); })),
          flip(T("Videos fill the window", "Videos füllen das Fenster"), st.fill, function (x) { st.fill = x; cmd("fill", x); })],
        navigator.vibrate && flip(T("The phone vibrates a little", "Das Handy vibriert leicht"), R.keep("still") !== true, function (x) { R.keep("still", !x); }),
        navigator.wakeLock && flip(T("Keep the phone's screen on", "Handybildschirm anlassen"), R.keep("awake"), function (x) { R.keep("awake", x); lock(); }),
        h("p", { cls: "hint", style: { marginTop: "14px" }, text: "Remote Control " + R.version }), h("a", { href: "/", cls: "hint", style: { color: "var(--blue)" }, text: T("Leave to Stash", "Zu Stash wechseln") })];
    },
    name: function (x) { return [h("h2", { text: T("Name of the screen", "Name des Bildschirms") }), ask({ label: T("Name", "Name"), value: x.v }, function (v) { if (v.trim()) cmd("name", v.trim()); leave(); })]; },
    sleep: function () {
      var s = st && st.sleep;
      return [h("h2", { text: T("Turn dark later", "Später ausgehen") }), h("p", { cls: "hint", text: T("The sound fades out, the video stops and the screen turns black.", "Der Ton wird leiser, das Video hält an und das Bild wird schwarz.") }),
        h("div", { cls: "chips wrap", style: { marginTop: "14px" } }, [10, 20, 30, 45, 60, 90, 120].map(function (n) { return chip(null, n + " min", close(function () { cmd("sleep", n); })); }), chip(null, T("After this video", "Nach diesem Video"), close(function () { cmd("sleep", "end"); }), !!(s && s.end)), s && chip("x", T("Stay on", "An lassen"), close(function () { cmd("sleep", 0); })))];
    },
    speed: function () { return [h("h2", { text: T("Speed", "Tempo") }), h("div", { cls: "chips wrap" }, [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map(function (n) { return chip(null, n + "×", close(function () { cmd("rate", n); }), st.play && st.play.rate === n); }))]; },
    cc: function () { var l = (st.play && st.play.cc) || []; return [h("h2", { text: T("Subtitles", "Untertitel") }), opt("x", T("Off", "Aus"), close(function () { cmd("cc", -1); }), !l.some(function (x) { return x.on; })), l.map(function (x, i) { return opt("cc", x.l, close(function () { cmd("cc", i); }), x.on); })]; },
    src: function () { return [h("h2", { text: T("Quality", "Qualität") }), ((st.play && st.play.src) || []).map(function (x, i) { return opt("film", x.l, close(function () { cmd("src", i); }), x.on); })]; },
    rate: function (x) { return [h("h2", { text: T("Rating", "Bewertung") }), h("div", { cls: "chips wrap" }, [10, 20, 30, 40, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100].map(function (n) { return chip(null, (n / 10).toFixed(1), close(function () { x.set(n); }), x.v === n); }), chip("x", T("None", "Keine"), close(function () { x.set(null); })))]; },
    part: function (x) { return [h("h2", { text: D.title(x.m) }), opt("play", T("Go there", "Dorthin springen"), close(function () { cmd("seek", x.m.seconds); }), false, R.time(x.m.seconds)), opt("loop", T("Repeat this part", "Diesen Teil wiederholen"), close(function () { cmd("part", [x.m.seconds, x.m.end_seconds]); }), false, R.time(x.m.seconds) + " – " + R.time(x.m.end_seconds))]; },
    scene: function (x) {
      var s = x.s, H = R.has || {}, o = x.t ? { t: x.t } : {};
      return [h("h2", { cls: "two", text: D.title(s) }),
        !x.now && [opt("play", T("Play now", "Jetzt abspielen"), close(function () { play(s.id, o); })), s.resume_time > 5 && opt("clock", T("Go on at ", "Weiter ab ") + R.time(s.resume_time), close(function () { play(s.id, { t: Math.floor(s.resume_time) }); })), opt("next", T("Play next", "Als Nächstes"), close(function () { add(s.id, true); })), opt("list", T("Add at the end", "Ans Ende stellen"), close(function () { add(s.id, false); })),
          H["stash-tv"] && opt("tv", T("Play in Stash TV", "In Stash TV abspielen"), close(function () { play(s.id, Object.assign({ how: "tv" }, o)); }))],
        x.now && st.kind === "tv" && opt("full", T("Open as a normal page", "Als normale Seite öffnen"), close(function () { cmd("open", { id: s.id, t: Math.floor(clock()), how: "page" }); })), x.now && st.kind === "video" && H["stash-tv"] && opt("tv", T("Go on in Stash TV", "In Stash TV weiter"), close(function () { cmd("open", { id: s.id, how: "tv" }); })),
        (s.performers || []).map(function (p) { return opt("people", p.name, function () { swapInside("performers", p); }); }), s.studio && opt("film", s.studio.name, function () { swapInside("studios", s.studio); }),
        x.now && s.o_counter > 0 && opt("minus", T("One O less", "Ein O weniger"), close(function () { oh(s.id, true); })), opt("globe", T("Open on the phone", "Auf dem Handy öffnen"), function () { leave(); setTimeout(function () { V.web = true; tab("browse"); setTimeout(function () { var w = web(); if (w) w.location.assign("/scenes/" + s.id); else document.getElementById("web").src = "/scenes/" + s.id; }, 60); }, 60); })];
    },
    mark: function (x) {
      return [h("h2", { text: T("New marker", "Neuer Marker") }), h("div", { cls: "line", style: { alignItems: "center", marginBottom: "12px" } }, b("minus", T("1 second earlier", "1 Sekunde früher"), function () { x.from = Math.max(0, x.from - 1); cmd("seek", x.from); draw(); }), h("b", { cls: "num", style: { flex: 1, textAlign: "center", fontSize: "20px" }, text: R.time(x.from) + (x.to ? " – " + R.time(x.to) : "") }), b("plus", T("1 second later", "1 Sekunde später"), function () { x.from++; cmd("seek", x.from); draw(); }), chip(null, x.to ? T("No end", "Ohne Ende") : T("Ends now", "Endet jetzt"), function () { x.to = x.to ? null : Math.max(x.from + 1, Math.ceil(clock())); draw(); }, !!x.to)),
        tagPicker(x, function (t) { x.tag = t; draw(); }), h("div", { cls: "line", style: { marginTop: "16px" } }, h("button", { type: "button", cls: "big main", disabled: !x.tag, onclick: function () { var id = st.play && st.play.scene; D.mark(id, x.tag.id, x.from, x.to).then(function () { D.scene(id, true); cmd("fresh", { scene: id }); toast(T("Marker saved", "Marker gespeichert")); }).catch(fail); leave(); } }, x.tag ? T("Save as ", "Speichern als ") + x.tag.name : T("Pick a tag", "Such einen Tag aus")))];
    },
    tags: function (x) {
      var s = D.scene(x.scene) || {}, l = s.tags || [];
      function put(t, on) { s.tags = l.filter(function (y) { return y.id !== t.id; }).concat(on ? { id: t.id, name: t.name } : []); draw(); D.tag(x.scene, t.id, on).then(function () { cmd("fresh", { scene: x.scene }); }).catch(function (e) { D.scene(x.scene, true); fail(e); }); }
      return [h("h2", { text: T("Tags of this scene", "Tags dieser Szene") }), h("div", { cls: "chips wrap", style: { marginBottom: "14px" } }, l.map(function (t) { return chip("x", t.name, function () { put(t, false); }, true, "h" + t.id); })), tagPicker(x, function (t) { if (!l.some(function (y) { return y.id === t.id; })) put(t, true); })];
    },
    sure: function (x) { return [h("h2", { text: x.x.sure }), h("div", { cls: "line" }, h("button", { type: "button", cls: "big", onclick: leave }, T("No", "Nein")), h("button", { type: "button", cls: "big bad", onclick: close(function () { cmd("card", { do: x.x.do, v: x.x.v }); }) }, x.x.label))]; },
    pages: function () {
      var H = R.has || {};
      return [h("h2", { text: T("Open on the TV", "Auf dem Fernseher öffnen") }), h("div", { cls: "chips wrap" }, [[T("Scenes", "Szenen"), "/scenes"], [T("Pictures", "Bilder"), "/images"], [T("Performers", "Darsteller"), "/performers"], [T("Galleries", "Galerien"), "/galleries"], [T("Markers", "Marker"), "/scenes/markers"], ["Studios", "/studios"], ["Tags", "/tags"], [T("Groups", "Gruppen"), "/groups"], [T("Statistics", "Statistik"), "/stats"], [T("Settings", "Einstellungen"), "/settings"], [T("Clock", "Uhr"), "/remote"]].map(function (x) { return chip(null, x[0], close(function () { cmd("go", x[1]); })); })),
        h("div", { style: { marginTop: "14px" } }, H["stash-tv"] && opt("tv", "Stash TV", close(function () { cmd("tv"); })), pages().map(function (x) { return opt(x[0], x[1], close(function () { cmd("go", x[2]); })); }), H.stroker && opt("wave", "Stroker", close(function () { cmd("go", "/stroker"); })))];
    }
  };
  function swapInside(k, x) { leave(); setTimeout(function () { inside(k, x); }, 80); }
  function lock() { if (navigator.wakeLock && R.keep("awake") && !document.hidden) navigator.wakeLock.request("screen").catch(function () { }); }
  document.addEventListener("visibilitychange", lock);

  /* Stroker brings its own remote control: the page of the other browser with everything on it. It runs here in a frame, and we give it our way
   * to the TV instead of its own. */
  function machine(n, v) {                                  // of a slider that is being pulled only the newest value counts; "stop" does not wait behind anything
    if (n === "stop") { L.drop("stk"); return L.now("do", { n: "stk", v: { n: n } }, tv.id); }
    L.send("do", { n: "stk", v: { n: n, v: v } }, tv.id, /^(option|profile)$/.test(n) && v ? "stk" + n + v.key + (v.dev || "") + (v.axis || "") : "");
  }
  function strokerSheet() {
    return h("div", { cls: "sheet whole", key: "stroker" }, h("div", { cls: "top" }, h("div", { cls: "who" }, I("wave"), h("span", { text: "Stroker" })), h("button", { type: "button", cls: "i stop", onclick: function () { buzz(); machine("stop"); } }, I("stop"), "Stop"), h("button", { type: "button", cls: "i", "aria-label": T("Close", "Schließen"), onclick: leave }, I("x"))),
      h("iframe", { cls: "web", key: "stk", fixed: true, src: "/stroker", title: "Stroker", onload: function (e) {
        var f = e.target, n = 0, t, css = f.contentDocument && f.contentDocument.createElement("style");
        if (css && f.contentDocument.head) { css.textContent = ".top-nav, .stk-page .nav a[href='?tab=phone'], .stk-page .nav a[href='?tab=setup'] { display: none !important; } body { padding-bottom: 12px !important; }"; f.contentDocument.head.appendChild(css); }
        t = setInterval(function () {
          var w = f.contentWindow, S = w && w.Stroker;
          if (!f.isConnected || ++n > 100) return clearInterval(t);
          if (!S || !S.remote || !S.engine || !S.engine.changed || !stk) return;
          clearInterval(t);
          S.remote.link = "direct"; S.remote.leave = leave;   // its button "Let go" closes this sheet
          S.remote.view = { name: tv.name, state: function () { return stk; }, do: machine, position: function (dev) { var d = stk && stk.devices.filter(function (y) { return y.id === dev; })[0]; return d ? d.x : 0.5; } };
          V.engine = S.engine; S.engine.changed();
        }, 100);
      } }));
  }

  // ------------------------------------------------------------ the page
  function view() {
    var up = alive(), p = up && st.play, x = V.sheet, s, name = tv.name || T("Pick a screen", "Bildschirm wählen"), m;
    function pane(id, kids, flat, more) { return h("div", { cls: "pane" + (flat ? " flat" : "") + (more || ""), key: "pane" + id, id: "pane-" + id, style: { display: V.tab === id ? "" : "none" }, onscroll: id === "find" ? function (e) { var t = e.currentTarget; if (V.tab === "find" && F.l && !F.busy && F.kind !== "saved" && F.l.length < F.n && t.scrollTop + t.clientHeight > t.scrollHeight - 700) search(true); } : null }, V.tab === id || id === "browse" ? kids() : []); }
    if (p && /next|find/.test(V.tab) && !st.card) { s = D.scene(p.scene); m = h("div", { cls: "mini", key: "mini", id: "mini", style: { "--p": (p.d ? clock() / p.d * 100 : 0) + "%" } }, h("button", { type: "button", cls: "hit", onclick: function () { tab("now"); } }, s && s.paths ? h("img", { src: s.paths.screenshot, alt: "" }) : null, h("span", null, h("b", { cls: "cut", text: s ? D.title(s) : st.title }), h("small", { cls: "cut", text: s ? by(s) : "" }))), b(p.on ? "pause" : "play", p.on ? T("Pause", "Pause") : T("Play", "Abspielen"), playPause), b("next", T("Next", "Nächstes"), function () { cmd("next"); })); }
    return h("div", { cls: "app", id: "app" },
      h("div", { cls: "top" }, h("button", { type: "button", cls: "who", onclick: function () { sheet("tv"); } }, h("i", { cls: "dot " + (up && L.up ? "good" : "wait") }), h("span", { cls: "cut", text: up || tv.id ? name : T("Looking for the TV…", "Suche den Fernseher…") }), I("down")),
        up && st.stk && (st.stk.on || st.stk.run) && h("button", { type: "button", cls: "i stop", onclick: function () { buzz(); machine("stop"); } }, I("stop"), "Stop"),
        up && st.stk && h("button", { type: "button", cls: "i", title: "Stroker", "aria-label": "Stroker", onclick: function () { stk = null; sheet("stroker"); here(); } }, I("wave")),
        up && h("button", { type: "button", cls: "i" + (st.sleep ? " on" : ""), title: T("Turn dark later", "Später ausgehen"), "aria-label": T("Turn dark later", "Später ausgehen"), onclick: function () { sheet("sleep"); } }, I("moon"), st.sleep && h("span", { cls: "num", text: st.sleep.end ? "1" : st.sleep.left + "′" })),
        up && h("button", { type: "button", cls: "i" + (st.dark ? " on" : ""), title: T("Black and silent, now", "Schwarz und still, sofort"), "aria-label": T("Black and silent, now", "Schwarz und still, sofort"), onclick: function () { cmd("dark"); } }, I("hide"))),
      h("div", { cls: "body" }, pane("now", nowView, false, up && st.card ? " card" : ""), pane("next", nextView), pane("find", findView), (V.web || V.tab === "browse") && pane("browse", browseView, true), pane("pad", padView, true)),
      m, up && V.tab === "now" && st.card && st.card.foot && h("div", { cls: "foot", key: "foot" }, st.card.foot.map(cardButton)),
      h("div", { cls: "tabs" }, [["now", "tv", T("Now", "Jetzt")], ["next", "list", T("Next", "Danach")], ["find", "find", T("Find", "Suchen")], ["browse", "globe", T("Browse", "Stöbern")], ["pad", "pad", "Pad"]].map(function (t) { return h("button", { type: "button", cls: V.tab === t[0] ? "on" : "", onclick: function () { if (V.tab === t[0]) { var e = document.getElementById("pane-" + t[0]); if (e) e.scrollTo({ top: 0, behavior: "smooth" }); } tab(t[0]); } }, I(t[1]), t[2], t[0] === "pad" && up && st.type && V.tab !== "pad" && h("i")); })),
      x && h("div", { cls: "veil", key: "veil", onclick: leave }), x && (x.id === "stroker" ? strokerSheet() : h("div", { cls: "sheet", key: "sheet" + x.id, role: "dialog" }, SHEETS[x.id](x))),
      V.toast && h("div", { cls: "toast" + (V.toast.bad ? " bad" : ""), key: "toast", role: "status" }, h("span", { text: V.toast.text }), V.toast.act && h("button", { type: "button", onclick: V.toast.act[1] }, V.toast.act[0])));
  }
  var asked = 0;
  function draw() { if (!asked) asked = requestAnimationFrame(function () { asked = 0; app = R.paint(app, view()); }); }
  D.change = L.change = draw;
  R.onout = function () { location.href = "/login?returnURL=" + encodeURIComponent(location.pathname); };
  setInterval(function () {                                 // the time goes on without a message
    var p = st && st.play, e, t;
    if (document.hidden || !p || !p.on || V.seek !== null) return;
    t = clock();
    if ((e = document.getElementById("t"))) { e.textContent = R.time(t); e = e.parentNode.previousSibling; if (e && p.d) e.style.setProperty("--p", t / p.d * 100 + "%"); }
    if ((e = document.getElementById("mini")) && p.d) e.style.setProperty("--p", t / p.d * 100 + "%");
  }, 250);
  document.addEventListener("keydown", function (e) {       // a keyboard, on a tablet or a computer
    var k = e.key;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.ctrlKey || e.metaKey || e.altKey || !alive()) return;
    if (k === " ") { e.preventDefault(); cmd("toggle"); } else if (/^Arrow/.test(k)) { e.preventDefault(); cmd("arrow", k.slice(5).toLowerCase()); } else if (k === "Enter" && e.target === document.body) cmd("ok"); else if (k === "n") cmd("next"); else if (k === "p") cmd("prev"); else if (k === "m") cmd("mute"); else if (k === "Backspace") cmd("back"); else if (k === "/") { e.preventDefault(); tab("find"); setTimeout(function () { var i = document.getElementById("q"); if (i) i.focus(); }, 60); }
  });
  if (V.tab === "browse") V.web = true;
  draw();
  L.start(phoneId()).then(function () { document.documentElement.lang = R.lang; R.renew(); D.safe(false); L.send("hi", null, "", "hi"); if (V.tab === "find") search(); lock(); draw(); });
  function phoneId() { var id = R.keep("me"); if (!id) R.keep("me", id = "p" + R.some()); return id + R.some().slice(0, 2); }
})();
