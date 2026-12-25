"""Captures a model without changing it: a temporary copy of the scene gets its own camera, light and settings."""
import math
import os
import re
import shutil
import tempfile
import time
import bmesh
import bpy
import mathutils
import numpy as np
from . import exr, pixels

GEO = {"MESH", "CURVE", "CURVES", "SURFACE", "FONT", "META", "VOLUME", "POINTCLOUD", "GREASEPENCIL"}
SUPER = 4                                                       # samples across one pixel, for the Pixel Art look


def free_memory():
    """Memory that programs can still use, in bytes."""
    try:
        if os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in "abcdefg"]
            s = Status()
            s.size = ctypes.sizeof(s)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
                return s.b                                          # a = all memory, b = free memory
        with open("/proc/meminfo", encoding="ascii") as fh:
            return next(int(ln.split()[1]) * 1024 for ln in fh if ln.startswith("MemAvailable"))
    except (OSError, ValueError, StopIteration, AttributeError):
        pass
    return 6 << 30


# ---------------------------------------------------------------- which objects
def drawn(view_layer):
    """Every object that takes part in a render, lights included. Objects in switched-off collections don't."""
    out = set()

    def walk(lc):
        if not (lc.exclude or lc.collection.hide_render):
            out.update(lc.collection.objects)
            for c in lc.children:
                walk(c)
    walk(view_layer.layer_collection)
    return out


def visible_objects(scene, view_layer, collection=None):
    """Objects that would be rendered, without cameras and lights."""
    out = {}

    def walk(lc):
        if lc.exclude or lc.collection.hide_render:
            return
        for o in lc.collection.objects:
            if not o.hide_render and o.type not in {"CAMERA", "LIGHT", "LIGHT_PROBE", "SPEAKER"}:
                out[o] = True
        for c in lc.children:
            walk(c)
    walk(view_layer.layer_collection)
    if collection:
        keep = set(collection.all_objects)
        return [o for o in out if o in keep]
    return list(out)


def root_object(objs):
    s = set(objs)
    roots = [o for o in objs if o.parent is None or o.parent not in s]
    pool = [r for r in roots if r.type == "ARMATURE"] or roots
    return max(pool, key=lambda r: len(r.children_recursive)) if pool else None


# ---------------------------------------------------------------- actions
def curves(action):
    for lay in getattr(action, "layers", ()):
        for strip in lay.strips:
            for bag in getattr(strip, "channelbags", ()):
                yield from bag.fcurves


def fits(action, objs):
    """Is this action about one of these objects? Bone names are compared for armatures."""
    slots = [s for s in action.slots if getattr(s, "target_id_type", "OBJECT") in ("OBJECT", "UNSPECIFIED")]
    if not slots:
        return False
    for o in objs:
        ad = o.animation_data
        if ad and (ad.action is action or any(st.action is action for t in ad.nla_tracks for st in t.strips)):
            return True
    bones = {m.group(1) for c in curves(action) for m in [re.match(r'pose\.bones\["(.+?)"\]', c.data_path)] if m}
    if bones:
        return any(o.type == "ARMATURE" and bones & set(o.data.bones.keys()) for o in objs)
    names = {o.name for o in objs}
    return any(s.name_display in names for s in slots)


