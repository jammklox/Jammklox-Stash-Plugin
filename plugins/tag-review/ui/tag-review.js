/* Tag Review - Stash UI (plain JS, no build step).
 * Page /tag-review: confirm suggested tags, names and descriptions in a grid or one by one, choose tags, search, scan.
 * The other tabs have files of their own (inbox.js, people.js, markers.js with player.js, galleries.js, map.js, swipe.js, stats.js, funscripts.js).
 * color-filter.js is no tab: it adds a color filter to the sidebar of Stash's own lists.
 * Each adds a function to window.TagReviewParts that gets the helpers from here and returns { page, load, hide, key, ... }.
 * Stash sends all files as one script.
 * On every other Stash page this file only tells the service that somebody is viewing and shows how much is in the Inbox. */
(function () {
  "use strict";

  var PLUGIN_ID = "tag-review";
  var ROUTE = "/tag-review";
  var DEFAULT_PORT = 9996;
  var GAP = 8;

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
      else if (k === "checked" || k === "disabled" || k === "muted" || k === "loop") el[k] = !!v;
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
    if (!d) return text;
    var ns = "http://www.w3.org/2000/svg", s = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
    s.setAttribute("viewBox", "0 0 " + d[0] + " " + d[1]); s.setAttribute("class", "tgr-ic"); s.setAttribute("aria-hidden", "true");
    p.setAttribute("d", [].concat(d[4]).join(" ")); p.setAttribute("fill", "currentColor");
    s.appendChild(p);
    return s;
  }
  function num(n) { return (n || 0).toLocaleString(LANG === "de" ? "de-DE" : "en-GB"); }
  function pc(p) { return p >= 99.5 ? (p >= 100 ? "100" : "99") : String(Math.round(p)); }
  function clockTime(ts) { return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }
  function many(n, one, more) { return num(n) + " " + (n === 1 ? one : more); }
  function mmss(s) { s = Math.round(s || 0); return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2); }
  function dur(s) {
    if (s < 90) return Math.round(s) + " s";
    if (s < 5400) return Math.round(s / 60) + " min";
    if (s < 172800) return (s / 3600).toFixed(1) + " h";
    return (s / 86400).toFixed(1) + T(" days", " Tage");
  }
  function store(key, value) {
    try {
      if (value === undefined) return JSON.parse(localStorage.getItem("tag-review-" + key));
      localStorage.setItem("tag-review-" + key, JSON.stringify(value));
    } catch (e) { /* storage disabled */ }
    return null;
  }
  function debounce(fn, ms) { var t; return function () { var a = arguments; clearTimeout(t); t = setTimeout(function () { fn.apply(null, a); }, ms); }; }

  // ------------------------------------------------------------ language, addresses
  var LANG = store("lang") === "de" ? "de" : "en";
  function T(en, de) { return LANG === "de" ? de : en; }
  var URL_ = null, PORT = DEFAULT_PORT, configured = null;

  function base() { return URL_ || location.protocol + "//" + location.hostname + ":" + PORT; }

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

  async function api(name, body, raw) {                       // raw: the answer is not JSON but bytes
    var res, j = null;
    try {
      res = await fetch(base() + "/api/" + name, body === undefined ? { credentials: "include" } : {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
      });
    } catch (e) {
      if (!S.down) { S.down = true; S.loggedOut = false; render(); }
      throw new Error(T("The Tag Review service does not answer.", "Der Tag-Review-Dienst antwortet nicht."));
    }
    if (S.down) { S.down = false; render(); }
    if (raw && res.ok) return res.arrayBuffer();
    try { j = await res.json(); } catch (e) { /* reported below */ }
    if (res.status === 401) {
      if (!S.loggedOut) { S.loggedOut = true; render(); }
      throw new Error(T("Your Stash login has expired. Please log in again.", "Deine Stash-Anmeldung ist abgelaufen. Bitte neu anmelden."));
    }
    if (S.loggedOut) { S.loggedOut = false; render(); }
    if (!res.ok || !j) throw new Error((j && j.error) || "HTTP " + res.status);
    if (j.action && name !== "undo") S.mine.push(j.action);
    if (/^(undo|persons\.(name|faces))$/.test(name)) looks = {};       // performers may look different now
    return j;
  }

  // ------------------------------------------------------------ "somebody is viewing"
  var active = Date.now(), beatAt = 0, misses = 0;
  ["pointermove", "keydown", "wheel", "touchstart"].forEach(function (n) {
    window.addEventListener(n, function () { active = Date.now(); if (Date.now() - beatAt > 60000) beat(); }, { passive: true, capture: true });
  });
  function playing() { return [].some.call(document.querySelectorAll("video"), function (v) { return !v.paused && !v.ended; }); }
  function beat() {
    if (document.visibilityState !== "visible" || (Date.now() - active > 240000 && !playing())) return;
    if (misses >= 3 && Date.now() - beatAt < 600000) return;           // no service here: do not fill the console
    beatAt = Date.now();
    configure().then(function () {
      return fetch(base() + "/api/seen", { method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: "{}" });
    }).then(function (r) { misses = 0; return r.ok ? r.json() : {}; }).then(function (d) { news(d.inbox); }).catch(function () { misses++; });
  }
  /* "124 new, 97 clear" in Stash's menu. */
  var watchers = [];
  function news(i) {
    if (!i || (S.inbox && S.inbox.new === i.new && S.inbox.clear === i.clear)) return;
    S.inbox = i;
    watchers.forEach(function (f) { f(i); });
    if (S.badge) S.badge.textContent = i.new ? num(i.new) : "";
  }
  setInterval(beat, 45000);
  document.addEventListener("visibilitychange", beat);
  setTimeout(beat, 1500);

  window.addEventListener("beforeunload", function (e) { if (S.pending) e.preventDefault(); });    // decisions that are not saved yet

  // ------------------------------------------------------------ state
  var small = window.matchMedia && matchMedia("(max-width: 700px)").matches;
  var S = {
    mine: [], back: {}, pending: 0,      // steps saved by this tab, for undo; the pictures they belong to; saves on their way
    tab: store("tab") || (small ? "swipe" : "batch"), inbox: null, st: null, down: false, loggedOut: false, root: null, dialog: null, pop: null,
    f: Object.assign({ tags: [], perf: null, kind: "", lo: 60, hi: 100, sort: "sure", start: "auto", size: 260, stacks: true }, store("batch") || {}),
    data: null, items: [], page: [], flip: {}, last: null, loading: false, req: 0, queue: Promise.resolve(), saving: 0,
    o: Object.assign({ order: "gain", kind: "", mode: "within", lo: 75, hi: 100, rest: "no" }, store("single") || {}),
    one: null, next: null, sel: {}, who: {}, off: {}, extra: [], more: {}, skip: [], from: null,
    tags: null, tagLine: null, tagUsed: 0, switching: false, tagFilter: "", tagShow: store("tagShow") || "on", edit: null,
    tagMax: store("tagMax") || 1000, tagPage: 0,
    filter: store("filter") || [], fi: null, saved: null,      // chosen filters [{id, name, mode}], what they match, all of Stash's saved ones
    d: {}, un: {}, split: store("split"),                      // the description on the screen, tags unticked by hand, width of the picture in %
    q: "", found: null, scan: store("scan") || {}, history: null
  };
  /* The Check tab is the same grid with settings of its own: tags that Stash has already, the doubtful ones first. */
  S.fb = S.f;
  S.fc = Object.assign({ tags: [], perf: null, kind: "", lo: 0, hi: 40, sort: "doubt", start: "yes", size: S.fb.size, stacks: true }, store("check") || {});
  if (S.tab === "check") S.f = S.fc;
  function grid() { return S.tab === "batch" || S.tab === "check"; }
  function say(text, undo, bad) {
    var old = document.querySelector(".tgr-toast");
    if (old) old.remove();
    var t = h("div", { class: "tgr-toast" + (bad ? " bad" : ""), role: "status" }, h("span", { text: text }),
      undo && h("button", { class: "tgr-b", onclick: function () { t.remove(); takeBack(); } }, T("Undo", "Rückgängig")));
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, bad ? 9000 : 5000);
  }
  function oops(e) { console.warn("tag-review:", e); if (!S.down && !S.loggedOut) say(e.message || String(e), false, true); }
  function tagName(id) {
    var t = ((S.st && S.st.tags) || []).concat(S.tags || []).find(function (x) { return x.id === id; });
    return t ? t.name : "#" + id;
  }

  // ------------------------------------------------------------ small controls
  function select(value, options, onchange, attrs) {
    var s = h("select", Object.assign({ class: "tgr-in", onchange: function () { onchange(s.value); } }, attrs || {}),
      options.map(function (o) { return h("option", { value: o[0] }, o[1]); }));
    s.value = value;
    return s;
  }
  function field(label, el, cls) { return h("div", { class: "tgr-f " + (cls || "") }, h("span", { class: "tgr-lab" }, label), el); }

  /* Text input with a list that opens on a click and scrolls to its very end. source(text, from) returns {id, name, note}s
     or a promise of them; list.more = there are others after these. face: the performer whose face stands in front.
     Enter and Tab take the marked one. Tab only after typing or moving, otherwise it goes to the next field as usual. */
  function picker(placeholder, source, onpick, keep) {
    var STEP = 100, items = [], shown = 0, at = 0, asked = 0, busy = false, got = null, moved = false, take1 = false;     // got: the text the list is for
    var inp = h("input", { class: "tgr-in", type: "text", placeholder: placeholder, "aria-label": placeholder, autocomplete: "off", spellcheck: "false", role: "combobox", "aria-expanded": "false" });
    var list = h("div", { class: "tgr-sug", role: "listbox", onmousedown: function (e) { e.preventDefault(); }, onscroll: function () { if (list.scrollTop + list.clientHeight > list.scrollHeight - 200) grow(); } });
    var box = h("div", { class: "tgr-pick" }, inp, list);
    function show(on) { list.style.display = on ? "block" : "none"; inp.setAttribute("aria-expanded", String(!!on)); }
    function shut() { asked++; items = []; shown = 0; busy = moved = take1 = false; got = null; clear(list); show(false); }
    function grow() {
      if (shown < items.length) {
        items.slice(shown, shown + STEP).forEach(function (x) {
          list.appendChild(h("button", { type: "button", tabindex: "-1", role: "option", onmousedown: function (e) { e.preventDefault(); take(x); } }, x.face !== undefined && mug(x.face, 64), h("span", { class: "nm", text: x.name }), x.note && h("small", { text: x.note })));
        });
        shown = list.children.length;
      } else if (items.more && !busy) { busy = true; ask(items.length); }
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
    function place() {                                             // as long as the window allows, upwards if there is more room
      var r = inp.getBoundingClientRect(), below = innerHeight - r.bottom - 14, up = below < 260 && r.top > below;
      list.style.maxHeight = Math.max(150, Math.min(600, up ? r.top - 14 : below)) + "px";
      list.classList.toggle("up", up);
      list.classList.toggle("right", r.left + list.offsetWidth > innerWidth - 8);
    }
    function take(x) { inp.value = ""; shut(); if (!keep) inp.blur(); onpick(x); }
    function ask(from) {
      var my = ++asked, q = inp.value.trim();
      Promise.resolve(source(q, from || 0)).then(function (r) {
        if (my !== asked || document.activeElement !== inp) return;
        busy = false;
        if (!from) { items = []; shown = 0; clear(list); list.scrollTop = 0; }
        items = items.concat(r); items.more = r.more;
        grow();
        if (from) return;
        got = q; moved = false;
        show(items.length); place(); mark(0);
        if (take1) { take1 = false; if (items[0]) take(items[0]); }
      }).catch(oops);
    }
    var typed = debounce(function () { if (document.activeElement === inp && inp.value.trim() !== got) ask(); }, 120);
    inp.addEventListener("input", function () { take1 = false; typed(); });
    inp.addEventListener("focus", function () { ask(); });
    inp.addEventListener("click", function () { if (!items.length) ask(); });
    inp.addEventListener("blur", shut);
    inp.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (e.key === "ArrowDown" && at >= shown - 1) grow();
        mark(e.key === "ArrowDown" ? (at + 1) % (shown || 1) : (at + shown - 1) % (shown || 1)); moved = true; e.preventDefault();
      } else if (e.key === "Enter" || e.key === "Tab" && !e.shiftKey && (inp.value.trim() || moved)) {
        if (e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return;
        if (inp.value.trim() !== got) { take1 = true; ask(); }                 // typed faster than the list came: take the first one when it is there
        else if (items[at]) take(items[at]);
        else return;
        e.preventDefault(); e.stopPropagation();
      }
      else if (e.key === "Escape") { inp.blur(); e.stopPropagation(); }
    });
    return box;
  }
  function has(q) { q = q.toLowerCase(); return function (x) { return !q || x.name.toLowerCase().indexOf(q) >= 0; }; }
  /* Tags for a text: the tag itself, then names starting with it, then the rest. Within that the most used first. */
  function search(list, q) {
    q = q.toLowerCase();
    function rank(t) { var n = t.name.toLowerCase(), i = n.indexOf(q); return n === q ? 0 : i === 0 ? 1 : /[^a-z0-9]/.test(n.charAt(i - 1)) ? 2 : 3; }
    return list.filter(has(q)).map(function (t) { return [q ? rank(t) : 0, t]; })
      .sort(function (a, b) { return a[0] - b[0] || (b[1].used || 0) - (a[1].used || 0) || (a[1].name < b[1].name ? -1 : 1); }).map(function (x) { return x[1]; });
  }
  /* All performers, the most used first. waiting: those with the most open suggestions first, and how many. */
  function people(q, from, waiting) {
    return api("people", { q: q, skip: from || 0, n: 100, waiting: waiting === true }).then(function (r) {
      var l = r.list.map(function (p) { return { id: p.id, name: p.name, face: p.id, note: waiting === true && p.open ? T(num(p.open) + " open", num(p.open) + " offen") : num(p.used) }; });
      l.more = r.list.length === 100;
      return l;
    });
  }

  /* Two handles on one bar, with the numbers to type in. hist: optional 20 bars. */
  function range(lo, hi, hist, done) {
    var a = h("input", { type: "range", min: 0, max: 100, value: lo, "aria-label": T("from percent", "von Prozent") });
    var b = h("input", { type: "range", min: 0, max: 100, value: hi, "aria-label": T("to percent", "bis Prozent") });
    var na = h("input", { type: "number", class: "tgr-num", min: 0, max: 100, value: lo, "aria-label": T("from percent", "von Prozent") });
    var nb = h("input", { type: "number", class: "tgr-num", min: 0, max: 100, value: hi, "aria-label": T("to percent", "bis Prozent") });
    var top = Math.max.apply(null, (hist || [1]).concat([1]));
    var bars = hist && h("div", { class: "tgr-hist", "aria-hidden": "true" }, hist.map(function (n, i) {
      return h("i", { style: "height:" + (n ? 6 + 94 * Math.sqrt(n / top) : 0) + "%", title: i * 5 + "–" + (i * 5 + 5) + " %: " + num(n) });
    }));
    function paint() {
      if (bars) [].forEach.call(bars.children, function (x, i) { x.className = i * 5 + 5 > +a.value && i * 5 < +b.value ? "on" : ""; });
      line.style.setProperty("--a", a.value + "%"); line.style.setProperty("--b", b.value + "%");
    }
    function move(e) {
      if (e.target === a || e.target === na) { a.value = Math.min(+e.target.value || 0, +b.value); }
      else b.value = Math.max(+e.target.value || 0, +a.value);
      if (e.target === a || e.type === "change") na.value = a.value;
      if (e.target === b || e.type === "change") nb.value = b.value;
      paint();
      if (e.type === "change") done(+a.value, +b.value);
    }
    [a, b, na, nb].forEach(function (x) { x.addEventListener("input", move); x.addEventListener("change", move); });
    var line = h("div", { class: "tgr-line" }, a, b);
    paint();
    return h("div", { class: "tgr-range" + (hist ? " big" : "") }, h("div", { class: "tgr-slide" }, bars, line), h("div", { class: "tgr-nums" }, na, T("to", "bis"), nb, "%"));
  }

  // ------------------------------------------------------------ pictures
  function thumb(x) { return x.kind === 1 ? "/scene/" + x.id + "/screenshot" : "/image/" + x.id + "/thumbnail"; }
  function link(x) { return (x.kind === 1 ? "/scenes/" : "/images/") + x.id; }
  function censored() { return /(?:^|;\s*)beta_safe=1(?:;|$)/.test(document.cookie); }
  function still(x) {                                   // Stash sometimes keeps an empty preview: then the original
    var img = h("img", { src: thumb(x), alt: "", loading: "lazy", draggable: "false" });
    img.onerror = function () { img.onerror = null; if (x.kind === 0) img.src = "/image/" + x.id + "/image"; };
    return img;
  }
  function moment(x) { return x.kind === 1 && x.at !== undefined && x.at !== null && !censored() ? base() + "/api/frame?row=" + x.row + "&t=" + x.at : thumb(x); }        // of a scene the moment that shows the tag, not the cover
  function picture(x) {
    var img = still(x), src = moment(x);
    if (src !== thumb(x)) {
      img.src = src;
      img.onerror = function () { img.onerror = null; img.src = thumb(x); };
    }
    return img;
  }
  function aspect(x) { var a = x.w && x.h ? x.w / x.h : 0.7; return Math.min(2.4, Math.max(0.45, a)); }
  function layer() { return document.fullscreenElement || document.body; }       // in full screen only what is inside of it can be seen
  function zoom(x) {
    S.dialog = h("div", { class: "tgr-dark", onclick: function () { closeDialog(); } }, media(x, true),
      h("a", { class: "tgr-b", href: link(x), target: "_blank", rel: "noopener", onclick: function (e) { e.stopPropagation(); } }, T("Open in Stash", "In Stash öffnen")));
    layer().appendChild(S.dialog);
  }
  function closeDialog() { if (S.dialog) { S.dialog.remove(); S.dialog = null; } }
  function media(x, plain) {
    if (x.kind === 1) {
      var v = h("video", { class: "tgr-media", controls: true, preload: "metadata", playsinline: true, poster: "/scene/" + x.id + "/screenshot", src: "/scene/" + x.id + "/stream",
        onclick: function (e) { e.stopPropagation(); } });
      v.onerror = function () { v.onerror = null; v.src = "/scene/" + x.id + "/stream.mp4"; };       // formats the browser cannot play directly
      return v;
    }
    var img = h("img", { class: "tgr-media", src: thumb(x), alt: "", onclick: plain ? null : function () { zoom(x); } });
    var big = new Image();
    big.onload = function () { img.src = big.src; };
    big.onerror = function () {                                                                     // clips that Stash keeps as pictures
      var v = h("video", { class: "tgr-media", src: big.src, muted: true, loop: true, autoplay: true, playsinline: true });
      v.onloadeddata = function () { img.replaceWith(v); if (S.med && S.med.el === img) S.med.el = v; };
    };
    big.src = "/image/" + x.id + "/image";
    return img;
  }
  function face(x, f, size) {
    if (x.kind === 1 && censored()) return null;
    return cut(x.kind === 1 ? base() + "/api/frame?row=" + x.row + "&t=" + f.t : thumb(x), f.box, aspect(x), size);
  }
  /* A square around the face (box, in parts of the picture) out of a picture with the shape a (width / height). */
  function cut(src, b, a, size) {
    var w = Math.max(0.02, b[2] - b[0]), hh = Math.max(0.02, b[3] - b[1]);
    var side = Math.min(Math.max(w * a, hh) * 1.35, Math.max(a, 1)), half = side / 2, cx = (b[0] + b[2]) / 2 * a, cy = (b[1] + b[3]) / 2, k = size / side;
    if (side <= a) cx = Math.min(a - half, Math.max(half, cx));                 // stay inside of the picture
    if (side <= 1) cy = Math.min(1 - half, Math.max(half, cy));
    return h("span", { class: "tgr-face", style: "width:" + size + "px;height:" + size + "px;background-image:url('" + src + "');background-size:" + a * k + "px " + k + "px;background-position:" +
      (size / 2 - cx * k) + "px " + (size / 2 - cy * k) + "px" });
  }

  /* What a performer looks like: asked for when it comes into view, several at once, and kept for ten minutes. */
  var looks = {}, lookFor = [], lookEye = null;
  function look(id) {
    var l = looks[id];
    if (l && Date.now() - l.at < 600000) return l;
    l = looks[id] = { at: Date.now(), done: false, d: null, wait: [] };
    if (!lookFor.length) setTimeout(function () {
      var ids = lookFor;
      lookFor = [];
      api("persons.looks", { ids: ids.map(function (x) { return x[0]; }) }).then(function (r) { ids.forEach(function (x) { arrived(x[1], r.looks[x[0]]); }); })
        .catch(function () { ids.forEach(function (x) { if (looks[x[0]] === x[1]) delete looks[x[0]]; }); });       // asked again the next time
    }, 30);
    lookFor.push([id, l]);
    return l;
  }
  function arrived(l, d) {
    function end() { l.done = true; l.wait.forEach(function (f) { f(l); }); l.wait = []; }
    if (!d || !d.img) { l.d = d || null; return end(); }
    d.img = d.img.replace(/'/g, "%27");
    var i = new Image();                                       // its shape is needed to cut out the face
    i.onload = function () { l.d = d; l.a = i.naturalWidth / i.naturalHeight || 0.67; end(); };
    i.onerror = end;
    i.src = d.img;
  }
  function mug(id, size) {
    var el = h("span", { class: "tgr-mug", style: "width:" + size + "px;height:" + size + "px;font-size:" + Math.round(size * 0.5) + "px", "aria-hidden": "true" }, icon("User", "?"));
    function fill(l) {
      var d = l.d, f = d && (!d.img ? face(d, d, size) : d.box ? cut(d.img, d.box, l.a, size) : h("span", { class: "tgr-face whole", style: "background-image:url('" + d.img + "')" }));
      if (f) clear(el).appendChild(f);
    }
    function want() { var l = look(id); if (l.done) fill(l); else l.wait.push(fill); }
    if (!id) return el;
    if (looks[id] && looks[id].done || !window.IntersectionObserver) { want(); return el; }
    if (!lookEye) lookEye = new IntersectionObserver(function (l) { l.forEach(function (e) { if (e.isIntersecting) { lookEye.unobserve(e.target); e.target._want(); } }); }, { rootMargin: "200px" });
    el._want = want;
    lookEye.observe(el);
    return el;
  }
  /* A chosen performer. A click takes the choice back. */
  function whoChip(p, onclick) { return h("button", { class: "tgr-chip who", title: T("Remove", "Entfernen"), onclick: onclick }, mug(p.id, 44), h("span", null, p.name, " ✕")); }

  // ------------------------------------------------------------ Stash's saved filters, the same for batch and single
  var QUICK = function () {
    return [["-tags", T("without tags", "ohne Tags")], ["-performers", T("without performer", "ohne Darsteller")], ["-galleries", T("in no gallery", "in keiner Galerie")],
      ["-studio", T("without studio", "ohne Studio")], ["-organized", T("not organized", "nicht organisiert")], ["=inbox", T("new ones (Inbox)", "Neue (Eingang)")],
      ["=faceless", T("with a performer the AI cannot recognize yet", "mit Darsteller, den die KI noch nicht erkennt")], ["=map", T("the selection on the Map", "die Auswahl auf der Karte")]];
  };
  var MODE = function (m) {
    return { IMAGES: T("pictures", "Bilder"), SCENES: T("scenes", "Szenen"), PERFORMERS: T("performers", "Darsteller"), GALLERIES: T("galleries", "Galerien"), STUDIOS: "Studios", TAGS: "Tags",
      GROUPS: T("groups", "Gruppen"), MOVIES: T("groups", "Gruppen"), SCENE_MARKERS: T("markers", "Marker") }[m] || "";
  };
  function filterName(f) { var q = QUICK().find(function (x) { return x[0] === f.id; }); return q ? q[1] : f.name; }
  function keysOf(l) { return l.map(function (f) { return f.id; }); }
  async function filterList(q, chosen) {
    if (!q || !S.saved) S.saved = (await api("filters", {})).list;
    return QUICK().map(function (x) { return { id: x[0], name: x[1], mode: "" }; }).concat(S.saved.map(function (f) { return { id: f.key, name: f.name, mode: f.mode, note: MODE(f.mode) }; }))
      .filter(function (f) { return !chosen.some(function (y) { return y.id === f.id; }); }).filter(has(q));
  }
  /* The chosen filters as chips. change(list, id of a new one) */
  function filterField(l, change) {
    return h("div", { class: "tgr-chips" }, l.map(function (f, i) {
      return [i > 0 && h("span", { class: "tgr-and" }, T("AND", "UND")), h("button", { class: "tgr-chip only", title: T("Remove", "Entfernen"), onclick: function () { change(l.filter(function (y) { return y !== f; })); } }, filterName(f), " ✕")];
    }), picker(T("+ filter", "+ Filter"), function (q) { return filterList(q, l); }, function (f) { change(l.concat([{ id: f.id, name: f.name, mode: f.mode }]), f.id); }));
  }
  async function askFilter(fresh, age) {
    S.fi = null;
    if (!S.filter.length) return;
    var r;
    try { r = await api("filter", { keys: keysOf(S.filter), fresh: fresh || [], age: age }); } catch (e) { S.fi = false; throw e; }
    if (r.gone.length) {
      S.filter = S.filter.filter(function (f) { return r.gone.indexOf(f.id) < 0; }); store("filter", S.filter);
      say(T("A saved filter no longer exists in Stash, so it was taken out here.", "Ein gespeicherter Filter existiert in Stash nicht mehr und wurde hier entfernt."), false, true);
    }
    r.used.forEach(function (u) { S.filter.forEach(function (f) { if (f.id === u.key && u.mode) f.name = u.name; }); });
    S.fi = r;
  }
  async function setFilter(l, fresh) {
    var b = S.fb.back;
    if (b && !l.some(function (f) { return f.id === "=map"; })) {          // the area from the Map is gone: as it was before
      if (!l.length) l = b.filter;
      S.fb.lo = b.lo; S.fb.hi = b.hi; delete S.fb.back; store("batch", S.fb);
    }
    S.filter = l; store("filter", l); S.fi = null;
    if (grid()) { S.data = null; S.items = []; S.page = []; S.loading = l.length > 0; S.req++; } else { S.one = undefined; S.next = null; S.skip = []; }
    render();
    try { await askFilter(fresh ? [].concat(fresh) : []); } catch (e) { oops(e); }
    S.loading = false;
    again();
  }
  /* What matches is asked once and then kept, so that a picture without tags is still there for the second tag. */
  function filterNote() {
    if (!S.filter.length) return null;
    var i = S.fi, un = i ? i.used.reduce(function (a, u) { return a.concat(u.unknown || []); }, []) : [], rest = i ? i.match - i.scanned : 0;
    if (i === false) return h("span", { class: "tgr-warn" }, T("Stash did not say what the filter matches. ", "Stash hat nicht gesagt, was zum Filter passt. "), h("button", { class: "tgr-b link tight", onclick: function () { setFilter(S.filter, keysOf(S.filter)); } }, "↻ " + T("ask again", "neu fragen")));
    if (!i) return h("span", { class: "tgr-dim" }, T("Asking Stash what the filter matches …", "Frage Stash, was zum Filter passt …"));
    return h("span", { class: "tgr-dim" }, T(num(i.match) + " match the filter", num(i.match) + " passen zum Filter"), rest > 0 ? T(", " + num(i.scanned) + " of them are scanned ", ", " + num(i.scanned) + " davon sind gescannt ") : T(", all of them are scanned ", ", alle sind gescannt "),
      rest > 0 && h("button", { class: "tgr-b link tight", onclick: function () { S.scan.filter = S.filter.slice(); S.scan.limit = 0; store("scan", S.scan); go("scan"); } }, T("scan the others …", "die anderen scannen …")),
      h("button", { class: "tgr-b link tight", title: T("Ask Stash again. The list is from ", "Stash neu fragen. Die Liste ist von ") + clockTime(Math.min.apply(null, i.used.map(function (u) { return u.at; }))), onclick: function () { setFilter(S.filter, keysOf(S.filter)); } }, "↻ " + T("ask again", "neu fragen")),
      un.length > 0 && h("span", { class: "tgr-warn" }, T(" Not understood and left out: ", " Nicht verstanden und weggelassen: ") + un.join(", ")));
  }

  // ------------------------------------------------------------ batch
  function starts(x) { return S.f.start === "yes" || (S.f.start === "auto" && x.like >= 50); }
  function ticked(x) { return starts(x) !== !!S.flip[x.row]; }
  function setF(o, soft) {
    Object.assign(S.f, o); store(S.tab === "check" ? "check" : "batch", S.f);
    if (soft) { fit(); drawGrid(); } else loadBatch();
  }
  function query() {
    var f = S.f, tiles = S.root ? S.root.clientWidth * window.innerHeight / (f.size * f.size * 0.75) : 40;
    return { tags: f.tags, perf: f.perf && f.perf.id, kind: f.kind === "" ? null : +f.kind, lo: f.lo, hi: f.hi, sort: f.sort, old: S.tab === "check", stacks: f.stacks, seed: S.seed || 0, filter: keysOf(S.filter), n: Math.round(Math.max(120, Math.min(600, 2.5 * tiles))) };
  }
  function learned() { return ((S.st && S.st.tags) || []).filter(function (t) { return S.f.tags.indexOf(t.id) >= 0; }).map(function (t) { return t.id + ":" + t.n; }).join(); }
  /* The AI has learned: this page stays as it is, the pages after it get the new order. */
  async function renew() {
    var my = S.req;
    S.known = learned();
    try {
      var d = await api("batch", query()), here = {};
      if (my !== S.req || S.saving || !grid()) return;
      S.page.forEach(function (x) { rowsOf(x).forEach(function (r) { here[r] = true; }); });
      S.items = S.page.concat(d.items.filter(function (x) { return !here[x.row]; }));
      S.data = d; drawHint(); drawFoot();
    } catch (e) { /* the old order stays */ }
  }
  async function loadBatch() {
    var f = S.f, my = ++S.req;
    S.flip = {}; S.last = null; closePop();
    if (!f.tags.length && !f.perf) { S.data = null; S.items = []; S.page = []; render(); return; }
    S.loading = true; drawFoot();
    try {
      var d = await api("batch", query());
      if (my !== S.req) return;
      S.known = learned(); S.data = d; S.items = d.items; S.loading = false;
      render();
    } catch (e) { if (my === S.req) { S.loading = false; drawFoot(); oops(e); } }
  }
  /* Rows of whole pictures that fill the screen, whatever its shape (16:9, 21:9, ...). */
  function fit() {
    var g = S.grid, room = g ? g.clientWidth : 0;
    if (!room) return;
    var free = Math.max(180, window.innerHeight - g.getBoundingClientRect().top - (S.foot ? S.foot.offsetHeight : 60) - 10);
    var rows = Math.max(1, Math.round((free + GAP) / (S.f.size + GAP))), space = free - (rows - 1) * GAP, hh = space / rows, i = 0, sum = 0;
    S.lines = [];
    for (var r = 0; r < rows && i < S.items.length; r++) {
      var w = 0, line = [];                                            // take the number of pictures that comes closest to the full width
      while (i < S.items.length) {
        var a = aspect(S.items[i]) * hh + GAP;
        if (line.length && w + a - room > room - w) break;
        line.push(S.items[i]); w += a; i++;
      }
      var gaps = (line.length - 1) * GAP, full = w > room * 0.8, own = full ? hh * (room - gaps) / (w - gaps) : hh;
      S.lines.push({ items: line, full: full, h: own });
      sum += own;
    }
    var k = S.lines.length === rows || sum > space ? space / sum : 1;   // rows get the height that fits their pictures, together exactly one screen
    S.lines.forEach(function (l) { l.h = Math.floor(Math.min(l.h * k, l.full ? 1e4 : hh * 1.2)); });
    S.page = S.items.slice(0, i);
    if (i === S.items.length && S.data && S.data.stacks > i && !S.saving && !S.loading && S.asked !== S.f.size) { S.asked = S.f.size; setTimeout(loadBatch, 0); }   // smaller tiles need more pictures
    S.items.slice(i, i + 40).forEach(function (x) { if (!(x.kind === 1 && x.at !== undefined)) new Image().src = thumb(x); });
  }
  function whoLabel(x) {
    var w = x.who || { has: [], faces: [] }, c = w.faces.map(function (f) { return f.perf ? null : f.cand[0]; }).filter(Boolean).sort(function (a, b) { return b.p - a.p; })[0];
    if (w.has.length) return { text: w.has.map(function (p) { return p.name; }).join(", "), cls: "known" };
    if (c && c.p >= 50) return { text: c.name + " " + pc(c.p) + " %", cls: "guess" };
    return w.faces.length ? { text: T("who?", "wer?"), cls: "open" } : { text: T("+ name", "+ Name"), cls: "none" };
  }
  function tile(x, i) {
    var f = S.f, a = aspect(x), w = whoLabel(x), line = this;
    var el = h("div", {
      class: "tgr-tile" + (ticked(x) ? " yes" : ""), role: "checkbox", tabindex: "0", "aria-checked": String(ticked(x)), "data-row": x.row,
      style: "height:" + line.h + "px;flex:" + a + " 1 " + a * line.h + "px;" + (line.full ? "" : "max-width:" + a * line.h + "px"),
      onclick: function (e) { e.ctrlKey || e.metaKey ? window.open(link(x), "_blank") : flip(i, e.shiftKey); },
      onauxclick: function (e) { if (e.button === 1) { window.open(link(x), "_blank"); e.preventDefault(); } },
      onkeydown: function (e) { if (e.key === " ") { flip(i, e.shiftKey); e.preventDefault(); } }
    }, picture(x), h("span", { class: "tgr-tick", "aria-hidden": "true" }),
      x.more.length > 0 && h("button", { class: "tgr-stack", title: T("Nearly identical pictures, decided together. Click to look at them.", "Fast gleiche Bilder, gemeinsam entschieden. Anklicken zum Ansehen."),
        onclick: function (e) { e.stopPropagation(); unfold(x); } }, "×" + (x.more.length + 1)),
      h("button", { class: "tgr-zoom", title: T("Large view", "Große Ansicht"), onclick: function (e) { e.stopPropagation(); zoom(x); } }, icon("MagnifyingGlassPlus", "+")),
      h("div", { class: "tgr-info" }, h("button", { class: "tgr-who " + w.cls, title: T("Correct the name", "Namen korrigieren"), onclick: function (e) { e.stopPropagation(); openWho(x, el); } }, w.text),
        h("span", { class: "tgr-ps" }, f.tags.map(function (t) {
          return h("span", { class: x.have.indexOf(t) >= 0 ? "got" : "" }, (f.tags.length > 1 ? tagName(t) + " " : "") + (x.have.indexOf(t) >= 0 ? "✓" : pc(x.p[t]) + " %"));
        }), f.perf && h("span", null, (f.tags.length ? f.perf.name + " " : "") + pc(x.pp) + " %"), x.kind === 1 && h("span", null, icon("Play", "▶"), " ", mmss(x.dur)))));
    if (x.kind === 1) preview(el, x);
    return el;
  }
  function preview(el, x) {
    var t, v;
    el.addEventListener("mouseenter", function () {
      t = setTimeout(function () {
        v = h("video", { src: "/scene/" + x.id + "/preview", muted: true, loop: true, autoplay: true, playsinline: true });
        v.onerror = function () { if (v) v.remove(); };
        el.insertBefore(v, el.children[1]);
      }, 350);
    });
    el.addEventListener("mouseleave", function () { clearTimeout(t); if (v) v.remove(); v = null; });
  }
  function paintTile(x) {
    var el = S.grid && S.grid.querySelector('[data-row="' + x.row + '"]');
    if (el) { el.classList.toggle("yes", ticked(x)); el.setAttribute("aria-checked", String(ticked(x))); }
  }
  function flip(i, span) {
    var to = !S.flip[S.page[i].row], a = span && S.last !== null ? Math.min(S.last, i) : i, b = span && S.last !== null ? Math.max(S.last, i) : i;
    for (var k = a; k <= b; k++) { S.flip[S.page[k].row] = to; paintTile(S.page[k]); }
    S.last = i; drawFoot();
  }
  function flipAll() {
    var to = !S.page.some(ticked);
    S.page.forEach(function (x) { S.flip[x.row] = starts(x) !== to; paintTile(x); });
    drawFoot();
  }
  function savePage() {
    var p = S.page.slice(), f = S.f, tab = S.tab, yes = p.filter(ticked), no = p.filter(function (x) { return !ticked(x); });
    if (!p.length || S.loading) return;
    var body = { tags: f.tags.slice(), perf: f.perf && f.perf.id, yes: yes.map(rowsOf), no: no.map(rowsOf) }, n = count(yes), m = count(no);
    S.items = S.items.slice(p.length); S.flip = {}; S.last = null; S.saving++; closePop();
    S.data.stacks = Math.max(0, S.data.stacks - p.length);
    fit(); drawGrid(); drawFoot();
    S.pending++;
    S.queue = S.queue.then(function () {
      return tab === "check" ? api("check.save", { tag: body.tags[0], perf: body.perf, keep: body.yes, drop: body.no }) : api("save", body);
    }).then(function () {
      if (tab === "check") return say(T(n + " kept, removed from " + m + ".", n + " behalten, bei " + m + " entfernt."), true);
      say(T(n + " tagged, " + m + " not.", n + " getaggt, " + m + " nicht.") + (m && body.tags.length + (body.perf ? 1 : 0) > 1 ? " " + T("“Not” only means: not all of these.", "„Nicht“ heißt nur: nicht alle davon.") : ""), true);
    }).catch(function (e) {
      if (S.tab === tab) { S.items = p.concat(S.items); fit(); drawGrid(); }            // nothing was saved: show the page again
      oops(new Error(T("Not saved: ", "Nicht gespeichert: ") + e.message));
    }).then(function () { S.pending--; S.saving--; drawFoot(); if (!S.saving && S.tab === tab && S.items.length < Math.max(12, p.length)) loadBatch(); });
  }
  function rowsOf(x) { return [x.row].concat(x.more); }
  function count(l) { return l.reduce(function (a, x) { return a + 1 + x.more.length; }, 0); }
  async function unfold(x) {
    var rows = rowsOf(x), out = [];
    try { out = await Promise.all(rows.slice(0, 60).map(function (r) { return api("next", { row: r, stacks: false }).then(function (d) { return d.item; }); })); } catch (e) { return oops(e); }
    var keep = {};
    rows.forEach(function (r) { keep[r] = true; });
    var box = h("div", { class: "tgr-box wide" }, h("h3", null, T("Nearly identical pictures", "Fast gleiche Bilder")),
      h("p", { class: "tgr-dim" }, T("They are decided together. Click the ones that should be decided on their own.", "Sie werden gemeinsam entschieden. Klicke die an, die einzeln entschieden werden sollen.")),
      h("div", { class: "tgr-small" }, out.map(function (y) {
        var b = h("button", { class: "yes", onclick: function () { if (y.row === x.row) return; keep[y.row] = !keep[y.row]; b.className = keep[y.row] ? "yes" : ""; } }, still(y));
        return b;
      })), h("div", { class: "tgr-end" }, h("button", { class: "tgr-b main", onclick: function () {
        var i = S.items.indexOf(x), alone = out.filter(function (y) { return !keep[y.row]; });
        x.more = x.more.filter(function (r) { return keep[r]; });
        alone.forEach(function (y, k) { S.items.splice(i + 1 + k, 0, Object.assign({}, x, { row: y.row, id: y.id, w: y.w, h: y.h, more: [], who: y.who })); });
        closeDialog(); fit(); drawGrid(); drawFoot();
      } }, T("Done", "Fertig"))));
    dialog(box);
  }
  function dialog(box) {
    closeDialog();
    S.dialog = h("div", { class: "tgr-dark", onclick: function (e) { if (e.target === S.dialog) closeDialog(); } }, box);
    layer().appendChild(S.dialog);
    var b = box.querySelector("[data-focus]") || box.querySelector("button");
    if (b) b.focus();
  }
  /* "Accept the rest": never the default, always with a look at what it would do. */
  async function acceptRest() {
    var f = S.f, q = { tags: f.tags, perf: f.perf && f.perf.id, kind: f.kind === "" ? null : +f.kind, lo: f.lo, hi: f.hi, filter: keysOf(S.filter) };
    try {
      await S.queue;
      var e = await api("rest", q);
      if (!e.count) return say(T("Nothing left in this range.", "In diesem Bereich ist nichts mehr offen."));
      var what = f.tags.map(tagName).concat(f.perf ? [f.perf.name] : []).join(" + ");
      dialog(h("div", { class: "tgr-box" }, h("h3", null, T("Tag the rest without looking?", "Den Rest ungesehen taggen?")),
        h("p", null, T("All ", "Alle "), h("b", { text: num(e.count) }), T(" remaining pictures and scenes between ", " übrigen Bilder und Szenen zwischen "), f.lo, T(" and ", " und "), f.hi, " % ", S.filter.length > 0 && [T("that match ", "aus "), h("b", { text: S.filter.map(filterName).join(" + ") }), " "], T("get ", "bekommen "), h("b", { text: what }), "."),
        h("p", null, T("Expected mistakes: about ", "Erwartete Fehler: etwa "), h("b", { text: num(e.wrong) }), T(", at worst about ", ", schlimmstenfalls etwa "), h("b", { text: num(e.wrong_max) }), "."),
        e.answers < 50 && h("p", { class: "tgr-warn" }, T("This estimate stands on only " + e.answers + " answers in this range. Check a few pages first.", "Diese Schätzung beruht auf nur " + e.answers + " Antworten in diesem Bereich. Prüfe erst ein paar Seiten.")),
        h("p", { class: "tgr-dim" }, T("The AI does not learn from this. You can undo it as one step.", "Die KI lernt daraus nicht. Du kannst es als einen Schritt rückgängig machen.")),
        lasts(e.count),
        h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", "data-focus": "1", onclick: closeDialog }, T("Cancel", "Abbrechen")),
          f.sort !== "random" && h("button", { class: "tgr-b", title: T("The surest ones are always right. Only a random page shows how good the rest is.", "Die sichersten stimmen immer. Erst eine Zufallsseite zeigt, wie gut der Rest ist."), onclick: function () {
            closeDialog(); S.seed = Math.floor(Math.random() * 1e6); setF({ sort: "random" });
          } }, T("Check a random page first", "Erst eine Zufallsseite prüfen")),
          h("button", { class: "tgr-b danger", onclick: function (ev) { ev.target.disabled = true; closeDialog(); startJob("rest", Object.assign({ go: e.count }, q)); } }, T("Tag all " + num(e.count), "Alle " + num(e.count) + " taggen")))));
    } catch (x) { oops(x); }
  }
  /* Long saves (accept the rest, a big undo, all descriptions) run in the service. A line on top shows how far they are. */
  function lasts(n) {
    var p = S.st.pace, slow = S.st.slow_by || [];
    return p * n > 20 && h("p", { class: "tgr-dim" }, T("This takes about " + dur(p * n) + ".", "Das dauert etwa " + dur(p * n) + ".") + (slow.length && p > 0.03 ? " " + T("It is slow because the plugin " + slow.join(", ") + " starts a program for every changed picture.", "So langsam ist es, weil das Plugin " + slow.join(", ") + " für jedes geänderte Bild ein Programm startet.") : ""));
  }
  async function startJob(name, body) {
    try { await S.queue; S.myJob = (await api(name, body)).job.id; await refresh(); } catch (e) { oops(e); }
  }
  function drawJob() {
    var el = S.jobEl, j = S.st && S.st.job;
    if (!el) return;
    clear(el);
    if (!j || j.state !== "running") return;
    add(el, [h("progress", { max: j.total, value: j.done }), h("span", null, { rest: T("Tagging the rest: ", "Tagge den Rest: "), undo: T("Taking back: ", "Nehme zurück: "), details: T("Writing descriptions to Stash: ", "Schreibe Beschreibungen in Stash: "), "details out": T("Taking descriptions out of Stash: ", "Nehme Beschreibungen aus Stash: ") }[j.what], num(j.done), T(" of ", " von "), num(j.total)),
      j.what !== "undo" && h("button", { class: "tgr-b", disabled: j.stop, onclick: async function () { try { await api("job", { stop: true }); await refresh(); } catch (e) { oops(e); } } }, j.stop ? T("Stopping …", "Hält an …") : T("Stop", "Stoppen"))]);
  }
  function watchJob() {
    var j = S.st && S.st.job;
    if (!j) return;
    if (j.state === "running") { S.jobSeen = j.id; clearTimeout(S.jobTimer); S.jobTimer = setTimeout(refresh, 1200); return; }
    if (S.jobSeen !== j.id && S.myJob !== j.id) return;
    var mine = S.myJob === j.id;
    S.jobSeen = S.myJob = null;
    if (mine && j.action && j.what === "rest") S.mine.push(j.action);
    if (j.state === "error") oops(new Error(T("Stopped after " + num(j.done) + " of " + num(j.total) + ": ", "Abgebrochen nach " + num(j.done) + " von " + num(j.total) + ": ") + j.error));
    else if (j.what === "undo") say(T("Taken back: ", "Zurückgenommen: ") + j.label);
    else if (j.what === "rest") say((j.state === "stopped" ? T("Stopped. ", "Gestoppt. ") : "") + T(num(j.changed || 0) + " tags added.", num(j.changed || 0) + " Tags gesetzt."), !!j.action);
    else say((j.state === "stopped" ? T("Stopped. ", "Gestoppt. ") : "") + (j.what === "details" ? T(num(j.changed || 0) + " descriptions written.", num(j.changed || 0) + " Beschreibungen geschrieben.") : T(num(j.changed || 0) + " descriptions taken out.", num(j.changed || 0) + " Beschreibungen entfernt.")));
    if (j.what === "rest" || j.what === "undo") { S.next = null; again(true); }
    if (S.tab === "scan") { render(); loadHistory(); }
  }
  /* In line with the saves. Without anything done in this tab yet the last step may be long ago: then it asks first. */
  function takeBack(id) {
    return S.queue = S.queue.then(function () {
      var u = S.st && S.st.undo;
      if (id || S.mine.length) return undoNow(id);
      if (!u) return;
      dialog(h("div", { class: "tgr-box" }, h("h3", null, T("Take back the last step?", "Den letzten Schritt zurücknehmen?")), h("p", null, h("b", { text: u.label })),
        h("p", { class: "tgr-dim" }, T("It was made before this page was opened: ", "Er ist von vor dem Öffnen dieser Seite: "), new Date(u.ts * 1000).toLocaleString([], { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })),
        h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", onclick: closeDialog }, T("Cancel", "Abbrechen")), h("button", { class: "tgr-b main", "data-focus": "1", onclick: function () { closeDialog(); takeBack(u.id); } }, T("Take it back", "Zurücknehmen")))));
    });
  }
  async function undoNow(id) {
    try {
      id = id || S.mine[S.mine.length - 1];             // the last step of this tab; after a reload the last one of all
      var r, row = S.back[id], ids = [].concat(id || []);       // several: answers by swiping, one step in the list
      try { r = await api("undo", ids.length > 1 ? { ids: ids } : id ? { id: ids[0] } : {}); } finally { S.mine = S.mine.filter(function (x) { return ids.indexOf(x) < 0; }); }
      if (r.job) { S.myJob = r.job.id; return refresh(); }
      say(T("Taken back: ", "Zurückgenommen: ") + r.label);
      S.next = null;
      await refresh();
      if (row !== undefined) S.skip = S.skip.filter(function (x) { return x !== row; });
      if (S.tab === "scan") loadHistory(); else again(true, row);
    } catch (e) { oops(e); }
  }
  /* The filter has changed or something was taken back: ask for the open tab again. */
  function again(undone, row) {
    if (S.tab === "check" && !S.f.tags.length && !S.f.perf) parts.check.load();
    else if (grid()) loadBatch();
    else if (S.tab === "single") loadOne(row);
    else if (parts[S.tab]) (parts[S.tab].again || parts[S.tab].load)(undone, row);
  }

  // ------------------------------------------------------------ names (grid)
  function closePop() { if (S.pop) { S.pop.remove(); S.pop = null; } }
  function openWho(x, el) {
    closePop();
    var p = S.pop = h("div", { class: "tgr-pop", onclick: function (e) { e.stopPropagation(); } }), w = x.who, secs = p.appendChild(h("div", { class: "tgr-secs" }));
    async function send(o) {
      closePop();
      try {
        var r = await api("person", Object.assign({ rows: rowsOf(x) }, o));
        x.who = r.who;
        if (S.f.perf && (o.no === S.f.perf.id || o.drop === S.f.perf.id || (o.yes && o.yes !== S.f.perf.id))) { S.items = S.items.filter(function (y) { return y !== x; }); }
        fit(); drawGrid(); drawFoot(); say(T("Name saved.", "Name gespeichert."), true);
      } catch (e) { oops(e); }
    }
    w.has.forEach(function (k) {
      secs.appendChild(h("div", { class: "tgr-row2" }, mug(k.id, 64), h("b", { text: k.name }), h("span", { class: "tgr-dim" }, T("already in Stash", "schon in Stash")),
        h("button", { class: "tgr-b", onclick: function () { send({ drop: k.id }); } }, T("Remove", "Entfernen"))));
    });
    var replace = w.has.length === 1 ? { drop: w.has[0].id } : {};
    w.faces.forEach(function (f) {
      var c = h("div", { class: "tgr-cands" }), sec = h("div", { class: "tgr-sec" }, h("div", { class: "tgr-row2" }, face(x, f, 84), h("span", { class: "tgr-dim" }, w.has.length ? T("Somebody else?", "Jemand anderes?") : T("Who is it?", "Wer ist das?"))), c);
      secs.appendChild(sec);
      candidates(c, f, 3, function (k) { send(Object.assign({ yes: k.id, face: f.face }, replace)); }, function (k) { send({ no: k.id, face: f.face }); });
    });
    p.appendChild(picker(w.faces.length ? T("Another name …", "Anderer Name …") : T("Add a name …", "Name hinzufügen …"), people, function (k) { send(Object.assign({ yes: k.id, face: w.faces.length === 1 ? w.faces[0].face : null }, replace)); }));
    document.body.appendChild(p);
    var r = el.getBoundingClientRect();
    function put() {
      var W = p.offsetWidth, H = p.offsetHeight;
      p.style.left = Math.max(8, Math.min(window.innerWidth - W - 8, r.left)) + "px";
      p.style.top = Math.max(8, Math.min(window.innerHeight - H - 8, r.bottom - H - 34)) + "px";
    }
    put();
    if (window.ResizeObserver) new ResizeObserver(put).observe(p);                // more candidates: it grows, and stays on the screen
  }
  /* Three candidates and "show more", used in the grid and in single mode. */
  function candidates(box, f, n, onpick, onno, picked) {
    var list = f.cand.slice();
    function draw(end) {
      clear(box);
      list.slice(0, n).forEach(function (k) {
        var on = picked && picked() === k.id;
        box.appendChild(h("span", { class: "tgr-cand card" + (on ? " on" : "") }, h("button", { onclick: function () { onpick(k); }, "aria-pressed": picked ? String(!!on) : null }, mug(k.id, 84), h("span", { class: "nm" }, on ? "✓ " : "", k.name), h("small", { text: (k.p < 1 ? "<1" : pc(k.p)) + " %" })),
          onno && k.p >= 20 && h("button", { class: "x", title: T("Not this person", "Nicht diese Person"), onclick: function () { onno(k); } }, "✕")));
      });
      if (!list.length) box.appendChild(h("span", { class: "tgr-dim" }, T("No similar performer.", "Kein ähnlicher Darsteller.")));
      if (!end) box.appendChild(h("button", { class: "tgr-b link", onclick: function () { n += 6; more(); } }, T("Show more", "Mehr zeigen")));
    }
    function more() {
      if (list.length >= n) return draw();
      api("people", { face: f.face, skip: list.length, n: n - list.length }).then(function (r) {
        var end = r.list.length < n - list.length;
        list = list.concat(r.list.filter(function (k) { return !list.some(function (y) { return y.id === k.id; }); }));
        f.cand = list; draw(end);
      }).catch(oops);
    }
    draw(); if (list.length < n) more();
  }

  function pageBatch(box) {
    var f = S.f, on = (S.st && S.st.tags) || [], old = S.tab === "check";
    if (old && !f.tags.length && !f.perf) return parts.check.page(box);
    box.appendChild(h("div", { class: "tgr-bar" },
      old ? field(T("Already in Stash, and the AI doubts it", "Schon in Stash, und die KI zweifelt"), h("div", { class: "tgr-chips" }, h("button", { class: "tgr-b", onclick: function () { setF({ tags: [], perf: null }); go("check"); } }, "‹ ", T("All tags", "Alle Tags")),
        f.perf && mug(f.perf.id, 44), h("b", { class: "tgr-what" }, f.perf ? f.perf.name : tagName(f.tags[0]))), "grow") : field(f.tags.length + (f.perf ? 1 : 0) > 1 ? T("Tags and name (all of them must fit)", "Tags und Name (alle müssen passen)") : T("Tags and performer", "Tags und Darsteller"),
        h("div", { class: "tgr-chips" }, f.tags.map(function (t, i) {
          return [i > 0 && h("span", { class: "tgr-and" }, T("AND", "UND")), h("button", { class: "tgr-chip", title: T("Remove", "Entfernen"), onclick: function () { setF({ tags: f.tags.filter(function (y) { return y !== t; }) }); } }, tagName(t), " ✕")];
        }), f.perf && [f.tags.length > 0 && h("span", { class: "tgr-and" }, T("AND", "UND")), whoChip(f.perf, function () { setF({ perf: null }); })],
          picker(T("+ tag", "+ Tag"), function (q) { return search(on.filter(function (t) { return f.tags.indexOf(t.id) < 0; }), q); }, function (t) { setF({ tags: f.tags.concat([t.id]) }); }),
          !f.perf && picker(T("+ performer", "+ Darsteller"), function (q, from) { return people(q, from, true); }, function (p) { setF({ perf: { id: p.id, name: p.name } }); })), "grow"),
      field(T("Only what matches", "Nur was passt zu"), filterField(S.filter, setFilter)),
      field(T("How sure is the AI?", "Wie sicher ist die KI?"), range(f.lo, f.hi, (S.data && S.data.hist) || new Array(20).fill(0), function (a, b) { setF({ lo: a, hi: b }); })),
      field(T("Show", "Zeigen"), select(f.kind, [["", T("pictures + scenes", "Bilder + Szenen")], ["0", T("pictures", "Bilder")], ["1", T("scenes", "Szenen")]], function (v) { setF({ kind: v }); })),
      field(T("Order", "Reihenfolge"), select(f.sort, (old ? [["doubt", T("most doubtful first", "zweifelhafteste zuerst")]] : []).concat([["sure", T("surest first", "sicherste zuerst")], ["unsure", T("most unsure first (teaches most)", "unsicherste zuerst (lehrt am meisten)")], ["stack", T("biggest stacks first", "größte Stapel zuerst")], ["new", T("newest first", "neueste zuerst")], ["views", T("most viewed first", "meistgesehene zuerst")], ["random", T("random", "zufällig")]]),
        function (v) { S.seed = Math.floor(Math.random() * 1e6); setF({ sort: v }); })),
      field(T("They start", "Sie starten"), select(f.start, [["auto", T("as the AI thinks", "wie die KI meint")], ["yes", T("ticked", "angehakt")], ["no", T("not ticked", "nicht angehakt")]], function (v) { S.flip = {}; setF({ start: v }, true); drawFoot(); })),
      field(T("Size", "Größe"), h("input", { type: "range", class: "tgr-size", min: 130, max: 560, step: 10, value: f.size, oninput: debounce(function (e) { setF({ size: +e.target.value }, true); drawFoot(); }, 60) })),
      field(T("Near copies", "Fast gleiche"), select(f.stacks ? "1" : "", [["1", T("together", "zusammen")], ["", T("one by one", "einzeln")]], function (v) { setF({ stacks: !!v }); }))));
    S.hint = h("div", { class: "tgr-hint" });
    if (S.data || S.filter.length) { box.appendChild(S.hint); drawHint(); }
    S.grid = h("div", { class: "tgr-grid" });
    box.appendChild(S.grid);
    S.foot = h("div", { class: "tgr-foot" });
    box.appendChild(S.foot);
    drawFoot(); fit(); drawGrid(); drawFoot();
  }
  function drawHint() {
    var f = S.f, acc = (S.data && S.data.acc) || {};
    if (S.hint && S.tab === "check") return add(clear(S.hint), [filterNote(), h("span", null, T("Click what is wrong. What stays ticked keeps ", "Klicke an, was falsch ist. Was angehakt bleibt, behält "), f.perf ? T("the name.", "den Namen.") : T("the tag.", "den Tag.")),
      h("span", { class: "tgr-dim" }, T("The AI learns from both.", "Die KI lernt aus beidem."))]);
    if (S.hint) add(clear(S.hint), [filterNote(), S.data && f.tags.map(function (t) {
      var a = acc[t] || {};
      return h("span", null, h("b", { text: tagName(t) }), a.right === null || a.right === undefined ? T(": nothing left here", ": hier nichts mehr offen") : [T(": about " + a.right + " % right here, ±" + a.margin, ": hier etwa " + a.right + " % richtig, ±" + a.margin),
        h("span", { class: a.n < 20 ? "tgr-warn" : "tgr-dim" }, " (" + (a.n ? T(many(a.n, "answer", "answers") + " in this range", many(a.n, "Antwort", "Antworten") + " in diesem Bereich") : T("no answers yet", "noch keine Antworten")) + (a.n < 20 ? T(", still a guess", ", noch geschätzt") : "") + ")")]);
    }), f.tags.length + (f.perf ? 1 : 0) > 1 && h("span", { class: "tgr-dim" }, T("Not ticked = not all of these. Nothing is said about a single one.", "Nicht angehakt = nicht alle davon. Über die einzelnen sagt das nichts."))]);
  }
  /* Often the AI is not sure about anything yet, above all with tags it only knows by a sentence. Then the way in is the likeliest ones. */
  function nothingHere() {
    var f = S.f, d = S.data || {}, top = -1, fresh = f.tags.some(function (t) { return S.st.tags.some(function (x) { return x.id === t && x.n < 20; }); });
    if (S.tab === "check") return [h("p", null, d.open ? T("Nothing is left in this range.", "In diesem Bereich ist nichts mehr übrig.") : T("Everything is checked here.", "Hier ist alles geprüft.")), h("button", { class: "tgr-b main", onclick: function () { setF({ tags: [], perf: null }); go("check"); } }, T("Back to the list", "Zurück zur Liste"))];
    (d.hist || []).forEach(function (n, i) { if (n) top = i; });
    if (top < 0) return T("Nothing is open here any more. Choose something else.", "Hier ist nichts mehr offen. Wähle etwas anderes.");
    return [h("p", null, T("Nothing is open in this range. The likeliest of the " + num(d.open) + " others reach about " + (5 * top + 5) + " %.", "In diesem Bereich ist nichts offen. Die wahrscheinlichsten der " + num(d.open) + " anderen erreichen etwa " + (5 * top + 5) + " %.")),
      fresh && h("p", { class: "tgr-dim" }, T("The AI hardly knows this tag yet. Tick what fits on a page or two, then it has learned what you mean by it.", "Die KI kennt diesen Tag noch kaum. Hake auf ein, zwei Seiten an, was passt, dann hat sie gelernt, was du damit meinst.")),
      h("button", { class: "tgr-b main", onclick: function () { setF({ lo: 0, hi: 100, sort: "sure" }); } }, T("Show the likeliest ones", "Die wahrscheinlichsten zeigen"))];
  }
  function drawGrid() {
    var g = S.grid, f = S.f;
    if (!g || !grid()) return;
    clear(g);
    if (!S.page.length) {
      var none = !((S.st && S.st.tags) || []).length;
      g.appendChild(h("div", { class: "tgr-empty" }, S.loading || S.saving ? T("Loading …", "Lädt …") : none ? [T("No tag is switched on yet. ", "Noch ist kein Tag eingeschaltet. "), h("button", { class: "tgr-b", onclick: function () { go("tags"); } }, T("Choose tags", "Tags auswählen"))]
        : f.tags.length || f.perf ? nothingHere()
          : [T("Choose a tag or a performer. ", "Wähle einen Tag oder Darsteller. "), h("span", { class: "tgr-chips center" }, search(S.st.tags, "").slice(0, 40).map(function (t) { return h("button", { class: "tgr-b", onclick: function () { setF({ tags: [t.id] }); } }, t.name); }))]));
      return;
    }
    var i = 0;
    S.lines.forEach(function (l) { g.appendChild(h("div", { class: "tgr-linebox" }, l.items.map(function (x) { return tile.call(l, x, i++); }))); });
  }
  function drawFoot() {
    var el = S.foot;
    if (!el || !grid()) return;
    var yes = S.page.filter(ticked), d = S.data;
    clear(el);
    var old = S.tab === "check", bad = S.page.length - yes.length;
    if (old && !S.f.tags.length && !S.f.perf) return;
    add(el, [old ? h("button", { class: "tgr-b " + (bad ? "danger" : "main"), disabled: !S.page.length || S.loading, onclick: savePage }, bad ? T("Remove from " + bad + ", keep on " + yes.length + " ", "Bei " + bad + " entfernen, bei " + yes.length + " behalten ") : T("All of them are right ", "Alle stimmen "), h("kbd", null, "Enter"))
      : h("button", { class: "tgr-b main", disabled: !S.page.length || S.loading, onclick: savePage }, T("Save page ", "Seite speichern "), h("kbd", null, "Enter")),
      !old && S.page.length > 0 && h("span", null, T(yes.length + " fit (" + num(count(yes)) + " with near copies), " + (S.page.length - yes.length) + " don't", yes.length + " passen (" + num(count(yes)) + " mit fast gleichen), " + (S.page.length - yes.length) + " nicht")),
      h("button", { class: "tgr-b", disabled: !S.page.length, onclick: flipAll }, T("All / none ", "Alle / keine "), h("kbd", null, "A")), undoButton(),
      h("span", { class: "grow" }), S.saving > 0 && h("span", { class: "tgr-dim", title: S.st && S.st.slow_by && S.st.slow_by.length ? T("Slow because of the plugin ", "Langsam wegen des Plugins ") + S.st.slow_by.join(", ") : "" }, S.saving > 1 ? T("saving " + S.saving + " pages …", "speichert " + S.saving + " Seiten …") : T("saving …", "speichert …")), d && h("span", { class: "tgr-dim" }, T(num(d.stacks) + " open in this range", num(d.stacks) + " offen in diesem Bereich")),
      !old && S.page.length > 0 && h("button", { class: "tgr-b link", onclick: acceptRest }, T("Accept the rest …", "Rest übernehmen …"))]);
  }
  function undoButton() {
    var u = S.st && S.st.undo;
    return h("button", { class: "tgr-b", disabled: !u && !S.saving, title: u && (!S.mine.length || S.mine[S.mine.length - 1] === u.id) ? u.label : "", onclick: function () { takeBack(); } }, T("Undo ", "Rückgängig "), h("kbd", null, "U"));
  }

  // ------------------------------------------------------------ single
  var ORDERS = function () {
    return [["gain", T("Most to gain: many sure tags at once", "Lohnt am meisten: viele sichere Tags auf einmal")], ["unsure", T("Teach the AI: where it is most unsure", "KI anlernen: wo sie am unsichersten ist")],
      ["quick", T("Quick wins: clear cases first", "Schnell erledigt: klare Fälle zuerst")], ["stack", T("Biggest stacks first", "Größte Stapel zuerst")], ["rare", T("Rare tags first", "Seltene Tags zuerst")],
      ["face", T("Unknown faces first", "Unbekannte Gesichter zuerst")], ["new", T("Newest first", "Neueste zuerst")], ["views", T("Most viewed first", "Meistgesehene zuerst")], ["random", T("Random", "Zufällig")]];
  };
  function setO(o, again) { Object.assign(S.o, o); store("single", S.o); if (again) { S.skip = []; S.next = null; S.from = null; loadOne(); } }
  function within(p) { return S.o.mode === "all" || (S.o.mode === "within" && p >= S.o.lo - 0.5 && p <= S.o.hi + 0.5); }
  function preselect() {
    var x = S.one, all = S.o.mode === "all";
    S.sel = {}; S.un = {}; S.who = {}; S.off = {}; S.extra = [];
    if (!x) return;
    howMany(x);
    listed(x).forEach(function (t) { if (within(t.p)) S.sel[t.id] = true; });
    x.who.faces.forEach(function (f) { var c = f.cand[0]; if (!f.perf && c && (within(c.p) && (all ? c.p >= 1 : true))) S.who[f.face] = c.id; });
  }
  /* With all tags switched on, one picture can have 60 likely ones. Nobody checks 60: the likeliest are listed, the
     others on a click, and only what was listed can count as "no". Unless the user has chosen a number. */
  function howMany(x) {
    var last = -1, sure = x.tags.filter(function (t) { return t.p >= 40; }).length, room = innerHeight < 850 ? 12 : 20;
    if (S.o.mode === "within") x.tags.forEach(function (t, i) { if (within(t.p)) last = i; });
    S.rows = S.o.most ? x.tags.length : Math.min(x.tags.length, Math.max(S.rows || 0, 10, Math.min(room, sure), last + 1));
  }
  function listed(x) { return x.tags.slice(0, S.rows); }
  /* Another length of the list. What is already ticked, named or written stays, as long as it is still in the list. */
  async function relist(v) {
    var x = S.one, my = ++S.req, old = {}, now = {};
    setO({ most: v }); S.next = null;
    if (!x) return loadOne();
    try {
      var d = await api("next", Object.assign(asking(), { row: x.row }));
      if (my !== S.req || !d.item) return;
      x.tags.forEach(function (t) { old[t.id] = true; });
      x.tags = d.item.tags; x.low = d.item.low; S.rows = 0; howMany(x);
      listed(x).forEach(function (t) { now[t.id] = true; if (!old[t.id] && within(t.p)) S.sel[t.id] = true; });
      S.adds = S.adds.filter(function (t) { return !now[t.id]; });
      S.adds.forEach(function (t) { now[t.id] = true; });
      Object.keys(S.sel).forEach(function (k) { if (!now[k]) delete S.sel[k]; });
      render();
    } catch (e) { oops(e); }
  }
  /* Listed and not ticked: "no". Below 4 % only if somebody asked for that many, and that says nothing. */
  function refused(x) { return S.o.rest === "no" ? listed(x).filter(function (t) { return !S.sel[t.id] && (t.p >= 4 || S.un[t.id]); }) : []; }
  function asking() { return { most: S.o.most === "all" ? 100000 : +S.o.most || 0, details: true }; }
  function askNext(skip) {
    return api("next", Object.assign(asking(), { order: S.o.order, kind: S.o.kind === "" ? null : +S.o.kind, tag: S.o.tag ? S.o.tag.id : null, perf: S.o.perf ? S.o.perf.id : null, filter: keysOf(S.filter), skip: skip, seed: S.oseed || 0 }));
  }
  async function loadOne(row) {
    var my = ++S.req;
    try {
      if (row !== undefined) await S.queue;              // another picture does not depend on what is still being saved
      var d = row !== undefined ? await api("next", Object.assign(asking(), { row: row })) : S.next || await askNext(S.skip);
      if (my !== S.req) return;
      S.next = null; S.one = d.item; S.left = d.left; S.adds = []; S.rows = 0; preselect(); startText();
      if (S.tab === "single") render();
      if (!S.one) return;
      var text = writes(S.one) ? writeText(S.one) : S.one.writing;
      if (row === undefined) {
        var n = await askNext(S.skip.concat([S.one.row], S.one.more));
        if (my !== S.req) return;
        S.next = n;
        if (n.item && n.item.kind === 0) { new Image().src = thumb(n.item); new Image().src = "/image/" + n.item.id + "/image"; }
        await text;                                      // the text for this one first, then the one for the next
        if (S.next === n && n.item && writes(n.item)) writeText(n.item);
      }
    } catch (e) { oops(e); }
  }

  // ---- the description
  function sentences(t) { return t.match(/[^.!?\n]+[.!?]*["”’')\]]*\s*|\s+/g) || []; }
  function there(x) { return (x.details || "").trim(); }              // what Stash has now
  function ourText() { return sentences(S.d.text).filter(function (s, i) { return !S.d.off[i]; }).join("").trim(); }
  function auto() { return !!(S.st && S.st.describer) && (S.o.dauto === undefined ? S.st.describer_fast : S.o.dauto); }
  function writes(x) { return auto() && !x.desc && !x.writing && !x.failed && typeof x.details === "string" && (!there(x) || S.o.dtick === "always"); }
  function ticks() {
    var r = S.o.dtick || "empty", t = there(S.one);
    return typeof S.one.details === "string" && !!S.d.text && t !== ourText() && (r === "always" || (r === "empty" && !t));
  }
  function startText() {
    var x = S.one;
    S.d = { text: x && x.desc || "", first: x && x.desc || "", off: {}, mine: !!(x && x.mine), how: "add", size: S.o.dsize || "normal" };
    if (x) S.d.tick = ticks();
  }
  /* Lets the model describe a picture, either the one on the screen or already the next one. Ticked tags are passed on as facts. */
  function writeText(x, size, again) {
    var mine = x === S.one, yes = x.has.map(function (t) { return t.id; }), no = [];
    x.tags.forEach(function (t) { if (mine ? S.sel[t.id] : within(t.p)) yes.push(t.id); else if (mine && S.un[t.id]) no.push(t.id); });
    if (mine) S.adds.forEach(function (t) { if (S.sel[t.id]) yes.push(t.id); });
    size = size || S.o.dsize || "normal"; x.failed = "";
    x.writing = api("describe", { row: x.row, yes: yes, no: no, size: size, again: !!again }).then(function (r) {
      x.writing = null; x.desc = x.desc || r.text;
      if (x !== S.one || S.d.edit) return;
      S.d.first = S.d.first || r.text;
      Object.assign(S.d, { text: r.text, off: {}, mine: false, size: size });
      if (!S.d.hand) S.d.tick = ticks();
    }, function (e) {
      x.writing = null;
      x.failed = /^busy/.test(e.message) ? T("No text right now: the scan is using the graphics card.", "Gerade kein Text: Der Scan benutzt die Grafikkarte.") : T("No text: ", "Kein Text: ") + e.message;
    }).then(function () { if (x === S.one) { drawText(); drawFootOne(); } });
    if (mine) drawText();
    return x.writing;
  }
  function editText(done) {
    var d = S.d;
    if (!d.edit) { if (S.one && typeof S.one.details === "string") { d.edit = true; d.draft = ourText() || there(S.one); d.own = !ourText(); drawText(); } return; }
    d.edit = false;
    if (done && d.draft.trim() !== (ourText() || there(S.one))) {
      Object.assign(d, { text: d.draft.trim(), off: {}, mine: true, hand: true, tick: !!d.draft.trim() });
      if (d.own) d.how = "set";                                        // the text from Stash itself was changed
    }
    drawText(); drawFootOne();
  }
  /* What goes to the service together with the tags. */
  function textOut() {
    var x = S.one, d = S.d, t = ourText();
    if (typeof x.details !== "string") return null;
    if (d.tick && t && t !== there(x)) return { text: t, how: there(x) && there(x) !== (x.desc || "").trim() ? d.how : "set", was: x.details, mine: d.mine || t !== d.text.trim() };
    return d.hand && !d.tick && d.text ? { no: true } : null;
  }
  function tickText(on) { S.d.tick = on; S.d.hand = true; drawText(); drawFootOne(); }
  function drawText() {
    var el = S.textEl, x = S.one, d = S.d;
    if (!el || !x) return;
    clear(el);
    var t = ourText(), old = there(x), foreign = old && old !== (x.desc || "").trim(), can = S.st.describer, known = typeof x.details === "string";
    function act(label, fn, off, title) { return h("button", { class: "tgr-b link tight", disabled: !!off, title: title, onclick: fn }, label); }
    if (d.edit) {
      var ta = h("textarea", { class: "tgr-in full", rows: Math.min(12, Math.max(4, Math.ceil(d.draft.length / 70) + 1)), "aria-label": T("Description", "Beschreibung"), oninput: function () { d.draft = ta.value; }, onkeydown: function (e) {
        if (e.key === "Escape") { editText(false); e.stopPropagation(); } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { editText(true); e.preventDefault(); e.stopPropagation(); }
      } });
      ta.value = d.draft;
      add(el, [h("b", null, T("Description", "Beschreibung")), ta, h("div", { class: "tgr-row2" }, h("button", { class: "tgr-b main", onclick: function () { editText(true); } }, T("Done ", "Fertig "), h("kbd", null, T("Ctrl+Enter", "Strg+Enter"))), h("button", { class: "tgr-b", onclick: function () { editText(false); } }, T("Cancel ", "Abbrechen "), h("kbd", null, "Esc")))]);
      if (S.focused !== x.row) { S.focused = x.row; ta.focus(); }
      return;
    }
    S.focused = null;
    var same = t && t === old, busy = !!x.writing;
    el.appendChild(h("div", { class: "tgr-row2" }, t && !same && known ? h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: d.tick, onchange: function (e) { tickText(e.target.checked); } }), h("b", null, T("Description ", "Beschreibung ")), h("kbd", null, "D")) : h("b", null, T("Description", "Beschreibung")),
      h("span", { class: "tgr-dim" }, !known ? T("Stash does not answer, so nothing is written", "Stash antwortet nicht, darum wird nichts geschrieben") : same ? T("is in Stash", "steht in Stash") : !t ? "" : !foreign ? T("goes into Stash's details field", "kommt in Stashs Details-Feld") : T("Stash already has a text:", "Stash hat schon einen Text:")),
      foreign && t && !same && known && select(d.how, [["add", T("add this one below it", "diesen darunter anhängen")], ["set", T("replace it with this one", "durch diesen ersetzen")]], function (v) { d.how = v; }),
      h("span", { class: "grow" }), known && act([t || old ? T("Edit ", "Ändern ") : T("Write it yourself ", "Selbst schreiben "), h("kbd", null, "E")], function () { editText(); }),
      can && act(t ? T("New text", "Neuer Text") : T("Let the AI write one", "KI schreiben lassen"), function () { writeText(x, d.size, !!t); }, busy, T("The ticked tags are passed on as facts.", "Die angehakten Tags werden als Tatsachen mitgegeben.")),
      can && t && act(T("Shorter", "Kürzer"), function () { writeText(x, d.size === "long" ? "normal" : "short"); }, busy || d.size === "short"), can && t && act(T("Longer", "Länger"), function () { writeText(x, d.size === "short" ? "normal" : "long"); }, busy || d.size === "long"),
      d.first && t !== d.first.trim() && act(T("Original", "Original"), function () { Object.assign(d, { text: d.first, off: {}, mine: !!x.mine, size: S.o.dsize || "normal" }); if (!d.hand) d.tick = ticks(); drawText(); drawFootOne(); })));
    if (d.text) el.appendChild(h("p", { class: "tgr-text tgr-room" + (d.tick || same ? "" : " off") }, sentences(d.text).map(function (s, i) {
      function flipIt() { d.off[i] = !d.off[i]; d.hand = true; d.tick = !!ourText(); drawText(); drawFootOne(); }
      return s.trim() ? h("span", { role: "button", tabindex: "0", "aria-pressed": String(!d.off[i]), class: d.off[i] ? "out" : "", title: d.off[i] ? T("Click: take it back in", "Klick: wieder aufnehmen") : T("Click: leave this sentence out", "Klick: diesen Satz weglassen"),
        onclick: flipIt, onkeydown: function (e) { if (e.key === " ") { e.preventDefault(); flipIt(); } } }, s) : s;
    })));
    if (busy) el.appendChild(h("p", { class: "tgr-dim" + (d.text ? "" : " tgr-room") }, T("Writing a text … (the first one takes a little longer)", "Schreibt einen Text … (der erste dauert etwas länger)")));
    else if (x.failed) el.appendChild(h("p", { class: "tgr-warn" }, x.failed));
    if (foreign) el.appendChild(h("p", { class: "tgr-dim tgr-there" }, h("b", null, T("In Stash: ", "In Stash: ")), old));
    el.appendChild(h("div", { class: "tgr-row2 small" }, h("span", { class: "tgr-dim" }, T("Ticked at the start", "Am Anfang angehakt")), select(S.o.dtick || "empty", [["empty", T("if Stash has none yet", "wenn Stash noch keine hat")], ["always", T("always", "immer")], ["never", T("never", "nie")]], function (v) { setO({ dtick: v }); d.hand = false; d.tick = ticks(); drawText(); drawFootOne(); if (writes(x)) writeText(x); }),
      can && h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: auto(), onchange: function (e) { setO({ dauto: e.target.checked }); if (writes(x)) writeText(x); } }), T("write one for every picture I open", "für jedes geöffnete Bild eine schreiben")),
      can && select(S.o.dsize || "normal", [["short", T("short", "kurz")], ["normal", T("medium", "mittel")], ["long", T("long", "lang")]], function (v) { setO({ dsize: v }); }, { "aria-label": T("Length", "Länge") })));
  }

  function saveOne() {
    var x = S.one;
    if (!x) return;
    if (S.d.edit) editText(true);
    var yes = Object.keys(S.sel).filter(function (k) { return S.sel[k]; }).map(Number), no = refused(x).map(function (t) { return t.id; }), names = [], text = textOut();
    Object.keys(S.who).forEach(function (f) { if (S.who[f]) names.push({ perf: S.who[f], face: +f, yes: true }); });
    Object.keys(S.off).forEach(function (k) { var p = k.split(":"); if (S.who[p[0]] !== +p[1]) names.push({ perf: +p[1], face: +p[0], yes: false }); });
    S.extra.forEach(function (p) { names.push({ perf: p.id, yes: true }); });
    var rows = rowsOf(x), k = names.filter(function (p) { return p.yes; }).length, body = { rows: rows, yes: yes, no: no, people: names };
    if (text) body.desc = text;
    S.pending++;
    S.queue = S.queue.then(function () { return api("solo", body); }).then(function (r) {
      S.back[r.action] = x.row;
      var wrote = text && text.text;
      if (wrote && r.texts.indexOf(x.row) < 0) return say(T("The tags are saved, but not the description: its field in Stash has changed meanwhile.", "Die Tags sind gespeichert, die Beschreibung aber nicht: Ihr Feld in Stash hat sich inzwischen geändert."), true, true);
      var what = [];
      if (yes.length || (!k && !wrote)) what.push(LANG === "de" ? many(yes.length, "Tag", "Tags") : many(yes.length, "tag", "tags"));
      if (k) what.push(LANG === "de" ? many(k, "Name", "Namen") : many(k, "name", "names"));
      if (wrote) what.push(what.length ? T("the description", "die Beschreibung") : T("Description", "Beschreibung"));
      var last = what.pop();
      say((what.length ? what.join(", ") + T(" and ", " und ") + last : last) + (rows.length > 1 ? T(" saved on " + rows.length + " near copies.", " gespeichert, auf " + rows.length + " fast gleichen.") : T(" saved.", " gespeichert.")), true);
      refresh();
    }).catch(function (e) {
      S.next = null; S.skip = S.skip.filter(function (y) { return y !== x.row; });      // nothing was saved: show it again
      if (S.tab === "single") loadOne(x.row);
      oops(new Error(T("Not saved: ", "Nicht gespeichert: ") + e.message));
    }).then(function () { S.pending--; });
    S.skip.push(x.row); S.from = null; loadOne();
  }
  function skipOne() { if (S.one) { S.skip.push(S.one.row); S.from = null; loadOne(); } }

  /* For good, so it always asks, and Enter alone does not do it. Only the one on the screen, near copies stay. */
  function deleteOne() {
    var x = S.one, scene = x && x.kind === 1;
    if (!x) return;
    dialog(h("div", { class: "tgr-box" }, h("h3", null, scene ? T("Delete this scene?", "Diese Szene löschen?") : T("Delete this picture?", "Dieses Bild löschen?")), h("p", null, h("b", { text: x.file || link(x) })),
      h("p", null, x.zip ? T("It is removed from Stash. Its file is inside a zip archive and stays there.", "Der Eintrag in Stash wird gelöscht. Die Datei liegt in einem Zip-Archiv und bleibt dort.") : T("It is removed from Stash, and its file is deleted from the disk. This cannot be undone.", "Der Eintrag in Stash und die Datei auf der Platte werden gelöscht. Das lässt sich nicht rückgängig machen.")),
      x.more.length > 0 && h("p", { class: "tgr-dim" }, T(many(x.more.length, "near copy stays", "near copies stay") + ".", many(x.more.length, "fast gleiche Kopie bleibt", "fast gleiche Kopien bleiben") + ".")),
      h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", "data-focus": "1", onclick: closeDialog }, T("Cancel", "Abbrechen")), h("button", { class: "tgr-b danger", onclick: function () { closeDialog(); if (S.one === x) deleteNow(x); } }, T("Delete", "Löschen")))));
  }
  function deleteNow(x) {
    S.pending++;
    S.queue = S.queue.then(function () { return api("delete", { row: x.row }); }).then(function () {
      Object.keys(S.back).forEach(function (a) { if (S.back[a] === x.row) delete S.back[a]; });      // an undo must not go back to it
      say(T("Deleted: ", "Gelöscht: ") + (x.file || link(x)));
      refresh();
    }).catch(function (e) {
      S.next = null; S.skip = S.skip.filter(function (y) { return y !== x.row; });
      if (S.tab === "single") loadOne(x.row);
      oops(new Error(T("Not deleted: ", "Nicht gelöscht: ") + e.message));
    }).then(function () { S.pending--; });
    S.skip.push(x.row); S.from = null; loadOne();
  }

  // ---- the page
  function pageSingle(box) {
    var o = S.o, x = S.one;
    box.appendChild(h("div", { class: "tgr-bar" }, field(T("Which one comes next", "Was kommt als Nächstes"), select(o.order, ORDERS(), function (v) { S.oseed = Math.floor(Math.random() * 1e6); setO({ order: v }, true); })),
      field(T("Show", "Zeigen"), select(o.kind, [["", T("pictures + scenes", "Bilder + Szenen")], ["0", T("pictures", "Bilder")], ["1", T("scenes", "Szenen")]], function (v) { setO({ kind: v }, true); })),
      field(T("Only with", "Nur mit"), h("div", { class: "tgr-chips" }, o.tag ? h("button", { class: "tgr-chip", onclick: function () { setO({ tag: null }, true); } }, o.tag.name, " ✕") : picker(T("tag …", "Tag …"), function (q) { return search(S.st.tags, q); }, function (t) { setO({ tag: { id: t.id, name: t.name } }, true); }),
        o.perf ? whoChip(o.perf, function () { setO({ perf: null }, true); }) : picker(T("performer …", "Darsteller …"), function (q, from) { return people(q, from, true); }, function (p) { setO({ perf: { id: p.id, name: p.name } }, true); }))),
      field(T("Only what matches", "Nur was passt zu"), filterField(S.filter, setFilter)),
      field(T("Tags in the list", "Tags in der Liste"), select(o.most || "", [["", T("the likely ones", "die wahrscheinlichen")], ["10", "10"], ["20", "20"], ["30", "30"], ["50", "50"], ["100", "100"], ["all", T("all", "alle")]], relist)),
      h("span", { class: "grow" }), h("span", { class: "tgr-dim self" }, S.left ? T(num(S.left) + " to look at", num(S.left) + " anzusehen") : "")));
    if (S.filter.length) box.appendChild(h("div", { class: "tgr-hint" }, filterNote()));
    S.sideEl = S.textEl = null;
    if (!x) { box.appendChild(h("div", { class: "tgr-empty" }, x === undefined || S.loading ? T("Loading …", "Lädt …") : T("Nothing left in this order. Choose another one.", "In dieser Reihenfolge ist nichts mehr offen. Wähle eine andere."))); return; }
    if (!S.med || S.med.x !== x) S.med = { x: x, el: media(x) };           // the same video goes on when the page is drawn again
    var one = h("div", { class: "tgr-one" }, h("div", { class: "tgr-stage" }, S.med.el, h("div", { class: "tgr-cap" }, h("a", { href: link(x), target: "_blank", rel: "noopener", text: x.file || link(x) }),
      x.more.length > 0 && h("span", null, T(" stands for " + (x.more.length + 1) + " nearly identical ones", " steht für " + (x.more.length + 1) + " fast gleiche")))));
    one.appendChild(divider(one));
    one.appendChild(S.sideEl = h("div", { class: "tgr-side" }));
    box.appendChild(one);
    box.appendChild(S.foot = h("div", { class: "tgr-foot" }));
    drawSide();
  }
  /* The line between picture and tags can be moved, the browser remembers it. */
  function divider(one) {
    var bar = h("div", { class: "tgr-split", role: "separator", tabindex: "0", "aria-orientation": "vertical", "aria-label": T("Width of the picture", "Breite des Bildes"), title: T("Drag: more room for the picture or for the tags. Double click: as it was.", "Ziehen: mehr Platz für das Bild oder die Tags. Doppelklick: wie am Anfang."),
      onpointerdown: function (e) { e.preventDefault(); bar.setPointerCapture(e.pointerId); var r = one.getBoundingClientRect(); bar.onpointermove = function (m) { set(100 * (m.clientX - r.left) / r.width); }; },
      onpointerup: function () { bar.onpointermove = null; store("split", S.split); }, ondblclick: function () { S.split = null; store("split", null); show(); },
      onkeydown: function (e) { if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return; e.preventDefault(); e.stopPropagation(); set((S.split || 50) + (e.key === "ArrowLeft" ? -2 : 2)); store("split", S.split); } });
    function show() { if (S.split) one.style.setProperty("--pic", S.split + "%"); else one.style.removeProperty("--pic"); bar.setAttribute("aria-valuenow", Math.round(S.split || 50)); }
    function set(p) { S.split = Math.round(10 * Math.min(75, Math.max(20, p))) / 10; show(); }
    show();
    return bar;
  }
  /* Everything beside the picture. A tick draws only this again, so a video keeps playing. */
  function drawSide() {
    var side = S.sideEl, x = S.one, o = S.o;
    if (!side || !x || S.tab !== "single") return;
    var f = document.activeElement, at = f && f.matches(":focus-visible") ? [].indexOf.call(side.querySelectorAll(".tgr-rowb"), f) : -1;   // somebody goes through the list with the keyboard
    clear(side);
    side.appendChild(drawNames(x));
    side.appendChild(h("div", { class: "tgr-has" }, h("span", { class: "tgr-lab" }, T("Tags in Stash", "Tags in Stash")), x.has.length ? x.has.map(function (t) { return h("b", { text: t.name }); }) : h("span", { class: "tgr-dim" }, T("none yet", "noch keine"))));
    side.appendChild(S.textEl = h("div", { class: "tgr-desc" }));
    drawText();
    side.appendChild(h("div", { class: "tgr-sel" }, h("span", { class: "tgr-lab" }, T("Select", "Auswählen")), [["within", T("within", "zwischen")], ["none", T("none", "keine")], ["all", T("all", "alle")]].map(function (m) {
      return h("button", { class: "tgr-b" + (o.mode === m[0] ? " on" : ""), "aria-pressed": String(o.mode === m[0]), onclick: function () { setO({ mode: m[0] }); preselect(); drawSide(); } }, m[1], " ", h("kbd", null, m[0] === "within" ? "W" : m[0] === "none" ? "N" : "A"));
    }), range(o.lo, o.hi, null, function (a, b) { setO({ lo: a, hi: b, mode: "within" }); preselect(); drawSide(); }), h("span", { class: "tgr-dim" }, T("stays for the next ones", "gilt auch für die nächsten"))));
    var list = h("div", { class: "tgr-rows" });
    listed(x).forEach(function (t, i) { list.appendChild(tagRow(t, i)); });
    side.appendChild(list);
    var hidden = x.tags.length - S.rows;
    if (hidden > 0) side.appendChild(h("button", { class: "tgr-b link left", onclick: function () {
      var from = S.rows;
      S.rows = Math.min(x.tags.length, from + 20);
      if (o.mode === "all") x.tags.slice(from, S.rows).forEach(function (t) { S.sel[t.id] = true; });
      drawSide();
    } }, T("Show more: " + many(hidden, "tag", "tags") + ", " + pc(x.tags[S.rows].p) + " % and less", "Mehr zeigen: " + many(hidden, "Tag", "Tags") + " mit " + pc(x.tags[S.rows].p) + " % und weniger")));
    if (!x.tags.length) list.appendChild(h("div", { class: "tgr-dim" }, T("No open suggestions for this one.", "Hier sind keine Vorschläge offen.")));
    side.appendChild(h("div", { class: "tgr-chips" }, S.adds.map(function (t) { return h("button", { class: "tgr-chip", onclick: function () { S.adds = S.adds.filter(function (y) { return y !== t; }); delete S.sel[t.id]; drawSide(); } }, t.name, " ✕"); }),
      picker(T("+ another tag", "+ weiterer Tag"), async function (q) {
        if (!S.tags) S.tags = (await api("tags")).tags;
        return search(S.tags.filter(function (t) { return !x.tags.some(function (y) { return y.id === t.id; }) && !x.has.some(function (y) { return y.id === t.id; }) && S.adds.indexOf(t) < 0; }), q);
      }, function (t) { S.adds.push(t); S.sel[t.id] = true; drawSide(); }), x.low > 0 && h("span", { class: "tgr-dim" }, o.most ? T(many(x.low, "tag", "tags") + " below that, not listed, stay open", many(x.low, "Tag", "Tags") + " darunter, nicht gelistet, bleiben offen") : T("Below 4 %: " + many(x.low, "tag", "tags") + ", not listed, stay open", "Unter 4 %: " + many(x.low, "Tag", "Tags") + ", nicht gelistet, bleiben offen"))));
    var again = at >= 0 && side.querySelectorAll(".tgr-rowb")[at];
    if (again) again.focus({ preventScroll: true });
    drawFootOne();
  }
  function drawFootOne() {
    var x = S.one, el = S.foot;
    if (!el || !x || S.tab !== "single") return;
    var n = Object.keys(S.sel).filter(function (k) { return S.sel[k]; }).length, k = Object.keys(S.who).filter(function (f) { return S.who[f]; }).length + S.extra.length;
    var open = listed(x).filter(function (t) { return !S.sel[t.id] && (t.p >= 4 || S.un[t.id]); }).length, text = textOut();
    add(clear(el), [h("button", { class: "tgr-b main", onclick: saveOne }, T("Save and next ", "Speichern und weiter "), h("kbd", null, "Enter")), h("button", { class: "tgr-b", onclick: skipOne }, T("Skip ", "Überspringen "), h("kbd", null, "→")), undoButton(),
      h("span", null, T(many(n, "tag", "tags") + ", " + many(k, "name", "names") + (text && text.text ? ", description" : "") + ". " + many(open, "other listed tag", "other listed tags") + " ", many(n, "Tag", "Tags") + ", " + many(k, "Name", "Namen") + (text && text.text ? ", Beschreibung" : "") + ". " + many(open, "weiterer gelisteter Tag", "weitere gelistete Tags") + " "),
        select(S.o.rest, [["no", T("count as “no”", "zählen als „nein“")], ["open", T("stay open", "bleiben offen")]], function (v) { setO({ rest: v }); })),
      h("button", { class: "tgr-b danger far", onclick: deleteOne }, T("Delete … ", "Löschen … "), h("kbd", null, T("Del", "Entf")))]);
  }
  function tagRow(t, i) {
    var on = !!S.sel[t.id];
    return h("div", { class: "tgr-row" + (on ? " on" : t.p < 4 ? " low" : "") }, h("button", { class: "tgr-rowb", "aria-pressed": String(on), onclick: function () { toggle(t.id); } }, h("kbd", null, i < 9 ? i + 1 : "·"), h("span", { class: "nm" }, on ? "✓ " : "", t.name),
      h("span", { class: "tgr-meter" }, h("i", { style: "width:" + t.p + "%" })), h("span", { class: "tgr-n", title: T("margin of error, from " + t.n + " answers", "Fehlerspanne, aus " + t.n + " Antworten") }, (t.p < 1 ? "<1" : pc(t.p)) + " % ±" + t.m)),
      t.at !== null && t.at !== undefined && h("button", { class: "tgr-b at", title: T("Jump to the moment", "Zur Stelle springen"), onclick: function () { var v = S.med.el; v.currentTime = t.at; v.play && v.play().catch(function () {}); } }, icon("Play", "▶"), " ", mmss(t.at)));
  }
  function toggle(id) { S.sel[id] = !S.sel[id]; if (S.sel[id]) delete S.un[id]; else S.un[id] = true; drawSide(); }
  function nameFace(f, k) {
    if (S.who[f.face] === k.id) { S.who[f.face] = null; S.off[f.face + ":" + k.id] = true; } else { S.who[f.face] = k.id; f.named = k; delete S.off[f.face + ":" + k.id]; }
    drawSide();
  }
  /* Names on top: the same selection rules as for tags. Not sure or switched off: three candidates and "show more". */
  function drawNames(x) {
    var box = h("div", { class: "tgr-names" });
    x.who.has.forEach(function (p) {
      box.appendChild(h("div", { class: "tgr-row2" }, h("span", { class: "tgr-lab" }, T("Performer", "Darsteller")), mug(p.id, 64), h("b", { text: p.name }), h("span", { class: "tgr-dim" }, T("already in Stash", "schon in Stash")),
        h("button", { class: "tgr-b link", onclick: async function () { try { var r = await api("person", { rows: rowsOf(x), drop: p.id }); say(r.removed ? T("Removed.", "Entfernt.") : "", true); loadOne(x.row); } catch (e) { oops(e); } } }, T("wrong, remove", "falsch, entfernen"))));
    });
    x.who.faces.filter(function (f) { return !f.perf; }).forEach(function (f) {
      var pick = S.who[f.face], best = f.cand[0], row = h("div", { class: "tgr-row2" }, face(x, f, 84), h("span", { class: "tgr-lab" }, T("Performer", "Darsteller")));
      function choose(k) { nameFace(f, k); }
      if (pick) {
        var k = f.cand.concat(f.named ? [f.named] : []).find(function (c) { return c.id === pick; }) || best;
        row.appendChild(h("span", { class: "tgr-cand on big" }, h("button", { "aria-pressed": "true", onclick: function () { choose(k); } }, mug(k.id, 84), "✓ ", k.name, k.p !== undefined && h("small", { text: " " + pc(k.p) + " %" }))));
      } else {
        var c = h("div", { class: "tgr-cands" });
        candidates(c, f, S.more[f.face] || 3, choose, null, function () { return S.who[f.face]; });
        row.appendChild(c);
        if (f.seen > 1) row.appendChild(h("span", { class: "tgr-dim" }, T("seen in " + num(f.seen) + " items", "in " + num(f.seen) + " Bildern gesehen")));
      }
      row.appendChild(picker(T("other name …", "anderer Name …"), people, function (p) { f.named = p; S.who[f.face] = p.id; drawSide(); }));
      box.appendChild(row);
    });
    if (!x.who.faces.length) box.appendChild(h("div", { class: "tgr-row2" }, h("span", { class: "tgr-lab" }, T("Performer", "Darsteller")), !x.who.has.length && h("span", { class: "tgr-dim" }, T("no face found", "kein Gesicht gefunden")),
      S.extra.map(function (p) { return whoChip(p, function () { S.extra = S.extra.filter(function (y) { return y !== p; }); drawSide(); }); }), picker(T("add a name …", "Name hinzufügen …"), people, function (p) { S.extra.push(p); drawSide(); })));
    return box;
  }

  // ------------------------------------------------------------ on the phone, with the plugin Remote Control
  /* What the open tab shows there and what its buttons do. How such a card is written is in docs/technical-overview.md of the repo.
   * This is asked several times a second, so it only reads what is there already. */
  function phoneCard() {
    if (!S.root || !S.st || !S.st.ready || S.st.few || S.down || S.loggedOut) return null;
    if (S.dialog && S.dialog.querySelector(".tgr-box")) return askCard();
    if (S.tab === "single") return oneCard();
    if (grid()) return gridCard();
    return (parts[S.tab] || {}).phone ? parts[S.tab].phone.see() : null;
  }
  function texts(el, what) { return [].map.call(el.querySelectorAll(what), function (x) { return x.textContent.trim(); }).filter(Boolean); }
  function askCard() {                                 // a question of the page, with its own buttons
    var d = S.dialog;
    return { id: "ask", name: "Tag Review", title: texts(d, "h3")[0] || "", text: texts(d, "p").join(" ").slice(0, 400),
      rows: [[].map.call(d.querySelectorAll(".tgr-end button"), function (b, i) { return { do: "button", v: i, label: b.textContent.trim(), tone: b.classList.contains("danger") ? "bad" : b.classList.contains("main") ? "main" : "" }; })] };
  }
  function undoKey() { return { do: "undo", label: T("Undo", "Rückgängig"), icon: "undo", small: true, off: !(S.st && S.st.undo) && !S.saving }; }
  function oneCard() {
    var x = S.one, l = [], t, had;
    if (!x) return { id: "none", name: T("One by one", "Einzeln"), text: x === undefined || S.loading ? T("Loading …", "Lädt …") : T("Nothing left in this order. Choose another one.", "In dieser Reihenfolge ist nichts mehr offen. Wähle eine andere."), foot: x === undefined ? null : [undoKey()] };
    t = ourText(); had = x.who.has.concat(x.has).map(function (y) { return y.name; });
    x.who.faces.forEach(function (f) {
      if (f.perf) return;
      var pick = S.who[f.face], c = f.cand.slice(0, 3);
      if (pick) c = f.cand.concat(f.named || []).filter(function (k) { return k.id === pick; }).slice(0, 1);
      c.forEach(function (k) { l.push({ do: "who", v: [f.face, k.id], label: k.name, note: k.p === undefined ? "" : pc(k.p) + " %", on: pick === k.id }); });
    });
    S.extra.forEach(function (p) { l.push({ do: "extra", v: p.id, label: p.name, on: true }); });
    listed(x).concat(S.adds).forEach(function (y) { l.push({ do: "tag", v: y.id, label: y.name, note: y.p === undefined ? "" : (y.p < 1 ? "<1" : pc(y.p)) + " %", on: !!S.sel[y.id] }); });
    if (t && t !== there(x) && typeof x.details === "string") l.push({ do: "text", v: 0, label: T("Description", "Beschreibung"), on: !!S.d.tick });
    function mode(m, label) { return { do: "mode", v: m, label: label, tone: S.o.mode === m ? "main" : "" }; }
    return {
      id: x.row, name: T("One by one", "Einzeln"), count: S.left ? T(num(S.left) + " to look at", num(S.left) + " anzusehen") : "", pic: thumb(x), video: x.kind === 1,
      text: had.length ? T("In Stash: ", "In Stash: ") + had.slice(0, 12).join(", ") + (had.length > 12 ? " …" : "") : "", note: t && t !== there(x) ? t.slice(0, 300) : "",
      tap: { do: "look" }, main: { do: "save" }, swipe: { right: { do: "save", label: T("Save", "Speichern") }, left: { do: "skip", label: T("Skip", "Überspringen") } }, list: l,
      ask: { do: "add", live: "find", label: T("Another tag", "Weiterer Tag"), suggest: (S.found || []).map(function (y) { return { label: y.name, v: y.id }; }) },
      rows: [[mode("within", T("Likely", "Sichere")), mode("none", T("None", "Keine")), mode("all", T("All", "Alle"))], [{ do: "delete", label: T("Delete …", "Löschen …"), icon: "trash", tone: "bad" }]],
      foot: [undoKey(), { do: "skip", label: T("Skip", "Überspringen") }, { do: "save", label: T("Save and next", "Speichern, weiter"), icon: "check", tone: "good" }]
    };
  }
  function gridCard() {
    var f = S.f, yes = S.page.filter(ticked).length, no = S.page.length - yes, old = S.tab === "check";
    if (!f.tags.length && !f.perf || !S.page.length) return null;
    return {
      id: S.tab, name: old ? T("Check", "Prüfen") : T("Review", "Prüfen"), count: S.data ? T(num(S.data.stacks) + " open", num(S.data.stacks) + " offen") : "", title: f.tags.map(tagName).concat(f.perf ? f.perf.name : []).join(" + "),
      text: old ? T(yes + " are right, " + no + " are not", yes + " stimmen, " + no + " nicht") : T(yes + " fit, " + no + " don't", yes + " passen, " + no + " nicht"),
      note: T("On the pad, the arrows go from picture to picture and OK changes a tick.", "Auf dem Pad gehen die Pfeile von Bild zu Bild, OK ändert den Haken."), rows: [[{ do: "flip", label: T("All or none", "Alle oder keine") }]],
      foot: [undoKey(), { do: "save", label: T("Save this page", "Seite speichern"), icon: "check", tone: "good" }]
    };
  }
  function phoneDo(n, v) {
    var x = S.one, d = S.dialog, b, f, k;
    if (d && d.querySelector(".tgr-box")) { b = n === "button" && d.querySelectorAll(".tgr-end button")[v]; if (b) b.click(); return; }
    if (parts[S.tab] && parts[S.tab].phone && !grid()) return parts[S.tab].phone.do(n, v);
    closeDialog(); closePop();
    if (n === "undo") takeBack();
    else if (grid()) { if (n === "save") savePage(); else if (n === "flip") flipAll(); }
    else if (S.tab !== "single" || !x) return;
    else if (n === "save") { S.found = null; saveOne(); }
    else if (n === "skip") { S.found = null; skipOne(); }
    else if (n === "delete") deleteOne();
    else if (n === "look") { b = S.med && S.med.el; if (x.kind === 0) { if (!d) zoom(x); } else if (b && b.play) { if (b.paused) b.play().catch(function () { }); else b.pause(); } }
    else if (n === "mode") { setO({ mode: v }); preselect(); drawSide(); }
    else if (n === "text") tickText(!S.d.tick);
    else if (n === "extra") { S.extra = S.extra.filter(function (p) { return p.id !== v; }); drawSide(); }
    else if (n === "who") { f = x.who.faces.find(function (y) { return y.face === v[0]; }); k = f && f.cand.concat(f.named || []).find(function (y) { return y.id === v[1]; }); if (k) nameFace(f, k); }
    else if (n === "tag") { if (S.adds.some(function (y) { return y.id === v; })) { S.adds = S.adds.filter(function (y) { return y.id !== v; }); delete S.sel[v]; drawSide(); } else toggle(v); }
    else if (n === "find" || n === "add") moreTags(x, n, v);
  }
  /* A tag that is not in the list: the phone sends what is typed, then the one that was chosen. */
  async function moreTags(x, n, v) {
    try { if (!S.tags) S.tags = (await api("tags")).tags; } catch (e) { return oops(e); }
    if (x !== S.one) return;
    var free = S.tags.filter(function (t) { return !x.has.some(function (y) { return y.id === t.id; }) && S.adds.indexOf(t) < 0; }), t;
    if (n === "find") { S.found = v ? search(free, String(v)).slice(0, 10) : null; return; }
    t = typeof v === "number" ? free.find(function (y) { return y.id === v; }) : v && search(free, String(v))[0];
    S.found = null;
    if (!t) return;
    if (!x.tags.some(function (y) { return y.id === t.id; })) S.adds.push(t);
    S.sel[t.id] = true; delete S.un[t.id]; drawSide();
  }
  (window.StashRemoteParts = window.StashRemoteParts || []).push({ see: phoneCard, do: phoneDo });

  // ------------------------------------------------------------ tags
  async function loadTags() { try { S.tags = (await api("tags")).tags; if (S.tab === "tags") render(); } catch (e) { oops(e); } }
  function pageTags(box) {
    var inp = h("input", { class: "tgr-in", type: "search", placeholder: T("Filter tags …", "Tags filtern …"), value: S.tagFilter, oninput: function () { S.tagFilter = inp.value; S.tagPage = 0; draw(); } });
    box.appendChild(h("div", { class: "tgr-bar" }, field(T("Find", "Suchen"), inp), field(T("Show", "Zeigen"), select(S.tagShow, [["on", T("switched on", "eingeschaltete")], ["off", T("switched off", "ausgeschaltete")], ["all", T("all", "alle")]], function (v) { S.tagShow = v; S.tagPage = 0; store("tagShow", v); draw(); })),
      field(T("Used at least", "Mindestens benutzt"), select(String(S.tagUsed), [["0", T("any", "egal")], ["5", "5 ×"], ["20", "20 ×"], ["100", "100 ×"]], function (v) { S.tagUsed = +v; S.tagPage = 0; draw(); })),
      h("p", { class: "tgr-dim self grow" }, T("“Right” is calculated from your own answers for everything that is still open above 75 %. The margin shrinks with every answer. Tags with a dash are not suggested. You can allow them one by one, or change the words behind it under Scan & rules. Tags about minors or youth stay blocked.",
        "„Richtig“ wird aus deinen Antworten berechnet, für alles, was über 75 % noch offen ist. Die Spanne wird mit jeder Antwort kleiner. Tags mit einem Strich werden nicht vorgeschlagen. Du kannst sie einzeln erlauben oder unter Scan & Regeln die Wörter dahinter ändern. Tags über Minderjährige oder Jugendliche bleiben gesperrt."))));
    box.lastChild.insertBefore(field(T("Rows on a page", "Zeilen je Seite"), select(String(S.tagMax), [["50", "50"], ["100", "100"], ["250", "250"], ["1000", num(1000)], ["0", T("all", "alle")]], function (v) { S.tagMax = +v; S.tagPage = 0; store("tagMax", S.tagMax); draw(); })), box.lastChild.lastChild);
    var wrap = h("div", { class: "tgr-wrap" }), line = h("div", { class: "tgr-many" });
    box.appendChild(line);
    box.appendChild(wrap);
    function draw() {
      clear(wrap); clear(line); S.tagLine = null;
      if (!S.tags) { wrap.appendChild(h("div", { class: "tgr-empty" }, T("Loading …", "Lädt …"))); return; }
      var l = S.tags.filter(has(S.tagFilter)).filter(function (t) { return t.used >= S.tagUsed && (S.tagShow === "all" || (S.tagShow === "on") === !!t.on); }).sort(function (a, b) { return (b.on - a.on) || (b.open || 0) - (a.open || 0) || b.used - a.used; });
      var off = l.filter(function (t) { return !t.on && !t.never; }), on = l.filter(function (t) { return t.on; });
      S.tagLine = function () {
        var b = S.st && S.st.busy && S.st.busy.tags;
        clear(line);
        if (b || S.switching) add(line, [h("progress", { max: b ? b[1] : 1, value: b ? b[0] : 0 }), h("span", null, b ? T("Preparing the tags: " + num(b[0]) + " of " + num(b[1]) + " …", "Bereite die Tags vor: " + num(b[0]) + " von " + num(b[1]) + " …") : T("One moment …", "Einen Moment …"))]);
        else add(line, [h("span", { class: "tgr-dim" }, T(many(l.length, "tag", "tags"), many(l.length, "Tag", "Tags"))),
          off.length > 1 && h("button", { class: "tgr-b", onclick: function () { switchMany(off, true); } }, T("Switch on all " + num(off.length), "Alle " + num(off.length) + " einschalten")),
          on.length > 1 && h("button", { class: "tgr-b", onclick: function () { switchMany(on, false); } }, T("Switch off all " + num(on.length), "Alle " + num(on.length) + " ausschalten"))]);
      };
      S.tagLine();
      var body = h("tbody"), size = S.tagMax || l.length || 1, pages = Math.ceil(l.length / size), from = Math.min(S.tagPage, Math.max(0, pages - 1)) * size;
      function turn() {
        return pages > 1 && h("div", { class: "tgr-turn" }, h("button", { class: "tgr-b", disabled: from === 0, onclick: function () { S.tagPage--; draw(); } }, "‹ ", T("back", "zurück")),
          h("span", null, T(num(from + 1) + " to " + num(Math.min(l.length, from + size)) + " of " + num(l.length), num(from + 1) + " bis " + num(Math.min(l.length, from + size)) + " von " + num(l.length))),
          h("button", { class: "tgr-b", disabled: from + size >= l.length, onclick: function () { S.tagPage++; draw(); wrap.scrollIntoView({ block: "start" }); } }, T("next", "weiter"), " ›"));
      }
      S.tagPage = from / size;
      add(wrap, turn());
      l.slice(from, from + size).forEach(function (t) {
        var a = t.acc || {}, r = t.recipe || {}, tr = h("tr", null, h("td", null, t.never ? h("span", { class: "tgr-dim", title: !t.can_allow ? T("The name or an alias is about minors or youth. This cannot be allowed.", "Im Namen oder einem Alias geht es um Minderjährige oder Jugendliche. Das lässt sich nicht erlauben.") : t.never === "own" ? T("Has one of your own words from Scan & rules in its name", "Enthält eines deiner eigenen Wörter aus Scan & Regeln") : t.never === "who" ? T("About who somebody is or how the picture came about: a picture often cannot show that", "Darüber, wer jemand ist oder wie das Bild entstanden ist: Das zeigt ein Bild oft nicht") : T("About the file or your work, not the picture", "Über die Datei oder deine Arbeit, nicht das Bild") }, "–")
          : h("input", { type: "checkbox", checked: t.on, "aria-label": T("Suggest ", "Vorschlagen: ") + t.name, onchange: function (e) { switchTag(t, { on: e.target.checked }, e.target); } })),
        h("td", null, h("b", { text: t.name })), h("td", { class: "tgr-n" }, num(t.used)), h("td", { class: "tgr-n" }, t.on && a.right !== null && a.right !== undefined ? a.right + " %" : "–"), h("td", { class: "tgr-n" }, t.on && a.margin ? "±" + a.margin : "–"),
        h("td", { class: "tgr-n" + (t.on && t.n < 20 ? " tgr-warn" : "") }, t.on || t.n ? T(t.yes + " yes, " + (t.n - t.yes) + " no", t.yes + " ja, " + (t.n - t.yes) + " nein") : "–"), h("td", { class: "tgr-n" }, t.on ? num(t.open) : "–"),
        h("td", { class: "tgr-look" }, t.never ? h("span", { class: "tgr-dim" }, t.can_allow ? T("not suggested unless you allow it", "wird nur vorgeschlagen, wenn du es erlaubst") : T("never suggested", "wird nie vorgeschlagen")) : [(r.labels || []).join(", "), r.labels && r.labels.length ? " · " : "", h("i", { text: r.text ? "“" + r.text + "”" : "" })]),
        h("td", null, t.can_allow && h("button", { class: "tgr-b", title: T("Then you can switch it on like any other tag", "Danach kannst du ihn wie jeden anderen Tag einschalten"), onclick: function (e) { switchTag(t, { allow: true }, e.target); } }, T("Allow", "Erlauben")), !t.never && h("button", { class: "tgr-b link", onclick: function () { editTag(t); } }, T("Change", "Ändern")), t.on && h("button", { class: "tgr-b", onclick: function () { kit.review({ tags: [t.id] }); } }, T("Review", "Prüfen")),
          t.allowed && h("button", { class: "tgr-b link", title: T("Not suggested any more. Your answers stay.", "Wird nicht mehr vorgeschlagen. Deine Antworten bleiben."), onclick: function (e) { switchTag(t, { allow: false }, e.target); } }, T("Block again", "Wieder sperren"))));
        body.appendChild(tr);
      });
      wrap.appendChild(h("table", { class: "tgr-table" }, h("thead", null, h("tr", null, [T("On", "An"), T("Tag", "Tag"), T("Used", "Benutzt"), T("Right", "Richtig"), T("Margin", "Spanne"), T("Your answers", "Deine Antworten"), T("Open above 75 %", "Offen über 75 %"), T("The AI looks for", "Die KI sucht"), ""].map(function (x, i) { return h("th", { text: x, class: i > 1 && i < 7 ? "tgr-n" : null }); }))), body));
      if (!l.length) wrap.appendChild(h("div", { class: "tgr-empty" }, S.tagShow === "on" && !S.tagFilter ? [T("No tag is switched on. ", "Kein Tag ist eingeschaltet. "), h("button", { class: "tgr-b", onclick: function () { S.tagShow = "all"; render(); } }, T("Show all tags", "Alle Tags zeigen"))] : T("No tag found.", "Kein Tag gefunden.")));
      add(wrap, turn());
    }
    draw();
  }
  async function switchMany(l, on) {                       // the first time, all those sentences are encoded: about 0.1 s per tag
    S.switching = true;
    if (S.tagLine) S.tagLine();
    var poll = setInterval(function () { refresh(); }, 1500);
    try {
      var r = await api("tag", { ids: l.map(function (t) { return t.id; }), on: on });
      say(on ? T(many(r.changed, "tag", "tags") + " switched on.", many(r.changed, "Tag", "Tags") + " eingeschaltet.") : T(many(r.changed, "tag", "tags") + " switched off. The answers stay.", many(r.changed, "Tag", "Tags") + " ausgeschaltet. Die Antworten bleiben."));
    } catch (e) { oops(e); }
    clearInterval(poll); S.switching = false;
    await refresh(); await loadTags();
  }
  async function switchTag(t, o, el) {
    if (el) el.disabled = true;
    try { Object.assign(t, await api("tag", Object.assign({ id: t.id }, o))); await refresh(); await loadTags(); return true; } catch (e) { if (el) { el.disabled = false; el.checked = !el.checked; } oops(e); return false; }
  }
  function editTag(t) {
    var r = t.recipe || {}, labels = (r.labels || []).slice(), chips = h("div", { class: "tgr-chips" }), txt = h("input", { class: "tgr-in full", type: "text", value: r.text || "", maxlength: 200 });
    function draw() {
      clear(chips);
      add(chips, labels.map(function (l) { return h("button", { class: "tgr-chip", onclick: function () { labels = labels.filter(function (y) { return y !== l; }); draw(); } }, l, " ✕"); }));
      chips.appendChild(picker(T("+ label", "+ Label"), function (q) { return q ? api("labels", { q: q }).then(function (d) { return d.labels.map(function (l) { return { id: l, name: l }; }); }) : []; }, function (l) { if (labels.indexOf(l.id) < 0) labels.push(l.id); draw(); }));
    }
    draw();
    dialog(h("div", { class: "tgr-box" }, h("h3", null, T("What does the AI look for: ", "Wonach sucht die KI: "), t.name), h("label", null, T("Labels it knows (one of them is enough)", "Labels, die sie kennt (eines reicht)")), chips, h("label", null, T("Sentence in English that describes such a picture", "Englischer Satz, der so ein Bild beschreibt")), txt,
      h("p", { class: "tgr-dim" }, T("Your answers stay. The AI starts from the new description and learns from them again.", "Deine Antworten bleiben. Die KI startet mit der neuen Beschreibung und lernt wieder daraus.")),
      h("div", { class: "tgr-end" }, t.own && h("button", { class: "tgr-b", onclick: async function () { if (await switchTag(t, { recipe: {} })) closeDialog(); } }, T("Automatic again", "Wieder automatisch")), h("button", { class: "tgr-b", onclick: closeDialog }, T("Cancel", "Abbrechen")),
        h("button", { class: "tgr-b main", onclick: async function () { if (await switchTag(t, { recipe: { labels: labels, text: txt.value, nude: r.nude } })) closeDialog(); } }, T("Save", "Speichern")))));
  }

  // ------------------------------------------------------------ search
  async function find() {
    if (S.q.trim().length < 2) return;
    S.found = null; S.finding = true; render();
    try { S.found = await api("find", { q: S.q }); } catch (e) { oops(e); }
    S.finding = false; if (S.tab === "find") render();
  }
  function pageFind(box) {
    var inp = h("input", { class: "tgr-in full", type: "search", value: S.q, placeholder: T("e.g. woman in a red dress on a balcony (English works best)", "z. B. woman in a red dress on a balcony (Englisch klappt am besten)"), oninput: function () { S.q = inp.value; }, onkeydown: function (e) { if (e.key === "Enter") { e.stopPropagation(); find(); } } });
    box.appendChild(h("div", { class: "tgr-bar" }, field(T("Describe what you are looking for", "Beschreibe, was du suchst"), inp, "grow"), h("button", { class: "tgr-b main self", onclick: find }, T("Search", "Suchen"))));
    var g = h("div", { class: "tgr-found" }), d = S.found;
    box.appendChild(g);
    if (S.finding) g.appendChild(h("div", { class: "tgr-empty" }, T("Searching …", "Sucht …")));
    else if (d && !d.items.length) g.appendChild(h("div", { class: "tgr-empty" }, T("Nothing found.", "Nichts gefunden.")));
    else if (d) d.items.forEach(function (x) {
      g.appendChild(h("button", { style: "flex:" + aspect(x) + " 1 " + aspect(x) * 230 + "px;max-width:" + aspect(x) * 300 + "px", title: x.desc || "", onclick: function (e) { if (e.ctrlKey || e.metaKey) return window.open(link(x), "_blank"); kit.single(x.row); } },
        still(x), x.words && h("span", { class: "tgr-badge" }, T("in the description", "in der Beschreibung"))));
    });
  }

  // ------------------------------------------------------------ scan and settings
  async function loadHistory() { try { S.history = (await api("history")).list; if (S.tab === "scan") render(); } catch (e) { oops(e); } }
  var WHY = function (s) {
    return { viewer: T("Paused, because somebody is viewing Stash", "Pause, weil gerade jemand Stash benutzt"), funscript: T("Paused, because a funscript is being made", "Pause, weil gerade ein Funscript entsteht"), time: s.begin ? T("Waits until ", "Wartet bis ") + clockTime(s.begin) : T("The time was up", "Die Zeit war um"), profiles: T("Looks at the performers' profile pictures first", "Schaut zuerst die Profilbilder der Darsteller an") + (s.refs ? " (" + num(s.refs[0]) + " / " + num(s.refs[1]) + ")" : "") }[s.why] || s.why || "";
  };
  function scanCard() {
    var s = (S.st && S.st.scan) || {}, run = ["running", "paused", "starting"].indexOf(s.state) >= 0, n = (s.done || 0) + (s.failed || 0), names = { running: T("Scanning", "Scannt"), paused: T("Paused", "Pause"), starting: T("Starting", "Startet"), done: T("Finished", "Fertig"), stopped: T("Stopped", "Gestoppt"), error: T("Stopped with an error", "Mit Fehler gestoppt"), idle: T("No scan running", "Kein Scan läuft") };
    return h("div", { class: "tgr-card" }, h("h3", null, names[s.state] || s.state, s.phase === "describe" && run ? T(": descriptions", ": Beschreibungen") : ""),
      run && (s.only || []).length > 0 && h("p", null, T("Only what matches: ", "Nur was passt zu: "), h("b", { text: s.only.map(function (n) { return filterName({ id: n, name: n }); }).join(" + ") })), WHY(s) && h("p", { class: s.state === "error" ? "tgr-warn" : "tgr-dim" }, WHY(s)),
      s.total > 0 && [h("div", { class: "tgr-prog" }, h("i", { style: "width:" + 100 * n / s.total + "%" })), h("p", null, num(n) + T(" of ", " von ") + num(s.total), s.failed ? T(", " + s.failed + " failed", ", " + s.failed + " fehlgeschlagen") : "", s.per_min ? T(" · " + s.per_min + " per minute · about " + dur(s.left_s) + " left", " · " + s.per_min + " pro Minute · noch etwa " + dur(s.left_s)) : "")],
      s.device && h("p", { class: "tgr-dim" }, s.device === "cpu" ? T("Runs on the processor", "Läuft auf dem Prozessor") : T("Runs on the graphics card", "Läuft auf der Grafikkarte") + (s.temp ? " (" + s.temp + " °C)" : "")),
      s.quick && s.quick.left > 0 && h("p", null, T("Looks at " + many(s.quick.left, "new or opened item", "new or opened items") + " in between.", "Schaut zwischendurch " + many(s.quick.left, "neuen oder geöffneten Eintrag", "neue oder geöffnete Einträge") + " an.")),
      s.close > 0 && h("p", null, T("Takes a close look at a scene for the Markers tab. That can take a minute or two, the scan goes on afterwards.", "Schaut sich gerade für den Tab Marker eine Szene genau an. Das kann ein, zwei Minuten dauern, danach geht der Scan weiter.")),
      run && h("button", { class: "tgr-b danger", onclick: async function (e) { e.target.disabled = true; try { await api("scan", { stop: true }); } catch (x) { oops(x); } refresh(true); } }, T("Stop", "Stoppen")));
  }
  function askDetails(on, n) {
    dialog(h("div", { class: "tgr-box" }, h("h3", null, on ? T("Write the descriptions to Stash?", "Die Beschreibungen in Stash schreiben?") : T("Take the descriptions out of Stash?", "Die Beschreibungen aus Stash herausnehmen?")),
      h("p", null, on ? T(num(n) + " descriptions go into the details fields, but only where the field is empty. You can take them out again.", num(n) + " Beschreibungen kommen in die Details-Felder, aber nur, wo das Feld leer ist. Du kannst sie wieder herausnehmen.")
        : T("The details field of " + num(n) + " pictures and scenes is emptied where it still holds exactly the text of the AI. What you wrote or changed stays.", "Bei " + num(n) + " Bildern und Szenen wird das Details-Feld geleert, wenn dort noch genau der Text der KI steht. Was du geschrieben oder geändert hast, bleibt.")), lasts(n),
      h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", "data-focus": "1", onclick: closeDialog }, T("Cancel", "Abbrechen")), h("button", { class: "tgr-b main", onclick: function () { closeDialog(); startJob("details", { all: on }); } }, on ? T("Write", "Schreiben") : T("Take out", "Herausnehmen")))));
  }
  function pageScan(box) {
    var st = S.st;
    if (!st) return;
    var i = st.items, o = Object.assign({ what: "both", order: "new", limit: 5000, from: "", until: "", daily: false, idle: true, look: true, describe: false, cores: 3, filter: [] }, S.scan), s = st.scan || {}, run = ["running", "paused", "starting"].indexOf(s.state) >= 0;
    function keep(k, conv) { return function (e) { var t = e.target; S.scan[k] = t.type === "checkbox" ? t.checked : conv ? conv(t.value) : t.value; store("scan", S.scan); if (k === "daily" || k === "all") render(); }; }
    function box_(k, text, dis) { return h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: o[k], disabled: dis, onchange: keep(k) }), text); }
    var all = o.limit === 0, limit = h("input", { class: "tgr-num w", type: "number", min: 1, step: 100, value: all ? 5000 : o.limit, disabled: all, onchange: keep("limit", function (v) { return Math.max(1, Math.round(+v) || 5000); }) });
    var form = h("div", { class: "tgr-card" }, h("h3", null, T("New scan", "Neuer Scan")),
      h("div", { class: "tgr-form" }, field(T("What", "Was"), select(o.what, [["both", T("pictures and scenes", "Bilder und Szenen")], ["pictures", T("pictures", "Bilder")], ["scenes", T("scenes", "Szenen")]], function (v) { S.scan.what = v; store("scan", S.scan); })),
        field(T("How many", "Wie viele"), h("div", { class: "tgr-chips" }, limit, h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: all, onchange: function (e) { S.scan.limit = e.target.checked ? 0 : 5000; store("scan", S.scan); render(); } }), T("all", "alle")))),
        field(T("Which first", "Welche zuerst"), select(o.order, [["new", T("newest", "neueste")], ["untagged", T("untagged ones", "ungetaggte")], ["views", T("most viewed", "meistgesehene")], ["random", T("random mix", "zufällige Mischung")], ["old", T("oldest", "älteste")]], function (v) { S.scan.order = v; store("scan", S.scan); })),
        field(T("Only what matches", "Nur was passt zu"), filterField(o.filter, function (l) { S.scan.filter = l; store("scan", S.scan); render(); })),
        field(T("Start", "Start"), h("input", { class: "tgr-in", type: "time", value: o.from, title: T("empty = now", "leer = jetzt"), onchange: keep("from") })), field(T("Until", "Bis"), h("input", { class: "tgr-in", type: "time", value: o.until, title: T("empty = until it is done", "leer = bis er fertig ist"), onchange: keep("until") })),
        field(T("Processor cores", "Prozessorkerne"), select(String(o.cores), [["1", "1"], ["2", "2"], ["3", "3"], ["4", "4"]], function (v) { S.scan.cores = +v; store("scan", S.scan); }))),
      h("div", { class: "tgr-form down" }, box_("idle", T("Only while nobody is viewing Stash (goes on " + st.settings.idle_minutes + " minutes after the last click)", "Nur solange niemand Stash benutzt (weiter " + st.settings.idle_minutes + " Minuten nach dem letzten Klick)")),
        box_("daily", T("Every day at these times, until everything is done (needs start and end)", "Jeden Tag zu diesen Zeiten, bis alles fertig ist (braucht Start und Ende)")), box_("look", T("Look for tags and names", "Tags und Namen suchen")),
        box_("describe", st.describer ? T("Write descriptions (slow, afterwards)", "Beschreibungen schreiben (langsam, danach)") : T("Write descriptions (model not installed)", "Beschreibungen schreiben (Modell nicht installiert)"), !st.describer)),
      h("button", { class: "tgr-b main", disabled: run || !st.ready, onclick: async function () {
        try { await api("scan", { opts: { what: o.what, order: o.order, limit: o.limit, from: o.from, until: o.until, daily: o.daily, idle: o.idle, look: o.look, describe: o.describe && st.describer, cores: o.cores, filter: keysOf(o.filter) } }); say(T("Scan started.", "Scan gestartet.")); setTimeout(function () { refresh(true); }, 700); } catch (e) { oops(e); }
      } }, run ? T("A scan is already running", "Es läuft schon ein Scan") : T("Start scan", "Scan starten")));
    var lib = h("div", { class: "tgr-card" }, h("h3", null, T("Library", "Bibliothek")), [[T("Pictures", "Bilder"), i.pictures], [T("Scenes", "Szenen"), i.scenes]].map(function (r) { return [h("p", null, r[0] + ": " + num(r[1][1]) + T(" of ", " von ") + num(r[1][0]) + T(" scanned", " gescannt")), h("div", { class: "tgr-prog" }, h("i", { style: "width:" + 100 * r[1][1] / Math.max(1, r[1][0]) + "%" }))]; }),
      h("p", { class: "tgr-dim" }, T(num(st.faces) + " faces, " + num(st.descs) + " descriptions" + (st.descs_in ? ", " + num(st.descs_in) + " of them in Stash's details fields" : ""), num(st.faces) + " Gesichter, " + num(st.descs) + " Beschreibungen" + (st.descs_in ? ", " + num(st.descs_in) + " davon in Stashs Details-Feldern" : ""))),
      st.descs > 0 && h("div", { class: "tgr-chips" }, st.descs_open > 0 && h("button", { class: "tgr-b", onclick: function () { askDetails(true, st.descs_open); } }, T("Write " + num(st.descs_open) + " to Stash's details …", num(st.descs_open) + " in Stashs Details schreiben …")),
        st.descs_in > 0 && h("button", { class: "tgr-b link", onclick: function () { askDetails(false, st.descs_in); } }, T("take them out again …", "wieder herausnehmen …")),
        h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: st.settings.details, onchange: function (e) { setting({ details: e.target.checked }); } }), T("Always write new ones there", "Neue immer dort eintragen"))),
      (st.slow_by || []).length > 0 && h("p", { class: "tgr-warn" }, T("Saving is slow" + (st.pace > 0.03 ? " (" + (Math.round(st.pace * 100) / 100) + " s per picture)" : "") + ": the plugin " + st.slow_by.join(", ") + " starts a program for every changed picture. If you do not need it, switch it off in Settings > Plugins.",
        "Speichern ist langsam" + (st.pace > 0.03 ? " (" + String(Math.round(st.pace * 100) / 100).replace(".", ",") + " s je Bild)" : "") + ": Das Plugin " + st.slow_by.join(", ") + " startet für jedes geänderte Bild ein Programm. Wenn du es nicht brauchst, schalte es unter Einstellungen > Plugins aus.")), i.failed > 0 && h("p", null, T(num(i.failed) + " could not be read. ", num(i.failed) + " waren nicht lesbar. "), h("button", { class: "tgr-b link", onclick: async function () { try { await api("scan", { again: true }); refresh(true); } catch (e) { oops(e); } } }, T("Try again next time", "Beim nächsten Mal nochmal"))),
      h("p", { class: "tgr-dim" }, st.sync.state === "running" ? T("Reading Stash's library: ", "Liest Stashs Bibliothek: ") + num(st.sync.done) + " / " + num(st.sync.total) : st.sync.state === "error" ? T("Sync failed: ", "Abgleich fehlgeschlagen: ") + st.sync.error : st.sync.at ? T("In step with Stash since ", "Abgeglichen um ") + clockTime(st.sync.at) : "", " ",
        st.sync.state !== "running" && h("button", { class: "tgr-b link", onclick: async function () { S.st.sync = { state: "running", done: 0, total: 0 }; render(); try { await api("sync", {}); } catch (e) { oops(e); } refresh(true); } }, T("now", "jetzt"))));
    var out = st.settings.leave_out;
    /* Two things of their own: whom to ask about, and whose pictures to show. */
    function genders() {
      function box(what, g, label) {
        var l = st.settings[what] || [];
        return h("td", { class: "tgr-n" }, h("input", { type: "checkbox", "aria-label": label, checked: l.indexOf(g) >= 0, onchange: function (e) {
          var o = {}; o[what] = e.target.checked ? l.concat([g]) : l.filter(function (y) { return y !== g; }); setting(o);
        } }));
      }
      return [h("table", { class: "tgr-table tgr-gender" }, h("thead", null, h("tr", null, h("th", null, ""), h("th", { class: "tgr-n" }, T("Don't ask about them", "Nicht nach ihnen fragen")), h("th", { class: "tgr-n" }, T("Hide their pictures", "Ihre Bilder ausblenden")))),
        h("tbody", null, [["male", T("Men", "Männer")], ["trans", "Trans"], ["none", T("No gender set", "Kein Geschlecht eingetragen")], ["female", T("Women", "Frauen")], ["other", T("Intersex, non-binary", "Inter, nicht-binär")]].map(function (g) {
          return h("tr", null, h("td", null, g[1], " ", h("small", { class: "tgr-dim", text: num((st.genders || {})[g[0]]) })), box("mute", g[0], T("Don't ask about: ", "Nicht fragen nach: ") + g[1]), box("hide", g[0], T("Hide pictures of: ", "Bilder ausblenden von: ") + g[1]));
        }))),
        h("p", { class: "tgr-dim" }, T("Not asked about: they are not suggested, and only their whole name finds them in the lists. Hidden: every picture and scene with one of them is gone from all tabs, also if somebody else is in it. Faces the AI does not recognize have no gender, so they still show up. A performer you create here has none either until you set it in Stash.",
          "Nicht gefragt: Sie werden nicht vorgeschlagen, und in den Listen findet sie nur der ganze Name. Ausgeblendet: Jedes Bild und jede Szene mit ihnen fehlt in allen Tabs, auch wenn noch jemand anderes darauf ist. Gesichter, die die KI nicht erkennt, haben kein Geschlecht und tauchen weiter auf. Auch ein Darsteller, den du hier anlegst, hat keines, bis du es in Stash einträgst."))];
    }
    /* Words in a tag's name that keep it from being suggested. The service has the lists; only the fixed one cannot be changed. */
    function words() {
      var w = st.words, off = st.settings.words_off || [], own = st.settings.words_own || [], inp = h("input", { class: "tgr-in", type: "text", maxlength: 40, "aria-label": T("Word to block", "Wort zum Sperren"), placeholder: T("a word, or wor* for any ending", "ein Wort, oder Wor* für jede Endung"), onkeydown: function (e) { if (e.key === "Enter") { e.preventDefault(); more(); } } });
      if (!w) return null;
      async function change(x) { S.wordsOpen = true; await setting(x); await loadTags(); }
      function more() { if (inp.value.trim()) change({ words_own: own.concat([inp.value]) }); }
      function group(k) {
        return h("div", { class: "tgr-chips" }, w[k].map(function (x) {
          var no = off.indexOf(x) >= 0;
          return h("button", { class: "tgr-chip only tgr-word" + (no ? "" : " on"), "aria-pressed": String(!no), title: no ? T("Does not block. Click to block again.", "Sperrt nicht. Klick sperrt wieder.") : T("Blocks. Click to switch it off.", "Sperrt. Klick schaltet es aus."), onclick: function () { change({ words_off: no ? off.filter(function (y) { return y !== x; }) : off.concat([x]) }); } }, x);
        }));
      }
      return h("details", { class: "tgr-words", open: !!S.wordsOpen, ontoggle: function (e) { S.wordsOpen = e.target.open; } }, h("summary", null, T("Words that block a tag", "Wörter, die einen Tag sperren"), h("small", { class: "tgr-dim" }, off.length || own.length ? T(" (" + off.length + " switched off, " + own.length + " of your own)", " (" + off.length + " ausgeschaltet, " + own.length + " eigene)") : "")),
        h("p", { class: "tgr-dim" }, T("A tag with one of these words in its name is not suggested. Click a word to switch it off or on. A * stands for any ending. When a word starts to block, its tags are switched off; your answers stay. When it stops, switch its tags on under Tags. Tags you have allowed one by one stay allowed.",
          "Ein Tag mit einem dieser Wörter im Namen wird nicht vorgeschlagen. Ein Klick schaltet ein Wort aus oder ein. Ein * steht für jede Endung. Sperrt ein Wort neu, werden seine Tags ausgeschaltet, deine Antworten bleiben. Sperrt es nicht mehr, schalte seine Tags unter Tags ein. Einzeln erlaubte Tags bleiben erlaubt.")),
        h("label", null, T("Your own words", "Deine eigenen Wörter")), h("div", { class: "tgr-chips" }, own.map(function (x) { return h("button", { class: "tgr-chip", title: T("Remove", "Entfernen"), onclick: function () { change({ words_own: own.filter(function (y) { return y !== x; }) }); } }, x, " ✕"); }), inp, h("button", { class: "tgr-b", onclick: more }, T("Block", "Sperren"))),
        h("label", null, T("Who somebody is, or how the picture came about", "Wer jemand ist oder wie das Bild entstanden ist")), group("who"),
        h("label", null, T("The file or your work", "Die Datei oder deine Arbeit")), group("work"),
        h("label", null, T("Minors and youth: always blocked", "Minderjährige und Jugendliche: immer gesperrt")), h("div", { class: "tgr-chips" }, w.fixed.concat([T("an age in years", "ein Alter in Jahren")]).map(function (x) { return h("span", { class: "tgr-fact" }, x); })),
        h("p", { class: "tgr-dim" }, T("These also count in aliases and in the sentences of “The AI looks for”.", "Sie zählen auch in Aliasen und in den Sätzen bei „Die KI sucht“.")),
        off.length > 0 && h("button", { class: "tgr-b link", onclick: function () { change({ words_off: [] }); } }, T("Switch all given words on again", "Alle vorgegebenen Wörter wieder einschalten")));
    }
    async function setting(x) { try { S.st.settings = await api("settings", x); await refresh(true); } catch (e) { oops(e); } }
    var set = h("div", { class: "tgr-card" }, h("h3", null, T("Rules", "Regeln")), h("label", null, T("Leave out completely: everything with one of these tags (private people)", "Ganz auslassen: alles mit einem dieser Tags (private Personen)")),
      h("div", { class: "tgr-chips" }, out.map(function (t) { return h("button", { class: "tgr-chip", title: T("Remove", "Entfernen"), onclick: function () { setting({ leave_out: out.filter(function (y) { return y !== t; }) }); } }, t, " ✕"); }), picker(T("+ tag", "+ Tag"), async function (q) { if (!S.tags) S.tags = (await api("tags")).tags; return search(S.tags.filter(function (t) { return out.indexOf(t.name) < 0; }), q); }, function (t) { setting({ leave_out: out.concat([t.name]) }); })),
      h("p", { class: "tgr-dim" }, T("No suggestions, no names, no descriptions for them (" + many(i.left_out, "item", "items") + "). Performers who appear there are never suggested (" + num(st.private) + ").", "Keine Vorschläge, keine Namen, keine Beschreibungen dafür (" + many(i.left_out, "Eintrag", "Einträge") + "). Darsteller, die dort vorkommen, werden nie vorgeschlagen (" + num(st.private) + ").")),
      h("label", null, T("Performers by gender, as set in Stash", "Darsteller nach Geschlecht, wie in Stash eingetragen")), genders(), words(),
      h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: st.settings.faces, onchange: function (e) { setting({ faces: e.target.checked }); } }), T("Recognize performers by their face", "Darsteller am Gesicht erkennen")),
      h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: st.settings.rush, onchange: function (e) { setting({ rush: e.target.checked }); } }), T("Look at new imports right away (for the Inbox)", "Neue Importe sofort anschauen (für den Eingang)")),
      (st.settings.no_markers || []).length > 0 && h("div", { class: "tgr-chips" }, h("span", { class: "tgr-lab self" }, T("Never proposed as markers", "Nie als Marker vorgeschlagen")), st.settings.no_markers.map(function (t) {
        return h("button", { class: "tgr-chip", title: T("Propose again", "Wieder vorschlagen"), onclick: async function () { try { await api("markers.never", { tag: t, on: false }); refresh(true); } catch (e) { oops(e); } } }, tagName(t), " ✕"); })),
      h("label", { class: "tgr-check" }, T("Somebody counts as viewing for", "Jemand gilt als anwesend für"), h("input", { class: "tgr-num", type: "number", min: 1, max: 120, value: st.settings.idle_minutes, onchange: function (e) { setting({ idle_minutes: +e.target.value || 5 }); } }), T("minutes after the last click", "Minuten nach dem letzten Klick")));
    var hist = h("div", { class: "tgr-card" }, h("h3", null, T("What was saved", "Was gespeichert wurde")), !S.history ? T("Loading …", "Lädt …") : !S.history.length ? T("Nothing yet.", "Noch nichts.") : h("div", { class: "tgr-hist2" }, S.history.map(function (a) {
      return h("div", { class: a.undone ? "gone" : "" }, h("span", { class: "tgr-dim" }, new Date(a.ts * 1000).toLocaleString([], { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })), h("span", { class: "grow", text: a.label }), a.undone ? h("span", { class: "tgr-dim" }, T("taken back", "zurückgenommen")) : h("button", { class: "tgr-b link", onclick: function () { takeBack(a.ids.length > 1 ? a.ids : a.id); } }, T("Undo", "Rückgängig")));
    })));
    box.appendChild(h("div", { class: "tgr-cards" }, scanCard(), form, lib, set, hist));
    S.foot = null;
  }

  // ------------------------------------------------------------ frame
  var TABS = function () {
    return [[["inbox", T("Inbox", "Eingang")]], [["batch", T("Batch", "Viele")], ["single", T("Single", "Einzeln")], ["swipe", T("Swipe", "Wischen")]],
      [["people", T("People", "Personen")], ["markers", T("Markers", "Marker")], ["galleries", T("Galleries", "Galerien")], ["check", T("Check", "Kontrolle")]],
      [["map", T("Map", "Karte")], ["find", T("Search", "Suche")]], [["funscripts", "Funscripts"]], [["tags", "Tags"], ["stats", T("Statistics", "Statistik")], ["scan", T("Scan & rules", "Scan & Regeln")]]];
  };
  function tidy() {                                  // a tag that was switched off cannot stay chosen
    if (!S.st || !S.st.ready) return;
    function on(id) { return S.st.tags.some(function (t) { return t.id === id; }); }
    S.fb.tags = S.fb.tags.filter(on); S.fc.tags = S.fc.tags.filter(on);
    if (S.o.tag && !on(S.o.tag.id)) S.o.tag = null;
  }
  function go(tab) {
    if (tab === "check" || tab === "batch") { S.data = null; S.items = []; S.page = []; S.req++; }
    S.tab = tab; S.f = tab === "check" ? S.fc : S.fb;
    store("tab", tab); closePop(); closeDialog(); tidy();
    if (tab === "single") S.one = undefined;
    render();
    if (tab === "check" && !S.f.tags.length && !S.f.perf) parts.check.load();
    else if (grid()) loadBatch(); else if (tab === "single") { S.next = null; loadOne(); } else if (tab === "tags") loadTags(); else if (tab === "scan") { loadHistory(); refresh(true); }
    else if (parts[tab]) parts[tab].load();
  }
  function render() {
    var r = S.root;
    if (!r) return;
    var y = r.scrollTop, focus = document.activeElement && r.contains(document.activeElement) && document.activeElement.type === "search" ? document.activeElement : null, caret = focus && focus.selectionStart;
    var bar = r.querySelector(".tgr-tabs"), left = bar ? bar.scrollLeft : 0;
    each("hide");
    r.classList.toggle("tgr-fit", ["markers", "map", "swipe"].indexOf(S.tab) >= 0);       // these fill exactly one screen
    clear(r); S.grid = S.foot = S.hint = S.sideEl = S.textEl = S.badge = null;
    var st = S.st, s = st && st.scan, f = st && st.funscript;
    r.appendChild(h("div", { class: "tgr-head" }, h("b", { text: T("Tag Review", "Tag Review") }), h("div", { class: "tgr-tabs", role: "tablist" }, TABS().map(function (g) {
      return h("span", null, g.map(function (t) {
        return h("button", { role: "tab", "aria-selected": String(S.tab === t[0]), onclick: function () { go(t[0]); } }, t[1], t[0] === "inbox" && (S.badge = h("i", { class: "tgr-new", text: S.inbox && S.inbox.new ? num(S.inbox.new) : "" })));
      }));
    })), st && st.learning && h("span", { class: "tgr-dim" }, T("learning …", "lernt …")), s && (s.state === "running" || s.state === "paused") && h("button", { class: "tgr-b link", onclick: function () { go("scan"); } }, (s.state === "running" ? T("scanning ", "scannt ") : T("scan paused ", "Scan pausiert ")) + num(s.done + s.failed) + " / " + num(s.total)),
      f && f.working && h("button", { class: "tgr-b link", onclick: function () { go("funscripts"); } }, "Funscript" + (f.now && f.now.step === "read" ? " " + Math.floor(100 * f.now.share) + " %" : " …"))));
    bar = r.querySelector(".tgr-tabs"); bar.scrollLeft = left;
    if (S.tabAt !== S.tab && bar.scrollWidth > bar.clientWidth) {            // phone: the open tab comes into view
      var on = bar.querySelector('[aria-selected="true"]');
      if (on) bar.scrollLeft += on.getBoundingClientRect().left - bar.getBoundingClientRect().left - (bar.clientWidth - on.offsetWidth) / 2;
    }
    S.tabAt = S.tab;
    var box = h("div", { class: "tgr-body " + S.tab });
    r.appendChild(S.jobEl = h("div", { class: "tgr-many job" }));
    r.appendChild(box);
    drawJob();
    if (S.loggedOut) box.appendChild(h("div", { class: "tgr-empty" }, T("Your Stash login has expired. ", "Deine Stash-Anmeldung ist abgelaufen. "), h("a", { class: "tgr-b main", href: "/login?returnURL=" + encodeURIComponent(ROUTE) }, T("Log in", "Anmelden"))));
    else if (S.down) box.appendChild(h("div", { class: "tgr-empty" }, h("p", null, T("The Tag Review service does not answer at ", "Der Tag-Review-Dienst antwortet nicht unter "), h("code", { text: base() }), "."), h("p", { class: "tgr-dim" }, T("Is it installed (setup.sh) and running? Is its port open in the firewall? The port can be changed in Settings > Plugins.", "Ist er installiert (setup.sh) und läuft er? Ist sein Port in der Firewall offen? Den Port änderst du unter Einstellungen > Plugins.")), h("button", { class: "tgr-b", onclick: function () { start(); } }, T("Try again", "Nochmal versuchen"))));
    else if (!st || !st.ready) box.appendChild(h("div", { class: "tgr-empty" }, st && st.busy && st.busy !== "loading" ? st.busy : T("The service is loading the library …", "Der Dienst lädt die Bibliothek …")));
    else if (st.few && ["batch", "single", "swipe", "check", "markers"].indexOf(S.tab) >= 0) box.appendChild(h("div", { class: "tgr-empty" }, h("p", null, T("Nothing to review yet. The AI needs about 150 scanned pictures (or the end of a smaller scan) before it can judge.", "Noch gibt es nichts zu prüfen. Die KI braucht etwa 150 gescannte Bilder (oder das Ende eines kleineren Scans), bevor sie urteilen kann.")), h("button", { class: "tgr-b main", onclick: function () { go("scan"); } }, T("To the scan", "Zum Scan"))));
    else ({ batch: pageBatch, check: pageBatch, single: pageSingle, tags: pageTags, find: pageFind, scan: pageScan }[S.tab] || (parts[S.tab] || {}).page || pageBatch)(box);
    r.scrollTop = y;
    if (focus) { var f = r.querySelector('input[type="search"]'); if (f) { f.focus(); try { f.setSelectionRange(caret, caret); } catch (e) { /* not a text field */ } } }
  }
  async function refresh(draw) {
    try {
      var before = S.st;
      S.st = await api("state");
      news(S.st.inbox);
      watchJob(); drawJob();
      if (!before || !before.ready !== !S.st.ready || !before.few !== !S.st.few || draw && !(parts[S.tab] || {}).keep) render();
      else if (S.tab === "tags") { if (S.tagLine) S.tagLine(); }
      else if (S.tab === "single") { if ((before.undo || {}).id !== (S.st.undo || {}).id) drawFootOne(); }
      else if (grid()) { drawFoot(); if (S.data && !S.loading && !S.saving && learned() !== S.known) renew(); }
      else if (S.tab === "scan" && !(document.activeElement && /INPUT|SELECT/.test(document.activeElement.tagName) && S.root.contains(document.activeElement))) render();
    } catch (e) { /* shown by the page itself */ }
  }
  async function start() {
    await configure();
    await refresh(true);
    if (!S.st) return;
    if (!S.st.ready) { setTimeout(function () { if (S.root) start(); }, 1500); return; }
    if (S.filter.length) {
      S.loading = true; S.one = undefined; render();
      try { await askFilter([], 1800); } catch (e) { oops(e); }
      S.loading = false;
    }
    go(TABS().some(function (g) { return g.some(function (t) { return t[0] === S.tab; }); }) ? S.tab : "batch");
  }
  function onKey(e) {
    var t = e.target, k = e.key.toLowerCase();
    if (e.key === "Escape") { if (!S.dialog && !S.pop && parts[S.tab] && parts[S.tab].key) parts[S.tab].key("escape", e); closeDialog(); closePop(); return; }
    if (S.dialog || e.ctrlKey || e.metaKey || e.altKey || (t && /INPUT|SELECT|TEXTAREA/.test(t.tagName) && t.type !== "range" && t.type !== "checkbox")) return;
    if ((k === "enter" || k === " ") && t && t.tagName === "BUTTON" && !t.closest(".tgr-foot")) return;     // a focused button does its own thing
    var hit = true;
    if (parts[S.tab] && S.tab !== "check" && parts[S.tab].key && parts[S.tab].key(k, e)) { /* done */ }
    else if (k === "u") takeBack();
    else if (grid()) { if (k === "enter") savePage(); else if (k === "a") flipAll(); else hit = false; }
    else if (S.tab === "single" && S.one) {
      if (k === "enter") saveOne(); else if (k === "arrowright") skipOne(); else if (k === "delete") deleteOne(); else if (k === "e") editText(); else if (k === "d" && ourText()) tickText(!S.d.tick);
      else if (k === "a" || k === "n" || k === "w") { setO({ mode: { a: "all", n: "none", w: "within" }[k] }); preselect(); drawSide(); }
      else if (/^[1-9]$/.test(k) && S.one.tags[k - 1]) toggle(S.one.tags[k - 1].id); else hit = false;
    } else hit = false;
    if (hit) { e.preventDefault(); e.stopPropagation(); }
  }
  var onSize = debounce(function () { place(); if (grid() && S.data) { fit(); drawGrid(); drawFoot(); } else if (parts[S.tab] && parts[S.tab].size) parts[S.tab].size(); }, 150);
  function onClick(e) { if (S.pop && !S.pop.contains(e.target)) closePop(); }

  /* What the files of the other tabs get to work with. */
  var kit = {
    S: S, h: h, add: add, clear: clear, icon: icon, T: T, num: num, pc: pc, many: many, mmss: mmss, dur: dur, clockTime: clockTime, store: store, debounce: debounce, api: api, base: base, configure: configure, oops: oops, say: say,
    select: select, field: field, picker: picker, people: people, search: search, has: has, range: range, dialog: dialog, closeDialog: closeDialog, lasts: lasts,
    thumb: thumb, moment: moment, link: link, still: still, picture: picture, aspect: aspect, zoom: zoom, media: media, face: face, mug: mug, whoChip: whoChip, censored: censored, preview: preview, whoLabel: whoLabel,
    keysOf: keysOf, filterNote: filterNote, filterField: filterField, filters: function () { return filterField(S.filter, setFilter); }, setFilter: setFilter, tagName: tagName,
    startJob: startJob, takeBack: takeBack, undoButton: undoButton, refresh: refresh, render: render, go: go,
    draw: function (tab) { if (S.tab === tab) render(); },
    review: function (o) { Object.assign(S.fb, { tags: [], perf: null }, o); store("batch", S.fb); go("batch"); },
    check: function (o) { Object.assign(S.fc, { tags: [], perf: null }, o); store("check", S.fc); go("check"); },
    single: function (row) { each("hide"); S.tab = "single"; S.f = S.fb; store("tab", "single"); S.from = row; S.one = undefined; S.next = null; render(); loadOne(row); }
  };
  var parts = {};
  Object.keys(window.TagReviewParts || {}).forEach(function (k) { parts[k] = window.TagReviewParts[k](kit); });
  function each(name) { Object.keys(parts).forEach(function (k) { if (parts[k][name]) parts[k][name](); }); }

  /* The room Stash's menu bar takes: above the page, on phones below it. */
  function place() {
    if (!S.root) return;
    S.root.style.setProperty("--top", Math.round(S.root.getBoundingClientRect().top + window.scrollY) + "px");
    S.root.style.setProperty("--bottom", Math.round(parseFloat(getComputedStyle(document.body).paddingBottom) || 0) + "px");
  }
  function mount(el) {
    S.root = el; S.tabAt = null;
    place(); render(); start();
    document.addEventListener("keydown", onKey);
    document.addEventListener("click", onClick);
    window.addEventListener("resize", onSize);
    S.timer = setInterval(function () { if (document.visibilityState === "visible") refresh(); }, 4000);
  }
  function unmount() {
    each("hide");
    S.root = null; clearInterval(S.timer); closePop(); closeDialog();
    document.removeEventListener("keydown", onKey); document.removeEventListener("click", onClick); window.removeEventListener("resize", onSize);
  }

  function open(ev) {
    var hist = window.PluginApi && window.PluginApi.utils && window.PluginApi.utils.history;
    if (ev) { if (ev.ctrlKey || ev.metaKey) return; ev.preventDefault(); }
    if (hist && hist.push) hist.push(ROUTE);
    else { window.history.pushState({}, "", ROUTE); window.dispatchEvent(new PopStateEvent("popstate")); }
  }
  function register() {
    var P = window.PluginApi, R = P && P.React;
    if (!R || !P.register || !P.register.route) return false;
    P.register.route(ROUTE, function () {
      var ref = R.useRef(null), at = P.libraries.ReactRouterDOM.useLocation(), first = R.useRef(true), tab = new URLSearchParams(at.search).get("tab");       // /tag-review?tab=swipe opens that tab
      R.useEffect(function () { if (tab) S.tab = tab; if (ref.current) mount(ref.current); return unmount; }, []);
      R.useEffect(function () { if (first.current) first.current = false; else if (tab && tab !== S.tab && S.st && S.st.ready) go(tab); }, [at.key]);
      return R.createElement("div", { ref: ref, className: "tgr-root" });
    });
    function Badge() {                               // "124 new, 97 clear"; on narrow screens only the number
      var s = R.useState(S.inbox), i = s[0];
      R.useEffect(function () { watchers.push(s[1]); s[1](S.inbox); return function () { watchers = watchers.filter(function (f) { return f !== s[1]; }); }; }, []);
      if (!i || !i.new) return null;
      return R.createElement("span", { className: "tgr-badge2", title: T(num(i.new) + " new, " + num(i.clear) + " of them clear", num(i.new) + " neu, " + num(i.clear) + " davon klar") },
        num(i.new), R.createElement("em", null, T(" new", " neu") + (i.clear ? ", " + num(i.clear) + T(" clear", " klar") : "")));
    }
    P.patch.before("MainNavBar.MenuItems", function (props) {
      var a = R.createElement("div", { key: "tag-review-nav", className: "col-4 col-sm-3 col-md-2 col-lg-auto nav-link" }, R.createElement("a", {
        href: ROUTE, onClick: open, className: "minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center btn btn-primary"
      }, R.createElement("span", null, "Tag Review", R.createElement(Badge))));
      return [Object.assign({}, props, { children: [].concat(props.children || [], [a]) })];
    });
    return true;
  }
  if (!register()) { var tries = 0, wait = setInterval(function () { if (register() || ++tries > 50) clearInterval(wait); }, 100); }
})();
