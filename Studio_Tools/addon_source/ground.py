"""Ground and tiles: repeating textures, flat details, floor tiles and platform tiles.
Everything that rearranges a picture works on positions instead of colors, so previews can be recolored without rendering again."""
import math
import os
import time
import bpy
import numpy as np
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from . import capture, kinds, output, pixels, sprite, style
from .sprite import JOBS, Problem, Setup, clock
from .style import P

MAKE = [("TEXTURE", "Repeating Texture", "One picture that repeats without a visible edge, for large areas of any shape. Grass, dirt, water, brick walls"),
        ("DECAL", "Decal", "A flat detail with see-through edges that lies on the ground. Puddles, cracks, dirt patches"),
        ("TILES", "Floor Tiles", "Square tiles you paint in Godot, one for each item in the list. Larger grounds are split into several tiles"),
        ("PLATFORM", "Platform Tiles", "Solid blocks for a side-scrolling game. Model one block, 3 tiles wide and 3 tall, and Godot picks the right edge or corner while you paint")]
EDGES = [("STITCH", "Blend Edges", "Joins the edges where they look most alike. Works for any natural ground"),
         ("REPEATS", "Already Repeats", "For brick, planks and other patterns you modeled to fit exactly. Keeps every line straight")]
MARGIN = 8                                                      # pixels around a tile, so lines and clean-up run on across the edge


class ST_Ground(bpy.types.PropertyGroup):
    make: P(EnumProperty, "Make", "What to render", items=MAKE, default="TEXTURE")
    split: P(EnumProperty, "List", "How the scene is divided", items=kinds.SPLIT, default="COLLECTION", update=sprite._relist)
    edges: P(EnumProperty, "Edges", "How the picture is made to repeat", items=EDGES, default="STITCH")
    tile: P(FloatProperty, "Tile Size", "Width of one tile in meters. 1 meter at 32 pixels per meter is a 32 pixel tile", default=1, min=.05, max=50, precision=2)
    blend: P(BoolProperty, "Blend Two Grounds", "Makes the 16 tiles for painting one ground next to another in Godot, such as grass that runs into dirt", default=False)
    wobble: P(FloatProperty, "Edge Wobble", "0 = straight edges between the two grounds. Higher = more uneven", default=.4, min=0, max=1, subtype="FACTOR")
    solid: P(BoolProperty, "Solid Platforms", "Adds a collision shape to every platform tile, so characters can stand on it", default=True)
    save_scene: P(BoolProperty, "Godot Files", "A ready-made scene for textures and decals, and a TileSet for tiles", default=True)
    save_normal: P(BoolProperty, "Normal Maps", "Extra pictures that let torches and spells in Godot light the bumps", default=True)
    look: P(StringProperty, "Look", "Empty = the game's look. Pick another look for ground only")
    folder: P(StringProperty, "Save To", "Folder for finished ground. Each set gets its own folder inside it", subtype="DIR_PATH", default="//ground/", options=set(style.PATH_OPTIONS))
    res_folder: P(StringProperty, "Godot Folder", "Where you will put the files in your Godot project. Only needed when saving outside a Godot project", default="res://ground")
    # about this model only
    ground_a: StringProperty(name="First Ground", description="The ground that fills most of the level, such as grass")
    ground_b: StringProperty(name="Second Ground", description="The ground you paint on top of it, such as dirt")
    items: CollectionProperty(type=kinds.ST_Item)
    shown: IntProperty(default=0, min=0)


style.TOOLS["ground_studio"] = (sprite.GROUPS["GROUND"], [(k, k) for k in ("make", "split", "edges", "tile", "blend", "wobble", "solid", "save_scene", "save_normal",
                                                                          "look", "folder", "res_folder")])


# ---------------------------------------------------------------- positions
def positions(h, w):
    return np.mgrid[0:h, 0:w]


def wrap(yx, m):
    """The same picture with m pixels of its own other side around it."""
    return np.pad(yx, ((0, 0), (m, m), (m, m)), mode="wrap")