class Actions:
    """Plays one action at a time, and puts everything back afterwards."""
    def __init__(self, objs):
        self.objs = list(objs)
        for o in objs:                                          # an armature may be hidden, or outside the collection
            for m in o.modifiers:
                if m.type == "ARMATURE" and m.object and m.object not in self.objs:
                    self.objs.append(m.object)
        self.snap = [(o, o.animation_data.action, self._slot(o), o.animation_data.use_nla) for o in self.objs if o.animation_data]
        self.made = []

    @staticmethod
    def _slot(o):
        s = o.animation_data.action_slot
        return s.identifier if s else None

    def _set(self, o, action, ident):
        ad = o.animation_data
        ad.action = action
        if action and ident:
            s = next((s for s in ad.action_suitable_slots if s.identifier == ident), None)
            if s:
                ad.action_slot = s

    def restore(self):
        for o, act, ident, nla in self.snap:
            try:
                self._set(o, act, ident)
                o.animation_data.use_nla = nla
            except ReferenceError:
                pass
        for o in self.made:
            try:
                o.animation_data_clear()
            except ReferenceError:
                pass
        self.made = []

    def play(self, action):
        """Returns False when nothing in the model can play it."""
        self.restore()
        if action is None:
            return True
        ids = {s.identifier: s for s in action.slots if s.target_id_type in ("OBJECT", "UNSPECIFIED")}
        owners = {o: "OB" + o.name for o in self.objs if "OB" + o.name in ids}
        for o, a, ident, _ in self.snap:
            if a is action:
                owners.setdefault(o, ident)
        if not owners:
            bones = {m.group(1) for c in curves(action) for m in [re.match(r'pose\.bones\["(.+?)"\]', c.data_path)] if m}
            for o in self.objs:
                if o.type == "ARMATURE" and (not bones or bones & set(o.data.bones.keys())):
                    owners[o] = None
        if not owners and ids:
            o = root_object(self.objs)
            owners = {o: None} if o else {}
        for o, ident in owners.items():
            if o.animation_data is None:
                o.animation_data_create()
                self.made.append(o)
            o.animation_data.use_nla = False
            self._set(o, action, ident)
            if o.animation_data.action_slot is None:
                fit = list(o.animation_data.action_suitable_slots)
                if fit:
                    o.animation_data.action_slot = fit[0]
        return bool(owners)


# ---------------------------------------------------------------- materials
def material_info(mat):
    """(base color 0-255, comes from an image or nodes?, glows?)"""
    if mat is None:
        return (204, 204, 204), False, False
    if not getattr(mat, "use_nodes", True) or not mat.node_tree:
        return tuple(pixels.to_srgb(np.array(mat.diffuse_color[:3])) * 255), False, False
    out = mat.node_tree.get_output_node("ALL") or mat.node_tree.get_output_node("CYCLES")
    link = out.inputs["Surface"].links[0] if out and out.inputs["Surface"].is_linked else None
    if link is None:
        return (204, 204, 204), False, False
    n = link.from_node
    if n.type == "EMISSION":
        s = n.inputs["Color"]
        return tuple(pixels.to_srgb(np.array(s.default_value[:3])) * 255), s.is_linked, True
    if n.type == "BSDF_PRINCIPLED":
        e, k = n.inputs["Emission Color"], n.inputs["Emission Strength"]
        if (k.is_linked or k.default_value > 0) and (e.is_linked or max(e.default_value[:3]) > 0):
            return tuple(np.clip(pixels.to_srgb(np.array(e.default_value[:3])), 0, 1) * 255), e.is_linked, True
        s = n.inputs["Base Color"]
        return tuple(pixels.to_srgb(np.array(s.default_value[:3])) * 255), s.is_linked, False
    s = n.inputs.get("Color")
    if s and n.type in ("BSDF_DIFFUSE", "BSDF_GLOSSY", "BSDF_METALLIC"):
        return tuple(pixels.to_srgb(np.array(s.default_value[:3])) * 255), s.is_linked, False
    return (204, 204, 204), True, False


def bare(o):
    """Does this object have surfaces without a material?"""
    if o.type not in GEO or o.type in {"VOLUME", "GREASEPENCIL"}:
        return False
    return not len(o.material_slots) or any(s.material is None for s in o.material_slots)


def smoky(o):
    """Is this drawn as smoke or fire instead of a surface? The burning log itself is a surface."""
    if o.type == "VOLUME" or any(m.type == "FLUID" and m.fluid_type == "DOMAIN" and m.domain_settings.domain_type == "GAS" for m in o.modifiers):
        return True
    for s in o.material_slots:
        t = s.material and s.material.node_tree
        out = t and (t.get_output_node("ALL") or t.get_output_node("CYCLES"))
        if out and out.inputs["Volume"].is_linked:
            return True
    return False


def used_materials(objs):
    out = []

    def take(o):
        for s in o.material_slots:
            if s.material and s.material not in out:
                out.append(s.material)
        if o.instance_type == "COLLECTION" and o.instance_collection:
            for c in o.instance_collection.all_objects:
                take(c)
    for o in objs:
        take(o)
    return out


