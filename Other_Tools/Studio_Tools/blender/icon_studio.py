"""
ICON STUDIO 1.0 - render Blender models as face-on UI icons for a 2D game.
Companion to Sprite Studio and Terrain Studio. It has its own "Icons" tab, its own Blender
scene ("Icon Studio") and its own settings, and reads the same art_style.json, so icons
share the game's light, pixel-art look and palette.

HOW TO USE
  1. Open this file in Blender's Text Editor and press Run Script.
     Press N in the 3D View and open the "Icons" tab. Save your studio .blend.
  2. Click "Set Up / Go To Icon Studio".
  3. Load the shared Art Style File (art_style.json).
  4. Pick a model .blend and click "Import Model". Your character, prop and building
     files work as they are.
  5. Choose the icon size, angle and outline, tick animations, check the preview, Render.

MODEL RULES
  * Same as the other studios: 1 unit = 1 meter, the front faces -Y (numpad-1 view).
  * One icon per collection ("Sword", "Shield", "Potion"), or the whole file if there
    are no collections.

LIGHT
  "Match Game View" keeps the sun in the same place relative to the viewer as in the game:
  the icon camera looks straight at the front instead of down at the game's tilt, so the sun
  is turned by the same amount. Icons then look lit like the object does on screen.

OUTPUT (in the folder you choose)
  <name>/<item>.png                 still icon (Static Pose)
  <name>/<item>_<animation>.png     animation strip, frames left to right
  <name>/<item>_icon_data.json      size, frames, fps, scale, art style for Godot
"""
import bpy, os, re, json, math, shutil, tempfile
import numpy as np
from mathutils import Vector, Euler, Matrix

VERSION = "1.0"
SCENE_NAME = "Icon Studio"
GEO_TYPES = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
STYLE_KEYS = ("pixels_per_meter", "camera_tilt_degrees", "floor_shape", "sun_strength",
              "sun_elevation_degrees", "sun_direction_degrees", "ambient_strength")
ART_LEVELS = [
    ("16", "16 px per meter", "A 1 m cube is 16 px wide in the game"),
    ("32", "32 px per meter", "A 1 m cube is 32 px wide in the game"),
    ("64", "64 px per meter", "A 1 m cube is 64 px wide in the game"),
    ("128", "128 px per meter", "A 1 m cube is 128 px wide in the game"),
    ("256", "256 px per meter", "A 1 m cube is 256 px wide in the game"),
    ("512", "512 px per meter", "A 1 m cube is 512 px wide in the game"),
    ("CUSTOM", "Custom...", "Type your own pixels per meter"),
]
FLOOR_SHAPES = [
    ("SQUARE", "Square (top-down game)", "The game's floor shape (stored in the art style)"),
    ("TRUE", "True Camera View", "The game's floor shape (stored in the art style)"),
]
SIZE_MODES = [
    ("FIT", "Fit to Icon Size",
     "Every icon fills the same square (e.g. 64 x 64). A sword and a castle both fill their icon"),
    ("SCALE", "True Game Scale",
     "Pixels per meter as in the game (times Size Multiplier), so icon sizes compare. "
     "The icon size follows the object"),
]
ALIGNS = [
    ("CENTER", "Centre", "The object sits in the middle of the icon"),
    ("BOTTOM", "Bottom", "The object stands on the bottom edge (nice for characters in a row)"),
]
LIGHT_MODES = [
    ("VIEW", "Match Game View",
     "The sun keeps the same direction relative to the viewer as in the game, so icons look "
     "lit like the object does on screen"),
    ("WORLD", "World Sun", "The sun stays where it is in the world, as the other studios place it"),
]
OUTLINES = [
    ("NONE", "None", "No outline"),
    ("ROUND", "Outline (rounded)", "Outline touching the object's sides only: softer corners"),
    ("SQUARE", "Outline (square)", "Outline touching sides and corners: bolder, blockier"),
]
SUPERSAMPLES = [
    ("1", "Off", "One sample point per pixel"),
    ("2", "2x", "Renders at 2x size and averages down. Cleaner pixels"),
    ("4", "4x", "Renders at 4x size and averages down. Cleanest pixels, slower"),
]
COLOR_MODES = [
    ("OFF", "Full Colour", "Keep every colour as rendered"),
    ("AUTO", "Limit Colours", "Reduce each icon to the best few colours"),
    ("STYLE", "Use Art Style Palette", "Snap every colour to the shared palette in the art style file"),
]
ENGINES = [
    ("CYCLES", "Cycles", "Accurate light and shadows"),
    ("EEVEE", "EEVEE", "Faster"),
]

def _path_options():
    try:
        bpy.props.StringProperty(options={"PATH_SUPPORTS_BLEND_RELATIVE"})
        return {"PATH_SUPPORTS_BLEND_RELATIVE"}
    except (TypeError, ValueError):
        return set()
PATH_OPTS = _path_options()

def safe(name):
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", name).strip("_") or "icon"

def get_ppm(p):
    return float(p.custom_ppm if p.art_res == "CUSTOM" else p.art_res)

def style_dict(p):
    return {"format": "art_style", "version": 1,
            "pixels_per_meter": get_ppm(p),
            "camera_tilt_degrees": round(p.tilt, 4),
            "floor_shape": p.floor_shape,
            "sun_strength": round(p.sun_strength, 4),
            "sun_elevation_degrees": round(p.sun_elevation, 4),
            "sun_direction_degrees": round(p.sun_direction, 4),
            "ambient_strength": round(p.ambient, 4),
            "palette": palette_list(p)}

def palette_list(p):
    return [c for c in p.palette_hex.split(",") if c]

def palette_array(p):
    cols = palette_list(p)
    if not cols:
        return None
    return np.array([[int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4)] for c in cols])

def write_style(p, path):
    """Save the art style, keeping anything else already in the file."""
    d = {}
    if os.path.isfile(path):
        try:
            d = read_style(path)
        except Exception:
            d = {}
    d.update(style_dict(p))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as fh:
        json.dump(d, fh, indent=2)

def read_style(path):
    with open(path) as fh:
        d = json.load(fh)
    if not isinstance(d, dict) or "pixels_per_meter" not in d:
        raise RuntimeError("That file is not an art style file")
    return d

