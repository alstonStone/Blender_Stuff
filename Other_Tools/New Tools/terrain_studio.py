"""
TERRAIN STUDIO 1.1 - render ground, props, decals, floors, buildings and rooms
from Blender for a 2D game.

NEW IN 1.1
  * Ground Texture: capture a big area (10 m, 20 m...) as one repeating texture.
    Photo textures that don't repeat are stitched so the edges match.
  * Prop (trees, rocks, stairs...), with a real ground-outline collision shape.
    "Walkable" props (stairs, bridges, rugs) get no collision and draw under characters.
  * Decal: flat patches (dirt, puddles, cracks) with see-through edges.
  * Views: 1, 4, 8 or 16. Grid snapping is optional.
  * Pixel Art Look: supersampling, colour limit / shared palette, stray pixel cleanup.
  * Texture Tools: Make Texture Seamless (fixes downloaded photo textures and their
    matching normal/roughness maps), Even Out Brightness.
Companion to Sprite Studio. It has its own "Terrain" tab, its own Blender scene
("Terrain Studio") and its own settings, so the two scripts never touch each other.

HOW TO USE
  1. Open this file in Blender's Text Editor and press Run Script.
     Press N in the 3D View and open the "Terrain" tab. Save your studio .blend.
  2. Click "Set Up / Go To Terrain Studio" (creates and switches to the studio scene).
  3. Pick the shared Art Style File (art_style.json) and click Load, or set the
     Art Style and click Save. Sprite Studio 2.1 reads the same file.
  4. Choose What to Capture (Ground, Prop, Decal, Floor Tiles, Building or Room), pick the model's
     .blend file and click "Import Model".
  5. Check the Result Preview, then click "Render".

MODEL RULES (all subjects)
  * 1 Blender unit = 1 meter. The ground (walkable surface) is at Z = 0.
  * The model's front faces -Y (Blender's numpad-1 view). That view is "S".

FLOOR TILES
  * Each tile is modelled centred on the world origin and one Tile Size wide.
  * One tile per collection (e.g. collections "Grass_1", "Grass_2", "Dirt").
    With no collections, each top-level object (with its children) is one tile.
  * Transition Style:
      Plain + Variants   every ticked tile becomes one atlas cell.
      Automatic Blend    pick two tiles (Ground A and Ground B); the script
                         renders both and blends them into the 16 corner tiles.
      Hand-Made Pieces   name each tile by its Ground B corners, e.g.
                         "Trans_NE", "Trans_NE_SW", "Trans_ALL"; no corners = all A.

GROUND TEXTURE
  * One ground type per collection ("Grass", "Dirt"), or the whole file if there are
    no collections. Any size plane (e.g. 10 x 10 m) with your textures at real-world scale.
  * Make Edges Match: "Stitch" makes any area repeat (best for grass, dirt, gravel).
    "Already Seamless" is for areas whose textures already repeat exactly at the area edge.

PROPS AND DECALS
  * One prop per collection ("Oak", "Rock_1", "Stairs"), or the whole file if there are
    no collections. Model them anywhere; each is pinned at the centre of its base.

BUILDINGS AND ROOMS
  * Name walls by the side they are on: Wall_N, Wall_E, Wall_S, Wall_W
    (object, parent or collection name). An object called just "Wall..." gets
    its side from where it sits. Roofs and ceilings: name contains "Roof" or "Ceiling".
    Everything else is the interior (floor, furniture).

OUTPUT (in the folder you choose)
  Ground:    <name>/<ground>.png                     one repeating texture per ground
  Floor:     <name>/<name>_tiles.png                 the tile atlas
  Building:  <name>/<name>_<layer>_sheet.png         one row per view, one sheet per layer
  Prop:      <name>/<prop>_<layer>_sheet.png         per prop, plus <prop>_terrain_data.json
  All:       <name>/<name>_terrain_data.json         sizes, offsets, collision for Godot
"""
import bpy, os, re, json, math, shutil, tempfile
import numpy as np
from mathutils import Vector, Euler

VERSION = "1.1"
SCENE_NAME = "Terrain Studio"
GEO_TYPES = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
DIRS8 = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
DIRS4 = ["S", "E", "N", "W"]
DIRS16 = ["S", "SSE", "SE", "ESE", "E", "ENE", "NE", "NNE",
          "N", "NNW", "NW", "WNW", "W", "WSW", "SW", "SSW"]
