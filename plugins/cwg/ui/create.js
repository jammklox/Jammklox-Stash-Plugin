/* CWG - tab "Create": what the user wants on the left, suggestions on the right. Helpers come from cwg.js (kit). */
window.CwgParts = window.CwgParts || {};
window.CwgParts.create = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, num = kit.num, name = kit.name, copy = kit.copy;
  var START = { type: "wallpaper", size: "this", w: 1920, h: 1080, n: 1, from: [{}], same: false, rule: "need", k: 1, layouts: { wallpaper: [], caption: [] }, scheme: [], own: "#c2185b", pattern: [], look: [], edit: [], font: "any", cuts: "any",
    text: "", cats: [], tags: [], fav: false, free: { top: 0, right: 0, bottom: 0, left: 0 }, open: { pics: true, text: true } };
  var C = Object.assign(copy(START), kit.store("create") || {});
  var G = { items: [], run: 0, ref: null, keep: ["picks", "text"], error: null, began: false };      // the suggestions; ref: the one that variations are made of
  var AT_ONCE = 3, GAP = 10;
  var wide = kit.store("tile") || 340, main = null, grid = null, panel = null, filterNames = null;

  // ------------------------------------------------------------ formats
  function sizes() {
    var own = (S.st.settings.sizes || []).map(function (x) { return [x[1] + "x" + x[2], x[0] + "  " + x[1] + " × " + x[2]]; }), me = size({ size: "this" });
    function l(list) { return list.map(function (x) { var m = x[0].split("x"); return [x[0], x[1] + "  " + m[0] + " × " + m[1]]; }); }
    return [["this", T("This screen", "Dieser Bildschirm") + "  " + me[0] + " × " + me[1]]].concat(own.length ? [[T("My formats", "Meine Formate"), own]] : [], [
      [T("Screen", "Bildschirm"), l([["1920x1080", "Full HD"], ["2560x1440", "WQHD"], ["3840x2160", "4K"], ["1920x1200", "16:10"], ["2560x1080", "21:9"], ["3440x1440", "21:9"], ["5120x2160", "21:9"], ["5120x1440", "32:9"]])],
      [T("Several screens side by side", "Mehrere Bildschirme nebeneinander"), l([["3840x1080x2", "2 × Full HD"], ["5120x1440x2", "2 × WQHD"], ["7680x2160x2", "2 × 4K"], ["5760x1080x3", "3 × Full HD"], ["7680x1440x3", "3 × WQHD"]])],
      [T("Phone and tablet", "Handy und Tablet"), l([["1080x2400", "20:9"], ["1179x2556", "iPhone"], ["1290x2796", "iPhone Max"], ["1440x3200", "20:9"], ["2048x2732", "Tablet"]])],
      [T("Picture", "Bild"), l([["2048x2048", "1:1"], ["1440x1800", "4:5"], ["1600x2400", "2:3"], ["1080x1920", "9:16"], ["2400x1600", "3:2"]])],
      ["own", T("Another size …", "Andere Größe …")]]);
  }
  /* [width, height, number of screens] */
  function size(c) {
    if (c.size === "own") return [c.w, c.h, c.n || 1];
    if (c.size !== "this") { var m = String(c.size).split("x").map(Number); return [m[0], m[1], m[2] || 1]; }
    var d = window.devicePixelRatio || 1, w = Math.round(screen.width * d), t = Math.round(screen.height * d), k = Math.min(1, Math.sqrt(4e7 / (w * t)));
    return [Math.max(240, Math.floor(w * k)), Math.max(240, Math.floor(t * k)), 1];
  }

  // ------------------------------------------------------------ small drawings of the layouts
  function P(x, y, w, t, o) { return ["rect", Object.assign({ x: x, y: y, width: w, height: t, rx: 0.5, "class": "p" }, o)]; }
  function L(x, y, w) { return ["rect", { x: x, y: y, width: w, height: 1.3, rx: 0.6, "class": "t" }]; }
  function B(x, y, s, cls) {                                // a body: x = middle, y = lower edge, s = height
    var a = x - 0.25 * s, b = x + 0.25 * s;
    return [["circle", { cx: x, cy: y - 0.83 * s, r: 0.16 * s, "class": "b " + (cls || "") }], ["path", { d: "M" + a + " " + y + "V" + (y - 0.42 * s) + "Q" + a + " " + (y - 0.62 * s) + " " + x + " " + (y - 0.62 * s) + "Q" + b + " " + (y - 0.62 * s) + " " + b + " " + (y - 0.42 * s) + "V" + y + "Z", "class": "b " + (cls || "") }]];
  }
  function X(cx, cy) { var p = []; for (var i = 0; i < 6; i++) p.push((cx + 4.2 * Math.cos(Math.PI * i / 3)).toFixed(1) + "," + (cy + 4.2 * Math.sin(Math.PI * i / 3)).toFixed(1)); return ["polygon", { points: p.join(" "), "class": "p" }]; }
  var ICONS = {
    full: [P(1, 1, 30, 16)], focus: [P(1, 1, 30, 16, { opacity: 0.35 }), P(11, 2.5, 10, 13)], strips: [P(1, 1, 7, 16), P(9, 1, 6.5, 16), P(16.5, 1, 6.5, 16), P(24, 1, 7, 16)], mosaic: [P(1, 1, 11, 9), P(1, 11, 7, 6), P(9, 11, 10, 6), P(13, 1, 6, 9), P(20, 1, 11, 16)],
    polaroids: [P(3, 4, 8, 10, { transform: "rotate(-9 7 9)" }), P(12, 3, 8, 10, { transform: "rotate(5 16 8)" }), P(21, 5, 8, 10, { transform: "rotate(-4 25 10)" })], hexes: [X(8, 5), X(16, 9), X(24, 5), X(8, 13.5), X(24, 13.5)],
    cutout: B(16, 17, 15), popout: [P(9, 6, 14, 11)].concat(B(16, 17, 15)), halo: [["circle", { cx: 16, cy: 9, r: 7.5, "class": "p" }]].concat(B(16, 17, 14)), echo: [].concat(B(8, 17, 13, "pale"), B(24, 17, 13, "pale"), B(16, 17, 15)),
    row: [].concat(B(7, 17, 13), B(25, 17, 13), B(16, 17, 15)), split: [P(1, 1, 14, 16)].concat(B(23, 17, 15)), shapes: [["circle", { cx: 7, cy: 9, r: 5.5, "class": "p" }], ["path", { d: "M16 2L22 9L16 16L10 9Z", "class": "p" }], P(22, 4, 9, 10)],
    side: [P(1, 1, 14, 16), L(18, 5, 12), L(18, 8.3, 9), L(18, 11.6, 11)], below: [P(6, 1, 20, 11), L(7, 14.3, 18)], over: [P(1, 1, 30, 16), L(3.5, 11, 14), L(3.5, 13.8, 10)], meme: [P(1, 1, 30, 16), L(6, 2.8, 20), L(6, 14, 20)],
    cutside: [L(18, 5, 12), L(18, 8.3, 9), L(18, 11.6, 11)].concat(B(9, 17, 15)), behind: [["rect", { x: 2, y: 4.5, width: 28, height: 6, rx: 1, "class": "t" }]].concat(B(16, 17, 14)), poster: [P(9, 1, 14, 10.5), L(9, 13, 14), L(11, 15.5, 10)],
    polaroid: [P(10, 1, 12, 16, { "class": "p frame" }), P(11, 2, 10, 10), L(12, 13.8, 8)], quote: [["text", { x: 3, y: 13, "font-size": 14, "class": "t" }, "\u201d"], L(11, 5, 17), L(11, 8.3, 14), ["circle", { cx: 26, cy: 13.3, r: 2.8, "class": "p" }]],
    diagonal: [["path", { d: "M1 1H20L12 17H1Z", "class": "p" }], L(20, 7, 10), L(18, 10.3, 11)], story: [P(1, 1, 9, 16), P(11.5, 1, 9, 16), P(22, 1, 9, 16), L(2.2, 14, 6.5), L(12.7, 14, 6.5), L(23.2, 14, 6.5)],
    bubbles: [P(1, 1, 30, 16), ["ellipse", { cx: 9, cy: 6, rx: 6, ry: 3.3, "class": "t" }], ["ellipse", { cx: 23, cy: 12, rx: 6, ry: 3.3, "class": "t" }]], list: [P(1, 1, 11, 16), L(15, 3, 15), L(15, 6.7, 12), L(15, 10.4, 14), L(15, 14.1, 10)]
  };
  function drawn(key) {
    var s = kit.svg("0 0 32 18", (ICONS[key] || []).filter(function (x) { return x[0] !== "text"; }), "cwg-li");
    (ICONS[key] || []).forEach(function (x) { if (x[0] === "text") { var e = document.createElementNS("http://www.w3.org/2000/svg", "text"); Object.keys(x[1]).forEach(function (k) { e.setAttribute(k, x[1][k]); }); e.textContent = x[2]; s.appendChild(e); } });
    return s;
  }

  // ------------------------------------------------------------ one row of "which pictures"; also used by the picture chooser
  function plain(r) {
    var o = {};
    function ids(l) { return l.map(function (x) { return x.id; }); }
    if ((r.perfs || []).length) o.perfs = ids(r.perfs);
    if ((r.parts || []).length) { o.parts = r.parts; if (r.covered === 0 || r.covered === 1) o.covered = r.covered; }
    if ((r.poses || []).length) o.poses = r.poses;
    if ((r.tags || []).length) o[r.every ? "tags_all" : "tags"] = ids(r.tags);
    if ((r.tags_not || []).length) o.tags_not = ids(r.tags_not);
    if ((r.via || []).length) o.via = r.via;
    if (r.rating) o.rating = r.rating;
    if (r.orient) o.orient = r.orient;
    if (r.alone) o.alone = true;
    return o;
  }
  async function filters() {
    if (!filterNames) { filterNames = {}; try { (await kit.api("filters", {})).filters.forEach(function (f) { filterNames[f.key] = f.name; }); } catch (e) { filterNames = null; kit.oops(e); } }
    return filterNames || {};
  }
  function rowEditor(row, changed) {
    var box = h("div", { class: "cwg-ing" }), line = h("span", { class: "cwg-dim" }), asked = 0;
    var open = ["poses", "tags", "tags_not", "via"].some(function (k) { return (row[k] || []).length; }) || !!(row.rating || row.orient || row.alone);
    function set(p) { Object.assign(row, p); changed(); draw(); count(); }
    function soft(p) { Object.assign(row, p); changed(); count(); }              // what was touched shows the change by itself
    var count = kit.debounce(function () {
      var my = ++asked;
      kit.api("pics", { q: plain(row), n: 0 }).then(function (r) { if (my === asked) line.textContent = r.n ? kit.many(r.n, T("picture fits", "Bild passt"), T("pictures fit", "Bilder passen")) : T("No picture fits", "Kein Bild passt"); line.classList.toggle("cwg-warn", !r.n); }).catch(function () { line.textContent = ""; });
    }, 300);
    function draw() {
      var st = S.st, more;
      kit.clear(box);
      kit.add(box, kit.whoField(row.perfs || [], function (l) { set({ perfs: l }); }));
      if (st.counts.parts) {
        box.appendChild(kit.chips(kit.named("part", S.lists.parts), row.parts || [], function (l) { var was = (row.parts || []).length; (!was !== !l.length ? set : soft)({ parts: l }); }, { cls: "tight" }));
        if ((row.parts || []).length) box.appendChild(kit.chips([[null, T("bare or covered", "nackt oder bedeckt")], [0, T("bare", "nackt")], [1, T("covered", "bedeckt")]], [row.covered === 0 || row.covered === 1 ? row.covered : null], function (l) { soft({ covered: l[0] }); }, { one: true, must: true, cls: "seg" }));
      }
      more = h("details", { class: "cwg-more", open: open, ontoggle: function () { open = more.open; } }, h("summary", null, T("Pose, tags, filters", "Pose, Tags, Filter")));
      if (st.counts.poses) more.appendChild(kit.field(T("Pose (one of them)", "Pose (eine davon)"), kit.chips(kit.named("pose", S.lists.poses), row.poses || [], function (l) { soft({ poses: l }); }, { cls: "tight" })));
      more.appendChild(kit.field(T("With tag", "Mit Tag"), h("div", null, kit.tagField(row.tags || [], function (l) { set({ tags: l }); }), (row.tags || []).length > 1 && kit.check(T("all of them", "alle davon"), row.every, function (v) { soft({ every: v }); }))));
      more.appendChild(kit.field(T("Without tag", "Ohne Tag"), kit.tagField(row.tags_not || [], function (l) { set({ tags_not: l }); }, T("− tag", "− Tag"))));
      if (st.settings.filters.length) {
        var f = kit.field(T("From a saved filter", "Aus einem gespeicherten Filter"), h("span", null, "…"));
        filters().then(function (n) { f.lastChild.replaceWith(kit.chips(st.settings.filters.map(function (k) { return [k, n[k] || "#" + k]; }), row.via || [], function (l) { soft({ via: l }); }, { cls: "tight" })); });
        more.appendChild(f);
      }
      kit.add(more, h("div", { class: "cwg-row" },
        kit.select(String(row.rating || 0), [["0", T("any rating", "jede Bewertung")]].concat([20, 40, 60, 80, 100].map(function (v) { return [String(v), T("from ", "ab ") + v / 20 + " ★"]; })), function (v) { soft({ rating: +v }); }),
        kit.select(row.orient || "", [["", T("any shape", "jede Form")], ["portrait", T("upright", "hochkant")], ["landscape", T("wide", "quer")]], function (v) { soft({ orient: v }); }),
        kit.check(T("one person only", "nur eine Person"), row.alone, function (v) { soft({ alone: v }); })));
      box.appendChild(more);
      box.appendChild(line);
    }
    draw(); count();
    return box;
  }

  // ------------------------------------------------------------ the panel with the choices
  function changed() { kit.store("create", C); }
  function section(key, title, short, content) {
    var d = h("details", { class: "cwg-sec", open: !!C.open[key], ontoggle: function () { C.open[key] = d.open; changed(); } }, h("summary", null, h("b", null, title), h("span", { class: "cwg-dim" }, short)), h("div", { class: "in" }, content));
    return d;
  }
  function some(kind, l) { return l.length ? l.slice(0, 2).map(function (k) { return name(kind, k); }).join(", ") + (l.length > 2 ? " +" + (l.length - 2) : "") : T("any", "beliebig"); }
  function swatch(key) {
    var p = S.lists.schemes[key];
    return [h("span", { class: "cwg-dots" }, p ? ["bg", "bg2", "accent", "accent2"].map(function (k) { return h("i", { style: "background:" + p[k] }); }) : key === "own" ? h("i", { style: "background:" + C.own }) : kit.icon("Image", "")), name("scheme", key)];
  }
  function sample(kind, key) { var q = { scheme: C.scheme.find(function (k) { return S.lists.schemes[k]; }) || "sunset" }; q[kind] = key; return [h("img", { src: kit.url("sample", q), alt: "", loading: "lazy", draggable: "false" }), h("span", null, name(kind, key))]; }
  /* Tags of the stored texts that contain what is typed. */
  async function textTags(q) {
    return (await kit.api("captions", { n: 1 })).tags.filter(function (t) { return t[0].indexOf(q.toLowerCase()) >= 0 && C.tags.indexOf(t[0]) < 0; }).map(function (t) { return { id: t[0], name: t[0], note: num(t[1]) }; });
  }
  function presets() {
    var l = S.st.settings.presets || [];
    async function save(list, text) { if (await kit.set({ presets: list })) { kit.say(text); drawPanel(); } }
    return h("div", { class: "cwg-row" },
      l.length > 0 && kit.select("", [["", T("Saved choices …", "Gespeicherte Auswahl …")]].concat(l.map(function (x, i) { return [String(i), x[0]]; })), function (v) {
        if (v === "") return;
        C = Object.assign(copy(START), copy(l[+v][1]), { open: C.open }); changed(); drawPanel(); fresh();
      }),
      h("button", { class: "cwg-b link", onclick: function () {
        var n = h("input", { class: "cwg-in full", "data-focus": "1", value: "", placeholder: T("Name, e.g. phone, neon", "Name, z. B. Handy, Neon"), onkeydown: function (e) { if (e.key === "Enter") ok(); } });
        function ok() { var v = n.value.trim(), c = copy(C); if (!v) return n.focus(); delete c.open; d.close(); save(l.filter(function (x) { return x[0] !== v; }).concat([[v, c]]), T("Saved.", "Gespeichert.")); }
        var d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("Keep these choices", "Diese Auswahl behalten")), n, l.length > 0 && h("div", { class: "cwg-list" }, l.map(function (x) {
          return h("div", { class: "cwg-row" }, h("span", { class: "grow" }, x[0]), h("button", { class: "cwg-b link", onclick: function () { d.close(); save(l.filter(function (y) { return y !== x; }), T("Deleted.", "Gelöscht.")); } }, T("Delete", "Löschen")));
        })), h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", onclick: ok }, T("Save", "Speichern")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
      } }, T("Save choices", "Auswahl speichern")),
      h("button", { class: "cwg-b link", onclick: function () { var t = C.type; C = Object.assign(copy(START), { type: t, size: C.size, w: C.w, h: C.h, n: C.n, open: C.open }); changed(); drawPanel(); } }, T("Reset", "Zurücksetzen")));
  }
  function drawPanel() {
    if (!panel) return;
    var y = panel.scrollTop, L = S.lists, kind = C.type, cats = L.cats, own = C.size === "own";
    function pick(key) { return function (v) { C[key] = v; changed(); }; }
    function redraw(key) { return function (v) { C[key] = v; changed(); drawPanel(); }; }
    var list = sizes();
    if (!list.some(function (x) { return x[0] === C.size || Array.isArray(x[1]) && x[1].some(function (y) { return y[0] === C.size; }); })) list.push([C.size, size(C).slice(0, 2).join(" × ")]);     // an own format that was deleted
    kit.clear(panel);
    kit.add(panel, [
      kit.chips([["wallpaper", T("Wallpaper", "Wallpaper")], ["caption", T("Caption", "Caption")]], [kind], function (v) { C.type = v[0]; changed(); drawPanel(); }, { one: true, must: true, cls: "seg big" }),
      presets(),
      kit.field(T("Format", "Format"), kit.select(C.size, list, function (v) { var s = size(C); C.size = v; if (v === "own") { C.w = s[0]; C.h = s[1]; C.n = s[2]; } changed(); drawPanel(); }, { "class": "cwg-in full" })),
      own && h("div", { class: "cwg-row" }, [["w", T("width", "Breite")], ["h", T("height", "Höhe")]].map(function (x) {
        return h("input", { class: "cwg-in num", type: "number", min: 240, max: 12000, value: C[x[0]], "aria-label": x[1], title: x[1], onchange: function (e) { C[x[0]] = kit.clamp(Math.round(+e.target.value || 0), 240, 12000); e.target.value = C[x[0]]; changed(); } });
      }), kit.select(String(C.n || 1), [1, 2, 3, 4].map(function (v) { return [String(v), kit.many(v, T("screen", "Bildschirm"), T("screens", "Bildschirme"))]; }), function (v) { C.n = +v; changed(); }),
        h("button", { class: "cwg-b link", onclick: async function () { if (await kit.set({ sizes: S.st.settings.sizes.concat([["", C.w, C.h]]) })) { C.size = C.w + "x" + C.h; changed(); drawPanel(); } } }, T("Keep", "Merken"))),

      section("pics", T("Pictures", "Bilder"), C.from.length > 1 ? T(C.from.length + " choices", C.from.length + " Auswahlen") : (C.from[0].perfs || []).map(function (p) { return p.name; }).slice(0, 2).join(", ") || T("any", "beliebig"), [
        C.from.map(function (r, i) {
          return h("div", { class: C.from.length > 1 ? "cwg-nth" : "" }, C.from.length > 1 && h("div", { class: "cwg-row" }, h("b", { class: "grow" }, T("Picture " + (i + 1), "Bild " + (i + 1))), h("button", { class: "cwg-b link", onclick: function () { C.from.splice(i, 1); changed(); drawPanel(); } }, T("Remove", "Entfernen"))), rowEditor(r, changed));
        }),
        h("div", { class: "cwg-row" }, C.from.length < 6 && h("button", { class: "cwg-b link", title: T("The first picture of a design comes from choice 1, the second from choice 2, and so on.", "Das erste Bild eines Designs kommt aus Auswahl 1, das zweite aus Auswahl 2 und so weiter."), onclick: function () { C.from.push({}); changed(); drawPanel(); } }, T("+ other choice for the next picture", "+ andere Auswahl fürs nächste Bild")),
          kit.check(T("same person everywhere", "überall dieselbe Person"), C.same, pick("same")))]),

      section("text", T("Text", "Text"), C.text ? T("own text", "eigener Text") : kind === "wallpaper" ? T("none", "ohne") : C.cats.length || C.tags.length ? C.cats.slice(0, 2).map(kit.catName).concat(C.tags).join(", ") : T("any category", "jede Kategorie"), [
        kind === "caption" && !C.text && kit.chips(cats.map(function (c) { return [c.key, [T(c.name, c.name_de), h("small", null, " " + c.n)]]; }), C.cats.filter(function (k) { return cats.some(function (c) { return c.key === k; }); }), pick("cats"), { cls: "tight" }),
        kind === "caption" && !C.text && h("div", { class: "cwg-row" }, C.tags.map(function (t) { return kit.chosen({ name: t }, function () { redraw("tags")(C.tags.filter(function (x) { return x !== t; })); }); }),
          kit.picker(T("+ tag of the texts", "+ Tag der Texte"), textTags, function (x) { redraw("tags")(C.tags.concat([x.id])); })),
        kind === "caption" && !C.text && h("div", { class: "cwg-row" }, kit.check(T("favorites only", "nur Favoriten"), C.fav, pick("fav")), h("button", { class: "cwg-b link", onclick: function () { kit.go("captions"); } }, T("Edit texts", "Texte bearbeiten"))),
        h("textarea", { class: "cwg-in full", rows: 3, maxlength: 4000, placeholder: kind === "caption" ? T("Or an own text for this design", "Oder ein eigener Text für dieses Design") : T("Own text on the wallpaper (optional)", "Eigener Text auf dem Wallpaper (optional)"), value: C.text, oninput: function (e) { C.text = e.target.value; changed(); }, onchange: drawPanel }),
        h("p", { class: "cwg-dim cwg-tip" }, "# ", T("headline", "Überschrift"), " · *", T("accent", "Akzent"), "* · --- ", T("next panel", "nächstes Feld"), " · {a|b} ", T("one of them", "eins davon"))]),

      section("layout", T("Layout", "Anordnung"), some("layout", C.layouts[kind]), [
        kit.chips(L.layouts.filter(function (x) { return x.types.indexOf(kind) >= 0; }).map(function (x) { return [x.name, [drawn(x.name), h("span", null, name("layout", x.name))]]; }), C.layouts[kind], function (v) { C.layouts[kind] = v; changed(); }, { cls: "pics" }),
        kit.field(T("Cutouts", "Freisteller"), kit.select(C.cuts, [["any", T("now and then", "ab und zu")], ["yes", T("rather with cutouts", "lieber mit Freistellern")], ["ready", T("only finished ones (fast)", "nur fertige (schnell)")], ["no", T("no cutouts", "keine Freisteller")]], pick("cuts")))]),

      section("colors", T("Colors", "Farben"), some("scheme", C.scheme), [
        kit.chips(L.auto.concat(Object.keys(L.schemes)).map(function (k) { return [k, swatch(k)]; }), C.scheme, redraw("scheme"), { cls: "schemes" }),
        C.scheme.indexOf("own") >= 0 && kit.field(T("My color", "Eigene Farbe"), kit.color(C.own, {}, function (v) { C.own = v; changed(); }, { plain: true }))]),

      section("ground", T("Background", "Hintergrund"), some("pattern", C.pattern), kit.chips(L.patterns.map(function (k) { return [k, sample("pattern", k)]; }), C.pattern, pick("pattern"), { cls: "pics" })),
      section("look", T("Look of the pictures", "Bildstil"), some("look", C.look), kit.chips(L.looks.map(function (k) { return [k, sample("look", k)]; }), C.look, pick("look"), { cls: "pics" })),
      section("edit", T("Finish and font", "Bearbeitung und Schrift"), some("edit", C.edit), [
        kit.field(T("Edges, glow, grain", "Ränder, Leuchten, Korn"), kit.chips(kit.named("edit", L.edits), C.edit, pick("edit"), { cls: "tight" })),
        kit.field(T("Font", "Schrift"), kit.fontField(C.font === "any" ? null : C.font, pick("font"), { any: T("any font", "jede Schrift") }))]),
      section("rules", T("Sharpness and free space", "Schärfe und freier Platz"), C.rule === "need" ? "≥ " + kit.pct(C.k) : C.rule === "warn" ? T("warn only", "nur warnen") : T("off", "aus"), [
        kit.select(C.rule, [["need", T("Pictures need enough pixels", "Bilder brauchen genug Pixel")], ["warn", T("Smaller ones too, with a warning", "Auch kleinere, mit Warnung")]], redraw("rule"), { "class": "cwg-in full" }),
        C.rule === "need" && kit.slider(T("at least", "mindestens"), C.k, 0.5, 2, 0.05, function (v) { C.k = v; }, { show: kit.pct, done: changed }),
        C.rule === "need" && h("p", { class: "cwg-dim cwg-tip" }, T("100 %: every pixel of the design has its own pixel in the picture.", "100 %: Jeder Pixel des Designs hat einen eigenen Pixel im Bild.")),
        h("span", { class: "cwg-lab" }, T("Keep free (clock, icons, taskbar)", "Frei halten (Uhr, Symbole, Taskleiste)")),
        [["top", 0.4], ["bottom", 0.4], ["left", 0.4], ["right", 0.4]].map(function (x) { return kit.slider(name("side", x[0]), C.free[x[0]] || 0, 0, x[1], 0.01, function (v) { C.free[x[0]] = v; }, { show: kit.pct, done: changed }); })])
    ]);
    panel.scrollTop = y;
  }

  // ------------------------------------------------------------ suggestions
  function question() {
    var s = size(C), any = function (l) { return l.length ? l : "any"; };
    var q = { type: C.type, w: s[0], h: s[1], screens: s[2], layout: any(C.layouts[C.type]), from: C.from.map(plain), same: C.same, rule: C.rule, k: C.k, scheme: any(C.scheme), own: C.own, pattern: any(C.pattern), look: any(C.look), edit: any(C.edit), font: C.font, cuts: C.cuts,
      text: C.text.trim(), cats: C.cats, tags: C.tags, fav: C.fav, reserve: C.free };
    if (G.ref) {                                           // variations: what stays comes back as it was, with the random number it was made from
      var r = G.ref.recipe, m = r.made, k = q.keep = {}, n = q.seeds = {}, on = function (x) { return G.keep.indexOf(x) >= 0; };
      Object.assign(q, { type: r.type, w: r.w, h: r.h, screens: (r.screens || []).length || 1 });
      if (on("layout")) { k.layout = m.layout; n.l = m.seeds.l; }
      if (on("picks")) { k.picks = m.picks; n.p = m.seeds.p; }
      if (on("colors")) { k.palette = r.palette; k.style = m.style; n.c = m.seeds.c; }
      if (on("text")) { k.text = m.text || ""; k.cat = m.cat; k.caption = m.caption; n.t = m.seeds.t; }
    }
    return q;
  }
  function fresh() { G.items = []; G.error = null; closePanel(); more(); }
  async function more() {
    var run = ++G.run, q = question(), todo = pageful(q.w / q.h), bad = 0, had = G.items.length;
    G.began = true; G.error = null; G.busy = true;
    G.items = G.items.filter(function (x) { return x.d; });
    for (var i = 0; i < todo; i++) G.items.push({ shape: q.w / q.h });
    var mine = G.items.slice(-todo);
    drawGrid(); kit.foot();
    async function one() {
      while (run === G.run && mine.length && bad < 3) {
        var x = mine.shift();
        try { Object.assign(x, await kit.api("make", { q: q })); bad = 0; x.shape = x.recipe.w / x.recipe.h; if (run === G.run) fill(x); }
        catch (e) {
          if (run !== G.run) return;
          bad++; G.error = e;
          G.items = G.items.filter(function (y) { return y !== x; });
          if (x.el) x.el.remove();
          if (e.code === "down" || e.code === "login" || e.code === "text" || e.code === "layout") bad = 3;
        }
      }
    }
    await Promise.all(Array.from({ length: AT_ONCE }, one));
    if (run !== G.run) return;
    G.busy = false;
    G.items = G.items.filter(function (x) { return x.d; });
    if (G.items.length > had || !had) drawGrid(true); else { drawGrid(true); if (G.error) kit.oops(G.error); }
    kit.foot();
  }
  function trouble() {
    var e = G.error, reset = [T("Reset the choices", "Auswahl zurücksetzen"), function () { C.from = [{}]; C.layouts = { wallpaper: [], caption: [] }; C.cuts = "any"; changed(); drawPanel(); fresh(); }];
    var fix = { small: [T("Take smaller ones too, with a warning", "Auch kleinere nehmen, mit Warnung"), function () { C.rule = "warn"; changed(); drawPanel(); fresh(); }], cuts: [T("Without cutouts", "Ohne Freisteller"), function () { C.cuts = "no"; C.layouts[C.type] = []; changed(); drawPanel(); fresh(); }],
      text: [T("Add texts", "Texte hinzufügen"), function () { kit.parts.captions.show(C.cats[0]); kit.go("captions"); }], none: reset, layout: reset }[e.code];
    return h("div", { class: "cwg-empty" }, h("p", null, e.message), fix && h("button", { class: "cwg-b main", onclick: fix[1] }, fix[0]));
  }
  function column(shape) { var s = shape || (G.items[0] || {}).shape || 1.78; return Math.round(wide * (s < 0.8 ? 0.56 : s < 1.25 ? 0.75 : s > 2.9 ? 1.7 : s > 2 ? 1.25 : 1)); }
  /* How many suggestions at once: what fits into the visible place, but not more than one wants to wait for. */
  function pageful(shape) {
    if (!main || kit.small()) return 8;
    var w = main.clientWidth + GAP, cols = Math.max(1, Math.floor(w / (column(shape) + GAP))), rows = Math.floor((main.clientHeight + GAP) / ((w / cols - GAP) / shape + GAP));
    return kit.clamp(cols * Math.max(2, rows), 6, 24);
  }
  function drawGrid(keep) {
    if (!main) return;
    if (!keep || !grid) { kit.clear(main); if (G.ref) main.appendChild(reference()); main.appendChild(grid = h("div", { class: "cwg-grid" })); }
    grid.style.setProperty("--tile", column() + "px");
    G.items.forEach(function (x) { if (!x.el) { x.el = h("div", { class: "cwg-tile wait", style: "aspect-ratio:" + x.shape }); if (x.d) fill(x); } if (x.el.parentNode !== grid) grid.appendChild(x.el); });
    var old = main.querySelector(".cwg-empty");
    if (old) old.remove();
    if (!G.items.length && G.error) main.appendChild(trouble());
  }
  function seen() { var w = column() * (window.devicePixelRatio || 1), s = (G.items[0] || {}).shape || 1.78; w = s < 1 ? w / s : w; return [360, 480, 640, 900, 1200].find(function (v) { return v >= w * 0.9; }) || 1200; }
  function low(x) { var l = x.sharp.filter(function (v) { return v !== null; }); return l.length ? Math.min.apply(null, l) : 999; }
  function act(ic, text, title, fn, on) { return h("button", { type: "button", class: "cwg-act" + (on ? " on" : ""), title: title, "aria-label": title, onclick: function (e) { e.stopPropagation(); fn(e); } }, kit.icon(ic, text)); }
  function fill(x) {
    if (!x.el) return;
    var img = h("img", { src: kit.url("preview", { d: x.d, w: seen() }), alt: name("layout", x.recipe.made.layout), draggable: "false", onload: function () { x.el.classList.remove("wait"); }, onerror: function () { x.el.classList.remove("wait"); x.el.classList.add("gone"); } });
    x.el.style.aspectRatio = x.shape;
    kit.clear(x.el);
    kit.add(x.el, [h("button", { type: "button", class: "pic", "aria-label": T("Show larger", "Größer zeigen"), onclick: function () { view(x); } }, img),
      S.st.settings && low(x) < 98 && h("span", { class: "cwg-low", title: T("A picture in it has fewer pixels than needed", "Ein Bild darin hat weniger Pixel als nötig") }, low(x) + " %"),
      h("div", { class: "acts" }, x.heart = act("Heart", "♥", T("Keep in the gallery", "In die Galerie"), function () { keepIt(x); }, x.saved), act("Pen", "✎", T("Open in the editor", "Im Editor öffnen"), function () { edit(x); }),
        act("Shuffle", "⤨", T("Variations of this", "Varianten davon"), function () { vary(x); }), act("Download", "⤓", T("Download", "Herunterladen"), function () { kit.download(kit.url("file", { d: x.d })); }))]);
  }
  async function keepIt(x) {
    try {
      if (x.saved) { await kit.api("delete", { ids: [x.saved] }); x.saved = null; kit.say(T("Removed from the gallery.", "Aus der Galerie entfernt.")); }
      else { x.saved = (await kit.api("save", { recipe: x.recipe })).i; kit.say(T("In the gallery.", "In der Galerie.")); }
      if (x.heart) x.heart.classList.toggle("on", !!x.saved);
      return true;
    } catch (e) { kit.oops(e); return false; }
  }
  function edit(x) { kit.parts.editor.open({ recipe: x.recipe, i: x.saved || null, title: "" }); }
  function vary(x) { G.ref = x; kit.closePop(); S.dialogs.slice().forEach(function (d) { d.close(); }); fresh(); if (main) main.scrollTop = 0; }
  function reference() {
    var x = G.ref;
    return h("div", { class: "cwg-ref" }, h("img", { src: kit.url("preview", { d: x.d, w: 480 }), alt: "", onclick: function () { view(x); } }), h("div", null, h("b", null, T("Variations. What stays the same?", "Varianten. Was bleibt gleich?")),
      kit.chips([["layout", T("Layout", "Anordnung")], ["picks", T("Pictures", "Bilder")], ["colors", T("Colors and style", "Farben und Stil")], ["text", T("Text", "Text")]], G.keep, function (v) { G.keep = v; fresh(); })),
      h("button", { class: "cwg-b", onclick: function () { G.ref = null; fresh(); } }, T("Back to new ones", "Zurück zu neuen")));
  }

  /* One suggestion, large. */
  function view(x) {
    var box = h("div", { class: "cwg-view" }), d;
    function step(n) { var l = G.items.filter(function (y) { return y.d; }), i = l.indexOf(x); if (i >= 0 && l.length > 1) { x = l[(i + n + l.length) % l.length]; draw(); } }
    async function toStash() {
      if (!kit.parts.gallery.ready() || !x.saved && !await keepIt(x)) return;
      draw();
      kit.parts.gallery.add([x.saved]);
    }
    function draw() {
      var r = x.recipe, m = r.made, big = h("img", { src: kit.url("preview", { d: x.d, w: seen() }), alt: "" }), full = new Image(), now = x, heart;
      full.onload = function () { if (x === now) big.src = full.src; };
      full.src = kit.url("preview", { d: x.d, w: Math.min(2400, Math.round(Math.max(innerWidth, innerHeight) * (window.devicePixelRatio || 1))) });
      var ids = m.picks.map(function (p) { return p[0]; }).filter(function (v, i, l) { return l.indexOf(v) === i; });
      kit.clear(box);
      kit.add(box, [h("div", { class: "pic" }, big), h("div", { class: "cwg-foot" },
        heart = h("button", { class: "cwg-b main" + (x.saved ? " on" : ""), onclick: async function () { await keepIt(x); draw(); } }, kit.icon("Heart", "♥"), " ", x.saved ? T("In the gallery", "In der Galerie") : T("Keep", "Behalten"), h("kbd", null, "S")),
        h("button", { class: "cwg-b", onclick: function () { d.close(); edit(x); } }, T("Edit", "Bearbeiten"), h("kbd", null, "E")), h("button", { class: "cwg-b", onclick: function () { vary(x); } }, T("Variations", "Varianten"), h("kbd", null, "V")),
        h("button", { class: "cwg-b", onclick: function () { kit.download(kit.url("file", { d: x.d })); } }, T("Download", "Herunterladen"), h("kbd", null, "D")), h("button", { class: "cwg-b", onclick: toStash }, T("Add to Stash", "Zu Stash")),
        h("span", { class: "far cwg-row" }, h("button", { class: "cwg-b", title: "←", onclick: function () { step(-1); } }, "‹"), h("button", { class: "cwg-b", title: "→", onclick: function () { step(1); } }, "›"),
          h("span", { class: "cwg-dim" }, r.w + " × " + r.h + " · " + name("layout", m.layout) + " · " + name("scheme", r.palette.scheme) + " · ", ids.map(function (i, k) { return [k > 0 && " ", h("a", { href: "/images/" + i, target: "_blank", rel: "noopener" }, "#" + i)]; }), low(x) < 900 && " · " + low(x) + " %"),
          h("button", { class: "cwg-b", title: "Esc", onclick: function () { d.close(); } }, "✕")))]);
    }
    draw();
    d = kit.dialog(box, { cls: "full", key: function (k) {
      if (k === "arrowright") step(1); else if (k === "arrowleft") step(-1); else if (k === "s") keepIt(x).then(draw); else if (k === "e") { d.close(); edit(x); } else if (k === "v") vary(x); else if (k === "d") kit.download(kit.url("file", { d: x.d })); else return false;
      return true;
    } });
  }

  // ------------------------------------------------------------ the page
  function closePanel() { if (panel) panel.parentNode.classList.remove("open"); }
  function page(box) {
    var split = h("div", { class: "cwg-split" }, panel = h("div", { class: "cwg-panel" }), main = h("div", { class: "cwg-main" }));
    grid = null;
    G.items.forEach(function (x) { x.el = null; });
    box.appendChild(split);
    drawPanel(); drawGrid();
    if (!G.began) more();
  }
  function foot(bar) {
    kit.add(bar, [h("button", { class: "cwg-b main", onclick: fresh }, G.ref ? T("Other variations", "Andere Varianten") : T("New suggestions", "Neue Vorschläge"), h("kbd", null, "Enter")), h("button", { class: "cwg-b", disabled: G.busy, onclick: more }, T("More", "Mehr"), h("kbd", null, "M")),
      h("button", { class: "cwg-b phone", onclick: function () { panel.parentNode.classList.toggle("open"); window.scrollTo(0, 0); } }, T("Choices", "Auswahl")),
      h("label", { class: "far cwg-row cwg-dim" }, h("span", null, T("Size", "Größe")), h("input", { type: "range", min: 180, max: 900, step: 20, value: wide, "aria-label": T("Size of the suggestions", "Größe der Vorschläge"), oninput: function (e) { wide = +e.target.value; grid.style.setProperty("--tile", column() + "px"); }, onchange: function () { kit.store("tile", wide); } }),
        h("span", null, G.busy ? T("working …", "arbeitet …") : G.items.length ? T(G.items.length + " suggestions", G.items.length + " Vorschläge") : ""))]);
  }
  function key(k) {
    if (k === "enter") fresh(); else if (k === "m") more(); else return false;
    return true;
  }

  return { page: page, foot: foot, key: key, hide: function () { main = grid = panel = null; }, rowEditor: rowEditor, plain: plain, sizes: sizes, format: size, choices: function () { return C; },
    /* From other tabs: start with these choices. */
    use: function (o) { Object.assign(C, o); changed(); G.ref = null; G.items = []; G.began = false; kit.go("create"); } };
};