def apply_style(p, d):
    ppm = float(d["pixels_per_meter"])
    key = str(int(ppm)) if ppm.is_integer() else ""
    if key in {k for k, _, _ in ART_LEVELS}:
        p.art_res = key
    else:
        p.art_res, p.custom_ppm = "CUSTOM", ppm
    p.tilt = float(d.get("camera_tilt_degrees", p.tilt))
    if d.get("floor_shape") in {"SQUARE", "TRUE"}:
        p.floor_shape = d["floor_shape"]
    p.sun_strength = float(d.get("sun_strength", p.sun_strength))
    p.sun_elevation = float(d.get("sun_elevation_degrees", p.sun_elevation))
    p.sun_direction = float(d.get("sun_direction_degrees", p.sun_direction))
    p.ambient = float(d.get("ambient_strength", p.ambient))
    if isinstance(d.get("palette"), list):
        p.palette_hex = ",".join(str(c).lstrip("#").lower() for c in d["palette"])

def style_warning(p):
    if not p.style_file:
        return "Note: no Art Style File chosen. Characters may not match"
    path = bpy.path.abspath(p.style_file)
    if not os.path.isfile(path):
        return "Note: Art Style File not saved yet. Click Save"
    try:
        d = read_style(path)
    except Exception:
        return "! Can't read the Art Style File"
    mine, diffs = style_dict(p), []
    for k in STYLE_KEYS:
        if k not in d:
            continue
        if k == "floor_shape":
            if d[k] != mine[k]:
                diffs.append(k)
        elif abs(float(d[k]) - float(mine[k])) > 1e-3:
            diffs.append(k)
    if diffs:
        return "! Art style differs from the file (" + ", ".join(diffs) + "). Load or Save"
    return None


# ---------------------------------------------------------------- pixel tools (pure numpy)
# Images are float arrays (h, w, C) with values 0..1, top row first.

def _gauss_kernel_fft(h, w, sigma):
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    return np.exp(-2 * (math.pi * sigma) ** 2 * (fx * fx + fy * fy))

def blur(a, sigma, wrap):
    """Gaussian blur of a 2D array. wrap=True treats the image as repeating."""
    if sigma <= 0.5:
        return a.copy()
    if wrap:
        h, w = a.shape
        return np.real(np.fft.ifft2(np.fft.fft2(a) * _gauss_kernel_fft(h, w, sigma)))
    pad = int(min(3 * sigma, max(a.shape) - 1))
    b = np.pad(a, pad, mode="reflect")
    h, w = b.shape
    out = np.real(np.fft.ifft2(np.fft.fft2(b) * _gauss_kernel_fft(h, w, sigma)))
    return out[pad:pad + a.shape[0], pad:pad + a.shape[1]]

def luminance(img):
    return img[..., 0] * 0.299 + img[..., 1] * 0.587 + img[..., 2] * 0.114

def even_out(img, sigma, wrap=False, strength=1.0):
    """Remove large, slow brightness changes (a darker corner, a light patch) and keep the detail."""
    L = luminance(img)
    big = blur(L, sigma, wrap)
    gain = (L.mean() / np.maximum(big, 1e-3)) ** strength
    out = img.copy()
    out[..., :3] = np.clip(img[..., :3] * gain[..., None], 0, 1)
    return out

def _min_path(cost, cyclic_start=None):
    """Cheapest top-to-bottom path through cost (rows x cols), moving at most 1 column per row.
    Returns one column index per row. cyclic_start forces the path to start and end there."""
    h, k = cost.shape
    big = 1e18
    M = np.empty((h, k))
    back = np.zeros((h, k), dtype=np.int8)
    M[0] = cost[0]
    if cyclic_start is not None:
        M[0] = big
        M[0, cyclic_start] = cost[0, cyclic_start]
    for y in range(1, h):
        prev = M[y - 1]
        left = np.concatenate(([big], prev[:-1]))
        right = np.concatenate((prev[1:], [big]))
        stack = np.stack((left, prev, right))
        choice = stack.argmin(0)
        M[y] = cost[y] + stack[choice, np.arange(k)]
        back[y] = choice - 1
    end = cyclic_start if cyclic_start is not None else int(M[-1].argmin())
    path = np.empty(h, dtype=int)
    path[-1] = end
    for y in range(h - 1, 0, -1):
        path[y - 1] = path[y] + back[y, path[y]]
    return path, M[-1, end]

def _band_mask(cost_left, cost_right, x0_left, x0_right, width, cyclic):
    """Mask (rows x width) that is True between the cheapest left and right cuts."""
    h = cost_left.shape[0]
    if cyclic:
        best = None
        k = cost_left.shape[1]
        for s in np.unique(np.linspace(0, k - 1, 12).astype(int)):
            pl, c = _min_path(cost_left, s)
            if best is None or c < best[1]:
                best = (pl, c)
        pl = best[0]
        best = None
        k = cost_right.shape[1]
        for s in np.unique(np.linspace(0, k - 1, 12).astype(int)):
            pr, c = _min_path(cost_right, s)
            if best is None or c < best[1]:
                best = (pr, c)
        pr = best[0]
    else:
        pl, _ = _min_path(cost_left)
        pr, _ = _min_path(cost_right)
    xs = np.arange(width)[None, :]
    return (xs > (pl + x0_left)[:, None]) & (xs <= (pr + x0_right)[:, None])

def _stitch_columns(images, band, cyclic):
    """Make every image wrap left-right. The seam that wrapping creates is hidden by pasting the
    original middle over it, cut along the line where both look most alike (same cut for all)."""
    guide = images[0]
    h, w = guide.shape[:2]
    c = w // 2
    b = max(2, int(w * band))
    rolled = [np.roll(im, c, axis=1) for im in images]
    diff = ((rolled[0][..., :3] - guide[..., :3]) ** 2).sum(-1)
    diff += 1e-6 * np.random.default_rng(1).random(diff.shape)
    left = diff[:, c - b:c - 1]
    right = diff[:, c + 1:c + b]
    inside = _band_mask(left, right, c - b, c + 1, w, cyclic)
    out = []
    for im, ro in zip(images, rolled):
        r = ro.copy()
        r[inside] = im[inside]
        out.append(r)
    return out

def make_seamless(images, band=0.2):
    """Return copies of the images that repeat with no visible edge, left-right and top-bottom.
    All images get exactly the same cut, so colour, normal and roughness maps stay matched."""
    step1 = _stitch_columns(images, band, cyclic=False)
    t = [np.swapaxes(im, 0, 1) for im in step1]
    step2 = _stitch_columns(t, band, cyclic=True)
    return [np.ascontiguousarray(np.swapaxes(im, 0, 1)) for im in step2]