SINGLE_LAYERS = {"building", "prop", "decal"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp", ".exr", ".webp"}
MAP_WORDS = ["basecolor", "base_color", "diffuse", "albedo", "color", "colour", "diff", "col",
             "normalgl", "normaldx", "nor_gl", "nor_dx", "normal", "nor", "nrm",
             "roughness", "rough", "ambientocclusion", "ao", "displacement", "disp", "height",
             "bump", "specular", "spec", "metallic", "metalness", "metal", "arm", "opacity",
             "alpha", "mask"]
CORNERS = ["NW", "NE", "SE", "SW"]                  # bit 0..3 of a corner index
SIDE_NORMAL = {"N": (0, 1), "E": (1, 0), "S": (0, -1), "W": (-1, 0)}
SIDE_WORDS = {"NORTH": "N", "EAST": "E", "SOUTH": "S", "WEST": "W"}
SIDE_RE = re.compile(r"wall[\s_.\-]*(north|east|south|west|n|e|s|w)(?![a-z])", re.I)
ROOF_RE = re.compile(r"roof|ceiling", re.I)
WALL_RE = re.compile(r"wall", re.I)
RAY_FLAGS = ("visible_camera", "visible_shadow", "visible_diffuse", "visible_glossy",
             "visible_transmission", "visible_volume_scatter")
STYLE_KEYS = ("pixels_per_meter", "camera_tilt_degrees", "floor_shape", "sun_strength",
              "sun_elevation_degrees", "sun_direction_degrees", "ambient_strength")

ART_LEVELS = [
    ("16", "16 px per meter", "A 1 m floor tile is 16 px wide"),
    ("32", "32 px per meter", "A 1 m floor tile is 32 px wide"),
    ("64", "64 px per meter", "A 1 m floor tile is 64 px wide"),
    ("128", "128 px per meter", "A 1 m floor tile is 128 px wide"),
    ("256", "256 px per meter", "A 1 m floor tile is 256 px wide"),
    ("512", "512 px per meter", "A 1 m floor tile is 512 px wide"),
    ("CUSTOM", "Custom...", "Type your own pixels per meter"),
]
FLOOR_SHAPES = [
    ("SQUARE", "Square (top-down game)",
     "Floor tiles are exact squares at any tilt. Tilt only changes how tall walls look. "
     "Classic top-down game look; tiles always line up"),
    ("TRUE", "True Camera View",
     "A real orthographic camera. Floor squares look squashed by the tilt, and tiles only "
     "line up exactly at some angles (e.g. 30 or 90 degrees)"),
]
SUBJECTS = [
    ("GROUND", "Ground Texture (repeating)",
     "A big area of ground saved as one texture that repeats with no visible edge. "
     "Use it on TerrainGround shapes in Godot"),
    ("PROP", "Prop (tree, rock, stairs...)",
     "Objects placed freely on the map, each with its own collision outline. "
     "One prop per collection"),
    ("DECAL", "Decal (flat patch)",
     "Flat details with see-through edges (dirt patches, puddles, cracks) drawn on the ground"),
    ("FLOOR", "Floor Tiles", "Ground tiles that join seamlessly in a grid (Godot TileSet)"),
    ("BUILDING", "Building", "A structure seen from outside, optionally enterable"),
    ("ROOM", "Room", "An interior that is never seen from outside: no roof, front walls cut away"),
]
VIEW_COUNTS = [
    ("1", "1 view (as modelled)", "Only the S view. For things that never turn"),
    ("4", "4 views (S, E, N, W)", "Four straight turns"),
    ("8", "8 views (adds diagonals)", "Adds SE, NE, NW, SW. Diagonals sit at 45 degrees to the floor grid"),
    ("16", "16 views", "Every 22.5 degrees. Most choice when placing props, biggest sheets"),
]
COLLISIONS = [
    ("OUTLINE", "Ground Outline",
     "Collision follows the outline of where the object touches the ground (e.g. a tree trunk)"),
    ("RECT", "Footprint Rectangle", "Collision is a rectangle around the base"),
    ("NONE", "None", "No collision"),
]
WRAPS = [
    ("STITCH", "Stitch (any texture)",
     "Makes the area repeat by stitching its edges where they look most alike. "
     "Best for grass, dirt, gravel and other irregular ground"),
    ("COPIES", "Already Seamless",
     "Your textures already repeat exactly at the area's edge. Copies are placed around it "
     "so shadows and 3D details continue across the edge"),
]
SUPERSAMPLES = [
    ("1", "Off", "One sample point per pixel. Crisp but photo detail can look noisy"),
    ("2", "2x", "Renders at 2x size and averages down. Cleaner pixels"),
    ("4", "4x", "Renders at 4x size and averages down. Cleanest pixels, slower"),
]
COLOR_MODES = [
    ("OFF", "Full Colour", "Keep every colour as rendered"),
    ("AUTO", "Limit Colours", "Reduce each render to the best few colours"),
    ("STYLE", "Use Art Style Palette",
     "Snap every colour to the shared palette stored in the art style file, "
     "so all your art uses the same colours"),
]
TRANSITIONS = [
    ("PLAIN", "Plain + Variants",
     "Each ticked tile becomes one atlas cell. Godot can mix variants randomly. "
     "Edges between ground types stay hard"),
    ("BLEND", "Automatic Blend",
     "Pick two tiles (Ground A and Ground B). The script renders both and blends them "
     "into all 16 corner combinations for Godot's terrain painting"),
    ("HANDMADE", "Hand-Made Pieces",
     "Renders tiles you modelled yourself, named by their Ground B corners "
     "(e.g. Trans_NE, Trans_NE_SW, Trans_ALL), in Godot's corner-terrain order"),
]
SHADOWS = [
    ("NONE", "None", "No shadow on the ground around the structure"),
    ("LAYER", "Own Layer (drawn under characters)",
     "The shadow the structure casts on the ground is saved as its own see-through sheet. "
     "Needs Cycles"),
    ("BAKED", "Baked into Sprite",
     "The ground shadow is part of the lowest sprite layer. Needs Cycles"),
]
CUTAWAYS = [
    ("HIDE", "Hide Front Walls", "Walls between the camera and the room are not drawn at all"),
    ("CUT", "Cut Walls to Height", "Walls between the camera and the room are cut down to short stubs"),
]
PIN_MODES = [
    ("FOOTPRINT", "Footprint Center", "Anchor at the middle of the footprint, on the lowest point"),
    ("ORIGIN", "File Origin (0,0,0)", "Anchor at the world origin of the model's file"),
]
ENGINES = [
    ("CYCLES", "Cycles", "Accurate light and shadows. Needed for ground shadows"),
    ("EEVEE", "EEVEE", "Faster. No ground shadow layer"),
]

def _path_options():
    """Newer Blender wants file-path settings flagged as allowing '//' paths."""
    try:
        bpy.props.StringProperty(options={"PATH_SUPPORTS_BLEND_RELATIVE"})
        return {"PATH_SUPPORTS_BLEND_RELATIVE"}
    except (TypeError, ValueError):
        return set()
PATH_OPTS = _path_options()

# ---------------------------------------------------------------- small helpers
def safe(name):
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", name).strip("_") or "terrain"

def get_ppm(p):
    return float(p.custom_ppm if p.art_res == "CUSTOM" else p.art_res)

def vscale(p):
    """Extra vertical stretch that makes the floor square on screen."""
    return 1.0 / math.sin(math.radians(p.tilt)) if p.floor_shape == "SQUARE" else 1.0

def ground_px_per_m(p):
    """Screen pixels per meter of floor in the north-south direction."""
    return get_ppm(p) * vscale(p) * math.sin(math.radians(p.tilt))

def wall_px_per_m(p):
    return get_ppm(p) * vscale(p) * math.cos(math.radians(p.tilt))

def tile_px(p):
    w = p.tile_size * get_ppm(p)
    h = p.tile_size * ground_px_per_m(p)
    return int(round(w)), int(round(h)), w, h

def sun_vector(p):
    """Unit vector pointing from the ground toward the sun."""
    e = Euler((math.radians(90 - p.sun_elevation), 0, math.radians(p.sun_direction)))
    return e.to_matrix() @ Vector((0, 0, 1))

def view_list(p):
    if p.subject_type in {"FLOOR", "GROUND"}:
        return ["S"]
    return {"1": ["S"], "4": DIRS4, "8": DIRS8, "16": DIRS16}[p.view_count]

def view_angle(d):
    return 22.5 * DIRS16.index(d)

def corner_index(bits):
    return sum(1 << i for i, b in enumerate(bits) if b == "1")

def parse_corners(name):
    toks = set(re.split(r"[^A-Za-z]+", name.upper()))
    if "ALL" in toks:
        return "1111"
    return "".join("1" if c in toks else "0" for c in CORNERS)

# ---------------------------------------------------------------- art style file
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

# ---------------------------------------------------------------- scene helpers
def studio_ready(scene):
    if scene.name != SCENE_NAME or not scene.camera or scene.camera.name != "TerrainCam":
        raise RuntimeError("Click 'Set Up / Go To Terrain Studio' first")

def apply_light(scene):
    p = scene.terrain
    sun = scene.objects.get("TerrainSun")
    if sun:
        sun.data.energy = p.sun_strength
        sun.rotation_euler = (math.radians(90 - p.sun_elevation), 0, math.radians(p.sun_direction))
    w = scene.world
    if w and w.node_tree:
        bg = w.node_tree.nodes.get("Background")
        if bg:
            bg.inputs["Strength"].default_value = p.ambient

def apply_camera(scene, w, h, cx=0.0, cup=0.0):
    """Frame w x h pixels. The image centre sits cx px right of and cup px above the pin."""
    p = scene.terrain
    cam = scene.camera
    el = math.radians(p.tilt)
    ppm, vs = get_ppm(p), vscale(p)
    up = Vector((0, math.sin(el), math.cos(el)))
    cam.location = Vector((0, -200 * math.cos(el), 200 * math.sin(el))) \
        + Vector((cx / ppm, 0, 0)) + up * (cup / (ppm * vs))
    cam.rotation_euler = (math.radians(90) - el, 0, 0)
    d = cam.data
    d.type = "ORTHO"
    d.sensor_fit = "HORIZONTAL"
    d.ortho_scale = w / ppm                    # exactly ppm pixels per meter across
    d.shift_x = d.shift_y = 0
    d.clip_start, d.clip_end = 0.1, 1000
    r = scene.render
    ss = int(p.supersample)
    r.resolution_x, r.resolution_y, r.resolution_percentage = int(w) * ss, int(h) * ss, 100
    r.pixel_aspect_x, r.pixel_aspect_y = vs, 1.0   # vertical stretch for square floors

def apply_engine(scene):
    p = scene.terrain
    r = scene.render
    if p.engine == "CYCLES":
        r.engine = "CYCLES"
        scene.cycles.samples = p.samples
        scene.cycles.use_denoising = p.denoise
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
    rig = bpy.data.collections.get("TS_Studio")
    if rig is None:
        rig = bpy.data.collections.new("TS_Studio")
    if rig.name not in sc.collection.children:
        sc.collection.children.link(rig)
    cam = bpy.data.objects.get("TerrainCam")
    if cam is None:
        cam = bpy.data.objects.new("TerrainCam", bpy.data.cameras.new("TerrainCam"))
    if cam.name not in rig.objects:
        rig.objects.link(cam)
    sc.camera = cam
    sun = bpy.data.objects.get("TerrainSun")
    if sun is None:
        sun = bpy.data.objects.new("TerrainSun", bpy.data.lights.new("TerrainSun", "SUN"))
    if sun.name not in rig.objects:
        rig.objects.link(sun)
    world = bpy.data.worlds.get("TS_World") or bpy.data.worlds.new("TS_World")
    sc.world = world
    if world.node_tree is None:
        world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (1, 1, 1, 1)
    apply_engine(sc)
    apply_light(sc)
    apply_camera(sc, 128, 128)
    return sc

def layer_collection_of(lc, col):
    if lc.collection == col:
        return lc
    for ch in lc.children:
        found = layer_collection_of(ch, col)
        if found:
            return found
    return None

def clear_subject(scene):
    p = scene.terrain
    p.variants.clear()
    col = p.subject
    if col:
        for ob in list(col.all_objects):
            bpy.data.objects.remove(ob)
        for ch in list(col.children_recursive):
            bpy.data.collections.remove(ch)
    p.turntable = p.offset = None
    bpy.data.orphans_purge(do_recursive=True)

def apply_pin(scene):
    p = scene.terrain
    pin = Vector(p.pin_center) if p.pin_mode == "FOOTPRINT" and \
        p.subject_type not in {"FLOOR", "GROUND"} else Vector((0, 0, 0))
    p.offset.location = -pin
    bpy.context.view_layer.update()
    return pin

# ---------------------------------------------------------------- geometry
def render_objects(p):
    return [o for o in p.subject.all_objects if o.type in GEO_TYPES and not o.hide_render]

def world_points(objs):
    """All vertices (world space) of the given visible objects at the current frame."""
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

def project(p, pts):
    """World points (pin at origin) -> screen pixels (x right, y up)."""
    el = math.radians(p.tilt)
    k = get_ppm(p) * vscale(p)
    sx = pts[:, 0] * get_ppm(p)
    sy = (pts[:, 1] * math.sin(el) + pts[:, 2] * math.cos(el)) * k
    return sx, sy

def shadow_points(p, pts):
    """Where each point's shadow lands on the ground (z = 0)."""
    L = sun_vector(p)
    if L.z < 0.05:
        L.z = 0.05
    z = np.clip(pts[:, 2], 0, None)
    out = pts.copy()
    out[:, 0] -= z * L.x / L.z
    out[:, 1] -= z * L.y / L.z
    out[:, 2] = 0
    return out

# ---------------------------------------------------------------- image helpers
def render_array(scene, path):
    """Render the current scene; returns pixels as (h, w, 4) float, top row first."""
    r = scene.render
    r.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)
    out = buf.reshape(h, w, 4)[::-1].copy()
    return downsample(out, int(scene.terrain.supersample))

def save_png(arr, path):
    h, w = arr.shape[:2]
    img = bpy.data.images.new("ts_out", w, h, alpha=True)
    img.pixels.foreach_set(np.ascontiguousarray(arr[::-1]).astype(np.float32).ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)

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

def _stitch_mask(guide, band, cyclic):
    """Where to paste the original over the left-right wrapped copy (True = original)."""
    h, w = guide.shape[:2]
    c = w // 2
    b = max(3, int(w * band))
    rolled = np.roll(guide[..., :3], c, axis=1)
    diff = ((rolled - guide[..., :3]) ** 2).sum(-1).astype(np.float64)
    diff += 1e-6 * np.random.default_rng(1).random(diff.shape)
    left = diff[:, c - b:c - 1]
    right = diff[:, c + 1:c + b]
    return _band_mask(left, right, c - b, c + 1, w, cyclic)

