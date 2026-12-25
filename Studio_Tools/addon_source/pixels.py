"""Turns captured data (color, light, depth, direction, parts) into pixel art. Plain numpy, no Blender."""
import numpy as np

THRESHOLDS = {1: (), 2: (.4,), 3: (.28, .66), 4: (.16, .46, .8), 5: (.12, .34, .58, .84)}
KIND = np.array([.35, 1., 1.])                                          # how much brightness, and the two parts of hue, count
FALLBACK_DARK = np.array([18., 15., 26.])


def to_srgb(c):
    c = np.clip(c, 0, None)
    return np.where(c <= .0031308, c * 12.92, 1.055 * np.power(np.maximum(c, 1e-9), 1 / 2.4) - .055)


def to_linear(c):
    c = np.asarray(c, float)
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def oklab(rgb255):
    """Perceptual color space, so 'closest' means closest to the eye."""
    c = to_linear(np.asarray(rgb255, float) / 255)
    m = c @ np.array([[.4122214708, .2119034982, .0883024619], [.5363325363, .6806995451, .2817188376],
                      [.0514459929, .1073969566, .6299787005]])
    m = np.cbrt(m)
    return m @ np.array([[.2104542553, 1.9779984951, .0259040371], [.7936177850, -2.4285922050, .7827717662],
                         [-.0040720468, .4505937099, -.8086757660]])


def from_oklab(lab):
    lab = np.asarray(lab, float)
    m = lab @ np.array([[1., 1., 1.], [.3963377774, -.1055613458, -.0894841775],
                        [.2158037573, -.0638541728, -1.2914855480]])
    c = m ** 3 @ np.array([[4.0767416621, -1.2684380046, -.0041960863], [-3.3077115913, 2.6097574011, -.7034186147],
                           [.2309699292, -.3413193965, 1.7076147010]])
    return np.clip(to_srgb(c), 0, 1) * 255


def luma(rgb):
    return np.asarray(rgb, float) @ np.array([.299, .587, .114])


def nearest(rgb, pal):
    """Index of the closest palette color for every pixel. Being the same kind of color counts more than being equally bright,
    so dark skin becomes a dark skin color and not a gray."""
    flat = rgb.reshape(-1, 3)
    u, inv = np.unique(np.clip(np.rint(flat), 0, 255).astype(np.uint8), axis=0, return_inverse=True)
    a, b, best = oklab(u), oklab(pal), np.empty(len(u), int)
    for i in range(0, len(u), 4096):
        best[i:i + 4096] = ((a[i:i + 4096, None] - b) ** 2 @ KIND).argmin(1)
    return best[inv.ravel()].reshape(rgb.shape[:-1])


def suggest_ramp(rgb255, count=4, shift=1.0):
    """Shades from dark to light around one color: cooler shadows, warmer highlights."""
    L, a, b = oklab(np.asarray(rgb255, float))
    chroma, hue = np.hypot(a, b), np.arctan2(b, a)
    lo, hi = max(.16, L * .42), min(.95, L + (1 - L) * .62)
    mid = int(round((count - 1) * .6))                               # the entered color itself stays in the ramp
    out = []
    for i in range(count):
        t = (i - mid) / max(mid, 1e-6) if i < mid else (i - mid) / max(count - 1 - mid, 1e-6)
        l = L + t * (L - lo) if t < 0 else L + t * (hi - L)
        goal = np.radians(290 if t < 0 else 95)                      # blue-purple below, yellow above
        d = (goal - hue + np.pi) % (2 * np.pi) - np.pi
        h = hue + np.clip(d, -1, 1) * abs(t) * .38 * shift
        c = chroma * (1 - .35 * abs(t) ** 1.5)
        out.append(from_oklab([l, c * np.cos(h), c * np.sin(h)]))
    return np.rint(np.array(out))


def resample(colors, count):
    """Spread a ramp of any length over `count` shades, dark to light."""
    k = len(colors)
    if count == 1:
        return np.asarray(colors, float)[[int(round((k - 1) * .6))]]
    return np.asarray(colors, float)[np.rint(np.linspace(0, k - 1, count)).astype(int)]