def downsample(img, f):
    """Average f x f pixel blocks (alpha-correct)."""
    if f <= 1:
        return img
    h, w = img.shape[0] // f, img.shape[1] // f
    a = img[:h * f, :w * f].reshape(h, f, w, f, 4)
    alpha = a[..., 3].mean((1, 3))
    rgb = (a[..., :3] * a[..., 3:4]).sum((1, 3)) / np.maximum(a[..., 3].sum((1, 3)), 1e-6)[..., None]
    out = np.empty((h, w, 4), dtype=np.float32)
    out[..., :3] = rgb
    out[..., 3] = alpha
    return out

def kmeans_palette(px, k, iters=16, seed=3):
    """k representative colours of the pixels px (N x 3)."""
    rng = np.random.default_rng(seed)
    if len(px) > 60000:
        px = px[rng.choice(len(px), 60000, replace=False)]
    uniq = np.unique(np.round(px * 255).astype(np.int32), axis=0)
    if len(uniq) <= k:
        return uniq / 255.0
    cent = [px[rng.integers(len(px))]]
    d = ((px - cent[0]) ** 2).sum(1)
    for _ in range(1, k):
        cent.append(px[rng.choice(len(px), p=d / d.sum())] if d.sum() > 0 else px[rng.integers(len(px))])
        d = np.minimum(d, ((px - cent[-1]) ** 2).sum(1))
    cent = np.array(cent)
    for _ in range(iters):
        lab = nearest(px, cent)
        for j in range(k):
            sel = px[lab == j]
            if len(sel):
                cent[j] = sel.mean(0)
    return np.round(cent * 255) / 255.0

def nearest(px, pal):
    """Index of the nearest palette colour for every pixel (weighted for how eyes see colour)."""
    wgt = np.array([0.30, 0.59, 0.11]) ** 0.5
    a, b = px * wgt, pal * wgt
    out = np.empty(len(px), dtype=np.int32)
    for i in range(0, len(px), 200000):
        chunk = a[i:i + 200000]
        d = (chunk ** 2).sum(1)[:, None] - 2 * chunk @ b.T + (b ** 2).sum(1)[None, :]
        out[i:i + 200000] = d.argmin(1)
    return out

def clean_strays(idx, solid, wrap):
    """Replace single pixels that match none of their 4 neighbours with the neighbours' colour."""
    def nb(a, dy, dx):
        if wrap:
            return np.roll(np.roll(a, dy, 0), dx, 1)
        p = np.pad(a, 1, mode="edge")
        return p[1 + dy:1 + dy + a.shape[0], 1 + dx:1 + dx + a.shape[1]]
    ns = [nb(idx, dy, dx) for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    alone = np.all([n != idx for n in ns], axis=0) & solid
    # most common neighbour colour
    best = ns[0].copy()
    best_count = np.zeros(idx.shape, dtype=np.int8)
    for cand in ns:
        cnt = sum((n == cand).astype(np.int8) for n in ns)
        better = cnt > best_count
        best[better] = cand[better]
        best_count[better] = cnt[better]
    out = idx.copy()
    fix = alone & (best_count >= 2)
    out[fix] = best[fix]
    return out

def apply_palette(images, pal, clean, wraps):
    """Snap every visible pixel to the palette; optionally remove stray single pixels."""
    out = []
    for im, wrap in zip(images, wraps):
        solid = im[..., 3] > 0.5
        flat = im[..., :3].reshape(-1, 3)
        idx = nearest(flat, pal).reshape(im.shape[:2])
        if clean:
            idx = clean_strays(idx, solid, wrap)
        r = im.copy()
        r[..., :3] = np.where(solid[..., None], pal[idx], im[..., :3])
        out.append(r)
    return out

def outline(img, thickness, square, colour):
    """Add an outline of the given thickness (pixels) around the visible part."""
    solid = img[..., 3] > 0.5
    grown = solid.copy()
    for _ in range(thickness):
        g = grown.copy()
        g[1:] |= grown[:-1]
        g[:-1] |= grown[1:]
        g[:, 1:] |= grown[:, :-1]
        g[:, :-1] |= grown[:, 1:]
        if square:
            g[1:, 1:] |= grown[:-1, :-1]
            g[1:, :-1] |= grown[:-1, 1:]
            g[:-1, 1:] |= grown[1:, :-1]
            g[:-1, :-1] |= grown[1:, 1:]
        grown = g
    ring = grown & ~solid
    out = img.copy()
    out[ring, :3] = colour
    out[ring, 3] = 1.0
    return out

def sharpen_alpha(img):
    img = img.copy()
    img[..., 3] = (img[..., 3] >= 0.5).astype(np.float32)
    return img

def _slot_ident(ob):
    ad = ob.animation_data
    slot = getattr(ad, "action_slot", None) if ad else None
    return slot.identifier if slot else None

def set_action(ob, act, ident=None):
    ad = ob.animation_data or ob.animation_data_create()
    ad.action = act
    if act is None or not hasattr(ad, "action_slot"):
        return
    try:
        suitable = list(ad.action_suitable_slots)
    except AttributeError:
        suitable = list(act.slots)
    if not suitable:
        return
    if ident:
        for s in suitable:
            if s.identifier == ident:
                ad.action_slot = s
                return
    cur = ad.action_slot
    if cur and cur.identifier in {s.identifier for s in suitable}:
        return
    ad.action_slot = next((s for s in suitable if s.identifier == "OB" + ob.name), suitable[0])

class ActionSwap:
    """Switches which action plays, and puts everything back afterwards."""
    def __init__(self, objs):
        self.objs = objs
        self.snap = {o: (o.animation_data.action, _slot_ident(o))
                     for o in objs if o.animation_data}

    def restore(self):
        for o, (act, ident) in self.snap.items():
            try:
                set_action(o, act, ident)
            except Exception:
                pass

    def apply(self, act):
        self.restore()
        if act is None:
            return True
        owners = [o for o, (a, _) in self.snap.items() if a is act]
        if not owners:
            owners = [o for o in self.objs if o.type == "ARMATURE"]
        if not owners:
            owners = [o for o, (a, _) in self.snap.items() if a][:1]
        if not owners:
            owners = [o for o in self.objs if o.type in GEO_TYPES and not o.hide_render][:1]
        ok = False
        for o in owners:
            try:
                set_action(o, act)
                ok = True
            except Exception:
                pass
        return ok


# ---------------------------------------------------------------- scene helpers
def studio_ready(scene):
    if scene.name != SCENE_NAME or not scene.camera or scene.camera.name != "IconCam":
        raise RuntimeError("Click 'Set Up / Go To Icon Studio' first")

def apply_light(scene):
    """Sun as in the game. With Match Game View it is turned with the camera."""
    p = scene.icon
    sun = scene.objects.get("IconSun")
    if sun:
        game = Euler((math.radians(90 - p.sun_elevation), 0, math.radians(p.sun_direction)))
        m = game.to_matrix()
        if p.light_mode == "VIEW":
            # game camera pitch = 90 - game tilt, icon camera pitch = 90 - icon tilt
            m = Matrix.Rotation(math.radians(p.tilt - p.icon_tilt), 3, "X") @ m
        sun.rotation_euler = m.to_euler()
        sun.data.energy = p.sun_strength
    w = scene.world
    if w and w.node_tree:
        bg = w.node_tree.nodes.get("Background")
        if bg:
            bg.inputs["Strength"].default_value = p.ambient

def cam_axes(p):
    t = math.radians(p.icon_tilt)
    right = Vector((1, 0, 0))
    up = Vector((0, math.sin(t), math.cos(t)))
    back = Vector((0, -math.cos(t), math.sin(t)))     # from the subject toward the camera
    return right, up, back

def apply_camera(scene, w, h, scale, cx, cy):
    """w x h pixels, scale = pixels per meter; (cx, cy) = centre of the view in meters
    along the camera's right and up directions."""
    p = scene.icon
    cam = scene.camera
    right, up, back = cam_axes(p)
    cam.location = right * cx + up * cy + back * 200
    cam.rotation_euler = (math.radians(90 - p.icon_tilt), 0, 0)
    d = cam.data
    d.type = "ORTHO"
    d.sensor_fit = "HORIZONTAL"
    d.ortho_scale = w / scale
    d.shift_x = d.shift_y = 0
    d.clip_start, d.clip_end = 0.1, 1000
    ss = int(p.supersample)
    r = scene.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = int(w) * ss, int(h) * ss, 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1.0

def apply_engine(scene):
    p = scene.icon
    r = scene.render
    if p.engine == "CYCLES":
        r.engine = "CYCLES"
        scene.cycles.samples = p.samples
        scene.cycles.use_denoising = False
        scene.cycles.filter_width = 0.01 if p.sharp_edges else 1.5
    else:
        for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                r.engine = engine
                break
            except TypeError:
                pass
    r.filter_size = 0.0 if p.sharp_edges else 1.5
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "8"
    scene.view_settings.view_transform = "Standard"

def setup_studio(context):
    sc = bpy.data.scenes.get(SCENE_NAME) or bpy.data.scenes.new(SCENE_NAME)
    if context.window:
        context.window.scene = sc
    rig = bpy.data.collections.get("IS_Studio") or bpy.data.collections.new("IS_Studio")
    if rig.name not in sc.collection.children:
        sc.collection.children.link(rig)
    cam = bpy.data.objects.get("IconCam") or bpy.data.objects.new("IconCam", bpy.data.cameras.new("IconCam"))
    if cam.name not in rig.objects:
        rig.objects.link(cam)
    sc.camera = cam
    sun = bpy.data.objects.get("IconSun") or bpy.data.objects.new(
        "IconSun", bpy.data.lights.new("IconSun", "SUN"))
    if sun.name not in rig.objects:
        rig.objects.link(sun)
    world = bpy.data.worlds.get("IS_World") or bpy.data.worlds.new("IS_World")
    sc.world = world
    if world.node_tree is None:
        world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (1, 1, 1, 1)
    apply_engine(sc)
    apply_light(sc)
    apply_camera(sc, 64, 64, 32, 0, 0)
    return sc

def render_array(scene, path):
    r = scene.render
    r.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)
    return downsample(buf.reshape(h, w, 4)[::-1].copy(), int(scene.icon.supersample))

