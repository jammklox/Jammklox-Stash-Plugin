/* CWG - tab "Editor": one design as layers. The service draws it, this page only says what is where (the recipe, see render.py).
 * While something moves, small pictures are asked for, one at a time; the sharp one comes when it rests. */
window.CwgParts = window.CwgParts || {};
window.CwgParts.editor = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, name = kit.name, copy = kit.copy, clamp = kit.clamp, pct = kit.pct;
  var E = kit.store("editor");                               // what is open: {recipe, title, i: number in the gallery, dirty}
  var sel = "all", inside = false;                           // a number of a layer, "all" or "ground"; inside: dragging moves the picture in its frame
  var undo = [], redo = [], last = E ? JSON.stringify(E.recipe) : "";
  var info = {}, sharp = [], forced = [], bad = [];          // pictures: size, faces, parts; per layer: percent, outline that has to be; blocked pictures
  var V = { w: 1, h: 1 }, D = { want: 0, busy: false }, drag = null, fresh = 0;      // fresh: counts corrected outlines, so that no old thumbnail is shown
  var area = null, stage = null, canvas = null, over = null, lists = null, props = null, late = null;

  // ------------------------------------------------------------ opening, undo, saving
  function keep() { kit.store("editor", E); }
  function open(o) {
    function go() {
      E = { recipe: copy(o.recipe), title: o.title || "", i: o.i || null, dirty: !!o.dirty };
      sel = "all"; inside = false; undo = []; redo = []; last = JSON.stringify(E.recipe); sharp = []; forced = []; bad = [];
      keep(); S.dialogs.slice().forEach(function (d) { d.close(); }); kit.go("editor");
    }
    if (E && E.dirty) kit.ask(T("The open design has changes that are not saved.", "Das offene Design hat Änderungen, die nicht gespeichert sind."), E.title || "", T("Go on without saving", "Ohne Speichern weiter"), go, true); else go();
  }
  function blank() {
    var c = kit.parts.create, s = c.format(c.choices()), p = S.lists.schemes.night;
    open({ recipe: { v: 1, type: c.choices().type, w: s[0], h: s[1], bg: { kind: "glow", seed: 1, k: 0.9 }, layers: [], grade: {}, palette: copy(p) }, dirty: true });
  }
  function commit() {
    var now = JSON.stringify(E.recipe);
    if (now === last) return;
    undo.push(last); if (undo.length > 100) undo.shift();
    redo = []; last = now; E.dirty = true;
    keep(); kit.foot();
  }
  function back(from, to) {
    if (!from.length) return;
    to.push(last); last = from.pop(); E.recipe = JSON.parse(last); E.dirty = true;
    if (typeof sel === "number" && !E.recipe.layers[sel]) sel = "all";
    keep(); fit(); about(); drawList(); drawProps(); frame(); paint(); kit.foot();
  }
  /* What was changed or opened while it was being saved does not count as saved. */
  var save = kit.once(async function (asCopy) {
    var x = E, was = last, title = E.title, i = asCopy ? null : E.i, r;
    try {
      try { r = await kit.api("save", { recipe: x.recipe, title: title, i: i }); } catch (e) {
        if (!i || !/no longer exists/.test(e.message)) throw e;
        r = await kit.api("save", { recipe: x.recipe, title: title, i: null });               // deleted in the gallery meanwhile: saved as a new one
      }
      x.i = r.i;
      if (E === x) { x.dirty = last !== was || x.title !== title; keep(); kit.foot(); }
      kit.say(T("Saved in the gallery.", "In der Galerie gespeichert."));
      return true;
    } catch (e) { kit.oops(e); return false; }
  });
  async function toStash() {
    if (!kit.parts.gallery.ready() || (E.dirty || !E.i) && !await save()) return;
    kit.parts.gallery.add([E.i]);
  }

  // ------------------------------------------------------------ drawing
  function full() { return Math.round(Math.min(2000, Math.max(V.w, V.h) * (window.devicePixelRatio || 1))); }
  function paint(quick) {
    clearTimeout(late);
    D.want = quick ? Math.min(560, full()) : full();
    if (!D.busy) run();
  }
  async function run() {
    D.busy = true;
    while (D.want && E && stage) {
      var w = D.want;
      D.want = 0;
      try {
        var r = await kit.api("draw", { recipe: E.recipe, w: w }, true), b = await createImageBitmap(r.blob);
        if (!canvas) break;
        canvas.width = b.width; canvas.height = b.height;
        canvas.getContext("2d").drawImage(b, 0, 0);
        if (b.close) b.close();
        stage.classList.remove("wait");
        facts(r.info);
        if (w < full() && !D.want) { clearTimeout(late); late = setTimeout(function () { if (!drag) paint(); }, 220); }
      } catch (e) {
        if (e.code === "blocked") await blocked(); else kit.oops(e);
      }
    }
    D.busy = false;
  }
  /* What the service says about the layers: how sharp, and which outline it insists on. */
  function facts(i) {
    if (!i) return;
    var was = JSON.stringify([sharp, forced, bad]), had = forced[sel];
    sharp = i.sharp || []; bad = [];
    forced = (i.outline || []).map(function (o, k) { var L = E.recipe.layers[k]; return !!(L && L.t === "cut" && o && o > (L.outline || 0) + 1e-6); });
    if (JSON.stringify([sharp, forced, bad]) === was) return;
    drawList();
    if (forced[sel] !== had && props && !props.contains(document.activeElement)) return drawProps();
    var n = props && props.querySelector(".cwg-sharp");
    if (n && typeof sel === "number") n.replaceWith(sharpness(sel));
  }
  async function blocked() {
    try { bad = (await kit.api("about", { ids: pictures() })).blocked; } catch (e) { /* shown elsewhere */ }
    if (!stage) return;
    stage.classList.add("wait"); drawList();
    kit.say(T("A picture in this design may not be used any more. Remove the marked layer or swap its picture.", "Ein Bild in diesem Design darf nicht mehr verwendet werden. Entferne die markierte Ebene oder tausche ihr Bild."), { bad: true });
  }
  function pictures() { var l = E.recipe.layers.filter(function (L) { return L.pic; }).map(function (L) { return L.pic; }); if (E.recipe.bg.pic) l.push(E.recipe.bg.pic); return l.filter(function (v, i) { return l.indexOf(v) === i; }); }
  /* Sizes, faces and parts of all pictures in the design, and the stored cutouts of those that need them. */
  async function about() {
    var ids = pictures().filter(function (i) { return !info[i]; });
    if (!ids.length) return;
    try { (await kit.api("about", { ids: ids })).pics.forEach(function (p) { info[p.id] = p; }); frame(); if (typeof sel === "number") drawProps(); } catch (e) { kit.oops(e); }
  }

  // ------------------------------------------------------------ geometry
  function layer() { return typeof sel === "number" ? E.recipe.layers[sel] : null; }
  function fit() {
    if (!area || !E) return;
    var r = E.recipe, pad = kit.small() ? 16 : 56, w = Math.max(80, area.clientWidth - pad), t = kit.small() ? innerHeight * 0.5 : Math.max(80, area.clientHeight - pad), k = Math.min(w / r.w, t / r.h);
    V = { w: r.w * k, h: r.h * k };
    stage.style.width = V.w + "px"; stage.style.height = V.h + "px";
  }
  function turn(x, y, deg) { var t = deg * Math.PI / 180; return [x * Math.cos(t) - y * Math.sin(t), x * Math.sin(t) + y * Math.cos(t)]; }
  function at(e) { var r = stage.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
  function hit(L, p) { var q = turn(p[0] - (L.x + L.w / 2) * V.w, p[1] - (L.y + L.h / 2) * V.h, -(L.rot || 0)); return Math.abs(q[0]) <= L.w * V.w / 2 && Math.abs(q[1]) <= L.h * V.h / 2; }
  function under(p) { var out = []; E.recipe.layers.forEach(function (L, i) { if (!L.off && L.t !== "shade" && hit(L, p)) out.unshift(i); }); return out; }
  function covers(L) { return L.t === "photo" && !L.rot && L.x <= 0.01 && L.y <= 0.01 && L.x + L.w >= 0.99 && L.y + L.h >= 0.99; }
  /* How much of its picture a photo layer shows, in parts of the picture: [width, height] */
  function share(L) { var i = info[L.pic], a = L.w * E.recipe.w / (L.h * E.recipe.h), cw = Math.min(i.w, i.h * a) / Math.max(1, L.zoom || 1); return [cw / i.w, cw / a / i.h]; }
  function frame(lines) {
    if (!over) return;
    kit.clear(over);
    (lines || []).forEach(function (l) { over.appendChild(h("i", { class: "cwg-guide " + l[0], style: (l[0] === "v" ? "left:" : "top:") + 100 * l[1] + "%" })); });
    var R = E.recipe.reserve || {}, L = layer();
    ["top", "right", "bottom", "left"].forEach(function (s) { if (R[s] > 0) over.appendChild(h("i", { class: "cwg-free " + s, style: (s === "top" || s === "bottom" ? "height:" : "width:") + 100 * R[s] + "%" })); });
    if (!L) return;
    var f = h("div", { class: "cwg-frame" + (panning(L) ? " inside" : ""), style: "left:" + 100 * L.x + "%;top:" + 100 * L.y + "%;width:" + 100 * L.w + "%;height:" + 100 * L.h + "%;transform:rotate(" + (L.rot || 0) + "deg)" });
    function grip(g, cls) { var b = h("b", { class: cls }); b._grip = g; f.appendChild(b); }
    [[-1, -1], [1, -1], [1, 1], [-1, 1]].forEach(function (g) { grip(g, "c" + (g[0] < 0 ? " l" : " r") + (g[1] < 0 ? " t" : " b")); });
    if (L.t !== "cut") [[0, -1], [1, 0], [0, 1], [-1, 0]].forEach(function (g) { grip(g, "s" + (g[0] < 0 ? " l" : g[0] > 0 ? " r" : "") + (g[1] < 0 ? " t" : g[1] > 0 ? " b" : "")); });
    if (L.t !== "shade" && L.t !== "veil") grip("rot", "rot");
    over.appendChild(f);
  }
  function panning(L) { return L.t === "photo" && !!info[L.pic] && (inside || covers(L)); }

  function down(e) {
    if (e.button || !E) return;
    var p = at(e), g = e.target._grip, L = layer(), hits = under(p), was = sel;
    if (!g) {
      var i = L && hits.indexOf(sel) >= 0 ? sel : hits.length ? hits[0] : "all";
      if (i !== sel) { inside = false; choose(i); }
      L = layer();
    }
    drag = { mode: !L ? "none" : g === "rot" ? "rot" : g ? "size" : panning(L) || e.ctrlKey && L.t === "photo" && info[L.pic] ? "pan" : "move", g: g, p: p, L: L && copy(L), hits: hits, same: was === sel, moved: false };
    if (drag.mode === "pan") { var s = share(L); drag.L.fx = clamp(L.fx === undefined ? 0.5 : L.fx, s[0] / 2, 1 - s[0] / 2); drag.L.fy = clamp(L.fy === undefined ? 0.5 : L.fy, s[1] / 2, 1 - s[1] / 2); }
    stage.setPointerCapture(e.pointerId);
    e.preventDefault();
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  }
  function move(e) {
    if (!drag || drag.mode === "none") return;
    var p = at(e), dx = p[0] - drag.p[0], dy = p[1] - drag.p[1], L = layer(), o = drag.L, lines = [];
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    drag.moved = true;
    if (drag.mode === "move") {
      L.x = o.x + dx / V.w; L.y = o.y + dy / V.h;
      if (!e.altKey) ["x", "y"].forEach(function (k, j) {          // stops at the middle and the edges
        var size = j ? L.h : L.w, near = 7 / (j ? V.h : V.w), best = null;
        [0, 0.5, 1].forEach(function (g) { [0, 0.5, 1].forEach(function (s) { var d = g - (L[k] + s * size); if (Math.abs(d) < near && (!best || Math.abs(d) < Math.abs(best[0]))) best = [d, g]; }); });
        if (best) { L[k] += best[0]; lines.push([j ? "h" : "v", best[1]]); }
      });
    } else if (drag.mode === "pan") {
      var s = share(o), q = turn(dx, dy, -(o.rot || 0));
      L.fx = clamp(o.fx - q[0] / (o.w * V.w) * s[0] * (o.flip ? -1 : 1), s[0] / 2, 1 - s[0] / 2); L.fy = clamp(o.fy - q[1] / (o.h * V.h) * s[1], s[1] / 2, 1 - s[1] / 2);
    } else if (drag.mode === "rot") {
      var a = Math.atan2(p[1] - (o.y + o.h / 2) * V.h, p[0] - (o.x + o.w / 2) * V.w) * 180 / Math.PI + 90;
      a = ((a + 180) % 360 + 360) % 360 - 180;
      if (e.shiftKey) a = Math.round(a / 15) * 15; else if (Math.abs(a) < 2) a = 0;
      L.rot = Math.round(a * 10) / 10;
      if (!L.rot) delete L.rot;
    } else {                                                       // size: the opposite corner stays where it is
      var gx = drag.g[0], gy = drag.g[1], r = o.rot || 0, w0 = o.w * V.w, h0 = o.h * V.h, c = [(o.x + o.w / 2) * V.w, (o.y + o.h / 2) * V.h], f = turn(-gx * w0 / 2, -gy * h0 / 2, r);
      var fix = [c[0] + f[0], c[1] + f[1]], d = turn(p[0] - fix[0], p[1] - fix[1], -r), w = gx ? Math.max(8, d[0] * gx) : w0, t = gy ? Math.max(8, d[1] * gy) : h0;
      if (gx && gy && (o.t === "cut" || e.shiftKey)) { var k = Math.max(w / w0, t / h0); w = k * w0; t = k * h0; }
      var m = turn(gx * w / 2, gy * t / 2, r);
      L.w = w / V.w; L.h = t / V.h; L.x = (fix[0] + m[0]) / V.w - L.w / 2; L.y = (fix[1] + m[1]) / V.h - L.h / 2;
    }
    frame(lines); paint(true);
  }
  function up() {
    if (!drag) return;
    var d = drag;
    drag = null;
    if (d.moved) { frame(); commit(); paint(); if (d.mode === "pan" || d.mode === "size") drawProps(); }
    else if (d.same && d.hits.length > 1 && !d.g) choose(d.hits[(d.hits.indexOf(sel) + 1) % d.hits.length]);      // another click: what lies below
  }
  var rest = kit.debounce(function () { commit(); drawProps(); }, 400);
  function wheel(e) {
    var L = layer();
    if (!L || !hit(L, at(e)) || L.t === "shade") return;
    e.preventDefault();
    scale(Math.exp(-e.deltaY * 0.0012));
  }
  function scale(k) {
    var L = layer();
    if (panning(L)) L.zoom = clamp((L.zoom || 1) * k, 1, 30);
    else { k = clamp(k, 0.02 / Math.min(L.w, L.h), 4 / Math.max(L.w, L.h)); L.x -= L.w * (k - 1) / 2; L.y -= L.h * (k - 1) / 2; L.w *= k; L.h *= k; }
    frame(); paint(true); rest();
  }

  // ------------------------------------------------------------ layers
  function choose(i) { sel = i; drawList(); drawProps(); frame(); }
  function put(p, quick) {                                         // changes the chosen layer
    var L = layer();
    Object.keys(p).forEach(function (k) { if (p[k] === null || p[k] === undefined) delete L[k]; else L[k] = p[k]; });
    frame(); paint(quick);
    if (!quick) commit();
  }
  function insert(L) { E.recipe.layers.push(L); sel = E.recipe.layers.length - 1; inside = false; commit(); drawList(); drawProps(); frame(); paint(); about(); }
  function order(by) { var l = E.recipe.layers, j = sel + by; if (j < 0 || j >= l.length) return; var x = l[sel]; l[sel] = l[j]; l[j] = x; sel = j; commit(); drawList(); paint(); }
  function remove() { E.recipe.layers.splice(sel, 1); sel = "all"; commit(); drawList(); drawProps(); frame(); paint(); }
  function twice() { var L = copy(layer()); L.x += 0.03; L.y += 0.03; E.recipe.layers.splice(sel + 1, 0, L); sel++; commit(); drawList(); drawProps(); frame(); paint(); }
  /* Where the eye goes in a picture: the biggest face, otherwise a bit above the middle. */
  function focus(a) { var f = (a && a.faces || []).slice().sort(function (x, y) { return (y[2] - y[0]) * (y[3] - y[1]) - (x[2] - x[0]) * (x[3] - x[1]); })[0]; return f ? [(f[0] + f[2]) / 2, Math.min(0.75, (f[1] + f[3]) / 2 + 0.6 * (f[3] - f[1]))] : [0.5, 0.42]; }
  function asPhoto(a) {
    var r = E.recipe, t = 0.7, w = t * r.h * (a.w / a.h) / r.w, f = focus(a);
    if (w > 0.7) { t *= 0.7 / w; w = 0.7; }
    return { t: "photo", pic: a.id, x: (1 - w) / 2, y: (1 - t) / 2, w: w, h: t, fx: f[0], fy: f[1], shadow: 0.8 };
  }
  /* region: which part of the picture (in parts of it) the layer shows */
  function asCut(c, a, region, like) {
    var g = region || c.box, r = E.recipe, s = (g[2] - g[0]) * a.w / ((g[3] - g[1]) * a.h) * r.h / r.w, t = like ? like.h : 0.85, w = t * s, cx = like ? like.x + like.w / 2 : 0.5, low = like ? like.y + like.h : 1;
    if (w > 0.95) { t *= 0.95 / w; w = 0.95; }
    return Object.assign({ shadow: 1 }, like || {}, { t: "cut", pic: c.pic, who: c.who, region: g.slice(), x: cx - w / 2, y: low - t, w: w, h: t });
  }
  function addPhoto() { kit.parts.cuts.choosePicture(function (a) { info[a.id] = a; insert(asPhoto(a)); }); }
  function addCut() { kit.parts.cuts.chooseCut(function (c, a) { info[a.id] = a; insert(asCut(c, a)); }); }
  function adder() {
    var b = [[T("Picture", "Bild"), "Image", addPhoto], [T("Cutout", "Freisteller"), "User", addCut],
      ["Text", "Font", function () { insert({ t: "text", text: T("Your text", "Dein Text"), x: 0.15, y: 0.35, w: 0.7, h: 0.3, font: "poppins", color: "fg", accent: "accent", fx: "shadow", align: "center", valign: "middle", most: 0.2 }); }],
      [T("Shape", "Form"), "Shapes", function () { var w = 0.35 * E.recipe.h / E.recipe.w; insert({ t: "shape", shape: "circle", x: 0.5 - w / 2, y: 0.325, w: w, h: 0.35, color: "accent" }); }],
      [T("Shade", "Verlauf"), "CircleHalfStroke", function () { insert({ t: "shade", side: "bottom", x: 0, y: 0.45, w: 1, h: 0.55, color: "bg", op: 0.85 }); }],
      [T("Cover", "Abdeckung"), "EyeSlash", function () { insert({ t: "veil", kind: "blur", shape: "rect", r: 0.015, x: 0.35, y: 0.42, w: 0.3, h: 0.14, k: 1.2 }); }]];
    return h("div", { class: "cwg-adds" }, b.map(function (x) { return h("button", { type: "button", class: "cwg-b", onclick: x[2] }, kit.icon(x[1], "+"), " ", x[0]); }));
  }
  function label(L) { return L.credit ? T("Names of the performers", "Namen der Darsteller") : L.t === "text" ? L.text.replace(/[#*]|---/g, "").replace(/\s+/g, " ").trim().slice(0, 40) || "Text" : L.t === "shape" ? name("shape", L.shape || "rect") : L.t === "shade" ? name("layer", "shade") + ", " + name("side", L.side || "bottom").toLowerCase() : L.t === "veil" ? name("veil", L.kind || "blur") : name("layer", L.t) + " #" + L.pic; }
  /* The looks a picture can get. The one of a copied style only if this design has one. */
  function looks() { return S.lists.looks.concat(E.recipe.palette.tone ? ["copy"] : []); }
  function tiny(L) {
    if (L.t === "photo") return kit.still(L.pic);
    if (L.t === "cut") return h("img", { src: kit.url("cut", { pic: L.pic, who: L.who, w: 80, v: fresh || null }), alt: "", loading: "lazy", draggable: "false" });
    return h("span", null, L.t === "text" ? "T" : L.t === "shape" ? "●" : L.t === "shade" ? "◐" : "▒");
  }
  function drawList() {
    if (!lists) return;
    var y = lists.scrollTop, r = E.recipe;
    function row(key, pic, text, more) { return h("div", { class: "cwg-layer" + (sel === key ? " on" : ""), onclick: function () { inside = false; choose(key); } }, h("span", { class: "pic" }, pic), h("span", { class: "nm" }, text), more); }
    kit.clear(lists);
    kit.add(lists, [adder(), row("all", "▣", T("Whole picture", "Ganzes Bild"))]);
    for (var i = r.layers.length - 1; i >= 0; i--) (function (i) {
      var L = r.layers[i], low = sharp[i] !== null && sharp[i] !== undefined && sharp[i] < 98;
      var e = row(i, tiny(L), label(L), [bad.indexOf(L.pic) >= 0 && h("span", { class: "cwg-warn", title: T("may not be used any more", "darf nicht mehr verwendet werden") }, "⚠"), low && h("small", { class: "cwg-warn" }, sharp[i] + " %"),
        h("button", { type: "button", class: "cwg-b link", title: L.off ? T("Show", "Einblenden") : T("Hide", "Ausblenden"), "aria-label": T("Show or hide", "Ein- oder ausblenden"), onclick: function (ev) { ev.stopPropagation(); if (L.off) delete L.off; else L.off = true; commit(); drawList(); paint(); } }, kit.icon(L.off ? "EyeSlash" : "Eye", L.off ? "○" : "●"))]);
      if (L.off) e.classList.add("off");
      lists.appendChild(e);
    })(i);
    lists.appendChild(row("ground", "▤", T("Background", "Hintergrund")));
    lists.scrollTop = y;
  }

  // ------------------------------------------------------------ properties
  function sharpness(i) {
    var v = sharp[i], L = E.recipe.layers[i];
    return h("p", { class: "cwg-dim cwg-sharp" }, v !== null && v !== undefined && h("span", { class: v < 98 ? "cwg-warn" : "" }, T("sharpness ", "Schärfe ") + v + " % · "), L && L.pic && h("a", { href: "/images/" + L.pic, target: "_blank", rel: "noopener" }, T("open in Stash", "in Stash öffnen")));
  }
  function drawProps() {
    if (!props) return;
    lists.classList.toggle("first", sel === "all");
    var L = layer(), r = E.recipe, pal = r.palette, y = props.scrollTop, out = [];
    function sl(text, key, lo, hi, step, def, show) { return kit.slider(text, L[key] === undefined ? def : L[key], lo, hi, step, function (v) { var p = {}; p[key] = v === def ? null : v; put(p, true); }, { show: show, done: function () { commit(); paint(); } }); }
    function pick(text, key, kind, list, def, after) { return kit.field(text, kit.select(L[key] || def, kit.named(kind, list), function (v) { var p = {}; p[key] = v === def ? null : v; put(p); if (after) drawProps(); })); }
    function col(text, key, def, none) { return kit.field(text, kit.color(L[key] || def, pal, function (v, quick) { var p = {}; p[key] = v; put(p, quick); }, { none: none })); }
    function flag(text, key) { return kit.check(text, L[key], function (v) { var p = {}; p[key] = v || null; put(p); }); }
    function len(v) { return Math.round(1000 * v) / 10 + " %"; }
    function tools() {
      return h("div", { class: "cwg-row" }, [["ArrowUp", "↑", T("Further to the front", "Weiter nach vorne"), function () { order(1); }], ["ArrowDown", "↓", T("Further back", "Weiter nach hinten"), function () { order(-1); }], ["Clone", "⧉", T("Duplicate", "Verdoppeln"), twice],
        ["Trash", "✕", T("Delete", "Löschen"), remove]].map(function (x) { return h("button", { type: "button", class: "cwg-b", title: x[2], "aria-label": x[2], onclick: x[3] }, kit.icon(x[0], x[1])); }), (L.t === "photo" || L.t === "cut") && flag(T("mirrored", "gespiegelt"), "flip"));
    }
    kit.clear(props);

    if (sel === "all") {
      var G = r.grade = r.grade || {};
      var gs = function (text, key) { return kit.slider(text, G[key] || 0, 0, 1, 0.01, function (v) { if (v) G[key] = v; else delete G[key]; paint(true); }, { show: pct, done: function () { commit(); paint(); } }); };
      var c = kit.parts.create, now = [r.w, r.h].concat((r.screens || []).length > 1 ? [r.screens.length] : []).join("x"), known = JSON.stringify(c.sizes()).indexOf('"' + now + '"') >= 0;
      out = [h("h4", null, T("Whole picture", "Ganzes Bild")),
        kit.field(T("Format", "Format"), kit.select(known ? now : "now", (known ? [] : [["now", r.w + " × " + r.h]]).concat(c.sizes().filter(function (x) { return x[0] !== "own"; })), function (v) { if (v !== "now") resize(c.format({ size: v })); }, { "class": "cwg-in full" })),
        kit.field(T("Colors", "Farben"), h("div", null, kit.chips(S.lists.auto.filter(function (k) { return k !== "own"; }).concat(Object.keys(S.lists.schemes)).map(function (k) {
          var p = S.lists.schemes[k];
          return [k, [h("span", { class: "cwg-dots" }, p ? ["bg", "bg2", "accent", "accent2"].map(function (x) { return h("i", { style: "background:" + p[x] }); }) : kit.icon("Image", "")), name("scheme", k)]];
        }), [pal.scheme], async function (v) {
          try { r.palette = (await kit.api("palette", { scheme: v[0], pics: pictures().slice(0, 4) })).palette; commit(); drawProps(); drawList(); paint(); } catch (e) { kit.oops(e); }
        }, { one: true, must: true, cls: "schemes" }))),
        h("div", { class: "cwg-five" }, ["bg", "bg2", "fg", "accent", "accent2"].map(function (k) {
          return h("label", null, h("input", { type: "color", value: pal[k], oninput: function (e) { pal[k] = e.target.value; paint(true); }, onchange: function () { commit(); paint(); } }), h("small", null, name("color", k)));
        })),
        kit.field(T("Look", "Stil"), kit.select(G.look || "none", kit.named("look", looks()), function (v) { if (v === "none") delete G.look; else G.look = v; commit(); drawProps(); paint(); })),
        G.look && kit.slider(T("strength", "Stärke"), G.k === undefined ? 1 : G.k, 0, 1, 0.01, function (v) { G.k = v; paint(true); }, { show: pct, done: function () { commit(); paint(); } }),
        gs(T("Grain", "Korn"), "grain"), gs(T("Vignette", "Vignette"), "vignette"), gs(T("Bloom", "Überstrahlen"), "bloom")];
    } else if (sel === "ground") out = ground(r.bg);
    else if (L) {
      var i = info[L.pic];
      out = [h("h4", null, name("layer", L.t)), tools()];
      if (L.t === "photo") out.push(
        h("div", { class: "cwg-row" }, h("button", { class: "cwg-b", onclick: function () { kit.parts.cuts.choosePicture(function (a) { info[a.id] = a; var f = focus(a); put({ pic: a.id, fx: f[0], fy: f[1], zoom: null }); drawList(); drawProps(); }, i && i.perfs); } }, T("Other picture", "Anderes Bild")),
          h("button", { class: "cwg-b", title: T("Replaces this picture by a person cut out of it", "Ersetzt das Bild durch eine daraus freigestellte Person"), onclick: function () { kit.parts.cuts.chooseCut(function (c, a) { info[a.id] = a; var n = asCut(c, a, null, { x: L.x, y: L.y, w: L.w, h: L.h, shadow: 1 }); E.recipe.layers[sel] = n; commit(); drawList(); drawProps(); frame(); paint(); }, L.pic); } }, T("Cut out", "Freistellen"))),
        sharpness(sel),
        !covers(L) && kit.check(T("dragging moves the picture in its frame", "Ziehen verschiebt das Bild im Rahmen"), inside, function (v) { inside = v; frame(); }),
        sl(T("Zoom", "Zoom"), "zoom", 1, 8, 0.02, 1, function (v) { return v.toFixed(2) + " ×"; }),
        pick(T("Shape", "Form"), "shape", "shape", S.lists.shapes, "rect", true), (!L.shape || L.shape === "rect" || L.shape === "hexagon" || L.shape === "diamond") && sl(T("Round corners", "Runde Ecken"), "r", 0, 0.25, 0.002, 0, len),
        sl(T("Border", "Rahmen"), "border", 0, 0.05, 0.001, 0, len), L.border > 0 && col(T("Color of the border", "Rahmenfarbe"), "line", "fg"), sl(T("Shadow", "Schatten"), "shadow", 0, 1.5, 0.05, 0, pct),
        pick(T("Look", "Stil"), "look", "look", looks(), "none", true), L.look && sl(T("strength", "Stärke"), "look_k", 0, 1, 0.01, 1, pct), sl(T("Blur", "Unschärfe"), "blur", 0, 0.08, 0.001, 0, len), sl(T("Darker", "Dunkler"), "dark", 0, 1, 0.01, 0, pct));
      if (L.t === "cut") {
        var parts = i ? i.parts.filter(function (p) { return p.boxes.length; }) : [];
        out.push(h("div", { class: "cwg-row" }, h("button", { class: "cwg-b", onclick: function () { kit.parts.cuts.chooseCut(function (c, a) { info[a.id] = a; E.recipe.layers[sel] = asCut(c, a, null, copy(L)); commit(); drawList(); drawProps(); frame(); paint(); }, null, i && i.perfs); } }, T("Other cutout", "Anderer Freisteller")),
          h("button", { class: "cwg-b", onclick: function () { outline(L); } }, T("Correct its outline", "Umriss korrigieren"))),
          sharpness(sel),
          parts.length > 0 && kit.field(T("Show", "Zeigen"), kit.select("", [["", T("choose …", "wählen …")], ["all", T("the whole person", "die ganze Person")]].concat(parts.map(function (p, k) { return [String(k), name("part", p.part)]; })), function (v) { if (v) region(L, v === "all" ? null : parts[+v]); })),
          sl(T("Outline", "Kontur"), "outline", 0, 0.03, 0.001, 0, len), forced[sel] && h("p", { class: "cwg-dim cwg-tip" }, T("Different people in one design always keep a thin outline, so that nobody takes them for one photo.", "Verschiedene Personen in einem Design behalten immer eine dünne Kontur, damit sie niemand für ein Foto hält.")),
          (L.outline > 0 || forced[sel]) && col(T("Color of the outline", "Konturfarbe"), "line", "fg"), sl(T("Glow", "Leuchten"), "glow", 0, 1.5, 0.05, 0, pct), L.glow > 0 && col(T("Color of the glow", "Leuchtfarbe"), "glow_color", "accent"),
          sl(T("Shadow", "Schatten"), "shadow", 0, 1.5, 0.05, 0, pct), sl(T("Soft where it is cut off", "Weich, wo abgeschnitten"), "soft", 0, 3, 0.05, 1, pct),
          pick(T("Look", "Stil"), "look", "look", looks(), "none", true), L.look && sl(T("strength", "Stärke"), "look_k", 0, 1, 0.01, 1, pct),
          kit.field(T("Only inside of a shape", "Nur innerhalb einer Form"), kit.select(L.shape || "", [["", T("no", "nein")]].concat(kit.named("shape", S.lists.shapes)), function (v) { put({ shape: v || null }); })));
      }
      if (L.t === "text") {
        var ta = h("textarea", { class: "cwg-in full", rows: 5, maxlength: 4000, value: L.text, "data-text": "1", oninput: function () { put({ text: ta.value }, true); }, onchange: function () { commit(); drawList(); } });
        var wrap = function (a, b) { var s = ta.selectionStart, e = ta.selectionEnd, v = ta.value; if (a === "# ") s = e = v.lastIndexOf("\n", s - 1) + 1; ta.value = v.slice(0, s) + a + v.slice(s, e) + b + v.slice(e); put({ text: ta.value }); ta.focus(); };
        out.push(ta, h("div", { class: "cwg-row" }, h("button", { class: "cwg-b", title: T("Headline: the line starts with #", "Überschrift: Die Zeile beginnt mit #"), onclick: function () { wrap("# ", ""); } }, "# ", T("Headline", "Überschrift")), h("button", { class: "cwg-b", title: T("Marked words in the accent color", "Markierte Wörter in der Akzentfarbe"), onclick: function () { wrap("*", "*"); } }, "* ", T("Accent", "Akzent")),
          h("button", { class: "cwg-b", onclick: async function () { try { var m = r.made || {}, x = await kit.api("caption_pick", { cats: m.cat ? [m.cat] : [] }); r.made = Object.assign(m, { text: x.text, cat: x.cat, caption: x.id }); put({ text: x.text }); drawProps(); drawList(); } catch (e) { kit.oops(e); } } }, T("Another text", "Anderer Text"))),
          kit.field(T("Font", "Schrift"), kit.fontField(L.font, function (v) { put({ font: v }); })), kit.field(T("Font of the headline", "Schrift der Überschrift"), kit.fontField(L.head || null, function (v) { put({ head: v === "any" ? null : v }); }, { any: T("the same", "dieselbe") })),
          kit.slider(T("Size", "Größe"), L.size || 0, 0, 0.5, 0.005, function (v) { put({ size: v < 0.01 ? null : v }, true); }, { show: function (v) { return v < 0.01 ? T("fits", "passend") : len(v); }, done: function () { commit(); paint(); } }),
          !L.size && sl(T("at most", "höchstens"), "most", 0.02, 0.6, 0.01, 0.35, len),
          kit.chips(kit.named("side", ["left"]).concat([["center", T("Middle", "Mitte")]], kit.named("side", ["right"])), [L.align || "center"], function (v) { put({ align: v[0] }); }, { one: true, must: true, cls: "seg" }),
          kit.chips(kit.named("side", ["top"]).concat([["middle", T("Middle", "Mitte")]], kit.named("side", ["bottom"])), [L.valign || "middle"], function (v) { put({ valign: v[0] }); }, { one: true, must: true, cls: "seg" }),
          col(T("Color", "Farbe"), "color", "fg"), col(T("Accent", "Akzent"), "accent", "accent"),
          pick(T("Effect", "Effekt"), "fx", "fx", S.lists.fx, "none", true), (L.fx === "outline" || L.fx === "long") && col(T("Color of the effect", "Farbe des Effekts"), "stroke", L.fx === "long" ? "bg2" : null, T("by itself", "automatisch")),
          pick(T("Behind the text", "Hinter dem Text"), "plate", "plate", S.lists.plates, "none", true), L.plate && col(T("Its color", "Deren Farbe"), "plate_color", "bg"), L.plate && sl(T("Its strength", "Deren Deckkraft"), "plate_op", 0, 1, 0.01, 0.82, pct),
          flag(T("all capitals", "alles groß"), "upper"), sl(T("Space between letters", "Abstand der Buchstaben"), "tracking", -0.05, 0.5, 0.005, 0, len), sl(T("Space between lines", "Abstand der Zeilen"), "leading", 0.7, 2.2, 0.01, 1, pct));
      }
      if (L.t === "shape") out.push(pick(T("Shape", "Form"), "shape", "shape", S.lists.shapes, "rect", true), col(T("Color", "Farbe"), "color", "accent"), sl(T("Only a line", "Nur eine Linie"), "line", 0, 0.06, 0.001, 0, function (v) { return v ? len(v) : T("filled", "gefüllt"); }),
        sl(T("Round corners", "Runde Ecken"), "r", 0, 0.25, 0.002, 0, len), sl(T("Shadow", "Schatten"), "shadow", 0, 1.5, 0.05, 0, pct), sl(T("Glow", "Leuchten"), "glow", 0, 1.5, 0.05, 0, pct), L.glow > 0 && col(T("Color of the glow", "Leuchtfarbe"), "glow_color", "accent"));
      if (L.t === "shade") out.push(pick(T("Stronger towards", "Stärker nach"), "side", "side", ["top", "right", "bottom", "left"], "bottom"), col(T("Color", "Farbe"), "color", "bg"));
      if (L.t === "veil") out.push(pick(T("Kind", "Art"), "kind", "veil", ["blur", "pixel", "bar"], "blur", true), L.kind === "bar" ? col(T("Color", "Farbe"), "color", "#000000") : sl(T("Strength", "Stärke"), "k", 0.1, 4, 0.05, 1, pct), pick(T("Shape", "Form"), "shape", "shape", S.lists.shapes, "rect"), sl(T("Round corners", "Runde Ecken"), "r", 0, 0.25, 0.002, 0, len));
      if (L.t !== "veil") out.push(sl(T("Opacity", "Deckkraft"), "op", 0, 1, 0.01, L.t === "shade" ? 0.8 : 1, pct));
      if (/^(photo|cut|shape)$/.test(L.t)) out.push(pick(T("Blending", "Überblenden"), "blend", "blend", S.lists.blends, "normal"));
      if (L.t !== "shade" && L.t !== "veil") out.push(sl(T("Turned", "Gedreht"), "rot", -180, 180, 0.5, 0, function (v) { return v + "°"; }));
    }
    kit.add(props, out);
    props.scrollTop = y;
  }
  /* Correcting an outline. Afterwards the person may be larger or smaller: the layer follows, what was there keeps its place. */
  async function outline(L) {
    async function now() { return (await kit.api("cuts", { pic: L.pic, make: false })).cuts.find(function (x) { return x.who === L.who; }); }
    try {
      var was = await now();
      kit.parts.cuts.correct(L.pic, L.who, async function () {
        try {
          var c = await now(), a = L.region, b = c && c.box;
          if (c && was && String(was.box) === String(a)) {
            var r = E.recipe, kx = L.w / (a[2] - a[0]), ky = L.h / (a[3] - a[1]), dx = ((b[0] + b[2]) - (a[0] + a[2])) / 2 * kx * (L.flip ? -1 : 1), dy = ((b[1] + b[3]) - (a[1] + a[3])) / 2 * ky, m = turn(dx * r.w, dy * r.h, L.rot || 0);
            var cx = L.x + L.w / 2 + m[0] / r.w, cy = L.y + L.h / 2 + m[1] / r.h;
            L.w = (b[2] - b[0]) * kx; L.h = (b[3] - b[1]) * ky; L.x = cx - L.w / 2; L.y = cy - L.h / 2; L.region = b.slice();
          }
          was = c || was;
        } catch (e) { kit.oops(e); }
        fresh++; commit(); drawList(); frame(); paint();
      });
    } catch (e) { kit.oops(e); }
  }
  /* A cutout shows the whole person or one part: its box with some room around it, but not more than the person. */
  async function region(L, p) {
    try {
      var c = (await kit.api("cuts", { pic: L.pic, make: false })).cuts.find(function (x) { return x.who === L.who; }), g = c.box;
      if (p) {
        var b = p.boxes.slice().sort(function (x, y) { return inCut(y, c) - inCut(x, c); })[0], mx = 0.3 * (b[2] - b[0]), my = 0.3 * (b[3] - b[1]);
        g = [Math.max(g[0], b[0] - mx), Math.max(g[1], b[1] - my), Math.min(g[2], b[2] + mx), Math.min(g[3], b[3] + my)];
        if (g[2] - g[0] < 0.01 || g[3] - g[1] < 0.01) return kit.say(T("This part belongs to somebody else in the picture.", "Dieser Körperteil gehört zu jemand anderem im Bild."), { bad: true });
      }
      E.recipe.layers[sel] = asCut(c, info[L.pic], g, L);
      commit(); drawProps(); frame(); paint();
    } catch (e) { kit.oops(e); }
  }
  function inCut(b, c) { var w = Math.min(b[2], c.box[2]) - Math.max(b[0], c.box[0]), t = Math.min(b[3], c.box[3]) - Math.max(b[1], c.box[1]); return w > 0 && t > 0 ? w * t : 0; }
  function ground(b) {
    var pal = E.recipe.palette, graphic = /^(rays|rings|spiral|stripes|dots|halftone|checker|grid|waves|hearts|stars|words|bokeh)$/.test(b.kind);
    function set(p, quick) { Object.keys(p).forEach(function (k) { if (p[k] === null) delete b[k]; else b[k] = p[k]; }); paint(quick); if (!quick) commit(); }
    function sl(text, key, lo, hi, step, def, show) { return kit.slider(text, b[key] === undefined ? def : b[key], lo, hi, step, function (v) { var p = {}; p[key] = v; set(p, true); }, { show: show, done: function () { commit(); paint(); } }); }
    function col(text, key, def, none) { return kit.field(text, kit.color(b[key] || def, pal, function (v, quick) { var p = {}; p[key] = v; set(p, quick); }, { none: none })); }
    function spot(j, v) { var a = (b.at || [0.5, 0.5]).slice(); a[j] = v; set({ at: a }, true); }
    function picture(a) { var f = focus(a); info[a.id] = a; E.recipe.bg = { kind: "blur", pic: a.id, fx: f[0], fy: f[1], zoom: 1.1, blur: 0.04, dark: 0.35 }; commit(); drawProps(); drawList(); paint(); }
    return [h("h4", null, T("Background", "Hintergrund")),
      kit.chips(S.lists.patterns.concat(["blur"], b.kind === "mosaic" ? ["mosaic"] : []).map(function (k) { return [k, [k === "blur" || k === "mosaic" ? h("span", { class: "fill" }, kit.icon(k === "blur" ? "Image" : "TableCells", "")) : h("img", { src: kit.url("sample", { pattern: k, scheme: S.lists.schemes[pal.scheme] ? pal.scheme : "sunset" }), alt: "", loading: "lazy" }), h("span", null, name("pattern", k))]]; }), [b.kind], function (v) {
        if (v[0] === "blur") { kit.parts.cuts.choosePicture(picture); drawProps(); return; }
        if (v[0] === "mosaic") return;
        E.recipe.bg = { kind: v[0], seed: b.seed || 1, size: b.size || 1, k: b.k === undefined || b.kind === "blur" ? 0.6 : b.k }; ["a", "b", "c", "angle", "at"].forEach(function (k) { if (b[k] !== undefined) E.recipe.bg[k] = b[k]; });
        if (v[0] === "words") Object.assign(E.recipe.bg, { text: ((E.recipe.made || {}).text || "CWG").replace(/[#*\n]|---/g, " ").trim().slice(0, 80), font: "anton" });
        commit(); drawProps(); paint();
      }, { one: true, must: true, cls: "pics" })].concat(b.kind === "mosaic" ? [
        h("p", { class: "cwg-dim cwg-tip" }, T(kit.num(b.tiles.length) + " small pictures. You can put text and cutouts on it.", kit.num(b.tiles.length) + " kleine Bilder. Du kannst Text und Freisteller darauf setzen.")), sl(T("Adapt their colors", "Farben anpassen"), "mix", 0, 1, 0.01, 0.35, pct)
      ] : b.kind === "blur" ? [
        h("button", { class: "cwg-b", onclick: function () { kit.parts.cuts.choosePicture(picture); } }, T("Other picture", "Anderes Bild")),
        sl(T("Blur", "Unschärfe"), "blur", 0.002, 0.15, 0.002, 0.04, pct), sl(T("Darker", "Dunkler"), "dark", 0, 1, 0.01, 0.35, pct), sl(T("Zoom", "Zoom"), "zoom", 1, 6, 0.05, 1.1, function (v) { return v.toFixed(2) + " ×"; }),
        kit.field(T("Look", "Stil"), kit.select(b.look || "none", kit.named("look", looks()), function (v) { set({ look: v === "none" ? null : v }); })), col(T("Tint", "Tönung"), "tint", null, T("none", "ohne")), b.tint && sl(T("strength", "Stärke"), "k", 0, 1, 0.01, 0.3, pct)
      ] : [
        b.kind === "words" && h("input", { class: "cwg-in full", value: b.text || "", maxlength: 200, oninput: function (e) { set({ text: e.target.value }, true); }, onchange: commit }), b.kind === "words" && kit.field(T("Font", "Schrift"), kit.fontField(b.font, function (v) { set({ font: v }); })), b.kind === "words" && kit.check(T("only the outlines", "nur die Umrisse"), b.hollow, function (v) { set({ hollow: v || null }); }),
        col(T("Ground", "Grund"), "a", "bg"), b.kind !== "plain" && col(T("Pattern", "Muster"), "b", "bg2"), b.kind !== "plain" && col(T("Ground runs into", "Grund verläuft nach"), "c", null, T("no other color", "keiner anderen Farbe")),
        b.kind !== "plain" && sl(T("Strength", "Stärke"), "k", 0, 1, 0.01, 1, pct), graphic && sl(T("Size", "Größe"), "size", 0.2, 4, 0.05, 1, pct), /^(gradient|stripes|dots|halftone|checker|grid|waves|words)$/.test(b.kind) && sl(T("Angle", "Winkel"), "angle", -90, 90, 1, 0, function (v) { return v + "°"; }),
        /^(rays|rings|spiral|glow)$/.test(b.kind) && [kit.slider(T("Middle →", "Mitte →"), (b.at || [0.5])[0], 0, 1, 0.01, function (v) { spot(0, v); }, { show: pct, done: function () { commit(); paint(); } }), kit.slider(T("Middle ↓", "Mitte ↓"), (b.at || [0, 0.5])[1], 0, 1, 0.01, function (v) { spot(1, v); }, { show: pct, done: function () { commit(); paint(); } })],
        b.kind !== "plain" && b.kind !== "gradient" && h("button", { class: "cwg-b", onclick: function () { set({ seed: Math.floor(Math.random() * 1e6) }); } }, T("Other arrangement", "Andere Verteilung"))
      ]);
  }
  /* Another format: everything keeps its place, bodies and turned things keep their shape. */
  function resize(s) {
    var r = E.recipe, k = (r.w / r.h) / (s[0] / s[1]);
    r.layers.forEach(function (L) {
      if (!(L.t === "cut" || L.rot || L.t === "shape" && L.shape && L.shape !== "rect")) return;
      var w = L.w * k, t = L.h, cx = L.x + L.w / 2, low = L.y + L.h;
      if (w > 1 && L.w <= 1) { t /= w; w = 1; }
      L.x = cx - w / 2; L.y = low - t; L.w = w; L.h = t;
    });
    r.w = s[0]; r.h = s[1];
    if (s[2] > 1) r.screens = Array.from({ length: s[2] }, function (_, i) { return [i / s[2], 0, 1 / s[2], 1]; }); else delete r.screens;
    commit(); fit(); frame(); drawList(); drawProps(); paint();
  }

  // ------------------------------------------------------------ the page
  function page(box) {
    if (!E) {
      box.appendChild(h("div", { class: "cwg-empty" }, h("p", null, T("Nothing is open. Take a suggestion or a saved design, or start with an empty one.", "Nichts ist offen. Nimm einen Vorschlag oder ein gespeichertes Design, oder beginne mit einem leeren.")), h("div", { class: "cwg-row center" },
        h("button", { class: "cwg-b main", onclick: function () { kit.go("create"); } }, T("Suggestions", "Vorschläge")), h("button", { class: "cwg-b", onclick: function () { kit.go("gallery"); } }, T("Gallery", "Galerie")), h("button", { class: "cwg-b", onclick: blank }, T("Empty design", "Leeres Design")))));
      return;
    }
    stage = h("div", { class: "cwg-stage wait", onpointerdown: down, onpointermove: move, onpointerup: up, onpointercancel: up, ondblclick: function () { var L = layer(); if (!L) return; if (L.t === "photo") { inside = !inside; frame(); drawProps(); } else if (L.t === "text") { var t = props.querySelector("[data-text]"); if (t) { t.focus(); t.select(); } } } },
      canvas = h("canvas", { width: 16, height: 16 }), over = h("div", { class: "cwg-over" }));
    stage.addEventListener("wheel", wheel, { passive: false });
    area = h("div", { class: "cwg-area", onpointerdown: function (e) { if (e.target === area) choose("all"); } }, stage);
    box.appendChild(h("div", { class: "cwg-ed" }, lists = h("div", { class: "cwg-layers" }), area, props = h("div", { class: "cwg-props" })));
    fit(); choose(sel); paint(); about();
  }
  function foot(bar) {
    if (!E) return;
    kit.add(bar, [h("button", { class: "cwg-b main", onclick: function () { save(); } }, E.i ? T("Save", "Speichern") : T("Save in the gallery", "In der Galerie speichern"), h("kbd", null, "Ctrl+S")),
      E.i && h("button", { class: "cwg-b", onclick: function () { save(true); } }, T("Save as a copy", "Als Kopie speichern")),
      h("button", { class: "cwg-b", onclick: async function () { if ((!E.dirty && E.i) || await save()) kit.parts.gallery.take(E.i, E.recipe); } }, T("Download", "Herunterladen")), h("button", { class: "cwg-b", onclick: toStash }, T("Add to Stash", "Zu Stash")),
      h("button", { class: "cwg-b", disabled: !redo.length, title: T("Redo", "Wiederholen") + " (Ctrl+Y)", onclick: function () { back(redo, undo); } }, kit.icon("RotateRight", "↷"), h("span", { class: "word" }, " " + T("Redo", "Wiederholen"))), h("button", { class: "cwg-b", disabled: !undo.length, title: T("Undo", "Rückgängig") + " (Ctrl+Z)", onclick: function () { back(undo, redo); } }, kit.icon("RotateLeft", "↶"), h("span", { class: "word" }, " " + T("Undo", "Rückgängig"))),
      h("span", { class: "far cwg-row" }, h("input", { class: "cwg-in", value: E.title, placeholder: T("Title", "Titel"), "aria-label": T("Title", "Titel"), maxlength: 120, oninput: function (e) { E.title = e.target.value; E.dirty = true; keep(); } }), h("button", { class: "cwg-b link", onclick: blank }, T("New", "Neu")), E.dirty && h("span", { class: "cwg-dim" }, T("not saved", "nicht gespeichert")))]);
  }
  function key(k, e) {
    if (!E) return false;
    var L = layer(), c = e.ctrlKey || e.metaKey, step = e.shiftKey ? 0.02 : 0.002;
    if (c && k === "s") save(); else if (c && k === "z" && !e.shiftKey) back(undo, redo); else if (c && (k === "y" || k === "z")) back(redo, undo);
    else if (c && k === "d" && L) twice();
    else if (c) return false;
    else if (k === "escape") { if (sel === "all") return false; choose("all"); }
    else if (!L) return false;
    else if (k === "delete" || k === "backspace") remove();
    else if (/^arrow/.test(k)) { L.x += k === "arrowleft" ? -step : k === "arrowright" ? step : 0; L.y += k === "arrowup" ? -step : k === "arrowdown" ? step : 0; frame(); paint(true); rest(); }
    else if (k === "+" || k === "-") scale(k === "+" ? 1.04 : 1 / 1.04);
    else if (k === "pageup") order(1); else if (k === "pagedown") order(-1);
    else return false;
    return true;
  }

  return { page: page, foot: foot, key: key, size: function () { if (E && stage) { fit(); frame(); paint(); } }, hide: function () { clearTimeout(late); area = stage = canvas = over = lists = props = null; drag = null; },
    open: open, add: function (c, a) { if (!E) return false; info[a.id] = a; E.recipe.layers.push(asCut(c, a)); sel = E.recipe.layers.length - 1; commit(); kit.go("editor"); return true; }, isOpen: function () { return !!E; },
    /* The gallery has deleted something: a design that is open here is then a new one. */
    gone: function (ids) { if (E && ids.indexOf(E.i) >= 0) { E.i = null; E.dirty = true; keep(); } } };
};
