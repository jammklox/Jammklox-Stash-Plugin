/* Tests of the arithmetic of the Stroker plugin. No browser, no Stash:
 *
 *     node tests/test_stroker_motion.js
 */
"use strict";
const M = require("../plugins/stroker/ui/motion.js"), assert = require("assert");
let seed = 7;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const near = (a, b, tol, what) => assert(Math.abs(a - b) <= tol, `${what}: ${a} instead of ${b}`);
const tests = {
  "a stroke keeps both limits and arrives in time"() {
    for (let i = 0; i < 3000; i++) {
      const v = 0.3 + 6 * rnd(), a = 1 + 200 * rnd(), d = 0.02 + rnd(), ms = M.least(d, v, a);
      near(M.reach(ms, v, a), d, 1e-6, "reach and least are the same rule");
      const T = ms * (1 + rnd()), n = 400, x = [];
      for (let k = 0; k <= n; k++) x.push(d * M.glide(k / n, d, T, a));
      assert(x[0] === 0 && Math.abs(x[n] - d) < 1e-9);
      const dt = T / 1000 / n;
      for (let k = 1; k <= n; k++) {
        assert(x[k] >= x[k - 1] - 1e-12, "never backwards");
        assert((x[k] - x[k - 1]) / dt <= v * 1.001, `speed ${(x[k] - x[k - 1]) / dt} above ${v}`);
        if (k > 1) assert(Math.abs(x[k] - 2 * x[k - 1] + x[k - 2]) / dt / dt <= a * 1.02 + 1e-6, "acceleration");
      }
    }
    near(M.glide(0.25, 1, 1000, 1e9), 0.25, 1e-3, "a hard one is a straight line");
    near(M.glide(0.25, 1, 1000, 1), 0.125, 1e-9, "a soft one is an S");
    near(M.curve(1, 0.3, 1.2), 1, 1e-12, "a curve arrives");
  },
  "scripts are read, also untidy ones"() {
    const s = M.parse({ actions: [{ at: 500, pos: 100 }, { at: 0, pos: 0 }, { at: 500, pos: 90 }, { at: "900", pos: "20" }, { at: -5, pos: 3 }, { at: 1000, pos: 250 }, { at: null, pos: undefined }], axes: [{ id: "R1", actions: [{ at: 1, pos: 50 }] }, { id: "nonsense", actions: [] }], channels: { twist: { actions: [{ at: 2, pos: 10 }] } } });
    assert.deepStrictEqual(s.L0, [{ t: 0, p: 0 }, { t: 500, p: 0.9 }, { t: 900, p: 0.2 }, { t: 1000, p: 1 }]);
    assert.deepStrictEqual([s.R1, s.R0, Object.keys(s).length], [[{ t: 1, p: 0.5 }], [{ t: 2, p: 0.1 }], 3]);
    assert.deepStrictEqual(M.parse('{"inverted": true, "actions": [{"at": 1, "pos": 30}]}').L0, [{ t: 1, p: 0.7 }]);
    for (const bad of ["{}", "[]", "null", "nonsense", '{"actions": 5}']) assert.throws(() => M.parse(bad));
  },
  "only turning points, waits and bends are left"() {
    const dense = []; for (let t = 0; t <= 10000; t += 20) dense.push({ t, p: 0.5 - 0.5 * Math.cos(2 * Math.PI * t / 1000) + 0.006 * (rnd() - 0.5) });
    const s = M.strokes(dense, 0.03, 0.15);
    assert(s.length >= 21 && s.length <= 23, "turning points: " + s.length);
    for (let i = 1; i < s.length - 1; i++) near(s[i].t % 500, s[i].t % 500 > 250 ? 500 : 0, 41, "place of a turning point");
    const wait = [{ t: 0, p: 0 }, { t: 500, p: 1 }, { t: 1000, p: 0 }, { t: 8000, p: 0 }, { t: 8500, p: 1 }, { t: 9000, p: 0 }];
    assert.deepStrictEqual(M.strokes(wait, 0.03, 0.15), wait);
    const bend = [{ t: 0, p: 0 }, { t: 2000, p: 0.3 }, { t: 2200, p: 1 }, { t: 3000, p: 0 }];
    assert.deepStrictEqual(M.strokes(bend, 0.03, 0.15), bend);
    const flat = [{ t: 0, p: 0.5 }, { t: 100, p: 0.51 }, { t: 200, p: 0.5 }, { t: 300, p: 0.51 }];
    assert.strictEqual(M.strokes(flat, 0.03, 0.15).length, 2);
    assert.deepStrictEqual([M.strokes([], 1, 1), M.strokes([{ t: 1, p: 0 }], 1, 1)], [[], [{ t: 1, p: 0 }]]);
  },
  "strokes that are too fast get shorter around their middle"() {
    const v = 2, a = 40, pts = []; for (let i = 0; i < 20; i++) pts.push({ t: i * 150, p: i % 2 });
    const most = M.reach(150, v, a);
    for (let i = 1; i < 19; i++) near(M.fit(pts[i - 1], pts[i], pts[i + 1], v, a).toFixed(9), (0.5 + (i % 2 ? 1 : -1) * most / 2).toFixed(9), 1e-6, "middle");
    const slow = pts.map(x => ({ t: x.t * 10, p: x.p }));
    for (let i = 1; i < 19; i++) assert.strictEqual(M.fit(slow[i - 1], slow[i], slow[i + 1], v, a), slow[i].p);
    const change = [{ t: 0, p: 0 }, { t: 1000, p: 1 }, { t: 1150, p: 0 }, { t: 1300, p: 1 }];         // a slow stroke, then fast ones: no jump at the change
    near(M.fit(change[0], change[1], change[2], v, a), 0.5 + most / 2, 1e-9, "change to fast");
  },
  "or fewer strokes with their full length"() {
    const v = 4, a = 80, pts = []; for (let i = 0; i < 60; i++) pts.push({ t: i * 150, p: i % 2 });
    for (let i = 60; i < 80; i++) pts.push({ t: 9000 + (i - 60) * 800, p: i % 2 });
    const s = M.thin(pts, v, a, 1);
    assert(s.length >= 48 && s.length <= 52, "strokes left: " + s.length);
    for (let i = 1; i < s.length; i++) assert(Math.abs(s[i].p - s[i - 1].p) <= M.reach(s[i].t - s[i - 1].t, v, a) + 1e-9, "each one is possible");
    for (let i = 1; i < s.length && s[i].t < 8800; i++) assert(s[i].p === 1 - s[i - 1].p, "full strokes, no waiting");
    assert.deepStrictEqual(s.slice(-18), pts.slice(-18), "slow ones stay");
    assert.deepStrictEqual(M.thin(pts.map(x => ({ t: x.t * 10, p: x.p })), v, a, 1).length, 80);
    assert(M.tooFast(pts, 1, v, a) > 0.7 && M.tooFast(s, 1, v, a) === 0);
  },
  "pauses can be filled"() {
    const s = M.filled([{ t: 0, p: 0 }, { t: 500, p: 1 }, { t: 1000, p: 0 }, { t: 21000, p: 0 }, { t: 21500, p: 1 }], 5000, 30);
    assert(s.length > 20 && s.filter(x => x.filled).length % 2 === 1);
    for (let i = 1; i < s.length; i++) assert(s[i].t > s[i - 1].t && (!s[i].filled || s[i].p !== s[i - 1].p));
  },
  "every pattern stays in its range and keeps the tempo"() {
    for (const pattern of Object.keys(M.PATTERNS)) for (const [feel, vary] of [[0, 0], [1, 0], [-1, 1], [0.3, 0.5]]) {
      const s = new M.Strokes(rnd); let min = 1, max = 0, dirs = 0, last = 1;
      for (let i = 0; i < 400; i++) {
        const m = s.next({ pattern, tempo: 60, feel, vary });
        assert(m.p >= 0 && m.p <= 1 && m.ms > 50 && m.ms < 2600 && m.hold >= 0, JSON.stringify([pattern, feel, vary, m]));
        min = Math.min(min, m.p); max = Math.max(max, m.p); dirs += Math.sign(m.p - last) ? 1 : 0; last = m.p;
      }
      assert(min < 0.25 && max > 0.75 && dirs > 300, pattern + " uses its range");
    }
    const s = new M.Strokes(rnd); let t = 0;
    for (let i = 0; i < 120; i++) t += s.next({ pattern: "steady", tempo: 80, feel: 0.7, vary: 0 }).ms;
    near(t, 45000, 1, "60 strokes at 80 per minute");
    near(30000 / M.fastest(0.6, 2, 40), M.least(0.6, 2, 40), 1e-6, "fastest tempo");
  },
  "a program goes from tempo to tempo"() {
    assert.deepStrictEqual(M.stepAt({ s: 60, a: 20, b: 80, lo: 10, hi: 90 }, 30), { tempo: 50, lo: 0.1, hi: 0.9, pattern: "steady", feel: 0, vary: 0, share: 0.5 });
    assert.strictEqual(M.stepAt({ s: 60, a: 20 }, 500).tempo, 20);
  },
  "the beat is found, also when the tempo changes, and noise has none"() {
    const rate = 100, n = 90 * rate, low = new Float32Array(n), high = new Float32Array(n), truth = [];
    for (let t = 0.4; t < 90; t += t < 45 ? 0.5 : 0.62) truth.push(t);
    for (let i = 0; i < n; i++) { low[i] = 12 + 8 * rnd(); high[i] = 15 + 20 * rnd(); }
    truth.forEach((t, k) => { for (let j = 0; j < 14; j++) { const i = Math.round(t * rate) + j; if (i < n) low[i] += 130 * Math.exp(-j / 4) * (k % 4 ? 0.7 : 1); } });
    for (let t = 0.65; t < 90; t += 0.25) for (let j = 0; j < 5; j++) high[Math.min(n - 1, Math.round(t * rate) + j)] += 30 * Math.exp(-j / 2);
    const t0 = Date.now(), b = M.beats(low, high, rate), hits = truth.filter(t => b.beats.some(x => Math.abs(x / 1000 - t) < 0.04)).length;
    console.log(`    ${b.beats.length} beats of ${truth.length}, ${hits} right, sure ${b.sure.toFixed(2)}, ${Date.now() - t0} ms for 90 s`);
    assert(hits > 0.93 * truth.length && Math.abs(b.beats.length - truth.length) < 6 && b.sure > 0.5);
    const a = new Float32Array(n), c = new Float32Array(n); for (let i = 0; i < n; i++) { a[i] = 30 + 25 * rnd(); c[i] = 40 + 30 * rnd(); }
    const none = M.beats(a, c, rate); console.log(`    noise: sure ${none.sure.toFixed(2)}`); assert(none.sure < 0.3);
    const quiet = M.beats(new Float32Array(n), new Float32Array(n), rate); console.log(`    silence: sure ${quiet.sure.toFixed(2)}`); assert(quiet.sure < 0.1);
    assert.deepStrictEqual(M.beats(new Float32Array(50), new Float32Array(50), rate).beats, []);
    const one = M.beatStrokes(b, 1, 0), two = M.beatStrokes(b, 2, 0), four = M.beatStrokes(b, 0.5, 0.8);
    near(one.length, 2 * two.length, 3, "one stroke per beat"); near(four.length, 2 * one.length, 5, "two per beat");
    for (const s of [one, two, four]) for (let i = 1; i < s.length; i++) assert(s[i].t > s[i - 1].t && s[i].p !== s[i - 1].p);
    assert(one.filter(x => x.p === 0).every(x => b.beats.includes(x.t)), "in on the beat");
  },
  "the heat map adds up"() {
    const pts = []; for (let i = 0; i <= 100; i++) pts.push({ t: i * 500, p: i % 2 });
    const s = M.speeds(pts, 50000, 40); near(s.average, 2, 1e-6, "average"); near(s.top, 2, 1e-6, "top"); assert.strictEqual(s.strokes, 50);
    s.parts.forEach(x => near(x, 2, 1e-3, "part"));
    assert.deepStrictEqual([M.speeds([], 1000, 4).average, M.speeds([], 1000, 4).parts], [0, [0, 0, 0, 0]]);
    for (let parts = 20; parts < 260; parts++) {             // lengths that no part divides evenly: it must come to an end and lose nothing
      const all = M.speeds(pts, 90000 / 7 * 5.3, parts).parts.reduce((x, y) => x + y, 0) * 90 / 7 * 5.3 / parts;
      near(all, 100, 0.01, "way with " + parts + " parts");
    }
  }
};
let bad = 0;
for (const [name, fn] of Object.entries(tests)) try { fn(); console.log("ok   " + name); } catch (x) { bad++; console.log("FAIL " + name + "\n     " + (x.stack || x).split("\n").slice(0, 4).join("\n     ")); }
process.exit(bad ? 1 : 0);