def save_png(arr, path):
    h, w = arr.shape[:2]
    img = bpy.data.images.new("is_out", w, h, alpha=True)
    img.pixels.foreach_set(np.ascontiguousarray(arr[::-1]).astype(np.float32).ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)

def world_points(objs):
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    chunks = []
    for ob in objs:
        if ob.hide_render or ob.type not in GEO_TYPES:
            continue
        ev = ob.evaluated_get(deps)
        try:
            me = ev.to_mesh()
        except RuntimeError:
            continue
        if me is None:
            continue
        n = len(me.vertices)
        if n:
            co = np.empty(n * 3, dtype=np.float32)
            me.vertices.foreach_get("co", co)
            m = np.array(ev.matrix_world, dtype=np.float64)
            chunks.append(co.reshape(n, 3).astype(np.float64) @ m[:3, :3].T + m[:3, 3])
        ev.to_mesh_clear()
    return np.concatenate(chunks) if chunks else np.zeros((0, 3))

# ---------------------------------------------------------------- import
def clear_subject(scene):
    p = scene.icon
    for it in p.animations:
        if it.action:
            bpy.data.actions.remove(it.action)
    p.animations.clear()
    p.items.clear()
    col = p.subject
    if col:
        for ob in list(col.all_objects):
            bpy.data.objects.remove(ob)
        for ch in list(col.children_recursive):
            bpy.data.collections.remove(ch)
    p.turntable = None
    bpy.data.orphans_purge(do_recursive=True)

def import_model(scene, path):
    p = scene.icon
    clear_subject(scene)
    col = p.subject
    if not (col and col.name in scene.collection.children):
        col = bpy.data.collections.new("IS_Subject")
        scene.collection.children.link(col)
        p.subject = col
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.scenes = src.scenes[:1]
        dst.actions = list(src.actions)
    if not dst.scenes:
        raise RuntimeError("That file has no scene")
    loaded = dst.scenes[0]
    actions = [a for a in dst.actions if a]

    visible = set()
    def walk(layer):
        if layer.exclude or layer.collection.hide_render:
            return
        visible.update(o for o in layer.collection.objects if not o.hide_render)
        for child in layer.children:
            walk(child)
    walk(loaded.view_layers[0].layer_collection)
    for ch in list(loaded.collection.children):
        col.children.link(ch)
    for ob in list(loaded.collection.objects):
        col.objects.link(ob)
    objs = []
    for ob in list(col.all_objects):
        if ob.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(ob)
            continue
        ob.hide_render = ob not in visible
        ob.hide_viewport = False
        objs.append(ob)
    for c in col.children_recursive:
        c.hide_viewport = False
    static_frame = loaded.frame_current
    scene.frame_start, scene.frame_end = loaded.frame_start, loaded.frame_end
    scene.render.fps, scene.render.fps_base = loaded.render.fps, loaded.render.fps_base
    bpy.data.scenes.remove(loaded)
    scene.frame_set(static_frame)

    turntable = bpy.data.objects.new("IS_TurnTable", None)
    col.objects.link(turntable)
    p.turntable = turntable
    for ob in objs:
        if ob.parent is None or ob.parent not in objs:
            ob.parent = turntable
    bpy.context.view_layer.update()
    if len(world_points(objs)) == 0:
        clear_subject(scene)
        raise RuntimeError("No visible meshes found in that file")

    p.items.clear()
    for c in sorted(col.children, key=lambda c: c.name):
        it = p.items.add()
        it.name = c.name
    p.animations.clear()
    st = p.animations.add()
    st.name, st.enabled = "Static Pose", True
    st.frame_start = st.frame_end = static_frame
    for a in sorted(actions, key=lambda a: a.name):
        it = p.animations.add()
        it.name, it.action, it.enabled = a.name, a, False
        s, e = a.frame_range
        it.frame_start, it.frame_end = int(round(s)), int(round(e))
    p.sprite_name = safe(os.path.splitext(os.path.basename(path))[0])