# ---------------------------------------------------------------- camera
class View:
    """The camera for one direction. The camera and lights walk around the model, so the model never moves."""
    def __init__(self, tilt, square, ppm, angle):
        self.t, self.a, self.ppm = math.radians(tilt), math.radians(-angle), ppm
        self.stretch = 1 / math.sin(self.t) if square else 1.0
        c, s = math.cos(self.a), math.sin(self.a)
        st, ct = math.sin(self.t), math.cos(self.t)
        self.right = np.array([c, s, 0.])
        self.up = np.array([-s * st, c * st, ct])
        self.forward = np.array([-s * ct, c * ct, -st])

    def project(self, pts):
        """World offsets from the anchor -> pixels right of and above the anchor."""
        return pts @ self.right * self.ppm, pts @ self.up * self.ppm * self.stretch


def world_points(tmp, objs):
    """Every vertex of the animated model, including instances."""
    dg = tmp.view_layers[0].depsgraph
    dg.update()
    keep, out = set(objs), []
    for inst in dg.object_instances:
        o = inst.object
        owner = inst.parent.original if inst.is_instance and inst.parent else o.original
        if owner not in keep or o.type not in GEO or (inst.is_instance and o.original.hide_render):
            continue
        m = np.array(inst.matrix_world)
        if o.type == "VOLUME" or any(md.type == "FLUID" and md.fluid_type == "DOMAIN" for md in o.modifiers):
            v = np.array(o.bound_box, float)
        else:
            try:
                me = o.to_mesh()
            except RuntimeError:
                me = None
            if me is None or not len(me.vertices):
                continue
            v = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", v)
            v = v.reshape(-1, 3).astype(float)
            o.to_mesh_clear()
        out.append(v @ m[:3, :3].T + m[:3, 3])
    return np.concatenate(out) if out else np.empty((0, 3))


def world_meshes(tmp, objs):
    """[(points, triangles)] of everything visible, including instances. Smoke and point clouds count as the box around them."""
    dg, keep, out = tmp.view_layers[0].depsgraph, set(objs), []
    dg.update()
    for inst in dg.object_instances:
        o = inst.object
        owner = inst.parent.original if inst.is_instance and inst.parent else o.original
        if owner not in keep or o.type not in GEO:
            continue
        m, tri = np.array(inst.matrix_world), None
        try:
            me = o.to_mesh() if o.type != "VOLUME" else None
        except RuntimeError:
            me = None
        if me and len(me.vertices):
            v = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", v)
            me.calc_loop_triangles()
            tri = np.empty(len(me.loop_triangles) * 3, np.int32)
            me.loop_triangles.foreach_get("vertices", tri)
            v, tri = v.reshape(-1, 3), tri.reshape(-1, 3)
            o.to_mesh_clear()
        if tri is None or not len(tri):
            v, tri = np.array(o.bound_box, float), np.array([[a, b, c] for a in range(8) for b in range(a + 1, 8) for c in range(b + 1, 8)])
        out.append((v @ m[:3, :3].T + m[:3, 3], tri))
    return out


def root_points(tmp, objs, more=()):
    """Positions that may carry a model's travel: the main object, and bones without a parent."""
    dg, out = tmp.view_layers[0].depsgraph, []
    for o in list(objs) + [m for m in more if m not in objs]:
        if o.type == "ARMATURE":
            e = o.evaluated_get(dg)
            out.append(np.array(e.matrix_world.translation))
            out += [np.array(e.matrix_world @ b.head) for b in e.pose.bones if b.parent is None]
    root = root_object(objs)
    if root and root.type != "ARMATURE":
        out.append(np.array(root.evaluated_get(dg).matrix_world.translation))
    return out