def _paste(im, mask):
    out = np.roll(im, im.shape[1] // 2, axis=1)
    out[mask] = im[mask]
    return out

def seam_masks(guide, band=0.2):
    """Work out the two cuts (left-right, then top-bottom) from the guide image."""
    m1 = _stitch_mask(guide, band, cyclic=False)
    g1 = np.swapaxes(_paste(guide, m1), 0, 1)
    m2 = _stitch_mask(g1, band, cyclic=True)
    return m1, m2

def apply_seam(im, masks):
    """Make one image repeat using cuts from seam_masks (same cuts for every matching map)."""
    m1, m2 = masks
    a = np.swapaxes(_paste(im, m1), 0, 1)
    return np.ascontiguousarray(np.swapaxes(_paste(a, m2), 0, 1))

def make_seamless(images, band=0.2):
    """Return copies of the images that repeat with no visible edge, left-right and top-bottom.
    All images get exactly the same cut, so colour, normal and roughness maps stay matched."""
    masks = seam_masks(images[0], band)
    return [apply_seam(im, masks) for im in images]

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

def apply_palette_protect(images, pal, clean, wraps, protect_border):
    out = apply_palette(images, pal, clean, wraps)
    if protect_border and clean:
        plain = apply_palette(images, pal, False, wraps)
        for o, q in zip(out, plain):
            o[0], o[-1], o[:, 0], o[:, -1] = q[0], q[-1], q[:, 0], q[:, -1]
    return out

def pixel_look(p, images, wraps, protect_border=False):
    """Apply the Pixel Art Look colour settings to a group of images with one shared palette."""
    if p.color_mode == "OFF" or not images:
        return images
    if p.color_mode == "STYLE":
        pal = palette_array(p)
        if pal is None:
            raise RuntimeError("No palette yet. Use 'Make Palette From Image' or 'Limit Colours'")
    else:
        px = np.concatenate([im[..., :3][im[..., 3] > 0.5] for im in images] or [np.zeros((0, 3))])
        if len(px) == 0:
            return images
        pal = kmeans_palette(px, p.color_count)
    return apply_palette_protect(images, pal, p.clean_strays, wraps, protect_border)

def sharpen_alpha(img):
    img = img.copy()
    img[..., 3] = (img[..., 3] >= 0.5).astype(np.float32)
    return img

def convex_hull(pts):
    """Convex outline of 2D points, counter-clockwise."""
    P = sorted(set((round(float(x), 3), round(float(y), 3)) for x, y in pts))
    if len(P) < 3:
        return P
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for q in P:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(P):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    return lower[:-1] + upper[:-1]

def periodic_noise(w, h, cells_x, cells_y, seed=11, octaves=3):
    """Smooth value noise in [-1, 1] that wraps around the tile edges."""
    rng = np.random.default_rng(seed)
    out = np.zeros((h, w))
    amp = total = 0.0
    amp = 1.0
    for o in range(octaves):
        cx, cy = cells_x * 2 ** o, cells_y * 2 ** o
        g = rng.uniform(-1, 1, (cy, cx))
        u = (np.arange(w) + 0.5) / w * cx
        v = (np.arange(h) + 0.5) / h * cy
        x0, y0 = np.floor(u).astype(int), np.floor(v).astype(int)
        fx, fy = u - x0, v - y0
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        x1, y1 = (x0 + 1) % cx, (y0 + 1) % cy
        x0, y0 = x0 % cx, y0 % cy
        top = g[y0][:, x0] * (1 - fx) + g[y0][:, x1] * fx
        bot = g[y1][:, x0] * (1 - fx) + g[y1][:, x1] * fx
        out += amp * (top * (1 - fy)[:, None] + bot * fy[:, None])
        total += amp
        amp *= 0.5
    return out / total

def blend_mask(p, bits, w, h):
    """0 = Ground A, 1 = Ground B, for one corner combination."""
    c = [float(b) for b in bits]                     # NW NE SE SW
    u = ((np.arange(w) + 0.5) / w)[None, :]
    v = ((np.arange(h) + 0.5) / h)[:, None]          # 0 = north edge
    m = (c[0] * (1 - u) * (1 - v) + c[1] * u * (1 - v)
         + c[2] * u * v + c[3] * (1 - u) * v)
    cells = max(1, int(round(p.tile_size / max(p.edge_wobble_size, 0.01))))
    m = m + 0.45 * p.edge_roughness * periodic_noise(w, h, cells, cells)
    if p.edge_softness <= 0:
        return (m >= 0.5).astype(np.float32)
    gy, gx = np.gradient(m)
    g = np.hypot(gx, gy) + 1e-6
    return np.clip((m - 0.5) / (g * p.edge_softness) + 0.5, 0, 1).astype(np.float32)

# ---------------------------------------------------------------- texture tools
def find_matching_maps(path):
    """The picked image plus its sister maps (normal, roughness...) from the same set."""
    folder, fname = os.path.split(path)
    stem = os.path.splitext(fname)[0]
    words = sorted(MAP_WORDS, key=len, reverse=True)
    pat = re.compile(r"(?:^|(?<=[_\-\s.]))(" + "|".join(words) + r")(?=$|[_\-\s.])", re.I)
    found = list(pat.finditer(stem))
    if not found:
        return [path]
    m = found[-1]
    prefix, suffix = stem[:m.start(1)], stem[m.end(1):]
    lower_words = set(MAP_WORDS)
    out = [path]
    for f in sorted(os.listdir(folder or ".")):
        st, ext = os.path.splitext(f)
        if f == fname or ext.lower() not in IMG_EXT or st.lower().endswith("_seamless"):
            continue
        if not (st.startswith(prefix) and st.endswith(suffix)):
            continue
        mid = st[len(prefix):len(st) - len(suffix)] if suffix else st[len(prefix):]
        if mid.lower() in lower_words:
            out.append(os.path.join(folder, f))
    return out

def load_image_array(path):
    img = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = img.size
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        info = {"float": img.is_float, "colorspace": img.colorspace_settings.name}
    finally:
        bpy.data.images.remove(img)
    return buf.reshape(h, w, 4)[::-1].copy(), info

def save_image_array(arr, path, info):
    h, w = arr.shape[:2]
    img = bpy.data.images.new("ts_tex", w, h, alpha=True, float_buffer=info["float"])
    try:
        try:
            img.colorspace_settings.name = info["colorspace"]
        except TypeError:
            pass
        img.pixels.foreach_set(np.ascontiguousarray(arr[::-1]).astype(np.float32).ravel())
        img.filepath_raw = path
        img.file_format = "OPEN_EXR" if path.lower().endswith(".exr") else "PNG"
        img.save()
    finally:
        bpy.data.images.remove(img)

def make_texture_seamless(p, path):
    """Write <name>_seamless copies of a texture and its matching maps. Returns the new paths."""
    paths = find_matching_maps(path) if p.tex_matching else [path]
    guide, info = load_image_array(path)
    h, w = guide.shape[:2]
    if w < 16 or h < 16:
        raise RuntimeError("That image is too small")
    if p.tex_even_out > 0:
        guide = even_out(guide, p.tex_even_out * max(w, h) / 2, wrap=False)
    masks = seam_masks(guide, p.tex_band)
    written, skipped = [], []
    for i, src in enumerate(paths):
        if i == 0:
            arr = guide
        else:
            arr, info = load_image_array(src)
            if arr.shape[:2] != (h, w):
                skipped.append(os.path.basename(src))
                continue
        stem, ext = os.path.splitext(src)
        out = stem + "_seamless" + (".exr" if ext.lower() == ".exr" else ".png")
        save_image_array(apply_seam(arr, masks), out, info)
        written.append(out)
        del arr
    return written, skipped

def palette_from_image(path, count):
    arr, _ = load_image_array(path)
    px = arr[..., :3][arr[..., 3] > 0.5]
    if len(px) == 0:
        raise RuntimeError("That image has no visible pixels")
    uniq = np.unique(np.round(px * 255).astype(np.int32), axis=0)
    if len(uniq) <= 256:
        pal = uniq / 255.0                      # a palette image: use its colours exactly
    else:
        pal = kmeans_palette(px, count)
    return ",".join("%02x%02x%02x" % tuple(int(round(c * 255)) for c in col) for col in pal)

# ---------------------------------------------------------------- import
def import_model(scene, path):
    p = scene.terrain
    clear_subject(scene)
    col = p.subject
    if not (col and col.name in scene.collection.children):
        col = bpy.data.collections.new("TS_Subject")
        scene.collection.children.link(col)
        p.subject = col

    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.scenes = src.scenes[:1]
    if not dst.scenes:
        raise RuntimeError("That file has no scene")
    loaded = dst.scenes[0]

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
    bpy.data.scenes.remove(loaded)
    scene.frame_set(static_frame)

    # tile variants: child collections, else top-level objects
    roots = [o for o in objs if o.parent is None or o.parent not in objs]
    p.variants.clear()
    kids = sorted(col.children, key=lambda c: c.name)
    if kids:
        for c in kids:
            v = p.variants.add()
            v.name, v.ref, v.kind = c.name, c.name, "COLLECTION"
    else:
        for o in sorted(roots, key=lambda o: o.name):
            if o.type in GEO_TYPES or o.children:
                v = p.variants.add()
                v.name, v.ref, v.kind = o.name, o.name, "OBJECT"
    for v in p.variants:
        v.corners = parse_corners(v.name)
    if len(p.variants) >= 1:
        p.blend_a = p.variants[0].name
    if len(p.variants) >= 2:
        p.blend_b = p.variants[1].name

    turntable = bpy.data.objects.new("TS_TurnTable", None)
    offset = bpy.data.objects.new("TS_PinOffset", None)
    col.objects.link(turntable)
    col.objects.link(offset)
    offset.parent = turntable
    p.turntable, p.offset = turntable, offset
    for ob in roots:
        ob.parent = offset
    bpy.context.view_layer.update()

    pts = world_points(objs)
    if len(pts) == 0:
        clear_subject(scene)
        raise RuntimeError("No visible meshes found in that file")
    lo, hi = ground_points(pts).min(0), ground_points(pts).max(0)
    p.pin_center = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2])
    p.sprite_name = safe(os.path.splitext(os.path.basename(path))[0])

def variant_objects(v):
    if v.kind == "COLLECTION":
        c = bpy.data.collections.get(v.ref)
        return list(c.all_objects) if c else []
    o = bpy.data.objects.get(v.ref)
    return [o] + list(o.children_recursive) if o else []

def find_variant(p, name):
    for v in p.variants:
        if v.name == name:
            return v
    return None

# ---------------------------------------------------------------- floor
def floor_jobs(p):
    """List of (label, variant, corners) cells to put in the atlas."""
    if p.transition == "PLAIN":
        return [(v.name, v, "") for v in p.variants if v.enabled]
    if p.transition == "HANDMADE":
        jobs = [(v.name, v, v.corners) for v in p.variants if v.enabled]
        return sorted(jobs, key=lambda j: (corner_index(j[2]), j[0]))
    a, b = find_variant(p, p.blend_a), find_variant(p, p.blend_b)
    if a is None or b is None:
        raise RuntimeError("Pick Ground A and Ground B tiles")
    if a == b:
        raise RuntimeError("Ground A and Ground B must be different tiles")
    return [("A", a, ""), ("B", b, "")]

def tile_rings(p, objs):
    """How many neighbour copies are needed around the tile so nothing is cut off."""
    pts = world_points(objs)
    if len(pts) == 0:
        return 1, None
    tw, th, _, _ = tile_px(p)
    sets = [pts]
    sx, sy = project(p, np.concatenate(sets))
    over_x = max(abs(sx.min()), abs(sx.max())) - tw / 2
    over_y = max(abs(sy.min()), abs(sy.max())) - th / 2
    # shadows of tall things fall onto neighbours too
    sh = shadow_points(p, pts)
    shx, shy = project(p, sh)
    over_x = max(over_x, max(abs(shx.min()), abs(shx.max())) - tw / 2)
    over_y = max(over_y, max(abs(shy.min()), abs(shy.max())) - th / 2)
    rings = max(1, int(math.ceil(max(over_x / tw, over_y / th, 0) + 1e-6)))
    return min(rings, 4), pts

