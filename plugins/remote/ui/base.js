/* Remote Control - what its three places share: Stash itself, the page for the TV (tv.html) and the page for the phone (index.html).
 * Plain JS, no build step. */
(function () {
  "use strict";
  if (window.StashRemote) return;
  var R = window.StashRemote = { version: "0.1.0", base: "/plugin/remote/assets/", lang: "en", config: null, out: false };

  // ------------------------------------------------------------ small things
  R.keep = function (k, v) {                                // remembers something in this browser: keep(name) reads, keep(name, value) writes, null forgets
    try {
      if (v === undefined) { v = localStorage.getItem("rmt-" + k); return v === null ? null : JSON.parse(v); }
      if (v === null) localStorage.removeItem("rmt-" + k); else localStorage.setItem("rmt-" + k, JSON.stringify(v));
    } catch (e) { /* private window */ }
    return v === undefined ? null : v;
  };
  R.lang = R.keep("lang") || (/^de/i.test(navigator.language) ? "de" : "en");
  R.T = function (en, de) { return R.lang === "de" ? de : en; };
  R.some = function () { return Math.random().toString(36).slice(2, 10); };
  R.clamp = function (x, a, b) { return Math.min(b, Math.max(a, x)); };
  R.time = function (s) {
    s = Math.max(0, Math.round(s || 0));
    var h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60;
    return (h ? h + ":" + (m < 10 ? "0" : "") : "") + m + ":" + (x < 10 ? "0" : "") + x;
  };
  R.phone = function () { return window.matchMedia("(pointer: coarse)").matches; };
  R.device = function () {
    var u = navigator.userAgent, b = /OPR\//.test(u) ? "Opera" : /Firefox|FxiOS/.test(u) ? "Firefox" : /Edg/.test(u) ? "Edge" : /Chrome|CriOS/.test(u) ? "Chrome" : /Safari/.test(u) ? "Safari" : "Browser";
    var o = /Android/.test(u) ? "Android" : /iPhone|iPad/.test(u) ? "iPhone" : /Windows/.test(u) ? "Windows" : /Mac OS/.test(u) ? "Mac" : /Linux/.test(u) ? "Linux" : "";
    return b + (o ? R.T(" on ", " auf ") + o : "");
  };

  /* Makes elements. Handlers are set as properties, so that R.paint() below can carry them over. */
  R.h = function (tag, attrs) {
    var el = document.createElement(tag), i;
    for (i in attrs || {}) if (i !== "value") set(el, i, attrs[i]);
    for (i = 2; i < arguments.length; i++) add(el, arguments[i]);
    if (attrs) set(el, "value", attrs.value);               // last: a slider needs its limits first, a list its entries
    return el;
  };
  function set(el, k, v) {
    if (v === null || v === undefined || v === false) return;
    if (k === "text") el.textContent = v;
    else if (k === "style" && typeof v === "object") for (var s in v) { if (s.charAt(0) === "-") el.style.setProperty(s, v[s]); else el.style[s] = v[s]; }
    else if (k.slice(0, 2) === "on" || k === "value" || k === "checked" || k === "disabled") { el[k] = v; (el._own = el._own || {})[k] = v; }
    else if (k === "key") el._key = String(v);
    else if (k === "fixed") el._fixed = true;               // paint() leaves the inside of this one alone
    else el.setAttribute(k === "cls" ? "class" : k, v === true ? "" : v);
  }
  function add(el, x) {
    if (x === null || x === undefined || x === false || x === true) return;
    if (Array.isArray(x)) x.forEach(function (y) { add(el, y); });
    else el.appendChild(typeof x === "object" ? x : document.createTextNode(String(x)));
  }

  /* Changes what is on the page into the new picture and touches only what differs: a finger on a slider, the text field in use and the place
   * in a list stay as they are. */
  R.paint = function (old, now) {
    if (old._held) return old;                              // a finger is on it
    if (old._fixed && now._fixed && old._key === now._key) { attributes(old, now); return old; }
    if (old.nodeType !== now.nodeType || old.nodeName !== now.nodeName || old._key !== now._key) { old.replaceWith(now); return now; }
    if (old.nodeType === 3) { if (old.nodeValue !== now.nodeValue) old.nodeValue = now.nodeValue; return old; }
    attributes(old, now);
    var want = Array.prototype.slice.call(now.childNodes), keyed = {}, i, a, b, at = old.firstChild;
    for (a = at; a; a = a.nextSibling) if (a._key !== undefined) keyed[a._key] = a;
    for (i = 0; i < want.length; i++) {
      b = want[i];
      a = b._key !== undefined ? keyed[b._key] : at;
      if (b._key === undefined) while (a && a._key !== undefined) a = a.nextSibling;
      if (a && a.parentNode === old && a._key === b._key && a.nodeName === b.nodeName) {
        if (a !== at) old.insertBefore(a, at); else at = at.nextSibling;
        R.paint(a, b)._seen = 1;
      } else { b._seen = 1; old.insertBefore(b, at); }
    }
    Array.prototype.slice.call(old.childNodes).forEach(function (x) { if (x._seen) x._seen = 0; else old.removeChild(x); });
    if (old.nodeName === "SELECT" && old._own && "value" in old._own && document.activeElement !== old) old.value = old._own.value;
    return old;
  };
  function attributes(old, now) {
    var i, n, o = old._own || {}, w = now._own || {};
    for (i = old.attributes.length - 1; i >= 0; i--) { n = old.attributes[i].name; if (!now.hasAttribute(n)) old.removeAttribute(n); }
    for (i = 0; i < now.attributes.length; i++) { n = now.attributes[i]; if (old.getAttribute(n.name) !== n.value) old.setAttribute(n.name, n.value); }
    for (i in o) if (!(i in w)) old[i] = i.slice(0, 2) === "on" ? null : i === "value" ? "" : false;
    for (i in w) if ((i !== "value" && i !== "checked") || (document.activeElement !== old && !old._held)) { if (old[i] !== w[i]) old[i] = w[i]; }
    old._own = now._own;
  }

  // ------------------------------------------------------------ icons, drawn for this plugin: lines on 24 x 24, "!" in front means filled
  var ICONS = {
    play: ["!M7.5 4.6v14.8L19.500 12z"], pause: ["!M7 5h3.600v14H7z", "!M13.400 5H17v14h-3.600z"], next: ["!M5.500 5.500v13L14.500 12z", "M18 5.500v13"], prev: ["!M18.500 5.500v13L9.500 12z", "M6 5.500v13"],
    back: ["M4.500 4.500v4.600h4.600", "M5 9a8 8 0 1 1-.9 4.500"], fwd: ["M19.500 4.500v4.600h-4.600", "M19 9a8 8 0 1 0 .9 4.500"],
    loud: ["!M4 9.500v5h3.500l4.500 4v-13l-4.500 4z", "M15.500 9a4.200 4.200 0 0 1 0 6", "M18 6.500a8 8 0 0 1 0 11"], mute: ["!M4 9.500v5h3.500l4.500 4v-13l-4.500 4z", "M16 9.500l5 5", "M21 9.500l-5 5"],
    find: ["M10.500 17a6.500 6.500 0 1 0 0-13 6.500 6.500 0 0 0 0 13z", "M20 20l-4.800-4.800"], list: ["M4 6h14", "M4 11h9", "M4 16h7", "!M16 11.500v8l5.500-4z"],
    pad: ["M5.500 4h13A1.500 1.500 0 0 1 20 5.500v13a1.500 1.500 0 0 1-1.500 1.500h-13A1.500 1.500 0 0 1 4 18.500v-13A1.500 1.500 0 0 1 5.500 4z", "!M9.500 8.500l7 3-3 1.200-1.200 3z"],
    tv: ["M3.500 5h17v11.500h-17z", "M8.500 20h7", "M12 16.500V20"], phone: ["M8 2.500h8A1.500 1.500 0 0 1 17.500 4v16a1.500 1.500 0 0 1-1.500 1.500H8A1.500 1.500 0 0 1 6.500 20V4A1.500 1.500 0 0 1 8 2.500z", "M11 18.500h2"],
    star: ["!M12 3.300l2.700 5.500 6 .9-4.350 4.250 1.030 6L12 17.100l-5.380 2.850 1.030-6L3.300 9.700l6-.9z"], drop: ["M12 3.500s6 6.500 6 10.600a6 6 0 0 1-12 0c0-4.100 6-10.600 6-10.600z"],
    check: ["M5 12.500l4.500 4.500L19 7.500"], ask: ["M8.500 9a3.500 3.500 0 1 1 5.400 2.900c-1.200.8-1.900 1.500-1.900 2.900", "M12 18.500h.01"], plus: ["M12 5v14", "M5 12h14"], minus: ["M5 12h14"], x: ["M6 6l12 12", "M18 6L6 18"],
    up: ["M5.500 15l6.500-6.500 6.500 6.500"], down: ["M5.500 9l6.500 6.500L18.500 9"], left: ["M15 5.500L8.500 12l6.500 6.500"], right: ["M9 5.500l6.500 6.500L9 18.500"],
    full: ["M4 9V4h5", "M20 9V4h-5", "M4 15v5h5", "M20 15v5h-5"], small: ["M9 4v5H4", "M15 4v5h5", "M9 20v-5H4", "M15 20v-5h5"], moon: ["M20 14.500A8.300 8.300 0 0 1 9.500 4a8.300 8.300 0 1 0 10.500 10.500z"],
    hide: ["M3.500 3.500l17 17", "M10.500 6.200c.5-.1 1-.2 1.500-.2 5 0 8.500 4.500 9.300 6a15 15 0 0 1-2.700 3.300", "M6.400 7.900A14.600 14.600 0 0 0 2.700 12c.8 1.500 4.300 6 9.300 6 1.400 0 2.700-.3 3.800-.9", "M9.900 9.900a3 3 0 0 0 4.200 4.200"],
    keys: ["M3 6h18v12H3z", "M7 10h.01", "M10.300 10h.01", "M13.700 10h.01", "M17 10h.01", "M8 14h8"], home: ["M4 11l8-7 8 7v9h-5v-6H9v6H4z"], undo: ["M8 5L4 9l4 4", "M4 9h10.500a5 5 0 0 1 0 10H9"],
    mix: ["M4 7h3.500l9 10H20", "M4 17h3.500l2.600-2.900", "M13.900 9.900L16.500 7H20", "M17.500 4.500L20 7l-2.500 2.500", "M17.500 14.500L20 17l-2.500 2.500"], loop: ["M17 3l3.500 3.500L17 10", "M3.500 11.500v-1a4 4 0 0 1 4-4h13", "M7 21l-3.500-3.500L7 14", "M20.500 12.500v1a4 4 0 0 1-4 4h-13"],
    mark: ["M7 4h10v16l-5-4-5 4z"], tag: ["M4 4h7l9 9-7 7-9-9z", "M8 8h.01"], cc: ["M3 5h18v14H3z", "M10.500 10.300a2 2 0 1 0 0 3.400", "M17 10.300a2 2 0 1 0 0 3.400"], speed: ["M12 14l4-4", "M4.500 18a9 9 0 1 1 15 0"],
    opts: ["M4 7h9", "M17 7h3", "M4 17h3", "M11 17h9", "M15 4.500v5", "M9 14.500v5"], image: ["M4 5h16v14H4z", "M4 16l4.500-4.500 4 4 2.500-2.500 5 4", "M15 9h.01"], grip: ["M5 8h14", "M5 12h14", "M5 16h14"], more: ["M5 12h.01", "M12 12h.01", "M19 12h.01"], wave: ["M2 17V7h7v10h6V7h7"],
    globe: ["M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17z", "M3.500 12h17", "M12 3.500c2.500 2.400 3.600 5.300 3.600 8.500s-1.100 6.100-3.600 8.500c-2.500-2.400-3.600-5.300-3.600-8.500s1.100-6.100 3.600-8.500z"],
    trash: ["M5 7h14", "M10 7V4.500h4V7", "M7 7l.8 12.500h8.400L17 7"], clock: ["M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17z", "M12 7.500V12l3 2"], people: ["M9 11.500a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7z", "M2.500 19.500c0-3.300 2.900-5.500 6.500-5.500s6.500 2.200 6.500 5.500", "M16 5a3.200 3.200 0 0 1 0 6.200", "M18 14.500c2.100.8 3.500 2.500 3.500 5"],
    film: ["M4 5h16v14H4z", "M8 5v14", "M16 5v14", "M4 12h16"], cast: ["M4 9V5.500h16v13h-6", "M4 12.500a6 6 0 0 1 6 6", "M4 16a2.500 2.500 0 0 1 2.500 2.500"], stop: ["!M6 6h12v12H6z"], ok: ["M12 12h.01"], type: ["M5 6.500V5h14v1.500", "M12 5v14", "M9 19h6"], swap: ["M7 4L3.500 7.500 7 11", "M3.500 7.500H17", "M17 13l3.500 3.500L17 20", "M20.500 16.500H7"]
  };
  R.icon = function (name, extra) {
    var NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "ico" + (extra ? " " + extra : "")); s.setAttribute("aria-hidden", "true");
    (ICONS[name] || []).forEach(function (d) {
      var p = document.createElementNS(NS, "path"), full = d.charAt(0) === "!";
      p.setAttribute("d", full ? d.slice(1) : d);
      if (full) p.setAttribute("class", "full");
      s.appendChild(p);
    });
    return s;
  };

  // ------------------------------------------------------------ Stash
  R.gql = function (query, vars, ms) {
    var stop = window.AbortController ? new AbortController() : null, t = stop && setTimeout(function () { stop.abort(); }, ms || 20000);
    return fetch("/graphql", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: query, variables: vars || {} }), signal: stop ? stop.signal : undefined }).then(function (r) {
      clearTimeout(t);
      if (r.status === 401 || /\/login/.test(r.url)) { R.out = true; if (R.onout) R.onout(); throw new Error(R.T("The login has expired.", "Die Anmeldung ist abgelaufen.")); }
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (d) {
      if (d.errors && d.errors.length) throw new Error(d.errors[0].message);
      R.out = false;
      return d.data;
    });
  };
  /* Stash's language and rating system, which plugins there are, and the secret word that marks our messages. */
  R.load = function () {
    if (R.loading) return R.loading;
    var q = "query Remote { configuration { interface { language } ui plugins(include: [\"remote\"]) } plugins { id version enabled } }", c;
    R.loading = R.gql(q).then(function (d) {
      c = d.configuration;
      R.config = c; R.lang = /^de/i.test(c.interface.language || "") ? "de" : "en"; R.keep("lang", R.lang);
      R.has = {}; (d.plugins || []).forEach(function (p) { if (p.enabled !== false) R.has[p.id] = p.version || true; });
      R.word = ((c.plugins || {}).remote || {}).word || "";
      if (R.word) return R;
      var mine = Object.assign({}, (c.plugins || {}).remote, { word: R.some() + R.some() });
      return R.gql("mutation($m: Map!) { configurePlugin(plugin_id: \"remote\", input: $m) }", { m: mine }).then(function () {
        return new Promise(function (ok) { setTimeout(ok, 500); });                                    // if two pages do this at the same moment, both use the one that stayed
      }).then(function () { return R.gql(q); }).then(function (d2) { R.word = d2.configuration.plugins.remote.word; return R; });
    });
    R.loading.catch(function () { R.loading = null; });
    return R.loading;
  };
  /* Browsers keep the files of a plugin for days without asking. After an update a page notices that it is an old one and gets the new files. */
  R.renew = function () {
    var now = (R.has || {}).remote, old = R.version, tried;
    try { tried = sessionStorage.getItem("rmt-renewed"); } catch (e) { return; }
    if (!now || now === true || now === old || tried === now) return;
    try { sessionStorage.setItem("rmt-renewed", now); } catch (e) { return; }
    var all = [location.pathname + location.search];
    document.querySelectorAll("script[src], link[rel=stylesheet]").forEach(function (x) { all.push(x.src || x.href); });
    Promise.all(all.map(function (u) { return fetch(u, { cache: "reload", credentials: "same-origin" }).catch(function () { }); })).then(function () { location.reload(); });
  };
})();
