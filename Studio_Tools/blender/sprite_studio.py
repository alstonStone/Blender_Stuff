"""
SPRITE STUDIO 2.4 - render a Blender model from 8, 16, 32 or 64 directions for a 2D game.

NEW IN 2.4
  * Sheets are always in reading order (left to right, then top to bottom), so in Godot:
        Sprite2D.frame = direction * frames + animation_frame
    For a still image that is simply frame = direction. Set Hframes / Vframes from the
    JSON's "hframes" / "vframes". Tall sheets put several directions on each row
    ("directions_per_row") instead of wrapping into blocks, so the numbering never changes.

NEW IN 2.3
  * Directions: 32 and 64 for long objects (cars, ships) that must turn smoothly.

NEW IN 2.2
  * Directions: 8 or 16. 16 rows = smoother turning (every 22.5 degrees).
  * New defaults for a MOBA look: True Camera View at 60 degrees (natural proportions,
    no vertical stretch). A loaded art style file still overrides these.
  * The JSON now includes ground_scale_y (multiply north-south movement by it) and a
    foot_collider ellipse sized to the character's feet.

NEW IN 2.1
  * Floor Shape: "Square (top-down game)" matches Terrain Studio's floor tiles.
  * Art Style File: load/save the shared art_style.json (resolution, tilt, floor shape,
    light) so characters and terrain always match.
  * Sun and ambient light settings.
  * Sharp Pixel Edges now also works in Cycles.
  * Hover over any setting for a description of what it changes.

HOW TO USE
  1. Open this file in Blender's Text Editor and press Run Script.
     Press N in the 3D View and open the "Sprites" tab. Save your studio .blend.
  2. Click "Set Up Studio" (once).
  3. Pick your model's .blend file and click "Import Model".
  4. Load the shared Art Style File (or pick the Art Resolution and click Save).
     Use the SAME art style for the whole game.
  5. Tick the animations to capture, pick 8 or 16 Directions, then click "Render".

MODEL RULES
  * The model must face -Y (the front you see in Blender's numpad-1 view).
  * 1 Blender unit = 1 meter, so scale is correct.
  * Pin point = the model's origin. Put it on the floor, between the feet.
  * Animations should be "in place" (no walking away from the origin).

OUTPUT (in the folder you choose)
  <name>/<name>_<animation>_sheet.png     rows = S, SE, E, NE, N, NW, W, SW (8)
                                          or S, SSE, SE, ESE, E ... SSW (16)
                                          columns = animation frames
  <name>/<animation>/...png               individual frames (optional)
  <name>/<name>_sprite_data.json          sizes, fps, row order for Godot
The pin point is always the exact center of every frame.
"""
import bpy, os, re, json, math, shutil, tempfile
import numpy as np
from mathutils import Vector

DIRS = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
DIRS16 = ["S", "SSE", "SE", "ESE", "E", "ENE", "NE", "NNE",
          "N", "NNW", "NW", "WNW", "W", "WSW", "SW", "SSW"]
DIRECTION_COUNTS = [
    ("8", "8 directions", "Every 45 degrees: S, SE, E, NE, N, NW, W, SW"),
    ("16", "16 directions", "Every 22.5 degrees: smoother turning, sheets twice as tall"),
    ("32", "32 directions", "Every 11.25 degrees: for cars and other long objects. 4x the renders of 8"),
    ("64", "64 directions", "Every 5.6 degrees: very smooth turning for big ships and vehicles. "
                            "8x the renders of 8; big sheets put several directions on each row"),
]
MAX_SHEET = 16384

def dir_list(p):
    n = int(p.directions)
    if n == 8:
        return DIRS
    if n == 16:
        return DIRS16
    return [f"{i * 360.0 / n:06.2f}" for i in range(n)]      # e.g. "011.25" (degrees from S)

