"""Tests for the Image Duplicate Checker grouping. No Stash needed, stdlib only.

Run from the repo root:
    python -m pytest tests/test_image_duplicates.py -q
or without pytest:
    python tests/test_image_duplicates.py
"""

import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins", "image-duplicate-checker"))

import grouping as G  # noqa: E402
import merge as M  # noqa: E402


def _flip(h, bits, rnd):
    for b in rnd.sample(range(64), bits):
        h ^= 1 << b
    return h


def _brute_groups(items, distance, galleries=None, skip_same_gallery=False):
    ids = sorted({i for i, _ in items})
    hashes = {}
    for i, h in items:
        hashes.setdefault(i, []).append(h)
    parent = {i: i for i in ids}

    def find(x):
        while parent[x] != x:
            x = parent[x]
        return x

    for a_idx, a in enumerate(ids):
        for b in ids[a_idx + 1:]:
            if skip_same_gallery and galleries and (galleries.get(a, set()) & galleries.get(b, set())):
                continue
            if any(G.distance(x, y) <= distance for x in hashes[a] for y in hashes[b]):
                parent[find(b)] = find(a)
    groups = {}
    for i in ids:
        groups.setdefault(find(i), []).append(i)
    return sorted(sorted(g) for g in groups.values() if len(g) > 1)


def _random_items(rnd, n, dup_rate=0.3, max_flip=10):
    items, base = [], []
    for i in range(1, n + 1):
        if base and rnd.random() < dup_rate:
            h = _flip(rnd.choice(base), rnd.randint(0, max_flip), rnd)
        else:
            h = rnd.getrandbits(64)
        base.append(h)
        items.append((i, h))
    return items


def test_parse_phash():
    assert G.parse_phash("ffffffffffffffff") == (1 << 64) - 1
    assert G.parse_phash("0") == 0
    assert G.parse_phash("") is None
    assert G.parse_phash(None) is None
    assert G.parse_phash("xyz") is None


def test_matches_brute_force_for_all_distances():
    rnd = random.Random(7)
    items = _random_items(rnd, 400)
    for d in (0, 1, 2, 3, 4, 6, 8, 10, 12, 16):
        got = sorted(G.find_groups(items, d))
        want = _brute_groups(items, d)
        assert got == want, "distance %d" % d


def test_block_choice_never_misses_pairs():
    # pairs exactly at the distance limit, for every distance
    rnd = random.Random(3)
    for d in range(0, 17):
        items = []
        for k in range(50):
            h = rnd.getrandbits(64)
            items.append((2 * k + 1, h))
            items.append((2 * k + 2, _flip(h, d, rnd)))
        groups = G.find_groups(items, d)
        found = {tuple(g) for g in groups}
        for k in range(50):
            assert any(2 * k + 1 in g and 2 * k + 2 in g for g in found), (d, k)


def test_several_files_per_image_and_identical_hashes():
    items = [(1, 10), (1, 0xFF00), (2, 0xFF01), (3, 10), (4, 12345678)]
    groups = G.find_groups(items, 1)
    assert groups == [[1, 2, 3]]


def test_skip_same_gallery():
    h = 0x1234567890ABCDEF
    items = [(1, h), (2, h ^ 1), (3, h ^ 2)]
    gal = {1: {10}, 2: {10}, 3: {20}}
    assert G.find_groups(items, 2) == [[1, 2, 3]]
    # 1-2 share gallery 10, but both are close to 3 -> still one group via 3
    assert G.find_groups(items, 2, galleries=gal, skip_same_gallery=True) == [[1, 2, 3]]
    # without the bridge they are not linked
    assert G.find_groups(items[:2], 2, galleries=gal, skip_same_gallery=True) == []
    rnd = random.Random(11)
    items = _random_items(rnd, 300)
    gal = {i: {rnd.randint(1, 40)} for i, _ in items}
    for d in (0, 4, 8):
        got = sorted(G.find_groups(items, d, galleries=gal, skip_same_gallery=True))
        assert got == _brute_groups(items, d, gal, True), d


def test_ignored_groups_are_dropped_until_something_new_joins():
    h = 0xABCDEF
    items = [(1, h), (2, h)]
    assert G.find_groups(items, 0, ignored=[{1, 2}]) == []
    assert G.find_groups(items + [(3, h)], 0, ignored=[{1, 2}]) == [[1, 2, 3]]


def test_merge_payload_unions_and_fills():
    keep = {"id": "1", "title": "", "code": None, "details": "keep details", "photographer": "",
            "date": None, "rating100": 40, "organized": False, "o_counter": 1,
            "urls": ["a"], "studio": None, "tags": [{"id": "5"}], "performers": [],
            "galleries": [{"id": "7"}]}
    other = {"id": "2", "title": "Other", "code": "X1", "details": "other details", "photographer": "P",
             "date": "2024-01-02", "rating100": 80, "organized": True, "o_counter": 3,
             "urls": ["a", "b"], "studio": {"id": "9"}, "tags": [{"id": "5"}, {"id": "6"}],
             "performers": [{"id": "3"}],
             "galleries": [{"id": "8"}, {"id": "9", "folder": {"id": "1"}}, {"id": "10", "files": [{"id": "4"}]}]}
    payload, o_add = M.merge_payload(keep, [other], M.DEFAULT_OPTIONS)
    assert payload["id"] == "1"
    assert payload["tag_ids"] == ["5", "6"]
    assert payload["performer_ids"] == ["3"]
    assert payload["gallery_ids"] == ["7", "8"]
    assert payload["urls"] == ["a", "b"]
    assert payload["rating100"] == 80
    assert payload["organized"] is True
    assert payload["title"] == "Other" and payload["code"] == "X1"
    assert payload["studio_id"] == "9" and payload["photographer"] == "P"
    assert payload["date"] == "2024-01-02"
    assert "details" not in payload  # keep's own value wins
    assert o_add == 3
    opts = dict(M.DEFAULT_OPTIONS, tags=False, o_counter=False, rating=False, fill=False)
    payload, o_add = M.merge_payload(keep, [other], opts)
    assert "tag_ids" not in payload and "rating100" not in payload and "title" not in payload
    assert o_add == 0


def test_speed_at_library_scale():
    """240k hashes with 20% near-duplicates must group in reasonable time."""
    n = int(os.environ.get("DUP_BENCH_N", "40000"))
    rnd = random.Random(1)
    items = _random_items(rnd, n, dup_rate=0.2, max_flip=6)
    for d in (0, 4, 8):
        t = time.time()
        groups = G.find_groups(items, d)
        took = time.time() - t
        print("n=%d d=%d groups=%d %.1fs" % (n, d, len(groups), took))
        assert took < max(60.0, n / 2000.0)


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print("FAIL", name, repr(exc))
    sys.exit(1 if failures else 0)
