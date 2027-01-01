/* Remote Control - draws a QR code: bytes, error correction M, versions 1 to 10 (up to 213 characters), after ISO/IEC 18004. */
(function () {
  "use strict";
  var R = window.StashRemote;
  var BLOCKS = [null, [10, 1, 16], [16, 1, 28], [26, 1, 44], [18, 2, 32], [24, 2, 43], [16, 4, 27], [18, 4, 31], [22, 2, 38, 2], [22, 3, 36, 2], [26, 4, 43, 1]];     // check bytes, blocks, bytes in each, more blocks with one byte more
  var CROSS = [null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]], EXP = [], LOG = [], i, x = 1;
  for (i = 0; i < 255; i++) { EXP[i] = x; LOG[x] = i; x <<= 1; if (x & 256) x ^= 285; }
  function times(a, b) { return a && b ? EXP[(LOG[a] + LOG[b]) % 255] : 0; }
  function checks(data, n) {
    var g = [1], r = [], i, k, f;
    for (i = 0; i < n; i++) { g.push(0); for (k = g.length - 1; k > 0; k--) g[k] = g[k] ^ times(g[k - 1], EXP[i]); }
    for (i = 0; i < n; i++) r.push(0);
    data.forEach(function (b) { f = b ^ r.shift(); r.push(0); for (k = 0; k < n; k++) r[k] ^= times(g[k + 1], f); });
    return r;
  }
  function bch(v, poly, bits) { var d = v << bits, n = poly.toString(2).length; while (d.toString(2).length >= n && d) d ^= poly << (d.toString(2).length - n); return (v << bits) | d; }
  var MASKS = [function (r, c) { return (r + c) % 2; }, function (r) { return r % 2; }, function (r, c) { return c % 3; }, function (r, c) { return (r + c) % 3; }, function (r, c) { return (Math.floor(r / 2) + Math.floor(c / 3)) % 2; },
    function (r, c) { return r * c % 2 + r * c % 3; }, function (r, c) { return (r * c % 2 + r * c % 3) % 2; }, function (r, c) { return ((r + c) % 2 + r * c % 3) % 2; }];

  /* Returns the rows of the code: true is dark. */
  R.qr = function (text) {
    var bytes = Array.prototype.slice.call(new TextEncoder().encode(text)), v, b, room, bits = "", data = [], blocks = [], at = 0, out = [], i, k, n, best = null, low = 1e9;
    for (v = 1; v <= 10; v++) { b = BLOCKS[v]; room = b[1] * b[2] + (b[3] || 0) * (b[2] + 1); if (bytes.length + (v > 9 ? 3 : 2) <= room) break; }
    if (v > 10) return null;
    function put(x, l) { bits += ("0".repeat(l) + x.toString(2)).slice(-l); }
    put(4, 4); put(bytes.length, v > 9 ? 16 : 8); bytes.forEach(function (x) { put(x, 8); });
    bits += "0".repeat(Math.min(4, room * 8 - bits.length)); while (bits.length % 8) bits += "0";
    for (i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8), 2));
    for (i = 0; data.length < room; i++) data.push(i % 2 ? 17 : 236);
    for (i = 0; i < b[1] + (b[3] || 0); i++) { n = b[2] + (i >= b[1] ? 1 : 0); k = data.slice(at, at + n); at += n; blocks.push([k, checks(k, b[0])]); }
    for (i = 0; i <= b[2]; i++) blocks.forEach(function (x) { if (i < x[0].length) out.push(x[0][i]); });
    for (i = 0; i < b[0]; i++) blocks.forEach(function (x) { out.push(x[1][i]); });
    for (i = 0; i < 8; i++) { k = draw(v, out, i); n = cost(k); if (n < low) { low = n; best = k; } }
    return best;
  };
  function draw(v, code, mask) {
    var N = v * 4 + 17, m = [], fixed = [], r, c, i, up = true, bit = 0, f = bch(mask, 0x537, 10) ^ 0x5412, w = bch(v, 0x1f25, 12);        // error correction M is 00
    for (r = 0; r < N; r++) { m.push(new Array(N).fill(false)); fixed.push(new Array(N).fill(false)); }
    function set(r, c, on) { if (r >= 0 && c >= 0 && r < N && c < N) { m[r][c] = !!on; fixed[r][c] = true; } }
    function eye(y, x) { var r, c, d; for (r = -4; r <= 4; r++) for (c = -4; c <= 4; c++) { d = Math.max(Math.abs(r), Math.abs(c)); set(y + r, x + c, d !== 2 && d !== 4); } }
    for (i = 0; i < N; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
    eye(3, 3); eye(3, N - 4); eye(N - 4, 3);
    CROSS[v].forEach(function (y, a) { CROSS[v].forEach(function (x, b) {
      var e = CROSS[v].length - 1, r, c;
      if ((a === 0 && b === 0) || (a === 0 && b === e) || (a === e && b === 0)) return;
      for (r = -2; r <= 2; r++) for (c = -2; c <= 2; c++) set(y + r, x + c, Math.max(Math.abs(r), Math.abs(c)) !== 1);
    }); });
    for (i = 0; i < 15; i++) {
      r = f >> i & 1;
      if (i < 6) set(i, 8, r); else if (i < 8) set(i + 1, 8, r); else if (i === 8) set(8, 7, r); else set(8, 14 - i, r);
      if (i < 8) set(8, N - 1 - i, r); else set(N - 15 + i, 8, r);
    }
    set(N - 8, 8, true);
    if (v > 6) for (i = 0; i < 18; i++) { r = w >> i & 1; set(Math.floor(i / 3), N - 11 + i % 3, r); set(N - 11 + i % 3, Math.floor(i / 3), r); }
    for (c = N - 1; c > 0; c -= 2) {
      if (c === 6) c--;
      for (i = 0; i < N; i++) [c, c - 1].forEach(function (x) {
        var y = up ? N - 1 - i : i;
        if (fixed[y][x]) return;
        m[y][x] = !!((bit < code.length * 8 ? code[bit >> 3] >> (7 - (bit & 7)) & 1 : 0) ^ (MASKS[mask](y, x) === 0 ? 1 : 0));
        bit++;
      });
      up = !up;
    }
    return m;
  }
  function cost(m) {                                        // the pattern with the fewest long runs, blocks and look-alikes of the corners
    var N = m.length, s = 0, dark = 0, r, c, a, b, run;
    for (r = 0; r < N; r++) {
      for (a = 0; a < 2; a++) { run = 1; for (c = 1; c <= N; c++) { b = c < N && (a ? m[c][r] : m[r][c]) === (a ? m[c - 1][r] : m[r][c - 1]); if (b) run++; else { if (run >= 5) s += run - 2; run = 1; } } }
      for (c = 0; c < N; c++) { if (m[r][c]) dark++; if (r && c && m[r][c] === m[r - 1][c] && m[r][c] === m[r][c - 1] && m[r][c] === m[r - 1][c - 1]) s += 3; }
      a = m[r].map(function (x) { return x ? 1 : 0; }).join(""); b = m.map(function (x) { return x[r] ? 1 : 0; }).join("");
      s += 40 * (a + "," + b).split(/(?=10111010000|00001011101)/).slice(1).length;
    }
    return s + Math.floor(Math.abs(dark * 20 / (N * N) - 10)) * 10;
  }
  R.qrSvg = function (text) {
    var m = R.qr(text), NS = "http://www.w3.org/2000/svg", s, p, d = "";
    if (!m) return null;
    m.forEach(function (row, y) { row.forEach(function (on, x) { if (on) d += "M" + (x + 4) + " " + (y + 4) + "h1v1h-1z"; }); });
    s = document.createElementNS(NS, "svg"); p = document.createElementNS(NS, "path");
    s.setAttribute("viewBox", "0 0 " + (m.length + 8) + " " + (m.length + 8)); s.setAttribute("shape-rendering", "crispEdges"); s.setAttribute("role", "img"); s.setAttribute("aria-label", text);
    p.setAttribute("d", d); s.appendChild(p);
    return s;
  };
})();