def sheet_layout(nd, w, h, nframes):
    """Cells in reading order: left to right, then top to bottom. Cell number
    = direction * nframes + frame, which is exactly Godot's Sprite2D.frame.
    Normally one direction per row; if that's taller than MAX_SHEET, each row holds
    `per_row` directions (their frames side by side) so the sheet stays under the limit.
    Returns (directions per row, rows, sheet width, sheet height)."""
    per_row = 1
    while -(-nd // per_row) * h > MAX_SHEET and per_row < nd:
        per_row *= 2
    rows = -(-nd // per_row)
    return per_row, rows, per_row * nframes * w, rows * h
STYLE_KEYS = ("pixels_per_meter", "camera_tilt_degrees", "floor_shape", "sun_strength",
              "sun_elevation_degrees", "sun_direction_degrees", "ambient_strength")
FLOOR_SHAPES = [
    ("TRUE", "True Camera View",
     "A real orthographic camera: natural proportions, round things stay round. The ground looks "
     "a little shorter north-south (multiply north-south movement by ground_scale_y). "
     "Best for a MOBA look"),
    ("SQUARE", "Square (top-down game)",
     "Floor tiles are exact squares at any tilt, but everything is stretched taller by "
     "1 / sin(tilt) (1.15x at 60 degrees, 1.41x at 45, 2x at 30). For tile-based games"),
]
GEO_TYPES = {"MESH", "CURVE", "SURFACE", "FONT", "META"}

ART_LEVELS = [
    ("16", "16 px per meter", "A 1 m cube is about 16 px wide"),
    ("32", "32 px per meter", "A 1 m cube is about 32 px wide"),
    ("64", "64 px per meter", "A 1 m cube is about 64 px wide"),
    ("128", "128 px per meter", "A 1 m cube is about 128 px wide"),
    ("256", "256 px per meter", "A 1 m cube is about 256 px wide"),
    ("512", "512 px per meter", "A 1 m cube is about 512 px wide"),
    ("CUSTOM", "Custom...", "Type your own pixels per meter"),
]
PIN_MODES = [
    ("WORLD", "File Origin (0,0,0)", "Pin at the world origin of the model's file"),
    ("ROOT", "Root Object's Origin", "Pin at the origin of the model's top parent object (e.g. the armature)"),
    ("CENTER", "Floor Center of Model", "Pin at the middle of the model's footprint, on its lowest point"),
]

def _path_options():
    """Newer Blender wants file-path settings flagged as allowing '//' paths."""
    try:
        bpy.props.StringProperty(options={"PATH_SUPPORTS_BLEND_RELATIVE"})
        return {"PATH_SUPPORTS_BLEND_RELATIVE"}
    except (TypeError, ValueError):
        return set()
PATH_OPTS = _path_options()

def safe(name):
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", name).strip("_") or "sprite"

def get_ppm(p):
    return float(p.custom_ppm if p.art_res == "CUSTOM" else p.art_res)

def vscale(p):
    """Extra vertical stretch that makes the floor square on screen."""
    return 1.0 / math.sin(math.radians(p.tilt)) if p.floor_shape == "SQUARE" else 1.0

# ---------------------------------------------------------------- art style file
def style_dict(p):
    return {"format": "art_style", "version": 1,
            "pixels_per_meter": get_ppm(p),
            "camera_tilt_degrees": round(p.tilt, 4),
            "floor_shape": p.floor_shape,
            "sun_strength": round(p.sun_strength, 4),
            "sun_elevation_degrees": round(p.sun_elevation, 4),
            "sun_direction_degrees": round(p.sun_direction, 4),
            "ambient_strength": round(p.ambient, 4)}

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

def style_warning(p):
    if not p.style_file:
        return "Note: no Art Style File chosen. Terrain may not match"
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
    if not scene.camera or not scene.camera.name.startswith("SpriteCam"):
        raise RuntimeError("Click '1. Set Up Studio' first")

def apply_camera(scene, w, h):
    p = scene.sprite
    cam = scene.camera
    el = math.radians(p.tilt)
    cam.location = (0, -50 * math.cos(el), 50 * math.sin(el))
    cam.rotation_euler = (math.radians(90) - el, 0, 0)
    d = cam.data
    d.type = "ORTHO"
    d.sensor_fit = "HORIZONTAL"
    d.ortho_scale = w / get_ppm(p)             # exactly 1 pixel = 1/ppm meters across
    d.shift_x = d.shift_y = 0                  # camera looks straight at the pin
    d.clip_start, d.clip_end = 0.1, 200
    r = scene.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
    r.pixel_aspect_x, r.pixel_aspect_y = vscale(p), 1.0   # vertical stretch for square floors

def apply_light(scene):
    p = scene.sprite
    sun = scene.objects.get("SpriteSun")
    if sun:
        sun.data.energy = p.sun_strength
        sun.rotation_euler = (math.radians(90 - p.sun_elevation), 0, math.radians(p.sun_direction))
    w = scene.world
    if w and w.node_tree:
        bg = w.node_tree.nodes.get("Background")
        if bg:
            bg.inputs["Strength"].default_value = p.ambient

def mark_stale(self, context):
    self.info = "Settings changed. Click 'Analyze Model' to update the numbers."

def on_tilt(self, context):
    mark_stale(self, context)
    sc = context.scene
    if sc.camera and sc.camera.name.startswith("SpriteCam"):
        apply_camera(sc, self.frame_w or 128, self.frame_h or 128)
        apply_light(sc)

def on_pin(self, context):
    mark_stale(self, context)
    if self.offset:
        apply_pin(context.scene)

def setup_studio(scene):
    for ob in list(scene.collection.all_objects):
        if ob.type in {"CAMERA", "LIGHT"} or ob.name == "Cube":
            bpy.data.objects.remove(ob)
    rig = bpy.data.collections.new("Studio")
    scene.collection.children.link(rig)
    cam = bpy.data.objects.new("SpriteCam", bpy.data.cameras.new("SpriteCam"))
    rig.objects.link(cam)
    scene.camera = cam
    sun = bpy.data.objects.new("SpriteSun", bpy.data.lights.new("SpriteSun", "SUN"))
    sun.data.energy = 2.2
    sun.rotation_euler = (math.radians(45), 0, math.radians(-35))
    rig.objects.link(sun)
    world = scene.world or bpy.data.worlds.new("SpriteWorld")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (1, 1, 1, 1)
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            pass
    r = scene.render
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"
    p = scene.sprite
    apply_light(scene)
    apply_camera(scene, p.frame_w or 128, p.frame_h or 128)

def clear_subject(scene):
    p = scene.sprite
    for it in p.animations:
        if it.action:
            bpy.data.actions.remove(it.action)
    p.animations.clear()
    if p.subject:
        for ob in list(p.subject.objects):
            bpy.data.objects.remove(ob)
    p.turntable = p.offset = None
    bpy.data.orphans_purge(do_recursive=True)

def apply_pin(scene):
    p = scene.sprite
    pin = {"WORLD": Vector((0, 0, 0)), "ROOT": Vector(p.pin_root),
           "CENTER": Vector(p.pin_center)}[p.pin_mode]
    p.offset.location = -pin
    bpy.context.view_layer.update()
    return pin

# ---------------------------------------------------------------- geometry
def world_points(objs):
    """All visible vertices (world space, pin at origin) at the current frame."""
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

# ---------------------------------------------------------------- animation switching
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

def frames_for(p, it):
    if it.action is None or it.frame_end <= it.frame_start:
        return [it.frame_start]
    stop = it.frame_end if p.loop else it.frame_end + 1
    return list(range(it.frame_start, stop, p.capture_step)) or [it.frame_start]

# ---------------------------------------------------------------- import
def import_model(scene, path):
    p = scene.sprite
    clear_subject(scene)
    if p.subject and p.subject.name in scene.collection.children:
        col = p.subject
    else:
        col = bpy.data.collections.new("Subject")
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

    objs = []
    for ob in list(loaded.collection.all_objects):
        if ob.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(ob)
            continue
        col.objects.link(ob)
        ob.hide_render = ob not in visible
        ob.hide_viewport = False
        objs.append(ob)
    static_frame = loaded.frame_current
    scene.frame_start, scene.frame_end = loaded.frame_start, loaded.frame_end
    scene.render.fps, scene.render.fps_base = loaded.render.fps, loaded.render.fps_base
    bpy.data.scenes.remove(loaded)
    scene.frame_set(static_frame)

    turntable = bpy.data.objects.new("TurnTable", None)
    offset = bpy.data.objects.new("PinOffset", None)
    col.objects.link(turntable)
    col.objects.link(offset)
    offset.parent = turntable
    p.turntable, p.offset = turntable, offset
    roots = [o for o in objs if o.parent is None or o.parent not in objs]
    for ob in roots:
        ob.parent = offset
    bpy.context.view_layer.update()

    pts = world_points(objs)
    if len(pts) == 0:
        clear_subject(scene)
        raise RuntimeError("No visible meshes found in that file")
    lo, hi = pts.min(0), pts.max(0)
    p.pin_center = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2])
    pool = [r for r in roots if r.type == "ARMATURE"] or roots
    root = max(pool, key=lambda r: len(r.children_recursive))
    p.pin_root = root.matrix_world.translation
    apply_pin(scene)

    p.animations.clear()
    st = p.animations.add()
    st.name, st.enabled = "Static Pose", not actions
    st.frame_start = st.frame_end = static_frame
    for a in sorted(actions, key=lambda a: a.name):
        it = p.animations.add()
        it.name, it.action, it.enabled = a.name, a, True
        s, e = a.frame_range
        it.frame_start, it.frame_end = int(round(s)), int(round(e))
    p.sprite_name = safe(os.path.splitext(os.path.basename(path))[0])

