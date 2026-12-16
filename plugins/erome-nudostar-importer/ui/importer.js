/* Erome & NudoStar Importer - Stash UI (plain JS, no build step).
 * Look and flow modelled on the stash-ppics importer: card grid, spotlight viewer,
 * selection drawer, review wizard with per-file metadata assignment, progress card. */
(function () {
  "use strict";

  var PLUGIN_ID = "erome-nudostar-importer";
  // Not under /plugin/... - that prefix is served by Stash's plugin asset handler (404 on reload).
  var ROUTE = "/erome-nudostar";
  var NAV_LABEL = "Erome / NudoStar";
  var GRID_PAGE = 120;     // media cards per page in the selection grid
  var MATRIX_PAGE = 40;    // rows per page in the per-file assignment table
  var THUMB_WINDOW = 40;   // thumbnails left/right of the current one in the spotlight strip

  // ------------------------------------------------------------ helpers
  function h(tag, attrs) {
    var el = document.createElement(tag);
    attrs = attrs || {};
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "html") el.innerHTML = v;
      else if (k.indexOf("on") === 0 && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else if (k === "dataset") Object.keys(v).forEach(function (d) { el.dataset[d] = v[d]; });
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
  function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleString() : "-"; }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function fmtBytes(n) {
    if (n === null || n === undefined) return "?";
    if (n < 1048576) return Math.max(0, Math.round(n / 1024)) + " KB";
    if (n < 1073741824) return (n / 1048576).toFixed(1) + " MB";
    return (n / 1073741824).toFixed(2) + " GB";
  }
  function fmtDuration(s) {
    s = Math.max(0, Math.round(s || 0));
    var hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
    return (hh ? hh + ":" + pad(mm) : String(mm)) + ":" + pad(ss);
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  // ------------------------------------------------------------- language
  // German when Stash's interface language is German (Settings → Interface → Language),
  // English otherwise. Every visible text is written as T("English", "Deutsch").
  var LANG = "en";
  try { LANG = localStorage.getItem("ennu-lang") === "de" ? "de" : "en"; } catch (e) { /* storage disabled */ }
  function T(en, de) { return LANG === "de" ? de : en; }
  function loadLanguage() {
    return gql("query ENNULang { configuration { interface { language } } }").then(function (d) {
      var code = (((d || {}).configuration || {}).interface || {}).language || "";
      var next = /^de/i.test(code) ? "de" : "en";
      try { localStorage.setItem("ennu-lang", next); } catch (e) { /* storage disabled */ }
      if (next !== LANG) { LANG = next; render(); }
    }).catch(function () { /* keep the last known language */ });
  }

  async function gql(query, variables) {
    var res = await fetch("/graphql", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: query, variables: variables || {} })
    });
    // An expired Stash login answers 401 with an empty body (verified v0.32); a redirect to
    // /login is handled the same way. Show a clear warning instead of a JSON parse error.
    if (res.status === 401 || (res.redirected && /\/login/.test(res.url))) {
      if (!S.loggedOut) { S.loggedOut = true; render(); }
      throw new Error(T("Your Stash login has expired. Please log in again.",
                        "Deine Stash-Anmeldung ist abgelaufen. Bitte neu anmelden."));
    }
    var text = await res.text();
    var json = null;
    try { json = text ? JSON.parse(text) : null; } catch (e) { /* not JSON, reported below */ }
    if (!json) {
      throw new Error(T("Stash answered HTTP ", "Stash antwortete HTTP ") + res.status +
        (text ? ": " + text.slice(0, 200) : T(" with an empty reply.", " ohne Inhalt.")));
    }
    if (S.loggedOut) { S.loggedOut = false; render(); }
    if (json.errors && json.errors.length) {
      throw new Error(json.errors.map(function (e) { return e.message; }).join("; "));
    }
    return json.data;
  }

  async function op(args) {
    var data = await gql(
      "mutation ENNUOp($p: ID!, $a: Map) { runPluginOperation(plugin_id: $p, args: $a) }",
      { p: PLUGIN_ID, a: args });
    var out = data.runPluginOperation;
    if (out && typeof out === "object" && out.error && !out.output) throw new Error(out.error);
    return out;
  }

  // ------------------------------------------------------------- state
  var S = {
    tab: "browse",
    env: null,
    input: "",
    page: 1,
    preview: null,
    selected: {},
    gridPage: 0,
    filter: "all",        // all | new | image | video | selected
    review: null,
    step: 0,
    exclude: {},          // item key -> {performers: {name: true}, tags: {name: true}}
    matrixPage: 0,
    drawer: false,
    albumSel: {},         // multi-select in erome listings: album id -> album card data
    albumOrder: [],       // selection order of album ids
    lastListing: null,    // {input, page} of the last listing, for "back to list"
    busy: false,
    message: null,
    queue: null,
    queueTimer: null,
    loggedOut: false      // Stash answered 401: the login session has expired
  };
  var root = null;

  function setMessage(kind, text) { S.message = text ? { kind: kind, text: text } : null; render(); }

  async function guarded(fn) {
    S.busy = true; S.message = null; render();
    try { await fn(); }
    catch (e) { console.error(e); S.message = { kind: "error", text: e.message || String(e) }; }
    S.busy = false; render();
  }

  function selCount() { return Object.keys(S.selected).length; }
  function selectedItems() {
    var p = S.preview;
    if (!p || !p.items) return [];
    return p.items.filter(function (i) { return S.selected[i.key]; });
  }
  function kindIcon(i) { return i.kind === "video" ? "🎬" : "🖼"; }

  // ------------------------------------------------------------- render
  function TABS() {
    return [["browse", T("Browse & import", "Durchsuchen & Importieren"), "⌕"], ["queue", T("Queue", "Warteschlange"), "⇣"],
            ["watch", T("My list", "Meine Liste"), "★"], ["migrate", T("Migration & settings", "Migration & Einstellungen"), "⚙"]];
  }

  function render() {
    if (!root) return;
    var scrollY = window.scrollY;
    clear(root);
    root.appendChild(renderHero());
    if (S.env && S.env.problems && S.env.problems.length) {
      root.appendChild(h("div", { class: "ennu-alert ennu-alert-warn" },
        h("b", { text: T("Setup needed: ", "Einrichtung nötig: ") }), S.env.problems.join(" "),
        T(" (Settings → Plugins → Erome & NudoStar Importer)", " (Einstellungen → Plugins → Erome & NudoStar Importer)")));
    }
    if (S.loggedOut) {
      root.appendChild(h("div", { class: "ennu-alert ennu-alert-error" },
        h("span", { text: T("Your Stash login has expired, so nothing can be loaded or imported. Log in again and then retry.",
                            "Deine Stash-Anmeldung ist abgelaufen, daher kann nichts geladen oder importiert werden. Melde dich neu an und versuche es dann erneut.") }),
        h("button", { class: "btn btn-primary", onclick: function () {
          window.location.href = "/login?returnURL=" + encodeURIComponent(window.location.pathname + window.location.search);
        } }, T("Log in", "Anmelden"))));
    }
    if (S.message && !(S.loggedOut && S.message.kind === "error")) {
      root.appendChild(h("div", { class: "ennu-alert ennu-alert-" + S.message.kind },
        h("span", { text: S.message.text }),
        h("button", { class: "ennu-alert-close", title: T("Close", "Schließen"), onclick: function () { setMessage(null); } }, "×")));
    }
    if (S.busy) {
      root.appendChild(h("div", { class: "ennu-busy" }, h("span", { class: "ennu-spinner" }), T("Loading …", "Lädt …")));
    }
    var body = h("div", { class: "ennu-body ennu-view-enter" });
    root.appendChild(body);
    if (S.tab === "browse") renderBrowse(body);
    else if (S.tab === "queue") renderQueue(body);
    else if (S.tab === "watch") renderWatch(body);
    else renderMigrate(body);
    if (S.drawer) root.appendChild(renderDrawer());
    window.scrollTo(0, scrollY);
  }

  function renderHero() {
    var active = (S.queue || []).filter(function (q) { return q.status !== "done" && q.status !== "failed"; }).length;
    return h("div", { class: "ennu-hero-wrap" },
      h("div", { class: "ennu-hero" },
        h("div", null,
          h("div", { class: "ennu-eyebrow", text: "Stash Importer" + (S.env ? " · v" + S.env.version : "") }),
          h("h2", { text: "Erome & NudoStar" }),
          h("div", { class: "ennu-hero-subtitle",
            text: T("Browse albums and models, view pictures in full size, select them, assign performers and tags per file and import in full quality.",
              "Alben und Models durchsuchen, Bilder groß ansehen, auswählen, Performer und Tags pro Datei zuordnen und in voller Qualität importieren.") })),
        h("div", { class: "ennu-hero-side" },
          active ? h("button", { class: "ennu-hero-badge ennu-hero-badge-live",
            onclick: function () { switchTab("queue"); } }, h("span", { class: "ennu-live-dot" }), plural(active, T("import running", "Import läuft"), T("imports running", "Importe laufen"))) : null,
          S.env ? h("span", { class: "ennu-hero-badge", text: S.env.history + T(" files imported", " Dateien importiert") }) : null)),
      h("nav", { class: "ennu-tabs" }, TABS().map(function (t) {
        return h("button", { class: "ennu-tab" + (S.tab === t[0] ? " is-active" : ""),
          onclick: function () { switchTab(t[0]); } },
          h("span", { class: "ennu-tab-icon", text: t[2] }), t[1]);
      })));
  }

  function switchTab(tab) {
    S.tab = tab; S.message = null; S.drawer = false;
    onTab(); render(); window.scrollTo(0, 0);
  }

  function onTab() {
    if (S.tab === "queue") loadQueue();
    if (S.tab === "watch") loadWatch();
    if (S.tab === "migrate") loadMappings();
  }

  function emptyState(icon, title, text, extra) {
    return h("div", { class: "ennu-empty" },
      h("div", { class: "ennu-empty-icon", text: icon }),
      h("h3", { text: title }),
      text ? h("p", { text: text }) : null,
      extra || null);
  }

  // ------------------------------------------------------------- browse
  function openInput(value, page, keepAlbums) {
    if (!value) return Promise.resolve();
    if (!keepAlbums && !(S.lastListing && S.lastListing.input === value)) { S.albumSel = {}; S.albumOrder = []; }
    S.input = value; S.page = page || 1;
    return guarded(async function () {
      S.preview = await op({ mode: "preview", input: value, page: S.page });
      if (S.preview.type === "listing") S.lastListing = { input: value, page: S.page };
      S.selected = {}; S.gridPage = 0; S.review = null; S.exclude = {}; S.filter = "all"; S.drawer = false;
      if (S.preview.items) {
        S.preview.items.forEach(function (i) { if (!i.imported) S.selected[i.key] = true; });
      }
      window.scrollTo(0, 0);
    });
  }

  function renderSearch(body) {
    var input = h("input", {
      class: "ennu-search-input", type: "text", value: S.input,
      placeholder: T("erome album, user or search (URL), NudoStar model URL or just a model name",
        "erome-Album, -User oder -Suche (URL), NudoStar-Model-URL oder einfach ein Model-Name"),
      onkeydown: function (e) { if (e.key === "Enter") openInput(input.value.trim()); }
    });
    body.appendChild(h("div", { class: "ennu-search" },
      h("div", { class: "ennu-search-shell" },
        h("span", { class: "ennu-search-icon", text: "⌕" }), input,
        h("button", { class: "btn btn-primary", disabled: S.busy, onclick: function () { openInput(input.value.trim()); } }, T("Open", "Öffnen"))),
      h("div", { class: "ennu-search-chips" },
        h("button", { class: "ennu-chip ennu-chip-button", onclick: function () { openInput("https://www.erome.com/explore"); } }, "erome Explore"),
        h("button", { class: "ennu-chip ennu-chip-button", onclick: function () { openInput("https://www.erome.com/explore/new"); } }, T("erome new", "erome Neu")),
        h("button", { class: "ennu-chip ennu-chip-button", onclick: function () { switchTab("watch"); } }, T("★ My list", "★ Meine Liste")))));
  }

  function renderBrowse(body) {
    if (S.review) { renderReview(body); return; }
    renderSearch(body);
    var p = S.preview;
    if (!p) {
      var ex = [["Album", "https://www.erome.com/a/ALBUMID", T("an album with images and videos", "ein Album mit Bildern und Videos")],
                ["User", "https://www.erome.com/USERNAME", T("all albums of a user", "alle Alben eines Users")],
                [T("Search", "Suche"), "https://www.erome.com/search?q=tag", T("erome search by keyword", "erome-Suche nach Stichwort")],
                ["NudoStar", "https://nudostar.tv/models/SLUG/", T("or just type the model name", "oder einfach den Model-Namen eingeben")]];
      body.appendChild(emptyState("⌕", T("What do you want to import?", "Was möchtest du importieren?"),
        T("Enter a link or name above. Then view and select pictures; nothing is downloaded until you have reviewed the metadata.",
          "Link oder Name oben eingeben. Danach Bilder ansehen und auswählen; heruntergeladen wird erst nach der Metadaten-Prüfung."),
        h("div", { class: "ennu-example-grid" }, ex.map(function (e) {
          return h("div", { class: "ennu-example" },
            h("div", { class: "ennu-eyebrow", text: e[0] }),
            h("code", { text: e[1] }),
            h("small", { text: e[2] }));
        }))));
      return;
    }
    if (p.type === "listing") return renderListing(body, p.listing);
    renderGallery(body, p);
  }

  function albumSelCount() { return S.albumOrder.length; }
  function toggleAlbum(a, value) {
    var on = value === undefined ? !S.albumSel[a.id] : !!value;
    if (on && !S.albumSel[a.id]) { S.albumSel[a.id] = a; S.albumOrder.push(a.id); }
    if (!on && S.albumSel[a.id]) { delete S.albumSel[a.id]; S.albumOrder = S.albumOrder.filter(function (x) { return x !== a.id; }); }
  }
  function refreshAlbumSelection() {
    if (!root) return;
    var n = albumSelCount();
    root.querySelectorAll("[data-album-count]").forEach(function (el) { el.textContent = String(n); });
    root.querySelectorAll(".ennu-card[data-album]").forEach(function (el) { el.classList.toggle("is-selected", !!S.albumSel[el.dataset.album]); });
    root.querySelectorAll("[data-multi-btn]").forEach(function (el) { el.disabled = !n || S.busy; });
  }

  function openMulti() {
    var ids = S.albumOrder.slice();
    if (!ids.length) return;
    guarded(async function () {
      S.preview = await op({ mode: "preview_many", keys: ids });
      S.selected = {}; S.gridPage = 0; S.review = null; S.exclude = {}; S.filter = "all"; S.drawer = false;
      S.preview.items.forEach(function (i) { if (!i.imported) S.selected[i.key] = true; });
      if (S.preview.failed && S.preview.failed.length) {
        S.message = { kind: "warn", text: T(plural(S.preview.failed.length, "album", "albums") + " could not be loaded: ",
          plural(S.preview.failed.length, "Album konnte", "Alben konnten") + " nicht geladen werden: ") +
          S.preview.failed.map(function (f) { return f.id; }).join(", ") };
      }
      window.scrollTo(0, 0);
    });
  }

  function renderListing(body, l) {
    var notImported = l.albums.filter(function (a) { return !a.imported; });
    var kind = l.type === "user" ? "erome User" : l.type === "search" ? T("erome search", "erome Suche") : "erome Explore";
    body.appendChild(h("div", { class: "ennu-scene-header" },
      h("div", null,
        h("div", { class: "ennu-eyebrow", text: kind }),
        h("h2", { text: l.label }),
        h("div", { class: "ennu-facts" },
          h("span", { class: "ennu-chip", text: T("Page ", "Seite ") + l.page }),
          h("span", { class: "ennu-chip", text: plural(l.albums.length, T("album", "Album"), T("albums", "Alben")) }),
          h("span", { class: "ennu-chip ennu-chip-accent", text: notImported.length + T(" not imported yet", " noch nicht importiert") }))),
      h("div", { class: "ennu-scene-actions" },
        l.type === "user" ? (l.watch
          ? h("span", { class: "ennu-badge ennu-ok", text: T("★ in my list", "★ in meiner Liste") })
          : h("button", { class: "btn btn-secondary", onclick: function () {
              guarded(async function () {
                await op({ mode: "watch_add", site: "erome", key: l.label, onlyNew: false });
                S.preview.listing.watch = { key: l.label };
                S.message = { kind: "ok", text: T("User " + l.label + " added to my list.", "User " + l.label + " in meine Liste aufgenommen.") };
              });
            } }, T("★ Add to my list", "★ In meine Liste"))) : null)));
    if (!l.albums.length) {
      body.appendChild(pager(l.page, l.has_more, function (n) { openInput(S.input, n, true); }));
      body.appendChild(emptyState("∅", T("No albums found", "Keine Alben gefunden"),
        T("The page is empty or has changed its layout.", "Die Seite ist leer oder hat ihr Layout geändert.")));
      return;
    }
    function selectWhere(fn) {
      l.albums.forEach(function (a) { toggleAlbum(a, fn(a)); });
      refreshAlbumSelection();
    }
    body.appendChild(h("div", { class: "ennu-toolbar ennu-sticky" },
      h("div", { class: "ennu-selection-count" },
        h("span", { class: "ennu-selection-dot" }),
        h("span", { "data-album-count": "1", text: String(albumSelCount()) }), T(" albums selected", " Alben ausgewählt"),
        h("small", { class: "ennu-muted", text: T(" (also across pages)", " (auch über mehrere Seiten)") })),
      h("div", { class: "ennu-toolbar-group" },
        h("span", { class: "ennu-toolbar-label", text: T("This page:", "Diese Seite:") }),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function () { return true; }); } }, T("All", "Alle")),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function (a) { return !a.imported; }); } }, T("Only not imported", "Nur nicht importierte")),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function () { return false; }); } }, T("None", "Keine")),
        h("button", { class: "btn btn-sm btn-secondary", title: T("Clear the selection on all pages", "Auswahl auf allen Seiten leeren"), disabled: !albumSelCount(),
          onclick: function () { S.albumSel = {}; S.albumOrder = []; render(); } }, T("Clear selection", "Auswahl leeren"))),
      h("div", { class: "ennu-toolbar-actions" },
        h("button", { class: "btn btn-primary", "data-multi-btn": "1", disabled: !albumSelCount() || S.busy, onclick: openMulti },
          T("Next: select files ›", "Weiter: Dateien auswählen ›")))));
    body.appendChild(h("div", { class: "ennu-filters" },
      h("span", { class: "ennu-filter-hint ennu-filter-hint-left", text: T("✓ top right = mark for multi-select · click the picture = open only this album",
        "✓ oben rechts = für Mehrfachauswahl markieren · Klick auf das Bild = nur dieses Album öffnen") })));
    body.appendChild(pager(l.page, l.has_more, function (n) { openInput(S.input, n, true); }));
    body.appendChild(h("div", { class: "ennu-grid ennu-album-grid" }, l.albums.map(function (a) {
      return h("div", { class: "ennu-card" + (a.imported ? " is-imported" : "") + (S.albumSel[a.id] ? " is-selected" : ""),
        dataset: { album: a.id }, onclick: function () { openInput(a.url, 1, true); } },
        h("div", { class: "ennu-image-wrap" },
          a.thumb ? h("img", { src: a.thumb, loading: "lazy", referrerpolicy: "no-referrer", alt: "" }) : h("div", { class: "ennu-no-image", text: T("no preview", "kein Vorschaubild") }),
          a.imported ? h("span", { class: "ennu-status-badge ennu-ok", text: T("✓ imported", "✓ importiert") }) : null,
          h("button", { class: "ennu-check ennu-card-check", title: T("mark for multi-select", "für Mehrfachauswahl markieren"),
            onclick: function (ev) { ev.stopPropagation(); toggleAlbum(a); refreshAlbumSelection(); } }, "✓"),
          h("span", { class: "ennu-card-counts" },
            a.images ? h("span", { text: "🖼 " + a.images }) : null,
            a.videos ? h("span", { text: "🎬 " + a.videos }) : null)),
        h("div", { class: "ennu-card-body" },
          h("div", { class: "ennu-card-title", title: a.title, text: a.title }),
          a.user ? h("div", { class: "ennu-card-meta", text: "@" + a.user }) : null));
    })));
    body.appendChild(pager(l.page, l.has_more, function (n) { openInput(S.input, n, true); }));
  }

  function pager(page, hasMore, go) {
    return h("div", { class: "ennu-pagination" },
      h("button", { class: "btn btn-secondary", disabled: page <= 1 || S.busy, onclick: function () { go(page - 1); } }, T("‹ Back", "‹ Zurück")),
      h("div", { class: "ennu-page-status", text: T("Page ", "Seite ") + page }),
      h("button", { class: "btn btn-secondary", disabled: !hasMore || S.busy, onclick: function () { go(page + 1); } }, T("Next ›", "Weiter ›")));
  }

  function FILTERS() {
    return [["all", T("All", "Alle")], ["new", T("New", "Neue")], ["image", T("Images", "Bilder")], ["video", "Videos"],
            ["selected", T("Selected", "Ausgewählte")]];
  }

  function filteredItems(items) {
    return items.filter(function (i) {
      if (S.filter === "new") return !i.imported;
      if (S.filter === "image") return i.kind === "image";
      if (S.filter === "video") return i.kind === "video";
      if (S.filter === "selected") return !!S.selected[i.key];
      return true;
    });
  }

  function renderGallery(body, p) {
    var items = p.items;
    var head;
    if (p.type === "model") {
      var m = p.model;
      head = h("div", { class: "ennu-scene-header" },
        h("div", null,
          h("div", { class: "ennu-eyebrow", text: "NudoStar Model" }),
          h("h2", null, m.name, " ", h("a", { class: "ennu-ext", href: m.page_url, target: "_blank", rel: "noreferrer", title: T("open on NudoStar", "auf NudoStar öffnen"), text: "↗" })),
          h("div", { class: "ennu-facts" },
            h("span", { class: "ennu-chip", text: m.count + T(" images", " Bilder") }),
            h("span", { class: "ennu-chip ennu-chip-accent", text: (m.count - p.imported) + T(" new", " neu") }),
            h("span", { class: "ennu-chip", text: p.imported + T(" already imported", " bereits importiert") }),
            m.aliases.length ? h("span", { class: "ennu-chip", text: T("Aliases: ", "Aliase: ") + m.aliases.join(", ") }) : null)),
        h("div", { class: "ennu-scene-actions" },
          p.watch ? h("span", { class: "ennu-badge ennu-ok", text: T("★ in my list", "★ in meiner Liste") }) : null));
    } else if (p.type === "multi") {
      var nImg = items.filter(function (i) { return i.kind === "image"; }).length;
      head = h("div", { class: "ennu-scene-header" },
        h("div", null,
          h("div", { class: "ennu-eyebrow", text: T("Several erome albums", "Mehrere erome-Alben") }),
          h("h2", { text: plural(p.albums.length, T("album", "Album"), T("albums", "Alben")) }),
          h("div", { class: "ennu-facts" },
            h("span", { class: "ennu-chip", text: nImg + T(" images", " Bilder") }),
            h("span", { class: "ennu-chip", text: (items.length - nImg) + T(" videos", " Videos") }),
            h("span", { class: "ennu-chip ennu-chip-accent", text: (items.length - p.imported) + T(" new", " neu") }),
            h("span", { class: "ennu-chip", text: p.imported + T(" already imported", " bereits importiert") })),
          h("div", { class: "ennu-chip-row" }, p.albums.map(function (x) {
            return h("a", { class: "ennu-chip ennu-chip-button", href: x.album.page_url, target: "_blank", rel: "noreferrer",
              title: x.album.title, text: x.album.title.slice(0, 40) + (x.album.title.length > 40 ? "…" : "") + (x.album.user ? " · @" + x.album.user : "") });
          }))),
        h("div", { class: "ennu-scene-actions" }, backToListButton()));
    } else {
      var a = p.album;
      head = h("div", { class: "ennu-scene-header" },
        h("div", null,
          h("div", { class: "ennu-eyebrow", text: "erome Album" }),
          h("h2", null, a.title, " ", h("a", { class: "ennu-ext", href: a.page_url, target: "_blank", rel: "noreferrer", title: T("open on erome", "auf erome öffnen"), text: "↗" })),
          h("div", { class: "ennu-facts" },
            a.user ? h("button", { class: "ennu-chip ennu-chip-button ennu-chip-performer", title: T("All albums of this user", "Alle Alben dieses Users"),
              onclick: function () { openInput("https://www.erome.com/" + a.user); } }, "@" + a.user) : null,
            h("span", { class: "ennu-chip", text: a.images + T(" images", " Bilder") }),
            h("span", { class: "ennu-chip", text: a.videos + T(" videos", " Videos") }),
            a.date ? h("span", { class: "ennu-chip", text: a.date }) : null,
            h("span", { class: "ennu-chip", text: p.imported + T(" already imported", " bereits importiert") })),
          a.tags.length ? h("div", { class: "ennu-chip-row" }, a.tags.map(function (t) {
            return h("span", { class: "ennu-chip ennu-chip-tag", text: "#" + t });
          })) : null),
        h("div", { class: "ennu-scene-actions" }, backToListButton()));
    }
    body.appendChild(head);
    if (!items.length) {
      body.appendChild(emptyState("∅", T("No loadable files", "Keine ladbaren Dateien"),
        T("The page is empty, private/visible only when logged in, or has changed its layout.",
          "Die Seite ist leer, privat/nur mit Login sichtbar oder hat ihr Layout geändert.")));
      return;
    }

    function selectWhere(fn) {
      S.selected = {};
      items.forEach(function (i) { if (fn(i)) S.selected[i.key] = true; });
      refreshSelection();
    }
    var hasVideos = items.some(function (i) { return i.kind === "video"; });
    body.appendChild(h("div", { class: "ennu-toolbar ennu-sticky" },
      h("div", { class: "ennu-selection-count" },
        h("span", { class: "ennu-selection-dot" }),
        h("span", { "data-sel-count": "1", text: String(selCount()) }), T(" of " + items.length + " selected", " von " + items.length + " ausgewählt")),
      h("div", { class: "ennu-toolbar-group" },
        h("span", { class: "ennu-toolbar-label", text: T("Select:", "Auswählen:") }),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function () { return true; }); } }, T("All", "Alle")),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function (i) { return !i.imported; }); } }, T("Only new", "Nur neue")),
        hasVideos ? h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function (i) { return i.kind === "image" && !i.imported; }); } }, T("Only new images", "Nur neue Bilder")) : null,
        hasVideos ? h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function (i) { return i.kind === "video" && !i.imported; }); } }, T("Only new videos", "Nur neue Videos")) : null,
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { selectWhere(function () { return false; }); } }, T("None", "Keine"))),
      h("div", { class: "ennu-toolbar-actions" },
        h("button", { class: "btn btn-secondary", onclick: function () { S.drawer = true; render(); } },
          T("View selection", "Auswahl ansehen"), h("span", { class: "ennu-button-count", "data-sel-count": "1", text: String(selCount()) })),
        h("button", { class: "btn btn-primary", "data-review-btn": "1", disabled: !selCount() || S.busy, onclick: startReview },
          T("Next: review metadata ›", "Weiter: Metadaten prüfen ›")))));

    body.appendChild(h("div", { class: "ennu-filters" }, FILTERS().map(function (f) {
      if ((f[0] === "image" || f[0] === "video") && !hasVideos) return null;
      return h("button", { class: "ennu-filter" + (S.filter === f[0] ? " is-active" : ""),
        onclick: function () { S.filter = f[0]; S.gridPage = 0; render(); } }, f[1]);
    }), h("span", { class: "ennu-filter-hint", text: T("Click = select · ⛶ or double-click = view large", "Klick = auswählen · ⛶ oder Doppelklick = groß ansehen") })));

    var visible = filteredItems(items);
    var pages = Math.max(1, Math.ceil(visible.length / GRID_PAGE));
    if (S.gridPage >= pages) S.gridPage = pages - 1;
    var slice = visible.slice(S.gridPage * GRID_PAGE, (S.gridPage + 1) * GRID_PAGE);
    if (!slice.length) { body.appendChild(emptyState("∅", T("Nothing in this filter", "Nichts in diesem Filter"), null)); return; }
    var clickTimer = null;
    var lastAlbum = null;
    var albumInfo = {};
    (p.albums || []).forEach(function (x) { albumInfo[x.album.id] = x.album; });
    function groupHead(albumId) {
      var al = albumInfo[albumId] || { title: albumId };
      var own = items.filter(function (i) { return i.album_id === albumId; });
      return h("div", { class: "ennu-group-head" },
        h("div", null,
          h("strong", { text: al.title }),
          h("small", { text: (al.user ? "@" + al.user + " · " : "") + plural(own.length, T("file", "Datei"), T("files", "Dateien")) + (al.date ? " · " + al.date : "") })),
        h("div", { class: "ennu-toolbar-group" },
          h("button", { class: "btn btn-sm btn-secondary", onclick: function () { own.forEach(function (i) { S.selected[i.key] = true; }); refreshSelection(); } }, T("All", "Alle")),
          h("button", { class: "btn btn-sm btn-secondary", onclick: function () { own.forEach(function (i) { if (!i.imported) S.selected[i.key] = true; else delete S.selected[i.key]; }); refreshSelection(); } }, T("Only new", "Nur neue")),
          h("button", { class: "btn btn-sm btn-secondary", onclick: function () { own.forEach(function (i) { delete S.selected[i.key]; }); refreshSelection(); } }, T("None", "Keine"))));
    }
    body.appendChild(h("div", { class: "ennu-grid ennu-media-grid" }, slice.map(function (i) {
      var head = null;
      if (p.type === "multi" && i.album_id !== lastAlbum) { lastAlbum = i.album_id; head = groupHead(i.album_id); }
      var card = h("div", {
        class: "ennu-media" + (S.selected[i.key] ? " is-selected" : "") + (i.imported ? " is-imported" : ""),
        dataset: { key: i.key },
        onclick: function () {
          // delay a little so a double click opens the viewer without toggling twice
          clearTimeout(clickTimer);
          clickTimer = setTimeout(function () { toggleSelect(i.key); }, 180);
        },
        ondblclick: function () { clearTimeout(clickTimer); openGallerySpotlight(i.key); }
      },
        h("img", { src: i.thumb, loading: "lazy", referrerpolicy: "no-referrer", alt: "" }),
        h("span", { class: "ennu-num", text: (i.kind === "video" ? "🎬 " : "") + "#" + i.num }),
        i.imported ? h("span", { class: "ennu-status-badge ennu-ok", text: T("✓ imported", "✓ importiert") }) : null,
        h("span", { class: "ennu-check", "aria-hidden": "true", text: "✓" }),
        h("button", { class: "ennu-zoom", title: T("View large", "Groß ansehen"), onclick: function (ev) { ev.stopPropagation(); openGallerySpotlight(i.key); } }, "⛶"));
      return head ? [head, card] : card;
    })));
    if (pages > 1) {
      var nav = h("div", { class: "ennu-pagination ennu-pages" });
      for (var n = 0; n < pages; n++) {
        (function (n) {
          nav.appendChild(h("button", { class: "btn btn-sm " + (n === S.gridPage ? "btn-primary" : "btn-secondary"),
            onclick: function () { S.gridPage = n; render(); window.scrollTo(0, 0); } }, String(n + 1)));
        })(n);
      }
      body.appendChild(nav);
    }
  }

  function backToListButton() {
    if (!S.lastListing) return null;
    return h("button", { class: "btn btn-secondary", onclick: function () { openInput(S.lastListing.input, S.lastListing.page, true); } },
      T("‹ Back to list", "‹ Zurück zur Liste") + (albumSelCount() ? " (" + albumSelCount() + T(" marked)", " markiert)") : ""));
  }

  function toggleSelect(key, value) {
    var on = value === undefined ? !S.selected[key] : !!value;
    if (on) S.selected[key] = true; else delete S.selected[key];
    refreshSelection();
  }

  // Update selection marks without a full re-render (keeps scroll and image loading smooth).
  function refreshSelection() {
    if (!root) return;
    var n = selCount();
    root.querySelectorAll("[data-sel-count]").forEach(function (el) { el.textContent = String(n); });
    root.querySelectorAll(".ennu-media[data-key]").forEach(function (el) {
      el.classList.toggle("is-selected", !!S.selected[el.dataset.key]);
    });
    root.querySelectorAll("[data-review-btn]").forEach(function (el) { el.disabled = !n || S.busy; });
    if (S.drawer) {
      var old = root.querySelector(".ennu-drawer-backdrop");
      if (old) root.replaceChild(renderDrawer(), old);
    }
    if (S.filter === "selected") render();
  }

  function openGallerySpotlight(key) {
    var items = filteredItems(S.preview.items);
    var idx = Math.max(0, items.findIndex(function (i) { return i.key === key; }));
    openSpotlight({ mode: "select", items: items, index: idx, onClose: function () { refreshSelection(); } });
  }

  // ------------------------------------------------------- selection drawer
  function renderDrawer() {
    var items = selectedItems();
    function close() { S.drawer = false; render(); }
    var images = items.filter(function (i) { return i.kind === "image"; }).length;
    return h("div", { class: "ennu-drawer-backdrop", onclick: function (ev) { if (ev.target === ev.currentTarget) close(); } },
      h("aside", { class: "ennu-drawer" },
        h("div", { class: "ennu-drawer-head" },
          h("div", null,
            h("div", { class: "ennu-eyebrow", text: T("Selection", "Auswahl") }),
            h("h3", { text: plural(items.length, T("file", "Datei"), T("files", "Dateien")) }),
            h("small", { text: images + T(" images · ", " Bilder · ") + (items.length - images) + T(" videos", " Videos") })),
          h("button", { class: "ennu-icon-button", title: T("Close", "Schließen"), onclick: close }, "×")),
        h("div", { class: "ennu-drawer-body" },
          items.length ? h("div", { class: "ennu-drawer-grid" }, items.slice(0, 600).map(function (i, idx) {
            return h("div", { class: "ennu-drawer-item" },
              h("img", { src: i.thumb, loading: "lazy", referrerpolicy: "no-referrer", alt: "",
                onclick: function () { openSpotlight({ mode: "select", items: items, index: idx, onClose: function () { refreshSelection(); } }); } }),
              h("span", { class: "ennu-num", text: kindIcon(i) + " #" + i.num }),
              h("button", { class: "ennu-drawer-remove", title: T("Remove from selection", "Aus Auswahl entfernen"), onclick: function () { toggleSelect(i.key, false); } }, "×"));
          })) : emptyState("☐", T("Nothing selected", "Nichts ausgewählt"), T("Click pictures in the grid to select them.", "Klicke im Raster auf Bilder, um sie auszuwählen.")),
          items.length > 600 ? h("p", { class: "ennu-small", text: T("(showing the first 600)", "(die ersten 600 angezeigt)") }) : null),
        h("div", { class: "ennu-drawer-foot" },
          h("button", { class: "btn btn-secondary", disabled: !items.length, onclick: function () { S.selected = {}; refreshSelection(); } }, T("Remove all", "Alle entfernen")),
          h("button", { class: "btn btn-primary", "data-review-btn": "1", disabled: !items.length || S.busy,
            onclick: function () { S.drawer = false; startReview(); } }, T("Next: review metadata ›", "Weiter: Metadaten prüfen ›")))));
  }

  // ------------------------------------------------------------- spotlight
  // One viewer for both browsing ("select") and per-file assignment ("classify").
  var SP = null;

  function openSpotlight(cfg) {
    closeSpotlight(true);
    SP = { mode: cfg.mode, items: cfg.items, index: cfg.index || 0, onClose: cfg.onClose,
      zoom: 1, panX: 0, panY: 0, drag: null };
    var img = h("img", { class: "ennu-sp-image", alt: "", draggable: "false", referrerpolicy: "no-referrer" });
    var media = h("div", { class: "ennu-sp-media" }, img);
    var shell = h("div", { class: "ennu-sp-media-shell" }, media, h("div", { class: "ennu-sp-video-note" }));
    var overlay = h("div", { class: "ennu-spotlight", id: "ennu-spotlight" },
      h("div", { class: "ennu-sp-stage" },
        h("div", { class: "ennu-sp-topbar" },
          h("div", { class: "ennu-sp-counter" }),
          h("div", { class: "ennu-sp-tools" },
            spButton(T("Zoom out (−)", "Verkleinern (−)"), "−", function () { spZoomBy(1 / 1.25); }),
            h("div", { class: "ennu-sp-zoom-value", text: "100%" }),
            spButton(T("Zoom in (+)", "Vergrößern (+)"), "+", function () { spZoomBy(1.25); }),
            spButton(T("Reset zoom (0)", "Zoom zurücksetzen (0)"), "1:1", spResetZoom),
            spButton(T("Full screen (F)", "Vollbild (F)"), "⛶", spFullscreen),
            spButton(T("Close (Esc)", "Schließen (Esc)"), "×", function () { closeSpotlight(); }))),
        h("button", { class: "ennu-sp-arrow ennu-sp-prev", title: T("Previous (←)", "Vorheriges (←)"), onclick: function () { spMove(-1); } }, "‹"),
        shell,
        h("button", { class: "ennu-sp-arrow ennu-sp-next", title: T("Next (→)", "Nächstes (→)"), onclick: function () { spMove(1); } }, "›"),
        h("div", { class: "ennu-sp-thumbs" }),
        h("div", { class: "ennu-sp-footer" },
          h("div", { class: "ennu-sp-info" },
            h("div", { class: "ennu-sp-title" }),
            h("div", { class: "ennu-sp-meta" })),
          h("div", { class: "ennu-sp-actions" }))));
    overlay.addEventListener("click", function (ev) {
      if (ev.target === overlay || ev.target.classList.contains("ennu-sp-media-shell")) closeSpotlight();
    });
    shell.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      spZoomAt(ev.deltaY < 0 ? 1.15 : 1 / 1.15, ev.clientX, ev.clientY);
    }, { passive: false });
    media.addEventListener("dblclick", function (ev) {
      if (SP.zoom > 1.01) spResetZoom(); else spZoomAt(2.2, ev.clientX, ev.clientY);
    });
    media.addEventListener("mousedown", function (ev) {
      if (SP.zoom <= 1.01 || ev.button !== 0) return;
      ev.preventDefault();
      SP.drag = { x: ev.clientX, y: ev.clientY, px: SP.panX, py: SP.panY };
      media.classList.add("is-panning");
    });
    overlay.addEventListener("touchstart", function (ev) {
      if (ev.touches.length === 1) SP.touch = { x: ev.touches[0].clientX, t: Date.now() };
    }, { passive: true });
    overlay.addEventListener("touchend", function (ev) {
      if (!SP || !SP.touch || SP.zoom > 1.01) return;
      var dx = ev.changedTouches[0].clientX - SP.touch.x;
      if (Math.abs(dx) > 50 && Date.now() - SP.touch.t < 600) spMove(dx < 0 ? 1 : -1);
      SP.touch = null;
    });
    document.body.appendChild(overlay);
    document.body.classList.add("ennu-no-scroll");
    document.addEventListener("keydown", spKey);
    document.addEventListener("mousemove", spPanMove);
    document.addEventListener("mouseup", spPanEnd);
    spRender();
  }

  function spButton(title, label, fn) {
    return h("button", { class: "ennu-sp-tool", title: title, onclick: fn }, label);
  }

  function closeSpotlight(silent) {
    var el = document.getElementById("ennu-spotlight");
    if (el) el.remove();
    document.body.classList.remove("ennu-no-scroll");
    document.removeEventListener("keydown", spKey);
    document.removeEventListener("mousemove", spPanMove);
    document.removeEventListener("mouseup", spPanEnd);
    if (document.fullscreenElement) { try { document.exitFullscreen(); } catch (e) { /* ignore */ } }
    var cb = SP && SP.onClose;
    SP = null;
    if (cb && !silent) cb();
  }

  function spItem() { return SP && SP.items[SP.index]; }

  function spMove(delta) {
    if (!SP || !SP.items.length) return;
    SP.index = (SP.index + delta + SP.items.length) % SP.items.length;
    spRender();
  }

  function spKey(ev) {
    if (!SP) return;
    var tag = (ev.target && ev.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    var k = ev.key;
    if (k === "Escape") { closeSpotlight(); }
    else if (k === "ArrowRight") { spMove(1); }
    else if (k === "ArrowLeft") { spMove(-1); }
    else if (k === "+" || k === "=") { spZoomBy(1.25); }
    else if (k === "-") { spZoomBy(1 / 1.25); }
    else if (k === "0") { spResetZoom(); }
    else if (k === "f" || k === "F") { spFullscreen(); }
    else if (k === " " && SP.mode === "select") { toggleSelect(spItem().key); spRenderActions(); }
    else if (SP.mode === "classify" && /^[1-9]$/.test(k)) {
      var col = classifyColumns()[parseInt(k, 10) - 1];
      if (col) { toggleExclude(spItem().key, col); spRenderActions(); }
    } else if (SP.mode === "classify" && (k === "a" || k === "A")) {
      setAllForFile(spItem().key, true); spRenderActions();
    } else if (SP.mode === "classify" && (k === "n" || k === "N")) {
      setAllForFile(spItem().key, false); spRenderActions();
    } else return;
    ev.preventDefault();
  }

  function spEl(sel) { var o = document.getElementById("ennu-spotlight"); return o && o.querySelector(sel); }

  function spRender() {
    var item = spItem();
    if (!item) return;
    var img = spEl(".ennu-sp-image");
    var note = spEl(".ennu-sp-video-note");
    spResetZoom();
    // thumbnail first (already cached), then swap in the full-size image when it is loaded
    img.src = item.thumb || item.url;
    clear(note);
    note.style.display = "none";
    if (item.kind === "video") {
      note.style.display = "";
      append(note, [h("span", { class: "ennu-sp-video-icon", text: "▶" }),
        h("div", null, h("b", { text: "Video" }),
          h("small", { text: T("erome does not allow playback outside its own site - only the preview is shown here.",
            "erome erlaubt keine Wiedergabe außerhalb der eigenen Seite - hier nur das Vorschaubild.") })),
        item.page_url ? h("a", { class: "btn btn-sm btn-secondary", href: item.page_url, target: "_blank", rel: "noreferrer" }, T("Watch on erome ↗", "Auf erome ansehen ↗")) : null]);
    } else if (item.url && item.url !== item.thumb) {
      var key = item.key;
      var full = new Image();
      full.referrerPolicy = "no-referrer";
      full.onload = function () { if (spItem() && spItem().key === key) img.src = item.url; };
      full.src = item.url;
    }
    spEl(".ennu-sp-counter").textContent = (SP.index + 1) + " / " + SP.items.length;
    var p = S.preview || {};
    var title = item.album_title || (p.type === "model" ? p.model.name : p.album ? p.album.title : "");
    spEl(".ennu-sp-title").textContent = (title ? title + " · " : "") + (item.kind === "video" ? "Video" : T("Image", "Bild")) + " #" + item.num;
    var meta = clear(spEl(".ennu-sp-meta"));
    append(meta, [
      item.imported ? h("span", { class: "ennu-chip ennu-chip-ok", text: T("✓ already imported", "✓ bereits importiert") }) : null,
      SP.mode === "classify"
        ? h("span", { class: "ennu-sp-hint", text: T("Keys 1-9 toggle performers/tags for this file, A = all, N = none, ←/→ browse",
          "Tasten 1-9 schalten Performer/Tags für diese Datei, A = alle, N = keine, ←/→ blättern") })
        : h("span", { class: "ennu-sp-hint", text: T("Space = select, ←/→ browse, mouse wheel = zoom", "Leertaste = auswählen, ←/→ blättern, Mausrad = Zoom") })]);
    spRenderActions();
    spRenderThumbs();
    // preload neighbours
    [1, -1].forEach(function (d) {
      var n = SP.items[(SP.index + d + SP.items.length) % SP.items.length];
      if (n && n.kind === "image" && n.url) { var pre = new Image(); pre.referrerPolicy = "no-referrer"; pre.src = n.url; }
    });
  }

  function spRenderActions() {
    var item = spItem();
    var box = clear(spEl(".ennu-sp-actions"));
    if (!item) return;
    if (SP.mode === "select") {
      var on = !!S.selected[item.key];
      box.appendChild(h("button", { class: "ennu-sp-select" + (on ? " is-on" : ""),
        onclick: function () { toggleSelect(item.key); spRenderActions(); spRenderThumbs(); } },
        h("span", { class: "ennu-sp-select-box", text: on ? "✓" : "" }),
        on ? T("Selected", "Ausgewählt") : T("Select", "Auswählen")));
      box.appendChild(h("span", { class: "ennu-sp-selcount", text: selCount() + T(" selected", " ausgewählt") }));
      return;
    }
    var cols = classifyColumns();
    if (!cols.length) {
      box.appendChild(h("span", { class: "ennu-small", text: T("No performers/tags to assign (check step 2).", "Keine Performer/Tags zum Zuordnen (Schritt 2 prüfen).") }));
      return;
    }
    var chips = h("div", { class: "ennu-sp-chips" });
    cols.forEach(function (c, idx) {
      var active = !isExcluded(item.key, c);
      chips.appendChild(h("button", {
        class: "ennu-assign-chip ennu-assign-" + c.kind + (active ? " is-on" : ""),
        title: (active ? T("assigned", "zugeordnet") : T("not assigned", "nicht zugeordnet")) + T(" - click or press ", " - klicken oder Taste ") + (idx + 1),
        onclick: function () { toggleExclude(item.key, c); spRenderActions(); spRenderThumbs(); }
      }, idx < 9 ? h("kbd", { text: String(idx + 1) }) : null,
        h("span", { text: (c.kind === "performers" ? "👤 " : "#") + c.label }),
        h("b", { text: active ? "✓" : "–" })));
    });
    box.appendChild(chips);
    box.appendChild(h("div", { class: "ennu-sp-chip-actions" },
      h("button", { class: "btn btn-sm btn-secondary", onclick: function () { setAllForFile(item.key, true); spRenderActions(); spRenderThumbs(); } }, T("All (A)", "Alle (A)")),
      h("button", { class: "btn btn-sm btn-secondary", onclick: function () { setAllForFile(item.key, false); spRenderActions(); spRenderThumbs(); } }, T("None (N)", "Keine (N)"))));
  }

  function spRenderThumbs() {
    var strip = clear(spEl(".ennu-sp-thumbs"));
    var from = Math.max(0, SP.index - THUMB_WINDOW), to = Math.min(SP.items.length, SP.index + THUMB_WINDOW + 1);
    var active = null;
    for (var n = from; n < to; n++) {
      (function (n) {
        var it = SP.items[n];
        var cls = "ennu-sp-thumb" + (n === SP.index ? " is-active" : "");
        if (SP.mode === "select" && S.selected[it.key]) cls += " is-selected";
        if (SP.mode === "classify" && hasExclusions(it.key)) cls += " is-partial";
        var t = h("button", { class: cls, title: "#" + it.num, onclick: function () { SP.index = n; spRender(); } },
          h("img", { src: it.thumb, loading: "lazy", referrerpolicy: "no-referrer", alt: "" }),
          it.kind === "video" ? h("span", { text: "▶" }) : null);
        if (n === SP.index) active = t;
        strip.appendChild(t);
      })(n);
    }
    if (active) active.scrollIntoView({ block: "nearest", inline: "center" });
  }

  function spApply() {
    var media = spEl(".ennu-sp-media");
    if (!media) return;
    media.style.transform = "translate(" + SP.panX + "px," + SP.panY + "px) scale(" + SP.zoom + ")";
    media.classList.toggle("is-zoomed", SP.zoom > 1.01);
    var v = spEl(".ennu-sp-zoom-value");
    if (v) v.textContent = Math.round(SP.zoom * 100) + "%";
  }
  function spResetZoom() { if (!SP) return; SP.zoom = 1; SP.panX = 0; SP.panY = 0; spApply(); }
  function spZoomBy(f) {
    var shell = spEl(".ennu-sp-media-shell");
    if (!shell) return;
    var r = shell.getBoundingClientRect();
    spZoomAt(f, r.left + r.width / 2, r.top + r.height / 2);
  }
  function spZoomAt(f, cx, cy) {
    if (!SP) return;
    var shell = spEl(".ennu-sp-media-shell");
    var r = shell.getBoundingClientRect();
    var nz = Math.min(8, Math.max(1, SP.zoom * f));
    var real = nz / SP.zoom;
    var ox = cx - (r.left + r.width / 2), oy = cy - (r.top + r.height / 2);
    SP.panX = ox - (ox - SP.panX) * real;
    SP.panY = oy - (oy - SP.panY) * real;
    SP.zoom = nz;
    if (nz <= 1.001) { SP.panX = 0; SP.panY = 0; }
    spApply();
  }
  function spPanMove(ev) {
    if (!SP || !SP.drag) return;
    SP.panX = SP.drag.px + (ev.clientX - SP.drag.x);
    SP.panY = SP.drag.py + (ev.clientY - SP.drag.y);
    spApply();
  }
  function spPanEnd() {
    if (!SP || !SP.drag) return;
    SP.drag = null;
    var m = spEl(".ennu-sp-media");
    if (m) m.classList.remove("is-panning");
  }
  function spFullscreen() {
    var el = document.getElementById("ennu-spotlight");
    if (!el) return;
    if (document.fullscreenElement) document.exitFullscreen();
    else if (el.requestFullscreen) el.requestFullscreen().catch(function () { /* not allowed */ });
  }

  // ------------------------------------------------ per-file assignment state
  // Columns = performers and tags that will be applied (not skipped, not the marker tag).
  function classifyColumns() {
    var r = S.review;
    if (!r) return [];
    var cols = [];
    r.performers.forEach(function (e) {
      if (e.action !== "skip") cols.push({ kind: "performers", name: e.name, label: e.action === "use" && e.target ? e.target : e.name });
    });
    r.tags.forEach(function (e) {
      if (e.action !== "skip" && !e.marker) cols.push({ kind: "tags", name: e.name, label: e.action === "use" && e.target ? e.target : e.name });
    });
    return cols;
  }
  function isExcluded(key, col) {
    var ex = S.exclude[key];
    return !!(ex && ex[col.kind] && ex[col.kind][col.name]);
  }
  function setExcluded(key, col, value) {
    var ex = S.exclude[key] || (S.exclude[key] = { performers: {}, tags: {} });
    if (value) ex[col.kind][col.name] = true; else delete ex[col.kind][col.name];
  }
  function toggleExclude(key, col) { setExcluded(key, col, !isExcluded(key, col)); }
  function setAllForFile(key, on) {
    classifyColumns().forEach(function (c) { setExcluded(key, c, !on); });
  }
  function hasExclusions(key) {
    return classifyColumns().some(function (c) { return isExcluded(key, c); });
  }
  function columnCount(col, items) {
    return items.filter(function (i) { return !isExcluded(i.key, col); }).length;
  }
  function excludePayload() {
    var cols = classifyColumns();
    var out = {};
    Object.keys(S.exclude).forEach(function (key) {
      if (!S.selected[key]) return;
      var o = { performers: [], tags: [] };
      cols.forEach(function (c) { if (isExcluded(key, c)) o[c.kind].push(c.name); });
      if (o.performers.length || o.tags.length) out[key] = o;
    });
    return out;
  }

  // ------------------------------------------------------------- review
  function STEPS() {
    return [
      ["details", "Details", T("Title, date and description", "Titel, Datum und Beschreibung")],
      ["mapping", T("Mapping", "Zuordnung"), T("Match performers, studio and tags with Stash", "Performer, Studio und Tags mit Stash abgleichen")],
      ["files", T("Per file", "Pro Datei"), T("View pictures and assign performers/tags per file", "Bilder ansehen und Performer/Tags je Datei zuordnen")],
      ["final", T("Review", "Prüfen"), T("Summary and import", "Zusammenfassung und Import")]
    ];
  }

  // Merge the drafts of several albums. Every performer/tag remembers which albums it
  // came from, so it is pre-unticked for files of the other albums (step "Pro Datei").
  function multiDraft() {
    var p = S.preview;
    var used = {};
    selectedItems().forEach(function (i) { used[i.album_id] = true; });
    var albums = p.albums.filter(function (x) { return used[x.album.id]; });
    var sources = { performers: {}, tags: {} };
    var lists = { performers: [], tags: [] };
    albums.forEach(function (x) {
      ["performers", "tags"].forEach(function (kind) {
        (x.draft[kind] || []).forEach(function (e) {
          var k = e.name.toLowerCase();
          if (!sources[kind][k]) { sources[kind][k] = []; lists[kind].push(e); }
          sources[kind][k].push(x.album.id);
        });
      });
    });
    var users = [];
    albums.forEach(function (x) { var u = x.draft.studio && x.draft.studio.name; if (u && users.indexOf(u) < 0) users.push(u); });
    return {
      draft: { site: "erome", title: "", urls: [], date: null, details: "", performers: lists.performers,
        tags: lists.tags, studio: users.length === 1 ? { name: users[0] } : null },
      albums: albums, sources: sources, users: users
    };
  }

  function startReview() {
    guarded(async function () {
      var p = S.preview;
      var multi = p.type === "multi" ? multiDraft() : null;
      var reviewed = await op({ mode: "review", draft: multi ? multi.draft : p.draft });
      reviewed.organized = false;
      reviewed.watch = p.type === "model" && !p.watch;
      // studio and the site's tags are only suggestions: nothing is applied until "Übernehmen"
      if (reviewed.studio) markSuggested(reviewed.studio);
      reviewed.tags.forEach(function (t) { if (!t.marker) markSuggested(t); });
      if (multi) {
        reviewed.multi = true;
        reviewed.albums = multi.albums.map(function (x) {
          return { id: x.album.id, title: x.album.title, date: x.album.date || null, details: x.album.description || "",
            user: x.album.user || "", url: x.album.page_url };
        });
        if (multi.users.length > 1) {
          reviewed.studio = { name: T("Uploader per album", "Uploader je Album"), per_album: true, users: multi.users, status: "missing" };
          markSuggested(reviewed.studio);
        }
        var sel = selectedItems();
        [["performers", reviewed.performers], ["tags", reviewed.tags]].forEach(function (pair) {
          pair[1].forEach(function (e) {
            var src = multi.sources[pair[0]][e.name.toLowerCase()];
            if (!src || e.marker) return;
            e.sources = src;
            if (src.length >= reviewed.albums.length) return;
            sel.forEach(function (i) { if (src.indexOf(i.album_id) < 0) setExcluded(i.key, { kind: pair[0], name: e.name }, true); });
          });
        });
      }
      S.review = reviewed;
      S.step = 0;
      S.matrixPage = 0;
      S.drawer = false;
      window.scrollTo(0, 0);
    });
  }

  // ------------------------------------------------------- entity picker
  // Autocomplete like Stash's own selects: recommendations when empty (recently used,
  // most used in Stash), live name/alias matches while typing, "+ neu anlegen" at the end.
  var SEARCH_CACHE = {};
  var TOP_CACHE = {};
  var KIND_ICON = { performer: "👤", tag: "#", studio: "🏢" };

  function recentList(kind) {
    try { return JSON.parse(localStorage.getItem("ennu-recent-" + kind) || "[]"); } catch (e) { return []; }
  }
  function rememberRecent(kind, x) {
    if (!x || !x.name) return;
    try {
      var list = recentList(kind).filter(function (y) { return y.name.toLowerCase() !== x.name.toLowerCase(); });
      list.unshift({ id: x.id || null, name: x.name, image: x.image || "" });
      localStorage.setItem("ennu-recent-" + kind, JSON.stringify(list.slice(0, 20)));
    } catch (e) { /* storage full or disabled */ }
  }
  // straight to Stash's GraphQL (like Stash's own selects): a plugin operation would start
  // Python for every keystroke and feel sluggish
  var PICK = {
    performer: ["findPerformers", "performers", "id name disambiguation alias_list image_path scene_count image_count"],
    tag: ["findTags", "tags", "id name aliases image_path scene_count image_count"],
    studio: ["findStudios", "studios", "id name aliases image_path scene_count image_count"]
  };
  async function findEntities(kind, filter) {
    var p = PICK[kind];
    var data = await gql("query ENNUPick($f: FindFilterType) { " + p[0] + "(filter: $f) { " + p[1] + " { " + p[2] + " } } }", { f: filter });
    return ((data[p[0]] || {})[p[1]] || []).map(function (x) {
      return {
        id: x.id, name: x.name, aliases: x.alias_list || x.aliases || [], disambiguation: x.disambiguation || "",
        // Stash's placeholder picture is not worth showing in a dropdown
        image: x.image_path && x.image_path.indexOf("default=true") < 0 ? x.image_path : "",
        count: (x.scene_count || 0) + (x.image_count || 0)
      };
    });
  }
  async function searchEntities(kind, q) {
    var key = kind + "\u0000" + q.toLowerCase();
    if (!SEARCH_CACHE[key]) {
      SEARCH_CACHE[key] = findEntities(kind, { q: q, per_page: 30, sort: "name" }).then(function (rows) {
        var t = q.toLowerCase();
        function rank(x) {
          var names = [x.name].concat(x.aliases).map(function (n) { return n.toLowerCase(); });
          return names.indexOf(t) >= 0 ? 0 : names.some(function (n) { return n.indexOf(t) === 0; }) ? 1 : 2;
        }
        return rows.sort(function (a, b) {
          return rank(a) - rank(b) || b.count - a.count || a.name.localeCompare(b.name);
        }).slice(0, 15);
      }).catch(function (e) { delete SEARCH_CACHE[key]; throw e; });
    }
    return SEARCH_CACHE[key];
  }
  async function topEntities(kind) {
    if (!TOP_CACHE[kind]) {
      // most used = scenes + images; Stash sorts by one of them, so ask for both and merge
      TOP_CACHE[kind] = Promise.all(["scenes_count", "images_count"].map(function (sort) {
        return findEntities(kind, { per_page: 12, sort: sort, direction: "DESC" }).catch(function () { return []; });
      })).then(function (lists) {
        var merged = {};
        lists.forEach(function (l) { l.forEach(function (x) { merged[x.id] = x; }); });
        return Object.keys(merged).map(function (k) { return merged[k]; })
          .filter(function (x) { return x.count > 0; })
          .sort(function (a, b) { return b.count - a.count; }).slice(0, 12);
      });
    }
    return TOP_CACHE[kind];
  }
  function highlight(text, q) {
    var i = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1;
    if (i < 0) return [text];
    return [text.slice(0, i), h("mark", { text: text.slice(i, i + q.length) }), text.slice(i + q.length)];
  }

  function entityPicker(kind, opts) {
    opts = opts || {};
    var input = h("input", { class: "form-control form-control-sm ennu-picker-input", placeholder: opts.placeholder || "", autocomplete: "off", spellcheck: "false" });
    var menu = h("div", { class: "ennu-picker-menu" });
    var wrap = h("div", { class: "ennu-picker" + (opts.wide ? " ennu-picker-wide" : "") }, input, menu);
    var options = [], active = 0, seq = 0, timer = null;

    function taken(x) { return !x.create && opts.taken ? opts.taken(x) : false; }
    function setActive(idx) {
      active = idx;
      menu.querySelectorAll(".ennu-picker-option").forEach(function (el, n) { el.classList.toggle("is-active", n === idx); });
      var el = menu.querySelectorAll(".ennu-picker-option")[idx];
      if (el) el.scrollIntoView({ block: "nearest" });
    }
    function close() { menu.classList.remove("is-open"); }
    function show(groups, q) {
      clear(menu);
      options = [];
      groups.forEach(function (g) {
        if (!g.items.length) return;
        if (g.label) menu.appendChild(h("div", { class: "ennu-picker-group", text: g.label }));
        g.items.forEach(function (x) {
          var idx = options.length;
          options.push(x);
          var used = taken(x);
          var alias = !x.create && q ? (x.aliases || []).filter(function (a) { return a.toLowerCase().indexOf(q.toLowerCase()) >= 0; })[0] : null;
          menu.appendChild(h("div", {
            class: "ennu-picker-option" + (used ? " is-used" : "") + (x.create ? " is-create" : ""),
            onmousedown: function (ev) { ev.preventDefault(); pick(idx); },
            onmouseenter: function () { setActive(idx); }
          },
            x.create ? h("span", { class: "ennu-picker-avatar ennu-picker-plus", text: "+" })
              : x.image ? h("img", { class: "ennu-picker-avatar", src: x.image, alt: "", loading: "lazy" })
              : h("span", { class: "ennu-picker-avatar", text: KIND_ICON[kind] }),
            h("div", { class: "ennu-picker-text" },
              x.create ? h("strong", null, T("Create \u201c" + x.name + "\u201d", "\u201e" + x.name + "\u201c neu anlegen"))
                : h("strong", null, highlight(x.name, q), x.disambiguation ? h("small", { text: " (" + x.disambiguation + ")" }) : null),
              alias ? h("small", null, T("also: ", "auch: "), highlight(alias, q)) : null),
            used ? h("small", { class: "ennu-picker-used", text: T("✓ already added", "✓ schon dabei") })
              : x.count ? h("small", { class: "ennu-picker-count", title: T("Scenes + images in Stash", "Szenen + Bilder in Stash"), text: String(x.count) }) : null));
        });
      });
      if (!options.length) menu.appendChild(h("div", { class: "ennu-picker-empty", text: q ? T("nothing found", "nichts gefunden") : T("no suggestions yet", "noch keine Vorschläge") }));
      // first selectable option is active
      var first = options.findIndex(function (x) { return !taken(x); });
      setActive(first < 0 ? 0 : first);
      menu.classList.add("is-open");
    }
    async function refresh() {
      var q = input.value.trim();
      var my = ++seq;
      if (!q) {
        var recent = recentList(kind).slice(0, 8);
        show([{ label: T("Recently used", "Zuletzt verwendet"), items: recent }], "");
        var top = await topEntities(kind);
        if (my !== seq || document.activeElement !== input) return;
        var seen = {};
        recent.forEach(function (x) { seen[x.name.toLowerCase()] = true; });
        show([{ label: T("Recently used", "Zuletzt verwendet"), items: recent },
              { label: T("Often used in Stash", "Häufig in Stash"), items: top.filter(function (x) { return !seen[x.name.toLowerCase()]; }) }], "");
        return;
      }
      if (!options.length || menu.querySelector(".ennu-picker-empty")) {
        clear(menu);
        options = [];
        menu.appendChild(h("div", { class: "ennu-picker-empty", text: T("searching …", "suche …") }));
      }
      menu.classList.add("is-open");
      var list;
      try { list = await searchEntities(kind, q); } catch (e) { list = []; }
      if (my !== seq) return;
      var exact = list.some(function (x) {
        return [x.name].concat(x.aliases || []).some(function (n) { return n.toLowerCase() === q.toLowerCase(); });
      });
      var groups = [{ label: list.length ? "In Stash" : "", items: list }];
      if (opts.allowCreate !== false && !exact) groups.push({ label: "", items: [{ create: true, name: q }] });
      show(groups, q);
    }
    function pick(idx) {
      var x = options[idx];
      if (!x || taken(x)) return;
      input.value = "";
      close();
      var picked = x.create ? { name: x.name } : x;
      if (!x.create) rememberRecent(kind, x);
      opts.onPick(picked);
    }
    input.addEventListener("focus", refresh);
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(refresh, 180); });
    input.addEventListener("blur", function () { setTimeout(close, 120); });
    input.addEventListener("keydown", function (ev) {
      var open = menu.classList.contains("is-open");
      if (ev.key === "ArrowDown") { ev.preventDefault(); if (!open) refresh(); else setActive(Math.min(options.length - 1, active + 1)); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); setActive(Math.max(0, active - 1)); }
      else if (ev.key === "Enter") {
        ev.preventDefault();
        var q = input.value.trim();
        // results of the current text may still be loading: wait for them
        clearTimeout(timer);
        if (q && (!options.length || !open)) { refresh().then(function () { pick(active); }); return; }
        if (options.length) pick(active);
      } else if (ev.key === "Escape") { close(); input.blur(); }
    });
    return wrap;
  }

  function sameEntity(e, x) {
    var n = (x.name || "").toLowerCase();
    return (x.id && e.id === x.id) || e.name.toLowerCase() === n || (e.target || "").toLowerCase() === n;
  }
  function entityFromPick(x) {
    return x.id ? { name: x.name, id: x.id, target: x.name, action: "use", status: "exists", aliases: x.aliases || [] }
      : { name: x.name, action: "create", status: "missing", aliases: [] };
  }

  function STATUS_LABEL() {
    return { exists: T("exists", "vorhanden"), mapped: T("mapped", "gemappt"), missing: T("new", "neu"), ignored: T("ignored", "ignoriert") };
  }

  function markSuggested(e) { e.suggested = true; e.action = "skip"; }
  function isPending(e) { return !!(e && e.suggested && e.action === "skip"); }
  function acceptSuggestion(e) { e.action = e.id ? "use" : "create"; e.remember_ignore = false; }

  function entityRow(kind, e, onRemove) {
    var row = h("div", { class: "ennu-entity-row" });
    if (e.per_album) {
      // multi-album import with different uploaders: one studio per album
      var accepted = !isPending(e);
      row.className = "ennu-entity-row" + (accepted ? "" : " ennu-entity-suggested");
      append(row, [
        h("div", { class: "ennu-entity-main" },
          h("div", { class: "ennu-entity-name" }, h("strong", { text: T("Uploader per album", "Uploader je Album") }),
            h("small", { text: e.users.length + T(" different: ", " verschiedene: ") + e.users.slice(0, 6).join(", ") + (e.users.length > 6 ? " …" : "") })),
          accepted ? null : h("span", { class: "ennu-badge ennu-st-suggested", text: T("Suggestion", "Vorschlag") }),
          h("span", { class: "ennu-entity-target", text: accepted ? T("→ each album gets its uploader as studio", "→ jedes Album bekommt seinen Uploader als Studio")
            : T("→ suggestion - will not be applied", "→ Vorschlag - wird nicht übernommen") })),
        h("div", { class: "ennu-entity-controls" },
          accepted ? h("button", { class: "btn btn-sm btn-secondary", onclick: function () { markSuggested(e); render(); } }, T("discard", "verwerfen"))
            : h("button", { class: "btn btn-sm btn-primary", onclick: function () { e.action = "create"; render(); } }, T("✓ Apply", "✓ Übernehmen")),
          onRemove ? h("button", { class: "ennu-icon-button", title: T("Remove", "Entfernen"), onclick: onRemove }, "×") : null)
      ]);
      return row;
    }
    var target = e.action === "use" ? (e.target || e.name) : e.action === "create" ? e.name + T(" (will be created)", " (wird angelegt)")
      : isPending(e) ? T("suggestion - will not be applied", "Vorschlag - wird nicht übernommen") : T("will be ignored", "wird ignoriert");
    var actions = h("select", { class: "form-control form-control-sm ennu-select",
      onchange: function () { e.action = actions.value; render(); } },
      e.id ? h("option", { value: "use", text: T("Use: ", "Verwenden: ") + (e.target || e.name) }) : null,
      h("option", { value: "create", text: T("Create new", "Neu anlegen") }),
      h("option", { value: "skip", text: T("Ignore", "Ignorieren") }));
    actions.value = e.action;
    var mapper = e.marker ? null : entityPicker(kind, {
      placeholder: T("… map to a Stash entry", "… auf Stash-Eintrag mappen"),
      allowCreate: false,
      onPick: function (x) { e.id = x.id; e.target = x.name; e.action = "use"; e.status = "mapped"; render(); }
    });
    var multi = S.review && S.review.multi && e.sources;
    row.className = "ennu-entity-row ennu-entity-" + e.action + (isPending(e) ? " ennu-entity-suggested" : "");
    append(row, [
      h("div", { class: "ennu-entity-main" },
        h("div", { class: "ennu-entity-name" },
          h("strong", { text: e.name }),
          e.marker ? h("small", { text: T("import marker", "Import-Markierung") }) : null,
          multi ? h("small", { text: T("from " + e.sources.length + " of " + S.review.albums.length + " albums",
          "aus " + e.sources.length + " von " + S.review.albums.length + " Alben") }) : null),
        h("span", { class: "ennu-badge ennu-st-" + e.status, text: STATUS_LABEL()[e.status] || e.status }),
        isPending(e) ? h("span", { class: "ennu-badge ennu-st-suggested", text: T("Suggestion", "Vorschlag") }) : null,
        h("span", { class: "ennu-entity-target", text: "→ " + target })),
      h("div", { class: "ennu-entity-controls" },
        isPending(e) ? h("button", { class: "btn btn-sm btn-primary", title: (e.id ? T("use existing entry: ", "vorhandenen Eintrag verwenden: ") + (e.target || e.name) : T("create new", "neu anlegen")),
          onclick: function () { acceptSuggestion(e); render(); } }, T("✓ Apply", "✓ Übernehmen")) : null,
        isPending(e) ? null : actions,
        mapper,
        e.action === "skip" && !e.marker && !isPending(e) ? h("label", { class: "ennu-small ennu-inline-check" },
          h("input", { type: "checkbox", checked: e.remember_ignore, onchange: function (ev) { e.remember_ignore = ev.target.checked; } }),
          T(" always ignore", " immer ignorieren")) : null,
        onRemove ? h("button", { class: "ennu-icon-button", title: T("Remove", "Entfernen"), onclick: onRemove }, "×") : null)
    ]);
    return row;
  }

  function renderReview(body) {
    var r = S.review;
    var items = selectedItems();
    var images = items.filter(function (i) { return i.kind === "image"; }).length;
    body.appendChild(h("div", { class: "ennu-scene-header" },
      h("div", null,
        h("div", { class: "ennu-eyebrow", text: T("Review import", "Import prüfen") }),
        h("h2", { text: r.multi ? plural(r.albums.length, T("album", "Album"), T("albums", "Alben")) + " - " + plural(r.albums.length, T("gallery", "Galerie"), T("galleries", "Galerien")) : (r.title || T("(untitled)", "(ohne Titel)")) }),
        h("div", { class: "ennu-facts" },
          h("span", { class: "ennu-chip ennu-chip-accent", text: plural(items.length, T("file", "Datei"), T("files", "Dateien")) }),
          h("span", { class: "ennu-chip", text: images + T(" images", " Bilder") }),
          h("span", { class: "ennu-chip", text: (items.length - images) + T(" videos", " Videos") }))),
      h("div", { class: "ennu-scene-actions" },
        h("button", { class: "btn btn-secondary", onclick: function () { S.review = null; render(); } }, T("‹ Back to selection", "‹ Zurück zur Auswahl")))));

    body.appendChild(h("div", { class: "ennu-stepper" }, STEPS().map(function (s, idx) {
      return h("button", { class: "ennu-stepper-item" + (idx === S.step ? " is-active" : "") + (idx < S.step ? " is-done" : ""),
        onclick: function () { S.step = idx; render(); window.scrollTo(0, 0); } },
        h("span", { text: idx < S.step ? "✓" : String(idx + 1) }),
        h("div", null, h("strong", { text: s[1] }), h("small", { text: s[2] })));
    })));

    var section = h("section", { class: "ennu-review-step" });
    body.appendChild(section);
    if (S.step === 0) renderStepDetails(section, r, items);
    else if (S.step === 1) renderStepMapping(section, r);
    else if (S.step === 2) renderStepFiles(section, items);
    else renderStepFinal(section, r, items);

    var last = S.step === STEPS().length - 1;
    body.appendChild(h("div", { class: "ennu-review-footer" },
      h("button", { class: "btn btn-secondary", onclick: function () {
        if (S.step === 0) { S.review = null; } else { S.step -= 1; }
        render(); window.scrollTo(0, 0);
      } }, S.step === 0 ? T("‹ Selection", "‹ Auswahl") : T("‹ Back", "‹ Zurück")),
      h("div", { class: "ennu-review-footer-copy", text: T("Step ", "Schritt ") + (S.step + 1) + T(" of ", " von ") + STEPS().length }),
      last
        ? h("button", { class: "btn btn-primary btn-lg", disabled: S.busy || !items.length, onclick: submitImport },
            T("⇣ Import (", "⇣ Importieren (") + items.length + ")")
        : h("button", { class: "btn btn-primary", onclick: function () { S.step += 1; render(); window.scrollTo(0, 0); } },
            T("Next: ", "Weiter: ") + STEPS()[S.step + 1][1] + " ›")));
  }

  function stepHeading(title, copy) {
    return h("div", { class: "ennu-section-heading" }, h("h3", { text: title }), copy ? h("p", { text: copy }) : null);
  }

  function renderStepDetailsMulti(section, r, items) {
    section.appendChild(stepHeading("Details", T("Every album becomes its own gallery in Stash. Title, date and description come from the album and can be changed here.",
      "Jedes Album wird eine eigene Galerie in Stash. Titel, Datum und Beschreibung kommen vom jeweiligen Album und lassen sich hier ändern.")));
    section.appendChild(h("div", { class: "ennu-field-row" },
      h("label", { class: "ennu-option-card" },
        h("input", { type: "checkbox", checked: r.organized, onchange: function (ev) { r.organized = ev.target.checked; } }),
        h("div", null, h("strong", { text: T("Mark as organized", "Als organisiert markieren") }), h("small", { text: T("sets 'organized' on galleries, images and scenes", "setzt 'organized' auf Galerien, Bilder und Szenen") })))));
    section.appendChild(h("div", { class: "ennu-album-list" }, r.albums.map(function (a) {
      var own = items.filter(function (i) { return i.album_id === a.id; });
      var img = own.filter(function (i) { return i.kind === "image"; }).length;
      return h("div", { class: "ennu-album-row" },
        h("button", { class: "ennu-review-thumb ennu-album-thumb", title: T("View files", "Dateien ansehen"),
          onclick: function () { openSpotlight({ mode: "select", items: own, index: 0, onClose: render }); } },
          own[0] ? h("img", { src: own[0].thumb, loading: "lazy", referrerpolicy: "no-referrer", alt: "" }) : null),
        h("div", { class: "ennu-album-fields" },
          h("input", { class: "form-control", value: a.title, title: T("Title", "Titel"), oninput: function (ev) { a.title = ev.target.value; } }),
          h("div", { class: "ennu-album-meta" },
            h("input", { class: "form-control form-control-sm", type: "date", value: a.date || "", onchange: function (ev) { a.date = ev.target.value || null; } }),
            a.user ? h("span", { class: "ennu-chip", text: "@" + a.user }) : null,
            h("span", { class: "ennu-chip", text: img + T(" images · ", " Bilder · ") + (own.length - img) + T(" videos", " Videos") }),
            h("a", { class: "ennu-ext", href: a.url, target: "_blank", rel: "noreferrer", text: "↗" }))));
    })));
  }

  function renderStepDetails(section, r, items) {
    var p = S.preview;
    if (r.multi) return renderStepDetailsMulti(section, r, items);
    section.appendChild(stepHeading("Details", T("The gallery and scenes in Stash get these details.", "Diese Angaben bekommen Galerie und Szenen in Stash.")));
    var form = h("div", { class: "ennu-form" },
      h("label", { class: "ennu-field" }, h("span", { text: T("Title", "Titel") }),
        h("input", { class: "form-control", value: r.title, oninput: function (ev) { r.title = ev.target.value; } })),
      h("div", { class: "ennu-field-row" },
        h("label", { class: "ennu-field" }, h("span", { text: T("Date", "Datum") }),
          h("input", { class: "form-control", type: "date", value: r.date || "", onchange: function (ev) { r.date = ev.target.value || null; } })),
        h("label", { class: "ennu-option-card" },
          h("input", { type: "checkbox", checked: r.organized, onchange: function (ev) { r.organized = ev.target.checked; } }),
          h("div", null, h("strong", { text: T("Mark as organized", "Als organisiert markieren") }), h("small", { text: T("sets 'organized' on the gallery, images and scenes", "setzt 'organized' auf Galerie, Bilder und Szenen") }))),
        p.type === "model" && !p.watch ? h("label", { class: "ennu-option-card" },
          h("input", { type: "checkbox", checked: r.watch, onchange: function (ev) { r.watch = ev.target.checked; } }),
          h("div", null, h("strong", { text: T("Add to my list", "In meine Liste aufnehmen") }), h("small", { text: T("count new images of this model later", "neue Bilder dieses Models später zählen") }))) : null),
      p.type === "album" ? h("label", { class: "ennu-field" }, h("span", { text: T("Description", "Beschreibung") }),
        h("textarea", { class: "form-control", rows: 3, oninput: function (ev) { r.details = ev.target.value; } }, r.details || "")) : null);
    var thumbs = items.slice(0, 12);
    section.appendChild(h("div", { class: "ennu-two-col" }, form,
      h("div", { class: "ennu-review-thumbs" },
        h("div", { class: "ennu-eyebrow", text: T("Selection (", "Auswahl (") + items.length + ")" }),
        h("div", { class: "ennu-review-thumb-grid" }, thumbs.map(function (i, idx) {
          return h("button", { class: "ennu-review-thumb", onclick: function () { openSpotlight({ mode: "select", items: items, index: idx, onClose: render }); } },
            h("img", { src: i.thumb, loading: "lazy", referrerpolicy: "no-referrer", alt: "" }),
            i.kind === "video" ? h("span", { text: "▶" }) : null);
        })),
        items.length > thumbs.length ? h("small", { text: "+ " + (items.length - thumbs.length) + T(" more", " weitere") }) : null)));
  }

  function addEntityInput(kind, list, placeholder) {
    var single = kind === "performers" ? "performer" : "tag";
    var picker = entityPicker(single, {
      placeholder: placeholder,
      wide: true,
      taken: function (x) { return list.some(function (e) { return sameEntity(e, x); }); },
      onPick: function (x) { list.push(entityFromPick(x)); render(); }
    });
    picker.classList.add("ennu-add");
    return picker;
  }

  function renderStepMapping(section, r) {
    section.appendChild(stepHeading(T("Mapping", "Zuordnung"), T("Every name is matched with Stash: existing, create new, ignore, or map to another entry. Studio and tags from the site are only suggestions and are applied only with “Apply”. Mappings are remembered for later imports.",
      "Jeder Name wird mit Stash abgeglichen: vorhanden, neu anlegen, ignorieren oder auf einen anderen Eintrag mappen. Studio und Tags der Seite sind nur Vorschläge und werden erst mit \u201eÜbernehmen\u201c angewendet. Mappings werden für nächste Importe gemerkt.")));
    var perf = h("div", { class: "ennu-entity-section" },
      h("div", { class: "ennu-entity-section-head" }, h("h4", { text: "👤 Performer (" + r.performers.length + ")" })));
    r.performers.forEach(function (e, idx) {
      perf.appendChild(entityRow("performer", e, function () { r.performers.splice(idx, 1); render(); }));
    });
    if (!r.performers.length) perf.appendChild(h("p", { class: "ennu-small ennu-muted", text: T("No performers yet.", "Noch keine Performer.") }));
    perf.appendChild(addEntityInput("performers", r.performers, T("Add performer - type for suggestions from Stash", "Performer hinzufügen - tippen für Vorschläge aus Stash")));
    section.appendChild(perf);

    var studio = h("div", { class: "ennu-entity-section" },
      h("div", { class: "ennu-entity-section-head" }, h("h4", { text: "🏢 Studio" })));
    if (r.studio) studio.appendChild(entityRow("studio", r.studio, function () { r.studio = null; render(); }));
    else studio.appendChild(h("p", { class: "ennu-small ennu-muted", text: T("No studio.", "Kein Studio.") }));
    if (r.studio && r.studio.suggested && !r.studio.per_album && r.studio.action !== "skip") {
      studio.appendChild(h("button", { class: "btn btn-sm btn-link", onclick: function () { markSuggested(r.studio); render(); } }, T("don't apply after all", "doch nicht übernehmen")));
    }
    var studioPicker = entityPicker("studio", {
      placeholder: r.studio ? T("… pick another studio instead", "… stattdessen ein anderes Studio wählen")
        : T("Pick a studio - type for suggestions from Stash", "Studio wählen - tippen für Vorschläge aus Stash"),
      wide: true,
      taken: function (x) { return !!(r.studio && !r.studio.per_album && sameEntity(r.studio, x)); },
      onPick: function (x) { r.studio = entityFromPick(x); render(); }
    });
    studioPicker.classList.add("ennu-add");
    studio.appendChild(studioPicker);
    section.appendChild(studio);

    var tags = h("div", { class: "ennu-entity-section" },
      h("div", { class: "ennu-entity-section-head" },
        h("h4", { text: "# Tags (" + r.tags.filter(function (t) { return t.action !== "skip"; }).length + T(" of ", " von ") + r.tags.length + T(" applied)", " übernommen)") }),
        h("div", { class: "ennu-toolbar-group" },
          h("button", { class: "btn btn-sm btn-primary", disabled: !r.tags.some(isPending),
            onclick: function () { r.tags.forEach(function (t) { if (isPending(t)) acceptSuggestion(t); }); render(); } }, T("✓ apply all suggestions", "✓ alle Vorschläge übernehmen")),
          h("button", { class: "btn btn-sm btn-secondary", onclick: function () { r.tags.forEach(function (t) { if (t.suggested && !t.marker) markSuggested(t); }); render(); } }, T("discard all suggestions", "alle Vorschläge verwerfen")))));
    r.tags.forEach(function (e, idx) {
      tags.appendChild(entityRow("tag", e, function () { r.tags.splice(idx, 1); render(); }));
    });
    tags.appendChild(addEntityInput("tags", r.tags, T("Add tag - type for suggestions from Stash", "Tag hinzufügen - tippen für Vorschläge aus Stash")));
    section.appendChild(tags);
  }

  function renderStepFiles(section, items) {
    var cols = classifyColumns();
    section.appendChild(stepHeading(T("Assign per file", "Pro Datei zuordnen"),
      T("By default all performers and tags apply to all files. Untick here what is not visible in a picture. The gallery always gets all of them; the studio and the import marker apply to all files.",
        "Standard: alle Performer und Tags gelten für alle Dateien. Hier abwählen, was auf einem Bild nicht zu sehen ist. Die Galerie bekommt immer alle; das Studio und die Import-Markierung gelten für alle Dateien.")));
    if (!cols.length) {
      section.appendChild(emptyState("👤", T("Nothing to assign", "Nichts zuzuordnen"),
        T("There are no performers or tags to apply. You can add some in the 'Mapping' step.",
          "Es gibt keine Performer oder Tags, die angewendet werden. Im Schritt 'Zuordnung' kannst du welche hinzufügen.")));
      return;
    }
    if (!items.length) return;
    section.appendChild(h("div", { class: "ennu-toolbar" },
      h("div", { class: "ennu-selection-count", text: plural(items.length, T("file", "Datei"), T("files", "Dateien")) + " · " + plural(cols.length, T("column", "Spalte"), T("columns", "Spalten")) }),
      h("div", { class: "ennu-toolbar-actions" },
        h("button", { class: "btn btn-primary", onclick: function () {
          openSpotlight({ mode: "classify", items: items, index: S.matrixPage * MATRIX_PAGE, onClose: render });
        } }, T("⛶ Go through in large view", "⛶ Im Großbild durchgehen")))));

    var pages = Math.max(1, Math.ceil(items.length / MATRIX_PAGE));
    if (S.matrixPage >= pages) S.matrixPage = pages - 1;
    var start = S.matrixPage * MATRIX_PAGE;
    var slice = items.slice(start, start + MATRIX_PAGE);

    var headRow = h("tr", null, h("th", { class: "ennu-matrix-image-head", text: T("File", "Datei") }), cols.map(function (c) {
      var n = columnCount(c, items);
      return h("th", { class: "ennu-matrix-col ennu-matrix-" + c.kind },
        h("div", { class: "ennu-matrix-col-head" },
          h("strong", { title: c.name, text: (c.kind === "performers" ? "👤 " : "#") + c.label }),
          h("small", { class: n === items.length ? "" : "is-partial", text: n + " / " + items.length }),
          h("div", { class: "ennu-matrix-bulk" },
            h("button", { class: "btn btn-sm btn-secondary", title: T("on all files", "auf allen Dateien"), onclick: function () { items.forEach(function (i) { setExcluded(i.key, c, false); }); render(); } }, T("All", "Alle")),
            h("button", { class: "btn btn-sm btn-secondary", title: T("on no file", "auf keiner Datei"), onclick: function () { items.forEach(function (i) { setExcluded(i.key, c, true); }); render(); } }, T("None", "Keine")))));
    }));
    var rows = slice.map(function (i, k) {
      var idx = start + k;
      return h("tr", { class: "ennu-matrix-row" },
        h("th", { class: "ennu-matrix-image", scope: "row" },
          h("button", { class: "ennu-matrix-preview", title: T("View large and assign", "Groß ansehen und zuordnen"),
            onclick: function () { openSpotlight({ mode: "classify", items: items, index: idx, onClose: render }); } },
            h("img", { src: i.thumb, loading: "lazy", referrerpolicy: "no-referrer", alt: "" }),
            h("span", null, kindIcon(i) + " #" + i.num,
              i.album_title ? h("small", { class: "ennu-matrix-album", title: i.album_title, text: i.album_title }) : null),
            h("b", { "aria-hidden": "true", text: "⛶" }))),
        cols.map(function (c) {
          var box = h("input", { type: "checkbox", checked: !isExcluded(i.key, c), onchange: function (ev) {
            setExcluded(i.key, c, !ev.target.checked);
            var th = headCountEls[cols.indexOf(c)];
            if (th) { var n = columnCount(c, items); th.textContent = n + " / " + items.length; th.className = n === items.length ? "" : "is-partial"; }
          } });
          return h("td", { class: "ennu-matrix-cell" }, h("label", { class: "ennu-matrix-check" }, box, h("span", { "aria-hidden": "true", text: "✓" })));
        }));
    });
    var table = h("table", { class: "ennu-matrix" }, h("thead", null, headRow), h("tbody", null, rows));
    var headCountEls = Array.prototype.slice.call(headRow.querySelectorAll(".ennu-matrix-col-head small"));
    section.appendChild(h("div", { class: "ennu-matrix-wrap" }, table));
    if (pages > 1) {
      section.appendChild(h("div", { class: "ennu-pagination" },
        h("button", { class: "btn btn-secondary", disabled: S.matrixPage === 0, onclick: function () { S.matrixPage -= 1; render(); } }, T("‹ Back", "‹ Zurück")),
        h("div", { class: "ennu-page-status", text: T("Files ", "Dateien ") + (start + 1) + "-" + (start + slice.length) + T(" of ", " von ") + items.length }),
        h("button", { class: "btn btn-secondary", disabled: S.matrixPage >= pages - 1, onclick: function () { S.matrixPage += 1; render(); } }, T("Next ›", "Weiter ›"))));
    }
  }

  function renderStepFinal(section, r, items) {
    var cols = classifyColumns();
    var images = items.filter(function (i) { return i.kind === "image"; }).length;
    var target = S.env ? (S.env.imagePath || "?") + (images < items.length && S.env.videoPath !== S.env.imagePath ? T(" · videos: ", " · Videos: ") + S.env.videoPath : "") : "";
    section.appendChild(stepHeading(T("Review & import", "Prüfen & importieren"),
      T("After the click a Stash task downloads the files in full quality; scan and metadata follow automatically.",
        "Nach dem Klick lädt ein Stash-Task die Dateien in voller Qualität, danach folgen Scan und Metadaten automatisch.")));
    function card(label, value, extra) {
      return h("div", { class: "ennu-summary-card" }, h("div", { class: "ennu-eyebrow", text: label }), h("div", { class: "ennu-summary-value", text: value }), extra || null);
    }
    var skipped = r.tags.filter(function (t) { return t.action === "skip"; }).length +
      r.performers.filter(function (t) { return t.action === "skip"; }).length;
    section.appendChild(h("div", { class: "ennu-summary-grid" },
      r.multi ? card(T("Galleries", "Galerien"), plural(r.albums.length, T("album", "Album"), T("albums", "Alben")), h("small", { text: r.albums.map(function (a) { return a.title; }).join(" · ").slice(0, 160) }))
        : card(T("Title", "Titel"), r.title || T("(untitled)", "(ohne Titel)"), r.date ? h("small", { text: r.date }) : null),
      card(T("Files", "Dateien"), plural(items.length, T("file", "Datei"), T("files", "Dateien")), h("small", { text: images + T(" images · ", " Bilder · ") + (items.length - images) + T(" videos", " Videos") })),
      card("Studio", !r.studio || r.studio.action === "skip" ? "-" : r.studio.per_album ? T("Uploader per album (", "Uploader je Album (") + r.studio.users.length + ")"
        : r.studio.action === "use" ? r.studio.target || r.studio.name : r.studio.name + T(" (new)", " (neu)")),
      card(T("Target", "Ziel"), target || "-", r.organized ? h("small", { text: T("will be marked as organized", "wird als organisiert markiert") }) : null)));
    var list = h("div", { class: "ennu-final-list" });
    if (!cols.length) list.appendChild(h("p", { class: "ennu-small ennu-muted", text: T("No performers or tags.", "Keine Performer oder Tags.") }));
    cols.forEach(function (c) {
      var n = columnCount(c, items);
      var pct = items.length ? Math.round(n / items.length * 100) : 0;
      var entry = (c.kind === "performers" ? r.performers : r.tags).filter(function (e) { return e.name === c.name; })[0] || {};
      list.appendChild(h("div", { class: "ennu-final-row" },
        h("span", { class: "ennu-final-name", text: (c.kind === "performers" ? "👤 " : "#") + c.label }),
        h("span", { class: "ennu-badge ennu-st-" + (entry.action === "create" ? "missing" : "exists"), text: entry.action === "create" ? T("new", "neu") : T("exists", "vorhanden") }),
        h("div", { class: "ennu-final-meter" }, h("div", { style: "width:" + pct + "%" })),
        h("span", { class: "ennu-final-count" + (n < items.length ? " is-partial" : ""), text: n + " / " + items.length + T(" files", " Dateien") })));
    });
    section.appendChild(h("div", { class: "ennu-entity-section" },
      h("div", { class: "ennu-entity-section-head" }, h("h4", { text: T("Performers & tags per file", "Performer & Tags pro Datei") }),
        h("button", { class: "btn btn-sm btn-secondary", onclick: function () { S.step = 2; render(); } }, T("edit", "bearbeiten"))),
      list,
      skipped ? h("p", { class: "ennu-small ennu-muted", text: T(plural(skipped, "entry", "entries") + " will be ignored.", plural(skipped, "Eintrag wird", "Einträge werden") + " ignoriert.") }) : null));
  }

  function rememberUsed(r) {
    r.performers.forEach(function (e) { if (e.action !== "skip") rememberRecent("performer", { id: e.id, name: e.target || e.name }); });
    r.tags.forEach(function (e) { if (e.action !== "skip" && !e.marker) rememberRecent("tag", { id: e.id, name: e.target || e.name }); });
    if (r.studio && !r.studio.per_album && r.studio.action !== "skip") rememberRecent("studio", { id: r.studio.id, name: r.studio.target || r.studio.name });
  }

  // One entry per album: only the performers/tags that apply to at least one of its files
  // (so album A's tags do not end up on album B's gallery) and only its own exclusions.
  function multiPayload(r) {
    var allEx = excludePayload();
    return r.albums.map(function (a) {
      var keys = selectedItems().filter(function (i) { return i.album_id === a.id; }).map(function (i) { return i.key; });
      function applies(kind, e) {
        if (e.action === "skip" || e.marker) return true;
        return keys.some(function (k) { return !isExcluded(k, { kind: kind, name: e.name }); });
      }
      var ex = {};
      keys.forEach(function (k) { if (allEx[k]) ex[k] = allEx[k]; });
      return {
        key: a.id, selected: keys, organized: r.organized, exclude: ex,
        reviewed: { title: a.title, date: a.date, details: a.details, urls: [a.url],
          performers: r.performers.filter(function (e) { return applies("performers", e); }),
          studio: r.studio, tags: r.tags.filter(function (e) { return applies("tags", e); }) }
      };
    }).filter(function (x) { return x.selected.length; });
  }

  function submitImport() {
    var p = S.preview;
    var r = S.review;
    guarded(async function () {
      var res;
      if (r.multi) {
        res = await op({ mode: "enqueue_many", site: "erome", albums: multiPayload(r) });
      } else {
        var key = p.type === "model" ? p.model.slug : p.album.id;
        var selected = Object.keys(S.selected);
        var all = selected.length === p.items.length;
        var reviewed = { title: r.title, date: r.date, details: r.details, urls: r.urls,
          performers: r.performers, studio: r.studio, tags: r.tags };
        res = await op({ mode: "enqueue", site: p.site, key: key, selected: all ? null : selected,
          reviewed: reviewed, organized: r.organized, watch: !!r.watch, exclude: excludePayload() });
      }
      rememberUsed(r);
      S.review = null;
      S.preview = null;
      S.selected = {};
      S.exclude = {};
      if (r.multi) { S.albumSel = {}; S.albumOrder = []; }
      S.tab = "queue";
      S.message = { kind: (res.errors && res.errors.length) ? "warn" : "ok",
        text: res.files + T(" file(s)", " Datei(en)") + (res.entry_ids ? T(" from ", " aus ") + plural(res.entry_ids.length, T("album", "Album"), T("albums", "Alben")) : "") +
          T(" queued. The download runs as a Stash task (job ", " eingereiht. Download läuft als Stash-Task (Job ") + res.job_id +
          T("), then scan and metadata.", "), danach Scan und Metadaten.") +
          (res.errors && res.errors.length ? T(" Not queued: ", " Nicht eingereiht: ") + res.errors.join("; ") : "") };
      loadQueue();
      window.scrollTo(0, 0);
    });
  }

  // -------------------------------------------------------------- queue
  function STATUS_TEXT() {
    return { pending: T("waiting", "wartet"), downloading: T("downloading", "lädt"), downloaded: T("scan & metadata", "Scan & Metadaten"),
             done: T("done", "fertig"), failed: T("failed", "Fehler") };
  }
  function QSTEPS() { return [T("Waiting", "Wartet"), "Download", T("Scan & metadata", "Scan & Metadaten"), T("Done", "Fertig")]; }
  var QSTEP_INDEX = { pending: 0, downloading: 1, downloaded: 2, done: 3 };

  function isActive(list) {
    return (list || []).some(function (q) { return q.status !== "done" && q.status !== "failed"; });
  }

  async function loadQueue() {
    var wasActive = isActive(S.queue);
    try { S.queue = await op({ mode: "queue_list" }); } catch (e) { S.message = { kind: "error", text: e.message }; }
    var active = isActive(S.queue);
    if (wasActive && !active) {
      // an import just finished: refresh the "files imported" counter in the header
      try { S.env = await op({ mode: "env" }); } catch (e) { /* header only */ }
    }
    if (!root || S.tab !== "queue") return;
    render();
    clearTimeout(S.queueTimer);
    if (active && S.tab === "queue" && root && document.body.contains(root)) {
      S.queueTimer = setTimeout(loadQueue, 2500);
    }
  }

  function progressCard(e) {
    var p = e.progress || null;
    var stepIdx = QSTEP_INDEX[e.status];
    var frac = 0, line = "", sub = "", indeterminate = false;
    var now = Date.now() / 1000;
    if (e.status === "pending") {
      indeterminate = true;
      line = T("Waiting for the Stash task …", "Wartet auf den Stash-Task …");
      sub = T("Stash runs tasks one after another; if a scan or another task is running, the download starts after it.",
        "Stash führt Tasks nacheinander aus; läuft gerade ein Scan oder ein anderer Task, startet der Download danach.");
    } else if (e.status === "downloading") {
      if (p) {
        var filePart = p.size ? Math.min(p.bytes / p.size, 1) : 0;
        frac = (p.file + filePart) / Math.max(p.files, 1);
        line = T("File ", "Datei ") + (p.file + 1) + T(" of ", " von ") + p.files + (p.name ? " · " + p.name : "");
        var bits = [];
        if (p.size) bits.push(fmtBytes(p.bytes) + T(" of ", " von ") + fmtBytes(p.size));
        else if (p.bytes) bits.push(fmtBytes(p.bytes));
        if (p.speed) bits.push(fmtBytes(p.speed) + "/s");
        if (p.size && p.speed > 0) bits.push(T("~" + fmtDuration((p.size - p.bytes) / p.speed) + " left", "noch ~" + fmtDuration((p.size - p.bytes) / p.speed)) +
          (p.files > 1 ? T(" for this file", " für diese Datei") : ""));
        if (p.started) bits.push(T("running for ", "läuft seit ") + fmtDuration(now - p.started));
        if (p.errors) bits.push(plural(p.errors, T("error", "Fehler"), T("errors", "Fehler")));
        sub = bits.join(" · ");
        if (p.updated && now - p.updated > 30) sub += T(" · no update for ", " · keine Rückmeldung seit ") + fmtDuration(now - p.updated);
      } else {
        indeterminate = true;
        line = T("Download starting …", "Download startet …");
      }
    } else if (e.status === "downloaded") {
      frac = 1; indeterminate = true;
      line = T("Download done - Stash is scanning the files, then the metadata is set.",
        "Download fertig - Stash scannt die Dateien, danach werden Metadaten gesetzt.");
      sub = e.message || "";
    }
    return h("div", { class: "ennu-progress-card" },
      h("div", { class: "ennu-progress-head" },
        h("div", null,
          h("div", { class: "ennu-eyebrow", text: (e.site === "nudostar" ? "NudoStar" : "erome") + " · Import #" + e.id }),
          h("h3", null, h("a", { href: e.source_url.split("#")[0], target: "_blank", rel: "noreferrer", text: e.title || e.source_url })),
          h("small", { text: (e.lazy ? "?" : plural(e.files, T("file", "Datei"), T("files", "Dateien"))) + (e.excluded ? " · " + e.excluded + T(" with their own assignment", " mit eigener Zuordnung") : "") })),
        h("button", { class: "ennu-icon-button", title: T("Remove from the queue", "Aus der Warteschlange entfernen"), onclick: function () {
          if (!confirm(T("Remove this entry? Files already downloaded stay where they are.", "Eintrag entfernen? Bereits geladene Dateien bleiben liegen."))) return;
          guarded(async function () { await op({ mode: "queue_delete", id: e.id }); await loadQueue(); });
        } }, "×")),
      h("div", { class: "ennu-steps" }, QSTEPS().map(function (s, idx) {
        return h("div", { class: "ennu-step" + (idx < stepIdx ? " is-done" : idx === stepIdx ? " is-current" : "") },
          h("span", { class: "ennu-step-dot", text: idx < stepIdx ? "✓" : String(idx + 1) }), s);
      })),
      h("div", { class: "ennu-meter" + (indeterminate ? " is-indeterminate" : "") },
        h("div", { class: "ennu-meter-fill", style: "width:" + Math.round(frac * 100) + "%" })),
      h("div", { class: "ennu-progress-text" },
        h("strong", { text: line }),
        indeterminate && e.status !== "downloaded" ? null : h("span", { class: "ennu-progress-pct", text: Math.round(frac * 100) + "%" })),
      sub ? h("small", { class: "ennu-progress-sub", text: sub }) : null);
  }

  function renderQueue(body) {
    var q = S.queue || [];
    var active = q.filter(function (e) { return e.status !== "done" && e.status !== "failed"; });
    var rest = q.filter(function (e) { return e.status === "done" || e.status === "failed"; });
    var failed = rest.filter(function (e) { return e.status === "failed"; }).length;
    body.appendChild(h("div", { class: "ennu-toolbar" },
      h("div", { class: "ennu-selection-count" }, h("span", { class: "ennu-selection-dot" + (active.length ? " is-live" : "") }),
        active.length ? plural(active.length, T("active import", "aktiver Import"), T("active imports", "aktive Importe")) : T("No active imports", "Keine aktiven Importe")),
      h("div", { class: "ennu-toolbar-actions" },
        h("button", { class: "btn btn-secondary btn-sm", onclick: loadQueue }, T("↻ Refresh", "↻ Aktualisieren")),
        h("button", { class: "btn btn-secondary btn-sm", title: T("Start the waiting entries now as a Stash task", "Wartende Einträge jetzt als Stash-Task starten"), onclick: function () {
          guarded(async function () { var r = await op({ mode: "start_queue" }); S.message = { kind: "ok", text: T("Queue started (job ", "Warteschlange gestartet (Job ") + r.job_id + ")" }; await loadQueue(); });
        } }, T("▶ Start waiting", "▶ Wartende starten")),
        failed ? h("button", { class: "btn btn-secondary btn-sm", onclick: function () {
          guarded(async function () { await op({ mode: "queue_retry" }); await loadQueue(); });
        } }, T("↻ Retry failed (", "↻ Fehlgeschlagene wiederholen (") + failed + ")") : null,
        rest.length ? h("button", { class: "btn btn-secondary btn-sm", onclick: function () {
          guarded(async function () { await op({ mode: "queue_delete", statuses: ["done"] }); await loadQueue(); });
        } }, T("Remove finished", "Fertige entfernen")) : null)));
    if (!q.length) {
      body.appendChild(emptyState("⇣", T("Queue is empty", "Warteschlange ist leer"),
        T("Imports show up here with live progress as soon as you import something in the 'Browse & import' tab.",
          "Importe erscheinen hier mit Live-Fortschritt, sobald du im Tab 'Durchsuchen & Importieren' etwas importierst."),
        h("button", { class: "btn btn-primary", onclick: function () { switchTab("browse"); } }, T("Go to import", "Zum Import"))));
      return;
    }
    if (active.length) body.appendChild(h("div", { class: "ennu-progress-list" }, active.map(progressCard)));
    if (rest.length) {
      body.appendChild(h("h3", { class: "ennu-subheading", text: T("History", "Verlauf") }));
      body.appendChild(h("div", { class: "ennu-history" }, rest.map(function (e) {
        return h("div", { class: "ennu-history-row ennu-history-" + e.status },
          h("span", { class: "ennu-badge ennu-q-" + e.status, text: STATUS_TEXT()[e.status] || e.status }),
          h("div", { class: "ennu-history-main" },
            h("a", { href: e.source_url.split("#")[0], target: "_blank", rel: "noreferrer", text: e.title || e.source_url }),
            h("small", { text: (e.site === "nudostar" ? "NudoStar" : "erome") + " · " + (e.lazy ? "?" : plural(e.files, T("file", "Datei"), T("files", "Dateien"))) + (e.message ? " · " + e.message : "") })),
          h("small", { class: "ennu-history-time", text: fmtTime(e.updated_at) }),
          h("div", { class: "ennu-history-actions" },
            e.status === "failed" ? h("button", { class: "ennu-icon-button", title: T("Retry", "Wiederholen"), onclick: function () {
              guarded(async function () { await op({ mode: "queue_retry", id: e.id }); await loadQueue(); });
            } }, "↻") : null,
            h("button", { class: "ennu-icon-button", title: T("Remove", "Entfernen"), onclick: function () {
              guarded(async function () { await op({ mode: "queue_delete", id: e.id }); await loadQueue(); });
            } }, "×")));
      })));
    }
  }

  // -------------------------------------------------------------- watch
  async function loadWatch() {
    try { S.watch = await op({ mode: "watch_list" }); } catch (e) { S.message = { kind: "error", text: e.message }; }
    render();
  }

  var SITE_LABEL = { "nudostar": "NudoStar", "erome": "erome User", "erome-album": "erome Album" };

  function entryUrl(e) {
    if (e.site === "nudostar") return "https://nudostar.tv/models/" + e.key + "/";
    if (e.site === "erome-album") return "https://www.erome.com/a/" + e.key;
    return "https://www.erome.com/" + e.key;
  }

  function renderWatch(body) {
    var all = S.watch || [];
    var withNew = all.filter(function (e) { return e.new_count > 0; }).length;
    var site = h("select", { class: "form-control ennu-select" },
      h("option", { value: "nudostar", text: "NudoStar Model" }), h("option", { value: "erome", text: "erome User / Album" }));
    var key = h("input", { class: "form-control", placeholder: T("Name, slug or URL", "Name, Slug oder URL") });
    var folder = h("input", { class: "form-control", placeholder: T("Subfolder (optional)", "Unterordner (optional)") });
    body.appendChild(h("div", { class: "ennu-panel" },
      h("div", { class: "ennu-panel-head" },
        h("div", null, h("div", { class: "ennu-eyebrow", text: T("My list", "Meine Liste") }),
          h("h3", { text: all.length + T(" entries", " Einträge") + (withNew ? " · " + withNew + T(" with new content", " mit neuen Inhalten") : "") }),
          h("small", { text: T("Click a name → open the preview, select, review metadata, import. Nothing is downloaded automatically here.",
            "Name anklicken → Vorschau öffnen, auswählen, Metadaten prüfen, importieren. Hier wird nichts automatisch heruntergeladen.") })),
        h("div", { class: "ennu-toolbar-actions" },
          h("button", { class: "btn btn-secondary", title: T("Counts the images/albums of every entry and how many of them are already imported. Downloads nothing.",
                   "Zählt pro Eintrag Bilder/Alben und wie viele davon schon importiert sind. Lädt nichts herunter."),
            onclick: function () {
              guarded(async function () { var r = await op({ mode: "watch_run" }); S.message = { kind: "ok", text: T("Counting runs as a Stash task (job ", "Zählen läuft als Stash-Task (Job ") + r.job_id +
                T("). Then click 'Refresh'.", "). Danach 'Aktualisieren' klicken.") }; });
            } }, T("Σ Update counts", "Σ Zahlen aktualisieren")),
          h("button", { class: "btn btn-secondary", onclick: loadWatch }, T("↻ Refresh", "↻ Aktualisieren")))),
      h("div", { class: "ennu-form-row" }, site, key, folder,
        h("button", { class: "btn btn-primary", onclick: function () {
          if (!key.value.trim()) return;
          guarded(async function () {
            await op({ mode: "watch_add", site: site.value, key: key.value.trim(), folder: folder.value.trim() || null });
            key.value = ""; folder.value = ""; await loadWatch();
          });
        } }, T("+ Add", "+ Hinzufügen")))));

    if (!all.length) {
      body.appendChild(emptyState("★", T("List is empty", "Liste ist leer"),
        T("Tip: tab 'Migration & settings' → upload an old accounts_v2.db or Firefox bookmarks.",
          "Tipp: Tab 'Migration & Einstellungen' → alte accounts_v2.db oder Firefox-Lesezeichen hochladen.")));
      return;
    }
    var filterText = (S.watchFilter || "").toLowerCase();
    var siteFilter = S.watchSite || "";
    var w = all.filter(function (e) {
      if (siteFilter && e.site !== siteFilter) return false;
      if (S.watchOnlyNew && !(e.new_count > 0)) return false;
      return !filterText || (e.key + " " + (e.label || "") + " " + (e.folder || "")).toLowerCase().indexOf(filterText) >= 0;
    });
    if (S.watchSort === "new") w.sort(function (a, b) { return (b.new_count || 0) - (a.new_count || 0); });
    else if (S.watchSort === "checked") w.sort(function (a, b) { return (b.last_checked || 0) - (a.last_checked || 0); });
    var filter = h("input", { class: "ennu-search-input", placeholder: T("Search the list … (Enter)", "In der Liste suchen … (Enter)"), value: S.watchFilter || "",
      onkeydown: function (ev) { if (ev.key === "Enter") { S.watchFilter = filter.value; render(); } } });
    var siteSel = h("select", { class: "form-control ennu-select", onchange: function () { S.watchSite = siteSel.value; render(); } },
      h("option", { value: "", text: T("all sites", "alle Seiten") }), Object.keys(SITE_LABEL).map(function (k) { return h("option", { value: k, text: SITE_LABEL[k] }); }));
    siteSel.value = siteFilter;
    var sortSel = h("select", { class: "form-control ennu-select", onchange: function () { S.watchSort = sortSel.value; render(); } },
      h("option", { value: "", text: T("Sort: name", "Sortierung: Name") }), h("option", { value: "new", text: T("Sort: most new", "Sortierung: meiste neue") }),
      h("option", { value: "checked", text: T("Sort: last counted", "Sortierung: zuletzt gezählt") }));
    sortSel.value = S.watchSort || "";
    body.appendChild(h("div", { class: "ennu-toolbar" },
      h("div", { class: "ennu-search-shell ennu-search-shell-sm" }, h("span", { class: "ennu-search-icon", text: "⌕" }), filter),
      siteSel, sortSel,
      h("label", { class: "ennu-filter" + (S.watchOnlyNew ? " is-active" : "") },
        h("input", { type: "checkbox", checked: !!S.watchOnlyNew, onchange: function (ev) { S.watchOnlyNew = ev.target.checked; render(); } }), T(" only with new", " nur mit neuen")),
      h("span", { class: "ennu-small ennu-muted", text: (w.length !== all.length ? w.length + T(" matching", " passend") : "") + (w.length > 300 ? T(" (showing 300)", " (300 angezeigt)") : "") })));
    w = w.slice(0, 300);
    body.appendChild(h("div", { class: "ennu-table-card" }, h("table", { class: "table table-sm ennu-table" },
      h("thead", null, h("tr", null, [T("Active", "Aktiv"), T("Type", "Art"), "Name", T("Folder", "Ordner"), T("Imported", "Importiert"), T("New", "Neu"), T("Counted", "Gezählt"), ""].map(function (t) { return h("th", { text: t }); }))),
      h("tbody", null, w.map(function (e) {
        var url = entryUrl(e);
        var counted = e.total_count !== null && e.total_count !== undefined;
        return h("tr", { class: e.enabled ? "" : "ennu-disabled" },
          h("td", null, h("input", { type: "checkbox", checked: !!e.enabled, onchange: function (ev) {
            op({ mode: "watch_set", site: e.site, key: e.key, enabled: ev.target.checked }).then(loadWatch);
          } })),
          h("td", null, h("span", { class: "ennu-chip", text: SITE_LABEL[e.site] || e.site })),
          h("td", null, h("a", { href: "#", class: "ennu-strong-link", onclick: function (ev) { ev.preventDefault(); S.tab = "browse"; openInput(url); }, text: e.label || e.key }),
            " ", h("a", { class: "ennu-ext", href: url, target: "_blank", rel: "noreferrer", text: "↗" }),
            e.site === "nudostar" && e.last_num ? h("div", { class: "ennu-small ennu-muted", text: T("old scraper: up to #", "alter Scraper: bis #") + e.last_num }) : null),
          h("td", { class: "ennu-small", text: e.site === "nudostar" ? e.folder : "" }),
          h("td", { text: counted ? e.imported_count + " / " + e.total_count : "-" }),
          h("td", null, /^(Error|Fehler):/.test(e.last_result || "")
            ? h("span", { class: "ennu-badge ennu-q-failed", title: e.last_result, text: T("Error", "Fehler") })
            : counted ? h("span", { class: "ennu-badge " + (e.new_count ? "ennu-st-missing" : "ennu-ok"), text: String(e.new_count) }) : "?"),
          h("td", { class: "ennu-small", title: e.last_result || "", text: fmtTime(e.last_checked) }),
          h("td", { class: "ennu-nowrap" },
            h("button", { class: "ennu-icon-button", title: T("count now (downloads nothing)", "jetzt zählen (lädt nichts herunter)"), onclick: function () {
              guarded(async function () { var r = await op({ mode: "watch_check_now", only: [{ site: e.site, key: e.key }] }); await loadWatch(); S.message = { kind: "ok", text: (e.label || e.key) + ": " + ((r.results[0] || {}).result || "") }; });
            } }, "↻"),
            h("button", { class: "ennu-icon-button", title: T("remove", "entfernen"), onclick: function () {
              if (!confirm(T("Remove " + (e.label || e.key) + " from the list?", (e.label || e.key) + " aus der Liste entfernen?"))) return;
              guarded(async function () { await op({ mode: "watch_remove", site: e.site, key: e.key }); await loadWatch(); });
            } }, "×")));
      })))));
  }

  // ------------------------------------------------------------ migrate
  async function loadMappings() {
    try {
      S.env = await op({ mode: "env" });
      S.mappings = await op({ mode: "mappings_list" });
    } catch (e) { S.message = { kind: "error", text: e.message }; }
    render();
  }

  function renderMigrate(body) {
    var file = h("input", { type: "file", class: "form-control-file", accept: ".db,.sqlite,.html,.htm,.json,.txt" });
    var panel = h("div", { class: "ennu-panel" },
      h("div", { class: "ennu-panel-head" }, h("div", null,
        h("div", { class: "ennu-eyebrow", text: "Migration" }),
        h("h3", { text: T("Import old data", "Alte Daten übernehmen") }),
        h("small", { html: T(
          "Supported: <b>accounts_v2.db</b> / accounts.db (old NudoStar scraper), Firefox bookmark export " +
          "(<i>Manage bookmarks → Import and Backup → Export bookmarks to HTML</i> or <i>Backup…</i> as .json), " +
          "Firefox <b>places.sqlite</b> (copy it while Firefox is closed) or a text file with URLs.",
          "Unterstützt: <b>accounts_v2.db</b> / accounts.db (alter NudoStar-Scraper), Firefox-Lesezeichen-Export " +
          "(<i>Lesezeichen verwalten → Importieren und Sichern → Lesezeichen nach HTML exportieren</i> oder <i>Sichern…</i> als .json), " +
          "Firefox <b>places.sqlite</b> (bei geschlossenem Firefox kopieren) oder eine Textdatei mit URLs.") }))),
      h("div", { class: "ennu-form-row" }, file,
        h("button", { class: "btn btn-primary", onclick: function () {
          var f = file.files && file.files[0];
          if (!f) return;
          if (f.size > 40 * 1024 * 1024) { setMessage("error", T("File too large (>40 MB). Please use the bookmark export instead of places.sqlite.",
            "Datei zu groß (>40 MB). Bitte den Lesezeichen-Export statt places.sqlite verwenden.")); return; }
          var reader = new FileReader();
          reader.onload = function () {
            var b64 = String(reader.result).split(",")[1] || "";
            guarded(async function () { S.migration = await op({ mode: "migrate_analyze", filename: f.name, data: b64 }); });
          };
          reader.readAsDataURL(f);
        } }, T("Analyze", "Analysieren"))));
    body.appendChild(panel);

    var m = S.migration;
    if (m) {
      var opts = { onlyNew: false, watchModels: true, watchUsers: true, albums: true };
      var cb = function (k, label) {
        return h("label", { class: "ennu-option-card" },
          h("input", { type: "checkbox", checked: opts[k], onchange: function (ev) { opts[k] = ev.target.checked; } }), h("div", null, h("strong", { text: label })));
      };
      var fromDb = m.nudostar.filter(function (n) { return n.source === "accounts-db"; }).length;
      panel.appendChild(h("div", { class: "ennu-migration" },
        h("div", { class: "ennu-facts" },
          h("span", { class: "ennu-chip", text: T("Detected: ", "Erkannt: ") + m.kind }),
          h("span", { class: "ennu-chip ennu-chip-accent", text: m.nudostar.length + T(" NudoStar models (", " NudoStar-Models (") + fromDb + T(" from DB)", " aus DB)") }),
          h("span", { class: "ennu-chip", text: m.erome_users.length + T(" erome users", " erome-User") }),
          h("span", { class: "ennu-chip", text: m.erome_albums.length + T(" erome albums", " erome-Alben") })),
        h("details", null, h("summary", { text: T("Show list", "Liste anzeigen") }),
          h("div", { class: "ennu-small ennu-list" },
            m.nudostar.length > 500 ? h("div", { text: T("(showing only the first 500 NudoStar entries)", "(nur die ersten 500 NudoStar-Einträge angezeigt)") }) : null,
            m.nudostar.slice(0, 500).map(function (n) { return h("div", { text: "nudostar: " + n.slug + (n.folder !== n.slug ? " → " + n.folder : "") + (n.num ? T(" (up to #", " (bis #") + n.num + ")" : "") }); }),
            m.erome_users.map(function (u) { return h("div", { text: "erome user: " + u }); }),
            m.erome_albums.map(function (a) { return h("div", { text: "erome album: " + a }); }))),
        h("p", { class: "ennu-small ennu-muted", text: T("It is only added to your list - nothing is downloaded. NudoStar: every image not yet imported into Stash counts as new (i.e. from #1); the old scraper's position is only stored as information.",
          "Es wird nur in deine Liste übernommen - heruntergeladen wird nichts. NudoStar: alle Bilder, die noch nicht in Stash importiert sind, gelten als neu (also ab #1); der Stand des alten Scrapers wird nur als Info gespeichert.") }),
        h("div", { class: "ennu-option-grid" },
          cb("watchModels", T("NudoStar models to my list", "NudoStar-Models in meine Liste")),
          cb("watchUsers", T("erome users to my list", "erome-User in meine Liste")),
          cb("albums", T("erome albums to my list", "erome-Alben in meine Liste")),
          cb("onlyNew", T("erome users: mark existing albums as known (only future ones count as new)",
            "erome-User: vorhandene Alben als bekannt markieren (nur künftige zählen als neu)"))),
        h("button", { class: "btn btn-primary", onclick: function () {
          guarded(async function () {
            var st = await op({ mode: "migrate_apply", options: opts });
            S.migration = null;
            S.message = { kind: "ok", text: T("Added: ", "Übernommen: ") + st.nudostar_added + T(" new models, ", " Models neu, ") + st.nudostar_updated + T(" updated, ", " aktualisiert, ") +
              st.erome_users_added + T(" erome users, ", " erome-User, ") + st.erome_albums_added + T(" erome albums, ", " erome-Alben, ") + st.skipped +
              T(" already there. Continue in the 'My list' tab.", " schon vorhanden. Weiter im Tab 'Meine Liste'.") };
          });
        } }, T("Apply", "Übernehmen"))));
    }

    var env = S.env;
    if (env) {
      body.appendChild(h("div", { class: "ennu-panel" },
        h("div", { class: "ennu-panel-head" }, h("div", null, h("div", { class: "ennu-eyebrow", text: "Status" }), h("h3", { text: T("Settings & data", "Einstellungen & Daten") }),
          h("small", { text: T("Change them under Settings → Plugins → Erome & NudoStar Importer.", "Ändern unter Einstellungen → Plugins → Erome & NudoStar Importer.") }))),
        h("div", { class: "ennu-kv-grid" },
          [["Version", env.version], [T("Image folder", "Bilder-Ordner"), env.imagePath || T("(not set)", "(nicht gesetzt)")], [T("Video folder", "Video-Ordner"), env.videoPath || T("(not set)", "(nicht gesetzt)")],
           [T("erome uploader as", "erome-Uploader als"), env.uploaderAs], [T("Import marker tag", "Import-Markierungs-Tag"), env.markerTag || T("(none)", "(keiner)")],
           [T("Auto-create unknown tags (bulk download task only)", "Unbekannte Tags automatisch anlegen (nur Massen-Download-Task)"), env.autoCreateTags ? T("yes", "ja") : T("no", "nein")],
           [T("Skip erome videos", "erome-Videos überspringen"), env.skipVideos ? T("yes", "ja") : T("no", "nein")],
           [T("Data folder", "Daten-Ordner"), env.dataDir], [T("Imported files", "Importierte Dateien"), env.history], [T("My list", "Meine Liste"), env.watchlist],
           [T("Queue", "Warteschlange"), Object.keys(env.queue || {}).map(function (k) { return (STATUS_TEXT()[k] || k) + ": " + env.queue[k]; }).join(", ") || T("empty", "leer")]].map(function (kv) {
            return h("div", { class: "ennu-kv" }, h("small", { text: kv[0] }), h("strong", { text: String(kv[1]) }));
          }))));
    }
    var maps = S.mappings || [];
    body.appendChild(h("div", { class: "ennu-panel" },
      h("div", { class: "ennu-panel-head" }, h("div", null, h("div", { class: "ennu-eyebrow", text: "Mappings" }), h("h3", { text: T("Saved mappings (", "Gespeicherte Zuordnungen (") + maps.length + ")" }))),
      !maps.length ? h("p", { class: "ennu-small ennu-muted", text: T("None yet. Mappings come from the metadata review (\"map to a Stash entry\" or \"always ignore\").",
        "Noch keine. Mappings entstehen in der Metadaten-Prüfung (\"in Stash suchen und mappen\" oder \"immer ignorieren\").") })
        : h("div", { class: "ennu-table-card" }, h("table", { class: "table table-sm ennu-table" }, h("tbody", null, maps.map(function (mp) {
          return h("tr", null, h("td", null, h("span", { class: "ennu-chip", text: mp.kind })), h("td", { text: mp.source }),
            h("td", { text: mp.ignore ? T("ignore", "ignorieren") : "→ " + mp.target_name }),
            h("td", { class: "ennu-nowrap" }, h("button", { class: "ennu-icon-button", title: T("Delete mapping", "Mapping löschen"), onclick: function () {
              guarded(async function () { await op({ mode: "mapping_delete", kind: mp.kind, source: mp.source }); await loadMappings(); });
            } }, "×")));
        }))))));
  }

  // ------------------------------------------------------------- mount
  function mount(el) {
    root = el;
    render();
    loadLanguage();
    op({ mode: "env" }).then(function (env) { S.env = env; render(); })
      .catch(function (e) { S.message = { kind: "error", text: T("Plugin backend not reachable: ", "Plugin-Backend nicht erreichbar: ") + e.message }; render(); });
    // queue state for the "import running" badge in the header
    if (S.tab !== "queue") op({ mode: "queue_list" }).then(function (q) { S.queue = q; render(); }).catch(function () { /* badge only */ });
    onTab();
  }

  function registerRoute() {
    var api = window.PluginApi;
    if (!api || !api.register || !api.register.route || !api.React) return false;
    var React = api.React;
    function Page() {
      var ref = React.useRef(null);
      React.useEffect(function () {
        if (ref.current) mount(ref.current);
        return function () { root = null; clearTimeout(S.queueTimer); closeSpotlight(true); };
      }, []);
      return React.createElement("div", { ref: ref, className: "ennu-root" });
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

  function registerNav() {
    var api = window.PluginApi;
    if (!api || !api.patch || !api.React) return;
    var React = api.React;
    try {
      api.patch.before("MainNavBar.MenuItems", function (props) {
        var link = React.createElement("div",
          { key: "ennu-nav", className: "col-4 col-sm-3 col-md-2 col-lg-auto nav-link", "data-ennu-nav": "1" },
          React.createElement("a", {
            href: ROUTE, onClick: goTo,
            className: "minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center btn btn-primary"
          }, React.createElement("span", null, NAV_LABEL)));
        return [Object.assign({}, props, { children: [].concat(props.children || [], [link]) })];
      });
    } catch (e) { console.warn("ENNU: nav patch failed", e); }
  }

  // Fallback if the nav patch is unavailable in this Stash version.
  function ensureNavFallback() {
    if (document.querySelector("[data-ennu-nav]")) return;
    var nav = document.querySelector(".navbar-nav");
    if (!nav) return;
    var a = h("a", { href: ROUTE, class: "nav-link ennu-nav-fallback", "data-ennu-nav": "1", onclick: goTo }, NAV_LABEL);
    nav.appendChild(a);
  }

  registerRoute();
  registerNav();
  var tries = 0;
  var navTimer = setInterval(function () {
    ensureNavFallback();
    if (++tries > 20 || document.querySelector("[data-ennu-nav]")) clearInterval(navTimer);
  }, 1000);
})();
