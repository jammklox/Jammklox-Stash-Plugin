/* Tag Review - a video player with a timeline that has a lane for every tag.
 *
 * TagReviewPlayer(kit, x, opt) -> { el, key, seek, time, draw, destroy, ... }
 *   x: the scene { id, row, dur, w, h }     opt.lanes() -> [{ id, name, p, segs: [{ s, e, p, best, on, old }], curve, no }], shared with the caller
 *   opt.onchange(): something was ticked or moved     opt.onselect(seg, lane)     opt.lanemenu(lane): extra buttons for a lane
 * Segments: on = ticked, old = a marker that Stash has already (cannot be changed here), e = null: a point without an end. */
window.TagReviewPlayer = function (kit, x, opt) {
  "use strict";
  var h = kit.h, T = kit.T, lanes = opt.lanes, dur = Math.max(0.1, x.dur), times = opt.times;
  var o = Object.assign({ volume: 1, muted: false, speed: 1, loop: false }, kit.store("player") || {});
  var sel = null, view = [0, dur], cues = null, sources = null, live = null, off = 0, fps = 25, tour = null, marking = null, raf = 0, dead = false, wait = null, tried = false;

  function keep(k, v) { o[k] = v; kit.store("player", o); }
  function clock(t, fine) {
    t = Math.max(0, t || 0);
    var hh = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, s = fine ? (t % 60).toFixed(1) : String(Math.floor(t % 60));
    return (hh ? hh + ":" + ("0" + m).slice(-2) : m) + ":" + (parseFloat(s) < 10 ? "0" : "") + s;
  }

  // ------------------------------------------------------------ the video
  var v = h("video", { playsinline: true, preload: "auto", poster: "/scene/" + x.id + "/screenshot", src: "/scene/" + x.id + "/stream", tabindex: "-1" });
  v.volume = o.volume; v.muted = o.muted; v.playbackRate = o.speed;
  function time() { return off + (v.currentTime || 0); }
  function playing() { return !v.paused && !v.ended; }
  /* Transcoded streams cannot be seeked: they start anew at the wanted moment. */
  function open(url, t, play) {
    live = url; off = url ? t : 0;
    v.src = url ? url + (url.indexOf("?") < 0 ? "?" : "&") + "start=" + t.toFixed(2) : "/scene/" + x.id + "/stream";
    v.playbackRate = o.speed;
    if (!url) v.addEventListener("loadedmetadata", function () { v.currentTime = t; }, { once: true });
    if (play) v.play().catch(function () { /* the browser wants a click first */ });
  }
  function seek(t, soft) {
    t = Math.min(dur - 0.05, Math.max(0, t));
    if (!live) { v.currentTime = t; paint(t); return; }
    clearTimeout(wait); wait = null;
    var ahead = t - off, ok = false;
    for (var i = 0; i < v.buffered.length; i++) ok = ok || v.buffered.start(i) <= ahead && ahead <= v.buffered.end(i);
    paint(t);
    if (ok) v.currentTime = ahead;
    else wait = setTimeout(function () { wait = null; open(live, t, playing()); }, soft ? 350 : 60);
  }
  v.addEventListener("error", function () {
    if (dead || !v.src) return;
    if (!live && !tried) { tried = true; note(T("Stash converts this video while it plays.", "Stash wandelt dieses Video beim Abspielen um.")); open("/scene/" + x.id + "/stream.mp4", time(), playing()); drawBar(); }
    else note(T("This video cannot be played.", "Dieses Video lässt sich nicht abspielen."), true);
  });
  ["play", "pause", "ended", "ratechange"].forEach(function (n) { v.addEventListener(n, function () { drawBar(); if (n === "play") run(); }); });
  v.addEventListener("volumechange", function () { if (loud) kit.add(kit.clear(loud), sound()); });       // the slider stays: somebody is moving it
  ["timeupdate", "seeked", "loadedmetadata"].forEach(function (n) { v.addEventListener(n, function () { paint(); }); });
  v.addEventListener("waiting", function () { screen.classList.add("wait"); });
  ["playing", "seeked", "canplay"].forEach(function (n) { v.addEventListener(n, function () { screen.classList.remove("wait"); }); });
  function toggle() { if (playing()) { tour = null; v.pause(); } else v.play().catch(function () { /* no sound without a click */ }); }
  function step(n) { v.pause(); seek(time() + n / fps); }
  /* What can be chosen as quality: not the original if the browser cannot play it, but always what is playing now. */
  function choices() {
    var l = (sources || []).filter(function (q) { return q[0] || !tried; });
    return live && !l.some(function (q) { return q[0] === live; }) ? [[live, T("Converted", "Umgewandelt")]].concat(l) : l;
  }
  function run() {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(function () {
      if (dead) return;
      var t = time(), s = sel && sel.seg;
      if (wait) { /* a converted video is about to start at another moment */ }
      else if (tour) { if (t >= tour.end || t < tour.seg.s - 1) next(); }
      else if (o.loop && s && s.e !== null && t >= s.e) seek(s.s);
      if (!wait) paint();
      if (playing()) run();
    });
  }

  // ------------------------------------------------------------ picture area
  var msg = h("div", { class: "tgr-pmsg" }), screen = h("div", { class: "tgr-screen" }, v, h("div", { class: "tgr-spin" }), msg);
  v.addEventListener("click", function () { toggle(); });
  v.addEventListener("dblclick", full);
  function note(text, stay) { msg.textContent = text; msg.classList.add("on"); clearTimeout(note.t); if (!stay) note.t = setTimeout(function () { msg.classList.remove("on"); }, 1400); }

  // ------------------------------------------------------------ timeline
  var ruler = h("div", { class: "tgr-ruler" }), rows = h("div", { class: "tgr-lanes" }), head = h("div", { class: "tgr-playhead" }), tip = h("div", { class: "tgr-ptip" }), pan = h("div", { class: "tgr-pan" }, h("i"));
  var tl = h("div", { class: "tgr-tl" }, h("div", { class: "tgr-lane top" }, h("div", { class: "tgr-lname" }), h("div", { class: "tgr-track" }, ruler)), rows, h("div", { class: "tgr-lane bottom" }, h("div", { class: "tgr-lname" }), h("div", { class: "tgr-track" }, pan)), head, tip);
  function at(t) { return 100 * (t - view[0]) / (view[1] - view[0]); }
  function box() { return ruler.getBoundingClientRect(); }
  function when(e) { var b = box(); return view[0] + (e.clientX - b.left) / Math.max(1, b.width) * (view[1] - view[0]); }
  function look(a, b) {                                                 // zoom and pan
    var w = Math.min(dur, Math.max(2, b - a));
    a = Math.min(dur - w, Math.max(0, a));
    view = [a, a + w];
    draw();
  }
  function zoomBy(k, c) { c = c === undefined ? time() : c; look(c - (c - view[0]) * k, c + (view[1] - c) * k); }
  function drawRuler() {
    kit.clear(ruler);
    var w = view[1] - view[0], room = Math.max(3, box().width / 90), gap = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600].find(function (g) { return w / g <= room; }) || 7200;
    for (var t = Math.ceil(view[0] / gap) * gap; t <= view[1]; t += gap) ruler.appendChild(h("span", { class: at(t) > 96 ? "end" : null, style: "left:" + at(t) + "%" }, clock(t, gap < 1)));
    pan.style.display = w < dur * 0.999 ? "" : "none";
    pan.firstChild.style.left = 100 * view[0] / dur + "%"; pan.firstChild.style.width = 100 * w / dur + "%";
  }
  function curve(l) {                                                   // how sure the AI is at every moment it looked at
    if (!l.curve || !times || times.length < 3 || l.curve.length !== times.length) return null;
    var pts = l.curve.map(function (p, i) { return (1000 * (times[i] - view[0]) / (view[1] - view[0])).toFixed(1) + "," + (100 - p); });
    var ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), poly = document.createElementNS(ns, "polygon");
    svg.setAttribute("viewBox", "0 0 1000 100"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("aria-hidden", "true");
    poly.setAttribute("points", pts[0].split(",")[0] + ",100 " + pts.join(" ") + " " + pts[pts.length - 1].split(",")[0] + ",100");
    svg.appendChild(poly);
    return svg;
  }
  function draw() {
    if (dead) return;
    tl.style.setProperty("--name", Math.min(27, 7.8 + 0.5 * Math.max.apply(null, lanes().map(function (l) { return l.name.length; }).concat(8))).toFixed(1) + "rem");      // whole names
    drawRuler();
    kit.clear(rows);
    lanes().forEach(function (l) {
      var mine = l.segs.filter(function (s) { return !s.old; }), on = mine.filter(function (s) { return s.on; }).length;
      var name = h("div", { class: "tgr-lname" }, h("input", { type: "checkbox", checked: on > 0 && !l.no, disabled: !mine.length || l.no, "aria-label": l.name, onchange: function (e) { mine.forEach(function (s) { s.on = e.target.checked; }); changed(); } }),
        h("button", { class: "nm", title: l.name, onclick: function (e) { e.currentTarget.blur(); select(l, mine[0] || l.segs[0] || null, true); } }, l.name), l.p !== undefined && h("small", { text: kit.pc(l.p) + " %" }), opt.lanemenu && opt.lanemenu(l));
      if (on && on < mine.length) name.querySelector("input").indeterminate = true;
      var track = h("div", { class: "tgr-track", onpointerdown: function (e) { drag(e, l); } }, curve(l));
      l.segs.forEach(function (s) {
        var e = s.e === null ? s.s : s.e;
        if (e < view[0] || s.s > view[1]) return;
        var el = h("div", { class: "tgr-part" + (s.old ? " old" : s.on ? " on" : "") + (s.e === null ? " point" : "") + (sel && sel.seg === s ? " sel" : ""), style: "left:" + at(s.s) + "%;width:" + Math.max(0, at(e) - at(s.s)) + "%",
          title: s.old ? T("already in Stash", "schon in Stash") : null }, !s.old && [h("i", { class: "a" }), h("i", { class: "b" })]);
        el._seg = s;
        track.appendChild(el);
      });
      rows.appendChild(h("div", { class: "tgr-lane" + (l.no ? " no" : "") + (sel && sel.lane === l ? " cur" : "") }, name, track));
    });
    paint();
  }
  function paint(t) {
    if (dead) return;
    t = Math.min(dur, t === undefined ? time() : t);                     // some files are a little longer than they say
    if (playing() && (t > view[1] || t < view[0]) && view[1] - view[0] < dur * 0.999) return look(t - (view[1] - view[0]) * 0.1, t - (view[1] - view[0]) * 0.1 + view[1] - view[0]);
    var b = box(), z = tl.getBoundingClientRect(), p = at(t);
    head.style.display = p < 0 || p > 100 ? "none" : "";
    head.style.transform = "translateX(" + (b.left - z.left + b.width * p / 100) + "px)";
    if (now) now.textContent = clock(t, true);
    if (opt.ontime) opt.ontime(t);
  }
  function changed() { draw(); drawBar(); if (opt.onchange) opt.onchange(); }
  function select(l, s, go) {
    sel = l ? { lane: l, seg: s } : null;
    if (s && go) seek(s.s);
    draw(); drawBar();
    if (opt.onselect) opt.onselect(s, l);
  }
  /* A drag on the edge of a segment moves that edge, on an empty place it makes a new one; a click selects or jumps.
   * The lanes are drawn anew all the time, so the whole timeline follows the mouse, not the lane. */
  function drag(e, l) {
    if (e.button) return;
    var hit = e.target.closest(".tgr-part"), s = hit && hit._seg, edge = e.target.tagName === "I" ? e.target.className : null, x0 = e.clientX, moved = false, from = when(e), fresh = null;
    e.preventDefault();
    if (s && !edge) { select(l, s, true); return; }
    if (s && edge) { sel = { lane: l, seg: s }; v.pause(); }
    tl.setPointerCapture(e.pointerId);
    function move(m) {
      if (!moved && Math.abs(m.clientX - x0) < 4) return;
      moved = true;
      var t = Math.min(dur, Math.max(0, when(m)));
      if (!s && !l.no) { s = fresh = { s: from, e: from, on: true, own: true }; l.segs.push(s); sel = { lane: l, seg: s }; v.pause(); }
      if (!s) return;
      if (fresh) { s.s = Math.min(from, t); s.e = Math.max(from, t); }
      else if (edge === "a") s.s = Math.min(t, (s.e === null ? dur : s.e) - 0.2); else s.e = Math.max(t, s.s + 0.2);
      s.on = true; seek(t, true); draw();
      if (opt.onselect) opt.onselect(s, l);
    }
    function up() {
      tl.removeEventListener("pointermove", move); tl.removeEventListener("pointerup", up); tl.removeEventListener("pointercancel", up);
      if (fresh && fresh.e - fresh.s < 0.3) l.segs.splice(l.segs.indexOf(fresh), 1);
      if (moved) changed(); else if (!s) seek(from);
    }
    tl.addEventListener("pointermove", move); tl.addEventListener("pointerup", up); tl.addEventListener("pointercancel", up);
  }
  ruler.parentNode.addEventListener("pointerdown", function (e) {        // scrub
    if (e.button) return;
    var el = ruler.parentNode;
    e.preventDefault(); el.setPointerCapture(e.pointerId); tour = null; seek(when(e));
    function move(m) { seek(when(m), true); }
    function up() { el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up); el.removeEventListener("pointercancel", up); }
    el.addEventListener("pointermove", move); el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
  });
  pan.addEventListener("pointerdown", function (e) {
    var x0 = e.clientX, a = view[0], w = view[1] - view[0], k = dur / Math.max(1, pan.getBoundingClientRect().width);
    e.preventDefault(); pan.setPointerCapture(e.pointerId);
    if (e.target === pan) { a = (e.clientX - pan.getBoundingClientRect().left) * k - w / 2; look(a, a + w); a = view[0]; }
    function move(m) { look(a + (m.clientX - x0) * k, a + (m.clientX - x0) * k + w); }
    function up() { pan.removeEventListener("pointermove", move); pan.removeEventListener("pointerup", up); }
    pan.addEventListener("pointermove", move); pan.addEventListener("pointerup", up);
  });
  tl.addEventListener("wheel", function (e) {
    if (e.ctrlKey || e.altKey) { zoomBy(e.deltaY > 0 ? 1.25 : 0.8, when(e)); e.preventDefault(); }
    else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) { var d = (e.deltaX || e.deltaY) / 600 * (view[1] - view[0]); look(view[0] + d, view[1] + d); e.preventDefault(); }
  }, { passive: false });

  /* Stash's small preview pictures under the mouse. */
  tl.addEventListener("pointermove", function (e) {
    var t = when(e), b = box(), z = tl.getBoundingClientRect();
    if (t < view[0] || t > view[1] || e.clientX < b.left) { tip.style.display = "none"; return; }
    var c = cues && cues.find(function (q) { return t >= q.s && t < q.e; });
    kit.clear(tip);
    if (c) tip.appendChild(h("i", { style: "width:" + c.w + "px;height:" + c.h + "px;background:url('" + c.url + "') -" + c.x + "px -" + c.y + "px" }));
    tip.appendChild(h("span", null, clock(t, true)));
    tip.style.display = "block";
    var half = (c ? c.w : 60) / 2 + 4;
    tip.style.left = Math.min(z.width - half, Math.max(half, e.clientX - z.left)) + "px";
  });
  tl.addEventListener("pointerleave", function () { tip.style.display = "none"; });
  async function thumbs() {
    if (kit.censored()) return;                                          // these pictures would bypass Beta Safe
    try {
      var r = await fetch("/scene/" + x.id + "/vtt/thumbs", { credentials: "same-origin" });
      if (!r.ok) return;
      var out = [], from = null, secs = function (q) { return q.split(":").reduce(function (a, b) { return 60 * a + parseFloat(b.replace(",", ".")); }, 0); };
      (await r.text()).split(/\r?\n/).forEach(function (line) {
        var m = line.match(/([\d:.,]+)\s+-->\s+([\d:.,]+)/), p = line.match(/^([^#]*)#xywh=(\d+),(\d+),(\d+),(\d+)/i);
        if (m) from = m; else if (p && from) out.push({ s: secs(from[1]), e: secs(from[2]), url: "/scene/" + x.id + "/vtt/sprite", x: +p[2], y: +p[3], w: +p[4], h: +p[5] });
      });
      if (out.length) { cues = out; new Image().src = out[0].url; }
    } catch (e) { /* without them it is only the time */ }
  }
  async function streams() {
    try {
      var r = await (await fetch("/graphql", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: "query($i: ID!) { findScene(id: $i) { files { frame_rate } sceneStreams { url mime_type label } } }", variables: { i: String(x.id) } }) })).json();
      var s = r.data.findScene;
      fps = (s.files[0] || {}).frame_rate || 25;
      sources = [["", T("Original", "Original")]].concat(s.sceneStreams.filter(function (q) { return /stream\.(mp4|webm)/.test(q.url) && !/hls|mpegurl|dash/i.test(q.mime_type || ""); }).map(function (q) { var u = new URL(q.url, location.href); return [u.pathname + u.search, q.label]; }));
      drawBar();
    } catch (e) { /* only the original then */ }
  }

  // ------------------------------------------------------------ controls
  var now = null, loud = null, bar = h("div", { class: "tgr-ctl" });
  function sound() { return v.muted || !v.volume ? kit.icon("VolumeXmark", "🔇") : kit.icon("VolumeHigh", "🔊"); }
  function btn(sign, title, fn, on) { return h("button", { class: "tgr-b" + (on ? " on" : ""), title: title, "aria-label": title, onclick: function (e) { fn(); e.currentTarget.blur(); } }, sign); }
  function drawBar() {
    if (dead) return;
    var s = sel && sel.seg;
    now = h("b", { class: "tgr-now" }, clock(time(), true));
    kit.add(kit.clear(bar), [
      btn(playing() ? kit.icon("Pause", "❚❚") : kit.icon("Play", "▶"), T("Play / pause (Space)", "Abspielen / Pause (Leertaste)"), toggle), btn("−10", T("10 seconds back (J)", "10 Sekunden zurück (J)"), function () { seek(time() - 10); }), btn("+10", T("10 seconds on (L)", "10 Sekunden vor (L)"), function () { seek(time() + 10); }),
      btn(kit.icon("BackwardStep", "‹|"), T("One frame back (,)", "Ein Bild zurück (,)"), function () { step(-1); }), btn(kit.icon("ForwardStep", "|›"), T("One frame on (.)", "Ein Bild vor (.)"), function () { step(1); }), h("span", { class: "tgr-clock" }, now, " / ", clock(dur)),
      btn(T("Tour", "Rundgang"), T("Show the ticked parts one after another, a few seconds each (P)", "Die angehakten Stellen nacheinander zeigen, je ein paar Sekunden (P)"), startTour, !!tour), btn(kit.icon("Repeat", "⟳"), T("Repeat the chosen part (R)", "Gewählte Stelle wiederholen (R)"), loop, o.loop),
      s && !s.old && [btn(T("[ start", "[ Anfang"), T("It starts here ([)", "Sie beginnt hier ([)"), function () { edge("s"); }), btn(T("end ]", "Ende ]"), T("It ends here (])", "Sie endet hier (])"), function () { edge("e"); })],
      h("span", { class: "grow" }),
      btn(kit.icon("MagnifyingGlassMinus", "−"), T("Zoom the timeline out (−)", "Zeitleiste verkleinern (−)"), function () { zoomBy(1.6); }), btn(kit.icon("MagnifyingGlassPlus", "+"), T("Zoom the timeline in (+)", "Zeitleiste vergrößern (+)"), function () { zoomBy(0.625); }),
      kit.select(String(o.speed), [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4].map(function (q) { return [String(q), String(q).replace(".", kit.T(".", ",")) + "×"]; }), function (q) { keep("speed", +q); v.playbackRate = +q; }, { title: T("Speed", "Tempo") }),
      choices().length > 1 && kit.select(live || "", choices(), function (q) { open(q || null, time(), playing()); }, { title: T("Quality", "Qualität") }),
      loud = btn(sound(), T("Sound (Shift+M)", "Ton (Umschalt+M)"), mute), h("input", { type: "range", class: "tgr-vol", min: 0, max: 1, step: 0.05, value: v.muted ? 0 : v.volume, "aria-label": T("Volume", "Lautstärke"), oninput: function (e) { v.muted = false; v.volume = +e.target.value; keep("volume", v.volume); keep("muted", false); } }),
      document.pictureInPictureEnabled && btn(kit.icon("Clone", "⧉"), T("Small window", "Kleines Fenster"), function () { (document.pictureInPictureElement ? document.exitPictureInPicture() : v.requestPictureInPicture()).catch(function () { /* not now */ }); }),
      btn(kit.icon("Expand", "⛶"), T("Full screen (F)", "Vollbild (F)"), full)]);
  }
  function mute() { v.muted = !v.muted; if (!v.muted && !v.volume) v.volume = 1; keep("muted", v.muted); drawBar(); }
  function loop() { keep("loop", !o.loop); note(o.loop ? T("Repeats the chosen part", "Wiederholt die gewählte Stelle") : T("No repeat", "Keine Wiederholung")); drawBar(); }
  function full() { if (document.fullscreenElement) document.exitFullscreen(); else if (el.requestFullscreen) el.requestFullscreen().catch(function () { /* not allowed */ }); }
  function edge(k) {
    var s = sel && sel.seg, t = time();
    if (!s || s.old) return;
    if (k === "s") s.s = Math.min(t, s.e === null ? t : s.e - 0.2); else s.e = Math.max(t, s.s + 0.2);
    s.on = true; changed(); if (opt.onselect) opt.onselect(s, sel.lane);
  }
  function list() { return lanes().reduce(function (a, l) { return a.concat(l.no ? [] : l.segs.filter(function (s) { return !s.old; }).map(function (s) { return { lane: l, seg: s }; })); }, []).sort(function (a, b) { return a.seg.s - b.seg.s; }); }
  function jump(d) {
    var l = list(), i = l.findIndex(function (q) { return sel && q.seg === sel.seg; });
    if (!l.length) return;
    i = i < 0 ? (d > 0 ? 0 : l.length - 1) : (i + d + l.length) % l.length;
    select(l[i].lane, l[i].seg, true);
  }
  function startTour() {
    if (tour) { tour = null; v.pause(); return drawBar(); }
    var l = list().filter(function (q) { return q.seg.on; });
    if (!l.length) return note(T("Nothing is ticked.", "Nichts ist angehakt."));
    tour = { list: l, i: -1, seg: l[0].seg, end: 0 }; next();
    v.play().catch(function () { tour = null; });
  }
  function next() {
    if (++tour.i >= tour.list.length) { tour = null; v.pause(); drawBar(); return; }
    var q = tour.list[tour.i], e = q.seg.e === null ? q.seg.s + 4 : q.seg.e;
    tour.seg = q.seg; tour.end = Math.min(e, q.seg.s + 5);
    note((tour.i + 1) + " / " + tour.list.length + "  " + q.lane.name);
    select(q.lane, q.seg, true);
  }
  /* M: a marker of your own for the chosen lane. The first press is the start, the second one the end. */
  function mark() {
    if (!sel || sel.lane.no) return note(T("Choose a tag first.", "Wähle erst einen Tag."));
    var t = time();
    if (marking && marking.lane === sel.lane) { marking.seg.e = Math.max(t, marking.seg.s + 0.2); marking = null; note(T("End", "Ende")); }
    else { marking = { lane: sel.lane, seg: { s: t, e: null, on: true, own: true } }; sel.lane.segs.push(marking.seg); sel = { lane: sel.lane, seg: marking.seg }; note(T("Start. Press M again at the end.", "Anfang. Am Ende nochmal M drücken.")); }
    changed(); if (opt.onselect) opt.onselect(sel.seg, sel.lane);
  }
  function key(k, e) {
    if (k === " " || k === "k") toggle(); else if (k === "j") seek(time() - 10); else if (k === "l") seek(time() + 10);
    else if (k === "arrowleft") seek(time() - (e.shiftKey ? 1 : 5)); else if (k === "arrowright") seek(time() + (e.shiftKey ? 1 : 5));
    else if (k === "," ) step(-1); else if (k === ".") step(1); else if (k === "arrowup") jump(-1); else if (k === "arrowdown") jump(1);
    else if (k === "[" || k === "ü") edge("s"); else if (k === "]" || k === "+" && e.code === "BracketRight") edge("e");
    else if (k === "x") { if (!sel || !sel.seg || sel.seg.old) return false; sel.seg.on = !sel.seg.on; changed(); }
    else if (k === "p") startTour(); else if (k === "r") loop(); else if (k === "f") full(); else if (k === "m" && e.shiftKey) mute(); else if (k === "m") mark();
    else if (k === "+" || k === "=") zoomBy(0.625); else if (k === "-") zoomBy(1.6); else if (/^[0-9]$/.test(k)) seek(dur * k / 10);
    else return false;
    return true;
  }

  var el = h("div", { class: "tgr-player" }, screen, bar, tl);
  setTimeout(function () { drawBar(); draw(); thumbs(); streams(); }, 0);
  var watch = window.ResizeObserver && new ResizeObserver(kit.debounce(function () { draw(); }, 60));
  if (watch) watch.observe(tl);
  return {
    el: el, video: v, time: time, seek: seek, key: key, draw: draw, select: select, clock: clock, chosen: function () { return sel; }, note: note,
    renew: function (t) { times = t; if (sel) { sel = null; tour = null; } draw(); drawBar(); },        // other lanes, the picture stays
    destroy: function () {
      dead = true; tour = null; cancelAnimationFrame(raf); clearTimeout(wait); if (watch) watch.disconnect();
      if (document.fullscreenElement === el) document.exitFullscreen();
      v.pause(); v.removeAttribute("src"); v.load();                      // ends the transfer
    }
  };
};
