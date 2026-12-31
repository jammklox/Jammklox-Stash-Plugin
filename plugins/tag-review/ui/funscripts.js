/* Tag Review - Funscripts: the tab with the queue and its times, a tab on the page of every scene, and "Create funscripts…" in the menu of
 * Stash's lists of scenes. The work itself is done by the service in the night (service/tagreview/funscript.py). */
(window.TagReviewParts = window.TagReviewParts || {}).funscripts = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, S = kit.S, num = kit.num, many = kit.many, dur = kit.dur, mmss = kit.mmss, at = kit.clockTime;
  var d = null, els = {}, seen = {}, timer = 0;

  async function ask(name, body) { await kit.configure(); return kit.api("funscript." + name, body || {}); }
  function button(text, cls, fn, title) {
    return h("button", { class: "tgr-b " + (cls || ""), title: title, onclick: async function (e) {
      var b = e.currentTarget;
      b.disabled = true;
      try { await fn(); } catch (x) { kit.oops(x); }
      b.disabled = false;
    } }, text);
  }

  // ------------------------------------------------------------ words
  function step(n) {
    var p = n.share === undefined ? "" : " · " + Math.floor(100 * n.share) + " %";
    return ({
      start: T("Starts …", "Startet …"), models: T("Gets the AI models from GitHub (280 MB, only once)", "Holt die KI-Modelle von GitHub (280 MB, nur einmal)"), copy: T("Prepares the video", "Bereitet das Video vor"),
      cuts: T("Looks for the cuts", "Sucht die Schnitte"), check: T("Checks the graphics card (only once)", "Prüft die Grafikkarte (nur einmal)"), load: T("Loads the AI model", "Lädt das KI-Modell"),
      read: T("Watches the video", "Schaut das Video an"), write: T("Writes the movements", "Schreibt die Bewegungen")
    }[n.step] || T("Finishes", "Schließt ab")) + p + (n.left ? T(" · about " + dur(n.left) + " left", " · noch etwa " + dur(n.left)) : "");
  }
  /* The service explains in English what went wrong. */
  var GERMAN = [
    [/^there is a script already.*/, "Es gibt schon ein Skript, das nicht von Tag Review ist. Es bleibt, wie es ist"], [/^there is a script that Tag Review has not made, it stays.*/, "Das Skript ist nicht (mehr) so, wie Tag Review es geschrieben hat. Es bleibt"],
    [/^Stash may not write into the folder.*/, "Stash darf in den Ordner dieses Videos nicht schreiben"], [/^this needs (\d+) GB.*only (\d+)$/, "Dafür sind eine Zeit lang $1 GB freier Platz nötig, frei sind nur $2"],
    [/^this needs a graphics card.*/, "Dafür ist eine Grafikkarte nötig, und in diesem Rechner ist keine brauchbare"], [/^no graphics card found$/, "Es wurde keine Grafikkarte gefunden"],
    [/^ffmpeg is not installed on.*/, "Auf dem Rechner mit dem Dienst fehlt ffmpeg (sudo apt install ffmpeg)"],
    [/^the graphics card makes mistakes with this model \((.*)\)$/, "Die Grafikkarte rechnet mit diesem Modell falsch ($1)"], [/^the graphics card failed: /, "Die Grafikkarte hat abgebrochen: "], [/^the graphics card returned .*/, "Die Grafikkarte hat ein unbrauchbares Ergebnis geliefert"],
    [/^the work broke off several times: /, "Die Arbeit ist mehrmals abgebrochen: "], [/^the filter for the nights.*/, "Den Filter für die Nächte gibt es in Stash nicht mehr"], [/^the video cannot be read: /, "Das Video ist nicht lesbar: "],
    [/^shorter than two seconds$/, "Kürzer als zwei Sekunden"], [/^there is no (video|picture) in.*/, "In dieser Datei ist kein Bild"], [/^Tag Review does not know this scene yet$/, "Tag Review kennt diese Szene noch nicht"]
  ];
  function why(text) {
    var g = T("", "x") && GERMAN.find(function (x) { return x[0].test(text); });
    text = g ? text.replace(g[0], g[1]) : text;
    return text.charAt(0).toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".");
  }
  function sureText(p) { return T("The AI itself expects " + Math.round(100 * p) + " % agreement with a script made by hand", "Die KI selbst erwartet " + Math.round(100 * p) + " % Übereinstimmung mit einem von Hand gemachten Skript"); }
  function guessed(measured) { return measured ? "" : T(" (a guess, exact after the first scene)", " (geschätzt, genau nach der ersten Szene)"); }
  /* "31 h of work, about 5 nights" */
  function work(cost, o, begin, end) {
    var n = o.night && end ? Math.ceil(cost / (end - begin)) : 0;
    return T("about " + dur(cost) + " of work", "etwa " + dur(cost) + " Arbeit") + (n > 1 ? T(", so " + n + " nights or more", ", also " + n + " Nächte oder mehr") : "");
  }
  /* When the work begins or goes on. x: settings, on, begin */
  function when(x) {
    if (x.on) return T("in a moment", "gleich");
    if (!x.settings.night) return T("when you start it", "wenn du es startest");
    if (Date.now() / 1000 < x.begin) return T("at ", "um ") + at(x.begin);
    return x.settings.idle ? T("as soon as nobody is viewing Stash", "sobald niemand mehr Stash benutzt") : T("in a moment", "gleich");
  }
  function vrText(v) {
    return { sbs: T("side by side", "nebeneinander"), tb: T("one above the other", "übereinander"), mono: T("one picture", "ein Bild") }[v.layout] + ", " + (/^fish/.test(v.lens) ? T("fisheye ", "Fisheye ") + v.lens.slice(4) : v.lens) + "°";
  }

  // ------------------------------------------------------------ the tab
  async function load() {
    clearTimeout(timer);
    try { d = await ask("state"); } catch (e) { if (!d) kit.oops(e); }
    if (S.tab !== "funscripts" || !S.root) return;
    if (els.line && els.line.isConnected) paint(); else kit.draw("funscripts");
    clearTimeout(timer);
    timer = setTimeout(load, document.visibilityState === "visible" ? 3000 : 20000);
  }
  async function act(name, body) { d = await ask(name, body); paint(); }

  function put(name, sig, make) {                      // redrawn only if something is different, so that no click gets lost
    sig = JSON.stringify(sig);
    if (seen[name] === sig) return;
    seen[name] = sig;
    kit.add(kit.clear(els[name]), make());
  }
  function line() {
    var o = d.settings;
    if (d.working && d.now) return step(d.now);
    if (!d.open && !(o.night && o.fill.length)) return T("The queue is empty.", "Die Warteschlange ist leer.");
    if (d.may) return d.guests ? T("Waits until the graphics card is free.", "Wartet, bis die Grafikkarte frei ist.") : d.open ? T("Starts in a moment.", "Startet gleich.") : T("Looks for a scene that matches the filter.", "Sucht eine Szene, die zum Filter passt.");
    if (d.trouble && !d.viewer && Date.now() / 1000 >= d.begin) return T("Tries again soon.", "Versucht es bald wieder.");
    return (d.open ? T("Goes on ", "Weiter geht es ") : T("The queue is empty. Scenes from the filter follow ", "Die Warteschlange ist leer. Szenen aus dem Filter folgen ")) + when(d) + ".";
  }
  function paint() {
    var x = d.queue[0], on = d.working && x && x.now ? x : null;
    put("on", on && on.id, function () { return on && h("p", { class: "tgr-named" }, thumb(on), name(on)); });
    put("line", [line(), d.now && d.now.share], function () {
      return [h("p", null, line()), d.working && d.now && d.now.share !== undefined && h("div", { class: "tgr-prog" }, h("i", { style: "width:" + 100 * d.now.share + "%" }))];
    });
    put("trouble", d.trouble, function () { return d.trouble && h("p", { class: "tgr-warn" }, at(d.trouble.at) + ": " + why(d.trouble.text)); });
    put("keys", [d.working, d.on, d.open > 0, d.cost, d.measured > 0, d.settings, d.ready], function () {
      return [d.open > 0 && h("p", null, many(d.open, T("scene", "Szene"), T("scenes", "Szenen")) + T(" in the queue: ", " in der Warteschlange: ") + work(d.cost, d.settings, d.begin, d.end) + guessed(d.measured) + "."),
        !d.ready && h("p", { class: "tgr-dim" }, T("The AI models (280 MB) are downloaded from GitHub the first time.", "Beim ersten Mal werden die KI-Modelle (280 MB) von GitHub geladen.")),
        h("div", { class: "tgr-chips" }, d.open > 0 && !d.on && button(d.working ? T("Go on until the queue is empty", "Weitermachen, bis die Warteschlange leer ist") : T("Start now", "Jetzt starten"), d.working ? "" : "main", function () { return act("go", { on: true }); },
          T("Also by day, and while somebody is viewing Stash", "Auch tagsüber und während jemand Stash benutzt")),
          (d.working || d.on) && button(T("Stop", "Stoppen"), "danger", function () { return act("go", { on: false }); }, d.settings.night ? T("Nothing gets lost. It goes on in the next night.", "Es geht nichts verloren. In der nächsten Nacht geht es weiter.") : T("Nothing gets lost.", "Es geht nichts verloren.")))];
    });
    put("queue", d.queue.map(function (x) { return [x.id, x.state]; }).concat(d.open), function () {
      return [h("h3", null, T("Queue", "Warteschlange")), !d.queue.length ? h("p", { class: "tgr-dim" }, T("Choose scenes on Stash's Scenes page, then “…” > “Create funscripts…”. For a single one there is the tab “Funscript” on its page.",
        "Wähle auf Stashs Szenen-Seite Szenen aus, dann „…“ > „Funscripts erstellen …“. Für eine einzelne gibt es auf ihrer Seite den Tab „Funscript“."))
        : h("table", { class: "tgr-table" }, h("tbody", null, d.queue.map(function (x) {
          return h("tr", null, h("td", null, h("span", { class: "tgr-named" }, thumb(x), name(x))), h("td", { class: "tgr-n", title: T("Length", "Länge") }, mmss(x.dur)), h("td", { class: "tgr-n tgr-dim", title: T("Work", "Arbeit") }, "~ " + dur(x.cost)),
            h("td", null, x.state === "begun" ? h("span", { class: "tgr-dim" }, T("begun", "angefangen")) : x !== d.queue[0] && button(T("To the front", "Nach vorn"), "link", function () { return act("first", { id: x.id }); }),
              button("✕", "link", function () { return act("drop", { ids: [x.id] }); }, T("Out of the queue", "Aus der Warteschlange nehmen"))));
        }))), d.open > d.queue.length && h("p", { class: "tgr-dim" }, T("and " + num(d.open - d.queue.length) + " more", "und " + num(d.open - d.queue.length) + " weitere"))];
    });
    put("last", d.last.map(function (x) { return [x.id, x.ended]; }), function () {
      return [h("h3", null, T("Finished", "Fertig")), !d.last.length ? h("p", { class: "tgr-dim" }, T("Nothing yet.", "Noch nichts.")) : h("table", { class: "tgr-table" }, h("tbody", null, d.last.map(function (x) {
        return h("tr", null, h("td", null, h("span", { class: "tgr-named" }, thumb(x), name(x))), h("td", { class: "tgr-dim" }, new Date(x.ended * 1000).toLocaleString([], { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })),
          h("td", { class: x.state === "failed" ? "tgr-warn" : "", title: x.info ? sureText(x.info.sure) : null }, x.state === "failed" ? why(x.err) : many(x.info.points, T("point", "Punkt"), T("points", "Punkte")) + " · " + Math.round(100 * x.info.sure) + T(" % sure", " % sicher")),
          h("td", null, x.state === "failed" && button(T("Again", "Nochmal"), "link", async function () { await ask("add", { ids: [x.id] }); await load(); }), button("✕", "link", function () { return act("drop", { ids: [x.id] }); }, T("Out of this list. The script stays.", "Aus dieser Liste nehmen. Das Skript bleibt."))));
      })))];
    });
  }
  function thumb(x) { return h("span", { class: "tgr-fthumb" }, kit.still({ kind: 1, id: x.id })); }
  function name(x) { return h("a", { class: "tgr-fname", href: "/scenes/" + x.id + "#funscript", target: "_blank", rel: "noopener", text: x.file }); }

  function settings() {
    var o = d.settings, card = h("div", { class: "tgr-card" });
    async function set(v) { try { d = await ask("settings", v); } catch (e) { kit.oops(e); } card.replaceWith(settings()); paint(); }
    function time(k, label) { return kit.field(label, h("input", { class: "tgr-in", type: "time", value: o[k], disabled: !o.night, onchange: function (e) { var v = {}; v[k] = e.target.value; set(v); } })); }
    function box(k, label, dis) { return h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: o[k], disabled: dis, onchange: function (e) { var v = {}; v[k] = e.target.checked; set(v); } }), label); }
    return kit.add(card, [h("h3", null, T("When", "Wann")), h("div", { class: "tgr-form down" }, box("night", T("Work every night by itself", "Jede Nacht von selbst arbeiten"))),
      h("div", { class: "tgr-form" }, time("from", T("From", "Von")), time("until", T("Until", "Bis"))),
      h("div", { class: "tgr-form down" }, box("idle", T("Only while nobody is viewing Stash (goes on " + S.st.settings.idle_minutes + " minutes after the last click)", "Nur solange niemand Stash benutzt (weiter " + S.st.settings.idle_minutes + " Minuten nach dem letzten Klick)"), !o.night)),
      h("h3", null, T("When the queue is empty", "Wenn die Warteschlange leer ist")),
      h("div", { class: "tgr-form" }, kit.field(T("In the night, go on with scenes that match", "Nachts weitermachen mit Szenen, die passen zu"), kit.filterField(o.fill, function (l) { set({ fill: l }); })),
        o.fill.length > 0 && kit.field(T("Which first", "Welche zuerst"), kit.select(o.order, [["new", T("newest", "neueste")], ["old", T("oldest", "älteste")], ["views", T("most viewed", "meistgesehene")], ["short", T("shortest", "kürzeste")], ["random", T("random mix", "zufällige Mischung")]], function (v) { set({ order: v }); }))),
      h("p", { class: "tgr-dim" }, o.fill.length ? T("One scene after the other. Those that have a script already are left out.", "Eine Szene nach der anderen. Was schon ein Skript hat, wird ausgelassen.") : T("Without a filter the night ends with the queue.", "Ohne Filter endet die Nacht mit der Warteschlange.")),
      h("p", { class: "tgr-dim" }, T("Funscripts and scans never run at the same time: in these hours a scan makes a pause as long as there is a script to make.", "Funscripts und Scans laufen nie gleichzeitig: In diesen Stunden macht ein Scan Pause, solange es ein Skript zu erstellen gibt."))]);
  }
  function page(box) {
    if (!d) { box.appendChild(h("div", { class: "tgr-empty" }, T("Loading …", "Lädt …"))); return; }
    seen = {};
    els = { on: h("div"), line: h("div"), trouble: h("div"), keys: h("div"), queue: h("div", { class: "tgr-card" }), last: h("div", { class: "tgr-card" }) };
    box.appendChild(h("div", { class: "tgr-cards wide" }, h("div", { class: "tgr-card" }, h("h3", null, "Funscripts"), els.on, els.line, els.trouble, els.keys), settings(), els.queue, els.last));
    paint();
  }

  // ------------------------------------------------------------ several scenes at once
  function close() { document.removeEventListener("keydown", escape, true); kit.closeDialog(); }
  function escape(e) {
    if (!S.dialog) document.removeEventListener("keydown", escape, true);
    else if (e.key === "Escape") { e.stopPropagation(); close(); }
  }
  async function choose(ids) {
    var a, again = false, now = false, sum = h("p"), go, later = [];
    try { a = await ask("ask", { ids: ids }); } catch (e) { return kit.oops(e); }
    function count() { return a.new.length + (again ? a.ours.length : 0); }
    function draw() {
      var n = count(), cost = a.cost_new + (again ? a.cost_ours : 0);
      kit.add(kit.clear(sum), n ? [h("b", { text: many(n, T("scene", "Szene"), T("scenes", "Szenen")) }), " (" + dur(a.dur_new + (again ? a.dur_ours : 0)) + T(" of video): ", " Video): ") + work(cost, now ? {} : a.settings, a.begin, a.end) + guessed(a.measured) + "."] : T("None of these scenes needs a new script.", "Keine dieser Szenen braucht ein neues Skript."));
      go.disabled = !n;
      later.forEach(function (x) { x.hidden = !n; });
    }
    function tick(label, fn) { return h("label", { class: "tgr-check" }, h("input", { type: "checkbox", onchange: function (e) { fn(e.target.checked); draw(); } }), label); }
    go = button(T("Into the queue", "In die Warteschlange"), "main", async function () {
      var r = await ask("add", { ids: ids, again: again, now: now });
      close();
      kit.say(many(r.added, T("scene is", "Szene ist"), T("scenes are", "Szenen sind")) + T(" in the queue. The work goes on ", " in der Warteschlange. Weiter geht es ") + when({ on: now, settings: a.settings, begin: a.begin }) + ".");
    });
    var out = [[a.open, T("in the queue already", "schon in der Warteschlange")], [a.other, T("with a script that is not from Tag Review, it stays", "mit einem Skript, das nicht von Tag Review ist, es bleibt")], [a.unknown, T("that Tag Review does not know yet", "die Tag Review noch nicht kennt")]].filter(function (x) { return x[0]; });
    later = [tick(T("Start now, and go on until the queue is empty", "Jetzt starten und weitermachen, bis die Warteschlange leer ist"), function (v) { now = v; }),
      h("p", { class: "tgr-dim" }, a.settings.night ? T("Otherwise it is the turn of the next night, " + at(a.begin) + (a.end ? " to " + at(a.end) : "") + ". ", "Sonst ist die nächste Nacht dran, " + at(a.begin) + (a.end ? " bis " + at(a.end) : "") + ". ") : T("The nightly work is switched off. ", "Die Arbeit in der Nacht ist abgeschaltet. "),
        a.before > 0 && T(num(a.before) + " before them in the queue. ", num(a.before) + " sind in der Warteschlange davor. "), T("Each script is saved next to its video at once.", "Jedes Skript wird sofort neben dem Video gespeichert."))];
    draw();
    kit.dialog(h("div", { class: "tgr-box tgr-fadd" }, h("h3", null, T("Create funscripts", "Funscripts erstellen")), sum, out.length > 0 && h("p", { class: "tgr-dim" }, T("Left out: ", "Ausgelassen: "), out.map(function (x) { return num(x[0]) + " " + x[1]; }).join(", "), "."),
      a.ours.length > 0 && tick(T("Make those again that have a script from Tag Review (" + num(a.ours.length) + ")", "Die neu erstellen, die schon ein Skript von Tag Review haben (" + num(a.ours.length) + ")"), function (v) { again = v; }),
      later, h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", onclick: close }, T("Cancel", "Abbrechen")), go)));
    document.addEventListener("keydown", escape, true);
  }

  // ------------------------------------------------------------ the curve
  function player() { var v = document.getElementById("VideoJsPlayer"); return v && v.player; }
  /* Above: how fast it moves in the whole video; a click goes there. Below: the ten seconds around the player's position. */
  function curve(acts, conf, len, seek) {
    var LOW = 0.5, BEFORE = 3, SPAN = 10, all = h("canvas", { class: "tgr-fall", role: "img" }), near = h("canvas", { class: "tgr-fnear", role: "img", title: T("Position in the ten seconds around the player", "Position in den zehn Sekunden um den Player herum") });
    var tip = null, speeds = [], frame = 0, drawn = null, end = Math.max(len, acts.length ? acts[acts.length - 1][0] / 1000 : 0, 1);
    function size(c) {
      var k = window.devicePixelRatio || 1, w = c.clientWidth, b = c.clientHeight;
      if (c.width !== Math.round(w * k) || c.height !== Math.round(b * k)) { c.width = Math.round(w * k); c.height = Math.round(b * k); }
      var x = c.getContext("2d");
      x.setTransform(k, 0, 0, k, 0, 0); x.clearRect(0, 0, w, b);
      return { x: x, w: w, h: b };
    }
    function color(name) { return getComputedStyle(all).getPropertyValue(name).trim(); }
    function overview(now) {
      var g = size(all), n = Math.floor(g.w / 3), i, j;
      if (n < 1) return;
      if (speeds.length !== n) {                                       // the way it moves in every column, per second
        speeds = new Array(n).fill(0);
        for (i = 1; i < acts.length; i++) {
          var a = acts[i - 1][0] / 1000 / end * n, b = acts[i][0] / 1000 / end * n, way = Math.abs(acts[i][1] - acts[i - 1][1]);
          for (j = Math.max(0, Math.floor(a)); j < Math.min(n, b); j++) speeds[j] += way * Math.max(0, Math.min(j + 1, b) - Math.max(j, a)) / Math.max(1e-6, b - a);
        }
        speeds = speeds.map(function (v) { return v / (end / n); });
      }
      var top = Math.max.apply(null, speeds.concat([200])), base = g.h - 8;
      g.x.fillStyle = color("--tgr-blue");
      speeds.forEach(function (v, k) { if (v > 0) { var y = Math.max(1, v / top * (base - 4)); g.x.fillRect(k * 3, base - y, 2, y); } });
      g.x.fillStyle = color("--tgr-warn");
      doubt.forEach(function (s) { g.x.fillRect(s[0] / end * g.w, g.h - 5, Math.max(2, (s[1] - s[0]) / end * g.w), 4); });
      if (now !== null) { g.x.fillStyle = "#fff"; g.x.fillRect(Math.round(now / end * g.w) - 1, 0, 2, g.h - 6); }
    }
    function position(t) {
      var lo = 0, hi = acts.length - 1;
      if (!acts.length || t * 1000 <= acts[0][0]) return acts.length ? acts[0][1] : 50;
      if (t * 1000 >= acts[hi][0]) return acts[hi][1];
      while (hi - lo > 1) { var m = (lo + hi) >> 1; if (acts[m][0] <= t * 1000) lo = m; else hi = m; }
      return acts[lo][1] + (acts[hi][1] - acts[lo][1]) * (t * 1000 - acts[lo][0]) / Math.max(1, acts[hi][0] - acts[lo][0]);
    }
    function detail(now) {
      var g = size(near), t0 = (now || 0) - BEFORE, X = function (t) { return (t - t0) / SPAN * g.w; }, Y = function (p) { return 8 + (100 - p) / 100 * (g.h - 26); }, s, i;
      g.x.font = "11px sans-serif"; g.x.fillStyle = color("--tgr-dim"); g.x.strokeStyle = "#ffffff1f"; g.x.lineWidth = 1;
      [0, 50, 100].forEach(function (p) { g.x.beginPath(); g.x.moveTo(0, Y(p)); g.x.lineTo(g.w, Y(p)); g.x.stroke(); });
      for (s = Math.ceil(t0 / 2) * 2; s < t0 + SPAN; s += 2) if (s >= 0) g.x.fillText(mmss(s), Math.min(g.w - 28, X(s)), g.h - 4);
      g.x.strokeStyle = g.x.fillStyle = color("--tgr-blue"); g.x.lineWidth = 2; g.x.lineJoin = "round"; g.x.beginPath(); g.x.moveTo(X(t0), Y(position(t0)));
      var from = acts.findIndex(function (a) { return a[0] / 1000 > t0; }), dots = [];
      for (i = from; i >= 0 && i < acts.length && acts[i][0] / 1000 < t0 + SPAN; i++) { g.x.lineTo(X(acts[i][0] / 1000), Y(acts[i][1])); dots.push(acts[i]); }
      g.x.lineTo(X(t0 + SPAN), Y(position(t0 + SPAN))); g.x.stroke();
      dots.forEach(function (a) { g.x.beginPath(); g.x.arc(X(a[0] / 1000), Y(a[1]), 2.5, 0, 7); g.x.fill(); });
      g.x.fillStyle = "#ffffff80"; g.x.fillRect(X(t0 + BEFORE) - 0.5, 0, 1, g.h - 16);
      g.x.fillStyle = "#fff"; g.x.strokeStyle = "#10161a"; g.x.beginPath(); g.x.arc(X(t0 + BEFORE), Y(position(t0 + BEFORE)), 6, 0, 7); g.x.fill(); g.x.stroke();
    }
    var doubt = [];                                                    // stretches of ten seconds where the AI expects little agreement
    for (var i = 0; i < (conf || []).length; i += 10) {
      var c = conf.slice(i, i + 10), m = c.reduce(function (a, b) { return a + b; }, 0) / c.length / 100;
      if (m < LOW) { if (doubt.length && doubt[doubt.length - 1][1] === i) doubt[doubt.length - 1][1] = i + c.length; else doubt.push([i, i + c.length]); }
    }
    function turn() {
      frame = requestAnimationFrame(turn);
      var p = player(), t = p ? p.currentTime() || 0 : 0, sig = [t, all.clientWidth].join();
      if (sig === drawn) return;
      drawn = sig; overview(t); detail(t);
    }
    function there(e) { var r = all.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * end; }
    function hide() { if (tip) { tip.remove(); tip = null; } }
    all.setAttribute("aria-label", T("Speed of the movement in the whole video", "Tempo der Bewegung im ganzen Video"));
    all.addEventListener("click", function (e) { seek(there(e)); });
    all.addEventListener("pointerleave", hide);
    all.addEventListener("pointermove", function (e) {
      var t = there(e), v = speeds[Math.min(speeds.length - 1, Math.floor(t / end * speeds.length))] || 0, low = doubt.some(function (s) { return t >= s[0] && t < s[1]; });
      hide();
      tip = h("div", { class: "tgr-tip" }, h("div", { class: "tgr-dim" }, mmss(t)), h("div", null, h("b", { text: num(Math.round(v)) }), T(" % of a full stroke per second", " % eines vollen Hubs pro Sekunde")), low && h("div", null, T("The AI is not sure here", "Hier ist sich die KI nicht sicher")));
      document.body.appendChild(tip);
      var r = all.getBoundingClientRect();
      tip.style.left = Math.max(6, Math.min(innerWidth - tip.offsetWidth - 6, e.clientX - tip.offsetWidth / 2)) + "px"; tip.style.top = r.top - tip.offsetHeight - 8 + "px";
    });
    frame = requestAnimationFrame(turn);
    return { el: h("div", { class: "tgr-fcurve" }, all, near), doubt: doubt, stop: function () { cancelAnimationFrame(frame); hide(); } };
  }

  // ------------------------------------------------------------ the tab on a scene's page
  function scene(root, id, seek) {
    var x = null, t = 0, on = true, sig = null, line_ = null, chart = null;
    async function look() {
      clearTimeout(t);
      try { x = await ask("scene", { id: id }); if (on) draw(); } catch (e) { if (on && !x) kit.add(kit.clear(root), h("p", { class: "tgr-warn" }, why(e.message))); }
      if (on && (!x || x.entry && (x.entry.state === "waiting" || x.entry.state === "begun"))) t = setTimeout(look, x ? 4000 : 15000);
    }
    async function act(name, body) { x = await ask(name, Object.assign({ id: id }, body)); draw(); }
    async function add(o) { await ask("add", Object.assign({ ids: [id], again: true }, o)); await look(); }

    function waiting(o) {
      if (o.now) return step(o.now);
      return (o.state === "begun" ? T("Begun, goes on ", "Angefangen, weiter geht es ") : x.place ? T("In the queue, " + num(x.place) + " before it. Goes on ", "In der Warteschlange, " + num(x.place) + " davor. Weiter geht es ") : T("Next in the queue. Starts ", "Als Nächstes dran. Startet ")) +
        when(x) + ".";
    }
    function draw() {
      var o = x.entry, s = JSON.stringify([o && o.state, o && o.ended, o && !!o.now, x.place, x.interactive, x.on]);
      if (s === sig && line_) { line_.textContent = waiting(o); return; }
      sig = s; line_ = null;
      if (chart) { chart.stop(); chart = null; }
      kit.clear(root);
      if (o && (o.state === "waiting" || o.state === "begun")) return queued(o);
      if (o && o.state === "done") return done(o);
      if (x.interactive) return kit.add(root, h("p", null, T("This scene has a script that is not from Tag Review. It stays as it is.", "Diese Szene hat ein Skript, das nicht von Tag Review ist. Es bleibt, wie es ist.")));
      if (o) kit.add(root, [h("p", { class: "tgr-warn" }, T("That did not work: ", "Das hat nicht geklappt: "), why(o.err))]);
      kit.add(root, form(o ? T("Try again", "Nochmal versuchen") : T("Create the script", "Skript erstellen")));
    }
    function queued(o) {
      kit.add(root, [line_ = h("p", { text: waiting(o) }), h("div", { class: "tgr-chips" }, !x.on && button(T("Start now", "Jetzt starten"), "main", async function () { if (o.state === "waiting") await ask("first", { id: id }); await ask("go", { on: true }); await look(); }),
        button(T("Out of the queue", "Aus der Warteschlange"), "", async function () { await ask("drop", { ids: [id] }); await look(); }), all())]);
    }
    function all() { return h("a", { class: "tgr-b link", href: "/tag-review", onclick: function () { kit.store("tab", "funscripts"); S.tab = "funscripts"; } }, T("All funscripts", "Alle Funscripts")); }

    /* What to make, and for VR videos where to look. */
    function form(label) {
      var kinds = [["", T("find out by itself", "selbst herausfinden") + " (" + (x.guess ? "VR, " + vrText(x.guess) : T("ordinary video", "normales Video")) + ")"], ["no", T("ordinary video", "normales Video")]];
      [["sbs", "180"], ["sbs", "360"], ["tb", "180"], ["tb", "360"], ["mono", "180"], ["mono", "360"], ["sbs", "fish180"], ["sbs", "fish190"], ["sbs", "fish200"], ["sbs", "fish220"]].forEach(function (k) { kinds.push([k.join(), "VR, " + vrText({ layout: k[0], lens: k[1] })]); });
      var was = x.vr && x.vr !== "no" ? x.vr : x.found, kind = !x.vr ? "" : x.vr === "no" ? "no" : [x.vr.layout, x.vr.lens].join(), by = x.vr && x.vr.yaw !== undefined;
      var aim = { yaw: was && was.yaw !== undefined ? Math.round(was.yaw) : 0, pitch: was && was.pitch !== undefined ? Math.round(was.pitch) : -30, t: Math.round((x.dur || 0) / 3) }, box = h("div"), img = null, wait = 0;
      function lens() { var k = kind ? kind.split(",") : x.guess ? [x.guess.layout, x.guess.lens] : null; return kind === "no" || !k ? null : { layout: k[0], lens: k[1] }; }
      function vr() { var l = lens(); return kind === "no" ? "no" : !l || !kind && !by ? null : by ? Object.assign(l, { yaw: aim.yaw, pitch: aim.pitch }) : l; }
      function show() {
        clearTimeout(wait);
        wait = setTimeout(function () { var l = lens(); if (l) img.src = kit.base() + "/api/funscript.view?id=" + id + "&t=" + aim.t + "&layout=" + l.layout + "&lens=" + l.lens + "&yaw=" + aim.yaw + "&pitch=" + aim.pitch; }, 250);
      }
      function slide(k, label, lo, hi, text) {
        var out = h("output", { text: text(aim[k]) });
        return h("label", { class: "tgr-fslide" }, h("span", null, label), out, h("input", { type: "range", min: lo, max: hi, value: aim[k], oninput: function (e) { aim[k] = +e.target.value; out.textContent = text(aim[k]); show(); } }));
      }
      function fill() {
        kit.clear(box);
        if (!lens()) return;
        kit.add(box, h("div", { class: "tgr-form" }, kit.field(T("Where to look", "Blickrichtung"), kit.select(by ? "me" : "", [["", T("finds the best one by itself", "findet die beste selbst")], ["me", T("I set it", "ich stelle sie ein")]], function (v) { by = v === "me"; fill(); }))));
        if (!by) return;
        img = h("img", { class: "tgr-fview", alt: T("What the AI sees", "Was die KI sieht") });
        kit.add(box, [img, slide("yaw", T("Left and right", "Links und rechts"), -90, 90, function (v) { return v + "°"; }), slide("pitch", T("Down and up", "Runter und hoch"), -85, 60, function (v) { return v + "°"; }), slide("t", T("At", "Stelle"), 0, Math.max(1, Math.floor(x.dur || 1) - 1), mmss),
          h("p", { class: "tgr-dim" }, T("The action has to stay in this picture for the whole video.", "Was sich bewegt, muss das ganze Video über in diesem Bild bleiben."))]);
        show();
      }
      fill();
      return [h("p", null, T("For this video: ", "Für dieses Video: ") + work(x.cost, x.settings, x.begin, x.end) + guessed(x.measured) + "."),
        x.upright && h("p", { class: "tgr-warn" }, T("This video is upright. The AI has learned almost only from wide ones, so take a good look at the result.", "Dieses Video ist hochkant. Die KI hat fast nur aus breiten gelernt, schau dir das Ergebnis also genau an.")),
        h("div", { class: "tgr-form" }, kit.field(T("Kind of video", "Art des Videos"), kit.select(kind, kinds, function (v) { kind = v; by = by && v !== "no"; fill(); }))), box,
        h("div", { class: "tgr-chips" }, button(label, "main", function () { return add({ vr: vr() }); }, T("Starts ", "Startet ") + when(x)), button(T("Right now", "Jetzt gleich"), "", function () { return add({ vr: vr(), front: true, now: true }); }, T("Also by day, and while somebody is viewing Stash", "Auch tagsüber und während jemand Stash benutzt")), all()),
        h("p", { class: "tgr-dim" }, T("The script is saved next to the video. Stash and players find it there.", "Das Skript wird neben dem Video gespeichert. Dort finden es Stash und Player."))];
    }

    function done(o) {
      var i = o.info, late = i.shift, acts = (x.script || []).map(function (a) { return [a[0] + late, a[1]]; }).filter(function (a) { return a[0] >= 0; });
      function shift(ms) { return act("shift", { ms: ms }); }
      if (x.script) chart = curve(acts, x.conf, x.dur, seek);
      var strokes = acts.length / 2 / Math.max(1 / 60, (x.dur || 60) / 60), again = h("div");
      kit.add(root, [!x.interactive && h("p", { class: "tgr-warn" }, T("The script is no longer next to the video. ", "Das Skript liegt nicht mehr neben dem Video. "), x.script && button(T("Write it again", "Wieder hinschreiben"), "link", function () { return shift(late); })),
        chart && chart.el,
        h("p", null, many(i.points, T("point", "Punkt"), T("points", "Punkte")) + T(", about " + num(Math.round(strokes)) + " strokes a minute", ", etwa " + num(Math.round(strokes)) + " Hübe pro Minute") + (i.vr ? " · VR, " + vrText(i.vr) + T(", looks ", ", Blick ") + Math.round(i.vr.yaw) + "° / " + Math.round(i.vr.pitch) + "°" : "") + "."),
        h("p", null, sureText(i.sure) + ".", chart && chart.doubt.length > 0 && T(" Orange: below 50 %, take a look at these parts.", " Orange: unter 50 %, schau dir diese Stellen an.")),
        x.script && h("div", { class: "tgr-chips" }, h("span", { class: "tgr-lab self" }, T("Timing", "Zeitpunkt")), [-100, -20].map(function (n) { return button("−" + -n + " ms", "", function () { return shift(late + n); }, T("Everything earlier", "Alles früher")); }), h("b", { class: "tgr-n" }, (late > 0 ? "+" : "") + late + " ms"),
          [20, 100].map(function (n) { return button("+" + n + " ms", "", function () { return shift(late + n); }, T("Everything later", "Alles später")); })),
        h("div", { class: "tgr-chips tgr-fend" }, h("button", { class: "tgr-b", onclick: function () { if (again.firstChild) kit.clear(again); else kit.add(again, form(T("Make it again", "Neu erstellen"))); } }, T("Make it again …", "Neu erstellen …")),
          h("button", { class: "tgr-b danger", onclick: function () {
            kit.dialog(h("div", { class: "tgr-box" }, h("h3", null, T("Delete the script?", "Das Skript löschen?")), h("p", null, T("The file next to the video goes away. The video stays.", "Die Datei neben dem Video verschwindet. Das Video bleibt.")),
              h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", "data-focus": "1", onclick: close }, T("Cancel", "Abbrechen")), button(T("Delete", "Löschen"), "danger", async function () { await act("delete"); close(); }))));
            document.addEventListener("keydown", escape, true);
          } }, T("Delete …", "Löschen …")), all()), again]);
    }
    look();
    return function () { on = false; clearTimeout(t); if (chart) chart.stop(); };
  }

  // ------------------------------------------------------------ Stash's own pages
  var P = window.PluginApi, R = P && P.React, e = R && R.createElement;
  if (R && P.patch) {
    var B = P.libraries.Bootstrap, KEY = "tag-review-funscript";
    /* The menu hangs on the page's body (a new one whenever the toolbar changes), so the entry is put there from the list, which knows what is chosen. */
    var Entry = function (p) {
      var ids = p.ids ? Array.from(p.ids) : [], s = R.useState(null);
      R.useEffect(function () {
        function find() { s[1](document.querySelector(".scene-list-operations-dropdown")); }
        var o = new MutationObserver(find);
        o.observe(document.body, { childList: true });
        find();
        return function () { o.disconnect(); };
      }, []);
      if (!ids.length || !s[0]) return null;
      return P.ReactDOM.createPortal(e("a", { href: "#", role: "button", className: "dropdown-item bg-secondary text-white", onClick: function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        document.body.click();                                         // closes the menu
        choose(ids.map(Number));
      } }, T("Create funscripts…", "Funscripts erstellen …")), s[0]);
    };
    P.patch.after("SceneList", function (props) { return e(R.Fragment, null, arguments[arguments.length - 1], e(Entry, { ids: props.selectedIds })); });

    var Tab = function () {
      var ref = R.useRef(null);
      R.useEffect(function () { if (location.hash === "#funscript" && ref.current) ref.current.querySelector("a").click(); }, []);
      return e("div", { ref: ref, className: "nav-item" }, e(B.Nav.Link, { eventKey: KEY }, "Funscript"));
    };
    var Panel = function (p) {
      var ref = R.useRef(null), seek = R.useRef(null);
      seek.current = p.seek;
      R.useEffect(function () { return scene(ref.current, Number(p.id), function (t) { if (seek.current) seek.current(t); }); }, [p.id]);
      return e("div", { ref: ref, className: "tgr-fs" });
    };
    P.patch.before("ScenePage.Tabs", function (props) { return [Object.assign({}, props, { children: [].concat(props.children || [], [e(Tab, { key: KEY })]) })]; });
    P.patch.before("ScenePage.TabContent", function (props) {
      return [Object.assign({}, props, { children: [].concat(props.children || [], [e(B.Tab.Pane, { key: KEY, eventKey: KEY, mountOnEnter: true, unmountOnExit: true }, e(Panel, { id: props.scene.id, seek: props.setTimestamp }))]) })];
    });
  }
  return { load: load, page: page };
};