# ---------------------------------------------------------------- analysis
def analyze(scene):
    """Measures the model in every direction/frame and finds the smallest frame that fits."""
    p = scene.sprite
    studio_ready(scene)
    if not p.turntable or not p.subject:
        raise RuntimeError("No model loaded. Click '2. Import Model'")
    jobs = [(it, frames_for(p, it)) for it in p.animations if it.enabled]
    if not jobs:
        raise RuntimeError("Tick at least one animation to capture")
    pin = apply_pin(scene)
    ppm, el, pad = get_ppm(p), math.radians(p.tilt), p.padding
    vs = vscale(p)
    objs = list(p.subject.objects)
    swap, old_frame = ActionSwap(objs), scene.frame_current
    dirs = dir_list(p)
    ang = np.radians(np.arange(len(dirs)) * 360.0 / len(dirs))
    c, s = np.cos(ang), np.sin(ang)
    half_w = half_h = 0.0
    lo, hi = np.full(3, 1e9), np.full(3, -1e9)
    notes = []
    try:
        for it, frames in jobs:
            if not swap.apply(it.action):
                notes.append(f"! Could not play '{it.name}'")
            first = None
            drift = 0.0
            for f in frames:
                scene.frame_set(f)
                pts = world_points(objs)
                if len(pts) == 0:
                    continue
                X, Y, Z = pts.T
                sx = X[:, None] * c - Y[:, None] * s
                sy = ((X[:, None] * s + Y[:, None] * c) * math.sin(el) + Z[:, None] * math.cos(el)) * vs
                half_w = max(half_w, float(np.abs(sx).max()))
                half_h = max(half_h, float(np.abs(sy).max()))
                lo, hi = np.minimum(lo, pts.min(0)), np.maximum(hi, pts.max(0))
                cen = pts[:, :2].mean(0)
                first = cen if first is None else first
                drift = max(drift, float(np.linalg.norm(cen - first)))
            if it.action and drift > 0.25 * max(hi[2] - lo[2], 0.1):
                notes.append(f"! '{it.name}' drifts {drift:.2f} m from the pin. Use in-place animation")
    finally:
        swap.restore()
        scene.frame_set(old_frame)
    if half_w == 0 and half_h == 0:
        raise RuntimeError("No visible geometry to capture")

    w = 2 * (math.ceil(half_w * ppm + 1e-4) + pad)
    h = 2 * (math.ceil(half_h * ppm + 1e-4) + pad)
    warn = style_warning(p)
    if warn:
        notes.append(warn)
    if p.lock_frame:
        w, h = max(w, p.locked_w), max(h, p.locked_h)
    size = hi - lo
    height = max(size[2], 0.01)
    if abs(lo[2]) > 0.02 * height + 0.01:
        notes.append(f"Note: pin is {abs(lo[2]):.2f} m {'above' if lo[2] < 0 else 'below'} the lowest point")
    if math.hypot((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2) > 0.25 * max(size[0], size[1]) + 0.05:
        notes.append("Note: pin is off-center from the model's footprint")
    for it, frames in jobs:
        per_row, nrows, sw, sh = sheet_layout(len(dirs), w, h, len(frames))
        if sw > MAX_SHEET or sh > MAX_SHEET:
            notes.append(f"! Sheet '{it.name}' would be {sw} x {sh} px (max {MAX_SHEET}). Raise 'Capture "
                         f"Every Nth Frame', use fewer directions or a lower Art Resolution")
        elif per_row > 1:
            notes.append(f"Note: '{it.name}' has {per_row} directions per row ({nrows} rows) to stay "
                         f"under {MAX_SHEET} px. Frame numbers still = direction x frames + frame")
    lines = [f"Model: {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} m (W x D x H)",
             f"In pixels: {size[0]*ppm:.0f} x {size[1]*ppm:.0f} x {size[2]*ppm:.0f} px",
             f"Frame: {w} x {h} px, pin at ({w//2}, {h//2})",
             f"1 m tall = {ppm * vs * math.cos(el):.1f} px on screen",
             f"1 m of ground north-south = {ppm * vs * math.sin(el):.1f} px "
             f"(ground_scale_y {vs * math.sin(el):.3f})"]
    for it, frames in jobs:
        b_, r_, sw_, sh_ = sheet_layout(len(dirs), w, h, len(frames))
        lines.append(f"Sheet '{it.name}': {sw_} x {sh_} px ({len(frames)} fr, {len(dirs)} directions)")
    lines += notes
    return {"w": w, "h": h, "jobs": jobs, "text": "\n".join(lines), "ppm": ppm}

def run_analysis(scene):
    p = scene.sprite
    try:
        apply_light(scene)
        res = analyze(scene)
    except RuntimeError as e:
        p.info = str(e)
        raise
    p.frame_w, p.frame_h, p.info = res["w"], res["h"], res["text"]
    apply_camera(scene, res["w"], res["h"])
    return res

# ---------------------------------------------------------------- rendering
def foot_radius(objs):
    """Radius (meters) around the pin of the parts touching the ground, at the current frame."""
    pts = world_points(objs)
    if len(pts) == 0:
        return 0.25
    lo = pts[:, 2].min()
    height = max(pts[:, 2].max() - lo, 0.01)
    feet = pts[pts[:, 2] < lo + min(max(0.1 * height, 0.05), 0.3)]
    if len(feet) == 0:
        return 0.25
    return max(float(np.hypot(feet[:, 0], feet[:, 1]).max()), 0.05)

def render_sprites(context):
    scene = context.scene
    p = scene.sprite
    res = run_analysis(scene)
    w, h, ppm = res["w"], res["h"], res["ppm"]
    r = scene.render
    r.film_transparent = True
    r.filter_size = 0.0 if p.sharp_edges else 1.5          # EEVEE
    try:
        scene.cycles.filter_width = 0.01 if p.sharp_edges else 1.5   # Cycles
    except AttributeError:
        pass
    name = safe(p.sprite_name)
    base = os.path.join(bpy.path.abspath(p.output_dir), name)
    os.makedirs(base, exist_ok=True)
    tmp = None if p.save_frames else tempfile.mkdtemp()
    dirs = dir_list(p)
    nd = len(dirs)
    total = sum(len(fr) * nd for _, fr in res["jobs"])
    wm = context.window_manager
    wm.progress_begin(0, total)
    done = 0
    objs = list(p.subject.objects)
    swap, old_frame, old_path = ActionSwap(objs), scene.frame_current, r.filepath
    turntable = p.turntable
    fps = r.fps / r.fps_base / p.capture_step
    json_path = os.path.join(base, f"{name}_sprite_data.json")
    data = {}
    if os.path.isfile(json_path):
        with open(json_path) as fh:
            data = json.load(fh)
    gscale = vscale(p) * math.sin(math.radians(p.tilt))     # ground pixels north-south per pixel east-west
    feet = foot_radius(objs)
    data.update({"sprite": name, "pixels_per_meter": ppm, "camera_tilt_degrees": p.tilt,
                 "floor_shape": p.floor_shape, "art_style": style_dict(p), "tool": "Sprite Studio 2.4",
                 "directions_row_order": dirs, "directions": nd, "pin_pixel_is_frame_center": True,
                 "direction_angles_degrees": [round(i * 360.0 / nd, 4) for i in range(nd)],
                 "ground_scale_y": round(gscale, 4),
                 "foot_collider": {"radius_x": round(feet * ppm, 2),
                                   "radius_y": round(feet * ppm * gscale, 2)}})
    data.setdefault("animations", {})
    try:
        for it, frames in res["jobs"]:
            swap.apply(it.action)
            aname = safe(it.name)
            folder = os.path.join(tmp or base, aname)
            os.makedirs(folder, exist_ok=True)
            nf = len(frames)
            per_row, nrows, sheet_w, sheet_h = sheet_layout(nd, w, h, nf)
            sheet = np.zeros((sheet_h, sheet_w, 4), dtype=np.float32)
            for row, dname in enumerate(dirs):
                turntable.rotation_euler.z = math.radians(360.0 / nd * row)
                srow, slot = divmod(row, per_row)          # reading order: fill each row left to right
                for i, f in enumerate(frames):
                    scene.frame_set(f)
                    file = os.path.join(folder, f"{name}_{aname}_{dname}_{i:03d}.png")
                    r.filepath = file
                    bpy.ops.render.render(write_still=True)
                    img = bpy.data.images.load(file, check_existing=False)
                    buf = np.empty(w * h * 4, dtype=np.float32)
                    img.pixels.foreach_get(buf)
                    bpy.data.images.remove(img)
                    y = (nrows - 1 - srow) * h     # Blender images start at the bottom
                    x = (slot * nf + i) * w
                    sheet[y:y + h, x:x + w] = buf.reshape(h, w, 4)
                    done += 1
                    wm.progress_update(done)
            turntable.rotation_euler.z = 0
            sheet_name = f"{name}_{aname}_sheet.png"
            img = bpy.data.images.new("sheet", sheet_w, sheet_h, alpha=True)
            img.pixels.foreach_set(sheet.ravel())
            img.filepath_raw = os.path.join(base, sheet_name)
            img.file_format = "PNG"
            img.save()
            bpy.data.images.remove(img)
            data["animations"][aname] = {
                "sheet": sheet_name, "frames": nf,
                "hframes": per_row * nf, "vframes": nrows,
                "columns": per_row * nf, "rows": nrows, "directions_per_row": per_row,
                "frame_index": "direction * frames + frame",
                "frame_width": w, "frame_height": h, "fps": round(fps, 3), "loop": p.loop}
        data["frame_width"], data["frame_height"] = w, h
        with open(json_path, "w") as fh:
            json.dump(data, fh, indent=2)
    finally:
        turntable.rotation_euler.z = 0
        swap.restore()
        scene.frame_set(old_frame)
        r.filepath = old_path
        wm.progress_end()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    if p.lock_frame:
        p.locked_w, p.locked_h = w, h
    return base

# ---------------------------------------------------------------- properties
class SpriteAnim(bpy.types.PropertyGroup):
    action: bpy.props.PointerProperty(type=bpy.types.Action)
    enabled: bpy.props.BoolProperty(name="Capture", default=True, update=mark_stale,
                                    description="Render this animation into its own sheet")
    frame_start: bpy.props.IntProperty(name="From frame", update=mark_stale,
                                       description="First frame of the animation to capture")
    frame_end: bpy.props.IntProperty(name="To frame", update=mark_stale,
                                     description="Last frame of the animation to capture")

class SpriteProps(bpy.types.PropertyGroup):
    subject: bpy.props.PointerProperty(type=bpy.types.Collection)
    turntable: bpy.props.PointerProperty(type=bpy.types.Object)
    offset: bpy.props.PointerProperty(type=bpy.types.Object)
    animations: bpy.props.CollectionProperty(type=SpriteAnim)
    pin_root: bpy.props.FloatVectorProperty(size=3)
    pin_center: bpy.props.FloatVectorProperty(size=3)
    frame_w: bpy.props.IntProperty()
    frame_h: bpy.props.IntProperty()
    locked_w: bpy.props.IntProperty()
    locked_h: bpy.props.IntProperty()
    info: bpy.props.StringProperty()

    model_path: bpy.props.StringProperty(name="Model File", subtype="FILE_PATH", options=PATH_OPTS,
                                         description="The .blend file with your character or object")
    pin_mode: bpy.props.EnumProperty(name="Pin Point", items=PIN_MODES, default="WORLD", update=on_pin,
                                     description="The point that sits at the exact center of every frame")
    style_file: bpy.props.StringProperty(
        name="Art Style File", subtype="FILE_PATH", options=PATH_OPTS, default="//art_style.json",
        description="The shared art_style.json. Sprite Studio and Terrain Studio both read it, "
                    "so characters and terrain always match")
    art_res: bpy.props.EnumProperty(name="Art Resolution", items=ART_LEVELS, default="32", update=on_tilt,
                                    description="Pixels that 1 real meter takes up. Use one value for the whole game")
    custom_ppm: bpy.props.FloatProperty(name="Pixels per Meter", default=48, min=1, update=on_tilt,
                                        description="Your own pixels-per-meter value")
    tilt: bpy.props.FloatProperty(name="Camera Tilt (90 = straight down)", default=60, min=20, max=90, update=on_tilt,
                                  description="Lower = you see more of the front and less of the top. "
                                              "With Square floors, the floor stays square at any tilt")
    floor_shape: bpy.props.EnumProperty(name="Floor Shape", items=FLOOR_SHAPES, default="TRUE", update=on_tilt,
                                        description="How the ground looks on screen. Use the same as Terrain Studio")
    sun_strength: bpy.props.FloatProperty(
        name="Sun Strength", default=2.2, min=0, max=20, update=on_tilt,
        description="Brightness of the sun light. Higher = brighter lit sides and darker shadows")
    sun_elevation: bpy.props.FloatProperty(
        name="Sun Height (degrees)", default=45, min=20, max=90, update=on_tilt,
        description="How high the sun is. Lower = longer shadows")
    sun_direction: bpy.props.FloatProperty(
        name="Sun Direction (degrees)", default=-35, min=-180, max=180, update=on_tilt,
        description="Which way the sun shines from, turning around the scene. "
                    "Changes which side of the model is lit")
    ambient: bpy.props.FloatProperty(
        name="Ambient Light", default=0.4, min=0, max=5, update=on_tilt,
        description="Soft light from all around. Higher = lighter shadows")
    padding: bpy.props.IntProperty(name="Frame Padding (pixels)", default=1, min=0, max=64, update=mark_stale,
                                   description="Empty pixels kept around the model on every side")
    sharp_edges: bpy.props.BoolProperty(name="Sharp Pixel Edges (no smoothing)", default=True,
                                        description="On: every pixel is fully one surface, no soft blending at "
                                                    "edges. Best for pixel art. Works in Cycles and EEVEE")
    directions: bpy.props.EnumProperty(
        name="Directions", items=DIRECTION_COUNTS, default="8", update=mark_stale,
        description="How many facing directions to render. Each direction is one row of the sheet")
    capture_step: bpy.props.IntProperty(name="Capture Every Nth Frame", default=1, min=1, update=mark_stale,
                                        description="2 = use every second frame (smaller sheets)")
    loop: bpy.props.BoolProperty(name="Looping (skip duplicate last frame)", default=True, update=mark_stale,
                                 description="On: the last frame is left out because it repeats the first, "
                                             "so the loop plays smoothly")
    sprite_name: bpy.props.StringProperty(name="Sprite Name", default="sprite",
                                          description="Used for the output folder and file names")
    output_dir: bpy.props.StringProperty(name="Save To Folder", subtype="DIR_PATH", options=PATH_OPTS, default="//sprites/",
                                         description="Where the sheets, frames and JSON are saved")
    save_frames: bpy.props.BoolProperty(name="Also Save Individual Frames", default=True,
                                        description="Also save every frame as its own PNG, in a folder per animation")
    lock_frame: bpy.props.BoolProperty(name="Lock Frame Size", default=False, update=mark_stale,
                                       description="Never shrink below the largest frame used so far, "
                                                   "so animations and models can share one canvas")

# ---------------------------------------------------------------- operators
class SPRITE_OT_style_load(bpy.types.Operator):
    bl_idname, bl_label = "sprite.style_load", "Load"
    bl_description = "Read the art style file and use its resolution, tilt, floor shape and light"
    def execute(self, context):
        p = context.scene.sprite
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

class SPRITE_OT_style_save(bpy.types.Operator):
    bl_idname, bl_label = "sprite.style_save", "Save"
    bl_description = "Write the current resolution, tilt, floor shape and light to the art style file"
    def execute(self, context):
        p = context.scene.sprite
        if not p.style_file or (not bpy.data.filepath and p.style_file.startswith("//")):
            self.report({"ERROR"}, "Save this studio .blend first, or choose a full file path")
            return {"CANCELLED"}
        path = bpy.path.abspath(p.style_file)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        d = {}
        if os.path.isfile(path):          # keep the palette and anything else already saved
            try:
                d = read_style(path)
            except Exception:
                d = {}
        d.update(style_dict(p))
        with open(path, "w") as fh:
            json.dump(d, fh, indent=2)
        mark_stale(p, context)
        self.report({"INFO"}, f"Art style saved to {path}")
        return {"FINISHED"}

class SPRITE_OT_setup(bpy.types.Operator):
    bl_idname, bl_label = "sprite.setup", "1. Set Up Studio"
    bl_description = "Remove cameras and lights from this scene and add the sprite camera, sun and world"
    def execute(self, context):
        setup_studio(context.scene)
        return {"FINISHED"}

class SPRITE_OT_import(bpy.types.Operator):
    bl_idname, bl_label = "sprite.import_model", "2. Import Model"
    bl_description = "Load the model file into the studio (replaces the current model)"
    def execute(self, context):
        sc = context.scene
        path = bpy.path.abspath(sc.sprite.model_path)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Choose a .blend model file first")
            return {"CANCELLED"}
        try:
            studio_ready(sc)
            import_model(sc, path)
            run_analysis(sc)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"} if not sc.sprite.turntable else {"FINISHED"}
        return {"FINISHED"}

class SPRITE_OT_analyze(bpy.types.Operator):
    bl_idname, bl_label = "sprite.analyze", "Analyze Model"
    bl_description = "Measure the model and work out the smallest frame that fits every direction and frame"
    def execute(self, context):
        try:
            run_analysis(context.scene)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}