def analyze_floor(scene):
    p = scene.terrain
    tw, th, twf, thf = tile_px(p)
    lines = [f"Tile: {p.tile_size:g} m = {tw} x {th} px"]
    notes = []
    if abs(twf - tw) > 0.01 or abs(thf - th) > 0.01:
        notes.append(f"! Tile is really {twf:.2f} x {thf:.2f} px. Edges won't line up exactly")
        if p.floor_shape == "TRUE":
            notes.append("! Use Floor Shape 'Square', or a tilt of 30 or 90 degrees")
    if tw % 2 or th % 2:
        notes.append("Note: odd tile size. Buildings may sit half a pixel off the grid")
    jobs = floor_jobs(p)
    if not jobs:
        raise RuntimeError("Tick at least one tile")
    turntable_reset(p)
    worst = 1
    for label, v, _ in jobs:
        objs = variant_objects(v)
        rings, pts = tile_rings(p, objs)
        if pts is None:
            notes.append(f"! '{v.name}' has no visible geometry")
            continue
        worst = max(worst, rings)
        lo, hi = pts.min(0), pts.max(0)
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        if math.hypot(cx, cy) > 0.1 * p.tile_size:
            notes.append(f"! '{v.name}' is not centred on the origin ({cx:.2f}, {cy:.2f} m)")
        if abs(hi[0] - lo[0] - p.tile_size) > 0.1 * p.tile_size or \
           abs(hi[1] - lo[1] - p.tile_size) > 0.1 * p.tile_size:
            notes.append(f"Note: '{v.name}' is {hi[0]-lo[0]:.2f} x {hi[1]-lo[1]:.2f} m, "
                         f"tile is {p.tile_size:g} m")
    if p.transition == "BLEND":
        n = 16
        lines.append(f"Automatic Blend: '{p.blend_a}' (A) + '{p.blend_b}' (B) -> 16 tiles")
    else:
        n = len(jobs)
        lines.append(f"Tiles to render: {n}")
    if p.transition == "HANDMADE":
        have = {corner_index(c) for _, _, c in jobs}
        missing = [i for i in range(16) if i not in have]
        if missing:
            names = []
            for i in missing:
                cs = [CORNERS[b] for b in range(4) if i >> b & 1]
                names.append("_".join(cs) if cs else "none")
            notes.append(f"! Missing {len(missing)} of 16 corner pieces: " + ", ".join(names[:6])
                         + (" ..." if len(names) > 6 else ""))
    cols = 4 if p.transition in {"BLEND", "HANDMADE"} else min(n, 8)
    rows = math.ceil(n / cols)
    lines.append(f"Atlas: {cols * tw} x {rows * th} px ({cols} x {rows} tiles)")
    lines.append(f"Neighbour copies around each tile: {worst} ring{'s' if worst > 1 else ''}")
    return {"jobs": jobs, "tw": tw, "th": th, "cols": cols, "rows": rows, "n": n,
            "text": "\n".join(lines + notes)}

def render_tile(scene, objs, rings, tw, th, path, period=None, center=(0.0, 0.0)):
    """Render the tile surrounded by copies of itself and keep the middle one."""
    p = scene.terrain
    Tx, Ty = period or (p.tile_size, p.tile_size)
    copy = bpy.data.collections.new("TS_TileCopy")
    for o in objs:
        copy.objects.link(o)
    empties = []
    lc = layer_collection_of(bpy.context.view_layer.layer_collection, p.subject)
    try:
        for i in range(-rings, rings + 1):
            for j in range(-rings, rings + 1):
                e = bpy.data.objects.new("TS_Copy", None)
                e.instance_type = "COLLECTION"
                e.instance_collection = copy
                e.location = (i * Tx, j * Ty, 0)
                scene.collection.objects.link(e)
                empties.append(e)
        if lc:
            lc.exclude = True
        n = 2 * rings + 1
        apply_camera(scene, tw * n, th * n, center[0] * get_ppm(p), center[1] * ground_px_per_m(p))
        img = render_array(scene, path)
        return img[rings * th:(rings + 1) * th, rings * tw:(rings + 1) * tw].copy()
    finally:
        if lc:
            lc.exclude = False
        for e in empties:
            bpy.data.objects.remove(e)
        bpy.data.collections.remove(copy)

def render_floor(context, res, base, name, tmp):
    scene = context.scene
    p = scene.terrain
    tw, th, cols, rows = res["tw"], res["th"], res["cols"], res["rows"]
    wm = context.window_manager
    jobs = res["jobs"]
    wm.progress_begin(0, len(jobs))
    rendered = {}
    try:
        for k, (label, v, _) in enumerate(jobs):
            objs = variant_objects(v)
            rings, _ = tile_rings(p, objs)
            folder = os.path.join(tmp or base, "tiles")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{name}_{safe(v.name)}.png")
            rendered[label] = render_tile(scene, objs, rings, tw, th, path)
            if not tmp:
                save_png(rendered[label], path)
            wm.progress_update(k + 1)
    finally:
        wm.progress_end()
        apply_camera(scene, 128, 128)

    cells = []
    if p.transition == "BLEND":
        A, B = rendered["A"], rendered["B"]
        for idx in range(16):
            bits = "".join("1" if idx >> b & 1 else "0" for b in range(4))
            m = blend_mask(p, bits, tw, th)[..., None]
            cells.append((f"{name}_{idx:02d}", bits, A * (1 - m) + B * m))
        tnames = [p.blend_a, p.blend_b]
    else:
        for label, v, bits in jobs:
            cells.append((v.name, bits, rendered[label]))
        tnames = [p.terrain_a_name, p.terrain_b_name]

    looked = pixel_look(p, [c[2] for c in cells], [p.transition == "PLAIN"] * len(cells),
                        protect_border=p.transition != "PLAIN")
    cells = [(c[0], c[1], im) for c, im in zip(cells, looked)]
    atlas = np.zeros((rows * th, cols * tw, 4), dtype=np.float32)
    tiles = []
    for i, (cname, bits, img) in enumerate(cells):
        c, r = i % cols, i // cols
        atlas[r * th:(r + 1) * th, c * tw:(c + 1) * tw] = img
        entry = {"name": cname, "column": c, "row": r}
        if bits:
            entry["corners"] = {CORNERS[b]: ("B" if bits[b] == "1" else "A") for b in range(4)}
            entry["corner_index"] = corner_index(bits)
        tiles.append(entry)
    atlas_name = f"{name}_tiles.png"
    save_png(atlas, os.path.join(base, atlas_name))
    data = {"type": "floor", "tool": f"Terrain Studio {VERSION}", "sprite": name,
            "art_style": style_dict(p), "tile_size_meters": p.tile_size,
            "tile_width": tw, "tile_height": th, "atlas": atlas_name,
            "columns": cols, "rows": rows, "transition_style": p.transition, "tiles": tiles}
    if p.transition != "PLAIN":
        data["terrains"] = {"A": tnames[0], "B": tnames[1]}
        data["corner_order"] = CORNERS
    return data

def turntable_reset(p):
    if p.turntable:
        p.turntable.rotation_euler = (0, 0, 0)
    if p.offset:
        p.offset.location = (0, 0, 0)
    bpy.context.view_layer.update()

# ---------------------------------------------------------------- buildings and rooms
def building_layers(p):
    if p.subject_type == "DECAL":
        return ["decal"]
    if p.subject_type == "PROP":
        L = ["prop"]
    elif p.subject_type == "ROOM":
        L = ["interior", "back_walls"] + (["front_walls"] if p.cutaway == "CUT" else [])
    elif p.enterable:
        L = ["interior", "back_walls", "front_walls", "roof"]
    else:
        L = ["building"]
    if p.subject_type == "PROP" and p.walkable and p.ground_shadow == "LAYER":
        return L
    if p.ground_shadow == "LAYER":
        L = ["shadow"] + L
    return L

def collection_parents(root):
    parent = {}
    for c in [root] + list(root.children_recursive):
        for ch in c.children:
            parent[ch] = c
    return parent

def classify(ob, root, parents):
    """('ROOF', None) | ('WALL', side or None) | ('OTHER', None)."""
    names = []
    o = ob
    while o:
        names.append(o.name)
        o = o.parent
    for c in ob.users_collection:
        while c and c != root:
            names.append(c.name)
            c = parents.get(c)
    for n in names:
        if n.startswith("TS_"):
            continue
        m = SIDE_RE.search(n)
        if m:
            s = m.group(1).upper()
            return "WALL", SIDE_WORDS.get(s, s)
        if ROOF_RE.search(n):
            return "ROOF", None
        if WALL_RE.search(n):
            return "WALL", None
    return "OTHER", None

def ground_points(pts):
    """Points near the ground: walls and posts, not roof overhangs."""
    near = pts[pts[:, 2] < pts[:, 2].min() + 0.3]
    return near if len(near) >= 3 else pts

def footprint_shape(p, pts):
    """Where the model meets the ground (pin at the origin): rectangle and convex outline."""
    T = p.tile_size
    g = ground_points(pts)
    lo, hi = g.min(0), g.max(0)
    cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    if p.snap_to_grid:
        fw = p.footprint_w or max(1, int(round((hi[0] - lo[0]) / T)))
        fd = p.footprint_d or max(1, int(round((hi[1] - lo[1]) / T)))
        hx, hy = fw * T / 2, fd * T / 2
    else:
        fw = fd = 0
        hx, hy = max((hi[0] - lo[0]) / 2, 0.01), max((hi[1] - lo[1]) / 2, 0.01)
    rect = [(cx - hx, cy - hy), (cx + hx, cy - hy), (cx + hx, cy + hy), (cx - hx, cy + hy)]
    hull = convex_hull(g[:, :2])
    if len(hull) < 3:
        hull = rect
    return {"fw": fw, "fd": fd, "hx": hx, "hy": hy, "rect": rect, "outline": hull,
            "size": (hi[0] - lo[0], hi[1] - lo[1])}

def collision_kind(p):
    t = p.subject_type
    if t == "DECAL" or (t == "PROP" and p.walkable):
        return "none"
    if t == "ROOM" or (t == "BUILDING" and p.enterable):
        return "area"
    return p.collision_shape.lower()

def is_front(side, angle_deg):
    nx, ny = SIDE_NORMAL[side]
    a = math.radians(angle_deg)
    return nx * math.sin(a) + ny * math.cos(a) < -1e-3

