/* Stack Hub - Stash UI (plain JS, no build step).
 * Page /stack-hub: state of the services around Stash, their setup, and the "Tools" menu
 * that bundles the navbar links of other plugins. */
(function () {
  "use strict";

  var PLUGIN_ID = "stack-hub";
  var ROUTE = "/stack-hub";       // not under /plugin/...: Stash's asset handler owns that prefix
  var POLL_MS = 20000;
  var NATIVE = ["/", "/scenes", "/images", "/groups", "/scenes/markers", "/galleries", "/performers", "/studios", "/tags",
    "/stats", "/settings", ROUTE];

  // ------------------------------------------------------------ helpers
  function h(tag, attrs) {
    var el = document.createElement(tag);
    attrs = attrs || {};
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k.indexOf("on") === 0 && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else el.setAttribute(k, v === true ? "" : v);
    });
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }
  function append(el, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) { child.forEach(function (c) { append(el, c); }); return; }
    el.appendChild(typeof child === "object" ? child : document.createTextNode(String(child)));
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function fmtBytes(n) {
    var units = ["B", "KB", "MB", "GB", "TB"], i = 0;
    n = n || 0;
    while (n >= 1024 && i < 4) { n /= 1024; i++; }
    return n.toFixed(n >= 100 || i === 0 ? 0 : 1) + " " + units[i];
  }
  function fmtAge(s) {
    if (s < 90) return Math.round(s) + " s";
    if (s < 5400) return Math.round(s / 60) + " min";
    if (s < 172800) return Math.round(s / 3600) + " h";
    return Math.round(s / 86400) + T(" days", " Tage");
  }
  function go(path, ev) {
    if (ev) ev.preventDefault();
    var hist = ((window.PluginApi || {}).utils || {}).history;
    if (hist && hist.push) return hist.push(path);
    window.history.pushState({}, "", path);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }

  // ------------------------------------------------------------- language
  // German when Stash's interface language is German, English otherwise.
  var LANG = "en";
  try { LANG = localStorage.getItem("sh-lang") === "de" ? "de" : "en"; } catch (e) { /* storage disabled */ }
  function T(en, de) { return LANG === "de" ? de : en; }

  async function gql(query, variables) {
    var res = await fetch("/graphql", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: query, variables: variables || {} })
    });
    // An expired Stash login answers 401 with an empty body.
    if (res.status === 401 || (res.redirected && /\/login/.test(res.url))) {
      throw new Error(T("Your Stash login has expired. Reload the page and log in again.",
        "Deine Stash-Anmeldung ist abgelaufen. Lade die Seite neu und melde dich an."));
    }
    var json = null;
    try { json = await res.json(); } catch (e) { /* reported below */ }
    if (!json) throw new Error("Stash: HTTP " + res.status);
    if (json.errors && json.errors.length) throw new Error(json.errors.map(function (e) { return e.message; }).join("; "));
    return json.data;
  }
  async function op(args) {
    var out = (await gql("mutation StackHubOp($p: ID!, $a: Map) { runPluginOperation(plugin_id: $p, args: $a) }",
      { p: PLUGIN_ID, a: args })).runPluginOperation;
    if (out && out.error && !out.output) throw new Error(out.error);
    return out;
  }

  // ---------------------------------------------------------- tools menu
  var links = [], config = {}, listeners = [];
  function changed() { applyLinks(); listeners.forEach(function (fn) { fn(); }); render(); }
  function safePath(p) { return /^\/[\w\-./]*$/.test(p) && p.indexOf("//") !== 0; }
  // hide the bundled links where they were; the originals stay in the DOM and keep their label
  function applyLinks() {
    var style = document.getElementById("sh-hidden-links") || document.head.appendChild(h("style", { id: "sh-hidden-links" }));
    style.textContent = links.map(function (p) {
      return '.top-nav .nav-link:has(> a[href="' + p + '"]):not(.sh-tools) { display: none !important; }';
    }).join("\n");
  }
  function linkLabel(path) {
    var a = [].slice.call(document.querySelectorAll('.top-nav .nav-link > a[href="' + path + '"]'))[0];
    return (a && a.textContent.trim()) || path.slice(1).replace(/-/g, " ");
  }
  function foundLinks() {
    var found = links.slice();
    [].slice.call(document.querySelectorAll(".top-nav .nav-link > a[href]")).forEach(function (a) {
      var p = a.getAttribute("href");
      if (safePath(p) && NATIVE.indexOf(p) < 0 && found.indexOf(p) < 0) found.push(p);
    });
    return found.sort();
  }
  async function loadConfig() {
    var c = (await gql("query StackHubConf($ids: [ID!]) { configuration { interface { language } plugins(include: $ids) } }",
      { ids: [PLUGIN_ID] })).configuration;
    LANG = /^de/i.test(c.interface.language || "") ? "de" : "en";
    try { localStorage.setItem("sh-lang", LANG); } catch (e) { /* storage disabled */ }
    config = (c.plugins || {})[PLUGIN_ID] || {};
    links = String(config.toolLinks || "").split(",").map(function (s) { return s.trim(); }).filter(safePath);
    changed();
  }
  async function saveLinks(next) {
    // configurePlugin replaces the whole map, so read it first
    await loadConfig();
    await gql("mutation StackHubSave($p: ID!, $i: Map!) { configurePlugin(plugin_id: $p, input: $i) }",
      { p: PLUGIN_ID, i: Object.assign({}, config, { toolLinks: next.join(",") }) });
    await loadConfig();
  }

  // --------------------------------------------------------------- page
  var root = null, timer = null, loading = false;
  var S = { tab: "overview", status: null, beta: null, error: null, setup: null, forms: {}, results: {}, at: 0 };

  async function refresh() {
    if (loading) return;
    loading = true;
    try {
      S.status = await op({ mode: "status" });
      S.error = null; S.at = Date.now();
    } catch (e) { S.error = e.message; }
    try {
      var r = await fetch("/beta-safe-api/status", { credentials: "same-origin" });
      S.beta = r.ok && /json/.test(r.headers.get("Content-Type") || "") ? await r.json() : null;
    } catch (e) { S.beta = null; }
    loading = false;
    if (S.tab === "overview") render();
  }
  async function openTab(name) {
    S.tab = name; S.results = {}; S.forms = {}; render();
    if (name === "overview") refresh();
    if (name === "setup") {
      try { S.setup = await op({ mode: "setup" }); S.error = null; } catch (e) { S.error = e.message; }
      render();
    }
  }
  function render() {
    if (!root) return;
    clear(root);
    append(root, h("div", { class: "sh-head" }, h("h2", {}, "Stack Hub"),
      S.at ? h("span", { class: "text-muted small" }, T("updated ", "Stand ") + new Date(S.at).toLocaleTimeString()) : null));
    if (links.length) {
      append(root, h("div", { class: "sh-links" }, links.map(function (p) {
        return h("a", { class: "btn btn-secondary btn-sm", href: p, onclick: function (ev) { go(p, ev); } }, linkLabel(p));
      })));
    }
    append(root, h("ul", { class: "nav nav-tabs sh-tabs", role: "tablist" },
      [["overview", T("Overview", "Übersicht")], ["menu", T("Tools menu", "Tools-Menü")], ["setup", T("Setup", "Einrichtung")]].map(function (t) {
        return h("li", { class: "nav-item" }, h("a", {
          class: "nav-link" + (S.tab === t[0] ? " active" : ""), href: "#", role: "tab", "aria-selected": S.tab === t[0] ? "true" : "false",
          onclick: function (ev) { ev.preventDefault(); openTab(t[0]); }
        }, t[1]));
      })));
    if (S.error) append(root, h("div", { class: "alert alert-danger" }, S.error));
    append(root, S.tab === "overview" ? overview() : S.tab === "menu" ? menuTab() : setupTab());
  }

  // ------------------------------------------------------------ overview
  function row(a, b) { return h("div", { class: "sh-row" }, h("span", { class: "sh-name" }, a), h("span", {}, b)); }
  function bar(percent, cls) {
    var i = h("i");
    i.style.width = Math.max(0, Math.min(100, percent)) + "%";
    return h("div", { class: "sh-bar " + (cls || "") }, i);
  }
  function item(name, detail, extra) {
    return h("div", { class: "sh-item" }, h("span", { class: "sh-name", title: name }, name), extra, h("span", { class: "small text-muted" }, detail));
  }
  function card(title, state, body) {
    var badge = { ok: ["success", "OK"], warn: ["warning", T("check", "prüfen")], error: ["danger", T("error", "Fehler")] }[state];
    return h("div", { class: "card sh-card", "data-sh-card": title }, h("div", { class: "card-header" }, title,
      badge ? h("span", { class: "badge badge-" + badge[0] }, badge[1]) : null), h("div", { class: "card-body" }, body));
  }
  // a source as a card; null while it is not set up
  function source(name, title, build) {
    var s = S.status.sources[name];
    if (!s || s.state === "off") return null;
    if (s.state === "error") return card(title, "error", s.error);
    var warn = S.status.problems.some(function (p) { return p.source === name; });
    return card(title, warn ? "warn" : "ok", build(s.data));
  }
  function healthRows(list) { return list.map(function (x) { return item(x.text, x.level === "error" ? T("error", "Fehler") : T("warning", "Warnung")); }); }

  function overview() {
    if (!S.status) return S.error ? null : h("p", {}, T("Loading...", "Lädt..."));
    var probs = S.status.problems;
    var cards = [
      source("qbittorrent", "Downloads", function (d) {
        return [row(T("Speed", "Tempo"), "↓ " + fmtBytes(d.down) + "/s  ↑ " + fmtBytes(d.up) + "/s"),
          row(T("Loading / total", "Laden / gesamt"), d.downloading + " / " + d.total),
          d.problems.map(function (t) { return item(t.name, "⚠ " + t.reason); }),
          d.active.map(function (t) {
            return item(t.name, Math.floor(t.progress * 100) + " % · " + fmtBytes(t.size) + (t.speed ? " · " + fmtBytes(t.speed) + "/s" : "") +
              (t.speed && t.eta > 0 && t.eta < 8640000 ? " · " + fmtAge(t.eta) : ""), bar(t.progress * 100));
          })];
      }),
      source("whisparr", "Whisparr", function (d) {
        return [row(T("In the queue", "In der Warteschlange"), d.queue),
          d.stuck.map(function (q) { return item(q.name, "⚠ " + q.reason); }), healthRows(d.health)];
      }),
      source("prowlarr", "Indexer", function (d) {
        return [row(T("Active / total", "Aktiv / gesamt"), d.enabled + " / " + d.indexers),
          d.failing.map(function (i) { return item(i.name, T("paused until ", "pausiert bis ") + new Date(i.until).toLocaleString()); }), healthRows(d.health)];
      }),
      source("vpn", "VPN", function (d) {
        return [row(T("Exit IP", "Exit-IP"), d.ip || "-"), row(T("Place", "Ort"), [d.city, d.country].filter(Boolean).join(", ") || "-")];
      }),
      source("disks", T("Disk space", "Speicherplatz"), function (list) {
        return list.map(function (d) {
          return [row(d.path, fmtBytes(d.free) + T(" free", " frei")), bar(d.used_percent, d.used_percent >= 95 ? "sh-bad" : d.used_percent >= 90 ? "sh-warn" : "")];
        });
      }),
      source("host", T("Server", "Server"), function (d) {
        var now = Date.now() / 1000;
        return [d.backups.map(function (b) { return row("Backup " + b.name, b.time ? T("", "vor ") + fmtAge(now - b.time) + T(" ago", "") : "-"); }),
          d.smart.map(function (x) {
            return row(x.name, (x.passed && !x.bad ? T("healthy", "gesund") : "⚠ SMART") + (x.temp ? " · " + x.temp + " °C" : "") +
              (x.hours ? " · " + x.hours.toLocaleString() + " h" : ""));
          }),
          row("Container", d.containers.filter(function (c) { return c.running && c.healthy; }).length + " / " + d.containers.length + " OK"),
          row(T("Restart needed", "Neustart nötig"), d.reboot ? T("yes", "ja") : T("no", "nein")),
          h("div", { class: "small text-muted mt-1" }, T("Collected ", "Erfasst ") + T("", "vor ") + fmtAge(d.age) + T(" ago", ""))];
      }),
      S.beta ? card("Beta Safe", S.beta.model_error ? "warn" : "ok", [
        row(T("Waiting for detection", "Warten auf Erkennung"), (S.beta.backlog || 0).toLocaleString()),
        row(T("Running now", "Läuft gerade"), S.beta.running || 0), S.beta.model_error ? item(S.beta.model_error, "") : null]) : null
    ];
    var missing = Object.keys(S.status.sources).filter(function (n) { return S.status.sources[n].state === "off"; });
    return h("div", {},
      probs.length ? probs.map(function (p) {
        return h("div", { class: "alert py-2 mb-2 alert-" + (p.level === "error" ? "danger" : "warning") }, p.text);
      }) : h("div", { class: "alert alert-success py-2" }, T("Everything is fine.", "Alles in Ordnung.")),
      h("div", { class: "sh-grid mt-3" }, cards),
      missing.length ? h("p", { class: "text-muted mt-3" }, T("Not set up: ", "Nicht eingerichtet: ") + missing.join(", ") + ". ",
        h("a", { href: "#", onclick: function (ev) { ev.preventDefault(); openTab("setup"); } }, T("Set up", "Einrichten"))) : null);
  }

  // ---------------------------------------------------------- menu, setup
  function menuTab() {
    var found = foundLinks(), chosen = links.slice();
    return h("div", { class: "card sh-card" }, h("div", { class: "card-body" },
      h("p", {}, T("Selected links move from the navbar into the \"Tools\" menu.", "Ausgewählte Links wandern aus der Leiste in das Menü „Tools“.")),
      found.length ? found.map(function (p) {
        return h("label", { class: "sh-check" }, h("input", {
          type: "checkbox", checked: links.indexOf(p) >= 0, "data-sh-link": p,
          onchange: function (ev) { chosen = chosen.filter(function (x) { return x !== p; }); if (ev.target.checked) chosen.push(p); }
        }), linkLabel(p), h("span", { class: "text-muted small" }, p));
      }) : h("p", { class: "text-muted" }, T("No links of other plugins found.", "Keine Links anderer Plugins gefunden.")),
      h("button", { class: "btn btn-primary btn-sm mt-2", onclick: function () {
        saveLinks(chosen.sort()).then(function () { S.error = null; render(); }, function (e) { S.error = e.message; render(); });
      } }, T("Save", "Speichern"))));
  }

  var NAMES = { qbittorrent: "qBittorrent", whisparr: "Whisparr", prowlarr: "Prowlarr", vpn: "VPN (gluetun)" };
  function setupTab() {
    if (!S.setup) return S.error ? null : h("p", {}, T("Loading...", "Lädt..."));
    var hints = {
      qbittorrent: T("User and password of the web UI", "Benutzer und Passwort der Weboberfläche"),
      whisparr: T("API key: Whisparr → Settings → General", "API-Key: Whisparr → Settings → General"),
      prowlarr: T("API key: Prowlarr → Settings → General", "API-Key: Prowlarr → Settings → General"),
      vpn: T("Key of a control server role that allows GET /v1/publicip/ip", "Schlüssel einer Control-Server-Rolle, die GET /v1/publicip/ip erlaubt")
    };
    var labels = { username: T("User", "Benutzer"), password: T("Password", "Passwort"), api_key: "API-Key" };
    var cards = Object.keys(NAMES).map(function (name) {
      var svc = S.setup.services[name], res = S.results[name];
      // kept until saved, so that saving one card does not empty the others
      var form = S.forms[name] = S.forms[name] || { mode: "setup_save", service: name, enabled: svc.enabled, url: svc.url };
      return h("div", { class: "card sh-card sh-form", "data-sh-setup": name }, h("div", { class: "card-header" }, NAMES[name]),
        h("div", { class: "card-body" },
          h("label", { class: "sh-check" }, h("input", { type: "checkbox", checked: form.enabled, onchange: function (ev) { form.enabled = ev.target.checked; } }),
            T("Show on the overview", "In der Übersicht zeigen")),
          h("label", {}, T("Address, as seen from Stash", "Adresse aus Sicht von Stash")),
          h("input", { class: "form-control form-control-sm", value: form.url, name: "url", oninput: function (ev) { form.url = ev.target.value; } }),
          Object.keys(labels).filter(function (key) { return key in svc.set; }).map(function (key) {
            return [h("label", {}, labels[key]), h("input", {
              class: "form-control form-control-sm", type: key === "username" ? "text" : "password", autocomplete: key === "username" ? "off" : "new-password",
              name: key, value: form[key] || "", placeholder: svc.set[key] ? T("saved - leave empty to keep", "gespeichert - leer lassen, um es zu behalten") : "",
              oninput: function (ev) { form[key] = ev.target.value; form.enabled = true; ev.target.closest(".card").querySelector("[type=checkbox]").checked = true; }
            })];
          }),
          h("p", { class: "small text-muted mt-2 mb-2" }, hints[name]),
          h("button", { class: "btn btn-primary btn-sm", onclick: async function (ev) {
            ev.target.disabled = true;
            try {
              var out = await op(form);
              S.setup.services = out.services;
              delete S.forms[name];
              S.results[name] = out.test;
            } catch (e) { S.results[name] = { state: "error", error: e.message }; }
            render();
          } }, T("Save and test", "Speichern und testen")),
          res ? h("div", { class: "alert py-1 mt-2 mb-0 alert-" + (res.state === "error" ? "danger" : "success") },
            res.state === "error" ? res.error : res.state === "off" ? T("Removed", "Entfernt") : T("Works", "Funktioniert")) : null));
    });
    return h("div", {},
      h("p", { class: "text-muted" }, T("Access data stay on the server and are never sent back to the browser. If you change an address, enter the key again.",
        "Zugangsdaten bleiben auf dem Server und werden nie an den Browser zurückgegeben. Nach einer Adressänderung musst du den Schlüssel neu eingeben.")),
      h("div", { class: "sh-grid" }, cards),
      h("div", { class: "card sh-card mt-3" }, h("div", { class: "card-header" }, T("Server: backups, SMART, containers", "Server: Backups, SMART, Container")),
        h("div", { class: "card-body" }, T("Install the collector once on the host (options in the head of the script):", "Den Sammler einmal auf dem Host installieren (Optionen stehen am Anfang des Skripts):"),
          h("pre", { class: "mt-2 mb-0" }, "sudo bash " + S.setup.installer))));
  }

  function mount(el) {
    root = el; S.tab = "overview"; render(); refresh();
    clearInterval(timer);
    timer = setInterval(function () { if (root && S.tab === "overview" && !document.hidden) refresh(); }, POLL_MS);
  }
  function unmount(el) { if (root === el) { root = null; clearInterval(timer); } }

  // -------------------------------------------------------- registration
  function register() {
    var api = window.PluginApi;
    if (!api || !api.React || !api.register) return;
    var React = api.React, e = React.createElement;
    api.register.route(ROUTE, function () {
      var ref = React.useRef(null);
      React.useEffect(function () { var el = ref.current; mount(el); return function () { unmount(el); }; }, []);
      return e("div", { ref: ref, className: "sh-page container-fluid" });
    });

    function Tools() {
      var tick = React.useState(0)[1], open = React.useState(false), ref = React.useRef(null);
      React.useEffect(function () {
        function fn() { tick(function (n) { return n + 1; }); }
        function outside(ev) { if (ev.key === "Escape" || (ev.type === "click" && ref.current && !ref.current.contains(ev.target))) open[1](false); }
        listeners.push(fn);
        document.addEventListener("click", outside);
        document.addEventListener("keydown", outside);
        return function () {
          listeners = listeners.filter(function (f) { return f !== fn; });
          document.removeEventListener("click", outside);
          document.removeEventListener("keydown", outside);
        };
      }, []);
      function entry(path, label) {
        return e("a", { key: path, href: path, onClick: function (ev) { open[1](false); go(path, ev); } }, label);
      }
      return e("div", { ref: ref, className: "col-4 col-sm-3 col-md-2 col-lg-auto nav-link sh-tools" },
        e("a", {
          href: ROUTE, "aria-haspopup": "true", "aria-expanded": open[0],
          className: "minimal p-4 p-xl-2 d-flex d-xl-inline-block flex-column justify-content-between align-items-center btn btn-primary",
          onClick: function (ev) {
            // the phone menu has no room for a second level: go to the page, it lists the links too
            if (!links.length || window.innerWidth < 1200) return go(ROUTE, ev);
            ev.preventDefault();
            open[1](!open[0]);
          }
        }, e("span", null, links.length ? "Tools" : "Stack Hub")),
        open[0] ? e("div", { className: "sh-menu" }, [entry(ROUTE, "Stack Hub")].concat(links.map(function (p) { return entry(p, linkLabel(p)); }))) : null);
    }
    try {
      api.patch.before("MainNavBar.MenuItems", function (props) {
        return [Object.assign({}, props, { children: [].concat(props.children || [], [e(Tools, { key: "sh-tools" })]) })];
      });
    } catch (err) { console.warn("Stack Hub: nav patch failed", err); }
  }

  register();
  loadConfig().catch(function () { /* logged out: the page itself reports it */ });
})();
