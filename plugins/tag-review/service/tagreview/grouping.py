"""Which loose pictures are one set: the same person, clothes and place?

By looks alone this cannot be said in a large library: among 200,000 others there are always some that look as similar as the next
picture of the same shoot. But what was taken together was mostly also saved together. In a real library two pictures next to each
other in the same folder are about 500 times as likely to be this similar as two that are far apart. So pictures are compared with
their neighbours in the folder, by number and by name.

The values were measured with 5,194 pictures of 304 real galleries, lined up as if they were in one folder: 96 % of the proposed sets
are entirely from one gallery, and on average 88 % of a gallery are found in one set. With 5 to 250 galleries mixed with loose pictures,
97 to 100 % of the pictures in a set belong there.
"""

import numpy as np

WINDOW = 40                                     # compare with this many next pictures of the folder
NEAR = ((3, 0.12), (10, 0.08), (40, 0.04))      # so many places apart: similarity counts this much more
STEM = 0.05                                     # the names begin alike and end with a number
LINK, MEAN = 0.38, 0.32                         # similarity (with that) of two pictures that connects them, and what two groups must have on average
OTHER, SAME = 0.0, 0.45                         # faces less alike are two persons, more alike one
MOST = 400
CALM = 0.15                                     # in the library these values were measured with, 1 % of all pairs were less alike than minus this


def lift(Z):
    """In a small library even unrelated pictures seem more alike or more different. Then the limits above rise by this much.
    Measured with the pairs that are least alike: pictures of one set cannot spoil that."""
    S = Z[np.random.default_rng(0).permutation(len(Z))[:1500]]
    return 0.0 if len(S) < 20 else 1.35 * max(0.0, -float(np.quantile((S @ S.T)[np.triu_indices(len(S), 1)], 0.01)) - CALM)


def pairs(Z, folder, place, stem=None, up=0.0):
    """Pairs that may belong together: (i, j, strength). Everything is sorted by folder and place; place = number within the folder."""
    n, out = len(Z), [(np.zeros(0, int), np.zeros(0, int), np.zeros(0))]
    for d in range(1, min(WINDOW, n - 1) + 1):
        i = np.arange(n - d)
        i = i[(folder[i] == folder[i + d]) & (place[i + d] - place[i] <= WINDOW)]
        if not len(i):
            break
        s = np.concatenate([np.einsum("ij,ij->i", Z[a], Z[a + d]) for a in np.array_split(i, len(i) // 60000 + 1)])
        gap = place[i + d] - place[i]
        s = s + np.select([gap <= g for g, _ in NEAR], [b for _, b in NEAR], 0)
        if stem is not None:
            s = s + STEM * ((stem[i] == stem[i + d]) & (stem[i] >= 0))
        k = s >= LINK + up
        out.append((i[k], i[k] + d, s[k]))
    return [np.concatenate(x) for x in zip(*out)]


def group(Z, links, face=None, up=0.0):
    """Put the strongest pairs together first, but only as long as both groups are alike on average and do not show two different persons.
    face: one line per picture (zeros: no good face). Returns the group of every picture."""
    n = len(Z)
    boss, size, total = list(range(n)), [1] * n, Z.astype(np.float32)
    F = None if face is None else face.astype(np.float32)

    def top(i):
        while boss[i] != i:
            boss[i] = i = boss[boss[i]]
        return i
    I, J, S = links
    o = np.argsort(-S, kind="stable")
    for i, j in zip(I[o].tolist(), J[o].tolist()):
        a, b, want = top(i), top(j), MEAN + up
        if a == b or size[a] + size[b] > MOST:
            continue
        if F is not None:
            fa, fb = F[a], F[b]
            la, lb = float(fa @ fa), float(fb @ fb)
            if la and lb:
                c = float(fa @ fb) / (la * lb) ** 0.5
                if c < OTHER:
                    continue
                if c > SAME:
                    want -= 0.06
        if float(total[a] @ total[b]) / (size[a] * size[b]) < want:
            continue
        if size[a] < size[b]:
            a, b = b, a
        boss[b] = a
        size[a] += size[b]
        total[a] += total[b]
        if F is not None:
            F[a] += F[b]
    return np.array([top(i) for i in range(n)], int)