def neighbours(x, fill=0):
    p = np.pad(x, ((1, 1), (1, 1)) + ((0, 0),) * (x.ndim - 2), constant_values=fill)
    return p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]


# ---------------------------------------------------------------- captured data -> one value per pixel
def _cells(a, s):
    h, w = a.shape[:2]
    return a.reshape(h // s, s, w // s, s, *a.shape[2:]).swapaxes(1, 2).reshape(h // s, w // s, s * s, *a.shape[2:])


def reduce(raw, s, seen=None):
    """seen: a dict shared by neighbouring pieces of one picture, so a part has the same number in all of them.
    raw: alpha, mat, obj (integer ids), light, base, normal, depth, combined, each s times too big.
    Every output pixel belongs to the part covering most of it."""
    a = raw["alpha"] > .5
    u, part = np.unique(raw["obj"].astype(np.uint64) << np.uint64(32) | raw["mat"].astype(np.uint64), return_inverse=True)
    seen = {} if seen is None else seen
    order = [seen.setdefault(int(k), len(seen) + 1) for k in u]
    part = np.where(a, np.array(order)[part.reshape(a.shape)], 0)
    if s == 1:
        n = raw["normal"] / np.maximum(np.linalg.norm(raw["normal"], axis=-1, keepdims=True), 1e-6)
        return dict(a=a, part=part, mat=np.where(a, raw["mat"], 0), light=raw["light"], base=raw["base"], n=n,
                    d=raw["depth"], comb=raw["combined"])
    A, P = _cells(a, s), _cells(part, s)
    cover = A.mean(-1) >= .5
    best, most = np.zeros(cover.shape, int), np.zeros(cover.shape, int)
    for k in order:                                                 # always in the same order, so ties end the same way everywhere
        if (part == k).any():
            c = (P == k).sum(-1)
            m = c > most
            best[m], most[m] = k, c[m]
    best = np.where(cover, best, 0)
    M = (P == best[..., None]) & A
    W = np.maximum(M.sum(-1), 1)

    def mean(x):
        c = _cells(x, s)
        return (c * M).sum(2) / W if x.ndim == 2 else (c * M[..., None]).sum(2) / W[..., None]
    n = mean(raw["normal"])
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6)
    return dict(a=cover, part=best, mat=np.where(cover, np.where(M, _cells(raw["mat"], s), 0).max(-1), 0),
                light=mean(raw["light"]), base=mean(raw["base"]), n=n, d=mean(raw["depth"]), comb=mean(raw["combined"]))


# ---------------------------------------------------------------- shading
def light_level(q, ambient, balance=0.0):
    """0 = full shadow, 1 = fully lit, for the default light. Also returns the light's tint."""
    total = q["light"] + np.asarray(ambient, float)
    lum = total @ np.array([.2126, .7152, .0722])
    tint = np.clip(total / np.maximum(lum, 1e-4)[..., None], 0, 3)
    return (lum - .4) / .7 + balance, tint


BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) + .5) / 16 - .5


def dots(q):
    """The classic 4 x 4 dither pattern, -0.5 to 0.5. "at" keeps it running on across pieces of a map."""
    y, x = np.indices(q["a"].shape)
    y, x = y + q.get("at", (0, 0))[0], x + q.get("at", (0, 0))[1]
    return BAYER[y % 4, x % 4]


def blended(ramp, t):
    """Colors between the ramp's colors. t = 0 is the darkest, len(ramp) - 1 the lightest."""
    lab = oklab(np.asarray(ramp, float))
    t = np.clip(t, 0, len(lab) - 1)
    i = np.minimum(t.astype(int), max(len(lab) - 2, 0))
    j = np.minimum(i + 1, len(lab) - 1)
    return np.rint(from_oklab(lab[i] + (lab[j] - lab[i]) * (t - i)[:, None]))