def pick(ready, yx, s):
    """Rearrange a captured picture: pixel (y, x) of the result comes from position yx."""
    q, names, raw = ready
    y, x = yx
    q = {k: a[y, x] for k, a in q.items()}
    if raw is not None:
        h, w = y.shape
        yy = (y[:, None, :, None] * s + np.arange(s)[None, :, None, None] + np.zeros((1, 1, 1, s), int)).reshape(h * s, w * s)
        xx = (x[:, None, :, None] * s + np.zeros((1, s, 1, 1), int) + np.arange(s)[None, None, None, :]).reshape(h * s, w * s)
        raw = {k: a[yy, xx] for k, a in raw.items()}
    return q, names, raw


def join(a, b):
    """Two captures of the same height side by side."""
    other = {**b[0], "part": b[0]["part"] + 1000 * (b[0]["part"] > 0)}        # so parts of the two grounds are never mistaken for each other
    q = {k: np.concatenate([v, other[k]], 1) for k, v in a[0].items()}
    names = {**a[1], **b[1], "by object": {**a[1].get("by object", {}), **b[1].get("by object", {})}}
    return q, names, {k: np.concatenate([v, b[2][k]], 1) for k, v in a[2].items()} if a[2] is not None else None


def looks(q):
    """What the eye compares when two edges are joined."""
    return np.clip(pixels.to_srgb(q["comb"]), 0, 1).astype(float)


# ---------------------------------------------------------------- joining edges
def cheapest(cost, start=None):
    """The path from top to bottom that crosses the smallest differences, moving at most one column per row."""
    h, k = cost.shape
    total, back = np.empty((h, k)), np.zeros((h, k), int)
    total[0] = cost[0] if start is None else np.where(np.arange(k) == start, cost[0], 1e18)
    for y in range(1, h):
        p = np.pad(total[y - 1], 1, constant_values=1e18)
        near = np.stack([p[:-2], p[1:-1], p[2:]])
        c = near.argmin(0)
        total[y], back[y] = cost[y] + near[c, np.arange(k)], c - 1
    path = np.empty(h, int)
    path[-1] = total[-1].argmin() if start is None else start
    for y in range(h - 1, 0, -1):
        path[y - 1] = path[y] + back[y, path[y]]
    return path, total[-1, path[-1]]


def ring(cost):
    """The same, but ending where it started, because the result repeats in that direction too."""
    return min((cheapest(cost, s) for s in np.unique(np.linspace(0, cost.shape[1] - 1, 12).astype(int))), key=lambda r: r[1])[0]


def stitch(img, yx, again):
    """Shift the picture by half, so its old edges meet in the middle, and cover them with the original."""
    h, w = img.shape[:2]
    c, b = w // 2, max(3, w // 5)
    moved, there = np.roll(img, c, 1), np.roll(yx, c, 2)
    diff = ((moved - img) ** 2).sum(-1) + 1e-6 * np.random.default_rng(1).random((h, w))
    find = ring if again else lambda k: cheapest(k)[0]
    left, right = find(diff[:, c - b:c - 1]) + c - b, find(diff[:, c + 1:c + b]) + c + 1
    x = np.arange(w)[None]
    m = (x > left[:, None]) & (x <= right[:, None])
    return np.where(m[..., None], img, moved), np.where(m, yx, there)


def seamless(img):
    """Positions that turn any picture into one that repeats."""
    h, w = img.shape[:2]
    a, yx = stitch(img, positions(h, w), False)
    _, yx = stitch(a.swapaxes(0, 1), yx.swapaxes(1, 2), True)
    return yx.swapaxes(1, 2)