def item_list(p):
    if len(p.items):
        return [(it.name, bpy.data.collections.get(it.name)) for it in p.items if it.enabled]
    return [(p.sprite_name, None)]

class Isolate:
    """Show only one item while it is measured and rendered."""
    def __init__(self, p, col):
        self.saved = {o: o.hide_render for o in p.subject.all_objects if o.type in GEO_TYPES}
        self.keep = set(col.all_objects) if col else \
            {o for o in p.subject.all_objects if o != p.turntable}
        for o in self.saved:
            if o not in self.keep:
                o.hide_render = True
        bpy.context.view_layer.update()

    def objects(self):
        return [o for o in self.keep if o.type in GEO_TYPES or o.animation_data]

    def restore(self):
        for o, h in self.saved.items():
            try:
                o.hide_render = h
            except ReferenceError:
                pass
        bpy.context.view_layer.update()

def frames_for(p, it):
    if it.action is None or it.frame_end <= it.frame_start:
        return [it.frame_start]
    stop = it.frame_end if p.loop else it.frame_end + 1
    return list(range(it.frame_start, stop, p.capture_step)) or [it.frame_start]

def play(swap, objs, act):
    """Play act on this item only. False if nothing in the item uses it."""
    swap.restore()
    if act is None:
        return True
    owners = [o for o, (a, _) in swap.snap.items() if a is act]
    if not owners:
        owners = [o for o in objs if o.type == "ARMATURE"]
    ok = False
    for o in owners:
        try:
            set_action(o, act)
            ok = True
        except Exception:
            pass
    return ok

# ---------------------------------------------------------------- analysis
def measure(scene, col):
    """Bounds of one item in the camera's view (meters), over every ticked animation frame."""
    p = scene.icon
    iso = Isolate(p, col)
    objs = list(iso.keep)
    swap = ActionSwap(objs)
    old = scene.frame_current
    xs, ys, jobs, notes = [], [], [], []
    right, up, _ = cam_axes(p)
    try:
        p.turntable.rotation_euler = (0, 0, math.radians(p.turn))
        for it in p.animations:
            if not it.enabled:
                continue
            if not play(swap, objs, it.action):
                continue
            frames = frames_for(p, it)
            for f in frames:
                scene.frame_set(f)
                pts = world_points(objs)
                if len(pts) == 0:
                    continue
                sx = pts @ np.array(right)
                sy = pts @ np.array(up)
                xs += [sx.min(), sx.max()]
                ys += [sy.min(), sy.max()]
            jobs.append((it, frames))
    finally:
        swap.restore()
        scene.frame_set(old)
        p.turntable.rotation_euler = (0, 0, 0)
        iso.restore()
    if not xs:
        return None
    return {"x0": min(xs), "x1": max(xs), "y0": min(ys), "y1": max(ys), "jobs": jobs}

def frame_for(p, b):
    """Icon size (px), scale (px per meter) and view centre (meters) for bounds b."""
    margin = p.margin + (p.outline_px if p.outline != "NONE" else 0)
    bw, bh = max(b["x1"] - b["x0"], 1e-3), max(b["y1"] - b["y0"], 1e-3)
    cx, cy = (b["x0"] + b["x1"]) / 2, (b["y0"] + b["y1"]) / 2
    if p.size_mode == "FIT":
        w, h = p.icon_w, p.icon_h
        scale = min((w - 2 * margin) / bw, (h - 2 * margin) / bh)
        if scale <= 0:
            raise RuntimeError("Icon too small for its margin and outline")
    else:
        scale = get_ppm(p) * p.size_multiplier
        w = int(math.ceil(bw * scale)) + 2 * margin
        h = int(math.ceil(bh * scale)) + 2 * margin
        w += w % 2
        h += h % 2
    if p.align == "BOTTOM":
        cy = b["y0"] + (h / 2 - margin) / scale
    return w, h, scale, cx, cy

def analyze(scene):
    p = scene.icon
    studio_ready(scene)
    if not p.turntable or not p.subject:
        raise RuntimeError("No model loaded. Click 'Import Model'")
    if not any(it.enabled for it in p.animations):
        raise RuntimeError("Tick at least one animation (or Static Pose)")
    apply_engine(scene)
    apply_light(scene)
    items = item_list(p)
    if not items:
        raise RuntimeError("Tick at least one item")
    lines, results, notes = [], [], []
    for name, col in items:
        b = measure(scene, col)
        if b is None:
            notes.append(f"! '{name}' has nothing visible")
            continue
        w, h, scale, cx, cy = frame_for(p, b)
        anims = ", ".join(f"{it.name} ({len(fr)})" for it, fr in b["jobs"])
        results.append({"name": name, "col": col, "w": w, "h": h, "scale": scale,
                        "cx": cx, "cy": cy, "jobs": b["jobs"]})
        lines.append(f"[{name}] {w} x {h} px, {scale / get_ppm(p):.2f}x game size: {anims}")
        skipped = [it.name for it in p.animations if it.enabled and it.name not in
                   {j[0].name for j in b["jobs"]}]
        if skipped:
            notes.append(f"Note: '{name}' doesn't use: {', '.join(skipped)}")
    if not results:
        raise RuntimeError("Nothing to render")
    head = [f"Icons: {len(results)}   Angle: tilt {p.icon_tilt:g}, turn {p.turn:g}",
            "Light: matched to the game view" if p.light_mode == "VIEW" else "Light: world sun"]
    warn = style_warning(p)
    if warn:
        notes.append(warn)
    return {"items": results, "text": "\n".join(head + lines + notes)}