class BuildingRig:
    """Shows, hides and cuts parts of the model per view and layer; restores everything."""
    def __init__(self, scene, hx, hy):
        p = self.p = scene.terrain
        self.scene = scene
        self.objs = render_objects(p)
        self.saved = {o: (o.hide_render,) + tuple(getattr(o, a) for a in RAY_FLAGS) for o in self.objs}
        parents = collection_parents(p.subject)
        self.tags = {o: classify(o, p.subject, parents) for o in self.objs}
        self.mods, self.cutter, self.catcher = [], None, None
        # walls with no side in their name: side from where they sit
        turntable_reset_keep_pin(p)
        for o, (kind, side) in list(self.tags.items()):
            if kind == "WALL" and side is None:
                pts = world_points([o])
                if len(pts) == 0:
                    continue
                mx, my = pts[:, 0].mean(), pts[:, 1].mean()
                if abs(mx) / hx > abs(my) / hy:
                    side = "E" if mx > 0 else "W"
                else:
                    side = "N" if my > 0 else "S"
                self.tags[o] = ("WALL", side)
        if p.subject_type == "ROOM" and p.cutaway == "CUT":
            self._make_cutter()
        if p.ground_shadow != "NONE":
            self._make_catcher()

    def _make_cutter(self):
        import bmesh
        h = self.p.cut_height
        me = bpy.data.meshes.new("TS_Cutter")
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)          # closed box with outward normals
        s = 5000.0
        for v in bm.verts:
            v.co = Vector((v.co.x * 2 * s, v.co.y * 2 * s, h + (v.co.z + 0.5) * s))
        bm.to_mesh(me)
        bm.free()
        self.cutter = bpy.data.objects.new("TS_Cutter", me)
        self.scene.collection.objects.link(self.cutter)
        self.cutter.hide_render = True
        self.cutter.display_type = "WIRE"
        for o, (kind, side) in self.tags.items():
            if kind == "WALL" and o.type == "MESH":
                m = o.modifiers.new("TS_Cut", "BOOLEAN")
                m.operation, m.solver, m.object = "DIFFERENCE", "EXACT", self.cutter
                try:
                    m.use_hole_tolerant = True
                except AttributeError:
                    pass
                self.mods.append((o, m))

    def _make_catcher(self):
        me = bpy.data.meshes.new("TS_ShadowCatcher")
        s = 1000.0
        me.from_pydata([(-s, -s, -0.001), (s, -s, -0.001), (s, s, -0.001), (-s, s, -0.001)],
                       [], [(0, 1, 2, 3)])
        me.update()
        self.catcher = bpy.data.objects.new("TS_ShadowCatcher", me)
        self.scene.collection.objects.link(self.catcher)
        self.catcher.is_shadow_catcher = True
        self.catcher.hide_render = True

    def layer_of(self, o, angle):
        kind, side = self.tags[o]
        if kind == "ROOF":
            return "roof"
        if kind == "WALL":
            return "front_walls" if side and is_front(side, angle) else "back_walls"
        return "interior"

    def set_view(self, angle):
        """Turn the model and apply the room cutaway for this view."""
        p = self.p
        p.turntable.rotation_euler = (0, 0, math.radians(angle))
        room = p.subject_type == "ROOM"
        for o in self.objs:
            hidden = self.saved[o][0]
            layer = self.layer_of(o, angle)
            if room and layer == "roof":
                hidden = True
            if room and layer == "front_walls" and (p.cutaway == "HIDE" or o.type != "MESH"):
                hidden = True
            o.hide_render = hidden
        for o, m in self.mods:
            on = self.layer_of(o, angle) == "front_walls"
            m.show_render = m.show_viewport = on
        bpy.context.view_layer.update()

    def visible_objects(self):
        return [o for o in self.objs if not o.hide_render]

    def is_ghost(self, o, angle, layer):
        """Parts that the player can make disappear (front walls, roof) are left out of the
        light entirely while other layers render, so nothing behind them stays dark."""
        p = self.p
        if layer == "shadow":
            return False
        mine = self.layer_of(o, angle)
        if mine == layer or not (p.enterable or p.subject_type == "ROOM"):
            return False
        if mine == "front_walls":
            return True
        return mine == "roof" and p.interior_lit

    def set_layer(self, layer, angle):
        p = self.p
        single = layer in SINGLE_LAYERS
        for o in self.objs:
            mine = single or (layer != "shadow" and self.layer_of(o, angle) == layer)
            ghost = self.is_ghost(o, angle, layer)
            o.visible_camera = mine
            for a in RAY_FLAGS[1:]:
                setattr(o, a, not ghost)
        if self.catcher:
            lowest = layer if single else "interior"
            self.catcher.hide_render = not (layer == "shadow" or
                                            (p.ground_shadow == "BAKED" and layer == lowest))

    def restore(self):
        for o, vals in self.saved.items():
            try:
                o.hide_render = vals[0]
                for a, v in zip(RAY_FLAGS, vals[1:]):
                    setattr(o, a, v)
            except ReferenceError:
                pass
        for o, m in self.mods:
            try:
                o.modifiers.remove(m)
            except (ReferenceError, RuntimeError):
                pass
        for ob in (self.cutter, self.catcher):
            if ob:
                me = ob.data
                bpy.data.objects.remove(ob)
                bpy.data.meshes.remove(me)
        self.mods, self.cutter, self.catcher = [], None, None
        if self.p.turntable:
            self.p.turntable.rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()

def turntable_reset_keep_pin(p):
    if p.turntable:
        p.turntable.rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()

def analyze_building(scene):
    p = scene.terrain
    pin = apply_pin(scene)
    turntable_reset_keep_pin(p)
    objs = render_objects(p)
    pts0 = world_points(objs)
    if len(pts0) == 0:
        raise RuntimeError("No visible geometry to capture")
    fp = footprint_shape(p, pts0)
    views = view_list(p)
    layers = building_layers(p)
    notes = []
    if p.ground_shadow != "NONE" and p.engine != "CYCLES":
        notes.append("! Ground shadows need the Cycles renderer")
    rig = BuildingRig(scene, fp["hx"], fp["hy"])
    xs, ys = [], []
    walls_found = {"front": False, "roof": False}
    try:
        for d in views:
            a = view_angle(d)
            rig.set_view(a)
            pts = world_points(rig.visible_objects())
            if len(pts) == 0:
                continue
            sx, sy = project(p, pts)
            xs += [sx.min(), sx.max()]
            ys += [sy.min(), sy.max()]
            if p.ground_shadow != "NONE":
                sx, sy = project(p, shadow_points(p, pts))
                xs += [sx.min(), sx.max()]
                ys += [sy.min(), sy.max()]
            for o in rig.objs:
                lay = rig.layer_of(o, a)
                if lay == "front_walls":
                    walls_found["front"] = True
                if lay == "roof":
                    walls_found["roof"] = True
        tags = dict(rig.tags)
    finally:
        rig.restore()
    if not xs:
        raise RuntimeError("Nothing visible in any view")
    pad = p.padding
    left, right = math.floor(min(xs)) - pad, math.ceil(max(xs)) + pad
    bottom, top = math.floor(min(ys)) - pad, math.ceil(max(ys)) + pad
    w, h = right - left, top - bottom
    px, py = -left, top                      # pin pixel, from the top-left corner

    if (p.enterable or p.subject_type == "ROOM") and not walls_found["front"]:
        notes.append("! No walls found. Name them Wall_N, Wall_E, Wall_S, Wall_W")
    if p.subject_type == "BUILDING" and p.enterable and not walls_found["roof"]:
        notes.append("Note: no roof found (name it 'Roof')")
    if abs(pts0[:, 2].min()) > 0.05 and p.pin_mode == "ORIGIN":
        notes.append(f"Note: lowest point is {pts0[:, 2].min():.2f} m from the ground")
    tw, th, _, _ = tile_px(p)
    if w > 16384 or len(views) * h > 16384:
        notes.append("! Sheet over 16384 px. Lower the Art Resolution")
    size = pts0.max(0) - pts0.min(0)
    if p.snap_to_grid:
        fp_line = (f"Footprint: {fp['fw']} x {fp['fd']} tiles "
                   f"({fp['fw'] * p.tile_size:g} x {fp['fd'] * p.tile_size:g} m)")
    else:
        fp_line = f"Base: {fp['size'][0]:.2f} x {fp['size'][1]:.2f} m"
    ck = collision_kind(p)
    fp_line += {"none": ", no collision", "area": ", inside area",
                "outline": f", outline collision ({len(fp['outline'])} points)",
                "rect": ", rectangle collision"}[ck]
    lines = [f"Model: {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} m (W x D x H)",
             fp_line,
             f"1 m tall = {wall_px_per_m(p):.1f} px on screen",
             f"Frame: {w} x {h} px, anchor at ({px}, {py})",
             f"Views: {', '.join(views)}",
             f"Layers: {', '.join(layers)}",
             f"Each sheet: {w} x {h * len(views)} px"]
    return {"w": w, "h": h, "px": px, "py": py, "fp": fp, "views": views,
            "layers": layers, "text": "\n".join(lines + notes), "tags": tags}

def godot_poly(p, poly, angle):
    """Ground points (meters, pin at origin) turned to a view -> Godot pixels (y down)."""
    a = math.radians(angle)
    gy = ground_px_per_m(p)
    out = []
    for x, y in poly:
        rx = x * math.cos(a) - y * math.sin(a)
        ry = x * math.sin(a) + y * math.cos(a)
        out.append([round(rx * get_ppm(p), 3), round(-ry * gy, 3)])
    return out

def render_building(context, res, base, name, tmp):
    scene = context.scene
    p = scene.terrain
    w, h, px, py = res["w"], res["h"], res["px"], res["py"]
    views, layers, fp = res["views"], res["layers"], res["fp"]
    apply_pin(scene)
    rig = BuildingRig(scene, fp["hx"], fp["hy"])
    sheets = {L: np.zeros((h * len(views), w, 4), dtype=np.float32) for L in layers}
    wm = context.window_manager
    wm.progress_begin(0, len(views) * len(layers))
    done = 0
    try:
        apply_camera(scene, w, h, w / 2 - px, py - h / 2)
        for row, d in enumerate(views):
            a = view_angle(d)
            rig.set_view(a)
            for L in layers:
                rig.set_layer(L, a)
                folder = os.path.join(tmp or base, L)
                os.makedirs(folder, exist_ok=True)
                fpath = os.path.join(folder, f"{name}_{L}_{d}.png")
                img = render_array(scene, fpath)
                if L != "shadow" and p.sharp_edges and int(p.supersample) > 1:
                    img = sharpen_alpha(img)
                if not tmp:
                    save_png(img, fpath)
                sheets[L][row * h:(row + 1) * h] = img
                done += 1
                wm.progress_update(done)
    finally:
        rig.restore()
        wm.progress_end()

    colour_layers = [L for L in layers if L != "shadow"]
    for L, im in zip(colour_layers, pixel_look(p, [sheets[L] for L in colour_layers],
                                               [False] * len(colour_layers))):
        sheets[L] = im
    gy = ground_px_per_m(p)
    sort_shift = p.sort_offset * gy
    ck = collision_kind(p)
    shape = fp["outline"] if ck == "outline" else fp["rect"]
    per_view = []
    for d in views:
        poly = godot_poly(p, shape, view_angle(d))
        ys = [c[1] for c in poly]
        per_view.append({"view": d, "footprint": poly,
                         "front_line": round(max(ys) - sort_shift, 3),
                         "back_line": round(min(ys) - sort_shift, 3)})
    flat = p.subject_type == "DECAL" or (p.subject_type == "PROP" and p.walkable)
    layer_data = {}
    for L in layers:
        sheet_name = f"{name}_{L}_sheet.png"
        save_png(sheets[L], os.path.join(base, sheet_name))
        if L in {"shadow", "interior", "decal"} or flat:
            sort, z = None, -1
        elif L == "back_walls":
            sort, z = "back_line", 0
        else:
            sort, z = "front_line", 0
        entry = {"sheet": sheet_name, "rows": len(views), "z_index": z, "y_sort": sort is not None,
                 "per_view": []}
        for v in per_view:
            sy = v[sort] if sort else 0.0
            entry["per_view"].append({"position": [0, round(sy, 3)],
                                      "offset": [-px, round(-py - sy, 3)]})
        layer_data[L] = entry
    return {"type": p.subject_type.lower(),
            "tool": f"Terrain Studio {VERSION}", "sprite": name, "art_style": style_dict(p),
            "enterable": ck == "area", "walkable": flat, "collision": ck,
            "views": views, "frame_width": w, "frame_height": h, "anchor_pixel": [px, py],
            "tile_size_meters": p.tile_size, "tile_width": tile_px(p)[0],
            "tile_height": tile_px(p)[1], "footprint_tiles": [fp["fw"], fp["fd"]],
            "per_view": per_view, "layers": layer_data,
            "layer_draw_order": layers}

