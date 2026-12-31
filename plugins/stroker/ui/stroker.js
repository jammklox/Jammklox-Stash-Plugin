/* Stroker - what you see: the icon in the navbar, the panel that floats over every page and over the fullscreen video, the button in the
 * player, the tab of a scene and the page /stroker. All of them show E.state() and press the same few buttons, E.do(). With a phone as
 * remote control the same parts show the state of the other browser instead. */
(function () {
  "use strict";
  var P = window.PluginApi, S = window.Stroker, E = S.engine, R = S.remote, M = window.StrokerMotion, T = S.T, React = P.React, e = React.createElement, B = P.libraries.Bootstrap, FA = P.libraries.FontAwesomeSolid,
      useState = React.useState, useEffect = React.useEffect, useRef = React.useRef, KEY = "scene-stroker-panel";
  var ui = { open: false, history: null, listeners: [] };

  // ------------------------------------------------------------ small parts
  function Ico(p) { return e(P.libraries.ReactFontAwesome.FontAwesomeIcon, { icon: FA[p.i], className: "fa-icon " + (p.c || "") }); }
  function cx() { return Array.prototype.filter.call(arguments, Boolean).join(" "); }
  function mmss(s) { s = Math.max(0, Math.round(s)); var h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0"); }
  function Btn(p) { return e("button", { type: "button", className: cx("btn", "btn-" + (p.kind || "secondary"), p.small && "btn-sm", p.c), disabled: p.off, title: p.title, onClick: p.on, "aria-pressed": p.pressed }, p.i && e(Ico, { i: p.i }), p.children && e("span", null, p.children)); }
  function Pick(p) {                                        // one of a few
    return e("div", { className: cx("stk-seg", p.c), role: "radiogroup", "aria-label": p.label }, p.items.filter(Boolean).map(function (x) {
      return e("button", { key: x.v, type: "button", role: "radio", "aria-checked": x.v === p.value, className: x.v === p.value ? "on" : "", disabled: x.off, title: x.title, onClick: function () { p.on(x.v); } }, x.i && e(Ico, { i: x.i }), x.draw, e("span", null, x.t));
    }));
  }
  function Choose(p) {
    return e("select", { className: "form-control input-control stk-select", value: p.value, "aria-label": p.label, onChange: function (x) { p.on(x.target.value); } }, p.items.map(function (x) { return e("option", { key: x.v, value: x.v }, x.t); }));
  }
  function Check(p) { return e("label", { className: "stk-check", title: p.title }, e("input", { type: "checkbox", checked: !!p.value, disabled: p.off, onChange: function (x) { p.on(x.target.checked); } }), e("span", null, p.children)); }
  /* While somebody drags, the slider shows their hand and not the last answer of the other browser. */
  function useHand(value, on) {
    var s = useState(null), late = useRef(0);
    useEffect(function () { return function () { clearTimeout(late.current); }; }, []);
    return [s[0] === null ? value : s[0], function (v) { s[1](v); on(v); clearTimeout(late.current); late.current = setTimeout(function () { s[1](null); }, 900); }];
  }
  function Slide(p) {
    var h = useHand(p.value, p.on), v = h[0], share = 100 * (v - p.min) / (p.max - p.min);
    return e("div", { className: "stk-row", title: p.title },
      e("div", { className: "stk-lab" }, e("span", null, p.label), e("b", null, p.show ? p.show(v) : v)),
      e("input", { type: "range", className: "stk-slide", style: { "--a": p.min < 0 ? Math.min(50, share) + "%" : "0%", "--b": p.min < 0 ? Math.max(50, share) + "%" : share + "%" }, min: p.min, max: p.max, step: p.step || 1, value: v, disabled: p.off, "aria-label": p.label,
        onChange: function (x) { h[1](+x.target.value); }, onDoubleClick: p.spare === undefined ? null : function () { h[1](p.spare); } }),
      p.under && e("small", null, p.under));
  }
  /* Two handles and, between them, where the machine is right now. */
  function Range(p) {
    var h = useHand(p.value, p.on), v = h[0], dot = useRef(null);
    useEffect(function () {
      if (!p.at) return undefined;
      var id = 0;
      function draw() { if (dot.current) dot.current.style.left = "calc(10px + (100% - 20px) * " + p.at().toFixed(4) + ")"; id = requestAnimationFrame(draw); }
      draw();
      return function () { cancelAnimationFrame(id); };
    }, [p.at]);
    function side(i) {
      return e("input", { type: "range", min: 0, max: 100, value: v[i], "aria-label": p.label + ": " + (i ? T("out", "außen") : T("in", "innen")), style: { zIndex: i === 0 && v[0] > 50 ? 3 : 2 },
        onChange: function (x) { var n = +x.target.value; h[1](i ? [v[0], Math.max(n, v[0] + 5)] : [Math.min(n, v[1] - 5), v[1]]); } });
    }
    return e("div", { className: "stk-row", title: p.title },
      e("div", { className: "stk-lab" }, e("span", null, p.label), e("b", null, v[0] + " – " + v[1] + " %")),
      e("div", { className: "stk-two", style: { "--a": v[0] + "%", "--b": v[1] + "%" } }, p.at && e("i", { ref: dot }), side(0), side(1)),
      e("div", { className: "stk-ends" }, e("small", null, p.left || T("in", "innen")), p.under && e("small", null, p.under), e("small", null, p.right || T("out", "außen"))));
  }
  function Say(p) { return p.children ? e("p", { className: cx("stk-say", p.kind), role: p.kind === "bad" ? "alert" : null }, p.children) : null; }
  function useTick() { var s = useState(0); useEffect(function () { return E.on(function () { s[1](function (n) { return n + 1; }); }); }, []); return s[0]; }
  function here(id) { var d = E.devices.filter(function (x) { return x.id === id; })[0]; return d ? E.position(d) : 0.5; }
  var LOCAL = { do: E.do, at: here };
  function useView() {
    useTick();
    var v = R.view;
    return v ? { s: v.state(), do: v.do, at: v.position, far: v.name || "?" } : { s: E.state(), do: LOCAL.do, at: LOCAL.at, far: "" };
  }
  function go(where) { show(false); if (ui.history) ui.history.push(where); else location.href = new URL(where.slice(1), document.baseURI); }

  // ------------------------------------------------------------ words
  function patterns() {
    return [["steady", T("Even", "Gleichmäßig")], ["half", T("Full and half", "Ganz und halb")], ["deeper", T("Deeper and deeper", "Immer tiefer")], ["waves", T("Waves", "Wellen")], ["stopgo", T("Stop and go", "Stop and go")],
      ["tip", T("Tip", "Spitze")], ["deep", T("Deep", "Tief")], ["ripple", T("In steps", "In Schüben")], ["random", T("Random", "Zufällig")]];
  }
  var drawn = {};
  function Wave(p) {                                        // a small picture of a pattern, made from the pattern itself
    if (!drawn[p.p]) {
      var seed = 5, g = new M.Strokes(function () { return (seed = (seed * 16807) % 2147483647) / 2147483647; }), t = 0, a = ["0,2"], m;
      while (t < 12) { m = g.next({ pattern: p.p, tempo: 30, feel: 0, vary: 0 }); t += m.ms / 1000; a.push((t * 4).toFixed(1) + "," + (14 - 12 * m.p).toFixed(1)); if (m.hold) { t += m.hold / 1000; a.push((t * 4).toFixed(1) + "," + (14 - 12 * m.p).toFixed(1)); } }
      drawn[p.p] = a.join(" ");
    }
    return e("svg", { viewBox: "0 0 48 16", className: "stk-wave", "aria-hidden": true }, e("polyline", { points: drawn[p.p] }));
  }
  function statusText(d) {
    return { connecting: T("Connects …", "Verbindet …"), idle: T("Connected", "Verbunden"), homing: T("Measures its travel …", "Misst ihren Weg aus …"), knob0: T("Waits", "Wartet"), ready: d.moving ? T("Moves", "Bewegt sich") : T("Ready", "Bereit"), lost: T("Connection lost", "Verbindung verloren"), error: T("Error", "Fehler") }[d.status] || "";
  }
  function waits(s) {                                       // it is started, but nothing moves. Why?
    if (s.note) return s.note;
    if (s.ease) return s.ease.wait ? T("Break. It goes on in " + s.ease.wait + " s.", "Pause. In " + s.ease.wait + " s geht es weiter.") : T("Comes back slowly …", "Kommt langsam zurück …");
    if (s.source === "beat" && s.beat) {
      if (s.beat.trouble) return s.beat.trouble;
      if (s.beat.busy && s.beat.sure === null) return T("Listens to the sound of the video …", "Hört sich den Ton des Videos an …");
      if (s.beat.sure === false && s.options.beat.mode === "beat") return T("There is no clear beat here. The strokes follow the loudness.", "Hier ist kein klarer Takt. Die Stöße folgen der Lautstärke.");
    }
    if (s.source === "script" || s.source === "beat") {
      if (!s.scene) return s.source === "script" ? T("Open a scene with a script.", "Öffne eine Szene mit einem Skript.") : T("Open a scene.", "Öffne eine Szene.");
      if (s.scene.trouble) return s.scene.trouble;
      if (s.source === "script" && !s.scene.script) return s.scene.loading ? T("Loads the script …", "Lädt das Skript …") : T("This scene has no script.", "Diese Szene hat kein Skript.");
      if (s.run && !s.scene.playing) return T("Moves as soon as the video plays.", "Bewegt sich, sobald das Video läuft.");
    }
    if (s.run && s.source === "stroker" && s.options.stroker.video && !(s.scene && s.scene.playing)) return T("Moves as soon as a video plays.", "Bewegt sich, sobald ein Video läuft.");
    return "";
  }

  // ------------------------------------------------------------ connecting
  function Connect(p) {
    var s = S.support(), busy = useState(""), bad = useState(""), gate = useState(false), wifi = useState(null), kinds = E.devices.map(function (d) { return d.kind; });
    function open(name, fn) {
      return async function () {
        bad[1](""); gate[1](false); busy[1](name);
        try { await E.add(await fn()); wifi[1](null); show(true); } catch (x) { bad[1](S.whyNot(x)); gate[1](x && x.name === "Gated"); }
        busy[1]("");
      };
    }
    function way(name, text, icon, able, fn) { return e(Btn, { key: name, small: true, i: icon, off: !!busy[0] || !able, on: open(name, fn) }, busy[0] === name ? T("Connects …", "Verbindet …") : text); }
    useEffect(S.connect.look, []);
    var need = !s.secure && s.browser !== "other", host = wifi[0], help = e("a", { href: "#", onClick: function (x) { x.preventDefault(); go("/stroker?tab=setup"); } }, T("Show me", "Zeig sie mir"));
    function wifiGo() { try { localStorage.setItem("stroker-wifi", host); } catch (x) { /* private window */ } return S.connect.wifi(host.trim().replace(/^\w+:\/\//, "").replace(/\/.*$/, "")); }
    return e("div", { className: "stk-connect" },
      s.phone && !E.devices.length && e("p", null, e(Btn, { c: "stk-wide", kind: "primary", i: "faMobileScreen", on: function () { go("/stroker?tab=phone"); } }, T("Control another browser", "Anderen Browser steuern"))),
      kinds.indexOf("ossm") < 0 && e("div", { className: "stk-way" }, e("b", null, "OSSM"), e("div", null,
        way("ossm", "Bluetooth", "faSatelliteDish", s.bluetooth, S.connect.ossm),
        !s.bluetooth && !need && e("small", null, s.browser === "firefox" ? T("Firefox has no Bluetooth. Open Stash in Opera for the OSSM.", "Firefox hat kein Bluetooth. Öffne Stash für die OSSM in Opera.") : T("This browser has no Bluetooth.", "Dieser Browser hat kein Bluetooth.")))),
      kinds.indexOf("tcode") < 0 && e("div", { className: "stk-way" }, e("b", null, "OSR2+"), e("div", null,
        way("usb", "USB", "faPlug", s.serial, S.connect.usb), way("radio", "Bluetooth", "faSatelliteDish", s.bluetooth, S.connect.radio),
        e(Btn, { small: true, i: "faWifi", off: !!busy[0], pressed: host !== null, on: function () { var h = ""; try { h = localStorage.getItem("stroker-wifi") || ""; } catch (x) { /* private window */ } wifi[1](host === null ? h : null); } }, T("Wi-Fi", "WLAN")),
        host !== null && e("form", { className: "stk-wifi", onSubmit: function (x) { x.preventDefault(); if (host.trim()) open("wifi", wifiGo)(); } },
          e("input", { className: "form-control text-input", placeholder: "tcode.local", value: host, autoFocus: true, "aria-label": T("Address of the OSR2+", "Adresse des OSR2+"), onChange: function (x) { wifi[1](x.target.value); } }), e(Btn, { small: true, kind: "primary", off: !host.trim() || !!busy[0], on: open("wifi", wifiGo) }, busy[0] === "wifi" ? "…" : T("Connect", "Verbinden"))))),
      need && e(Say, { kind: "warn" }, s.browser === "firefox" ? T("For USB, Firefox needs two settings first. ", "Für USB braucht Firefox zuerst zwei Einstellungen. ") : T("For Bluetooth and USB, " + s.name + " needs one setting first. ", "Für Bluetooth und USB braucht " + s.name + " zuerst eine Einstellung. "), help),
      bad[0] && e(Say, { kind: "bad" }, bad[0], gate[0] && " ", gate[0] && help),
      !E.devices.length && e("p", { className: "stk-small" }, e("a", { href: "#", onClick: function (x) { x.preventDefault(); open("demo", function () { return S.connect.demo("tcode"); })(); } }, T("Look around without a machine", "Ohne Gerät umsehen")), !s.phone && " · ",
        !s.phone && e("a", { href: "#", onClick: function (x) { x.preventDefault(); go("/stroker?tab=phone"); } }, T("Control another browser", "Anderen Browser steuern"))));
  }

  function Machine(p) {                                     // one line per machine
    var d = p.d, v = p.v, tone = { ready: "good", lost: "bad", error: "bad", idle: "", homing: "busy", knob0: "warn", connecting: "busy" }[d.status], again = useState("");
    async function back() {
      var x = E.devices.filter(function (y) { return y.id === d.id; })[0];
      again[1]("");
      try { await x.driver.again(); } catch (z) { again[1](S.whyNot(z)); x.driver.status = "lost"; E.changed(); }
    }
    return e("div", { className: "stk-machine" },
      e("div", { className: "stk-line" }, e("i", { className: cx("stk-dot", tone, d.moving && "live") }), e("b", null, d.name), e("small", { className: cx("grow stk-cut", tone === "bad" && "bad") }, statusText(d), d.share < 0.97 && d.moving ? T(" · knob " + Math.round(100 * d.share) + " %", " · Knopf " + Math.round(100 * d.share) + " %") : ""), e(Choose, { label: T("Profile", "Profil"), value: d.profile.id, items: v.s.profiles.filter(function (x) { return x.kind === d.kind; }).map(function (x) { return { v: x.id, t: x.name }; }), on: function (id) { v.do("use", { dev: d.id, id: id }); } }),
        !v.far && e("button", { type: "button", className: "stk-x", title: T("Disconnect", "Trennen"), "aria-label": T("Disconnect", "Trennen"), onClick: function () { E.remove(E.devices.filter(function (y) { return y.id === d.id; })[0]); } }, e(Ico, { i: "faXmark" }))),
      e(Say, { kind: tone === "bad" ? "bad" : tone === "busy" ? "" : "warn" }, d.note),
      d.status === "lost" && !v.far && e(Btn, { small: true, on: back }, T("Connect again", "Neu verbinden")),
      (d.status === "idle" || d.status === "error") && d.kind === "ossm" && e(Btn, { c: "stk-wide", kind: "primary", on: function () { v.do("ready", d.id); } }, T("Get ready", "Bereit machen")),
      d.status === "idle" && d.kind === "ossm" && !d.note && e(Say, { kind: "warn" }, T("It may first drive slowly through its whole travel to measure it. Keep the way clear and take nothing in yet.", "Sie fährt dabei vielleicht zuerst langsam ihren ganzen Weg ab, um ihn auszumessen. Halte den Weg frei und führe noch nichts ein.")),
      e(Say, { kind: "bad" }, again[0]));
  }

  // ------------------------------------------------------------ the controls
  function Limits(p) {
    var v = p.v, d = p.d, q = d.profile, size = (q.hi - q.lo) / 100 * q.travel, at = React.useMemo(function () { return function () { return p.v.at(d.id); }; }, [d.id, v.far]);
    function set(key) { return function (x) { v.do("profile", { dev: d.id, key: key, value: x }); }; }
    return e(React.Fragment, null,
      e(Range, { label: T("Stroke", "Hub"), value: [q.lo, q.hi], at: at, on: set("range"), under: "≈ " + Math.round(size) + " mm", title: T("The machine never goes beyond these two limits.", "Das Gerät geht nie über diese beiden Grenzen hinaus.") }),
      e(Slide, { label: T("Speed limit", "Tempolimit"), min: 1, max: 100, value: q.speed, on: set("speed"), show: function (x) { return x + " % · " + Math.round(q.top * x / 100) + " mm/s"; }, under: d.fastest ? T("at most " + d.fastest + " full strokes a minute", "höchstens " + d.fastest + " volle Stöße pro Minute") : "" }),
      e(Slide, { label: T("Acceleration", "Beschleunigung"), min: 5, max: 100, value: q.acc, on: set("acc"), show: function (x) { return x + " %"; }, title: T("How hard it may turn around. Low is soft.", "Wie hart es umkehren darf. Niedrig ist sanft.") }));
  }
  function Source(p) {
    var v = p.v, s = v.s, o = s.options, d = s.devices[0];
    function set(key) { return function (x) { v.do("option", { key: key, value: x }); }; }
    if (s.source === "stroker") return e(React.Fragment, null,
      e(Slide, { label: T("Tempo", "Tempo"), min: 5, max: 180, value: o.stroker.tempo, on: set("stroker.tempo"), show: function (x) { return x + T(" a minute", " pro Minute"); }, under: s.moving && s.real && s.real < o.stroker.tempo * 0.93 ? T("held back by your limits: " + s.real, "von deinen Limits gebremst: " + s.real) : "" }),
      e(Pick, { c: "wrap", label: T("Pattern", "Muster"), value: o.stroker.pattern, on: set("stroker.pattern"), items: patterns().map(function (x) { return { v: x[0], t: x[1], draw: e(Wave, { p: x[0] }) }; }) }),
      e(Slide, { label: T("Feel", "Gefühl"), min: -100, max: 100, step: 5, spare: 0, value: o.stroker.feel, on: set("stroker.feel"), show: function (x) { return !x ? T("the same both ways", "hin und zurück gleich") : x > 0 ? T("quick in, slow out", "schnell rein, langsam raus") : T("slow in, quick out", "langsam rein, schnell raus"); } }),
      e(Slide, { label: T("Variation", "Abwechslung"), min: 0, max: 100, step: 5, value: o.stroker.vary, on: set("stroker.vary"), show: function (x) { return x ? x + " %" : T("none", "keine"); } }),
      e(Check, { value: o.stroker.video, on: set("stroker.video") }, T("Only while a video plays", "Nur während ein Video läuft")));
    if (s.source === "script") return e(React.Fragment, null,
      d && e(Slide, { label: T("Timing", "Zeitversatz"), min: -500, max: 500, step: 10, spare: 0, value: d.profile.offset, on: function (x) { v.do("profile", { dev: (p.dev || d).id, key: "offset", value: x }); }, show: function (x) { return !x ? "0 ms" : Math.abs(x) + (x > 0 ? T(" ms later", " ms später") : T(" ms earlier", " ms früher")); } }),
      e("div", { className: "stk-row" }, e("div", { className: "stk-lab" }, e("span", null, T("Too fast for your limits", "Zu schnell für deine Limits")), e("b", null, d && s.moving ? Math.round(100 * Math.max.apply(null, s.devices.map(function (x) { return x.short; }))) + " %" : "")),
        e(Pick, { label: T("Too fast for your limits", "Zu schnell für deine Limits"), value: o.script.fit, on: set("script.fit"), items: [{ v: "shorter", t: T("Shorter strokes", "Kürzere Stöße") }, { v: "fewer", t: T("Fewer strokes", "Weniger Stöße") }] })),
      e(Check, { value: o.script.fill, on: set("script.fill") }, T("Slow strokes in long pauses", "Langsame Stöße in langen Pausen")));
    if (s.source === "beat") return e(React.Fragment, null,
      e(Pick, { label: T("What to follow", "Wonach"), value: o.beat.mode, on: set("beat.mode"), items: [{ v: "beat", t: T("Beat", "Takt") + (s.beat && s.beat.sure ? " · " + s.beat.bpm : "") }, { v: "loud", t: T("Loudness", "Lautstärke") }] }),
      s.beat && s.beat.loud ? e(Range, { label: T("Tempo from quiet to loud", "Tempo von leise bis laut"), value: [o.beat.from, o.beat.to], on: function (x) { v.do("option", { key: "beat.from", value: Math.max(5, x[0]) }); v.do("option", { key: "beat.to", value: x[1] }); }, left: T("quiet", "leise"), right: T("loud", "laut") }) : e(React.Fragment, null,
        e(Pick, { label: T("How often", "Wie oft"), value: String(o.beat.every), on: set("beat.every"), items: [{ v: "auto", t: T("fitting", "passend") }, { v: "0.5", t: "2×" }, { v: "1", t: T("every beat", "jeder Schlag") }, { v: "2", t: "½" }, { v: "4", t: "¼" }] }),
        e(Slide, { label: T("Loudness makes the strokes longer", "Lautstärke macht die Stöße länger"), min: 0, max: 100, step: 5, value: o.beat.loud, on: set("beat.loud"), show: function (x) { return x ? x + " %" : T("no", "nein"); } })));
    return e(Program, { v: v });
  }
  function Program(p) {
    var v = p.v, s = v.s, g = s.prog;
    return e(React.Fragment, null,
      e("div", { className: "stk-line" }, e(Choose, { label: T("Program", "Programm"), value: g ? g.id : s.options.program, items: s.programs.map(function (x) { return { v: x.id, t: x.name + " · " + mmss(x.s) }; }), on: function (id) { v.do("program", id); } }), !v.far && !g && e(Btn, { small: true, i: "faPen", title: T("Make your own", "Eigene machen"), on: function () { go("/stroker?tab=programs"); } })),
      g && e("div", { className: "stk-prog" },
        e("div", { className: "stk-lab" }, e("span", null, g.finish ? T("To the end", "Bis zum Schluss") : g.i + 1 + "/" + g.n + " · " + g.step), e("b", null, s.tempo + T(" a minute", " pro Minute"))),
        e("div", { className: "stk-bar" }, e("i", { style: { width: (g.finish ? 100 : 100 * Math.min(1, Math.max(0, g.done / g.s))) + "%" } })),
        e("small", null, g.finish ? T("Gets faster until you stop.", "Wird schneller, bis du anhältst.") : mmss(g.s - g.done) + T(" left", " übrig") + (g.next ? T(", then: ", ", dann: ") + g.next : "")),
        e("div", { className: "stk-line wrap" }, e(Btn, { small: true, i: "faForwardStep", off: g.i + 1 >= g.n, on: function () { v.do("step", 1); } }, T("Next", "Weiter")), e(Btn, { small: true, i: "faBackwardStep", off: !g.i, title: T("One step back", "Einen Schritt zurück"), on: function () { v.do("step", -1); } }),
          e(Btn, { small: true, on: function () { v.do("more", 60); } }, "+1 min"), e(Btn, { small: true, pressed: g.finish, kind: g.finish ? "primary" : "secondary", on: function () { v.do("finish"); } }, T("Finish now", "Jetzt zum Ende")), e(Btn, { small: true, on: function () { v.do("end"); } }, T("Quit", "Beenden")))));
  }
  function Control(p) {
    var v = p.v, s = v.s, pick = useState(null), dev, ready, may;
    if (!s) return e(Say, null, R.link === "lost" ? T("The other browser does not answer.", "Der andere Browser antwortet nicht.") : T("Connects …", "Verbindet …"));
    dev = s.devices.filter(function (d) { return d.id === pick[0]; })[0] || s.devices[0];
    ready = s.devices.some(function (d) { return d.status === "ready"; });
    may = ready && !(s.source === "script" && s.scene && !s.scene.script && !s.scene.loading) && !(s.source === "script" && !s.scene);
    return e("div", { className: "stk-control" },
      s.devices.map(function (d) { return e(Machine, { key: d.id, d: d, v: v }); }),
      !v.far && !s.devices.length && e(Connect, null),
      s.devices.length > 0 && e(React.Fragment, null,
        e("div", { className: "stk-go" },
          e(Btn, { kind: s.run ? "secondary" : "success", i: s.run ? "faPause" : "faPlay", off: !s.run && !may, on: function () { v.do(s.run ? "pause" : "start"); } }, s.run ? "Pause" : "Start"),
          e(Btn, { kind: "danger", i: "faStop", title: T("Stops everything at once. Key: Esc", "Hält sofort alles an. Taste: Esc"), on: function () { v.do("stop"); } }, "Stop"),
          s.run && (s.ease ? e(Btn, { on: function () { v.do("goon"); } }, T("Go on", "Weiter")) : e(Btn, { title: T("Stops, waits a little and comes back slowly. Key: B", "Hält an, wartet etwas und kommt langsam zurück. Taste: B"), on: function () { v.do("close"); } }, T("I'm close", "Ich bin nah dran")))),
        e(Pick, { c: "four", label: T("What to follow", "Wonach"), value: s.source, on: function (x) { v.do("source", x); }, items: [
          { v: "script", t: T("Script", "Skript"), i: "faWaveSquare", off: !(s.scene && s.scene.script) && s.source !== "script", title: s.scene && s.scene.script ? "" : T("Only on the page of a scene with a script", "Nur auf der Seite einer Szene mit Skript") },
          { v: "beat", t: T("Beat", "Takt"), i: "faMusic", title: T("Strokes to the sound of the video", "Stöße zum Ton des Videos") }, { v: "stroker", t: "Stroker", i: "faArrowsUpDown", title: T("Its own strokes, without a script", "Eigene Stöße, ohne Skript") }, { v: "session", t: T("Program", "Programm"), i: "faListOl", title: T("A whole session that runs by itself", "Eine ganze Sitzung, die von selbst abläuft") }] }),
        e(Say, { kind: s.note ? "warn" : "" }, waits(s)),
        s.devices.length > 1 && e(Pick, { label: T("Limits of", "Limits von"), value: dev.id, on: pick[1], items: s.devices.map(function (d) { return { v: d.id, t: d.name }; }) }),
        e(Limits, { v: v, d: dev, key: dev.id }),
        e(Source, { v: v, dev: dev }),
        v.far && s.scene && e("div", { className: "stk-line wrap" }, e(Btn, { small: true, i: s.scene.playing ? "faPause" : "faPlay", on: function () { v.do("video"); } }, "Video"), e(Btn, { small: true, on: function () { v.do("seek", -10); } }, "−10 s"), e(Btn, { small: true, on: function () { v.do("seek", 30); } }, "+30 s"), e("small", { className: "grow stk-cut" }, s.scene.title))),
      !v.far && s.devices.length === 1 && e("details", { className: "stk-more" }, e("summary", null, T("Connect another machine", "Weiteres Gerät verbinden")), e(Connect, null)));
  }

  // ------------------------------------------------------------ the floating panel
  function show(on) { ui.open = on === undefined ? !ui.open : on; try { sessionStorage.setItem("stroker-open", ui.open ? "1" : ""); } catch (x) { /* private window */ } E.changed(); }
  S.show = show;
  function Float() {
    var v = useView(), s = v.s, box = useRef(null), at = useState(function () { try { return JSON.parse(localStorage.getItem("stroker-place")) || null; } catch (x) { return null; } }), onPage = /\/stroker\/?$/.test(location.pathname), busy = s && (s.run || s.moving);
    function grab(x) {
      if (x.target.closest("button, a, select, input")) return;
      var r = box.current.getBoundingClientRect(), dx = x.clientX - r.left, dy = x.clientY - r.top, where;
      function move(y) { where = { x: Math.round(M.clamp(y.clientX - dx, 0, innerWidth - r.width)), y: Math.round(M.clamp(y.clientY - dy, 0, Math.max(0, innerHeight - 60))) }; at[1](where); }
      function up() { removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up); if (where) try { localStorage.setItem("stroker-place", JSON.stringify(where)); } catch (z) { /* private window */ } }
      addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
    }
    if (!ui.open || onPage) {                               // closed, but something runs: the stop button stays
      if (!busy || onPage) return null;
      return e("div", { className: "stk-pill" }, e("i", { className: "stk-dot good live" }), e("button", { type: "button", className: "stk-name", onClick: function () { show(true); } }, s.source === "script" ? T("Script", "Skript") : (s.tempo || (s.beat && s.beat.bpm) || "") + T(" a minute", " pro Minute")), e(Btn, { small: true, kind: "danger", i: "faStop", on: function () { v.do("stop"); } }, "Stop"));
    }
    var w = box.current ? box.current.offsetWidth : 340, h = box.current ? box.current.offsetHeight : 400, small = innerWidth < 576;
    return e("section", { className: "stk-dock", ref: box, "aria-label": "Stroker", style: !small && at[0] ? { left: M.clamp(at[0].x, 0, Math.max(0, innerWidth - w)), top: M.clamp(at[0].y, 0, Math.max(0, innerHeight - Math.min(h, innerHeight))), right: "auto", bottom: "auto" } : null },
      e("header", { onPointerDown: small ? null : grab }, e(Ico, { i: "faWaveSquare" }), e("b", null, "Stroker"), v.far && e("small", { className: "stk-cut" }, "→ " + v.far), e("span", { className: "grow" }),
        e("button", { type: "button", className: "stk-x", title: T("All settings", "Alle Einstellungen"), "aria-label": T("All settings", "Alle Einstellungen"), onClick: function () { if (document.fullscreenElement) document.exitFullscreen(); go("/stroker"); } }, e(Ico, { i: "faGear" })),
        e("button", { type: "button", className: "stk-x", title: T("Close. It goes on running.", "Schließen. Es läuft weiter."), "aria-label": T("Close", "Schließen"), onClick: function () { show(false); } }, e(Ico, { i: "faXmark" }))),
      e("div", { className: "stk-body" }, e(Control, { v: v })));
  }

  // ------------------------------------------------------------ the page
  function Page() {
    var v = useView(), loc = P.libraries.ReactRouterDOM.useLocation(), his = P.libraries.ReactRouterDOM.useHistory(), tab = new URLSearchParams(loc.search).get("tab") || "control";
    ui.history = his;
    useEffect(function () { var was = document.title; document.title = "Stroker | Stash"; return function () { document.title = was; }; }, []);
    function body() {
      if (tab === "machines") return e(Machines, { v: v });
      if (tab === "programs") return e(Programs, { v: v });
      if (tab === "phone") return e(Phone, { v: v });
      if (tab === "setup") return e(Setup, null);
      return e("div", { className: "stk-cols" }, e("div", { className: "stk-card" }, v.far && e("p", { className: "stk-line" }, e("span", { className: "grow" }, T("Controls ", "Steuert "), e("b", null, v.far), e("small", null, " · " + ({ direct: T("direct", "direkt"), slow: T("up to a second late", "bis zu einer Sekunde später"), lost: T("no answer", "keine Antwort") }[R.link] || T("connects …", "verbindet …")))), e(Btn, { small: true, on: R.leave }, T("Let go", "Loslassen"))), e(Control, { v: v })), !v.far && e(Keys, { v: v }));
    }
    return e("div", { className: "stk stk-page" },
      e("nav", { className: "nav nav-tabs", role: "tablist" }, [["control", T("Control", "Steuern")], ["machines", T("Machines", "Geräte")], ["programs", T("Programs", "Programme")], ["phone", T("Phone", "Handy")], ["setup", T("Setup", "Einrichten")]].map(function (x) {
        return e("a", { key: x[0], href: "?tab=" + x[0], role: "tab", "aria-selected": tab === x[0], className: cx("nav-item nav-link", tab === x[0] && "active"), onClick: function (y) { y.preventDefault(); his.replace("/stroker?tab=" + x[0]); } }, x[1]);
      })), body());
  }
  function Keys(p) {
    var v = p.v, o = v.s.options;
    function set(key) { return function (x) { v.do("option", { key: key, value: x }); }; }
    return e("div", { className: "stk-card" },
      e("h5", null, T("Break and comeback", "Pause und Wiederkommen")),
      e("p", { className: "stk-dim" }, T("“I'm close” stops the strokes, waits and then comes back slowly. In a program, the clock stands still meanwhile.", "„Ich bin nah dran“ hält die Stöße an, wartet und kommt dann langsam zurück. In einem Programm steht die Uhr so lange still.")),
      e(Slide, { label: T("Wait", "Warten"), min: 5, max: 180, step: 5, value: o.ease.hold, on: set("ease.hold"), show: function (x) { return x + " s"; } }),
      e(Slide, { label: T("Come back over", "Zurückkommen über"), min: 5, max: 180, step: 5, value: o.ease.ramp, on: set("ease.ramp"), show: function (x) { return x + " s"; } }),
      e("h5", null, T("Keys", "Tasten")),
      e("table", { className: "stk-keys" }, e("tbody", null, [["Esc", T("Stop at once, always and everywhere", "Sofort anhalten, immer und überall")], ["X", T("Start and pause", "Start und Pause")], ["B", T("“I'm close”", "„Ich bin nah dran“")], ["T", T("faster (tempo, or the speed limit of a script)", "schneller (Tempo, bei einem Skript das Tempolimit)")], [T("Shift+T", "Umschalt+T"), T("slower", "langsamer")]].map(function (x) { return e("tr", { key: x[0] }, e("td", null, e("kbd", null, x[0])), e("td", null, x[1])); }))),
      e(Check, { value: o.keys, on: set("keys") }, T("Use the keys X, B and T while a machine is connected", "Die Tasten X, B und T benutzen, solange ein Gerät verbunden ist")));
  }

  /* All settings of a profile, also those that one needs only once. */
  function Machines(p) {
    var v = p.v, far = v.far, list = far ? v.s ? v.s.devices.map(function (d) { return d.profile; }) : [] : E.profiles, pick = useState(null), q = list.filter(function (x) { return x.id === pick[0]; })[0], d, note = useState("");
    if (!q) q = (v.s && v.s.devices[0] && list.filter(function (x) { return x.id === v.s.devices[0].profile.id; })[0]) || list[0];
    if (!q) return e(Say, null, T("No machine is connected there.", "Dort ist kein Gerät verbunden."));
    d = v.s && v.s.devices.filter(function (x) { return x.profile.id === q.id; })[0];
    function set(key) { return function (x) { v.do("profile", { id: q.id, dev: d && d.id, key: key, value: x }); }; }
    function copy() { var n = Object.assign(JSON.parse(JSON.stringify(q)), { id: "p" + Date.now().toString(36), name: q.name + " 2" }); E.profiles.push(n); E.save("profiles"); pick[1](n.id); E.changed(); }
    function remove() { E.profiles = E.profiles.filter(function (x) { return x !== q; }); E.save("profiles"); pick[1](null); E.changed(); }
    async function measure() { note[1](T("Drives once slowly to both limits …", "Fährt einmal langsam zu beiden Grenzen …")); try { note[1](T("Its travel is " + await E.measure(E.devices.filter(function (x) { return x.id === d.id; })[0]) + " mm.", "Ihr Weg ist " + q.travel + " mm lang.")); } catch (x) { note[1](x.message); } }
    function number(key, label, unit, title) { return e("label", { className: "stk-num", title: title }, e("span", null, label), e("input", { type: "number", className: "form-control text-input", key: q.id + key + q[key], defaultValue: q[key], onBlur: function (x) { if (+x.target.value !== q[key]) set(key)(+x.target.value); }, onKeyDown: function (x) { if (x.key === "Enter") x.target.blur(); } }), e("span", null, unit)); }
    var axes = { R0: T("Twist", "Drehen"), R1: T("Roll (to the sides)", "Rollen (zur Seite)"), R2: T("Pitch (forwards and back)", "Nicken (vor und zurück)"), V0: T("Vibration", "Vibration"), L1: T("Surge (SR6)", "Vor und zurück schieben (SR6)"), L2: T("Sway (SR6)", "Seitlich schieben (SR6)") };
    return e("div", { className: "stk-cols" },
      e("div", { className: "stk-card" },
        e("div", { className: "stk-line wrap" }, e(Pick, { c: "wrap", label: T("Profile", "Profil"), value: q.id, on: pick[1], items: list.map(function (x) { return { v: x.id, t: x.name + " · " + (x.kind === "ossm" ? "OSSM" : "OSR2+") }; }) })),
        !far && e("div", { className: "stk-line wrap" }, e("input", { className: "form-control text-input stk-grow", value: q.name, maxLength: 40, "aria-label": T("Name", "Name"), onChange: function (x) { set("name")(x.target.value); } }), e(Btn, { small: true, i: "faCopy", on: copy }, T("Copy", "Kopieren")), e(Btn, { small: true, i: "faTrash", title: T("Delete this profile", "Dieses Profil löschen"), off: !!d || list.filter(function (x) { return x.kind === q.kind; }).length < 2, on: remove })),
        e(Range, { label: T("Stroke", "Hub"), value: [q.lo, q.hi], on: set("range"), under: "≈ " + Math.round((q.hi - q.lo) / 100 * q.travel) + " mm" }),
        e(Slide, { label: T("Speed limit", "Tempolimit"), min: 1, max: 100, value: q.speed, on: set("speed"), show: function (x) { return x + " % · " + Math.round(q.top * x / 100) + " mm/s"; } }),
        e(Slide, { label: T("Acceleration", "Beschleunigung"), min: 5, max: 100, value: q.acc, on: set("acc"), show: function (x) { return x + " %"; } }),
        d && d.hat && e(Slide, { label: T("Force limit (OSSM HAT)", "Kraftlimit (OSSM HAT)"), min: 5, max: 100, step: 5, value: q.force, on: set("force"), show: function (x) { return x >= 100 ? T("off", "aus") : x + " %"; } }),
        e(Slide, { label: T("Slow start", "Sanfter Start"), min: 0, max: 30, value: q.soft, on: set("soft"), show: function (x) { return x ? x + " s" : T("off", "aus"); }, title: T("After a start, speed and acceleration grow over this time.", "Nach einem Start wachsen Tempo und Beschleunigung über diese Zeit.") }),
        e(Slide, { label: T("Timing", "Zeitversatz"), min: -500, max: 500, step: 10, spare: 0, value: q.offset, on: set("offset"), show: function (x) { return !x ? "0 ms" : Math.abs(x) + (x > 0 ? T(" ms later", " ms später") : T(" ms earlier", " ms früher")); }, title: T("For scripts and the beat. Bluetooth headphones need “later”.", "Für Skripte und den Takt. Bluetooth-Kopfhörer brauchen „später“.") }),
        e("div", { className: "stk-row" }, e("div", { className: "stk-lab" }, e("span", null, T("In a pause", "In einer Pause"))), e(Pick, { c: "wrap", label: T("In a pause", "In einer Pause"), value: q.rest, on: set("rest"), items: [{ v: "hold", t: T("stay there", "stehen bleiben") }, { v: "out", t: T("go out", "nach außen") }, { v: "middle", t: T("middle", "Mitte") }, { v: "in", t: T("go in", "nach innen") }] })),
        q.milker && q.rest === "out" && e(Say, { kind: "warn" }, T("With a milker the sleeve can slip off like this. “Stay there” is safer.", "Beim Melken kann die Hülse so abrutschen. „Stehen bleiben“ ist sicherer.")),
        e(Check, { value: q.invert, on: set("invert") }, T("Turn the direction around (up in the script = in)", "Richtung umdrehen (oben im Skript = innen)")),
        q.kind === "ossm" && e(Check, { value: q.knob, on: set("knob") }, T("The knob on the OSSM limits the speed (safer)", "Der Knopf an der OSSM begrenzt das Tempo (sicherer)"))),
      e("div", { className: "stk-card" },
        d && e(React.Fragment, null, e("h5", null, T("Put on and take off", "Ansetzen und abnehmen")), e("p", { className: "stk-dim" }, T("Drives slowly. “All the way out” leaves your stroke limits, so use it only with nothing attached to you.", "Fährt langsam. „Ganz nach außen“ verlässt deine Hubgrenzen. Benutze es nur, wenn nichts an dir hängt.")),
          e("div", { className: "stk-line wrap" }, e(Btn, { off: d.status !== "ready", i: "faArrowUpFromBracket", on: function () { v.do("park", { dev: d.id, where: "out" }); } }, T("All the way out", "Ganz nach außen")), e(Btn, { off: d.status !== "ready", on: function () { v.do("park", { dev: d.id, where: "middle" }); } }, T("Middle of the stroke", "Mitte des Hubs")), e(Btn, { kind: "danger", i: "faStop", on: function () { v.do("stop"); } }, "Stop"))),
        q.kind === "tcode" && e(React.Fragment, null, e("h5", null, T("More axes", "Weitere Achsen")), e("p", { className: "stk-dim" }, T("They move along with the strokes. If there is a script for an axis next to the video (Video.roll.funscript), it is used instead.", "Sie bewegen sich mit den Stößen mit. Liegt neben dem Video ein Skript für eine Achse (Video.roll.funscript), wird das benutzt.")),
          Object.keys(axes).filter(function (k) { return q.axes && q.axes[k] || (d && d.axes && d.axes[k]); }).map(function (k) {
            var a = (q.axes || {})[k] || { on: false, amount: 30 };
            function put(x) { set("axis")({ id: k, set: x }); }
            return e("div", { key: k, className: "stk-axis" }, e(Check, { value: a.on, on: function (x) { put({ on: x }); } }, axes[k]), e(Slide, { label: T("Strength", "Stärke"), min: 0, max: 100, step: 5, value: a.amount, off: !a.on, on: function (x) { put({ amount: x }); }, show: function (x) { return x + " %"; } }), k[0] !== "V" && e(Check, { value: a.invert, off: !a.on, on: function (x) { put({ invert: x }); } }, T("Mirror", "Spiegeln")));
          })),
        e("h5", null, T("About the machine", "Über das Gerät")), e("p", { className: "stk-dim" }, q.kind === "ossm" ? T("These numbers turn percent into millimetres. If you have changed the top speed in your own firmware, enter it here.", "Diese Zahlen machen aus Prozent Millimeter. Hast du das Höchsttempo in deiner eigenen Firmware geändert, trag es hier ein.") : T("These numbers turn percent into millimetres.", "Diese Zahlen machen aus Prozent Millimeter.")),
        number("travel", T("Travel", "Weg"), "mm"), q.kind === "ossm" && d && !far && !d.demo && e("div", { className: "stk-line" }, e(Btn, { small: true, off: d.status !== "ready", on: measure }, T("Measure", "Ausmessen")), e("small", null, note[0])),
        number("top", T("Top speed", "Höchsttempo"), "mm/s"), number("hard", T("Top acceleration", "Höchste Beschleunigung"), "mm/s²")));
  }

  // ------------------------------------------------------------ programs
  function TempoLine(p) {                                   // tempo of a program over its time
    var W = 600, H = 120, all = p.steps.reduce(function (a, x) { return a + (+x.s || 1); }, 0), top = Math.max(60, Math.ceil(Math.max.apply(null, p.steps.map(function (x) { return Math.max(+x.a || 0, x.b === undefined ? 0 : +x.b); })) / 20) * 20), t = 0, line = [], tip = useState(null), marks = [];
    p.steps.forEach(function (x, i) {
      var a = 100 * t / all, b, y0 = 100 - 100 * x.a / top, y1 = 100 - 100 * (x.b === undefined ? x.a : x.b) / top;
      t += +x.s || 1; b = 100 * t / all;
      line.push(a + "," + y0, b + "," + y1);
      marks.push(e("rect", { key: i, x: a, y: 0, width: b - a, height: 100, className: cx("stk-hit", tip[0] === i && "on"), onPointerEnter: function () { tip[1](i); }, onPointerLeave: function () { tip[1](null); }, onClick: function () { if (p.on) p.on(i); } }));
    });
    var x = p.steps[tip[0]];
    return e("figure", { className: "stk-chart" }, e("figcaption", null, e("span", null, T("Tempo, strokes a minute", "Tempo, Stöße pro Minute")), e("b", null, x ? x.n + " · " + mmss(x.s) + " · " + x.a + (x.b !== undefined && x.b !== x.a ? " → " + x.b : "") : mmss(all))),
      e("div", { className: "stk-plot", style: { height: H } }, e("span", { className: "stk-y", style: { top: 0 } }, top), e("span", { className: "stk-y", style: { bottom: 0 } }, 0),
        e("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", role: "img", "aria-label": T("Tempo over the time of the program", "Tempo über die Zeit des Programms"), width: W }, e("line", { x1: 0, x2: 100, y1: 0.4, y2: 0.4, className: "stk-grid" }), e("line", { x1: 0, x2: 100, y1: 50, y2: 50, className: "stk-grid" }), marks, e("polygon", { points: "0,100 " + line.join(" ") + " 100,100", className: "stk-area" }), e("polyline", { points: line.join(" "), className: "stk-l1" }))),
      e("div", { className: "stk-x-axis" }, e("small", null, "0:00"), e("small", null, mmss(all))));
  }
  function Programs(p) {
    var all = E.allPrograms(), pick = useState(E.options.program), q = all.filter(function (x) { return x.id === pick[0]; })[0] || all[0], own = E.programs.indexOf(q) >= 0;
    function saved() { E.save("programs"); E.changed(); if (p.v.far) setTimeout(function () { p.v.do("reload"); }, 2500); }
    function copy() { var n = Object.assign(JSON.parse(JSON.stringify(q)), { id: "g" + Date.now().toString(36), name: q.name + " 2" }); E.programs.push(n); saved(); pick[1](n.id); }
    function change(i, key, x) { q.steps[i][key] = x; saved(); }
    function num(i, key, min, max, spare) { var st = q.steps[i], now = st[key] === undefined ? spare : st[key]; return !own ? now : e("input", { type: "number", className: "form-control text-input", min: min, max: max, key: q.id + i + key + now, defaultValue: now, "aria-label": key, onBlur: function (x) { var n = M.clamp(+x.target.value || 0, min, max); if (n !== now) change(i, key, n); } }); }
    return e("div", { className: "stk-card" },
      e(Pick, { c: "wrap", label: T("Program", "Programm"), value: q.id, on: pick[1], items: all.map(function (x) { return { v: x.id, t: x.name }; }) }),
      e("div", { className: "stk-line wrap" }, own ? e("input", { className: "form-control text-input stk-grow", value: q.name, maxLength: 60, "aria-label": T("Name", "Name"), onChange: function (x) { q.name = x.target.value; saved(); } }) : e("p", { className: "stk-dim grow" }, T("This program comes with the plugin. Copy it to change it.", "Dieses Programm gehört zum Plugin. Kopiere es, um es zu ändern.")),
        e(Btn, { small: true, i: "faCopy", on: copy }, T("Copy", "Kopieren")), own && e(Btn, { small: true, i: "faTrash", title: T("Delete this program", "Dieses Programm löschen"), on: function () { E.programs.splice(E.programs.indexOf(q), 1); saved(); pick[1](all[0].id); } })),
      e(TempoLine, { steps: q.steps }),
      e("div", { className: "stk-scroll" }, e("table", { className: "table stk-table" }, e("thead", null, e("tr", null, [T("Step", "Schritt"), T("Seconds", "Sekunden"), T("Tempo from", "Tempo von"), T("to", "bis"), T("Stroke from %", "Hub von %"), T("to %", "bis %"), T("Pattern", "Muster"), T("Feel", "Gefühl"), T("Variation", "Abwechslung"), ""].map(function (x, i) { return e("th", { key: i }, x); }))),
        e("tbody", null, q.steps.map(function (st, i) {
          return e("tr", { key: q.id + i }, e("td", null, !own ? st.n : e("input", { className: "form-control text-input", value: st.n, "aria-label": T("Step", "Schritt"), onChange: function (x) { change(i, "n", x.target.value); } })), e("td", null, num(i, "s", 5, 7200, 60)), e("td", null, num(i, "a", 3, 240, 30)), e("td", null, num(i, "b", 3, 240, st.a)), e("td", null, num(i, "lo", 0, 90, 0)), e("td", null, num(i, "hi", 10, 100, 100)),
            e("td", null, own ? e(Choose, { label: T("Pattern", "Muster"), value: st.pat || "steady", items: patterns().map(function (x) { return { v: x[0], t: x[1] }; }), on: function (x) { change(i, "pat", x); } }) : patterns().filter(function (x) { return x[0] === (st.pat || "steady"); })[0][1]), e("td", null, num(i, "feel", -100, 100, 0)), e("td", null, num(i, "vary", 0, 100, 0)),
            e("td", { className: "stk-acts" }, own && e(Btn, { small: true, i: "faArrowUp", off: !i, title: T("Up", "Nach oben"), on: function () { q.steps.splice(i - 1, 0, q.steps.splice(i, 1)[0]); saved(); } }), own && e(Btn, { small: true, i: "faXmark", off: q.steps.length < 2, title: T("Remove", "Entfernen"), on: function () { q.steps.splice(i, 1); saved(); } })));
        })))),
      own && e(Btn, { small: true, i: "faPlus", on: function () { var l = q.steps[q.steps.length - 1]; q.steps.push({ n: T("Step ", "Schritt ") + (q.steps.length + 1), s: 60, a: l.b === undefined ? l.a : l.b }); saved(); } }, T("Add a step", "Schritt hinzufügen")),
      e("p", { className: "stk-dim" }, T("Tempo is in strokes a minute. The stroke is a part of your own limits, so a program fits every machine.", "Das Tempo steht in Stößen pro Minute. Der Hub ist ein Teil deiner eigenen Grenzen, deshalb passt ein Programm zu jedem Gerät.")));
  }

  // ------------------------------------------------------------ the phone
  function Phone(p) {
    var v = p.v, ids = Object.keys(R.peers).sort(function (a, b) { return !!R.peers[b].machines - !!R.peers[a].machines; });
    useEffect(function () { R.look(true); return function () { R.look(false); }; }, []);
    return e("div", { className: "stk-cols" },
      e("div", { className: "stk-card" }, e("h5", null, T("Control another browser from here", "Von hier einen anderen Browser steuern")),
        v.far ? e("p", { className: "stk-line" }, e("span", { className: "grow" }, T("This browser controls ", "Dieser Browser steuert "), e("b", null, v.far)), e(Btn, { small: true, on: R.leave }, T("Let go", "Loslassen")))
          : ids.length ? ids.map(function (id) { var x = R.peers[id]; return e("p", { key: id, className: "stk-line" }, e("span", { className: "grow" }, e("b", null, x.name), e("small", null, " · " + (x.machines || T("no machine yet", "noch kein Gerät")))), e(Btn, { kind: "primary", on: function () { R.join(id); go("/stroker"); } }, T("Control", "Steuern"))); })
            : e("p", { className: "stk-dim" }, T("Looking … No browser is ready for it yet.", "Sucht … Noch ist kein Browser dafür bereit.")),
        e("p", { className: "stk-dim" }, T("Open this page on the phone. It needs no app and no setting, only the same Stash.", "Öffne diese Seite auf dem Handy. Es braucht keine App und keine Einstellung, nur dasselbe Stash."))),
      e("div", { className: "stk-card" }, e("h5", null, T("Let the phone control this browser", "Das Handy diesen Browser steuern lassen")),
        e(Check, { value: R.on, on: R.serve }, T("Allow it in this browser", "In diesem Browser erlauben")), R.guests > 0 && e(Say, null, T("Connected: ", "Verbunden: ") + R.guests),
        e("p", { className: "stk-dim" }, T("Switch it on in the browser that is connected to the machines. Everybody who is logged in to this Stash can control them then.", "Schalte es in dem Browser ein, der mit den Geräten verbunden ist. Jeder, der in diesem Stash angemeldet ist, kann sie dann steuern.")),
        e(Check, { value: E.options.remoteStop, on: function (x) { E.do("option", { key: "remoteStop", value: x }); } }, T("Pause when the phone is gone (also when its screen turns off)", "Anhalten, wenn das Handy weg ist (auch wenn sein Bildschirm ausgeht)"))));
  }

  // ------------------------------------------------------------ setup and help
  function Copy(p) {
    var done = useState(false), box = useRef(null);
    function copy() {
      var r = document.createRange(), s = getSelection();
      r.selectNodeContents(box.current); s.removeAllRanges(); s.addRange(r);
      if (navigator.clipboard) navigator.clipboard.writeText(p.children).catch(function () {}); else document.execCommand("copy");
      done[1](true); setTimeout(function () { done[1](false); }, 1500);
    }
    return e("span", { className: "stk-copy" }, e("code", { ref: box }, p.children), e("button", { type: "button", onClick: copy, title: T("Copy", "Kopieren"), "aria-label": T("Copy", "Kopieren") }, e(Ico, { i: done[0] ? "faCheck" : "faCopy" })));
  }
  function Setup() {
    var s = S.support(), which = useState(s.browser === "firefox" ? "firefox" : "opera");
    function Yes(p) { return e("li", { className: p.ok ? "good" : "bad" }, e(Ico, { i: p.ok ? "faCheck" : "faXmark" }), " ", p.children); }
    return e("div", { className: "stk-cols" },
      e("div", { className: "stk-card" }, e("h5", null, T("This browser: ", "Dieser Browser: ") + s.name),
        e("ul", { className: "stk-yes" }, e(Yes, { ok: s.bluetooth }, T("Bluetooth: OSSM, OSR2+", "Bluetooth: OSSM, OSR2+")), e(Yes, { ok: s.serial }, T("USB: OSR2+", "USB: OSR2+")), e(Yes, { ok: true }, T("Wi-Fi: OSR2+ with the firmware TCodeESP32", "WLAN: OSR2+ mit der Firmware TCodeESP32"))),
        e("p", null, s.bluetooth && s.serial ? T("Everything is ready.", "Alles ist bereit.") : s.secure && s.browser === "firefox" ? T("Firefox trusts this address. If it asks for a port when you press USB, the second setting is there, too.", "Firefox traut dieser Adresse. Fragt es nach einem Anschluss, wenn du auf USB drückst, ist auch die zweite Einstellung da.") : s.secure ? T("The setting is there. What is still missing, this browser cannot do.", "Die Einstellung ist gesetzt. Was noch fehlt, kann dieser Browser nicht.") : T("Browsers allow Bluetooth and USB only on https pages. Stash runs without https, so tell the browser once that it may trust this address:", "Browser erlauben Bluetooth und USB nur auf https-Seiten. Stash läuft ohne https, also sag dem Browser einmal, dass er dieser Adresse trauen darf:")),
        e(Pick, { label: "Browser", value: which[0], on: which[1], items: [{ v: "opera", t: T("Opera, Chrome, Edge", "Opera, Chrome, Edge") }, { v: "firefox", t: "Firefox" }] }),
        which[0] === "firefox" ? e("ol", null,
          e("li", null, T("Open this in a new tab and confirm the warning: ", "Öffne das in einem neuen Tab und bestätige die Warnung: "), e(Copy, null, "about:config")),
          e("li", null, T("Search for ", "Suche nach "), e(Copy, null, "dom.securecontext.allowlist"), T(". It is not there yet: choose “String”, press the plus sign, enter this and confirm (several addresses: separated by commas): ", ". Den Eintrag gibt es noch nicht: Wähle „String“, drücke auf das Pluszeichen, trag das ein und bestätige (mehrere Adressen: mit Kommas getrennt): "), e(Copy, null, location.hostname)),
          e("li", null, T("Search for ", "Suche nach "), e(Copy, null, "dom.webserial.gated"), T(" and press the button with the arrows, so that it says “false”. Otherwise Firefox gives USB only to https pages.", " und drücke auf den Knopf mit den Pfeilen, sodass dort „false“ steht. Sonst gibt Firefox USB nur an https-Seiten.")),
          e("li", null, T("Reload Stash. When you connect, Firefox shows a list of the ports and you choose yours.", "Lade Stash neu. Beim Verbinden zeigt Firefox eine Liste der Anschlüsse, und du wählst deinen aus.")),
          e("li", null, T("Firefox has no Bluetooth. Use Opera for the OSSM.", "Firefox hat kein Bluetooth. Nimm für die OSSM Opera."))) : e("ol", null,
          e("li", null, T("Open this in a new tab: ", "Öffne das in einem neuen Tab: "), e(Copy, null, ({ opera: "opera", edge: "edge" }[s.browser] || "chrome") + "://flags/#unsafely-treat-insecure-origin-as-secure")),
          e("li", null, T("Enter this into the field (several addresses: separated by commas) and choose “Enabled”: ", "Trag das in das Feld ein (mehrere Adressen: mit Kommas getrennt) und wähle „Aktiviert“: "), e(Copy, null, location.origin)),
          e("li", null, T("Press the button for restarting the browser at the bottom.", "Drück unten auf den Knopf zum Neustarten des Browsers."))),
        e("p", { className: "stk-dim" }, T("The setting counts only for the addresses in it. If you open Stash under several addresses, enter all of them.", "Die Einstellung gilt nur für die eingetragenen Adressen. Wenn du Stash unter mehreren Adressen öffnest, trag alle ein."))),
      e("div", { className: "stk-card" }, e("h5", null, T("Safety", "Sicherheit")), e("ul", null,
          e("li", null, T("Keep the power switch of the machine within reach. A browser can hang, and no program replaces the switch.", "Hab den Netzschalter des Geräts in Reichweite. Ein Browser kann hängen, und kein Programm ersetzt den Schalter.")),
          e("li", null, T("Begin with a short stroke and a low speed limit, and try new settings without your body first.", "Fang mit kurzem Hub und niedrigem Tempolimit an, und probier neue Einstellungen zuerst ohne deinen Körper aus.")),
          e("li", null, T("Esc stops everything, on every page. Without new commands from the page, both machines stop after the running stroke.", "Esc hält auf jeder Seite alles an. Ohne neue Befehle von der Seite bleiben beide Geräte nach dem laufenden Stoß stehen."))),
        e("h5", null, T("If something does not work", "Wenn etwas nicht geht")), e("ul", null,
          e("li", null, T("OSSM not in the list: it talks to one program at a time. Close its app or remote, and look whether its menu is open.", "OSSM nicht in der Liste: Sie spricht nur mit einem Programm. Schließ ihre App oder Fernbedienung, und schau, ob ihr Menü offen ist.")),
          e("li", null, T("OSSM ready, but still: its knob limits the speed. Turn it up.", "OSSM bereit, bewegt sich aber nicht: Ihr Knopf begrenzt das Tempo. Dreh ihn auf.")),
          e("li", null, T("OSR2+ not to be opened: another program holds the port (MultiFunPlayer, Arduino).", "OSR2+ lässt sich nicht öffnen: Ein anderes Programm hält den Anschluss (MultiFunPlayer, Arduino).")),
          e("li", null, T("Movement too early or too late: slider “Timing”.", "Bewegung zu früh oder zu spät: Regler „Zeitversatz“.")))));
  }

  // ------------------------------------------------------------ the tab of a scene
  function useWidth() { var r = useRef(null), w = useState(0); useEffect(function () { var o = new ResizeObserver(function (x) { w[1](Math.round(x[0].contentRect.width)); }); if (r.current) o.observe(r.current); return function () { o.disconnect(); }; }, []); return [r, w[0]]; }
  /* How fast the script is over the whole scene, against the speed limit. A click jumps there. */
  function Pace(p) {
    var w = useWidth(), n = Math.max(20, Math.floor(w[1] / 4)), q = p.q, r = React.useMemo(function () { return w[1] ? E.pace(q, n) : null; }, [w[1], n, q.id, q.lo, q.hi, q.speed, q.acc, q.travel, q.top, q.hard, p.mark]), tip = useState(null), head = useRef(null), H = 84, top, y, line;
    useEffect(function () { var id = setInterval(function () { if (head.current && r) head.current.style.left = 100 * M.clamp(E.time() / r.length, 0, 1) + "%"; }, 200); return function () { clearInterval(id); }; }, [r]);
    if (!r) return e("figure", { className: "stk-chart", ref: w[0], style: { height: H + 40 } });
    top = Math.max(r.limit * 1.15, Math.max.apply(null, r.parts) * 1.05, 10); y = function (x) { return H - H * x / top; };
    line = r.parts.map(function (x, i) { return ((i + 0.5) * w[1] / n).toFixed(1) + "," + y(x).toFixed(1); });
    function where(x) { var b = x.currentTarget.getBoundingClientRect(); return M.clamp((x.clientX - b.left) / b.width, 0, 0.9999); }
    var at = tip[0];
    return e("figure", { className: "stk-chart", ref: w[0] },
      e("figcaption", null, e("span", null, T("Speed of the script in your stroke, mm/s", "Tempo des Skripts in deinem Hub, mm/s")), e("b", null, at === null ? "Ø " + Math.round(r.average) : Math.round(r.parts[Math.floor(at * n)]) + T(" at ", " bei ") + mmss(at * r.length / 1000))),
      e("div", { className: "stk-plot", style: { height: H }, tabIndex: 0, role: "slider", "aria-label": T("Jump in the video", "Im Video springen"), "aria-valuemin": 0, "aria-valuemax": Math.round(r.length / 1000), "aria-valuenow": Math.round(E.time() / 1000), onPointerMove: function (x) { tip[1](where(x)); }, onPointerLeave: function () { tip[1](null); }, onClick: function (x) { p.seek(where(x) * r.length / 1000); },
        onKeyDown: function (x) { if (x.key === "ArrowRight" || x.key === "ArrowLeft") { x.preventDefault(); x.stopPropagation(); p.seek(Math.max(0, E.time() / 1000 + (x.key === "ArrowRight" ? 10 : -10))); } } },
        e("svg", { width: w[1], height: H, "aria-hidden": true }, e("polygon", { points: "0," + H + " " + line.join(" ") + " " + w[1] + "," + H, className: "stk-area script" }), e("polyline", { points: line.join(" "), className: "stk-l2" }), e("line", { x1: 0, x2: w[1], y1: y(r.limit), y2: y(r.limit), className: "stk-limit" })),
        e("span", { className: "stk-lim", style: y(r.limit) > 18 ? { bottom: H - y(r.limit) + 1 } : { top: y(r.limit) + 1 } }, T("your limit ", "dein Limit ") + Math.round(r.limit)), e("i", { className: "stk-head", ref: head }), at !== null && e("i", { className: "stk-cross", style: { left: 100 * at + "%" } })),
      e("div", { className: "stk-x-axis" }, e("small", null, "0:00"), e("small", null, mmss(r.length / 1000))),
      e("p", { className: "stk-dim" }, T(r.strokes + " strokes, the fastest with " + Math.round(r.top) + " mm/s. ", r.strokes + " Stöße, die schnellsten mit " + Math.round(r.top) + " mm/s. "), r.fast > 0.005 ? T(Math.max(1, Math.round(100 * r.fast)) + " % are too fast for your limits.", Math.max(1, Math.round(100 * r.fast)) + " % sind zu schnell für deine Limits.") : T("All of them are within your limits.", "Alle liegen in deinen Limits.")),
      e("details", { className: "stk-more" }, e("summary", null, T("As a table", "Als Tabelle")), e("table", { className: "table stk-table" }, e("thead", null, e("tr", null, e("th", null, T("Time", "Zeit")), e("th", null, "mm/s"))), e("tbody", null, Array.from({ length: 20 }, function (_, i) { var a = Math.floor(i * n / 20), b = Math.max(a + 1, Math.floor((i + 1) * n / 20)), z = r.parts.slice(a, b); return e("tr", { key: i }, e("td", null, mmss(i * r.length / 20000)), e("td", null, Math.round(z.reduce(function (k, l) { return k + l; }, 0) / z.length))); })))));
  }
  /* The next seconds: what the script wants and what the machine makes of it. */
  function Curve(p) {
    var box = useRef(null), w = useWidth(), H = 110;
    useEffect(function () {
      var c = box.current, id = 0, last = 0, g, W = w[1], k = window.devicePixelRatio || 1, FROM = -1000, TO = 7000;
      if (!c || !W) return undefined;
      c.width = W * k; c.height = H * k; g = c.getContext("2d");
      function draw(now) {
        id = requestAnimationFrame(draw);
        if (now - last < 45 || document.hidden) return;
        last = now;
        var dev = E.devices[0], r = E.preview(dev, TO + 500), m = E.time(), i, a, b, u;
        function X(t) { return W * (t - m - FROM) / (TO - FROM); }
        function Y(x) { return 6 + (H - 12) * (1 - x); }
        g.setTransform(k, 0, 0, k, 0, 0); g.clearRect(0, 0, W, H);
        if (!r) return;
        g.lineWidth = 1; g.strokeStyle = "#4a5f6f"; g.beginPath(); g.moveTo(0, Y(r.lo) + 0.5); g.lineTo(W, Y(r.lo) + 0.5); g.moveTo(0, Y(r.hi) + 0.5); g.lineTo(W, Y(r.hi) + 0.5); g.stroke();
        g.lineWidth = 2; g.lineJoin = g.lineCap = "round"; g.strokeStyle = "#e76624"; g.beginPath();
        for (i = Math.max(0, M.after(r.pts, m + FROM - r.shift) - 1), a = 0; i < r.pts.length; i++) { b = r.pts[i]; u = r.lo + (r.invert ? 1 - b.p : b.p) * (r.hi - r.lo); g[a++ ? "lineTo" : "moveTo"](X(b.t + r.shift), Y(u)); if (b.t + r.shift > m + TO) break; }
        g.stroke();
        g.strokeStyle = "#338ced"; g.beginPath();
        r.path.forEach(function (q, j) { if (!j) { g.moveTo(X(q.t), Y(q.x)); return; } a = r.path[j - 1]; for (u = 1; u <= 8; u++) g.lineTo(X(a.t + (q.t - a.t) * u / 8), Y(a.x + (q.x - a.x) * M.glide(u / 8, Math.abs(q.x - a.x), q.t - a.t, r.a))); });
        g.stroke();
        g.lineWidth = 1; g.strokeStyle = "#f5f8fa"; g.beginPath(); g.moveTo(X(m) + 0.5, 0); g.lineTo(X(m) + 0.5, H); g.stroke();
      }
      id = requestAnimationFrame(draw);
      return function () { cancelAnimationFrame(id); };
    }, [w[1]]);
    return e("figure", { className: "stk-chart", ref: w[0] }, e("figcaption", null, e("span", null, T("The next seconds", "Die nächsten Sekunden")), e("span", { className: "stk-legend" }, e("i", { className: "s2" }), T("script", "Skript"), e("i", { className: "s1" }), T("machine", "Gerät"))),
      e("canvas", { ref: box, style: { width: "100%", height: H }, role: "img", "aria-label": T("Curve of the script and of the machine", "Kurve des Skripts und des Geräts") }), e("div", { className: "stk-x-axis" }, e("small", { style: { marginLeft: "12.5%", transform: "translateX(-50%)" } }, T("now", "jetzt")), e("small", null, "+7 s")));
  }
  function Panel(p) {
    useTick();
    var s = E.scene, note = useState(""), file = useRef(null), dev = E.devices[0], q = dev ? E.profileOf(dev) : E.profile(E.options.use.tcode) || E.profiles[0], own = s && s.own, main;
    if (!s || s.id !== p.scene.id) return e(Say, null, T("Waits for the player …", "Wartet auf den Player …"));
    main = (E.files || []).filter(function (f) { return !f.axis; });
    function put(x) { Object.assign(own, x); s.touched = true; E.changed(); }
    async function keep() { try { await E.keepOwn(); s.touched = false; note[1](T("Saved with this scene.", "Bei dieser Szene gespeichert.")); } catch (x) { note[1](x.message); } }
    async function next() {                                 // the opened file becomes the script of the scene
      try {
        await E.keepScript(); note[1](T("Saved next to the video. Stash shows it after its scan.", "Neben dem Video gespeichert. Stash zeigt es nach seinem Scan an."));
      } catch (x) { note[1](x.message); }
    }
    function load(x) { var f = x.target.files[0]; if (!f) return; f.text().then(function (t) { E.open(t, f.name); note[1](""); }).catch(function (y) { note[1](y.message); }); x.target.value = ""; }
    return e("div", { className: "stk stk-tab" },
      e("div", { className: "stk-line wrap" }, e(Btn, { kind: "primary", i: "faWaveSquare", on: function () { show(true); } }, dev ? T("Control", "Steuern") : T("Connect a machine", "Gerät verbinden")),
        main.length > 1 && e(Choose, { label: T("Script", "Skript"), value: E.script && E.script.name || main[0].name, items: main.map(function (f) { return { v: f.name, t: f.version || T("Main script", "Hauptskript") }; }), on: function (x) { E.pick(x).catch(function (y) { note[1](y.message); }); own.script = x === main[0].name ? undefined : x; s.touched = true; } }),
        e("input", { ref: file, type: "file", accept: ".funscript,.json", hidden: true, onChange: load }), e(Btn, { small: true, i: "faFolderOpen", on: function () { file.current.click(); } }, T("Open a script …", "Skript öffnen …")),
        E.script && E.script.local && !s.interactive && e(Btn, { small: true, i: "faFloppyDisk", on: next }, T("Keep it next to the video", "Neben dem Video behalten"))),
      e(Say, { kind: s.trouble ? "bad" : "" }, s.trouble || note[0] || (s.loading ? T("Loads the script …", "Lädt das Skript …") : "")),
      !E.script && !s.loading && e("p", { className: "stk-dim" }, T("This scene has no script. The machine can follow the sound instead, run its own strokes or a program.", "Diese Szene hat kein Skript. Das Gerät kann stattdessen dem Ton folgen, eigene Stöße machen oder ein Programm fahren.")),
      !E.script && !s.loading && e("div", { className: "stk-line wrap" }, e(Btn, { small: true, i: "faMusic", pressed: E.source === "beat", on: function () { E.do("source", "beat"); show(true); } }, T("Follow the beat", "Dem Takt folgen")), e(Btn, { small: true, i: "faArrowsUpDown", pressed: E.source === "stroker", on: function () { E.do("source", "stroker"); show(true); } }, "Stroker"), e(Btn, { small: true, i: "faListOl", pressed: E.source === "session", on: function () { E.do("source", "session"); show(true); } }, T("Program", "Programm"))),
      E.script && e(Pace, { q: q, seek: p.seek, mark: [E.script.id, own.lo, own.hi, own.speed].join() }),
      (E.script && E.source === "script" || (E.source === "beat" && E.beat && E.beat.sure !== null)) && e(Curve, null),
      E.script && Object.keys(E.script.axes).length > 1 && e("p", { className: "stk-dim" }, T("Scripts for more axes: ", "Skripte für weitere Achsen: ") + Object.keys(E.script.axes).filter(function (k) { return k !== "L0"; }).join(", ")),
      e("h5", null, T("Only for this scene", "Nur für diese Szene")),
      e(Slide, { label: T("Timing", "Zeitversatz"), min: -1000, max: 1000, step: 10, spare: 0, value: own.offset || 0, on: function (x) { put({ offset: x }); }, show: function (x) { return !x ? "0 ms" : Math.abs(x) + (x > 0 ? T(" ms later", " ms später") : T(" ms earlier", " ms früher")); } }),
      e(Range, { label: T("Part of your stroke", "Teil deines Hubs"), value: [own.lo || 0, own.hi === undefined ? 100 : own.hi], on: function (x) { put({ lo: x[0], hi: x[1] }); } }),
      e(Slide, { label: T("Part of your speed limit", "Teil deines Tempolimits"), min: 10, max: 100, step: 5, value: own.speed || 100, on: function (x) { put({ speed: x }); }, show: function (x) { return x + " %"; } }),
      e("div", { className: "stk-line" }, e("span", { className: "grow stk-dim" }, T("Begin with", "Beginnen mit")), e(Choose, { label: T("Begin with", "Beginnen mit"), value: own.source || "", items: [{ v: "", t: T("the script, if there is one", "dem Skript, falls es eins gibt") }, { v: "beat", t: T("the beat", "dem Takt") }, { v: "stroker", t: "Stroker" }, { v: "session", t: T("a program", "einem Programm") }], on: function (x) { put({ source: x || undefined }); } })),
      e("div", { className: "stk-line wrap" }, e(Btn, { small: true, kind: s.touched ? "primary" : "secondary", off: !s.touched, i: "faFloppyDisk", on: keep }, T("Keep for this scene", "Für diese Szene behalten")), (own.offset || own.lo || (own.hi !== undefined && own.hi < 100) || own.speed < 100 || own.source || own.script) && e(Btn, { small: true, on: function () { s.own = {}; s.touched = true; E.changed(); } }, T("Back to normal", "Zurück auf normal"))));
  }
  function Hook(p) {                                        // tells the engine which scene is open
    useEffect(function () {
      E.attach(p.scene);
      var id = setInterval(function () { button(E.player()); }, 700);
      return function () { clearInterval(id); E.detach(p.scene.id); };
    }, [p.scene.id, p.scene.interactive]);
    return null;
  }
  function button(pl) {                                     // in the control bar of the player
    var bar = pl && pl.controlBar && pl.controlBar.el(), b;
    if (!bar || bar.querySelector(".stk-vjs")) return;
    b = document.createElement("button");
    b.type = "button"; b.className = "vjs-control vjs-button stk-vjs"; b.title = "Stroker"; b.setAttribute("aria-label", "Stroker");
    b.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 17V7h7v10h6V7h7" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/></svg>';
    b.addEventListener("click", function (x) { x.stopPropagation(); show(); });
    bar.insertBefore(b, bar.querySelector(".vjs-fullscreen-control"));
  }

  // ------------------------------------------------------------ into Stash
  function Entry() {
    var v = useView(), s = v.s, his = P.libraries.ReactRouterDOM.useHistory(), bad = s && s.devices.some(function (d) { return /lost|error/.test(d.status) || (d.note && d.status !== "homing"); }), tone = !s || !s.devices.length ? "" : bad ? "warn" : s.moving ? "good live" : "good";
    ui.history = his;
    return e("button", { type: "button", className: "nav-utility btn minimal d-flex align-items-center stk-nav", title: "Stroker", "aria-label": "Stroker", onClick: function () { if (/\/stroker\/?$/.test(location.pathname)) his.goBack(); else show(); } }, e(Ico, { i: "faWaveSquare" }), tone && e("i", { className: "stk-dot " + tone }));
  }
  P.patch.before("MainNavBar.UtilityItems", function (props) { return [Object.assign({}, props, { children: [e(Entry, { key: "stroker" })].concat(props.children || []) })]; });
  P.patch.after("ScenePlayer", function (props) { return e(React.Fragment, null, arguments[arguments.length - 1], e(Hook, { key: "stroker", scene: props.scene })); });
  function Tab() { return e("div", { className: "nav-item" }, e(B.Nav.Link, { eventKey: KEY }, "Stroker")); }
  P.patch.before("ScenePage.Tabs", function (props) { return [Object.assign({}, props, { children: [].concat(props.children || [], [e(Tab, { key: KEY })]) })]; });
  P.patch.before("ScenePage.TabContent", function (props) {
    return [Object.assign({}, props, { children: [].concat(props.children || [], [e(B.Tab.Pane, { key: KEY, eventKey: KEY, mountOnEnter: true, unmountOnExit: true }, e(Panel, { scene: props.scene, seek: props.setTimestamp }))]) })];
  });
  P.register.route("/stroker", Page);

  var box = document.createElement("div"), touched = 0;
  box.className = "stk stk-float";
  document.body.appendChild(box);
  // inside the fullscreen player, its own keys and clicks must not see what happens in the panel
  ["click", "dblclick", "mousedown", "touchstart", "touchend", "pointerdown", "keydown", "keyup", "wheel"].forEach(function (n) { box.addEventListener(n, function (x) { x.stopPropagation(); }, { passive: true }); });
  try { ui.open = sessionStorage.getItem("stroker-open") === "1"; } catch (x) { /* private window */ }
  P.ReactDOMClient.createRoot(box).render(e(Float));

  /* The emergency stop: the machines of this page, the ones that it controls elsewhere, and the ones of other tabs. */
  var air = window.BroadcastChannel ? new BroadcastChannel("stroker") : null;
  function moves() { return E.run || E.any || E.devices.some(function (y) { return y.park; }); }
  function halt() { if (moves()) E.do("stop"); if (R.view) R.view.do("stop"); if (air) air.postMessage("stop"); }
  if (air) air.onmessage = function () { if (moves()) E.do("stop"); };
  document.addEventListener("fullscreenchange", function () {
    var full = document.fullscreenElement;
    (full && full.tagName !== "VIDEO" ? full : document.body).appendChild(box);
    // Browsers keep Esc for themselves in fullscreen. Fullscreen that ends without a click or another key has been ended with it
    if (!full && performance.now() - touched > 600) halt();
    E.changed();
  });
  window.addEventListener("pointerdown", function () { touched = performance.now(); }, true);
  window.addEventListener("keydown", function (x) {
    var v = R.view || E, t = x.target, s, d;
    if (x.key === "Escape") return halt();
    touched = performance.now();
    if (x.ctrlKey || x.altKey || x.metaKey || (t && (/^(TEXTAREA|SELECT)$/.test(t.tagName) || (t.tagName === "INPUT" && !/^(range|checkbox|radio)$/.test(t.type)) || t.isContentEditable))) return;
    if (!(R.view || E.devices.length) || !E.options.keys) return;
    s = R.view ? R.view.state() : E.state(); d = s && s.devices[0];
    if (!d) return;
    if (x.key === "x") v.do(s.run ? "pause" : "start");
    else if (x.key === "b") v.do(s.ease ? "goon" : "close");
    else if (x.key === "t" || x.key === "T") {
      if (s.source === "stroker") v.do("option", { key: "stroker.tempo", value: M.clamp(s.options.stroker.tempo + (x.key === "t" ? 5 : -5), 5, 180) });
      else s.devices.forEach(function (y) { v.do("profile", { dev: y.id, key: "speed", value: M.clamp(y.profile.speed + (x.key === "t" ? 5 : -5), 1, 100) }); });
    } else return;
    x.stopPropagation(); x.preventDefault();
  }, true);

  E.load().catch(function () { E.loaded = false; }).then(function () { try { if (localStorage.getItem("stroker-remote")) R.serve(true); } catch (x) { /* private window */ } });
})();
