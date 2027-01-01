/* CWG - Stash UI (plain JS, no build step).
 * Page /cwg: suggestions, editor, cutouts, captions, gallery, the wallpaper of the day and settings. And the button on Stash's own pictures.
 * Every tab has a file of its own. Each adds a function to window.CwgParts that gets the helpers from here (the kit) and returns
 * { page(box), foot(bar), key(k, e), tick(), hide() } - everything apart from page is optional.
 * Stash sends all files as one script; this one comes last. */
(function () {
  "use strict";

  var PLUGIN_ID = "cwg", ROUTE = "/cwg", DEFAULT_PORT = 9994;

  // ------------------------------------------------------------ helpers
  function h(tag, attrs) {
    var el = document.createElement(tag);
    attrs = attrs || {};
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "style") el.style.cssText = v;
      else if (k.indexOf("on") === 0 && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked" || k === "disabled") el[k] = !!v;
      else el.setAttribute(k, v === true ? "" : v);
    });
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return el;
    if (Array.isArray(c)) c.forEach(function (x) { add(el, x); });
    else el.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
    return el;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  /* One of the icons Stash itself uses; the text if this Stash does not have it. */
  function icon(name, text) {
    var L = window.PluginApi && window.PluginApi.libraries && window.PluginApi.libraries.FontAwesomeSolid, d = L && L["fa" + name] && L["fa" + name].icon;
    if (!d) return document.createTextNode(text || "");
    return svg("0 0 " + d[0] + " " + d[1], [["path", { d: [].concat(d[4]).join(" "), fill: "currentColor" }]], "cwg-ic");
  }
  function svg(box, parts, cls) {
    var ns = "http://www.w3.org/2000/svg", s = document.createElementNS(ns, "svg");
    s.setAttribute("viewBox", box); s.setAttribute("class", cls || ""); s.setAttribute("aria-hidden", "true");
    parts.forEach(function (p) { var e = document.createElementNS(ns, p[0]); Object.keys(p[1]).forEach(function (k) { e.setAttribute(k, p[1][k]); }); s.appendChild(e); });
    return s;
  }
  function num(n) { return Math.round(n || 0).toLocaleString(LANG === "de" ? "de-DE" : "en-GB"); }
  function many(n, one, more) { return num(n) + " " + (n === 1 ? one : more); }
  function dur(s) {
    if (s < 90) return Math.round(s) + " s";
    if (s < 5400) return Math.round(s / 60) + " min";
    if (s < 172800) return (s / 3600).toFixed(1) + " h";
    return (s / 86400).toFixed(1) + T(" days", " Tage");
  }
  function bytes(n) { return n < 1e6 ? Math.round(n / 1000) + " kB" : n < 1e9 ? (n / 1e6).toFixed(1) + " MB" : (n / 1e9).toFixed(1) + " GB"; }
  function store(key, value) {
    try {
      if (value === undefined) return JSON.parse(localStorage.getItem("cwg-" + key));
      if (value === null) localStorage.removeItem("cwg-" + key); else localStorage.setItem("cwg-" + key, JSON.stringify(value));
    } catch (e) { /* storage disabled or full */ }
    return null;
  }
  function debounce(fn, ms) { var t; return function () { var a = arguments; clearTimeout(t); t = setTimeout(function () { fn.apply(null, a); }, ms); }; }
  /* For work that stores something: a double click must not store it twice. Who asks again meanwhile gets the answer of the first call.
     fn is async. Its first argument says what it is about, for example a design: others can be worked on at the same time. */
  function once(fn) {
    var now = new Map();
    return function (what) {
      var key = what instanceof Event ? null : what;
      if (!now.has(key)) now.set(key, fn.apply(null, arguments).finally(function () { now.delete(key); }));
      return now.get(key);
    };
  }
  function copy(x) { return JSON.parse(JSON.stringify(x)); }
  function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }

  // ------------------------------------------------------------ language, addresses
  var LANG = store("lang") === "de" ? "de" : "en";
  function T(en, de) { return LANG === "de" ? de : en; }
  var URL_ = null, PORT = DEFAULT_PORT, configured = null;

  function base() { return URL_ || location.protocol + "//" + location.hostname + ":" + PORT; }
  function url(name, q) {
    var s = Object.keys(q || {}).filter(function (k) { return q[k] !== undefined && q[k] !== null && q[k] !== ""; }).map(function (k) { return k + "=" + encodeURIComponent(q[k]); }).join("&");
    return base() + "/api/" + name + (s ? "?" + s : "");
  }
  function configure() {
    if (!configured) {
      configured = fetch("/graphql", {
        method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: "{ configuration { interface { language } plugins(include: [\"" + PLUGIN_ID + "\"]) } }" })
      }).then(function (r) { return r.json(); }).then(function (d) {
        var c = (d.data || {}).configuration || {}, p = (c.plugins || {})[PLUGIN_ID] || {};
        LANG = /^de/i.test((c.interface || {}).language || "") ? "de" : "en";
        store("lang", LANG);
        PORT = Number(p.servicePort) || DEFAULT_PORT;
        URL_ = p.serviceUrl ? String(p.serviceUrl).replace(/\/+$/, "") : null;
      }).catch(function () { configured = null; });
    }
    return configured || Promise.resolve();
  }

  /* GET without a body, POST with one. The result of raw is {blob, info} instead of JSON. */
  async function api(name, body, raw) {
    var res, j = null;
    try {
      res = await fetch(base() + "/api/" + name, body === undefined ? { credentials: "include" } : {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
      });
    } catch (e) {
      if (!S.down) { S.down = true; S.loggedOut = false; render(); }
      throw problem(T("The CWG service does not answer.", "Der CWG-Dienst antwortet nicht."), "down");
    }
    if (S.down) { S.down = false; render(); }
    if (raw && res.ok) { var i = res.headers.get("X-Info"); return { blob: await res.blob(), info: i ? JSON.parse(i) : null }; }
    try { j = await res.json(); } catch (e) { /* reported below */ }
    if (res.status === 401) {
      if (!S.loggedOut) { S.loggedOut = true; render(); }
      throw problem(T("Your Stash login has expired. Please log in again.", "Deine Stash-Anmeldung ist abgelaufen. Bitte neu anmelden."), "login");
    }
    if (S.loggedOut) { S.loggedOut = false; render(); }
    if (!res.ok || !j || j.error && j.code) throw problem(said((j && j.error) || "HTTP " + res.status, j && j.code), j && j.code);
    return j;
  }
  function problem(text, code) { var e = new Error(text); e.code = code; return e; }
  /* Waits for work in the background. row: what the service said when it began; step(row): how far it is. Gives its result. */
  async function wait(row, step) {
    var bad = 0;
    for (;;) {
      if (step) step(row);
      if (row.state === "done") return row.result;
      if (row.state === "error") throw problem(said(row.error, row.code), row.code);
      if (row.state === "stopped") throw problem(T("Stopped.", "Angehalten."), "stopped");
      await new Promise(function (r) { setTimeout(r, 500); });
      try { row = await api("job", { i: row.id }); bad = 0; } catch (e) { if (e.code === "login" || ++bad > 8) throw e; }
    }
  }
  /* The service speaks English. What a user meets often is said in their language. */
  function said(text, code) {
    var t = { none: ["No picture fits this choice.", "Kein Bild passt zu dieser Auswahl."], small: ["No picture is big enough for this format.", "Kein Bild ist groß genug für dieses Format."],
      cuts: ["There is no good cutout for this choice.", "Zu dieser Auswahl gibt es keinen guten Freisteller."], text: ["There is no text for this choice yet.", "Zu dieser Auswahl gibt es noch keinen Text."],
      layout: ["No layout fits this format and text.", "Keine Anordnung passt zu Format und Text."], blocked: ["A picture in it may not be used (any more).", "Ein Bild darin darf nicht (mehr) verwendet werden."],
      picture: ["Stash does not give out this picture.", "Stash gibt dieses Bild nicht heraus."], take: ["The chosen picture may not be used, or it has no place in this layout.", "Das gewählte Bild darf nicht verwendet werden oder hat in dieser Anordnung keinen Platz."] }[code];
    return t ? T(t[0], t[1]) : text;
  }

  // ------------------------------------------------------------ names of everything that can be chosen: [English, German]
  var NAMES = {
    layout: { full: ["Full picture", "Ganzes Bild"], focus: ["Picture on blur", "Bild vor Unschärfe"], strips: ["Strips", "Streifen"], mosaic: ["Collage", "Collage"], polaroids: ["Polaroids", "Polaroids"], hexes: ["Honeycomb", "Waben"],
      cutout: ["Cutout", "Freisteller"], popout: ["Out of the frame", "Aus dem Rahmen"], halo: ["Circle behind", "Kreis dahinter"], echo: ["Echo", "Echo"], row: ["Side by side", "Nebeneinander"], split: ["Picture and cutout", "Bild und Freisteller"],
      shapes: ["Shapes", "Formen"], side: ["Text beside", "Text daneben"], below: ["Text below", "Text darunter"], over: ["Text on the picture", "Text auf dem Bild"], meme: ["Meme", "Meme"], cutside: ["Cutout and text", "Freisteller und Text"],
      behind: ["Text behind the person", "Text hinter der Person"], poster: ["Poster", "Plakat"], polaroid: ["Polaroid", "Polaroid"], quote: ["Quote", "Zitat"], diagonal: ["Diagonal", "Diagonal"], story: ["Story in panels", "Geschichte in Feldern"],
      bubbles: ["Speech bubbles", "Sprechblasen"], list: ["List", "Liste"], screens: ["Several screens", "Mehrere Bildschirme"], tiles: ["Mosaic", "Mosaik"] },
    scheme: { night: ["Night", "Nacht"], neon: ["Neon", "Neon"], noir: ["Noir", "Noir"], gold: ["Gold", "Gold"], wine: ["Wine", "Wein"], royal: ["Royal", "Royal"], ocean: ["Ocean", "Meer"], forest: ["Forest", "Wald"], sunset: ["Sunset", "Abendrot"],
      candy: ["Candy", "Bonbon"], pastel: ["Pastel", "Pastell"], lavender: ["Lavender", "Lavendel"], peach: ["Peach", "Pfirsich"], mint: ["Mint", "Minze"], ice: ["Ice", "Eis"], paper: ["Paper", "Papier"], gray: ["Gray", "Grau"],
      picture: ["From the picture, dark", "Aus dem Bild, dunkel"], picture_light: ["From the picture, light", "Aus dem Bild, hell"], own: ["My color", "Eigene Farbe"], copy: ["Copied style", "Kopierter Stil"] },
    pattern: { plain: ["One color", "Einfarbig"], gradient: ["Gradient", "Verlauf"], glow: ["Glow", "Schein"], mesh: ["Color clouds", "Farbwolken"], rays: ["Rays", "Strahlen"], rings: ["Rings", "Ringe"], spiral: ["Spiral", "Spirale"],
      stripes: ["Stripes", "Streifen"], dots: ["Dots", "Punkte"], halftone: ["Halftone", "Raster"], checker: ["Checkers", "Karos"], grid: ["Grid", "Gitter"], waves: ["Waves", "Wellen"], hearts: ["Hearts", "Herzen"], stars: ["Stars", "Sterne"],
      bokeh: ["Bokeh", "Bokeh"], paper: ["Paper", "Papier"], words: ["Words", "Wörter"], blur: ["Blurred picture", "Unscharfes Bild"], mosaic: ["Mosaic", "Mosaik"] },
    look: { none: ["Original", "Original"], bw: ["Black and white", "Schwarz-Weiß"], noir: ["Noir", "Noir"], duo: ["Two colors", "Zwei Farben"], duo2: ["Two colors, other", "Zwei Farben, anders"], poster: ["Poster", "Plakat"], sepia: ["Sepia", "Sepia"],
      warm: ["Warm", "Warm"], cool: ["Cool", "Kühl"], faded: ["Faded", "Verblasst"], vivid: ["Vivid", "Kräftig"], film: ["Film", "Film"], dream: ["Dreamy", "Verträumt"], copy: ["Copied style", "Kopierter Stil"] },
    edit: { clean: ["Clean", "Schlicht"], border: ["Border", "Rahmen"], round: ["Round corners", "Runde Ecken"], sticker: ["Sticker", "Sticker"], glow: ["Glow", "Leuchten"], paper: ["Torn paper", "Gerissenes Papier"], film: ["Film grain", "Filmkorn"], dream: ["Dreamy", "Verträumt"] },
    shape: { rect: ["Rectangle", "Rechteck"], round: ["Pill", "Pille"], ellipse: ["Ellipse", "Ellipse"], circle: ["Circle", "Kreis"], hexagon: ["Hexagon", "Sechseck"], diamond: ["Diamond", "Raute"], arch: ["Arch", "Bogen"], heart: ["Heart", "Herz"],
      star: ["Star", "Stern"], slant: ["Slanted", "Schräg"], slant2: ["Slanted, other way", "Schräg, andersherum"], blob: ["Blob", "Klecks"], ticket: ["Ticket", "Ticket"], torn: ["Torn paper", "Gerissenes Papier"] },
    part: { face: ["Face", "Gesicht"], breasts: ["Breasts", "Brüste"], belly: ["Belly", "Bauch"], ass: ["Ass", "Po"], feet: ["Feet", "Füße"], armpits: ["Armpits", "Achseln"], pussy: ["Pussy", "Vulva"], anus: ["Anus", "Anus"], chest: ["Chest (men)", "Brust (Männer)"], cock: ["Cock", "Penis"] },
    pose: { standing: ["Standing", "Stehend"], sitting: ["Sitting", "Sitzend"], lying: ["Lying", "Liegend"], kneeling: ["Kneeling", "Kniend"], all_fours: ["On all fours", "Auf allen vieren"], squatting: ["Squatting", "Hockend"], bent_over: ["Bent over", "Vorgebeugt"],
      from_behind: ["From behind", "Von hinten"], from_side: ["From the side", "Von der Seite"], arms_up: ["Arms up", "Arme hoch"], looking_back: ["Looking back", "Blick zurück"], looking_at_you: ["Looking at you", "Blick zu dir"], full_body: ["Full body", "Ganzer Körper"],
      upper_body: ["Upper body", "Oberkörper"], selfie: ["Selfie", "Selfie"], alone: ["Alone", "Allein"] },
    fx: { none: ["Plain", "Schlicht"], shadow: ["Shadow", "Schatten"], outline: ["Outline", "Kontur"], neon: ["Neon", "Neon"], long: ["Long shadow", "Langer Schatten"], hollow: ["Hollow", "Hohl"] },
    plate: { none: ["Nothing", "Nichts"], box: ["Box", "Kasten"], lines: ["Every line", "Jede Zeile"], band: ["Band", "Balken"] },
    blend: { normal: ["Normal", "Normal"], multiply: ["Multiply", "Multiplizieren"], screen: ["Screen", "Aufhellen"], overlay: ["Overlay", "Überlagern"], soft: ["Soft light", "Weiches Licht"] },
    gender: { female: ["Women", "Frauen"], male: ["Men", "Männer"], trans: ["Trans", "Trans"], other: ["Others", "Andere"], none: ["Not set", "Ohne Angabe"] },
    color: { fg: ["Text", "Text"], bg: ["Ground", "Grund"], bg2: ["Ground 2", "Grund 2"], accent: ["Accent", "Akzent"], accent2: ["Accent 2", "Akzent 2"] },
    layer: { photo: ["Picture", "Bild"], cut: ["Cutout", "Freisteller"], text: ["Text", "Text"], shape: ["Shape", "Form"], shade: ["Shade", "Verlauf"], veil: ["Cover", "Abdeckung"] },
    veil: { blur: ["Blur", "Unschärfe"], pixel: ["Pixels", "Pixel"], bar: ["Bar", "Balken"] },
    side: { top: ["Top", "Oben"], right: ["Right", "Rechts"], bottom: ["Bottom", "Unten"], left: ["Left", "Links"] },
    way: { drift: ["Floating", "Schweben"], sway: ["From side to side", "Hin und her"], push: ["Coming closer", "Näher kommen"] },
    tile: { square: ["Squares", "Quadrate"], wide: ["Wide", "Quer"], tall: ["Upright", "Hochkant"] },
    fade: { fade: ["Fade", "Überblenden"], slide: ["Slide", "Schieben"], cut: ["Hard cut", "Harter Schnitt"] },
    every: { hour: ["every hour", "jede Stunde"], "6h": ["every 6 hours", "alle 6 Stunden"], "12h": ["every 12 hours", "alle 12 Stunden"], day: ["every day", "jeden Tag"] },
    length: { short: ["Short", "Kurz"], medium: ["Medium", "Mittel"], long: ["Long", "Lang"], story: ["Story in parts", "Geschichte in Teilen"] },
    change: { shorter: ["Shorter", "Kürzer"], other: ["In other words", "Anders gesagt"], like: ["More like this", "Mehr in dieser Art"], translate: ["Translate", "Übersetzen"], story: ["As a story", "Als Geschichte"] },
    point: { tag: ["Tag", "Tag"], perf: ["Performer", "Darsteller"], part: ["Body part", "Körperteil"], pose: ["Pose", "Pose"], layout: ["Layout", "Anordnung"], scheme: ["Colors", "Farben"], pattern: ["Background", "Hintergrund"], look: ["Look", "Bildstil"],
      edit: ["Finish", "Bearbeitung"], font: ["Font", "Schrift"], cat: ["Texts", "Texte"] },
    out: { minors: ["words about minors or youth, or an age under 18", "Wörter über Minderjährige oder Jugend, oder ein Alter unter 18"], unaware: ["candid, spy, voyeur, leaked and the like", "Candid, Spy, Voyeur, Leaked und Ähnliches"],
      private: ["private in Tag Review", "privat in Tag Review"], left_out: ["tags you leave out", "Tags, die du auslässt"], mine: ["made by CWG", "von CWG gemacht"], clip: ["clips and moving pictures", "Clips und bewegte Bilder"],
      unnamed: ["performer removed", "Darsteller entfernt"], gone: ["deleted", "gelöscht"] }
  };
  function name(kind, key) { var n = (NAMES[kind] || {})[key]; return n ? T(n[0], n[1]) : String(key); }
  function named(kind, keys) { return keys.map(function (k) { return [k, name(kind, k)]; }); }
  function catName(key) { var c = ((S.lists && S.lists.cats) || []).find(function (x) { return x.key === key; }); return c ? T(c.name, c.name_de) : key || ""; }

  /* A point of the taste: what it is called, whatever kind it is. Parts end with + if they are covered. */
  function pointName(kind, key, text) {
    var bare = String(key).replace(/\+$/, "");
    return kind === "tag" || kind === "perf" ? text : kind === "cat" ? catName(key) : kind === "font" ? (((S.lists || {}).fonts || []).find(function (f) { return f.key === key; }) || { name: key }).name : name(kind, bare) + (bare !== String(key) ? T(", covered", ", bedeckt") : "");
  }

  // ------------------------------------------------------------ state
  var S = { tab: store("tab") || "create", st: null, lists: null, root: null, down: false, loggedOut: false, dialogs: [], pop: null, gate: null };
  function small() { return window.matchMedia("(max-width: 900px)").matches; }
  function censored() { return /(?:^|;\s*)beta_safe=1(?:;|$)/.test(document.cookie); }

  function say(text, o) {                                  // o: {bad, act: [label, function]}
    o = o || {};
    var old = document.querySelector(".cwg-toast");
    if (old) old.remove();
    var t = h("div", { class: "cwg-toast" + (o.bad ? " bad" : ""), role: "status" }, h("span", { text: text }), o.act && h("button", { class: "cwg-b", onclick: function () { t.remove(); o.act[1](); } }, o.act[0]));
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, o.bad ? 9000 : o.act ? 8000 : 4000);
  }
  function oops(e) { console.warn("cwg:", e); if (!S.down && !S.loggedOut) say(e.message || String(e), { bad: true }); }
  async function set(patch) {                              // settings of the service
    try { S.st.settings = (await api("set", { settings: patch })).settings; return true; } catch (e) { oops(e); return false; }
  }
  async function lists() { var s = await api("state?lists=1"); S.lists = s.lists; S.st = s; return s; }

  // ------------------------------------------------------------ dialogs (can lie on top of each other) and small lists
  function dialog(box, o) {                                // o: {cls, key(k, e), onclose}
    o = o || {};
    var d = { key: o.key, close: close }, down = false, was = document.activeElement, back = was && was.matches(":focus-visible");        // somebody who uses the keyboard goes on where they were
    d.el = h("div", { class: "cwg-dark " + (o.cls || ""), role: "dialog", "aria-modal": "true", tabindex: "-1", onpointerdown: function (e) { down = e.target === d.el; }, onclick: function (e) { if (down && e.target === d.el) close(); } }, box);
    function close() {
      var i = S.dialogs.indexOf(d);
      if (i < 0) return;
      S.dialogs.splice(i, 1); d.el.remove(); closePop();
      if (back && was.isConnected) was.focus({ preventScroll: true });
      if (o.onclose) o.onclose();
    }
    S.dialogs.push(d);
    document.body.appendChild(d.el);
    (box.querySelector("[data-focus]") || d.el).focus({ preventScroll: true });                        // otherwise the space bar would press the button behind it again
    return d;
  }
  function ask(title, text, label, fn, danger) {
    var d = dialog(h("div", { class: "cwg-box" }, h("h3", { text: title }), text && h("p", null, text), h("div", { class: "cwg-end" },
      h("button", { class: "cwg-b " + (danger ? "danger" : "main"), onclick: function () { d.close(); fn(); } }, label), h("button", { class: "cwg-b", "data-focus": "1", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
  }
  function closePop() { if (S.pop) { S.pop.remove(); S.pop = null; } }
  /* A small window next to a button. */
  function pop(at, content) {
    var was = S.pop && S.pop._at === at;
    closePop();
    if (was) return null;
    var p = S.pop = h("div", { class: "cwg-pop" }, content), r = at.getBoundingClientRect();
    p._at = at;
    document.body.appendChild(p);
    var below = innerHeight - r.bottom - 10, up = p.offsetHeight > below && r.top > below;
    p.style.maxHeight = Math.max(140, up ? r.top - 14 : below) + "px";
    p.style.left = clamp(r.left, 8, Math.max(8, innerWidth - p.offsetWidth - 8)) + "px";
    p.style.top = (up ? Math.max(8, r.top - p.offsetHeight - 4) : r.bottom + 4) + "px";
    return p;
  }

  // ------------------------------------------------------------ small controls
  function select(value, options, onchange, attrs) {
    var s = h("select", Object.assign({ class: "cwg-in", onchange: function () { onchange(s.value); } }, attrs || {}),
      options.map(function (o) { return Array.isArray(o[1]) ? h("optgroup", { label: o[0] }, o[1].map(function (x) { return h("option", { value: x[0] }, x[1]); })) : h("option", { value: o[0] }, o[1]); }));
    s.value = value;
    return s;
  }
  function field(label, el, cls) { return h("div", { class: "cwg-f " + (cls || "") }, h("span", { class: "cwg-lab" }, label), el); }
  function check(label, on, change, title) {
    var c = h("input", { type: "checkbox", checked: on, onchange: function () { change(c.checked); } });
    return h("label", { class: "cwg-check", title: title }, c, h("span", null, label));
  }
  /* input(v) while it moves, o.done(v) at the end; o.show(v): what stands behind it */
  function slider(label, v, lo, hi, step, input, o) {
    o = o || {};
    var out = h("output", null, o.show ? o.show(v) : String(v));
    var r = h("input", { type: "range", min: lo, max: hi, step: step, "aria-label": label });
    r.value = v;
    r.addEventListener("input", function () { out.textContent = o.show ? o.show(+r.value) : r.value; input(+r.value); });
    r.addEventListener("change", function () { if (o.done) o.done(+r.value); });
    return h("label", { class: "cwg-slide" }, h("span", null, label), r, out);
  }
  function pct(v) { return Math.round(100 * v) + " %"; }
  /* Buttons to switch on and off. list: [[key, label, title]], on: the chosen keys; o.one: only one of them, o.must: never none */
  function chips(list, on, change, o) {
    o = o || {};
    on = on.slice();
    var bs = list.map(function (x) {
      return h("button", { type: "button", class: "cwg-chip", title: x[2], onclick: function () {
        var yes = on.indexOf(x[0]) >= 0;
        on = o.one ? (yes && !o.must ? [] : [x[0]]) : yes ? on.filter(function (k) { return k !== x[0]; }) : on.concat([x[0]]);
        paint(); change(on.slice());
      } }, x[1]);
    });
    function paint() { bs.forEach(function (b, i) { var yes = on.indexOf(list[i][0]) >= 0; b.classList.toggle("on", yes); b.setAttribute("aria-pressed", String(yes)); }); }
    paint();
    return h("div", { class: "cwg-chips " + (o.cls || ""), role: "group" }, bs);
  }
  /* A color: one of the five of the palette (then it changes with it), or any other. o.none: text for "no color" */
  function color(v, pal, change, o) {
    o = o || {};
    var keys = o.plain ? [] : ["fg", "bg", "bg2", "accent", "accent2"], box = h("div", { class: "cwg-colors" });
    var own = h("input", { type: "color", title: T("Another color", "Andere Farbe"), value: /^#/.test(v || "") ? v : pal[v] || "#ffffff", oninput: function () { mark(own.value); change(own.value, true); }, onchange: function () { change(own.value); } });
    function mark(x) { [].forEach.call(box.children, function (b) { b.classList.toggle("on", (b._key === undefined ? null : b._key) === x); }); own.classList.toggle("on", /^#/.test(x || "") && x !== "#ffffff" && x !== "#000000"); }
    function sw(key, c, title) { var b = h("button", { type: "button", class: "cwg-sw" + (c ? "" : " none"), title: title, "aria-label": title, style: c ? "background:" + c : "", onclick: function () { mark(key); change(key); } }); b._key = key; return b; }
    if (o.none) box.appendChild(sw(null, "", o.none));
    keys.forEach(function (k) { box.appendChild(sw(k, pal[k], name("color", k))); });
    if (!o.plain) { box.appendChild(sw("#ffffff", "#ffffff", T("White", "Weiß"))); box.appendChild(sw("#000000", "#000000", T("Black", "Schwarz"))); }
    box.appendChild(own);
    mark(v || null);
    return box;
  }
  /* A font, shown in its own letters. */
  function fontField(value, change, o) {
    o = o || {};
    var fonts = (S.lists && S.lists.fonts) || [];
    function face(f) { return h("img", { src: url("sample", { font: f.key, h: 34, color: "#f5f8fa" }), alt: f.name, loading: "lazy", draggable: "false" }); }
    function now() { var f = fonts.find(function (x) { return x.key === value; }); return f ? face(f) : h("span", null, o.any || T("any", "beliebig")); }
    var b = h("button", { type: "button", class: "cwg-b cwg-font", "aria-haspopup": "listbox", onclick: function () {
      pop(b, h("div", { class: "cwg-fonts", role: "listbox" }, (o.any ? [null] : []).concat(fonts).map(function (f) {
        return h("button", { type: "button", role: "option", title: f ? f.name : "", class: (f ? f.key : "any") === (value || "any") ? "on" : "", onclick: function () { value = f ? f.key : "any"; clear(b).appendChild(now()); closePop(); change(value); } }, f ? face(f) : o.any);
      })));
    } }, now());
    return b;
  }

  /* Text input with a list that opens on a click. source(text, from) returns {id, name, note, face}s or a promise of them; list.more =
     there are others after these. Enter and Tab take the marked one. Tab only after typing or moving, otherwise it goes on as usual. */
  function picker(placeholder, source, onpick, keep) {
    var items = [], at = 0, asked = 0, busy = false, got = null, moved = false, take1 = false;     // got: the text the list is for
    var inp = h("input", { class: "cwg-in", type: "text", placeholder: placeholder, "aria-label": placeholder, autocomplete: "off", spellcheck: "false", role: "combobox", "aria-expanded": "false" });
    var list = h("div", { class: "cwg-sug", role: "listbox", onmousedown: function (e) { e.preventDefault(); }, onscroll: function () { if (list.scrollTop + list.clientHeight > list.scrollHeight - 200) grow(); } });
    var box = h("div", { class: "cwg-pick" }, inp, list);
    function show(on) { list.style.display = on ? "block" : "none"; inp.setAttribute("aria-expanded", String(!!on)); }
    function shut() { asked++; items = []; busy = moved = take1 = false; got = null; clear(list); show(false); }
    function grow() { if (items.more && !busy) { busy = true; find(items.length); } }
    function row(x) {
      return h("button", { type: "button", tabindex: "-1", role: "option", onmousedown: function (e) { e.preventDefault(); take(x); } }, x.face !== undefined && mug(x.face, 64), h("span", { class: "nm", text: x.name }), x.note && h("small", { text: x.note }));
    }
    function mark(i) {
      var b = list.children, was = b[at];
      if (was) was.classList.remove("on");
      at = i; was = b[at];
      if (!was) return;
      was.classList.add("on");
      if (was.offsetTop < list.scrollTop) list.scrollTop = was.offsetTop;
      else if (was.offsetTop + was.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = was.offsetTop + was.offsetHeight - list.clientHeight;
    }
    function place() {                                             // fixed, so that no scrolling pane cuts it off
      var r = inp.getBoundingClientRect(), below = innerHeight - r.bottom - 14, up = below < 260 && r.top > below, high = clamp(up ? r.top - 14 : below, 150, 620);
      list.style.maxHeight = high + "px"; list.style.minWidth = r.width + "px";
      list.style.left = clamp(r.left, 8, Math.max(8, innerWidth - list.offsetWidth - 8)) + "px";
      list.style.top = up ? "auto" : r.bottom + 3 + "px"; list.style.bottom = up ? innerHeight - r.top + 3 + "px" : "auto";
    }
    function take(x) { inp.value = ""; shut(); if (!keep) inp.blur(); onpick(x); if (keep) inp.focus(); }
    function find(from) {
      var my = ++asked, q = inp.value.trim();
      Promise.resolve(source(q, from || 0)).then(function (r) {
        if (my !== asked || document.activeElement !== inp) return;
        busy = false;
        if (!from) { items = []; clear(list); list.scrollTop = 0; }
        r.forEach(function (x) { list.appendChild(row(x)); });
        items = items.concat(r); items.more = r.more;
        if (from) return;
        got = q; moved = false;
        show(items.length); place(); mark(0);
        if (take1) { take1 = false; if (items[0]) take(items[0]); }
      }).catch(oops);
    }
    var typed = debounce(function () { if (document.activeElement === inp && inp.value.trim() !== got) find(); }, 120);
    inp.addEventListener("input", function () { take1 = false; typed(); });
    inp.addEventListener("focus", function () { find(); });
    inp.addEventListener("click", function () { if (!items.length) find(); });
    inp.addEventListener("blur", shut);
    inp.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        var n = list.children.length || 1;
        if (e.key === "ArrowDown" && at >= n - 1) grow();
        mark(e.key === "ArrowDown" ? (at + 1) % n : (at + n - 1) % n); moved = true; e.preventDefault();
      } else if (e.key === "Enter" || e.key === "Tab" && !e.shiftKey && (inp.value.trim() || moved)) {
        if (e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return;
        if (inp.value.trim() !== got) { take1 = true; find(); }                // typed faster than the list came: take the first one when it is there
        else if (items[at]) take(items[at]);
        else return;
        e.preventDefault(); e.stopPropagation();
      } else if (e.key === "Escape") { inp.blur(); e.stopPropagation(); }
    });
    return box;
  }
  function paged(call, turn) {
    return function (q, from) { return call(q, from || 0).then(function (l) { var out = l.map(turn); out.more = l.length === 40; return out; }); };
  }
  var findPeople = paged(function (q, from) { return api("people", { text: q, skip: from, n: 40 }).then(function (r) { return r.people; }); }, function (p) { return { id: p.id, name: p.name, face: p.face, note: num(p.n), n: p.n }; });
  var findTags = paged(function (q, from) { return from ? Promise.resolve([]) : api("tags", { text: q, n: 40 }).then(function (r) { return r.tags; }); }, function (t) { return { id: t.id, name: t.name, note: num(t.n) }; });

  // ------------------------------------------------------------ pictures and faces
  function thumb(pic) { return "/image/" + pic + "/thumbnail"; }
  function still(pic, cls) {                              // Stash sometimes has no preview: then the original
    var img = h("img", { src: thumb(pic), alt: "", class: cls, loading: "lazy", draggable: "false" });
    img.onerror = function () { img.onerror = null; img.src = "/image/" + pic + "/image"; };
    return img;
  }
  /* A square around the face (box, in parts of the picture) out of a picture with the shape a (width / height). */
  function cropped(src, b, a, size) {
    var w = Math.max(0.02, b[2] - b[0]), hh = Math.max(0.02, b[3] - b[1]);
    var side = Math.min(Math.max(w * a, hh) * 1.35, Math.max(a, 1)), half = side / 2, cx = (b[0] + b[2]) / 2 * a, cy = (b[1] + b[3]) / 2, k = size / side;
    if (side <= a) cx = clamp(cx, half, a - half);         // stay inside of the picture
    if (side <= 1) cy = clamp(cy, half, 1 - half);
    return h("span", { class: "cwg-face", style: "width:" + size + "px;height:" + size + "px;background-image:url('" + src + "');background-size:" + a * k + "px " + k + "px;background-position:" + (size / 2 - cx * k) + "px " + (size / 2 - cy * k) + "px" });
  }
  var ratios = {}, eye = null;
  /* What a performer looks like. f: {img, box}, {img}, {pic, a, box} or nothing. Loaded when it comes into view. */
  function mug(f, size) {
    var el = h("span", { class: "cwg-mug", style: "width:" + size + "px;height:" + size + "px;font-size:" + Math.round(size * 0.5) + "px", "aria-hidden": "true" }, icon("User", "?"));
    if (!f) return el;
    function put(src, a) { clear(el).appendChild(f.box && a ? cropped(src, f.box, a, size) : h("span", { class: "cwg-face whole", style: "background-image:url('" + src + "')" })); }
    function want() {
      if (f.pic) return put(thumb(f.pic), f.a);
      var src = f.img.replace(/'/g, "%27"), i;
      if (!f.box || ratios[src]) return put(src, ratios[src]);
      i = new Image();                                     // its shape is needed to cut out the face
      i.onload = function () { ratios[src] = i.naturalWidth / i.naturalHeight || 0.67; put(src, ratios[src]); };
      i.src = src;
    }
    if (!window.IntersectionObserver) { want(); return el; }
    if (!eye) eye = new IntersectionObserver(function (l) { l.forEach(function (e) { if (e.isIntersecting) { eye.unobserve(e.target); e.target._want(); } }); }, { rootMargin: "200px" });
    el._want = want;
    eye.observe(el);
    return el;
  }
  /* Something chosen. A click takes the choice back. */
  function chosen(x, off, size) {
    return h("button", { type: "button", class: "cwg-tag" + (x.face !== undefined ? " who" : ""), title: T("Remove", "Entfernen"), onclick: off }, x.face !== undefined && mug(x.face, size || 44), h("span", null, x.name, " ✕"));
  }
  /* Performers as chips with faces, and a field to add more. list: [{id, name, face}] */
  function whoField(list, change, placeholder) {
    return h("div", { class: "cwg-row" }, list.map(function (p) { return chosen(p, function () { change(list.filter(function (x) { return x !== p; })); }); }),
      picker(placeholder || T("+ performer", "+ Darsteller"), function (q, from) { return findPeople(q, from).then(function (l) { var o = l.filter(function (x) { return !list.some(function (y) { return y.id === x.id; }); }); o.more = l.more; return o; }); },
        function (x) { change(list.concat([{ id: x.id, name: x.name, face: x.face }])); }));
  }
  function tagField(list, change, placeholder) {
    return h("div", { class: "cwg-row" }, list.map(function (t) { return chosen(t, function () { change(list.filter(function (x) { return x !== t; })); }); }),
      picker(placeholder || T("+ tag", "+ Tag"), findTags, function (x) { if (!list.some(function (y) { return y.id === x.id; })) change(list.concat([{ id: x.id, name: x.name }])); }));
  }
  function download(address) { var a = h("a", { href: address, style: "display:none" }); document.body.appendChild(a); a.click(); a.remove(); }
  /* Text into the clipboard, also without HTTPS. */
  function clip(text) {
    function old() { var t = h("textarea", { value: text, style: "position:fixed;opacity:0" }); (S.dialogs.length ? S.dialogs[S.dialogs.length - 1].el : document.body).appendChild(t); t.select(); var ok = document.execCommand("copy"); t.remove(); return ok; }
    function done(ok) { say(ok ? T("Copied.", "Kopiert.") : T("The browser does not allow copying. Please mark the text yourself.", "Der Browser erlaubt das Kopieren nicht. Bitte den Text selbst markieren."), { bad: !ok }); }
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(old()); }); else done(old());
  }
  /* A caption as it will look: headline, accents, panels. */
  function caption(text) {
    return h("div", { class: "cwg-cap" }, String(text).split("\n").map(function (line) {
      if (/^\s*-{3,}\s*$/.test(line)) return h("hr");
      var head = /^#\s+/.test(line), out = [];
      line.replace(/^#\s+/, "").split("*").forEach(function (t, i) { if (t) out.push(i % 2 ? h("em", null, t) : t); });
      return h("div", { class: head ? "head" : "" }, out.length ? out : "\u00a0");
    }));
  }

  // ------------------------------------------------------------ the frame of the page
  var TABS = function () { return [["create", T("Create", "Erstellen")], ["editor", "Editor"], ["cuts", T("Cutouts", "Freisteller")], ["captions", T("Texts", "Texte")], ["gallery", T("Gallery", "Galerie")], ["daily", T("Every day", "Täglich")], ["settings", T("Settings", "Einstellungen")]]; };

  function go(tab) {
    if (parts[S.tab] && parts[S.tab].hide) parts[S.tab].hide();
    S.tab = tab; store("tab", tab); closePop();
    render();
    window.scrollTo(0, 0);
  }
  /* Why the page cannot be shown: "" if it can. */
  function gate() {
    var st = S.st, pics = /^(create|editor|cuts|gallery|daily)$/.test(S.tab);
    if (S.loggedOut) return "login";
    if (S.down) return "down";
    if (!st || !S.lists) return "wait";
    if (!pics) return "";
    if (censored()) return "censored";
    if (st.trouble) return "private";
    if (!st.counts.usable) return st.sync.state === "ok" ? "nothing" : st.sync.state === "error" ? "error" : "reading";
    return "";
  }
  function notice(g) {
    var st = S.st;
    function box() { return h("div", { class: "cwg-empty" }, [].slice.call(arguments)); }
    if (g === "login") return box(h("p", null, T("Your Stash login has expired.", "Deine Stash-Anmeldung ist abgelaufen.")), h("a", { class: "cwg-b main", href: "/login?returnURL=" + encodeURIComponent(ROUTE) }, T("Log in", "Anmelden")));
    if (g === "down") return box(h("p", null, T("The CWG service does not answer at ", "Der CWG-Dienst antwortet nicht unter "), h("code", { text: base() }), "."),
      h("p", { class: "cwg-dim" }, T("Is it installed (setup.sh) and running? Is its port open in the firewall? The port can be changed in Settings > Plugins.", "Ist er installiert (setup.sh) und läuft er? Ist sein Port in der Firewall offen? Den Port änderst du unter Einstellungen > Plugins.")),
      h("button", { class: "cwg-b", onclick: start }, T("Try again", "Nochmal versuchen")));
    if (g === "censored") return box(h("p", null, T("Beta Safe is censoring this browser. CWG shows uncensored pictures, so this tab stays closed until Beta Safe is switched off here.", "Beta Safe zensiert diesen Browser. CWG zeigt unzensierte Bilder, deshalb bleibt dieser Tab geschlossen, bis Beta Safe hier ausgeschaltet ist.")));
    if (g === "private") return box(h("p", null, T("CWG cannot read Tag Review's list of private pictures, so it uses no picture at all.", "CWG kann die Liste privater Bilder von Tag Review nicht lesen und verwendet deshalb gar kein Bild.")),
      h("p", { class: "cwg-dim" }, st.tag_review ? T("The service may not be allowed to read /var/lib/tag-review. Running CWG's setup.sh again shows that.", "Vielleicht darf der Dienst /var/lib/tag-review nicht lesen. Ein neuer Lauf von CWGs setup.sh zeigt das an.") : T("Tag Review was here before and is gone now.", "Tag Review war früher da und ist jetzt weg.")),
      h("button", { class: "cwg-b", onclick: function () { api("sync", {}).then(function () { say(T("Looking again …", "Wird nochmal gelesen …")); }).catch(oops); } }, T("Look again", "Nochmal lesen")),
      !st.tag_review && h("button", { class: "cwg-b danger", onclick: function () {
        ask(T("Use pictures without the private list?", "Bilder ohne die private Liste verwenden?"), T("Pictures that were private in Tag Review can appear in designs again.", "Bilder, die in Tag Review privat waren, können dann wieder in Designs vorkommen."), T("I removed Tag Review", "Ich habe Tag Review entfernt"), function () { api("forget", {}).then(tick).catch(oops); }, true);
      } }, T("I removed Tag Review", "Ich habe Tag Review entfernt")));
    if (g === "reading") return box(h("p", null, T("CWG is reading your library …", "CWG liest deine Bibliothek …")), h("p", { class: "cwg-big" }, num(st.sync.done) + (st.sync.total ? " / " + num(st.sync.total) : "")), h("p", { class: "cwg-dim" }, T("This happens once. Later only changes are read.", "Das passiert nur einmal. Später werden nur Änderungen gelesen.")));
    if (g === "error") return box(h("p", null, T("Stash could not be read: ", "Stash konnte nicht gelesen werden: "), st.sync.error), h("p", { class: "cwg-dim" }, T("CWG tries again by itself. If Stash has a login, it needs an API key (Settings > Security).", "CWG versucht es von selbst nochmal. Hat Stash eine Anmeldung, braucht es einen API-Schlüssel (Einstellungen > Sicherheit).")));
    if (g === "nothing") return box(h("p", null, T("There is no picture that may be used yet.", "Es gibt noch kein Bild, das verwendet werden darf.")), h("p", { class: "cwg-dim" }, T("CWG uses pictures with a performer, and those that match a saved filter you choose.", "CWG verwendet Bilder mit Darsteller und solche, die zu einem gespeicherten Filter deiner Wahl passen.")),
      h("button", { class: "cwg-b main", onclick: function () { go("settings"); } }, T("Choose a filter", "Filter wählen")));
    return box(h("p", null, T("Loading …", "Lädt …")));
  }
  function render() {
    var r = S.root;
    if (!r) return;
    clear(r); closePop();
    r.appendChild(h("div", { class: "cwg-head" }, h("b", { text: "CWG" }), h("div", { class: "cwg-tabs", role: "tablist" }, TABS().map(function (t) {
      return h("button", { type: "button", role: "tab", "aria-selected": String(S.tab === t[0]), onclick: function () { go(t[0]); } }, t[1]);
    })), S.status = h("span", { class: "cwg-status" })));
    var g = S.gate = gate(), part = parts[S.tab], box = h("div", { class: "cwg-body " + S.tab }), bar = h("div", { class: "cwg-foot" });
    r.className = "cwg-root " + (g ? "" : "tab-" + S.tab);
    r.appendChild(box);
    if (g) box.appendChild(notice(g));
    else { if (part.foot) r.appendChild(bar); part.page(box); if (part.foot) part.foot(bar); }
    S.bar = bar;
    status();
    var on = r.querySelector('.cwg-tabs [aria-selected="true"]');
    if (on && on.scrollIntoView && small()) on.scrollIntoView({ block: "nearest", inline: "center" });
  }
  /* The bar below is drawn again on its own. */
  function foot() { if (S.root && S.bar && !S.gate && parts[S.tab].foot) { clear(S.bar); parts[S.tab].foot(S.bar); } }
  function status() {
    var st = S.st, el = S.status;
    if (!el) return;
    clear(el);
    if (!st) return;
    var j = (st.jobs || []).find(function (x) { return x.kind === "film"; }) || (st.jobs || []).find(function (x) { return x.kind === "writer"; });
    if (j && !(j.kind === "writer" && S.tab === "captions")) return add(el, h("button", { class: "cwg-b link", onclick: function () { if (j.kind === "film") parts.gallery.films(); go(j.kind === "film" ? "gallery" : "captions"); } }, h("span", { class: "wide" }, j.kind === "film" ? T("makes a film ", "macht einen Film ") : T("writes texts ", "schreibt Texte ")), h("span", { class: "narrow" }, icon(j.kind === "film" ? "Film" : "Pen", ""), " "), j.total ? Math.round(100 * j.done / j.total) + " %" : "…"));
    if (st.sync.state === "running" && st.counts.usable) add(el, T("reading Stash ", "liest Stash ") + (st.sync.total ? num(st.sync.done) + " / " + num(st.sync.total) : "…"));
    else if (st.working) add(el, h("button", { class: "cwg-b link", onclick: function () { go("cuts"); } }, T("making cutouts, " + num(st.night.left) + " left", "macht Freisteller, noch " + num(st.night.left))));
  }
  async function tick() {
    if (!S.root) return;
    try {
      S.st = await api("state");
      if (!S.lists) await lists();
      if (gate() !== S.gate || S.gate === "reading") render();
      else { status(); if (!S.gate && parts[S.tab].tick) parts[S.tab].tick(); }
    } catch (e) { /* the page itself shows it */ }
  }
  async function start() {
    var pic = Number((/[?&]pic=(\d+)/.exec(location.search) || [])[1]);
    await configure();
    if (pic) { S.tab = "create"; window.history.replaceState(window.history.state, "", ROUTE); }        // the same picture only once, not again with every reload
    render();
    try { await api("state?open=1"); await lists(); } catch (e) { /* the page itself shows it */ }
    if (pic && S.lists) await parts.create.around(pic);
    render();
  }

  var held = null;                                         // the key that did something last, until another one is pressed
  function onKey(e) {
    var t = e.target, k = e.key.toLowerCase(), top = S.dialogs[S.dialogs.length - 1], part = parts[S.tab], fn = top ? top.key : !S.gate && part && part.key;
    if (!e.repeat) held = null;
    else if (held === k && !/^(arrow.*|page.*|[-+])$/.test(k) && !((e.ctrlKey || e.metaKey) && /^[zy]$/.test(k))) { e.preventDefault(); e.stopImmediatePropagation(); return; }      // held down: moving, sizes and undo go on, everything else happens once
    var typing = t && (/^(SELECT|TEXTAREA)$/.test(t.tagName) || t.tagName === "INPUT" && !/^(range|checkbox|color)$/.test(t.type));
    if (t && t.getAttribute && t.getAttribute("aria-expanded") === "true" && typing) return;          // an open list deals with its keys itself
    if (k === "escape") {
      if (S.pop) closePop();
      else if (typing) t.blur();
      else if (!(fn && fn("escape", e)) && top) top.close();
      held = k;
      e.stopImmediatePropagation();
      return;
    }
    if (k === "tab") S.mouse = false;
    if (typing && !((e.ctrlKey || e.metaKey) && k === "s")) return;
    if ((k === "enter" || k === " ") && !S.mouse && t && /^(BUTTON|A|SUMMARY)$/.test(t.tagName)) return;          // a button chosen with the keyboard does its own thing; one that was clicked does not take the keys
    if (t && t.type === "range" && /^arrow/.test(k)) return;
    if (fn && fn(k, e)) { held = k; e.preventDefault(); e.stopImmediatePropagation(); }
    else if (!e.ctrlKey && !e.metaKey && !e.altKey && k.length === 1) e.stopImmediatePropagation();    // Stash's own one-letter keys would leave this page
  }
  function onDown(e) { S.mouse = true; if (S.pop && !S.pop.contains(e.target) && !S.pop._at.contains(e.target)) closePop(); }
  /* The room Stash's menu bar takes: above the page, on phones below it. */
  function place() {
    if (!S.root) return;
    S.root.style.setProperty("--top", Math.round(S.root.getBoundingClientRect().top + window.scrollY) + "px");
    S.root.style.setProperty("--bottom", Math.round(parseFloat(getComputedStyle(document.body).paddingBottom) || 0) + "px");
  }
  var onSize = debounce(function () { place(); if (S.root && !S.gate && parts[S.tab].size) parts[S.tab].size(); }, 120);

  /* What the files of the tabs get to work with. */
  var kit = {
    S: S, h: h, add: add, clear: clear, icon: icon, svg: svg, T: T, num: num, many: many, dur: dur, bytes: bytes, store: store, debounce: debounce, once: once, copy: copy, clamp: clamp, api: api, url: url, name: name, named: named, catName: catName, small: small,
    say: say, oops: oops, set: set, lists: lists, dialog: dialog, ask: ask, pop: pop, closePop: closePop, select: select, field: field, check: check, slider: slider, pct: pct, chips: chips, color: color, fontField: fontField,
    picker: picker, findPeople: findPeople, findTags: findTags, thumb: thumb, still: still, mug: mug, chosen: chosen, whoField: whoField, tagField: tagField, download: download, caption: caption, render: render, foot: foot, go: go, tick: tick,
    wait: wait, clip: clip, base: base, pointName: pointName
  };
  var parts = kit.parts = {};
  Object.keys(window.CwgParts || {}).forEach(function (k) { parts[k] = window.CwgParts[k](kit); });
  if (!parts[S.tab]) S.tab = "create";

  // ------------------------------------------------------------ into Stash
  function mount(el) {
    S.root = el;
    place(); start();
    window.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onDown, true);
    window.addEventListener("resize", onSize);
    S.timer = setInterval(function () { if (document.visibilityState === "visible" && !S.loggedOut) tick(); }, 5000);
  }
  function unmount() {
    if (parts[S.tab] && parts[S.tab].hide) parts[S.tab].hide();
    S.root = null; clearInterval(S.timer); closePop();
    S.dialogs.slice().forEach(function (d) { d.close(); });
    window.removeEventListener("keydown", onKey, true); document.removeEventListener("pointerdown", onDown, true); window.removeEventListener("resize", onSize);
  }
  function open(ev, more) {
    var hist = window.PluginApi && window.PluginApi.utils && window.PluginApi.utils.history, to = ROUTE + (typeof more === "string" ? more : "");
    if (ev) { if (ev.ctrlKey || ev.metaKey || ev.button) return; ev.preventDefault(); ev.stopPropagation(); }
    if (hist && hist.push) hist.push(to);
    else { window.history.pushState({}, "", to); window.dispatchEvent(new PopStateEvent("popstate")); }
  }
  /* "Make a CWG from this": in the toolbar of a picture's own page, and on the cards when the mouse is over them. */
  function onPictures(P, R) {
    var e = R.createElement, dom = P.ReactDOM;
    function glyph() { var d = P.libraries.FontAwesomeSolid && P.libraries.FontAwesomeSolid.faWandMagicSparkles; return d ? e("svg", { viewBox: "0 0 " + d.icon[0] + " " + d.icon[1], className: "cwg-ic", "aria-hidden": true }, e("path", { d: [].concat(d.icon[4]).join(" "), fill: "currentColor" })) : "CWG"; }
    function link(id, cls) { var t = T("Make a CWG from this", "Daraus ein CWG machen"); return e("a", { href: ROUTE + "?pic=" + id, className: cls, title: t, "aria-label": t, onClick: function (ev) { open(ev, "?pic=" + id); } }, glyph()); }
    function Tool(props) {
      var at = R.useState(null);
      R.useEffect(function () {
        var bars = document.querySelectorAll(".image-toolbar .image-toolbar-group"), bar = bars[bars.length - 1], s;
        if (!bar) return undefined;
        s = document.createElement("span");
        bar.insertBefore(s, bar.firstChild); at[1](s);
        return function () { s.remove(); };
      }, [props.id]);
      return at[0] && dom ? dom.createPortal(link(props.id, "cwg-from minimal btn btn-secondary"), at[0]) : null;
    }
    function after(part, make) { P.patch.after(part, function (props) { var was = arguments[arguments.length - 1], mine = props && props.image && make(props); return mine ? e(R.Fragment, null, was, mine) : was; }); }
    after("ImageDetailPanel", function (props) { return e(Tool, { key: "cwg-tool", id: props.image.id }); });
    after("ImageCard.Overlays", function (props) { return props.selecting ? null : e("span", { key: "cwg-card", className: "cwg-oncard" }, link(props.image.id, "cwg-from")); });
  }
  function register() {
    var P = window.PluginApi, R = P && P.React;
    if (!R || !P.register || !P.register.route) return false;
    P.register.route(ROUTE, function () {
      var ref = R.useRef(null);
      R.useEffect(function () { if (ref.current) mount(ref.current); return unmount; }, []);
      return R.createElement("div", { ref: ref, className: "cwg-root" });
    });
    P.patch.before("MainNavBar.MenuItems", function (props) {
      var a = R.createElement("div", { key: "cwg-nav", className: "col-4 col-sm-3 col-md-2 col-lg-auto nav-link" }, R.createElement("a", {
        href: ROUTE, onClick: open, className: "minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center btn btn-primary"
      }, R.createElement("span", null, "CWG")));
      return [Object.assign({}, props, { children: [].concat(props.children || [], [a]) })];
    });
    try { onPictures(P, R); } catch (e) { console.warn("cwg: no button on pictures", e); }         // everything else works without it
    return true;
  }
  if (!register()) { var tries = 0, wait = setInterval(function () { if (register() || ++tries > 50) clearInterval(wait); }, 100); }
})();
