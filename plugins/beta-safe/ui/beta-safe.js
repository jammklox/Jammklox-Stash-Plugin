/* Beta Safe - Stash UI (plain JS, no build step).
 *
 * The censoring itself happens in the Beta Safe helper (a proxy in front of
 * Stash). This file only adds: the navbar toggle (cookie), the settings
 * (inside Settings > Plugins > Beta Safe, and as a page), the "reveal video" gate on the scene player and a CSS safety
 * net when Stash is opened without the helper.
 */
(function () {
  "use strict";

  var PLUGIN_ID = "beta-safe";
  var ROUTE = "/beta-safe";
  var API = "/beta-safe-api/";
  var COOKIE = "beta_safe";
  var REVEAL = "beta_safe_reveal";
  var DEFAULT_PORT = 9998;

  // ------------------------------------------------------------ cookies
  function getCookie(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : "";
  }
  function setCookie(name, value) {
    document.cookie = name + "=" + encodeURIComponent(value) + "; path=/; max-age=315360000; SameSite=Lax";
  }
  function isOn() { return getCookie(COOKIE) === "1"; }
  function revealedIds() { return getCookie(REVEAL).split(".").filter(Boolean); }
  function reveal(id) {
    var ids = revealedIds().filter(function (x) { return x !== String(id); });
    ids.push(String(id));
    setCookie(REVEAL, ids.slice(-30).join("."));
  }

  // ------------------------------------------------------------- helper
  var helper = { checked: false, present: false, status: null };
  var listeners = [];
  function notify() { listeners.forEach(function (fn) { try { fn(); } catch (e) { /* ignore */ } }); }

  async function api(path, opts) {
    opts = opts || {};
    var res = await fetch(API + path, {
      method: opts.method || "GET", credentials: "same-origin",
      headers: opts.body !== undefined ? { "Content-Type": "application/json" } : {},
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined
    });
    var type = res.headers.get("Content-Type") || "";
    if (type.indexOf("image/") === 0) return res.blob();
    if (type.indexOf("json") < 0) throw new Error("NO_HELPER");
    var json = await res.json();
    if (res.status === 401) throw new Error("Your Stash login has expired. Reload the page and log in again.");
    if (!res.ok) throw new Error(json.error || ("HTTP " + res.status));
    return json;
  }

  async function checkHelper() {
    try {
      helper.status = await api("status");
      helper.present = true;
    } catch (e) {
      helper.present = e.message !== "NO_HELPER";
    }
    helper.checked = true;
    applyBodyClass();
    notify();
  }

  function helperUrl() {
    var port = DEFAULT_PORT;
    return location.protocol + "//" + location.hostname + ":" + port + location.pathname + location.search;
  }

  function applyBodyClass() {
    var b = document.body;
    if (!b) return;
    b.classList.toggle("bs-on", isOn());
    b.classList.toggle("bs-nohelper", helper.checked && !helper.present);
  }

  function toggle() {
    var next = !isOn();
    if (next && helper.checked && !helper.present) {
      if (window.confirm("Beta Safe needs the Beta Safe helper.\n\nThis page is not opened through it, so only a " +
          "CSS blur can be applied here.\n\nOpen Stash via the helper now (" + helperUrl() + ")?")) {
        setCookie(COOKIE, "1");
        location.href = helperUrl();
        return;
      }
    }
    setCookie(COOKIE, next ? "1" : "0");
    // reload so every picture is requested again (the helper marks them no-cache)
    location.reload();
  }

  // ---------------------------------------------------------- dom utils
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
      else if (k === "selected") el.selected = !!v;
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
    if (!n) return "0 MB";
    if (n > 1073741824) return (n / 1073741824).toFixed(2) + " GB";
    return (n / 1048576).toFixed(1) + " MB";
  }
  function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleString() : "-"; }
  function pretty(label) { return label.toLowerCase().replace(/_/g, " "); }

  // ------------------------------------------------------- settings page
  var P = { root: null, embedded: false, tab: "status", presets: [], labels: [], editing: null, msg: null, timer: null, previewUrl: null };
  var TABS = [["status", "Status", statusCard], ["presets", "Presets", presetCard], ["settings", "Settings", settingsCard]];

  function flash(kind, text) {
    if (text === "NO_HELPER") text = "The Beta Safe helper does not answer. Is it running? (sudo systemctl status beta-safe)";
    P.msg = { kind: kind, text: text };
    render();
  }

  async function loadAll() {
    try {
      var r = await Promise.all([api("status"), api("presets")]);
      helper.status = r[0]; helper.present = true;
      P.presets = r[1].presets; P.labels = r[1].labels;
      if (!P.editing) editPreset(helper.status.settings.active_preset);
    } catch (e) {
      if (e.message === "NO_HELPER") helper.present = false;
      else P.msg = { kind: "error", text: e.message };
    }
    helper.checked = true;
    render();
  }

  function editPreset(id) {
    var p = P.presets.filter(function (x) { return x.id === id; })[0] || P.presets[0];
    P.editing = p ? JSON.parse(JSON.stringify(p)) : null;
  }

  function render() {
    if (!P.root) return;
    clear(P.root);
    if (!P.embedded) append(P.root, h("h2", {}, "Beta Safe"));
    if (P.msg) {
      append(P.root, h("div", { class: "alert alert-" + (P.msg.kind === "error" ? "danger" : "success") }, P.msg.text));
    }
    if (helper.checked && !helper.present) {
      append(P.root, h("div", { class: "alert alert-warning" },
        h("p", {}, "This page is not opened through the Beta Safe helper, or the helper is not running."),
        h("p", {}, "Open Stash via ", h("a", { href: helperUrl() }, helperUrl()),
          ". If that does not load, install the helper once on the server:"),
        h("pre", {}, "sudo bash <stash config dir>/plugins/beta-safe/setup.sh")));
      return;
    }
    if (!helper.status) { append(P.root, h("p", {}, "Loading...")); return; }
    append(P.root, h("ul", { class: "nav nav-tabs bs-tabs", role: "tablist" }, TABS.map(function (t) {
      return h("li", { class: "nav-item" }, h("a", {
        class: "nav-link" + (P.tab === t[0] ? " active" : ""), href: "#", role: "tab",
        "aria-selected": P.tab === t[0] ? "true" : "false",
        onclick: function (ev) { ev.preventDefault(); P.tab = t[0]; P.msg = null; render(); }
      }, t[1]));
    })));
    append(P.root, TABS.filter(function (t) { return t[0] === P.tab; })[0][2]());
  }

  function statusCard() {
    var st = helper.status;
    var kinds = ["image", "scene", "performer", "gallery", "group_front", "group_back"];
    var rows = kinds.filter(function (k) { return st.counts[k]; }).map(function (k) {
      var c = st.counts[k];
      return h("tr", {}, h("td", {}, k.replace("_", " ")), h("td", {}, c.done || 0),
        h("td", {}, c.pending || 0), h("td", {}, c.backlog || 0), h("td", {}, c.error || 0));
    });
    var jobs = Object.keys(st.jobs || {}).map(function (name) {
      var j = st.jobs[name];
      return h("li", {}, name + ": " + j.state + (j.total ? " " + j.done + "/" + j.total : (j.done ? " (" + j.done + ")" : "")) +
        (j.rate ? " - " + j.rate + " items/s" : "") + (j.error ? " - " + j.error : ""));
    });
    var quiz = st.quiz && st.quiz.parts ? Object.keys(st.quiz.parts).map(function (p) {
      var e = st.quiz.parts[p].exposed;
      return e ? p + " " + e.images : null;
    }).filter(Boolean).join(", ") : "";
    var warn = [];
    if (st.disk_version !== st.version) warn.push("Plugin updated to " + st.disk_version + " - the helper restarts in a few seconds.");
    if (st.model_error) warn.push("Model problem: " + st.model_error);
    if (!st.api_key) warn.push("No Stash API key found. If Stash has a login, create one under Settings > Security > API Key - the helper reads it from config.yml automatically.");

    function job(name, label, title, ask) {
      return h("button", { class: "btn btn-secondary btn-sm mr-2 mb-2", title: title, onclick: async function () {
        var body = {};
        if (ask) {
          var n = window.prompt("How many items? (0 = everything)", "1000");
          if (n === null) return;
          body.limit = parseInt(n, 10) || 0;
        }
        try { await api("jobs/" + name, { method: "POST", body: body }); flash("ok", label + " started"); refreshStatus(); }
        catch (e) { flash("error", e.message); }
      } }, label);
    }

    return h("div", { class: "card bs-card" },
      h("div", { class: "card-body" },
        warn.map(function (w) { return h("div", { class: "alert alert-warning" }, w); }),
        h("p", {}, "Helper " + st.version + " - model " + st.model + " - " + st.workers + " worker(s)" +
          (st.paused ? " - paused (time window)" : "") + " - " + st.running + " detecting now"),
        h("table", { class: "table table-sm bs-table" },
          h("thead", {}, h("tr", {}, h("th", {}, "Type"), h("th", {}, "Detected"), h("th", {}, "Queued"),
            h("th", { title: "Known but not detected yet (or detected with another model) - run 'Detect next batch'" }, "Backlog"), h("th", {}, "Errors"))),
          h("tbody", {}, rows.length ? rows : h("tr", {}, h("td", { colspan: "5" }, "Nothing known yet - run 'Detect new media' or wait for the next poll.")))),
        h("p", {}, "Backlog: " + (st.backlog || 0) + " item(s) to detect with " + st.model +
          (st.rate && st.rate.items ? " - last batch: " + st.rate.items + " items in " + Math.round(st.rate.seconds) + " s (" +
            (st.rate.items / Math.max(1, st.rate.seconds)).toFixed(2) + "/s)" : "")),
        h("p", {}, "Cache: " + fmtBytes(st.cache_bytes) + " - last poll: " + fmtTime(st.last_poll)),
        st.quiz ? h("p", {}, h("a", { href: "/body-quiz", onclick: function (ev) { ev.preventDefault(); go("/body-quiz"); } }, "Body Quiz"),
          ": " + (quiz || "no usable pictures yet") + " (" + st.quiz.with_performers + " of " + st.quiz.indexed + " images have performers)") : null,
        jobs.length ? h("ul", {}, jobs) : null,
        h("div", {},
          job("detect_new", "Detect new media", "Find new or changed items in Stash"),
          job("detect_batch", "Detect next batch", "Detect the next N backlog items (game pictures first)", true),
          job("detect_candidates", "Detect game pictures", "Detect the next N images with tagged performers", true),
          job("prerender", "Pre-render next batch", "Render the next N missing thumbnails for the active preset", true),
          job("stop", "Stop batches", "Stop running batches; their rest goes back into the backlog"),
          job("detect_all", "Add all to backlog", "List everything in Stash; undetected items go into the backlog"),
          job("redetect_all", "Re-detect everything", "Put everything back into the backlog (old boxes stay in use until replaced)"),
          job("quiz_index", "Rebuild quiz index", "Re-read image sizes, performers and tags for Body Quiz"),
          job("cleanup", "Clean up cache", "Remove renders of old presets, trim to the size limit")),
        st.errors && st.errors.length ? h("details", {}, h("summary", {}, "Recent errors"),
          h("ul", {}, st.errors.map(function (e) { return h("li", {}, e.kind + " " + e.id + ": " + e.error); }))) : null));
  }

  function presetCard() {
    var st = helper.status;
    var ed = P.editing;
    if (!ed) return null;
    var active = st.settings.active_preset;

    var picker = h("select", { class: "form-control form-control-sm bs-inline", onchange: function (ev) { editPreset(ev.target.value); render(); } },
      P.presets.map(function (p) {
        return h("option", { value: p.id, selected: p.id === ed.id }, p.name + (p.id === active ? "  (active)" : ""));
      }));

    function sel(value, options, onchange) {
      return h("select", { class: "form-control form-control-sm", onchange: function (ev) { onchange(ev.target.value); } },
        options.map(function (o) { return h("option", { value: o[0], selected: o[0] === value }, o[1]); }));
    }
    function num(value, min, max, step, onchange) {
      return h("input", { type: "number", class: "form-control form-control-sm", min: min, max: max, step: step,
        value: value, onchange: function (ev) { onchange(parseFloat(ev.target.value)); } });
    }

    var rows = P.labels.map(function (label) {
      var r = ed.rules[label] || { effect: "none", strength: 70, padding: 0.2, min_score: 0.35 };
      function set(k, v) {
        var cur = Object.assign({ effect: "none", strength: 70, padding: 0.2, min_score: 0.35 }, ed.rules[label] || {});
        cur[k] = v;
        ed.rules[label] = cur;
        if (k === "effect") render();
      }
      var off = r.effect === "none";
      return h("tr", { class: off ? "bs-off" : "" },
        h("td", {}, pretty(label)),
        h("td", {}, sel(r.effect, [["none", "-"], ["blur", "Blur"], ["pixelate", "Pixelate"], ["bar", "Bar"], ["zoom", "Zoom (bulge)"], ["sticker", "Sticker"]],
          function (v) { set("effect", v); })),
        h("td", {}, off ? null : num(r.strength, 1, 100, 1, function (v) { set("strength", v); })),
        h("td", {}, off ? null : num(Math.round((r.padding || 0) * 100), 0, 100, 5, function (v) { set("padding", v / 100); })),
        h("td", {}, off ? null : num(r.min_score, 0.2, 0.99, 0.05, function (v) { set("min_score", v); })),
        h("td", {}, r.effect === "bar" ? h("input", { type: "color", value: r.color || "#000000",
          onchange: function (ev) { set("color", ev.target.value); } }) : null));
    });

    var previewInput = h("input", { type: "number", class: "form-control form-control-sm bs-inline", placeholder: "image id", min: 1 });
    var previewKind = sel("image", [["image", "Image"], ["scene", "Scene"], ["performer", "Performer"]], function () {});
    var previewImg = h("img", { class: "bs-preview", src: P.previewUrl || "", style: P.previewUrl ? "" : "display:none" });

    async function save(asNew) {
      var body = { name: ed.name, shape: ed.shape, fallback: ed.fallback, rules: ed.rules };
      if (!asNew) body.id = ed.id;
      else body.name = window.prompt("Name of the new preset", ed.name + " (copy)") || ed.name + " (copy)";
      try {
        var saved = await api("presets", { method: "POST", body: body });
        var r = await api("presets");
        P.presets = r.presets;
        editPreset(saved.id);
        flash("ok", "Preset '" + saved.name + "' saved");
      } catch (e) { flash("error", e.message); }
    }

    return h("div", { class: "card bs-card" },
      h("div", { class: "card-body" },
        h("div", { class: "bs-row" }, h("label", {}, "Edit preset "), picker,
          ed.id === active ? h("span", { class: "badge badge-success ml-2" }, "active") :
            h("button", { class: "btn btn-primary btn-sm ml-2", onclick: async function () {
              try { await api("settings", { method: "POST", body: { active_preset: ed.id } }); await refreshStatus(); flash("ok", "'" + ed.name + "' is now the active preset"); }
              catch (e) { flash("error", e.message); }
            } }, "Make active")),
        h("div", { class: "bs-row" },
          h("label", {}, "Name "), h("input", { class: "form-control form-control-sm bs-inline", value: ed.name,
            onchange: function (ev) { ed.name = ev.target.value; } }),
          h("label", { class: "ml-3" }, "Shape "), sel(ed.shape, [["ellipse", "Ellipse (soft edge)"], ["rect", "Rectangle"]], function (v) { ed.shape = v; }),
          h("label", { class: "ml-3", title: "What happens when nothing matching the rules was detected (NudeNet can miss things)" }, "Nothing detected "),
          sel(ed.fallback, [["none", "show as is"], ["light", "light blur of whole picture"], ["full", "hide whole picture"]], function (v) { ed.fallback = v; })),
        h("div", { class: "bs-scroll" }, h("table", { class: "table table-sm bs-table bs-rules" },
          h("thead", {}, h("tr", {}, h("th", {}, "Body part"), h("th", {}, "Effect"), h("th", { title: "1-100" }, "Strength"),
            h("th", { title: "Box enlarged by this percentage" }, "Padding %"), h("th", { title: "Minimum NudeNet confidence" }, "Min. score"), h("th", {}, "Color"))),
          h("tbody", {}, rows))),
        h("p", { class: "text-muted small" }, "Zoom (bulge): the area is magnified like under a lens - strength = how much (1.3x to 4x in the middle); a padding of 50 % or more gives it room. " +
          "Sticker: a sticker covers the area - upload your own under Body Quiz → Stickers & effects → Censor stickers (otherwise a pink heart); strength = blur under the sticker's transparent parts."),
        h("div", { class: "bs-row" },
          h("button", { class: "btn btn-primary btn-sm mr-2", onclick: function () { save(false); } }, "Save"),
          h("button", { class: "btn btn-secondary btn-sm mr-2", onclick: function () { save(true); } }, "Save as new preset"),
          h("button", { class: "btn btn-danger btn-sm", onclick: async function () {
            if (!window.confirm("Delete preset '" + ed.name + "' and its cached pictures?")) return;
            try {
              await api("presets/" + encodeURIComponent(ed.id), { method: "DELETE" });
              var r = await api("presets"); P.presets = r.presets; P.editing = null;
              await refreshStatus(); editPreset(helper.status.settings.active_preset); flash("ok", "Preset deleted");
            } catch (e) { flash("error", e.message); }
          } }, "Delete")),
        h("hr"),
        h("div", { class: "bs-row" }, h("label", {}, "Try the (unsaved) settings on "), previewKind, previewInput,
          h("button", { class: "btn btn-secondary btn-sm ml-2", onclick: async function () {
            var id = parseInt(previewInput.value, 10);
            if (!id) return;
            try {
              var blob = await api("preview", { method: "POST", body: { kind: previewKind.value, id: id,
                preset: { name: ed.name, shape: ed.shape, fallback: ed.fallback, rules: ed.rules } } });
              if (P.previewUrl) URL.revokeObjectURL(P.previewUrl);
              P.previewUrl = URL.createObjectURL(blob);
              previewImg.src = P.previewUrl; previewImg.style.display = "";
            } catch (e) { flash("error", e.message); }
          } }, "Preview")),
        previewImg));
  }

  function settingsCard() {
    var s = Object.assign({}, helper.status.settings);
    function check(key, label, help) {
      return h("div", { class: "form-check" },
        h("input", { type: "checkbox", class: "form-check-input", id: "bs-" + key, checked: s[key],
          onchange: function (ev) { s[key] = ev.target.checked; } }),
        h("label", { class: "form-check-label", for: "bs-" + key, title: help || "" }, label));
    }
    function field(key, label, type, help) {
      return h("div", { class: "bs-row" }, h("label", { title: help || "" }, label + " "),
        h("input", { class: "form-control form-control-sm bs-inline", type: type, value: s[key],
          onchange: function (ev) { s[key] = type === "number" ? parseFloat(ev.target.value) : ev.target.value; } }));
    }
    return h("div", { class: "card bs-card" },
      h("div", { class: "card-body" },
        h("h6", {}, "While Beta Safe is on"),
        check("preview_uncensored", "Allow uncensored animated image previews"),
        check("preview_video_uncensored", "Allow uncensored scene hover previews and scrubber sprites"),
        check("block_streams", "Hide scene videos until 'Reveal video' is clicked"),
        check("censor_performers", "Censor performer images"),
        check("censor_galleries", "Censor gallery covers and gallery hover previews"),
        check("censor_groups", "Censor group covers"),
        h("h6", { class: "mt-3" }, "Detection"),
        check("auto_detect", "Automatically detect new and changed media"),
        field("poll_minutes", "Check Stash for changes every (minutes)", "number"),
        h("div", { class: "bs-row" }, h("label", {}, "Model "),
          h("select", { class: "form-control form-control-sm bs-inline", onchange: function (ev) { s.model = ev.target.value; } },
            h("option", { value: "640m", selected: s.model === "640m" }, "640m - accurate, ~10x slower (copy 640m.onnx to /var/lib/beta-safe/models first)"),
            h("option", { value: "320n", selected: s.model === "320n" }, "320n - fast, misses small parts"))),
        field("workers", "CPU workers", "number", "Parallel detection/render processes (they run with lowest priority)"),
        field("pause_from", "No background detection from (HH:MM)", "text"),
        field("pause_to", "until (HH:MM)", "text"),
        h("h6", { class: "mt-3" }, "Output"),
        field("full_max_side", "Max. size of censored full images (px)", "number"),
        field("jpeg_quality", "JPEG quality", "number"),
        field("cache_max_gb", "Cache limit (GB)", "number"),
        h("button", { class: "btn btn-primary btn-sm mt-2", onclick: async function () {
          try {
            await api("settings", { method: "POST", body: s });
            await refreshStatus();
            flash("ok", "Settings saved");
          } catch (e) { flash("error", e.message); }
        } }, "Save settings")));
  }

  async function refreshStatus() {
    try { helper.status = await api("status"); } catch (e) { /* keep old */ }
    render();
  }

  function mountPage(el, embedded) {
    P.root = el;
    P.embedded = !!embedded;
    P.editing = null;
    P.msg = null;
    render();
    loadAll();
    clearInterval(P.timer);
    P.timer = setInterval(function () {
      // only the status numbers change by themselves; skip while collapsed or hidden
      if (!P.root || P.tab !== "status" || document.hidden || !P.root.offsetParent) return;
      api("status").then(function (st) {
        helper.status = st;
        var card = P.tab === "status" && P.root && P.root.querySelector(".bs-card");
        if (!card) return;
        var open = card.querySelector("details[open]");
        var next = statusCard();
        if (open && next.querySelector("details")) next.querySelector("details").open = true;
        card.replaceWith(next);
      }).catch(function () {});
    }, 5000);
  }

  function unmountPage(el) {
    if (P.root !== el) return;     // another mount already took over
    P.root = null;
    clearInterval(P.timer);
  }

  // ------------------------------------------------------- react pieces
  function registerAll() {
    var PA = window.PluginApi;
    if (!PA || !PA.React) return false;
    var React = PA.React;
    var e = React.createElement;

    // the settings: a page of its own (direct link) and embedded in Stash's settings
    function Page(p) {
      var ref = React.useRef(null);
      React.useEffect(function () {
        var el = ref.current;
        if (el) mountPage(el, p.embedded);
        return function () { unmountPage(el); };
      }, []);
      return e("div", { ref: ref, className: p.embedded ? "bs-page bs-embedded" : "bs-page container-fluid" });
    }
    PA.register.route(ROUTE, function () { return e(Page, { embedded: false }); });

    // Settings > Plugins > Beta Safe. The original rows get their own component, so their
    // hooks never mix with ours.
    function Original(p) { return p.next.apply(null, p.args); }
    try {
      PA.patch.instead("PluginSettings", function () {
        var args = Array.prototype.slice.call(arguments);
        var next = args.pop();
        if (typeof next !== "function") return null;
        var original = e(Original, { key: "original", next: next, args: args });
        if (!args[0] || args[0].pluginID !== PLUGIN_ID) return original;
        return e(React.Fragment, null, e(Page, { key: "beta-safe", embedded: true }), original);
      });
    } catch (err) { console.warn("Beta Safe: settings patch failed", err); }

    // navbar: one small icon, grey = off, pink = on, yellow = on but the helper is missing
    function NavIcon() {
      var lib = PA.libraries || {};
      var solid = lib.FontAwesomeSolid || {};
      var icon = solid.faShieldHalved || solid.faShieldAlt || solid.faShield;
      var FA = lib.ReactFontAwesome && lib.ReactFontAwesome.FontAwesomeIcon;
      return FA && icon ? e(FA, { icon: icon }) : e("span", { className: "bs-dot" });
    }
    function Toggle() {
      var st = React.useState(0);
      React.useEffect(function () {
        var fn = function () { st[1](function (x) { return x + 1; }); };
        listeners.push(fn);
        return function () { listeners = listeners.filter(function (f) { return f !== fn; }); };
      }, []);
      var on = isOn();
      var warn = on && helper.checked && !helper.present;
      var title = (on ? (warn ? "Beta Safe is on, but this page does not come from the helper: only a blur protects it" :
        "Beta Safe is on - click to show originals") : "Beta Safe is off - click to censor") +
        "\nSettings: right-click, or Settings > Plugins > Beta Safe";
      return e("button", {
        type: "button", title: title, "aria-label": "Beta Safe", "aria-pressed": on,
        className: "nav-utility btn minimal bs-toggle " + (warn ? "bs-toggle-warn" : on ? "bs-toggle-on" : "bs-toggle-off"),
        onClick: toggle,
        onContextMenu: function (ev) { ev.preventDefault(); go(ROUTE); }
      }, e(NavIcon));
    }
    try {
      PA.patch.before("MainNavBar.UtilityItems", function (props) {
        return [Object.assign({}, props, { children: [e(Toggle, { key: "beta-safe-toggle" })].concat(props.children || []) })];
      });
    } catch (err) { console.warn("Beta Safe: navbar patch failed", err); }

    // scene player gate
    function Gate(p) {
      var st = React.useState(0);
      var scene = (p.props && p.props.scene) || {};
      var id = scene.id ? String(scene.id) : "";
      // until the helper answered, assume the safe default (blocked)
      var blockStreams = !(helper.status && helper.status.settings) || helper.status.settings.block_streams;
      var blocked = isOn() && id && blockStreams && revealedIds().indexOf(id) < 0;
      React.useEffect(function () {
        var fn = function () { st[1](function (x) { return x + 1; }); };
        listeners.push(fn);
        return function () { listeners = listeners.filter(function (f) { return f !== fn; }); };
      }, []);
      function show() { reveal(id); st[1](function (x) { return x + 1; }); }
      React.useEffect(function () {      // the plugin Remote Control offers the button on the phone, too
        if (blocked) shut = { id: id, show: show };
        return function () { shut = null; };
      }, [blocked, id]);
      // the original player gets its own component, so its hooks never mix with ours
      if (!blocked) return e(Original, { next: p.next, args: p.args });
      return e("div", { className: "bs-gate" },
        e("img", { className: "bs-gate-img", src: scene.paths && scene.paths.screenshot, alt: "" }),
        e("div", { className: "bs-gate-box" },
          e("div", { className: "bs-gate-title" }, "Beta Safe"),
          e("div", null, "The video is hidden while Beta Safe is on."),
          e("button", { className: "btn btn-secondary mt-2", onClick: show }, "Reveal video (uncensored)")));
    }
    var shut = null;
    (window.StashRemoteParts = window.StashRemoteParts || []).push({
      see: function () {                 // not while Stash still shows the last scene and loads the next one
        return shut && location.pathname === "/scenes/" + shut.id && { hint: "The video is hidden while Beta Safe is on.", icon: "hide", do: "show", label: "Reveal (uncensored)" };
      },
      do: function (n) { if (n === "show" && shut) shut.show(); }
    });
    try {
      PA.patch.instead("ScenePlayer", function () {
        // arguments: the original render arguments, then `next`
        var args = Array.prototype.slice.call(arguments);
        var next = args.pop();
        if (typeof next !== "function") return null;
        return e(Gate, { props: args[0], args: args, next: next });
      });
    } catch (err) { console.warn("Beta Safe: scene player patch failed", err); }
    return true;
  }

  function go(path) {
    var PA = window.PluginApi;
    var hist = PA && PA.utils && PA.utils.history;
    if (hist && hist.push) hist.push(path);
    else { window.history.pushState({}, "", path); window.dispatchEvent(new PopStateEvent("popstate")); }
  }

  // --------------------------------------------------------------- boot
  registerAll();
  if (document.body) applyBodyClass();
  else document.addEventListener("DOMContentLoaded", applyBodyClass);
  checkHelper();
})();
