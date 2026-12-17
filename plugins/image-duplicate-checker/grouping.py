"""Groups images whose perceptual hashes are within a Hamming distance (stdlib only).

Comparing every pair is O(n^2): 240,000 images are ~2.9e10 pairs, far too slow in
Python. This module uses multi-index hashing instead:

    Split the 64 hash bits into m blocks. If two hashes differ in at most d bits,
    at least one block differs in at most floor(d / m) bits (pigeonhole).

So every hash is put into one dict per block, and only hashes that share a block
value (or are within floor(d / m) bits in that block) are compared at all. The block
count is chosen per run from a cost estimate, because the best split depends on the
distance and on the number of hashes.

Images that are linked by any chain of close pairs end up in one group (union-find),
like Stash's own scene duplicate checker does.
"""

import itertools
import math

try:
    (0).bit_count  # Python 3.10+
    def popcount(x):
        return x.bit_count()
except AttributeError:  # pragma: no cover - old Python
    def popcount(x):
        return bin(x).count("1")


def parse_phash(value):
    """Stash stores phashes as unsigned 64-bit hex strings. Returns int or None."""
    if value is None:
        return None
    try:
        h = int(str(value).strip(), 16)
    except ValueError:
        return None
    if h < 0 or h >= 1 << 64:
        return None
    return h


def _blocks(m):
    """Split 64 bits into m nearly equal blocks: [(shift, width), ...]."""
    base, extra = divmod(64, m)
    out, shift = [], 0
    for i in range(m):
        width = base + (1 if i < extra else 0)
        out.append((shift, width))
        shift += width
    return out


def _variants(width, radius):
    """Number of block values within `radius` bits of a value of `width` bits."""
    return sum(math.comb(width, k) for k in range(radius + 1))


def choose_blocks(n, distance):
    """Pick the block count m with the lowest estimated work for n unique hashes."""
    if distance <= 0:
        return 1, 0
    best = None
    for m in range(1, 17):
        r = distance // m
        blocks = _blocks(m)
        width = blocks[0][1]
        v = _variants(width, r)
        lookups = m * n * v
        if lookups > 5e9:
            continue
        # expected candidates per lookup if hashes were uniform
        compares = lookups * max(n / float(1 << width), 0.0)
        # weights measured in CPython 3.12: a compare costs ~1.4 dict lookups
        cost = lookups * 1.0 + compares * 1.4 + m * n * 0.5
        if best is None or cost < best[0]:
            best = (cost, m, r)
    if best is None:  # huge distance: fall back to the most blocks
        return 16, distance // 16
    return best[1], best[2]


def _flip_masks(width, radius):
    """All bit masks inside a block of `width` bits with 1..radius bits set."""
    masks = []
    for k in range(1, radius + 1):
        for bits in itertools.combinations(range(width), k):
            mask = 0
            for b in bits:
                mask |= 1 << b
            masks.append(mask)
    return masks


def close_pairs(hashes, distance, progress=None):
    """Yield index pairs (i, j), i < j, of `hashes` (unique ints) within `distance` bits."""
    n = len(hashes)
    if n < 2 or distance <= 0:
        return
    m, r = choose_blocks(n, distance)
    blocks = _blocks(m)
    # index: one dict per block, block value -> list of hash indices
    tables = []
    for shift, width in blocks:
        mask = (1 << width) - 1
        table = {}
        for i, h in enumerate(hashes):
            table.setdefault((h >> shift) & mask, []).append(i)
        tables.append(table)
    flips = {}
    for _, width in blocks:
        if width not in flips:
            flips[width] = _flip_masks(width, r)

    step = max(1, n // 200)
    for i, h in enumerate(hashes):
        if progress and i % step == 0:
            progress(i / float(n))
        seen = set()
        for (shift, width), table in zip(blocks, tables):
            mask = (1 << width) - 1
            key = (h >> shift) & mask
            keys = [key] + [key ^ f for f in flips[width]] if r else [key]
            for k in keys:
                bucket = table.get(k)
                if not bucket:
                    continue
                for j in bucket:
                    if j <= i or j in seen:
                        continue
                    seen.add(j)
                    if popcount(h ^ hashes[j]) <= distance:
                        yield i, j
    if progress:
        progress(1.0)


class _UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        parent = self.parent
        root = x
        while parent.get(root, root) != root:
            root = parent[root]
        while parent.get(x, x) != root:  # path compression
            parent[x], x = root, parent[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def find_groups(items, distance, galleries=None, skip_same_gallery=False,
                ignored=None, progress=None):
    """Group images by phash distance.

    items:      iterable of (image_id, phash_int). An image may appear several times
                (one entry per file); its files are always in the same group.
    distance:   max Hamming distance (0 = identical phash).
    galleries:  {image_id: set(gallery_ids)} for skip_same_gallery.
    skip_same_gallery: pairs of images that share a gallery are not linked
                (burst shots of one set look alike but are not duplicates).
    ignored:    iterable of sets of image ids the user marked "not duplicates";
                a group that lies completely inside one of them is dropped.
    Returns a list of groups (lists of image ids, ascending), largest first.
    """
    by_hash = {}
    for image_id, h in items:
        lst = by_hash.setdefault(h, [])
        if image_id not in lst:
            lst.append(image_id)
    uniq = list(by_hash.keys())
    galleries = galleries or {}

    uf = _UnionFind()

    def link(a, b):
        if a == b:
            return
        if skip_same_gallery:
            ga, gb = galleries.get(a), galleries.get(b)
            if ga and gb and not ga.isdisjoint(gb):
                return
        uf.union(a, b)

    # Union-find nodes are image ids, so the files of one image are always one node.

    # identical hashes
    for ids in by_hash.values():
        if len(ids) < 2:
            continue
        if not skip_same_gallery:
            for other in ids[1:]:
                uf.union(ids[0], other)
        else:
            for a, b in itertools.combinations(ids, 2):
                link(a, b)

    # near-identical hashes
    for i, j in close_pairs(uniq, distance, progress):
        for a in by_hash[uniq[i]]:
            for b in by_hash[uniq[j]]:
                link(a, b)

    groups = {}
    for ids in by_hash.values():
        for image_id in ids:
            groups.setdefault(uf.find(image_id), set()).add(image_id)
    result = [sorted(g) for g in groups.values() if len(g) > 1]

    if ignored:
        sets = [frozenset(s) for s in ignored if s]
        index = {}
        for k, s in enumerate(sets):
            for image_id in s:
                index.setdefault(image_id, []).append(k)
        kept = []
        for g in result:
            candidates = index.get(g[0], [])
            if any(set(g) <= sets[k] for k in candidates):
                continue
            kept.append(g)
        result = kept

    result.sort(key=lambda g: (-len(g), g[0]))
    return result


def distance(a, b):
    return popcount(a ^ b)
