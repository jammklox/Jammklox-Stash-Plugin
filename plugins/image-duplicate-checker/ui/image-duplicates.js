/* Image Duplicate Checker - Stash UI (plain JS, no build step).
 * Page /image-duplicates: start a search (plugin task), review groups of similar images,
 * pick the one to keep, merge metadata into it and delete the others. */
(function () {
  "use strict";

  var PLUGIN_ID = "image-duplicate-checker";
  var TASK_NAME = "Find duplicate images";
  // Not under /plugin/... - that prefix is served by Stash's plugin asset handler (404 on reload).
  var ROUTE = "/image-duplicates";
  var TILE_LIMIT = 24;    // images shown per group before "show all"
  var POLL_MS = 2000;

  // ------------------------------------------------------------ helpers
  function h(tag, attrs) {
    var el = document.createElement(tag);
    attrs = attrs || {};
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.indexOf("on") === 0 && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else if (k === "disabled") el.disabled = !!v;
      else el.setAttribute(k, v === true ? "" : v);
    });
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }
  function append(el, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) { child.forEach(function (c) { append(el, c); }); return; }
    el.appendChild(typeof child === "string" || typeof child === "number"
      ? document.createTextNode(String(child)) : child);
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function fmtBytes(n) {
    if (n === null || n === undefined) return "?";
    if (n < 1048576) return Math.max(0, Math.round(n / 1024)) + " KB";
    if (n < 1073741824) return (n / 1048576).toFixed(1) + " MB";
    return (n / 1073741824).toFixed(2) + " GB";
  }
  function fmtNum(n) { return (n || 0).toLocaleString(); }
  function fmtDate(ts) { return ts ? new Date(ts * 1000).toLocaleString() : "-"; }
  function fmtSecs(s) {
    s = Math.round(s || 0);
    return s < 90 ? s + " s" : Math.floor(s / 60) + " min " + (s % 60) + " s";
  }
  function store(key, value) {
    try {
      if (value === undefined) return JSON.parse(localStorage.getItem("idc-" + key));
      localStorage.setItem("idc-" + key, JSON.stringify(value));
    } catch (e) { /* storage disabled */ }
    return null;
  }
  function popcount64(a, b) {
    if (!a || !b) return null;
    try {
      var x = BigInt("0x" + a) ^ BigInt("0x" + b), n = 0;
      while (x) { x &= x - 1n; n++; }
      return n;
    } catch (e) { return null; }
  }
  function fmtFormat(f) { f = String(f || "").toUpperCase(); return f === "MJPEG" ? "JPEG" : f; }
  function basename(p) { return String(p || "").split(/[\\/]/).pop(); }
  function dirname(p) { var s = String(p || ""); var i = Math.max(s.lastIndexOf("/"), s.lastIndexOf("\\")); return i > 0 ? s.slice(0, i) : ""; }

  // ------------------------------------------------------------- language
  // German when Stash's interface language is German, English otherwise.
  var LANG = store("lang") === "de" ? "de" : "en";
  function T(en, de) { return LANG === "de" ? de : en; }
  function loadLanguage() {
    return gql("query IDCLang { configuration { interface { language } } }").then(function (d) {
      var code = (((d || {}).configuration || {}).interface || {}).language || "";
      var next = /^de/i.test(code) ? "de" : "en";
      store("lang", next);
      if (next !== LANG) { LANG = next; render(); }
    }).catch(function () { /* keep the last known language */ });
  }

  async function gql(query, variables) {
    var res = await fetch("/graphql", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: query, variables: variables || {} })
    });
    // An expired Stash login answers 401 with an empty body (verified v0.32).
    if (res.status === 401 || (res.redirected && /\/login/.test(res.url))) {
      if (!S.loggedOut) { S.loggedOut = true; render(); }
      throw new Error(T("Your Stash login has expired. Please log in again.",
                        "Deine Stash-Anmeldung ist abgelaufen. Bitte neu anmelden."));
    }
    var text = await res.text();
    var json = null;
    try { json = text ? JSON.parse(text) : null; } catch (e) { /* reported below */ }
    if (!json) throw new Error(T("Stash answered HTTP ", "Stash antwortete HTTP ") + res.status);
    if (S.loggedOut) { S.loggedOut = false; render(); }
    if (json.errors && json.errors.length) {
      throw new Error(json.errors.map(function (e) { return e.message; }).join("; "));
    }
    return json.data;
  }

  async function op(args) {
    var data = await gql(
      "mutation IDCOp($p: ID!, $a: Map) { runPluginOperation(plugin_id: $p, args: $a) }",
      { p: PLUGIN_ID, a: args });
    var out = data.runPluginOperation;
    if (out && typeof out === "object" && out.error && !out.output) throw new Error(out.error);
    return out;
  }

  // ------------------------------------------------------------- state
  var MERGE_DEFAULTS = { tags: true, performers: true, galleries: true, urls: true, rating: true,
                         organized: true, fill: true, o_counter: true };
  var S = {
    env: null,
    search: null,          // {distance, skip_same_gallery, path} - form values
    page: 1,
    perPage: store("perPage") || 20,
    sort: store("sort") || "savings",
    keepRule: store("keepRule") || "resolution",
    keepRule2: store("keepRule2") || (store("keepRule") === "quality" ? "resolution" : "quality"),
    mergeOpts: Object.assign({}, MERGE_DEFAULTS, store("mergeOpts") || {}),
    deleteFile: store("deleteFile") !== false,
    showOptions: false,
    data: null,            // {total, page, groups: [...]}
    details: {},           // image id -> GraphQL image
    sel: {},               // group key -> {keep: id, remove: {id: true}}
    expanded: {},          // group key -> show all tiles
    jobId: null,
    job: null,             // last findJob result
    busy: false,
    message: null,
    loggedOut: false,
    compare: null,         // {key, idx, side}
    pollTimer: null
  };
  if (S.keepRule2 === S.keepRule) S.keepRule2 = S.keepRule === "quality" ? "resolution" : "quality";
  var root = null;

  function setMessage(kind, text) { S.message = text ? { kind: kind, text: text } : null; render(); }

  async function guarded(fn) {
    S.busy = true; S.message = null; render();
    try { await fn(); }
    catch (e) { console.error(e); S.message = { kind: "error", text: e.message || String(e) }; }
    S.busy = false; render();
  }

  function running() {
    var st = (S.env && S.env.status) || {};
    return st.state === "running" || (S.job && (S.job.status === "READY" || S.job.status === "RUNNING"));
  }

  // ------------------------------------------------------------- data
  async function refreshEnv() {
    var env = await op({ mode: "env" });
    var wasRunning = running();
    S.env = env;
    if (!S.search) {
      var saved = store("search") || {};
      S.search = {
        distance: saved.distance !== undefined ? saved.distance : env.settings.distance,
        skip_same_gallery: saved.skip_same_gallery !== undefined ? saved.skip_same_gallery : env.settings.skip_same_gallery,
        path: saved.path || ""
      };
    }
    if (S.jobId) {
      try {
        var d = await gql("query IDCJob($i: FindJobInput!) { findJob(input: $i) { id status progress error } }", { i: { id: S.jobId } });
        S.job = d.findJob;
        if (!S.job || S.job.status === "FINISHED" || S.job.status === "CANCELLED" || S.job.status === "FAILED") {
          if (S.job && S.job.status === "CANCELLED") setMessage("warn", T("The search was cancelled.", "Die Suche wurde abgebrochen."));
          if (S.job && S.job.status === "FAILED") setMessage("error", T("The search failed: ", "Die Suche ist fehlgeschlagen: ") + (S.job.error || "?"));
          S.jobId = null; store("jobId", null);
        }
      } catch (e) { S.jobId = null; S.job = null; }
    }
    render();
    if (running()) schedulePoll();
    else if (wasRunning || (!S.data && env.summary)) await loadPage(wasRunning ? 1 : S.page);
  }

  function schedulePoll() {
    clearTimeout(S.pollTimer);
    S.pollTimer = setTimeout(function () {
      if (!root) return;
      refreshEnv().catch(function (e) { setMessage("error", e.message); });
    }, POLL_MS);
  }

  var DETAIL_FIELDS = "id title rating100 o_counter organized date created_at urls " +
    "paths { thumbnail image } studio { id name } tags { id name } performers { id name } " +
    "galleries { id title files { path } folder { path } } " +
    "visual_files { ... on ImageFile { id path size width height format zip_file { path } } " +
    "... on VideoFile { id path size width height format zip_file { path } } }";

  async function loadPage(page) {
    var data = await op({ mode: "groups", page: page || 1, per_page: S.perPage, sort: S.sort });
    S.page = data.page || 1;
    var ids = [];
    (data.groups || []).forEach(function (g) { g.ids.forEach(function (i) { if (!S.details[i]) ids.push(String(i)); }); });
    if (ids.length) {
      var d = await gql("query IDCDetails($ids: [ID!]) { findImages(ids: $ids, filter: {per_page: -1}) { images { " + DETAIL_FIELDS + " } } }", { ids: ids });
      ((d.findImages || {}).images || []).forEach(function (img) { S.details[img.id] = img; });
    }
    (data.groups || []).forEach(function (g) {
      g.ids = g.ids.filter(function (i) { return S.details[i]; }); // deleted outside the plugin
      if (!S.sel[g.key]) S.sel[g.key] = autoSelect(g, S.keepRule, S.keepRule2);
    });
    data.groups = (data.groups || []).filter(function (g) { return g.ids.length > 1; });
    S.data = data;
    render();
  }

  function info(g, id) { return g.info[String(id)] || [0, 0, 0, 0, "", 1]; } // [w, h, size, zip, phash, files]
  function metaCount(id) {
    var d = S.details[id] || {};
    return (d.tags || []).length + (d.performers || []).length + (d.galleries || []).length +
      (d.studio ? 1 : 0) + (d.rating100 ? 1 : 0) + (d.title ? 1 : 0);
  }
  // "Least loss": a copy with clearly fewer pixels (> 2 % less than the biggest of the group)
  // has lost the most. Among copies of practically the same resolution, lossless formats come
  // first, GIF (256 colours) last, then the least compressed file (most bits per pixel).
  // Formats as Stash reports them (JPEG is "mjpeg").
  var LOSSLESS = { png: 1, bmp: 1, tiff: 1, tif: 1, qoi: 1 };
  function formatRank(id) {
    var fmt = String(file0(S.details[id] || {}).format || "").toLowerCase();
    return LOSSLESS[fmt] ? 2 : fmt === "gif" ? 0 : 1;
  }
  function bitsPerPixel(g, id) {
    var f = info(g, id), px = f[0] * f[1];
    return px ? (f[2] * 8) / px / Math.max(1, f[5]) : 0;  // several identical files: one file's share
  }
  // Each rule returns a score per image, higher = keep.
  var RULES = {
    resolution: function (g, i) { var f = info(g, i); return f[0] * f[1]; },
    size: function (g, i) { return info(g, i)[2]; },
    quality: function (g, i) {
      var f = info(g, i), px = f[0] * f[1];
      var maxPx = Math.max.apply(null, g.ids.map(function (o) { var x = info(g, o); return x[0] * x[1]; }));
      var tier = !maxPx || px >= 0.98 * maxPx ? 1 : px / maxPx * 0.98;  // 1 = full resolution
      return tier * 1e7 + formatRank(i) * 1000 + Math.min(bitsPerPixel(g, i), 999);
    },
    metadata: function (g, i) { return metaCount(i); },
    oldest: function (g, i) { return -i; },
    newest: function (g, i) { return i; }
  };
  function keepRules() {
    return [["resolution", T("Highest resolution", "Höchste Auflösung")],
            ["quality", T("Least loss", "Geringster Verlust")],
            ["size", T("Largest file", "Größte Datei")],
            ["metadata", T("Most metadata", "Meiste Metadaten")],
            ["oldest", T("Oldest in Stash", "Älteste in Stash")],
            ["newest", T("Newest in Stash", "Neueste in Stash")]];
  }
  function autoSelect(g, rule, rule2) {
    var ids = g.ids.slice();
    // first rule, then the second stage for ties, then fixed fallbacks
    var order = [rule, rule2 || S.keepRule2, "resolution", "size", "oldest"]
      .filter(function (r, k, all) { return RULES[r] && all.indexOf(r) === k; });
    ids.sort(function (a, b) {
      for (var k = 0; k < order.length; k++) {
        var d = RULES[order[k]](g, b) - RULES[order[k]](g, a);
        if (Math.abs(d) > 1e-9) return d;
      }
      return a - b;
    });
    var keep = ids[0], remove = {};
    // files inside zip archives are never deleted by Stash, so they are not ticked automatically
    ids.slice(1).forEach(function (i) { if (!info(g, i)[3]) remove[i] = true; });
    return { keep: keep, remove: remove };
  }
  function setKeepRules(rule, rule2) {
    if (rule2 === rule) rule2 = rule === "quality" ? "resolution" : "quality";
    S.keepRule = rule; S.keepRule2 = rule2;
    store("keepRule", rule); store("keepRule2", rule2);
    ((S.data || {}).groups || []).forEach(function (g) { S.sel[g.key] = autoSelect(g, rule, rule2); });
    render();
  }
  function removeIds(key) {
    var sel = S.sel[key] || { remove: {} };
    return Object.keys(sel.remove).filter(function (i) { return sel.remove[i] && String(i) !== String(sel.keep); }).map(Number);
  }
  function findGroup(key) {
    return ((S.data || {}).groups || []).filter(function (g) { return g.key === key; })[0];
  }
  function dropGroup(key, openGroups) {
    if (!S.data) return;
    S.data.groups = S.data.groups.filter(function (g) { return g.key !== key; });
    S.data.total = typeof openGroups === "number" ? openGroups : Math.max(0, S.data.total - 1);
    delete S.sel[key];
    if (S.env && S.env.summary) S.env.summary.open_groups = S.data.total;
  }

  // ------------------------------------------------------------- actions
  function startSearch() {
    guarded(async function () {
      var s = S.search;
      store("search", s);
      var d = await gql("mutation IDCRun($p: ID!, $t: String, $a: Map) { runPluginTask(plugin_id: $p, task_name: $t, args_map: $a) }",
        { p: PLUGIN_ID, t: TASK_NAME, a: { mode: "scan", distance: String(s.distance), skip_same_gallery: !!s.skip_same_gallery, path: s.path || "" } });
      S.jobId = d.runPluginTask; store("jobId", S.jobId);
      S.job = { status: "READY" };
      S.data = null; S.sel = {}; S.details = {}; S.expanded = {};
      schedulePoll();
    });
  }

  function confirmText(keepId, rem) {
    var zip = rem.filter(function (i) { var d = S.details[i]; return d && isZip(d); }).length;
    var lines = [];
    if (keepId) lines.push(T("Keep image ", "Behalte Bild ") + keepId + T(" and copy the selected metadata into it.", " und übernimm die gewählten Metadaten."));
    lines.push((S.deleteFile ? T("DELETE the files of ", "LÖSCHE die Dateien von ") : T("Remove from Stash (files stay on disk): ", "Aus Stash entfernen (Dateien bleiben): ")) +
      rem.length + T(" image(s).", " Bild(ern)."));
    if (zip) lines.push(zip + T(" of them are inside zip archives: Stash never deletes files inside a zip. They only disappear from Stash, and come back if the zip is scanned again after a change.",
      " davon liegen in Zip-Archiven: Stash löscht Dateien in Zips nie. Sie verschwinden nur aus Stash und kommen zurück, wenn das Zip nach einer Änderung neu gescannt wird."));
    return lines.join("\n");
  }

  function mergeGroup(key, ask) {
    var g = findGroup(key), sel = S.sel[key];
    var rem = removeIds(key);
    if (!g || !sel || !rem.length) { setMessage("warn", T("Tick at least one image to remove.", "Mindestens ein Bild zum Entfernen ankreuzen.")); return Promise.resolve(false); }
    if (ask !== false && !window.confirm(confirmText(sel.keep, rem))) return Promise.resolve(false);
    return op({ mode: "merge", key: key, keep: String(sel.keep), remove: rem.map(String), options: S.mergeOpts, delete_file: S.deleteFile })
      .then(function (r) { dropGroup(key, r.open_groups); return true; });
  }

  function deleteGroup(key) {
    var rem = removeIds(key);
    if (!rem.length) { setMessage("warn", T("Tick at least one image to remove.", "Mindestens ein Bild zum Entfernen ankreuzen.")); return; }
    if (!window.confirm(confirmText(null, rem))) return;
    guarded(async function () {
      var r = await op({ mode: "delete", key: key, ids: rem.map(String), delete_file: S.deleteFile });
      dropGroup(key, r.open_groups);
      await refillIfEmpty();
    });
  }

  function ignoreGroup(key, permanent) {
    var g = findGroup(key);
    if (!g) return;
    guarded(async function () {
      var r = await op(permanent ? { mode: "ignore", key: key, ids: g.ids.map(String) } : { mode: "dismiss", key: key });
      dropGroup(key, r.open_groups);
      await refillIfEmpty();
    });
  }

  function mergeAllOnPage() {
    var groups = ((S.data || {}).groups || []).filter(function (g) { return removeIds(g.key).length; });
    if (!groups.length) { setMessage("warn", T("Nothing is ticked on this page.", "Auf dieser Seite ist nichts angekreuzt.")); return; }
    var total = groups.reduce(function (n, g) { return n + removeIds(g.key).length; }, 0);
    var msg = T("Merge ", "Zusammenführen: ") + groups.length + T(" groups on this page: keep the marked image of each, copy metadata into it and ", " Gruppen dieser Seite – je das markierte Bild behalten, Metadaten übernehmen und ") +
      (S.deleteFile ? T("DELETE the files of ", "die Dateien von ") + total + T(" images.", " Bildern LÖSCHEN.") : T("remove ", "") + total + T(" images from Stash.", " Bilder aus Stash entfernen."));
    if (!window.confirm(msg)) return;
    guarded(async function () {
      var done = 0;
      for (var i = 0; i < groups.length; i++) {
        S.message = { kind: "info", text: T("Merging group ", "Führe Gruppe ") + (i + 1) + " / " + groups.length + T("…", " zusammen…") };
        render();
        if (await mergeGroup(groups[i].key, false)) done++;
      }
      await refillIfEmpty();
      S.message = { kind: "ok", text: done + T(" groups merged.", " Gruppen zusammengeführt.") };
    });
  }

  async function refillIfEmpty() {
    if (S.data && !S.data.groups.length && S.data.total > 0) await loadPage(Math.min(S.page, Math.ceil(S.data.total / S.perPage)));
  }

  function generateMissing() {
    guarded(async function () {
      await op({ mode: "generate" });
      S.message = { kind: "ok", text: T("Stash is generating the missing image phashes (see the job queue). Search again when it is done.",
        "Stash erzeugt die fehlenden Bild-Phashes (siehe Job-Warteschlange). Danach erneut suchen.") };
    });
  }

  function clearIgnored() {
    if (!window.confirm(T("Forget every \"not duplicates\" decision? Those groups come back with the next search.",
      "Alle \"keine Duplikate\"-Entscheidungen vergessen? Diese Gruppen erscheinen bei der nächsten Suche wieder."))) return;
    guarded(async function () { await op({ mode: "clear_ignored" }); await refreshEnv(); });
  }

  // ------------------------------------------------------------- render
  function isZip(d) { return (d.visual_files || []).some(function (f) { return f && f.zip_file; }); }
  function file0(d) { return (d.visual_files || [])[0] || {}; }

  function render() {
    if (!root) return;
    clear(root);
    root.appendChild(h("div", { class: "idc-hero" },
      h("div", null,
        h("h2", { text: T("Image duplicates", "Bild-Duplikate") }),
        h("div", { class: "idc-muted", text: T("Finds images with the same or a similar perceptual hash. Pick the copy to keep, merge the metadata into it and delete the rest.",
          "Findet Bilder mit gleichem oder ähnlichem Wahrnehmungs-Hash. Wähle die Kopie, die bleibt, übernimm die Metadaten und lösche den Rest.") })),
      S.env ? h("span", { class: "idc-badge", text: "v" + S.env.version }) : null));
    if (S.loggedOut) root.appendChild(h("div", { class: "idc-msg idc-msg-error" }, T("Your Stash login has expired. ", "Deine Stash-Anmeldung ist abgelaufen. "), h("a", { href: "/login" }, T("Log in again", "Neu anmelden"))));
    if (S.message) root.appendChild(h("div", { class: "idc-msg idc-msg-" + S.message.kind }, S.message.text,
      h("button", { class: "idc-x", title: T("Close", "Schließen"), onclick: function () { setMessage(null); } }, "×")));
    if (!S.env) { root.appendChild(h("div", { class: "idc-panel idc-muted", text: T("Loading…", "Lade…") })); return; }
    root.appendChild(renderSearch());
    if (running()) return;
    if (S.env.summary) root.appendChild(renderResults());
    if (S.compare) renderCompare();
  }

  var DISTANCES = function () {
    return [[0, T("0 – identical phash (exact copies, other formats)", "0 – identischer Phash (exakte Kopien, andere Formate)")],
            [2, T("2 – very close", "2 – sehr ähnlich")],
            [4, T("4 – close (recommended)", "4 – ähnlich (empfohlen)")],
            [6, T("6 – medium", "6 – mittel")],
            [8, T("8 – loose (more false matches)", "8 – locker (mehr Fehltreffer)")],
            [10, T("10 – very loose (slow on big libraries)", "10 – sehr locker (langsam bei großen Bibliotheken)")],
            [12, T("12 – experimental", "12 – experimentell")]];
  };

  function renderSearch() {
    var s = S.search, env = S.env, st = env.status || {}, sum = env.summary;
    var panel = h("div", { class: "idc-panel" });
    var form = h("div", { class: "idc-form" },
      h("label", null, h("small", { text: T("Distance (bits of 64 that may differ)", "Distanz (Bits von 64, die abweichen dürfen)") }),
        h("select", { class: "form-control", disabled: running(), onchange: function (e) { s.distance = Number(e.target.value); } },
          DISTANCES().map(function (d) { return h("option", { value: d[0], selected: Number(s.distance) === d[0] ? "selected" : null, text: d[1] }); }))),
      h("label", null, h("small", { text: T("Only paths containing (optional)", "Nur Pfade mit (optional)") }),
        h("input", { class: "form-control", value: s.path, placeholder: "/data/images/…", disabled: running(), oninput: function (e) { s.path = e.target.value; } })),
      h("label", { class: "idc-check" },
        h("input", { type: "checkbox", checked: s.skip_same_gallery, disabled: running(), onchange: function (e) { s.skip_same_gallery = e.target.checked; } }),
        h("span", { text: T("Don't pair images of the same gallery (photo series)", "Bilder derselben Galerie nicht paaren (Fotoserien)") })),
      h("button", { class: "btn btn-primary", disabled: S.busy || running(), onclick: startSearch },
        sum ? T("Search again", "Erneut suchen") : T("Search duplicates", "Duplikate suchen")));
    panel.appendChild(form);

    if (running()) {
      var queued = S.job && S.job.status === "READY" && st.state !== "running";
      var p = st.state === "running" ? st.progress || 0 : 0;
      var phase = queued ? T("Waiting in Stash's job queue…", "Wartet in der Stash-Job-Warteschlange…")
        : st.phase === "group" ? T("Comparing hashes…", "Vergleiche Hashes…")
        : T("Loading image hashes from Stash", "Lade Bild-Hashes aus Stash") + (st.total ? " (" + fmtNum(st.seen) + " / " + fmtNum(st.total) + ")" : "") + "…";
      panel.appendChild(h("div", { class: "idc-progress-wrap" },
        h("div", { class: "idc-progress" }, h("div", { class: "idc-progress-bar", style: "width:" + Math.round(p * 100) + "%" })),
        h("small", { class: "idc-muted", text: phase + (st.started && !queued ? " · " + fmtSecs(Date.now() / 1000 - st.started) : "") })));
      return panel;
    }
    if (st.state === "stale") panel.appendChild(h("div", { class: "idc-msg idc-msg-warn", text: T("The last search stopped before it finished. Start it again.", "Die letzte Suche wurde nicht fertig. Bitte neu starten.") }));
    if (st.state === "error") panel.appendChild(h("div", { class: "idc-msg idc-msg-error", text: T("The last search failed: ", "Die letzte Suche ist fehlgeschlagen: ") + (st.error || "?") }));

    if (sum) {
      var stt = sum.stats || {}, o = sum.options || {};
      var kv = [
        [T("Last search", "Letzte Suche"), fmtDate(sum.created) + " · " + T("distance ", "Distanz ") + o.distance + (o.path ? " · " + o.path : "") + (o.skip_same_gallery ? T(" · no same-gallery pairs", " · ohne Paare derselben Galerie") : "")],
        [T("Images checked", "Geprüfte Bilder"), fmtNum(stt.with_phash) + " / " + fmtNum(stt.images)],
        [T("Open groups", "Offene Gruppen"), fmtNum(sum.open_groups) + " / " + fmtNum(stt.groups)],
        [T("Could free (estimate)", "Freizugeben (Schätzung)"), fmtBytes(sum.open_savings)],
        [T("Duration", "Dauer"), fmtSecs((stt.fetch_seconds || 0) + (stt.group_seconds || 0)) + " (" + T("load ", "laden ") + fmtSecs(stt.fetch_seconds) + ", " + T("compare ", "vergleichen ") + fmtSecs(stt.group_seconds) + ")"]
      ];
      panel.appendChild(h("div", { class: "idc-kv-grid" }, kv.map(function (x) { return h("div", { class: "idc-kv" }, h("small", { text: x[0] }), h("strong", { text: String(x[1]) })); })));
      if (stt.without_phash) {
        panel.appendChild(h("div", { class: "idc-msg idc-msg-warn" },
          fmtNum(stt.without_phash) + T(" images have no phash yet and were skipped.", " Bilder haben noch keinen Phash und wurden übersprungen."),
          h("button", { class: "btn btn-sm btn-secondary idc-ml", disabled: S.busy, onclick: generateMissing }, T("Generate missing phashes", "Fehlende Phashes erzeugen"))));
      }
    } else {
      panel.appendChild(h("p", { class: "idc-muted", text: T("No search yet. Stash needs image phashes first: Settings → Tasks → Generate → \"Image perceptual hashes\".",
        "Noch keine Suche. Stash braucht zuerst Bild-Phashes: Einstellungen → Aufgaben → Generieren → \"Bild-Wahrnehmungs-Hashes\".") }));
    }
    if (env.ignored) {
      panel.appendChild(h("small", { class: "idc-muted" }, fmtNum(env.ignored) + T(" groups are marked \"not duplicates\". ", " Gruppen sind als \"keine Duplikate\" markiert. "),
        h("a", { href: "#", onclick: function (e) { e.preventDefault(); clearIgnored(); } }, T("Forget them", "Vergessen"))));
    }
    return panel;
  }

  function renderResults() {
    var wrap = h("div", null);
    var data = S.data;
    // toolbar
    var pages = data ? Math.max(1, Math.ceil(data.total / S.perPage)) : 1;
    wrap.appendChild(h("div", { class: "idc-toolbar" },
      h("label", null, h("small", { text: T("Sort", "Sortierung") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { S.sort = e.target.value; store("sort", S.sort); guarded(function () { return loadPage(1); }); } },
          [["savings", T("Most space to free", "Am meisten Speicher frei")], ["count", T("Most images", "Meiste Bilder")], ["newest", T("Newest images", "Neueste Bilder")], ["oldest", T("Oldest images", "Älteste Bilder")]]
            .map(function (o) { return h("option", { value: o[0], selected: S.sort === o[0] ? "selected" : null, text: o[1] }); }))),
      h("label", { title: T("Least loss = full resolution first (copies with more than 2 % fewer pixels lose), then a lossless format (PNG, BMP, TIFF) over a lossy one, then the least compressed file (most bits per pixel)",
          "Geringster Verlust = zuerst volle Auflösung (Kopien mit über 2 % weniger Pixeln verlieren), dann verlustfreies Format (PNG, BMP, TIFF) vor verlustbehaftetem, dann die am wenigsten komprimierte Datei (meiste Bit pro Pixel)") },
        h("small", { text: T("Keep automatically", "Automatisch behalten") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { setKeepRules(e.target.value, S.keepRule2); } },
          keepRules().map(function (o) { return h("option", { value: o[0], selected: S.keepRule === o[0] ? "selected" : null, text: o[1] }); }))),
      h("label", { title: T("Decides when the first rule is a tie, e.g. two copies with the same resolution", "Entscheidet bei Gleichstand der ersten Regel, z. B. zwei Kopien mit gleicher Auflösung") },
        h("small", { text: T("then, if equal", "danach, bei Gleichstand") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { setKeepRules(S.keepRule, e.target.value); } },
          keepRules().filter(function (o) { return o[0] !== S.keepRule; })
            .map(function (o) { return h("option", { value: o[0], selected: S.keepRule2 === o[0] ? "selected" : null, text: o[1] }); }))),
      h("label", null, h("small", { text: T("Groups per page", "Gruppen pro Seite") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { S.perPage = Number(e.target.value); store("perPage", S.perPage); guarded(function () { return loadPage(1); }); } },
          [10, 20, 50, 100].map(function (n) { return h("option", { value: n, selected: S.perPage === n ? "selected" : null, text: String(n) }); }))),
      h("label", { class: "idc-check" },
        h("input", { type: "checkbox", checked: S.deleteFile, onchange: function (e) { S.deleteFile = e.target.checked; store("deleteFile", S.deleteFile); render(); } }),
        h("span", { text: T("Delete files from disk", "Dateien von der Platte löschen") })),
      h("button", { class: "btn btn-sm btn-secondary", onclick: function () { S.showOptions = !S.showOptions; render(); } }, T("What to merge ▾", "Was übernehmen ▾")),
      h("span", { class: "idc-grow" }),
      h("button", { class: "btn btn-sm btn-danger", disabled: S.busy || !data || !data.groups.length, onclick: mergeAllOnPage }, T("Merge all on this page", "Alle auf dieser Seite zusammenführen"))));
    if (!S.deleteFile) wrap.appendChild(h("div", { class: "idc-msg idc-msg-warn", text: T("Files stay on disk: the removed images come back with the next library scan.",
      "Dateien bleiben auf der Platte: entfernte Bilder kommen beim nächsten Bibliotheks-Scan zurück.") }));
    if (S.showOptions) wrap.appendChild(renderMergeOptions());

    if (!data) { wrap.appendChild(h("div", { class: "idc-panel idc-muted", text: T("Loading groups…", "Lade Gruppen…") })); return wrap; }
    if (!data.groups.length) {
      wrap.appendChild(h("div", { class: "idc-panel idc-empty", text: data.total ? T("Loading…", "Lade…") : T("No open duplicate groups. 🎉", "Keine offenen Duplikat-Gruppen. 🎉") }));
      return wrap;
    }
    wrap.appendChild(pager(pages));
    data.groups.forEach(function (g, idx) { wrap.appendChild(renderGroup(g, (S.page - 1) * S.perPage + idx + 1)); });
    wrap.appendChild(pager(pages));
    return wrap;
  }

  function renderMergeOptions() {
    var opts = [["tags", T("Tags (all of them)", "Tags (alle)")], ["performers", T("Performers (all)", "Darsteller (alle)")],
      ["galleries", T("Galleries (kept image joins them)", "Galerien (behaltenes Bild kommt dazu)")], ["urls", "URLs"],
      ["rating", T("Highest rating", "Höchste Bewertung")], ["organized", T("Organized flag", "Organisiert-Markierung")],
      ["fill", T("Title, date, studio, details … where the kept one is empty", "Titel, Datum, Studio, Details … wo das behaltene leer ist")],
      ["o_counter", T("Add up O-counts", "O-Zähler addieren")]];
    return h("div", { class: "idc-panel idc-options" }, opts.map(function (o) {
      return h("label", { class: "idc-check" },
        h("input", { type: "checkbox", checked: S.mergeOpts[o[0]], onchange: function (e) { S.mergeOpts[o[0]] = e.target.checked; store("mergeOpts", S.mergeOpts); } }),
        h("span", { text: o[1] }));
    }));
  }

  function pager(pages) {
    function go(p) { guarded(function () { return loadPage(p); }); window.scrollTo(0, 0); }
    return h("div", { class: "idc-pager" },
      h("button", { class: "btn btn-sm btn-secondary", disabled: S.page <= 1 || S.busy, onclick: function () { go(S.page - 1); } }, "‹"),
      h("span", { text: T("Page ", "Seite ") + S.page + " / " + pages + " · " + fmtNum(S.data.total) + T(" groups", " Gruppen") }),
      h("button", { class: "btn btn-sm btn-secondary", disabled: S.page >= pages || S.busy, onclick: function () { go(S.page + 1); } }, "›"));
  }

  function renderGroup(g, number) {
    var sel = S.sel[g.key];
    var keepInfo = info(g, sel.keep);
    var maxD = 0;
    g.ids.forEach(function (i) { var d = popcount64(keepInfo[4], info(g, i)[4]); if (d > maxD) maxD = d; });
    var rem = removeIds(g.key);
    var freed = rem.reduce(function (n, i) { return n + (info(g, i)[3] ? 0 : info(g, i)[2]); }, 0);
    var bestPx = Math.max.apply(null, g.ids.map(function (i) { var f = info(g, i); return f[0] * f[1]; }));
    var bestSize = Math.max.apply(null, g.ids.map(function (i) { return info(g, i)[2]; }));
    var shown = S.expanded[g.key] ? g.ids : g.ids.slice(0, TILE_LIMIT);

    var card = h("div", { class: "idc-group" },
      h("div", { class: "idc-group-head" },
        h("div", null,
          h("strong", { text: "#" + number }), " ",
          h("span", { text: g.ids.length + T(" images", " Bilder") }),
          h("span", { class: "idc-muted", text: " · " + (maxD === 0 ? T("identical phash", "identischer Phash") : T("up to ", "bis ") + maxD + T(" bits apart", " Bits Abstand")) +
            (rem.length ? " · " + T("frees ", "gibt frei: ") + fmtBytes(freed) : "") })),
        h("div", { class: "idc-group-actions" },
          h("button", { class: "btn btn-sm btn-primary", disabled: S.busy || !rem.length, title: T("Copy metadata into the kept image, then delete the ticked ones", "Metadaten ins behaltene Bild übernehmen, dann die angekreuzten löschen"),
            onclick: function () { guarded(async function () { await mergeGroup(g.key); await refillIfEmpty(); }); } },
            T("Merge & remove ", "Zusammenführen & entfernen ") + "(" + rem.length + ")"),
          h("button", { class: "btn btn-sm btn-outline-danger", disabled: S.busy || !rem.length, title: T("Delete the ticked images without merging metadata", "Angekreuzte ohne Metadaten-Übernahme löschen"),
            onclick: function () { deleteGroup(g.key); } }, T("Remove only", "Nur entfernen")),
          h("button", { class: "btn btn-sm btn-secondary", disabled: S.busy, title: T("Never show these images as duplicates again", "Diese Bilder nie wieder als Duplikate zeigen"),
            onclick: function () { ignoreGroup(g.key, true); } }, T("Not duplicates", "Keine Duplikate")),
          h("button", { class: "btn btn-sm btn-link", disabled: S.busy, title: T("Hide until the next search", "Bis zur nächsten Suche ausblenden"),
            onclick: function () { ignoreGroup(g.key, false); } }, T("Skip", "Überspringen")))),
      h("div", { class: "idc-tiles" }, shown.map(function (id, idx) { return renderTile(g, id, idx, sel, bestPx, bestSize, keepInfo); })),
      g.ids.length > shown.length || S.expanded[g.key] && g.ids.length > TILE_LIMIT
        ? h("button", { class: "btn btn-sm btn-link", onclick: function () { S.expanded[g.key] = !S.expanded[g.key]; render(); } },
          S.expanded[g.key] ? T("Show fewer", "Weniger zeigen") : T("Show all ", "Alle zeigen ") + "(" + g.ids.length + ")")
        : null);
    return card;
  }

  function renderTile(g, id, idx, sel, bestPx, bestSize, keepInfo) {
    var d = S.details[id] || {};
    var f = file0(d), inf = info(g, id);
    var keep = String(sel.keep) === String(id);
    var removing = !keep && !!sel.remove[id];
    var px = inf[0] * inf[1];
    var dist = keep ? null : popcount64(keepInfo[4], inf[4]);
    var zip = isZip(d);
    var path = f.zip_file ? f.zip_file.path + " ▸ " + basename(f.path) : f.path || "";
    var galleries = (d.galleries || []).map(function (gal) {
      var gp = gal.title || (gal.folder && gal.folder.path) || (gal.files && gal.files[0] && gal.files[0].path) || ("#" + gal.id);
      return h("a", { href: "/galleries/" + gal.id, target: "_blank", rel: "noopener", text: basename(gp) || gp });
    });
    function setKeep() {
      sel.keep = id; delete sel.remove[id];
      g.ids.forEach(function (o) { if (o !== id && sel.remove[o] === undefined && !info(g, o)[3]) sel.remove[o] = true; });
      render();
    }
    function toggleRemove(on) { if (keep) return; sel.remove[id] = on; render(); }

    return h("div", { class: "idc-tile" + (keep ? " is-keep" : "") + (removing ? " is-remove" : "") },
      h("div", { class: "idc-thumb", onclick: function () { S.compare = { key: g.key, idx: idx, side: true }; render(); }, title: T("Compare (full size)", "Vergleichen (volle Größe)") },
        d.paths ? h("img", { src: d.paths.thumbnail, loading: "lazy", alt: "" }) : null,
        h("span", { class: "idc-flag " + (keep ? "keep" : removing ? "remove" : "stay"), text: keep ? T("KEEP", "BEHALTEN") : removing ? T("REMOVE", "ENTFERNEN") : T("untouched", "bleibt") }),
        zip ? h("span", { class: "idc-flag zip", title: T("Inside a zip archive: Stash never deletes this file, removing only takes it out of Stash", "Liegt in einem Zip-Archiv: Stash löscht diese Datei nie, Entfernen nimmt sie nur aus Stash"), text: "ZIP" }) : null,
        dist !== null ? h("span", { class: "idc-dist", title: T("Bits different from the kept image", "Abweichende Bits zum behaltenen Bild"), text: "Δ" + dist }) : null),
      h("div", { class: "idc-tile-controls" },
        h("label", { class: "idc-check" }, h("input", { type: "radio", name: "keep-" + g.key, checked: keep, onchange: setKeep }), h("span", { text: T("Keep", "Behalten") })),
        h("label", { class: "idc-check" }, h("input", { type: "checkbox", checked: removing, disabled: keep, onchange: function (e) { toggleRemove(e.target.checked); } }), h("span", { text: T("Remove", "Entfernen") })),
        h("a", { class: "idc-open", href: "/images/" + id, target: "_blank", rel: "noopener", title: T("Open in Stash", "In Stash öffnen") }, "↗")),
      h("div", { class: "idc-meta", title: T("Open this image in Stash (new tab)", "Dieses Bild in Stash öffnen (neuer Tab)"),
        onclick: function (e) {
          if (e.target.closest && e.target.closest("a")) return;  // gallery links keep their own target
          window.open("/images/" + id, "_blank", "noopener");
        } },
        h("div", null,
          h("span", { class: px === bestPx ? "idc-best" : "", text: inf[0] + "×" + inf[1] }), " · ",
          h("span", { class: inf[2] === bestSize ? "idc-best" : "", text: fmtBytes(inf[2]),
            title: bitsPerPixel(g, id).toFixed(2) + T(" bits per pixel", " Bit pro Pixel") }),
          f.format ? " · " + fmtFormat(f.format) : "",
          inf[5] > 1 ? " · " + inf[5] + T(" files", " Dateien") : ""),
        h("div", { class: "idc-path", title: path }, h("span", { class: "idc-muted", text: dirname(path) + "/" }), basename(path)),
        galleries.length ? h("div", { class: "idc-line" }, h("span", { class: "idc-muted", text: T("Galleries: ", "Galerien: ") }), galleries.reduce(function (acc, a, i) { if (i) acc.push(", "); acc.push(a); return acc; }, [])) : null,
        h("div", { class: "idc-line idc-muted" },
          [(d.tags || []).length ? (d.tags || []).length + " " + T("tags", "Tags") : null,
           (d.performers || []).length ? (d.performers || []).map(function (p) { return p.name; }).join(", ") : null,
           d.studio ? d.studio.name : null,
           d.rating100 ? "★ " + (d.rating100 / 20).toFixed(1).replace(/\.0$/, "") : null,
           d.o_counter ? "O " + d.o_counter : null,
           d.organized ? T("organized", "organisiert") : null,
           "ID " + id].filter(Boolean).join(" · "))));
  }

  // ------------------------------------------------------------- compare overlay
  function renderCompare() {
    var c = S.compare, g = findGroup(c.key);
    if (!g) { S.compare = null; return; }
    var sel = S.sel[g.key];
    c.idx = Math.max(0, Math.min(g.ids.length - 1, c.idx));
    var id = g.ids[c.idx];
    var keepId = sel.keep;
    var sideBySide = c.side && String(id) !== String(keepId);
    function pane(pid, label) {
      var d = S.details[pid] || {}, inf = info(g, pid);
      var keep = String(sel.keep) === String(pid), removing = !keep && !!sel.remove[pid];
      return h("div", { class: "idc-cmp-pane" },
        h("div", { class: "idc-cmp-label" },
          h("span", { class: "idc-flag " + (keep ? "keep" : removing ? "remove" : "stay"), text: keep ? T("KEEP", "BEHALTEN") : removing ? T("REMOVE", "ENTFERNEN") : T("untouched", "bleibt") }),
          " ", label, " · ", inf[0] + "×" + inf[1] + " · " + fmtBytes(inf[2]) + " · ID " + pid),
        h("div", { class: "idc-cmp-img" }, d.paths ? h("img", { src: d.paths.image, alt: "" }) : null));
    }
    var ov = h("div", { class: "idc-overlay", tabindex: "-1" },
      h("div", { class: "idc-cmp-bar" },
        h("span", { text: (c.idx + 1) + " / " + g.ids.length }),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { c.idx--; render(); } }, "‹"),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { c.idx++; render(); } }, "›"),
        h("label", { class: "idc-check" }, h("input", { type: "checkbox", checked: c.side, onchange: function (e) { c.side = e.target.checked; render(); } }),
          h("span", { text: T("Side by side with the kept image", "Neben dem behaltenen Bild") })),
        h("button", { class: "btn btn-sm btn-success", onclick: function () { keyAction("k"); } }, T("Keep this (K)", "Dieses behalten (K)")),
        h("button", { class: "btn btn-sm btn-outline-danger", disabled: String(id) === String(keepId), onclick: function () { keyAction("x"); } }, T("Toggle remove (X)", "Entfernen umschalten (X)")),
        h("span", { class: "idc-grow" }),
        h("small", { class: "idc-muted", text: T("← → browse · Esc close", "← → blättern · Esc schließen") }),
        h("button", { class: "idc-x", onclick: closeCompare }, "×")),
      h("div", { class: "idc-cmp-body" + (sideBySide ? " two" : "") },
        sideBySide ? pane(keepId, T("kept", "behalten")) : null,
        pane(id, sideBySide ? T("this", "dieses") : "")));
    ov.addEventListener("click", function (e) { if (e.target === ov) closeCompare(); });
    root.appendChild(ov);
    document.body.classList.add("idc-no-scroll");
  }
  function closeCompare() { S.compare = null; document.body.classList.remove("idc-no-scroll"); render(); }
  function keyAction(k) {
    var c = S.compare; if (!c) return;
    var g = findGroup(c.key); if (!g) return;
    var sel = S.sel[g.key], id = g.ids[c.idx];
    if (k === "k") {
      sel.keep = id; delete sel.remove[id];
      g.ids.forEach(function (o) { if (o !== id && sel.remove[o] === undefined && !info(g, o)[3]) sel.remove[o] = true; });
    } else if (k === "x" && String(id) !== String(sel.keep)) sel.remove[id] = !sel.remove[id];
    render();
  }
  function onKey(e) {
    if (!S.compare || !root) return;
    if (e.key === "Escape") closeCompare();
    else if (e.key === "ArrowLeft") { S.compare.idx--; render(); }
    else if (e.key === "ArrowRight") { S.compare.idx++; render(); }
    else if (e.key === "k" || e.key === "K") keyAction("k");
    else if (e.key === "x" || e.key === "X" || e.key === "Delete") keyAction("x");
    else return;
    e.preventDefault();
  }

  // ------------------------------------------------------------- mount
  function mount(el) {
    root = el;
    S.jobId = store("jobId") || null;
    render();
    loadLanguage();
    refreshEnv().catch(function (e) { setMessage("error", T("Plugin backend not reachable: ", "Plugin-Backend nicht erreichbar: ") + e.message); });
  }

  function registerRoute() {
    var api = window.PluginApi;
    if (!api || !api.register || !api.register.route || !api.React) return false;
    var React = api.React;
    function Page() {
      var ref = React.useRef(null);
      React.useEffect(function () {
        if (ref.current) mount(ref.current);
        document.addEventListener("keydown", onKey);
        return function () {
          root = null; clearTimeout(S.pollTimer); S.compare = null;
          document.removeEventListener("keydown", onKey);
          document.body.classList.remove("idc-no-scroll");
        };
      }, []);
      return React.createElement("div", { ref: ref, className: "idc-root" });
    }
    api.register.route(ROUTE, Page);
    return true;
  }

  function goTo(ev) {
    var api = window.PluginApi;
    var hist = api && api.utils && api.utils.history;
    if (ev) ev.preventDefault();
    if (hist && hist.push) hist.push(ROUTE);
    else if (window.history && window.history.pushState) {
      window.history.pushState({}, "", ROUTE);
      window.dispatchEvent(new PopStateEvent("popstate"));
    } else window.location.href = ROUTE;
  }

  function navLabel() { return T("Image duplicates", "Bild-Duplikate"); }

  function registerNav() {
    var api = window.PluginApi;
    if (!api || !api.patch || !api.React) return;
    var React = api.React;
    try {
      api.patch.before("MainNavBar.MenuItems", function (props) {
        var link = React.createElement("div",
          { key: "idc-nav", className: "col-4 col-sm-3 col-md-2 col-lg-auto nav-link", "data-idc-nav": "1" },
          React.createElement("a", {
            href: ROUTE, onClick: goTo,
            className: "minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center btn btn-primary"
          }, React.createElement("span", null, navLabel())));
        return [Object.assign({}, props, { children: [].concat(props.children || [], [link]) })];
      });
    } catch (e) { console.warn("IDC: nav patch failed", e); }
  }

  // Fallback if the nav patch is unavailable in this Stash version.
  function ensureNavFallback() {
    if (document.querySelector("[data-idc-nav]")) return;
    var nav = document.querySelector(".navbar-nav");
    if (!nav) return;
    nav.appendChild(h("a", { href: ROUTE, class: "nav-link", "data-idc-nav": "1", onclick: goTo }, navLabel()));
  }

  registerRoute();
  registerNav();
  var tries = 0;
  var navTimer = setInterval(function () {
    ensureNavFallback();
    if (++tries > 20 || document.querySelector("[data-idc-nav]")) clearInterval(navTimer);
  }, 1000);
})();
