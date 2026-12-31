/* Stroker - motion: only arithmetic, no browser and no device, so tests/test_stroker_motion.js can run it in Node.
 *
 * Positions go from 0 (in, deep, "down" in a funscript) to 1 (out, "up") of the whole travel of a machine. Speeds and accelerations are
 * in travels per second, so nothing in here has to know how long a machine is. Times are milliseconds. */
(function (root) {
  "use strict";

  function clamp(x, a, b) { return x < a ? a : x > b ? b : x; }
  function mix(a, b, k) { return a + (b - a) * k; }

  // ------------------------------------------------------------ one stroke, from standstill to standstill
  /* The longest way in a time, with a limit for the speed and one for the acceleration. */
  function reach(ms, v, a) {
    var t = ms / 1000;
    return t <= 0 ? 0 : v / a >= t / 2 ? a * t * t / 4 : v * t - v * v / a;
  }
  /* The shortest time for a way. */
  function least(d, v, a) { return 1000 * (d >= v * v / a ? d / v + v / a : 2 * Math.sqrt(d / a)); }
  /* How far a stroke is (0..1) after a share u of its time if it turns around with the acceleration a: with a hard one nearly a straight
   * line, with a soft one an S. If the time is too short for that, it takes the acceleration it needs. */
  function glide(u, d, ms, a) {
    if (u <= 0) return 0;
    if (u >= 1) return 1;
    var r = d > 0 ? a * ms * ms / 1e6 / d : 1e9, k = r <= 4 ? 0.5 : (1 - Math.sqrt(1 - 4 / r)) / 2, v = 1 / (1 - k);     // k: share of the time for speeding up
    if (k < 1e-6) return u;
    return u < k ? v * u * u / (2 * k) : u > 1 - k ? 1 - v * (1 - u) * (1 - u) / (2 * k) : v * (u - k / 2);
  }
  /* A part of a longer stroke that does not begin or end at a standstill (cubic, m0 and m1: speeds in parts of the average). */
  function curve(u, m0, m1) { return u * (m0 + u * (3 - 2 * m0 - m1 + u * (m0 + m1 - 2))); }

  // ------------------------------------------------------------ funscripts
  var AXES = { stroke: "L0", surge: "L1", sway: "L2", twist: "R0", roll: "R1", pitch: "R2", vib: "V0", vibe: "V0", pump: "V1", valve: "A0", suck: "A1", lube: "A2" };

  function points(actions, inverted) {
    var out = [];
    (actions || []).map(function (x) { return { t: +x.at, p: clamp(+x.pos / 100, 0, 1) }; })
      .filter(function (x) { return isFinite(x.t) && isFinite(x.p) && x.t >= 0; })
      .sort(function (x, y) { return x.t - y.t; })
      .forEach(function (x) {
        if (inverted) x.p = 1 - x.p;
        if (out.length && out[out.length - 1].t === x.t) out.pop();
        out.push(x);
      });
    return out;
  }
  /* { L0: points, R1: points, … }. Other axes can be in the same file, in one of two ways. */
  function parse(json) {
    var s = typeof json === "string" ? JSON.parse(json) : json, out = {}, k;
    if (!s || !Array.isArray(s.actions)) throw new Error("not a funscript");
    out.L0 = points(s.actions, s.inverted === true);
    (Array.isArray(s.axes) ? s.axes : []).forEach(function (x) { if (x && /^[LRVA]\d$/.test(x.id)) out[x.id] = points(x.actions, x.inverted === true); });
    for (k in (s.channels || {})) if (AXES[k] && s.channels[k]) out[AXES[k]] = points(s.channels[k].actions);
    return out;
  }

  /* What a machine needs of a script: where it turns around, where it waits, and where it clearly changes its speed on the way.
   * Trembling below `small` is left out, and so are points less than `bend` beside the straight line. */
  function strokes(pts, small, bend) {
    var n = pts.length, turn = [0], out = [], dir = 0, best = 0, i, p;
    if (n < 3) return pts.slice();
    for (i = 1; i < n; i++) {
      p = pts[i].p;
      if (!dir) { if (Math.abs(p - pts[0].p) >= small) { dir = p > pts[0].p ? 1 : -1; best = i; } }
      else if ((p - pts[best].p) * dir > 0) best = i;
      else if ((pts[best].p - p) * dir >= small) { turn.push(best); dir = -dir; best = i; }
    }
    if (dir) turn.push(best);
    if (turn[turn.length - 1] !== n - 1) turn.push(n - 1);
    function between(a, b) {                               // the points of one stroke that matter
      var far = 0, at = 0, x, d;
      for (x = a + 1; x < b; x++) {
        d = Math.abs(pts[x].p - mix(pts[a].p, pts[b].p, (pts[x].t - pts[a].t) / (pts[b].t - pts[a].t)));
        if (d > far) { far = d; at = x; }
      }
      if (far > bend) { between(a, at); out.push(pts[at]); between(at, b); }
    }
    for (i = 0; i < turn.length; i++) { if (i) between(turn[i - 1], turn[i]); out.push(pts[turn[i]]); }
    return out;
  }

  /* Index of the first point after a time. */
  function after(pts, t) {
    var a = 0, b = pts.length, m;
    while (a < b) { m = (a + b) >> 1; if (pts[m].t > t) b = m; else a = m + 1; }
    return a;
  }
  function valueAt(pts, t) {
    var i = after(pts, t);
    if (!pts.length) return 0.5;
    if (!i) return pts[0].p;
    if (i === pts.length) return pts[i - 1].p;
    return mix(pts[i - 1].p, pts[i].p, (t - pts[i - 1].t) / (pts[i].t - pts[i - 1].t));
  }

  // ------------------------------------------------------------ scripts that are faster than the limits
  /* "Shorter strokes": where point b may lie between its neighbours a and c. Both strokes get shorter around their own middle. */
  function fit(a, b, c, v, acc) {
    function part(x) {                                     // x: the neighbour
      var d = b.p - x.p, most = reach(Math.abs(b.t - x.t), v, acc);
      return Math.abs(d) <= most ? b.p : (x.p + b.p + (d > 0 ? most : -most)) / 2;
    }
    var l = a ? part(a) : b.p, r = c ? part(c) : b.p, mid;
    if (!a || !c) return a ? l : r;
    mid = (a.p + c.p) / 2;
    return Math.abs(l - mid) < Math.abs(r - mid) ? l : r;
  }
  /* "Fewer strokes": keeps their length and leaves some out. size: length of the range, the points go from 0 to 1. */
  function thin(pts, v, acc, size) {
    if (!pts.length) return [];
    var out = [pts[0]], i = 0, n = pts.length, k, j, p, d, last, best, up;
    while (i < n - 1) {
      last = out[out.length - 1]; best = null;
      for (k = 1; k <= 8 && i + k < n; k++) {
        if (k === 1) p = pts[i + 1].p;
        else {
          up = last.p < 0.5; p = up ? 0 : 1;
          for (j = 1; j <= k; j++) p = up ? Math.max(p, pts[i + j].p) : Math.min(p, pts[i + j].p);
        }
        d = Math.abs(p - last.p) * size;
        best = { k: k, p: p };
        if (k === 1 && d < 0.02 && Math.abs(p - pts[i].p) * size > reach(pts[i + 1].t - pts[i].t, v, acc)) continue;      // no waiting between fast strokes
        if (d <= reach(pts[i + k].t - last.t, v, acc) + 1e-9) break;
      }
      i += best.k;
      out.push({ t: pts[i].t, p: best.p });
    }
    return out;
  }
  /* Long pauses of a script, filled with slow strokes. tempo: strokes per minute */
  function filled(pts, longest, tempo) {
    var out = [], half = 30000 / tempo, i, a, b, n, k;
    for (i = 0; i < pts.length; i++) {
      out.push(pts[i]);
      a = pts[i]; b = pts[i + 1];
      if (!b || b.t - a.t < longest || Math.abs(b.p - a.p) > 0.1) continue;
      n = Math.floor((b.t - a.t - 1000) / half);
      n -= n % 2 ? 0 : 1;                                  // an odd number of turning points, so the last stroke ends where the script goes on
      for (k = 1; k <= n; k++) out.push({ t: a.t + 500 + k * (b.t - a.t - 1000) / (n + 1), p: k % 2 ? (a.p > 0.5 ? 0.25 : 0.75) : a.p, filled: true });
    }
    return out;
  }

  /* Speed of a script for a heat map: the average speed in each part of its length, and the fastest strokes. In travels per second. */
  function speeds(pts, length, parts) {
    var way = new Float32Array(parts), size = length / parts, i, k, a, b, d, t, e, all = [], sum = 0, busy = 0;
    for (i = 1; i < pts.length; i++) {
      a = pts[i - 1]; b = pts[i]; d = Math.abs(b.p - a.p);
      if (!d || b.t <= a.t) continue;
      all.push([1000 * d / (b.t - a.t), b.t - a.t]);
      sum += d; busy += b.t - a.t;
      for (t = a.t, k = Math.floor(t / size); t < b.t && k < parts; k++) { e = Math.min(b.t, (k + 1) * size); if (e > t) { way[k] += d * (e - t) / (b.t - a.t); t = e; } }
    }
    all.sort(function (x, y) { return y[0] - x[0]; });
    for (i = 0, t = 0; i < all.length - 1 && t < busy * 0.02; i++) t += all[i][1];
    return { parts: Array.prototype.map.call(way, function (w) { return 1000 * w / size; }), average: busy ? 1000 * sum / busy : 0, top: all.length ? all[i][0] : 0, strokes: Math.round(all.length / 2) };
  }
  /* Share of the strokes that are too fast for the limits. */
  function tooFast(pts, size, v, acc) {
    var n = 0, bad = 0, i, d;
    for (i = 1; i < pts.length; i++) {
      d = Math.abs(pts[i].p - pts[i - 1].p) * size;
      if (d < 0.02) continue;
      n++;
      if (d > reach(pts[i].t - pts[i - 1].t, v, acc) * 1.02) bad++;
    }
    return n ? bad / n : 0;
  }

  // ------------------------------------------------------------ strokes without a script
  /* A pattern gives one round of movements: p = where to (0 in, 1 out), w = time in parts of half a stroke, hold = wait there (in the same parts).
   * n: number of the round, r: a random number from 0 to 1. */
  var PATTERNS = {
    steady: function () { return [{ p: 0 }, { p: 1 }]; },
    half: function () { return [{ p: 0 }, { p: 1 }, { p: 0.5, w: 0.65 }, { p: 1, w: 0.65 }]; },
    deeper: function (n) { var k = (n % 6 + 1) / 6; return [{ p: 1 - k, w: 0.4 + 0.6 * k }, { p: 1, w: 0.4 + 0.6 * k }]; },
    waves: function (n) { var s = Math.sin(2 * Math.PI * n / 24); return [{ p: 0.12 + 0.12 * s, w: 1 - 0.35 * s }, { p: 1 - 0.08 * s, w: 1 - 0.35 * s }]; },
    stopgo: function (n) { var k = [1, 2, 3, 4, 5, 4, 3, 2][n % 8], out = []; while (k--) out.push({ p: 0 }, { p: 1 }); out[out.length - 1].hold = 3; return out; },
    tip: function () { return [0, 1, 2, 3, 4].reduce(function (o) { return o.concat({ p: 0.65, w: 0.5 }, { p: 1, w: 0.5 }); }, []).concat({ p: 0 }, { p: 1 }); },
    deep: function () { return [0, 1, 2, 3, 4].reduce(function (o) { return o.concat({ p: 0, w: 0.5 }, { p: 0.4, w: 0.5 }); }, []).concat({ p: 0, w: 0.5 }, { p: 1 }); },
    ripple: function () { return [{ p: 0.6, w: 0.6 }, { p: 0.8, w: 0.4 }, { p: 0.3, w: 0.7 }, { p: 0.55, w: 0.4 }, { p: 0, w: 0.7 }, { p: 1, w: 1.2 }]; },
    random: function (n, r) { var w = 0.75 + 0.5 * r(); return [{ p: 0.45 * r() * r(), w: w }, { p: 1 - 0.4 * r() * r(), w: w }]; }
  };

  function Strokes(random) { this.random = random || Math.random; this.round = 0; this.queue = []; this.name = ""; this.slow = 0; }
  /* The next movement. o: { pattern, tempo (strokes per minute), feel (-1 quick out … 1 quick in), vary (0..1) }. Returns { p, ms, hold }. */
  Strokes.prototype.next = function (o) {
    var name = PATTERNS[o.pattern] ? o.pattern : "steady", half = 30000 / Math.max(1, o.tempo), m, r = this.random, p, w;
    if (name !== this.name) { this.name = name; this.queue = []; this.round = 0; }
    if (!this.queue.length) {
      this.queue = PATTERNS[name](this.round++, r);
      this.slow = mix(this.slow, 2 * r() - 1, 0.35);       // the tempo wanders slowly, a hand is not a machine
      this.short = r();
    }
    m = this.queue.shift();
    p = m.p; w = m.w || 1;
    if (o.vary) { w *= 1 + 0.3 * o.vary * this.slow; p = mix(p, 0.5, 0.45 * o.vary * this.short * r()); }
    if (o.feel) w *= m.p < 0.5 ? 1 - 0.6 * o.feel : 1 + 0.6 * o.feel;
    return { p: clamp(p, 0, 1), ms: half * w, hold: (m.hold || 0) * half };
  };
  /* The fastest tempo with full strokes. size: length of the range */
  function fastest(size, v, a) { return 30000 / least(Math.max(size, 0.02), v, a); }

  // ------------------------------------------------------------ programs
  /* Where a program is. steps: [{ s: seconds, a: tempo at the start, b: at the end, lo, hi, … }], done: seconds in the step */
  function stepAt(step, done) {
    var k = clamp(done / Math.max(1, step.s), 0, 1), b = step.b === undefined ? step.a : step.b;
    return { tempo: mix(step.a, b, k), lo: (step.lo || 0) / 100, hi: (step.hi === undefined ? 100 : step.hi) / 100, pattern: step.pat || "steady", feel: (step.feel || 0) / 100, vary: (step.vary || 0) / 100, share: k };
  }

  // ------------------------------------------------------------ following the sound
  /* low, high: loudness of the bass and of the rest, 100 values per second (0..255). Returns { beats: [ms], loud: [0..1], sure: 0..1, bpm }.
   * As in Ellis, "Beat Tracking by Dynamic Programming" (2007): where the sound sets in, which tempo that has, and then the row of beats that fits both best. */
  function beats(low, high, rate) {
    var n = low.length, on = new Float32Array(n), i, j, k, a, b, sum, w;
    rate = rate || 100;
    if (n < 4 * rate) return { beats: [], loud: [], sure: 0, bpm: 0 };
    for (i = 3; i < n; i++) {
      a = Math.log(1 + low[i] / 6) - Math.log(1 + Math.min(low[i - 2], low[i - 3]) / 6);
      b = Math.log(1 + high[i] / 6) - Math.log(1 + Math.min(high[i - 2], high[i - 3]) / 6);
      on[i] = Math.max(0, a) + 0.6 * Math.max(0, b);
    }
    // against the neighbourhood, so quiet parts count too
    var run = new Float64Array(n + 1), sq = new Float64Array(n + 1), flat = new Float32Array(n), r1 = Math.round(0.35 * rate), r2 = 4 * rate, mean, dev;
    for (i = 0; i < n; i++) { run[i + 1] = run[i] + on[i]; sq[i + 1] = sq[i] + on[i] * on[i]; }
    for (i = 0; i < n; i++) {
      a = Math.max(0, i - r1); b = Math.min(n, i + r1 + 1); mean = (run[b] - run[a]) / (b - a);
      a = Math.max(0, i - r2); b = Math.min(n, i + r2 + 1); dev = Math.sqrt(Math.max(0, (sq[b] - sq[a]) / (b - a) - Math.pow((run[b] - run[a]) / (b - a), 2)));
      flat[i] = Math.min(4, Math.max(0, on[i] - mean) / (dev + 0.02));
    }
    // the tempo, every 2 seconds from 10 seconds around it
    var lo = Math.round(0.3 * rate), hi = Math.round(1.25 * rate), hop = 2 * rate, half = 5 * rate, rows = Math.max(1, Math.ceil(n / hop)), row, score = [], pick = [], clear = 0, all, top, mid;
    for (row = 0; row < rows; row++) {
      a = Math.max(0, row * hop - half); b = Math.min(n, row * hop + half); w = new Float32Array(hi + 1); all = 0; top = 0;
      for (i = a, sum = 0; i < b; i++) sum += flat[i] * flat[i];
      for (k = lo; k <= hi; k++) {
        for (i = a, mid = 0; i + 2 * k + 2 < b; i++) if (flat[i]) mid += flat[i] * (Math.max(flat[i + k - 1], flat[i + k], flat[i + k + 1]) + 0.5 * Math.max(flat[i + 2 * k - 2], flat[i + 2 * k], flat[i + 2 * k + 2]));
        w[k] = mid / (sum + 1);
        all += w[k]; top = Math.max(top, w[k]);
        w[k] *= Math.exp(-0.5 * Math.pow(Math.log(k / (0.52 * rate)) / Math.LN2 / 0.9, 2));
      }
      clear += top ? 1 - all / (hi - lo + 1) / top : 0;
      score.push(w);
    }
    clear /= rows;
    for (row = 1; row < rows; row++) {                     // a steady tempo is worth more than the best one of every moment
      var prev = score[row - 1], cur = score[row], from = new Int16Array(hi + 1), next = new Float32Array(hi + 1);
      for (k = lo; k <= hi; k++) {
        top = -1; mid = k;
        for (j = Math.max(lo, k - 12); j <= Math.min(hi, k + 12); j++) { a = prev[j] - 0.01 * Math.abs(j - k); if (a > top) { top = a; mid = j; } }
        next[k] = cur[k] + top; from[k] = mid;
      }
      score[row] = next; pick[row] = from;
    }
    var period = new Float32Array(rows);
    for (k = lo, top = -1, j = lo; k <= hi; k++) if (score[rows - 1][k] > top) { top = score[rows - 1][k]; j = k; }
    for (row = rows - 1; row >= 0; row--) { period[row] = j; if (row) j = pick[row][j]; }
    // the beats
    var best = new Float32Array(n), back = new Int32Array(n), P, x, s;
    for (i = 0; i < n; i++) {
      P = period[Math.min(rows - 1, Math.round(i / hop))]; s = 0; j = -1;
      for (k = Math.round(P * 0.6); k <= P * 1.7; k++) {
        if (i - k < 0) break;
        x = Math.log(k / P); x = best[i - k] - 100 * x * x / 4;
        if (x > s) { s = x; j = i - k; }
      }
      best[i] = flat[i] + s; back[i] = j;
    }
    P = period[rows - 1];
    for (i = Math.max(0, n - Math.round(P)), j = i; i < n; i++) if (best[i] > best[j]) j = i;
    var out = [];
    for (; j >= 0; j = back[j]) out.push(j);
    out.reverse();
    // how sure: the sound sets in at the beats, and not between them
    for (i = 0, a = 0, b = 0; i < out.length; i++) {
      a += Math.max(flat[out[i]], flat[Math.max(0, out[i] - 1)], flat[Math.min(n - 1, out[i] + 1)]);
      k = Math.round(out[i] + 0.5 * (i + 1 < out.length ? out[i + 1] - out[i] : P));
      b += flat[Math.min(n - 1, k)];
    }
    a /= out.length || 1; b /= out.length || 1;
    var loud = out.map(function (x, i) {
      var q = i + 1 < out.length ? out[i + 1] : Math.min(n, x + Math.round(P)), s = 0, y;
      for (y = x; y < q; y++) s += Math.max(low[y], high[y]);
      return s / Math.max(1, q - x);
    }), sorted = loud.slice().sort(function (x, y) { return x - y; }), l0 = sorted[Math.floor(sorted.length * 0.1)] || 0, l1 = sorted[Math.floor(sorted.length * 0.9)] || 1;
    return {
      beats: out.map(function (x) { return 1000 * x / rate; }), loud: loud.map(function (x) { return l1 - l0 < 3 ? 1 : clamp((x - l0) / (l1 - l0), 0, 1); }),
      sure: clamp(clear * 1.3, 0, 1) * clamp((a - b) / 1.6, 0, 1), bpm: out.length > 1 ? 60 * rate * (out.length - 1) / (out[out.length - 1] - out[0]) : 0
    };
  }
  /* Beats as strokes. every: 1 = one stroke per beat, 2 = one in two beats, 0.5 = two per beat. dynamic: 0..1, how much the loudness changes the length */
  function beatStrokes(b, every, dynamic) {
    var out = [], i, k, t, len, step, times = b.beats, half = every / 2, m = half < 1 ? 1 / half : 1;
    for (i = 0; i < times.length - 1; i += Math.max(1, half)) {
      step = (times[i + 1] - times[i]) / m;
      for (k = 0; k < m; k++) {
        t = times[i] + k * step;
        len = 1 - dynamic * 0.65 * (1 - b.loud[i]);
        out.push({ t: t, p: out.length % 2 ? 1 : 1 - len });
      }
    }
    return out;
  }
  /* Without a beat: the louder, the faster. A tempo (strokes per minute) for a moment. */
  function loudTempo(low, high, rate, t, from, to) {
    var i = Math.round(t / 1000 * rate), a = Math.max(0, i - rate), b = Math.min(low.length, i + rate), s = 0, k;
    if (b <= a) return from;
    for (k = a; k < b; k++) s += Math.max(low[k], high[k]);
    return mix(from, to, clamp(s / (b - a) / 140, 0, 1));
  }

  root.StrokerMotion = {
    clamp: clamp, mix: mix, reach: reach, least: least, glide: glide, curve: curve, AXES: AXES, points: points, parse: parse, strokes: strokes, after: after, valueAt: valueAt,
    fit: fit, thin: thin, filled: filled, speeds: speeds, tooFast: tooFast, PATTERNS: PATTERNS, Strokes: Strokes, fastest: fastest, stepAt: stepAt, beats: beats, beatStrokes: beatStrokes, loudTempo: loudTempo
  };
  if (typeof module === "object" && module.exports) module.exports = root.StrokerMotion;
})(typeof window === "undefined" ? globalThis : window);