class SPRITE_OT_render(bpy.types.Operator):
    bl_idname, bl_label = "sprite.render", "3. Render Directions"
    bl_description = "Render every ticked animation from 8 or 16 directions and save the sheets and JSON"
    def execute(self, context):
        p = context.scene.sprite
        if not bpy.data.filepath and p.output_dir.startswith("//"):
            self.report({"ERROR"}, "Save this studio .blend first, or choose a full output folder path")
            return {"CANCELLED"}
        try:
            folder = render_sprites(context)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Done. Saved to {folder}")
        return {"FINISHED"}

class SPRITE_OT_select(bpy.types.Operator):
    bl_idname, bl_label = "sprite.select_anims", "Select"
    bl_description = "Tick or untick every animation"
    select: bpy.props.BoolProperty()
    def execute(self, context):
        for it in context.scene.sprite.animations:
            it.enabled = self.select
        return {"FINISHED"}

class SPRITE_OT_unlock(bpy.types.Operator):
    bl_idname, bl_label = "sprite.reset_lock", "Reset Locked Size"
    bl_description = "Forget the largest frame size so far; the next render picks the smallest size again"
    def execute(self, context):
        context.scene.sprite.locked_w = context.scene.sprite.locked_h = 0
        mark_stale(context.scene.sprite, context)
        return {"FINISHED"}

