/* Remote Control - the side of the TV: tells the phones what is on and does what they ask for.
 *
 * It works on a window with Stash or Stash TV in it. That is the frame inside the page for the TV (tv.html), or a normal page of Stash.
 * The host gives it a few functions: win() the window, go(path, instead) to open a page, say(icon, text, level), dark(on), ring(rect), point(x, y).
 * What is on the page is known by the parts in parts.js. */
(function () {
  "use strict";
  var R = window.StashRemote, T = R.T, L = R.link;
  if (R.screen) return;
  var S = R.screen = { on: false, host: null, phones: {}, last: null, later: [], sleep: null, black: false, small: false }, ticker = 0;
  var TV = S.TV = "/plugin/stash-tv/assets/app/";

  S.name = function () { return R.keep("name") || R.device(); };
  S.fill = function () { var f = R.keep("fill"); return f === null ? S.host.shell : f; };
  /* The window we look at, or null while it loads or shows something that is not ours. */
  S.win = function () { try { var w = S.host.win(); return w && w.document && w.document.body && w.location.origin === location.origin ? w : null; } catch (e) { return null; } };
  S.path = function (w) { w = w || S.win(); return w ? w.location.pathname : ""; };
  S.agent = function (w) { w = w || S.win(); return w && w.StashRemote && w.StashRemote.agent || null; };
  S.say = function (icon, en, de, level) { S.host.say(icon, de === undefined ? en : T(en, de), level); };

  // ------------------------------------------------------------ start and end
  S.start = function (host) {
    S.host = host; S.on = true;
    clearInterval(ticker); ticker = setInterval(tick, 200);
    return L.start(host.id).then(function () { L.send("tv", card()); });
  };
  S.stop = function () { if (!S.on) return; S.on = false; clearInterval(ticker); L.send("gone"); S.phones = {}; setTimeout(function () { if (!S.on) L.stop(); }, 700); };
  function card() { return { name: S.name(), shell: !!S.host.shell, v: R.version }; }
  S.renamed = function () { if (S.on) L.send("tv", card()); };

  L.on.hi = function (d, from) { if (S.on) L.send("tv", card(), from); };
  L.on.on = function (d, from) {                            // "I am here", every few seconds
    if (!S.on) return;
    var fresh = !S.phones[from];
    S.phones[from] = { name: d.name, at: Date.now(), stk: !!d.stk };
    if (d.now && !fresh) push(true);
    if (fresh) { push(true); if (S.host.phones) S.host.phones(); S.say("phone", d.name + T(" is connected", " ist verbunden")); }
  };
  L.on.off = function (d, from) { if (S.on && S.phones[from]) { delete S.phones[from]; if (S.host.phones) S.host.phones(); } };
  L.on.do = function (d, from) {
    if (!S.on) return;
    var g = S.phones[from]; if (g) g.at = Date.now();
    S.do(d.n, d.v === null ? undefined : d.v);
  };

  // ------------------------------------------------------------ what is on
  S.state = function () {
    var w = S.win(), s = { v: R.version, name: S.name(), host: location.hostname, shell: !!S.host.shell, full: !!(document.fullscreenElement || S.host.shell && innerHeight >= screen.height - 2), fill: S.fill(), kind: "wait" }, E;
    if (S.black) s.dark = true;
    if (S.gate && S.gate()) s.gate = true;
    if (/(?:^|; )beta_safe=1/.test(document.cookie)) s.safe = true;
    if ((E = engine(w)) && E.devices.length) s.stk = { run: !!E.run, on: !!E.any };
    if (S.sleep) s.sleep = S.sleep.end ? { end: true } : { left: Math.max(0, Math.round((S.sleep.at - Date.now()) / 60000)) };
    if (!w) return s;
    s.kind = "page"; s.at = w.location.pathname + w.location.search; s.title = w.document.title;
    S.parts.forEach(function (p) { if (p.see) try { p.see(s, w, w.document); } catch (e) { if (S.debug) console.error("Remote:", p, e); } });
    return s;
  };

  var last = { key: "", at: 0, t: 0 }, stk = { key: "", at: 0 };
  function push(now) {
    var s = S.state(), p = s.play, t = p ? p.t : 0, key, time = Date.now(), drift;
    if (p) p.t = 0;
    key = JSON.stringify(s);
    drift = p && last.play ? Math.abs(t - last.t - (last.on ? (time - last.at) / 1000 * (p.rate || 1) : 0)) : 0;
    if (!now && key === last.key && drift < 0.8 && time - last.at < 9000) return;
    if (p) p.t = Math.round(t * 100) / 100;
    last = { key: key, at: time, t: t, play: !!p, on: p && p.on && !p.wait };
    S.last = s;
    L.send("st", s, "", "st");
  }
  function soon() { push(); setTimeout(push, 120); setTimeout(push, 450); setTimeout(push, 1100); }

  function tick() {
    var now = Date.now(), n = 0, k, g, w = S.win();
    for (k in S.phones) { g = S.phones[k]; if (now - g.at > 25000) { delete S.phones[k]; lost(g); if (S.host.phones) S.host.phones(); } else n++; }
    if (w) S.parts.forEach(function (p) { if (p.tick) try { p.tick(w, w.document, now); } catch (e) { if (S.debug) console.error("Remote:", p, e); } });
    if (S.sleep && S.sleep.at && now > S.sleep.at) night();
    if (n && L.up) { push(); stroker(w, now); }
  }
  // ------------------------------------------------------------ Stroker, if it is there: its own remote page shows and presses what we pass on
  function engine(w) { w = w || S.win(); return w && w.Stroker && w.Stroker.engine && w.Stroker.engine.state ? w.Stroker.engine : null; }
  S.engine = engine;
  function stroker(w, now) {
    var k, want = false, E = engine(w), s, key;
    for (k in S.phones) want = want || S.phones[k].stk;
    if (!want || !E) return;
    s = E.state(); key = JSON.stringify(s).replace(/"(x|done|real)":[\d.]+/g, "");
    if (key === stk.key && now - stk.at < (s.moving ? 400 : 4000)) return;
    stk = { key: key, at: now };
    L.send("stk", s, "", "stk");
  }
  function lost(g) {                                        // a phone that drove a machine is gone: Stroker has a setting for that
    var E = engine();
    if (g.stk && E && E.options && E.options.remoteStop && E.run && !Object.keys(S.phones).some(function (k) { return S.phones[k].stk; })) { E.do("pause"); E.note = T("Paused, because the phone is gone.", "Angehalten, weil das Handy weg ist."); if (E.changed) E.changed(); }
  }

  // ------------------------------------------------------------ what the phones can ask for
  var DO = S.DO = {};
  S.do = function (n, v) {
    var i, p, w = S.win();
    if (S.black && n !== "dark" && n !== "stk") DO.dark(false);
    try {
      for (i = 0; i < S.parts.length; i++) { p = S.parts[i]; if (p.do && p.do[n] && (!p.here || w && p.here(w, w.document))) { if (w && p.do[n](v, w, w.document) !== false) return soon(); } }
      if (DO[n]) DO[n](v, w);
    } catch (e) { console.error("Remote:", n, e); }
    soon();
  };
  DO.go = function (path, w) {
    if (!/^\/(?![\/\\])/.test(path) || /^\/logout/.test(path)) return;                                // only pages of this Stash
    S.small = false;
    S.host.go(path);
  };
  DO.back = function (v, w) { if (w) w.history.back(); };
  DO.reload = function (v, w) { if (w) w.location.reload(); };
  DO.fill = function (on) { R.keep("fill", !!on); S.small = false; };
  DO.name = function (n) { R.keep("name", String(n).slice(0, 40)); S.renamed(); };
  DO.stk = function (o) { var E = engine(); if (E && o) E.do(o.n, o.v); };
  DO.hello = function () { S.say("tv", S.name()); };
  /* Black, silent and stopped, and with the next tap everything as before. */
  DO.dark = function (on) {
    on = on === undefined ? !S.black : !!on;
    if (on === S.black) return;
    var v = S.video && S.video();
    S.black = on;
    if (on) { S.wasOn = v && !v.get("paused"); if (v) v.pause(); if (S.slides) S.slides.run = false; } else if (S.wasOn && v) v.play();
    S.host.dark(on);
  };
  /* minutes, "end" (of this video) or 0 */
  DO.sleep = function (v) {
    S.sleep = v === "end" ? { end: true } : v > 0 ? { at: Date.now() + v * 60000 } : null;
    S.say("moon", S.sleep ? S.sleep.end ? T("Off after this video", "Aus nach diesem Video") : T("Off in ", "Aus in ") + v + " min" : T("Stays on", "Bleibt an"));
  };
  /* Good night: the sound fades out, then black. */
  function night() {
    var v = S.video && S.video(), from, n = 0, t;
    S.sleep = null;
    if (!v || v.get("paused")) return DO.dark(true);
    from = v.get("volume");
    t = setInterval(function () {
      n++;
      if (n < 20 && !S.black) return v.set("volume", from * (1 - n / 20), true);
      clearInterval(t);
      if (!S.black) DO.dark(true);
      S.wasOn = false;
      v.set("volume", from, true);
      push();
    }, 250);
  }
  S.night = night;
  /* Something was changed in Stash by the phone: the page here shows it, too. */
  DO.fresh = function (o, w) { var a = S.agent(w); if (a && a.fresh) a.fresh(o); };
})();
