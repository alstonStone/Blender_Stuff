"""The Capture tab: what every kind of capture shares, and characters."""
import math
import os
import time
import bpy
import numpy as np
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
                       PointerProperty, StringProperty)
from bpy_extras.io_utils import ExportHelper, ImportHelper
from . import capture, godot, hdri, output, pixels, style, ui
from .style import P

DIRS16 = ["S", "SSE", "SE", "ESE", "E", "ENE", "NE", "NNE", "N", "NNW", "NW", "WNW", "W", "WSW", "SW", "SSW"]
COUNTS = [("1", "1 direction", "Only the front (S). For effects that look the same from every side"),
          ("4", "4 directions", "S, E, N, W"), ("8", "8 directions", "Adds the diagonals: SE, NE, NW, SW"),
          ("16", "16 directions", "Smoother turning, twice the renders of 8"),
          ("32", "32 directions", "For cars and other long objects, 4 times the renders of 8"),
          ("64", "64 directions", "Very smooth turning for big vehicles, 8 times the renders of 8")]
SIDES = [("RIGHT", "Right", "The character faces right"),
         ("BOTH", "Right and Left", "Also captures the model from its other side, so a sword stays in the correct hand")]
FRAMES = [("SNUG", "Snug", "The frame fits the model closely. The anchor is saved as an offset"),
          ("CENTERED", "Center on Anchor", "The anchor sits at the exact center of the frame. Simple, but often leaves empty space")]
ANCHORS = [("ROOT", "Model's Own Origin", "The origin of the armature or main object. Best when it sits between the feet"),
           ("FLOOR", "Floor Center", "The middle of where the model touches the ground, in the pose shown now"),
           ("WORLD", "Center of the Scene", "The point 0, 0, 0 in Blender")]
MOTION = [("KEEP", "Keep Movement", "Animations that travel move across the frame, which makes the frame bigger"),
          ("PLACE", "Keep In Place", "Steady travel is removed, so a walk stays on the spot. Your game moves the character")]
LOOPS = [("LOOP", "Loop", "Starts over when it ends. A last frame that repeats the first is left out"),
         ("ONCE", "Play Once", "Stops on the last frame. For attacks and deaths"),
         ("PINGPONG", "Back and Forth", "Plays forward, then backward")]
MODES = [("GAME", "Same as the Look", "Use the color choice from the Style tab")] + style.RECOLORS[:3] + [
    ("CUSTOM", "Pick a Color", "Choose one color here. Darker and lighter shades of it are made for you, even without a palette")]
COLOR_BY = [("MATERIAL", "Material", "List the model's materials. Parts that share a material share a color"),
            ("OBJECT", "Object", "List the model's objects, so parts can have different colors even with the same material, or none")]