class SPRITE_PT_panel(bpy.types.Panel):
    bl_label, bl_idname = "Sprite Studio", "SPRITE_PT_panel"
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Sprites"
    def draw(self, context):
        L, p = self.layout, context.scene.sprite
        b = L.box()
        b.label(text="Studio")
        b.operator("sprite.setup")
        b = L.box()
        b.label(text="Model")
        b.prop(p, "model_path", text="")
        b.operator("sprite.import_model")
        b.prop(p, "pin_mode")
        b = L.box()
        b.label(text="Art Style (same for the whole game)")
        b.prop(p, "style_file", text="")
        r = b.row(align=True)
        r.operator("sprite.style_load", icon="IMPORT")
        r.operator("sprite.style_save", icon="EXPORT")
        b.prop(p, "art_res")
        if p.art_res == "CUSTOM":
            b.prop(p, "custom_ppm")
        b.prop(p, "tilt")
        b.prop(p, "floor_shape")
        b.prop(p, "sun_strength")
        b.prop(p, "sun_elevation")
        b.prop(p, "sun_direction")
        b.prop(p, "ambient")
        b.prop(p, "padding")
        b.prop(p, "sharp_edges")
        b = L.box()
        b.label(text="Animations to Capture")
        if len(p.animations):
            r = b.row(align=True)
            r.operator("sprite.select_anims", text="All").select = True
            r.operator("sprite.select_anims", text="None").select = False
        for it in p.animations:
            b.prop(it, "enabled", text=it.name)
            if it.enabled and it.action:
                r = b.row(align=True)
                r.prop(it, "frame_start", text="From")
                r.prop(it, "frame_end", text="To")
        b.prop(p, "directions")
        b.prop(p, "capture_step")
        b.prop(p, "loop")
        b = L.box()
        b.label(text="Output")
        b.prop(p, "sprite_name")
        b.prop(p, "output_dir")
        b.prop(p, "save_frames")
        b.prop(p, "lock_frame")
        if p.lock_frame and p.locked_w:
            b.operator("sprite.reset_lock", text=f"Reset Locked Size ({p.locked_w} x {p.locked_h})")
        b = L.box()
        b.label(text="Result Preview")
        for line in (p.info or "Nothing analyzed yet").split("\n"):
            b.label(text=line, icon="ERROR" if line.startswith("!") else "NONE")
        b.operator("sprite.analyze")
        L.operator("sprite.render")

CLASSES = (SpriteAnim, SpriteProps, SPRITE_OT_style_load, SPRITE_OT_style_save, SPRITE_OT_setup, SPRITE_OT_import, SPRITE_OT_analyze,
           SPRITE_OT_render, SPRITE_OT_select, SPRITE_OT_unlock, SPRITE_PT_panel)

def unregister():
    for c in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(c)
        except (RuntimeError, ValueError):
            pass
    if hasattr(bpy.types.Scene, "sprite"):
        del bpy.types.Scene.sprite

def register():
    unregister()
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.sprite = bpy.props.PointerProperty(type=SpriteProps)

if __name__ == "__main__":
    register()