# ---------------------------------------------------------------- items (one per collection)
def item_list(p):
    """(name, variant) for each item to capture; the whole file is one item without collections."""
    if any(v.kind == "COLLECTION" for v in p.variants):
        return [(v.name, v) for v in p.variants if v.enabled]
    return [(p.sprite_name, None)]

class Isolate:
    """Hide everything except one item while it is measured and rendered."""
    def __init__(self, p, v):
        self.saved = {o: o.hide_render for o in p.subject.all_objects if o.type in GEO_TYPES}
        if v is not None:
            keep = set(variant_objects(v))
            for o in self.saved:
                if o not in keep:
                    o.hide_render = True
        bpy.context.view_layer.update()

    def restore(self):
        for o, h in self.saved.items():
            try:
                o.hide_render = h
            except ReferenceError:
                pass
        bpy.context.view_layer.update()

def set_item_pin(scene):
    """Pin the current (visible) item at the centre of its base."""
    p = scene.terrain
    turntable_reset(p)
    pts = world_points(render_objects(p))
    if len(pts) == 0:
        raise RuntimeError("No visible geometry to capture")
    g = ground_points(pts)
    lo, hi = g.min(0), g.max(0)
    p.pin_center = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2])

def analyze_items(scene):
    p = scene.terrain
    items = item_list(p)
    if not items:
        raise RuntimeError("Tick at least one item")
    texts, results = [], []
    for name, v in items:
        iso = Isolate(p, v)
        try:
            set_item_pin(scene)
            res = analyze_building(scene)
        finally:
            iso.restore()
        res["item"] = (name, v)
        results.append(res)
        lines = res["text"].split("\n")
        keep = [l for l in lines if l.startswith(("Base", "Footprint", "Frame", "!", "Note"))]
        texts.append(f"[{name}]  " + "  |  ".join(keep[:2]) + "".join("\n" + l for l in keep[2:]))
    head = [f"Items: {len(items)}   Views: {', '.join(view_list(p))}",
            f"Layers: {', '.join(building_layers(p))}"]
    return {"items": results, "text": "\n".join(head + texts)}

def render_items(context, res, base):
    scene = context.scene
    p = scene.terrain
    written = []
    for r in res["items"]:
        name, v = r["item"]
        iso = Isolate(p, v)
        tmp = None if p.save_frames else tempfile.mkdtemp()
        try:
            set_item_pin(scene)
            data = render_building(context, r, base, safe(name), tmp)
        finally:
            iso.restore()
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        with open(os.path.join(base, f"{safe(name)}_terrain_data.json"), "w") as fh:
            json.dump(data, fh, indent=2)
        written.append(safe(name))
    return written

# ---------------------------------------------------------------- ground textures
def ground_area(objs):
    """The repeat area is the biggest flat object (the ground plane), so pebbles or grass
    poking over its edge don't change the size."""
    best = None
    for o in objs:
        if o.hide_render or o.type not in GEO_TYPES:
            continue
        pts = world_points([o])
        if len(pts) < 3:
            continue
        lo, hi = pts.min(0), pts.max(0)
        area = (hi[0] - lo[0]) * (hi[1] - lo[1])
        if best is None or area > best[0]:
            best = (area, lo, hi)
    return best[1], best[2]

def analyze_ground(scene):
    p = scene.terrain
    turntable_reset(p)
    ppm, gpx = get_ppm(p), ground_px_per_m(p)
    jobs, lines, notes = [], [], []
    for name, v in item_list(p):
        iso = Isolate(p, v)
        try:
            objs = render_objects(p)
            pts = world_points(objs)
        finally:
            iso.restore()
        if len(pts) == 0:
            notes.append(f"! '{name}' has no visible geometry")
            continue
        lo, hi = ground_area(objs)
        W, D = hi[0] - lo[0], hi[1] - lo[1]
        wpx, hpx = int(round(W * ppm)), int(round(D * gpx))
        if wpx < 8 or hpx < 8:
            notes.append(f"! '{name}' is too small ({W:.2f} x {D:.2f} m)")
            continue
        jobs.append({"name": name, "v": v, "objs": objs, "cx": (lo[0] + hi[0]) / 2,
                     "cy": (lo[1] + hi[1]) / 2, "W": W, "D": D, "wpx": wpx, "hpx": hpx})
        lines.append(f"{name}: {W:.2f} x {D:.2f} m -> {wpx} x {hpx} px")
        big = max(wpx, hpx) * int(p.supersample) * (3 if p.ground_wrap == "COPIES" else 1)
        if big > 16384:
            notes.append(f"! '{name}' renders at {big} px. Lower Supersample or the area size")
    if not jobs:
        raise RuntimeError("Nothing to capture. Model a ground plane at Z = 0")
    head = [f"Ground textures: {len(jobs)}  (repeat every {jobs[0]['W']:.1f} m)"]
    if p.ground_wrap == "STITCH":
        head.append("Edges: stitched where they look most alike")
    return {"jobs": jobs, "text": "\n".join(head + lines + notes)}

def render_ground(context, res, base, name, tmp):
    scene = context.scene
    p = scene.terrain
    ppm, gpx = get_ppm(p), ground_px_per_m(p)
    wm = context.window_manager
    wm.progress_begin(0, len(res["jobs"]))
    imgs = []
    try:
        for k, j in enumerate(res["jobs"]):
            path = os.path.join(tmp or base, f"_raw_{safe(j['name'])}.png")
            iso = Isolate(p, j["v"])
            try:
                if p.ground_wrap == "COPIES":
                    objs = render_objects(p)
                    img = render_tile(scene, objs, 1, j["wpx"], j["hpx"], path,
                                      period=(j["wpx"] / ppm, j["hpx"] / gpx),
                                      center=(j["cx"], j["cy"]))
                else:
                    apply_camera(scene, j["wpx"], j["hpx"], j["cx"] * ppm, j["cy"] * gpx)
                    img = render_array(scene, path)
            finally:
                iso.restore()
            if not tmp and os.path.isfile(path):
                os.remove(path)
            img[..., 3] = 1.0
            if p.even_out > 0:
                img = even_out(img, p.even_out * ppm / 2, wrap=p.ground_wrap == "COPIES")
            if p.ground_wrap == "STITCH":
                img = make_seamless([img])[0]
            imgs.append(img)
            wm.progress_update(k + 1)
    finally:
        wm.progress_end()
        apply_camera(scene, 128, 128)
    imgs = pixel_look(p, imgs, [True] * len(imgs))
    grounds = []
    for j, img in zip(res["jobs"], imgs):
        fname = f"{safe(j['name'])}.png"
        save_png(img, os.path.join(base, fname))
        grounds.append({"name": j["name"], "texture": fname, "width_px": j["wpx"],
                        "height_px": j["hpx"], "repeat_meters": [round(j["W"], 3), round(j["D"], 3)]})
    return {"type": "ground", "tool": f"Terrain Studio {VERSION}", "sprite": name,
            "art_style": style_dict(p), "grounds": grounds}

# ---------------------------------------------------------------- analysis and render entry points
def analyze(scene):
    p = scene.terrain
    studio_ready(scene)
    if not p.turntable or not p.subject:
        raise RuntimeError("No model loaded. Click 'Import Model'")
    apply_light(scene)
    apply_engine(scene)
    if p.subject_type == "FLOOR":
        turntable_reset(p)
        res = analyze_floor(scene)
    elif p.subject_type == "GROUND":
        res = analyze_ground(scene)
    elif p.subject_type in {"PROP", "DECAL"}:
        res = analyze_items(scene)
    else:
        res = analyze_building(scene)
    warn = style_warning(p)
    if warn:
        res["text"] += "\n" + warn
    return res

def run_analysis(scene):
    p = scene.terrain
    try:
        res = analyze(scene)
    except RuntimeError as e:
        p.info = "! " + str(e)
        raise
    p.info = res["text"]
    return res

def render_all(context):
    scene = context.scene
    p = scene.terrain
    res = run_analysis(scene)
    name = safe(p.sprite_name)
    base = os.path.join(bpy.path.abspath(p.output_dir), name)
    os.makedirs(base, exist_ok=True)
    tmp = None if p.save_frames else tempfile.mkdtemp()
    old_path, old_frame = scene.render.filepath, scene.frame_current
    try:
        if p.subject_type in {"PROP", "DECAL"}:
            render_items(context, res, base)
            data = None
        elif p.subject_type == "FLOOR":
            data = render_floor(context, res, base, name, tmp)
        elif p.subject_type == "GROUND":
            data = render_ground(context, res, base, name, tmp)
        else:
            data = render_building(context, res, base, name, tmp)
        if data is not None:
            with open(os.path.join(base, f"{name}_terrain_data.json"), "w") as fh:
                json.dump(data, fh, indent=2)
    finally:
        scene.render.filepath = old_path
        scene.frame_set(old_frame)
        if p.subject_type in {"FLOOR", "GROUND", "PROP", "DECAL"}:
            turntable_reset(p)
        else:
            apply_pin(scene)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return base

# ---------------------------------------------------------------- properties
def mark_stale(self, context):
    self.info = "Settings changed. Click 'Analyze' to update the numbers."

def on_style(self, context):
    mark_stale(self, context)
    sc = context.scene
    if sc.name == SCENE_NAME and sc.camera and sc.camera.name == "TerrainCam":
        apply_light(sc)
        apply_camera(sc, 128, 128)

class TerrainVariant(bpy.types.PropertyGroup):
    ref: bpy.props.StringProperty()
    kind: bpy.props.StringProperty()
    corners: bpy.props.StringProperty(default="0000")
    enabled: bpy.props.BoolProperty(name="Capture", default=True, update=mark_stale,
                                    description="Render this tile into the atlas")

