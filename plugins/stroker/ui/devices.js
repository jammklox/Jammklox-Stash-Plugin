/* Stroker - devices: the ways to a machine (USB, Bluetooth, Wi-Fi) and how it wants to be spoken to.
 *
 * A driver has: kind, name, status ("connecting", "idle", "homing", "knob0", "ready", "error", "lost", "closed"), note (a text for people),
 * change (called when something is new) and
 *   prepare()        gets the machine ready to move. An OSSM may drive through its whole travel for this (homing)
 *   limits(l)        hard limits in the machine itself, if it can do that. l: { lo, hi (0..1), speed, acc, force (0..100) }
 *   go(), halt()     may it move? halt() brakes at once
 *   pace(percent)    a lower speed limit for a while (only OSSM, which plans its strokes itself)
 *   can(now)         ready for a movement right now
 *   stop()           the emergency stop: whatever is still waiting to be sent is thrown away
 *   close()
 * and either move(x, ms, t0) - one command per stroke (OSSM) - or send(values, ms) - many small steps (TCode). */
(function () {
  "use strict";
  var S = window.Stroker = window.Stroker || {}, M = window.StrokerMotion, enc = new TextEncoder(), dec = new TextDecoder();
  S.german = false;
  var T = S.T = function (en, de) { return S.german ? de : en; };
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function nothing() {}

  // ------------------------------------------------------------ what this browser can do
  S.support = function () {
    var ua = navigator.userAgent, b = /Firefox\//.test(ua) ? "firefox" : /OPR\//.test(ua) ? "opera" : /Edg\//.test(ua) ? "edge" : /Chrome\//.test(ua) ? "chrome" : "other";
    return {
      browser: b, name: { firefox: "Firefox", opera: "Opera", edge: "Edge", chrome: "Chrome", other: T("this browser", "dieser Browser") }[b],
      phone: /Android|iPhone|iPad|Mobile/.test(ua), secure: window.isSecureContext, serial: !!navigator.serial, bluetooth: !!(navigator.bluetooth && navigator.bluetooth.requestDevice)
    };
  };

  // ------------------------------------------------------------ the OSSM with its official firmware (streaming mode, only over Bluetooth)
  function ossm(n) { return "522b443a-4f53-534d-" + n + "-420badbabe69"; }
  var OSSM = ossm("0001");

  S.ossm = function (device) {
    var d = { kind: "ossm", name: device.name || "OSSM", status: "connecting", note: "", change: nothing, state: {}, latency: 40, hat: false, win: [0, 1] },
        cmd, info, knob, queue = [], busy = false, sent = {}, want = null, wanted = false, on = false, since = 0, asked = 0, tries = 0, closing = false, reading = false, zero = 0, low = 0, cap = 100, sped = [];

    function set(status, note) { if (d.status !== status || d.note !== note) { d.status = status; d.note = note || ""; d.change(); } }

    // One thing at a time: a second request while one is on its way is an error in Web Bluetooth.
    function pump() {
      if (busy || !queue.length || !cmd) return;
      var x = queue.shift(), p;
      busy = true;
      try { p = x.run ? x.run() : cmd.writeValueWithoutResponse ? cmd.writeValueWithoutResponse(enc.encode(x.text)) : cmd.writeValue(enc.encode(x.text)); } catch (e) { p = Promise.reject(e); }
      p.then(x.done || nothing, function (e) { sent = {}; if (x.fail) x.fail(e); }).then(function () { busy = false; pump(); });
    }
    function say(text, first) { queue[first ? "unshift" : "push"]({ text: text }); pump(); }
    function run(fn) { return new Promise(function (ok, no) { queue.push({ run: fn, done: ok, fail: no }); pump(); }); }
    function drop(re) { queue = queue.filter(function (x) { return !x.text || !re.test(x.text); }); }
    function put(name, value, first) {                     // a setting of the machine, only if it is a new one
      value = Math.round(value);
      if (sent[name] === value) return;
      sent[name] = value;
      if (name === "speed" && value) sped.push({ t: performance.now(), v: value });
      drop(new RegExp("^set:" + name + ":"));
      say("set:" + name + ":" + value, first);
    }

    function heard(view) {
      var s;
      try { s = JSON.parse(dec.decode(view)); } catch (e) {               // cut off: a notification holds less than the whole text
        if (!reading) { reading = true; run(function () { return info.readValue(); }).then(function (v) { reading = false; heard(v); }, function () { reading = false; }); }
        return;
      }
      if (low && s.speed < 1) { low = 0; if (on && want) setTimeout(function () { if (on) d.limits(want); }, 0); }
      else if (low) s.speed = 0;                            // an old report: our 0 has not arrived there yet
      d.state = s; d.hat = !!s.hat;
      if (isFinite(s.position)) d.mm = Math.abs(+s.position);
      if (s.speed > 0) { zero = 0; if (d.status === "ready" && d.note) set("ready"); }
      look();
      d.change();
    }
    /* Leads the machine into its streaming mode. It decides itself what comes on the way: homing, or first the knob to zero. */
    function look() {
      var s = String(d.state.state || ""), now = performance.now();
      if (closing || d.status === "lost") return;
      if (/^streaming(\.idle)?$/.test(s)) {
        if (d.status !== "ready") { sent = {}; sped = []; zero = low = 0; put("buffer", 0); if (want) d.limits(want); set("ready"); }
        wanted = false;
      } else if (/^streaming\.preflight/.test(s)) set("knob0", T("Turn the knob on the OSSM to zero. Then it goes on.", "Dreh den Knopf an der OSSM auf null. Dann geht es weiter."));
      else if (/^homing|^idle/.test(s)) set("homing", T("It measures its travel …", "Sie misst ihren Weg aus …"));
      else if (/^error/.test(s)) { wanted = false; set("error", T("The OSSM reports an error: ", "Die OSSM meldet einen Fehler: ") + (d.state.error || T("look at its display", "schau auf ihr Display"))); }
      else {
        if (d.status === "ready") { on = false; set("idle", T("The OSSM has left the streaming mode.", "Die OSSM hat den Streaming-Modus verlassen.")); }
        else if (!wanted) set("idle", d.note);
        if (wanted && now - asked > 1500) {
          if (++tries > 6) { wanted = false; return set("idle", T("The OSSM does not go into its streaming mode. Is its menu open, and is its firmware 1.0.63 or newer?", "Die OSSM geht nicht in den Streaming-Modus. Ist ihr Menü offen, und ist ihre Firmware 1.0.63 oder neuer?")); }
          asked = now;
          say(/^menu/.test(s) || !s ? "go:streaming" : "go:menu");
        }
      }
    }

    d.open = async function () {
      device.addEventListener("gattserverdisconnected", function () {
        cmd = null; queue = []; busy = false; on = false; wanted = false; sent = {}; low = 0;
        if (!closing) set("lost", T("The connection to the OSSM is gone. It stops by itself.", "Die Verbindung zur OSSM ist weg. Sie hält von selbst an."));
      });
      await d.again();
    };
    d.again = async function () {
      closing = false; d.status = "connecting"; d.note = ""; d.change();
      var server = await device.gatt.connect(), service = await server.getPrimaryService(OSSM), i, t, all = [];
      cmd = await service.getCharacteristic(ossm("1000"));
      info = await service.getCharacteristic(ossm("2000"));
      try { knob = await service.getCharacteristic(ossm("1010")); } catch (e) { knob = null; }
      info.addEventListener("characteristicvaluechanged", function (e) { heard(e.target.value); });
      await info.startNotifications();
      for (i = 0; i < 4; i++) { t = performance.now(); d.first = await info.readValue(); all.push(performance.now() - t); }
      all.sort(function (a, b) { return a - b; });
      d.latency = M.clamp(all[1] / 2 + 8, 10, 120);
      d.status = "idle";
      heard(d.first);
    };
    d.prepare = function (l) {
      want = l; wanted = true; tries = 0; asked = 0;
      if (knob) run(function () { return (knob.writeValueWithResponse || knob.writeValue).call(knob, enc.encode(l.knob ? "true" : "false")); }).catch(nothing);
      look();
    };
    d.limits = function (l) {
      var depth = M.clamp(Math.round((1 - l.lo) * 100), 1, 100), stroke = M.clamp(Math.round(100 * (l.hi - l.lo) / (depth / 100)), 1, 100);
      want = l;
      d.win = [1 - depth / 100, 1 - depth / 100 + depth * stroke / 1e4];
      if (d.status !== "ready") return;
      put("depth", depth); put("stroke", stroke); put("sensation", M.clamp(Math.ceil(l.acc), 1, 100));
      if (d.hat) put("force", l.force === undefined ? 100 : l.force);
      if (on && !low) put("speed", M.clamp(Math.min(l.speed, cap), 1, 100));
    };
    /* The firmware speeds up in the first half of a stroke and slows down in the second one. So a slow start needs a lower limit in the machine, too. */
    d.pace = function (percent) {
      cap = M.clamp(percent, 1, 100);
      if (on && !low && want && sped.length && performance.now() - sped[sped.length - 1].t > 150) put("speed", M.clamp(Math.min(want.speed, cap), 1, 100));
    };
    d.go = function () { if (!on) { on = true; since = performance.now(); if (want) d.limits(want); } };
    /* At speed 0 the machine brakes and throws movements away. It takes a new speed only after a moment, and its reports come late as well. So the
     * next speed waits until it has confirmed the 0, and the next movement until it has confirmed that speed. */
    function brake() { if (sent.speed) low = performance.now(); d.state.speed = 0; on = false; sped = []; }
    d.halt = function () { brake(); drop(/^stream:/); put("speed", 0, true); };
    d.stop = function () { brake(); wanted = false; queue = queue.filter(function (x) { return x.run; }); delete sent.speed; put("speed", 0, true); };
    d.can = function (now) {
      if (d.status !== "ready" || !on || low) return false;
      if (d.state.speed > 0 && now - since > 60) return true;
      if (now - since > 1400 && !zero) { zero = 1; set("ready", T("Turn up the knob on the OSSM.", "Dreh den Knopf an der OSSM auf.")); }
      return false;
    };
    /* What the knob leaves of our speed, 0..1. Its report is a little older than our last speed, so it is compared with the lowest one of the last moments. */
    d.share = function () {
      var now = performance.now();
      if (!on || low || !(d.state.speed > 0) || !sped.length) return 1;
      while (sped.length > 1 && sped[1].t < now - 400) sped.shift();
      return M.clamp(d.state.speed / Math.min.apply(null, sped.map(function (x) { return x.v; })), 0.02, 1);
    };
    d.move = function (x, ms) {
      var p = Math.round(100 * M.clamp((x - d.win[0]) / Math.max(0.01, d.win[1] - d.win[0]), 0, 1));
      drop(/^stream:/);                                     // an old movement that has not even been sent is of no use any more
      say("stream:" + p + ":" + Math.round(M.clamp(ms, 12, 60000)));
    };
    d.tick = function (now) {
      if (wanted && now - asked > 1600) look();
      if (low && now - low > 600) { low = 0; if (on && want) d.limits(want); }              // that report got lost
    };
    d.where = function (travel) { return isFinite(d.mm) ? M.clamp(1 - d.mm / travel, 0, 1) : null; };
    d.close = async function () {
      d.stop(); closing = true;
      await wait(250);
      try { device.gatt.disconnect(); } catch (e) { /* it was gone already */ }
      set("closed");
    };
    return d;
  };

  // ------------------------------------------------------------ TCode: OSR2, OSR2+, SR6 and many others
  S.tcode = function (link, name) {
    var d = { kind: "tcode", name: name, link: link.kind, status: "connecting", note: "", change: nothing, latency: 0, every: link.slow ? 33 : 16, axes: null, version: "" }, on = false, last = {}, closing = false;
    function set(status, note) { d.status = status; d.note = note || ""; d.change(); }
    link.line = function (s) {
      var x = /^([LRVA]\d)\s+\d+\s+\d+\s*(.*)$/.exec(s = s.trim());
      if (x) { d.axes = d.axes || {}; d.axes[x[1]] = x[2]; d.change(); }
      else if (/tcode/i.test(s)) { d.version = s.slice(0, 40); d.change(); }
      else if (s && !d.about && /^[\w .+()-]{3,40}$/.test(s)) d.about = s;
    };
    link.gone = function () { on = false; if (!closing) set("lost", T("The connection is gone. The machine stays where it is.", "Die Verbindung ist weg. Das Gerät bleibt stehen.")); };
    d.open = d.again = async function () {
      closing = false; last = {};
      set("connecting");
      await link.open();
      for (var i = 0; i < 5 && link.asks && !d.version; i++) {            // many boards restart when the port is opened and need a moment
        link.send("D1\n");
        for (var k = 0; k < 8 && !d.version; k++) await wait(100);
      }
      if (link.asks) { link.send("D0\nD2\n"); await wait(150); }
      set("ready", link.asks && !d.version ? T("It does not answer. Is this the right port?", "Es antwortet nicht. Ist das der richtige Anschluss?") : "");
    };
    d.prepare = nothing; d.limits = nothing; d.tick = nothing;
    d.go = function () { on = true; };
    d.halt = function () { on = false; };
    d.stop = function () { on = false; last = {}; link.send("DSTOP\n", true); };
    d.can = function () { return on && d.status === "ready"; };
    d.share = function () { return 1; };
    d.where = function () { return null; };
    /* values: { L0: 0..1, … }, they are reached after ms */
    d.send = function (values, ms) {
      var out = [], k, v;
      for (k in values) {
        v = String(Math.round(9999 * M.clamp(values[k], 0, 1))).padStart(4, "0");
        if (last[k] !== v) { last[k] = v; out.push(k + v + "I" + Math.max(1, Math.round(ms))); }
      }
      if (out.length && !link.send(out.join(" ") + "\n")) last = {};
    };
    d.close = async function () { closing = true; d.stop(); await wait(60); await link.close(); set("closed"); };
    return d;
  };

  /* Text lines over a link. send() says no when the last lines are still waiting: an old position is worth nothing. */
  function serialLink(port) {
    var l = { kind: "usb", asks: true, line: nothing, gone: nothing }, writer, reader, waiting = 0, open = false;
    l.open = async function () {
      await port.open({ baudRate: 115200, bufferSize: 4096 });
      open = true; waiting = 0;
      writer = port.writable.getWriter();
      (async function () {
        var rest = "", r, a;
        try {
          reader = port.readable.getReader();
          while ((r = await reader.read()) && !r.done) {
            rest = (rest + dec.decode(r.value, { stream: true })).slice(-4000);
            a = rest.split(/\r?\n/); rest = a.pop(); a.forEach(function (s) { l.line(s); });
          }
        } catch (e) { /* pulled out: handled below */ }
        try { reader.releaseLock(); } catch (e) { /* never mind */ }
        if (open) { await l.close(); l.gone(); }
      })();
    };
    l.send = function (text, must) {
      if (!open || (waiting > 2 && !must)) return false;
      waiting++;
      writer.write(enc.encode(text)).then(function () { waiting--; }, function () { waiting--; });
      return true;
    };
    l.close = async function () {
      if (!open) return;
      open = false;
      try { writer.releaseLock(); } catch (e) { /* busy: closing ends it */ }
      try { await reader.cancel(); } catch (e) { /* gone already */ }
      try { await port.close(); } catch (e) { /* gone already */ }
    };
    return l;
  }
  function radioLink(device, service, characteristic) {
    var l = { kind: "bluetooth", slow: true, line: nothing, gone: nothing }, ch = null, busy = false, next = null, heard = false;
    function write(text) {
      busy = true;
      (ch.writeValueWithoutResponse ? ch.writeValueWithoutResponse(enc.encode(text)) : ch.writeValue(enc.encode(text))).catch(nothing).then(function () {
        var t = next; busy = false; next = null;
        if (t && ch) write(t);
      });
    }
    l.open = async function () {
      if (!heard) { heard = true; device.addEventListener("gattserverdisconnected", function () { if (ch) { ch = null; l.gone(); } }); }
      ch = await (await (await device.gatt.connect()).getPrimaryService(service)).getCharacteristic(characteristic);
      busy = false; next = null;
    };
    l.send = function (text, must) {
      if (!ch) return false;
      if (!busy) write(text); else if (must) next = text; else return false;
      return true;
    };
    l.close = async function () { ch = null; try { device.gatt.disconnect(); } catch (e) { /* gone already */ } };
    return l;
  }
  function socketLink(host) {
    var l = { kind: "wifi", line: nothing, gone: nothing }, ws = null;
    l.open = function () {
      return new Promise(function (ok, no) {
        var w = new WebSocket("ws://" + host + "/ws"), late = setTimeout(function () { w.close(); no(new Error(T("No answer from ", "Keine Antwort von ") + host)); }, 6000);
        w.onopen = function () { clearTimeout(late); ws = w; ok(); };
        w.onmessage = function (e) { if (typeof e.data === "string") e.data.split("\n").forEach(function (s) { l.line(s); }); };
        w.onerror = function () { clearTimeout(late); no(new Error(T("Cannot reach ", "Nicht erreichbar: ") + host)); };
        w.onclose = function () { if (ws === w) { ws = null; l.gone(); } };
      });
    };
    l.send = function (text, must) { if (!ws || (ws.bufferedAmount > 200 && !must)) return false; ws.send(text); return true; };
    l.close = async function () { var w = ws; ws = null; if (w) w.close(); };
    return l;
  }

  // ------------------------------------------------------------ connecting. Must be called from a click, or the browser does not show its list
  var RADIO = ["ff1b451d-3070-4276-9c81-5dc5ea1043bc", "c5f1543e-338d-47a0-8525-01e3c621359d"], ports = [];         // TCodeESP32
  function answered(x) { try { if (x !== undefined) localStorage.setItem("stroker-port", x ? "1" : ""); return localStorage.getItem("stroker-port"); } catch (e) { return ""; /* private window */ } }
  S.connect = {
    /* The ports that this page may use already. After its start, a browser needs seconds to find them, but a click counts only for a moment. So the panel looks for them as soon as it opens. */
    look: function () { if (navigator.serial) navigator.serial.getPorts().then(function (p) { ports = p; }, nothing); },
    ossm: async function () {
      var d = S.ossm(await navigator.bluetooth.requestDevice({ filters: [{ services: [OSSM] }, { namePrefix: "OSSM" }], optionalServices: [OSSM] }));
      return d;
    },
    /* The port of the last time is taken without asking, but only if a machine has answered there. Otherwise a wrong one would come back every time. */
    usb: async function () {
      var t = performance.now(), port, d, open;
      try { port = answered() && ports.length === 1 ? ports[0] : await navigator.serial.requestPort(); } catch (e) {
        // Firefox refuses pages without https before it has even asked, as long as dom.webserial.gated is on. No person closes a list that quickly
        if (e.name === "NotFoundError" && S.support().browser === "firefox" && performance.now() - t < 400) e = Object.assign(new Error(T("Firefox has refused without asking you. It needs its second setting.", "Firefox hat abgelehnt, ohne dich zu fragen. Es braucht noch die zweite Einstellung.")), { name: "Gated" });
        throw e;
      }
      d = S.tcode(serialLink(port), "OSR2+"); open = d.open;
      d.open = async function () { answered(false); await open(); answered(!!d.version); S.connect.look(); };
      return d;
    },
    radio: async function () {
      var dev = await navigator.bluetooth.requestDevice({ filters: [{ services: [RADIO[0]] }, { namePrefix: "TCODE" }, { namePrefix: "TCode" }], optionalServices: [RADIO[0]] });
      return S.tcode(radioLink(dev, RADIO[0], RADIO[1]), dev.name || "OSR2+");
    },
    wifi: async function (host) { return S.tcode(socketLink(host), "OSR2+"); },
    /* Nothing moves, only the picture on the page: to look around without a machine. */
    demo: async function (kind) {
      var d = { kind: kind, name: T("Try-out", "Probelauf"), demo: true, status: "connecting", note: "", change: nothing, latency: 0, every: 16, win: [0, 1] }, on = false;
      d.open = d.again = async function () { d.status = "ready"; d.change(); };
      d.prepare = d.limits = d.tick = d.move = d.send = nothing;
      d.go = function () { on = true; }; d.halt = d.stop = function () { on = false; }; d.can = function () { return on; };
      d.share = function () { return 1; }; d.where = function () { return null; };
      d.close = async function () { d.status = "closed"; d.change(); };
      return d;
    }
  };
  if (navigator.serial) ["connect", "disconnect"].forEach(function (n) { navigator.serial.addEventListener(n, S.connect.look); });
  /* What went wrong, for people. "" = the person closed the browser's list, that is no error. */
  S.whyNot = function (e) {
    var n = e && e.name, m = String(e && e.message || e);
    if (n === "NotFoundError" || n === "AbortError") return /adapter|bluetooth.*(off|not available)/i.test(m) ? T("Bluetooth is switched off on this computer.", "Bluetooth ist auf diesem Rechner ausgeschaltet.") : "";
    if (n === "NotAllowedError" || n === "SecurityError") return T("The browser does not allow it. Look at the steps for the browser again.", "Der Browser erlaubt es nicht. Schau dir die Schritte für den Browser noch einmal an.");
    if (n === "InvalidStateError") return T("This connection is open already, maybe in another tab.", "Diese Verbindung ist schon offen, vielleicht in einem anderen Tab.");
    if (n === "NetworkError") return T("No connection. Is the machine switched on, and is no other program or phone connected to it?", "Keine Verbindung. Ist das Gerät an, und ist kein anderes Programm oder Handy damit verbunden?");
    return m;
  };
})();
