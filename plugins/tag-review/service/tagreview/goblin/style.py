"""From the model's tracks to strokes: the decoder of GoblinScript with the settings of its released models.

Taken over from goblintrain/jepa_infer.py and common.py (Copyright (c) 2026 ofs69, MIT, see LICENSE) and shortened; what it
calculates is the same, tests/test_funscript.py compares the two. Why a step is there and how it was measured is explained
in the original.

Each track contributes what it is best at: the reversal head says when a stroke ends, the level head where the strokes are, the
envelope how long they are. The result is a list of [milliseconds, position 0 to 100].
"""

import bisect

import numpy as np

FPS, DT = 30.0, 1.0 / 30.0               # rows a second: every video is brought to 30 frames a second first
MAX_RATE = 600.0                         # positions a second: faster than that no device moves
CUT_EASE = 250.0                         # and across a cut in the video not faster than this
EVENT_GAP = 2                            # rows without a reversal after every reversal
SMOOTH_S, LOCK_SMOOTH_S, LOCK_EDGE_S, REV_SMOOTH_S = 1.0, 0.466667, 0.2, 0.1
DWELL_GAP_S, DWELL_MIN_S, VETO_FLANK_S = 0.266667, 0.266667, 2.0


def rows_at(seconds, odd=False):
    n = max(1, int(round(float(seconds) * FPS)))
    return n | 1 if odd else n


def row_ms(i):
    """Row i stands for the pair of frames i and i + 2, so its moment is the frame between them."""
    return (np.asarray(i, np.float64) + 1.0) / FPS * 1000.0


def box(x, k):
    return np.convolve(np.asarray(x, np.float64), np.ones(k) / k, mode="same")


