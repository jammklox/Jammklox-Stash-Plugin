/* CWG - tab "Cutouts": stored cutouts, making them ahead of time, correcting them by hand or by clicks, collecting one part of the body
 * from many pictures. Also the windows in which the editor chooses a picture or a cutout. */
window.CwgParts = window.CwgParts || {};
window.CwgParts.cuts = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, num = kit.num, clamp = kit.clamp;
  var F = { perfs: [], parts: [], own: false, full: false, rough: false }, ask = { row: {}, sort: "new", seed: 1 };      // what the tab shows; what the picture chooser looks for
  var job = null, line = null, grid = null, ALL = 99;      // ALL: the number of the cutout with everybody in a picture

  /* A grid that loads more when its end comes into view. load(skip) gives {n: all, step, list}. */
  function endless(load, tile, empty, cls) {
    var box = h("div", { class: "cwg-thumbs " + (cls || "") }), end = h("div", { class: "cwg-dim cwg-more-mark" }), skip = 0, busy = false, done = false, run = 0;
    var wrap = h("div", { class: "cwg-scroll" }, box, end);
    async function more() {
      if (busy || done) return;
      var my = run;
      busy = true; end.textContent = "…";
      try {
        var r = await load(skip);
        if (my !== run) return;
        skip += r.step; done = skip >= r.n;
        r.list.forEach(function (x) { box.appendChild(tile(x)); });
        end.textContent = r.n ? "" : empty;
        if (wrap.onfound) wrap.onfound(r.n);
      } catch (e) { done = true; end.textContent = ""; kit.oops(e); }
      busy = false;
      if (!done && end.isConnected && end.getBoundingClientRect().top < innerHeight + 300) more();
    }
    new IntersectionObserver(function (l) { if (l.some(function (e) { return e.isIntersecting; })) more(); }, { rootMargin: "400px" }).observe(end);
    wrap.again = function () { run++; skip = 0; busy = done = false; kit.clear(box); more(); };
    return wrap;
  }

  // ------------------------------------------------------------ choosing a picture, or a cutout
  function choosePicture(got, perfs) {
    if (perfs && perfs.length) ask.row = { perfs: perfs.slice(0, 3).map(function (p) { return { id: p.id, name: p.name, face: p.face }; }) };
    var n = h("span", { class: "cwg-dim" }), list = endless(function (skip) {
      return kit.api("pics", { q: kit.parts.create.plain(ask.row), sort: ask.sort, seed: ask.seed, n: 60, skip: skip }).then(function (r) { return { n: r.n, step: 60, list: r.pics }; });
    }, function (p) {
      return h("button", { type: "button", class: "cwg-thumb", title: p.w + " × " + p.h + (p.perfs.length ? " · " + p.perfs.map(function (x) { return x.name; }).join(", ") : ""), onclick: kit.once(async function () {
        try { var a = (await kit.api("about", { ids: [p.id] })).pics[0]; if (!a) throw new Error(T("This picture may not be used any more.", "Dieses Bild darf nicht mehr verwendet werden.")); d.close(); got(a); } catch (e) { kit.oops(e); }
      }) }, kit.still(p.id), p.cuts > 0 && h("small", { title: T("has cutouts", "hat Freisteller") }, kit.icon("User", "✂")));
    }, T("No picture fits.", "Kein Bild passt."));
    var again = kit.debounce(function () { list.again(); }, 350);
    var d = kit.dialog(h("div", { class: "cwg-box wide" }, h("div", { class: "cwg-row" }, h("h3", { class: "grow" }, T("Choose a picture", "Bild wählen")), n,
      kit.select(ask.sort, [["new", T("newest first", "neueste zuerst")], ["rating", T("best rated first", "beste zuerst")], ["random", T("at random", "zufällig")]], function (v) { ask.sort = v; ask.seed = Math.floor(Math.random() * 1e6); list.again(); }),
      h("button", { class: "cwg-b", onclick: function () { d.close(); } }, "✕")), h("div", { class: "cwg-choose" }, h("div", null, kit.parts.create.rowEditor(ask.row, again)), list)));
  }
  function sticker(c, size, title) { return h("img", { src: kit.url("cut", { pic: c.pic, who: c.who, w: size, v: c.rev }), alt: title || "", loading: "lazy", draggable: "false" }); }
  /* The parts that were cut out by hand, with their numbers, to choose from. Nothing if there are none. */
  function exact(on, change) {
    var l = Object.keys(S.st.exact || {});
    return l.length > 0 && kit.chips(l.map(function (k) { return [k, [kit.name("part", k), h("small", null, " " + num(S.st.exact[k]))]]; }), on, change, { cls: "tight" });
  }
  /* What a cutout shows: somebody as a whole (""), a part of the body, or whatever name the user gives it. */
  function partSelect(v, change, whole) {
    var known = S.lists.parts, own = Object.keys(S.st.exact || {}).concat(v || []).filter(function (k, i, l) { return known.indexOf(k) < 0 && l.indexOf(k) === i; });
    var s = kit.select(v || (whole ? "" : known[0]), (whole ? [["", T("somebody as a whole", "jemand als Ganzes")]] : []).concat(kit.named("part", known), own.map(function (k) { return [k, k]; }), [["+", T("another name …", "ein anderer Name …")]]), function (x) {
      if (x !== "+") return change(x);
      s.value = v || (whole ? "" : known[0]);
      var i = h("input", { class: "cwg-in full", "data-focus": "1", maxlength: 30, placeholder: T("For example: hands, hair, shoes", "Zum Beispiel: Hände, Haare, Schuhe"), onkeydown: function (e) { if (e.key === "Enter") ok(); } });
      function ok() { var t = i.value.trim().toLowerCase(); if (!t) return i.focus(); d.close(); change(t); }
      var d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("What is it?", "Was ist es?")), i, h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", onclick: ok }, "OK"), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
    });
    return s;
  }
  function rough(q, list) { return kit.check(T("also unclean ones", "auch unsaubere"), q.rough, function (v) { q.rough = v; list.again(); }, T("Cutouts of people who are partly hidden behind others, or with frayed edges. The generator does not use them.", "Freisteller von Personen, die teils hinter anderen stehen, oder mit ausgefransten Rändern. Der Generator nimmt sie nicht.")); }
  /* got(cutout, about the picture). pic: only from this one. */
  function chooseCut(got, pic, perfs) {
    var take = kit.once(async function (c) { try { var a = (await kit.api("about", { ids: [c.pic] })).pics[0]; if (!a) throw new Error(T("This picture may not be used any more.", "Dieses Bild darf nicht mehr verwendet werden.")); d.close(); got(c, a); } catch (e) { kit.oops(e); } });
    var d, mine = (perfs || []).slice(0, 3).map(function (p) { return { id: p.id, name: p.name, face: p.face }; });
    if (pic) {
      var box = h("div", { class: "cwg-thumbs cut big" }, h("p", { class: "cwg-dim" }, T("Looking for people, 2 to 3 seconds …", "Sucht Personen, 2 bis 3 Sekunden …")));
      var draw = function (r) {
        kit.clear(box);
        kit.add(box, r.cuts.map(function (c) { return h("button", { type: "button", class: "cwg-thumb", onclick: function () { take(c); } }, sticker(c, 420)); }));
        if (!r.cuts.length) box.appendChild(h("p", { class: "cwg-dim" }, r.error || T("Nobody was found. You can cut something out by clicks.", "Niemand gefunden. Du kannst etwas mit Klicks freistellen.")));
        box.appendChild(h("button", { type: "button", class: "cwg-b", onclick: function () { d.close(); correct(pic, r.cuts.length ? r.cuts[0].who : null, null, function (c) { kit.api("about", { ids: [pic] }).then(function (x) { got(c, x.pics[0]); }).catch(kit.oops); }); } }, T("Cut out by hand", "Von Hand freistellen")));
      };
      d = kit.dialog(h("div", { class: "cwg-box wide" }, h("div", { class: "cwg-row" }, h("h3", { class: "grow" }, T("Which cutout?", "Welcher Freisteller?")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, "✕")), box));
      kit.api("cuts", { pic: pic }).then(draw).catch(function (e) { d.close(); kit.oops(e); });
      return;
    }
    var q = { perfs: mine, parts: [], rough: false }, top = h("div"), list = endless(function (skip) {
      return kit.api("browse", { perfs: q.perfs.map(function (p) { return p.id; }), parts: q.parts, rough: q.rough, n: 60, skip: skip }).then(function (r) { return { n: r.n, step: 60, list: r.cuts }; });
    }, function (c) { return h("button", { type: "button", class: "cwg-thumb", onclick: function () { take(c); } }, sticker(c, 260)); }, T("No finished cutouts here yet. Take one from a picture.", "Hier gibt es noch keine fertigen Freisteller. Nimm einen aus einem Bild."), "cut");
    function who() { kit.add(kit.clear(top), h("div", { class: "cwg-row" }, kit.whoField(q.perfs, function (l) { q.perfs = l; who(); list.again(); }), exact(q.parts, function (l) { q.parts = l; list.again(); }), rough(q, list))); }
    who();
    d = kit.dialog(h("div", { class: "cwg-box wide" }, h("div", { class: "cwg-row" }, h("h3", { class: "grow" }, T("Choose a cutout", "Freisteller wählen")),
      h("button", { class: "cwg-b main", onclick: function () { d.close(); choosePicture(function (a) { chooseCut(got, a.id); }, q.perfs); } }, T("From a picture …", "Aus einem Bild …")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, "✕")), top, list));
  }

  // ------------------------------------------------------------ correcting an outline
  /* who: number of the cutout, null: a new one. saved(): after every change; use(cutout): the user wants to go on with this one.
     quick: one part from many pictures, {part, perf, box: where it is, n: how many there are, next(): the following picture} */
  function correct(pic, who, saved, use, quick) {
    var P = null, M = canvasOf(8, 8), F2 = canvasOf(8, 8), Q = canvasOf(8, 8), V = { k: 1, x: 0, y: 0 }, cuts = [], about = null, mode = who === null ? "find" : "add", r = 0.02, points = [], found = false, ground = "dim", past = [], dirty = false, finding = 0;
    var eye = h("canvas", { class: "cwg-mask" }), tools = h("div", { class: "cwg-masktools" }), held = {}, hold = null, at = null, waiting = true, looking = false, saving = false, space = false;      // waiting for a picture, looking for the outline at some clicks
    function canvasOf(w, t) { var c = document.createElement("canvas"); c.width = w; c.height = t; return c; }
    function ctx(c) { return c.getContext("2d", { willReadFrequently: c === M }); }
    var d = kit.dialog(h("div", { class: "cwg-maskbox" }, h("div", { class: "pic" }, eye), tools), { cls: "full", key: key, onclose: function () { window.removeEventListener("resize", fit); window.removeEventListener("keyup", release); P = null; if (quick && grid) kit.render(); } });

    async function bits(name, q) { return createImageBitmap((await kit.api(name + "?" + Object.keys(q).map(function (k) { return k + "=" + q[k]; }).join("&"), undefined, true)).blob); }
    /* Brightness of a mask -> white with this opacity. */
    function alpha(b, c) {
      var g = ctx(c);
      c.width = M.width; c.height = M.height;
      g.drawImage(b, 0, 0, c.width, c.height);
      var i = g.getImageData(0, 0, c.width, c.height), p = i.data;
      for (var k = 0; k < p.length; k += 4) { p[k + 3] = p[k]; p[k] = p[k + 1] = p[k + 2] = 255; }
      g.putImageData(i, 0, 0);
    }
    async function start() {
      try {
        P = await bits("photo", { pic: pic });
        [M, F2, Q].forEach(function (c) { c.width = P.width; c.height = P.height; });
        fit();
        about = (await kit.api("about", { ids: [pic] })).pics[0];
        cuts = (await kit.api("cuts", quick ? { pic: pic, make: false } : { pic: pic })).cuts;
        waiting = false;
        if (quick) { await load(null); near(); return find(); }
        if (who === null && cuts.length) { who = cuts[0].who; mode = "add"; }        // somebody was found: that is a good start
        await load(who);
      } catch (e) { d.close(); kit.oops(e); }
    }
    async function load(w) {
      who = w; past = []; dirty = false; points = []; found = looking = false; finding++;
      if (w === null) { ctx(M).clearRect(0, 0, M.width, M.height); mode = "find"; }
      else alpha(await bits("mask", { pic: pic, who: w, v: (cuts.find(function (c) { return c.who === w; }) || {}).rev || 0 }), M);
      side(); draw();
    }
    function other(w) { if (saving) return; if (!dirty) return load(w).catch(kit.oops); kit.ask(T("Leave without saving?", "Ohne Speichern weiter?"), null, T("Discard", "Verwerfen"), function () { load(w).catch(kit.oops); }, true); }

    /* The place where the part should be, large. */
    function near() {
      var b = quick.box;
      if (!b) return;
      V.k = clamp(Math.min(eye.width / ((b[2] - b[0]) * P.width), eye.height / ((b[3] - b[1]) * P.height)) * 0.45, V.k, 8 * V.k);
      V.x = eye.width / 2 - (b[0] + b[2]) / 2 * P.width * V.k; V.y = eye.height / 2 - (b[1] + b[3]) / 2 * P.height * V.k;
    }
    async function onward() {
      if (waiting || saving) return;
      waiting = true; side();
      try { var n = await quick.next(pic); } catch (e) { d.close(); return kit.oops(e); }
      if (!P) return;                                      // closed meanwhile
      if (!n) { d.close(); return kit.say(T("There are no more pictures for this choice.", "Für diese Auswahl gibt es keine weiteren Bilder.")); }
      pic = n.pic; quick.box = n.box; quick.perf = n.perf; chosenPerf = null; finding++; points = []; found = looking = dirty = false;
      start();
    }
    async function take() { if (waiting || looking || saving) return; if (found) merge("more"); if (dirty && await save()) onward(); }

    // ---- picture
    function fit() {
      if (!P) return;
      var b = eye.parentNode, q = window.devicePixelRatio || 1;
      eye.width = Math.round(b.clientWidth * q); eye.height = Math.round(b.clientHeight * q);
      V.k = Math.min(eye.width / P.width, eye.height / P.height) * 0.96;
      V.x = (eye.width - P.width * V.k) / 2; V.y = (eye.height - P.height * V.k) / 2;
      draw();
    }
    var due = false;
    function draw() { if (!due) { due = true; requestAnimationFrame(paint); } }
    function paint() {
      due = false;
      if (!P || !eye.isConnected) return;
      var c = eye.getContext("2d"), q = ctx(Q);
      c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, eye.width, eye.height); c.setTransform(V.k, 0, 0, V.k, V.x, V.y);
      q.globalCompositeOperation = "source-over"; q.clearRect(0, 0, Q.width, Q.height);
      if (ground === "dim") {
        c.drawImage(P, 0, 0);
        q.fillStyle = "rgba(6, 10, 16, 0.74)"; q.fillRect(0, 0, Q.width, Q.height);
        q.globalCompositeOperation = "destination-out"; q.drawImage(M, 0, 0);
      } else {
        c.fillStyle = ground; c.fillRect(0, 0, P.width, P.height);
        q.drawImage(P, 0, 0); q.globalCompositeOperation = "destination-in"; q.drawImage(M, 0, 0);
      }
      c.drawImage(Q, 0, 0);
      if (found) { q.globalCompositeOperation = "source-over"; q.clearRect(0, 0, Q.width, Q.height); q.fillStyle = "rgba(72, 175, 240, 0.55)"; q.fillRect(0, 0, Q.width, Q.height); q.globalCompositeOperation = "destination-in"; q.drawImage(F2, 0, 0); c.drawImage(Q, 0, 0); }
      var px = (window.devicePixelRatio || 1) / V.k;
      points.forEach(function (p) { c.beginPath(); c.arc(p[0] * P.width, p[1] * P.height, 6 * px, 0, 7); c.fillStyle = p[2] ? "#15b371" : "#ff5f5f"; c.fill(); c.lineWidth = 2 * px; c.strokeStyle = "#fff"; c.stroke(); });
      if (at && mode !== "find") { c.beginPath(); c.arc(at[0], at[1], radius(), 0, 7); c.lineWidth = 1.5 * px; c.strokeStyle = mode === "add" ? "#7dffbf" : "#ff9d9d"; c.stroke(); }
    }
    function radius() { return r * Math.max(M.width, M.height); }
    function spot(e) { var b = eye.getBoundingClientRect(), q = eye.width / b.width; return [((e.clientX - b.left) * q - V.x) / V.k, ((e.clientY - b.top) * q - V.y) / V.k]; }
    function snap() { var c = canvasOf(M.width, M.height); ctx(c).drawImage(M, 0, 0); past.push(c); if (past.length > 12) past.shift(); if (!dirty) { dirty = true; } side(); }
    function stamp(x, y) {
      var g = ctx(M), q = radius(), f = g.createRadialGradient(x, y, 0.72 * q, x, y, q);
      f.addColorStop(0, "rgba(255,255,255,1)"); f.addColorStop(1, "rgba(255,255,255,0)");
      g.globalCompositeOperation = mode === "add" ? "source-over" : "destination-out"; g.fillStyle = f;
      g.beginPath(); g.arc(x, y, q, 0, 7); g.fill(); g.globalCompositeOperation = "source-over";
    }
    function zoom(k, cx, cy) { k = clamp(k, 0.1 / V.k, 16 / V.k); V.x = cx - (cx - V.x) * k; V.y = cy - (cy - V.y) * k; V.k *= k; draw(); }

    eye.addEventListener("contextmenu", function (e) { e.preventDefault(); });
    eye.addEventListener("wheel", function (e) { e.preventDefault(); var b = eye.getBoundingClientRect(), q = eye.width / b.width; zoom(Math.exp(-e.deltaY * 0.0015), (e.clientX - b.left) * q, (e.clientY - b.top) * q); }, { passive: false });
    eye.addEventListener("pointerdown", function (e) {
      if (!P || waiting || saving) return;
      eye.setPointerCapture(e.pointerId); held[e.pointerId] = [e.clientX, e.clientY]; e.preventDefault();
      if (Object.keys(held).length === 2) { if (hold && hold.paint) undo(); hold = { two: true }; return; }              // two fingers: move and zoom
      if (e.button === 1 || space || e.button === 2 && mode !== "find") { hold = { move: true }; return; }
      var p = spot(e);
      if (mode === "find") { hold = null; if (p[0] >= 0 && p[1] >= 0 && p[0] < P.width && p[1] < P.height) { points.push([p[0] / P.width, p[1] / P.height, e.button === 2 || e.altKey ? 0 : 1]); find(); } return; }
      snap(); hold = { paint: p }; stamp(p[0], p[1]); draw();
    });
    eye.addEventListener("pointermove", function (e) {
      var old = held[e.pointerId], q = eye.width / eye.getBoundingClientRect().width;
      at = spot(e);
      if (hold && hold.two && old) {
        var ids = Object.keys(held), o = held[ids[0] === String(e.pointerId) ? ids[1] : ids[0]], b = eye.getBoundingClientRect();
        var a0 = Math.hypot(old[0] - o[0], old[1] - o[1]), a1 = Math.hypot(e.clientX - o[0], e.clientY - o[1]);
        V.x += (e.clientX - old[0]) / 2 * q; V.y += (e.clientY - old[1]) / 2 * q;
        if (a0 > 20) zoom(a1 / a0, ((e.clientX + o[0]) / 2 - b.left) * q, ((e.clientY + o[1]) / 2 - b.top) * q);
      } else if (hold && hold.move && old) { V.x += (e.clientX - old[0]) * q; V.y += (e.clientY - old[1]) * q; }
      else if (hold && hold.paint) {
        var p = hold.paint, n = Math.max(1, Math.ceil(Math.hypot(at[0] - p[0], at[1] - p[1]) / (radius() / 4)));
        for (var i = 1; i <= n; i++) stamp(p[0] + (at[0] - p[0]) * i / n, p[1] + (at[1] - p[1]) * i / n);
        hold.paint = at;
      }
      if (old) held[e.pointerId] = [e.clientX, e.clientY];
      draw();
    });
    function lift(e) { delete held[e.pointerId]; if (!Object.keys(held).length) hold = null; draw(); }
    eye.addEventListener("pointerup", lift); eye.addEventListener("pointercancel", lift); eye.addEventListener("pointerleave", function () { at = null; draw(); });
    function undo() { var c = past.pop(); if (!c) return; var g = ctx(M); g.clearRect(0, 0, M.width, M.height); g.drawImage(c, 0, 0); side(); draw(); }

    // ---- what belongs to some clicks
    async function find() {
      var my = ++finding;
      looking = points.length > 0 || !!(quick && quick.box && !dirty);
      if (!looking) found = false;
      side(); draw();
      if (!looking) return;
      try {
        var b = await createImageBitmap((await kit.api("click", { pic: pic, points: points, box: quick && quick.box || undefined }, true)).blob);
        if (my !== finding || !P) return;
        alpha(b, F2); found = true;
      } catch (e) { if (my !== finding) return; points.pop(); kit.oops(e); }
      looking = false; side(); draw();
    }
    function merge(how) {
      var g = ctx(M);
      if (how !== "new") snap();
      if (how === "new") { who = null; past = []; }
      if (how === "new" || how === "only") g.clearRect(0, 0, M.width, M.height);
      g.globalCompositeOperation = how === "less" ? "destination-out" : "source-over"; g.drawImage(F2, 0, 0); g.globalCompositeOperation = "source-over";
      dirty = true; points = []; found = false; side(); draw();
    }

    // ---- saving
    async function save() {
      if (saving) return false;
      saving = true; hold = null; side();                  // a stroke ends here: the rest of it would be lost
      try {
        var r1 = await kit.api("cut_save", { pic: pic, who: who, mask: M.toDataURL("image/png"), perf: person(), part: who === null || who > ALL ? part() : undefined });
        chosenPart = null;
        cuts = r1.cuts; who = r1.who; dirty = false; past = [];
        if (!quick) { kit.say(T("Saved.", "Gespeichert.")); told(); }
        return true;
      } catch (e) { kit.oops(e); return false; } finally { saving = false; side(); }
    }
    var chosenPerf = null, chosenPart = null;
    function person() { if (chosenPerf !== null) return chosenPerf; var c = cuts.find(function (x) { return x.who === who; }); return c ? c.perf : quick && quick.perf || (about && about.perfs.length === 1 ? about.perfs[0].id : 0); }
    function part() { if (quick) return quick.part; if (chosenPart !== null) return chosenPart; var c = cuts.find(function (x) { return x.who === who; }); return c && c.part || ""; }
    function told() { if (saved) saved(); if (grid) grid.again(); }
    async function change(what, extra) { try { cuts = (await kit.api("cut_change", Object.assign({ pic: pic, who: who, "do": what }, extra))).cuts; told(); return true; } catch (e) { kit.oops(e); return false; } }

    function side() {
      var c = cuts.find(function (x) { return x.who === who; });
      kit.clear(tools);
      if (quick) return kit.add(tools, [h("div", { class: "cwg-row" }, h("h3", { class: "grow" }, T("Collect: ", "Sammeln: ") + kit.name("part", quick.part)), h("button", { class: "cwg-b", title: "Esc", onclick: leave }, "✕")), h("p", { class: "cwg-dim" }, T("So far: ", "Bisher: ") + num(quick.n) + (about && about.perfs.length ? " · " + about.perfs.map(function (p) { return p.name; }).join(", ") : "")),
        waiting ? h("p", { class: "cwg-dim" }, T("The next picture …", "Das nächste Bild …")) : [h("p", null, looking ? T("Looking for the outline …", "Sucht den Umriss …") : found ? T("The blue area is the suggestion. Is it right?", "Die blaue Fläche ist der Vorschlag. Stimmt sie?") : dirty ? T("Correct it with the brush, or save it.", "Bessere mit dem Pinsel nach oder speichere.") : T("Click on it in the picture.", "Klicke es im Bild an.")),
          h("p", { class: "cwg-dim cwg-tip" }, T("Click: this belongs to it. Right click (or Alt): this does not. Wheel: zoom.", "Klick: Das gehört dazu. Rechtsklick (oder Alt): Das nicht. Mausrad: Zoom.")),
          kit.chips([["find", [T("By clicks", "Per Klick"), h("kbd", null, "3")]], ["add", [T("Add", "Dazu"), h("kbd", null, "1")]], ["cut", [T("Take away", "Weg"), h("kbd", null, "2")]]], [mode], function (v) { brush(v[0]); }, { one: true, must: true, cls: "seg" }), mode !== "find" && kit.slider(T("Brush", "Pinsel"), r, 0.003, 0.12, 0.001, function (v) { r = v; draw(); }, { show: function (v) { return Math.round(1000 * v) / 10 + " %"; } }),
          points.length > 0 && h("button", { class: "cwg-b link", onclick: function () { points.pop(); find(); } }, T("Last click back", "Letzten Klick zurück")), past.length > 0 && h("button", { class: "cwg-b link", onclick: undo }, T("Undo", "Rückgängig"))],
        h("div", { class: "cwg-row last" }, h("button", { class: "cwg-b main", disabled: waiting || looking || saving || !found && !dirty, onclick: take }, T("Save, next", "Speichern, weiter"), h("kbd", null, "Enter")), h("button", { class: "cwg-b", disabled: waiting || saving, onclick: onward }, T("Skip", "Überspringen"), h("kbd", null, "S")))]);
      kit.add(tools, [h("div", { class: "cwg-row" }, h("h3", { class: "grow" }, c ? T("Correct the cutout", "Freisteller korrigieren") : T("New cutout", "Neuer Freisteller")), h("button", { class: "cwg-b", title: "Esc", onclick: leave }, "✕")),
        waiting && h("p", { class: "cwg-dim" }, T("Looking for people, 2 to 3 seconds …", "Sucht Personen, 2 bis 3 Sekunden …")),
        h("div", { class: "cwg-whos" }, cuts.map(function (x) { return h("button", { type: "button", class: x.who === who ? "on" : "", title: x.who === ALL ? T("Everybody together", "Alle zusammen") : "", onclick: function () { other(x.who); } }, sticker(x, 120)); }), h("button", { type: "button", class: who === null ? "on" : "", title: T("New cutout", "Neuer Freisteller"), onclick: function () { other(null); } }, "+")),
        kit.chips([["add", [T("Add", "Dazu"), h("kbd", null, "1")]], ["cut", [T("Take away", "Weg"), h("kbd", null, "2")]], ["find", [T("By clicks", "Per Klick"), h("kbd", null, "3")]]], [mode], function (v) { mode = v[0]; side(); draw(); }, { one: true, must: true, cls: "seg" }),
        mode !== "find" ? [kit.slider(T("Brush", "Pinsel"), r, 0.003, 0.12, 0.001, function (v) { r = v; draw(); }, { show: function (v) { return Math.round(1000 * v) / 10 + " %"; } }), h("p", { class: "cwg-dim cwg-tip" }, T("Wheel: zoom. Right button or space: move the picture.", "Mausrad: Zoom. Rechte Taste oder Leertaste: Bild verschieben."))]
          : [h("p", { class: "cwg-dim cwg-tip" }, T("Click what belongs to it, for example an arm or a shoe. Right click (or Alt): what does not.", "Klicke auf das, was dazugehört, zum Beispiel einen Arm oder Schuh. Rechtsklick (oder Alt): was nicht dazugehört.")),
            points.length > 0 && h("div", { class: "cwg-row" }, h("button", { class: "cwg-b on", disabled: !found || looking, onclick: function () { merge("more"); } }, T("Add to the cutout", "Zum Freisteller dazu")), h("button", { class: "cwg-b", disabled: !found || looking, onclick: function () { merge("less"); } }, T("Take away from it", "Davon wegnehmen")),
              h("button", { class: "cwg-b", disabled: !found || looking, onclick: function () { merge("new"); } }, T("New cutout of it", "Neuer Freisteller daraus")), h("button", { class: "cwg-b link", onclick: function () { points.pop(); find(); } }, T("Last click back", "Letzten Klick zurück")))],
        kit.field(T("Show on", "Zeigen auf"), kit.chips([["dim", T("picture", "Bild")], ["#1fae54", T("green", "Grün")], ["#ffffff", T("white", "Weiß")], ["#000000", T("black", "Schwarz")]], [ground], function (v) { ground = v[0]; draw(); }, { one: true, must: true, cls: "tight" })),
        about && about.perfs.length > 0 && kit.field(T("Who is it?", "Wer ist es?"), kit.select(String(person()), [["0", T("not known", "nicht bekannt")]].concat(about.perfs.map(function (p) { return [String(p.id), p.name]; })), function (v) { chosenPerf = +v; if (c && !dirty) change("who", { perf: +v }).then(function () { chosenPerf = null; side(); }); })),
        (who === null || who > ALL) && kit.field(T("What does it show?", "Was zeigt er?"), partSelect(part(), function (v) { chosenPart = v; if (c && !dirty) change("part", { part: v }).then(function () { chosenPart = null; kit.tick(); side(); }); else side(); }, true)),
        h("div", { class: "cwg-row" }, h("button", { class: "cwg-b", disabled: !past.length, onclick: undo }, T("Undo", "Rückgängig")),
          c && c.own && c.who < 100 && h("button", { class: "cwg-b", onclick: async function () { if (await change("back")) load(who).catch(kit.oops); } }, T("Back to the automatic one", "Zurück zum automatischen")),
          c && h("button", { class: "cwg-b danger", onclick: async function () { if (await change("hide")) load(cuts.length ? cuts[0].who : null).catch(kit.oops); } }, c.who < 100 ? T("Not good, never offer it", "Taugt nichts, nie anbieten") : T("Delete", "Löschen")),
          !cuts.some(function (x) { return x.own; }) && h("button", { class: "cwg-b link", onclick: async function () { try { cuts = (await kit.api("cuts", { pic: pic, again: true })).cuts; told(); load(cuts.length ? cuts[0].who : null).catch(kit.oops); } catch (e) { kit.oops(e); } } }, T("Look for people again", "Personen neu suchen"))),
        h("div", { class: "cwg-row last" }, h("button", { class: "cwg-b main", disabled: saving || !dirty && !use, onclick: async function () { if (dirty && !await save()) return; if (use) { var n = cuts.find(function (x) { return x.who === who; }); if (!n) return; d.close(); use(n); } } }, use ? T("Use it", "Verwenden") : T("Save", "Speichern"), h("kbd", null, "Ctrl+S")),
          !use && c && !dirty && kit.parts.editor.isOpen() && h("button", { class: "cwg-b", onclick: function () { d.close(); kit.parts.editor.add(c, about); } }, T("Into the open design", "Ins offene Design")))]);
    }
    function leave() { if (!dirty) return d.close(); kit.ask(T("Leave without saving?", "Ohne Speichern schließen?"), null, T("Discard", "Verwerfen"), d.close, true); }
    /* From clicks to the brush: what was found until now is what the brush works on. */
    function brush(m) { if (quick && m !== "find") { if (found) merge("more"); finding++; looking = false; points = []; } mode = m; side(); draw(); }
    function release(e) { if (e.key === " ") space = false; }
    function key(k, e) {
      if (k === "escape") { leave(); return true; }
      if (quick && k === "enter") take(); else if (quick && k === "s" && !e.ctrlKey && !e.metaKey) onward();
      else if ((e.ctrlKey || e.metaKey) && k === "s") { if (dirty && !quick) save(); } else if ((e.ctrlKey || e.metaKey) && k === "z") { if (!saving) undo(); } else if (e.ctrlKey || e.metaKey) return false;
      else if (k === " ") space = true; else if (k === "1" || k === "2" || k === "3") brush(["add", "cut", "find"][+k - 1]);
      else if (k === "+" || k === "-") { r = clamp(r * (k === "+" ? 1.25 : 0.8), 0.003, 0.12); side(); draw(); } else return false;
      return true;
    }
    window.addEventListener("resize", fit); window.addEventListener("keyup", release);
    side(); start();
  }

  // ------------------------------------------------------------ one part from many pictures
  function collect() {
    var q = { part: kit.store("collect") || "face", row: { perfs: F.perfs.slice() } }, field = h("div"), d;
    function draw() { kit.add(kit.clear(field), partSelect(q.part, function (v) { q.part = v; draw(); })); }
    async function begin() {
      var queue = [], seen = [], n = 0;
      kit.store("collect", q.part);
      async function next(was) {
        if (was) seen.push(was);
        if (!queue.length) { var r = await kit.api("collect", { part: q.part, q: kit.parts.create.plain(q.row), skip: seen }); queue = r.pics; n = o.n = r.n; } else if (was) kit.api("state").then(function (s) { S.st = s; o.n = (s.exact || {})[o.part] || n; }).catch(function () { /* only the number is old */ });
        return queue.shift() || null;
      }
      var o = { part: q.part.toLowerCase(), n: 0, next: next };
      try { var first = await next(); } catch (e) { return kit.oops(e); }
      if (!first) return kit.say(T("No picture fits.", "Kein Bild passt."), { bad: true });
      d.close();
      o.box = first.box; o.perf = first.perf;
      correct(first.pic, null, null, null, o);
    }
    draw();
    d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("Collect exact parts", "Genaue Teile sammeln")), h("p", null, T("CWG goes through pictures, suggests an outline of the part and you say yes or correct it with a click. Later designs can use exactly these parts.", "CWG geht Bilder durch und schlägt einen Umriss des Teils vor. Du nimmst ihn an oder besserst mit einem Klick nach. Designs können dann genau diese Teile verwenden.")),
      kit.field(T("Which part?", "Welcher Teil?"), field), kit.field(T("From which pictures?", "Aus welchen Bildern?"), kit.parts.create.rowEditor(q.row, function () { /* only used when it begins */ })),
      h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", onclick: begin }, T("Begin", "Anfangen")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
  }

  // ------------------------------------------------------------ the tab
  function tile(c, names) {
    var text = [names[c.perf], c.part && kit.name("part", c.part)].filter(Boolean).join(" · ");
    return h("button", { type: "button", class: "cwg-thumb", title: text, onclick: function () { correct(c.pic, c.who); } }, sticker(c, 320, text), h("span", { class: "nm" }, text), c.own && h("small", { title: T("made or corrected by hand", "von Hand gemacht oder korrigiert") }, "✎"));
  }
  function ahead() {
    var n = S.st.settings.night, people = [];
    function put(p) { kit.set({ night: Object.assign({}, S.st.settings.night, p) }).then(draw); }
    function hours(v, k) { return kit.select(String(v), Array.from({ length: 24 }, function (_, i) { return [String(i), i + ":00"]; }), function (x) { var p = {}; p[k] = +x; put(p); }); }
    var who = h("div"), sum = h("p", { class: "cwg-dim" });
    async function count() { try { var r = await kit.api("todo", {}); sum.textContent = r.people && !r.n ? T("All pictures of " + num(r.people) + " performers are done.", "Alle Bilder von " + num(r.people) + " Darstellern sind fertig.") : r.people ? T(num(r.n) + " pictures of " + num(r.people) + " performers have no cutout yet, about " + kit.dur(r.seconds) + ".", num(r.n) + " Bilder von " + num(r.people) + " Darstellern haben noch keinen Freisteller, etwa " + kit.dur(r.seconds) + ".") : T("Choose performers, or take your favorites.", "Wähle Darsteller oder nimm deine Favoriten."); } catch (e) { sum.textContent = ""; } }
    async function draw() {
      n = S.st.settings.night;
      if (n.perfs.length) try { people = (await kit.api("people", { ids: n.perfs })).people; } catch (e) { /* only the names are missing */ }
      people = people.filter(function (p) { return n.perfs.indexOf(p.id) >= 0; });
      kit.clear(who);
      kit.add(who, [kit.whoField(people, function (l) { people = l; put({ perfs: l.map(function (p) { return p.id; }) }); }), h("div", { class: "cwg-row" }, kit.check(T("all favorites", "alle Favoriten"), n.fav, function (v) { put({ fav: v }); }),
        kit.check(T("every night from", "jede Nacht von"), n.on, function (v) { put({ on: v }); }), hours(n.from, "from"), T("to", "bis"), hours(n.to, "to"))]);
      count();
    }
    job = h("div", { class: "cwg-row" });
    var box = h("details", { class: "cwg-card", open: kit.store("ahead") !== false, ontoggle: function () { kit.store("ahead", box.open); } }, h("summary", null, h("b", null, T("Make cutouts ahead of time", "Freisteller im Voraus machen"))),
      h("p", { class: "cwg-dim" }, T("Suggestions come fast when cutouts are ready. Otherwise one takes ", "Vorschläge kommen schnell, wenn Freisteller fertig sind. Sonst dauert einer ") + (S.st.cuts.speed ? S.st.cuts.speed.toFixed(1) + " s" : T("some seconds", "einige Sekunden")) + "."), who, sum, job);
    draw(); drawJob();
    return box;
  }
  function drawJob() {
    if (!job) return;
    var st = S.st, n = st.night;
    kit.clear(job);
    kit.add(job, st.working ? [h("button", { class: "cwg-b", onclick: function () { kit.api("ahead", { go: false }).then(kit.tick).catch(kit.oops); } }, T("Stop", "Anhalten")), h("span", null, T(num(n.done) + " done, " + num(n.left) + " left", num(n.done) + " fertig, noch " + num(n.left)))]
      : [h("button", { class: "cwg-b on", disabled: !st.models, onclick: function () { kit.api("ahead", { go: true }).then(kit.tick).catch(kit.oops); } }, T("Start now", "Jetzt starten")), !st.models && h("span", { class: "cwg-warn" }, T("The models are missing: run setup.sh again.", "Die Modelle fehlen: setup.sh nochmal ausführen.")),
        n.why && h("span", { class: "cwg-dim" }, n.why === "full" ? T("Stopped: the room for cutouts is full (Settings).", "Angehalten: Der Platz für Freisteller ist voll (Einstellungen).") : n.why === "time" ? T("The night was over.", "Die Nacht war vorbei.") : n.why)]);
  }
  function page(box) {
    line = h("span", { class: "cwg-dim" });
    grid = endless(function (skip) {
      return kit.api("browse", { perfs: F.perfs.map(function (p) { return p.id; }), parts: F.parts, own: F.own, full: F.full, rough: F.rough, n: 60, skip: skip }).then(function (r) { r.cuts.forEach(function (c) { c.names = r.names; }); return { n: r.n, step: 60, list: r.cuts }; });
    }, function (c) { return tile(c, c.names); }, T("No cutouts yet.", "Noch keine Freisteller."), "cut");
    grid.onfound = function (n) { line.textContent = kit.many(n, T("cutout", "Freisteller"), T("cutouts", "Freisteller")) + ", " + kit.bytes(S.st.cuts.bytes); };
    var bar = h("div", { class: "cwg-bar" });
    function filter() {
      kit.clear(bar);
      kit.add(bar, [kit.whoField(F.perfs, function (l) { F.perfs = l; filter(); grid.again(); }), exact(F.parts, function (l) { F.parts = l; grid.again(); }), kit.check(T("made or corrected by hand", "von Hand gemacht oder korrigiert"), F.own, function (v) { F.own = v; grid.again(); }), kit.check(T("nothing cut off", "nichts abgeschnitten"), F.full, function (v) { F.full = v; grid.again(); }), rough(F, grid), line]);
    }
    filter();
    kit.add(box, [ahead(), bar, grid]);
  }
  function foot(bar) { kit.add(bar, [h("button", { class: "cwg-b main", onclick: function () { choosePicture(function (a) { correct(a.id, null); }, F.perfs); } }, T("Cut out a picture …", "Bild freistellen …")), h("button", { class: "cwg-b", onclick: collect }, T("Collect exact parts …", "Genaue Teile sammeln …"))]); }

  return { page: page, foot: foot, tick: drawJob, hide: function () { job = line = grid = null; }, choosePicture: choosePicture, chooseCut: chooseCut, correct: correct, endless: endless };
};
