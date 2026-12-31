/* Stroker - remote: the phone (or any other browser that has Stash open) controls the browser that has the machines.
 *
 * Both only know Stash. They find each other through its live log: a harmless look-up with our message as search text becomes a trace line,
 * and Stash sends such lines to every page that asked for them (they are in no log file). With that they agree on a direct connection between
 * the two browsers (WebRTC). If the network does not allow one, the commands take the way through the log, up to a second late. What must not
 * wait (stop, pause, "I'm close") also becomes the name of a task, because Stash announces a new task at once.
 *
 * A message counts only with a random word from the settings of the plugin in it, which nobody can read without being logged in to Stash. */
(function () {
  "use strict";
  var S = window.Stroker, E = S.engine, T = S.T, word = "", me = some();
  var R = S.remote = { on: false, peers: {}, view: null, link: "", guests: 0 };
  var subs = null, retry = 0, wanted = 0, seen = {}, plain = false;
  function nothing() {}

  // ------------------------------------------------------------ the way through Stash's log
  function pack(o) { return btoa(unescape(encodeURIComponent(JSON.stringify(o)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
  function unpack(s) { return JSON.parse(decodeURIComponent(escape(atob(s.replace(/-/g, "+").replace(/_/g, "/"))))); }
  function take(text) {                                     // a line of the log or the name of a task: is it a message for us?
    var mark = "stk1:" + word + ":", x = word ? text.lastIndexOf(mark) : -1, o;
    if (x < 0) return;
    try { o = unpack(/^[\w-]+/.exec(text.slice(x + mark.length))[0]); } catch (e) { return; }
    if (o && fresh(o.i) && o.f !== me && (!o.t || o.t === me)) hear(o);
  }
  function fresh(id) { if (seen[id]) return false; seen[id] = 1; return true; }              // the same message can come on several ways
  function listen(more) {
    wanted += more;
    if (wanted > 0 && !subs) {
      var A = window.PluginApi;
      clearTimeout(retry);
      subs = [["Log", "loggingSubscribe { message }", function (d) { (d.loggingSubscribe || []).forEach(function (l) { take(l.message); }); }],
        ["Tasks", "jobsSubscribe { type job { description } }", function (d) { var j = d.jobsSubscribe; if (j && j.type === "ADD") take(j.job.description); }]].map(function (x) {
        return A.utils.StashService.getClient().subscribe({ query: A.libraries.Apollo.gql("subscription Stroker" + x[0] + " { " + x[1] + " }") }).subscribe(function (m) { x[2](m.data || {}); }, function () {
          deaf(); clearTimeout(retry);
          if (wanted > 0) retry = setTimeout(function () { listen(0); }, 3000);
        });
      });
    } else if (wanted <= 0) deaf();
  }
  function deaf() { var a = subs || []; subs = null; a.forEach(function (x) { x.unsubscribe(); }); }
  /* Our own line comes back to us, too. If it does not, this Stash writes its look-ups differently, and a line of our own plugin takes its place. */
  function send(kind, data, to, fast, id) {
    var o = { i: id || some(), f: me, t: to || "", k: kind, d: data }, text = "stk1:" + word + ":" + pack(o);
    if (!word) return;
    function slow() { S.ask({ op: "say", m: text }).catch(nothing); }
    if (fast) S.gql("mutation($i: ID!, $d: String, $a: Map) { runPluginTask(plugin_id: $i, description: $d, args_map: $a) }", { i: "stroker", d: text, a: { op: "say", m: text } }).then(function (d) {
      setTimeout(function () { S.gql("mutation($j: ID!) { stopJob(job_id: $j) }", { j: d.runPluginTask }).catch(nothing); }, 1500);      // it has done its work, also if it still waits behind a scan
    }).catch(nothing);
    if (plain) { if (!fast) slow(); return; }
    S.gql("query StrokerSay($h: String) { findSceneByHash(input: { checksum: $h }) { id } }", { h: text }).catch(nothing);
    if (!fast) setTimeout(function () { if (subs && !seen[o.i]) { plain = true; slow(); } }, 2500);
  }
  function some() { return Math.random().toString(36).slice(2, 10); }
  function gathered(pc) {
    return new Promise(function (ok) {
      if (pc.iceGatheringState === "complete") return ok();
      pc.addEventListener("icegatheringstatechange", function () { if (pc.iceGatheringState === "complete") ok(); });
      setTimeout(ok, 2500);
    });
  }

  // ------------------------------------------------------------ this browser has the machines
  var guests = {}, pushing = 0;
  R.serve = function (on) {
    if (R.on === on) return;
    R.on = on; listen(on ? 1 : -1);
    try { localStorage.setItem("stroker-remote", on ? "1" : ""); } catch (e) { /* private window */ }
    clearInterval(pushing);
    if (on) { pushing = setInterval(push, 100); E.word(true).then(function (w) { word = w; if (R.on) send("here", card()); }).catch(function (e) { E.note = e.message; R.serve(false); }); }
    else { Object.keys(guests).forEach(bye); send("gone", null); }
    E.changed();
  };
  function card() { return { name: R.name(), machines: E.devices.map(function (d) { return d.driver.name; }).join(" + ") }; }
  R.name = function () { return S.support().name + (/Windows/.test(navigator.userAgent) ? T(" on Windows", " unter Windows") : /Android/.test(navigator.userAgent) ? T(" on Android", " unter Android") : /Mac OS/.test(navigator.userAgent) ? T(" on a Mac", " auf einem Mac") : ""); };
  function bye(id) { var g = guests[id]; delete guests[id]; if (g && g.pc) g.pc.close(); R.guests = Object.keys(guests).length; E.changed(); }
  function push() {
    var now = performance.now(), text;
    Object.keys(guests).forEach(function (id) {
      var g = guests[id], direct = g.ch && g.ch.readyState === "open";
      if (now - g.heard > 13000) {
        bye(id);
        if (E.options.remoteStop && E.run && !R.guests) { E.do("pause"); E.note = T("Paused, because the phone is gone.", "Angehalten, weil das Handy weg ist."); }
        return;
      }
      if (now - g.sent < (direct ? 90 : 1200)) return;
      text = JSON.stringify(E.state());
      if (direct) { if (g.ch.bufferedAmount < 60000) g.ch.send(text); g.sent = now; }
      else if (!g.trying || now - g.trying > 6000) { if (text.replace(/"(x|done|real)":[\d.]+/g, "") !== g.last || now - g.sent > 5000) { g.last = text.replace(/"(x|done|real)":[\d.]+/g, ""); g.sent = now; send("state", JSON.parse(text), id); } }
    });
  }
  function order(g, x) { g.heard = performance.now(); if (x && x.n) E.do(x.n, x.v); }
  async function welcome(id) {
    if (guests[id]) bye(id);
    var g = guests[id] = { heard: performance.now(), sent: 0, trying: performance.now() };
    R.guests = Object.keys(guests).length; E.changed();
    try {
      g.pc = new RTCPeerConnection({ iceServers: [] });
      g.ch = g.pc.createDataChannel("stroker");
      g.ch.onmessage = function (e) { try { var x = JSON.parse(e.data); if (!x.i || fresh(x.i)) order(g, x); } catch (z) { /* not ours */ } };
      await g.pc.setLocalDescription(await g.pc.createOffer());
      await gathered(g.pc);
      if (guests[id] === g) send("offer", g.pc.localDescription.sdp, id);
    } catch (e) { g.trying = 0; }
  }

  // ------------------------------------------------------------ this browser is the remote control
  var host = null, pc = null, ch = null, state = null, last = 0, keeper = 0, looking = 0;
  /* Is there a browser with machines? */
  R.look = function (on) {
    if (on === !!looking) return;
    clearInterval(looking); looking = 0;
    listen(on ? 1 : -1);
    if (!on) return;
    R.peers = {};
    function ask() {
      if (!word) return E.word(false).then(function (w) { word = w; if (w && looking) ask(); }).catch(nothing);
      var now = performance.now(), k; for (k in R.peers) if (now - R.peers[k].t > 11000 && k !== host) { delete R.peers[k]; E.changed(); } if (!host) send("hello", null);
    }
    setTimeout(ask, 400);
    looking = setInterval(ask, 4000);
  };
  R.join = function (id) {
    R.leave();
    host = id; last = performance.now(); state = null;
    listen(1);
    R.link = "wait";
    R.view = {
      state: function () { return state; }, name: (R.peers[id] || {}).name,
      do: function (n, v) {
        var id = some(), open = ch && ch.readyState === "open";
        if (open) ch.send(JSON.stringify({ i: id, n: n, v: v }));
        if (!open || n === "stop" || performance.now() - last > 1200) send("do", { n: n, v: v }, host, /^(stop|start|pause|close)$/.test(n), id);       // the emergency stop takes every way there is
      },
      position: function (dev) { var d = state && state.devices.filter(function (y) { return y.id === dev; })[0]; return d ? d.x : 0.5; }
    };
    send("join", null, id);
    keeper = setInterval(function () {
      var quiet = performance.now() - last, was = R.link;
      if (ch && ch.readyState === "open") ch.send("{}"); else send("do", {}, host);
      R.link = quiet > 9000 ? "lost" : !state ? "wait" : ch && ch.readyState === "open" ? "direct" : "slow";
      if (R.link === "lost" && performance.now() - (R.again || 0) > 5000) { R.again = performance.now(); send("join", null, host); }
      if (was !== R.link) E.changed();
    }, 3000);
    E.changed();
  };
  R.leave = function () {
    if (!host) return;
    send("bye", null, host);
    clearInterval(keeper); listen(-1); close();
    host = R.view = state = null; R.link = "";
    E.changed();
  };
  function close() { if (pc) pc.close(); pc = ch = null; }
  function got(s) { state = s; last = performance.now(); if (R.link !== "direct" || !(ch && ch.readyState === "open")) R.link = ch && ch.readyState === "open" ? "direct" : "slow"; E.changed(); }
  async function answer(sdp) {
    try {
      close();
      var c = pc = new RTCPeerConnection({ iceServers: [] });
      c.ondatachannel = function (e) {
        var x = e.channel;
        x.onopen = function () { if (pc === c) ch = x; };
        x.onmessage = function (m) { if (pc === c) { ch = x; got(JSON.parse(m.data)); } };
        x.onclose = function () { if (ch === x) ch = null; };
      };
      await c.setRemoteDescription({ type: "offer", sdp: sdp });
      await c.setLocalDescription(await c.createAnswer());
      await gathered(c);
      if (pc === c) send("answer", c.localDescription.sdp, host);
    } catch (e) { /* then the slow way */ }
  }

  function hear(o) {
    var g = guests[o.f];
    if (R.on) {
      if (o.k === "hello") send("here", card(), o.f);
      else if (o.k === "join") welcome(o.f);
      else if (o.k === "answer" && g && g.pc && g.pc.signalingState === "have-local-offer") g.pc.setRemoteDescription({ type: "answer", sdp: o.d }).catch(nothing);
      else if (o.k === "do" && g) order(g, o.d);
      else if (o.k === "bye") bye(o.f);
    }
    if (o.k === "here" && looking) { R.peers[o.f] = { name: o.d.name, machines: o.d.machines, t: performance.now() }; E.changed(); }
    else if (o.k === "gone") { delete R.peers[o.f]; if (o.f === host) R.leave(); E.changed(); }
    else if (o.f === host && o.k === "offer") answer(o.d);
    else if (o.f === host && o.k === "state") got(o.d);
  }
  window.addEventListener("pagehide", function () { if (host) R.leave(); });
})();
