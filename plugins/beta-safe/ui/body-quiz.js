/* Body Quiz - match body parts to performers. Part of Beta Safe (plain JS, no build step).
 *
 * Everything runs in the Beta Safe helper (/beta-safe-api/game/...). Pictures come
 * as random tokens, answers are checked by the helper.
 */
(function () {
  "use strict";

  var ROUTE = "/body-quiz";
  var BASE = "/beta-safe-api/";
  var TITLE = "Body Quiz";
  var NAV_LABEL = "Game";
  var LS = { player: "bq-player", preset: "bq-preset", tab: "bq-tab" };

  // ---------------------------------------------------------------- utils
  function h(tag, attrs) {
    var el = document.createElement(tag);
    attrs = attrs || {};
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
      else if (k.indexOf("on") === 0 && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else if (k === "selected") el.selected = !!v;
      else el.setAttribute(k, v === true ? "" : v);
    });
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }
  function append(el, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) { child.forEach(function (c) { append(el, c); }); return; }
    el.appendChild(typeof child === "string" || typeof child === "number" ? document.createTextNode(String(child)) : child);
  }
  function clear(el) { while (el && el.firstChild) el.removeChild(el.firstChild); return el; }
  function url(path) { return path.charAt(0) === "/" ? path : BASE + path; }
  function rnd(a) { return a[Math.floor(Math.random() * a.length)]; }
  function debounce(fn, ms) { var t; return function () { var a = arguments, s = this; clearTimeout(t); t = setTimeout(function () { fn.apply(s, a); }, ms); }; }
  function pct(a, b) { return b ? Math.round(100 * a / b) + " %" : "-"; }
  function fmtDate(ts) { return ts ? new Date(ts * 1000).toLocaleString() : "-"; }
  function cap(s) { s = String(s || ""); return s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, " "); }
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } }

  async function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", credentials: "same-origin", headers: {} };
    if (opts.form) { init.body = opts.form; }
    else if (opts.body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
    var res = await fetch(BASE + path, init);
    var type = res.headers.get("Content-Type") || "";
    if (type.indexOf("json") < 0) {
      if (!res.ok) throw new Error(res.status === 404 ? "not found" : "HTTP " + res.status);
      throw new Error("NO_HELPER");
    }
    var json = await res.json();
    if (!res.ok) throw new Error(json.error || ("HTTP " + res.status));
    return json;
  }

  function setCookie(name, value) {
    document.cookie = name + "=" + encodeURIComponent(value) + "; path=/; max-age=315360000; SameSite=Lax";
  }
  function getCookie(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : "";
  }
  function revealScene(id) {     // Beta Safe blocks scene streams unless revealed
    var ids = getCookie("beta_safe_reveal").split(".").filter(function (x) { return x && x !== String(id); });
    ids.push(String(id));
    setCookie("beta_safe_reveal", ids.slice(-30).join("."));
  }

  // ---------------------------------------------------------------- state
  var Q = {
    root: null, tab: lsGet(LS.tab) || "play", msg: null, meta: null, presets: [], players: [],
    playerId: parseInt(lsGet(LS.player) || "0", 10) || 0, presetId: lsGet(LS.preset) || "",
    editing: null, poolInfo: null, stickers: [], stories: [], storyEdit: null, stats: null, board: null,
    game: null, helperMissing: false
  };

  function flash(kind, text) { Q.msg = { kind: kind, text: text }; render(); if (kind !== "error") setTimeout(function () { if (Q.msg && Q.msg.text === text) { Q.msg = null; render(); } }, 4000); }

  async function loadBase() {
    try {
      var r = await Promise.all([api("game/meta"), api("game/presets"), api("game/players"), api("game/stickers")]);
      Q.meta = r[0]; Q.presets = r[1].presets; Q.players = r[2].players; Q.stickers = r[3].stickers;
      if (!Q.presets.some(function (p) { return p.id === Q.presetId; })) Q.presetId = Q.presets.length ? Q.presets[0].id : "";
      if (!Q.players.some(function (p) { return p.id === Q.playerId; })) Q.playerId = Q.players.length ? Q.players[0].id : 0;
      Q.helperMissing = false;
    } catch (e) {
      if (e.message === "NO_HELPER") Q.helperMissing = true;
      else Q.msg = { kind: "error", text: e.message };
    }
    render();
    refreshPoolInfo();
  }

  function preset() { return Q.presets.filter(function (p) { return p.id === Q.presetId; })[0] || null; }
  function partName(k) { return Q.meta && Q.meta.parts[k] ? Q.meta.parts[k].name : cap(k); }

  // --------------------------------------------------------------- render
  var TABS = [["play", "Play"], ["presets", "Presets"], ["stats", "Stats"], ["board", "Leaderboard"],
    ["stories", "Strip stories"], ["stickers", "Stickers & effects"]];

  function render() {
    if (!Q.root) return;
    if (Q.game) { renderGame(); return; }
    clear(Q.root);
    append(Q.root, h("div", { class: "bq-head" }, h("h2", {}, "Body Quiz"),
      h("ul", { class: "nav nav-tabs bq-tabs" }, TABS.map(function (t) {
        return h("li", { class: "nav-item" }, h("a", {
          class: "nav-link" + (Q.tab === t[0] ? " active" : ""), href: "#",
          onclick: function (ev) { ev.preventDefault(); Q.tab = t[0]; lsSet(LS.tab, t[0]); Q.msg = null; render(); onTab(); }
        }, t[1]));
      }))));
    if (Q.msg) append(Q.root, h("div", { class: "alert alert-" + (Q.msg.kind === "error" ? "danger" : "success") }, Q.msg.text));
    if (Q.helperMissing) {
      append(Q.root, h("div", { class: "alert alert-warning" },
        "Body Quiz runs in the Beta Safe helper. Open Stash through the helper (port 9998) - see the Beta Safe page."));
      return;
    }
    if (!Q.meta) { append(Q.root, h("p", {}, "Loading...")); return; }
    var body = h("div", { class: "bq-body" });
    append(Q.root, body);
    ({ play: renderPlay, presets: renderPresets, stats: renderStats, board: renderBoard, stories: renderStories,
      stickers: renderStickers })[Q.tab](body);
  }

  function onTab() {
    if (Q.tab === "stats") loadStats();
    if (Q.tab === "board") loadBoard();
    if (Q.tab === "stories") loadStories();
    if (Q.tab === "presets" && !Q.editing) editPreset(Q.presetId);
    if (Q.tab === "play") refreshPoolInfo();
  }

  // ------------------------------------------------------------------ play
  function playerPicker(onchange) {
    var sel = h("select", { class: "form-control form-control-sm bq-inline", onchange: function (ev) {
      Q.playerId = parseInt(ev.target.value, 10) || 0; lsSet(LS.player, Q.playerId); if (onchange) onchange();
    } }, h("option", { value: "0" }, "- guest (not saved) -"), Q.players.map(function (p) {
      return h("option", { value: p.id, selected: p.id === Q.playerId }, p.name + "  (level " + p.level + ")");
    }));
    var input = h("input", { class: "form-control form-control-sm bq-inline", placeholder: "new player" });
    return h("span", { class: "bq-row-inline" }, sel, input,
      h("button", { class: "btn btn-secondary btn-sm", onclick: async function () {
        if (!input.value.trim()) return;
        try {
          var p = await api("game/players", { method: "POST", body: { name: input.value } });
          Q.players = (await api("game/players")).players; Q.playerId = p.id; lsSet(LS.player, p.id); render();
        } catch (e) { flash("error", e.message); }
      } }, "Add"));
  }

  var refreshPoolInfo = debounce(async function (settings) {
    var p = settings || preset();
    if (!p) return;
    try { Q.poolInfo = await api("game/pool-info", { method: "POST", body: p }); }
    catch (e) { Q.poolInfo = { error: e.message }; }
    var el = Q.root && Q.root.querySelector(".bq-poolinfo");
    if (el) el.replaceWith(poolInfoEl());
  }, 300);

  function poolInfoEl() {
    var pi = Q.poolInfo;
    var text = !pi ? "counting..." : pi.error ? pi.error :
      pi.performers + " performers, " + pi.pictures + " pictures match";
    return h("span", { class: "bq-poolinfo badge " + (pi && pi.performers >= 2 ? "badge-success" : "badge-warning") }, text);
  }

  function renderPlay(body) {
    var p = preset();
    var ready = Q.meta.ready || {};
    var parts = Object.keys(ready.parts || {}).map(function (k) {
      var e = ready.parts[k].exposed || { images: 0, performers: 0 };
      return h("span", { class: "badge badge-secondary mr-1 mb-1" }, partName(k) + ": " + e.images + " pics / " + e.performers + " perf.");
    });
    append(body, h("div", { class: "card bq-card" }, h("div", { class: "card-body" },
      h("div", { class: "bq-row" }, h("label", {}, "Player "), playerPicker(function () { render(); })),
      h("div", { class: "bq-presets" }, Q.presets.map(function (x) {
        return h("div", { class: "bq-preset" + (x.id === Q.presetId ? " active" : ""), onclick: function () {
          Q.presetId = x.id; lsSet(LS.preset, x.id); Q.poolInfo = null; render(); refreshPoolInfo();
        } }, h("div", { class: "bq-preset-name" }, x.name),
          h("div", { class: "bq-preset-mode" }, (Q.meta.modes[x.mode] || x.mode) +
            (x.wrapper !== "none" ? " · " + cap(x.wrapper) : "") + (x.practice ? " · practice" : "")),
          h("div", { class: "bq-preset-parts" }, x.parts.map(partName).join(", ")));
      })),
      p && p.mode === "story" ? storyPicker(p) : null,
      h("div", { class: "bq-row mt-3" },
        h("button", { class: "btn btn-primary btn-lg bq-start", disabled: !p, onclick: function () { startGame({ preset_id: Q.presetId }); } }, "▶ Start"),
        h("button", { class: "btn btn-secondary ml-2", onclick: function () { Q.tab = "presets"; editPreset(Q.presetId); render(); } }, "Edit preset"),
        poolInfoEl(),
        Q.playerId ? null : h("span", { class: "text-muted ml-2" }, "Guest games are not saved."))
    )));
    append(body, h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, "Pictures ready for the game"),
      h("div", { class: "card-body" }, parts.length ? parts : h("p", {},
        "No usable pictures yet. Run 'Detect game pictures only' on the Tasks page (and tag performers on your images)."),
        h("p", { class: "text-muted small mt-2" }, (ready.indexed || 0) + " images indexed, " + (ready.with_performers || 0) +
          " with performers. Last sync: " + fmtDate(ready.last_sync) + "."))));
  }

  function storyPicker(p) {
    if (!Q.stories.length) loadStories(true);
    return h("div", { class: "bq-row mt-2" }, h("label", {}, "Story "),
      h("select", { class: "form-control form-control-sm bq-inline", onchange: function (ev) { Q.storyId = parseInt(ev.target.value, 10); } },
        Q.stories.map(function (s) {
          if (!Q.storyId) Q.storyId = p.story_id || s.id;
          return h("option", { value: s.id, selected: s.id === Q.storyId }, s.name + " (" + s.steps + " steps)");
        })),
      Q.stories.length ? null : h("span", { class: "text-muted" }, "No stories yet - create one under 'Strip stories'."));
  }

  // ----------------------------------------------------------------- game
  async function startGame(body) {
    body = Object.assign({ player_id: Q.playerId }, body);
    if (Q.storyId) body.story_id = Q.storyId;
    try {
      var res = await api("game/start", { method: "POST", body: body });
      Q.game = { s: res.settings, state: res.session, round: res.round, sid: res.session.id, phase: "question",
        result: null, summary: null, picked: null, pairs: {}, sel: null, hints: [], zoom: 0, back: Q.tab };
      if (!res.round) await nextRound();
      Sound.unlock();
      render();
    } catch (e) { flash("error", e.message); }
  }

  async function nextRound() {
    var g = Q.game;
    if (!g) return;
    try {
      var res = await api("game/s/" + g.sid + "/next", { method: "POST", body: {} });
      g.state = res.state || g.state;
      if (!res.round) { g.phase = "summary"; g.summary = res.summary || g.summary; render(); return; }
      g.round = res.round; g.phase = "question"; g.result = null; g.picked = null; g.pairs = {}; g.sel = null;
      g.hints = []; g.zoom = 0; g.names = [];
      render();
    } catch (e) { flash("error", e.message); Q.game = null; render(); }
  }

  async function sendAnswer(body) {
    var g = Q.game;
    if (!g || g.phase !== "question" || g.sending) return;
    g.sending = true;
    stopTimers();
    try {
      var res = await api("game/s/" + g.sid + "/answer", { method: "POST", body: body });
      g.result = res; g.state = res.state; g.phase = "feedback"; g.sending = false;
      if (res.summary) g.summary = res.summary;
      render();
      feedbackFx(res);
    } catch (e) { g.sending = false; flash("error", e.message); }
  }

  async function endGame() {
    var g = Q.game;
    if (!g) return;
    stopTimers();
    if (g.phase === "summary") { Q.game = null; render(); return; }
    try {
      var res = await api("game/s/" + g.sid + "/end", { method: "POST", body: {} });
      g.summary = res.summary; g.state = res.state; g.phase = "summary";
    } catch (e) { Q.game = null; }
    render();
  }

  var T = { timer: null, zoom: null, auto: null, attack: null };
  function stopTimers() { cancelAnimationFrame(T.timer); clearInterval(T.zoom); clearTimeout(T.auto); clearInterval(T.attack); }

  function renderGame() {
    var g = Q.game;
    stopTimers();
    clear(Q.root);
    var wrap = h("div", { class: "bq-game" + (g.state.on_fire ? " bq-fire" : "") });
    append(Q.root, wrap);
    append(wrap, topBar(g));
    var main = h("div", { class: "bq-main" + (g.state.story ? " bq-with-story" : "") });
    append(wrap, main);
    if (g.state.story) append(main, storyPanel(g.state.story));
    var stage = h("div", { class: "bq-stage" });
    append(main, stage);
    if (g.phase === "summary") append(stage, summaryView(g));
    else if (g.round) append(stage, questionView(g));
    if (g.phase === "question") startTimers(g, wrap);
    if (g.phase === "feedback" && !g.summary) {
      var auto = g.s.auto_next;
      if (auto) T.auto = setTimeout(nextRound, auto * 1000 + (g.result && g.result.correct ? 0 : 1200));
    }
  }

  function topBar(g) {
    var st = g.state;
    var items = [h("span", { class: "bq-stat" }, h("b", {}, st.score), " pts")];
    items.push(h("span", { class: "bq-stat" + (st.on_fire ? " bq-hot" : "") }, (st.on_fire ? "🔥 " : "⚡ ") + st.streak, st.best_streak ? h("small", {}, " best " + st.best_streak) : null));
    if (st.lives !== null && st.lives !== undefined) items.push(h("span", { class: "bq-stat bq-lives" }, "❤".repeat(Math.max(0, st.lives)) + "♡".repeat(Math.max(0, (g.s.lives || 0) - st.lives))));
    if (st.shields) items.push(h("span", { class: "bq-stat" }, "🛡 " + st.shields));
    if (st.time_left !== null && st.time_left !== undefined) items.push(h("span", { class: "bq-stat bq-attack", "data-left": st.time_left }, "⏱ " + Math.ceil(st.time_left) + " s"));
    else if (st.rounds) items.push(h("span", { class: "bq-stat" }, "Question " + Math.min(st.round, st.rounds) + " / " + st.rounds));
    else items.push(h("span", { class: "bq-stat" }, "Question " + st.round));
    if (st.level) items.push(h("span", { class: "bq-stat" }, "Level " + (st.level + 1)));
    return h("div", { class: "bq-top" }, h("span", { class: "bq-title" }, g.s.name), items,
      h("button", { class: "btn btn-sm btn-outline-light ml-auto", onclick: endGame }, g.phase === "summary" ? "Close" : "End game"));
  }

  function storyPanel(story) {
    var m = story.media;
    var media = null;
    if (m && m.kind === "image") media = h("img", { class: "bq-story-media", src: url(m.url) });
    else if (m && m.kind === "video") {
      revealScene(m.scene_id);
      var v = h("video", { class: "bq-story-media", src: m.url, autoplay: true, loop: !m.end, playsinline: true });
      v.muted = !(Q.game && Q.game.s.story_sound);
      v.addEventListener("loadedmetadata", function () { if (m.start) v.currentTime = m.start; });
      if (m.end) v.addEventListener("timeupdate", function () { if (v.currentTime >= m.end) v.currentTime = m.start || 0; });
      media = v;
    } else media = h("div", { class: "bq-story-empty" }, "…");
    var levels = [];
    for (var lv = story.top; lv >= story.bottom; lv--) {
      levels.push(h("div", { class: "bq-ladder-step" + (lv === story.level ? " current" : "") + (lv > 0 ? " up" : lv < 0 ? " down" : ""),
        title: lv === story.top ? "win" : lv === story.bottom ? "lose" : String(lv) },
        lv === story.top ? "🏆" : lv === story.bottom ? "💀" : ""));
    }
    return h("div", { class: "bq-story" }, h("div", { class: "bq-story-name" }, story.name),
      h("div", { class: "bq-story-box" }, media, h("div", { class: "bq-ladder" }, levels)),
      story.result ? h("div", { class: "bq-story-result " + story.result }, story.result === "win" ? "You won!" : "You lost!") : null);
  }

  function imgEl(src, cls, onclick) {
    var img = h("img", { class: cls || "bq-img", src: url(src), draggable: "false", onclick: onclick });
    img.addEventListener("error", function () { img.classList.add("bq-img-error"); });
    // the natural size lets CSS enlarge small cutouts on big screens (at most 3x, see body-quiz.css)
    img.addEventListener("load", function () {
      img.style.setProperty("--nw", img.naturalWidth + "px");
      img.style.setProperty("--nh", img.naturalHeight + "px");
      img.classList.add("loaded");
    });
    return img;
  }

  function perfThumb(p, show) {
    return show && p.image ? h("img", { class: "bq-perf-img", src: p.image, loading: "lazy" }) : null;
  }

  function questionView(g) {
    var r = g.round;
    var fb = g.phase === "feedback" ? g.result : null;
    var box = h("div", { class: "bq-q bq-q-" + r.type + (fb ? " bq-answered" : "") });
    var timer = r.limit && !fb ? h("div", { class: "bq-timer" }, h("div", { class: "bq-timer-bar" })) : null;
    append(box, timer);
    // Two parts: the pictures (vis) and the controls / result (side). Wide screens show them
    // side by side (CSS container query on .bq-stage), narrow ones stacked.
    var vis = h("div", { class: "bq-vis" });
    var side = h("div", { class: "bq-side" });
    append(box, h("div", { class: "bq-split" }, vis, side));

    if (r.type === "who") {
      var img = imgEl(r.images[0] + (g.zoom ? "?zoom=" + g.zoom : ""), "bq-img bq-img-main");
      append(vis, h("div", { class: "bq-imgwrap" }, img, fb ? favButton(r.images[0]) : null));
      if (fb) append(side, feedbackView(g));
      else if (r.text) append(side, textAnswer(g));
      else append(side, h("div", { class: "bq-choices" }, (r.choices || []).map(function (c, i) {
        return h("button", { class: "btn btn-secondary bq-choice", onclick: function () { sendAnswer({ performer_id: c.id }); } },
          perfThumb(c, g.s.show_performer_img), h("span", {}, h("kbd", {}, i + 1), " " + c.name));
      })));
      if (!fb && r.hints) append(side, h("div", { class: "bq-hints" },
        g.hints.map(function (t) { return h("span", { class: "badge badge-info mr-1" }, t); }),
        h("button", { class: "btn btn-sm btn-outline-info", onclick: askHint }, "Hint (costs points)")));
    } else if (r.type === "match") {
      var grid = h("div", { class: "bq-grid" });
      r.images.forEach(function (src, i) {
        var assigned = g.pairs[i];
        var name = assigned ? (r.choices.filter(function (c) { return String(c.id) === String(assigned); })[0] || {}).name : "";
        var cls = "bq-cell" + (g.sel === i ? " sel" : "");
        if (fb) {
          var right = fb.solution.pairs[i];
          cls += String(assigned) === String(right.id) ? " right" : " wrong";
          name = (name || "-") + (String(assigned) === String(right.id) ? "" : " → " + right.name);
        }
        append(grid, h("div", { class: cls, onclick: fb ? null : function () { g.sel = i; render(); } },
          imgEl(src), h("div", { class: "bq-cell-label" }, name || "click, then pick a name")));
      });
      append(vis, grid);
      if (!fb) {
        append(side, h("div", { class: "bq-choices" }, r.choices.map(function (c) {
          var used = Object.keys(g.pairs).some(function (k) { return String(g.pairs[k]) === String(c.id); });
          return h("button", { class: "btn bq-choice " + (used ? "btn-outline-secondary" : "btn-secondary"), onclick: function () { giveName(c.id); } },
            perfThumb(c, g.s.show_performer_img), h("span", {}, c.name));
        })));
        append(side, h("button", { class: "btn btn-primary mt-2 bq-check", disabled: Object.keys(g.pairs).length < r.images.length,
          onclick: checkPairs }, "Check"));
      } else append(side, feedbackView(g));
    } else if (r.type === "find" || r.type === "odd") {
      if (r.type === "find" && r.performer) append(vis, h("div", { class: "bq-perf-card" },
        perfThumb(r.performer, g.s.show_performer_img), h("div", {}, "Which one is ", h("b", {}, r.performer.name), "'s?")));
      if (r.type === "odd") append(vis, h("div", { class: "bq-ask" }, "Three are from the same performer. Which one is not?"));
      var grid2 = h("div", { class: "bq-grid" });
      r.images.forEach(function (src, i) {
        var cls = "bq-cell";
        if (fb) {
          if (i === fb.solution.answer.index) cls += " right";
          else if (i === g.picked) cls += " wrong";
        }
        append(grid2, h("div", { class: cls, onclick: fb ? null : function () { g.picked = i; sendAnswer({ index: i }); } },
          h("kbd", { class: "bq-kbd" }, i + 1), imgEl(src),
          fb && fb.solution.performers ? h("div", { class: "bq-cell-label" }, fb.solution.performers[i].name) : null));
      });
      append(vis, grid2);
      if (fb) append(side, feedbackView(g));
      else append(side, h("div", { class: "bq-ask text-muted bq-side-hint" }, "Click a picture or press its number."));
    } else if (r.type === "same") {
      var pair = h("div", { class: "bq-grid bq-pair" }, r.images.map(function (src, i) {
        return h("div", { class: "bq-cell" }, imgEl(src),
          fb && fb.solution.performers ? h("div", { class: "bq-cell-label" }, fb.solution.performers[i].name) : null);
      }));
      append(vis, pair);
      if (!fb) append(side, h("div", { class: "bq-choices" },
        h("button", { class: "btn btn-success bq-choice", onclick: function () { sendAnswer({ same: true }); } }, h("kbd", {}, "S"), " Same performer"),
        h("button", { class: "btn btn-danger bq-choice", onclick: function () { sendAnswer({ same: false }); } }, h("kbd", {}, "D"), " Different")));
      else append(side, feedbackView(g));
    }
    return box;
  }

  async function askHint() {
    var g = Q.game;
    try {
      var hr = await api("game/s/" + g.sid + "/hint", { method: "POST", body: {} });
      g.hints.push(hr.hint);
      if (hr.zoom) g.zoom = hr.zoom;
      render();
    } catch (e) { flash("error", e.message); }
  }

  // "match": the name goes to the chosen picture, then the next one without a name is chosen
  function giveName(id) {
    var g = Q.game, r = g.round;
    function open() { return r.images.findIndex(function (_x, i) { return !g.pairs[i]; }); }
    if (g.sel === null || g.sel === undefined) g.sel = Math.max(0, open());
    Object.keys(g.pairs).forEach(function (k) { if (String(g.pairs[k]) === String(id)) delete g.pairs[k]; });
    g.pairs[g.sel] = id;
    g.sel = open() < 0 ? null : open();
    render();
  }
  function checkPairs() { sendAnswer({ pairs: Object.assign({}, Q.game.pairs) }); }

  function textAnswer(g) {
    var input = h("input", { class: "form-control form-control-lg bq-text", placeholder: "Type the name and press Enter", autocomplete: "off" });
    var list = h("div", { class: "bq-suggest" });
    var picked = null;
    var lookup = debounce(async function () {
      if (!g.s.autocomplete || input.value.trim().length < 1) { clear(list); return; }
      try {
        var res = await api("game/s/" + g.sid + "/names?q=" + encodeURIComponent(input.value));
        clear(list);
        res.names.forEach(function (n, i) {
          append(list, h("div", { class: "bq-suggest-item" + (i === 0 ? " active" : ""), onmousedown: function (ev) {
            ev.preventDefault(); sendAnswer({ performer_id: n.id });
          } }, n.name));
        });
        picked = res.names.length ? res.names[0] : null;
      } catch (e) { /* ignore */ }
    }, 150);
    input.addEventListener("input", function () { picked = null; lookup(); });
    input.addEventListener("keydown", function (ev) {
      var items = list.querySelectorAll(".bq-suggest-item");
      var cur = list.querySelector(".active");
      var idx = Array.prototype.indexOf.call(items, cur);
      if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && items.length) {
        ev.preventDefault();
        if (cur) cur.classList.remove("active");
        idx = (idx + (ev.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items[idx].classList.add("active");
        picked = { name: items[idx].textContent };
      } else if (ev.key === "Enter") {
        ev.preventDefault();
        if (g.s.autocomplete && cur) sendAnswer({ text: cur.textContent });
        else if (input.value.trim()) sendAnswer({ text: input.value });
      } else if (ev.key === "Escape") clear(list);
    });
    setTimeout(function () { input.focus(); }, 30);
    return h("div", { class: "bq-textwrap" }, input, list,
      h("div", { class: "text-muted small mt-1" }, g.s.autocomplete ? "Suggestions from the game's performers." : "No suggestions - spelling is forgiven a little."));
  }

  function favButton(src) {
    var tok = src.split("/").pop().split("?")[0];
    return h("button", { class: "btn btn-sm bq-fav", title: "Favourite: tag the picture 'Quiz ♥' in Stash", onclick: async function (ev) {
      var b = ev.currentTarget;
      try { var r = await api("game/fav/" + tok, { method: "POST", body: {} }); b.textContent = r.favorite ? "♥" : "♡"; b.classList.toggle("on", r.favorite); }
      catch (e) { flash("error", e.message); }
    } }, "♡");
  }

  function feedbackView(g) {
    var res = g.result;
    var ok = res.correct;
    var fb = g.s[ok ? "right" : "wrong"];
    var r = g.round;
    var box = h("div", { class: "bq-feedback " + (ok ? "ok" : "bad") });
    var msg = res.timeout ? "Time's up!" : (fb.message ? rnd(fb.messages) : (ok ? "Correct" : "Wrong"));
    if (r.type === "match" && !ok && res.fraction > 0) msg = Math.round(res.fraction * r.images.length) + " of " + r.images.length + " right";
    append(box, h("div", { class: "bq-bigmsg" + (fb.message ? " show" : "") }, msg));
    append(box, h("div", { class: "bq-points" }, (res.points ? "+" + res.points + " pts" : "0 pts") +
      (res.events.indexOf("comeback") >= 0 ? " (comeback bonus!)" : "")));
    var evs = res.events.map(eventText).filter(Boolean);
    if (evs.length) append(box, h("div", { class: "bq-events" }, evs.map(function (t) { return h("span", { class: "badge badge-warning mr-1" }, t); })));
    var sol = res.solution;
    if (fb.performer && (r.type === "who" || r.type === "find")) {
      var p = sol.performer;
      append(box, h("div", { class: "bq-answer" },
        g.s.show_performer_img ? h("img", { class: "bq-perf-img lg", src: "/performer/" + p.id + "/image" }) : null,
        h("div", {}, h("div", { class: "bq-answer-name" }, h("a", { href: "/performers/" + p.id, target: "_blank" }, p.name)),
          res.chosen ? h("div", { class: "text-muted" }, "You picked " + res.chosen.name) : null)));
    }
    if (g.summary) append(box, h("button", { class: "btn btn-primary btn-lg", onclick: function () { g.phase = "summary"; render(); } }, "Results"));
    else append(box, h("button", { class: "btn btn-primary btn-lg bq-next", onclick: nextRound }, g.s.auto_next ? "Next (auto)" : "Next ⏎"));
    var extra = h("div", { class: "bq-reveal" });
    if (res.reveal && res.reveal.length && r.type !== "match") {
      append(extra, res.reveal.map(function (src) {
        return h("a", { href: url(src), target: "_blank" }, h("img", { class: "bq-reveal-img", src: url(src), loading: "lazy" }));
      }));
    }
    if (res.clip) {
      var v = h("video", { class: "bq-clip", src: url(res.clip), autoplay: true, muted: true, loop: true, playsinline: true });
      v.muted = true;
      v.addEventListener("error", function () { v.remove(); });
      append(extra, v);
    }
    if (extra.childNodes.length) append(box, extra);
    return box;
  }

  function eventText(e) {
    var m = /^milestone_(\d+)$/.exec(e);
    if (m) return m[1] + " in a row!";
    return { on_fire: "🔥 On fire - double points!", fire_out: "Fire's out", shield_gained: "🛡 Shield earned",
      shield_used: "🛡 Shield used - streak saved", life_gained: "❤ Extra life", life_lost: "Life lost",
      comeback: "Comeback!", story_up: "⬆ Story level up", story_down: "⬇ Story level down",
      story_win: "🏆 Story won", story_lose: "💀 Story lost" }[e] || null;
  }

  function startTimers(g, wrap) {
    var r = g.round;
    var start = performance.now();
    if (r.limit) {
      var bar = wrap.querySelector(".bq-timer-bar");
      var step = function () {
        var left = 1 - (performance.now() - start) / (r.limit * 1000);
        if (bar) { bar.style.width = Math.max(0, left * 100) + "%"; bar.classList.toggle("low", left < 0.25); }
        if (left <= 0) { sendAnswer({ timeout: true }); return; }
        T.timer = requestAnimationFrame(step);
      };
      T.timer = requestAnimationFrame(step);
    }
    if (r.zoomable) {
      T.zoom = setInterval(function () {
        g.zoom = Math.min(6, g.zoom + 1);
        var img = wrap.querySelector(".bq-img-main");
        if (img) img.src = url(r.images[0] + "?zoom=" + g.zoom);
      }, (r.zoom_step || 3) * 1000);
    }
    var attack = wrap.querySelector(".bq-attack");
    if (attack) {
      var left0 = parseFloat(attack.getAttribute("data-left"));
      var t0 = performance.now();
      T.attack = setInterval(function () {
        var left = left0 - (performance.now() - t0) / 1000;
        attack.textContent = "⏱ " + Math.max(0, Math.ceil(left)) + " s";
        if (left <= 0) { clearInterval(T.attack); }
      }, 250);
    }
  }

  function summaryView(g) {
    var s = g.summary || {};
    var box = h("div", { class: "bq-summary" });
    append(box, h("h2", {}, s.story ? (s.story.result === "win" ? "🏆 You won the strip round!" : s.story.result === "lose" ? "💀 Strip round lost" : "Game over") : "Game over"));
    if (s.story && s.story.media) append(box, h("p", { class: "text-muted" }, "The finale plays on the left."));
    append(box, h("div", { class: "bq-summary-score" }, s.score + " points"));
    append(box, h("p", {}, s.correct + " of " + s.total + " right (" + pct(s.correct, s.total) + "), best streak " + s.best_streak +
      (s.reason && s.reason !== "ended" ? " - " + s.reason : "")));
    if (s.recorded) {
      append(box, h("p", {}, "+" + s.xp + " XP · level " + s.level + (s.level_up ? " - LEVEL UP!" : "") +
        " · rank " + s.rank + " on this preset" + (s.personal_best ? " · NEW PERSONAL BEST" : (s.previous_best ? " · your best: " + s.previous_best : ""))));
      if (s.achievements && s.achievements.length) append(box, h("div", { class: "bq-ach-new" }, h("h5", {}, "New achievements"),
        s.achievements.map(function (a) { return h("div", { class: "bq-ach earned" }, h("b", {}, "🏅 " + a.name), h("div", { class: "small" }, a.desc)); })));
    } else append(box, h("p", { class: "text-muted" }, "Practice or guest game - not saved."));
    append(box, h("div", { class: "mt-3" },
      h("button", { class: "btn btn-primary btn-lg mr-2", onclick: playAgain }, "Play again"),
      h("button", { class: "btn btn-secondary btn-lg", onclick: closeGame }, "Back")));
    if (s.personal_best || (s.achievements && s.achievements.length) || s.level_up || (s.story && s.story.result === "win")) {
      setTimeout(function () { FX.play("fireworks", 90); FX.play("confetti", 80); Sound.play("fanfare"); }, 200);
    }
    return box;
  }

  function playAgain() { var back = Q.game.back; Q.game = null; Q.tab = back || "play"; startGame({ preset_id: Q.presetId }); }
  function closeGame() { Q.game = null; render(); refreshPoolInfo(); }

  // -------------------------- on the phone, with the plugin Remote Control
  // What the game shows there and what its buttons do. How such a card is written is in
  // docs/technical-overview.md of the repo. This is asked several times a second, so it only
  // reads what is there already.
  function phoneCard() {
    if (!Q.root || !Q.meta || Q.helperMissing) return null;
    var g = Q.game;
    if (!g) return Q.tab !== "play" ? null : {
      id: "start", name: TITLE, title: "Which game?",
      text: (Q.players.filter(function (p) { return p.id === Q.playerId; })[0] || { name: "Guest, not saved" }).name,
      one: true, list: Q.presets.map(function (p) { return { do: "preset", v: p.id, label: p.name, on: p.id === Q.presetId }; }),
      foot: [{ do: "start", label: "Start", icon: "play", tone: "main", off: !preset() }]
    };
    var st = g.state, r = g.round, s = g.summary || {}, fb = g.phase === "feedback" ? g.result : null, sol = fb && fb.solution;
    var card = { name: g.s.name, count: st.score + " pts" + (st.rounds ? " · " + Math.min(st.round, st.rounds) + "/" + st.rounds : "") +
      (typeof st.lives === "number" ? " · ❤ " + Math.max(0, st.lives) : "") };
    if (g.phase === "summary") return Object.assign(card, {
      id: "end", title: s.score + " points", text: s.correct + " of " + s.total + " right, best streak " + s.best_streak + (s.personal_best ? ". New personal best!" : ""),
      foot: [{ do: "close", label: "Back" }, { do: "again", label: "Play again", icon: "play", tone: "main" }]
    });
    if (!r) return null;
    function pic(i) { return new URL(url(r.images[i]), location.href).href; }
    function name(id) { return (r.choices.filter(function (c) { return String(c.id) === String(id); })[0] || {}).name || ""; }
    function whose(i) { return sol && sol.performers ? sol.performers[i].name : ""; }
    var pics = r.images.map(function (_x, i) { return { pic: pic(i), label: whose(i) }; });
    card.id = st.round + r.type + (fb ? "+" : "");
    card.rows = [];
    if (r.type === "who") {
      card.title = "Who is this?";
      card.pic = pic(0) + (g.zoom ? "?zoom=" + g.zoom : "");
      if (!fb && r.text) card.ask = { do: "text", live: g.s.autocomplete ? "names" : "", label: "Name", suggest: (g.names || []).map(function (n) { return { label: n.name, v: { id: n.id } }; }) };
      else if (!fb) (r.choices || []).forEach(function (c, i) {
        if (i % 2) card.rows[card.rows.length - 1].push({ do: "who", v: c.id, label: c.name });
        else card.rows.push([{ do: "who", v: c.id, label: c.name }]);
      });
      if (!fb && r.hints) { card.text = g.hints.join(" · "); card.rows.push([{ do: "hint", label: "Hint (costs points)" }]); }
    } else if (r.type === "same") {
      card.title = "The same performer?";
      card.pics = pics;
      if (!fb) {
        card.swipe = { left: { do: "same", v: false, label: "Different" }, right: { do: "same", v: true, label: "Same" } };
        card.foot = [{ do: "same", v: false, label: "Different", icon: "x", tone: "bad" }, { do: "same", v: true, label: "Same", icon: "check", tone: "good" }];
      }
    } else if (r.type === "match") {
      card.title = "Who is who?";
      card.tiles = pics.map(function (x, i) {
        var right = sol && sol.pairs[i], ok = right && String(right.id) === String(g.pairs[i]);
        return { do: "cell", v: i, pic: x.pic, on: !fb && g.sel === i, off: !!fb, tone: fb ? (ok ? "good" : "bad") : "", label: fb && !ok ? (name(g.pairs[i]) || "-") + " → " + right.name : name(g.pairs[i]) };
      });
      if (!fb) {
        card.one = true;
        card.list = r.choices.map(function (c) { return { do: "name", v: c.id, label: c.name, on: Object.keys(g.pairs).some(function (k) { return String(g.pairs[k]) === String(c.id); }) }; });
        card.foot = [{ do: "check", label: "Check", icon: "check", tone: "main", off: Object.keys(g.pairs).length < r.images.length }];
      }
    } else {
      card.title = r.type === "find" && r.performer ? "Which one is " + r.performer.name + "'s?" : "Three are from the same performer. Which one is not?";
      card.tiles = pics.map(function (x, i) { return { do: "pick", v: i, pic: x.pic, label: x.label, off: !!fb, tone: fb ? (i === sol.answer.index ? "good" : i === g.picked ? "bad" : "") : "" }; });
    }
    if (fb) {
      card.title = fb.timeout ? "Time's up!" : fb.correct ? "Correct" : r.type === "match" && fb.fraction > 0 ? Math.round(fb.fraction * r.images.length) + " of " + r.images.length + " right" : "Wrong";
      card.text = [sol && sol.performer && /who|find/.test(r.type) ? sol.performer.name : "", "+" + (fb.points || 0) + " points"].concat(fb.events.map(eventText)).filter(Boolean).join(" · ");
      card.main = { do: "next" };
      card.swipe = { left: { do: "next", label: "Next" }, right: { do: "next", label: "Next" }, up: { do: "next", label: "Next" } };
      card.foot = [{ do: "next", label: g.summary ? "Results" : "Next", icon: "right", tone: "main" }];
    }
    card.rows.push([{ do: "end", label: "End the game", sure: "End this game?", tone: "quiet" }]);
    return card;
  }
  async function phoneNames(text) {
    var g = Q.game, my = g.asked = (g.asked || 0) + 1;
    try {
      var res = text.trim() ? await api("game/s/" + g.sid + "/names?q=" + encodeURIComponent(text)) : { names: [] };
      if (my === g.asked) g.names = res.names.slice(0, 8);
    } catch (e) { /* without suggestions */ }
  }
  function phoneDo(n, v) {
    var g = Q.game, r = g && g.round;
    if (n === "start") return startGame({ preset_id: Q.presetId });
    if (n === "preset") { Q.presetId = v; lsSet(LS.preset, v); Q.poolInfo = null; render(); return refreshPoolInfo(); }
    if (!g) return;
    if (n === "end") return endGame();
    if (g.phase === "summary") return n === "again" ? playAgain() : n === "close" ? closeGame() : undefined;
    if (n === "next" && g.phase === "feedback") { if (g.summary) { g.phase = "summary"; return render(); } return nextRound(); }
    if (g.phase !== "question" || !r) return;
    if (n === "who") sendAnswer({ performer_id: v });
    else if (n === "same") sendAnswer({ same: v });
    else if (n === "pick") { g.picked = v; sendAnswer({ index: v }); }
    else if (n === "cell") { g.sel = v; render(); }
    else if (n === "name") giveName(v);
    else if (n === "check") checkPairs();
    else if (n === "hint") askHint();
    else if (n === "names") phoneNames(String(v || ""));
    else if (n === "text" && v) {
      var best = g.s.autocomplete && (g.names || [])[0];
      g.names = []; g.asked = (g.asked || 0) + 1;
      sendAnswer(v.id ? { performer_id: v.id } : { text: best ? best.name : String(v) });
    }
  }
  (window.StashRemoteParts = window.StashRemoteParts || []).push({ see: phoneCard, do: phoneDo });

  // keyboard
  document.addEventListener("keydown", function (ev) {
    var g = Q.game;
    if (!g || !Q.root || !document.body.contains(Q.root)) return;
    if (ev.target && /INPUT|TEXTAREA|SELECT/.test(ev.target.tagName)) return;
    if (g.phase === "feedback" && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); if (g.summary) { g.phase = "summary"; render(); } else nextRound(); return; }
    if (g.phase !== "question" || !g.round) return;
    var r = g.round;
    var n = parseInt(ev.key, 10);
    if (r.type === "who" && r.choices && n >= 1 && n <= r.choices.length) sendAnswer({ performer_id: r.choices[n - 1].id });
    else if ((r.type === "find" || r.type === "odd") && n >= 1 && n <= r.images.length) { g.picked = n - 1; sendAnswer({ index: n - 1 }); }
    else if (r.type === "same" && (ev.key === "s" || ev.key === "d")) sendAnswer({ same: ev.key === "s" });
  });

  // --------------------------------------------------------- feedback fx
  function feedbackFx(res) {
    var g = Q.game;
    var fb = g.s[res.correct ? "right" : "wrong"];
    var milestone = res.events.some(function (e) { return /^milestone_/.test(e); });
    if (fb.sound) Sound.play(res.correct ? (milestone ? "fanfare" : "right") : "wrong");
    if (res.events.indexOf("story_up") >= 0 || res.events.indexOf("story_down") >= 0) Sound.play(res.correct ? "up" : "down");
    var effects = fb.effects || [];
    if (!effects.length) return;
    if (fb.milestones_only && !milestone) return;
    var intensity = fb.intensity || 50;
    if (milestone) {
      var big = Math.min(100, intensity * 1.6);
      var streak = g.state.streak;
      FX.play(rnd(effects), big, res.correct);
      if (streak >= 10) FX.play(rnd(effects), big, res.correct);
      if (streak >= 25) FX.play("stickers", 100, true, 3);
    } else FX.play(rnd(effects), intensity, res.correct);
  }

  // ---------------------------------------------------------- fx engine
  var FX = (function () {
    var canvas = null, ctx = null, parts = [], running = false, imgs = {};
    var COLORS = ["#e83e8c", "#ffc107", "#20c997", "#17a2b8", "#6f42c1", "#fd7e14", "#ffffff"];

    function ensure() {
      if (canvas && document.body.contains(canvas)) return;
      canvas = h("canvas", { class: "bq-fx" });
      document.body.appendChild(canvas);
      ctx = canvas.getContext("2d");
      resize();
      window.addEventListener("resize", resize);
    }
    function resize() { if (canvas) { canvas.width = window.innerWidth; canvas.height = window.innerHeight; } }
    function W() { return canvas.width; }
    function H() { return canvas.height; }
    function rr(a, b) { return a + Math.random() * (b - a); }
    function n(intensity, base) { return Math.round(base * (0.3 + intensity / 70)); }

    function add(p) { parts.push(Object.assign({ x: 0, y: 0, vx: 0, vy: 0, g: 0, life: 3, age: 0, rot: 0, vr: 0, size: 8, alpha: 1, drag: 1 }, p)); }

    function loop(t0) {
      var last = performance.now();
      running = true;
      function frame(now) {
        var dt = Math.min(0.05, (now - last) / 1000);
        last = now;
        ctx.clearRect(0, 0, W(), H());
        parts = parts.filter(function (p) { return p.age < p.life; });
        parts.forEach(function (p) {
          p.age += dt;
          if (p.delay && p.age < p.delay) return;
          p.vy += p.g * dt; p.vx *= p.drag; p.vy *= p.drag;
          p.x += p.vx * dt; p.y += p.vy * dt; p.rot += p.vr * dt;
          if (p.update) p.update(p, dt);
          var fade = Math.min(1, (p.life - p.age) / Math.min(0.8, p.life / 3));
          ctx.save(); ctx.globalAlpha = Math.max(0, p.alpha * fade);
          ctx.translate(p.x, p.y); ctx.rotate(p.rot);
          p.draw(p);
          ctx.restore();
        });
        if (parts.length) requestAnimationFrame(frame);
        else { running = false; ctx.clearRect(0, 0, W(), H()); }
      }
      requestAnimationFrame(frame);
    }

    var drawRect = function (p) { ctx.fillStyle = p.color; ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2); };
    var drawDot = function (p) { ctx.fillStyle = p.color; ctx.beginPath(); ctx.arc(0, 0, p.size, 0, Math.PI * 2); ctx.fill(); };
    function drawText(p) { ctx.font = p.size + "px serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(p.text, 0, 0); }
    function drawImg(p) { if (p.img && p.img.complete && p.img.naturalWidth) { var s = p.size / Math.max(p.img.naturalWidth, p.img.naturalHeight); ctx.drawImage(p.img, -p.img.naturalWidth * s / 2, -p.img.naturalHeight * s / 2, p.img.naturalWidth * s, p.img.naturalHeight * s); } }

    var E = {
      confetti: function (i) {
        for (var k = 0; k < n(i, 120); k++) add({ x: rr(0, W()), y: rr(-H() * 0.3, -10), vx: rr(-60, 60), vy: rr(80, 260), g: 120, drag: 0.995,
          vr: rr(-8, 8), size: rr(8, 14), color: rnd(COLORS), life: rr(2.5, 4.5), draw: drawRect, update: function (p) { p.vx += Math.sin(p.age * 5) * 4; } });
      },
      spray: function (i) {
        [0, 1].forEach(function (side) {
          var x0 = side ? W() - 30 : 30, y0 = H() - 20;
          for (var k = 0; k < n(i, 70); k++) {
            var ang = side ? rr(-2.6, -2.0) : rr(-1.1, -0.5), sp = rr(500, 1100);
            add({ x: x0, y: y0, vx: Math.cos(ang) * sp, vy: Math.sin(ang) * sp, g: 900, size: rr(3, 9), color: "rgba(250,250,245,0.92)", life: rr(1.6, 2.6), delay: rr(0, 0.5),
              draw: function (p) { ctx.fillStyle = p.color; ctx.beginPath(); ctx.ellipse(0, 0, p.size, p.size * 1.6, Math.atan2(p.vy, p.vx) + Math.PI / 2, 0, Math.PI * 2); ctx.fill(); },
              update: function (p) {
                if (!p.stuck && (p.y > H() * rr(0.2, 0.95) && p.vy > 0)) { p.stuck = true; p.vx = 0; p.vy = 0; p.g = 30; p.life = p.age + rr(1.5, 3); p.size *= 1.6; }
              } });
          }
        });
      },
      balloons: function (i) {
        for (var k = 0; k < n(i, 18); k++) add({ x: rr(0, W()), y: H() + rr(20, 300), vy: rr(-160, -90), size: rr(26, 44), color: rnd(COLORS), life: 6, phase: rr(0, 6),
          update: function (p) { p.x += Math.sin(p.age * 2 + p.phase) * 0.8; },
          draw: function (p) { ctx.fillStyle = p.color; ctx.beginPath(); ctx.ellipse(0, 0, p.size * 0.8, p.size, 0, 0, Math.PI * 2); ctx.fill();
            ctx.strokeStyle = "rgba(255,255,255,.6)"; ctx.beginPath(); ctx.moveTo(0, p.size); ctx.quadraticCurveTo(8, p.size * 1.6, 0, p.size * 2.4); ctx.stroke(); } });
      },
      fireworks: function (i) {
        for (var k = 0; k < Math.max(2, n(i, 5)); k++) {
          (function (delay) {
            var x = rr(W() * 0.15, W() * 0.85), y = rr(H() * 0.15, H() * 0.45), col = rnd(COLORS);
            for (var j = 0; j < 60; j++) { var a = Math.PI * 2 * j / 60, sp = rr(120, 320);
              add({ x: x, y: y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, g: 140, drag: 0.985, size: 2.5, color: col, life: rr(1.2, 2), delay: delay, draw: drawDot }); }
          })(k * 0.35);
        }
      },
      hearts: function (i) {
        for (var k = 0; k < n(i, 30); k++) add({ x: rr(0, W()), y: H() + 20, vy: rr(-260, -120), vx: rr(-30, 30), size: rr(22, 48), text: rnd(["❤", "💖", "💕", "💗"]), life: rr(3, 5), delay: rr(0, 0.8), draw: drawText });
      },
      sparkles: function (i) {
        for (var k = 0; k < n(i, 40); k++) add({ x: rr(0, W()), y: rr(0, H()), size: rr(14, 30), text: rnd(["✨", "⭐", "🌟"]), life: rr(0.8, 1.8), delay: rr(0, 1),
          update: function (p) { p.alpha = 0.5 + 0.5 * Math.sin(p.age * 12); }, draw: drawText });
      },
      emoji: function (i) {
        for (var k = 0; k < n(i, 40); k++) add({ x: rr(0, W()), y: rr(-200, -20), vy: rr(150, 350), vr: rr(-3, 3), size: rr(26, 46), text: rnd(["🍑", "🍆", "💦", "🔥", "😍", "👅", "💋"]), life: 4, g: 60, draw: drawText });
      },
      stickers: function (i, right, count) {
        var list = Q.stickers.filter(function (s) { return s.set === "both" || s.set === (right ? "right" : "wrong"); });
        if (!list.length) { E[right ? "emoji" : "thumbs"](i); return; }
        var cnt = count ? count * 6 : n(i, 6);
        for (var k = 0; k < cnt; k++) {
          var s = rnd(list);
          var img = imgs[s.url] || (imgs[s.url] = h("img", { src: url(s.url) }));
          var fromLeft = Math.random() < 0.5;
          add({ x: fromLeft ? -120 : W() + 120, y: rr(H() * 0.1, H() * 0.8), vx: (fromLeft ? 1 : -1) * rr(250, 520), vy: rr(-120, 80), g: rr(0, 120),
            vr: rr(-4, 4), size: rr(90, 180), img: img, life: rr(3, 4.5), delay: rr(0, 1.2), draw: drawImg });
        }
      },
      rain: function (i) {
        add({ x: W() / 2, y: 70, size: 110, text: "🌧", life: 3, draw: drawText });
        for (var k = 0; k < n(i, 150); k++) add({ x: rr(0, W()), y: rr(-H(), 0), vy: rr(600, 900), vx: -60, size: 1, life: 2.6, delay: rr(0, 0.6),
          draw: function () { ctx.strokeStyle = "rgba(120,160,255,.7)"; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(-4, 16); ctx.stroke(); } });
      },
      glass: function () {
        var cx = rr(W() * 0.3, W() * 0.7), cy = rr(H() * 0.3, H() * 0.6);
        var lines = [];
        for (var k = 0; k < 14; k++) { var a = rr(0, Math.PI * 2), len = rr(150, 600), pts = [[0, 0]], x = 0, y = 0;
          for (var j = 0; j < 5; j++) { x += Math.cos(a + rr(-0.3, 0.3)) * len / 5; y += Math.sin(a + rr(-0.3, 0.3)) * len / 5; pts.push([x, y]); }
          lines.push(pts); }
        add({ x: cx, y: cy, life: 2.2, draw: function () { ctx.strokeStyle = "rgba(255,255,255,.85)"; ctx.lineWidth = 2;
          lines.forEach(function (pts) { ctx.beginPath(); ctx.moveTo(0, 0); pts.forEach(function (q) { ctx.lineTo(q[0], q[1]); }); ctx.stroke(); }); } });
        Sound.play("crack");
      },
      shake: function () {
        var el = Q.root && Q.root.querySelector(".bq-game");
        if (el) { el.classList.remove("bq-shake"); void el.offsetWidth; el.classList.add("bq-shake"); }
        add({ x: 0, y: 0, life: 0.6, draw: function () { ctx.fillStyle = "rgba(220,30,30,.35)"; ctx.fillRect(0, 0, W(), H()); } });
      },
      deflate: function (i) {
        for (var k = 0; k < Math.max(1, n(i, 3)); k++) add({ x: rr(W() * 0.2, W() * 0.8), y: H() * 0.5, size: 50, color: rnd(COLORS), life: 2.5, delay: k * 0.3,
          update: function (p, dt) { p.size = Math.max(4, p.size - 22 * dt); p.vx = Math.sin(p.age * 25) * 400; p.vy = Math.cos(p.age * 17) * 300 - 60; },
          draw: function (p) { ctx.fillStyle = p.color; ctx.beginPath(); ctx.ellipse(0, 0, p.size * 0.8, p.size, 0, 0, Math.PI * 2); ctx.fill(); } });
        Sound.play("deflate");
      },
      wilt: function (i) {
        for (var k = 0; k < n(i, 20); k++) add({ x: rr(0, W()), y: rr(-200, -20), vy: rr(60, 140), vr: rr(-1, 1), size: rr(28, 44), text: rnd(["🥀", "🍂", "😞"]), life: 5, draw: drawText,
          update: function (p) { p.x += Math.sin(p.age * 3) * 1.2; } });
      },
      thumbs: function (i) {
        for (var k = 0; k < n(i, 30); k++) add({ x: rr(0, W()), y: rr(-200, -20), vy: rr(200, 400), vr: rr(-2, 2), size: rr(28, 48), text: rnd(["👎", "😬", "🙈", "❌"]), life: 3.5, draw: drawText });
      }
    };

    return {
      list: function () { return Object.keys(E); },
      play: function (name, intensity, right, count) {
        if (!E[name]) return;
        ensure();
        E[name](intensity || 60, right !== false, count);
        if (!running) loop();
      }
    };
  })();

  // ---------------------------------------------------------------- sound
  var Sound = (function () {
    var ac = null;
    function ctx() { if (!ac) { try { ac = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { ac = null; } } return ac; }
    function tone(freq, start, dur, type, gain, slide) {
      var a = ctx(); if (!a) return;
      var o = a.createOscillator(), g = a.createGain();
      o.type = type || "sine"; o.frequency.setValueAtTime(freq, a.currentTime + start);
      if (slide) o.frequency.exponentialRampToValueAtTime(slide, a.currentTime + start + dur);
      g.gain.setValueAtTime(0.0001, a.currentTime + start);
      g.gain.exponentialRampToValueAtTime(gain || 0.18, a.currentTime + start + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, a.currentTime + start + dur);
      o.connect(g); g.connect(a.destination); o.start(a.currentTime + start); o.stop(a.currentTime + start + dur + 0.05);
    }
    var S = {
      right: function () { tone(660, 0, 0.12, "triangle"); tone(880, 0.1, 0.12, "triangle"); tone(1320, 0.2, 0.2, "triangle"); },
      wrong: function () { tone(220, 0, 0.25, "sawtooth", 0.12, 140); tone(150, 0.22, 0.35, "sawtooth", 0.12, 90); },
      fanfare: function () { [523, 659, 784, 1046, 784, 1046].forEach(function (f, i) { tone(f, i * 0.11, 0.18, "square", 0.08); }); },
      up: function () { tone(400, 0, 0.3, "sine", 0.12, 900); },
      down: function () { tone(500, 0, 0.35, "sine", 0.12, 180); },
      crack: function () { tone(1800, 0, 0.08, "square", 0.06, 300); },
      deflate: function () { tone(700, 0, 0.9, "sawtooth", 0.05, 80); }
    };
    return {
      unlock: function () { var a = ctx(); if (a && a.state === "suspended") a.resume(); },
      play: function (name) { try { if (S[name]) S[name](); } catch (e) { /* ignore */ } }
    };
  })();

  // --------------------------------------------------------------- presets
  function editPreset(id) {
    var p = Q.presets.filter(function (x) { return x.id === id; })[0] || Q.presets[0];
    Q.editing = p ? JSON.parse(JSON.stringify(p)) : JSON.parse(JSON.stringify(Q.meta.defaults));
    Q.poolInfo = null;
    refreshPoolInfo(Q.editing);
  }

  function renderPresets(body) {
    if (!Q.editing) editPreset(Q.presetId);
    var ed = Q.editing;
    var m = Q.meta;
    var changed = function () { refreshPoolInfo(ed); };

    function sel(key, options, labels, obj) {
      obj = obj || ed;
      return h("select", { class: "form-control form-control-sm bq-inline", onchange: function (ev) { obj[key] = ev.target.value; changed(); if (key === "mode" || key === "view" || key === "answer") render(); } },
        options.map(function (o, i) { return h("option", { value: o, selected: obj[key] === o }, labels ? labels[i] : cap(o)); }));
    }
    function num(key, obj, step) {
      obj = obj || ed;
      var r = m.ranges[key] || [0, 100000];
      return h("input", { type: "number", class: "form-control form-control-sm bq-num", min: r[0], max: r[1], step: step || 1, value: obj[key],
        onchange: function (ev) { obj[key] = parseFloat(ev.target.value); changed(); } });
    }
    function chk(key, label, obj, help) {
      obj = obj || ed;
      var id = "bq-" + key + "-" + Math.random().toString(36).slice(2, 7);
      return h("div", { class: "form-check form-check-inline", title: help || "" },
        h("input", { type: "checkbox", class: "form-check-input", id: id, checked: obj[key], onchange: function (ev) { obj[key] = ev.target.checked; changed(); } }),
        h("label", { class: "form-check-label", for: id }, label));
    }
    function row(label, ctl, help) { return h("div", { class: "bq-row" }, h("label", { class: "bq-label", title: help || "" }, label), ctl); }
    function section(title, children) { return h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, title), h("div", { class: "card-body" }, children)); }

    var picker = h("select", { class: "form-control form-control-sm bq-inline", onchange: function (ev) { editPreset(ev.target.value); render(); } },
      Q.presets.map(function (p) { return h("option", { value: p.id, selected: p.id === ed.id }, p.name); }));

    var parts = h("div", {}, Object.keys(m.parts).map(function (k) {
      var id = "bq-part-" + k;
      return h("div", { class: "form-check form-check-inline" },
        h("input", { type: "checkbox", class: "form-check-input", id: id, checked: ed.parts.indexOf(k) >= 0, onchange: function (ev) {
          ed.parts = ed.parts.filter(function (x) { return x !== k; }); if (ev.target.checked) ed.parts.push(k); changed();
        } }), h("label", { class: "form-check-label", for: id }, m.parts[k].name));
    }));

    var genders = ["FEMALE", "MALE", "TRANSGENDER_FEMALE", "TRANSGENDER_MALE", "INTERSEX", "NON_BINARY"];
    var genderBox = h("div", {}, genders.map(function (g) {
      var id = "bq-g-" + g;
      return h("div", { class: "form-check form-check-inline" },
        h("input", { type: "checkbox", class: "form-check-input", id: id, checked: ed.genders.indexOf(g) >= 0, onchange: function (ev) {
          ed.genders = ed.genders.filter(function (x) { return x !== g; }); if (ev.target.checked) ed.genders.push(g); changed();
        } }), h("label", { class: "form-check-label", for: id }, cap(g.toLowerCase())));
    }), h("span", { class: "text-muted small" }, " (none = all)"));

    function feedback(which) {
      var f = ed[which];
      var allowed = m.effects[which];
      return section(which === "right" ? "When right" : "When wrong", [
        h("div", {}, chk("message", "Big message", f), chk("performer", "Show performer", f), chk("clip", "Short clip (scene preview)", f),
          chk("sound", "Sound", f), chk("milestones_only", "Effects only at streak milestones", f),
          which === "wrong" ? chk("train", "Back to box 1 in training", f) : null),
        row("Reveal full picture", sel("reveal", ["original", "censored", "none"], ["Original", "With the active Beta Safe preset", "Don't reveal"], f)),
        row("Effects (random)", h("div", {}, allowed.map(function (e) {
          var id = "bq-fx-" + which + "-" + e;
          return h("span", { class: "form-check form-check-inline" },
            h("input", { type: "checkbox", class: "form-check-input", id: id, checked: f.effects.indexOf(e) >= 0, onchange: function (ev) {
              f.effects = f.effects.filter(function (x) { return x !== e; }); if (ev.target.checked) f.effects.push(e);
            } }), h("label", { class: "form-check-label", for: id }, cap(e)),
            h("a", { href: "#", class: "ml-1 small", title: "preview", onclick: function (ev) { ev.preventDefault(); FX.play(e, f.intensity, which === "right"); } }, "▶"));
        }))),
        row("Intensity", num("intensity", f)),
        row("Messages (one per line)", h("textarea", { class: "form-control form-control-sm", rows: 3, value: f.messages.join("\n"),
          onchange: function (ev) { f.messages = ev.target.value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean); } }))
      ]);
    }

    async function save(asNew) {
      var b = JSON.parse(JSON.stringify(ed));
      if (asNew) { delete b.id; b.name = window.prompt("Name of the new preset", ed.name + " (copy)") || ed.name + " (copy)"; }
      try {
        var saved = await api("game/presets", { method: "POST", body: b });
        Q.presets = (await api("game/presets")).presets;
        Q.presetId = saved.id; lsSet(LS.preset, saved.id);
        editPreset(saved.id);
        flash("ok", "Preset '" + saved.name + "' saved");
      } catch (e) { flash("error", e.message); }
    }

    append(body, h("div", { class: "bq-row bq-sticky" }, h("label", {}, "Preset "), picker,
      h("button", { class: "btn btn-primary btn-sm", onclick: function () { save(false); } }, "Save"),
      h("button", { class: "btn btn-secondary btn-sm", onclick: function () { save(true); } }, "Save as new"),
      h("button", { class: "btn btn-success btn-sm", title: "Play with these (unsaved) settings - the result counts as a custom game",
        onclick: function () { startGame({ preset_id: ed.id, overrides: JSON.parse(JSON.stringify(ed)) }); } }, "▶ Try"),
      h("button", { class: "btn btn-danger btn-sm", onclick: async function () {
        if (!ed.id || !window.confirm("Delete preset '" + ed.name + "'?")) return;
        try { await api("game/presets/" + encodeURIComponent(ed.id), { method: "DELETE" }); Q.presets = (await api("game/presets")).presets; Q.editing = null; editPreset(Q.presets[0] && Q.presets[0].id); render(); }
        catch (e) { flash("error", e.message); }
      } }, "Delete"), poolInfoEl()));

    append(body, h("div", { class: "bq-cols" },
      h("div", {},
        section("Game", [
          row("Name", h("input", { class: "form-control form-control-sm", value: ed.name, onchange: function (ev) { ed.name = ev.target.value; } })),
          row("Mode", sel("mode", Object.keys(m.modes), Object.keys(m.modes).map(function (k) { return m.modes[k]; }))),
          row("Rules", sel("wrapper", m.wrappers, ["Normal", "Time attack", "Sudden death"])),
          row("Questions", num("rounds"), "0 = endless (ends by lives, time attack or sudden death)"),
          h("div", {}, chk("practice", "Practice (results are not saved)"))
        ]),
        section("Which pictures", [
          row("Body parts", parts),
          h("div", {}, chk("covered", "Include covered parts (clothes, underwear)"), chk("strict_faces", "Skip pictures with untagged people", null, "NudeNet sees more faces than performers are tagged"),
            chk("favorites_only", "Favourite performers only")),
          row("Gender", genderBox),
          row("Performers", entityList("performer_ids", "performers", ed, changed)),
          row("Performer tags", entityList("performer_tag_ids", "tags", ed, changed), "Only performers with one of these tags"),
          row("Image tags", entityList("image_tag_ids", "tags", ed, changed), "Only pictures with one of these tags"),
          row("Without image tags", entityList("exclude_tag_ids", "tags", ed, changed)),
          row("Max. performers per picture", num("max_performers")),
          row("Min. picture size (px, short side)", num("min_img_px")),
          row("Min. body part size (px)", num("min_part_px")),
          row("Min. detection score", num("min_score", null, 0.05)),
          row("Min. rating (0-100)", num("min_rating")),
          row("Min. pictures per performer", num("min_images")),
          row("Don't repeat pictures of the last N games", num("repeat_games")),
          row("Pick", sel("pick", ["performer", "image"], ["Each performer equally often", "Each picture equally often"]))
        ]),
        section("Display", [
          row("Picture", sel("view", ["part", "full"], ["Only the body part", "Full picture, rest censored"])),
          row("Cut-out shape", sel("shape", m.enums.shape)),
          row(ed.view === "part" ? "Context around the part (%)" : "Window size around the part (%)", num("context")),
          ed.shape === "soft" ? row("Soft edge strength", num("feather")) : null,
          ed.view === "full" ? row("Censor the rest with", sel("full_effect", m.enums.full_effect)) : null,
          ed.view === "full" ? row("Strength", num("full_strength")) : null,
          row("Several boxes of one part", sel("multi", m.enums.multi, ["Automatic", "One crop around all", "Side by side", "Only the largest"])),
          h("div", {}, chk("mirror", "Randomly mirror"), chk("jitter", "Random crop jitter"), chk("show_performer_img", "Show performer pictures"))
        ])),
      h("div", {},
        section("Difficulty", [
          ed.mode === "who" || ed.mode === "zoom" || ed.mode === "train" || ed.mode === "story" ?
            row("Answer", sel("answer", ["choice", "text"], ["Multiple choice", "Type the name"])) : null,
          ed.answer === "text" ? h("div", {}, chk("autocomplete", "Autocomplete while typing")) : row("Choices", num("choices")),
          row("Distractors", sel("distractors", m.enums.distractors, ["Random", "Same gender", "Look-alikes (ethnicity, hair, eyes, age)"])),
          row("Pictures per question (match / find)", num("group_size")),
          h("div", {}, chk("hints", "Hints (gender, first letter, more context - cost points)"))
        ]),
        section("Timer", [
          row("Seconds per question (0 = no limit)", num("time_limit")),
          row("Auto next after (s, 0 = wait)", num("auto_next")),
          row("Time attack length (s)", num("total_time")),
          row("Zoom-out step (s)", num("zoom_step")),
          h("div", {}, chk("speed_bonus", "Speed bonus"))
        ]),
        section("Streak options", [
          h("div", {}, chk("on_fire", "On fire: 5 quick answers → shorter timer, double points"),
            chk("shield", "Streak shield every 10 right answers"),
            chk("ladder", "Survival ladder: harder as the streak grows"),
            chk("comeback", "Comeback bonus after a broken 10+ streak"),
            chk("milestones", "Milestone effects at 5 / 10 / 25 / 50 / 100")),
          row("Lives (0 = off)", num("lives")),
          row("Extra life every N right answers", num("life_back"))
        ]),
        ed.mode === "story" ? section("Strip round", [
          row("Story", h("select", { class: "form-control form-control-sm bq-inline", onchange: function (ev) { ed.story_id = parseInt(ev.target.value, 10); } },
            h("option", { value: "0" }, "- choose when starting -"),
            Q.stories.map(function (s) { return h("option", { value: s.id, selected: s.id === ed.story_id }, s.name); }))),
          row("Question type", sel("story_question", m.enums.story_question, ["Who's this?", "Find theirs", "Odd one out", "Same or not?"])),
          row("Questions about", sel("story_pool", m.enums.story_pool, ["Only the story performer", "Everyone in the pool"])),
          row("Levels up per right answer", num("story_up")),
          row("Levels down per wrong answer", num("story_down")),
          row("Less time per level (%)", num("story_shrink")),
          row("End after N questions (0 = at a finale)", num("story_max_questions")),
          h("div", {}, chk("story_sound", "Play clips with sound"))
        ]) : null,
        feedback("right"), feedback("wrong"))));
  }

  // The count in brackets must match what the filter uses: a performer-tag filter
  // counts performers (the tag is usually not on any image), image tags count images.
  function suggestionLabel(key, e) {
    if (e.n !== undefined) return e.name + " (" + e.n + " pictures)";
    if (key === "performer_tag_ids" && e.performer_count !== undefined) return e.name + " (" + e.performer_count + " performers)";
    if (e.image_count !== undefined) return e.name + " (" + e.image_count + " images)";
    return e.name;
  }

  function entityList(key, kind, obj, changed) {
    var wrap = h("div", { class: "bq-entities" });
    var names = obj["_" + key] || {};
    obj["_" + key] = names;
    function draw() {
      clear(wrap);
      obj[key].forEach(function (id) {
        append(wrap, h("span", { class: "badge badge-primary bq-chip" }, names[id] || ("#" + id),
          h("a", { href: "#", class: "ml-1 text-white", onclick: function (ev) { ev.preventDefault(); obj[key] = obj[key].filter(function (x) { return x !== id; }); draw(); changed(); } }, "×")));
      });
      var input = h("input", { class: "form-control form-control-sm bq-inline", placeholder: "search " + kind });
      var list = h("div", { class: "bq-suggest" });
      var search = debounce(async function () {
        if (!input.value.trim()) { clear(list); return; }
        try {
          var res = await api("game/" + kind + "?q=" + encodeURIComponent(input.value) + (key === "performer_tag_ids" ? "&of=performers" : ""));
          clear(list);
          (res.performers || res.tags || []).forEach(function (e) {
            append(list, h("div", { class: "bq-suggest-item", onmousedown: function (ev) {
              ev.preventDefault();
              var id = parseInt(e.id, 10);
              if (obj[key].indexOf(id) < 0) obj[key].push(id);
              names[id] = e.name;
              draw(); changed();
            } }, suggestionLabel(key, e)));
          });
        } catch (err) { /* ignore */ }
      }, 200);
      input.addEventListener("input", search);
      input.addEventListener("blur", function () { setTimeout(function () { clear(list); }, 150); });
      append(wrap, h("span", { class: "bq-picker" }, input, list));
    }
    draw();
    return wrap;
  }

  // ----------------------------------------------------------------- stats
  async function loadStats() {
    if (!Q.playerId) { Q.stats = null; render(); return; }
    try { Q.stats = await api("game/stats/" + Q.playerId); } catch (e) { Q.stats = { error: e.message }; }
    render();
  }

  function renderStats(body) {
    append(body, h("div", { class: "bq-row" }, h("label", {}, "Player "), playerPicker(loadStats)));
    var st = Q.stats;
    if (!Q.playerId) { append(body, h("p", {}, "Pick or add a player.")); return; }
    if (!st) { append(body, h("p", {}, "Loading...")); return; }
    if (st.error) { append(body, h("div", { class: "alert alert-danger" }, st.error)); return; }
    var p = st.player;
    var lvlXp = Math.pow(p.level - 1, 2) * 100, nextXp = Math.pow(p.level, 2) * 100;
    append(body, h("div", { class: "card bq-card" }, h("div", { class: "card-body" },
      h("h4", {}, p.name, " · level " + p.level),
      h("div", { class: "progress bq-xp" }, h("div", { class: "progress-bar bg-info", style: { width: Math.min(100, 100 * (p.xp - lvlXp) / Math.max(1, nextXp - lvlXp)) + "%" } }, p.xp + " XP")),
      h("p", { class: "mt-2" }, st.games + " games · " + st.answers.correct + " of " + st.answers.total + " right (" + pct(st.answers.correct, st.answers.total) +
        ") · best streak " + st.best_streak + " · Ø " + (st.answers.avg_ms / 1000).toFixed(1) + " s per answer · " + st.due + " training cards due"),
      h("div", {}, ["gold", "silver", "bronze"].map(function (l) { return h("span", { class: "bq-medal " + l }, (st.mastery_counts[l] || 0) + " " + l); })))));

    function table(title, head, rows) {
      return h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, title), h("div", { class: "card-body p-0" },
        rows.length ? h("table", { class: "table table-sm mb-0 bq-table" }, h("thead", {}, h("tr", {}, head.map(function (x) { return h("th", {}, x); }))),
          h("tbody", {}, rows.map(function (r) { return h("tr", {}, r.map(function (c) { return h("td", {}, c); })); }))) : h("p", { class: "p-3 mb-0 text-muted" }, "Nothing yet.")));
    }
    function plink(id, name) { return h("a", { href: "/performers/" + id }, name || ("#" + id)); }
    append(body, h("div", { class: "bq-cols" },
      h("div", {},
        table("Accuracy per body part", ["Part", "Right", "Total", "%"], st.parts.map(function (r) { return [partName(r.part), r.correct || 0, r.total, pct(r.correct, r.total)]; })),
        table("Best streak per body part", ["Part", "Best"], st.part_streaks.map(function (r) { return [partName(r.part), r.best]; })),
        table("You know them best", ["Performer", "Right", "%"], st.best_performers.map(function (r) { return [plink(r.id, r.name), r.correct + "/" + r.total, pct(r.correct, r.total)]; })),
        table("Needs practice", ["Performer", "Right", "%"], st.worst_performers.map(function (r) { return [plink(r.id, r.name), r.correct + "/" + r.total, pct(r.correct, r.total)]; })),
        table("Most confused", ["Was", "You said", "Times"], st.confusions.map(function (r) { return [plink(r.id, r.name), plink(r.chosen_id, r.chosen), r.n]; }))),
      h("div", {},
        h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, "Achievements"), h("div", { class: "card-body bq-achs" },
          st.achievements.map(function (a) { return h("div", { class: "bq-ach" + (a.earned ? " earned" : ""), title: a.earned ? "earned " + fmtDate(a.earned) : "not yet" },
            h("b", {}, (a.earned ? "🏅 " : "🔒 ") + a.name), h("div", { class: "small" }, a.desc)); }))),
        table("Mastery", ["Performer", "Part", "Level", "Right/Wrong"], st.mastery.map(function (r) {
          return [plink(r.id, r.name), partName(r.part), h("span", { class: "bq-medal " + r.level }, r.level), r.correct + "/" + r.wrong]; })),
        table("Recent games", ["When", "Preset", "Score", "Right", "Streak"], st.recent.map(function (r) {
          var d = {}; try { d = JSON.parse(r.data || "{}"); } catch (e) { /* ignore */ }
          return [fmtDate(r.ended), d.name || r.preset_id, r.score, r.correct + "/" + r.total + (r.result ? " (" + r.result + ")" : ""), r.best_streak]; })))));
  }

  // ----------------------------------------------------------- leaderboard
  async function loadBoard() {
    try { Q.board = await api("game/leaderboard/" + encodeURIComponent(Q.boardPreset || Q.presetId)); } catch (e) { Q.board = { error: e.message }; }
    render();
  }

  function renderBoard(body) {
    Q.boardPreset = Q.boardPreset || Q.presetId;
    append(body, h("div", { class: "bq-row" }, h("label", {}, "Preset "),
      h("select", { class: "form-control form-control-sm bq-inline", onchange: function (ev) { Q.boardPreset = ev.target.value; loadBoard(); } },
        Q.presets.map(function (p) { return h("option", { value: p.id, selected: p.id === Q.boardPreset }, p.name); }),
        h("option", { value: "custom", selected: Q.boardPreset === "custom" }, "Custom / tried settings")),
      h("span", { class: "text-muted small" }, "Scores only compare within one preset, because the settings change the difficulty.")));
    var b = Q.board;
    if (!b) { append(body, h("p", {}, "Loading...")); return; }
    if (b.error) { append(body, h("div", { class: "alert alert-danger" }, b.error)); return; }
    var medal = function (i) { return ["🥇", "🥈", "🥉"][i] || (i + 1) + "."; };
    append(body, h("div", { class: "bq-cols" },
      h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, "Best per player"), h("div", { class: "card-body p-0" },
        h("table", { class: "table table-sm mb-0 bq-table" }, h("thead", {}, h("tr", {}, ["", "Player", "Best", "Games", "Streak"].map(function (x) { return h("th", {}, x); }))),
          h("tbody", {}, b.players.map(function (r, i) { return h("tr", {}, [medal(i), r.name, r.score, r.games, r.streak].map(function (c) { return h("td", {}, c); })); }))))),
      h("div", {},
        h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, "Top games"), h("div", { class: "card-body p-0" },
          h("table", { class: "table table-sm mb-0 bq-table" }, h("tbody", {}, b.top.map(function (r, i) {
            return h("tr", {}, [medal(i), r.name, r.score + " pts", r.correct + "/" + r.total, fmtDate(r.ended)].map(function (c) { return h("td", {}, c); })); }))))),
        h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, "XP ranking (all presets)"), h("div", { class: "card-body p-0" },
          h("table", { class: "table table-sm mb-0 bq-table" }, h("tbody", {}, b.xp.map(function (r, i) {
            return h("tr", {}, [medal(i), r.name, "level " + r.level, r.xp + " XP"].map(function (c) { return h("td", {}, c); })); }))))))));
  }

  // ---------------------------------------------------------------- stories
  async function loadStories(quiet) {
    try { Q.stories = (await api("game/stories")).stories; } catch (e) { if (!quiet) flash("error", e.message); }
    if (!quiet || Q.tab === "play") render();
  }

  var LEVEL_ORDER = function (k) { return k === "win" ? 1000 : k === "lose" ? -1000 : parseInt(k, 10); };

  function renderStories(body) {
    if (Q.storyEdit) { renderStoryEditor(body); return; }
    var perf = { performer_ids: [] };
    var up = h("input", { type: "number", class: "form-control form-control-sm bq-num", value: 5, min: 1, max: 12 });
    var down = h("input", { type: "number", class: "form-control form-control-sm bq-num", value: 3, min: 1, max: 8 });
    var clothed = { tag_ids: [] };
    append(body, h("div", { class: "card bq-card" }, h("div", { class: "card-body" },
      h("p", {}, "A strip round shows a story of one performer next to the questions: right answers go up (more explicit), wrong ones down (more clothed). " +
        "Reach the top for the win finale, the bottom for the lose finale."),
      h("ol", { class: "bq-howto" },
        h("li", {}, h("b", {}, "New story"), ": give it a name and pick the performer. Their pictures and scenes appear on the right."),
        h("li", {}, "Click a level on the left (0 is the start, +1, +2 … more explicit, −1 … more clothed), then click pictures or scenes on the right to add them. Several per level are shown at random."),
        h("li", {}, "Add levels with ", h("i", {}, "+ level up / + level down"), ". Optionally put a scene into ", h("i", {}, "win finale"), " and ", h("i", {}, "lose finale"), "."),
        h("li", {}, h("b", {}, "Save"), ", go back to the list and press ", h("b", {}, "▶ Play"), ". To change the rules (choices, timer, steps per answer), make a preset with mode ", h("i", {}, "Strip round"), " on the Presets tab.")),
      h("div", { class: "bq-row" },
        h("button", { class: "btn btn-primary", onclick: function () {
          Q.storyEdit = { name: "New story", performer_ids: [], steps: [], _performer_ids: {} };
          Q.storyBrowse = { kind: "image", page: 1, items: [], count: 0 };
          Q.storyTarget = "1";
          render();
        } }, "+ New story"),
        h("button", { class: "btn btn-secondary btn-sm", title: "Folders <library>/.../stories/<story name>/<+1, +2, -1, 0, win, lose>/ - scan them in Stash first", onclick: async function () {
          try { var r = await api("game/stories/import", { method: "POST", body: {} }); flash("ok", "Imported " + r.stories.length + " folder stories (" + r.files + " files)"); loadStories(); }
          catch (e) { flash("error", e.message); }
        } }, "Import folder stories")),
      h("div", { class: "bq-row mt-2" }, h("label", {}, "Generate for "), entityList("performer_ids", "performers", perf, function () {}),
        h("label", {}, " levels up "), up, h("label", {}, " down "), down, h("label", {}, " 'clothed' tag "), entityList("tag_ids", "tags", clothed, function () {}),
        h("button", { class: "btn btn-secondary btn-sm", onclick: async function () {
          if (!perf.performer_ids.length) { flash("error", "Pick a performer"); return; }
          try {
            var s = await api("game/stories/generate", { method: "POST", body: { performer_id: perf.performer_ids[0], up: up.value, down: down.value, clothed_tag_id: clothed.tag_ids[0] } });
            flash("ok", "Story '" + s.name + "' generated with " + s.steps.length + " steps - check it in the editor");
            openStory(s.id);
          } catch (e) { flash("error", e.message); }
        } }, "Generate")),
      h("p", { class: "text-muted small" }, "Generated stories sort the performer's single-performer pictures by how explicit NudeNet finds them; pictures without nudity (or with the 'clothed' tag) become the minus side, random scene previews the win finale."))));
    append(body, h("table", { class: "table table-sm bq-table" },
      h("thead", {}, h("tr", {}, ["Story", "Performers", "Steps", "Levels", "Source", ""].map(function (x) { return h("th", {}, x); }))),
      h("tbody", {}, Q.stories.length ? null : h("tr", {}, h("td", { colspan: 6, class: "text-muted" }, "No stories yet - start with + New story, Import folder stories or Generate.")),
        Q.stories.map(function (s) {
        return h("tr", {}, h("td", {}, s.name), h("td", {}, s.performers.map(function (p) { return p.name; }).join(", ")), h("td", {}, s.steps),
          h("td", {}, s.levels.join(" ")), h("td", {}, s.source),
          h("td", {}, h("button", { class: "btn btn-sm btn-secondary mr-1", onclick: function () { openStory(s.id); } }, "Edit"),
            h("button", { class: "btn btn-sm btn-success mr-1", onclick: function () {
              var story = Q.presets.filter(function (p) { return p.mode === "story"; })[0];
              Q.storyId = s.id;
              startGame(story ? { preset_id: story.id } : { overrides: { mode: "story", story_id: s.id, min_images: 1 } });
            } }, "▶ Play"),
            h("button", { class: "btn btn-sm btn-danger", onclick: async function () {
              if (!window.confirm("Delete story '" + s.name + "'?")) return;
              try { await api("game/stories/" + s.id, { method: "DELETE" }); loadStories(); } catch (e) { flash("error", e.message); }
            } }, "Delete")));
      }))));
  }

  async function openStory(id) {
    try {
      var s = await api("game/stories/" + id);
      s._performer_ids = {};
      (Q.stories.filter(function (x) { return x.id === id; })[0] || { performers: [] }).performers.forEach(function (p) { s._performer_ids[p.id] = p.name; });
      Q.storyEdit = s; Q.storyBrowse = { kind: "image", page: 1, items: [], count: 0 }; Q.storyTarget = "1";
      render(); browseStory();
    } catch (e) { flash("error", e.message); }
  }

  async function browseStory() {
    var s = Q.storyEdit, b = Q.storyBrowse;
    if (!s || !s.performer_ids.length) return;
    try {
      var r = await api("game/story-media?performer_id=" + s.performer_ids[0] + "&kind=" + b.kind + "&page=" + b.page);
      b.items = r.items; b.count = r.count; render();
    } catch (e) { flash("error", e.message); }
  }

  function renderStoryEditor(body) {
    var s = Q.storyEdit;
    Q.storyBrowse = Q.storyBrowse || { kind: "image", page: 1, items: [], count: 0 };
    var b = Q.storyBrowse;
    var levels = {};
    s.steps.forEach(function (st) { (levels[st.level] = levels[st.level] || []).push(st); });
    var keys = Object.keys(levels);
    s._extra = s._extra || [];
    ["win", "lose", "0", "1", "-1"].concat(s._extra).forEach(function (k) { if (keys.indexOf(k) < 0) keys.push(k); });
    var nums = keys.filter(function (k) { return k !== "win" && k !== "lose"; }).map(Number);
    var maxUp = Math.max.apply(null, nums.concat([1])), maxDown = Math.min.apply(null, nums.concat([-1]));
    var order = ["win"];
    for (var i = maxUp; i >= maxDown; i--) order.push(String(i));
    order.push("lose");
    var target = Q.storyTarget || "1";

    function stepThumb(st) {
      var label = st.kind === "image" ? null : (st.kind === "preview" ? "preview" : "scene " + (st.start || 0) + "-" + (st.end || "end") + " s");
      var thumb = st.kind === "image" ? h("img", { src: "/image/" + st.media_id + "/thumbnail", loading: "lazy" }) :
        h("img", { src: "/scene/" + st.media_id + "/screenshot", loading: "lazy" });
      return h("div", { class: "bq-step" }, thumb, label ? h("div", { class: "bq-step-label" }, label) : null,
        h("a", { href: "#", class: "bq-step-del", onclick: function (ev) { ev.preventDefault(); s.steps.splice(s.steps.indexOf(st), 1); render(); } }, "×"));
    }

    append(body, h("div", { class: "bq-row" },
      h("button", { class: "btn btn-secondary btn-sm", onclick: function () { Q.storyEdit = null; loadStories(); } }, "← Stories"),
      h("input", { class: "form-control form-control-sm bq-inline", value: s.name, onchange: function (ev) { s.name = ev.target.value; } }),
      h("label", {}, " Performer "), entityList("performer_ids", "performers", s, function () { b.page = 1; browseStory(); }),
      h("button", { class: "btn btn-primary btn-sm", onclick: async function () {
        try {
          var body = { id: s.id, name: s.name, performer_ids: s.performer_ids, steps: s.steps.map(function (st, i) { return Object.assign({}, st, { sort: i }); }) };
          var saved = await api("game/stories", { method: "POST", body: body });
          s.id = saved.id; flash("ok", "Story saved (" + saved.steps.length + " steps)");
        } catch (e) { flash("error", e.message); }
      } }, "Save")));

    append(body, h("div", { class: "bq-story-editor" },
      h("div", { class: "bq-levels" }, order.map(function (k) {
        return h("div", { class: "bq-level" + (k === target ? " target" : "") + (k === "win" || Number(k) > 0 ? " up" : k === "lose" || Number(k) < 0 ? " down" : ""),
          onclick: function () { Q.storyTarget = k; render(); } },
          h("div", { class: "bq-level-name" }, k === "win" ? "🏆 win finale" : k === "lose" ? "💀 lose finale" : (Number(k) > 0 ? "+" : "") + k),
          h("div", { class: "bq-level-steps" }, (levels[k] || []).map(stepThumb)));
      }), h("div", { class: "bq-row" },
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { Q.storyTarget = String(maxUp + 1); s._extra.push(String(maxUp + 1)); render(); } }, "+ level up"),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { Q.storyTarget = String(maxDown - 1); s._extra.push(String(maxDown - 1)); render(); } }, "+ level down"),
        h("span", { class: "text-muted small" }, "Click a level, then click pictures or scenes in the list to add them."))),
      h("div", { class: "bq-browser" },
        h("div", { class: "bq-row" },
          h("select", { class: "form-control form-control-sm bq-inline", onchange: function (ev) { b.kind = ev.target.value; b.page = 1; browseStory(); } },
            h("option", { value: "image", selected: b.kind === "image" }, "Images"), h("option", { value: "scene", selected: b.kind === "scene" }, "Scenes & markers")),
          h("button", { class: "btn btn-sm btn-secondary", disabled: b.page <= 1, onclick: function () { b.page--; browseStory(); } }, "‹"),
          h("span", {}, "page " + b.page + " / " + Math.max(1, Math.ceil(b.count / 60))),
          h("button", { class: "btn btn-sm btn-secondary", disabled: b.page * 60 >= b.count, onclick: function () { b.page++; browseStory(); } }, "›"),
          h("span", { class: "badge badge-info" }, "adding to " + (target === "win" || target === "lose" ? target : (Number(target) > 0 ? "+" : "") + target))),
        !s.performer_ids.length ? h("p", { class: "text-muted" }, "Pick the story's performer first.") : null,
        h("div", { class: "bq-browse-grid" }, b.items.map(function (it) {
          if (b.kind === "image") return h("img", { src: "/image/" + it.id + "/thumbnail", loading: "lazy", title: it.title, onclick: function () {
            s.steps.push({ level: target, kind: "image", media_id: it.id }); render(); } });
          return h("div", { class: "bq-scene" }, h("img", { src: "/scene/" + it.id + "/screenshot", loading: "lazy" }),
            h("div", { class: "small" }, it.title || ("Scene " + it.id)),
            h("button", { class: "btn btn-xs btn-secondary", onclick: function () { s.steps.push({ level: target, kind: "preview", media_id: it.id }); render(); } }, "+ preview"),
            h("button", { class: "btn btn-xs btn-secondary", onclick: function () {
              var a = window.prompt("Start second", "0"); if (a === null) return;
              var e2 = window.prompt("End second (empty = to the end)", ""); s.steps.push({ level: target, kind: "scene", media_id: it.id, start: parseFloat(a) || 0, end: e2 ? parseFloat(e2) : null }); render();
            } }, "+ part"),
            it.markers.map(function (mk) {
              return h("button", { class: "btn btn-xs btn-outline-info", title: mk.start + " s", onclick: function () {
                s.steps.push({ level: target, kind: "scene", media_id: it.id, start: mk.start, end: mk.end || mk.start + 20 }); render(); } }, "+ " + (mk.title || "marker"));
            }));
        })))));
  }

  // -------------------------------------------------------------- stickers
  function renderStickers(body) {
    var sets = [["right", "When right"], ["wrong", "When wrong"], ["both", "Both"], ["censor", "Censor stickers (Beta Safe effect \u0027Sticker\u0027 - one is picked per covered area; none uploaded = pink heart)"]];
    append(body, h("p", {}, "Small pictures with a transparent background (PNG, WebP or GIF, at most 2 MB) fly across the screen with the 'Stickers' effect. " +
      "They are kept in /var/lib/beta-safe/stickers/ on the server - files dropped there directly work too."));
    sets.forEach(function (s) {
      var input = h("input", { type: "file", accept: "image/png,image/webp,image/gif", multiple: true, class: "form-control-file bq-inline" });
      append(body, h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, s[1]), h("div", { class: "card-body" },
        h("div", { class: "bq-row" }, input, h("button", { class: "btn btn-primary btn-sm", onclick: async function () {
          if (!input.files.length) return;
          var fd = new FormData();
          Array.prototype.forEach.call(input.files, function (f) { fd.append("file", f, f.name); });
          try { var r = await api("game/stickers?set=" + s[0], { method: "POST", form: fd }); Q.stickers = r.stickers; flash("ok", r.saved.length + " sticker(s) uploaded"); }
          catch (e) { flash("error", e.message); }
        } }, "Upload")),
        h("div", { class: "bq-stickers" }, Q.stickers.filter(function (x) { return x.set === s[0]; }).map(function (x) {
          return h("div", { class: "bq-sticker" }, h("img", { src: url(x.url) }), h("a", { href: "#", class: "bq-step-del", onclick: async function (ev) {
            ev.preventDefault();
            try { Q.stickers = (await api("game/stickers/" + s[0] + "/" + encodeURIComponent(x.name), { method: "DELETE" })).stickers; render(); }
            catch (e) { flash("error", e.message); }
          } }, "×"));
        })))));
    });
    append(body, h("div", { class: "card bq-card" }, h("div", { class: "card-header" }, "Try the effects"), h("div", { class: "card-body" },
      FX.list().map(function (e) { return h("button", { class: "btn btn-sm btn-secondary mr-1 mb-1", onclick: function () { FX.play(e, 70, ["rain", "glass", "shake", "deflate", "wilt", "thumbs"].indexOf(e) < 0); } }, cap(e)); }),
      h("div", { class: "mt-2" }, ["right", "wrong", "fanfare", "up", "down"].map(function (snd) {
        return h("button", { class: "btn btn-sm btn-outline-light mr-1", onclick: function () { Sound.unlock(); Sound.play(snd); } }, "♪ " + snd); })))));
  }

  // ---------------------------------------------------------------- mount
  function mount(el) {
    Q.root = el;
    Q.game = null;
    render();
    loadBase().then(onTab);
  }

  function registerAll() {
    var PA = window.PluginApi;
    if (!PA || !PA.React || !PA.register || !PA.register.route) return false;
    var React = PA.React;
    function Page() {
      var ref = React.useRef(null);
      React.useEffect(function () {
        if (ref.current) mount(ref.current);
        return function () { stopTimers(); Q.root = null; };
      }, []);
      return React.createElement("div", { ref: ref, className: "bq-page container-fluid" });
    }
    PA.register.route(ROUTE, Page);
    try {
      // a tab with icon and name between Stash's own ones (same markup as Stash's menu entries)
      var lib = PA.libraries || {};
      var icon = (lib.FontAwesomeSolid || {}).faGamepad;
      var FA = lib.ReactFontAwesome && lib.ReactFontAwesome.FontAwesomeIcon;
      var iconClass = "nav-menu-icon d-block d-xl-inline mb-2 mb-xl-0";
      PA.patch.before("MainNavBar.MenuItems", function (props) {
        var link = React.createElement("div", {
          key: "bq-nav", "data-bq-nav": "1", className: "col-4 col-sm-3 col-md-2 col-lg-auto nav-link"
        }, React.createElement("a", {
          href: ROUTE, onClick: goTo, title: TITLE,
          className: "minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center btn btn-primary"
        }, FA && icon ? React.createElement(FA, { icon: icon, className: "fa-icon " + iconClass })
          : React.createElement("span", { className: iconClass }, "🎮"),
          React.createElement("span", null, NAV_LABEL)));
        return [Object.assign({}, props, { children: [].concat(props.children || [], [link]) })];
      });
    } catch (e) { console.warn("Body Quiz: nav patch failed", e); }
    return true;
  }

  function goTo(ev) {
    var PA = window.PluginApi;
    var hist = PA && PA.utils && PA.utils.history;
    if (ev) ev.preventDefault();
    if (hist && hist.push) hist.push(ROUTE);
    else { window.history.pushState({}, "", ROUTE); window.dispatchEvent(new PopStateEvent("popstate")); }
  }

  function ensureNavFallback() {
    if (document.querySelector("[data-bq-nav]")) return;
    var nav = document.querySelector(".navbar-nav") || document.querySelector("nav");
    if (!nav) return;
    nav.appendChild(h("a", { href: ROUTE, class: "nav-link bq-nav-fallback", "data-bq-nav": "1", onclick: goTo }, NAV_LABEL));
  }

  registerAll();
  var tries = 0;
  var navTimer = setInterval(function () {
    ensureNavFallback();
    if (++tries > 20 || document.querySelector("[data-bq-nav]")) clearInterval(navTimer);
  }, 1000);
})();
