/* CWG - things that move: a design with depth, a set or story on the whole screen, and the films made of them. No tab of its own: the
 * others open these windows. */
window.CwgParts = window.CwgParts || {};
window.CwgParts.play = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, clamp = kit.clamp;
  var Q = Object.assign({ way: "drift", k: 0.6, seconds: 12, short: 1080 }, kit.store("move") || {});

  function shorts(w, t) { var m = Math.min(w, t), l = [720, 1080, 1440, 2160].filter(function (s) { return s < m; }); return l.concat(m <= 2160 ? [m] : []).map(function (s) { var k = s / m; return [String(s), Math.round(w * k / 2) * 2 + " × " + Math.round(t * k / 2) * 2]; }); }
  /* The film is made in the background; the gallery shows how far it is. */
  async function film(q) {
    try {
      var j = await kit.api("film_make", q);
      kit.say(T("The film is being made. The gallery shows how far it is.", "Der Film wird gemacht. Die Galerie zeigt, wie weit er ist."), { act: [T("Show", "Zeigen"), function () { S.dialogs.slice().forEach(function (d) { d.close(); }); kit.parts.gallery.films(); kit.go("gallery"); }] });
      kit.tick();
      kit.wait(j).then(function () { kit.say(T("The film is ready.", "Der Film ist fertig."), { act: [T("Show", "Zeigen"), function () { S.dialogs.slice().forEach(function (d) { d.close(); }); kit.parts.gallery.films(); kit.go("gallery"); }] }); kit.tick(); }).catch(function (e) { if (e.code !== "stopped") kit.oops(e); });
      return true;
    } catch (e) { kit.oops(e); return false; }
  }

  // ------------------------------------------------------------ one design with depth
  /* x: {i} or {d, recipe}, title. The preview moves the real planes, the film and the HTML file do the same. */
  function move(x) {
    var P = null, box = h("div", { class: "cwg-planes" }), stage = h("div", { class: "pic" }, h("p", { class: "cwg-dim" }, T("Taking it apart into planes …", "Wird in Ebenen zerlegt …"))), side = h("div", { class: "cwg-masktools" }), live = true, d, began = performance.now(), which = x.recipe ? { recipe: x.recipe } : { i: x.i };
    async function load() {
      try {
        P = await kit.api("motion", Object.assign({ w: Math.min(1600, Math.round(Math.max(innerWidth, innerHeight) * Math.min(2, window.devicePixelRatio || 1))) }, which));
        if (!live) return;
        await Promise.all(P.planes.map(function (p, n) {
          p.el = h("img", { alt: "", draggable: "false", style: "left:" + 100 * p.x + "%;top:" + 100 * p.y + "%;width:" + 100 * p.w + "%;height:" + 100 * p.h + "%;transform-origin:" + 100 * (0.5 - p.x) / p.w + "% " + 100 * (0.5 - p.y) / p.h + "%" });
          return new Promise(function (ok, no) { p.el.onload = ok; p.el.onerror = function () { no(new Error(T("The preview could not be loaded.", "Die Vorschau konnte nicht geladen werden."))); }; p.el.src = kit.url("plane", { key: P.key, n: n }); });
        }));
        if (!live) return;
        kit.add(box, P.planes.map(function (p) { return p.el; }));
        kit.clear(stage).appendChild(box);
        fit(); requestAnimationFrame(draw); tools();
      } catch (e) { if (live) { d.close(); kit.oops(e); } }
    }
    function fit() { if (!P) return; var k = Math.min((stage.clientWidth - 24) / P.w, (stage.clientHeight - 24) / P.h); box.style.width = P.w * k + "px"; box.style.height = P.h * k + "px"; }
    function draw(now) {                                   // the same movement as frames() in motion.py
      if (!live) return;
      var a = 2 * Math.PI * (now - began) / 1000 / Q.seconds, m = Math.min(box.clientWidth, box.clientHeight), near = 0.5 - 0.5 * Math.cos(a), r = P.reach * Q.k;
      var mx = Q.way === "push" ? 0 : 0.5 * Math.sin(a), my = Q.way === "drift" ? 0.11 * Math.sin(2 * a + 0.6) + 0.15 * Math.cos(a) : 0;
      P.planes.forEach(function (p) {
        if (p.deep === null) return;
        var c = p.deep - 0.5, grow = P.grow[Q.way] * r * near * (0.5 + 1.3 * p.deep);
        p.el.style.transform = "translate(" + -r * c * mx * m + "px," + -r * c * my * m + "px) scale(" + (1 + (p.still ? 0.35 * grow : 1.15 * r + grow)) + ")";
      });
      requestAnimationFrame(draw);
    }
    function keep() { kit.store("move", Q); }
    function tools() {
      var list = shorts(P.w > P.h ? 9999 * P.w / P.h : 9999, P.w > P.h ? 9999 : 9999 * P.h / P.w), real = x.recipe ? [x.recipe.w, x.recipe.h] : x.size;
      if (real) list = shorts(real[0], real[1]);
      if (!list.some(function (s) { return +s[0] === Q.short; })) Q.short = +list[list.length - 1][0];
      kit.clear(side);
      kit.add(side, [h("div", { class: "cwg-row" }, h("h3", { class: "grow" }, T("Animate", "Animieren")), h("button", { class: "cwg-b", title: "Esc", onclick: function () { d.close(); } }, "✕")),
        kit.field(T("Movement", "Bewegung"), kit.chips(kit.named("way", S.lists.ways), [Q.way], function (v) { Q.way = v[0]; keep(); }, { one: true, must: true, cls: "tight" })),
        kit.slider(T("How much", "Wie stark"), Q.k, 0.1, 1.5, 0.05, function (v) { Q.k = v; }, { show: kit.pct, done: keep }), kit.slider(T("One round takes", "Eine Runde dauert"), Q.seconds, 4, 30, 1, function (v) { Q.seconds = v; }, { show: function (v) { return v + " s"; }, done: keep }),
        h("p", { class: "cwg-dim cwg-tip" }, P.planes.length > 1 ? T(P.planes.length + " planes at different depths. The end runs into the beginning without a jump.", P.planes.length + " Ebenen in verschiedener Tiefe. Das Ende geht ohne Sprung in den Anfang über.") : T("This design has only one plane, so only the picture itself moves. Designs with cutouts have more depth.", "Dieses Design hat nur eine Ebene, deshalb bewegt sich nur das Bild selbst. Designs mit Freistellern haben mehr Tiefe.")),
        h("h4", null, T("As a film (MP4)", "Als Film (MP4)")), h("p", { class: "cwg-dim cwg-tip" }, T("For Lively Wallpaper or Wallpaper Engine on a PC, and for video wallpapers on a phone.", "Für Lively Wallpaper oder Wallpaper Engine am PC und für Video-Hintergründe am Handy.")),
        h("div", { class: "cwg-row" }, kit.select(String(Q.short), list, function (v) { Q.short = +v; keep(); }), h("button", { class: "cwg-b main", onclick: function () { film(Object.assign({ way: Q.way, k: Q.k, seconds: Q.seconds, short: Q.short, title: x.title || "" }, which)); } }, T("Make the film", "Film machen"))),
        h("h4", null, T("As a web page (HTML)", "Als Webseite (HTML)")), h("p", { class: "cwg-dim cwg-tip" }, T("One file that needs nothing else and follows the mouse. Lively Wallpaper and Wallpaper Engine can show it.", "Eine Datei, die nichts weiter braucht und der Maus folgt. Lively Wallpaper und Wallpaper Engine können sie zeigen.")),
        h("button", { class: "cwg-b", onclick: function () { kit.download(kit.url("page", { i: x.i, d: x.i ? null : x.d, way: Q.way, k: Q.k, seconds: Q.seconds })); } }, T("Download", "Herunterladen"))]);
    }
    window.addEventListener("resize", fit);
    d = kit.dialog(h("div", { class: "cwg-maskbox" }, stage, side), { cls: "full", onclose: function () { live = false; window.removeEventListener("resize", fit); } });
    if (x.i) kit.api("open", { i: x.i }).then(function (r) { x.size = [r.recipe.w, r.recipe.h]; load(); }).catch(function (e) { d.close(); kit.oops(e); }); else load();
  }

  // ------------------------------------------------------------ one after the other, on the whole screen
  /* g: {title, play: {speed, fade, move, loop, shuffle}, designs: [{id, seconds, w, h, v}]} */
  function show(g) {
    var P = Object.assign({ speed: 1, fade: "fade", move: true, loop: true, shuffle: false }, g.play), list = g.designs.slice(), at = -1, on = true, t = 0, last = 0, now = null, ready = false, touched = 0, from = null, d, live = true, lock = null;
    var stage = h("div", { class: "cwg-slides" }), line = h("i"), count = h("span", { class: "cwg-dim" }), start = h("button", { class: "cwg-b", onclick: pause }), box = h("div", { class: "cwg-player" }, stage, h("div", { class: "cwg-line" }, line), h("div", { class: "cwg-foot" }, start,
      h("button", { class: "cwg-b", title: "→", onclick: function () { go(1); } }, "›"), h("button", { class: "cwg-b", title: "←", onclick: function () { go(-1); } }, "‹"), kit.slider(T("Speed", "Tempo"), P.speed, 0.4, 3, 0.1, function (v) { P.speed = v; }, { show: function (v) { return v.toFixed(1) + " ×"; } }),
      h("span", { class: "far cwg-row" }, h("button", { class: "cwg-b", title: "Esc", onclick: function () { d.close(); } }, "✕"), h("button", { class: "cwg-b", title: T("Full screen", "Ganzer Bildschirm") + " (F)", onclick: full }, kit.icon("Expand", "⛶")), h("b", null, g.title || ""), count)));
    if (P.shuffle) for (var i = list.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), x = list[i]; list[i] = list[j]; list[j] = x; }
    var note = document.querySelector(".cwg-toast");
    if (note) note.remove();
    function src(s) { return kit.url("design", { i: s.id, v: s.v, w: [1280, 1920, 2600].find(function (v) { return v >= Math.max(innerWidth, innerHeight) * (window.devicePixelRatio || 1) * 0.9; }) || 2600 }); }
    function pause() { on = !on; kit.clear(start); kit.add(start, [kit.icon(on ? "Pause" : "Play", on ? "❚❚" : "▶"), h("kbd", null, T("Space", "Leertaste"))]); box.classList.toggle("still", !on); }
    function go(n) {
      var i = at + n;
      if (i >= list.length) { if (!P.loop) { if (on) pause(); return; } i = 0; }
      if (i < 0) i = list.length - 1;
      var s = list[i], a = src(s), img = new Image(), old = now;
      at = i; t = 0; ready = false; stage.classList.add("wait"); count.textContent = (i + 1) + " / " + list.length;
      img.onerror = function () { if (!live || at !== i) return; list.splice(i, 1); at = i - 1; if (list.length) go(1); else { d.close(); kit.say(T("There is nothing to show.", "Es gibt nichts zu zeigen."), { bad: true }); } };        // not allowed any more, for example
      img.onload = function () {
        if (!live || at !== i) return;
        now = h("div", { class: "in-" + (old ? P.fade : "fade") + (n < 0 ? " back" : "") }, h("span", { style: "background-image:url(\"" + a + "\")" }), img);
        img.alt = ""; img.draggable = false;
        if (P.move) { img.classList.add(i % 2 ? "zoom-out" : "zoom-in"); img.style.animationDuration = s.seconds / P.speed + 1 + "s"; }
        stage.appendChild(now); ready = true; stage.classList.remove("wait");
        if (old) setTimeout(function () { old.remove(); }, P.fade === "cut" ? 30 : 900);
        if (list.length > 1) new Image().src = src(list[(i + 1) % list.length]);
      };
      img.src = a;
    }
    function tick(ms) {
      if (!live) return;
      var dt = Math.min(0.5, (ms - last) / 1000);
      last = ms;
      if (on && ready) { t += dt * P.speed; var s = list[at].seconds; line.style.width = Math.min(100, 100 * t / s) + "%"; if (t >= s) go(1); }
      box.classList.toggle("calm", on && ms - touched > 2600);
      requestAnimationFrame(tick);
    }
    function full() { if (document.fullscreenElement) document.exitFullscreen(); else if (d.el.requestFullscreen) d.el.requestFullscreen().catch(function () { /* not allowed here */ }); }
    function wake() { touched = performance.now(); }
    stage.addEventListener("pointerdown", function (e) { from = e.clientX; });
    stage.addEventListener("pointerup", function (e) { if (from === null) return; var dx = e.clientX - from; from = null; if (Math.abs(dx) > 50) go(dx < 0 ? 1 : -1); else if (e.pointerType === "mouse") pause(); else touched = performance.now() - touched < 2600 ? -9999 : performance.now(); });
    box.addEventListener("pointermove", function (e) { if (e.pointerType === "mouse") wake(); });
    d = kit.dialog(box, { cls: "full", onclose: function () { live = false; if (document.fullscreenElement) document.exitFullscreen(); if (lock) lock.release().catch(function () { /* gone already */ }); }, key: function (k) {
      if (k === " ") pause(); else if (k === "arrowright") go(1); else if (k === "arrowleft") go(-1); else if (k === "f") full(); else return false;
      wake(); return true;
    } });
    if (navigator.wakeLock) navigator.wakeLock.request("screen").then(function (l) { if (live) lock = l; else l.release(); }).catch(function () { /* the screen may go dark then */ });
    on = false; pause(); wake(); go(1); requestAnimationFrame(tick);
  }
  /* A story as an MP4. */
  function record(g) {
    var f = g.designs[0], list = shorts(f.w, f.h), o = { short: +(list.find(function (s) { return +s[0] === 1080; }) || list[list.length - 1])[0] }, secs = g.designs.reduce(function (s, x) { return s + x.seconds; }, 0) / (g.play.speed || 1);
    var d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("As a film", "Als Film")), h("p", null, kit.many(g.designs.length, T("design", "Design"), T("designs", "Designs")) + ", " + kit.dur(secs) + ". " + T("Changes and slow zoom are like when it is played.", "Übergänge und langsamer Zoom sind wie beim Abspielen.")), kit.field(T("Size", "Größe"), kit.select(String(o.short), list, function (v) { o.short = +v; })),
      h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", "data-focus": "1", onclick: async function () { if (await film({ ids: g.designs.map(function (x) { return x.id; }), title: g.title, play: g.play, short: o.short })) { d.close(); kit.parts.gallery.films(); kit.render(); } } }, T("Make the film", "Film machen")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
  }
  /* A finished film. It is fetched as a whole: Stash's page may not play files from another port. */
  async function watch(f) {
    var v = h("video", { controls: true, loop: true, autoplay: true, playsinline: true }), stage = h("div", { class: "pic" }, h("p", { class: "cwg-dim" }, T("Loading …", "Lädt …"))), a = null, live = true;
    var d = kit.dialog(h("div", { class: "cwg-view" }, stage, h("div", { class: "cwg-foot" }, h("button", { class: "cwg-b main", onclick: function () { kit.download(kit.url("film", { i: f.id })); } }, T("Download", "Herunterladen")), h("span", { class: "far cwg-row" }, h("button", { class: "cwg-b", title: "Esc", onclick: function () { d.close(); } }, "✕"), h("span", { class: "cwg-dim" }, (f.title ? f.title + " · " : "") + f.w + " × " + f.h + " · " + kit.dur(f.seconds))))),
      { cls: "full", onclose: function () { live = false; if (a) URL.revokeObjectURL(a); } });
    try { var r = await kit.api("film?show=1&i=" + f.id, undefined, true); if (!live) return; a = URL.createObjectURL(r.blob); v.src = a; kit.clear(stage).appendChild(v); } catch (e) { d.close(); kit.oops(e); }
  }

  return { move: move, show: show, record: record, watch: watch, clamp: clamp };
};
