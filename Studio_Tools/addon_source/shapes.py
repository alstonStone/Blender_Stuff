"""Simple collision shapes from 3D walls. Plain numpy, no Blender.
The walls are sliced just above the floor and drawn on a fine grid. Small gaps and bumps are smoothed over, and the outline is reduced to a few corners."""
import math
import numpy as np

CELL = .05                                                      # meters
SMOOTH = .3                                                     # gaps and notches up to twice this are filled. Doors are wider
CORNER = .12                                                    # how far a simplified outline may be from the wall


def crossings(v, tri, h):
    """Where a mesh crosses the height h: segments (n, 2 points, 2), all turning the same way around the solid part."""
    w = v[tri]
    up = w[..., 2] >= h
    n = up.sum(1)
    w, up = w[(n == 1) | (n == 2)], up[(n == 1) | (n == 2)]
    if not len(w):
        return np.empty((0, 2, 2))
    alone_up = up.sum(1) == 1
    k = np.where(alone_up, up.argmax(1), (~up).argmax(1))         # the corner that is on its own side
    i = np.arange(len(w))
    a, b, c = w[i, k], w[i, (k + 1) % 3], w[i, (k + 2) % 3]

    def cut(p, q):
        t = (h - p[:, 2]) / (q[:, 2] - p[:, 2])
        return p[:, :2] + (q[:, :2] - p[:, :2]) * t[:, None]
    s = np.stack([cut(a, b), cut(a, c)], 1)
    s[~alone_up] = s[~alone_up][:, ::-1]
    return s


def closed(tri):
    """Is this a solid without open edges?"""
    e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    return len(e) > 0 and bool((np.unique(e, axis=0, return_counts=True)[1] == 2).all())


def weld(v, tri):
    """Join points in the same place, so a box with split corners still counts as solid."""
    _, first, inv = np.unique(np.round(v, 4), axis=0, return_index=True, return_inverse=True)
    t = inv.ravel()[tri]
    return v[first], t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]


class Grid:
    def __init__(self, low, high, cell=CELL):
        self.cell = max(cell, float(max(high - low)) / 5000)
        self.at = np.asarray(low, float) - self.cell * 30
        w, h = (np.ceil((np.asarray(high) - self.at) / self.cell) + 30).astype(int)
        self.shape = h, w

    def empty(self):
        return np.zeros(self.shape, bool)

    def fill(self, seg):
        """The inside of closed outlines."""
        a, b = (seg[:, 0] - self.at) / self.cell, (seg[:, 1] - self.at) / self.cell
        lo, hi = np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1])
        r0, r1 = np.ceil(lo - .5).astype(int), np.ceil(hi - .5).astype(int)            # rows whose middle is crossed
        n = np.maximum(r1 - r0, 0)
        i = np.repeat(np.arange(len(n)), n)
        row = r0[i] + np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n)
        t = (row + .5 - a[i, 1]) / (b[i, 1] - a[i, 1])
        x = a[i, 0] + (b[i, 0] - a[i, 0]) * t
        col = np.clip(np.ceil(x - .5).astype(int), 0, self.shape[1])
        turn, count = (np.zeros((self.shape[0], self.shape[1] + 1), int) for _ in range(2))
        np.add.at(turn, (row, col), np.sign(b[i, 1] - a[i, 1]).astype(int))
        np.add.at(count, (row, col), 1)
        return ((turn.cumsum(1) != 0) | (count.cumsum(1) % 2 == 1))[:, :-1]

    def draw(self, seg, thick=2):
        """Lines, for walls without thickness."""
        a, b = (seg[:, 0] - self.at) / self.cell, (seg[:, 1] - self.at) / self.cell
        n = np.ceil(np.linalg.norm(b - a, axis=1) * 2).astype(int) + 1
        i = np.repeat(np.arange(len(n)), n)
        t = (np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n)) / np.maximum(n[i] - 1, 1)
        p = np.floor(a[i] + (b[i] - a[i]) * t[:, None]).astype(int)
        m = self.empty()
        m[p[:, 1], p[:, 0]] = True
        return grow(m, thick)

    def world(self, loop):
        return np.asarray(loop, float) * self.cell + self.at

    def loops(self, m, least=.05, holes=.3):
        """Outlines of the filled area: [(points in meters, is it a hole?)]."""
        out = []
        for loop in trace(m):
            p = self.world(loop)
            x, y = p[:, 0], p[:, 1]
            area = float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum() / 2)
            if area > least or area < -holes:
                p = simplify(p, max(CORNER, self.cell * 2))
                if len(p) > 2:
                    out.append((p, area < 0))
        return out


def grow(m, r):
    """Make the filled area r cells larger on every side."""
    for axis in (0, 1):
        n = m.shape[axis]
        c = np.concatenate([np.zeros_like(m[:1] if axis == 0 else m[:, :1], int), m.cumsum(axis)], axis)
        i = np.arange(n)
        m = np.take(c, np.minimum(i + r + 1, n), axis) > np.take(c, np.maximum(i - r, 0), axis)
    return m