def run_analysis(scene):
    p = scene.icon
    try:
        res = analyze(scene)
    except RuntimeError as e:
        p.info = "! " + str(e)
        raise
    p.info = res["text"]
    return res

# ---------------------------------------------------------------- rendering
def finish_frames(p, frames):
    """Sharpen edges, palette, outline (in that order) for one icon's frames."""
    if p.sharp_edges:
        frames = [sharpen_alpha(f) for f in frames]
    if p.color_mode != "OFF":
        if p.color_mode == "STYLE":
            pal = palette_array(p)
            if pal is None:
                raise RuntimeError("No palette yet. Use 'Make Palette From Image' in Terrain Studio "
                                   "or 'Limit Colours'")
        else:
            px = np.concatenate([f[..., :3][f[..., 3] > 0.5] for f in frames])
            pal = kmeans_palette(px, p.color_count) if len(px) else None
        if pal is not None:
            frames = apply_palette(frames, pal, p.clean_strays, [False] * len(frames))
    if p.outline != "NONE":
        if p.outline_from_palette and p.color_mode == "STYLE" and palette_array(p) is not None:
            pal = palette_array(p)
            colour = pal[luminance(pal[None])[0].argmin()]
        else:
            colour = np.array(p.outline_colour[:3])
        frames = [outline(f, p.outline_px, p.outline == "SQUARE", colour) for f in frames]
    return frames

def render_all(context):
    scene = context.scene
    p = scene.icon
    res = run_analysis(scene)
    base = os.path.join(bpy.path.abspath(p.output_dir), safe(p.sprite_name))
    os.makedirs(base, exist_ok=True)
    tmp = tempfile.mkdtemp()
    total = sum(len(fr) for r in res["items"] for _, fr in r["jobs"])
    wm = context.window_manager
    wm.progress_begin(0, total)
    done = 0
    old_path, old_frame = scene.render.filepath, scene.frame_current
    fps_base = scene.render.fps / scene.render.fps_base
    try:
        for r in res["items"]:
            name = safe(r["name"])
            iso = Isolate(p, r["col"])
            objs = list(iso.keep)
            swap = ActionSwap(objs)
            data = {"type": "icon", "tool": f"Icon Studio {VERSION}", "sprite": name,
                    "art_style": style_dict(p), "frame_width": r["w"], "frame_height": r["h"],
                    "pixels_per_meter": round(r["scale"], 4),
                    "times_game_size": round(r["scale"] / get_ppm(p), 4),
                    "size_mode": p.size_mode, "align": p.align,
                    "camera": {"tilt_degrees": p.icon_tilt, "turn_degrees": p.turn},
                    "light": p.light_mode.lower(), "outline": p.outline.lower(),
                    "animations": {}}
            try:
                p.turntable.rotation_euler = (0, 0, math.radians(p.turn))
                apply_camera(scene, r["w"], r["h"], r["scale"], r["cx"], r["cy"])
                for it, frames in r["jobs"]:
                    play(swap, objs, it.action)
                    imgs = []
                    for i, f in enumerate(frames):
                        scene.frame_set(f)
                        imgs.append(render_array(scene, os.path.join(tmp, f"{name}_{i:03d}.png")))
                        done += 1
                        wm.progress_update(done)
                    imgs = finish_frames(p, imgs)
                    strip = np.concatenate(imgs, axis=1)
                    still = it.action is None
                    fname = f"{name}.png" if still else f"{name}_{safe(it.name)}.png"
                    save_png(strip, os.path.join(base, fname))
                    data["animations"][it.name] = {
                        "sheet": fname, "frames": len(frames),
                        "fps": round(fps_base / p.capture_step, 3), "loop": p.loop and not still}
            finally:
                swap.restore()
                p.turntable.rotation_euler = (0, 0, 0)
                iso.restore()
            with open(os.path.join(base, f"{name}_icon_data.json"), "w") as fh:
                json.dump(data, fh, indent=2)
    finally:
        wm.progress_end()
        scene.render.filepath = old_path
        scene.frame_set(old_frame)
        shutil.rmtree(tmp, ignore_errors=True)
    return base

# ---------------------------------------------------------------- properties
def mark_stale(self, context):
    self.info = "Settings changed. Click 'Analyze' to update the numbers."

def on_view(self, context):
    mark_stale(self, context)
    sc = context.scene
    if sc.name == SCENE_NAME and sc.camera and sc.camera.name == "IconCam":
        apply_light(sc)

class IconAnim(bpy.types.PropertyGroup):
    action: bpy.props.PointerProperty(type=bpy.types.Action)
    enabled: bpy.props.BoolProperty(name="Capture", default=True, update=mark_stale,
                                    description="Render this animation as an icon strip")
    frame_start: bpy.props.IntProperty(name="From frame", update=mark_stale,
                                       description="First frame of the animation to capture")
    frame_end: bpy.props.IntProperty(name="To frame", update=mark_stale,
                                     description="Last frame of the animation to capture")

class IconItem(bpy.types.PropertyGroup):
    enabled: bpy.props.BoolProperty(name="Capture", default=True, update=mark_stale,
                                    description="Make an icon of this collection")

