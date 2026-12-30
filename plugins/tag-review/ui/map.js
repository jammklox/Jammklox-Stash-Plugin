/* Tag Review - Map: every picture and scene has its place, similar ones are neighbours. Draw around an area and tag all of it.
 * One canvas: dots from afar, the pictures themselves (tiles of 8 x 8 from the service) from close up. */
(window.TagReviewParts = window.TagReviewParts || {}).map = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, num = kit.num, S = kit.S;
  var COLORS = [[63, 159, 224], [231, 102, 36], [18, 163, 127]], LOW = [36, 52, 66], HIGH = [134, 208, 255], PLAIN = [124, 139, 152], BACK = [21, 24, 28];
  var NEAR = 28, FAR = 200, DOTS = 5;                                    // pixels per cell: from here on pictures | closest | from here on round dots
  var o = Object.assign({ tags: [], perfs: [], how: "any", kind: "", by: "tagged", tag: null, who: [], names: true }, kit.store("map") || {});
  var m = null, key = "", val = null, info = null, work = null, broken = null, req = 0, painted = 0, asked = 0, timer = null;
  var v = null, W = 0, H = 0, dpr = 1, cv = null, ctx = null, raf = 0, watch = null, off = null, cover = null, strong = [], round = null, glide = null;
  var tiles = new Map(), lasso = false, line = null, sel = null, one = null, take = { tags: [], perf: null }, area = null, side = null, tip = null, legend = null, tools = null, strip = null, only = null, sums = null, seen = new Map(), under = -1, rest = null;

  function rgb(c, a) { return "rgba(" + c.join(",") + "," + (a === undefined ? 1 : a) + ")"; }
  function shade(p) { return LOW.map(function (l, i) { return Math.round(l + (HIGH[i] - l) * p / 100); }); }
  /* Only what stands out has a color: with tags (not without), scenes (not pictures). Orange is what Stash has, blue what the AI thinks. */
  function mark(x) { return o.by === "tagged" ? (x === 110 ? COLORS[0] : PLAIN) : o.by === "kind" ? (x === 111 ? COLORS[0] : PLAIN) : o.by === "tag" ? COLORS[1] : COLORS[x - 110]; }
  function css(x) { return x >= 110 ? rgb(mark(x)) : x >= 2 ? rgb(shade(x - 2)) : rgb(PLAIN); }
  function filtered() { return o.tags.length > 0 || o.perfs.length > 0 || o.kind !== "" || S.filter.length > 0; }
  function keep() { kit.store("map", o); }
  function set(x) { Object.assign(o, x); keep(); kit.draw("map"); paint(); }
  function query() { return { map: key, kind: o.kind === "" ? null : +o.kind, tags: o.tags, perfs: o.perfs.map(function (p) { return p.id; }), how: o.how, filter: kit.keysOf(S.filter) }; }
  function coloring() { return o.by === "tag" ? (o.tag ? { by: "tag", id: o.tag } : {}) : o.by === "perfs" ? { by: "perfs", ids: o.who.map(function (p) { return p.id; }) } : { by: o.by }; }

  // ------------------------------------------------------------ data
  function unpack(b) { var n = new DataView(b).getUint32(0, true); return { head: JSON.parse(new TextDecoder().decode(new Uint8Array(b, 4, n))), at: 4 + n, buf: b }; }
  async function load() {
    var my = ++req;
    clearTimeout(timer);
    try {
      var r = unpack(await kit.api("atlas.map", { map: key }, true)), d = r.head;
      if (my !== req) return;
      if (d.gone) { key = ""; return load(); }
      work = d.work; broken = work && work.error || null;
      if (!d.n) { m = null; v = null; } else {
        var other = !m || m.v !== d.v;
        d.x = new Uint16Array(r.buf, r.at, d.n); d.y = new Uint16Array(r.buf, r.at + 2 * d.n, d.n); d.R = 1;
        for (var i = 0; i < d.n; i++) if (d.y[i] >= d.R) d.R = d.y[i] + 1;
        d.grid = new Int32Array(d.G * d.R).fill(-1); d.full = new Set();
        for (i = 0; i < d.n; i++) { d.grid[d.y[i] * d.G + d.x[i]] = i; d.full.add((d.y[i] >> 3) * 4096 + (d.x[i] >> 3)); }
        m = d;
        if (other) { v = null; val = null; sel = one = line = null; tiles.clear(); seen.clear(); }
        await paint();
      }
      kit.draw("map");
      if (work && !broken) poll();
    } catch (e) { if (my === req) { broken = e.message; kit.draw("map"); kit.oops(e); } }
  }
  function poll() {
    clearTimeout(timer);
    timer = setTimeout(async function () {
      if (S.tab !== "map" || !S.root) return;
      try { var w = (await kit.api("atlas.state", {})).work; if (!w || w.error) return load(); work = w; drawStrip(); } catch (e) { /* asks again */ }
      poll();
    }, 1200);
  }
  async function paint() {
    var my = ++painted;
    if (!m) return;
    try {
      var r = unpack(await kit.api("atlas.paint", Object.assign(query(), { color: coloring() }), true));
      if (my !== painted || !m) return;
      if (r.head.v !== m.v) return load();                               // it was arranged anew meanwhile
      info = r.head; val = new Uint8Array(r.buf, r.at, m.n); seen.clear(); bake(); drawLegend(); drawTools(); draw();
    } catch (e) { kit.oops(e); }
  }
  function sheet(px) { var c = document.createElement("canvas"); c.width = m.G; c.height = m.R; c.getContext("2d").putImageData(px, 0, 0); return c; }
  /* One pixel per cell; the browser enlarges it. A second sheet hides pictures that the filters leave out, and those that have become private. */
  function bake() {
    var gap = false, a = new ImageData(m.G, m.R), b = new ImageData(m.G, m.R), p = new Uint32Array(a.data.buffer), q = new Uint32Array(b.data.buffer), some = filtered(), lut = [], few = [], i, x;
    function pack(c, al) { return ((al << 24) | (c[2] << 16) | (c[1] << 8) | c[0]) >>> 0; }
    for (i = 0; i < 113; i++) lut[i] = !i ? pack([255, 255, 255], 20) : i === 1 ? pack(PLAIN, 255) : i < 110 ? pack(shade(Math.min(100, i - 2)), 255) : pack(mark(i), 255);
    for (i = 0; i < m.n; i++) {
      x = m.y[i] * m.G + m.x[i]; p[x] = lut[val[i]];
      if (!val[i]) { q[x] = pack(BACK, 255); gap = true; } else if (few && (val[i] >= 110 ? mark(val[i]) !== PLAIN : val[i] >= 62 || some)) { few.push(i); if (few.length > 9000) few = null; }
    }
    off = sheet(a); cover = gap ? sheet(b) : null; strong = few || []; sums = null;
    if (!gap) return;
    sums = new Int32Array((m.G + 1) * (m.R + 1));                        // how many shown ones lie above and to the left of a place
    for (var r = 0, w = m.G + 1; r < m.R; r++) for (var c = 0, n = 0; c < m.G; c++) { i = m.grid[r * m.G + c]; if (i >= 0 && val[i]) n++; sums[(r + 1) * w + c + 1] = sums[r * w + c + 1] + n; }
  }
  /* Is something of the area with this name shown? */
  function lives(q) {
    if (!sums) return true;
    var d = Math.max(2, Math.sqrt(q[5]) / 2), a = Math.max(0, Math.floor(q[3] - d)), b = Math.min(m.G, Math.ceil(q[3] + d)), e = Math.max(0, Math.floor(q[4] - d)), f = Math.min(m.R, Math.ceil(q[4] + d)), w = m.G + 1;
    return sums[f * w + b] - sums[f * w + a] - sums[e * w + b] + sums[e * w + a] > 0;
  }

  // ------------------------------------------------------------ drawing
  function draw() { if (!raf) raf = requestAnimationFrame(function () { raf = 0; frame(); }); }
  function whole() { return { x: m.G / 2, y: m.R / 2, z: Math.min(FAR, Math.max(0.05, Math.min(W / (m.G + 3), H / (m.R + 3)))) }; }
  function sx(c) { return W / 2 + (c - v.x) * v.z; }
  function sy(r) { return H / 2 + (r - v.y) * v.z; }
  function part(c) {                                                     // only what is in view, a huge target would be blurry
    var a = Math.max(0, Math.floor(v.x - W / 2 / v.z)), b = Math.max(0, Math.floor(v.y - H / 2 / v.z)), w = Math.min(m.G, Math.ceil(v.x + W / 2 / v.z) + 1) - a, hh = Math.min(m.R, Math.ceil(v.y + H / 2 / v.z) + 1) - b;
    if (w > 0 && hh > 0) ctx.drawImage(c, a, b, w, hh, sx(a), sy(b), w * v.z, hh * v.z);
  }
  function tile(s, x, y) {
    var k = s + "/" + x + "/" + y, t = tiles.get(k);
    if (t) { tiles.delete(k); tiles.set(k, t); return t; }
    t = new Image(); t.onload = function () { t.ok = true; draw(); };
    t.src = kit.base() + "/api/atlas.tile?m=" + encodeURIComponent(key) + "&s=" + s + "&x=" + x + "&y=" + y + "&v=" + encodeURIComponent(m.v);
    tiles.set(k, t);
    if (tiles.size > 260) tiles.delete(tiles.keys().next().value);
    return t;
  }
  function frame() {
    if (!ctx || !m || !off || !W || !H) return;
    if (!v) v = whole();
    var z = v.z, pics = z >= NEAR && !kit.censored(), i, c, r, x;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    ctx.imageSmoothingEnabled = z * dpr < 1.4; ctx.imageSmoothingQuality = "high";
    part(off);
    if (z >= DOTS) {                                                     // squares become round dots
      if (!round) { var u = document.createElement("canvas"); u.width = u.height = 64; var q = u.getContext("2d"); q.beginPath(); q.arc(32, 32, 27, 0, 7); q.fill(); round = ctx.createPattern(u, "repeat"); }
      round.setTransform(new DOMMatrix([z / 64, 0, 0, z / 64, sx(0), sy(0)]));
      ctx.globalCompositeOperation = "destination-in"; ctx.fillStyle = round; ctx.fillRect(0, 0, W, H); ctx.globalCompositeOperation = "source-over";
    } else if (z < 3) strong.forEach(function (k) { var a = sx(m.x[k] + 0.5), b = sy(m.y[k] + 0.5); if (a > -3 && b > -3 && a < W + 3 && b < H + 3) { ctx.fillStyle = css(val[k]); ctx.fillRect(a - 1.6, b - 1.6, 3.2, 3.2); } });
    var c0 = Math.max(0, Math.floor(v.x - W / 2 / z)), c1 = Math.min(m.G - 1, Math.floor(v.x + W / 2 / z)), r0 = Math.max(0, Math.floor(v.y - H / 2 / z)), r1 = Math.min(m.R - 1, Math.floor(v.y + H / 2 / z));
    if (pics) {
      var want = m.sizes.find(function (s) { return s >= z * dpr * 0.8; }) || m.sizes[m.sizes.length - 1], n = m.side;
      ctx.imageSmoothingEnabled = true;
      for (r = r0 >> 3; r <= r1 >> 3; r++) for (c = c0 >> 3; c <= c1 >> 3; c++) {
        if (!m.full.has(r * 4096 + c)) continue;
        var t = tile(want, c, r), alt = t.ok ? t : m.sizes.map(function (s) { return tiles.get(s + "/" + c + "/" + r); }).find(function (y) { return y && y.ok; });
        if (alt) ctx.drawImage(alt, sx(c * n), sy(r * n), n * z, n * z);
      }
      ctx.imageSmoothingEnabled = false;
      if (cover) part(cover);
      ctx.lineWidth = Math.min(4, z / 18); ctx.font = "600 12px sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
      for (r = r0; r <= r1; r++) for (c = c0; c <= c1; c++) {
        i = m.grid[r * m.G + c]; x = i < 0 ? 0 : val[i];
        if (x < 2 || x >= 110 && mark(x) === PLAIN) continue;
        ctx.strokeStyle = css(x); ctx.strokeRect(sx(c) + 1.5, sy(r) + 1.5, z - 3, z - 3);
        if (x < 110 && z >= 84) { ctx.fillStyle = "rgba(0,0,0,.7)"; ctx.fillRect(sx(c) + 3, sy(r) + z - 20, 38, 17); ctx.fillStyle = "#f5f8fa"; ctx.fillText(x - 2 + " %", sx(c) + 7, sy(r) + z - 7); }
      }
    }
    if (o.names) names(pics);
    var p = line || sel && sel.poly;
    if (p) {
      ctx.beginPath(); p.forEach(function (q, k) { ctx[k ? "lineTo" : "moveTo"](sx(q[0]), sy(q[1])); }); if (!line) ctx.closePath();
      ctx.fillStyle = "rgba(255,255,255,.09)"; ctx.fill(); ctx.lineJoin = "round"; ctx.lineWidth = 4; ctx.strokeStyle = "rgba(0,0,0,.65)"; ctx.stroke(); ctx.lineWidth = 2; ctx.strokeStyle = "#fff"; ctx.stroke();
    }
    if (one) { ctx.lineWidth = 3; ctx.strokeStyle = "#fff"; var g = Math.max(z, 9); ctx.strokeRect(sx(one.x + 0.5) - g / 2, sy(one.y + 0.5) - g / 2, g, g); }
  }
  /* The names of areas, the biggest first, as many as fit without touching each other. */
  function names(pics) {
    var far = m.G * v.z / Math.max(W, 1), l = m.labels[Math.min(m.labels.length - 1, far < 1.7 ? 0 : far < 4.5 ? 1 : 2)] || [], used = [];
    ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.lineJoin = "round";
    for (var i = 0; i < l.length && used.length < 90; i++) {
      var q = l[i], x = sx(q[3]), y = sy(q[4]);
      if (x < 0 || y < 0 || x > W || y > H || !lives(q)) continue;
      var size = Math.round(Math.min(21, Math.max(12.5, 7 + 2.6 * Math.log10(q[5] + 1) + Math.min(5, far)))), text = q[0].length > 34 ? q[0].slice(0, 32) + "…" : q[0];
      ctx.font = (q[1] === "perf" ? "italic 600 " : "600 ") + size + "px system-ui, sans-serif";
      var w = ctx.measureText(text).width / 2 + 7, hh = size / 2 + 5;
      if (used.some(function (b) { return Math.abs(b[0] - x) < b[2] + w && Math.abs(b[1] - y) < b[3] + hh; })) continue;
      used.push([x, y, w, hh]);
      if (pics) { ctx.fillStyle = "rgba(0,0,0,.72)"; ctx.fillRect(x - w, y - hh, 2 * w, 2 * hh); }
      else { ctx.lineWidth = 4; ctx.strokeStyle = "rgba(12,15,18,.88)"; ctx.strokeText(text, x, y + 1); }
      ctx.fillStyle = "#fff"; ctx.fillText(text, x, y + 1);
    }
  }

  // ------------------------------------------------------------ moving around
  function limit(q) { var z = Math.min(FAR, Math.max(whole().z * 0.6, q.z)); return { x: Math.min(m.G, Math.max(0, q.x)), y: Math.min(m.R, Math.max(0, q.y)), z: z }; }
  function zoomAt(k, px, py) {
    if (!v) return;
    var z = limit({ x: 0, y: 0, z: v.z * k }).z, cx = v.x + (px - W / 2) / v.z, cy = v.y + (py - H / 2) / v.z;
    v = limit({ x: cx - (px - W / 2) / z, y: cy - (py - H / 2) / z, z: z }); draw();
  }
  function fly(to) {
    var from = v, t0 = performance.now(), my = glide = {};
    (function next(t) {
      if (glide !== my || !ctx) return;
      var k = Math.min(1, (t - t0) / 260), e = 1 - Math.pow(1 - k, 3), z = from.z * Math.pow(to.z / from.z, e), s = to.z === from.z ? e : (1 / from.z - 1 / z) / (1 / from.z - 1 / to.z);
      v = { x: from.x + (to.x - from.x) * s, y: from.y + (to.y - from.y) * s, z: z }; draw();
      if (k < 1) requestAnimationFrame(next);
    })(t0);
  }
  function closer(k, px, py) {
    px = px === undefined ? W / 2 : px; py = py === undefined ? H / 2 : py;
    var z = limit({ x: 0, y: 0, z: v.z * k }).z, cx = v.x + (px - W / 2) / v.z, cy = v.y + (py - H / 2) / v.z;
    fly(limit({ x: cx - (px - W / 2) / z, y: cy - (py - H / 2) / z, z: z }));
  }
  function size() {
    if (!cv) return;
    W = area.clientWidth; H = area.clientHeight; dpr = window.devicePixelRatio || 1;
    cv.width = Math.max(1, Math.round(W * dpr)); cv.height = Math.max(1, Math.round(H * dpr)); round = null; frame();
  }
  function cellAt(px, py) {
    if (!m || !v || !val) return -1;
    var c = Math.floor(v.x + (px - W / 2) / v.z), r = Math.floor(v.y + (py - H / 2) / v.z), best = -1, d = 1e9;
    if (v.z < DOTS) {                                                    // small dots: the closest one within a few pixels
      var n = Math.ceil(5 / v.z);
      for (var a = Math.max(0, r - n); a <= Math.min(m.R - 1, r + n); a++) for (var b = Math.max(0, c - n); b <= Math.min(m.G - 1, c + n); b++) { var i = m.grid[a * m.G + b], e = (a - r) * (a - r) + (b - c) * (b - c); if (i >= 0 && val[i] && e < d) { d = e; best = i; } }
      return best;
    }
    if (c < 0 || r < 0 || c >= m.G || r >= m.R) return -1;
    best = m.grid[r * m.G + c];
    return best >= 0 && val[best] ? best : -1;
  }
  function item(i) {
    if (!seen.has(i)) seen.set(i, kit.api("atlas.item", { map: key, x: m.x[i], y: m.y[i] }).then(function (r) { return r.item; }));
    return seen.get(i);
  }
  function wire() {
    var down = new Map(), start = null, moved = false, gap = 0;
    function pos(e) { var b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }
    cv.addEventListener("wheel", function (e) { var p = pos(e); glide = null; hush(); zoomAt(Math.exp(-Math.max(-120, Math.min(120, e.deltaMode ? e.deltaY * 30 : e.deltaY)) * 0.0024), p[0], p[1]); e.preventDefault(); }, { passive: false });
    cv.addEventListener("pointerdown", function (e) {
      if (e.button || !v) return;
      var p = pos(e);
      cv.setPointerCapture(e.pointerId); down.set(e.pointerId, p); glide = null; moved = false; start = p; hush();
      if (down.size === 1 && (lasso || e.shiftKey)) line = [back(p)];
      else if (down.size === 2) { line = null; gap = apart(); }
    });
    function back(p) { return [v.x + (p[0] - W / 2) / v.z, v.y + (p[1] - H / 2) / v.z]; }
    function apart() { var q = [...down.values()]; return Math.hypot(q[0][0] - q[1][0], q[0][1] - q[1][1]); }
    cv.addEventListener("pointermove", function (e) {
      var p = pos(e), was = down.get(e.pointerId);
      if (!was) { if (e.pointerType === "mouse") hover(p); return; }
      if (Math.hypot(p[0] - start[0], p[1] - start[1]) > 4) moved = true;
      if (line) { var l = line[line.length - 1], q = back(p); if (Math.hypot(q[0] - l[0], q[1] - l[1]) * v.z > 4) { line.push(q); draw(); } return; }
      if (down.size === 1 && moved) v = limit({ x: v.x - (p[0] - was[0]) / v.z, y: v.y - (p[1] - was[1]) / v.z, z: v.z });
      down.set(e.pointerId, p);
      if (down.size === 2) { var g = apart(), y = [...down.values()]; zoomAt(g / Math.max(gap, 1), (y[0][0] + y[1][0]) / 2, (y[0][1] + y[1][1]) / 2); gap = g; }
      draw();
    });
    function up(e) {
      if (!down.delete(e.pointerId)) return;
      if (line) {
        var l = line; line = null;
        if (e.type === "pointerup" && l.length > 5) { lasso = false; drawTools(); pick(l); } else draw();
      } else if (!moved && e.type === "pointerup" && !down.size) { var i = cellAt(...pos(e)); if (i >= 0) show(i); }
    }
    cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up);
    cv.addEventListener("dblclick", function (e) { var p = pos(e); closer(2.2, p[0], p[1]); });
    cv.addEventListener("pointerleave", hush);
  }
  function hush() { clearTimeout(rest); under = -1; if (tip) tip.style.display = "none"; if (cv) cv.style.cursor = lasso ? "crosshair" : ""; }
  function hover(p) {
    if (line) return;
    var i = cellAt(p[0], p[1]);
    if (i === under) return;
    hush(); under = i;
    if (i < 0) return;
    if (!lasso) cv.style.cursor = "pointer";
    rest = setTimeout(async function () {
      try {
        var x = await item(i);
        if (under !== i || !x || !tip) return;
        kit.add(kit.clear(tip), [h("span", { class: "tgr-tpic", style: "aspect-ratio:" + kit.aspect(x) }, kit.still(x)), h("div", null, x.who.length > 0 && h("b", null, x.who.join(", ")), x.tags.length > 0 && h("div", { class: "tgr-dim" }, x.tags.slice(0, 8).join(", ")),
          x.ai.length > 0 && h("div", null, T("AI: ", "KI: "), x.ai.slice(0, 4).map(function (t) { return t.name + " " + t.p + " %"; }).join(", ")))]);
        tip.style.display = "flex";
        var w = tip.offsetWidth, hh = tip.offsetHeight;
        tip.style.left = (p[0] + 18 + w > W ? Math.max(4, p[0] - w - 14) : p[0] + 18) + "px"; tip.style.top = Math.max(4, Math.min(H - hh - 4, p[1] - hh / 3)) + "px";
      } catch (e) { seen.delete(i); }
    }, 130);
  }

  // ------------------------------------------------------------ one picture, or an area
  async function show(i) {
    var my = ++asked;
    try { var x = await item(i); if (my !== asked || !x) return; one = { x: m.x[i], y: m.y[i], item: x }; hush(); drawSide(); draw(); } catch (e) { kit.oops(e); }
  }
  async function pick(poly) {
    var my = ++asked;
    one = null; sel = { poly: poly, d: null }; take = { tags: [], perf: null }; drawSide(); draw();
    try {
      var d = await kit.api("atlas.pick", Object.assign(query(), poly ? { poly: poly.map(function (q) { return [+q[0].toFixed(2), +q[1].toFixed(2)]; }) } : {}));
      if (my !== asked) return;
      if (d.n) sel.d = d; else { sel = null; kit.say(T("There is nothing in this area.", "In diesem Bereich ist nichts.")); }
    } catch (e) { if (my === asked) sel = null; kit.oops(e); }
    drawSide(); draw();
  }
  function nothing() { asked++; sel = one = null; drawSide(); draw(); }
  function drawSide() {
    if (!side) return;
    kit.clear(side); side.parentNode.classList.toggle("open", !!(one || sel));
    if (one) kit.add(side, sideOne(one.item)); else if (sel) kit.add(side, sel.d ? sideArea(sel.d) : h("p", { class: "tgr-dim" }, T("Looking …", "Schaut nach …")));
  }
  function shut(fn) { return h("button", { class: "tgr-b link", title: T("Close (Esc)", "Schließen (Esc)"), "aria-label": T("Close", "Schließen"), onclick: fn }, "✕"); }
  function sideOne(x) {
    function back() { one = null; drawSide(); draw(); }
    return [h("div", { class: "tgr-row2" }, h("b", { class: "grow" }, x.who.join(", ") || (x.kind ? T("Scene", "Szene") : T("Picture", "Bild"))), shut(back)),
      h("button", { class: "tgr-mpic", title: T("Large view", "Große Ansicht"), onclick: function () { kit.zoom(x); } }, kit.still(x)),
      x.tags.length > 0 && h("div", null, h("span", { class: "tgr-lab" }, T("Tags in Stash", "Tags in Stash")), h("div", { class: "tgr-chips" }, x.tags.map(function (t) { return h("span", { class: "tgr-fact" }, t); }))),
      x.ai.length > 0 && h("div", null, h("span", { class: "tgr-lab" }, T("The AI also sees", "Die KI sieht außerdem")), h("div", { class: "tgr-chips" }, x.ai.map(function (t) { return h("span", { class: "tgr-fact" }, t.name, h("small", { text: " " + t.p + " %" })); }))),
      h("div", { class: "tgr-chips" }, h("button", { class: "tgr-b main", onclick: function () { kit.single(x.row); } }, T("Check its tags", "Tags prüfen")), h("a", { class: "tgr-b", href: kit.link(x), target: "_blank", rel: "noopener" }, T("Open in Stash", "In Stash öffnen")))];
  }
  function common(t, on, flip, text, who) {
    return h("button", { class: "tgr-rowm" + (on ? " on" : ""), "aria-pressed": String(on), onclick: flip }, h("span", { class: "nm" + (who ? " tgr-named" : "") }, who && kit.mug(t.id, 48), t.name), h("span", { class: "tgr-meter two", title: text }, h("i", { class: "has", style: "width:" + t.has + "%" }), h("i", { class: "ai", style: "width:" + t.ai + "%" })), h("small", { text: Math.min(100, t.has + t.ai) + " %" }));
  }
  function sideArea(d) {
    var share = function (t) { return T(t.has + " % have it in Stash, " + t.ai + " % surely should", t.has + " % haben ihn in Stash, " + t.ai + " % sollten ihn sicher haben"); };
    var extra = take.tags.filter(function (t) { return !d.tags.some(function (y) { return y.id === t; }); }), n = take.tags.length + (take.perf ? 1 : 0);
    var who = d.people.slice(0, 5).map(function (p) { return { id: p.id, name: p.name, has: Math.round(100 * p.has / d.n), ai: Math.round(100 * Math.max(0, p.n - p.has) / d.n) }; });
    return [h("div", { class: "tgr-row2" }, h("b", { class: "grow" }, num(d.n), " ", T("pictures and scenes", "Bilder und Szenen")), shut(nothing)), d.stacks < d.n && h("span", { class: "tgr-dim" }, T(num(d.stacks) + " without near copies", num(d.stacks) + " ohne Fast-Duplikate")),
      h("div", { class: "tgr-few" }, d.show.map(function (x) { return h("button", { onclick: function () { kit.zoom(x); }, "aria-label": T("Large view", "Große Ansicht") }, kit.still(x)); })),
      h("div", null, h("span", { class: "tgr-lab" }, T("What they have in common. Click what all of them should get.", "Was sie gemeinsam haben. Klicke an, was alle bekommen sollen.")), d.tags.map(function (t) { var on = take.tags.indexOf(t.id) >= 0; return common(t, on, function () { if (on) take.tags.splice(take.tags.indexOf(t.id), 1); else take.tags.push(t.id); drawSide(); }, share(t)); }),
        extra.map(function (t) { return h("button", { class: "tgr-chip", onclick: function () { take.tags.splice(take.tags.indexOf(t), 1); drawSide(); } }, kit.tagName(t), " ✕"); }),
        h("div", { class: "tgr-key2" }, h("span", null, h("i", { class: "has" }), T("in Stash", "in Stash")), h("span", null, h("i", { class: "ai" }), T("only the AI", "nur die KI"))),
        kit.picker(T("+ another tag", "+ anderer Tag"), function (q) { return kit.search(S.st.tags.filter(function (t) { return take.tags.indexOf(t.id) < 0; }), q); }, function (t) { take.tags.push(t.id); drawSide(); })),
      h("div", null, h("span", { class: "tgr-lab" }, T("Performer", "Darsteller")), who.map(function (p) { var on = take.perf && take.perf.id === p.id; return common(p, !!on, function () { take.perf = on ? null : { id: p.id, name: p.name }; drawSide(); }, p.has + " % / " + p.ai + " %", true); }),
        take.perf && !who.some(function (p) { return p.id === take.perf.id; }) ? kit.whoChip(take.perf, function () { take.perf = null; drawSide(); }) : kit.picker(T("another performer", "anderer Darsteller"), kit.people, function (p) { take.perf = { id: p.id, name: p.name }; drawSide(); })),
      h("div", { class: "tgr-mend" }, h("button", { class: "tgr-b main", disabled: !n, onclick: tagAll }, n ? T("Tag all " + num(d.n) + " …", "Alle " + num(d.n) + " taggen …") : T("Choose something above", "Wähle oben etwas aus")), h("button", { class: "tgr-b", title: T("Untick what does not fit, page by page. The AI learns from that.", "Hake Seite für Seite ab, was nicht passt. Daraus lernt die KI."), onclick: through }, T("Look through them in the grid", "Im Raster durchsehen")), kit.undoButton())];
  }
  async function tagAll() {
    var t = { tags: take.tags, perf: take.perf && take.perf.id };
    try {
      await S.queue;
      var e = await kit.api("atlas.tag", t);
      if (!e.count) return kit.say(T("All of them have that already.", "Das haben schon alle."));
      kit.dialog(h("div", { class: "tgr-box" }, h("h3", null, T("Tag the whole area?", "Den ganzen Bereich taggen?")),
        h("p", null, h("b", { text: num(e.count) }), T(" of the " + num(e.of) + " pictures and scenes get ", " der " + num(e.of) + " Bilder und Szenen bekommen "), h("b", { text: e.name }), ".", e.count < e.of && T(" The others have it already.", " Die anderen haben das schon.")),
        h("p", { class: "tgr-dim" }, T("Everything you drew around gets it, also what does not fit. Zoom in or look through them in the grid if you are not sure. The AI does not learn from this. You can undo it as one step.", "Alles im umrandeten Bereich bekommt das, auch was nicht passt. Zoome hinein oder sieh sie im Raster durch, wenn du nicht sicher bist. Die KI lernt daraus nicht. Du kannst es als einen Schritt rückgängig machen.")),
        kit.lasts(e.count), h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", "data-focus": "1", onclick: kit.closeDialog }, T("Cancel", "Abbrechen")), h("button", { class: "tgr-b danger", onclick: function (ev) { ev.target.disabled = true; kit.closeDialog(); kit.startJob("atlas.tag", Object.assign({ go: e.count }, t)); } }, T("Tag " + num(e.count), num(e.count) + " taggen")))));
    } catch (x) { kit.oops(x); }
  }
  /* The grid shows the whole area. When it leaves the filter, the filters and the range from before come back. */
  function through() { if (document.fullscreenElement) document.exitFullscreen(); if (!S.fb.back) S.fb.back = { lo: S.fb.lo, hi: S.fb.hi, filter: S.filter }; kit.review({ tags: take.tags.slice(), perf: take.perf, lo: 0, hi: 100 }); kit.setFilter([{ id: "=map", name: "", mode: "" }], "=map"); }
  async function build(part) {
    try { var r = await kit.api("atlas.build", part ? Object.assign(query(), { part: true }) : {}); key = r.map; work = r.work; broken = null; if (work) { drawStrip(); poll(); } else load(); } catch (e) { kit.oops(e); }
  }

  // ------------------------------------------------------------ page
  function drawStrip() {
    if (!strip) return;
    kit.clear(strip);
    if (broken) return kit.add(strip, h("span", { class: "tgr-warn" }, T("The map could not be made: ", "Die Karte ging nicht: ") + broken));
    if (!work) return;
    kit.add(strip, [h("progress", { max: 1, value: work.part }), h("span", null, T("Arranging the map: ", "Ordnet die Karte an: "), { fingerprints: T("fingerprints", "Fingerabdrücke"), "looking for similar ones": T("looking for similar ones", "sucht ähnliche"), arranging: T("putting similar ones together", "bringt ähnliche zusammen"), "a place for everyone": T("a place for everyone", "ein Platz für jedes") }[work.step] || "…")]);
  }
  function drawTools() {
    if (only) { only.disabled = !info || info.n < 5; only.title = only.disabled ? T("At least 5 have to be shown for that.", "Dafür müssen mindestens 5 gezeigt werden.") : T("Only what is shown gets a map of its own, with more room.", "Nur was gezeigt wird bekommt eine eigene Karte, mit mehr Platz."); }
    if (!tools) return;
    function b(sign, title, fn, on) { return h("button", { class: "tgr-b" + (on ? " on" : ""), title: title, "aria-label": title, "aria-pressed": on === undefined ? null : String(on), onclick: function (e) { fn(); e.currentTarget.blur(); } }, sign); }
    kit.add(kit.clear(tools), [b([kit.icon("DrawPolygon", "◌"), " ", T("Draw around an area", "Bereich umranden")], T("Draw around an area (L), or hold Shift while you draw", "Einen Bereich umranden (L), oder beim Ziehen Umschalt halten"), function () { lasso = !lasso; hush(); drawTools(); }, lasso),
      filtered() && info && info.n > 0 && b(T("Take all " + num(info.n) + " shown", "Alle " + num(info.n) + " gezeigten nehmen"), T("The same as drawing around everything that is shown", "Wie wenn du alles umrandest, was gezeigt wird"), function () { pick(null); }),
      b(kit.icon("Plus", "+"), T("Closer (+)", "Näher (+)"), function () { closer(2); }), b(kit.icon("Minus", "−"), T("Further away (−)", "Weiter weg (−)"), function () { closer(0.5); }), b(kit.icon("House", "⌂"), T("The whole map (0)", "Die ganze Karte (0)"), function () { if (m) fly(whole()); }),
      b(kit.icon("Expand", "⛶"), T("Full screen (F)", "Vollbild (F)"), full)]);
    if (cv) cv.style.cursor = lasso ? "crosshair" : "";
  }
  function full() { var el = area && area.parentNode; if (document.fullscreenElement) document.exitFullscreen(); else if (el && el.requestFullscreen) el.requestFullscreen().catch(function () { /* not allowed */ }); }
  function drawLegend() {
    if (!legend || !info) return;
    var c = info.colors, dot = function (k, text, n) { return h("span", null, h("i", { style: "background:" + rgb(mark(110 + k)) }), text, " ", h("b", { text: num(n) })); };
    kit.add(kit.clear(legend), [h("span", null, h("b", { text: num(info.n) }), info.n < info.all ? T(" of ", " von ") + num(info.all) + " " : " ", T("pictures and scenes", "Bilder und Szenen")),
      o.by === "tagged" && [dot(0, T("with tags", "mit Tags"), c[0]), dot(1, T("without tags", "ohne Tags"), c[1])], o.by === "kind" && [dot(0, T("pictures", "Bilder"), c[0]), dot(1, T("scenes", "Szenen"), c[1])], o.by === "perfs" && o.who.map(function (p, k) { return dot(k, p.name, c[k]); }),
      o.by === "tag" && o.tag && [dot(0, T("in Stash", "in Stash"), c[0]), h("span", null, h("i", { class: "ramp", style: "background:linear-gradient(90deg," + rgb(shade(0)) + "," + rgb(shade(100)) + ")" }), T("AI 0 to 100 %, sure: ", "KI 0 bis 100 %, sicher: "), h("b", { text: num(info.sure) }))],
      h("label", { class: "tgr-check", title: T("Names in italics are performers.", "Kursive Namen sind Darsteller.") }, h("input", { type: "checkbox", checked: o.names, onchange: function (e) { o.names = e.target.checked; keep(); draw(); } }), T("names", "Namen")),
      !key && m.missing > 0 && h("span", { class: "tgr-warn" }, T(num(m.missing) + " new ones are not on the map yet.", num(m.missing) + " neue sind noch nicht auf der Karte.")),
      !work && h("button", { class: "tgr-b link tight", title: T("Everything gets a new place. With a big library this takes some minutes.", "Alles bekommt einen neuen Platz. Bei einer großen Bibliothek dauert das einige Minuten."), onclick: function () { key = ""; build(false); } }, T("arrange everything anew", "alles neu anordnen"))]);
  }
  function chips(list, name, off, cls) { return list.map(function (x) { return cls === "who" ? kit.whoChip(x, function () { off(x); }) : h("button", { class: "tgr-chip " + (cls || ""), title: T("Remove", "Entfernen"), onclick: function () { off(x); } }, name(x), " ✕"); }); }
  function page(box) {
    var ids = function (l) { return l.map(function (p) { return p.id; }); };
    box.appendChild(h("div", { class: "tgr-bar" },
      kit.field(T("Only these tags", "Nur diese Tags"), h("div", { class: "tgr-chips" }, chips(o.tags, kit.tagName, function (t) { set({ tags: o.tags.filter(function (y) { return y !== t; }) }); }), kit.picker(o.tags.length ? T("+ tag", "+ Tag") : T("all", "alle"), function (q) { return kit.search(S.st.tags.filter(function (t) { return o.tags.indexOf(t.id) < 0; }), q); }, function (t) { set(Object.assign({ tags: o.tags.concat([t.id]) }, o.tags.length ? {} : { by: "tag", tag: t.id })); }))),
      kit.field(T("Only these performers", "Nur diese Darsteller"), h("div", { class: "tgr-chips" }, chips(o.perfs, function (p) { return p.name; }, function (p) { set({ perfs: o.perfs.filter(function (y) { return y !== p; }) }); }, "who"), kit.picker(o.perfs.length ? T("+ performer", "+ Darsteller") : T("all", "alle"), kit.people, function (p) { if (ids(o.perfs).indexOf(p.id) < 0) set({ perfs: o.perfs.concat([{ id: p.id, name: p.name }]) }); }))),
      (o.tags.length > 0 || o.perfs.length > 0) && kit.field(T("That means", "Das heißt"), kit.select(o.how, [["any", T("in Stash, or the AI is sure", "in Stash, oder die KI ist sicher")], ["has", T("in Stash", "in Stash")], ["ai", T("only the AI, not in Stash yet", "nur die KI, noch nicht in Stash")], ["no", T("neither of them", "keins von beiden")]], function (x) { set({ how: x }); })),
      kit.field(T("Show", "Zeigen"), kit.select(o.kind, [["", T("pictures + scenes", "Bilder + Szenen")], ["0", T("pictures", "Bilder")], ["1", T("scenes", "Szenen")]], function (x) { set({ kind: x }); })),
      kit.field(T("Only what matches", "Nur was passt zu"), kit.filters()),
      kit.field(T("Colors", "Farben"), h("div", { class: "tgr-chips" }, kit.select(o.by, [["tagged", T("with and without tags", "mit und ohne Tags")], ["tag", T("one tag", "ein Tag")], ["perfs", T("up to three performers", "bis zu drei Darsteller")], ["kind", T("pictures and scenes", "Bilder und Szenen")], ["", T("none", "keine")]], function (x) { set({ by: x }); }),
        o.by === "tag" && [o.tag && h("button", { class: "tgr-chip", onclick: function () { set({ tag: null }); } }, kit.tagName(o.tag), " ✕"), !o.tag && kit.picker(T("which tag?", "welcher Tag?"), function (q) { return kit.search(S.st.tags, q); }, function (t) { set({ tag: t.id }); })],
        o.by === "perfs" && [chips(o.who, function (p) { return p.name; }, function (p) { set({ who: o.who.filter(function (y) { return y !== p; }) }); }, "who"), o.who.length < 3 && kit.picker(T("+ performer", "+ Darsteller"), kit.people, function (p) { if (ids(o.who).indexOf(p.id) < 0) set({ who: o.who.concat([{ id: p.id, name: p.name }]) }); })])),
      only = filtered() ? h("button", { class: "tgr-b self", onclick: function () { build(true); } }, T("Arrange only these", "Nur diese anordnen")) : null,
      key && h("button", { class: "tgr-b self", onclick: function () { key = ""; load(); } }, T("‹ Back to the whole library", "‹ Zurück zur ganzen Bibliothek"))));
    var note = kit.filterNote();
    if (note) box.appendChild(h("div", { class: "tgr-hint" }, note));
    box.appendChild(strip = h("div", { class: "tgr-many" })); drawStrip();
    if (!m) {
      box.appendChild(h("div", { class: "tgr-empty" }, work && !broken ? [h("p", null, T("Every picture gets its place, similar ones next to each other.", "Jedes Bild bekommt seinen Platz, ähnliche nebeneinander.")), h("p", { class: "tgr-dim" }, T("With a big library this takes some minutes, but only the first time. You can use the other tabs meanwhile.", "Bei einer großen Bibliothek dauert das einige Minuten, aber nur beim ersten Mal. Du kannst solange die anderen Tabs benutzen."))]
        : req && !broken ? [h("p", null, T("The map shows everything that has been scanned. Nothing has been scanned yet.", "Die Karte zeigt alles, was gescannt ist. Noch ist nichts gescannt.")), h("button", { class: "tgr-b main", onclick: function () { kit.go("scan"); } }, T("To the scan", "Zum Scan"))] : broken ? h("button", { class: "tgr-b", onclick: load }, T("Try again", "Nochmal versuchen")) : T("Loading …", "Lädt …")));
      return;
    }
    cv = h("canvas", { class: "tgr-canvas", tabindex: "-1", "aria-label": T("Map of the library", "Karte der Bibliothek") }); ctx = cv.getContext("2d");
    area = h("div", { class: "tgr-marea" }, cv, tools = h("div", { class: "tgr-mtools" }), legend = h("div", { class: "tgr-mlegend" }), tip = h("div", { class: "tgr-mtip" }));
    side = h("aside", { class: "tgr-mpanel" });
    box.appendChild(h("div", { class: "tgr-map" }, area, side));
    wire(); drawTools(); drawLegend(); drawSide();
    watch = new ResizeObserver(size); watch.observe(area);
    if (kit.censored()) area.appendChild(h("div", { class: "tgr-mnote" }, T("While Beta Safe is on, the map shows dots only.", "Solange Beta Safe an ist, zeigt die Karte nur Punkte.")));
  }
  return {
    load: function () { if (S.filter.some(function (f) { return f.id === "=map"; })) kit.setFilter(S.filter.filter(function (f) { return f.id !== "=map"; })); else load(); }, again: function () { if (m && !work) { drawSide(); paint().then(drawTools); } else load(); }, page: page, keep: true,
    hide: function () { if (watch) watch.disconnect(); cancelAnimationFrame(raf); clearTimeout(rest); raf = 0; cv = ctx = area = side = tip = legend = tools = strip = only = watch = null; round = null; glide = null; line = null; },
    key: function (k) {
      if (!m || !v || !cv) return false;
      var d = 90 / v.z;
      if (k === "escape") { if (lasso) { lasso = false; line = null; drawTools(); draw(); } else if (one) { one = null; drawSide(); draw(); } else nothing(); return true; }
      if (k === "l") { lasso = !lasso; drawTools(); } else if (k === "0") fly(whole()); else if (k === "+" || k === "=") closer(2); else if (k === "-") closer(0.5); else if (k === "f") full();
      else if (k === "arrowleft") fly(limit({ x: v.x - d, y: v.y, z: v.z })); else if (k === "arrowright") fly(limit({ x: v.x + d, y: v.y, z: v.z })); else if (k === "arrowup") fly(limit({ x: v.x, y: v.y - d, z: v.z })); else if (k === "arrowdown") fly(limit({ x: v.x, y: v.y + d, z: v.z }));
      else return false;
      return true;
    }
  };
};