# ---------------------------------------------------------------- one ground
class Ground:
    """One item of the list, measured."""
    def __init__(self, context, name, objs):
        self.context, self.name = context, name
        S = self.S = Setup(context, objs)
        o = S.o
        S.front_on = S.st.view == "SIDE" or o.make == "PLATFORM"
        S.ppm, S.super = style.ppm(S.st), capture.SUPER
        biggest = None
        for x in objs:                                                  # pebbles that stick out don't change the size
            pts = capture.world_points(context.scene, [x])
            if len(pts):
                lo, hi = pts.min(0), pts.max(0)
                size = (hi[0] - lo[0]) * (hi[2] - lo[2] if S.front_on else hi[1] - lo[1])
                if biggest is None or size > biggest[0]:
                    biggest = size, lo, hi
        if biggest is None or biggest[0] <= 0:
            raise Problem(f"'{name}' has no {'front' if S.front_on else 'ground'} to capture. " + ("Its largest object must face the front (numpad 1)" if S.front_on else
                                                                                                "Its largest object should be a flat plane or block seen from above"))
        _, lo, hi = biggest
        self.lo, self.hi, self.mid = lo, hi, (lo + hi) / 2
        self.wide, self.deep = hi[0] - lo[0], hi[2] - lo[2] if S.front_on else hi[1] - lo[1]
        if S.front_on:
            self.mid[1] = lo[1]
        else:
            self.mid[2] = hi[2]
        self.view = S.view(0)
        self.squash = 1.0 if S.front_on else float(self.view.up[1] * self.view.stretch)     # how tall 1 meter of ground is, compared with its width

    def fit(self, tile):
        """Adjust the scale by a hair, so a tile is an exact number of pixels both ways."""
        S = self.S
        self.tw, self.th = max(4, round(tile * S.ppm)), max(4, round(tile * S.ppm * self.squash))
        self.scale(self.tw / tile, self.th / tile)
        self.nx, self.ny = max(1, round(self.wide / tile)), max(1, round(self.deep / tile))

    def scale(self, across, down):
        """Exact pixels per meter of ground, sideways and up the screen."""
        S = self.S
        S.ppm = across
        self.view = S.view(0)
        self.view.stretch *= down / (across * self.squash)
        self.squash = down / across

    def shoot(self, w, h, margin=0, repeats=False):
        """Capture w x h pixels around the middle. With repeats, copies of the ground surround it."""
        S = self.S
        across, down = w / S.ppm, h / S.ppm / self.squash
        S.cfg["copies"] = ((across, 0, down) if S.front_on else (across, down, 0)) if repeats else None
        S.check_size(w, h, 1, self.name)
        if max(w, h) > int(S.st.max_size):
            raise Problem(f"'{self.name}' would be {w} x {h} pixels, larger than the largest picture ({S.st.max_size}). A smaller area is enough, because the ground repeats")
        with capture.Studio(S.scene, self.context.view_layer, S.objs, S.cfg) as studio:
            studio.reach = float(np.linalg.norm(np.maximum(abs(self.lo - self.mid), abs(self.hi - self.mid))))
            box = (-(w // 2) - margin, h // 2 + margin, w + 2 * margin, h + 2 * margin)
            ready = S.grab(studio, self.view, self.mid, box)
        if not S.front_on:                                              # measure height above the ground, not distance from the tilted camera
            slope = math.cos(self.view.t) / (S.ppm * self.squash)
            q = ready[0]
            q["d"] = q["d"] - ((box[1] - .5 - np.arange(box[3])) * slope)[:, None]
        ready[0]["d"] = np.round(ready[0]["d"], 3)                      # to the millimeter, so equal bricks get equal lines
        return ready, box


def holes(S, ready, what):
    if not ready[0]["a"].all():
        S.notes.append(f"! {what} has empty spots. Make the ground cover its whole area")


def texture_shot(G):
    """A picture that repeats, with a wrapped margin. Returns (part, size)."""
    S, o = G.S, G.S.o
    w, h = round(G.wide * S.ppm), round(G.deep * S.ppm * G.squash)
    if S.look["dither"]:
        w, h = w // 4 * 4, h // 4 * 4                                   # so the dots line up across the edge
    if min(w, h) < 16:
        raise Problem(f"'{G.name}' is only {w} x {h} pixels. Make the area larger")
    if o.edges == "REPEATS":
        G.scale(w / G.wide, h / G.deep)
    ready, _ = G.shoot(w, h, 0, o.edges == "REPEATS")
    holes(S, ready, f"'{G.name}'")
    yx = seamless(looks(ready[0])) if o.edges == "STITCH" else positions(h, w)
    return dict(ready=pick(ready, wrap(yx, MARGIN), S.super), view=G.view, box=(-MARGIN, MARGIN, w + 2 * MARGIN, h + 2 * MARGIN), ppm=S.ppm, super=S.super, after=unwrap), (w, h)


def unwrap(a):
    return a[MARGIN:-MARGIN, MARGIN:-MARGIN]


def tile_shot(G):
    """Every tile of one ground, as one picture."""
    G.fit(G.S.o.tile)
    w, h = G.nx * G.tw, G.ny * G.th
    ready, box = G.shoot(w, h, MARGIN, True)
    holes(G.S, ready, f"'{G.name}'")
    if abs(G.nx * G.S.o.tile - G.wide) > .02 * G.S.o.tile or abs(G.ny * G.S.o.tile - G.deep) > .02 * G.S.o.tile:
        G.S.notes.append(f"! '{G.name}' is {G.wide:.2f} x {G.deep:.2f} m, which isn't a whole number of tiles, so its edges may not line up")
    return dict(ready=ready, view=G.view, box=(0 - MARGIN, 0 + MARGIN) + box[2:], ppm=G.S.ppm, super=G.S.super, after=unwrap), (w, h)


# ---------------------------------------------------------------- two grounds
def noise(w, h, cells, seed=11):
    """Smooth random hills between -1 and 1 that repeat at the edges."""
    rng, out, amp, total = np.random.default_rng(seed), np.zeros((h, w)), 1.0, 0.0
    for o in range(3):
        c = cells * 2 ** o
        g = rng.uniform(-1, 1, (c, c))
        u, v = (np.arange(w) + .5) / w * c, (np.arange(h) + .5) / h * c
        x, y = np.floor(u).astype(int), np.floor(v).astype(int)
        fx, fy = u - x, v - y
        fx, fy = fx * fx * (3 - 2 * fx), (fy * fy * (3 - 2 * fy))[:, None]
        top = g[y % c][:, x % c] * (1 - fx) + g[y % c][:, (x + 1) % c] * fx
        low = g[(y + 1) % c][:, x % c] * (1 - fx) + g[(y + 1) % c][:, (x + 1) % c] * fx
        out += amp * (top * (1 - fy) + low * fy)
        total, amp = total + amp, amp / 2
    return out / total


def second(bits, w, h, wobble, m):
    """Where the second ground shows, for the corners (top left, top right, bottom right, bottom left) that have it."""
    u, v = np.clip((np.arange(-m, w + m) + .5) / w, 0, 1)[None], np.clip((np.arange(-m, h + m) + .5) / h, 0, 1)[:, None]
    f = bits[0] * (1 - u) * (1 - v) + bits[1] * u * (1 - v) + bits[2] * u * v + bits[3] * (1 - u) * v
    if sum(bits) in (0, 4):
        return f >= .5
    return f + .45 * wobble * np.pad(noise(w, h, 3), m, mode="wrap") >= .5


def pair(context):
    """The two grounds to blend."""
    g = context.scene.studio_ground
    found = {style.safe(n): o for n, o in every(context)}
    want = [style.safe(n) if n else "" for n in (g.ground_a, g.ground_b)]
    if not all(n in found for n in want) or want[0] == want[1]:
        raise Problem("Choose a First Ground and a different Second Ground for Blend Two Grounds")
    return [Ground(context, n, found[n]) for n in want]


def blend_shot(A, B, wobble):
    """The 16 tiles as one picture, 4 across. Every tile keeps its margin until it is colored."""
    both = []
    for G in (A, B):
        G.fit(G.S.o.tile)
        single = G.nx == G.ny == 1
        ready, _ = G.shoot(G.tw, G.th, 0, single)
        holes(G.S, ready, f"'{G.name}'")
        both.append(pick(ready, positions(G.th, G.tw) if single else seamless(looks(ready[0])), G.S.super))
    w, h, m = A.tw, A.th, MARGIN
    base, tiles, bits = wrap(positions(h, w), m), [], []
    for i in range(16):
        b = [i >> k & 1 for k in range(4)]
        yx = base.copy()
        yx[1] += w * second(b, w, h, wobble, m)
        tiles.append(yx)
        bits.append(b)
    yx = np.concatenate([np.concatenate(tiles[r:r + 4], 2) for r in range(0, 16, 4)], 1)

    def after(a):
        W, H = w + 2 * m, h + 2 * m
        return np.concatenate([np.concatenate([a[r * H + m:(r + 1) * H - m, c * W + m:(c + 1) * W - m] for c in range(4)], 1) for r in range(4)], 0)
    S = A.S
    S.mats.update({k: v for k, v in B.S.mats.items() if k not in S.mats})
    return dict(ready=pick(join(*both), yx, S.super), view=A.view, box=(0, 0, yx.shape[2], yx.shape[1]), ppm=S.ppm, super=S.super, after=after), bits


# ---------------------------------------------------------------- platforms
def platform_shot(G):
    """One block, cut into tiles. Its middle pieces are changed so they repeat. Returns (part, tiles, columns, rows)."""
    G.fit(G.S.o.tile)
    S, tw, th, nx, ny = G.S, G.tw, G.th, G.nx, G.ny
    if nx < 3 or ny == 2:
        raise Problem(f"'{G.name}' is {G.wide:.1f} x {G.deep:.1f} m. With tiles of {S.o.tile:g} m, model a block {3 * S.o.tile:g} m wide, and either {S.o.tile:g} m or {3 * S.o.tile:g} m tall")
    w, h = nx * tw, ny * th
    ready, box = G.shoot(w, h)
    q = ready[0]
    if S.grow:                                                          # the outline is drawn inside the block, so it isn't cut off
        a = q["a"]
        for _ in range(S.grow):
            p = np.pad(a, 1)
            a = a & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
        q["a"], q["part"], q["mat"] = a, np.where(a, q["part"], 0), np.where(a, q["mat"], 0)
    img = looks(q)
    y, x = positions(h, w)
    b = max(2, tw // 3)
    # every tile ends like the first column and starts like the second, so any two fit together
    if nx > 2:
        mid = np.arange(2 * tw - b, 2 * tw)
        cut = cheapest(((img[:, mid] - img[:, mid - tw]) ** 2).sum(-1))[0]
        x[:, mid] = np.where(np.arange(b)[None] > cut[:, None], mid - tw, mid)
        last = np.arange((nx - 1) * tw, (nx - 1) * tw + b)
        cut = cheapest(((img[:, last] - img[:, last - (nx - 2) * tw]) ** 2).sum(-1))[0]
        x[:, last] = np.where(np.arange(b)[None] < cut[:, None], last - (nx - 2) * tw, last)
    if ny > 2:                                                          # straight cuts here, so the joins between columns stay as they are
        now = img[y, x]
        mid = np.arange(2 * th - b, 2 * th)
        cut = ((now[mid] - now[mid - th]) ** 2).sum((1, 2)).argmin()
        y[mid[cut + 1:]] -= th
        x[mid[cut + 1:]] = x[mid[cut + 1:] - th]
        last = np.arange((ny - 1) * th, (ny - 1) * th + b)
        cut = ((now[last] - now[last - (ny - 2) * th]) ** 2).sum((1, 2)).argmin()
        x[last[:cut]] = x[last[:cut] - (ny - 2) * th]
        y[last[:cut]] -= (ny - 2) * th

    def halves(n, size):
        """For each case (first, middle, last, single): which source tile the two halves of a tile come from."""
        return [(0, 0), (1, 1), (n - 1, n - 1), (0, n - 1)] if n > 1 else [(0, 0)]
    cols, rows = halves(nx, tw), halves(ny, th)
    cells = []
    for r0, r1 in rows:
        line = []
        for c0, c1 in cols:
            ty = np.where(np.arange(th) < th // 2, r0, r1) * th + np.arange(th)
            tx = np.where(np.arange(tw) < tw // 2, c0, c1) * tw + np.arange(tw)
            line.append(np.stack([y[np.ix_(ty, tx)], x[np.ix_(ty, tx)]]))
        cells.append(np.concatenate(line, 2))
    yx = np.concatenate(cells, 1)
    tiles = []
    for r in range(len(rows)):
        for c in range(len(cols)):
            near = {}
            if c in (0, 1):
                near["right_side"] = 0
            if c in (1, 2):
                near["left_side"] = 0
            if len(rows) > 1 and r in (0, 1):
                near["bottom_side"] = 0
            if len(rows) > 1 and r in (1, 2):
                near["top_side"] = 0
            tiles.append((c, r, 0, near))
    return dict(ready=ready, view=G.view, box=(0, 0) + box[2:], ppm=S.ppm, super=S.super, after=lambda a: a[yx[0], yx[1]]), tiles, len(cols), len(rows)


def sample(tw, th, cols, rows):
    """A small level built from the platform tiles, for the preview."""
    plan = ["..##....", "........", "######.#", "######..", "######.#"] if rows > 1 else ["####..#", ".......", ".#####."]

    def full(r, c):
        return 0 <= r < len(plan) and 0 <= c < len(plan[0]) and plan[r][c] == "#"

    def case(before, after):
        return 1 if before and after else 0 if after else 2 if before else 3

    def draw(a):
        out = np.zeros((len(plan) * th, len(plan[0]) * tw, 4), np.uint8)
        for r in range(len(plan)):
            for c in range(len(plan[0])):
                if full(r, c):
                    i, j = case(full(r, c - 1), full(r, c + 1)), case(full(r - 1, c), full(r + 1, c)) if rows > 1 else 0
                    out[r * th:(r + 1) * th, c * tw:(c + 1) * tw] = a[j * th:(j + 1) * th, i * tw:(i + 1) * tw]
        return out
    return draw


def decal_shot(G):
    S = G.S
    with capture.Studio(S.scene, G.context.view_layer, S.objs, S.cfg) as studio:
        x, y = G.view.project(capture.world_points(studio.scene, S.objs) - G.mid)
        box = S.fit(np.array([x.min(), x.max(), y.min(), y.max()]), 0, False)
        return sprite.one_shot(S, studio, G.view, G.mid, box)


# ---------------------------------------------------------------- jobs
def every(context):
    g = context.scene.studio_ground
    return [(r[1], r[2]) for r in kinds.rows(context, g.split, sprite.refresh(context))]


def paint(S, part):
    """Final pictures (color, normal) of a captured part."""
    got = S.color(S.shade(part["ready"], (-part["box"][1] % 4, part["box"][0] % 4)))
    return [part["after"](a) if part.get("after") else a for a in got[:2]]


def check(context):
    g = context.scene.studio_ground
    out, notes = [], []
    items = [(G.name, G) for G in pair(context)] if g.make == "TILES" and g.blend else [(n, Ground(context, n, o)) for n, o in kinds.chosen(context)]
    for k, (name, G) in enumerate(items):
        yield k / len(items), f"Measuring {name}"
        if g.make in ("TILES", "PLATFORM"):
            G.fit(g.tile)
            if g.make == "PLATFORM" or not g.blend:
                out.append(f"{name}: {G.nx} x {G.ny} tiles of {G.tw} x {G.th} pixels")
        else:
            out.append(f"{name}: {round(G.wide * G.S.ppm)} x {round(G.deep * G.S.ppm * G.squash)} pixels")
        notes += [n for n in G.S.notes if n not in notes]
    if g.make == "TILES" and g.blend:
        out.append(f"16 tiles of {items[0][1].tw} x {items[0][1].th} pixels, from {items[0][0]} to {items[1][0]}")
    context.scene.studio_sprite.info = "\n".join(out + notes)


def average(img):
    m = img[..., 3] > 0
    return (img[m][:, :3].mean(0) / 255).tolist() if m.any() else [.5, .5, .5]


def render(context):
    g, started = context.scene.studio_ground, time.time()
    name, base = sprite.default_name(context), sprite.base_folder(context)
    os.makedirs(base, exist_ok=True)
    files, notes, data = [], [], {"format": "studio_ground", "version": 1, "tool": output.TOOL, "name": name, "make": g.make.lower(), "items": {}}

    def save(rel, img, normal):
        output.png(os.path.join(base, rel + ".png"), img)
        files.append(rel + ".png")
        if not g.save_normal:
            return rel + ".png", None
        output.png(os.path.join(base, rel + "_normal.png"), normal)
        files.append(rel + "_normal.png")
        return rel + ".png", rel + "_normal.png"

    def godot(S):
        return sprite.godot_folder(S, base, name)

    def extra(S):
        notes.extend(n for n in S.notes if n not in notes)
    if g.make == "TILES" and g.blend:
        yield .1, "Rendering the two grounds"
        A, B = pair(context)
        part, bits = blend_shot(A, B, g.wobble)
        img, normal = paint(A.S, part)
        rel = kinds.file_name(f"{A.name}_{B.name}_tiles")
        pic, nor = save(rel, img, normal)
        tiles = [(i % 4, i // 4, int(sum(b) >= 2), {c: v for c, v in zip(output.CORNERS, b)}) for i, b in enumerate(bits)]
        if g.save_scene:
            tones = [average(img[:A.th, :A.tw]), average(img[3 * A.th:, 3 * A.tw:])]
            output.tileset(os.path.join(base, rel + ".tres"), godot(A.S), pic, nor, A.tw, A.th, tiles, list(zip((A.name, B.name), tones)), True, False)
            files.append(rel + ".tres")
        data["items"][rel] = {"picture": pic, "normal": nor, "tile_width": A.tw, "tile_height": A.th, "columns": 4, "rows": 4,
                              "tiles": [{"column": c, "row": r, "corners": n} for c, r, _, n in tiles]}
        extra(A.S)
        extra(B.S)
        sprite.show(context, [(img, "")], rel)
    elif g.make == "TILES":
        cells, S = [], None
        todo = kinds.chosen(context)
        for k, (n, objs) in enumerate(todo):
            yield k / len(todo), f"Rendering {n}"
            G = Ground(context, n, objs)
            S = G.S
            part, _ = tile_shot(G)
            img, normal = paint(S, part)
            for r in range(G.ny):
                for c in range(G.nx):
                    cut = np.s_[r * G.th:(r + 1) * G.th, c * G.tw:(c + 1) * G.tw]
                    cells.append((n, c, r, img[cut], normal[cut]))
            extra(S)
        tw, th = G.tw, G.th
        cols = min(max(8, *(c[1] + 1 for c in cells)), int(S.st.max_size) // tw)
        at, x, y, was = [], 0, 0, None                                  # tiles of one ground stay together, as a block
        for n, objs in todo:
            mine = [c for c in cells if c[0] == n]
            nx, ny = max(c[1] for c in mine) + 1, max(c[2] for c in mine) + 1
            if x + nx > cols:
                x, y, was = 0, y + was, 0
            at += [(x + c[1], y + c[2], c) for c in mine]
            x, was = x + nx, max(was or 0, ny)
        rows = y + was
        sheet, nsheet = (np.zeros((rows * th, cols * tw, 4), np.uint8) for _ in range(2))
        for c, r, cell in at:
            sheet[r * th:(r + 1) * th, c * tw:(c + 1) * tw], nsheet[r * th:(r + 1) * th, c * tw:(c + 1) * tw] = cell[3:]
        if max(sheet.shape[:2]) > int(S.st.max_size):
            raise Problem(f"The tiles fill a picture of {sheet.shape[1]} x {sheet.shape[0]} pixels, larger than the largest picture ({S.st.max_size}). Untick some, or make the grounds smaller")
        rel = kinds.file_name(name, "tiles")
        pic, nor = save(rel, sheet, nsheet)
        if g.save_scene:
            output.tileset(os.path.join(base, rel + ".tres"), godot(S), pic, nor, tw, th, [(c, r, None, {}) for c, r, _ in at], [], False, False)
            files.append(rel + ".tres")
        data["items"][rel] = {"picture": pic, "normal": nor, "tile_width": tw, "tile_height": th, "columns": cols, "rows": rows,
                              "tiles": [{"name": c[0], "column": x, "row": y} for x, y, c in at]}
        extra(S)
        sprite.show(context, [(sheet, "")], rel)
    else:
        todo = kinds.chosen(context)
        for k, (n, objs) in enumerate(todo):
            yield k / len(todo), f"Rendering {n}"
            G = Ground(context, n, objs)
            S, title = G.S, kinds.file_name(n)
            one = {}
            if g.make == "TEXTURE":
                part, (w, h) = texture_shot(G)
                img, normal = paint(S, part)
                pic, nor = save(title, img, normal)
                one = {"repeats_every_meters": [round(w / S.ppm, 4), round(h / S.ppm / G.squash, 4)], "width": w, "height": h}
                if g.save_scene:
                    output.ground_scene(os.path.join(base, title + ".tscn"), godot(S), title, pic, nor, w * 3, h * 3, not S.smooth)
                    files.append(title + ".tscn")
            elif g.make == "DECAL":
                part = decal_shot(G)
                img, normal = paint(S, part)
                pic, nor = save(title, img, normal)
                l, t, w, h = part["box"]
                one = {"offset": [l + w / 2, -(t - h / 2)], "width": w, "height": h}
                if g.save_scene:
                    output.decal_scene(os.path.join(base, title + ".tscn"), godot(S), title, pic, nor, one["offset"], not S.smooth)
                    files.append(title + ".tscn")
            else:
                part, tiles, cols, rows = platform_shot(G)
                img, normal = paint(S, part)
                title += "_tiles"
                pic, nor = save(title, img, normal)
                one = {"tile_width": G.tw, "tile_height": G.th, "columns": cols, "rows": rows}
                if g.save_scene:
                    output.tileset(os.path.join(base, title + ".tres"), godot(S), pic, nor, G.tw, G.th, tiles, [(n, average(img))], False, g.solid)
                    files.append(title + ".tres")
            data["items"][title] = {"picture": pic, "normal": nor, **one}
            extra(S)
            sprite.show(context, [(img, "")], title)
    kinds.join_files(os.path.join(base, f"{name}_ground_data.json"), data, base, files)
    context.scene.studio_sprite.info = "\n".join([f"Finished in {clock(time.time() - started)}", f"Saved in {base}", f"{len(files)} files"] + notes)


def repeat(part, times):
    last = part.get("after")
    return {**part, "after": lambda a: np.tile(last(a) if last else a, (times, times, 1))}


def take(context, S):
    g = context.scene.studio_ground
    if g.make == "TILES" and g.blend:
        A, B = pair(context)
        part, bits = blend_shot(A, B, g.wobble)
        first, tw, th = part["after"], A.tw, A.th
        spots = np.array([[0, 0, 0, 0, 0, 0], [0, 0, 1, 1, 0, 0], [0, 1, 1, 1, 0, 0], [0, 0, 0, 1, 1, 0], [0, 0, 0, 0, 0, 0]])
        lookup = {tuple(b): i for i, b in enumerate(bits)}

        def after(a):
            a = first(a)
            out = []
            for r in range(4):
                line = [lookup[spots[r, c], spots[r, c + 1], spots[r + 1, c + 1], spots[r + 1, c]] for c in range(5)]
                out.append(np.concatenate([a[i // 4 * th:(i // 4 + 1) * th, i % 4 * tw:(i % 4 + 1) * tw] for i in line], 1))
            return np.concatenate(out, 0)
        part.update(after=after, label="A patch painted with the tiles")
        T, label = A.S, f"{A.name} and {B.name}"
    else:
        name, objs = kinds.shown_item(context)
        G = Ground(context, name, objs)
        T, label = G.S, name
        if g.make == "TEXTURE":
            part, size = texture_shot(G)
            part = {**repeat(part, 2), "label": "Repeated 2 x 2"}
            label += f", {size[0]} x {size[1]} pixels"
        elif g.make == "TILES":
            part, size = tile_shot(G)
            part = {**repeat(part, 3 if G.nx * G.ny == 1 else 2), "label": "Tiles next to each other"}
            label += f", {G.nx} x {G.ny} tiles"
        elif g.make == "DECAL":
            part = {**decal_shot(G), "label": name}
        else:
            part, _, cols, rows = platform_shot(G)
            first, draw = part["after"], sample(G.tw, G.th, cols, rows)
            part.update(after=lambda a: draw(first(a)), label="Platforms built with the tiles")
    S.super = T.super
    return dict(parts=[part], notes=T.notes, name=style.safe(label.split(",")[0]), pictures=1, label=label)


def data_files(context):
    return [os.path.join(sprite.base_folder(context), f"{sprite.default_name(context)}_ground_data.json")]


JOBS["GROUND"] = dict(check=check, render=render, take=take, files=data_files, label="Render Ground")
CLASSES = (ST_Ground,)
