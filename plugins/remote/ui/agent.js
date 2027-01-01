/* Remote Control - inside of Stash. It opens pages without a reload, knows Stash's queue, opens the image viewer and has the buttons:
 * the way to the two pages of the plugin in the menu, "Play on the TV" in the player, and what the phone shows instead of a player. */
(function () {
  "use strict";
  var P = window.PluginApi, R = window.StashRemote;
  if (!P || !R || R.agent) return;
  var A = R.agent = { page: null, ready: false }, S = R.screen, T = R.T, React = P.React, e = React.createElement, Router = P.libraries.ReactRouterDOM, FA = P.libraries.FontAwesomeSolid, Icon = P.libraries.ReactFontAwesome.FontAwesomeIcon, B = P.libraries.Bootstrap;
  var tv = null, phone = null;
  try { if (window.parent !== window) { tv = window.parent.StashRemoteTV || null; phone = window.parent.StashRemotePhone || null; } } catch (x) { /* a frame of somebody else */ }
  R.load().then(function () { if (!tv && !phone && R.keep("tabs")) A.tabs(true); }, function () { });

  // ------------------------------------------------------------ for the receiver
  function go(path, instead) { if (/^\/plugin\//.test(path)) location.href = path; else if (instead) A.his.replace(path); else A.his.push(path); }
  A.go = go;
  A.fresh = function (o) {
    var c = P.utils.StashService.getClient(), G = P.GQL;
    if (o.scene) c.query({ query: G.FindSceneDocument, variables: { id: String(o.scene) }, fetchPolicy: "network-only" }).catch(function () { });
    if (o.image) c.query({ query: G.FindImageDocument, variables: { id: String(o.image) }, fetchPolicy: "network-only" }).catch(function () { });
  };
  /* Stash's own image viewer with the pictures of a filter: {filter, q, sort, dir, start} */
  A.images = function (o) {
    var per = 40, mine = A.images.n = (A.images.n || 0) + 1;
    function load(page, at) {
      R.gql("query RemoteImages($f: FindFilterType, $i: ImageFilterType) { findImages(filter: $f, image_filter: $i) { count images { id title rating100 o_counter paths { thumbnail preview image } visual_files { ... on ImageFile { path width height } ... on VideoFile { path width height video_codec } } galleries { id title files { path } folder { path } } } } }",
        { f: { page: page, per_page: per, q: o.q || "", sort: o.sort || "path", direction: o.dir || "ASC" }, i: o.filter || {} }).then(function (d) {
        var n = d.findImages.count, pages = Math.ceil(n / per);
        if (mine !== A.images.n || !n) return;
        A.show({
          images: d.findImages.images, isLoading: false, showNavigation: false, page: page, pages: pages, pageSize: per, totalCount: n, initialIndex: at, chapters: [], slideshowEnabled: false, slideshowAutostart: false,
          pageCallback: pages > 1 ? function (x) { var p = x.page || page + (x.direction || 1); load(p < 1 ? pages : p > pages ? 1 : p); } : undefined
        });
      }).catch(function (x) { S.host && S.host.say("image", x.message); });
    }
    load(Math.floor((o.start || 0) / per) + 1, (o.start || 0) % per);
  };
  P.patch.before("ScenePage", function (props) { A.page = props; return Array.prototype.slice.call(arguments); });

  // ------------------------------------------------------------ a normal page of Stash as the TV (only if switched on, and only the tab one looks at)
  A.tabs = function (on) {
    if (!on) { document.removeEventListener("visibilitychange", look); return S.stop(); }
    S.listen(document);
    document.addEventListener("visibilitychange", look);
    look();
  };
  function look() {
    var v = S.video(window), o = R.overlay(), id;
    if (document.hidden && !(v && !v.get("paused"))) return S.stop();
    if (S.on) return;
    try { id = sessionStorage.getItem("rmt-id") || R.some(); sessionStorage.setItem("rmt-id", id); } catch (x) { id = R.some(); }
    S.start({ id: id, shell: false, win: function () { return window; }, go: function (p, i) { if (p.indexOf(S.TV) === 0) location.href = R.base + "tv.html#" + p; else go(p, i); }, say: o.say, dark: o.dark, ring: o.ring, point: o.point });
  }

  // ------------------------------------------------------------ in the menu
  function here() {                                         // the page one is on, a video with the place it is at
    var v = S.video(window), q = new URLSearchParams(location.search);
    if (!/^\/scenes\/\d+/.test(location.pathname) || !v || !(v.get("currentTime") > 0)) return location.pathname + location.search;
    q.set("t", Math.floor(v.get("currentTime"))); q.set("autoplay", "true");
    return location.pathname + "?" + q.toString();
  }
  function Entry() {
    var title = T("Remote control: use the phone for this screen", "Fernbedienung: diesen Bildschirm mit dem Handy steuern");
    A.his = Router.useHistory(); A.show = P.hooks.useLightbox(); A.ready = true;
    if (phone) return null;
    return e("a", { className: "nav-utility rmt-entry nav-link", href: R.phone() ? R.base : R.base + "tv.html", title: title, onClick: function (x) {
      if (tv) { x.preventDefault(); tv.menu(); } else if (!R.phone() && !x.ctrlKey && !x.metaKey) { x.preventDefault(); location.href = R.base + "tv.html#" + here(); }
    } }, e(B.Button, { className: "minimal d-flex align-items-center h-100", as: "span", title: title }, e(Icon, { icon: FA.faMobileScreenButton || FA.faMobileAlt || FA.faMobile, className: tv ? "rmt-on" : "" })));
  }
  P.patch.before("MainNavBar.UtilityItems", function (props) { return [Object.assign({}, props, { children: [e(Entry, { key: "remote" })].concat(props.children || []) })]; });

  /* /remote: the quiet page on the TV; elsewhere it leads to the right page of the plugin. */
  function Idle() {
    var s = React.useState(0), d = new Date();
    React.useEffect(function () {
      if (!tv) { location.replace(R.phone() || phone ? R.base : R.base + "tv.html"); return; }
      var t = setInterval(function () { s[1](function (x) { return x + 1; }); }, 5000);
      return function () { clearInterval(t); };
    }, []);
    if (!tv) return null;
    var min = d.getHours() * 60 + d.getMinutes();
    return e("div", { className: "rmt-idle" }, e("div", { style: { transform: "translate(" + (min * 7 % 40 - 20) + "vw," + (min * 11 % 40 - 20) + "vh)" } },       // elsewhere every minute, for screens that remember
      e("b", null, d.getHours() + ":" + ("0" + d.getMinutes()).slice(-2)), e("span", null, T("Pick something on the phone", "Such am Handy etwas aus"))));
  }
  P.register.route("/remote", Idle);

  // ------------------------------------------------------------ "Play on the TV" from any other browser
  /* Looks for TVs, takes the one that was used last, or the only one. */
  function send(name, value) {
    var L = R.link, found = {}, known = R.keep("tv") || {}, old = L.on.tv, me = "s" + R.some();
    if (S.on) return Promise.reject(new Error(T("This page is a TV itself.", "Diese Seite ist selbst ein Fernseher.")));
    L.on.tv = function (d, from) { found[from] = d; };
    return L.start(me).then(function () {
      return new Promise(function (ok, no) {
        var n = 0, wait = 0, t = setInterval(function () {
          if (!L.up && ++wait < 100) return;                // still connecting
          var ids = Object.keys(found), id = ids.filter(function (x) { return x === known.id; })[0] || ids.filter(function (x) { return found[x].name === known.name; })[0] || (n > 6 && ids[0]);
          if (n === 1 || n === 5) L.send("hi");
          if (id) { clearInterval(t); L.send("do", { n: name, v: value }, id); setTimeout(function () { ok(found[id].name); }, 250); }
          else if (++n > 25 || wait > 99) { clearInterval(t); no(new Error(T("No TV found. Open Stash there and click the phone in the menu.", "Kein Fernseher gefunden. Öffne dort Stash und klick im Menü auf das Handy."))); }
        }, 100);
      });
    }).then(function (x) { done(); return x; }, function (x) { done(); throw x; });
    function done() { L.on.tv = old; setTimeout(function () { if (!S.on) L.stop(); }, 1500); }
  }
  A.send = send;
  function Cast(p) {
    var toast = P.hooks.useToast();
    React.useEffect(function () {
      if (tv || phone || !R.keep("tv")) return;
      var v, bar, b, t = setInterval(function () {
        v = S.video(window); bar = v && v.js && v.el.querySelector(".vjs-control-bar");
        if (!bar || bar.querySelector(".rmt-cast")) return;
        b = R.h("button", { type: "button", cls: "vjs-control vjs-button rmt-cast", title: T("Play on the TV", "Auf dem Fernseher abspielen"), onclick: function () {
          var id = S.sceneOf(window), v = S.video(window), q = new URLSearchParams(location.search).getAll("qs"), k = q.indexOf(id);
          send("open", { id: id, t: Math.floor(v.get("currentTime") || 0), ids: k >= 0 ? q.slice(k + 1) : undefined }).then(function (name) { v.pause(); toast.success(T("Plays on: ", "Läuft auf: ") + name); }, function (x) { toast.error(x); });
        } }, R.icon("cast"));
        bar.insertBefore(b, bar.querySelector(".vjs-fullscreen-control"));
      }, 700);
      return function () { clearInterval(t); if (b) b.remove(); };
    }, [p.scene && p.scene.id]);
    return null;
  }
  if (!phone) P.patch.after("ScenePlayer", function (props) { return e(React.Fragment, null, arguments[arguments.length - 1], e(Cast, { key: "remote", scene: props.scene })); });
  /* On the phone, inside the page of the remote control, no video starts. */
  else P.patch.instead("ScenePlayer", function (props) {
    var s = props.scene;
    function ask(what) { return function () { phone.take(what, s.id, props.initialTimestamp); }; }
    return e("div", { className: "rmt-take", style: { backgroundImage: "url('" + (s.paths.screenshot || "") + "')" } },
      e(B.Button, { onClick: ask("open") }, T("Play on the TV", "Auf dem Fernseher abspielen")),
      e("div", null, e(B.Button, { variant: "secondary", onClick: ask("next") }, T("Play next", "Als Nächstes")), e(B.Button, { variant: "secondary", onClick: ask("later") }, T("Later", "Später"))));
  });
})();