class IconProps(bpy.types.PropertyGroup):
    subject: bpy.props.PointerProperty(type=bpy.types.Collection)
    turntable: bpy.props.PointerProperty(type=bpy.types.Object)
    animations: bpy.props.CollectionProperty(type=IconAnim)
    items: bpy.props.CollectionProperty(type=IconItem)
    info: bpy.props.StringProperty()

    # shared art style
    style_file: bpy.props.StringProperty(
        name="Art Style File", subtype="FILE_PATH", options=PATH_OPTS, default="//art_style.json",
        description="The shared art_style.json, so icons use the game's light, colours and scale")
    art_res: bpy.props.EnumProperty(name="Game Art Resolution", items=ART_LEVELS, default="32",
                                    update=mark_stale,
                                    description="The game's pixels per meter (used by True Game Scale)")
    custom_ppm: bpy.props.FloatProperty(name="Pixels per Meter", default=48, min=1, update=mark_stale,
                                        description="Your own pixels-per-meter value")
    tilt: bpy.props.FloatProperty(name="Game Camera Tilt", default=45, min=20, max=90, update=on_view,
                                  description="The game's camera tilt (from the art style). Used to match "
                                              "the light to the game view")
    floor_shape: bpy.props.EnumProperty(name="Floor Shape", items=FLOOR_SHAPES, default="SQUARE",
                                        description="Kept so the art style file stays complete")
    sun_strength: bpy.props.FloatProperty(name="Sun Strength", default=2.2, min=0, max=20, update=on_view,
                                          description="Brightness of the sun light")
    sun_elevation: bpy.props.FloatProperty(name="Sun Height (degrees)", default=45, min=20, max=90,
                                           update=on_view, description="How high the sun is in the game")
    sun_direction: bpy.props.FloatProperty(name="Sun Direction (degrees)", default=-35, min=-180, max=180,
                                           update=on_view,
                                           description="Which way the sun shines from in the game")
    ambient: bpy.props.FloatProperty(name="Ambient Light", default=0.4, min=0, max=5, update=on_view,
                                     description="Soft light from all around. Higher = lighter shadows")
    palette_hex: bpy.props.StringProperty(name="Palette", default="", update=mark_stale,
                                          description="The shared palette (from the art style file)")

    # model and icon camera
    model_path: bpy.props.StringProperty(name="Model File", subtype="FILE_PATH", options=PATH_OPTS,
                                         description="Any .blend from your other studios")
    icon_tilt: bpy.props.FloatProperty(
        name="Look Down (degrees)", default=0, min=-45, max=90, update=on_view,
        description="0 = straight at the front (face on). Higher = looking down from above, "
                    "so the top shows and the icon looks less flat")
    turn: bpy.props.FloatProperty(
        name="Turn (degrees)", default=0, min=-180, max=180, update=on_view,
        description="Turns the model. 0 = its front faces you. 30 = a three-quarter view showing its side")
    light_mode: bpy.props.EnumProperty(name="Light", items=LIGHT_MODES, default="VIEW", update=on_view,
                                       description="Where the sun comes from for icons")

    # size
    size_mode: bpy.props.EnumProperty(name="Size", items=SIZE_MODES, default="FIT", update=mark_stale,
                                      description="Fill a fixed icon size, or keep the game's scale")
    icon_w: bpy.props.IntProperty(name="Icon Width (px)", default=64, min=4, max=4096, update=mark_stale,
                                  description="Width of every icon in pixels")
    icon_h: bpy.props.IntProperty(name="Icon Height (px)", default=64, min=4, max=4096, update=mark_stale,
                                  description="Height of every icon in pixels")
    size_multiplier: bpy.props.FloatProperty(
        name="Size Multiplier", default=2.0, min=0.1, max=32, update=mark_stale,
        description="True Game Scale times this. 2 = icons twice as big as the object in the game")
    margin: bpy.props.IntProperty(name="Margin (px)", default=2, min=0, max=256, update=mark_stale,
                                  description="Empty pixels kept between the object (and outline) and the icon edge")
    align: bpy.props.EnumProperty(name="Align", items=ALIGNS, default="CENTER", update=mark_stale,
                                  description="Where the object sits in the icon")

    # outline
    outline: bpy.props.EnumProperty(name="Outline", items=OUTLINES, default="NONE", update=mark_stale,
                                    description="A border around the object so it reads on any background")
    outline_px: bpy.props.IntProperty(name="Outline Thickness (px)", default=1, min=1, max=8,
                                      update=mark_stale, description="How many pixels wide the outline is")
    outline_colour: bpy.props.FloatVectorProperty(
        name="Outline Colour", subtype="COLOR", size=3, min=0, max=1, default=(0.08, 0.06, 0.1),
        update=mark_stale, description="Colour of the outline")
    outline_from_palette: bpy.props.BoolProperty(
        name="Outline Uses Darkest Palette Colour", default=True, update=mark_stale,
        description="With 'Use Art Style Palette', the outline takes the palette's darkest colour")

    # animation
    capture_step: bpy.props.IntProperty(name="Capture Every Nth Frame", default=1, min=1, update=mark_stale,
                                        description="2 = use every second frame (shorter strips)")
    loop: bpy.props.BoolProperty(name="Looping (skip duplicate last frame)", default=True, update=mark_stale,
                                 description="On: the last frame is left out because it repeats the first")

    # pixel art look
    supersample: bpy.props.EnumProperty(name="Supersample", items=SUPERSAMPLES, default="4",
                                        update=mark_stale,
                                        description="Render bigger and average down for cleaner pixels")
    sharp_edges: bpy.props.BoolProperty(name="Sharp Pixel Edges", default=True, update=mark_stale,
                                        description="Every pixel is either fully visible or fully see-through")
    color_mode: bpy.props.EnumProperty(name="Colours", items=COLOR_MODES, default="OFF", update=mark_stale,
                                       description="Limit the colours for a pixel-art look")
    color_count: bpy.props.IntProperty(name="Number of Colours", default=16, min=2, max=256,
                                       update=mark_stale, description="Colours per icon (Limit Colours)")
    clean_strays: bpy.props.BoolProperty(name="Clean Stray Pixels", default=True, update=mark_stale,
                                         description="Replace single pixels that match none of their neighbours")

    # render and output
    engine: bpy.props.EnumProperty(name="Renderer", items=ENGINES, default="CYCLES", update=mark_stale)
    samples: bpy.props.IntProperty(name="Render Quality (samples)", default=32, min=1, max=4096,
                                   description="Cycles samples per pixel. Higher = less grainy, slower")
    sprite_name: bpy.props.StringProperty(name="Name", default="icons",
                                          description="Used for the output folder")
    output_dir: bpy.props.StringProperty(name="Save To Folder", subtype="DIR_PATH", options=PATH_OPTS,
                                         default="//icons/", description="Where the icons and JSON are saved")

# ---------------------------------------------------------------- operators
class ICON_OT_setup(bpy.types.Operator):
    bl_idname, bl_label = "icon.setup", "Set Up / Go To Icon Studio"
    bl_description = "Create the Icon Studio scene (camera, sun, world) or switch to it"
    def execute(self, context):
        setup_studio(context)
        return {"FINISHED"}

class ICON_OT_style_load(bpy.types.Operator):
    bl_idname, bl_label = "icon.style_load", "Load"
    bl_description = "Read the art style file: resolution, game tilt, light and palette"
    def execute(self, context):
        p = context.scene.icon
        path = bpy.path.abspath(p.style_file)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Art style file not found")
            return {"CANCELLED"}
        try:
            apply_style(p, read_style(path))
        except Exception as e:
            self.report({"ERROR"}, f"Could not read the art style file: {e}")
            return {"CANCELLED"}
        if context.scene.name == SCENE_NAME:
            apply_light(context.scene)
        self.report({"INFO"}, "Art style loaded")
        return {"FINISHED"}

