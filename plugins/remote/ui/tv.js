/* Remote Control - the page for the TV. Stash or Stash TV runs in a frame that fills it, so this page stays the same while the pages change:
 * the phone stays connected, the screen stays full, and one click at the start allows sound for good. */
(function () {
  "use strict";
  var R = window.StashRemote, S = R.screen, L = R.link, T = R.T, h = R.h, frame = document.getElementById("stash"), panel = document.getElementById("panel"), bar = document.getElementById("bar"), over = R.overlay();
  var X = window.StashRemoteTV = { menu: function () { open = !open; draw(); } }, gate = true, open = true, hiding = 0, want = start(), id;

  function start() { var p = location.hash.slice(1); return /^\/(?![\/\\])/.test(p) && p.indexOf(R.base) !== 0 ? p : "/remote"; }
  try { id = sessionStorage.getItem("rmt-tv-id") || R.some(); sessionStorage.setItem("rmt-tv-id", id); } catch (e) { id = R.some(); }

  // ------------------------------------------------------------ the frame
  function go(path, instead) {
    var w = S.win(), a = S.agent(w);
    begin();
    if (a && a.ready && path.indexOf("/plugin/") !== 0) a.go(path, instead);
    else if (w && instead) w.location.replace(path); else if (w) w.location.assign(path); else frame.src = path;
  }
  function look() { var w = S.win(); return w ? w.location.pathname + w.location.search + w.location.hash : ""; }
  frame.addEventListener("load", function () {
    var w = S.win(), d = w && w.document, css, real;
    if (!d || !d.head) return;
    css = d.createElement("style"); css.textContent = "html.rmt-still, html.rmt-still * { cursor: none !important; }"; d.head.appendChild(css);
    ["mousemove", "mousedown", "touchstart"].forEach(function (t) { d.addEventListener(t, moved, { passive: true, capture: true }); });
    S.listen(d);
    d.addEventListener("click", function (e) {              // what would open a new window stays here
      var a = e.target.closest && e.target.closest("a[target=_blank]");
      if (a && a.origin === location.origin) { e.preventDefault(); e.stopPropagation(); go(a.pathname + a.search + a.hash); }
    }, true);
    real = w.open;
    w.open = function (u) { var a = d.createElement("a"); a.href = u || ""; if (u && a.origin === location.origin) { go(a.pathname + a.search + a.hash); return null; } return real.apply(w, arguments); };
    moved();
  });
  function moved(e) {
    if (e && e.isTrusted === false) return;                 // that was the phone
    var w = S.win(), root = w && w.document.documentElement;
    if (e) bar.classList.add("on");
    document.documentElement.classList.remove("rmt-still"); if (root) root.classList.remove("rmt-still");
    clearTimeout(hiding);
    hiding = setTimeout(function () { var w = S.win(); bar.classList.remove("on"); if (w) w.document.documentElement.classList.add("rmt-still"); }, 2500);
  }
  bar.addEventListener("mousemove", moved);

  /* "Back" on the phone must never lead out of this page: below the first page lies an entry that sends one forward again. */
  history.replaceState({ rmt: 0 }, ""); history.pushState({ rmt: 1 }, "");
  window.addEventListener("popstate", function (e) { if (e.state && e.state.rmt === 0) history.forward(); });
  setInterval(function () {
    var w = S.win(), p = look();
    if (p && !gate && p.indexOf("about:") && location.hash.slice(1) !== p) history.replaceState(history.state, "", "#" + p);
    if (w && w.document.title && document.title !== w.document.title) document.title = w.document.title;
  }, 700);

  // ------------------------------------------------------------ start
  function begin(click) {
    if (click) full();
    if (!gate) return;
    gate = false; open = false; draw();
    if (navigator.wakeLock) awake();                        // only with https
    if (look() !== want && want !== "/remote") setTimeout(function () { go(want); want = "/remote"; }, 0);
  }
  function full() { var e = document.documentElement, f = e.requestFullscreen; if (f && !document.fullscreenElement) f.call(e, { navigationUI: "hide" }).catch(function () { }); }
  function awake() { navigator.wakeLock.request("screen").catch(function () { }); }
  document.addEventListener("visibilitychange", function () { if (!document.hidden && !gate && navigator.wakeLock) awake(); });
  S.DO.begin = function () { begin(); };
  X.gate = S.gate = function () { return gate; };
  /* Already full (kiosk mode, F11) and sound is allowed: no click is needed. */
  function free() {
    try { if (navigator.getAutoplayPolicy) return navigator.getAutoplayPolicy("mediaelement") === "allowed"; } catch (e) { /* the other way */ }
    try { var c = new AudioContext(), ok = c.state === "running"; c.close(); return ok; } catch (e) { return false; }
  }

  // ------------------------------------------------------------ the panel: at the start and from the menu
  function tick(key, on, text, then) { return h("label", null, h("input", { type: "checkbox", checked: on, onchange: function (e) { R.keep(key, e.target.checked); if (then) then(e.target.checked); } }), h("span", { text: text })); }
  function draw() {
    var url = location.origin + R.base, near = /^(localhost|127\.|\[::1\])/.test(location.hostname), n = Object.keys(S.phones).length;
    panel.className = open ? gate ? "on" : "on over" : "";
    panel.textContent = "";
    if (open) panel.appendChild(h("div", { cls: "box" },
      h("div", null,
        h("h1", { text: gate ? T("Stash on this screen, the remote in your hand", "Stash auf diesem Bildschirm, die Fernbedienung in der Hand") : T("Remote control", "Fernbedienung") }),
        gate && h("p", { text: T("One click here allows sound and full screen. After that you need only the phone.", "Ein Klick hier erlaubt Ton und Vollbild. Danach brauchst du nur noch das Handy.") }),
        h("button", { cls: "go", id: "go", onclick: function () { if (gate) begin(true); else X.menu(); } }, R.icon(gate ? "play" : "check"), gate ? T("Start", "Los geht's") : T("Close", "Schließen")),
        h("div", { cls: "set" },
          h("label", null, h("span", { text: T("Name of this screen", "Name dieses Bildschirms") }), h("input", { type: "text", maxlength: 40, value: R.keep("name") || "", placeholder: R.device(), oninput: function (e) { R.keep("name", e.target.value.trim() || null); S.renamed(); } })),
          tick("fill", S.fill(), T("Videos fill the window", "Videos füllen das Fenster")),
          h("label", null, h("input", { type: "checkbox", checked: !R.keep("quiet"), onchange: function (e) { R.keep("quiet", e.target.checked ? null : true); } }), h("span", { text: T("Show for a moment what the phone does", "Kurz einblenden, was das Handy macht") })),
          tick("tabs", !!R.keep("tabs"), T("Normal Stash pages in this browser can be controlled, too", "Auch normale Stash-Seiten in diesem Browser lassen sich steuern")))),
      h("div", { cls: "code" }, R.qrSvg(url), h("b", { text: T("Scan with the phone", "Mit dem Handy scannen") }), h("span", { text: url }),
        near && h("span", { cls: "warn", text: T("This address works only on this computer. Open Stash here with its address in the network.", "Diese Adresse geht nur an diesem Computer. Öffne Stash hier mit seiner Adresse im Netzwerk.") }),
        n ? h("span", { cls: "good", text: Object.keys(S.phones).map(function (k) { return S.phones[k].name; }).join(", ") + T(n > 1 ? " are connected" : " is connected", n > 1 ? " sind verbunden" : " ist verbunden") }) : null,
        L.trouble && h("span", { cls: "warn", text: L.trouble })),
      h("div", { cls: "foot" }, h("a", { href: want === "/remote" && !gate ? look() : want === "/remote" ? "/" : want, text: T("Back to the normal page", "Zurück zur normalen Seite") }), h("a", { href: R.base, text: T("Use this device as the remote", "Dieses Gerät als Fernbedienung nehmen") }))));
    if (open) { var b = document.getElementById("go"); if (!panel.contains(document.activeElement)) b.focus({ preventScroll: true }); }
    bar.textContent = "";
    [["phone", T("Phones", "Handys"), X.menu], [document.fullscreenElement ? "small" : "full", document.fullscreenElement ? T("Window", "Fenster") : T("Full screen", "Vollbild"), function () { if (document.fullscreenElement) document.exitFullscreen(); else full(); }],
      ["x", T("Leave", "Verlassen"), function () { location.href = /^\/(remote|plugin\/)/.test(look()) ? "/" : look(); }]].forEach(function (x) { bar.appendChild(h("button", { type: "button", title: x[1], onclick: x[2] }, R.icon(x[0]), x[1])); });
  }
  document.addEventListener("fullscreenchange", draw);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && open && !gate) X.menu(); });
  var shown = "";
  function redraw() { var now = Object.keys(S.phones).join() + "|" + L.trouble; if (now !== shown) { shown = now; if (open) { var a = document.activeElement, t = a && a.type === "text"; if (!t) draw(); } } }
  L.change = redraw;
  R.onout = function () { if (!gate || !open) location.href = "/login?returnURL=" + encodeURIComponent(location.pathname); };

  S.host = { id: id, shell: true, win: function () { return frame.contentWindow; }, go: go, say: over.say, dark: over.dark, ring: over.ring, point: over.point, phones: redraw };
  frame.src = want.indexOf(S.TV) === 0 ? "/remote" : want.replace(/([?&])autoplay=true/, "$1");
  draw();
  S.start(S.host).then(function () { document.documentElement.lang = R.lang; if (open) draw(); R.renew(); });
  if (R.keep("used") && innerHeight >= screen.height - 2 && free()) begin();
  R.keep("used", true);
  window.addEventListener("pagehide", function () { L.last("gone"); });
})();