class TerrainProps(bpy.types.PropertyGroup):
    subject: bpy.props.PointerProperty(type=bpy.types.Collection)
    turntable: bpy.props.PointerProperty(type=bpy.types.Object)
    offset: bpy.props.PointerProperty(type=bpy.types.Object)
    variants: bpy.props.CollectionProperty(type=TerrainVariant)
    pin_center: bpy.props.FloatVectorProperty(size=3)
    info: bpy.props.StringProperty()

    # art style (shared with Sprite Studio through the art style file)
    style_file: bpy.props.StringProperty(
        name="Art Style File", subtype="FILE_PATH", options=PATH_OPTS, default="//art_style.json",
        description="The shared art_style.json. Sprite Studio and Terrain Studio both read it, "
                    "so characters and terrain always match")
    art_res: bpy.props.EnumProperty(
        name="Art Resolution", items=ART_LEVELS, default="32", update=on_style,
        description="How many pixels 1 real meter takes up. Use one value for the whole game")
    custom_ppm: bpy.props.FloatProperty(
        name="Pixels per Meter", default=48, min=1, update=on_style,
        description="Your own pixels-per-meter value")
    tilt: bpy.props.FloatProperty(
        name="Camera Tilt (90 = straight down)", default=45, min=20, max=90, update=on_style,
        description="Lower = you see more of the front of walls and less of roofs. "
                    "With Square floors, the floor stays square at any tilt")
    floor_shape: bpy.props.EnumProperty(
        name="Floor Shape", items=FLOOR_SHAPES, default="SQUARE", update=on_style,
        description="How the ground looks on screen")
    sun_strength: bpy.props.FloatProperty(
        name="Sun Strength", default=2.2, min=0, max=20, update=on_style,
        description="Brightness of the sun light. Higher = brighter lit sides and darker shadows")
    sun_elevation: bpy.props.FloatProperty(
        name="Sun Height (degrees)", default=45, min=20, max=90, update=on_style,
        description="How high the sun is. Lower = longer shadows")
    sun_direction: bpy.props.FloatProperty(
        name="Sun Direction (degrees)", default=-35, min=-180, max=180, update=on_style,
        description="Which way the sun shines from, turning around the scene. "
                    "Changes which side of things is lit")
    ambient: bpy.props.FloatProperty(
        name="Ambient Light", default=0.4, min=0, max=5, update=on_style,
        description="Soft light from all around. Higher = lighter shadows")

    # subject
    subject_type: bpy.props.EnumProperty(name="What to Capture", items=SUBJECTS, default="GROUND",
                                         update=mark_stale)
    model_path: bpy.props.StringProperty(name="Model File", subtype="FILE_PATH", options=PATH_OPTS,
                                         description="The .blend file with your floor tiles, "
                                                     "building or room")

    # floor
    tile_size: bpy.props.FloatProperty(
        name="Tile Size (meters)", default=1.0, min=0.1, max=32, update=mark_stale,
        description="Width of one floor tile in meters. Also the grid footprints snap to")
    transition: bpy.props.EnumProperty(name="Transition Style", items=TRANSITIONS, default="PLAIN",
                                       update=mark_stale,
                                       description="How tiles of two ground types meet")
    blend_a: bpy.props.StringProperty(name="Ground A", update=mark_stale,
                                      description="The tile used for the 'A' corners")
    blend_b: bpy.props.StringProperty(name="Ground B", update=mark_stale,
                                      description="The tile used for the 'B' corners")
    edge_roughness: bpy.props.FloatProperty(
        name="Edge Roughness", default=0.4, min=0, max=1, update=mark_stale,
        description="0 = smooth straight boundary between the two ground types. "
                    "1 = very wavy, natural boundary")
    edge_wobble_size: bpy.props.FloatProperty(
        name="Edge Wobble Size (meters)", default=0.25, min=0.02, max=8, update=mark_stale,
        description="Size of the bumps along the boundary. Smaller = finer, more jagged wobble")
    edge_softness: bpy.props.FloatProperty(
        name="Edge Softness (pixels)", default=0, min=0, max=16, update=mark_stale,
        description="0 = hard pixel-art edge. Higher = the two grounds fade into each other "
                    "over this many pixels")
    terrain_a_name: bpy.props.StringProperty(
        name="Ground A Name", default="Ground A",
        description="Name Godot shows for the 'A' terrain (hand-made pieces)")
    terrain_b_name: bpy.props.StringProperty(
        name="Ground B Name", default="Ground B",
        description="Name Godot shows for the 'B' terrain (hand-made pieces)")

    # ground texture
    ground_wrap: bpy.props.EnumProperty(
        name="Make Edges Match", items=WRAPS, default="STITCH", update=mark_stale,
        description="How the captured area is made to repeat without a visible edge")
    even_out: bpy.props.FloatProperty(
        name="Even Out Brightness (meters)", default=5.0, min=0, max=100, update=mark_stale,
        description="0 = off. Removes brightness changes bigger than this (e.g. a darker corner "
                    "in a photo), so repeats are harder to spot. Try half the area size")

    # props, decals, buildings and rooms
    view_count: bpy.props.EnumProperty(
        name="Views", items=VIEW_COUNTS, default="4", update=mark_stale,
        description="How many turned versions to render. In Godot you pick one per placed object")
    walkable: bpy.props.BoolProperty(
        name="Walkable (stairs, bridges, rugs)", default=False, update=mark_stale,
        description="On: no collision, and always drawn under characters, so players walk on it")
    collision_shape: bpy.props.EnumProperty(
        name="Collision", items=COLLISIONS, default="OUTLINE", update=mark_stale,
        description="The shape characters bump into. It follows the base, not the whole sprite, "
                    "so characters can walk behind tall things")
    snap_to_grid: bpy.props.BoolProperty(
        name="Snap Footprint to Tile Grid", default=False, update=mark_stale,
        description="On: the footprint is rounded to whole tiles (Tile Size). "
                    "Off: the footprint is the real size of the base")
    enterable: bpy.props.BoolProperty(
        name="Enterable (players walk inside)", default=False, update=mark_stale,
        description="On: the interior, back walls, front walls and roof are saved as separate "
                    "layers, so Godot can hide the roof and fade the front walls when the player "
                    "walks in. Off: one simple sprite per view")
    interior_lit: bpy.props.BoolProperty(
        name="Light Interior as if Roofless", default=True, update=mark_stale,
        description="On: the roof casts no shadow inside, so the interior is easy to see when "
                    "the roof is hidden. Off: the interior is shaded by the roof")
    cutaway: bpy.props.EnumProperty(name="Cutaway", items=CUTAWAYS, default="CUT", update=mark_stale,
                                    description="What happens to walls between the camera and the room")
    cut_height: bpy.props.FloatProperty(
        name="Cut Height (meters)", default=0.5, min=0.01, max=10, update=mark_stale,
        description="How tall the front wall stubs are after the cut")
    ground_shadow: bpy.props.EnumProperty(name="Ground Shadow", items=SHADOWS, default="NONE",
                                          update=mark_stale,
                                          description="Shadow the structure casts on the ground")
    pin_mode: bpy.props.EnumProperty(name="Anchor", items=PIN_MODES, default="FOOTPRINT",
                                     update=mark_stale,
                                     description="The point that becomes the building's position "
                                                 "in Godot")
    footprint_w: bpy.props.IntProperty(
        name="Footprint Width (tiles)", default=0, min=0, max=256, update=mark_stale,
        description="0 = measured from the model. Size east-west in tiles, used for collision "
                    "and sorting")
    footprint_d: bpy.props.IntProperty(
        name="Footprint Depth (tiles)", default=0, min=0, max=256, update=mark_stale,
        description="0 = measured from the model. Size north-south in tiles, used for collision "
                    "and sorting")
    sort_offset: bpy.props.FloatProperty(
        name="Y-Sort Line Offset (meters)", default=0, min=-20, max=20, update=mark_stale,
        description="Moves the line where characters switch from in front to behind. "
                    "Positive = toward the back of the building")
    padding: bpy.props.IntProperty(
        name="Frame Padding (pixels)", default=1, min=0, max=64, update=mark_stale,
        description="Empty pixels kept around the structure on every side")

    # pixel art look
    supersample: bpy.props.EnumProperty(
        name="Supersample", items=SUPERSAMPLES, default="2", update=mark_stale,
        description="Render bigger and average down, so each pixel is the average of its area "
                    "instead of one random speck of texture")
    color_mode: bpy.props.EnumProperty(name="Colours", items=COLOR_MODES, default="OFF",
                                       update=mark_stale,
                                       description="Limit the colours for a pixel-art look")
    color_count: bpy.props.IntProperty(
        name="Number of Colours", default=24, min=2, max=256, update=mark_stale,
        description="How many colours each render may use (Limit Colours), or how many to pick "
                    "when making a palette from a photo")
    clean_strays: bpy.props.BoolProperty(
        name="Clean Stray Pixels", default=True, update=mark_stale,
        description="Replace single pixels that match none of their neighbours. Classic pixel-art "
                    "cleanup; removes speckle")
    palette_hex: bpy.props.StringProperty(name="Palette", default="", update=mark_stale,
                                          description="The shared palette (saved in the art style file)")
    palette_source: bpy.props.StringProperty(
        name="Palette Image", subtype="FILE_PATH", options=PATH_OPTS,
        description="An image to take the palette from: a palette PNG (e.g. from Lospec) uses its "
                    "exact colours; a photo or render is reduced to Number of Colours")

    # texture tools
    tex_path: bpy.props.StringProperty(
        name="Texture", subtype="FILE_PATH", options=PATH_OPTS,
        description="A downloaded texture to make seamless (pick the colour map)")
    tex_matching: bpy.props.BoolProperty(
        name="Also Fix Matching Maps", default=True,
        description="Also fix the normal, roughness, AO and other maps of the same set "
                    "(same name, different map word), with exactly the same cut")
    tex_even_out: bpy.props.FloatProperty(
        name="Even Out Brightness", default=0.25, min=0, max=1, subtype="FACTOR",
        description="0 = off. Removes lighting differences across the photo bigger than this part "
                    "of the image (0.25 = a quarter). Only the colour map is changed")
    tex_band: bpy.props.FloatProperty(
        name="Stitch Area", default=0.2, min=0.05, max=0.45, subtype="FACTOR",
        description="How much of the image (from the middle) the stitch may use to hide the seam. "
                    "Bigger finds better cuts but replaces more of the picture")

    # render
    engine: bpy.props.EnumProperty(name="Renderer", items=ENGINES, default="CYCLES",
                                   update=mark_stale)
    samples: bpy.props.IntProperty(
        name="Render Quality (samples)", default=64, min=1, max=4096,
        description="Cycles samples per pixel. Higher = less grainy, slower")
    denoise: bpy.props.BoolProperty(
        name="Remove Grain (denoise)", default=False,
        description="Smooths Cycles grain. Can blur small pixel-art details")
    sharp_edges: bpy.props.BoolProperty(
        name="Sharp Pixel Edges (no smoothing)", default=True,
        description="On: every pixel is fully one surface, no soft blending at edges. "
                    "Best for pixel art and seamless tiles")
    sprite_name: bpy.props.StringProperty(name="Name", default="terrain",
                                          description="Used for the output folder and file names")
    output_dir: bpy.props.StringProperty(name="Save To Folder", subtype="DIR_PATH", options=PATH_OPTS,
                                         default="//terrain/",
                                         description="Where the PNGs and JSON are saved")
    save_frames: bpy.props.BoolProperty(
        name="Also Save Individual Images", default=False,
        description="Also save every single tile, view and layer as its own PNG")

# ---------------------------------------------------------------- operators
class TERRAIN_OT_setup(bpy.types.Operator):
    bl_idname, bl_label = "terrain.setup", "Set Up / Go To Terrain Studio"
    bl_description = "Create the Terrain Studio scene (camera, sun, world) or switch to it"
    def execute(self, context):
        setup_studio(context)
        return {"FINISHED"}

class TERRAIN_OT_style_load(bpy.types.Operator):
    bl_idname, bl_label = "terrain.style_load", "Load"
    bl_description = "Read the art style file and use its resolution, tilt, floor shape and light"
    def execute(self, context):
        p = context.scene.terrain
        path = bpy.path.abspath(p.style_file)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Art style file not found")
            return {"CANCELLED"}
        try:
            apply_style(p, read_style(path))
        except Exception as e:
            self.report({"ERROR"}, f"Could not read the art style file: {e}")
            return {"CANCELLED"}
        self.report({"INFO"}, "Art style loaded")
        return {"FINISHED"}