NTH = ("Main", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth")
TEAM = [("0", "Not a Team Part", "This part keeps its color for every team")] + [
    (str(i + 1), f"{n} Team Color", ("This part takes each team's main color. Use this for most team parts, such as clothes" if i == 0 else
                                     f"This part takes each team's {n.lower()} color, such as a trim. Set those colors in the Style tab"))
    for i, n in enumerate(NTH)]
# The numbers at the end are stored in .blend files. New choices get new numbers.
KINDS = [("CHARACTER", "Character or Vehicle", "Things that move: people, animals, cars, ships. Directions, animations and team colors", 0),
         ("OBJECT", "Object", "Things that stand still: trees, crates, statues. Makes a finished Godot scene with a collision shape for each one", 1),
         ("BUILDING", "Building or Room", "Places with walls that players walk into. The roof and front walls fade away when a player goes inside", 4),
         ("MAP", "Map or Arena", "Large places, captured in small pieces, so the size doesn't matter. Also scrolling layers, and a spin video for social media", 2),
         ("GROUND", "Ground or Tiles", "Repeating ground such as grass, flat details such as puddles, and tiles for Godot's TileMapLayer", 5),
         ("ICON", "Icon or UI", "Small square pictures for inventories, shops and menus", 3),
         ("EFFECT", "Effect", "Fire, smoke, magic and other short animations that look the same from every side", 6)]
PIECE = 512                                                     # largest part rendered at once, in final pixels
BACKS = [("TRANSPARENT", "Transparent", "Only the model is visible. Use this for almost everything"),
         ("BLACK", "Black", "For glowing effects. In Godot, set the material's Blend Mode to Add"),
         ("BRIGHTNESS", "Brightness as Transparency", "Dark parts become see-through. For fire, magic and other glows")]


class Problem(Exception):
    """Something the person can fix. The text is shown as it is."""


def _stale(self, context):
    style.changed(self, context)


def _asset(self, context):
    pass


def _relist(self, context):
    refresh(context)


def directions(sc):
    """How many directions this kind of capture has."""
    p = sc.studio_sprite
    if p.kind == "CHARACTER":
        return (2 if p.sides == "BOTH" else 1) if sc.studio_style.view == "SIDE" else int(p.count)
    return int(sc.studio_object.count) if p.kind == "OBJECT" else 1


def _on_view(self, context):
    n = directions(self.id_data)
    v = n if self.view_dir < 1 else 1 if self.view_dir == n + 1 else min(self.view_dir, n)
    if v != self.view_dir:
        self.view_dir = v


def _on_team(self, context):
    make_room(self.id_data)


def make_room(scene):
    """Colors per Character always covers the team colors that parts of this model use."""
    st = scene.studio_style
    need = max((int(m.team) for m in scene.studio_sprite.materials), default=0)
    if need > st.team_slots:
        st.team_slots = need


style.SLOTS.append(make_room)


class ST_Anim(bpy.types.PropertyGroup):
    kind: StringProperty(default="ACTION")
    action: PointerProperty(type=bpy.types.Action)
    enabled: BoolProperty(name="Capture", default=True, description="Make a sprite sheet of this animation")
    start: FloatProperty(name="First Frame", precision=0, step=100, description="First frame of the animation to capture")
    end: FloatProperty(name="Last Frame", precision=0, step=100, description="Last frame of the animation to capture")
    loop: EnumProperty(name="Playback", items=LOOPS, default="LOOP", description="How Godot plays this animation")


class ST_Mat(bpy.types.PropertyGroup):
    kind: StringProperty(default="MATERIAL")
    color: FloatVectorProperty(name="Color", subtype="COLOR_GAMMA", size=3, min=0, max=1, default=(.76, .23, .21),
                               description="The main color of this part. Its shades are made from it")
    mode: EnumProperty(name="Colors", items=MODES, default="GAME", description="How this material gets its colors")
    ramp: StringProperty(name="Section", description="The palette section this material uses. Empty = the section closest to its own color")
    open: BoolProperty(name="More Options", description="Show how this material gets its colors")
    shift: FloatProperty(name="Brightness", default=0, min=-1, max=1,
                         description="Moves this material up or down its ramp. Lower it for dark parts such as eyes, raise it for bright parts")
    team: EnumProperty(name="Team Color", items=TEAM, default="0", update=_on_team, description="Mark this part if its color should change with the team")


class ST_Sprite(bpy.types.PropertyGroup):
    home = "sprites"                                              # the folder inside the Godot project
    kind: EnumProperty(name="Capture", items=KINDS, default="CHARACTER", description="What you are capturing. The settings below change to match")
    show_team: IntProperty(name="Show Team", default=0, min=0, description="The team shown in the preview")

    # saved in the game's style file
    count: P(EnumProperty, "Directions", "How many directions the character can face", items=COUNTS, default="8", update=_stale)
    sides: P(EnumProperty, "Facing", "Which ways the character can face", items=SIDES, default="RIGHT", update=_stale)
    frame_mode: P(EnumProperty, "Frame Size", "How big each frame is", items=FRAMES, default="SNUG", update=_stale)
    border: P(IntProperty, "Border", "Empty pixels kept around the model on every side", default=0, min=0, max=64, update=_stale)
    step: P(IntProperty, "Frame Step", "1 = every frame. 2 = every second frame, for a choppier retro feel and smaller sheets. The playing time stays the same",
            default=1, min=1, max=60, update=_stale)
    motion: P(EnumProperty, "Movement", "What to do with animations that travel away from where they start", items=MOTION, default="KEEP", update=_stale)
    anchor: P(EnumProperty, "Anchor", "The point that stays put, normally where the model touches the ground", items=ANCHORS, default="ROOT", update=_stale)
    save_tres: P(BoolProperty, "Godot Scene", "A folder with a ready-made scene to drag into your player. Every animation is named and timed, and the feet stand on the right spot. "
                 "Off = only the pictures, to set up yourself", default=True, update=_stale)
    save_normal: P(BoolProperty, "Normal Maps", "Extra sheets that let torches and spells in Godot light the correct side of the sprite", default=True, update=_stale)
    save_map: P(BoolProperty, "Team Color Maps", "Extra sheets that mark the team parts, so Godot can change team colors while the game runs. Only made when a material is a team part",
                default=True, update=_stale)
    save_teams: P(BoolProperty, "Sheet per Team", "Save finished sheets for every team you tick, from one render. Each team gets its own scene, unless the scene has a Team choice",
                  default=False, update=_stale)
    save_shadow: P(BoolProperty, "Ground Shadows", "The model's shadow on the ground, as separate sheets to draw underneath", default=False, update=_stale)
    shadow_strength: P(FloatProperty, "Shadow Strength", "How dark the ground shadow is", default=.4, min=.05, max=1, update=_stale)
    save_frames: P(BoolProperty, "Single Frames", "Also save every frame as its own picture", default=False, update=_stale)
    save_gif: P(BoolProperty, "Preview GIF", "Also save a small moving preview of each animation", default=True, update=_stale)
    folder: P(StringProperty, "Save To", "Empty = the folder named sprites in your Godot project. Or choose your own folder for finished sprites", subtype="DIR_PATH",
              options=set(style.PATH_OPTIONS), update=_stale)
    res_folder: StringProperty(default="res://sprites")                    # only so version 3.3 can still read the style

    # about this model only
    source: PointerProperty(type=bpy.types.Collection, name="Collection", description="Capture only this collection. Empty = everything visible in the scene")
    imported: PointerProperty(type=bpy.types.Collection)
    animations: CollectionProperty(type=ST_Anim)
    materials: CollectionProperty(type=ST_Mat)
    color_by: EnumProperty(name="Color By", items=COLOR_BY, default="MATERIAL", description="What gets its own color", update=_relist)
    sprite_name: StringProperty(name="Sprite Name", default="", description="Used for the folder and file names. Empty = the name of the collection or file")
    height: FloatProperty(name="Height", default=0, min=0, max=1000, precision=2,
                          description="0 = use the model's real size. Type a height to capture the model at another size, without changing it")
    offset: FloatVectorProperty(name="Move Anchor", size=3, subtype="TRANSLATION", description="Moves the anchor, in meters: right, back and up as you look at the front")
    background: EnumProperty(name="Background", items=BACKS, default="TRANSPARENT", description="What is behind the model")
    look: StringProperty(name="Look", description="Empty = the game's look. Pick another look for characters only")
    lock: BoolProperty(name="Lock Frame Size", default=False,
                       description="Never make frames smaller than the largest one so far, so later animations of this character match")
    locked: FloatVectorProperty(size=4)
    skipped: StringProperty()
    view_dir: IntProperty(name="Direction", default=1, min=0, max=65, update=_on_view,
                          description="Which direction to preview. 1 is the first (S, or right in Side View). After the last one it starts over")

    show_mats: BoolProperty(name="Materials", default=True, description="Show the materials and how they are colored")
    info: StringProperty()
    seconds: FloatProperty()
    progress: FloatProperty()
    task: StringProperty()
    shown: StringProperty()


SAVED = [(k, k) for k in ("count", "sides", "frame_mode", "border", "step", "motion", "anchor", "save_tres", "save_normal", "save_map",
                          "save_teams", "save_shadow", "shadow_strength", "save_frames", "save_gif", "folder", "res_folder")]
style.TOOLS["sprite_studio"] = (lambda scene: scene.studio_sprite, SAVED)


def _renamed(scene, old, new):
    p = scene.studio_sprite
    for m in p.materials:
        if m.ramp == old:
            m.ramp = new
    p.skipped = "\n".join(new if n == old else n for n in p.skipped.split("\n"))


style.RENAMED.append(_renamed)


# ---------------------------------------------------------------- reading the model
def objects(context):
    p = context.scene.studio_sprite
    return capture.visible_objects(context.scene, context.view_layer, p.source)


GROUPS = {"CHARACTER": lambda sc: sc.studio_sprite, "OBJECT": lambda sc: sc.studio_object, "MAP": lambda sc: sc.studio_map, "ICON": lambda sc: sc.studio_icon,
          "BUILDING": lambda sc: sc.studio_building, "GROUND": lambda sc: sc.studio_ground, "EFFECT": lambda sc: sc.studio_effect}


def options(scene):
    """The settings of the kind of capture chosen now."""
    return GROUPS[scene.studio_sprite.kind](scene)


def with_scene(o):
    """Should this capture become a Godot scene?"""
    return bool(getattr(o, "save_tres", False) or getattr(o, "save_scene", False))


def default_name(context):
    p = context.scene.studio_sprite
    if p.sprite_name.strip():
        return style.safe(p.sprite_name.strip())
    if p.source:
        return style.safe(p.source.name)
    return style.safe(os.path.splitext(os.path.basename(bpy.data.filepath))[0] or "sprite")


def refresh(context):
    """Update the animation and material lists, keeping the choices already made."""
    sc, p = context.scene, context.scene.studio_sprite
    objs = objects(context)
    want = [("STATIC", "Static Pose", None, sc.frame_current, sc.frame_current)]
    acts = [a for a in bpy.data.actions if capture.fits(a, objs)]
    for a in sorted(acts, key=lambda a: a.name.lower()):
        s, e = a.frame_range
        want.append(("ACTION", a.name, a, round(s), round(e)))
    want.append(("TIMELINE", "Scene Timeline", None, sc.frame_start, sc.frame_end))
    same = [(i.kind, i.action) for i in p.animations] == [(w[0], w[2]) for w in want]
    old = {(i.kind, i.action.name if i.action else ""): (i.enabled, i.start, i.end, i.loop, i.name) for i in p.animations}
    if not same:
        p.animations.clear()
    for kind, name, act, s, e in want if not same else ():
        i = p.animations.add()
        i.kind, i.name = kind, name
        i.action = act
        was = old.get((kind, act.name if act else ""))
        if was:
            i.enabled, i.start, i.end, i.loop, i.name = was
            if kind == "STATIC":
                i.start = i.end = s
        else:
            i.start, i.end = s, e
            i.enabled = kind == "ACTION" or (kind == "STATIC" and not acts)
            low = name.lower()
            if any(w in low for w in ("attack", "death", "die", "hit", "hurt", "jump", "shoot", "cast", "swing", "slash")):
                i.loop = "ONCE"
    if p.color_by == "OBJECT":
        parts = [("OBJECT", o.name) for o in objs if o.type in capture.GEO]
    else:
        parts = [("MATERIAL", m.name) for m in capture.used_materials(objs)]
        parts += [("OBJECT", o.name) for o in objs if capture.bare(o)]
    if [(m.kind, m.name) for m in p.materials] != parts:
        keep = {(m.kind, m.name): (m.mode, m.ramp, m.team, m.shift, tuple(m.color)) for m in p.materials}
        p.materials.clear()
        for kind, n in parts:
            m = p.materials.add()
            m.name, m.kind = n, kind
            if (kind, n) in keep:
                m.mode, m.ramp, m.team, m.shift, m.color = keep[kind, n]
    make_room(sc)
    for fn in RELIST:
        fn(context, objs)
    return objs


RELIST = []          # lists that other kinds of capture keep up to date


def unbaked(scene, objs):
    out = []
    for o in objs:
        for m in o.modifiers:
            if m.type == "FLUID" and m.fluid_type == "DOMAIN" and m.domain_settings and not m.domain_settings.has_cache_baked_any:
                out.append(o.name)
            elif m.type in {"CLOTH", "SOFT_BODY"} and not m.point_cache.is_baked:
                out.append(o.name)
            elif m.type == "PARTICLE_SYSTEM" and m.particle_system.settings.type == "EMITTER" and not m.particle_system.point_cache.is_baked:
                out.append(o.name)
        if o.rigid_body and scene.rigidbody_world and not scene.rigidbody_world.point_cache.is_baked:
            out.append(o.name)
    return sorted(set(out))


class Setup:
    """Everything one capture needs, worked out from the panels. `objs` limits it to a part of the scene."""
    def __init__(self, context, objs=None):
        self.context = context
        sc, st, p = context.scene, context.scene.studio_style, context.scene.studio_sprite
        if not st.ready:
            raise Problem("Load or create a game style first, at the top of the tab")
        self.scene, self.st, self.p, self.kind, self.o = sc, st, p, p.kind, options(sc)
        everything = refresh(context) if objs is None else objs
        self.objs = everything
        self.border, self.step = getattr(self.o, "border", 0), getattr(self.o, "step", 1)
        self.back = p.background if p.kind in ("CHARACTER", "OBJECT", "MAP", "ICON") else "BRIGHTNESS" if p.kind == "EFFECT" and self.o.glow else "TRANSPARENT"
        if not any(o.type in capture.GEO or o.instance_type == "COLLECTION" for o in self.objs):
            raise Problem("Nothing to capture. Open or import a model, and check that it isn't hidden from renders")
        self.anims = [a for a in p.animations if a.enabled] if self.kind == "CHARACTER" else []
        self.side = st.view == "SIDE" and self.kind == "CHARACTER"       # only characters are turned to face right
        self.look = style.look_values(st, self.o.look or None)
        self.look["blend"] = int(self.look["bands"]) < 0
        if self.kind == "GROUND" and (self.o.make != "PLATFORM" or self.look["look_type"] == "SMOOTH"):
            self.look["outer"] = False                                    # an outline would show at every edge
        if self.kind == "EFFECT" and any(capture.smoky(x) for x in self.objs):
            self.look["outer"] = False                                    # smoke has no edge to draw a line around
        if self.kind == "EFFECT" and self.o.glow:
            self.look["lines"] = self.look["outer"] = False               # dark lines would be holes in the light
        self.look["bands"], self.look["dark"] = max(int(self.look["bands"]), 0), style.dark(st)
        self.smooth = self.look["look_type"] == "SMOOTH"
        skipped = set(p.skipped.split("\n"))
        self.sections = {n: c for n, c in style.sections_dict(st).items() if n not in skipped}
        self.palette = style.all_colors(st, self.sections)
        one = self.sections.get(self.look["one_ramp"])
        self.look["one_ramp"] = one or style.RETRO
        if not self.look["auto_dark"]:
            self.look["dark"] = style._srgb255(self.look["dark_color"])
        elif self.palette:
            self.look["dark"] = min(self.palette, key=lambda c: pixels.oklab(c)[0])
        else:
            self.look["dark"] = tuple(int(v) for v in pixels.FALLBACK_DARK)
        n = 1 if self.side else int(getattr(self.o, "count", "1"))
        if self.kind in ("MAP", "ICON", "BUILDING"):
            self.dirs = [("front", "S", float(self.o.turn))]
        elif self.side:
            self.dirs = [("right", "E", 90.0)] + ([("left", "W", 270.0)] if p.sides == "BOTH" else [])
        else:
            self.dirs = []
            for i in range(n):
                a = i * 360 / n
                name = f"{a:06.2f}" if n > 16 else DIRS16[int(round(a / 22.5)) % 16]
                self.dirs.append((name, name, a))
        self.volumes = any(capture.smoky(o) for o in self.objs)
        self.glow = self.kind == "EFFECT" and self.o.glow
        self.front_on = False                                             # platform tiles are always seen straight from the side
        elev, turn = style.sun(st)
        self.level = st.view == "SIDE" and style.tilt(st) < 1             # the ground is only a line
        self.shadow = getattr(self.o, "save_shadow", False) and not self.level
        self.cfg = dict(look=self.look, renderer=st.renderer, samples=st.samples, sun=st.sun_strength, sun_color=tuple(st.sun_color),
                        softness=st.sun_softness, elevation=elev, direction=turn, ambient=st.ambient, ambient_color=tuple(st.ambient_color),
                        fill=st.fill, rim=st.rim, shadow=self.shadow, has_volume=self.volumes)
        self.sky = None
        if st.light_from == "HDRI":
            self.use_hdri(style.full_path(st.hdri_file, st))
        if self.look["recolor"] == "ONE_RAMP":
            self.look["dark"] = min(self.look["one_ramp"], key=lambda c: pixels.oklab(c)[0])
        self.sources, self.first = {}, team_ramps(st, st.teams[0])        # pictures are made for the first team, the others are recolored
        for item in p.materials:
            if item.kind == "OBJECT":
                o = bpy.data.objects.get(item.name)
                self.sources["object", item.name] = item, next((x.material for x in o.material_slots if x.material), None) if o else None
            else:
                self.sources[item.name] = item, bpy.data.materials.get(item.name)
        self.mats = {k: self.resolve(*v) for k, v in self.sources.items()}
        mine = {m.name for m in capture.used_materials(self.objs)} | {("object", o.name) for o in self.objs}
        self.smoke = {m.name for o in self.objs if capture.smoky(o) for m in capture.used_materials([o])}
        self.has_team = any(m["team"] for k, m in self.mats.items() if k in mine)
        self.grow = self.look["thickness"] if self.look["outline"] != "NONE" and self.look["outer"] else 0
        self.notes = []

    def use_hdri(self, file):
        """The HDRI replaces every other light: its brightest spot becomes the sun, and the rest a soft sky."""
        st, again = self.st, "Choose it again in the Style tab under Light, or switch to Sun"
        if not os.path.isfile(file):
            raise Problem(f"Can't find the HDRI {os.path.basename(file)}. {again}" if file else "No HDRI is chosen yet. " + again.replace("it again", "one"))
        try:
            q = self.sky = hdri.tuned(file, st.hdri_turn, st.hdri_bright, self.o.tilt if self.kind == "ICON" else style.tilt(st), self.smooth)
            info = os.stat(file)
        except (RuntimeError, ValueError, OSError) as e:
            raise Problem(f"Blender can't read the HDRI {os.path.basename(file)}. {again}") from e
        self.cfg.update(sun=q["sun"], sun_color=q["sun_color"], elevation=q["elevation"], direction=q["direction"], softness=0, ambient=0, fill=0, rim=0,
                        hdri=dict(file=file, strength=q["strength"], turn=q["turn"], stamp=[info.st_mtime_ns, info.st_size]))

    def closest_section(self, base):
        """The section whose ramp passes closest to a color, and where on that ramp it is (0 dark, 1 light)."""
        best, where, dist = None, .6, 1e9
        b = pixels.oklab(base) * [.45, 1, 1]
        for n, cols in self.sections.items():
            c = pixels.oklab(np.array(cols, float)) * [.45, 1, 1]
            if len(c) == 1:
                tries = [(float(np.linalg.norm(c[0] - b)), .6)]
            else:
                tries = []
                for i in range(len(c) - 1):
                    s = c[i + 1] - c[i]
                    t = float(np.clip((b - c[i]) @ s / max(s @ s, 1e-9), 0, 1))
                    tries.append((float(np.linalg.norm(c[i] + s * t - b)), (i + t) / (len(c) - 1)))
            d, w = min(tries)
            if d < dist - 1e-6:
                best, where, dist = n, w, d
        return best, where

    def resolve(self, item, mat):
        base, textured, glow = capture.material_info(mat)
        mode = item.mode if item and item.mode != "GAME" else self.look["recolor"]
        own = None
        if mode == "CUSTOM":                                          # one picked color: build its shades, no palette needed
            base, textured = style._srgb255(item.color), False
            own = pixels.suggest_ramp(base, max(self.look["bands"] or 9, 4))
        team = int(item.team) if item else 0
        if team > self.st.team_slots or self.look["recolor"] == "ONE_RAMP" and mode == "ONE_RAMP":
            team = 0
        ramp, shift = None, item.shift if item else 0.0
        if team:
            ramp = self.first.get(team)
        elif mode == "RAMP":
            ramp = self.sections.get(item.ramp) if item else None
            if ramp is None and textured:                             # one ramp would wipe out a painted texture
                mode = "CLOSEST" if self.palette else "ORIGINAL"
        if own is not None and not team:
            ramp = own
        if ramp is None and self.sections and (team or mode == "RAMP"):
            name, where = self.closest_section(base)
            ramp = self.sections[name]
            if not team:
                shift += (where - .6) * .75                       # a dark material stays dark on its ramp
            elif self.smooth:
                self.first[team] = ramp                           # needed to take this color out again for the other teams
        if team and ramp is None:
            team = 0
        return dict(mode=mode, base=base, textured=textured, glow=glow, ramp=ramp, team=team, shift=shift)

    def ids(self, names):
        """Material ids in the capture -> how to color them."""
        out = {}
        if names.get("by object"):
            for i, n in names["by object"].items():
                out[i] = self.mats.get(("object", n)) or self.resolve(None, None)
        for i, n in names.items():
            if i == "by object":
                continue
            if n in self.smoke:
                continue
            if n in self.mats:
                out[i] = self.mats[n]
            elif n == "default_surface" or n not in ("default_volume",):
                out[i] = self.resolve(None, bpy.data.materials.get(n))
        return out

    # ---- measuring
    def view(self, angle, ppm=None):
        if self.kind == "ICON":
            return capture.View(self.o.tilt, False, ppm or self.ppm, angle)
        if self.front_on:
            return capture.View(0, False, ppm or self.ppm, angle)
        return capture.View(style.tilt(self.st), style.square(self.st), ppm or self.ppm, angle)

    def prepare(self, studio):
        """Find the anchor, the size and the scale, in the pose shown now."""
        sc = self.scene
        studio.go_to(sc.frame_current)
        pts = capture.world_points(studio.scene, self.objs)
        if not len(pts):
            raise Problem("The model has no visible geometry")
        self.low, high = pts[:, 2].min(), pts[:, 2].max()
        self.tall = max(high - self.low, 1e-6)
        near = pts[pts[:, 2] < self.low + self.tall * .06]
        mid = (near.min(0) + near.max(0)) / 2
        kind = getattr(self.o, "anchor", "WORLD")
        if kind == "WORLD":
            a = np.zeros(3)
        elif kind == "FLOOR":
            a = np.array([mid[0], mid[1], self.low])
        else:
            root = capture.root_object(self.objs)
            dg = studio.scene.view_layers[0].depsgraph
            a = np.array(root.evaluated_get(dg).matrix_world.translation)
        person = self.kind == "CHARACTER"
        self.anchor = a + (np.array(self.p.offset) if person else 0)
        self.foot = (near.max(0) - near.min(0)) / 2
        self.ppm = style.ppm(self.st) * (self.p.height / self.tall if person and self.p.height > 0 else 1)
        off = self.anchor[2] - self.low
        if person and abs(off) > self.tall * .08 and not self.volumes:
            self.notes.append(f"! The anchor is {abs(off):.2f} m {'above' if off > 0 else 'below'} the bottom of the model. "
                              "If the sprite should stand on the ground, set Anchor to Floor Center")
        if person and self.p.height == 0 and not .15 <= self.tall <= 60:
            self.notes.append(f"! The model is {self.tall:.3g} m tall. If that is wrong, type the right Height")

    def frames(self, a):
        s, e = int(round(a.start)), int(round(a.end))
        return [s] if a.kind == "STATIC" or e <= s else list(range(s, e + 1, self.step))

    def measure(self, studio, swap, anims):
        """Goes through every frame once. Fills self.jobs and the frame size."""
        views = [self.view(d[2]) for d in self.dirs]
        R, U = np.array([v.right for v in views]).T, np.array([v.up for v in views]).T
        ext = np.array([1e9, -1e9, 1e9, -1e9])
        sext = ext.copy()
        self.jobs = []
        for a in anims:
            if not swap.play(a.action if a.kind == "ACTION" else None):
                self.notes.append(f"! '{a.name}' doesn't fit this model, so it was skipped")
                continue
            fr, cloud, tracks = self.frames(a), [], None
            last = int(round(a.end))
            for f in fr + ([last] if fr[-1] != last and len(fr) > 1 else []):
                studio.go_to(f)
                cloud.append(capture.world_points(studio.scene, self.objs))
                roots = capture.root_points(studio.scene, self.objs, swap.objs)
                tracks = [[] for _ in roots] if tracks is None else tracks
                for t, r in zip(tracks, roots):
                    t.append(r)
                yield f"Measuring {a.name}"
            if self.kind == "EFFECT" and any(len(c) for c in cloud):         # sparks may not exist in every frame
                full = next(c for c in cloud if len(c))
                cloud = [c if len(c) else full for c in cloud]
            if any(len(c) == 0 for c in cloud):
                raise Problem(f"The model disappears during '{a.name}'. Check its frame range")
            travel = np.zeros(3)
            if len(fr) > 1:
                travel = cloud[-1].mean(0) - cloud[0].mean(0)
                travel[2] = 0
            far = float(np.linalg.norm(travel)) > .12 * self.tall
            move = np.zeros((len(cloud), 3))
            if far and getattr(self.o, "motion", "KEEP") == "PLACE":
                times = np.array((fr + [last])[:len(cloud)], float)
                along = travel / np.linalg.norm(travel)
                gone = np.linalg.norm(travel) * (times - times[0]) / max(times[-1] - times[0], 1)
                for path in tracks:                                # follow the real speed when a root moves the model
                    path = (np.array(path)[:, :3] - path[0][:3]) @ along
                    if abs(path[-1] - np.linalg.norm(travel)) < .1 * np.linalg.norm(travel):
                        gone = path
                        break
                move = gone[:, None] * along
            elif far and a.kind == "ACTION":
                self.notes.append(f"! '{a.name}' travels {np.linalg.norm(travel):.2f} m. Set Movement to Keep In Place if your game moves the character")
            if a.loop == "LOOP" and self.kind != "EFFECT" and len(fr) > 2 and fr[-1] == last and len(cloud[0]) == len(cloud[len(fr) - 1]):
                gap = np.abs(cloud[len(fr) - 1] - move[len(fr) - 1] - cloud[0]).max()
                if gap < .01 * self.tall:
                    fr = fr[:-1]
            for c, mv in zip(cloud[:len(fr)], move):
                q = c - self.anchor - mv
                x, y = q @ R * self.ppm, q @ U * self.ppm * views[0].stretch
                ext = np.array([min(ext[0], x.min()), max(ext[1], x.max()), min(ext[2], y.min()), max(ext[3], y.max())])
                if self.shadow:
                    for k, v in enumerate(views):
                        tip, turn = math.radians(90 - self.cfg["elevation"]), v.a + math.radians(self.cfg["direction"])
                        beam = np.array([math.sin(tip) * -math.sin(turn), math.sin(tip) * math.cos(turn), -math.cos(tip)])
                        z = np.maximum(q[:, 2:3], 0)
                        g = q - beam / beam[2] * z
                        g[:, 2] = 0
                        sx, sy = v.project(g)
                        sext = np.array([min(sext[0], sx.min()), max(sext[1], sx.max()), min(sext[2], sy.min()), max(sext[3], sy.max())])
            self.jobs.append(dict(anim=a, frames=fr, move=move[:len(fr)]))
        if not self.jobs:
            raise Problem("Tick at least one animation to capture")
        self.box = self.fit(ext, self.grow + self.border, True)
        self.shadow_box = self.fit(sext, 1 + int(self.cfg["softness"] / 8), False) if self.shadow else None

    def fit(self, ext, extra, main):
        """Whole pixels around the model: (left, top, width, height) from the anchor."""
        l, r = math.floor(ext[0] + .02) - extra, math.ceil(ext[1] - .02) + extra
        b, t = math.floor(ext[2] + .02) - extra, math.ceil(ext[3] - .02) + extra
        p, main = self.p, main and self.kind == "CHARACTER"
        if main and p.lock and any(p.locked):
            l, r, b, t = min(l, int(p.locked[0])), max(r, int(p.locked[1])), min(b, int(p.locked[2])), max(t, int(p.locked[3]))
        if main:
            self.keep = (l, r, b, t)
        if main and p.frame_mode == "CENTERED":
            hw, hh = max(-l, r, 1), max(-b, t, 1)
            return -hw, hh, hw * 2, hh * 2
        w, h = max(r - l, 1), max(t - b, 1)
        return l, t, w + w % 2, h + h % 2

    # ---- one picture
    def parts(self, raw):
        """Pixels that are colored by object get the object's id instead of a material id."""
        bare = [i for i, n in raw["names"].items() if n == "default_surface"]
        m = np.ones(raw["mat"].shape, bool) if self.p.color_by == "OBJECT" else np.isin(raw["mat"], bare)
        m &= raw["obj"] != 0
        names = dict(raw["names"])
        if m.any():
            raw = {**raw, "mat": np.where(m, raw["obj"], raw["mat"])}
            here = set(np.unique(raw["obj"][m]).tolist())
            names["by object"] = {i: n for i, n in raw["objects"].items() if i in here}
        return raw, names

    def settle(self, raw, view, seen=None):
        """The slow half: one value per pixel. Doesn't depend on any color choice, so previews can reuse it."""
        raw, names = self.parts(raw)
        soft = None
        if self.kind == "EFFECT":
            light = np.clip(pixels.to_srgb(raw["combined"].max(-1)), 0, 1)    # pure light, such as a flame, has no surface of its own
            soft = light if self.glow else np.maximum(np.clip(raw["alpha"], 0, 1), light * (raw["alpha"] < .01))
            raw = {**raw, "alpha": soft}
            if not self.smooth:
                part = pixels._cells(soft, self.super).mean(-1) >= (.08 if self.glow else .15)
                raw["alpha"] = part.repeat(self.super, 0).repeat(self.super, 1).astype(np.float32)
        q = pixels.reduce({k: raw[k] for k in ("alpha", "mat", "obj", "light", "base", "normal", "depth", "combined")}, self.super, seen)
        q["n"] = capture.view_normals(q["n"], view)
        if self.sky and not self.smooth:                                      # the soft light depends only on where a surface faces
            q["light"] = q["light"] + hdri.shine(self.sky["sky"], q["n"] @ hdri.rig(view), self.cfg.get("sun_at", view.a) + self.sky["turn"])
        if soft is not None:
            thin = pixels._cells(soft, self.super).mean(-1)
            if self.volumes and not self.smooth:                              # smoke is grainy, so even it out a little
                fog = {i for i, n in names.items() if n in self.smoke or n == "default_volume"} | {0}
                m = q["a"] & np.isin(q["mat"], list(fog))
                q["comb"], thin = np.where(m[..., None], pixels.calm(q["comb"], m), q["comb"]), np.where(m, pixels.calm(thin, m), thin)
            if not self.glow:
                q["soft"] = thin
        if "shadow" in raw:
            q["shadow"] = pixels._cells(raw["shadow"], self.super).mean(-1)
        return q, names, {k: raw[k] for k in ("combined", "alpha", "mat", "base")} if self.smooth else None

    def grab(self, studio, view, anchor, box):
        """Capture an area of any size. Large areas are rendered in pieces, so they can't fill up the memory."""
        l, t, w, h = box
        if w <= PIECE and h <= PIECE:
            return self.settle(studio.shoot(view, anchor, box), view)
        seen, rows, names = {}, [], {}
        for y in range(0, h, PIECE):
            row = []
            for x in range(0, w, PIECE):
                part = (l + x, t - y, min(PIECE, w - x), min(PIECE, h - y))
                q, n, raw = self.settle(studio.shoot(view, anchor, part), view, seen)
                names = {**names, **n, "by object": {**names.get("by object", {}), **n.get("by object", {})}}
                row.append((q, raw))
            rows.append(row)

        def join(i):
            return {k: np.concatenate([np.concatenate([p[i][k] for p in row], 1) for row in rows], 0) for k in rows[0][0][i]}
        return join(0), names, join(1) if self.smooth else None

    def check_size(self, w, h, pictures=1, what="One picture", most=1 << 40):
        """Stop before a render that this computer can't finish."""
        each = w * h * (900 if self.smooth else 420) + pictures * w * h * 24
        free = capture.free_memory()
        if each > free * .75 or max(w, h) > 16384 or w * h > most:
            gb = max(each / 2 ** 30, .1)
            raise Problem(f"{what} would be {w:,} x {h:,} pixels" + (f", {pictures} times" if pictures > 1 else "") + f", at {self.ppm:g} pixels per meter. "
                          + (f"That needs about {gb:.0f} GB of memory, and {free / 2 ** 30:.0f} GB is free. " if each > free * .75 else "That is too much for one picture. ")
                          + ("For a large place, set Capture to Map or Arena, which renders in small pieces. " if self.kind != "MAP" and max(w, h) > 2000 else "")
                          + ("Otherwise, use fewer pixels per meter" if self.kind == "OBJECT" else "Otherwise, use fewer pixels per meter, a smaller Height or fewer directions"
                             if self.kind == "CHARACTER" else "Use fewer pixels per meter"))

    def shade(self, ready, at=None):
        q, names, raw = ready
        q = dict(q)
        if at:
            q["at"] = at
        ids = self.ids(names)
        if self.smooth:
            soft = pixels.soft_team(raw, ids, self.super)
        q["ids"] = ids
        if self.smooth:
            q.update(soft)
        else:
            amb = np.array(self.cfg["ambient_color"]) * self.cfg["ambient"]
            q["x"], q["tint"] = pixels.light_level(q, amb, self.look["balance"] + (self.sky["shift"] if self.sky else 0))
            for i, m in q["ids"].items():
                if not (q["mat"] == i).any():
                    continue
                if m["shift"]:
                    q["x"][q["mat"] == i] += m["shift"]
                if m["textured"] and m["ramp"] is not None:           # painted detail moves pixels along the ramp
                    k = q["mat"] == i
                    q["x"][k] += (pixels.oklab(pixels.to_srgb(q["base"][k]) * 255)[:, 0] - .6) * .75
            b = self.look["bands"]
            q["f"] = pixels.shade_index(q, q["x"], b, self.look["dither"] * self.look["dither_amount"], self.look["cleanup"]) if b else None
        return q

    def color(self, q):
        if self.smooth:
            got = pixels.compose_smooth(q, self.look, self.palette, self.ppm)
        else:
            got = pixels.compose(q, q["x"], q["tint"], q["f"], q["ids"], self.look, self.palette, self.ppm)
        return (pixels.background(got[0], self.back),) + got[1:]

    def shadow_picture(self, q):
        d = q["shadow"]
        a = np.where(d < .04, 0, d) if self.smooth or self.cfg["softness"] > 0 else (d > .5).astype(float)
        out = np.zeros(d.shape + (4,), np.uint8)
        out[..., 3] = np.rint(a * self.o.shadow_strength * 255)
        return out

    def canvas(self):
        """The area to render: the frame, plus its shadow."""
        if not self.shadow_box:
            return self.box
        (l, t, w, h), (sl, st, sw, sh) = self.box, self.shadow_box
        nl, nt = min(l, sl), max(t, st)
        return nl, nt, max(l + w, sl + sw) - nl, nt - min(t - h, st - sh)

    @staticmethod
    def crop(a, canvas, box):
        y, x = canvas[1] - box[1], box[0] - canvas[0]
        return a[y:y + box[3], x:x + box[2]]


# ---------------------------------------------------------------- jobs: generators that yield (part done, text)
JOBS = {}           # kind -> dict(check, render, take, files, label)


def job_check(context):
    S = Setup(context)
    if not S.anims:
        raise Problem("Tick at least one animation to capture")
    swap = capture.Actions(S.objs)
    try:
        with capture.Studio(S.scene, context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            S.prepare(studio)
            for i, t in enumerate(S.measure(studio, swap, S.anims)):
                yield min(.95, i / 60), t
    finally:
        swap.restore()
    S.check_size(*S.box[2:], max(len(j["frames"]) for j in S.jobs) * len(S.dirs), "One frame")
    report(S)


def report(S, done=False):
    p, st = S.p, S.st
    w, h = S.box[2:]
    n = sum(len(j["frames"]) for j in S.jobs) * len(S.dirs)
    out = [f"Pictures: {n}" + (f", about {clock(n * p.seconds)}" if p.seconds and not done else ""), f"Frame: {w} x {h} pixels",
           f"Model: {S.tall * (p.height / S.tall if p.height else 1):.2f} m tall"]
    for j in S.jobs:
        pages = output.layout(len(S.dirs), len(j["frames"]), w, h, int(st.max_size))
        g = pages[0]
        out.append(f"{j['anim'].name}: {len(j['frames'])} frames, " + (f"{g['columns'] * w} x {g['rows'] * h}" if len(pages) == 1 else f"{len(pages)} sheets"))
    if any(j["anim"].kind == "TIMELINE" for j in S.jobs) or S.volumes:
        for name in unbaked(S.scene, S.objs):
            S.notes.append(f"! The simulation on '{name}' isn't baked, so frames may come out wrong. Bake it first")
    if S.look["recolor"] in ("RAMP", "CLOSEST") and not S.palette:
        S.notes.append("! Your palette is empty, so the model's own colors are used. Add colors in the Palette tab")
    n = len(style.all_colors(st))
    if n > int(st.color_limit):
        S.notes.append(f"! Your palette has {n} colors, over your limit of {st.color_limit}")
    if getattr(S.o, "save_shadow", False) and not S.shadow:
        S.notes.append("! A level Side View can't see the ground, so there is no ground shadow")
    p.info = "\n".join(out + S.notes)


def clock(s):
    return f"{s:.0f} seconds" if s < 90 else f"{s / 60:.0f} minutes" if s < 5400 else f"{s / 3600:.1f} hours"


def one_shot(S, studio, view, anchor, box, label=""):
    """A captured picture that can be painted again and again."""
    S.check_size(*box[2:], what="The preview", most=2048 * 2048)
    return dict(ready=S.grab(studio, view, anchor, box), view=view, box=box, ppm=view.ppm, super=studio.super, label=label)


def take(context, S):
    """Capture the current frame in the chosen direction."""
    p, sc = S.p, S.scene
    d = S.dirs[min(p.view_dir, len(S.dirs)) - 1]
    acts = [a for a in S.anims if a.kind == "ACTION"]
    playing = {o.animation_data.action for o in S.objs if o.animation_data and o.animation_data.action}
    a = next((a for a in acts if a.action in playing), acts[0] if acts else None)
    f = sc.frame_current
    if a and not a.start <= f <= a.end:
        f = int(a.start)
    swap = capture.Actions(S.objs)
    S.cfg["shadow"] = False
    try:
        with capture.Studio(sc, context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            S.prepare(studio)
            if a and a.action not in playing:
                swap.play(a.action)
            studio.go_to(f)
            v = S.view(d[2])
            x, y = v.project(capture.world_points(studio.scene, S.objs) - S.anchor)
            box = S.fit(np.array([x.min(), x.max(), y.min(), y.max()]), S.grow + S.border, False)
            part = one_shot(S, studio, v, S.anchor, box)
    finally:
        if a and a.action not in playing:
            swap.restore()
    title = a.name if a else "Static Pose"
    return dict(parts=[part], notes=list(S.notes), name=f"{title}_{d[0]}_{f:03d}", pictures=1,
                label=f"{title}, frame {f}, direction {d[0]}, {box[2]} x {box[3]} pixels")


def shoot_preview(context, S):
    """The preview for the kind of capture chosen now."""
    t = time.time()
    shot = JOBS[S.kind]["take"](context, S)
    shot["seconds"] = (time.time() - t) / shot["pictures"]
    return shot


def on_picture(points, box, k=1.0):
    """Points in Godot, seen from the anchor -> pixels of a picture of this area. k: how much the picture is scaled."""
    return [(x * k - box[0], y * k + box[1]) for x, y in points]


def paint(S, shot):
    """Color a capture with the settings chosen now. Returns one or more pictures: [(RGBA, label, collision shapes)]"""
    out = []
    team = 0 if S.kind in ("MAP", "BUILDING", "GROUND") else min(S.p.show_team, len(S.st.teams) - 1)
    S.mats = {k: S.resolve(*S.sources[k]) for k in S.mats}
    for part in shot["parts"]:
        S.super, S.ppm = part["super"], part["ppm"]
        img, _, tmap = S.color(S.shade(part["ready"], (-part["box"][1] % 4, part["box"][0] % 4) if S.kind in ("MAP", "GROUND") else None))
        if team:                                                      # the same way finished sheets and Godot do it
            img = in_team(S, img, tmap, team_ramps(S.st, S.st.teams[team]))
        out.append((part["after"](img) if part.get("after") else img, part["label"], part.get("shapes", ())))
    return out


def job_preview(context):
    S = Setup(context)
    yield .1, "Rendering the preview"
    shot = shoot_preview(context, S)
    if S.kind == "CHARACTER":
        S.p.seconds = shot["seconds"]
    show(context, paint(S, shot), shot["name"])
    S.p.info = "\n".join(["Preview: " + shot["label"]] + shot["notes"])


PREVIEW = "Studio Tools Preview"


_last = {}          # the pictures shown now, exactly as they would be in a file


def show(context, pictures, name=""):
    """Puts pictures in the panel, and the last one in an image you can open in the Image Editor. pictures: like paint()"""
    _last.update(img=pictures[-1][0], name=name, all=[(*q, "", ())[:3] for q in pictures])
    draw_icons(context)
    img = pictures[-1][0]
    h, w = img.shape[:2]
    old = bpy.data.images.get(PREVIEW)
    if old and tuple(old.size) != (w, h):
        old.scale(w, h)
    im = old or bpy.data.images.new(PREVIEW, w, h, alpha=True)
    im.alpha_mode = "STRAIGHT"
    im.pixels.foreach_set((img[::-1].astype(np.float32) / 255).ravel())
    im.update()


def draw_icons(context):
    """The pictures in the panel. Collision shapes are only drawn here, so they never end up in a file."""
    p, now, shapes = context.scene.studio_sprite, time.time(), getattr(context.window_manager, "studio_shapes", True)
    for key in p.shown.split("|"):
        ui.drop_icon(key)
    p.shown = "|".join(f"preview{now}_{i}" for i in range(len(_last["all"])))
    if not bpy.app.background:
        for key, (img, _, s) in zip(p.shown.split("|"), _last["all"]):
            ui.icon(key, lambda img=img: img, 384, s if shapes else ())


def root_folder(context):
    """Where this kind of capture is saved, as a full path."""
    root = style.save_folder(options(context.scene), context.scene.studio_style)
    if not root:
        raise Problem("Save your Blender file or your style first, so the tool knows where to put things")
    return root


def base_folder(context):
    return os.path.join(root_folder(context), default_name(context))


def where(context):
    """The place for finished files, short enough to read."""
    try:
        full = root_folder(context) if context.scene.studio_sprite.kind in ("OBJECT", "ICON") else base_folder(context)
    except Problem:
        return ""
    top = style.godot_root(full)
    if top:
        return "res://" + os.path.relpath(full, top).replace("\\", "/")
    parts = full.replace("\\", "/").split("/")
    return full if len(parts) < 5 else ".../" + "/".join(parts[-3:])


def made_from(context):
    """This Blender file, seen from the style file. Empty while it isn't saved."""
    return style.store_path(bpy.data.filepath, context.scene.studio_style)


def strangers(context):
    """What the next render replaces although it came from another Blender file: [(name, that file)]"""
    me, kind, out = made_from(context), context.scene.studio_sprite.kind, []
    for base, file in JOBS[kind]["files"](context):
        data = godot.Folder.load(base, with_scene(options(context.scene)), file)
        some = [(n, data["icons"][n]) for n, _ in JOBS[kind]["items"](context) if n in data.get("icons", {})] if kind == "ICON" else [(data.get("name"), data)]
        out += [(n, d["made_from"]) for n, d in some if d.get("made_from") and d["made_from"] != me]
    return out


def team_ramps(st, team):
    secs = style.sections_dict(st)
    return {i + 1: secs.get(q.ramp) for i, q in enumerate(team.picks[:st.team_slots])}


def teams_to_save(S):
    """[(name, ramps)] of every ticked team, or nothing when there are no team parts."""
    if not S.has_team or not getattr(S.o, "save_teams", False):
        return []
    return [(t.name, team_ramps(S.st, t)) for t in S.st.teams if t.use]


def in_team(S, img, tmap, ramps):
    return pixels.recolor(img, tmap, ramps, S.first)


def team_choice(S):
    """Can this scene change its team while the game runs? That takes the team map, and a small script."""
    return S.has_team and S.st.scripts and with_scene(S.o) and getattr(S.o, "save_map", False)


def team_data(S, data):
    """What the data file says about teams. Returns (every team, the colors the main picture was made with)."""
    st, saved = S.st, teams_to_save(S)
    teams = [(t.name, team_ramps(st, t)) for t in st.teams]
    first = {**S.first, **{k: r for k, r in saved[0][1].items() if r}} if saved else dict(S.first)
    if S.has_team:
        data["team_colors"] = {"per_character": st.team_slots, "map_format": 2,
                               "map": "red = team color number (+16 blended, +32 smooth), green = shade from dark (0) to light (255), "
                                      "blue = number of shades, or for smooth how much of the pixel is team color",
                               "teams": godot.team_table(teams, st.team_slots), "made_with": godot.team_table([("", first)], st.team_slots)[""]}
    return teams, first


def job_render(context):
    yield from render_sheets(context, Setup(context))


def render_sheets(context, S):
    """Every frame of every animation, as sheets. Used by characters and effects."""
    if not S.anims:
        raise Problem("Tick at least one animation to capture")
    p, st, effect = S.p, S.st, S.kind == "EFFECT"

    def wants(k):
        return getattr(S.o, k, False)
    name, base = default_name(context), base_folder(context)
    F = godot.Folder(base, with_scene(S.o), f"{name}_sprite_data.json")
    swap = capture.Actions(S.objs)
    started, meta, made, clipped, used = time.time(), {}, [], False, set()
    try:
        with capture.Studio(S.scene, context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            S.prepare(studio)
            for t in S.measure(studio, swap, S.anims):
                yield 0, t
            limit, (w, h) = int(st.max_size), S.box[2:]
            total, done = sum(len(j["frames"]) for j in S.jobs) * len(S.dirs), 0
            S.check_size(w, h, max(len(j["frames"]) for j in S.jobs) * len(S.dirs), "One frame")
            for j in S.jobs if not effect else ():                # find size problems before the long part
                j["pages"] = output.layout(len(S.dirs), len(j["frames"]), w, h, limit)
                if S.shadow:
                    j["spages"] = output.layout(len(S.dirs), len(j["frames"]), *S.shadow_box[2:], limit)
            views, canvas = [S.view(d[2]) for d in S.dirs], S.canvas()
            for j in S.jobs:
                a, nf = j["anim"], len(j["frames"])
                swap.play(a.action if a.kind == "ACTION" else None)
                cells, normals, maps, shadows = ([[None] * nf for _ in S.dirs] for _ in range(4))
                calm = nf > 3 and not S.smooth and S.look["bands"] and S.look["cleanup"] and not S.look["dither"]
                wait = [[] for _ in S.dirs]                       # the last frames of each direction, to remove one-frame blinks

                def finish(k, i, q):
                    cells[k][i], normals[k][i], maps[k][i] = (S.crop(x, canvas, S.box).copy() for x in S.color(q))
                for i, f in enumerate(j["frames"]):
                    studio.go_to(f)
                    for k, v in enumerate(views):
                        ready = S.grab(studio, v, S.anchor + j["move"][i], canvas)
                        if S.shadow:
                            shadows[k][i] = S.crop(S.shadow_picture(ready[0]), canvas, S.shadow_box)
                        q = S.shade(ready)
                        e = q["a"]
                        clipped |= bool(S.grow and (e[0].any() or e[-1].any() or e[:, 0].any() or e[:, -1].any()))
                        if calm:
                            row = wait[k]
                            row.append(q)
                            if len(row) == 3:
                                finish(k, i - 1, dict(row[1], f=pixels.steady(*(r["f"] for r in row), *(r["mat"] for r in row))))
                                row.pop(0)
                            if i in (0, nf - 1):
                                finish(k, i, q)
                        else:
                            finish(k, i, q)
                        done += 1
                        yield done / total, f"{a.name}: picture {done} of {total}, about {clock((time.time() - started) / done * (total - done))} left"
                if effect:                                        # smoke is measured by its box, so keep only what can be seen
                    trim(S, cells, normals, maps)
                    w, h = S.box[2:]
                    canvas, j["pages"] = S.box, output.layout(1, nf, w, h, limit)
                fname = style.safe(name if effect else f"{name}_{a.name}").replace(" ", "_")
                while fname.lower() in used:
                    fname += "_2"
                used.add(fname.lower())
                fps = S.scene.render.fps / S.scene.render.fps_base / S.step
                yield done / total, f"{a.name}: saving"

                def sheets(kind, data, pages, fw, fh):
                    names = []
                    for n, g in enumerate(pages):
                        first, last = g["first"], g["first"] + g["count"]
                        names.append(F.png(f"{fname}{kind}_sheet{'_' + str(n + 1) if len(pages) > 1 else ''}.png", output.build(g, data, nf, fw, fh),
                                           output.about(nf, S.dirs[first:last], fw, fh, fps, a.loop, g["columns"])))
                    return names
                pages = j["pages"]
                teams, by_team = teams_to_save(S), {}
                for t, ramps in teams:
                    swapped = [[in_team(S, c, tm, ramps) for c, tm in zip(cr, mr)] for cr, mr in zip(cells, maps)]
                    by_team[t] = sheets("_" + style.safe(t).replace(" ", "_"), swapped, pages, w, h)
                names = by_team[teams[0][0]] if teams else sheets("", cells, pages, w, h)
                g = pages[0]
                m = meta[a.name] = {
                    "sheet": names[0], "frames": nf, "hframes": g["columns"], "vframes": g["rows"], "columns": g["columns"], "rows": g["rows"],
                    "directions_per_row": g["per_row"] or 1, "frame_index": "direction * frames + frame", "fps": round(fps, 4),
                    "loop": a.loop != "ONCE", "loop_mode": a.loop.lower(), "frame_width": w, "frame_height": h,
                    "pages": [{"sheet": s, "first_direction": q["first"], "direction_count": q["count"], "hframes": q["columns"], "vframes": q["rows"]}
                              for s, q in zip(names, pages)]}
                if wants("save_normal"):
                    m["normal_sheets"] = sheets("_normal", normals, pages, w, h)
                if S.has_team and wants("save_map"):
                    m["team_map_sheets"] = sheets("_teammap", maps, pages, w, h)
                if by_team:
                    m["team_sheets"] = by_team
                if S.shadow:
                    sp = j["spages"]
                    m["shadow_sheets"] = sheets("_shadow", shadows, sp, *S.shadow_box[2:])
                    m["shadow_hframes"], m["shadow_vframes"] = sp[0]["columns"], sp[0]["rows"]
                if wants("save_frames"):
                    for k, d in enumerate(S.dirs):
                        for i in range(nf):
                            output.png(F.extra(f"frames/{fname}/{fname}_{d[1]}_{i:03d}.png"), cells[k][i])
                if wants("save_gif"):
                    show_dirs = range(0, len(S.dirs), max(1, len(S.dirs) // 8))
                    z = max(1, min(4, 200 // max(w, h)))
                    big = [np.concatenate([np.concatenate([cells[k][i] for k in list(show_dirs)[r:r + 4]] + [np.zeros((h, w * (4 - len(list(show_dirs)[r:r + 4])), 4), np.uint8)]
                                                          * (len(show_dirs) > 4), 1) for r in range(0, len(show_dirs), 4)], 0).repeat(z, 0).repeat(z, 1) for i in range(nf)]
                    if a.loop == "PINGPONG":
                        big += big[-2:0:-1]
                    output.gif(F.extra(fname + "_preview.gif"), big, fps)
                made.append(dict(name=a.name, frames=nf, fps=fps, loop=a.loop, pages=pages, sheets=names, teams=by_team, normals=m.get("normal_sheets"),
                                 maps=m.get("team_map_sheets"), shadow_pages=j.get("spages"), shadows=m.get("shadow_sheets")))
                show(context, [(cells[0][0], "")], f"{a.name}_{S.dirs[0][0]}_{int(j['frames'][0]):03d}")
    finally:
        swap.restore()
    if p.lock and not effect:
        p.locked = S.keep
    write_data(S, name, F, meta, made)
    p.seconds = (time.time() - started) / max(done, 1)
    if clipped and not effect:
        S.notes.append("! Part of the model touched the edge of the frame. Raise Border if something looks cut off")
    report(S, True)
    p.info = f"Finished in {clock(time.time() - started)}\n{p.info}\nSaved in {base}"


def trim(S, *grids):
    """Cut every frame down to the pixels that are used in at least one of them."""
    seen = np.any([c[..., 3] > 0 for row in grids[0] for c in row], 0)
    if not seen.any():
        raise Problem("The effect is empty in every frame. Check the frame range, that it is baked, and that it isn't hidden from renders")
    ys, xs = np.nonzero(seen)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    l, t, w, h = S.box
    b = S.border
    y0, y1, x0, x1 = max(y0 - b, 0), min(y1 + b, h), max(x0 - b, 0), min(x1 + b, w)
    x1, y1 = (x1 if (x1 - x0) % 2 == 0 or x1 == w else x1 + 1), (y1 if (y1 - y0) % 2 == 0 or y1 == h else y1 + 1)
    for g in grids:
        for row in g:
            for i, c in enumerate(row):
                row[i] = c[y0:y1, x0:x1].copy()
    S.box = int(l + x0), int(t - y0), int(x1 - x0), int(y1 - y0)


def write_data(S, name, F, meta, made):
    p, st = S.p, S.st
    l, t, w, h = S.box
    tilt = style.tilt(st)
    ground = 1.0 if style.square(st) else math.sin(math.radians(tilt))
    data = {"format": "studio_sprite", "version": 1, "tool": output.TOOL, "name": name, "view": st.view.lower(),
            "pixels_per_meter": round(S.ppm if p.height == 0 else style.ppm(st), 4), "camera_tilt_degrees": round(tilt, 3), "floor_shape": st.floor_shape,
            "look": S.o.look or st.look_name, "blended_shades": bool(S.look["blend"] and not S.smooth),
            "directions": len(S.dirs), "directions_row_order": [d[1] for d in S.dirs], "direction_names": [d[0] for d in S.dirs],
            "direction_angles_degrees": [d[2] for d in S.dirs], "ground_scale_y": round(ground, 6), "frame_width": w, "frame_height": h,
            "offset": [l + w / 2, -(t - h / 2)], "anchor_pixel": [-l, t], "pin_pixel_is_frame_center": [l + w / 2, t - h / 2] == [0, 0],
            "foot_collider": {"radius_x": round(max(float(S.foot[0]), float(S.foot[1])) * S.ppm, 2),
                              "radius_y": round(max(float(S.foot[0]), float(S.foot[1])) * S.ppm * max(ground, .15), 2)},
            "animations": meta}
    if S.shadow:
        sl, stp, sw, sh = S.shadow_box
        data["shadow"] = {"frame_width": sw, "frame_height": sh, "offset": [sl + sw / 2, -(stp - sh / 2)]}
    teams, first = team_data(S, data)
    if F.scene:
        write_scene(S, name.replace(" ", "_"), F, data, made, teams, first)
        gone = [] if S.kind == "EFFECT" else [n for n in F.old.get("animations", {}) if n not in meta]
        if gone:
            S.notes.append(f"! {', '.join(gone)} {'was' if len(gone) == 1 else 'were'} left out this time, so the scene doesn't have {'it' if len(gone) == 1 else 'them'} any more. "
                           "Tick everything your game needs before you render")
    elif any(data["offset"]):
        S.notes.append(f"In Godot, set the sprite's Offset to x {data['offset'][0]:g}, y {data['offset'][1]:g}")
    data["made_from"] = made_from(S.context)
    F.finish(data, godot.is_text_file)
    S.notes += F.notes()


BELOW = "Shadows lie on Z Index -1. Set your ground's Z Index to -10 so it doesn't cover them. Maps and tiles made here already have that"


def write_scene(S, title, F, data, made, teams, first):
    """The scene of a character or effect, and what it needs. The pictures are already there."""
    w, h = S.box[2:]
    ends = [""] if len(S.dirs) == 1 and not S.side else ["_" + d[0] for d in S.dirs]
    choice, crisp = team_choice(S), not S.smooth
    calm = [m["name"] for k in ("idle", "stand", "static", "walk", "run") for m in made if k in m["name"].lower()]
    start = (calm + [m["name"] for m in made if m["loop"] != "ONCE"] + [made[0]["name"]])[0] + ends[0]

    def frames(end, fw, fh, pages, pictures, *more):
        """One SpriteFrames file. pictures: finds the sheets of an animation. more: the names of its extra maps."""
        anims = []
        for m in made:
            pics = pictures(m)
            extra = [m[k] or [None] * len(pics) for k in more]
            anims.append(([m["name"] + e for e in ends], m["frames"], m["fps"], m["loop"], list(zip(m[pages], pics, *extra))))
        F.text(f"{godot.RES}{title}{end}_frames.tres", godot.sprite_frames(anims, fw, fh))
        return f"{title}{end}_frames.tres"
    data["godot"] = about = {"scenes": [], "team_choice": choice}
    if S.kind == "EFFECT":
        about["scenes"].append(title + ".tscn")
        F.text(title + ".tscn", godot.effect_scene(title, frames("", w, h, "pages", lambda m: m["sheets"]), data["offset"], S.glow, crisp))
        return
    script = godot.helper(F, data, teams if choice else [], first) if S.st.scripts else None
    shadow = frames("_shadow", *S.shadow_box[2:], "shadow_pages", lambda m: m["shadows"]) if S.shadow else None
    for t in [""] if choice or not made[0]["teams"] else made[0]["teams"]:
        end = "_" + style.safe(t).replace(" ", "_") if t else ""
        sheets = frames(end, w, h, "pages", lambda m: m["teams"][t] if t else m["sheets"], "normals", *(["maps"] if choice else []))
        about["scenes"].append(title + end + ".tscn")
        F.text(title + end + ".tscn", godot.character_scene(title + end, sheets, shadow, start, data["offset"], data.get("shadow", {}).get("offset"), crisp, script))
    if shadow:
        S.notes.append(BELOW + ("" if script else ". Without the helper script, play every animation on Shadow too"))


# ---------------------------------------------------------------- operators
class Job:
    """Runs a job a little at a time, so Blender keeps responding and Esc can stop it."""
    _gen = _timer = None
    busy = False

    def begin(self, context):
        raise NotImplementedError

    def execute(self, context):
        if Job.busy:
            self.report({"WARNING"}, "Already working. Press Esc to stop it")
            return {"CANCELLED"}
        self._gen = self.begin(context)
        if bpy.app.background:
            try:
                for _ in self._gen:
                    pass
            except (Problem, ValueError, RuntimeError, OSError) as e:
                self.report({"ERROR"}, str(e))
                return {"CANCELLED"}
            return {"FINISHED"}
        Job.busy = True
        wm = context.window_manager
        self._timer = wm.event_timer_add(.01, window=context.window)
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def finish(self, context):
        Job.busy = False
        context.window_manager.event_timer_remove(self._timer)
        p = context.scene.studio_sprite
        p.task, p.progress = "", 0
        for a in context.screen.areas:
            a.tag_redraw()

    def modal(self, context, event):
        p = context.scene.studio_sprite
        if event.type == "ESC":
            self._gen.close()
            self.finish(context)
            half = p.kind == "MAP" and options(context.scene).make == "GAME"
            p.info = "Stopped. Nothing in your scene was changed" + ("\nPress Render Map again to carry on where it stopped" if half else "")
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"RUNNING_MODAL"}
        try:
            p.progress, p.task = next(self._gen)
            for a in context.screen.areas:
                if a.type == "VIEW_3D":
                    a.tag_redraw()
            return {"RUNNING_MODAL"}
        except StopIteration:
            self.finish(context)
            return {"FINISHED"}
        except (Problem, ValueError, RuntimeError, OSError) as e:
            self.finish(context)
            p.info = "! " + str(e)
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        except BaseException:
            self.finish(context)
            raise


class ST_OT_sprite_refresh(bpy.types.Operator):
    """Update the lists of animations and materials after you change the model"""
    bl_idname, bl_label = "studio.sprite_refresh", "Read Model"

    def execute(self, context):
        style.ensure(context.scene)
        n = len(refresh(context))
        self.report({"INFO"} if n else {"WARNING"}, f"Found {n} objects" if n else "Nothing visible to capture")
        return {"FINISHED"}


class ST_OT_sprite_import(bpy.types.Operator, ImportHelper):
    """Bring in a model from another .blend file. It replaces the last model you imported here"""
    bl_idname, bl_label = "studio.sprite_import", "Import a Model"
    filter_glob: StringProperty(default="*.blend", options={"HIDDEN"})

    def execute(self, context):
        try:
            import_model(context, self.filepath)
        except (OSError, RuntimeError, Problem) as e:
            self.report({"ERROR"}, f"Could not import that file: {e}")
            return {"CANCELLED"}
        refresh(context)
        self.report({"INFO"}, f"Imported {context.scene.studio_sprite.source.name}")
        return {"FINISHED"}


class ST_OT_sprite_clear(bpy.types.Operator):
    """Remove the model you brought in with Import a Model. Your settings stay, so the file is ready for the next one"""
    bl_idname, bl_label = "studio.sprite_clear", "Remove Model"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        if context.scene.studio_sprite.imported is None:
            cls.poll_message_set("There is no imported model. Models you made in this file are never removed")
            return False
        return True

    def execute(self, context):
        remove_model(context)
        p = context.scene.studio_sprite
        p.source, p.sprite_name, p.info = None, "", ""
        for key in p.shown.split("|"):
            ui.drop_icon(key)
        p.shown = ""
        refresh(context)
        self.report({"INFO"}, "Removed the imported model")
        return {"FINISHED"}


DATA = ("materials", "meshes", "armatures", "curves", "lights", "cameras", "node_groups", "images")


def remove_model(context):
    p = context.scene.studio_sprite
    if p.imported:
        for o in list(p.imported.all_objects):
            bpy.data.objects.remove(o)
        for c in list(p.imported.children_recursive) + [p.imported]:
            bpy.data.collections.remove(c)
        for a in [a for a in bpy.data.actions if a.get("studio_import")]:
            bpy.data.actions.remove(a)
        for kind in DATA:                                             # what only the old import used, so names don't become "Walk.001"
            data = getattr(bpy.data, kind)
            for x in [x for x in data if x.get("studio_import") and x.users == 0]:
                data.remove(x)
    p.imported = None


def import_model(context, path):
    sc, p = context.scene, context.scene.studio_sprite
    with bpy.data.libraries.load(path, link=False) as (src, _):
        if not src.scenes:
            raise Problem("that file has no scene")
    remove_model(context)
    before = {kind: set(getattr(bpy.data, kind)) for kind in DATA + ("actions",)}
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.scenes, dst.actions = src.scenes[:1], list(src.actions)
    loaded = dst.scenes[0]
    for kind, had in before.items():
        for x in getattr(bpy.data, kind):
            if x not in had:
                x["studio_import"] = True
    col = bpy.data.collections.new(os.path.splitext(os.path.basename(path))[0])
    sc.collection.children.link(col)
    seen = capture.visible_objects(loaded, loaded.view_layers[0])
    for c in list(loaded.collection.children):
        col.children.link(c)
    for o in list(loaded.collection.objects):
        col.objects.link(o)
    for o in list(col.all_objects):
        if o.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(o)
        elif o not in seen:
            o.hide_render = True
    for a in bpy.data.actions:
        if a not in before["actions"]:
            a.use_fake_user = True
    sc.frame_start, sc.frame_end = loaded.frame_start, loaded.frame_end
    sc.render.fps, sc.render.fps_base = loaded.render.fps, loaded.render.fps_base
    now = loaded.frame_current
    bpy.data.scenes.remove(loaded)
    sc.frame_set(now)
    p.source = p.imported = col
    p.sprite_name = ""


class ST_OT_sprite_select(bpy.types.Operator):
    """Tick or untick every animation"""
    bl_idname, bl_label = "studio.sprite_select", "Select Animations"
    on: BoolProperty()

    def execute(self, context):
        for a in context.scene.studio_sprite.animations:
            a.enabled = self.on and a.kind == "ACTION"
        return {"FINISHED"}


class ST_OT_sprite_check(Job, bpy.types.Operator):
    """Measure everything, show the sizes and point out problems. Nothing is saved"""
    bl_idname, bl_label = "studio.sprite_check", "Check"

    def begin(self, context):
        return JOBS[context.scene.studio_sprite.kind]["check"](context)


class ST_OT_sprite_preview(Job, bpy.types.Operator):
    """Render a preview and show it here. Nothing is saved"""
    bl_idname, bl_label = "studio.sprite_preview", "Preview"

    def begin(self, context):
        return job_preview(context)


class ST_OT_sprite_render(Job, bpy.types.Operator):
    """Render everything that is ticked and save the files. Press Esc to stop"""
    bl_idname, bl_label = "studio.sprite_render", "Render"
    replace: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def edited(self, context):
        """[(folder, file)] of finished files that were changed by hand."""
        try:
            scene = with_scene(options(context.scene))
            return [(base, n) for base, data in JOBS[context.scene.studio_sprite.kind]["files"](context) for n in godot.edited(base, data, scene)]
        except (Problem, OSError):
            return []

    def invoke(self, context, event):
        self.names, self.others = [n for _, n in self.edited(context)], []
        try:
            self.others = strangers(context)
        except (Problem, OSError):
            pass                                                      # the render itself explains it better
        if self.names or self.others:
            title = "You edited some of these files" if self.names else "Made from another Blender file"
            return context.window_manager.invoke_props_dialog(self, width=420, title=title, confirm_text="Back Up and Render" if self.names else "Replace")
        return self.execute(context)

    def draw(self, context):
        L = self.layout
        for n, f in self.others[:6]:
            L.label(text=f"{n} was made from {os.path.basename(f)}. Replace it?", icon="ERROR")
        if self.others:
            L.label(text="To keep both, cancel and type another Name under Files.")
        if not self.names:
            return
        L.label(text="These files changed since the last render:", icon="ERROR")
        for n in self.names[:8]:
            L.label(text="    " + n)
        if len(self.names) > 8:
            L.label(text=f"    and {len(self.names) - 8} more")
        L.label(text="Rendering makes new ones. Your versions are copied")
        L.label(text="to a folder named 'my_edits' first.")

    def begin(self, context):
        for base, n in self.edited(context):
            godot.back_up(base, [n])
        return JOBS[context.scene.studio_sprite.kind]["render"](context)


class ST_OT_frame_save(bpy.types.Operator, ExportHelper):
    """Save the preview picture as a single PNG, at its real pixel size and with its background see-through"""
    bl_idname, bl_label = "studio.frame_save", "Save This Frame"
    filename_ext = ".png"
    filter_glob: StringProperty(default="*.png", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return "img" in _last and bool(context.scene.studio_sprite.shown)

    def invoke(self, context, event):
        self.img = _last["img"]                                       # keep what was shown when the button was pressed
        name = style.safe(f"{default_name(context)}_{_last['name']}").replace(" ", "_") + ".png"
        try:
            folder = root_folder(context)
            while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
                folder = os.path.dirname(folder)
        except Problem:
            folder = os.path.expanduser("~")
        self.filepath = os.path.join(folder, name)
        return super().invoke(context, event)

    def execute(self, context):
        img = getattr(self, "img", _last["img"])
        try:
            output.png(bpy.path.abspath(self.filepath), img)
        except OSError as e:
            self.report({"ERROR"}, f"Could not save the picture: {e}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Saved {os.path.basename(self.filepath)}, {img.shape[1]} x {img.shape[0]} pixels")
        return {"FINISHED"}


class ST_OT_sprite_unlock(bpy.types.Operator):
    """Forget the locked frame size, so the next render can be smaller"""
    bl_idname, bl_label = "studio.sprite_unlock", "Reset Locked Size"

    def execute(self, context):
        context.scene.studio_sprite.locked = (0, 0, 0, 0)
        return {"FINISHED"}


class ST_OT_sprite_folder(bpy.types.Operator):
    """Open the folder with the finished files"""
    bl_idname, bl_label = "studio.sprite_folder", "Open Folder"

    def execute(self, context):
        try:
            base = base_folder(context)
            base = base if os.path.isdir(base) else root_folder(context)
        except Problem as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        while not os.path.isdir(base) and os.path.dirname(base) != base:
            base = os.path.dirname(base)
        bpy.ops.wm.path_open(filepath=base)
        return {"FINISHED"}


class ST_OT_sprite_look(bpy.types.Operator):
    """Use this look for this kind of capture only"""
    bl_idname, bl_label = "studio.sprite_look", "Look"
    look: StringProperty()

    def execute(self, context):
        options(context.scene).look = self.look
        return {"FINISHED"}


class ST_MT_sprite_looks(bpy.types.Menu):
    bl_label = "Look"
    bl_description = "Game Look = the one from the Style tab. Or pick another one for this kind of capture only"

    def draw(self, context):
        self.layout.operator("studio.sprite_look", text="Game Look").look = ""
        self.layout.separator()
        for n in list(style.LOOKS) + [l.name for l in context.scene.studio_style.custom_looks]:
            self.layout.operator("studio.sprite_look", text=n).look = n


class ST_OT_section_use(bpy.types.Operator):
    """Allow or skip this palette section for this model. Highlighted = allowed"""
    bl_idname, bl_label = "studio.section_use", "Use Section"
    section: StringProperty()

    def execute(self, context):
        p = context.scene.studio_sprite
        s = [n for n in p.skipped.split("\n") if n]
        s.remove(self.section) if self.section in s else s.append(self.section)
        p.skipped = "\n".join(s)
        return {"FINISHED"}


class ST_OT_show_team(bpy.types.Operator):
    """Show this team in the preview. Every ticked team is saved when you render, whichever one is shown"""
    bl_idname, bl_label = "studio.show_team", "Show Team"
    index: IntProperty()

    def execute(self, context):
        context.scene.studio_sprite.show_team = self.index
        return {"FINISHED"}


class ST_MT_show_team(bpy.types.Menu):
    bl_label = "Show Team"
    bl_description = "Pick the team shown in the preview"

    def draw(self, context):
        for i, t in enumerate(context.scene.studio_style.teams):
            self.layout.operator("studio.show_team", text=t.name, icon="COMMUNITY").index = i


def data_files(context):
    """[(main folder, name of the data file)]"""
    return [(base_folder(context), f"{default_name(context)}_sprite_data.json")]


JOBS["CHARACTER"] = dict(check=job_check, render=job_render, take=take, files=data_files, label="Render Sprite Sheets")

CLASSES = (ST_Anim, ST_Mat, ST_Sprite, ST_OT_sprite_refresh, ST_OT_sprite_import, ST_OT_sprite_clear, ST_OT_sprite_select, ST_OT_sprite_check,
           ST_OT_sprite_preview, ST_OT_sprite_render, ST_OT_frame_save, ST_OT_sprite_unlock, ST_OT_sprite_folder, ST_OT_sprite_look, ST_MT_sprite_looks,
           ST_OT_section_use, ST_OT_show_team, ST_MT_show_team)