def local_mean(x, k):
    return np.convolve(np.pad(np.asarray(x, np.float64), k // 2, mode="edge"), np.ones(k) / k, mode="valid")


def runs(m):
    """Where a mask is true: [(from, to)], to exclusive."""
    d = np.diff(np.concatenate(([0], m.view(np.int8), [0])))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def base_draw(rows, seed=0, hi=6.0):
    """The number the envelope head starts from in each row: always the same one for the same row, so a script can be repeated."""
    g = np.uint64(0x9E3779B97F4A7C15)
    with np.errstate(over="ignore"):
        z = np.asarray(rows, np.uint64) + np.uint64(seed) * g + g
        z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
        z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
        z = z ^ (z >> np.uint64(31))
    return (z >> np.uint64(11)).astype(np.float64) * (2.0 ** -53) * hi


# ------------------------------------------------------------------ when: the reversals
def _logs(p_peak, p_valley):
    pk, vl = (np.clip(np.asarray(p, np.float64), 1e-9, 1.0) for p in (p_peak, p_valley))
    return np.log(pk), np.log(vl), np.log(np.clip(1.0 - pk - vl, 1e-9, 1.0))


def events(logs, bias):
    """The most likely sequence of reversals in which peaks and valleys take turns (Viterbi): (rows, +1 peak or -1 valley).
    bias: how readily a row is taken for a reversal, one number per row.

    States: nothing yet | a peak in this row, one row ago, longer ago | the same three for a valley. Only from "nothing yet"
    and from the other kind "longer ago" can a new reversal follow."""
    up, down, none = (logs[0] + bias).tolist(), (logs[1] + bias).tolist(), logs[2].tolist()
    never = float("-inf")
    s, p0, p1, p2, v0, v1, v2 = 0.0, never, never, never, never, never, never
    T = len(none)
    back = bytearray(T)                          # 1: peak came from a valley, 2: valley from a peak, 4 and 8: it was "longer ago" already
    for i in range(T):
        n, f = none[i], 0
        if s >= v2:
            a = s + up[i]
        else:
            a, f = v2 + up[i], 1
        if s >= p2:
            b = s + down[i]
        else:
            b, f = p2 + down[i], f | 2
        c, d = p1 + n, p2 + n
        if d > c:
            c, f = d, f | 4
        e, d = v1 + n, v2 + n
        if d > e:
            e, f = d, f | 8
        s, p0, p1, p2, v0, v1, v2, back[i] = s + n, a, p0 + n, c, b, v0 + n, e, f
    last = [s, p0, p1, p2, v0, v1, v2]
    at, rows, kinds = last.index(max(last)), [], []
    for i in range(T - 1, -1, -1):
        if at == 0:
            break
        f = back[i]
        if at in (1, 4):
            rows.append(i)
            kinds.append(1 if at == 1 else -1)
            at = (6 if f & 1 else 0) if at == 1 else (3 if f & 2 else 0)
        elif at in (2, 5):
            at -= 1
        elif not f & (4 if at == 3 else 8):
            at -= 1
    return np.array(rows[::-1], np.int64), np.array(kinds[::-1], np.int64)


def reversal_bias(rev_top, rev_bot, velocity, still_eps):
    """As many reversals as the head expects in total, counted separately for calm and for moving passages: one number per row."""
    p, q = np.nan_to_num(rev_top), np.nan_to_num(rev_bot)
    band = (box(np.abs(velocity), rows_at(0.6, odd=True)) >= still_eps).astype(int)
    n = min(len(p), rows_at(8000.0))
    logs, of = _logs(p[:n], q[:n]), band[:n]
    want = [int(round(float((p + q)[:n][of == k].sum()))) for k in (0, 1)]
    b = np.zeros(2)
    for _ in range(2):
        for k in (0, 1):
            lo, hi = -6.0, 6.0
            for _ in range(16):
                b[k] = mid = 0.5 * (lo + hi)
                got = int((of[events(logs, b[of])[0]] == k).sum())
                if got == want[k]:
                    lo = hi = mid
                    break
                if got < want[k]:
                    lo = mid
                else:
                    hi = mid
                if hi - lo < 1e-3:
                    break
            b[k] = 0.5 * (lo + hi)
    return b[band]


# ------------------------------------------------------------------ holding at the top or the bottom
def dwell_kind(plat, c):
    """Where the model sees a pause at the top (+1) or the bottom (-1)."""
    gap, least = rows_at(DWELL_GAP_S), rows_at(DWELL_MIN_S)
    pt, pb = (np.nan_to_num(p, nan=0.0) for p in plat)
    masks = []
    for p in (pt, pb):
        m = np.zeros(len(p), bool)
        for a, b in runs(p >= c["plat_lo"]):
            if (p[a:b] >= c["plat_thr"]).any():
                m[a:b] = True
        for a, b in runs(~m):
            if a > 0 and b < len(m) and b - a <= gap:
                m[a:b] = True
        for a, b in runs(m):
            if b - a < least:
                m[a:b] = False
        masks.append(m)
    top, bot = masks
    kind = np.zeros(len(pt), np.int8)
    kind[top & (~bot | (pt >= pb))] = 1
    kind[bot & (~top | (pb > pt))] = -1
    if c["plat_peak"] > 0:
        for k, p in ((1, pt), (-1, pb)):
            for a, b in runs(kind == k):
                if p[a:b].max() < c["plat_peak"]:
                    kind[a:b] = 0
    return kind


def stroke_veto(kind, velocity, least):
    """A pause without a stroke before or after it is none."""
    flank, av, out = rows_at(VETO_FLANK_S), np.abs(np.nan_to_num(velocity)), kind.copy()
    for a, b in runs(kind != 0):
        lo, hi = av[max(0, a - flank):a], av[b:b + flank]
        if max(lo.mean() if len(lo) else 0.0, hi.mean() if len(hi) else 0.0) < least:
            out[a:b] = 0
    return out


def level_lock(p, kind, rail_lo, rail_hi, plat, c):
    """During a pause the mean stays at the edge the model gives; the small movements around it are kept."""
    smooth, edge = rows_at(LOCK_SMOOTH_S, odd=True), rows_at(LOCK_EDGE_S)
    m, out, free, claimed = local_mean(p, smooth), p.copy(), kind == 0, np.zeros(len(p), bool)
    for a, b in runs(~free):
        rail = rail_hi[a:b] if kind[a] > 0 else rail_lo[a:b]
        inside = np.clip(local_mean(rail, smooth), 0.0, 100.0) if c["plat_rail_track"] else np.full(b - a, np.clip(rail.mean(), 0.0, 100.0))
        lo, hi = a, b
        while lo > 0 and a - lo < edge and free[lo - 1] and not claimed[lo - 1]:
            lo -= 1
        while hi < len(p) and hi - b < edge and free[hi] and not claimed[hi]:
            hi += 1
        claimed[lo:a] = claimed[b:hi] = True
        w = np.ones(hi - lo)
        if a > lo:
            w[:a - lo] = np.linspace(0.0, 1.0, a - lo + 1)[:-1]
        if hi > b:
            w[b - lo:] = np.linspace(1.0, 0.0, hi - b + 1)[1:]
        target = np.empty(hi - lo)
        target[a - lo:b - lo], target[:a - lo], target[b - lo:] = inside, inside[0], inside[-1]
        move = target - m[lo:hi]
        if c["plat_shift_cap"] > 0:
            move = np.clip(move, -c["plat_shift_cap"], c["plat_shift_cap"])
        p0, p1 = c["plat_soft"]
        peak = float(np.nanmax((plat[0] if kind[a] > 0 else plat[1])[a:b]))
        out[lo:hi] = np.clip(p[lo:hi] + w * (move * np.clip((peak - p0) / max(p1 - p0, 1e-9), 0.0, 1.0)), 0.0, 100.0)
    return out


# ------------------------------------------------------------------ the strokes
def between_rows(y, i):
    """Where between the rows the peak near row i lies (-0.5 to 0.5)."""
    if i < 1 or i + 1 >= len(y):
        return 0.0
    a, b, c = np.nan_to_num(np.asarray(y[i - 1:i + 2], np.float64))
    d = a - 2 * b + c
    return 0.0 if abs(d) < 1e-9 else float(np.clip(0.5 * (a - c) / d, -0.5, 0.5))


def positions(t, shots, bias, c):
    """The position in every row. Also: rows where a stroke ends for sure, and the exact milliseconds of those."""
    v_all, ev = t["velocity"], np.nan_to_num(t["env"], nan=0.0)
    p, k, kr = np.full(len(v_all), 50.0), rows_at(SMOOTH_S, odd=True), rows_at(REV_SMOOTH_S, odd=True)
    lv, blo, bhi = (np.convolve(np.nan_to_num(t[n], nan=e), np.ones(k) / k, mode="same") for n, e in (("level", 50.0), ("ext_lo", 0.0), ("ext_hi", 100.0)))
    plat = (t["plat_top"], t["plat_bot"])
    kind = dwell_kind(plat, c)
    if c["plat_veto"] > 0:
        kind = stroke_veto(kind, v_all, c["plat_veto"])
    ends, exact = [], {}
    for lo, hi in zip(shots[:-1], shots[1:]):
        v, lvl, n = v_all[lo:hi], lv[lo:hi], hi - lo
        if n < 2:
            continue
        s = box(v, kr)
        sg = np.sign(s)
        sg[sg == 0] = 1
        cross, dirs = np.where(sg[1:] * sg[:-1] < 0)[0] + 1, None
        rows, kinds = events(_logs(np.nan_to_num(t["rev_top"][lo:hi]), np.nan_to_num(t["rev_bot"][lo:hi])), bias[lo:hi])
        keep = rows + 1 <= n - 1
        rows, kinds = rows[keep], kinds[keep]
        if len(rows):                                              # the row of the reversal is the last one of its stroke
            cross, dirs = (rows + 1).astype(int), np.concatenate((kinds, [-kinds[-1]])).astype(np.float64)
            ends.extend(int(lo + x - 1) for x in cross)
        bounds = np.concatenate(([0], cross, [n])).astype(int)
        way = [dirs[i] if dirs is not None else np.sign(s[a:b].mean()) if b > a else 0.0 for i, (a, b) in enumerate(zip(bounds[:-1], bounds[1:]))]
        cur = float(lvl[0])
        for d, a, b in zip(way, bounds[:-1], bounds[1:]):
            swing = ev[lo + a:lo + b].mean() * (b - a) * DT        # how far the envelope says, how far the velocity itself goes
            own = np.abs(v[a:b]).sum() * DT
            if own <= 1e-9 or d == 0 or swing <= 1e-9 or np.abs(v[a:b]).mean() < c["still_eps"]:
                if d != 0 and own > 1e-9 and swing > 1e-9:         # hardly any movement: only what the velocity shows
                    end = float(np.clip(lvl[b - 1] + d * min(own, swing, 100.0) / 2.0, 0.0, 100.0))
                    p[lo + a:lo + b] = cur + (end - cur) * np.clip(np.cumsum(np.abs(v[a:b])) * DT / own, 0.0, 1.0)
                    cur = end
                else:
                    p[lo + a:lo + b] = lvl[a:b]
                    cur = float(lvl[b - 1]) if b > a else cur
                continue
            end = float(np.clip(lvl[b - 1] + d * min(swing, 100.0) / 2.0, 0.0, 100.0))
            if d < 0 and end < blo[lo + b - 1] + c["ext_snap"]:
                end = float(np.clip(blo[lo + b - 1], 0.0, 100.0))
            elif d > 0 and end > bhi[lo + b - 1] - c["ext_snap"]:
                end = float(np.clip(bhi[lo + b - 1], 0.0, 100.0))
            if dirs is not None and np.sign(end - cur) != d:       # a reversal reverses, even if the level moves the other way
                end = float(np.clip(cur + d * min(swing, 100.0) / 2.0, 0.0, 100.0))
            for most in ([c["amp_cap_x"] * own] if c["amp_cap_x"] > 0 else []) + [MAX_RATE * (b - a) * DT]:
                if abs(end - cur) > most:
                    end = float(np.clip(cur + np.sign(end - cur) * most, 0.0, 100.0))
            p[lo + a:lo + b] = cur + (end - cur) * np.clip(np.cumsum(np.abs(v[a:b])) * DT / own, 0.0, 1.0)
            cur = end
        for d, b in zip(way[:-1], bounds[1:-1]):
            i = lo + b - 1
            if d != 0 and 1 <= i < len(p) - 1:
                exact[i] = float(row_ms(i)) + between_rows(t["rev_top"] if d > 0 else t["rev_bot"], i) * 1000.0 * DT
    return level_lock(p, kind, blo, bhi, plat, c), ends, exact


def actions(p, shots, ends, exact):
    """The points of the script: both ends of every shot and every reversal, without those a straight line covers anyway."""
    out, kr = [], rows_at(REV_SMOOTH_S, odd=True)
    ends = np.asarray(sorted(ends), int)
    for shot, (lo, hi) in enumerate(zip(shots[:-1], shots[1:])):
        seg = p[lo:hi]
        if len(seg) < 2:
            continue
        d = np.sign(np.diff(box(seg, kr)))
        d[d == 0] = 1
        flips = np.where(d[1:] * d[:-1] < 0)[0] + 1
        for i in np.unique(np.concatenate([[0], flips, [len(seg) - 1], ends[(ends >= lo) & (ends < hi)] - lo])).astype(int):
            t = next((exact[r] for r in (lo + i, lo + i - 1, lo + i + 1) if r in exact), float(row_ms(lo + i)))
            out.append({"at": int(round(t)), "pos": int(round(float(np.clip(seg[i], 0, 100)))), "shot": shot,
                        "close": i == len(seg) - 1 and hi < shots[-1], "open": i == 0 and lo > shots[0]})
    out.sort(key=lambda a: a["at"])
    out = _ease_cuts([a for i, a in enumerate(out) if i == 0 or a["at"] > out[i - 1]["at"]])
    out = simplify([[a["at"], a["pos"]] for a in out])
    _slow_cuts(out, [float(row_ms(e)) for e in shots[1:-1]])
    return clamp_speed(out)


def _ease_cuts(acts):
    """At a cut two points stand one row apart. If that asks for a jump, the outer ones go and the move starts at the last real reversal."""
    keep = [True] * len(acts)

    def beside(i, step):
        i += step
        while 0 <= i < len(acts) and not keep[i]:
            i += step
        return i

    def jump(j, k):
        if j < 0 or k >= len(acts):
            return False
        dt = acts[k]["at"] - acts[j]["at"]
        return dt > 0 and abs(acts[k]["pos"] - acts[j]["pos"]) * 1000.0 / dt > CUT_EASE
    for i, a in enumerate(acts):
        if not a["close"]:
            continue
        j, k = beside(i, -1), beside(i, 1)
        if k >= len(acts) or j < 0 or acts[j]["shot"] != a["shot"] or not jump(i, k):
            continue
        keep[i] = False
        m = beside(k, 1)
        if acts[k]["open"] and m < len(acts) and acts[m]["shot"] == acts[k]["shot"] and jump(j, k):
            keep[k] = False
    return [a for a, k in zip(acts, keep) if k]


def simplify(acts, eps=1.0):
    """Leave out every point that is not more than eps away from the line between its neighbors (Douglas-Peucker)."""
    if len(acts) < 3:
        return [list(a) for a in acts]
    at, pos = (np.array([a[k] for a in acts], np.float64) for k in (0, 1))
    keep = np.zeros(len(acts), bool)
    keep[0] = keep[-1] = True
    todo = [(0, len(acts) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        d = np.abs(pos[a + 1:b] - (pos[a] + (pos[b] - pos[a]) * (at[a + 1:b] - at[a]) / max(at[b] - at[a], 1e-9)))
        k = int(np.argmax(d))
        if d[k] > eps:
            k += a + 1
            keep[k] = True
            todo += [(a, k), (k, b)]
    return [list(a) for a, k in zip(acts, keep) if k]


def _slow_cuts(acts, cuts):
    """No move across a cut is faster than CUT_EASE: it goes less far instead."""
    ats, row = [a[0] for a in acts], 1000.0 / FPS
    for c in cuts if len(acts) > 1 else ():
        j = max(bisect.bisect_left(ats, c - 2.5 * row) - 1, 0)
        while j + 1 < len(acts):
            a, b = acts[j], acts[j + 1]
            dt = b[0] - a[0]
            if dt > 0:
                d, most = b[1] - a[1], CUT_EASE * dt / 1000.0
                if abs(d) > most:
                    b[1] = int(np.clip(a[1] + (int(most) if d > 0 else -int(most)), 0, 100))
                elif b[0] > c + 1.5 * row:
                    break
            j += 1


def clamp_speed(acts, rate=MAX_RATE):
    """Too far for the time there is: go less far. The times stay."""
    out = [list(a) for a in acts[:1]]
    for at, pos in acts[1:]:
        d, most = pos - out[-1][1], rate * (at - out[-1][0]) / 1000.0
        if abs(d) > most:
            pos = min(100, max(0, out[-1][1] + (int(most) if d > 0 else -int(most))))
        out.append([at, pos])
    return out


def script(tracks, shots, pack):
    """tracks: what heads.run() gives; shots: rows where a shot begins, and the end; pack: the model's settings in the manifest."""
    bias = reversal_bias(tracks["rev_top"], tracks["rev_bot"], tracks["velocity"], pack["still_eps"])
    p, ends, exact = positions(tracks, shots, bias, pack)
    return actions(p, shots, ends, exact)
