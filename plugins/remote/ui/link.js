/* Remote Control - how the phone and the TV talk to each other.
 *
 * Both only know Stash. A message becomes the name of a task of this plugin that does nothing (relay.js, it runs inside Stash and takes a few
 * milliseconds), and Stash tells every page that asked for it about a new task at once, also while a long task is running. That is as fast as a
 * direct connection, works from one network to another and needs no settings in the browser.
 *
 * Messages leave over the connection on which the page also listens, so they never wait until the browser has loaded its pictures. If no answer comes
 * at once (the phone was asleep and the connection is dead), the same message goes the normal way as well. Who gets it twice knows it by its id.
 *
 * A message counts only with a random word from the settings of the plugin in it, which nobody can read without being logged in to Stash. */
(function () {
  "use strict";
  var R = window.StashRemote;
  if (R.link) return;
  var L = R.link = { up: false, me: "", trouble: "", on: {}, change: function () { } };
  var ws = null, wanted = false, again = 0, wait = 500, out = [], going = [], busy = false, seen = {}, gone = {}, waits = {}, tidy = 0, check = 0, doubt = false, answer = {};

  /* Starts listening as `me`. on[kind] = function (data, from) gets the messages. */
  L.start = function (me) {
    L.me = me; wanted = true;
    return R.load().then(function () { L.trouble = ""; open(); }, function (e) { L.trouble = e.message; L.change(); clearTimeout(again); again = setTimeout(function () { if (wanted) L.start(me); }, 4000); });
  };
  L.stop = function () { wanted = false; clearTimeout(again); shut(); };
  /* After the screen of the phone was off, a connection can look alive although it is dead. */
  L.wake = function () { if (!wanted) return; wait = 500; if (!ws) { clearTimeout(again); if (R.word) open(); else L.start(L.me); } else { doubt = true; clearTimeout(check); check = 0; L.send("echo", null, L.me); } };

  function up(on) { if (L.up !== on) { L.up = on; L.change(); } }
  function shut() { var s = ws; ws = null; clearTimeout(check); check = 0; doubt = false; answer = {}; if (s) { s.onclose = s.onmessage = s.onerror = null; try { s.close(); } catch (e) { /* already closed */ } } up(false); }
  function open() {
    clearTimeout(again);
    if (!wanted || ws) return;
    var s;
    try { s = ws = new WebSocket(location.origin.replace(/^http/, "ws") + "/graphql", "graphql-transport-ws"); } catch (e) { return retry(); }
    s.onopen = function () { s.send('{"type":"connection_init"}'); };
    s.onmessage = function (e) {
      var m = JSON.parse(e.data), j;
      if (m.type === "ping") s.send('{"type":"pong"}');
      else if (m.type === "connection_ack") {
        s.send(JSON.stringify({ id: "1", type: "subscribe", payload: { query: "subscription Remote { jobsSubscribe { type job { id description } } }" } }));
        wait = 500;
        setTimeout(function () { if (ws === s) { up(true); pump(); } }, 60);
      } else if (m.id !== "1") { if (answer[m.id]) answer[m.id](m); }
      else if (m.type === "next") { j = m.payload && m.payload.data && m.payload.data.jobsSubscribe; if (j) job(j); }
      else if (m.type === "error" || m.type === "complete") s.onclose();
    };
    s.onclose = s.onerror = function () { if (ws === s) { shut(); retry(); } };
  }
  function retry() {
    if (!wanted) return;
    clearTimeout(again); again = setTimeout(open, wait); wait = Math.min(5000, wait * 1.7);
    R.gql("{ version { version } }").then(function () { L.trouble = ""; L.change(); }, function (e) { L.trouble = R.out ? e.message : R.T("Stash does not answer.", "Stash antwortet nicht."); L.change(); });
  }

  function job(j) {
    if (j.type !== "ADD") { gone[j.job.id] = 1; delete waits[j.job.id]; return; }   // it runs or is over
    var mark = "rmt1:" + R.word + ":", x = R.word && j.type === "ADD" ? j.job.description.indexOf(mark) : -1, o;
    if (x < 0) return;
    try { o = JSON.parse(j.job.description.slice(x + mark.length)); } catch (e) { return; }
    if (!o || !o.i || seen[o.i]) return;
    seen[o.i] = 1;
    if (o.f === L.me) { clearTimeout(check); check = 0; doubt = false; return; }                                      // our own message came back: the connection is alive
    (o.m || []).forEach(function (m) {
      if (m.t && m.t !== L.me) return;
      var f = L.on[m.k];
      if (f) try { f(m.d, o.f); } catch (e) { console.error("Remote:", e); }
    });
  }

  /* Messages leave one after another, so they arrive in order. What comes up while one is on its way goes along with the next.
   * `one`: a newer message with the same name takes the place of one that still waits. */
  L.send = function (kind, data, to, one, must) {
    var m = { k: kind, d: data === undefined ? null : data }, i;
    if (to) m.t = to;
    m.one = one || ""; m.at = Date.now(); m.must = !!must;
    if (one) for (i = 0; i < out.length; i++) if (out[i].one === one && out[i].t === m.t) { out[i] = m; return; }
    out.push(m);
    pump();
  };
  /* For the stop of a machine. It does not wait until an earlier message has got through, and then goes once more in its turn: so it is fast and still the
   * last word. Without a network it is tried again and again. */
  L.now = function (kind, data, to) {
    if (busy && R.word) post([{ k: kind, d: data, t: to, must: true }], R.some() + R.some()).catch(function () { });
    L.send(kind, data, to, "", true);
  };
  L.drop = function (start) { out = out.filter(function (m) { return m.one.indexOf(start) !== 0; }); };                  // what still waits under this name does not leave any more
  L.waiting = function (one) { return out.some(function (m) { return m.one === one; }); };
  function post(all, id) {
    var q = "mutation Remote($d: String) { runPluginTask(plugin_id: \"remote\", description: $d, args_map: {}) }", must = all.some(function (m) { return m.must; });
    var v = { d: "rmt1:" + R.word + ":" + JSON.stringify({ i: id, f: L.me, m: all.map(function (m) { return { k: m.k, d: m.d, t: m.t }; }) }) };
    return new Promise(function (ok, bad) {
      var t = 0;
      function done(j) {
        clearTimeout(t); ok();
        if (gone[j]) { delete gone[j]; return; }
        waits[j] = 1; if (!tidy) tidy = setTimeout(sweep, 300);
      }
      function http() { R.gql(q, v, 8000).then(function (d) { if (answer[id]) doubt = true; done(d.runPluginTask); }, bad); }
      if (!ws || !L.up || doubt) return http();
      answer[id] = function (m) {
        delete answer[id];
        if (m.type === "next" && m.payload && m.payload.data) done(m.payload.data.runPluginTask); else { clearTimeout(t); http(); }
      };
      ws.send(JSON.stringify({ id: id, type: "subscribe", payload: { query: q, variables: v } }));
      if (must) http(); else t = setTimeout(http, 250);
    });
  }
  /* A message that waits behind a long task of Stash has done its work already, so it leaves the queue. One that runs must not be stopped, because Stash
   * writes that into its log as an error, and behind other messages its turn comes in a moment. */
  function sweep() {
    var l = Object.keys(waits), pause = 300;
    tidy = 0;
    if (!l.length) return;
    R.gql("{ jobQueue { id status description } }").then(function (d) {
      var q = {}, long = false;
      (d.jobQueue || []).forEach(function (x) { q[x.id] = x.status; if (x.status !== "READY" && x.description.indexOf("rmt1:") < 0) long = true; });
      l.forEach(function (j) {
        if (q[j] === "READY" && !long) return;
        delete waits[j];
        if (q[j] === "READY") R.gql("mutation Remote($j: ID!) { stopJob(job_id: $j) }", { j: j }).catch(function () { });
      });
    }, function () { pause = 3000; }).then(function () { if (!tidy) tidy = setTimeout(sweep, pause); });
  }
  function pump() {
    if (busy || !out.length || !R.word) return;
    var now = Date.now(), id = R.some() + R.some(), pause = 0;
    going = out.splice(0, 40).filter(function (m) { return now - m.at < (m.must ? 30000 : 6000); });       // an old command must not come as a surprise
    if (!going.length) return pump();
    busy = true;
    post(going, id).then(function () {
      if (ws && L.up && !seen[id] && !check) check = setTimeout(function () { check = 0; shut(); wait = 300; open(); }, doubt ? 1000 : 2500);       // Stash has it, so it has to come back to us as well
      L.trouble = "";
    }, function (e) { L.trouble = e.message; out = going.filter(function (m) { return m.must; }).concat(out); pause = 400; L.change(); }).then(function () {
      var next = function () { busy = false; going = []; pump(); };
      if (pause) setTimeout(next, pause); else next();                                                 // no timer if all is well: they are slow in a tab that nobody sees
    });
    if (Object.keys(seen).length > 3000) seen = {};
    if (Object.keys(gone).length > 3000) gone = {};
  }
  /* The page goes away: one more message, which leaves although the page does not wait for it. */
  L.last = function (kind, data) {
    if (!R.word || !navigator.sendBeacon) return;
    navigator.sendBeacon("/graphql", new Blob([JSON.stringify({ query: "mutation Remote($d: String) { runPluginTask(plugin_id: \"remote\", description: $d, args_map: {}) }",
      variables: { d: "rmt1:" + R.word + ":" + JSON.stringify({ i: R.some() + R.some(), f: L.me, m: [{ k: kind, d: data || null }] }) } })], { type: "application/json" }));
  };
})();