class ICON_OT_style_save(bpy.types.Operator):
    bl_idname, bl_label = "icon.style_save", "Save"
    bl_description = "Write the light and resolution to the art style file (keeps everything else in it)"
    def execute(self, context):
        p = context.scene.icon
        if not p.style_file or (not bpy.data.filepath and p.style_file.startswith("//")):
            self.report({"ERROR"}, "Save this studio .blend first, or choose a full file path")
            return {"CANCELLED"}
        write_style(p, bpy.path.abspath(p.style_file))
        mark_stale(p, context)
        self.report({"INFO"}, "Art style saved")
        return {"FINISHED"}

class ICON_OT_import(bpy.types.Operator):
    bl_idname, bl_label = "icon.import_model", "Import Model"
    bl_description = "Load the model file into the studio (replaces the current model)"
    def execute(self, context):
        sc = context.scene
        path = bpy.path.abspath(sc.icon.model_path)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Choose a .blend model file first")
            return {"CANCELLED"}
        try:
            studio_ready(sc)
            import_model(sc, path)
            run_analysis(sc)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"} if not sc.icon.turntable else {"FINISHED"}
        return {"FINISHED"}

class ICON_OT_analyze(bpy.types.Operator):
    bl_idname, bl_label = "icon.analyze", "Analyze"
    bl_description = "Measure the icons and show their sizes before rendering"
    def execute(self, context):
        try:
            run_analysis(context.scene)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}

class ICON_OT_render(bpy.types.Operator):
    bl_idname, bl_label = "icon.render", "Render Icons"
    bl_description = "Render every ticked icon and animation and save the PNGs and JSON"
    def execute(self, context):
        p = context.scene.icon
        if not bpy.data.filepath and p.output_dir.startswith("//"):
            self.report({"ERROR"}, "Save this studio .blend first, or choose a full output folder path")
            return {"CANCELLED"}
        try:
            folder = render_all(context)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Done. Saved to {folder}")
        return {"FINISHED"}

class ICON_OT_select(bpy.types.Operator):
    bl_idname, bl_label = "icon.select_items", "Select"
    bl_description = "Tick or untick every item"
    select: bpy.props.BoolProperty()
    def execute(self, context):
        for it in context.scene.icon.items:
            it.enabled = self.select
        return {"FINISHED"}

class ICON_PT_panel(bpy.types.Panel):
    bl_label, bl_idname = "Icon Studio", "ICON_PT_panel"
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Icons"

    def draw(self, context):
        L, sc = self.layout, context.scene
        p = sc.icon
        b = L.box()
        b.label(text="Studio")
        b.operator("icon.setup")
        if sc.name != SCENE_NAME:
            b.label(text="You are not in the Icon Studio scene", icon="INFO")
            return

        b = L.box()
        b.label(text="Art Style (shared with the other studios)")
        b.prop(p, "style_file", text="")
        r = b.row(align=True)
        r.operator("icon.style_load", icon="IMPORT")
        r.operator("icon.style_save", icon="EXPORT")
        n = len(palette_list(p))
        b.label(text=f"Game: {get_ppm(p):g} px/m, tilt {p.tilt:g}, palette {n or 'none'}")

        b = L.box()
        b.label(text="Model")
        b.prop(p, "model_path", text="")
        b.operator("icon.import_model")
        if len(p.items):
            b.label(text="Icons to make")
            r = b.row(align=True)
            r.operator("icon.select_items", text="All").select = True
            r.operator("icon.select_items", text="None").select = False
            for it in p.items:
                b.prop(it, "enabled", text=it.name)

        b = L.box()
        b.label(text="Angle and Light")
        b.prop(p, "icon_tilt")
        b.prop(p, "turn")
        b.prop(p, "light_mode")

        b = L.box()
        b.label(text="Size")
        b.prop(p, "size_mode")
        if p.size_mode == "FIT":
            r = b.row(align=True)
            r.prop(p, "icon_w", text="W")
            r.prop(p, "icon_h", text="H")
        else:
            b.prop(p, "size_multiplier")
        b.prop(p, "margin")
        b.prop(p, "align")

        b = L.box()
        b.label(text="Outline")
        b.prop(p, "outline", text="")
        if p.outline != "NONE":
            b.prop(p, "outline_px")
            if p.color_mode == "STYLE":
                b.prop(p, "outline_from_palette")
            if not (p.color_mode == "STYLE" and p.outline_from_palette):
                b.prop(p, "outline_colour")

        b = L.box()
        b.label(text="Animations")
        for it in p.animations:
            b.prop(it, "enabled", text=it.name)
            if it.enabled and it.action:
                r = b.row(align=True)
                r.prop(it, "frame_start", text="From")
                r.prop(it, "frame_end", text="To")
        b.prop(p, "capture_step")
        b.prop(p, "loop")

        b = L.box()
        b.label(text="Pixel Art Look")
        b.prop(p, "supersample")
        b.prop(p, "sharp_edges")
        b.prop(p, "color_mode")
        if p.color_mode == "AUTO":
            b.prop(p, "color_count")
        if p.color_mode == "STYLE" and not n:
            b.label(text="No palette in the art style yet", icon="ERROR")
        if p.color_mode != "OFF":
            b.prop(p, "clean_strays")

        b = L.box()
        b.label(text="Render and Output")
        b.prop(p, "engine")
        if p.engine == "CYCLES":
            b.prop(p, "samples")
        b.prop(p, "sprite_name")
        b.prop(p, "output_dir")

        b = L.box()
        b.label(text="Result Preview")
        for line in (p.info or "Nothing analyzed yet").split("\n"):
            b.label(text=line, icon="ERROR" if line.startswith("!") else "NONE")
        b.operator("icon.analyze")
        L.operator("icon.render", icon="RENDER_STILL")

CLASSES = (IconAnim, IconItem, IconProps, ICON_OT_setup, ICON_OT_style_load, ICON_OT_style_save,
           ICON_OT_import, ICON_OT_analyze, ICON_OT_render, ICON_OT_select, ICON_PT_panel)

def unregister():
    for c in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(c)
        except (RuntimeError, ValueError):
            pass
    if hasattr(bpy.types.Scene, "icon"):
        del bpy.types.Scene.icon

def register():
    unregister()
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.icon = bpy.props.PointerProperty(type=IconProps)

if __name__ == "__main__":
    register()