class TERRAIN_OT_style_save(bpy.types.Operator):
    bl_idname, bl_label = "terrain.style_save", "Save"
    bl_description = "Write the current resolution, tilt, floor shape and light to the art style file"
    def execute(self, context):
        p = context.scene.terrain
        if not p.style_file or (not bpy.data.filepath and p.style_file.startswith("//")):
            self.report({"ERROR"}, "Save this studio .blend first, or choose a full file path")
            return {"CANCELLED"}
        path = bpy.path.abspath(p.style_file)
        write_style(p, path)
        mark_stale(p, context)
        self.report({"INFO"}, f"Art style saved to {path}")
        return {"FINISHED"}

class TERRAIN_OT_import(bpy.types.Operator):
    bl_idname, bl_label = "terrain.import_model", "Import Model"
    bl_description = "Load the model file into the studio (replaces the current model)"
    def execute(self, context):
        sc = context.scene
        path = bpy.path.abspath(sc.terrain.model_path)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Choose a .blend model file first")
            return {"CANCELLED"}
        try:
            studio_ready(sc)
            import_model(sc, path)
            run_analysis(sc)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"} if not sc.terrain.turntable else {"FINISHED"}
        return {"FINISHED"}

class TERRAIN_OT_analyze(bpy.types.Operator):
    bl_idname, bl_label = "terrain.analyze", "Analyze"
    bl_description = "Measure the model and show the sizes and any problems before rendering"
    def execute(self, context):
        try:
            run_analysis(context.scene)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}

class TERRAIN_OT_render(bpy.types.Operator):
    bl_idname, bl_label = "terrain.render", "Render"
    bl_description = "Render the tiles or views and save the PNGs and JSON"
    def execute(self, context):
        p = context.scene.terrain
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

class TERRAIN_OT_make_seamless(bpy.types.Operator):
    bl_idname, bl_label = "terrain.make_seamless", "Make Texture Seamless"
    bl_description = ("Save a copy of the texture (and its matching maps) that repeats with no "
                      "visible edge, next to the original as <name>_seamless.png")
    def execute(self, context):
        p = context.scene.terrain
        path = bpy.path.abspath(p.tex_path)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Choose a texture image first")
            return {"CANCELLED"}
        try:
            written, skipped = make_texture_seamless(p, path)
        except (RuntimeError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        msg = "Made seamless: " + ", ".join(os.path.basename(w) for w in written)
        if skipped:
            msg += ". Skipped (different size): " + ", ".join(skipped)
        self.report({"INFO"}, msg)
        return {"FINISHED"}

class TERRAIN_OT_palette(bpy.types.Operator):
    bl_idname, bl_label = "terrain.make_palette", "Make Palette From Image"
    bl_description = ("Take the palette from the Palette Image. Click Save (Art Style) afterwards "
                      "to share it")
    def execute(self, context):
        p = context.scene.terrain
        path = bpy.path.abspath(p.palette_source)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Choose a Palette Image first")
            return {"CANCELLED"}
        try:
            p.palette_hex = palette_from_image(path, p.color_count)
        except (RuntimeError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Palette: {len(palette_list(p))} colours. Click Save to share it")
        return {"FINISHED"}

class TERRAIN_OT_palette_clear(bpy.types.Operator):
    bl_idname, bl_label = "terrain.clear_palette", "Clear"
    bl_description = "Forget the palette"
    def execute(self, context):
        context.scene.terrain.palette_hex = ""
        return {"FINISHED"}

class TERRAIN_OT_select(bpy.types.Operator):
    bl_idname, bl_label = "terrain.select_tiles", "Select"
    bl_description = "Tick or untick every item"
    select: bpy.props.BoolProperty()
    def execute(self, context):
        for v in context.scene.terrain.variants:
            v.enabled = self.select
        return {"FINISHED"}

class TERRAIN_PT_panel(bpy.types.Panel):
    bl_label, bl_idname = "Terrain Studio", "TERRAIN_PT_panel"
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Terrain"

    def draw(self, context):
        L, sc = self.layout, context.scene
        p = sc.terrain
        b = L.box()
        b.label(text="Studio")
        b.operator("terrain.setup")
        b = L.box()
        b.label(text="Texture Tools")
        b.prop(p, "tex_path", text="")
        b.prop(p, "tex_matching")
        b.prop(p, "tex_even_out")
        b.prop(p, "tex_band")
        b.operator("terrain.make_seamless", icon="TEXTURE")
        if sc.name != SCENE_NAME:
            b.label(text="Rendering needs the Terrain Studio scene", icon="INFO")
            return

        b = L.box()
        b.label(text="Art Style (same for the whole game)")
        b.prop(p, "style_file", text="")
        r = b.row(align=True)
        r.operator("terrain.style_load", icon="IMPORT")
        r.operator("terrain.style_save", icon="EXPORT")
        b.prop(p, "art_res")
        if p.art_res == "CUSTOM":
            b.prop(p, "custom_ppm")
        b.prop(p, "tilt")
        b.prop(p, "floor_shape")
        b.label(text=f"1 m wall = {wall_px_per_m(p):.1f} px tall")
        b.prop(p, "sun_strength")
        b.prop(p, "sun_elevation")
        b.prop(p, "sun_direction")
        b.prop(p, "ambient")

        b = L.box()
        b.label(text="Model")
        b.prop(p, "subject_type")
        b.prop(p, "model_path", text="")
        b.operator("terrain.import_model")
        t = p.subject_type
        if t in {"FLOOR"} or p.snap_to_grid and t in {"PROP", "BUILDING", "ROOM"}:
            b.prop(p, "tile_size")

        def item_ticks(box, label):
            if any(v.kind == "COLLECTION" for v in p.variants):
                box.label(text=label)
                r = box.row(align=True)
                r.operator("terrain.select_tiles", text="All").select = True
                r.operator("terrain.select_tiles", text="None").select = False
                for v in p.variants:
                    box.prop(v, "enabled", text=v.name)

        if t == "GROUND":
            b = L.box()
            b.label(text="Ground Texture")
            b.prop(p, "ground_wrap")
            b.prop(p, "even_out")
            item_ticks(b, "Grounds to capture")
        elif t in {"PROP", "DECAL"}:
            b = L.box()
            b.label(text="Props" if t == "PROP" else "Decals")
            b.prop(p, "view_count")
            if t == "PROP":
                b.prop(p, "walkable")
                if not p.walkable:
                    b.prop(p, "collision_shape")
                    b.prop(p, "sort_offset")
                b.prop(p, "ground_shadow")
                b.prop(p, "snap_to_grid")
                if p.snap_to_grid:
                    r = b.row(align=True)
                    r.prop(p, "footprint_w", text="Footprint W")
                    r.prop(p, "footprint_d", text="D")
            b.prop(p, "padding")
            item_ticks(b, "Items to capture")
        elif t == "FLOOR":
            b = L.box()
            b.label(text="Floor Tiles")
            b.prop(p, "transition")
            if p.transition == "BLEND":
                b.prop_search(p, "blend_a", p, "variants")
                b.prop_search(p, "blend_b", p, "variants")
                b.prop(p, "edge_roughness")
                b.prop(p, "edge_wobble_size")
                b.prop(p, "edge_softness")
            else:
                if len(p.variants):
                    r = b.row(align=True)
                    r.operator("terrain.select_tiles", text="All").select = True
                    r.operator("terrain.select_tiles", text="None").select = False
                for v in p.variants:
                    r = b.row()
                    r.prop(v, "enabled", text=v.name)
                    if p.transition == "HANDMADE":
                        cs = [CORNERS[i] for i in range(4) if v.corners[i] == "1"]
                        r.label(text="B: " + (" ".join(cs) if cs else "none"))
                if p.transition == "HANDMADE":
                    b.prop(p, "terrain_a_name")
                    b.prop(p, "terrain_b_name")
        else:
            b = L.box()
            b.label(text="Building" if p.subject_type == "BUILDING" else "Room")
            b.prop(p, "view_count")
            if p.subject_type == "BUILDING":
                b.prop(p, "enterable")
                if p.enterable:
                    b.prop(p, "interior_lit")
                else:
                    b.prop(p, "collision_shape")
            else:
                b.prop(p, "cutaway")
                if p.cutaway == "CUT":
                    b.prop(p, "cut_height")
            b.prop(p, "ground_shadow")
            b.prop(p, "pin_mode")
            b.prop(p, "snap_to_grid")
            if p.snap_to_grid:
                r = b.row(align=True)
                r.prop(p, "footprint_w", text="Footprint W")
                r.prop(p, "footprint_d", text="D")
            b.prop(p, "sort_offset")
            b.prop(p, "padding")

        b = L.box()
        b.label(text="Pixel Art Look")
        b.prop(p, "supersample")
        b.prop(p, "color_mode")
        if p.color_mode == "AUTO":
            b.prop(p, "color_count")
        if p.color_mode == "STYLE":
            n = len(palette_list(p))
            b.label(text=f"Palette: {n} colours" if n else "No palette yet",
                    icon="COLOR" if n else "ERROR")
            b.prop(p, "palette_source", text="")
            b.prop(p, "color_count", text="Colours (from a photo)")
            r = b.row(align=True)
            r.operator("terrain.make_palette")
            r.operator("terrain.clear_palette")
        if p.color_mode != "OFF":
            b.prop(p, "clean_strays")

        b = L.box()
        b.label(text="Render")
        b.prop(p, "engine")
        if p.engine == "CYCLES":
            b.prop(p, "samples")
            b.prop(p, "denoise")
        b.prop(p, "sharp_edges")

        b = L.box()
        b.label(text="Output")
        b.prop(p, "sprite_name")
        b.prop(p, "output_dir")
        b.prop(p, "save_frames")

        b = L.box()
        b.label(text="Result Preview")
        for line in (p.info or "Nothing analyzed yet").split("\n"):
            b.label(text=line, icon="ERROR" if line.startswith("!") else "NONE")
        b.operator("terrain.analyze")
        L.operator("terrain.render", icon="RENDER_STILL")

CLASSES = (TerrainVariant, TerrainProps, TERRAIN_OT_setup, TERRAIN_OT_style_load,
           TERRAIN_OT_style_save, TERRAIN_OT_import, TERRAIN_OT_analyze, TERRAIN_OT_render,
           TERRAIN_OT_make_seamless, TERRAIN_OT_palette, TERRAIN_OT_palette_clear,
           TERRAIN_OT_select, TERRAIN_PT_panel)

def unregister():
    for c in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(c)
        except (RuntimeError, ValueError):
            pass
    if hasattr(bpy.types.Scene, "terrain"):
        del bpy.types.Scene.terrain

def register():
    unregister()
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.terrain = bpy.props.PointerProperty(type=TerrainProps)

if __name__ == "__main__":
    register()
