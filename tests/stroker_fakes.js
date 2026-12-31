/* Two machines that do not exist, for tests/test_stroker.py. Loaded into the page before Stash.
 *
 * fake.ossm: the official firmware 1.0.89 as far as streaming needs it: its states, its speed knob, its queue and its planning of a movement
 * (streaming.cpp, streaming_logic.h), with a carriage that can only do what a stepper motor can. Reached through navigator.bluetooth.
 * fake.tcode: an OSR2+ with TCode v0.3. Reached through navigator.serial.
 * Both write down where they were at every moment, so a test can compare that with the script. */
(function () {
  "use strict";
  const enc = new TextEncoder(), dec = new TextDecoder(), now = () => performance.now(), sleep = ms => new Promise(r => setTimeout(r, ms));
  class Events { constructor() { this.l = {}; } addEventListener(n, f) { (this.l[n] = this.l[n] || []).push(f); } removeEventListener(n, f) { this.l[n] = (this.l[n] || []).filter(x => x !== f); } fire(n, e) { (this.l[n] || []).forEach(f => f(e)); } }

  // ------------------------------------------------------------ OSSM
  const O = {
    travel: 200, top: 1000, hard: 50000, knob: 0, knobLimit: true, homed: true, state: "menu.idle", latency: 18, jitter: 12, cut: 0, refuse: false,
    ble: null, speed: 0, stroke: 50, depth: 50, sens: 50, buffer: 100, x: 0, v: 0, target: 0, vmax: 0, acc: 1000, running: false, queue: [], have: null, last: { pos: 0, dir: 0 },
    t: now(), arriving: [], trace: [], heard: [], connected: false, nextSpeed: 0, since: 0
  };
  const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
  function plan(cur, tgt, sec, maxV, maxA) {                 // planMotion() of the firmware, in mm (positive: extended)
    const want = Math.abs(tgt - cur);
    if (want <= 0.05 || sec <= 0.01 || !maxV || !maxA) return null;
    const half = sec / 2, most = Math.min(maxA * half * half, maxV * sec);
    let d = want;
    if (want > most) { d = most - 2; O.shortened++; if (d <= 0.05) return null; tgt = cur + (tgt > cur ? d : -d); }
    const v = Math.min(2 * d / sec, maxV), vt = v * sec, part = Math.max(-(2 * d - 2 * vt) / vt, 0.01);
    return { v, a: Math.min(v / (sec * part / 2), maxA), tgt };
  }
  O.shortened = 0; O.late = 0;
  function state(s) { O.state = s; O.since = O.t; }
  function command(text) {
    O.heard.push([Math.round(O.t), text]);
    const [k, a, b] = text.split(":");
    if (k === "stream") { if (O.queue.length >= 64) O.queue.shift(); O.queue.push({ pos: clamp(+a, 0, 100), ms: +b }); return; }
    if (k === "set") { if (a === "speed") O.ble = clamp(+b, 0, 100); else if (a === "stroke") O.stroke = +b; else if (a === "depth") O.depth = +b; else if (a === "sensation") O.sens = +b; else if (a === "buffer") O.buffer = +b; return; }
    if (k === "go" && a === "menu") { if (!/^homing/.test(O.state)) { state("menu.idle"); O.running && halt(); } return; }
    if (k === "go" && a === "streaming" && O.state === "menu.idle") { if (O.refuse) return; O.homed ? enter() : state("homing.forward"); }
  }
  function enter() {
    if (O.knobLimit && O.knob >= 1) return state("streaming.preflight");
    O.speed = 0; O.ble = null; O.stroke = 50; O.depth = 50; O.sens = 50; O.queue = []; O.have = null; O.last = { pos: 0, dir: 0 }; O.nextSpeed = O.t + 100;
    state("streaming.idle");
  }
  function halt() { O.acc = Math.max(O.acc, O.hard * Math.max(O.sens, 1) / 100); O.braking = true; }
  function ms1() {                                           // one millisecond
    O.t++;
    while (O.arriving.length && O.arriving[0].t <= O.t) command(O.arriving.shift().text);
    if (O.state === "homing.forward" && O.t - O.since > 900) state("homing.backward");
    if (O.state === "homing.backward" && O.t - O.since > 900) { O.homed = true; O.x = 0; state("menu.idle"); }
    if (O.state === "streaming.preflight" && O.knob < 1) enter();
    if (O.state === "streaming.idle") {
      if (O.t >= O.nextSpeed) { O.nextSpeed = O.t + 40; O.speed = O.ble === null ? O.knob : O.knobLimit ? O.knob * O.ble / 100 : O.ble; }      // the loop of the display sets the speed
      const zero = O.speed < 1;
      if (zero && O.running && !O.braking) halt();
      if (!O.have) O.have = O.queue.shift() || null;
      if (O.have) {
        const delta = O.have.pos - O.last.pos, dir = delta ? Math.sign(delta) : O.last.dir;
        if (dir === O.last.dir || !O.running) {
          const q = O.have; O.have = null; O.last = { pos: q.pos, dir };
          const win = O.travel * O.depth / 100 * O.stroke / 100, tgt = clamp((1 - q.pos / 100) * win + O.travel * O.depth / 100 - win, 0, O.travel);
          const m = plan(O.x, tgt, q.ms / 1000, zero ? 0 : O.top * O.speed / 100, O.hard * O.sens / 100);
          if (m) { O.acc = O.running ? Math.max(O.acc, m.a) : m.a; O.vmax = m.v; O.target = m.tgt; O.running = true; O.braking = false; O.moves = (O.moves || 0) + 1; }
        }
      }
    } else if (O.running && !O.braking) halt();
    if (O.running) for (let i = 0; i < 4; i++) {              // the carriage
      const dt = 0.00025, left = O.target - O.x, dir = Math.sign(left) || 1, stop = O.v * O.v / 2 / O.acc;
      if (O.braking) { const s = Math.sign(O.v); O.v -= s * O.acc * dt; if (!s || Math.sign(O.v) !== s) { O.v = 0; O.running = O.braking = false; } }
      else if (O.v * dir < 0) O.v += dir * O.acc * dt;
      else if (stop >= Math.abs(left)) { O.v -= dir * O.acc * dt; if (O.v * dir < 0) O.v = 0; }
      else if (Math.abs(O.v) < O.vmax) O.v = dir * Math.min(O.vmax, Math.abs(O.v) + O.acc * dt);
      else O.v = dir * Math.max(O.vmax, Math.abs(O.v) - O.acc * dt);
      O.x += O.v * dt;
      if (!O.braking && Math.abs(O.target - O.x) < 0.02 && Math.abs(O.v) < O.acc * 0.002) { O.x = O.target; O.v = 0; O.running = false; break; }
      if (!O.running) break;
    }
    if (O.t % 4 < 1) O.trace.push([O.t, 1 - O.x / O.travel]);
  }
  O.run = function () { const end = now(); if (end - O.t > 20000) O.t = end - 20000; while (O.t < end) ms1(); };
  O.json = () => JSON.stringify({ timestamp: Math.round(O.t), state: O.state, speed: Math.trunc(O.speed), stroke: O.stroke, sensation: O.sens, depth: O.depth, buffer: O.buffer, pattern: 0, position: +(-O.x).toFixed(2), sessionId: "00000000-0000-0000-0000-000000000000", firmwareProvenanceId: "" });
  const view = text => new DataView(enc.encode(text).buffer);
  function characteristic(id) {
    const c = new Events(); let busy = false;
    c.uuid = id; c.value = null;
    async function op(fn) {                                  // like Chromium: one request at a time
      if (!O.connected) throw new DOMException("GATT Server is disconnected.", "NetworkError");
      if (O.gatt) { O.clash = (O.clash || 0) + 1; throw new DOMException("GATT operation already in progress.", "NetworkError"); }
      O.gatt = true;
      try { await sleep(O.latency + O.jitter * Math.random()); if (!O.connected) throw new DOMException("GATT Server disconnected", "NetworkError"); return fn(); } finally { O.gatt = false; }
    }
    c.readValue = () => op(() => { O.run(); return (c.value = view(id.includes("-2000-") ? O.json() : String(O.knobLimit))); });
    c.writeValueWithoutResponse = c.writeValueWithResponse = c.writeValue = data => { const text = dec.decode(data), at = now() + O.latency + O.jitter * Math.random(); return op(() => { O.run(); if (id.includes("-1010-")) O.knobLimit = text === "true"; else { O.arriving.push({ t: Math.max(at, O.t), text }); O.run(); } }); };
    c.startNotifications = async () => {
      let print = "", beat = 0;
      const timer = setInterval(() => {
        if (!O.connected) return clearInterval(timer);
        O.run();
        const p = [O.state, Math.trunc(O.speed), O.stroke, O.sens, O.depth].join(":");
        if (p === print && O.t - beat < 1000) return;
        print = p; beat = O.t; c.value = view(O.cut ? O.json().slice(0, O.cut) : O.json()); c.fire("characteristicvaluechanged", { target: c });
      }, 15);
      return c;
    };
    return c;
  }
  const device = new Events(); device.name = "OSSM"; device.id = "x";
  const chars = {};
  device.gatt = {
    get connected() { return O.connected; },
    connect: async () => { await sleep(60); O.connected = true; for (const k in chars) delete chars[k]; return { getPrimaryService: async () => ({ getCharacteristic: async u => chars[u] || (chars[u] = characteristic(u)) }) }; },
    disconnect: () => O.drop()
  };
  O.drop = () => { if (!O.connected) return; O.run(); O.connected = false; if (/^streaming/.test(O.state)) { state("menu.idle"); if (O.running) halt(); } device.fire("gattserverdisconnected", { target: device }); };
  const define = (name, value) => Object.defineProperty(navigator, name, { configurable: true, value });

  // ------------------------------------------------------------ OSR2+ with TCode v0.3
  const X = { ax: {}, trace: [], lines: [], asks: 0, mute: false, open: false, bytes: 0, names: { L0: "Up", R0: "Twist", R1: "Roll", R2: "Pitch", V0: "Vibe1" } };
  X.at = (k, t) => { const a = X.ax[k]; return !a ? 0.5 : t >= a.t1 ? a.p1 : a.p0 + (a.p1 - a.p0) * (t - a.t0) / Math.max(1e-6, a.t1 - a.t0); };
  X.line = function (s) {
    const t = now(); X.lines.push([Math.round(t), s]); if (X.lines.length > 40000) X.lines.splice(0, 10000);
    for (const w of s.split(/\s+/)) {
      let m = /^([LRVA]\d)(\d{1,4})(?:I(\d+))?$/.exec(w);
      if (m) { const p0 = X.at(m[1], t), p1 = +m[2] / Math.pow(10, m[2].length); X.ax[m[1]] = { p0, p1: Math.min(1, p1 * (m[2].length === 4 ? 10000 / 9999 : 1)), t0: t, t1: t + (+m[3] || 0) }; X.trace.push([m[1], t, p0, X.ax[m[1]].p1, X.ax[m[1]].t1]); }
      else if (w === "DSTOP") { for (const k in X.ax) { const p = X.at(k, t); X.ax[k] = { p0: p, p1: k[0] === "V" ? 0 : p, t0: t, t1: t }; X.trace.push([k, t, p, X.ax[k].p1, t]); } X.stops = (X.stops || 0) + 1; }
      else if (/^D[012]$/.test(w) && !X.mute) { X.asks++; X.say(w === "D1" ? "TCode v0.3\r\n" : w === "D0" ? "OSR2-ESP32\r\n" : Object.keys(X.names).map(k => k + " 0 9999 " + X.names[k] + "\r\n").join("")); }
      else if (w && !/^D[012]$/.test(w)) X.bad = (X.bad || []).concat(w);
    }
  };
  const port = new Events();
  port.getInfo = () => ({ usbVendorId: 0x1a86, usbProductId: 0x7523 });
  port.open = async o => {
    if (X.open) throw new DOMException("The port is already open.", "InvalidStateError");
    if (X.taken) throw new DOMException("Failed to open serial port.", "NetworkError");
    X.open = true; X.baud = o.baudRate; let rest = "";
    port.readable = new ReadableStream({ start(c) { X.say = s => { const b = enc.encode(s); c.enqueue(b.slice(0, 5)); c.enqueue(b.slice(5)); }; X.pull = () => c.error(new DOMException("The device has been lost.", "NetworkError")); } });
    port.writable = new WritableStream({ write(b) { X.bytes += b.length; rest += dec.decode(b); const a = rest.split("\n"); rest = a.pop(); a.forEach(X.line); } });
  };
  port.close = async () => { if (port.writable.locked || port.readable.locked) throw new TypeError("streams are locked"); X.open = false; };
  X.port = port;

  window.fake = { ossm: O, tcode: X, device, install() {
    define("bluetooth", { requestDevice: async o => { O.asked = o; return device; } });
    define("serial", Object.assign(new Events(), { getPorts: async () => X.known ? [port] : [], requestPort: async () => { X.chosen = (X.chosen || 0) + 1; return port; } }));
  } };
  if (!window.noFakes) window.fake.install();
})();
