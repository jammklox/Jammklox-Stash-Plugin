/* Stroker - engine: what moves when. It lives as long as the page, also while you go from scene to scene.
 *
 * Every few milliseconds it looks at the video (or at its own strokes), plans the next stroke for each connected machine inside the limits
 * and hands it over. Nothing moves before somebody has pressed Start, and nothing starts again by itself after a stop or a lost connection. */
(function () {
  "use strict";
  var S = window.Stroker, M = window.StrokerMotion, T = S.T, clamp = M.clamp, mix = M.mix, ID = "stroker";
  var E = S.engine = { devices: [], run: false, note: "", scene: null, script: null, ease: null, prog: null, beat: null, source: "stroker" };

  // ------------------------------------------------------------ Stash
  S.gql = async function (query, variables) {
    var r = await fetch(new URL("graphql", document.baseURI), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: query, variables: variables || {} }) }), d = await r.json();
    if (d.errors && d.errors.length) throw new Error(d.errors[0].message);
    return d.data;
  };
  /* One call of main.py in the plugin's folder. */
  S.ask = async function (args) {
    var d = (await S.gql("mutation($i: ID!, $a: Map) { runPluginOperation(plugin_id: $i, args: $a) }", { i: ID, a: args })).runPluginOperation;
    if (d && d.problem) throw new Error(T(d.problem[0], d.problem[1]));
    return d;
  };

  // ------------------------------------------------------------ settings. They are in Stash's configuration, so every browser has the same ones
  function profiles() {
    var o = { travel: 200, top: 1000, hard: 50000, offset: 0, invert: false, knob: true, rest: "hold", force: 100 }, t = { travel: 120, top: 700, hard: 30000, offset: 0, invert: false, rest: "hold" };
    return [
      Object.assign({ id: "dildo", kind: "ossm", name: "Dildo", lo: 25, hi: 75, speed: 30, acc: 35, soft: 6 }, o),
      Object.assign({ id: "milker", kind: "ossm", name: "Milker", milker: true, lo: 35, hi: 70, speed: 30, acc: 30, soft: 8 }, o),
      Object.assign({ id: "sleeve", kind: "tcode", name: "Sleeve", lo: 5, hi: 95, speed: 70, acc: 60, soft: 3, axes: { R0: { on: true, amount: 30 }, R1: { on: true, amount: 30 }, R2: { on: true, amount: 25 }, V0: { on: false, amount: 50 } } }, t)
    ];
  }
  function options() {
    return {
      stroker: { pattern: "steady", tempo: 40, feel: 0, vary: 20, video: false }, script: { fit: "shorter", fill: false, fillTempo: 25 },
      beat: { mode: "beat", every: "auto", loud: 60, from: 20, to: 70 }, ease: { hold: 20, ramp: 30 }, program: "warmup", keys: true, remoteStop: false, use: { ossm: "dildo", tcode: "sleeve" }
    };
  }
  S.PROGRAMS = function () {
    return [
      { id: "warmup", name: T("Warm up", "Aufwärmen"), steps: [{ n: T("Get used to it", "Eingewöhnen"), s: 120, a: 12, b: 20, lo: 50, hi: 100, vary: 20 }, { n: T("Longer", "Länger"), s: 180, a: 20, b: 32, lo: 25, hi: 100, vary: 25 }, { n: T("Full strokes", "Volle Stöße"), s: 300, a: 32, b: 50, vary: 25 }] },
      { id: "edging", name: "Edging", steps: [{ n: T("Slowly", "Langsam"), s: 180, a: 15, b: 30, vary: 25 }].concat([45, 55, 65, 75].reduce(function (o, x, i) {
        return o.concat({ n: T("Build up ", "Steigern ") + (i + 1), s: 150, a: 25 + 5 * i, b: x, vary: 15 }, { n: T("Hold ", "Halten ") + (i + 1), s: 45, a: x, pat: i % 2 ? "tip" : "steady" }, { n: T("Calm down ", "Beruhigen ") + (i + 1), s: 60, a: 12, lo: 40, hi: 100, pat: "waves" });
      }, []), { n: T("The end", "Zum Schluss"), s: 240, a: 60, b: 90 }) },
      { id: "milking", name: T("Milking", "Melken"), steps: [{ n: T("Put on and get used to it", "Ansetzen und eingewöhnen"), s: 120, a: 15, b: 25, lo: 30, hi: 90 }, { n: T("Even", "Gleichmäßig"), s: 420, a: 30, b: 45, feel: 30 }, { n: T("In pulses", "In Schüben"), s: 180, a: 45, pat: "ripple" }, { n: T("Faster", "Schneller"), s: 300, a: 45, b: 80 }, { n: T("Run out", "Auslaufen"), s: 90, a: 35, b: 10, lo: 20, hi: 90 }] },
      { id: "tease", name: T("Teasing", "Necken"), steps: [{ n: T("Only the tip", "Nur die Spitze"), s: 180, a: 30, b: 45, pat: "tip" }, { n: T("Deeper and deeper", "Immer tiefer"), s: 180, a: 35, pat: "deeper" }, { n: T("Stop and go", "Stop and go"), s: 180, a: 45, pat: "stopgo" }, { n: T("Surprise", "Überraschung"), s: 240, a: 30, b: 60, pat: "random", vary: 60 }] },
      { id: "quick", name: T("Quick", "Schnell"), steps: [{ n: T("Start", "Start"), s: 45, a: 20, b: 45 }, { n: T("Speed up", "Steigern"), s: 180, a: 45, b: 90 }, { n: T("The end", "Zum Schluss"), s: 120, a: 90, b: 110 }] }
    ];
  };
  var base = {}, dirty = {}, saver = 0;
  function read(text, spare) { try { var x = JSON.parse(text); return x && typeof x === "object" ? x : spare; } catch (e) { return spare; } }
  function deep(base, x) {                                  // new settings of a later version get their default
    var k;
    for (k in x) base[k] = base[k] && typeof base[k] === "object" && !Array.isArray(base[k]) && x[k] && typeof x[k] === "object" ? deep(base[k], x[k]) : x[k];
    return base;
  }
  E.profiles = profiles(); E.options = options(); E.programs = [];
  E.load = async function () {
    var d = (await S.gql("{ configuration { plugins(include: [\"" + ID + "\"]) interface { language } } }")).configuration, own, kept = (d.plugins && d.plugins[ID]) || {};
    S.german = /^de/i.test(d.interface.language || "");
    own = read(kept.profiles, []);
    if (Array.isArray(own) && own.length) E.profiles = own.map(function (p) { var b = profiles().filter(function (x) { return x.kind === p.kind; })[0]; return b ? deep(b, p) : null; }).filter(Boolean);
    ["ossm", "tcode"].forEach(function (k) { if (!E.profiles.some(function (p) { return p.kind === k; })) E.profiles = E.profiles.concat(profiles().filter(function (p) { return p.kind === k; })); });
    E.options = deep(options(), read(kept.options, {}));
    own = read(kept.programs, []);
    E.programs = Array.isArray(own) ? own.filter(function (p) { return p && p.id && Array.isArray(p.steps); }) : [];
    ["profiles", "options", "programs"].forEach(function (k) { base[k] = parts(E[k]); });
    E.loaded = true;
    E.changed();
  };
  /* Only what this page has changed is written: one browser has the OSSM, maybe another one the OSR2+, and they must not undo each other's work.
   * Profiles and programs are compared one by one, options by their name. */
  function parts(x) { var o = {}, k; if (Array.isArray(x)) x.forEach(function (y) { o[y.id] = JSON.stringify(y); }); else for (k in x) o[k] = JSON.stringify(x[k]); return o; }
  function merged(what, text) {
    var was = base[what] || {}, mine = parts(E[what]), list = Array.isArray(E[what]), now = parts(read(text, E[what])), out = {}, k;
    for (k in now) if (k in mine || !(k in was)) out[k] = now[k];
    for (k in mine) if (mine[k] !== was[k]) out[k] = mine[k];
    return list ? "[" + Object.keys(out).map(function (y) { return out[y]; }).join(",") + "]" : "{" + Object.keys(out).map(function (y) { return JSON.stringify(y) + ":" + out[y]; }).join(",") + "}";
  }
  E.save = function (what) {
    dirty[what] = true;
    clearTimeout(saver);
    saver = setTimeout(write, 600);
  };
  /* Stash takes all settings of a plugin at once. So: read them, change them, write them, and never two of this at the same time. fn(now): false = nothing to write */
  var turn = Promise.resolve();
  function rewrite(fn) {
    return (turn = turn.catch(function () {}).then(async function () {
      var now = (await S.gql("{ configuration { plugins(include: [\"" + ID + "\"]) } }")).configuration.plugins[ID] || {};
      if (fn(now) !== false) await S.gql("mutation($i: ID!, $m: Map!) { configurePlugin(plugin_id: $i, input: $m) }", { i: ID, m: now });
      return now;
    }));
  }
  /* A random word that only people who are logged in to this Stash can read. It marks the messages of the remote control. */
  E.word = async function (make) {
    return (await rewrite(function (now) {
      if (now.word || !make) return false;
      now.word = Array.from(crypto.getRandomValues(new Uint8Array(12)), function (x) { return (x % 36).toString(36); }).join("");
    })).word || "";
  };
  async function write() {
    var what = Object.keys(dirty);
    clearTimeout(saver);
    if (!what.length || !E.loaded) return;
    dirty = {};
    try {
      await rewrite(function (now) { what.forEach(function (k) { now[k] = merged(k, now[k]); base[k] = parts(E[k]); }); });
    } catch (e) { what.forEach(function (k) { dirty[k] = true; base[k] = {}; }); E.note = T("The settings could not be saved: ", "Die Einstellungen ließen sich nicht speichern: ") + e.message; E.changed(); }
  }
  E.profile = function (id) { return E.profiles.filter(function (p) { return p.id === id; })[0]; };
  E.allPrograms = function () { return S.PROGRAMS().concat(E.programs); };

  // ------------------------------------------------------------ telling the page
  var ears = [], told = 0, late = 0;
  E.on = function (fn) { ears.push(fn); return function () { ears = ears.filter(function (x) { return x !== fn; }); }; };
  E.changed = function () {
    var now = performance.now();
    if (now - told < 60) { if (!late) late = setTimeout(E.changed, 70); return; }
    clearTimeout(late); late = 0; told = now;
    ears.forEach(function (fn) { fn(); });
  };

  // ------------------------------------------------------------ the video
  var clock = { m: 0, at: 0, rate: 1, on: false, seen: -1, still: 0, far: 0, jump: 0 };
  function player() {
    var el = document.getElementById("VideoJsPlayer"), p = el && el.player;
    return p && !(p.isDisposed && p.isDisposed()) ? p : null;
  }
  E.player = player;
  /* The video's own clock is jumpy, a machine must not feel that. When the page was busy for a moment, it even says an old time for a while.
   * So it corrects ours only a little and only when it says something new, and it is a jump only if it stays far away. */
  function look(now) {
    var p = E.scene && player(), dt = clamp(now - clock.at, 0, 50), cur, est, on;
    if (!p) { clock.on = false; return; }
    cur = p.currentTime() * 1000 || 0;
    clock.still = cur === clock.seen ? clock.still + dt : 0; clock.seen = cur;
    on = !p.paused() && !p.ended() && !p.seeking() && clock.still < 350;       // the last one: it waits for data
    est = clock.m + (now - clock.at) * clock.rate;
    clock.far = Math.abs(cur - est) > 220 ? clock.far + dt : 0;
    if (!on || !clock.on || clock.rate !== p.playbackRate() || clock.far > 150) {
      if (clock.on && on) clock.jump++;
      clock.m = cur; clock.far = 0;
    } else clock.m = clock.still || clock.far ? est : est + (cur - est) * 0.06;
    clock.at = now; clock.rate = p.playbackRate() || 1;
    if (on && !clock.on) clock.jump++;
    clock.on = on;
  }
  E.time = function () { if (!ticker) look(performance.now()); return clock.on ? clock.m + (performance.now() - clock.at) * clock.rate : clock.m; };

  /* A scene page is open. scene: Stash's own data of it */
  E.attach = function (scene) {
    if (E.scene && E.scene.id === scene.id) { E.scene.title = title(scene); return; }
    E.scene = { id: scene.id, title: title(scene), length: ((scene.files || [])[0] || {}).duration * 1000 || 0, interactive: !!scene.interactive, own: E.readOwn((scene.custom_fields || {})[ID]) };
    E.script = null; E.beat = null; E.files = null;
    clock.on = false; clock.seen = -1;
    if (scene.interactive) loadScript(scene.id);
    else if (E.source === "script" && !E.run) E.source = E.last || "stroker";
    if (E.scene.own.source && !E.run) E.source = E.scene.own.source;
    E.changed();
  };
  E.detach = function (id) {
    if (!E.scene || E.scene.id !== id) return;
    E.scene = E.script = E.beat = E.files = null; clock.on = false;
    E.changed();
  };
  function title(s) { var f = ((s.files || [])[0] || {}).path || ""; return s.title || f.split(/[\\/]/).pop() || T("Scene ", "Szene ") + s.id; }

  // "offset=-120 range=10-90 speed=80 source=beat": readable in Stash's own form for a scene, too
  E.readOwn = function (text) {
    var o = {}, x;
    String(text || "").split(/\s+/).forEach(function (w) {
      if ((x = /^offset=(-?\d{1,5})$/.exec(w))) o.offset = clamp(+x[1], -10000, 10000);
      else if ((x = /^range=(\d{1,3})-(\d{1,3})$/.exec(w)) && +x[1] < +x[2] && +x[2] <= 100) { o.lo = +x[1]; o.hi = +x[2]; }
      else if ((x = /^speed=(\d{1,3})$/.exec(w))) o.speed = clamp(+x[1], 5, 100);
      else if ((x = /^source=(script|beat|stroker|session)$/.exec(w))) o.source = x[1];
      else if ((x = /^script=(\S+)$/.exec(w))) try { o.script = decodeURIComponent(x[1]); } catch (e) { /* not ours */ }
    });
    return o;
  };
  E.writeOwn = function (o) {
    return [o.offset ? "offset=" + Math.round(o.offset) : "", o.lo !== undefined && (o.lo > 0 || o.hi < 100) ? "range=" + o.lo + "-" + o.hi : "", o.speed && o.speed < 100 ? "speed=" + o.speed : "",
      o.source ? "source=" + o.source : "", o.script ? "script=" + encodeURIComponent(o.script) : ""].filter(Boolean).join(" ");
  };
  E.keepOwn = async function () {
    var s = E.scene, text = E.writeOwn(s.own);
    await S.gql("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }", { i: { id: s.id, custom_fields: text ? { partial: { stroker: text } } : { remove: [ID] } } });
    s.kept = text;
  };

  // ------------------------------------------------------------ scripts
  function useScript(axes, name) {
    var raw = axes.L0, end = raw.length ? raw[raw.length - 1].t : 0;
    if (raw.length < 2) throw new Error(T("There are no movements in this script.", "In diesem Skript sind keine Bewegungen."));
    E.script = { raw: raw, axes: axes, name: name || "", end: end, full: M.strokes(raw, 0.02, 0.08), few: M.strokes(raw, 0.03, 0.15), id: ++ids };
    if (!E.run || E.source === "script") E.source = "script";
    resync();
  }
  var ids = 0;
  async function loadScript(id) {
    var s = E.scene, r;
    s.loading = true;
    try {
      r = await fetch(new URL("scene/" + id + "/funscript", document.baseURI));
      if (!r.ok) throw new Error(T("Stash cannot read the script (", "Stash kann das Skript nicht lesen (") + r.status + ").");
      r = M.parse(await r.text());
      if (E.scene !== s) return;
      useScript(r, "");
      if (E.scene.own.source && !E.run) E.source = E.scene.own.source;
    } catch (e) { if (E.scene === s) s.trouble = /not a funscript|JSON/i.test(e.message) ? T("The script of this scene cannot be read.", "Das Skript dieser Szene ist nicht lesbar.") : e.message; }
    s.loading = false;
    E.changed();
    // other versions and the files for further axes are next to the video. Only the server can see them
    try {
      r = await S.ask({ op: "files", scene: id });
      if (E.scene !== s) return;
      E.files = r.files || [];
      if (s.own.script && E.files.some(function (f) { return f.name === s.own.script; })) await E.pick(s.own.script);
      else if (E.script) await moreAxes(s, "");
    } catch (e) { E.files = []; }
    E.changed();
  }
  /* video.roll.funscript belongs to video.funscript, "video.hard.roll.funscript" to "video.hard.funscript" */
  async function moreAxes(s, version) {
    var i, f, x, script = E.script;
    for (i = 0; i < E.files.length; i++) {
      f = E.files[i];
      if (!f.axis || (f.version || "") !== version) continue;
      x = M.parse(await S.ask({ op: "read", scene: s.id, name: f.name }));
      if (E.scene !== s || E.script !== script) return;
      if (M.AXES[f.axis]) script.axes[M.AXES[f.axis]] = x.L0;
    }
  }
  E.pick = async function (name) {
    var s = E.scene, f = (E.files || []).filter(function (x) { return x.name === name; })[0];
    if (!s || !f) return;
    var x = M.parse(await S.ask({ op: "read", scene: s.id, name: name }));
    if (E.scene !== s) return;
    useScript(x, name);
    await moreAxes(s, f.version || "");
    E.changed();
  };
  /* A script from this computer, only for now. */
  E.open = function (text, name) {
    if (!E.scene) throw new Error(T("Open a scene first.", "Öffne zuerst eine Szene."));
    try { useScript(M.parse(text), name); } catch (e) { throw /not a funscript|JSON/i.test(e.message) ? new Error(T("This file is not a funscript.", "Diese Datei ist kein Funscript.")) : e; }
    E.script.local = text;
    E.changed();
  };
  /* That script gets its place next to the video, and Stash gets to know it. */
  E.keepScript = async function () {
    var s = E.scene, r = await S.ask({ op: "keep", scene: s.id, text: E.script.local });
    E.script.local = null;
    E.changed();
    await S.gql("mutation($p: [String!], $s: [ID!]) { metadataScan(input: { paths: $p }) metadataGenerate(input: { sceneIDs: $s, interactiveHeatmapsSpeeds: true, overwrite: true }) }", { p: [r.video], s: [s.id] });
  };
  /* The points of the script for one machine. */
  function scriptPoints(d, lim) {
    var s = E.script, o = E.options.script, pts = d.kind === "ossm" ? s.few : s.full, size = lim.hi - lim.lo, key = [s.id, d.kind, o.fill, o.fillTempo].join();
    if (d.filledKey !== key) { d.filledKey = key; d.filled = o.fill ? M.filled(pts, 6000, o.fillTempo) : pts; d.thinKey = ""; }
    if (o.fit !== "fewer") return d.filled;
    key = [d.full.v.toFixed(2), d.full.a.toFixed(1), size.toFixed(2), clock.rate].join();
    if (d.thinKey !== key) { d.thinKey = key; d.thin = M.thin(d.filled, d.full.v / clock.rate, d.full.a / clock.rate / clock.rate, size); }
    return d.thin;
  }

  // ------------------------------------------------------------ the beat of the sound
  var PIECE = 300;                                          // seconds at a time: a long film must not be read as a whole first
  function listen(now) {
    var s = E.scene, b = E.beat, k, at = clock.m / 1000;
    if (!s) return;
    if (!b || b.scene !== s) b = E.beat = { scene: s, parts: {}, beats: { beats: [], loud: [] }, pts: [], sure: null, bpm: 0, busy: false, trouble: "", mark: 0 };
    if (b.busy || b.trouble) return;
    k = Math.floor(at / PIECE);
    if (b.parts[k] && at > (k + 0.5) * PIECE && (!s.length || (k + 1) * PIECE < s.length / 1000)) k++;
    if (b.parts[k]) return;
    b.busy = true; b.part = k;
    E.changed();
    S.ask({ op: "listen", scene: s.id, start: Math.max(0, k * PIECE - 10), length: PIECE + 20 }).then(function (r) {
      var low = bytes(r.low), high = bytes(r.high);
      b.parts[k] = Object.assign({ low: low, high: high, start: r.start * 1000, rate: r.rate }, M.beats(low, high, r.rate));
      gather(b);
    }).catch(function (e) { b.trouble = e.message; }).then(function () { b.busy = false; E.changed(); });
  }
  function bytes(text) { var s = atob(text || ""), a = new Uint8Array(s.length), i; for (i = 0; i < a.length; i++) a[i] = s.charCodeAt(i); return a; }
  function gather(b) {                                      // the pieces overlap by a few seconds. Of each one only its own part counts
    var all = { beats: [], loud: [] }, sure = 0, bpm = 0, n = 0;
    Object.keys(b.parts).map(Number).sort(function (x, y) { return x - y; }).forEach(function (k) {
      var p = b.parts[k], from = k * PIECE * 1000, to = from + PIECE * 1000;
      p.beats.forEach(function (t, i) {
        t += p.start;
        if (t < from || t >= to || (all.beats.length && t - all.beats[all.beats.length - 1] < 200)) return;
        all.beats.push(t); all.loud.push(p.loud[i]);
      });
      sure += p.sure; bpm += p.bpm; n++;
    });
    b.beats = all; b.sure = sure / n; b.bpm = bpm / n; b.mark++;
  }
  E.beatSure = function () { return E.beat && E.beat.sure !== null ? E.beat.sure >= 0.25 : null; };
  function followsLoudness() { return E.options.beat.mode === "loud" || E.beatSure() === false; }
  function beatPoints(d, lim) {
    var o = E.options.beat, b = E.beat, size = lim.hi - lim.lo, key = [b.mark, o.every, o.loud, d.full.v.toFixed(2), d.full.a.toFixed(1), size.toFixed(2), clock.rate].join(), every, pts;
    if (d.beatKey === key) return d.beatPts;
    every = o.every === "auto" ? 1 : +o.every;
    pts = M.beatStrokes(b.beats, every, o.loud / 100);
    while (o.every === "auto" && every < 4 && M.tooFast(pts, size, d.full.v / clock.rate, d.full.a / clock.rate / clock.rate) > 0.25) { every *= 2; pts = M.beatStrokes(b.beats, every, o.loud / 100); }
    d.beatKey = key; d.every = every;
    return (d.beatPts = pts);
  }

  // ------------------------------------------------------------ own strokes (stroker, session, loudness): points that are made one by one
  var live = { pts: [], gen: new M.Strokes(), gentle: true };
  /* What to do at the moment: { pattern, tempo, feel, vary, lo, hi } */
  function wish(now) {
    var o = E.options, w, p, st, b;
    if (E.source === "session") {
      p = E.program(); st = p && p.steps[E.prog.i];
      if (!st) return null;
      w = M.stepAt(st, E.prog.done);
      if (E.prog.finish) { p = clamp((now - E.prog.finish) / 60000, 0, 1); w.tempo = Math.max(w.tempo, 45) * (1 + 0.8 * p); w.lo = mix(w.lo, 0, p); w.hi = mix(w.hi, 1, p); w.pattern = "steady"; w.feel = 0; }
    } else if (E.source === "beat") {
      b = E.beat; p = b && b.parts[Math.floor(clock.m / 1000 / PIECE)];
      if (!p) return null;
      w = { pattern: "steady", feel: 0, vary: 0.15, lo: 0, hi: 1, tempo: M.loudTempo(p.low, p.high, p.rate, E.time() - p.start, o.beat.from, o.beat.to) };
    } else w = { pattern: o.stroker.pattern, tempo: o.stroker.tempo, feel: o.stroker.feel / 100, vary: o.stroker.vary / 100, lo: 0, hi: 1 };
    w.tempo = Math.max(2, w.tempo * mix(0.35, 1, eased(now)));
    return w;
  }
  E.wish = function () { return wish(performance.now()); };
  /* Makes strokes until there is one after the time t. All machines share them, the slowest one sets the time. */
  function feed(t, now) {
    var p = live.pts, w, m, last, ms, v = 0.7;
    while (p[p.length - 1].t <= t) {
      w = wish(now);
      if (!w) return false;
      m = live.gen.next(w); last = p[p.length - 1]; ms = m.ms;
      m.p = w.lo + m.p * (w.hi - w.lo);
      E.devices.forEach(function (d) {
        if (!d.moving) return;
        var l = d.lim || limits(d, now), way = Math.abs(m.p - last.p) * (l.hi - l.lo);
        ms = Math.max(ms, live.gentle ? M.least(way, Math.min(l.v, v), Math.min(l.a, 4)) : M.least(way, l.v, l.a) * 1.01);
      });
      live.gentle = false; live.tempo = w.tempo; live.real = m.ms ? w.tempo * m.ms / ms : w.tempo;
      p.push({ t: last.t + ms, p: m.p });
      if (m.hold) p.push({ t: last.t + ms + m.hold, p: m.p });
      if (p.length > 40) p.splice(0, 20);
    }
    return true;
  }
  function renew(now) {
    var d = E.devices.filter(function (x) { return x.moving; })[0], l = d && limits(d, now), x = d ? (at(d, now) - l.lo) / Math.max(0.01, l.hi - l.lo) : 0.5;
    if (d && prof(d).invert) x = 1 - x;
    live.pts = [{ t: now + 60, p: clamp(x, 0, 1) }]; live.gentle = true;
  }
  /* Tempo changed in the middle of a slow stroke: it need not come to its end first. */
  function hurry(now) {
    var p = live.pts, last = p[p.length - 1], w = wish(now), rest, k;
    if (!own() || !w || !last || !live.tempo || p.length < 2 || last.t - now < 450) return;
    k = clamp(live.tempo / w.tempo, 0.2, 5); rest = last.t - now;
    if (Math.abs(k - 1) < 0.08) return;
    E.devices.forEach(function (d) {
      var l = d.lim, s = d.segs[d.segs.length - 1];
      if (d.moving && l && s) k = Math.max(k, Math.min(1, M.least(Math.abs(s.x1 - at(d, now)), l.v, l.a) / rest));
    });
    last.t = now + rest * k; live.tempo = w.tempo;
    E.devices.forEach(function (d) {
      var s = d.segs[d.segs.length - 1], x, v;
      if (!d.moving || !s || s.t1 - now < 450 || s.x1 === s.x0) return;
      x = at(d, now); v = (at(d, now + 8) - x) / 8;
      if (Math.abs(s.x1 - x) < 0.02) { s.t1 = last.t; return; }
      d.segs = [{ t0: now, x0: x, t1: last.t, x1: s.x1, m0: clamp(v * (last.t - now) / (s.x1 - x), 0, 2.8), m1: 0 }];
      if (d.driver.move) d.driver.move(s.x1, last.t - now - d.driver.latency);
    });
  }
  function own() { return E.source === "stroker" || E.source === "session" || (E.source === "beat" && followsLoudness()); }

  // ------------------------------------------------------------ programs
  E.program = function () { var id = E.prog && E.prog.id; return E.allPrograms().filter(function (p) { return p.id === id; })[0] || null; };
  function begin(id) { E.prog = { id: id, i: 0, done: 0, finish: 0, close: 0 }; }
  function goOn(now, dt) {
    var p = E.program(), st = p && p.steps[E.prog.i];
    if (!st) return;
    E.prog.done += dt / 1000;
    if (E.prog.finish || E.prog.done < st.s) return;
    if (E.prog.i + 1 < p.steps.length) { E.prog.i++; E.prog.done = 0; E.changed(); }
    else { E.prog = null; E.run = false; E.note = T("The program is over.", "Das Programm ist zu Ende."); E.changed(); }
  }

  // ------------------------------------------------------------ limits
  function prof(d) { return E.profile(d.use) || E.profiles.filter(function (p) { return p.kind === d.kind; })[0]; }
  E.profileOf = prof;
  /* 0..1: after "I'm close" it comes back slowly */
  function eased(now) { var e = E.ease; return !e ? 1 : now < e.until ? 0 : clamp((now - e.until) / Math.max(1, e.ramp), 0, 1); }
  /* v and a in travels per second, lo and hi in parts of the travel. full: without the slow start. */
  function limits(d, now) {
    var p = prof(d), o = (E.scene && media() && E.scene.own) || {}, size = p.hi - p.lo, k = Math.min(p.soft ? clamp((now - d.begun) / (1000 * p.soft), 0, 1) : 1, eased(now)), v, a;
    v = p.top / p.travel * p.speed / 100 * (o.speed || 100) / 100 * d.driver.share() * 0.97; a = p.hard / p.travel * p.acc * p.acc / 1e4;
    d.full = { v: v, a: a };
    return { percent: p.speed * (o.speed || 100) / 100 * mix(0.3, 1, k), lo: (p.lo + size * (o.lo || 0) / 100) / 100, hi: (p.lo + size * (o.hi === undefined ? 100 : o.hi) / 100) / 100, v: v * mix(0.3, 1, k), a: a * mix(0.15, 1, k) };
  }
  function media() { return E.source === "script" || E.source === "beat"; }
  function apply(d, wide) {                                 // the same limits once more inside the machine, if it can hold them
    var p = prof(d);
    d.driver.limits({ lo: wide ? 0 : p.lo / 100, hi: wide ? 1 : p.hi / 100, speed: wide ? Math.max(10, Math.min(p.speed, 30)) : p.speed, acc: p.acc * p.acc / 100 * 1.1 + 1, force: p.force, knob: p.knob });
  }

  // ------------------------------------------------------------ one machine
  function at(d, t) {
    var i, s, u;
    for (i = 0; i < d.segs.length; i++) {
      s = d.segs[i];
      if (t > s.t1 && i < d.segs.length - 1) continue;
      u = (t - s.t0) / Math.max(1, s.t1 - s.t0);
      return u <= 0 ? s.x0 : u >= 1 ? s.x1 : s.x0 + (s.x1 - s.x0) * (s.m0 === undefined ? M.glide(u, Math.abs(s.x1 - s.x0), s.t1 - s.t0, s.a) : M.curve(u, s.m0, s.m1));
    }
    return d.x;
  }
  E.position = function (d) { return at(d, performance.now()); };

  /* Where the next stroke after t0 goes, as far as the limits l let it: { t1, x1, x2: the place after that, t2, cut: shorter than the script wants } */
  function aim(d, now, t0, x0, l) {
    var p = prof(d), pts, time, wall, i, a, b, c, x1, t1, most, v, acc, shift;
    function X(q) { return l.lo + (p.invert ? 1 - q : q) * (l.hi - l.lo); }
    if (own()) { pts = live.pts; time = wall = function (t) { return t; }; }
    else {
      pts = E.source === "beat" ? beatPoints(d, l) : scriptPoints(d, l);
      shift = p.offset + ((E.scene.own || {}).offset || 0);
      wall = function (t) { return clock.at + (t + shift - clock.m) / clock.rate; };
      time = function (w) { return clock.m + (w - clock.at) * clock.rate - shift; };
    }
    i = M.after(pts, time(t0) + 15 * clock.rate);
    if (i >= pts.length) return null;
    b = pts[i];
    if (!d.sync && !own()) {                                // after a start or a jump: slowly to a point that can be reached in time
      v = Math.min(l.v, 0.7); acc = Math.min(l.a, 4);
      for (b = null, a = i; a < pts.length && wall(pts[a].t) - t0 < 2500; a++) if (wall(pts[a].t) - t0 >= M.least(Math.abs(X(pts[a].p) - x0), v, acc)) { b = pts[a]; i = a; break; }
      if (b) { t1 = wall(b.t); x1 = X(b.p); }
      else {                                                // … or into the middle of a long stroke
        for (t1 = t0 + 600, a = 0; a < 3; a++) { x1 = X(M.valueAt(pts, time(t1))); t1 = t0 + Math.max(300, M.least(Math.abs(x1 - x0), v, acc)); }
        x1 = X(M.valueAt(pts, time(t1))); i = M.after(pts, time(t1)) - 1;
      }
    } else {
      a = pts[i - 1]; c = own() ? null : pts[i + 1];
      t1 = wall(b.t);
      x1 = M.fit(a && { t: wall(a.t), p: X(a.p) }, { t: t1, p: X(b.p) }, c && { t: wall(c.t), p: X(c.p) }, l.v, l.a);
    }
    most = M.reach(t1 - t0, l.v, l.a);
    if (Math.abs(x1 - x0) > most) x1 = x0 + (x1 > x0 ? most : -most);
    c = pts[i + 1];
    return { t1: t1, x1: x1, x2: c ? X(c.p) : null, t2: c ? wall(c.t) : 0, cut: !!b && Math.abs(X(b.p) - x1) > 0.03 };
  }
  /* Plans one stroke and gives it to the machine if that wants whole strokes. */
  function plan(d, now) {
    var end = d.segs[d.segs.length - 1], l = d.lim = limits(d, now), t0 = Math.max(end ? end.t1 : 0, now + d.driver.latency), x0 = end ? end.x1 : d.x, seg, g, a, v;
    // a wider range comes step by step, a narrower one at once
    d.lo = l.lo = d.lo === undefined || l.lo >= d.lo ? l.lo : Math.max(l.lo, d.lo - 0.08);
    d.hi = l.hi = d.hi === undefined || l.hi <= d.hi ? l.hi : Math.min(l.hi, d.hi + 0.08);
    if (own()) {
      if (!live.pts.length || t0 - live.pts[live.pts.length - 1].t > 400) renew(now);
      if (!feed(t0 + 15, now)) return;
    }
    g = aim(d, now, t0, x0, l);
    if (!g) return;
    d.sync = true;
    d.short = mix(d.short, g.cut ? 1 : 0, 0.08);
    seg = { t0: t0, x0: x0, t1: g.t1, x1: g.x1, a: l.a };
    if ((g.x2 !== null && (g.x1 - x0) * (g.x2 - g.x1) > 1e-4) || (end && end.m1)) {       // goes on in the same direction: no standstill in between
      a = (g.x1 - x0) / (g.t1 - t0); v = g.x2 !== null ? (g.x2 - g.x1) / (g.t2 - g.t1) : 0;
      seg.m0 = end && end.m1 && a ? clamp(end.v1 / a, 0, 2.5) : 0;
      seg.v1 = a * v > 0 ? 2 * a * v / (a + v) : 0;
      seg.m1 = a && seg.v1 ? clamp(seg.v1 / a, 0, 2.5) : 0;
    }
    d.segs.push(seg);
    if (g.x1 !== x0) d.count++;
    if (d.driver.move) {                                    // a stroke back waits until the last one is over, one in the same direction begins at once
      var same = end && (end.x1 - end.x0) * (g.x1 - x0) > 0, ms = g.t1 - (same ? now + d.driver.latency : Math.max(t0, now + d.driver.latency));
      if (Math.abs(g.x1 - x0) > 0.002) d.driver.move(g.x1, ms - 7 - Math.min(20, 0.03 * ms));       // a little quicker than planned: so it makes up for a command that came late
    }
  }
  /* What a machine will do with the script in the next seconds, for the curve: [{ t: time in the video, x }]. Also without a machine. */
  E.preview = function (d, ms) {
    if (!E.scene || (E.source === "script" ? !E.script : E.source !== "beat" || !E.beat || followsLoudness())) return null;
    if (!d) d = E.shadow = E.shadow || { kind: "tcode", driver: { share: function () { return 1; }, latency: 0 }, segs: [], x: 0.5, count: 0, short: 0, sync: true, begun: -1e9 };
    d.use = d.use || E.options.use[d.kind];
    var now = performance.now(), l = limits(d, now), t = now, x = d.segs.length ? at(d, now) : null, out = [], n = 0, g, m = E.time(), keep = d.sync, last = d.segs[d.segs.length - 1];
    if (last && last.t1 > now) { out.push({ t: m, x: x }); t = last.t1; x = last.x1; out.push({ t: m + (t - now) * clock.rate, x: x }); }
    d.sync = true;
    while (t < now + ms && n++ < 200) {
      if (x === null) { g = aim(d, now, t, 0.5, { lo: l.lo, hi: l.hi, v: 1e3, a: 1e6 }); if (!g) break; x = g.x1; t = g.t1; out.push({ t: m + (t - now) * clock.rate, x: x }); continue; }
      g = aim(d, now, t, x, l);
      if (!g) break;
      out.push({ t: m + (g.t1 - now) * clock.rate, x: g.x1 });
      t = g.t1; x = g.x1;
    }
    d.sync = keep;
    return { path: out, lo: l.lo, hi: l.hi, a: l.a, invert: !!prof(d).invert, shift: prof(d).offset + (E.scene.own.offset || 0), pts: E.source === "beat" ? beatPoints(d, l) : d.kind === "ossm" ? E.script.few : E.script.full };
  };
  /* How fast the whole script is within the range of a profile, in mm/s, and the speed limit. */
  E.pace = function (p, parts) {
    var s = E.script, o = E.scene && E.scene.own || {}, size = (p.hi - p.lo) / 100 * ((o.hi === undefined ? 100 : o.hi) - (o.lo || 0)) / 100, k = size * p.travel, r;
    if (!s) return null;
    r = M.speeds(s.raw, Math.max(E.scene.length || 0, s.end), parts);
    return { parts: r.parts.map(function (x) { return x * k; }), average: r.average * k, top: r.top * k, strokes: r.strokes, limit: p.top * p.speed / 100 * (o.speed || 100) / 100, length: Math.max(E.scene.length || 0, s.end),
      fast: M.tooFast(p.kind === "ossm" ? s.few : s.full, size, p.top / p.travel * p.speed / 100 * (o.speed || 100) / 100, p.hard / p.travel * p.acc * p.acc / 1e4) };
  };

  // the other axes of an OSR2+ (roll, pitch, twist, vibration)
  function others(d, now, t) {
    var out = {}, p = prof(d), s, k, o, v, phase, script = E.source === "script" && E.script, own;
    if (!p.axes) return out;
    s = d.segs[d.segs.length - 1];
    phase = Math.PI * (d.count - 1 + (s ? M.glide((t - s.t0) / Math.max(1, s.t1 - s.t0), 1, 1000, 0) : 0));
    for (k in p.axes) {
      o = p.axes[k];
      if (!o.on || (d.driver.axes && !(k in d.driver.axes))) continue;
      own = script && script.axes[k];
      if (own && own.length) v = 0.5 + (M.valueAt(own, E.time() + (t - now) * clock.rate - p.offset - ((E.scene.own || {}).offset || 0)) - 0.5) * (k[0] === "V" ? 1 : o.amount / 50);
      else if (k === "R0") v = 0.5 - Math.cos(phase) * o.amount / 200;
      else if (k === "R1") v = 0.5 + (0.8 * Math.sin(phase / 2) + 0.2 * Math.sin(phase / 7)) * o.amount / 200;
      else if (k === "R2") v = 0.5 + (0.6 * Math.cos(phase) + 0.4 * Math.sin(phase / 5)) * o.amount / 200;
      else if (k[0] === "V") v = clamp(Math.abs(at(d, t + 20) - at(d, t - 20)) * 25 / Math.max(0.1, d.full ? d.full.v : 1), 0, 1) * o.amount / 100;
      else v = 0.5 + 0.7 * Math.sin(phase / 3) * o.amount / 200;
      if (o.invert) v = 1 - v;
      o = d.ax[k] === undefined ? 0.5 : d.ax[k];
      out[k] = d.ax[k] = clamp(k[0] === "V" ? v : clamp(v, o - 0.06, o + 0.06), 0, 1);       // never faster than about 3 lengths a second
    }
    return out;
  }

  function active(d, now) {
    if (!E.run || (E.ease && now < E.ease.until)) return false;
    if (E.source === "script") return clock.on && !!E.script;
    if (E.source === "beat") return clock.on && !!(E.beat && E.beat.sure !== null && (!followsLoudness() || wish(now)));
    if (E.source === "session") return !!E.prog;
    return !(E.options.stroker.video && !clock.on);
  }
  function resync() { E.devices.forEach(function (d) { d.sync = false; }); live.pts = []; }

  function step(d, now) {
    var dr = d.driver, go = active(d, now), s;
    dr.tick(now);
    if (dr.status !== "ready") { if (d.moving || d.park) { d.moving = false; d.park = null; d.x = at(d, now); d.segs = []; } return; }
    if (d.park) { d.moving = false; return drive(d, now); }
    if (!go) {
      if (!d.moving) return;
      s = d.segs[d.segs.length - 1];
      if (dr.move && E.run && !E.ease && s && s.t1 > now && s.t1 - now < 400) return;       // a jump in the video: a stroke that is nearly over may come to its end
      if (dr.send && !d.braking) {                          // to a standstill in a moment, not with a jerk
        d.braking = true; d.segs = brake(d, now);
      }
      if (dr.send && now < d.segs[0].t1 + 20) return give(d, now, true);
      d.x = at(d, now + 30); d.segs = []; d.moving = d.braking = false; d.since = now;
      dr.halt();
      if (E.run && prof(d).rest !== "hold") d.rest = now + 1500;
      return E.changed();
    }
    if (d.jump !== clock.jump) {                            // somebody has jumped in the video
      d.jump = clock.jump;
      if (!own() && d.moving) {
        d.sync = false; s = d.segs[d.segs.length - 1];
        if (dr.send) d.segs = brake(d, now);
        else if (s && s.t1 - now > 500) { d.x = at(d, now + 30); d.segs = []; d.moving = false; d.since = now; dr.halt(); return; }      // not first to the end of a slow stroke
      }
    }
    if (!d.moving || d.braking) {
      if (d.braking) { d.x = at(d, now); d.segs = []; d.braking = false; }
      d.moving = true; d.rest = 0; d.sync = false; d.lim = null; d.lo = d.hi = undefined;
      if (now - (d.since || 0) > 2500) d.begun = now;       // the slow start: not after every short pause
      if (own()) live.pts = [];
      if (dr.pace) dr.pace(limits(d, now).percent);
      apply(d); dr.go();
      E.changed();
    }
    if (dr.pace) dr.pace(limits(d, now + 250).percent);     // a little ahead, because the machine takes a new speed only after a moment
    if (!dr.can(now)) return;
    if (d.lost) return meet(d, now);
    s = d.segs[d.segs.length - 1];
    /* An OSSM begins the next stroke as soon as it is there and the last one is over. So it must arrive just in time: earlier, and the machine
     * would run ahead of the script a little more with every stroke. Only a stroke that goes on in the same direction may come early. */
    if (!s || s.t1 - now < (dr.move ? dr.latency + 10 + (s.m1 ? Math.min(120, (s.t1 - s.t0) / 4) : 0) : 45)) { plan(d, now); while (d.segs.length > 1 && d.segs[0].t1 < now - 60) d.segs.shift(); }
    if (dr.send) give(d, now);
  }
  function brake(d, now) {
    var x = at(d, now), v = (at(d, now + 8) - x) / 8;
    return [{ t0: now, x0: x, t1: now + 130, x1: clamp(x + v * 65, 0, 1), m0: 2, m1: 0 }];
  }
  /* A TCode machine does not say where it is. So the first movement is one slow command, the machine itself knows from where. */
  function meet(d, now) {
    var l;
    if (!d.lost.t) { l = limits(d, now); d.lost = { t: now + 1500, x: (l.lo + l.hi) / 2 }; d.driver.send({ L0: d.lost.x }, 1400); }
    if (now < d.lost.t) return;
    d.x = d.out = d.lost.x; d.segs = []; d.lost = null; d.sync = false; live.pts = [];
  }
  function give(d, now, still) {
    var every = d.driver.every, ahead = every * 1.5, x, out;
    if (now - d.gave < every - 3) return;
    ahead = Math.max(ahead, Math.min(80, (now - d.gave) * 0.6));            // the page was busy: catch up softly
    d.gave = now;
    x = at(d, now + ahead);
    if (d.full && !still) x = clamp(x, d.out - d.full.v * 1.6 * (ahead + every) / 1000 - 0.004, d.out + d.full.v * 1.6 * (ahead + every) / 1000 + 0.004);
    d.out = x;
    out = still ? { V0: 0 } : others(d, now, now + ahead);
    if (still && !(prof(d).axes || {}).V0) out = {};
    out.L0 = x;
    d.driver.send(out, ahead);
  }
  /* One slow way to a place, for putting on and taking off, or as resting place in a pause. */
  function drive(d, now) {
    var k = d.park, dr = d.driver, way;
    if (!k.on) { k.on = true; d.segs = []; if (dr.pace) dr.pace(100); apply(d, k.wide); dr.go(); if (d.lost && dr.send) d.lost = null; }
    if (!dr.can(now)) return;
    if (!k.t) {
      way = Math.abs(k.x - d.x); k.t = now + dr.latency + Math.max(400, M.least(Math.max(way, dr.move ? 0.05 : 0.5), 0.3, 1));
      d.segs = [{ t0: now, x0: d.x, t1: k.t, x1: k.x, a: 1 }];
      if (dr.move) dr.move(k.x, k.t - now - dr.latency); else dr.send({ L0: k.x }, k.t - now);
    }
    if (now < k.t + 150) return;
    d.x = d.out = k.x; d.segs = []; d.park = null; d.since = 0;
    dr.halt(); apply(d);
    if (k.done) k.done();
    E.changed();
  }

  // ------------------------------------------------------------ the beat of the engine. A timer in a worker, because pages in the background get slow timers
  var before = 0, ticker = null;
  function tick() {
    var now = performance.now(), dt = Math.min(100, now - before), any = false;
    before = now;
    if (!E.devices.length) return end();
    look(now);
    if (E.source === "beat" && E.scene && (E.run || E.want)) listen(now);
    if (E.ease && now > E.ease.until + E.ease.ramp) { E.ease = null; E.changed(); }
    E.devices.forEach(function (d) {
      if (d.rest && now > d.rest && !d.moving && E.run && d.driver.status === "ready") { d.rest = 0; d.park = { x: restPlace(d) }; }
      step(d, now);
      any = any || d.moving;
    });
    if (E.source === "session" && E.prog && any && !(E.ease && now < E.ease.until)) goOn(now, dt);
    E.any = any;
    if (now - told > (any ? 240 : 600)) E.changed();
  }
  function end() { if (ticker && ticker.terminate) ticker.terminate(); else clearInterval(ticker); ticker = null; E.any = false; }
  function restPlace(d) { var p = prof(d), k = { out: 1, middle: 0.5, in: 0 }[p.rest]; return (p.lo + (p.invert ? 1 - k : k) * (p.hi - p.lo)) / 100; }
  function start() {
    if (ticker) return;
    try {
      ticker = new Worker(URL.createObjectURL(new Blob(["setInterval(function () { postMessage(0); }, 8);"], { type: "text/javascript" })));
      ticker.onmessage = tick;
    } catch (e) { ticker = setInterval(tick, 8); }
    before = performance.now();
  }

  // ------------------------------------------------------------ machines come and go
  E.add = async function (driver) {
    var old = E.devices.filter(function (d) { return d.kind === driver.kind; })[0], d;
    if (old) await E.remove(old);
    d = { id: driver.kind, kind: driver.kind, driver: driver, use: E.options.use[driver.kind], segs: [], x: 0.5, out: 0.5, ax: { R0: 0.5, R1: 0.5, R2: 0.5, L1: 0.5, L2: 0.5, V0: 0 }, count: 0, short: 0, gave: 0, begun: 0, jump: 0, lost: driver.kind === "tcode" && !driver.demo ? {} : null };
    if (driver.demo) d.x = 0.5;
    var was = "";
    driver.change = function () {
      var x;
      if (driver.status !== was) {
        was = driver.status;
        if (was === "lost") { d.lost = driver.kind === "tcode" ? {} : null; E.run = E.devices.some(function (y) { return y !== d && y.driver.status === "ready"; }) && E.run; }
        if (was === "ready" && (x = driver.where(prof(d).travel)) !== null) d.x = x;       // where homing has left it. Later our own reckoning is better
      }
      E.changed();
    };
    E.devices.push(d);
    E.changed();
    start();
    try { await driver.open(); } catch (e) { E.devices = E.devices.filter(function (x) { return x !== d; }); try { driver.close(); } catch (x) { /* was never open */ } E.changed(); throw e; }
    if (driver.kind === "tcode") { apply(d); }
    E.changed();
    return d;
  };
  E.remove = async function (d) {
    d.driver.stop();
    E.devices = E.devices.filter(function (x) { return x !== d; });
    if (!E.devices.length) E.run = false;
    E.changed();
    try { await d.driver.close(); } catch (e) { /* gone already */ }
  };
  /* How long the travel of an OSSM is: once slowly to both limits, and the machine says how many millimetres that was. */
  E.measure = function (d) {
    var p = prof(d);
    E.run = false;
    function go(x) { return new Promise(function (ok, no) { var late = setTimeout(function () { no(new Error(T("It did not get there.", "Sie ist nicht angekommen."))); }, 20000); d.park = { x: x, done: function () { clearTimeout(late); setTimeout(function () { ok(d.driver.mm); }, 1600); } }; }); }
    return go(p.hi / 100).then(function (a) { return go(p.lo / 100).then(function (b) {
      var mm = Math.abs(b - a) / (d.driver.win[1] - d.driver.win[0]);
      if (!(mm > 40 && mm < 2000)) throw new Error(T("The machine did not say where it was.", "Die Maschine hat nicht gesagt, wo sie war."));
      p.travel = Math.round(mm); E.save("profiles"); E.changed();
      return p.travel;
    }); });
  };

  // ------------------------------------------------------------ what one can do: the buttons, the keys and the phone all come through here
  var DO = {
    /* the emergency stop */
    stop: function () {
      E.run = false; E.ease = null;
      E.devices.forEach(function (d) { d.x = at(d, performance.now()); d.driver.stop(); d.segs = []; d.moving = d.braking = false; d.park = null; d.rest = 0; d.since = 0; if (d.kind === "tcode" && !d.driver.demo) d.lost = {}; });
      E.note = "";
    },
    start: function () {
      E.note = ""; E.ease = null;
      if (!E.devices.some(function (d) { return d.driver.status === "ready"; })) return;
      if (E.source === "session" && !E.prog) begin(E.options.program);
      E.run = true;
      resync();
    },
    pause: function () { E.run = false; },
    ready: function (id) { E.devices.forEach(function (d) { if (d.id === id) { var p = prof(d); d.driver.prepare({ lo: p.lo / 100, hi: p.hi / 100, speed: p.speed, acc: p.acc * p.acc / 100 * 1.1 + 1, force: p.force, knob: p.knob }); } }); },
    source: function (s) {
      if (["script", "beat", "stroker", "session"].indexOf(s) < 0 || s === E.source) return;
      if (s === "script" && !E.script) return;
      E.source = s; if (s !== "script") E.last = s;
      if (s === "session" && E.run && !E.prog) begin(E.options.program);
      E.want = s === "beat";
      resync();
    },
    option: function (o) {
      var k = String(o.key).split("."), x = E.options, spare = options(), has = Object.prototype.hasOwnProperty;
      while (k.length > 1) { if (!has.call(spare, k[0])) return; x = x[k[0]]; spare = spare[k.shift()]; if (!x || !spare || typeof spare !== "object") return; }
      if (!has.call(spare, k[0])) return;
      if (typeof spare[k[0]] === "number") { o.value = +o.value; if (!isFinite(o.value)) return; }
      x[k[0]] = o.value; E.save("options");
      if (/^(stroker|beat)\.(tempo|from|to)/.test(o.key)) hurry(performance.now());
    },
    profile: function (o) {
      var d = E.devices.filter(function (x) { return x.id === o.dev; })[0], p = o.id ? E.profile(o.id) : d && prof(d), v = o.value, was = p && p[o.key], r;
      if (!p) return;
      r = { speed: [1, 100], acc: [5, 100], soft: [0, 30], offset: [-1000, 1000], force: [5, 100], travel: [40, 2000], top: [50, 5000], hard: [500, 200000] }[o.key];
      if (o.key === "range") { p.lo = clamp(Math.round(v[0]), 0, 95); p.hi = clamp(Math.round(v[1]), p.lo + 5, 100); }
      else if (r) { if (!isFinite(+v)) return; p[o.key] = clamp(+v, r[0], r[1]); }
      else if (o.key === "axis") { if (!/^[LRVA]\d$/.test(v.id)) return; p.axes = p.axes || {}; p.axes[v.id] = Object.assign({ on: false, amount: 30 }, p.axes[v.id], v.set); }
      else if (/^(invert|knob|rest|name|milker)$/.test(o.key)) p[o.key] = v;
      else return;
      E.save("profiles");
      E.devices.forEach(function (x) {
        if (prof(x) !== p) return;
        var s = x.segs[x.segs.length - 1], now = performance.now();
        if (x.driver.status === "ready" && !(x.park && x.park.wide)) apply(x);
        if (o.key === "knob" && x.driver.prepare && was !== v) DO.ready(x.id);
        if (o.key === "range" && x.moving && s && (s.x1 < p.lo / 100 - 0.01 || s.x1 > p.hi / 100 + 0.01) && s.t1 - now > 60) {      // on its way out of the new range
          if (x.driver.send) x.segs = [{ t0: now, x0: at(x, now), t1: Math.max(s.t1, now + 250), x1: clamp(s.x1, p.lo / 100, p.hi / 100), a: 1e3 }];
          else { x.x = at(x, now); x.segs = []; x.driver.halt(); x.moving = false; x.since = now; }
        }
        if (o.key === "invert") { x.sync = false; live.pts = []; }
      });
    },
    use: function (o) {
      var d = E.devices.filter(function (x) { return x.id === o.dev; })[0], p = E.profile(o.id);
      if (!p || (d && p.kind !== d.kind)) return;
      DO.stop(); E.options.use[p.kind] = p.id; E.save("options");
      if (d) { d.use = p.id; d.lo = d.hi = undefined; if (d.driver.status === "ready") apply(d); }
    },
    /* "I'm close": stop, wait, come back slowly */
    close: function () {
      if (!E.run) return;
      var o = E.options.ease, now = performance.now();
      E.ease = { until: now + 1000 * o.hold, ramp: 1000 * o.ramp };
      if (E.prog) E.prog.close++;
    },
    goon: function () { if (E.ease) E.ease.until = Math.min(E.ease.until, performance.now()); },
    program: function (id) { if (!E.allPrograms().some(function (p) { return p.id === id; })) return; E.options.program = id; E.save("options"); if (E.prog) begin(id); resync(); },
    step: function (n) { var p = E.program(); if (p) { E.prog.i = clamp(E.prog.i + n, 0, p.steps.length - 1); E.prog.done = 0; E.prog.finish = 0; hurry(performance.now()); } },
    more: function (s) { if (E.prog) E.prog.done -= s; },
    finish: function () { if (E.prog) { E.prog.finish = E.prog.finish ? 0 : performance.now(); E.ease = null; } },
    end: function () { E.prog = null; E.run = false; },
    /* all the way out to put something on or take it off, or into the middle. Slowly, and only when nothing else runs */
    park: function (o) {
      E.run = false; E.ease = null;
      E.devices.forEach(function (d) {
        if (d.id !== o.dev || d.driver.status !== "ready") return;
        var p = prof(d), mid = (p.lo + p.hi) / 200;
        d.x = at(d, performance.now()); if (d.moving) d.driver.halt();
        d.moving = d.braking = false; d.segs = []; d.park = { x: o.where === "out" ? (p.invert ? 0 : 1) : mid, wide: o.where === "out" };
      });
    },
    video: function () { var p = E.scene && player(); if (p) { if (p.paused()) p.play(); else p.pause(); } },
    seek: function (s) { var p = E.scene && player(); if (p) p.currentTime(Math.max(0, p.currentTime() + clamp(+s, -600, 600))); },
    reload: function () { if (!Object.keys(dirty).length) E.load().catch(function () {}); },      // the phone has changed a program
    pick: function (name) { E.pick(name).catch(function (e) { E.note = e.message; E.changed(); }); }
  };
  E.do = function (name, value) {
    if (!Object.prototype.hasOwnProperty.call(DO, name)) return;
    DO[name](value);
    E.changed();
  };

  // ------------------------------------------------------------ everything the page and the phone show
  E.state = function () {
    var now = performance.now(), p = E.program(), st = p && p.steps[E.prog.i], w = E.source !== "script" && own() ? wish(now) : null;
    return {
      run: E.run, moving: !!E.any, note: E.note, source: E.source, options: E.options,
      ease: E.ease ? { wait: Math.max(0, Math.ceil((E.ease.until - now) / 1000)), back: eased(now) } : null,
      devices: E.devices.map(function (d) {
        var q = prof(d), l = d.full;
        return { id: d.id, kind: d.kind, name: d.driver.name, demo: !!d.driver.demo, link: d.driver.link || "", status: d.driver.status, note: d.driver.note, x: at(d, now), moving: d.moving || !!d.park, short: d.short, profile: q, hat: !!d.driver.hat, axes: d.driver.axes || null, share: d.driver.share(),
          fastest: l ? Math.round(M.fastest((q.hi - q.lo) / 100, l.v, l.a)) : 0, every: d.every || 1 };
      }),
      profiles: E.profiles.map(function (x) { return { id: x.id, name: x.name, kind: x.kind }; }),
      scene: E.scene ? { id: E.scene.id, title: E.scene.title, playing: clock.on, script: !!E.script, name: E.script ? E.script.name : "", loading: !!E.scene.loading, trouble: E.scene.trouble || "" } : null,
      beat: E.beat ? { busy: E.beat.busy, sure: E.beatSure(), bpm: Math.round(E.beat.bpm), trouble: E.beat.trouble, loud: followsLoudness() } : null,
      tempo: w ? Math.round(w.tempo) : 0, real: Math.round(live.real || 0),
      programs: E.allPrograms().map(function (x) { return { id: x.id, name: x.name, s: x.steps.reduce(function (a, b) { return a + b.s; }, 0) }; }),
      prog: p && st ? { id: p.id, name: p.name, i: E.prog.i, n: p.steps.length, step: st.n, done: E.prog.done, s: st.s, next: (p.steps[E.prog.i + 1] || {}).n || "", finish: !!E.prog.finish, close: E.prog.close } : null
    };
  };

  window.addEventListener("pagehide", function () { if (E.devices.length) DO.stop(); write(); });
})();
