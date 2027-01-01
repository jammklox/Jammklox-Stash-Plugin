/* Image Duplicate Checker - Stash UI (plain JS, no build step).
 * Page /image-duplicates: start a search (plugin task), review groups of similar images,
 * pick the one to keep, merge metadata into it and delete the others.
 * /image-duplicates#review: the same, one group at a time on the full screen, with swiping. */
(function () {
  "use strict";

  var PLUGIN_ID = "image-duplicate-checker";
  var TASK_NAME = "Find duplicate images";
  // Not under /plugin/... - that prefix is served by Stash's plugin asset handler (404 on reload).
  var ROUTE = "/image-duplicates";
  var TILE_LIMIT = 24;    // images shown per group before "show all"
  var POLL_MS = 2000;
  var REVIEW_HASH = "#review";  // one-by-one mode, so that reload and the back button work
  var UNDO_MS = 6000;     // one-by-one mode: a decision is sent to Stash after this time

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
    review: false,         // one-by-one mode, state in R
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
    else if (S.review && !env.summary) leaveReview();
    else if (S.review) { if (wasRunning || !R.loaded) { if (wasRunning) resetReview(); await fillQueue(); } }
    else if (wasRunning || (!S.data && env.summary)) { await loadPage(wasRunning ? 1 : S.page); await refillIfEmpty(); }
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

  async function loadDetails(ids) {
    try {
      var d = await gql("query IDCDetails($ids: [ID!]) { findImages(ids: $ids, filter: {per_page: -1}) { images { " + DETAIL_FIELDS + " } } }", { ids: ids });
      return (d.findImages || {}).images || [];
    } catch (e) {
      // One image that was deleted elsewhere makes the whole findImages fail (verified v0.32).
      // findImage answers null for it.
      if (!/not found/i.test(e.message)) throw e;
      var one = await gql("query IDCDetailsEach { " + ids.map(function (i) { return "i" + Number(i) + ": findImage(id: " + Number(i) + ") { " + DETAIL_FIELDS + " }"; }).join(" ") + " }");
      return Object.keys(one).map(function (k) { return one[k]; });
    }
  }

  // One page of open groups, with the details of their images and a selection for each group.
  async function fetchGroups(page, perPage) {
    var data = await op({ mode: "groups", page: page, per_page: perPage, sort: S.sort });
    var ids = [];
    (data.groups || []).forEach(function (g) { g.ids.forEach(function (i) { if (!S.details[i]) ids.push(String(i)); }); });
    if (ids.length) {
      (await loadDetails(ids)).forEach(function (img) { if (img) S.details[img.id] = img; });
    }
    (data.groups || []).forEach(function (g) {
      g.ids = g.ids.filter(function (i) { return S.details[i]; }); // deleted outside the plugin
      if (!S.sel[g.key]) S.sel[g.key] = autoSelect(g, S.keepRule, S.keepRule2);
    });
    // groups with less than two images left are settled
    (data.groups || []).filter(function (g) { return g.ids.length < 2; }).forEach(function (g) {
      data.total--;
      R.chain = R.chain.then(function () { return op({ mode: "dismiss", key: g.key }); }).catch(function (e) { console.warn("IDC:", e); });
    });
    data.groups = (data.groups || []).filter(function (g) { return g.ids.length > 1; });
    return data;
  }

  async function loadPage(page) {
    var data = await fetchGroups(page || 1, S.perPage);
    S.page = data.page || 1;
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
    ((S.data || {}).groups || []).concat(R.queue).forEach(function (g) { S.sel[g.key] = autoSelect(g, rule, rule2); });
    R.view = null;
    render();
  }
  function chooseKeep(g, id) {
    var sel = S.sel[g.key];
    sel.keep = id; delete sel.remove[id];
    g.ids.forEach(function (o) { if (o !== id && sel.remove[o] === undefined && !info(g, o)[3]) sel.remove[o] = true; });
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
      resetReview();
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
    if (R.drag || R.flying) { R.dirty = true; return; }  // never swap the picture under a finger
    clear(root);
    R.dirty = false;
    var reviewing = S.review && S.env && S.env.summary && !running();
    document.body.classList.toggle("idc-no-scroll", !!(reviewing || S.compare));
    if (reviewing) { renderReview(); return; }
    root.appendChild(h("div", { class: "idc-hero" },
      h("div", null,
        h("h2", { text: T("Image duplicates", "Bild-Duplikate") }),
        h("div", { class: "idc-muted", text: T("Finds images with the same or a similar perceptual hash. Pick the copy to keep, merge the metadata into it and delete the rest.",
          "Findet Bilder mit gleichem oder ähnlichem Wahrnehmungs-Hash. Wähle die Kopie, die bleibt, übernimm die Metadaten und lösche den Rest.") })),
      h("div", { class: "idc-hero-side" },
        S.env && S.env.summary && S.env.summary.open_groups && !running()
          ? h("button", { class: "btn btn-primary", disabled: S.busy, title: T("One group at a time on the full screen, with swiping on the phone", "Immer eine Gruppe auf dem ganzen Bildschirm, am Handy mit Wischen"),
              onclick: function () { enterReview(true); } }, T("Review one by one", "Einzeln durchgehen")) : null,
        S.env ? h("span", { class: "idc-badge", text: "v" + S.env.version }) : null)));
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

  // ------------------------------------------------------------- controls (toolbar and settings sheet)
  function sortControl(changed) {
    return h("label", null, h("small", { text: T("Sort", "Sortierung") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { S.sort = e.target.value; store("sort", S.sort); changed(); } },
          [["savings", T("Most space to free", "Am meisten Speicher frei")], ["count", T("Most images", "Meiste Bilder")], ["newest", T("Newest images", "Neueste Bilder")], ["oldest", T("Oldest images", "Älteste Bilder")]]
            .map(function (o) { return h("option", { value: o[0], selected: S.sort === o[0] ? "selected" : null, text: o[1] }); })));
  }
  function keepControls() {
    return [
      h("label", { title: T("Least loss = full resolution first (copies with more than 2 % fewer pixels lose), then a lossless format (PNG, BMP, TIFF) over a lossy one, then the least compressed file (most bits per pixel)",
          "Geringster Verlust = zuerst volle Auflösung (Kopien mit über 2 % weniger Pixeln verlieren), dann verlustfreies Format (PNG, BMP, TIFF) vor verlustbehaftetem, dann die am wenigsten komprimierte Datei (meiste Bit pro Pixel)") },
        h("small", { text: T("Keep automatically", "Automatisch behalten") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { setKeepRules(e.target.value, S.keepRule2); } },
          keepRules().map(function (o) { return h("option", { value: o[0], selected: S.keepRule === o[0] ? "selected" : null, text: o[1] }); }))),
      h("label", { title: T("Decides when the first rule is a tie, e.g. two copies with the same resolution", "Entscheidet bei Gleichstand der ersten Regel, z. B. zwei Kopien mit gleicher Auflösung") },
        h("small", { text: T("then, if equal", "danach, bei Gleichstand") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { setKeepRules(S.keepRule, e.target.value); } },
          keepRules().filter(function (o) { return o[0] !== S.keepRule; })
            .map(function (o) { return h("option", { value: o[0], selected: S.keepRule2 === o[0] ? "selected" : null, text: o[1] }); })))];
  }
  function deleteControl() {
    return h("label", { class: "idc-check" },
        h("input", { type: "checkbox", checked: S.deleteFile, onchange: function (e) { S.deleteFile = e.target.checked; store("deleteFile", S.deleteFile); render(); } }),
        h("span", { text: T("Delete files from disk", "Dateien von der Platte löschen") }));
  }

  function renderResults() {
    var wrap = h("div", null);
    var data = S.data;
    // toolbar
    var pages = data ? Math.max(1, Math.ceil(data.total / S.perPage)) : 1;
    wrap.appendChild(h("div", { class: "idc-toolbar" },
      sortControl(function () { guarded(function () { return loadPage(1); }); }),
      keepControls(),
      h("label", null, h("small", { text: T("Groups per page", "Gruppen pro Seite") }),
        h("select", { class: "form-control form-control-sm", onchange: function (e) { S.perPage = Number(e.target.value); store("perPage", S.perPage); guarded(function () { return loadPage(1); }); } },
          [10, 20, 50, 100].map(function (n) { return h("option", { value: n, selected: S.perPage === n ? "selected" : null, text: String(n) }); }))),
      deleteControl(),
      h("button", { class: "btn btn-sm btn-secondary", onclick: function () { S.showOptions = !S.showOptions; render(); } }, T("What to merge ▾", "Was übernehmen ▾")),
      h("span", { class: "idc-grow" }),
      h("button", { class: "btn btn-sm btn-danger", disabled: S.busy || !data || !data.groups.length, onclick: mergeAllOnPage }, T("Merge all on this page", "Alle auf dieser Seite zusammenführen"))));
    if (!S.deleteFile) wrap.appendChild(h("div", { class: "idc-msg idc-msg-warn", text: T("Files stay on disk: the removed images come back with the next library scan.",
      "Dateien bleiben auf der Platte: entfernte Bilder kommen beim nächsten Bibliotheks-Scan zurück.") }));
    if (S.showOptions) wrap.appendChild(renderMergeOptions());

    if (!data) { wrap.appendChild(h("div", { class: "idc-panel idc-muted", text: R.pending.length ? T("Saving decisions: ", "Speichere Entscheidungen: ") + R.pending.length + T(" left…", " offen…") : T("Loading groups…", "Lade Gruppen…") })); return wrap; }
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

  // What the current selection of a group means, for the list and the one-by-one mode.
  function groupNumbers(g) {
    var keepInfo = info(g, S.sel[g.key].keep), rem = removeIds(g.key), maxD = 0;
    g.ids.forEach(function (i) { var d = popcount64(keepInfo[4], info(g, i)[4]); if (d > maxD) maxD = d; });
    var freed = rem.reduce(function (n, i) { return n + (info(g, i)[3] ? 0 : info(g, i)[2]); }, 0);
    return {
      rem: rem, freed: freed,
      bestPx: Math.max.apply(null, g.ids.map(function (i) { var f = info(g, i); return f[0] * f[1]; })),
      bestSize: Math.max.apply(null, g.ids.map(function (i) { return info(g, i)[2]; })),
      text: (maxD === 0 ? T("identical phash", "identischer Phash") : T("up to ", "bis ") + maxD + T(" bits apart", " Bits Abstand")) +
        (rem.length ? " · " + T("frees ", "gibt frei: ") + fmtBytes(freed) : "")
    };
  }
  function sizeLine(g, id, num) {
    var inf = info(g, id), f = file0(S.details[id] || {});
    return h("div", null,
      h("span", { class: inf[0] * inf[1] === num.bestPx ? "idc-best" : "", text: inf[0] + "×" + inf[1] }), " · ",
      h("span", { class: inf[2] === num.bestSize ? "idc-best" : "", text: fmtBytes(inf[2]),
        title: bitsPerPixel(g, id).toFixed(2) + T(" bits per pixel", " Bit pro Pixel") }),
      f.format ? " · " + fmtFormat(f.format) : "",
      inf[5] > 1 ? " · " + inf[5] + T(" files", " Dateien") : "");
  }
  function pathLine(d) {
    var f = file0(d), path = f.zip_file ? f.zip_file.path + " ▸ " + basename(f.path) : f.path || "";
    // The line is right-to-left, so that its start gets cut off. The mark keeps a leading "/" in front.
    return h("div", { class: "idc-path", title: path }, h("span", { class: "idc-muted", text: "\u200e" + dirname(path) + "/" }), basename(path));
  }
  function metaText(d) {
    return [(d.tags || []).length ? (d.tags || []).length + " " + T("tags", "Tags") : null,
            (d.performers || []).length ? (d.performers || []).map(function (p) { return p.name; }).join(", ") : null,
            d.studio ? d.studio.name : null,
            d.rating100 ? "★ " + (d.rating100 / 20).toFixed(1).replace(/\.0$/, "") : null,
            d.o_counter ? "O " + d.o_counter : null,
            d.organized ? T("organized", "organisiert") : null,
            "ID " + d.id].filter(Boolean).join(" · ");
  }
  function galleryName(gal) {
    var gp = gal.title || (gal.folder && gal.folder.path) || (gal.files && gal.files[0] && gal.files[0].path) || ("#" + gal.id);
    return basename(gp) || gp;
  }

  function renderGroup(g, number) {
    var sel = S.sel[g.key];
    var keepInfo = info(g, sel.keep);
    var num = groupNumbers(g), rem = num.rem;
    var shown = S.expanded[g.key] ? g.ids : g.ids.slice(0, TILE_LIMIT);

    var card = h("div", { class: "idc-group" },
      h("div", { class: "idc-group-head" },
        h("div", null,
          h("strong", { text: "#" + number }), " ",
          h("span", { text: g.ids.length + T(" images", " Bilder") }),
          h("span", { class: "idc-muted", text: " · " + num.text })),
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
      h("div", { class: "idc-tiles" }, shown.map(function (id, idx) { return renderTile(g, id, idx, sel, num, keepInfo); })),
      g.ids.length > shown.length || S.expanded[g.key] && g.ids.length > TILE_LIMIT
        ? h("button", { class: "btn btn-sm btn-link", onclick: function () { S.expanded[g.key] = !S.expanded[g.key]; render(); } },
          S.expanded[g.key] ? T("Show fewer", "Weniger zeigen") : T("Show all ", "Alle zeigen ") + "(" + g.ids.length + ")")
        : null);
    return card;
  }

  function renderTile(g, id, idx, sel, num, keepInfo) {
    var d = S.details[id] || {};
    var inf = info(g, id);
    var keep = String(sel.keep) === String(id);
    var removing = !keep && !!sel.remove[id];
    var dist = keep ? null : popcount64(keepInfo[4], inf[4]);
    var zip = isZip(d);
    var galleries = (d.galleries || []).map(function (gal) {
      return h("a", { href: "/galleries/" + gal.id, target: "_blank", rel: "noopener", text: galleryName(gal) });
    });
    function setKeep() { chooseKeep(g, id); render(); }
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
        sizeLine(g, id, num),
        pathLine(d),
        galleries.length ? h("div", { class: "idc-line" }, h("span", { class: "idc-muted", text: T("Galleries: ", "Galerien: ") }), galleries.reduce(function (acc, a, i) { if (i) acc.push(", "); acc.push(a); return acc; }, [])) : null,
        h("div", { class: "idc-line idc-muted", text: metaText(d) })));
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
    if (k === "k") chooseKeep(g, id);
    else if (k === "x" && String(id) !== String(sel.keep)) sel.remove[id] = !sel.remove[id];
    render();
  }
  function onKey(e) {
    if (S.review && root) { reviewKey(e); return; }
    if (!S.compare || !root) return;
    if (e.key === "Escape") closeCompare();
    else if (e.key === "ArrowLeft") { S.compare.idx--; render(); }
    else if (e.key === "ArrowRight") { S.compare.idx++; render(); }
    else if (e.key === "k" || e.key === "K") keyAction("k");
    else if (e.key === "x" || e.key === "X" || e.key === "Delete") keyAction("x");
    else return;
    e.preventDefault();
  }

  // ------------------------------------------------------------- one-by-one mode
  // One group on the full screen. Swipe right = merge & remove, left = skip, up = not duplicates.
  // A decision takes the group away at once, but goes to Stash only after UNDO_MS, one at a time
  // (every call rewrites results.json). Until then it can be undone. If the page is closed
  // earlier, nothing happens and the group stays open.
  var R = {
    queue: [],             // groups to decide, the first one is on the screen
    handled: {},           // group key -> true: decided, may still be in the server's list
    pending: [],           // {group, kind, args, freed, sent, timer}, oldest first
    chain: Promise.resolve(),
    total: 0,              // open groups on the server
    done: 0, freed: 0,     // since the mode was opened
    loaded: false, loading: false, error: null,
    view: null,            // {key, pair: [id, id], full: slot | null, zoom: {s, x, y}}
    full: store("reviewFull") === true,
    sheet: null,           // "help" | "settings"
    imgs: {},              // image id -> <img>, kept over renders so that nothing flickers
    drag: null, pinch: null, pointers: {}, dragEnd: 0,
    flying: false, dirty: false,
    pushed: false, stripLeft: 0, els: null
  };

  function resetReview() {
    R.queue = []; R.handled = {}; R.loaded = false;
    R.pending.forEach(function (p) { R.handled[p.group.key] = true; });
    R.error = null; R.view = null; R.imgs = {};
    R.done = 0; R.freed = 0;
  }
  function endGesture() { R.drag = null; R.pinch = null; R.pointers = {}; R.flying = false; R.dirty = false; }

  function enterReview(push) {
    if (S.review) return;
    resetReview();
    endGesture();
    S.review = true; S.compare = null; S.message = null;
    R.pushed = push;
    R.sheet = store("reviewIntro") ? null : "help";
    if (push) {
      if (window.location.hash !== REVIEW_HASH) window.history.pushState({}, "", window.location.pathname + REVIEW_HASH);
      if (wantsFullscreen()) setFullscreen(true);
    }
    render();
    if (S.env) fillQueue();  // after a reload refreshEnv does it
  }
  // Ends the mode and sends what is still waiting. The list is loaded again after that.
  function closeReview() {
    S.review = false; S.data = null; S.message = null;
    endGesture();
    R.sheet = null; R.imgs = {}; R.els = null;
    document.body.classList.remove("idc-no-scroll");
    if (document.fullscreenElement) setFullscreen(false);
    flushPending();
  }
  function leaveReview() {
    if (!S.review) return;
    closeReview();
    if (window.location.hash === REVIEW_HASH) {
      if (R.pushed) window.history.back();
      else window.history.replaceState({}, "", window.location.pathname);
    }
    R.pushed = false;
    render();
    R.chain.then(refreshEnv).catch(function (e) { setMessage("error", e.message); });
  }
  function onPopState() {
    if (!root) return;
    var on = window.location.hash === REVIEW_HASH;
    if (on && !S.review) { enterReview(false); R.pushed = true; }
    else if (!on && S.review) leaveReview();
  }
  function onResize() { if (S.review) render(); }
  function onBeforeUnload(e) { if (R.pending.length) { e.preventDefault(); e.returnValue = ""; } }

  // iPhones have no fullscreen for web pages, the mode fills the browser window there.
  function canFullscreen() { return !!(document.fullscreenEnabled && document.documentElement.requestFullscreen); }
  function wantsFullscreen() {
    var saved = store("reviewFullscreen");
    if (!canFullscreen()) return false;
    return typeof saved === "boolean" ? saved : window.matchMedia("(pointer: coarse)").matches;
  }
  function setFullscreen(on) {
    try {
      var p = on ? document.documentElement.requestFullscreen({ navigationUI: "hide" }) : document.exitFullscreen();
      if (p && p.catch) p.catch(function () { /* refused by the browser */ });
    } catch (e) { /* not available */ }
  }

  // Decided groups leave the server's list, so the next ones are always on its first page
  // (or behind the ones that still wait).
  async function fillQueue() {
    if (R.loading) return;
    R.loading = true; R.error = null;
    var sort = S.sort;
    try {
      var page = 1, perPage = 20 + R.pending.length, data;
      do {
        data = await fetchGroups(page, perPage);
        if (!S.review || S.sort !== sort) return;
        var known = {};
        R.queue.forEach(function (g) { known[g.key] = true; });
        data.groups.forEach(function (g) { if (!known[g.key] && !R.handled[g.key]) R.queue.push(g); });
        R.total = data.total;
        page++;
      } while (!R.queue.length && (page - 1) * perPage < data.total);
      R.loaded = true;
    } catch (e) { console.error(e); R.error = e.message || String(e); }
    finally {
      R.loading = false;
      if (S.review && S.sort !== sort) fillQueue();  // changed while loading
      render();
    }
  }

  function kindText(kind) {
    // \u00ad: where a long word may break on a narrow button
    return { merge: T("Merge", "Zusammen\u00adführen"), remove: T("Remove", "Entfernen"),
             ignore: T("Not duplicates", "Keine Duplikate"), skip: T("Skip", "Über\u00adspringen") }[kind];
  }
  function canDecide(kind) {
    var g = R.queue[0];
    if (!g || R.sheet || R.flying) return false;
    if ((kind === "merge" || kind === "remove") && !removeIds(g.key).length) {
      setMessage("warn", T("No copy is marked REMOVE. Tap the label of the copy that should go.", "Keine Kopie ist zum Entfernen markiert. Tippe auf das Schild der Kopie, die weg soll."));
      return false;
    }
    return true;
  }
  // Everything the call needs is fixed here: later changes of the settings don't touch it.
  function commit(kind) {
    var g = R.queue.shift(), num = groupNumbers(g), rem = num.rem.map(String);
    var args = kind === "merge" ? { mode: "merge", key: g.key, keep: String(S.sel[g.key].keep), remove: rem, options: Object.assign({}, S.mergeOpts), delete_file: S.deleteFile }
      : kind === "remove" ? { mode: "delete", key: g.key, ids: rem, delete_file: S.deleteFile }
      : kind === "ignore" ? { mode: "ignore", key: g.key, ids: g.ids.map(String) }
      : { mode: "dismiss", key: g.key };
    var item = { group: g, kind: kind, args: args, freed: args.delete_file ? num.freed : 0, sent: false };
    R.handled[g.key] = true;
    R.pending.push(item);
    R.done++; R.freed += item.freed;
    R.view = null; S.message = null;
    item.timer = setTimeout(function () { send(item); render(); }, UNDO_MS);
    if (R.queue.length <= 5) fillQueue();
  }
  function takeBack(item) {
    R.pending = R.pending.filter(function (p) { return p !== item; });
    delete R.handled[item.group.key];
    R.done = Math.max(0, R.done - 1); R.freed = Math.max(0, R.freed - item.freed);
  }
  function send(item) {
    if (item.sent) return;
    item.sent = true; clearTimeout(item.timer);
    R.chain = R.chain.then(function () { return op(item.args); }).then(function (r) {
      R.pending = R.pending.filter(function (p) { return p !== item; });
      if (r && typeof r.open_groups === "number") R.total = r.open_groups;
      delete S.sel[item.group.key];
    }, function (e) {
      console.error(e);
      takeBack(item);
      // behind the group on the screen, so that nothing changes under the finger
      if (S.review) R.queue.splice(1, 0, item.group);
      S.message = { kind: "error", text: T("That did not work, the group comes back: ", "Das hat nicht geklappt, die Gruppe kommt zurück: ") + (e.message || e) };
    }).then(render);
  }
  function flushPending() { R.pending.slice().forEach(send); }
  function undoable() { return R.pending.filter(function (p) { return !p.sent; }).pop(); }
  function undo() {
    var item = undoable();
    if (!item || R.flying) return;
    clearTimeout(item.timer);
    takeBack(item);
    R.queue.unshift(item.group);
    R.view = null; S.message = null;
    render();
  }

  // The card flies away, then the decision counts.
  var FLY = { merge: "translate(110vw, 0) rotate(8deg)", skip: "translate(-110vw, 0) rotate(-8deg)",
              ignore: "translate(0, -110vh)", remove: "translate(0, 110vh)" };
  function decide(kind) {
    if (!canDecide(kind)) { springBack(); return; }
    R.flying = true;
    if (R.els && R.els.card) {
      showStamp(kind, 1);
      R.els.card.classList.add("is-flying");
      R.els.card.style.transform = FLY[kind];
    }
    setTimeout(function () {
      if (!R.flying) return;  // the mode was closed meanwhile
      R.flying = false; R.dirty = false;
      commit(kind);
      render();
    }, 180);
  }

  // ---- pictures
  function currentView(g) {
    if (!R.view || R.view.key !== g.key) {
      var keep = S.sel[g.key].keep;
      R.view = { key: g.key, pair: [keep, g.ids.filter(function (i) { return i !== keep; })[0]],
                 full: R.full ? 0 : null, zoom: { s: 1, x: 0, y: 0 } };
      R.stripLeft = 0;
    }
    return R.view;
  }
  function fullImg(id) {
    var d = S.details[id] || {};
    if (!R.imgs[id]) {
      var img = h("img", { class: "idc-rv-img", alt: "", draggable: "false" });
      img.addEventListener("load", function () { img.classList.add("is-loaded"); });
      if (d.paths) img.src = d.paths.image;
      R.imgs[id] = img;
    }
    return R.imgs[id];
  }
  function setFull(slot) {
    var v = R.view; if (!v) return;
    if (slot === null || v.full === null) v.zoom = { s: 1, x: 0, y: 0 };
    v.full = slot;
    R.full = slot !== null; store("reviewFull", R.full);
    render();
  }
  function flip() { if (R.view) setFull(R.view.full === null ? 0 : 1 - R.view.full); }
  // Shows a copy next to the kept one. The kept one stays where it is.
  function showCopy(g, id) {
    var v = currentView(g), slot = v.pair.indexOf(id);
    if (slot < 0) {
      slot = v.pair[0] === S.sel[g.key].keep ? 1 : 0;
      v.pair[slot] = id;
    }
    if (v.full !== null) v.full = slot;
    render();
  }
  function step(g, dir) {
    var v = currentView(g), keep = S.sel[g.key].keep;
    var others = g.ids.filter(function (i) { return i !== keep; });
    if (others.length < 2) { if (v.full !== null) flip(); return; }
    var at = others.indexOf(v.pair[0] === keep ? v.pair[1] : v.pair[0]);
    showCopy(g, others[(at + dir + others.length) % others.length]);
  }
  // Two pictures beside or above each other, whichever shows them bigger.
  function stacked(g, v, box) {
    var INFO = 70;
    function area(id, w, hh) {
      var f = info(g, id), ar = f[0] && f[1] ? f[0] / f[1] : 1;
      hh = Math.max(1, hh - INFO);
      var fw = Math.min(w, hh * ar);
      return fw * fw / ar;
    }
    function sum(w, hh) { return area(v.pair[0], w, hh) + area(v.pair[1], w, hh); }
    return sum(box.width, box.height / 2) > sum(box.width / 2, box.height);
  }

  // ---- gestures
  function swipeOf(dx, dy) {
    var box = R.els.stage.getBoundingClientRect();
    if (-dy > Math.abs(dx) * 1.2) return { kind: "ignore", part: -dy / Math.min(130, box.height * 0.2) };
    return { kind: dx > 0 ? "merge" : "skip", part: Math.abs(dx) / Math.min(130, box.width * 0.28) };
  }
  function showStamp(kind, part) {
    var st = R.els && R.els.stamp;
    if (!st) return;
    st.className = "idc-rv-stamp is-" + kind + (part >= 1 ? " is-sure" : "");
    st.textContent = kindText(kind);
    st.style.opacity = Math.min(1, part);
  }
  function springBack() {
    if (!R.els || !R.els.card) return;
    R.els.card.classList.remove("is-dragging");
    R.els.card.style.transform = "";
    R.els.stamp.style.opacity = 0;
  }
  function zoomBox() { return R.els.card.querySelector(".idc-rv-pic").getBoundingClientRect(); }
  function setZoom(s, x, y) {
    var box = zoomBox(), z = R.view.zoom;
    z.s = Math.max(1, Math.min(10, s));
    z.x = Math.min(0, Math.max(box.width * (1 - z.s), x));
    z.y = Math.min(0, Math.max(box.height * (1 - z.s), y));
    applyZoom();
  }
  function applyZoom() {
    var el = R.els.card.querySelector(".idc-rv-zoom"), z = R.view.zoom;
    if (el) el.style.transform = z.s > 1 ? "translate(" + z.x + "px," + z.y + "px) scale(" + z.s + ")" : "";
  }
  // Keeps the point of the picture that was under (fromX, fromY) under (toX, toY).
  function zoomAround(start, s, fromX, fromY, toX, toY) {
    var box = zoomBox();
    s = Math.max(1, Math.min(10, s));
    setZoom(s, toX - box.left - (fromX - box.left - start.x) * s / start.s,
               toY - box.top - (fromY - box.top - start.y) * s / start.s);
  }
  function twoFingers() {
    var p = Object.keys(R.pointers).map(function (k) { return R.pointers[k]; });
    return { d: Math.max(1, Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y)), x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2 };
  }
  function bindGestures(stage) {
    stage.addEventListener("pointerdown", function (e) {
      if (R.flying || !R.view || (e.pointerType === "mouse" && e.button !== 0)) return;
      R.pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
      var n = Object.keys(R.pointers).length;
      if (n === 1) {
        R.drag = { id: e.pointerId, x: e.clientX, y: e.clientY, t: Date.now(), dx: 0, dy: 0, moved: false,
                   zoom: Object.assign({}, R.view.zoom) };
      } else if (n === 2) {
        springBack();
        R.drag = R.drag || {};
        R.drag.moved = true; R.drag.id = null;  // no swipe any more until all fingers are up
        if (R.view.full !== null) R.pinch = { from: twoFingers(), zoom: Object.assign({}, R.view.zoom) };
      }
    });
    stage.addEventListener("pointermove", function (e) {
      if (!R.pointers[e.pointerId] || !R.drag) return;
      R.pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
      if (R.pinch) {
        if (Object.keys(R.pointers).length !== 2) return;
        var now = twoFingers(), p = R.pinch;
        zoomAround(p.zoom, p.zoom.s * now.d / p.from.d, p.from.x, p.from.y, now.x, now.y);
        return;
      }
      var d = R.drag;
      if (d.id !== e.pointerId) return;
      d.dx = e.clientX - d.x; d.dy = e.clientY - d.y;
      if (!d.moved) {
        if (Math.hypot(d.dx, d.dy) < 8) return;
        d.moved = true;
        // only now: a captured pointer sends its click to the stage and not to the button
        try { stage.setPointerCapture(e.pointerId); } catch (err) { /* already up */ }
        if (d.zoom.s === 1) R.els.card.classList.add("is-dragging");
      }
      if (d.zoom.s > 1) { setZoom(d.zoom.s, d.zoom.x + d.dx, d.zoom.y + d.dy); return; }
      var sw = swipeOf(d.dx, d.dy);
      R.els.card.style.transform = "translate(" + d.dx + "px," + (d.dy < 0 ? d.dy : d.dy * 0.2) + "px) rotate(" + (d.dx * 0.015) + "deg)";
      showStamp(sw.kind, sw.part);
    });
    function up(e) {
      if (!R.pointers[e.pointerId]) return;
      delete R.pointers[e.pointerId];
      if (Object.keys(R.pointers).length) return;
      var d = R.drag;
      R.drag = null; R.pinch = null;
      if (!d) return;
      if (d.moved) R.dragEnd = Date.now();
      if (d.moved && d.id !== null && d.zoom.s === 1) {
        var sw = swipeOf(d.dx, d.dy), dist = Math.hypot(d.dx, d.dy);
        var flick = dist > 50 && dist / Math.max(1, Date.now() - d.t) > 0.6;
        if (e.type === "pointerup" && (sw.part >= 1 || flick)) { decide(sw.kind); return; }
        springBack();
      }
      if (R.dirty) { R.dirty = false; render(); }
    }
    stage.addEventListener("pointerup", up);
    stage.addEventListener("pointercancel", up);
    stage.addEventListener("wheel", function (e) {
      if (!R.view || R.view.full === null || R.drag) return;
      e.preventDefault();
      zoomAround(R.view.zoom, R.view.zoom.s * Math.exp(-e.deltaY * 0.0015), e.clientX, e.clientY, e.clientX, e.clientY);
    }, { passive: false });
  }

  function reviewKey(e) {
    var tag = (e.target && e.target.tagName) || "", k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (e.altKey || e.metaKey || (e.ctrlKey && k !== "z")) return;
    var g = R.queue[0], v = g && S.sel[g.key] ? currentView(g) : null;
    if (k === "Escape") {
      if (R.sheet) closeSheet();
      else if (v && v.full !== null) setFull(null);
      else leaveReview();
    } else if (R.sheet || tag === "INPUT" || tag === "SELECT") return;
    else if (k === "u" || k === "z") undo();
    else if (!v || R.drag || R.flying) return;
    else if (k === "ArrowLeft") step(g, -1);
    else if (k === "ArrowRight") step(g, 1);
    else if (k === " ") flip();
    else if (e.repeat) return;  // a held key must not decide group after group
    else if (k === "m") decide("merge");
    else if (k === "s") decide("skip");
    else if (k === "n") decide("ignore");
    else if (k === "d" || k === "Delete") decide("remove");
    else if (k === "k") {
      // the shown copy, or with both on the screen the one that is not kept
      var id = v.full !== null ? v.pair[v.full] : v.pair[0] === S.sel[g.key].keep ? v.pair[1] : v.pair[0];
      chooseKeep(g, id); render();
    } else if (k === "x") toggleShown(g, v);
    else return;
    e.preventDefault();
  }
  function toggleShown(g, v) {
    var sel = S.sel[g.key], id = v.pair[0] === sel.keep ? v.pair[1] : v.pair[0];
    sel.remove[id] = !sel.remove[id];
    S.message = null; render();
  }

  // ---- drawing
  function icon(name, fallback) {
    var lib = ((window.PluginApi || {}).libraries || {}).FontAwesomeSolid || {}, def = lib[name];
    if (!def || !def.icon) return h("span", { text: fallback });
    var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + def.icon[0] + " " + def.icon[1]);
    svg.setAttribute("class", "idc-rv-icon"); svg.setAttribute("aria-hidden", "true");
    [].concat(def.icon[4]).forEach(function (d) {
      var p = document.createElementNS(NS, "path");
      p.setAttribute("d", d); p.setAttribute("fill", "currentColor"); svg.appendChild(p);
    });
    return svg;
  }
  function barButton(name, fallback, title, onclick, extra) {
    return h("button", Object.assign({ class: "idc-rv-tool", title: title, "aria-label": title, onclick: onclick }, extra || {}), icon(name, fallback));
  }

  function renderReview() {
    var g = R.queue[0], undoItem = undoable(), v = g ? currentView(g) : null;
    var waiting = R.pending.filter(function (p) { return R.handled[p.group.key]; }).length;
    var left = Math.max(R.queue.length, R.total - waiting);
    var fs = !!document.fullscreenElement;
    var stage = h("div", { class: "idc-rv-stage" });
    var ov = h("div", { class: "idc-rv" },
      h("div", { class: "idc-rv-bar" },
        barButton("faXmark", "×", T("Back to the list (Esc)", "Zurück zur Liste (Esc)"), leaveReview),
        h("div", { class: "idc-rv-count" }, R.loaded ? [h("strong", { text: fmtNum(left) }), T(" left", " offen")] : null,
          R.done ? h("span", { class: "idc-muted idc-rv-wide", text: " · " + fmtNum(R.done) + T(" done", " erledigt") }) : null),
        h("button", { class: "idc-rv-undo", disabled: !undoItem, onclick: undo, title: T("Take the last decision back (U)", "Letzte Entscheidung zurücknehmen (U)") },
          icon("faRotateLeft", "↶"), h("span", null, T("Undo", "Rückgängig"), undoItem ? h("span", { class: "idc-rv-wide", text: ": " + kindText(undoItem.kind) }) : null)),
        v ? barButton(v.full === null ? "faImage" : "faTableColumns", v.full === null ? "▣" : "◫",
          v.full === null ? T("One picture, tap to switch (Space)", "Ein Bild, Tippen wechselt (Leertaste)") : T("Show both (Esc)", "Beide zeigen (Esc)"),
          function () { setFull(v.full === null ? 0 : null); }) : null,
        canFullscreen() ? barButton(fs ? "faCompress" : "faExpand", "⛶", T("Full screen", "Vollbild"), function () { store("reviewFullscreen", !fs); setFullscreen(!fs); }) : null,
        barButton("faGear", "⚙", T("Settings", "Einstellungen"), function () { R.sheet = "settings"; render(); }),
        barButton("faCircleQuestion", "?", T("Help", "Hilfe"), function () { R.sheet = "help"; render(); })),
      S.loggedOut ? h("div", { class: "idc-msg idc-msg-error" }, T("Your Stash login has expired. ", "Deine Stash-Anmeldung ist abgelaufen. "),
        h("a", { href: "/login?returnURL=" + encodeURIComponent(ROUTE + REVIEW_HASH) }, T("Log in again", "Neu anmelden"))) : null,
      S.message && !S.loggedOut ? h("div", { class: "idc-msg idc-msg-" + S.message.kind }, S.message.text,
        h("button", { class: "idc-x", title: T("Close", "Schließen"), onclick: function () { setMessage(null); } }, "×")) : null);
    root.appendChild(ov);

    if (!g) {
      R.els = null; R.imgs = {};
      ov.appendChild(h("div", { class: "idc-rv-empty" },
        R.error && !S.loggedOut ? h("div", { class: "idc-msg idc-msg-error", text: R.error }) : null,
        h("p", { text: R.error ? "" : R.loading || !R.loaded ? T("Loading groups…", "Lade Gruppen…") : T("No open duplicate groups. 🎉", "Keine offenen Duplikat-Gruppen. 🎉") }),
        R.done && R.loaded && !R.loading ? h("p", { class: "idc-muted", text: fmtNum(R.done) + T(" decided · about ", " entschieden · rund ") + fmtBytes(R.freed) + T(" freed", " frei") }) : null,
        R.error ? h("button", { class: "btn btn-primary", onclick: function () { fillQueue(); render(); } }, T("Try again", "Erneut versuchen"))
          : R.loaded && !R.loading ? h("button", { class: "btn btn-primary", onclick: leaveReview }, T("Back to the list", "Zurück zur Liste")) : null));
      if (R.sheet) ov.appendChild(renderSheet());
      return;
    }

    var num = groupNumbers(g), sel = S.sel[g.key];
    var zips = num.rem.filter(function (i) { return info(g, i)[3]; }).length;
    ov.appendChild(h("div", { class: "idc-rv-status" },
      g.ids.length + T(" images", " Bilder") + " · " + num.text,
      !S.deleteFile && num.rem.length ? h("span", { class: "idc-rv-warn", text: " · " + T("files stay on disk", "Dateien bleiben") }) : null,
      zips ? h("span", { class: "idc-rv-warn", title: T("Stash never deletes files inside a zip", "Stash löscht Dateien in Zips nie"), text: " · " + zips + T(" in a zip, file stays", " im Zip, Datei bleibt") }) : null));
    ov.appendChild(stage);
    if (g.ids.length > 2) ov.appendChild(renderStrip(g, v, sel));
    function action(kind, label, name, fallback, title, off) {
      return h("button", { class: "idc-rv-act is-" + kind, disabled: off, title: title, onclick: function () { decide(kind); } }, icon(name, fallback), h("span", { text: label }));
    }
    ov.appendChild(h("div", { class: "idc-rv-actions" },
      action("skip", kindText("skip"), "faArrowLeft", "←", T("Hide until the next search (S, swipe left)", "Bis zur nächsten Suche ausblenden (S, nach links wischen)")),
      action("ignore", kindText("ignore"), "faArrowUp", "↑", T("Never show these images as duplicates again (N, swipe up)", "Diese Bilder nie wieder als Duplikate zeigen (N, nach oben wischen)")),
      action("remove", T("Remove only", "Nur entfernen"), "faTrash", "🗑", T("Delete the marked copies without merging metadata (D)", "Markierte Kopien ohne Metadaten-Übernahme löschen (D)"), !num.rem.length),
      action("merge", kindText("merge") + " (" + num.rem.length + ")", "faArrowRight", "→", T("Copy metadata into the kept image, then delete the marked copies (M, swipe right)", "Metadaten ins behaltene Bild übernehmen, dann die markierten Kopien löschen (M, nach rechts wischen)"), !num.rem.length)));

    // the stage has its size now
    var slots = v.full === null ? [0, 1] : [v.full];
    var card = h("div", { class: "idc-rv-card" + (v.full !== null ? " is-full" : stacked(g, v, stage.getBoundingClientRect()) ? " is-stacked" : "") },
      slots.map(function (slot) { return renderPane(g, v, slot, sel, num); }));
    var stamp = h("div", { class: "idc-rv-stamp" });
    append(stage, [card, stamp]);
    R.els = { stage: stage, card: card, stamp: stamp };
    bindGestures(stage);
    if (v.full !== null) applyZoom();
    if (R.sheet) ov.appendChild(renderSheet());

    // load the next pictures early, forget the old ones
    var next = R.queue[1], want = v.pair.slice();
    if (next) {
      var nk = S.sel[next.key].keep;
      want.push(nk, next.ids.filter(function (i) { return i !== nk; })[0]);
      fullImg(want[2]); fullImg(want[3]);
    }
    Object.keys(R.imgs).forEach(function (i) { if (want.map(String).indexOf(i) < 0) delete R.imgs[i]; });
  }

  function flagOf(sel, id) { return String(sel.keep) === String(id) ? "keep" : sel.remove[id] ? "remove" : "stay"; }
  function renderPane(g, v, slot, sel, num) {
    var id = v.pair[slot], d = S.details[id] || {}, flag = flagOf(sel, id), keep = flag === "keep";
    var dist = keep ? null : popcount64(info(g, sel.keep)[4], info(g, id)[4]);
    var galleries = (d.galleries || []).map(galleryName).join(", ");
    return h("div", { class: "idc-rv-pane is-" + flag },
      h("div", { class: "idc-rv-pic", title: v.full === null ? T("Show only this picture", "Nur dieses Bild zeigen") : T("Switch to the other copy", "Zur anderen Kopie wechseln"),
        // on click, not on pointerup: otherwise the click that follows hits whatever is new there
        onclick: function () { if (Date.now() - R.dragEnd < 350) return; if (v.full === null) setFull(slot); else flip(); } },
        h("div", { class: "idc-rv-zoom" }, fullImg(id),
          d.paths ? h("img", { class: "idc-rv-img idc-rv-thumb", src: d.paths.thumbnail, alt: "", draggable: "false" }) : null)),
      h("div", { class: "idc-rv-info" },
        h("div", { class: "idc-rv-ctl" },
          keep ? h("span", { class: "idc-rv-flag keep", text: T("KEEP", "BEHALTEN") })
            : h("button", { class: "idc-rv-flag " + flag, title: T("Remove or leave untouched (X)", "Entfernen oder nicht anfassen (X)"), onclick: function () { sel.remove[id] = !sel.remove[id]; S.message = null; render(); } },
              flag === "remove" ? T("REMOVE", "ENTFERNEN") : T("untouched", "bleibt")),
          keep ? null : h("button", { class: "idc-rv-keep", title: T("Keep this one instead (K)", "Stattdessen dieses behalten (K)"), onclick: function () { chooseKeep(g, id); S.message = null; render(); } }, T("Keep this", "Dieses behalten")),
          dist !== null ? h("span", { class: "idc-muted idc-rv-delta", title: T("Bits different from the kept image", "Abweichende Bits zum behaltenen Bild"), text: "Δ" + dist }) : null,
          isZip(d) ? h("span", { class: "idc-rv-flag zip", text: "ZIP" }) : null,
          h("a", { class: "idc-rv-open", href: "/images/" + id, target: "_blank", rel: "noopener", draggable: "false", title: T("Open in Stash", "In Stash öffnen") }, "↗")),
        sizeLine(g, id, num),
        h("div", { class: "idc-line idc-muted", title: metaText(d) + (galleries ? " · " + galleries : ""), text: metaText(d) + (galleries ? " · " + galleries : "") }),
        pathLine(d)));
  }

  function renderStrip(g, v, sel) {
    var strip = h("div", { class: "idc-rv-strip" }, g.ids.map(function (id) {
      var d = S.details[id] || {}, on = v.full !== null ? v.pair[v.full] === id : v.pair.indexOf(id) >= 0;
      return h("button", { class: "idc-rv-mini is-" + flagOf(sel, id) + (on ? " is-on" : ""), title: "ID " + id, onclick: function () { showCopy(g, id); } },
        d.paths ? h("img", { src: d.paths.thumbnail, loading: "lazy", alt: "ID " + id, draggable: "false" }) : id);
    }));
    strip.addEventListener("scroll", function () { R.stripLeft = strip.scrollLeft; });
    setTimeout(function () { strip.scrollLeft = R.stripLeft; }, 0);
    return strip;
  }

  function closeSheet() {
    if (R.sheet === "help") store("reviewIntro", true);
    R.sheet = null; render();
  }
  function renderSheet() {
    var body;
    if (R.sheet === "help") {
      var rows = [
        ["→", kindText("merge"), T("copies the metadata into the kept image and deletes the copies marked REMOVE", "übernimmt die Metadaten ins behaltene Bild und löscht die Kopien mit ENTFERNEN"), "M"],
        ["←", kindText("skip"), T("hides the group until the next search", "blendet die Gruppe bis zur nächsten Suche aus"), "S"],
        ["↑", kindText("ignore"), T("never shows these images as duplicates again", "zeigt diese Bilder nie wieder als Duplikate"), "N"],
        ["", T("Remove only", "Nur entfernen"), T("button: deletes without copying metadata", "Knopf: löscht ohne Metadaten-Übernahme"), "D"],
        ["", T("Undo", "Rückgängig"), T("for ", "") + UNDO_MS / 1000 + T(" seconds after each decision. Nothing is changed or deleted before that.", " Sekunden lang nach jeder Entscheidung. Vorher wird nichts geändert oder gelöscht."), "U"],
        ["", T("Tap a picture", "Bild antippen"), T("shows it alone. Tap again to switch between the two copies, pinch or scroll to zoom.", "zeigt es allein. Nochmal tippen wechselt zwischen den beiden Kopien, mit zwei Fingern oder dem Mausrad zoomen."), T("Space", "Leertaste")],
        ["", T("Keep this", "Dieses behalten"), T("keeps the other copy instead. Tap REMOVE to leave a copy untouched.", "behält stattdessen die andere Kopie. Auf ENTFERNEN tippen lässt eine Kopie unberührt."), "K, X"]];
      body = [h("h3", { text: T("One by one", "Einzeln durchgehen") }),
        h("table", { class: "idc-rv-help" }, h("tbody", null, rows.map(function (r) {
          return h("tr", null, h("td", { class: "idc-rv-dir", text: r[0] }), h("td", null, h("strong", { text: r[1] }), " ", h("span", { class: "idc-muted", text: r[2] })), h("td", { class: "idc-rv-key" }, h("kbd", { text: r[3] })));
        }))),
        h("div", { class: "idc-msg idc-msg-warn" }, S.deleteFile
          ? T("Swiping right deletes files from disk, without asking again.", "Nach rechts wischen löscht Dateien von der Platte, ohne nochmal zu fragen.")
          : T("Files stay on disk: the removed images come back with the next library scan.", "Dateien bleiben auf der Platte: entfernte Bilder kommen beim nächsten Bibliotheks-Scan zurück.")),
        deleteControl()];
    } else {
      body = [h("h3", { text: T("Settings", "Einstellungen") }),
        h("div", { class: "idc-form" }, sortControl(function () { R.queue = []; R.view = null; R.loaded = false; render(); fillQueue(); }), keepControls(), deleteControl()),
        h("h4", { text: T("What to merge", "Was übernehmen") }), renderMergeOptions()];
    }
    var back = h("div", { class: "idc-rv-back" }, h("div", { class: "idc-rv-sheet" }, body,
      h("button", { class: "btn btn-primary btn-block", onclick: closeSheet }, R.sheet === "help" && !store("reviewIntro") ? T("Start", "Los geht's") : T("Done", "Fertig"))));
    back.addEventListener("click", function (e) { if (e.target === back && !(R.sheet === "help" && !store("reviewIntro"))) closeSheet(); });
    return back;
  }

  // ------------------------- on the phone, with the plugin Remote Control
  // What the one-by-one mode shows there and what its buttons do. How such a card is written is in
  // docs/technical-overview.md of the repo. This is asked several times a second, so it only reads
  // what is there already.
  function phoneCard() {
    if (!root || S.loggedOut) return null;
    var name = T("Duplicate pictures", "Doppelte Bilder");
    if (!S.review) return S.data && S.data.total ? {
      id: "list", name: name, title: S.data.total === 1 ? T("1 group is open", "1 Gruppe ist offen") : T(fmtNum(S.data.total) + " groups are open", fmtNum(S.data.total) + " Gruppen sind offen"),
      foot: [{ do: "enter", label: T("One by one", "Einzeln durchgehen"), icon: "play", tone: "main" }]
    } : null;
    if (R.sheet) return {
      id: "sheet", name: name, title: T("One by one", "Einzeln durchgehen"), text: S.deleteFile
        ? T("Swiping right merges and deletes files from disk, without asking again. Up to ", "Nach rechts wischen führt zusammen und löscht Dateien von der Platte, ohne nochmal zu fragen. Bis ") + UNDO_MS / 1000 + T(" seconds later it can be undone.", " Sekunden danach lässt es sich rückgängig machen.")
        : T("Files stay on disk.", "Dateien bleiben auf der Platte."),
      foot: [{ do: "leave", label: T("Back", "Zurück") }, { do: "sheet", label: T("Start", "Los geht's"), icon: "check", tone: "main" }], back: { do: "sheet" }
    };
    var g = R.queue[0], item = undoable(), undoKey = { do: "undo", label: T("Undo", "Rückgängig"), icon: "undo", small: true, off: !item };
    if (!g || !S.sel[g.key]) return {
      id: "none", name: name, text: R.error || (R.loading || !R.loaded ? T("Loading groups…", "Lade Gruppen…") : T("No open duplicate groups. 🎉", "Keine offenen Duplikat-Gruppen. 🎉")),
      foot: R.loading || !R.loaded ? null : [undoKey, { do: "leave", label: T("Back to the list", "Zurück zur Liste") }], back: { do: "leave" }
    };
    var v = currentView(g), sel = S.sel[g.key], num = groupNumbers(g), waiting = R.pending.filter(function (p) { return R.handled[p.group.key]; }).length;
    var other = v.pair[0] === sel.keep ? v.pair[1] : v.pair[0];
    function word(id) { return { keep: T("KEEP", "BEHALTEN"), remove: T("REMOVE", "ENTFERNEN"), stay: T("untouched", "bleibt") }[flagOf(sel, id)]; }
    function tone(id) { return { keep: "good", remove: "bad", stay: "" }[flagOf(sel, id)]; }
    function pic(id) { var d = S.details[id] || {}; return d.paths ? d.paths.thumbnail : "/image/" + id + "/thumbnail"; }
    return {
      id: g.key, name: name, count: fmtNum(Math.max(R.queue.length, R.total - waiting)) + T(" left", " offen"),
      pics: v.pair.map(function (id) { var f = info(g, id); return { pic: pic(id), tone: tone(id), label: word(id) + " · " + f[0] + "×" + f[1] + " · " + fmtBytes(f[2]) }; }),
      text: g.ids.length + T(" images", " Bilder") + " · " + num.text, tap: { do: "look" }, back: { do: "leave" },
      note: !S.deleteFile && num.rem.length ? T("Files stay on disk.", "Dateien bleiben auf der Platte.") : "",
      swipe: { right: { do: "decide", v: "merge", label: kindText("merge") }, left: { do: "decide", v: "skip", label: kindText("skip") }, up: { do: "decide", v: "ignore", label: kindText("ignore") } },
      tiles: g.ids.length > 2 ? g.ids.slice(0, 24).map(function (id) { return { do: "show", v: id, pic: pic(id), label: word(id), tone: tone(id), on: v.pair.indexOf(id) >= 0 }; }) : null,
      rows: [[{ do: "keep", v: other, label: T("Keep the other one", "Das andere behalten") }, { do: "flag", v: other, label: sel.remove[other] ? T("Don't remove it", "Nicht entfernen") : T("Remove it, too", "Doch entfernen") }],
        [{ do: "decide", v: "ignore", label: kindText("ignore") }, { do: "decide", v: "remove", label: T("Remove only", "Nur entfernen"), tone: "bad", off: !num.rem.length }]],
      foot: [undoKey, { do: "decide", v: "skip", label: kindText("skip") }, { do: "decide", v: "merge", label: kindText("merge") + " (" + num.rem.length + ")", icon: "check", tone: "good", off: !num.rem.length }]
    };
  }
  function phoneDo(name, value) {
    var g = R.queue[0], v;
    if (name === "enter") return enterReview(true);
    if (!S.review) return;
    if (name === "leave") return leaveReview();
    if (name === "sheet") return closeSheet();
    if (name === "undo") return undo();
    if (!g || R.sheet || R.flying) return;
    v = currentView(g);
    if (name === "decide") decide(value);
    else if (name === "look") { if (v.full === null) setFull(value ? 1 : 0); else flip(); }
    else if (name === "show") showCopy(g, value);
    else if (name === "keep") { chooseKeep(g, value); S.message = null; render(); }
    else if (name === "flag") toggleShown(g, v);
  }
  (window.StashRemoteParts = window.StashRemoteParts || []).push({ see: phoneCard, do: phoneDo });

  // ------------------------------------------------------------- mount
  function mount(el) {
    root = el;
    S.jobId = store("jobId") || null;
    if (window.location.hash === REVIEW_HASH) enterReview(false);
    render();
    loadLanguage();
    // decisions of the one-by-one mode may still be on their way
    R.chain.then(refreshEnv).catch(function (e) { setMessage("error", T("Plugin backend not reachable: ", "Plugin-Backend nicht erreichbar: ") + e.message); });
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
        window.addEventListener("popstate", onPopState);
        window.addEventListener("resize", onResize);
        window.addEventListener("beforeunload", onBeforeUnload);
        document.addEventListener("fullscreenchange", render);
        return function () {
          if (S.review) closeReview();
          root = null; clearTimeout(S.pollTimer); S.compare = null;
          document.removeEventListener("keydown", onKey);
          window.removeEventListener("popstate", onPopState);
          // "beforeunload" stays: decisions may still be on their way
          window.removeEventListener("resize", onResize);
          document.removeEventListener("fullscreenchange", render);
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
