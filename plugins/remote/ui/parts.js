/* Remote Control - what can be on the TV and how it is operated: pages that describe themselves, the image viewer, the video of a scene,
 * Stash TV, any other video, any other page. The first part that knows a command does it.
 *
 * A plugin describes its own page like this, and needs nothing else to be on the phone:
 *   (window.StashRemoteParts = window.StashRemoteParts || []).push({ see: function () { return description or null; }, do: function (name, value) { } });
 * What a description can contain is in docs/technical-overview.md. */
(function () {
  "use strict";
  var R = window.StashRemote, S = R.screen, T = R.T;
  if (S.parts) return;
  var parts = S.parts = [], want = null, PAGE;

  // ------------------------------------------------------------ a video: the player of Stash or Stash TV (video.js), or a plain <video>
  function wrap(o, el) {
    var js = typeof o.currentTime === "function", v = {
      o: o, el: el, js: js,
      get: function (k) { return js ? (typeof o[k] === "function" ? o[k]() : undefined) : o[k]; },
      set: function (k, x, once) {
        var keep = js && o.persistVolume && o.persistVolume();
        if (once && keep) { keep.enabled = false; clearTimeout(keep._rmt); keep._rmt = setTimeout(function () { keep.enabled = true; }, 900); }      // Stash does not remember this one
        if (js) o[k](x); else o[k] = x;
      },
      pause: function () { o.pause(); },
      play: function () {
        var r = o.play();
        if (r && r.catch) r.catch(function (e) {
          if (!e || e.name !== "NotAllowedError" || v.get("muted")) return;
          S.quiet = true;                                   // the browser wants a click on its page before it allows sound
          v.set("muted", true, true);
          r = o.play(); if (r && r.catch) r.catch(function () { });
        }); 
      }
    };
    return v;
  }
  var NOT = ".scene-card, .scene-marker-card, .wall-item, .image-card, .gallery-card, .preview, .scene-card-preview";
  S.video = function (w) {
    w = w || S.win();
    if (!w) return null;
    var d = w.document, el = d.getElementById("VideoJsPlayer") || d.querySelector(".MediaSlide.current-video .video-js"), p = el && el.player, best = null, most = w.innerWidth * w.innerHeight * 0.12;
    if (p && typeof p.currentTime === "function" && !(p.isDisposed && p.isDisposed())) return wrap(p, el);
    if (el) return null;
    d.querySelectorAll("video").forEach(function (x) {
      var r = x.getBoundingClientRect(), a = Math.max(0, Math.min(r.right, w.innerWidth) - Math.max(r.left, 0)) * Math.max(0, Math.min(r.bottom, w.innerHeight) - Math.max(r.top, 0));
      if (a > most && !x.closest(NOT)) { most = a; best = x; }
    });
    return best && wrap(best, best);
  };
  function play(v, id) {
    var from = v.js && id && v.o.currentSrc ? v.o.currentSrc() : "";
    if (from && from.indexOf("/scene/") > 0 && from.indexOf("/scene/" + id + "/") < 0) return { t: 0, d: 0, on: false, wait: true, vol: Math.round(v.get("volume") * 100), mute: !!v.get("muted"), rate: 1, loop: false };       // still the video before
    var t = v.get("currentTime"), d = v.get("duration"), ab, o = v.o, s = {
      t: isFinite(t) ? t || 0 : 0, d: isFinite(d) ? Math.round((d || 0) * 10) / 10 : 0, on: !v.get("paused") && !v.get("ended"),
      wait: v.js ? /vjs-(waiting|seeking)/.test(v.el.className) : v.el.readyState < 3 && !v.el.paused,
      vol: Math.round((v.get("volume") || 0) * 100), mute: !!v.get("muted"), rate: v.get("playbackRate") || 1, loop: !!v.get("loop")
    };
    if (S.quiet && s.mute) s.quiet = true; else S.quiet = false;
    if (v.js && o.abLoopPlugin && o.abLoopPlugin.getOptions) { ab = o.abLoopPlugin.getOptions(); if (ab && (ab.enabled || ab.start > 0)) s.ab = [ab.start || 0, ab.end || 0, !!ab.enabled]; }
    return s;
  }
  function extras(v, s) {                                   // subtitles and qualities
    var i, l = [], t = v.js && v.o.textTracks && v.o.textTracks(), m = v.js && v.o.sourceSelector && (v.o.sourceSelector() || {}).menu;
    for (i = 0; t && i < t.length; i++) if (t[i].kind === "captions" || t[i].kind === "subtitles") l.push({ l: t[i].label || t[i].language || String(i + 1), on: t[i].mode === "showing" });
    if (l.length) s.cc = l;
    if (m && m.items && m.items.length > 1) s.src = m.items.map(function (x) { return { l: (x.source || {}).label || "", on: !!x.isSelected }; });
  }
  function tell(v) { if (v.js && v.o.reportUserActivity) v.o.reportUserActivity(); }
  function vol(v, x) {
    x = R.clamp(x, 0, 1);
    v.set("volume", x);
    if (x > 0 && v.get("muted")) sound(v);
    S.say(x ? "loud" : "mute", Math.round(x * 100) + " %", undefined, x);
  }
  function sound(v) {                                       // on again, unless the browser stops the video for it
    var was = !v.get("paused");
    v.set("muted", false);
    setTimeout(function () { if (was && v.get("paused")) v.play(); }, 120);
  }
  /* The click the browser has been waiting for: it brings the sound, and does not stop the video as a click on it would. */
  S.listen = function (d) {
    d.addEventListener("click", function (e) {
      var v = S.quiet && e.isTrusted && S.video();
      if (!v) return;
      e.preventDefault(); e.stopImmediatePropagation(); S.quiet = false;
      sound(v); S.say("loud", Math.round(v.get("volume") * 100) + " %", undefined, v.get("volume"));
    }, true);
  };
  function seek(v, t) {
    var d = v.get("duration") || 0;
    t = R.clamp(t, 0, d ? Math.max(0, d - 0.2) : t);
    v.set("currentTime", t);
    tell(v);
    S.say(null, R.time(t) + (d ? " / " + R.time(d) : ""), undefined, d ? t / d : undefined);
  }
  var AIM = null;                                           // several skips in quick succession add up, although the video is not there yet
  function skip(v, s) {
    var now = Date.now(), from = AIM && now - AIM.at < 700 && AIM.o === v.o ? AIM.t : v.get("currentTime") || 0;
    AIM = { o: v.o, at: now, t: R.clamp(from + s, 0, v.get("duration") || 1e9) };
    seek(v, AIM.t);
  }
  var VIDEO = {
    toggle: function (v) { if (v.get("paused") || v.get("ended")) v.play(); else v.pause(); tell(v); },
    play: function (v) { v.play(); }, pause: function (v) { v.pause(); tell(v); },
    seek: function (v, t) { AIM = null; seek(v, +t || 0); }, skip: function (v, s) { skip(v, +s || 0); },
    vol: function (v, x) { vol(v, x / 100); }, louder: function (v, x) { vol(v, Math.round((v.get("volume") || 0) * 100 + x) / 100); },
    mute: function (v, on) { on = on === undefined ? !v.get("muted") : on; if (on) v.set("muted", true); else sound(v); S.say(on ? "mute" : "loud", on ? T("Sound off", "Ton aus") : Math.round(v.get("volume") * 100) + " %", undefined, on ? 0 : v.get("volume")); },
    rate: function (v, x) { v.set("playbackRate", R.clamp(+x || 1, 0.1, 4)); S.say("speed", (+x || 1) + "×"); },
    loop: function (v, on) { v.set("loop", !!on); S.say("loop", on ? T("Repeats this video", "Wiederholt dieses Video") : T("Repeat off", "Wiederholen aus")); },
    ab: function (v, what) {
      var p = v.o.abLoopPlugin, o, t = v.get("currentTime");
      if (!p || !p.setOptions) return;
      o = Object.assign({}, p.getOptions());
      if (what === "a") { o.start = t; o.end = false; o.enabled = false; } else if (what === "b" && t > (o.start || 0)) { o.end = t; o.enabled = true; } else { o.start = 0; o.end = false; o.enabled = false; }
      p.setOptions(o);
      S.say("loop", what === "a" ? T("Loop from ", "Schleife ab ") + R.time(t) : o.enabled ? R.time(o.start) + " – " + R.time(o.end) : T("Loop off", "Schleife aus"));
    },
    part: function (v, r) { var p = v.o.abLoopPlugin; seek(v, r[0]); if (p && p.setOptions) p.setOptions(Object.assign({}, p.getOptions(), { start: r[0], end: r[1], enabled: true })); v.play(); },
    cc: function (v, i) { var t = v.o.textTracks(), k, n = -1; for (k = 0; k < t.length; k++) if (t[k].kind === "captions" || t[k].kind === "subtitles") { n++; t[k].mode = n === i ? "showing" : "disabled"; } },
    src: function (v, i) { var m = v.o.sourceSelector && v.o.sourceSelector().menu; if (m && m.items[i]) m.items[i].handleClick(); }
  };
  function videoCommands(here) {
    var o = {};
    Object.keys(VIDEO).forEach(function (k) { o[k] = function (x, w) { var v = S.video(w); if (!v) return false; VIDEO[k](v, x); }; });
    return Object.assign(o, here);
  }
  /* A video that was asked for has to run, also if the browser refuses the sound. */
  function start(scene, t, auto) { want = { scene: String(scene), t: t || 0, at: Date.now(), auto: auto }; }
  S.sceneOf = function (w) {
    w = w || S.win();
    if (!w) return "";
    var m = /^\/scenes\/(\d+)/.exec(w.location.pathname), s;
    if (m) return m[1];
    s = w.document.querySelector(".MediaSlide.current-video");
    return s ? s.getAttribute("data-scene-id") || "" : "";
  };
  function care(w, now) {
    if (!want) return;
    var v = S.video(w), wait = now - want.at;
    if (wait > 15000) { want = null; return; }
    if (!v || S.sceneOf(w) !== want.scene || wait < 600 || !(v.get("duration") > 0 || v.get("paused"))) return;
    if (want.auto) { auto(w, true); want.auto = false; }
    if (want.t && Math.abs(v.get("currentTime") - want.t) > 2 && v.get("duration") > want.t) { v.set("currentTime", want.t); want.t = 0; }
    if (!v.get("paused")) { want = null; return; }
    if (wait > 1200) { v.play(); want.at = now - 600; want.n = (want.n || 0) + 1; if (want.n > 4) want = null; }
  }

  // ------------------------------------------------------------ 1. pages of plugins that describe themselves
  function described(w) {
    var l = w.StashRemoteParts || [], i, c;
    for (i = 0; i < l.length; i++) { try { c = l[i] && l[i].see && l[i].see(); } catch (e) { c = null; } if (c) return { part: l[i], card: c }; }
    return null;
  }
  function press(w, x) { var c = described(w); if (!c || !x || !x.do) return false; c.part.do(x.do, x.v); }
  /* A dialog or a menu of Stash that is open comes before everything: the arrows stay in it, and "back" closes it. The phone says so if it is a dialog. */
  function dialog(d) { var l = d.querySelectorAll(".modal.show, .dropdown-menu.show, .popover.show"); return l[l.length - 1] || null; }
  /* What closes a dialog and does nothing else: its x, "Cancel", or the only button it has (Stash's release notes ignore Escape and have nothing but that). */
  function closer(m) {
    var l = m.querySelectorAll(".modal-footer button");
    return m.querySelector(".modal-header .close, .modal-footer .btn-secondary") || (l.length === 1 ? l[0] : null);
  }
  parts.push({
    here: function (w, d) { return !!dialog(d); },
    see: function (s, w, d) {
      var m = dialog(d), t;
      if (!m || !m.classList.contains("modal")) return;
      t = m.querySelector(".modal-header"); t = t ? t.textContent.trim().slice(0, 60) : "";
      s.hint = { hint: t ? T("On the TV, this is open: ", "Am Fernseher ist offen: ") + t : T("A dialog is open on the TV.", "Am Fernseher ist ein Dialog offen."), do: "rmt-close", label: T("Close", "Schließen") };
    },
    do: {
      back: function (x, w, d) { var m = dialog(d), b = m.classList.contains("modal") && closer(m); if (b) b.click(); else key(w, "Escape"); },
      card: function (x, w, d) { if (!x || x.do !== "rmt-close") return false; this.back(x, w, d); },
      arrow: function (dir, w, d) { PAGE.arrow(dir, w, d); }, ok: function (x, w) { PAGE.ok(x, w); }
    }
  });
  parts.push({
    here: function (w) { return !!described(w); },
    see: function (s, w) { var c = described(w); if (!c) return; if (c.card.hint) s.hint = s.hint || c.card; else { s.kind = "card"; s.card = c.card; } },
    do: {
      card: function (x, w) { return press(w, x); },
      arrow: function (dir, w) { var c = described(w), s = c && c.card.swipe && c.card.swipe[dir]; return s ? press(w, s) : false; },
      ok: function (x, w) { var c = described(w); return c && c.card.main ? press(w, c.card.main) : false; },
      back: function (x, w) { var c = described(w); return c && c.card.back ? press(w, c.card.back) : false; }
    }
  });

  // ------------------------------------------------------------ 2. the image viewer
  function box(d) { return d.querySelector(".Lightbox"); }
  function look(d) {
    var b = box(d), a = b && b.querySelector(".Lightbox-footer a.image-link"), m = a && /\/images\/(\d+)/.exec(a.getAttribute("href")), n = b && b.querySelector(".Lightbox-header-indicator b"), k = n && /(\d+)\D+(\d+)/.exec(n.textContent.replace(/[.,\u00a0\u202f']/g, ""));
    return b && { id: m ? m[1] : "", i: k ? +k[1] : 1, n: k ? +k[2] : 1 };
  }
  var slides = S.slides = { run: false, every: R.keep("every") || 8, at: 0, id: "" };
  function turn(w, by) { slides.at = Date.now(); key(w, by > 0 ? "ArrowRight" : "ArrowLeft", w.document.body); }
  parts.push({
    here: function (w, d) { return !!box(d); },
    see: function (s, w, d) { var i = look(d); if (i) { s.kind = "images"; slides.open = true; s.img = { id: i.id, i: i.i, n: i.n, run: slides.run, every: slides.every }; } else if (slides.open) slides.open = slides.run = false; },
    tick: function (w, d, now) {
      var i = slides.run && !S.black && look(d), v, wait;
      if (!i) return;
      if (i.id !== slides.id) { slides.id = i.id; slides.at = now; }
      v = d.querySelector(".Lightbox-carousel video");
      wait = Math.max(slides.every, v && v.duration > 0 && v.duration < 120 ? v.duration : 0);
      if (now - slides.at > wait * 1000) turn(w, 1);
    },
    do: {
      next: function (x, w) { turn(w, 1); }, prev: function (x, w) { turn(w, -1); },
      slides: function (on) { slides.run = on === undefined ? !slides.run : !!on; slides.at = Date.now(); S.say(slides.run ? "play" : "pause", slides.run ? T("Slideshow, every ", "Diashow, alle ") + slides.every + " s" : T("Slideshow stopped", "Diashow angehalten")); },
      toggle: function (x, w) { this.slides(); },
      arrow: function (dir, w) { if (dir === "left" || dir === "right") turn(w, dir === "right" ? 1 : -1); else return false; },
      ok: function () { this.slides(); },
      back: function (x, w, d) { var b = box(d).querySelector('[title="Close Lightbox"]'); slides.run = false; if (b) b.click(); else key(w, "Escape", d.body); }
    }
  });
  S.DO.every = function (n) { slides.every = R.clamp(+n || 8, 1, 600); R.keep("every", slides.every); slides.at = Date.now(); };
  /* {filter, sort, dir, q, start, run}: opens the viewer with these pictures. While Stash is still building its page it can miss that, so it is asked again. */
  S.DO.images = function (o, w) {
    var asked = 0, end = Date.now() + 15000, mine = S.asked = {}, old = w && box(w.document), b;
    function open() {
      var a = S.agent(), w = S.win(), b = w && box(w.document), now = Date.now();
      if (mine !== S.asked || now > end || asked && b && b !== old) return;
      if (!old && a && a.images && a.ready && !/^\/plugin\//.test(S.path()) && now - asked > 2500) { asked = now; slides.run = o.run !== false; slides.at = now + 1500; slides.id = ""; a.images(o); }
      if (old && !old.isConnected) old = null;
      setTimeout(open, 120);
    }
    if (old) { b = old.querySelector('[title="Close Lightbox"]'); if (b) b.click(); }
    else if (!S.agent(w) || /^\/plugin\//.test(S.path(w)) || S.host.shell && !/^\/remote/.test(S.path(w))) S.host.go("/remote");
    setTimeout(open, 60);
  };

  // ------------------------------------------------------------ 3. the video of a scene, with Stash's own queue behind it
  function onScene(w) { return /^\/scenes\/\d+/.test(w.location.pathname); }
  /* Stash's queue: a list of scenes stands in the address, of a filter Stash loads a part. */
  function line(w) {
    var a = S.agent(w), p = a && a.page, id = S.sceneOf(w), q = new URLSearchParams(w.location.search), ids = q.getAll("qs"), auto = p ? !!p.continuePlaylist : q.get("continue") === "true", filter = !ids.length && q.has("qfp");
    if (filter && p && p.queueScenes) ids = p.queueScenes.map(function (x) { return x.id; });
    if (ids.indexOf(id) < 0) return { ids: [id], i: 0, before: 0, more: false, auto: auto, wait: filter };
    return { ids: ids, i: ids.indexOf(id), before: filter ? (p.queueStart || 1) - 1 : 0, more: filter && !!p.queueHasMoreScenes, auto: auto };
  }
  function goesOn() { return R.keep("auto") !== false; }
  function url(id, ids, t) { return "/scenes/" + id + "?" + ids.map(function (x) { return "qs=" + x; }).join("&") + "&autoplay=true&continue=" + goesOn() + (t ? "&t=" + t : ""); }
  function auto(w, on) { var a = S.agent(w); if (a && a.page && a.page.setContinuePlaylist && a.page.continuePlaylist !== on) a.page.setContinuePlaylist(on); }
  function jump(w, id) {                                    // to another one of the queue
    var l = line(w), k = l.ids.indexOf(id), q = new URLSearchParams(w.location.search);
    if (q.has("qfp")) q.set("qfp", Math.floor((l.before + k) / 40) + 1);
    q.set("autoplay", "true"); q.set("continue", String(l.auto)); q.delete("t");
    S.host.go("/scenes/" + id + "?" + q.toString(), true); start(id);
  }
  function relist(w, ids) { var id = S.sceneOf(w); if (ids.indexOf(id) < 0) ids.unshift(id); S.host.go(url(id, ids), true); if (goesOn()) auto(w, true); }
  function cut(l) { return l.ids.slice(Math.max(0, l.i - 20), l.i + 120); }
  function moved(ids, o) { var k; ids = ids.filter(function (x) { return x !== String(o.id); }); k = o.before ? ids.indexOf(String(o.before)) : -1; ids.splice(k < 0 ? ids.length : k, 0, String(o.id)); return ids; }
  function insert(w, o, n) {
    var l = line(w), p = (S.agent(w) || {}).page, ids, k;
    if (l.wait && (n || 0) < 25) { setTimeout(function () { insert(w, o, (n || 0) + 1); }, 120); return; }                  // Stash is still loading it
    function put() {
      l = line(w); ids = cut(l).filter(function (x) { return x === l.ids[l.i] || o.ids.indexOf(x) < 0; });
      k = o.next ? ids.indexOf(l.ids[l.i]) + 1 : ids.length;
      relist(w, ids.slice(0, k).concat(o.ids, ids.slice(k)));
    }
    if (l.more && l.ids.length - l.i < 20 && p && p.onQueueMoreScenes) Promise.resolve(p.onQueueMoreScenes()).then(function () { setTimeout(put, 100); }, put); else put();
  }
  parts.push({
    here: function (w) { return onScene(w); },
    see: function (s, w) {
      var v = S.video(w), l;
      if (!onScene(w)) return;
      if (s.kind === "page") s.kind = "video";
      l = line(w);
      s.play = v ? play(v, S.sceneOf(w)) : { t: 0, d: 0, on: false, none: true };
      s.play.scene = S.sceneOf(w); s.play.small = S.small || !S.fill();
      if (v) extras(v, s.play);
      s.line = { ids: l.ids.slice(Math.max(0, l.i - 3), l.i + 60), i: Math.min(3, l.i), at: l.before + l.i, more: l.more || l.ids.length > l.i + 60, auto: l.auto };
    },
    tick: function (w, d, now) {
      var on = onScene(w) && S.fill() && !S.small && !!S.video(w), v;
      if (!onScene(w)) S.small = false;
      if (on && ring.box) { ring.box = ring.el = null; S.host.ring(null); }
      if (d.documentElement.classList.contains("rmt-fill") !== on) { d.documentElement.classList.toggle("rmt-fill", on); w.dispatchEvent(new w.Event("resize")); }
      care(w, now);
      if (S.sleep && S.sleep.end && (v = S.video(w)) && v.get("duration") > 0 && v.get("duration") - v.get("currentTime") < 5.5 && !v.get("paused")) S.night();
    },
    do: videoCommands({
      next: function (x, w) { var v = S.video(w), b = v && v.o.skipButtons && v.o.skipButtons(), l = line(w), p = (S.agent(w) || {}).page; if (l.i + 1 < l.ids.length) return jump(w, l.ids[l.i + 1]); if (!l.more) return; if (b && b.onNext) b.onNext(); else if (p) p.onQueueNext(); start(""); },
      prev: function (x, w) { var v = S.video(w), b = v && v.o.skipButtons && v.o.skipButtons(), l = line(w), p = (S.agent(w) || {}).page; if (v && (v.get("currentTime") > 8 || !(l.i || l.before))) return seek(v, 0); if (l.i) return jump(w, l.ids[l.i - 1]); if (b && b.onPrevious) b.onPrevious(); else if (p) p.onQueuePrevious(); start(""); },
      mix: function (x, w) { var l = line(w), rest = l.ids.slice(l.i + 1), i, k, y; for (i = rest.length - 1; i > 0; i--) { k = Math.floor(Math.random() * (i + 1)); y = rest[i]; rest[i] = rest[k]; rest[k] = y; } relist(w, l.ids.slice(Math.max(0, l.i - 20), l.i + 1).concat(rest)); },
      jump: function (id, w) { if (line(w).ids.indexOf(String(id)) < 0) S.DO.open({ id: id }, w); else jump(w, String(id)); },
      drop: function (id, w) { var l = line(w); relist(w, cut(l).filter(function (x) { return x !== String(id); })); },
      place: function (o, w) { relist(w, moved(cut(line(w)), o)); },
      add: function (o, w) { insert(w, { ids: o.ids.map(String), next: o.next }); },
      auto: function (on, w) { R.keep("auto", !!on); auto(w, !!on); },
      arrow: function (dir, w) {
        var v = S.video(w);
        if (!v || S.small || !S.fill()) return false;
        if (dir === "left" || dir === "right") skip(v, dir === "right" ? 10 : -10); else VIDEO.louder(v, dir === "up" ? 5 : -5);
      },
      ok: function (x, w) { var v = S.video(w); if (!v || S.small || !S.fill()) return false; VIDEO.toggle(v); },
      back: function (x, w) { if (S.small || !S.fill() || !S.video(w)) return false; S.small = true; },
      fill: function (on) { R.keep("fill", !!on); S.small = false; }
    })
  });

  // ------------------------------------------------------------ 4. Stash TV
  function onTV(w) { return w.location.pathname.indexOf(S.TV) === 0; }
  function slide(d) { return d.querySelector(".MediaSlide.current-video"); }
  S.act = function (w, id) { ["press", "release"].forEach(function (k) { w.dispatchEvent(new w.CustomEvent("stash-tv-gamepad-action", { detail: { kind: k, actionIds: [id] } })); }); };
  /* Stash TV asks Stash for its videos page by page. Listening to that is the way to know what comes next. */
  S.hook = function (w) {
    if (w._rmt) return;
    w._rmt = { key: "", list: [], marker: false };
    var f = w.fetch;
    w.fetch = function (u, o) {
      var r = f.apply(this, arguments), b;
      if (!o || typeof o.body !== "string" || o.body.indexOf("ForTv") < 0) return r;
      try { b = JSON.parse(o.body); } catch (e) { return r; }
      if (!/^Find(FullScenes|SceneMarkers)ForTv$/.test(b.operationName)) return r;
      return r.then(function (x) {                          // read it here and pass it on: the app cancels the request as soon as it has its answer, and a copy with it
        if (!x.ok) return x;
        return x.text().then(function (t) {
          try { feed(w._rmt, b.variables || {}, JSON.parse(t).data || {}); } catch (e) { /* then without "what comes next" */ }
          return new w.Response(t, { status: x.status, statusText: x.statusText, headers: x.headers });
        });
      });
    };
  };
  function feed(m, v, d) {
    var f = v.filter || {}, key = JSON.stringify([f.q, f.sort, f.direction, v.scene_filter, v.scene_marker_filter, v.ids]), at = ((f.page || 1) - 1) * (f.per_page || 0), l = d.findScenes ? d.findScenes.scenes : (d.findSceneMarkers || {}).scene_markers;
    if (!l) return;
    if (key !== m.key) { m.key = key; m.list = []; }
    m.marker = !d.findScenes; m.n = (d.findScenes || d.findSceneMarkers).count;
    l.forEach(function (x, i) { m.list[at + i] = m.marker ? "m" + x.id + ":" + x.scene.id : x.id; });
  }
  function coming(w, n) {                                   // the next ones of the feed
    var s = slide(w.document), m = w._rmt, i, at = s ? +s.getAttribute("data-index") : 0, out = [];
    for (i = at + 1; m && i < m.list.length && out.length < n; i++) if (m.list[i]) out.push(m.list[i]);
    return out;
  }
  /* To a later video: Stash TV only knows "next" and "back". If many come at once, it can lose one (its own scrolling interferes), and it passes over places
   * that show nothing. So look where it has come to rest, and go on from there. */
  var goal = null;
  function place(w) { var s = slide(w.document); return s ? +s.getAttribute("data-index") : -1; }
  function steps(w) { var at = place(w), i; if (at >= 0) for (i = Math.abs(goal.at - at); i > 0; i--) S.act(w, at < goal.at ? "next" : "previous"); }
  function arrive(w, now) {
    var at = place(w);
    if (at !== goal.was) { goal.was = at; goal.since = now; }                                          // it still moves
    else if (now - goal.since > 400) { if (at === goal.at || ++goal.n > 5) goal = null; else { goal.since = now; steps(w); } }
  }
  function tv(ids, t) { goal = null; S.host.go(S.TV + "?" + ids.map(function (x) { return "qs=" + x; }).join("&") + "&scene=" + ids[0]); start(ids[0], t); }
  function takeLater(w) { var l = S.later.splice(0); tv(l.concat(coming(w, 100).filter(function (x) { return !/^m/.test(x) && l.indexOf(x) < 0; }))); }
  parts.push({
    here: function (w) { return onTV(w); },
    see: function (s, w, d) {
      if (!onTV(w)) return;
      var e = slide(d), v = e && S.video(w), p, m = w._rmt, i;
      s.kind = "tv";
      if (!e) { s.wait = true; return; }
      s.play = v ? play(v, e.getAttribute("data-scene-id")) : { t: 0, d: 0, on: false, wait: true };
      s.play.scene = e.getAttribute("data-scene-id");
      if (s.play.ab) { if (s.play.ab[2]) s.play.loop = true; else delete s.play.ab; }                     // that is how it repeats a video
      i = +e.getAttribute("data-index"); p = m && m.list[i];
      if (m && m.marker && p) s.play.marker = /^m(\d+)/.exec(p)[1];
      s.line = { ids: [p || s.play.scene].concat(S.later, coming(w, 40)), i: 0, at: i, mine: S.later.length, n: m ? m.n : 0, auto: true };
      if (v) extras(v, s.play);
      if (d.querySelector(".GuideOverlay, [class*=GuideOverlay]")) s.guide = true;
    },
    tick: function (w, d, now) {
      var v;
      if (!onTV(w)) return;
      S.hook(w); care(w, now);
      if (goal) arrive(w, now);
      v = (S.later.length || S.sleep) && S.video(w);
      if (!v || v.get("paused") || !(v.get("duration") > 0)) return;
      if (S.later.length && v.get("duration") - v.get("currentTime") < 0.45) return takeLater(w);
      if (S.sleep && S.sleep.end && v.get("duration") - v.get("currentTime") < 5.5) S.night();
    },
    do: videoCommands({
      next: function (x, w) { goal = null; if (S.later.length) takeLater(w); else S.act(w, "next"); },
      prev: function (x, w) { goal = null; S.act(w, "previous"); },
      act: function (id, w) { S.act(w, String(id)); },
      loop: function (on, w) { S.act(w, "toggle-looping"); },
      jump: function (id, w) {
        var k = S.later.indexOf(String(id)), m = w._rmt, i = m ? m.list.indexOf(String(id), place(w) + 1) : -1;
        if (k >= 0) { S.later.unshift(S.later.splice(k, 1)[0]); return takeLater(w); }
        if (i >= 0) { goal = { at: i, was: -1, since: 0, n: 0 }; steps(w); }
      },
      drop: function (id) { S.later = S.later.filter(function (x) { return x !== String(id); }); },
      place: function (o) { S.later = moved(S.later, o); },
      add: function (o) { var l = o.ids.map(String); S.later = S.later.filter(function (x) { return l.indexOf(x) < 0; }); S.later = o.next ? l.concat(S.later) : S.later.concat(l); },
      auto: function () { },
      arrow: function (dir, w) { var v = S.video(w); goal = null; if (dir === "up" || dir === "down") S.act(w, dir === "down" ? "next" : "previous"); else if (v) skip(v, dir === "right" ? 10 : -10); },
      ok: function (x, w, d) { var v = S.video(w), b = d.querySelector("[class*=GuideOverlay] button"); if (b) b.click(); else if (v) VIDEO.toggle(v); }
    })
  });
  /* Play this now: {id, t, ids: what comes after it, how: "tv" for Stash TV}. What was next stays next. */
  S.DO.open = function (o, w) {
    var on = w && onTV(w), id = String(o.id), l, rest = (o.ids || []).map(String);
    if (!o.ids && w) { if (on) rest = S.later.splice(0).concat(coming(w, 100).filter(function (x) { return !/^m/.test(x); })); else if (onScene(w)) { l = line(w); rest = cut({ ids: l.ids, i: l.i }).slice(Math.min(20, l.i) + 1); } }
    rest = rest.filter(function (x) { return x !== id; });
    if (o.how ? o.how === "tv" : on) tv([id].concat(rest), o.t);
    else { S.small = false; S.host.go(url(id, [id].concat(rest), o.t), w && onScene(w)); start(id, o.t, goesOn()); }
  };
  S.DO.add = function (o, w) { S.DO.open({ id: o.ids[0], ids: o.ids.slice(1) }, w); };                  // nothing is running, so it starts right away
  S.DO.tv = function (q) { S.later = []; S.host.go(S.TV + (q ? "?" + q : "")); };

  // ------------------------------------------------------------ 5. any other video
  parts.push({
    here: function (w) { return !!S.video(w); },
    see: function (s, w) { var v = !s.play && S.video(w); if (v) { s.play = play(v); s.play.other = true; } },
    do: videoCommands()
  });

  // ------------------------------------------------------------ 6. every page: pointer, arrows, text
  var CODES = { ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40, Enter: 13, Escape: 27, " ": 32, Backspace: 8, Delete: 46, Tab: 9, PageUp: 33, PageDown: 34, Home: 36, End: 35 };
  function key(w, k, el) {
    var d = w.document, c = CODES[k] || String(k).toUpperCase().charCodeAt(0), ok = true;
    el = el || (d.activeElement && d.activeElement !== d.body ? d.activeElement : d.body);
    ["keydown", "keyup"].forEach(function (t) { var e = new w.KeyboardEvent(t, { key: k, code: k.length === 1 ? "Key" + k.toUpperCase() : k, keyCode: c, which: c, bubbles: true, cancelable: true }); if (!el.dispatchEvent(e) && t === "keydown") ok = false; });
    return ok;
  }
  var pt = { x: 0, y: 0, on: false, over: null, at: 0 };
  function mouse(w, type, el, more) {
    var P = /^pointer/.test(type) && w.PointerEvent ? w.PointerEvent : w.MouseEvent;
    el.dispatchEvent(new P(type, Object.assign({ bubbles: true, cancelable: true, view: w, clientX: pt.x, clientY: pt.y, screenX: pt.x, screenY: pt.y, pointerId: 1, isPrimary: true, pointerType: "mouse", detail: 1 }, more || {})));
  }
  function under(w) { return w.document.elementFromPoint(pt.x, pt.y) || w.document.body; }
  function hover(w) {
    var el = under(w);
    if (el !== pt.over) { if (pt.over && pt.over.isConnected) { mouse(w, "pointerout", pt.over, { relatedTarget: el }); mouse(w, "mouseout", pt.over, { relatedTarget: el }); } mouse(w, "pointerover", el, { relatedTarget: pt.over }); mouse(w, "mouseover", el, { relatedTarget: pt.over }); pt.over = el; }
    mouse(w, "pointermove", el); mouse(w, "mousemove", el);
  }
  function click(w, el) {
    var f = el.closest("a[href], button, input, select, textarea, [tabindex], label, summary");
    ["pointerdown", "mousedown"].forEach(function (t) { mouse(w, t, el, { button: 0, buttons: 1 }); });
    if (f && f.focus) f.focus({ preventScroll: true }); else if (w.document.activeElement && w.document.activeElement.blur) w.document.activeElement.blur();
    ["pointerup", "mouseup"].forEach(function (t) { mouse(w, t, el, { button: 0 }); });
    if (el.click) el.click(); else mouse(w, "click", el, { button: 0 });
  }
  function scroller(w, el, dx, dy) {
    for (; el && el !== w.document.body && el !== w.document.documentElement; el = el.parentElement) {
      if (dy && el.scrollHeight > el.clientHeight + 4 && /auto|scroll/.test(w.getComputedStyle(el).overflowY)) return el;
      if (dx && el.scrollWidth > el.clientWidth + 4 && /auto|scroll/.test(w.getComputedStyle(el).overflowX)) return el;
    }
    return w;
  }
  /* The things one can go to with the arrows. A card counts once, with its main link. */
  var THINGS = "a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], [role=tab], [tabindex='0']", CARDS = ".card, .wall-item, .grid-card, .react-photo-gallery--gallery > div > *, .tgr-tile";
  function shown(w, el) { var c = w.getComputedStyle(el); return c.visibility !== "hidden" && c.display !== "none" && +c.opacity > 0.05 && c.pointerEvents !== "none"; }
  function things(w, d) {
    var top = dialog(d) || d, seen = [], out = [];
    top.querySelectorAll(THINGS).forEach(function (el) {
      var c = el.closest(CARDS), x = el, r;
      if (c && top.contains(c)) { if (seen.indexOf(c) >= 0) return; seen.push(c); x = c.querySelector("a[href]") || el; r = c.getBoundingClientRect(); } else r = el.getBoundingClientRect();
      if (r.width < 6 || r.height < 6 || el.disabled || r.bottom < -w.innerHeight || r.top > w.innerHeight * 2 || !shown(w, x)) return;
      out.push({ el: x, box: c || el, r: r, card: !!c });
    });
    return out;
  }
  var ring = { box: null, el: null, at: 0, r: null };
  function step(w, d, dir) {
    same(w);
    var all = things(w, d), H = w.innerHeight, cards = all.filter(function (x) { return x.card && x.r.top > 40 && x.r.top < H * 0.8; }), from = ring.box ? ring.box.getBoundingClientRect() : null, best = null, low = 1e9, side = dir === "left" || dir === "right", sign = dir === "right" || dir === "down" ? 1 : -1;
    if (from && (from.bottom < 0 || from.top > H || !from.width)) from = null;
    (from || !cards.length ? all : cards).forEach(function (x) {        // the first press goes to the first card, if there are any
      var r = x.r, along, off, score;
      if (x.box === ring.box) return;
      if (!from) { if (r.bottom < 60 || r.top < 0 || r.bottom > H + r.height / 2) return; score = r.top * 3 + r.left; }              // the first one: at the top left, below the menu
      else {
        along = side ? (sign > 0 ? r.left - from.right : from.left - r.right) : (sign > 0 ? r.top - from.bottom : from.top - r.bottom);
        if (along < -(side ? Math.min(r.width, from.width) : Math.min(r.height, from.height)) * 0.4) return;
        if (sign * ((side ? r.left + r.right : r.top + r.bottom) - (side ? from.left + from.right : from.top + from.bottom)) <= 2) return;
        off = side ? Math.max(0, r.top - from.bottom, from.top - r.bottom) + Math.abs(r.top + r.bottom - from.top - from.bottom) * 0.12 : Math.max(0, r.left - from.right, from.left - r.right) + Math.abs(r.left + r.right - from.left - from.right) * 0.12;
        score = Math.max(0, along) + off * (side ? 4 : 2.2);
      }
      if (score < low) { low = score; best = x; }
    });
    if (!best) { if (!side) w.scrollBy({ top: sign * H * 0.6, behavior: "smooth" }); return; }
    ring.box = best.box; ring.el = best.el; ring.at = Date.now();
    if (best.r.top < 70 || best.r.bottom > H - 40) best.box.scrollIntoView({ block: "center", behavior: "smooth" });
    show(w);
  }
  function show(w) {
    same(w);
    var r = ring.box && Date.now() - ring.at < 12000 ? ring.box.getBoundingClientRect() : null;
    S.host.ring(r && r.width ? r : null);
    if (r) ring.r = r; else ring.box = ring.el = null;
  }
  /* Some pages draw themselves anew and replace what the frame is around. Then it goes on with the thing at the same place. */
  function same(w) {
    var here = ring.box && ring.box.ownerDocument === w.document, o = ring.r, x;
    if (!ring.box || here && ring.box.isConnected) return;
    x = here && o && things(w, w.document).filter(function (y) { return Math.abs(y.r.left - o.left) + Math.abs(y.r.top - o.top) + Math.abs(y.r.width - o.width) < 16; })[0];
    ring.box = x ? x.box : null; ring.el = x ? x.el : null;
  }
  function label(d, el) {
    var l = el.getAttribute("aria-label") || el.placeholder || el.title || "", x;
    if (!l && el.id) { x = d.querySelector('label[for="' + (window.CSS && CSS.escape ? CSS.escape(el.id) : el.id) + '"]'); l = x ? x.textContent : ""; }
    if (!l) { x = el.closest("label"); l = x ? x.textContent : ""; }
    return (l || el.name || "").trim().slice(0, 60);
  }
  function typing(d) {
    var el = d.activeElement;
    if (!el || el.readOnly || el.disabled) return null;
    if (el.tagName === "SELECT" || el.tagName === "TEXTAREA") return el;
    return el.tagName === "INPUT" && !/^(checkbox|radio|button|submit|range|file|color|reset|image|hidden)$/.test(el.type) ? el : null;
  }
  function fillIn(w, el, x) {
    var P = el.tagName === "SELECT" ? w.HTMLSelectElement : el.tagName === "TEXTAREA" ? w.HTMLTextAreaElement : w.HTMLInputElement;
    Object.getOwnPropertyDescriptor(P.prototype, "value").set.call(el, x);
    el.dispatchEvent(new w.Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  }
  parts.push({
    see: function (s, w, d) {
      var el = typing(d), o;
      if (!el || s.card && s.card.ask || S.black) return;
      o = { label: label(d, el), value: el.value };
      if (el.type === "password") { o.secret = true; o.value = ""; }
      if (el.tagName === "SELECT") { o.list = Array.prototype.slice.call(el.options, 0, 200).map(function (x) { return [x.value, x.text]; }); o.label = o.label || T("Choice", "Auswahl"); }
      if (el.type === "number") o.number = true;
      if (el.tagName === "TEXTAREA") o.long = true;
      s.type = o;
    },
    tick: function (w, d, now) {
      if (ring.box) show(w);
      if (pt.on && now - pt.at > 6000) { pt.on = false; S.host.point(null); }
    },
    do: PAGE = {
      move: function (v, w) {
        if (!pt.on && !pt.at) { pt.x = w.innerWidth / 2; pt.y = w.innerHeight / 2; }
        pt.x = R.clamp(pt.x + v[0], 0, w.innerWidth - 2); pt.y = R.clamp(pt.y + v[1], 0, w.innerHeight - 2);
        pt.on = true; pt.at = Date.now(); ring.box = null; S.host.ring(null); S.host.point(pt.x, pt.y);
        hover(w);
      },
      tap: function (v, w) { if (!pt.on) return S.do("ok"); pt.at = Date.now(); S.host.point(pt.x, pt.y, true); click(w, under(w)); },
      scroll: function (v, w) { if (!pt.at) { pt.x = w.innerWidth / 2; pt.y = w.innerHeight / 2; } scroller(w, under(w), v[0], v[1]).scrollBy(v[0], v[1]); },
      arrow: function (dir, w, d) { var el = typing(d); if (el && el.blur) el.blur(); pt.on = false; S.host.point(null); step(w, d, dir); },
      ok: function (v, w) { same(w); var el = ring.el; if (!el) return step(w, w.document, "down"); ring.at = Date.now(); if (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) && typing({ activeElement: el })) el.focus(); else click(w, el); },
      key: function (k, w) { key(w, String(k)); },
      text: function (v, w, d) { var el = typing(d); if (el && el.type !== "password") fillIn(w, el, String(v)); },
      enter: function (v, w, d) { var el = typing(d); if (el && key(w, "Enter", el) && el.form && el.tagName === "INPUT") { if (el.form.requestSubmit) el.form.requestSubmit(); } },
      leave: function (v, w, d) { var el = typing(d); if (el) el.blur(); }
    }
  });
  S.key = key;
})();