def shrink(m, r):
    return ~grow(~m, r)


def close(m, r):
    return m | shrink(grow(m, r), r)


def trace(m):
    """Every outline, along the edges of the cells. Filled cells are on the left, so outlines run counterclockwise and holes clockwise."""
    p = np.pad(m, 1)
    steps = {}

    def add(ys, xs, dy, dx):
        for y, x in zip(ys.tolist(), xs.tolist()):
            steps.setdefault((x, y), []).append((x + dx, y + dy))
    c = p[1:-1, 1:-1]
    y, x = np.nonzero(c & ~p[:-2, 1:-1])                          # nothing below (y grows upward here)
    add(y, x, 0, 1)
    y, x = np.nonzero(c & ~p[2:, 1:-1])
    add(y + 1, x + 1, 0, -1)
    y, x = np.nonzero(c & ~p[1:-1, 2:])
    add(y, x + 1, 1, 0)
    y, x = np.nonzero(c & ~p[1:-1, :-2])
    add(y + 1, x, -1, 0)
    out = []
    while steps:
        start = next(iter(steps))
        at, last, loop = start, None, []
        while True:
            go = steps[at]
            if len(go) > 1 and last:                              # two corners touch here: turn left, so they stay apart
                d = (at[0] - last[0], at[1] - last[1])
                go.sort(key=lambda q: d[0] * (q[1] - at[1]) - d[1] * (q[0] - at[0]))
            nxt = go.pop()
            if not go:
                del steps[at]
            d = (nxt[0] - at[0], nxt[1] - at[1])
            if not last or d != (at[0] - last[0], at[1] - last[1]):
                loop.append(at)                                   # only corners matter
            last, at = at, nxt
            if at == start:
                break
        out.append(loop)
    return out


def simplify(p, far):
    """Fewer corners, never further than `far` from the outline."""
    a = int(((p - p[0]) ** 2).sum(1).argmax())
    b = int(((p - p[a]) ** 2).sum(1).argmax())
    p = np.roll(p, -a, 0)
    b = (b - a) % len(p)
    ring = np.concatenate([p, p[:1]])
    keep, todo = {0, b}, [(0, b), (b, len(p))]
    while todo:
        i, j = todo.pop()
        if j - i < 2:
            continue
        d = ring[j] - ring[i]
        q = ring[i + 1:j] - ring[i]
        n = math.hypot(*d)
        dist = np.abs(q[:, 0] * d[1] - q[:, 1] * d[0]) / n if n > 1e-9 else np.linalg.norm(q, axis=1)
        k = int(dist.argmax())
        if dist[k] > far:
            keep.add(i + 1 + k)
            todo += [(i, i + 1 + k), (i + 1 + k, j)]
    return p[sorted(keep)]


def inside(pt, loop):
    x, y = pt
    a, b = loop, np.roll(loop, -1, 0)
    m = (a[:, 1] > y) != (b[:, 1] > y)
    a, b = a[m], b[m]
    return bool((x < a[:, 0] + (y - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0])).sum() % 2)


def section(meshes, height):
    """The walls as a filled drawing. meshes: [(points, triangles)] with the slicing direction as the third number.
    height(points) gives the heights to slice that mesh at."""
    parts = []
    for v, tri in meshes:
        v, tri = weld(v, tri)
        solid = closed(tri)
        for h in height(v):
            s = crossings(v, tri, h)
            if len(s):
                parts.append((s, solid))
    if not parts:
        return None, None
    pts = np.concatenate([s.reshape(-1, 2) for s, _ in parts])
    g = Grid(pts.min(0), pts.max(0))
    m = g.empty()
    for s, solid in parts:
        m |= g.fill(s) if solid else g.draw(s)
    return g, m


def outlines(g, m):
    """[(points, 'solid' or 'edge')]. A wall that closes a ring becomes its two edges, because a solid shape can't have a hole."""
    loops = g.loops(close(m, max(1, round(SMOOTH / g.cell))))
    outer, holes = [p for p, hole in loops if not hole], [p for p, hole in loops if hole]
    ring = set()
    for h in holes:
        around = [i for i, p in enumerate(outer) if inside(h[0] + (h[1] - h[0]) * .01, p)]
        if around:
            ring.add(min(around, key=lambda i: np.ptp(outer[i], 0).prod()))
    return [(p, "edge" if i in ring else "solid") for i, p in enumerate(outer)] + [(h, "edge") for h in holes]


def rooms(g, m, door=.8):
    """The space enclosed by the walls, as if every door were closed."""
    shut = close(m, round(door / g.cell))
    full = g.empty()
    for p, hole in g.loops(shut):
        if not hole:
            full |= g.fill(np.stack([p, np.roll(p, -1, 0)], 1))
    free = shrink(full & ~close(m, max(1, round(SMOOTH / g.cell))), max(1, round(.15 / g.cell)))
    return [p for p, hole in g.loops(free, least=.5, holes=1e9) if not hole]
