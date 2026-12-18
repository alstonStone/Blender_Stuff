"""Sprite Studio: render a .blend model from 8 directions for 2D games.
Open in Blender's Text Editor, press Run Script, then press N in the 3D View."""
import bpy, os, math
import numpy as np
from mathutils import Vector, Matrix

# Sprite sheet row order. The model must face -Y (Blender's "Front" view).
DIRS = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]

def studio_collection(scene, name):
    col = scene.collection.children.get(name)
    if not col:
        col = bpy.data.collections.new(name)
        scene.collection.children.link(col)
    return col

def empty(col, name):
    ob = bpy.data.objects.new(name, None)
    col.objects.link(ob)
    return ob

def update_camera(scene):
    p = scene.sprite
    cam = scene.camera
    el = math.radians(p.elevation)
    cam.location = (0, -20 * math.cos(el), 20 * math.sin(el))
    cam.rotation_euler = (math.radians(90) - el, 0, 0)
    cam.data.ortho_scale = p.frame_size / p.pixels_per_meter
    cam.data.shift_y = 0.5 - p.foot_height   # keeps the feet on the same pixel
    r = scene.render
    r.resolution_x = r.resolution_y = p.frame_size
    r.resolution_percentage = 100

def setup_studio(scene):
    for ob in list(scene.collection.all_objects):
        if ob.type in {"CAMERA", "LIGHT"} or ob.name == "Cube":
            bpy.data.objects.remove(ob)
    rig = studio_collection(scene, "Studio")
    cam = bpy.data.objects.new("SpriteCam", bpy.data.cameras.new("SpriteCam"))
    cam.data.type = "ORTHO"
    rig.objects.link(cam)
    scene.camera = cam
    sun = bpy.data.objects.new("SpriteSun", bpy.data.lights.new("SpriteSun", "SUN"))
    sun.data.energy = 2.2
    sun.rotation_euler = (math.radians(45), 0, math.radians(-35))
    rig.objects.link(sun)
    world = scene.world or bpy.data.worlds.new("SpriteWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (1, 1, 1, 1)
        bg.inputs["Strength"].default_value = 0.4
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            pass
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"
    update_camera(scene)

def clear_subject(scene):
    col = scene.sprite.subject
    if col:
        for ob in list(col.objects):
            bpy.data.objects.remove(ob)
        bpy.data.orphans_purge(do_recursive=True)

def corners(scene):
    """World-space bounding box corners of every visible mesh, at the current frame."""
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in scene.sprite.subject.objects:
        if ob.type in {"MESH", "CURVE", "FONT", "SURFACE", "META"} and not ob.hide_render:
            ev = ob.evaluated_get(deps)
            pts += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    return pts

def import_model(scene, path):
    clear_subject(scene)
    col = scene.sprite.subject = studio_collection(scene, "Subject")
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.scenes = src.scenes[:1]
    loaded = dst.scenes[0]

    visible = set()
    def walk(layer):
        if layer.exclude or layer.collection.hide_render:
            return
        visible.update(o for o in layer.collection.objects if not o.hide_render)
        for child in layer.children:
            walk(child)
    walk(loaded.view_layers[0].layer_collection)

    objs = [o for o in loaded.collection.all_objects if o.type not in {"CAMERA", "LIGHT"}]
    for ob in objs:
        col.objects.link(ob)
        ob.hide_render = ob not in visible
        ob.hide_viewport = False
    scene.frame_start, scene.frame_end = loaded.frame_start, loaded.frame_end
    scene.render.fps = loaded.render.fps
    bpy.data.scenes.remove(loaded)
    scene.frame_set(scene.frame_start)

    turntable, offset = empty(col, "TurnTable"), empty(col, "CenterOffset")
    offset.parent = turntable
    scene.sprite.turntable = turntable
    for ob in objs:
        if ob.parent is None or ob.parent not in objs:
            ob.parent = offset
    pts = corners(scene)
    if not pts:
        raise RuntimeError("No visible meshes found in that file")
    lo = [min(v[i] for v in pts) for i in range(3)]
    hi = [max(v[i] for v in pts) for i in range(3)]
    offset.location = (-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])
    scene.sprite.name = os.path.splitext(os.path.basename(path))[0]

def clipped(scene):
    """True if any bounding box corner falls outside the frame."""
    p = scene.sprite
    size = p.frame_size / p.pixels_per_meter
    el = math.radians(p.elevation)
    up = Vector((0, math.sin(el), math.cos(el)))
    low = -p.foot_height * size
    return any(abs(v.x) > size / 2 or not low <= v.dot(up) <= low + size
               for v in corners(scene))

