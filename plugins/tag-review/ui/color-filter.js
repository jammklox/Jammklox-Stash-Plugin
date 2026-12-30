/* Tag Review - the section "Color" in the sidebar of Stash's own lists of pictures and scenes.
 * The choice is kept as one of Stash's "custom field" conditions with the name "Color". So it is in the address, in the labels above the
 * list and in saved filters without any work here, and nothing is ever written to a picture. Stash's server cannot answer it: when the page
 * asks for a list with such a condition, the service says which ids match (/api/colors.find), and Stash is asked for exactly these. */
(window.TagReviewParts = window.TagReviewParts || {}).color = function (kit) {
  "use strict";
  var T = kit.T, FIELD = "Color", DEV = 40, LEAST = 20, MOST = 12;
  var LISTS = {
    FindImages: { kind: 0, field: "findImages", arg: "image_filter", ids: "image_ids", items: "images", type: "FindImagesResultType" },
    FindImagesMetadata: { kind: 0, field: "findImages", arg: "image_filter", type: "FindImagesResultType", sums: true },
    FindScenes: { kind: 1, field: "findScenes", arg: "scene_filter", ids: "scene_ids", items: "scenes", type: "FindScenesResultType" }
  };

  // ------------------------------------------------------------ Stash's requests
  var ask = window.fetch, dirty = 0;                  // dirty: 1 something was changed, 2 something was deleted since the last list

  function mine(f) { return f && f.field === FIELD; }
  function answer(data) { return new Response(JSON.stringify(data), { status: 200, headers: { "Content-Type": "application/json" } }); }
  function trouble(text) { return answer({ errors: [{ message: T("Color filter: ", "Farbfilter: ") + text }] }); }

  async function service(name, body, signal) {
    await kit.configure();
    var r;
    try {
      r = await ask.call(window, kit.base() + "/api/colors." + name, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: signal
      });
    } catch (e) {
      if (e.name === "AbortError") throw e;
      throw new Error(T("The Tag Review service does not answer.", "Der Tag-Review-Dienst antwortet nicht."));
    }
    var d = await r.json().catch(function () { return {}; });
    // No jump to the login from here: if only the service refuses, the page would go there and back for ever. Stash's own requests do that.
    if (r.status === 401) throw new Error(T("please log in to Stash again.", "bitte neu bei Stash anmelden."));
    if (!r.ok) throw new Error(d.error || "HTTP " + r.status);
    return d;
  }

  async function list(L, input, init, q) {
    var v = q.variables, res = {};
    if (L.sums) { res[L.field] = { __typename: L.type, megapixels: 0, filesize: 0 }; return answer({ data: res }); }      // 0: the page shows no sums
    for (var fresh = dirty, turn = 0; ; turn++, fresh = 2) {
      dirty = 0;
      var hit;
      try {
        hit = await service("find", { kind: L.kind, find: v.filter, object: v[L.arg], fresh: fresh }, init.signal);
      } catch (e) {
        if (e.name === "AbortError") throw e;
        dirty = Math.max(dirty, fresh);
        return trouble(e.message);
      }
      if (!hit.ids.length) {                                                              // Stash takes an empty list for "everything"
        res[L.field] = { __typename: L.type, count: hit.count, filesize: 0, duration: 0 };
        res[L.field][L.items] = [];
        return answer({ data: res });
      }
      var vars = {};
      vars[L.ids] = hit.ids;
      var r = await ask.call(window, input, Object.assign({}, init, { body: JSON.stringify(Object.assign({}, q, { variables: vars })) }));
      if (!r.ok) return r;
      var d = await r.json();
      if (d.errors && !turn) continue;                                                    // one of them was deleted: once more with a new list
      if (d.data && d.data[L.field]) Object.assign(d.data[L.field], { count: hit.count, filesize: 0 }, L.kind ? { duration: 0 } : {});
      return answer(d);
    }
  }

  window.fetch = function (input, init) {
    var body = init && init.body;
    if (typeof body !== "string" || body.indexOf("operationName") < 0) return ask.apply(this, arguments);
    if (/"query":"\s*mutation/.test(body)) {
      var name = (/"operationName":"(\w+)"/.exec(body) || [])[1] || "", args = arguments, self = this;
      if (/Activity|AddPlay|Configure|SavedFilter|SaveFilter|Plugin/i.test(name)) return ask.apply(self, args);
      var mark = function () { dirty = Math.max(dirty, /destroy|delete|merge|clean/i.test(name) ? 2 : 1); };
      return ask.apply(self, args).then(function (r) { mark(); return r; });
    }
    if (body.indexOf('"' + FIELD + '"') < 0) return ask.apply(this, arguments);
    var q, L;
    try { q = JSON.parse(body); L = LISTS[q.operationName]; } catch (e) { /* not one of ours */ }
    var c = L && q.variables && q.variables[L.arg];
    if (!c || !(c.custom_fields || []).some(mine)) return ask.apply(this, arguments);
    return list(L, input, init, q);
  };

  // ------------------------------------------------------------ the choice <-> Stash's condition
  function read(filter) {
    var c = filter.criteriaFor("custom_fields")[0], own = ((c && c.value) || []).filter(mine);
    var s = { colors: [], all: own.length > 1, least: LEAST, first: false };
    own.forEach(function (f) {
      (f.value || []).forEach(function (x) {
        x = String(x).trim().toLowerCase();
        var m = /^(#[0-9a-f]{6})(?:\s*±\s*(\d+))?$/.exec(x), n = /^≥\s*(\d+)\s*%$/.exec(x);
        if (m) s.colors.push({ hex: m[1], dev: m[2] === undefined ? DEV : +m[2] });
        else if (n) s.least = +n[1];
        else if (x === "most first") s.first = true;
      });
    });
    return s;
  }
  /* Any of the colors: one condition with several values. All of them: one condition for each. */
  function write(filter, s) {
    var old = filter.criteriaFor("custom_fields")[0], keep = ((old && old.value) || []).filter(function (f) { return !mine(f); });
    var tail = ["≥" + s.least + "%"].concat(s.first ? ["most first"] : []);
    var texts = s.colors.map(function (c) { return c.hex + " ±" + c.dev; });
    var own = !texts.length ? [] : (s.all ? texts.map(function (t) { return [t]; }) : [texts]).map(function (t) {
      return { field: FIELD, modifier: "INCLUDES", value: t.concat(tail) };
    });
    if (!keep.concat(own).length) return filter.replaceCriteria("custom_fields", []);
    var c = filter.makeCriterion("custom_fields");
    c.value = keep.concat(own);
    return filter.replaceCriteria("custom_fields", [c]);
  }

  // ------------------------------------------------------------ colors; space() and reach() as in service/tagreview/colors.py
  function lin(c) { c /= 255; return c > 0.04045 ? Math.pow((c + 0.055) / 1.055, 2.4) : c / 12.92; }
  var LIN = []; for (var i = 0; i < 256; i++) LIN.push(lin(i));
  function space(r, g, b) {
    r = LIN[r]; g = LIN[g]; b = LIN[b];
    var l = Math.cbrt(0.4122215 * r + 0.5363325 * g + 0.0514460 * b), m = Math.cbrt(0.2119035 * r + 0.6806995 * g + 0.1073970 * b), s = Math.cbrt(0.0883025 * r + 0.2817188 * g + 0.6299787 * b);
    var L = 0.2104543 * l + 0.7936178 * m - 0.0040720 * s, A = 1.9779985 * l - 2.4285922 * m + 0.4505937 * s, B = 0.0259040 * l + 0.7827718 * m - 0.8086758 * s;
    var C = Math.hypot(A, B), k = C ? 0.15 * Math.log1p(C / (L + 0.15) / 0.04) / C : 0;
    return [L, A * k, B * k];
  }
  function reach(dev) { return 0.02 + 0.2 * Math.min(100, Math.max(0, dev)) / 100; }
  function rgbOf(h, s, v) {                                    // all 0 to 1
    var i = Math.floor(h * 6), f = h * 6 - i, p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
    return [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][i % 6].map(function (x) { return Math.round(x * 255); });
  }
  function hexOf(c) { return "#" + c.map(function (x) { return ("0" + x.toString(16)).slice(-2); }).join(""); }
  function parse(hex) { return [1, 3, 5].map(function (i) { return parseInt(hex.substr(i, 2), 16); }); }
  function hsvOf(hex) {
    var c = parse(hex).map(function (x) { return x / 255; }), v = Math.max.apply(null, c), d = v - Math.min.apply(null, c), h = 0;
    if (d) h = v === c[0] ? ((c[1] - c[2]) / d + 6) % 6 : v === c[1] ? (c[2] - c[0]) / d + 2 : (c[0] - c[1]) / d + 4;
    return [h / 6, v ? d / v : 0, v];
  }

  /* The wheel at one brightness. What the deviation does not cover is dimmed. */
  function paint(cv, hsv, dev) {
    var n = cv.width, R = n / 2, x = cv.getContext("2d"), img = x.createImageData(n, n), d = img.data, max = reach(dev);
    var c = rgbOf(hsv[0], hsv[1], hsv[2]), at = space(c[0], c[1], c[2]), w = 0.35 + 0.15 * Math.exp(-Math.hypot(at[1], at[2]) / 0.05);
    for (var j = 0; j < n; j++) for (var i = 0; i < n; i++) {
      var a = i + 0.5 - R, b = R - j - 0.5, r = Math.hypot(a, b) / (R - 1), k = 4 * (j * n + i);
      if (r > 1.02) continue;
      var p = rgbOf((Math.atan2(b, a) / (2 * Math.PI) + 1) % 1, Math.min(1, r), hsv[2]), q = space(p[0], p[1], p[2]);
      var near = Math.hypot((q[0] - at[0]) * w, q[1] - at[1], q[2] - at[2]) <= max;
      d[k] = p[0]; d[k + 1] = p[1]; d[k + 2] = p[2];
      d[k + 3] = (r > 1 ? 120 : 255) * (near ? 1 : 0.28);
    }
    x.putImageData(img, 0, 0);
    var u = R + Math.cos(hsv[0] * 2 * Math.PI) * hsv[1] * (R - 8), v = R - Math.sin(hsv[0] * 2 * Math.PI) * hsv[1] * (R - 8);
    x.lineWidth = 5; x.strokeStyle = "#000"; x.beginPath(); x.arc(u, v, 8, 0, 7); x.stroke();
    x.lineWidth = 2.5; x.strokeStyle = "#fff"; x.stroke();
  }

  // ------------------------------------------------------------ the section
  var P = window.PluginApi, R = P && P.React, e = R && R.createElement;
  if (!R || !P.patch) return {};
  var QUICK = [["#d62828", "Red", "Rot"], ["#f58a1f", "Orange", "Orange"], ["#f2d024", "Yellow", "Gelb"], ["#2e9e44", "Green", "Grün"], ["#26b5c4", "Turquoise", "Türkis"], ["#2358d0", "Blue", "Blau"],
    ["#7a35b8", "Purple", "Lila"], ["#ee6fae", "Pink", "Rosa"], ["#000000", "Black", "Schwarz"], ["#808080", "Gray", "Grau"], ["#ffffff", "White", "Weiß"]];

  function Slider(p) {
    return e("label", { className: "tgr-cf-slide" }, e("span", null, p.label), e("output", null, p.value + " %"),
      e("input", { type: "range", min: p.min || 0, max: 100, value: p.value, "aria-label": p.label, onChange: function (ev) { p.set(+ev.target.value); } }));
  }

  function Body(p) {
    var now = read(p.filter), sig = JSON.stringify(now);
    var st = R.useState({ s: now, at: 0, hsv: now.colors[0] ? hsvOf(now.colors[0].hex) : [0, 0.85, 0.85], dev: DEV }), v = st[0], set = st[1];
    var props = R.useRef(p), sent = R.useRef(sig), timer = R.useRef(0), wheel = R.useRef(null);
    var info = R.useState(null), scan = info[0], setScan = info[1];
    props.current = p;

    R.useEffect(function () {                                  // changed from outside: a label was removed, a saved filter opened, "back"
      if (sig === sent.current) return;
      sent.current = sig;
      clearTimeout(timer.current); timer.current = 0;
      set(function (o) { return { s: now, at: 0, hsv: now.colors[0] ? hsvOf(now.colors[0].hex) : o.hsv, dev: now.colors[0] ? now.colors[0].dev : o.dev }; });
    }, [sig]);
    var cur = v.s.colors[v.at], dev = cur ? cur.dev : v.dev;
    R.useEffect(function () { if (wheel.current) paint(wheel.current, v.hsv, dev); }, [v.hsv[0], v.hsv[1], v.hsv[2], dev]);

    R.useEffect(function () {                                  // how far the scan is; the first question also lets the service prepare the list
      var on = true, t, q = p.filterHook ? p.filterHook(p.filter.clone()) : p.filter.clone();
      function look(body) {
        service("state", body).then(function (d) {
          if (!on) return;
          setScan(d);
          if (d.state !== "ok") t = setTimeout(look, 5000, {});
        }).catch(function (x) { if (on) { setScan({ state: "error", error: x.message }); t = setTimeout(look, 15000, {}); } });
      }
      look({ kind: p.kind, find: q.makeFindFilter(), object: q.makeFilter() });
      return function () { on = false; clearTimeout(t); };
    }, []);
    R.useEffect(function () { return function () { if (timer.current) { clearTimeout(timer.current); send(); } }; }, []);

    var latest = R.useRef(v.s);
    function send() {
      timer.current = 0;
      var f = write(props.current.filter, latest.current);
      sent.current = JSON.stringify(read(f));
      props.current.setFilter(f);
    }
    function change(s, more, wait) {
      latest.current = Object.assign({}, latest.current, s);
      set(function (o) { return Object.assign({}, o, more, { s: latest.current }); });
      clearTimeout(timer.current);
      timer.current = setTimeout(send, wait === undefined ? 450 : wait);
    }
    latest.current = timer.current ? latest.current : v.s;

    /* Another color for the chosen one, or the first one. */
    function color(hsv, wait, hex) {
      var l = v.s.colors.slice(), c = { hex: hex || hexOf(rgbOf(hsv[0], hsv[1], hsv[2])), dev: dev };
      if (l.length) l[v.at] = c; else l.push(c);
      change({ colors: l }, { hsv: hsv }, wait);
    }
    function point(ev) {
      var b = wheel.current.getBoundingClientRect(), a = ev.clientX - b.left - b.width / 2, c = b.top + b.height / 2 - ev.clientY;
      color([(Math.atan2(c, a) / (2 * Math.PI) + 1) % 1, Math.min(1, Math.hypot(a, c) / (b.width / 2 - 4)), Math.max(0.08, v.hsv[2])]);
    }
    function key(ev) {
      var d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[ev.key];
      if (!d) return;
      ev.preventDefault();
      color([(v.hsv[0] + d[0] / 48 + 1) % 1, Math.min(1, Math.max(0, v.hsv[1] + d[1] / 20)), v.hsv[2]]);
    }
    function choose(i, l) { set(function (o) { return Object.assign({}, o, { at: i, hsv: hsvOf((l || v.s.colors)[i].hex) }); }); }
    function plus() {
      var hsv = [(v.hsv[0] + 1 / 3) % 1, Math.max(0.6, v.hsv[1]), Math.max(0.6, v.hsv[2])], l = v.s.colors.concat([{ hex: hexOf(rgbOf(hsv[0], hsv[1], hsv[2])), dev: DEV }]);
      change({ colors: l }, { at: l.length - 1, hsv: hsv }, 1500);
    }
    function drop(i) {
      var l = v.s.colors.filter(function (_, k) { return k !== i; }), at = Math.max(0, Math.min(l.length - 1, v.at > i ? v.at - 1 : v.at));
      change({ colors: l }, Object.assign({ at: at }, l[at] ? { hsv: hsvOf(l[at].hex) } : {}), 0);
    }
    function deviation(n) {
      if (!cur) return set(function (o) { return Object.assign({}, o, { dev: n }); });
      var l = v.s.colors.slice(); l[v.at] = { hex: cur.hex, dev: n };
      change({ colors: l });
    }

    var left = scan && scan.total ? scan.total - scan.done : 0;
    var note = scan && (scan.state === "error" || scan.error) ? scan.error : scan && scan.state === "waiting" ? T("The color scan starts in a moment.", "Die Farbsuche startet gleich.") :
      left > 0 ? T(Math.floor(100 * scan.done / scan.total) + " % looked at so far, the rest does not show up yet.", Math.floor(100 * scan.done / scan.total) + " % bisher angesehen, der Rest erscheint noch nicht.") : "";
    return e("div", { className: "tgr-cf" },
      note && e("div", { className: "tgr-cf-note", role: "status" }, note),
      v.s.colors.length > 0 && e("div", { className: "tgr-cf-list" }, v.s.colors.map(function (c, i) {
        return e("span", { key: i, className: "tgr-cf-c" + (i === v.at ? " on" : "") },
          e("button", { type: "button", style: { background: c.hex }, title: c.hex + " ±" + c.dev + " %", "aria-label": T("Color ", "Farbe ") + c.hex, "aria-pressed": i === v.at, onClick: function () { choose(i); } }),
          e("button", { type: "button", className: "x", "aria-label": T("Remove ", "Entfernen: ") + c.hex, onClick: function () { drop(i); } }, "×"));
      }), v.s.colors.length < MOST && e("button", { type: "button", className: "tgr-cf-plus", onClick: plus }, "+ " + T("Color", "Farbe"))),
      e("canvas", {
        ref: wheel, width: 200, height: 200, className: "tgr-cf-wheel" + (cur ? "" : " none"), tabIndex: 0, role: "application",
        "aria-label": T("Color wheel. Arrow keys: left and right change the color, up and down the saturation.", "Farbrad. Pfeiltasten: links und rechts ändern die Farbe, hoch und runter die Sättigung."),
        onKeyDown: key,
        onPointerDown: function (ev) { ev.currentTarget.setPointerCapture(ev.pointerId); point(ev); },
        onPointerMove: function (ev) { if (ev.buttons & 1) point(ev); }
      }),
      e("div", { className: "tgr-cf-quick" }, QUICK.map(function (q) {
        return e("button", { key: q[0], type: "button", style: { background: q[0] }, title: T(q[1], q[2]), "aria-label": T(q[1], q[2]), onClick: function () { color(hsvOf(q[0]), 0, q[0]); } });
      })),
      e(Slider, { label: T("Brightness", "Helligkeit"), value: Math.round(100 * v.hsv[2]), set: function (n) { color([v.hsv[0], v.hsv[1], n / 100]); } }),
      e(Slider, { label: T("Deviation", "Abweichung"), value: dev, set: deviation }),
      e(Slider, { label: T("At least this much of the picture", "Mindestens so viel vom Bild"), value: v.s.least, min: 1, set: function (n) { cur ? change({ least: n }) : set(function (o) { return Object.assign({}, o, { s: Object.assign({}, o.s, { least: n }) }); }); } }),
      v.s.colors.length > 1 && e("div", { className: "tgr-cf-any", role: "group", "aria-label": T("Several colors", "Mehrere Farben") }, [false, true].map(function (a) {
        return e("button", { key: String(a), type: "button", className: v.s.all === a ? "on" : "", "aria-pressed": v.s.all === a, onClick: function () { change({ all: a }, {}, 0); } }, a ? T("All of them", "Alle davon") : T("One of them", "Eine davon"));
      })),
      cur && e("label", { className: "tgr-cf-check" }, e("input", { type: "checkbox", checked: v.s.first, onChange: function (ev) { change({ first: ev.target.checked }, {}, 0); } }), T("Most of this color first", "Meiste Farbe zuerst"))
    );
  }

  function Section(p) {
    var B = P.libraries.Bootstrap, F = P.libraries.FontAwesomeSolid, I = P.libraries.ReactFontAwesome.FontAwesomeIcon;
    var active = read(p.filter).colors, o = R.useState(active.length > 0 || kit.store("color-open") === true), open = o[0];
    return e("div", { className: "sidebar-section tgr-cf-section", "data-type": "tag-review-color" },
      e("div", { className: "collapse-header" }, e(B.Button, { className: "minimal collapse-button", "aria-expanded": open, onClick: function () { kit.store("color-open", !open); o[1](!open); } },
        e(I, { icon: open ? F.faChevronDown : F.faChevronRight, fixedWidth: true, className: "fa-icon" }), e("span", null, T("Color", "Farbe")),
        !open && active.map(function (c, i) { return e("i", { key: i, className: "tgr-cf-dot", style: { background: c.hex } }); }))),
      e(B.Collapse, { in: open, mountOnEnter: true, unmountOnExit: true }, e("div", null, e(Body, p))));
  }

  /* Stash gives the sections no filter of their own, so it comes from one of Stash's sections. */
  function patch(name, kind) {
    P.patch.before(name, function (props) {
      var kids = R.Children.toArray(props.children), from = kids.find(function (k) { return k.props && k.props.filter && k.props.setFilter; });
      if (!from) return [props];
      var at = kids.findIndex(function (k) { return k.props && k.props.sectionID === "folder"; }), all = kids.slice();
      all.splice(at < 0 ? all.length : at, 0, e(Section, { key: "tag-review-color", kind: kind, filter: from.props.filter, setFilter: from.props.setFilter,
        filterHook: (kids.find(function (k) { return k.props && k.props.filterHook; }) || from).props.filterHook }));
      return [Object.assign({}, props, { children: all })];
    });
  }
  kit.configure();                                             // the language
  patch("FilteredImageList.SidebarSections", 0);
  patch("FilteredSceneList.SidebarSections", 1);
  return {};
};