def shade_index(q, x, bands, dither=0.0, cleanup=True):
    if dither and bands > 1:
        x = x + dots(q) * {2: .5, 3: .38, 4: .31, 5: .24}[bands] * dither
    f = np.digitize(x, THRESHOLDS[bands])
    if cleanup and not dither:
        for _ in range(2):
            key = q["part"] * 8 + f
            near = neighbours(key, -1)
            alone = q["a"] & (sum(k == key for k in near) == 0)
            for k in near:
                f = np.where(alone & (k >= 8) & (k // 8 == q["part"]), k % 8, f)
    return f


def steady(a, b, c, ma, mb, mc):
    """Remove one-frame blinks: a pixel that changes shade for a single frame (b) and changes back."""
    m = (a == c) & (a != b) & (ma == mb) & (mc == mb) & (mb > 0)
    return np.where(m, a, b)


def calm(x, m):
    """The average of every pixel and its neighbours, using only pixels inside the mask."""
    w = m.astype(float)
    v = x * (w[..., None] if x.ndim == 3 else w)
    total, count = v.copy(), w.copy()
    for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        p = np.pad(v, ((1, 1), (1, 1)) + ((0, 0),) * (x.ndim - 2))
        k = np.pad(w, 1)
        h, z = m.shape
        total += p[1 + a:1 + a + h, 1 + b:1 + b + z]
        count += k[1 + a:1 + a + h, 1 + b:1 + b + z]
    return total / np.maximum(count[..., None] if x.ndim == 3 else count, 1)


def inner_lines(q, ppm):
    line = np.zeros_like(q["a"])
    for p, d, a in zip(neighbours(q["part"]), neighbours(q["d"]), neighbours(q["a"])):
        step = q["d"] - d
        line |= q["a"] & a & (((p != q["part"]) & (step > 2.2 / ppm)) | (step > 7.0 / ppm))
    return line


def compose(q, x, tint, f, mats, look, palette, ppm):
    """mats: {id: dict(mode, base, textured, ramp, team, glow)}. Colors are 0-255.
    Returns color (RGBA), normal (RGBA) and team map (RGBA) as uint8."""
    bands, a = look["bands"], q["a"]
    h, w = a.shape
    dark = np.asarray(look["dark"], float)
    rgb, team, count = np.zeros((h, w, 3)), np.zeros((h, w), int), np.zeros((h, w), int)
    pos = np.zeros((h, w))                                             # 0 = darkest shade, 1 = lightest
    edge = np.tile(dark, (h, w, 1))                                    # tinted outline color of every pixel
    edge_pos = np.zeros((h, w))
    line = inner_lines(q, ppm) if look["lines"] else np.zeros_like(a)
    tinted = look["outline"] == "TINTED"
    centers = np.array([.75]) if bands == 1 else None
    if bands > 1:
        t = (0,) + THRESHOLDS[bands] + (1.05,)
        centers = np.array([(t[i] + t[i + 1]) / 2 for i in range(bands)])
    for mid in np.unique(q["mat"][a]) if a.any() else ():
        m = a & (q["mat"] == mid)
        info = mats.get(int(mid))
        if info is None:                                               # smoke, fire: use the rendered color
            c = q["comb"][m] / np.maximum(q["soft"][m], .02)[:, None] if "soft" in q else q["comb"][m]
            c = np.clip(to_srgb(c), 0, 1) * 255
            if len(palette) and look["recolor"] != "ORIGINAL":
                pal = np.asarray(look["one_ramp"] if look["recolor"] == "ONE_RAMP" else palette, float)
                c = pal[nearest(c, pal)]
            rgb[m] = c
            continue
        lx = np.full(m.sum(), 1.0) if info["glow"] else x[m]
        base = to_srgb(q["base"][m]) * 255 if info["textured"] else np.tile(np.asarray(info["base"], float), (m.sum(), 1))
        ramp = info["ramp"]
        if ramp is not None and len(ramp):
            k = len(ramp)
            if bands:
                n = bands
                i = np.full(m.sum(), n - 1) if info["glow"] else f[m].copy()
                tab = resample(ramp, n)
            else:
                n, tab = k, np.asarray(ramp, float)
                ly = lx + dots(q)[m] / k * look["dither_amount"] if look["dither"] and not look["blend"] and not info["glow"] else lx
                i = np.clip(np.floor(ly * k).astype(int), 0, k - 1)
            top = np.where(i >= n / 2, min(1, n - 1), 0) if n > 1 else np.zeros_like(i)
            if n == 1:                                                 # flat: outline still needs a darker shade
                full, spot = np.asarray(ramp, float), round(255 * float(np.clip(.6 + info["shift"] / .75, 0, 1))) / 255
                tab = full[[int(np.rint((k - 1) * spot))]]
                edge[m] = full[0]
            else:
                edge[m], edge_pos[m] = tab[top], top / max(n - 1, 1)
            ln = line[m]
            if tinted and n > 1:
                i = np.where(ln, np.maximum(i - 1, 0), i)
            if look["blend"] and n > 1:
                t = np.clip(lx * n - .5, 0, n - 1)
                t = np.where(ln & tinted, np.maximum(t - 1, 0), t)
                rgb[m], pos[m] = blended(tab, t), t / (n - 1)
            else:
                rgb[m] = tab[i]
                pos[m] = i / (n - 1) if n > 1 else spot
            if ln.any() and (not tinted or n == 1):
                c = rgb[m]
                c[ln] = np.asarray(ramp, float)[0] if tinted else dark
                rgb[m] = c
                p = pos[m]
                p[ln] = 0
                pos[m] = p
            if info["team"]:
                t = np.full(m.sum(), info["team"])
                if not tinted:
                    t[ln] = 0
                team[m], count[m] = t, n
        else:
            lv = centers[f[m]] if bands and not info["glow"] else lx
            gain = np.clip(.28 + .82 * lv, .08, 1.15)[:, None] * (1 if info["glow"] else tint[m])
            c = np.clip(base * gain, 0, 255)
            if info["mode"] == "ONE_RAMP" and len(look["one_ramp"]):
                r = np.asarray(look["one_ramp"], float)
                c = r[np.clip((luma(c) / 255 * 1.25 * len(r)).astype(int), 0, len(r) - 1)]
            elif info["mode"] == "CLOSEST" and len(palette):
                c = np.asarray(palette, float)[nearest(c, palette)]
            ln = line[m]
            c[ln] = c[ln] * .55 if tinted else dark
            e = np.clip(base * .3, 0, 255)
            if info["mode"] == "CLOSEST" and len(palette):
                pal = np.asarray(palette, float)
                e, c = pal[nearest(e, pal)], pal[nearest(c, pal)]
            elif info["mode"] == "ONE_RAMP" and len(look["one_ramp"]):
                r = np.asarray(look["one_ramp"], float)
                e = np.tile(r[0], (len(c), 1))
                c[ln] = r[0]
            rgb[m], edge[m] = c, e
    normal, solid = q["n"].copy(), a.copy()
    if look["outline"] != "NONE" and look["outer"]:
        for _ in range(look["thickness"]):
            new = np.zeros_like(solid)
            src = [neighbours(v) for v in (edge, normal, team, edge_pos, count)]
            for i, s in enumerate(neighbours(solid)):
                m = ~solid & ~new & s
                edge[m], normal[m] = src[0][i][m], src[1][i][m]
                edge_pos[m] = src[3][i][m]
                if tinted:
                    team[m], count[m] = src[2][i][m], src[4][i][m]
                new |= m
            rgb[new] = edge[new] if tinted else dark
            pos[new] = edge_pos[new]
            solid |= new
    al = solid * 255.
    if "soft" in q:                                                    # thin smoke is see-through, in four clean steps
        m = a & np.isin(q["mat"], [i for i in np.unique(q["mat"]) if int(i) not in mats])
        al[m] = np.ceil(np.clip(q["soft"][m], .01, 1) * 4) / 4 * 255
    nm = np.where(solid[..., None], normal * .5 + .5, [.5, .5, 1]) * 255
    cm = np.dstack([team + 16 * bool(look["blend"]) * (team > 0), pos * 255 * (team > 0), count * (team > 0), al])
    return tuple(np.rint(np.clip(np.dstack(v), 0, 255)).astype(np.uint8) for v in ((rgb, al), (nm, al), (cm,)))


def soft_team(raw, mats, s):
    """Smooth look: tint team parts at full detail first, so soft edges mix correctly. Returns values per final pixel."""
    comb, alpha = raw["combined"].astype(float).copy(), np.clip(raw["alpha"], 0, 1)
    got, w = {}, np.array([.2126, .7152, .0722])                      # team color number -> (brightness, coverage)
    for mid, info in mats.items():
        m = (raw["mat"] == mid) & (alpha > 0)
        if not info["team"] or info["ramp"] is None or not len(info["ramp"]) or not m.any():
            continue
        base = raw["base"][m] if info["textured"] else np.tile(to_linear(np.asarray(info["base"]) / 255), (m.sum(), 1))
        shade = comb[m] @ w / np.maximum(base @ w, .02) / np.maximum(alpha[m], 1e-3)
        comb[m] = to_linear(resample(info["ramp"], 1)[0] / 255) * (shade * alpha[m])[:, None]
        light, part = got.setdefault(info["team"], (np.zeros(alpha.shape), np.zeros(alpha.shape)))
        light[m], part[m] = shade, alpha[m]
    al = _cells(alpha, s).mean(-1)
    team, most, lit = np.zeros(al.shape, int), np.zeros(al.shape), np.zeros(al.shape)
    for slot, (light, part) in sorted(got.items()):                    # a pixel can only belong to one team color: the one covering most of it
        p = _cells(part, s).mean(-1)
        k = p > most
        team[k], most[k] = slot, p[k]
        lit[k] = (_cells(light * part, s).mean(-1) / np.maximum(p, 1e-6))[k]
    return dict(alpha=al, comb=_cells(comb, s).mean(2) / np.maximum(al, 1e-4)[..., None], team=team, shade=lit, part=most / np.maximum(al, 1e-4))


def compose_smooth(q, look, palette, ppm):
    """Ordinary soft rendering, with optional team tint, palette and outline."""
    alpha, team = q["alpha"], q["team"]
    pos, part = np.clip(to_srgb(q["shade"] * .5), 0, 1), np.clip(q["part"], 0, 1)
    rgb = np.clip(to_srgb(q["comb"]), 0, 1) * 255
    if look["recolor"] == "CLOSEST" and len(palette):
        rgb = np.asarray(palette, float)[nearest(rgb, palette)]
    dark = np.asarray(look["dark"], float)
    if look["lines"]:
        ln = inner_lines(q, ppm)
        rgb[ln] = rgb[ln] * .5 if look["outline"] == "TINTED" else dark
    al, normal = alpha.copy(), q["n"].copy()
    if look["outline"] != "NONE" and look["outer"]:
        solid = alpha > .5
        col = np.where(solid[..., None], rgb * .35 if look["outline"] == "TINTED" else dark, 0)
        for _ in range(look["thickness"]):
            new = np.zeros_like(solid)
            cn, nn = neighbours(col), neighbours(normal)
            for i, s in enumerate(neighbours(solid)):
                m = ~solid & ~new & s
                col[m], normal[m] = cn[i][m], nn[i][m]
                new |= m
            b = al[new][:, None]
            rgb[new] = rgb[new] * b + col[new] * (1 - b)
            al[new] = 1
            solid |= new
    al = np.clip(al, 0, 1) * 255
    nm = np.where(al[..., None] > 0, normal * .5 + .5, [.5, .5, 1]) * 255
    cm = np.dstack([team + 32 * (team > 0), pos * 255 * (team > 0), part * 255, al])
    return tuple(np.rint(np.clip(np.dstack(v), 0, 255)).astype(np.uint8) for v in ((rgb, al), (nm, al), (cm,)))


def recolor(img, tmap, ramps, first):
    """Put another team's colors into a finished picture, using its team map. Godot's shader follows exactly the same rule.
    Red: team color number, + 16 for blended shades, + 32 for the Smooth look. Green: shade, 0 dark to 255 light.
    Blue: how many shades the picture was made with, or for Smooth how much of the pixel is team color.
    ramps, first: {number: colors} of the new team, and of the team the picture was made with. Without new colors a part stays as it is."""
    out, flag = img.copy(), tmap[..., 0].astype(int)
    slot, g = flag & 15, tmap[..., 1] / 255
    for number, new in ramps.items():
        here, old = slot == number, first.get(number)
        if not here.any() or not new or old and [tuple(c) for c in new] == [tuple(c) for c in old]:
            continue
        new, last = np.asarray(new, float), len(new) - 1
        m = here & (flag & 32 > 0)
        if m.any() and old:                                            # take the first team's color out, put the new one in
            much = (to_linear(g[m]) * 2 * tmap[..., 2][m] / 255)[:, None]
            c = np.maximum(to_linear(out[..., :3][m] / 255) - to_linear(resample(old, 1)[0] / 255) * much, 0)
            out[..., :3][m] = np.rint(np.clip(to_srgb(c + to_linear(resample(new, 1)[0] / 255) * much), 0, 1) * 255)
        m = here & (flag & 16 > 0)
        if m.any():
            out[..., :3][m] = np.rint(blended(new, g[m] * last))
        for n in np.unique(tmap[..., 2][here & (flag & 48 == 0)]):
            m = here & (tmap[..., 2] == n) & (flag & 48 == 0)
            i = np.rint(np.rint(g[m] * (int(n) - 1)) * last / (int(n) - 1)) if n > 1 else np.rint(g[m] * last)
            out[..., :3][m] = new[i.astype(int)]
    return out


def background(img, kind):
    if kind == "TRANSPARENT":
        return img
    c, a = img[..., :3].astype(float), img[..., 3:].astype(float) / 255
    c = c * a
    if kind == "BLACK":
        return np.rint(np.dstack([c, np.full(c.shape[:2], 255.)])).astype(np.uint8)
    v = c.max(-1, keepdims=True)                                        # brightness becomes opacity
    return np.rint(np.dstack([np.clip(c / np.maximum(v, 1) * 255, 0, 255), v])).astype(np.uint8)


# ---------------------------------------------------------------- palette helpers
def reduce_colors(rgb, count, rounds=14):
    """The best `count` colors for an image (k-means, always the same answer)."""
    u, n = np.unique(rgb.reshape(-1, 3), axis=0, return_counts=True)
    if len(u) <= count:
        return u.astype(float)
    if len(u) > 20000:
        pick = np.linspace(0, len(u) - 1, 20000).astype(int)
        u, n = u[pick], n[pick]
    lab, wt = oklab(u), n.astype(float) ** .5
    cent = [lab[(wt).argmax()]]
    dist = ((lab - cent[0]) ** 2).sum(1)
    for _ in range(count - 1):
        cent.append(lab[(dist * wt).argmax()])
        dist = np.minimum(dist, ((lab - cent[-1]) ** 2).sum(1))
    cent = np.array(cent)
    for _ in range(rounds):
        own = ((lab[:, None] - cent) ** 2).sum(-1).argmin(1)
        for k in range(count):
            m = own == k
            if m.any():
                cent[k] = np.average(lab[m], axis=0, weights=wt[m])
    return np.unique(np.rint(from_oklab(cent)), axis=0)


def ball(ramp, size=64, bands=0):
    """A shaded ball that shows how a ramp behaves. Returns RGBA 0-255."""
    y, x = (np.mgrid[0:size, 0:size] + .5 - size / 2) / (size / 2)
    inside = x * x + y * y <= 1
    z = np.sqrt(np.clip(1 - x * x - y * y, 0, 1))
    l = np.array([-.55, -.6, .58])
    l /= np.linalg.norm(l)
    lit = np.clip(x * l[0] + y * l[1] + z * l[2], 0, 1)
    ramp = np.asarray(ramp, float)
    if bands:
        c = resample(ramp, bands)[np.digitize(lit, THRESHOLDS[bands])]
    else:
        c = ramp[np.clip((lit * len(ramp)).astype(int), 0, len(ramp) - 1)]
    return np.dstack([c, inside * 255.]).astype(np.uint8)


def section_for(rgb255):
    """A first guess at the section a color belongs to."""
    L, a, b = oklab(np.asarray(rgb255, float))
    c, h = np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360
    if c < .035 or L < .16:
        return "Grays"
    if 35 <= h < 85 and .03 < c < .11 and L > .62:
        return "Skin"
    if 30 <= h < 100 and L < .62 and c < .125:
        return "Browns"
    for top, name in ((12, "Pinks"), (42, "Reds"), (78, "Oranges"), (115, "Yellows"), (170, "Greens"), (275, "Blues"),
                      (325, "Purples"), (361, "Pinks")):
        if h < top:
            return name if not (name == "Reds" and L > .75) else "Pinks"