def render_sprites(scene):
    p = scene.sprite
    turntable = p.turntable
    if not turntable or not p.subject or not corners(scene):
        raise RuntimeError("No model loaded. Click '2. Import Model' and check it appears in the viewport")
    update_camera(scene)
    frames = (list(range(scene.frame_start, scene.frame_end + 1, p.frame_step))
              if p.animated else [scene.frame_current])
    out = os.path.join(bpy.path.abspath(p.output_dir), p.name)
    os.makedirs(out, exist_ok=True)
    n = p.frame_size
    sheet = np.zeros((n * len(DIRS), n * len(frames), 4), dtype=np.float32)
    warn = False
    start_frame = scene.frame_current
    for row, direction in enumerate(DIRS):
        turntable.rotation_euler.z = math.radians(45 * row)
        for i, frame in enumerate(frames):
            scene.frame_set(frame)
            warn = clipped(scene) or warn
            file = os.path.join(out, f"{p.anim_name}_{direction}_{i:03d}.png")
            scene.render.filepath = file
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(file, check_existing=False)
            buf = np.empty(n * n * 4, dtype=np.float32)
            img.pixels.foreach_get(buf)
            bpy.data.images.remove(img)
            y = (len(DIRS) - 1 - row) * n     # Blender images start at the bottom
            sheet[y:y + n, i * n:(i + 1) * n] = buf.reshape(n, n, 4)
    turntable.rotation_euler.z = 0
    scene.frame_set(start_frame)
    img = bpy.data.images.new("sheet", n * len(frames), n * len(DIRS), alpha=True)
    img.pixels.foreach_set(sheet.ravel())
    img.filepath_raw = os.path.join(out, f"{p.name}_{p.anim_name}_sheet.png")
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    return warn, img_info(len(frames))

def img_info(columns):
    return f"{columns} columns x {len(DIRS)} rows"

def on_change(self, context):
    if context.scene.camera and context.scene.camera.name.startswith("SpriteCam"):
        update_camera(context.scene)

class SpriteProps(bpy.types.PropertyGroup):
    subject: bpy.props.PointerProperty(type=bpy.types.Collection)
    turntable: bpy.props.PointerProperty(type=bpy.types.Object)
    model_path: bpy.props.StringProperty(name="Model", subtype="FILE_PATH")
    output_dir: bpy.props.StringProperty(name="Output", subtype="DIR_PATH", default="//sprites/")
    name: bpy.props.StringProperty(name="Name", default="model")
    anim_name: bpy.props.StringProperty(name="Animation", default="idle")
    frame_size: bpy.props.IntProperty(name="Frame size (px)", default=128, min=8, max=2048, update=on_change)
    pixels_per_meter: bpy.props.FloatProperty(name="Pixels per meter", default=48, min=1, update=on_change)
    elevation: bpy.props.FloatProperty(name="Camera angle", default=45, min=0, max=90, update=on_change)
    foot_height: bpy.props.FloatProperty(name="Feet height in frame", default=0.25, min=0, max=1, update=on_change)
    animated: bpy.props.BoolProperty(name="Render animation", default=False)
    frame_step: bpy.props.IntProperty(name="Every Nth frame", default=2, min=1)

class SPRITE_OT_setup(bpy.types.Operator):
    bl_idname, bl_label = "sprite.setup", "1. Set Up Studio"
    def execute(self, context):
        setup_studio(context.scene)
        return {"FINISHED"}

class SPRITE_OT_import(bpy.types.Operator):
    bl_idname, bl_label = "sprite.import_model", "2. Import Model"
    def execute(self, context):
        path = bpy.path.abspath(context.scene.sprite.model_path)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Choose a .blend file first")
            return {"CANCELLED"}
        try:
            import_model(context.scene, path)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}

class SPRITE_OT_render(bpy.types.Operator):
    bl_idname, bl_label = "sprite.render", "3. Render 8 Directions"
    def execute(self, context):
        if not bpy.data.filepath and context.scene.sprite.output_dir.startswith("//"):
            self.report({"ERROR"}, "Save this studio .blend first, or pick an output folder")
            return {"CANCELLED"}
        try:
            warn, info = render_sprites(context.scene)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        if warn:
            self.report({"WARNING"}, "Model may be cut off: lower Pixels per meter or raise Frame size")
        else:
            self.report({"INFO"}, f"Done: {info}")
        return {"FINISHED"}

class SPRITE_PT_panel(bpy.types.Panel):
    bl_label, bl_idname = "Sprite Studio", "SPRITE_PT_panel"
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Sprites"
    def draw(self, context):
        p, col = context.scene.sprite, self.layout.column()
        col.operator("sprite.setup")
        col.prop(p, "model_path")
        col.operator("sprite.import_model")
        for key in ("name", "anim_name", "output_dir", "frame_size", "pixels_per_meter",
                    "elevation", "foot_height", "animated"):
            col.prop(p, key)
        if p.animated:
            col.prop(context.scene, "frame_start")
            col.prop(context.scene, "frame_end")
            col.prop(p, "frame_step")
        col.operator("sprite.render")

CLASSES = (SpriteProps, SPRITE_OT_setup, SPRITE_OT_import, SPRITE_OT_render, SPRITE_PT_panel)

def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.sprite = bpy.props.PointerProperty(type=SpriteProps)

if __name__ == "__main__":
    register()