# ---------------------------------------------------------------- the temporary scene
class Studio:
    """Use as: with Studio(...) as s: s.shoot(...). Everything it makes is removed at the end."""
    def __init__(self, scene, view_layer, objs, cfg):
        self.src, self.layer, self.objs, self.cfg = scene, view_layer, objs, cfg
        self.reach = 0.0                                          # how far the scene stretches from the anchor, for big maps
        self.slices, self.alias, self.sliced = [], {}, None
        self.smoke, self.unseen, self.now, self.count = [], {}, None, 0

    def __enter__(self):
        self.made, self.hidden = [], []
        self.dir = tempfile.mkdtemp(prefix="studio_tools_")
        self.frame = (self.src.frame_current, self.src.frame_subframe)
        try:
            self._build()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def _keep(self, block):
        self.made.append(block)
        return block

    def _build(self):
        cfg, smooth = self.cfg, self.cfg["look"]["look_type"] == "SMOOTH"
        t = self.scene = self.src.copy()
        t.name = "Studio Tools Capture"
        seen = drawn(self.layer)
        for o in t.objects:                                     # hide what isn't part of the model, and all lights
            if o not in self.objs and o in seen and not o.hide_render:    # the rest may be what particles are made of
                self.hidden.append(o)
                o.hide_render = True
        data = t.view_layers.get(self.layer.name) or t.view_layers[0]
        for v in list(t.view_layers):
            if v != data:
                t.view_layers.remove(v)
        data.name = "data"
        # loose objects move into a collection, so a view layer can treat the whole model as one thing
        loose = self._keep(bpy.data.collections.new("ST Loose"))
        t.collection.children.link(loose)
        for o in list(t.collection.objects):
            loose.objects.link(o)
            t.collection.objects.unlink(o)
        for n in ("use_pass_z", "use_pass_normal", "use_pass_diffuse_color", "use_pass_cryptomatte_object", "use_pass_cryptomatte_material"):
            setattr(data, n, True)
        data.pass_cryptomatte_depth = 2
        data.material_override = None
        data.use = True
        excluded = {self._path(p) for p in self._walk(data.layer_collection) if p.exclude}

        r = t.render
        r.use_compositing = r.use_sequencer = r.use_border = r.use_motion_blur = r.use_freestyle = False
        r.use_single_layer = r.use_multiview = False
        r.film_transparent = True
        r.resolution_percentage = 100
        r.use_file_extension = False
        r.use_overwrite, r.use_placeholder = True, False
        r.use_persistent_data = False                             # faster, but it can crash Blender 5.3 when the picture size changes
        r.use_stamp_frame = r.use_stamp_scene = True              # written into the file, and checked after every capture
        im = r.image_settings
        im.media_type = "MULTI_LAYER_IMAGE"
        im.file_format = "OPEN_EXR_MULTILAYER"
        im.color_depth, im.exr_codec, im.use_exr_interleave = "32", "NONE", True
        self.super = SUPER
        # clay light is captured without ambient light, which is added exactly afterwards
        soft = smooth or cfg["softness"] > 0
        n = max(4, cfg["samples"] // SUPER ** 2 * 2) if smooth else max(1, cfg["samples"] // 8) if soft else 1
        if cfg["has_volume"]:
            n = max(n, 4)
        if cfg["renderer"] == "CYCLES":
            r.engine = "CYCLES"
            c = t.cycles
            c.samples, c.use_adaptive_sampling, c.use_denoising = n, False, False
            c.pixel_filter_type, c.filter_width = ("BOX", 1.0) if smooth else ("BOX", .01)
            c.film_exposure = 1
            c.seed, c.use_animated_seed = 0, False
            if not smooth and not cfg["has_volume"]:
                c.max_bounces = 0
            self.samples, self.bounces = n, c.max_bounces
        else:
            r.engine = "BLENDER_EEVEE"
            t.eevee.taa_render_samples = max(n, 1 if smooth else 4)
            if cfg["has_volume"]:
                t.eevee.volumetric_tile_size, t.eevee.volumetric_samples = "2", 128
            r.filter_size = 1.0 if smooth else .01

        w = self._keep(bpy.data.worlds.new("ST World"))
        t.world = w
        if w.node_tree is None:
            w.use_nodes = True
        self.world = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND").inputs
        self.world["Color"].default_value = (*cfg["ambient_color"], 1)
        lit_all_around = smooth or cfg["has_volume"]                  # otherwise soft light is added exactly afterwards
        self.around, self.env = cfg["ambient"] if lit_all_around else 0.0, None
        if cfg.get("hdri") and lit_all_around:
            self.around, nt = cfg["hdri"]["strength"], w.node_tree
            pic, self.env, at = nt.nodes.new("ShaderNodeTexEnvironment"), nt.nodes.new("ShaderNodeMapping"), nt.nodes.new("ShaderNodeTexCoord")
            pic.image = self._keep(bpy.data.images.load(cfg["hdri"]["file"], check_existing=False))
            nt.links.new(at.outputs["Generated"], self.env.inputs[0])
            nt.links.new(self.env.outputs[0], pic.inputs[0])
            nt.links.new(pic.outputs[0], self.world["Color"])
        self.smoke = [o for o in self.objs if smoky(o)] if cfg["has_volume"] else []

        cam = self._keep(bpy.data.cameras.new("ST Camera"))
        self.cam = self._keep(bpy.data.objects.new("ST Camera", cam))
        cam.type, cam.sensor_fit, cam.clip_start, cam.clip_end = "ORTHO", "HORIZONTAL", .01, 10000
        t.collection.objects.link(self.cam)
        t.camera = self.cam
        self.suns, self.sun = [], None
        for name, power, elev, turn, shadow in (("Sun", cfg["sun"], cfg["elevation"], cfg["direction"], True),
                                                ("Fill", cfg["fill"], 30, cfg["direction"] + 110, False),
                                                ("Rim", cfg["rim"], 35, 180 + cfg["direction"] * .5, False)):
            if power <= 0:
                continue
            l = self._keep(bpy.data.lights.new("ST " + name, "SUN"))
            l.energy, l.use_shadow = power, shadow
            l.angle = math.radians(cfg["softness"]) if shadow else 0
            if hasattr(l, "shadow_maximum_resolution"):             # EEVEE: the sharpest shadow edges it can make
                l.shadow_maximum_resolution, l.shadow_filter_radius = 1e-5, 0 if cfg["softness"] <= 0 else 1
            l.color = cfg["sun_color"] if shadow else (1, 1, 1)
            o = self._keep(bpy.data.objects.new("ST " + name, l))
            t.collection.objects.link(o)
            self.suns.append((o, math.radians(90 - elev), math.radians(turn)))
            self.sun = o if shadow else self.sun

        self.clay = None
        if not smooth or cfg["shadow"]:
            m = self.clay = self._keep(bpy.data.materials.new("ST Clay"))
            if m.node_tree is None:
                m.use_nodes = True
            nt = m.node_tree
            nt.nodes.clear()
            o, d = nt.nodes.new("ShaderNodeOutputMaterial"), nt.nodes.new("ShaderNodeBsdfDiffuse")
            d.inputs["Color"].default_value = (1, 1, 1, 1)
            nt.links.new(d.outputs[0], o.inputs["Surface"])
        self.cuts = None
        if cfg.get("cut") or cfg.get("copies"):
            self.cuts = self._keep(bpy.data.collections.new("ST Cut"))
            t.collection.children.link(self.cuts)
        if cfg.get("copies"):                                     # neighbours all around, so details and shadows run on across the edge
            whole = self._keep(bpy.data.collections.new("ST Copies"))
            for o in self.objs:
                whole.objects.link(o)
            dx, dy, dz = cfg["copies"]
            for k, (i, j) in enumerate(((i, j) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j), 1):
                e = self._keep(bpy.data.objects.new("ST Copy", None))
                e.instance_type, e.instance_collection, e.location = "COLLECTION", whole, (i * dx, j * dy, j * dz)
                # bricks that cross the edge exist twice. A hair of distance keeps them from casting shadows on each other
                e.location = e.location + mathutils.Vector((k * 2e-5, k * (1e-4 if dz else 2e-5), k * (2e-5 if dz else -1e-4)))
                self.cuts.objects.link(e)
        if not smooth:
            v = t.view_layers.new("light")
            v.material_override = self.clay
            self._copy_excludes(v, excluded)
        if cfg["shadow"]:
            me = self._keep(bpy.data.meshes.new("ST Ground"))
            me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
            self.ground = self._keep(bpy.data.objects.new("ST Ground", me))
            gc = self._keep(bpy.data.collections.new("ST Ground"))
            t.collection.children.link(gc)
            gc.objects.link(self.ground)
            v = t.view_layers.new("shadow")
            v.material_override = self.clay
            self._copy_excludes(v, excluded)
            for other in t.view_layers:
                if other != v:
                    next(c for c in other.layer_collection.children if c.collection == gc).exclude = True
        # what is rendered together. Clay light and shadows come from the lamps alone, so they can't share a render with smoke
        self.passes = [("data",)] if smooth else [("data",), ("light",)] if self.smoke else [("data", "light")]
        if cfg["shadow"]:
            self.passes.append(("shadow",))

    @staticmethod
    def _walk(lc):
        yield lc
        for c in lc.children:
            yield from Studio._walk(c)

    @staticmethod
    def _path(lc):
        return lc.collection.name

    def _copy_excludes(self, layer, excluded):
        for lc in self._walk(layer.layer_collection):
            if lc.collection.name in excluded and lc != layer.layer_collection:
                lc.exclude = True

    def _setup(self, names):
        """Get the scene ready for one render. The user's own objects are put back in __exit__."""
        t, lamps, shade = self.scene, names in (("light",), ("shadow",)), names == ("shadow",)
        for v in t.view_layers:
            v.use = v.name in names
        self.world["Strength"].default_value = 0 if lamps else self.around
        for o in self.smoke:
            if o.hide_render != lamps:
                o.hide_render = lamps
        for o, _, _ in self.suns:                                 # only the sun makes the shadow on the ground, and an HDRI has its own sun in it
            o.hide_render = shade and o != self.sun or self.env is not None and names == ("data",)
        if self.sun:                                              # for the shadow, just as strong as it takes to make flat ground exactly white
            self.sun.data.energy = math.pi / math.sin(math.radians(self.cfg["elevation"])) if shade else self.cfg["sun"]
            self.sun.data.color = (1, 1, 1) if shade else self.cfg["sun_color"]
        if t.render.engine == "CYCLES":                           # lamps shine directly, so light that bounces only costs time
            t.cycles.max_bounces = 0 if lamps else self.bounces
            t.cycles.samples = min(self.samples, 2) if shade and self.cfg["softness"] <= 0 else self.samples
        if shade:                                                 # the model casts the shadow, but isn't in the picture
            for o in bpy.data.objects:
                if o != self.ground and o.visible_camera:
                    self.unseen[o] = True
                    o.visible_camera = False
        else:
            self._seen()

    def _seen(self):
        for o in self.unseen:
            try:
                o.visible_camera = True
            except ReferenceError:
                pass
        self.unseen = {}

    def __exit__(self, *_):
        self._seen()
        for o in self.smoke:
            try:
                o.hide_render = False
            except ReferenceError:
                pass
        for o in self.hidden:
            try:
                o.hide_render = False
            except ReferenceError:
                pass
        self.hidden = []
        self._unslice()
        if getattr(self, "scene", None):
            bpy.data.scenes.remove(self.scene)
            self.scene = None
        for b in reversed(self.made):
            try:
                bpy.data.batch_remove([b])
            except ReferenceError:
                pass
        self.made = []
        shutil.rmtree(self.dir, ignore_errors=True)
        try:
            self.src.frame_set(self.frame[0], subframe=self.frame[1])
        except ReferenceError:
            pass

    # ---- Cut Line
    def _unslice(self):
        for o in self.slices:
            try:
                me = o.data
                bpy.data.objects.remove(o)
                bpy.data.meshes.remove(me)
            except ReferenceError:
                pass
        self.slices, self.alias = [], {}

    def slice(self, view):
        """Replace the walls with copies that stop at the Cut Line. The real model isn't touched."""
        cut = self.cfg.get("cut")
        if not cut or self.sliced == view.a:
            return
        self._unslice()
        self.sliced = view.a
        dg = self.scene.view_layers[0].depsgraph
        dg.update()
        n = np.array([math.sin(view.a), -math.cos(view.a), 0.])         # from the map toward the camera, level with the ground
        found = []
        for inst in dg.object_instances:
            o = inst.object
            owner = inst.parent.original if inst.is_instance and inst.parent else o.original
            if owner in cut["walls"] and o.type in GEO - {"VOLUME", "GREASEPENCIL", "POINTCLOUD", "CURVES"}:
                found.append((o, inst.matrix_world.copy(), owner))
        for o, m, owner in found:
            me = bpy.data.meshes.new_from_object(o, preserve_all_data_layers=True, depsgraph=dg)
            me.transform(m)
            if m.is_negative:
                me.flip_normals()
            cut_mesh(me, np.array(cut["center"]) + n * cut["distance"], n, cut["keep"])
            c = bpy.data.objects.new("ST Cut", me)
            self.cuts.objects.link(c)
            self.slices.append(c)
            self.alias[c.name] = o.name
            if owner not in self.hidden:
                self.hidden.append(owner)
                owner.hide_render = True
        self.scene.view_layers[0].update()

    def shown(self):
        """The objects that end up in the picture."""
        walls = self.cfg["cut"]["walls"] if self.slices else ()
        return [o for o in self.objs if o not in walls] + self.slices

    def go_to(self, frame):
        self.scene.frame_set(int(frame), subframe=float(frame) - int(frame))

    def shoot(self, view, anchor, box):
        """box = (left, top, width, height) in pixels, measured from the anchor. Returns the captured data."""
        left, top, w, h = box
        s, r, t = self.super, self.scene.render, self.scene
        cx, cy = (left + w / 2) / view.ppm, (top - h / 2) / view.ppm / view.stretch
        far = 200 + max(w, h) / view.ppm * 2 + self.reach * 2
        center = np.asarray(anchor) + view.right * cx + view.up * cy
        self.cam.location = center - view.forward * far
        self.cam.rotation_euler = (math.pi / 2 - view.t, 0, view.a)
        self.cam.data.ortho_scale = w / view.ppm
        self.cam.data.clip_end = far * 2 + 100
        around = self.cfg.get("sun_at", view.a)
        for o, tip, turn in self.suns:
            o.rotation_euler = (tip, 0, around + turn)
        if self.env:
            self.env.inputs["Rotation"].default_value = (0, 0, -(around + self.cfg["hdri"]["turn"]))
        r.resolution_x, r.resolution_y = w * s, h * s
        r.pixel_aspect_x, r.pixel_aspect_y = view.stretch, 1
        if self.cfg["shadow"]:
            self.ground.location = tuple(anchor)
            self.ground.scale = (far * 4,) * 3
        ch, first = {}, None
        for names in self.passes:
            if names != self.now:
                self._setup(names)
                self.now = names
            self.count += 1
            r.filepath = path = os.path.join(self.dir, f"shot{self.count}.exr")
            # Not render(scene=...): in Blender 5.0 that takes the frame number from the scene you have open.
            with bpy.context.temp_override(scene=t):
                bpy.ops.render.render(write_still=True)
            if not os.path.exists(path):
                raise RuntimeError("Blender did not write the capture. Is the disk full, or was the render cancelled?")
            got, text = self._take_in(path)
            if text.get("Scene", t.name) != t.name or int(text.get("Frame", t.frame_current)) != t.frame_current:
                raise RuntimeError(f"Blender rendered the wrong frame ({text.get('Scene')}, {text.get('Frame')}). Please report this")
            ch.update(got)
            first = first or text                                 # the names of the parts are in the first one
        out = self._unpack(ch, first)
        out["depth"] = out["depth"] - far                         # seen from the anchor, so neighbouring pieces fit together
        return out

    @staticmethod
    def _take_in(path):
        """Read a capture and delete the file. A virus scanner may hold on to it for a moment."""
        for k in range(8):
            try:
                got = exr.read(path)
                break
            except OSError:
                if k == 7:
                    raise
                time.sleep(.1)
        try:
            os.remove(path)
        except OSError:
            pass                                                  # the folder goes away at the end anyway
        return got

    def _unpack(self, ch, text):
        def get(lay, names, ends):
            for n in names:
                a = exr.layer(ch, f"{lay}.{n}", ends)
                if a is not None:
                    return a
        comb = get("data", ("Combined",), "RGB")
        alpha = get("data", ("Combined",), "A")
        ids = {k: ch[f"data.Crypto{k}00.r"].view("<u4").copy() for k in ("Object", "Material")}
        light = get("light", ("Combined",), "RGB")
        out = dict(alpha=alpha, combined=comb, mat=ids["Material"], obj=ids["Object"], light=light if light is not None else np.zeros_like(comb),
                   base=get("data", ("Diffuse Color", "DiffCol"), "RGB"), normal=get("data", ("Normal",), "XYZ"),
                   depth=get("data", ("Depth", "Mist"), "Z"))
        if out["base"] is None:
            out["base"] = np.full_like(comb, .6)
        out["names"] = exr.crypto_names(text, "data.CryptoMaterial")
        out["objects"] = {i: self.alias.get(n, n) for i, n in exr.crypto_names(text, "data.CryptoObject").items()}
        sh = get("shadow", ("Combined",), "RGB")
        if sh is not None:
            out["shadow"] = np.clip(1 - sh.mean(-1), 0, 1) if self.sun else np.zeros(sh.shape[:2])          # 0 = lit ground, 1 = full shadow
        return out


def cut_mesh(me, co, no, keep):
    """Remove everything on the camera's side of a standing plane, except what is lower than `keep`. Solid walls are closed again."""
    b = bmesh.new()
    b.from_mesh(me)
    eps = 1e-4

    def everything():
        return b.verts[:] + b.edges[:] + b.faces[:]
    v = np.array([p.co for p in b.verts]).reshape(-1, 3)
    if len(v) and ((v[:, 2] > keep + eps) & ((v - co) @ no > eps)).any():
        bmesh.ops.bisect_plane(b, geom=everything(), dist=eps, plane_co=(0, 0, keep), plane_no=(0, 0, 1))
        bmesh.ops.bisect_plane(b, geom=everything(), dist=eps, plane_co=co, plane_no=no)
        was_open = {e for e in b.edges if len(e.link_faces) < 2}
        gone = []
        for f in b.faces:
            c = f.calc_center_median()
            if c.z > keep + eps and (np.array(c) - co) @ no > eps:
                gone.append(f)
        was_open = {e for e in was_open if e.is_valid}
        bmesh.ops.delete(b, geom=gone, context="FACES")
        rim = [e for e in b.edges if len(e.link_faces) == 1 and e not in was_open]

        def stands(p):
            return abs((np.array(p.co) - co) @ no) < eps * 4

        def lies(p):
            return abs(p.co.z - keep) < eps * 4
        up = [e for e in rim if all(stands(p) for p in e.verts) and not all(lies(p) for p in e.verts)]
        flat = [e for e in rim if all(lies(p) for p in e.verts) and not all(stands(p) for p in e.verts)]
        ends = {}
        for e in up:                                               # where the standing cut meets the flat one
            for p in e.verts:
                if lies(p):
                    ends[p] = ends.get(p, 0) + 1
        side = np.array([-no[1], no[0], 0.])
        ends = sorted((p for p, k in ends.items() if k == 1), key=lambda p: float(np.array(p.co) @ side))
        for p, q in zip(ends[::2], ends[1::2]) if len(ends) % 2 == 0 else ():
            e = b.edges.get((p, q)) or b.edges.new((p, q))
            up.append(e)
            flat.append(e)
        for edges, normal in ((up, no), (flat, (0, 0, 1))):
            mats = [f.material_index for e in edges for f in e.link_faces]
            if len(edges) < 3:
                continue
            try:
                new = [g for g in bmesh.ops.triangle_fill(b, edges=edges, normal=normal)["geom"] if isinstance(g, bmesh.types.BMFace)]
            except RuntimeError:
                new = []
            for f in new:
                f.smooth, f.material_index = False, max(set(mats), key=mats.count) if mats else 0
    b.to_mesh(me)
    b.free()
    me.update()


def view_normals(n, view):
    """World directions -> right, up and toward the viewer, as Godot expects."""
    out = np.dstack([n @ view.right, n @ view.up, n @ -view.forward])
    out[out[..., 2] < 0, 2] *= -1
    return out
