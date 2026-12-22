"""Sprite Studio: the Sprites tab."""
import datetime
import json
import math
import os
import shutil
import time
import bpy
import numpy as np
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
                       PointerProperty, StringProperty)
from bpy_extras.io_utils import ImportHelper
from . import capture, output, palette_io, pixels, style, ui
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
MODES = [("GAME", "Same as the Look", "Use the color choice from the Style tab")] + style.RECOLORS[:3]
TEAM = [("0", "Not a Team Part", "This material keeps its color for every team")] + [
    (str(i), f"Team Color {i}", f"This material changes with team color {i}") for i in range(1, style.MAX_TEAM + 1)]
BACKS = [("TRANSPARENT", "Transparent", "Only the model is visible. Use this for almost everything"),
         ("BLACK", "Black", "For glowing effects. In Godot, set the material's Blend Mode to Add"),
         ("BRIGHTNESS", "Brightness as Transparency", "Dark parts become see-through. For fire, magic and other glows")]


class Problem(Exception):
    """Something the person can fix. The text is shown as it is."""


def _stale(self, context):
    style.changed(self, context)


def _asset(self, context):
    pass


class ST_Anim(bpy.types.PropertyGroup):
    kind: StringProperty(default="ACTION")
    action: PointerProperty(type=bpy.types.Action)
    enabled: BoolProperty(name="Capture", default=True, description="Make a sprite sheet of this animation")
    start: FloatProperty(name="First Frame", precision=0, step=100, description="First frame of the animation to capture")
    end: FloatProperty(name="Last Frame", precision=0, step=100, description="Last frame of the animation to capture")
    loop: EnumProperty(name="Playback", items=LOOPS, default="LOOP", description="How Godot plays this animation")


class ST_Mat(bpy.types.PropertyGroup):
    mode: EnumProperty(name="Colors", items=MODES, default="GAME", description="How this material gets its colors")
    ramp: StringProperty(name="Section", description="The palette section this material uses. Empty = the section closest to its own color")
    open: BoolProperty(name="More Options", description="Show how this material gets its colors")
    shift: FloatProperty(name="Brightness", default=0, min=-1, max=1,
                         description="Moves this material up or down its ramp. Lower it for dark parts such as eyes, raise it for bright parts")
    team: EnumProperty(name="Team Color", items=TEAM, default="0", description="Mark this material if its color should change with the team")


class ST_Sprite(bpy.types.PropertyGroup):
    # saved in the game's style file
    count: P(EnumProperty, "Directions", "How many directions the character can face", items=COUNTS, default="8", update=_stale)
    sides: P(EnumProperty, "Facing", "Which ways the character can face", items=SIDES, default="RIGHT", update=_stale)
    frame_mode: P(EnumProperty, "Frame Size", "How big each frame is", items=FRAMES, default="SNUG", update=_stale)
    border: P(IntProperty, "Border", "Empty pixels kept around the model on every side", default=0, min=0, max=64, update=_stale)
    step: P(IntProperty, "Frame Step", "1 = every frame. 2 = every second frame, for a choppier retro feel and smaller sheets. The playing time stays the same",
            default=1, min=1, max=60, update=_stale)
    motion: P(EnumProperty, "Movement", "What to do with animations that travel away from where they start", items=MOTION, default="KEEP", update=_stale)
    anchor: P(EnumProperty, "Anchor", "The point that stays put, normally where the model touches the ground", items=ANCHORS, default="ROOT", update=_stale)
    save_tres: P(BoolProperty, "SpriteFrames (.tres)", "A file AnimatedSprite2D can use directly, with every animation named and timed", default=True, update=_stale)
    save_normal: P(BoolProperty, "Normal Maps", "Extra sheets that let torches and spells in Godot light the correct side of the sprite", default=True, update=_stale)
    save_map: P(BoolProperty, "Team Color Maps", "Extra sheets that mark the team parts, so Godot can change team colors while the game runs. Only made when a material is a team part",
                default=True, update=_stale)
    save_teams: P(BoolProperty, "Sheet per Team", "Save a finished sheet for every team in the Style tab. Simple, but makes many files", default=False, update=_stale)
    save_shadow: P(BoolProperty, "Ground Shadows", "The model's shadow on the ground, as separate sheets to draw underneath", default=False, update=_stale)
    shadow_strength: P(FloatProperty, "Shadow Strength", "How dark the ground shadow is", default=.4, min=.05, max=1, update=_stale)
    save_frames: P(BoolProperty, "Single Frames", "Also save every frame as its own picture", default=False, update=_stale)
    save_gif: P(BoolProperty, "Preview GIF", "Also save a small moving preview of each animation", default=True, update=_stale)
    folder: P(StringProperty, "Save To", "Folder for finished sprites. A folder inside your Godot project works best", subtype="DIR_PATH", default="//sprites/",
              options=set(style.PATH_OPTIONS), update=_stale)
    res_folder: P(StringProperty, "Godot Folder", "Where you will put the files in your Godot project. Only needed when saving outside a Godot project",
                  default="res://sprites", update=_stale)

    # about this model only
    source: PointerProperty(type=bpy.types.Collection, name="Collection", description="Capture only this collection. Empty = everything visible in the scene")
    imported: PointerProperty(type=bpy.types.Collection)
    animations: CollectionProperty(type=ST_Anim)
    materials: CollectionProperty(type=ST_Mat)
    sprite_name: StringProperty(name="Sprite Name", default="", description="Used for the folder and file names. Empty = the name of the collection or file")
    height: FloatProperty(name="Height", default=0, min=0, max=1000, precision=2,
                          description="0 = use the model's real size. Type a height to capture the model at another size, without changing it")
    offset: FloatVectorProperty(name="Move Anchor", size=3, subtype="TRANSLATION", description="Moves the anchor, in meters: right, back and up as you look at the front")
    background: EnumProperty(name="Background", items=BACKS, default="TRANSPARENT", description="What is behind the model")
    look: StringProperty(name="Look for This Sprite", description="Empty = the game's look. Pick another look for this sprite only")
    lock: BoolProperty(name="Lock Frame Size", default=False,
                       description="Never make frames smaller than the largest one so far, so later animations of this character match")
    locked: FloatVectorProperty(size=4)
    skipped: StringProperty()
    view_dir: IntProperty(name="Direction", default=1, min=1, max=64, description="Which direction to preview. 1 is the first (S, or right in Side View)")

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
    old = {(i.kind, i.action.name if i.action else ""): (i.enabled, i.start, i.end, i.loop, i.name) for i in p.animations}
    p.animations.clear()
    for kind, name, act, s, e in want:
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
    keep = {m.name: (m.mode, m.ramp, m.team, m.shift) for m in p.materials}
    names = [m.name for m in capture.used_materials(objs)]
    p.materials.clear()
    for n in names:
        m = p.materials.add()
        m.name = n
        if n in keep:
            m.mode, m.ramp, m.team, m.shift = keep[n]
    return objs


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
    """Everything one capture needs, worked out from the panels."""
    def __init__(self, context):
        self.context = context
        sc, st, p = context.scene, context.scene.studio_style, context.scene.studio_sprite
        if not st.ready:
            raise Problem("Start with a game style first, at the top of the tab")
        self.scene, self.st, self.p = sc, st, p
        self.objs = refresh(context)
        if not any(o.type in capture.GEO or o.instance_type == "COLLECTION" for o in self.objs):
            raise Problem("Nothing to capture. Open or import a model, and check that it isn't hidden from renders")
        self.anims = [a for a in p.animations if a.enabled]
        self.side = st.view == "SIDE"
        self.look = style.look_values(st, p.look or None)
        self.look["bands"], self.look["dark"] = int(self.look["bands"]), style.dark(st)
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
        n = 1 if self.side else int(p.count)
        if self.side:
            self.dirs = [("right", "E", 90.0)] + ([("left", "W", 270.0)] if p.sides == "BOTH" else [])
        else:
            self.dirs = []
            for i in range(n):
                a = i * 360 / n
                name = f"{a:06.2f}" if n > 16 else DIRS16[int(round(a / 22.5)) % 16]
                self.dirs.append((name, name, a))
        self.volumes = any(o.type == "VOLUME" or any(m.type == "FLUID" for m in o.modifiers) for o in self.objs)
        elev, turn = style.sun(st)
        self.shadow = p.save_shadow and not (self.side and style.tilt(st) < 1)
        self.cfg = dict(look=self.look, renderer=st.renderer, samples=st.samples, sun=st.sun_strength, sun_color=tuple(st.sun_color),
                        softness=st.sun_softness, elevation=elev, direction=turn, ambient=st.ambient, ambient_color=tuple(st.ambient_color),
                        fill=st.fill, rim=st.rim, shadow=self.shadow, has_volume=self.volumes)
        if self.look["recolor"] == "ONE_RAMP":
            self.look["dark"] = min(self.look["one_ramp"], key=lambda c: pixels.oklab(c)[0])
        self.mats = {}
        for item in p.materials:
            self.mats[item.name] = self.resolve(item, bpy.data.materials.get(item.name))
        self.has_team = any(m["team"] for m in self.mats.values())
        self.grow = self.look["thickness"] if self.look["outline"] != "NONE" and self.look["outer"] else 0
        self.notes = []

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
        team = int(item.team) if item else 0
        if team > self.st.team_slots or self.look["recolor"] == "ONE_RAMP" and mode == "ONE_RAMP":
            team = 0
        ramp, shift = None, item.shift if item else 0.0
        if team:
            pick = self.st.teams[0].picks[team - 1].ramp
            ramp = self.sections.get(pick) or style.sections_dict(self.st).get(pick)
        elif mode == "RAMP":
            ramp = self.sections.get(item.ramp) if item else None
            if ramp is None and textured:                             # one ramp would wipe out a painted texture
                mode = "CLOSEST" if self.palette else "ORIGINAL"
        if ramp is None and self.sections and (team or mode == "RAMP"):
            name, where = self.closest_section(base)
            ramp = self.sections[name]
            if not team:
                shift += (where - .6) * .75                       # a dark material stays dark on its ramp
        if team and ramp is None:
            team = 0
        return dict(mode=mode, base=base, textured=textured, glow=glow, ramp=ramp, team=team, shift=shift)

    def ids(self, names):
        """Material ids in the capture -> how to color them."""
        out = {}
        for i, n in names.items():
            if n in self.mats:
                out[i] = self.mats[n]
            elif n == "default_surface" or n not in ("default_volume",):
                out[i] = self.resolve(None, bpy.data.materials.get(n))
        return out

    # ---- measuring
    def view(self, angle):
        return capture.View(style.tilt(self.st), style.square(self.st), self.ppm, angle)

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
        kind = self.p.anchor
        if kind == "WORLD":
            a = np.zeros(3)
        elif kind == "FLOOR":
            a = np.array([mid[0], mid[1], self.low])
        else:
            root = capture.root_object(self.objs)
            dg = studio.scene.view_layers[0].depsgraph
            a = np.array(root.evaluated_get(dg).matrix_world.translation)
        self.anchor = a + np.array(self.p.offset)
        self.foot = (near.max(0) - near.min(0)) / 2
        self.ppm = style.ppm(self.st) * (self.p.height / self.tall if self.p.height > 0 else 1)
        off = self.anchor[2] - self.low
        if abs(off) > self.tall * .08 and not self.volumes:
            self.notes.append(f"! The anchor is {abs(off):.2f} m {'above' if off > 0 else 'below'} the bottom of the model. "
                              "If the sprite should stand on the ground, set Anchor to Floor Center")
        if self.p.height == 0 and not .15 <= self.tall <= 60:
            self.notes.append(f"! The model is {self.tall:.3g} m tall. If that is wrong, type the right Height")

    def frames(self, a):
        s, e = int(round(a.start)), int(round(a.end))
        return [s] if a.kind == "STATIC" or e <= s else list(range(s, e + 1, self.p.step))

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
            if any(len(c) == 0 for c in cloud):
                raise Problem(f"The model disappears during '{a.name}'. Check its frame range")
            travel = np.zeros(3)
            if len(fr) > 1:
                travel = cloud[-1].mean(0) - cloud[0].mean(0)
                travel[2] = 0
            far = float(np.linalg.norm(travel)) > .12 * self.tall
            move = np.zeros((len(cloud), 3))
            if far and self.p.motion == "PLACE":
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
            if a.loop == "LOOP" and len(fr) > 2 and fr[-1] == last and len(cloud[0]) == len(cloud[len(fr) - 1]):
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
        self.box = self.fit(ext, self.grow + self.p.border, True)
        self.shadow_box = self.fit(sext, 1 + int(self.cfg["softness"] / 8), False) if self.shadow else None

    def fit(self, ext, extra, main):
        """Whole pixels around the model: (left, top, width, height) from the anchor."""
        l, r = math.floor(ext[0] + .02) - extra, math.ceil(ext[1] - .02) + extra
        b, t = math.floor(ext[2] + .02) - extra, math.ceil(ext[3] - .02) + extra
        p = self.p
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
    def shade(self, raw, view):
        ids = self.ids(raw["names"])
        if self.smooth:
            soft = pixels.soft_team(raw, ids, self.super)
        q = pixels.reduce({k: raw[k] for k in ("alpha", "mat", "obj", "light", "base", "normal", "depth", "combined")}, self.super)
        q["n"] = capture.view_normals(q["n"], view)
        q["ids"] = ids
        if self.smooth:
            q.update(soft)
        else:
            amb = np.array(self.cfg["ambient_color"]) * self.cfg["ambient"]
            q["x"], q["tint"] = pixels.light_level(q, amb, self.look["balance"])
            for i, m in q["ids"].items():
                if not (q["mat"] == i).any():
                    continue
                if m["shift"]:
                    q["x"][q["mat"] == i] += m["shift"]
                if m["textured"] and m["ramp"] is not None:           # painted detail moves pixels along the ramp
                    k = q["mat"] == i
                    q["x"][k] += (pixels.oklab(pixels.to_srgb(q["base"][k]) * 255)[:, 0] - .6) * .75
            b = self.look["bands"]
            q["f"] = pixels.shade_index(q, q["x"], b, self.look["dither"], self.look["cleanup"]) if b else None
        return q

    def color(self, q):
        if self.smooth:
            got = pixels.compose_smooth(q, self.look, self.palette, self.ppm)
        else:
            got = pixels.compose(q, q["x"], q["tint"], q["f"], q["ids"], self.look, self.palette, self.ppm)
        return (pixels.background(got[0], self.p.background),) + got[1:]

    def shadow_picture(self, raw):
        s, v = self.super, raw["shadow"]
        v = pixels._cells(v, s).mean(-1) if s > 1 else v
        d = np.clip(1 - v / max(float(v.max()), 1e-6), 0, 1)
        a = d if self.smooth or self.cfg["softness"] > 0 else (d > .5).astype(float)
        out = np.zeros(d.shape + (4,), np.uint8)
        out[..., 3] = np.rint(a * self.p.shadow_strength * 255)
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


def recolor(img, tmap, ramps, smooth, old=None):
    """Swap in another team, using only the finished sheet and its team map. Godot's shader does the same.
    Smooth pictures also need the ramps they were made with, to mix soft edges correctly."""
    out = img.copy()
    for slot, r in ramps.items():
        m = tmap[..., 0] == slot
        if not m.any() or not r:
            continue
        s = tmap[..., 1][m] / 255
        if smooth:
            if not old or not old.get(slot):
                continue
            step = pixels.to_linear(pixels.resample(r, 1)[0] / 255) - pixels.to_linear(pixels.resample(old[slot], 1)[0] / 255)
            part = tmap[..., 2][m] / 255
            c = pixels.to_linear(out[..., :3][m] / 255) + step * (pixels.to_linear(s) * 2 * part)[:, None]
            c = np.clip(pixels.to_srgb(c), 0, 1) * 255
        else:
            r = np.asarray(r, float)
            c = r[np.rint(s * (len(r) - 1)).astype(int)]
        out[..., :3][m] = np.rint(c)
    return out


# ---------------------------------------------------------------- jobs: generators that yield (part done, text)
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
    report(S)


def report(S):
    p, st = S.p, S.st
    w, h = S.box[2:]
    n = sum(len(j["frames"]) for j in S.jobs) * len(S.dirs)
    out = [f"Frame: {w} x {h} pixels", f"Model: {S.tall * (p.height / S.tall if p.height else 1):.2f} m tall",
           f"Pictures to render: {n}" + (f"  (about {clock(n * p.seconds)})" if p.seconds else "")]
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
    if S.p.save_shadow and not S.shadow:
        S.notes.append("! A level Side View can't see the ground, so there is no ground shadow")
    p.info = "\n".join(out + S.notes)


def clock(s):
    return f"{s:.0f} seconds" if s < 90 else f"{s / 60:.0f} minutes" if s < 5400 else f"{s / 3600:.1f} hours"


def job_preview(context):
    S = Setup(context)
    p, sc = S.p, S.scene
    d = S.dirs[min(p.view_dir, len(S.dirs)) - 1]
    S.dirs = [d]
    acts = [a for a in S.anims if a.kind == "ACTION"]
    playing = {o.animation_data.action for o in S.objs if o.animation_data and o.animation_data.action}
    a = next((a for a in acts if a.action in playing), acts[0] if acts else None)
    f = sc.frame_current
    if a and not a.start <= f <= a.end:
        f = int(a.start)
    swap = capture.Actions(S.objs)
    yield .1, "Rendering the preview"
    try:
        with capture.Studio(sc, context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            S.prepare(studio)
            swap.play(a.action if a else None)
            studio.go_to(f)
            v = S.view(d[2])
            x, y = v.project(capture.world_points(studio.scene, S.objs) - S.anchor)
            S.shadow_box = None
            S.box = S.fit(np.array([x.min(), x.max(), y.min(), y.max()]), S.grow + p.border, False)
            t = time.time()
            raw = studio.shoot(v, S.anchor, S.box)
            img = S.color(S.shade(raw, v))[0]
            p.seconds = time.time() - t
    finally:
        swap.restore()
    show(context, img)
    S.notes.insert(0, f"Preview: {a.name if a else 'Static Pose'}, frame {f}, direction {d[0]}, {S.box[2]} x {S.box[3]} pixels")
    p.info = "\n".join(S.notes)


PREVIEW = "Studio Tools Preview"


def show(context, img):
    """Puts a picture in the panel, and in an image you can open in the Image Editor."""
    p = context.scene.studio_sprite
    if p.shown:
        ui.drop_icon(p.shown)
    p.shown = f"preview{time.time()}"
    if not bpy.app.background:
        ui.icon(p.shown, lambda: img, 384)
    h, w = img.shape[:2]
    old = bpy.data.images.get(PREVIEW)
    if old and tuple(old.size) != (w, h):
        old.scale(w, h)
    im = old or bpy.data.images.new(PREVIEW, w, h, alpha=True)
    im.alpha_mode = "STRAIGHT"
    im.pixels.foreach_set((img[::-1].astype(np.float32) / 255).ravel())
    im.update()


def base_folder(context):
    p, st = context.scene.studio_sprite, context.scene.studio_style
    if p.folder.startswith("//") and not bpy.data.filepath:
        if not st.path:
            raise Problem("Save your Blender file, or choose a full folder in Save To")
        root = os.path.join(os.path.dirname(st.path), p.folder[2:])
    else:
        root = bpy.path.abspath(p.folder)
    return os.path.join(os.path.normpath(root), default_name(context))


def job_render(context):
    S = Setup(context)
    if not S.anims:
        raise Problem("Tick at least one animation to capture")
    p, st = S.p, S.st
    name, base = default_name(context), base_folder(context)
    os.makedirs(base, exist_ok=True)
    swap = capture.Actions(S.objs)
    started, files, meta, godot, clipped = time.time(), [], {}, [], False
    used = set()

    def save(rel, a):
        output.png(os.path.join(base, rel), a)
        files.append(rel)
    try:
        with capture.Studio(S.scene, context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            S.prepare(studio)
            for t in S.measure(studio, swap, S.anims):
                yield 0, t
            limit, (w, h) = int(st.max_size), S.box[2:]
            for j in S.jobs:                                      # find size problems before the long part
                j["pages"] = output.layout(len(S.dirs), len(j["frames"]), w, h, limit)
                if S.shadow:
                    j["spages"] = output.layout(len(S.dirs), len(j["frames"]), *S.shadow_box[2:], limit)
            total, done = sum(len(j["frames"]) for j in S.jobs) * len(S.dirs), 0
            views, canvas = [S.view(d[2]) for d in S.dirs], S.canvas()
            for j in S.jobs:
                a, nf = j["anim"], len(j["frames"])
                swap.play(a.action if a.kind == "ACTION" else None)
                got = [[None] * nf for _ in S.dirs]
                shadows = [[None] * nf for _ in S.dirs]
                for i, f in enumerate(j["frames"]):
                    studio.go_to(f)
                    for k, v in enumerate(views):
                        raw = studio.shoot(v, S.anchor + j["move"][i], canvas)
                        if S.shadow:
                            shadows[k][i] = S.crop(S.shadow_picture(raw), canvas, S.shadow_box)
                        q = S.shade(raw, v)
                        e = q["a"]
                        clipped |= bool(S.grow and (e[0].any() or e[-1].any() or e[:, 0].any() or e[:, -1].any()))
                        got[k][i] = q
                        done += 1
                        yield done / total, f"{a.name}: picture {done} of {total}, about {clock((time.time() - started) / done * (total - done))} left"
                fname = style.safe(f"{name}_{a.name}").replace(" ", "_")
                while fname.lower() in used:
                    fname += "_2"
                used.add(fname.lower())
                cells, normals, maps = ([[None] * nf for _ in S.dirs] for _ in range(3))
                for k in range(len(S.dirs)):
                    row = got[k]
                    if not S.smooth and S.look["bands"] and S.look["cleanup"]:
                        for q, f in zip(row, pixels.steady([q["f"] for q in row], [q["part"] * 0 + q["mat"].astype(np.int64) for q in row])):
                            q["f"] = f
                    for i, q in enumerate(row):
                        cells[k][i], normals[k][i], maps[k][i] = (S.crop(x, canvas, S.box) for x in S.color(q))
                        row[i] = None
                    yield done / total, f"{a.name}: drawing pixels"

                def sheets(kind, data, pages, fw, fh):
                    names = []
                    for n, g in enumerate(pages):
                        rel = f"{fname}{kind}_sheet{'_' + str(n + 1) if len(pages) > 1 else ''}.png"
                        save(rel, output.build(g, data, nf, fw, fh))
                        names.append(rel)
                    return names
                pages = j["pages"]
                names = sheets("", cells, pages, w, h)
                fps = S.scene.render.fps / S.scene.render.fps_base / p.step
                g = pages[0]
                m = meta[a.name] = {
                    "sheet": names[0], "frames": nf, "hframes": g["columns"], "vframes": g["rows"], "columns": g["columns"], "rows": g["rows"],
                    "directions_per_row": g["per_row"] or 1, "frame_index": "direction * frames + frame", "fps": round(fps, 4),
                    "loop": a.loop != "ONCE", "loop_mode": a.loop.lower(), "frame_width": w, "frame_height": h,
                    "pages": [{"sheet": s, "first_direction": q["first"], "direction_count": q["count"], "hframes": q["columns"], "vframes": q["rows"]}
                              for s, q in zip(names, pages)]}
                if p.save_normal:
                    m["normal_sheets"] = sheets("_normal", normals, pages, w, h)
                if S.has_team and p.save_map:
                    m["team_map_sheets"] = sheets("_teammap", maps, pages, w, h)
                if S.has_team and p.save_teams:
                    secs = style.sections_dict(st)
                    m["team_sheets"] = {}
                    first = {i + 1: secs.get(q.ramp) for i, q in enumerate(st.teams[0].picks[:st.team_slots])}
                    for t in st.teams:
                        ramps = {i + 1: secs.get(q.ramp) for i, q in enumerate(t.picks[:st.team_slots])}
                        swapped = [[pixels.background(recolor(c, tm, ramps, S.smooth, first), "TRANSPARENT") for c, tm in zip(cr, mr)] for cr, mr in zip(cells, maps)]
                        m["team_sheets"][t.name] = sheets("_" + style.safe(t.name).replace(" ", "_"), swapped, pages, w, h)
                if S.shadow:
                    sp = j["spages"]
                    m["shadow_sheets"] = sheets("_shadow", shadows, sp, *S.shadow_box[2:])
                    m["shadow_hframes"], m["shadow_vframes"] = sp[0]["columns"], sp[0]["rows"]
                if p.save_frames:
                    for k, d in enumerate(S.dirs):
                        for i in range(nf):
                            output.png(os.path.join(base, "frames", fname, f"{fname}_{d[1]}_{i:03d}.png"), cells[k][i])
                if p.save_gif:
                    show_dirs = range(0, len(S.dirs), max(1, len(S.dirs) // 8))
                    z = max(1, min(4, 200 // max(w, h)))
                    big = [np.concatenate([np.concatenate([cells[k][i] for k in list(show_dirs)[r:r + 4]] + [np.zeros((h, w * (4 - len(list(show_dirs)[r:r + 4])), 4), np.uint8)]
                                                          * (len(show_dirs) > 4), 1) for r in range(0, len(show_dirs), 4)], 0).repeat(z, 0).repeat(z, 1) for i in range(nf)]
                    if a.loop == "PINGPONG":
                        big += big[-2:0:-1]
                    output.gif(os.path.join(base, fname + "_preview.gif"), big, fps)
                godot.append((a.name, nf, fps, a.loop, list(zip(names, pages))))
                show(context, cells[0][0])
    finally:
        swap.restore()
    if p.lock:
        p.locked = S.keep
    write_data(S, name, base, meta, godot, files)
    p.seconds = (time.time() - started) / max(done, 1)
    if clipped:
        S.notes.append("! Part of the model touched the edge of the frame. Raise Border if something looks cut off")
    report(S)
    p.info = f"Finished in {clock(time.time() - started)}\nSaved in {base}\n" + p.info


def write_data(S, name, base, meta, godot, files):
    p, st = S.p, S.st
    l, t, w, h = S.box
    tilt = style.tilt(st)
    ground = 1.0 if style.square(st) else math.sin(math.radians(tilt))
    data = {"format": "studio_sprite", "version": 1, "tool": "Sprite Studio 3.0", "name": name, "view": st.view.lower(),
            "pixels_per_meter": round(S.ppm if p.height == 0 else style.ppm(st), 4), "camera_tilt_degrees": round(tilt, 3), "floor_shape": st.floor_shape,
            "look": p.look or st.look_name, "directions": len(S.dirs), "directions_row_order": [d[1] for d in S.dirs], "direction_names": [d[0] for d in S.dirs],
            "direction_angles_degrees": [d[2] for d in S.dirs], "ground_scale_y": round(ground, 6), "frame_width": w, "frame_height": h,
            "offset": [l + w / 2, -(t - h / 2)], "anchor_pixel": [-l, t], "pin_pixel_is_frame_center": [l + w / 2, t - h / 2] == [0, 0],
            "foot_collider": {"radius_x": round(max(float(S.foot[0]), float(S.foot[1])) * S.ppm, 2),
                              "radius_y": round(max(float(S.foot[0]), float(S.foot[1])) * S.ppm * max(ground, .15), 2)},
            "animations": meta}
    if S.shadow:
        sl, stp, sw, sh = S.shadow_box
        data["shadow"] = {"frame_width": sw, "frame_height": sh, "offset": [sl + sw / 2, -(stp - sh / 2)]}
    if S.has_team:
        secs = style.sections_dict(st)
        data["team_colors"] = {"per_character": st.team_slots, "map": "red = team color number, green = shade from dark (0) to light (255), blue = how much of the pixel is team color",
                               "teams": {q.name: [[palette_io.to_hex(c) for c in secs.get(x.ramp, [])] for x in q.picks[:st.team_slots]] for q in st.teams}}
    if p.save_tres:
        root = output.godot_root(base)
        res = "res://" + os.path.relpath(base, root).replace("\\", "/") if root else p.res_folder.rstrip("/") + "/" + name
        data["spriteframes"] = f"{name}_frames.tres"
        output.tres(os.path.join(base, data["spriteframes"]), res, godot, [d[0] for d in S.dirs], w, h, len(S.dirs) == 1 and not S.side)
        if not root:
            S.notes.append(f"! These files aren't inside a Godot project. Copy this folder to {res} so the .tres finds its pictures")
    if S.box and any(data["offset"]):
        S.notes.append(f"In Godot, set the sprite's Offset to x {data['offset'][0]:g}, y {data['offset'][1]:g}")
    data["files"] = {f: output.digest(os.path.join(base, f)) for f in files}
    with open(os.path.join(base, f"{name}_sprite_data.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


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
            p.info = "Stopped. Nothing in your scene was changed"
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


KINDS = ("materials", "meshes", "armatures", "curves", "lights", "cameras", "node_groups", "images")


def import_model(context, path):
    sc, p = context.scene, context.scene.studio_sprite
    with bpy.data.libraries.load(path, link=False) as (src, _):
        if not src.scenes:
            raise Problem("that file has no scene")
    if p.imported:
        for o in list(p.imported.all_objects):
            bpy.data.objects.remove(o)
        for c in list(p.imported.children_recursive) + [p.imported]:
            bpy.data.collections.remove(c)
        for a in [a for a in bpy.data.actions if a.get("studio_import")]:
            bpy.data.actions.remove(a)
        for kind in KINDS:                                            # what only the old import used, so names don't become "Walk.001"
            data = getattr(bpy.data, kind)
            for x in [x for x in data if x.get("studio_import") and x.users == 0]:
                data.remove(x)
    before = {kind: set(getattr(bpy.data, kind)) for kind in KINDS + ("actions",)}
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
    """Measure every frame, show the sheet sizes, and point out problems. Nothing is saved"""
    bl_idname, bl_label = "studio.sprite_check", "Check"

    def begin(self, context):
        return job_check(context)


class ST_OT_sprite_preview(Job, bpy.types.Operator):
    """Render the current frame as a sprite and show it here. Nothing is saved"""
    bl_idname, bl_label = "studio.sprite_preview", "Preview"

    def begin(self, context):
        return job_preview(context)


class ST_OT_sprite_render(Job, bpy.types.Operator):
    """Render every ticked animation and save the sheets. Press Esc to stop"""
    bl_idname, bl_label = "studio.sprite_render", "Render Sprite Sheets"
    replace: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def edited(self, context):
        try:
            base = base_folder(context)
        except Problem:
            return None, []
        return base, output.old_files(os.path.join(base, f"{default_name(context)}_sprite_data.json"))

    def invoke(self, context, event):
        self.names = self.edited(context)[1]
        if self.names:
            return context.window_manager.invoke_props_dialog(self, width=420, title="You edited some of these sheets", confirm_text="Back Up and Render")
        return self.execute(context)

    def draw(self, context):
        L = self.layout
        L.label(text="These files changed since the last render:", icon="ERROR")
        for n in self.names[:8]:
            L.label(text="    " + n)
        if len(self.names) > 8:
            L.label(text=f"    and {len(self.names) - 8} more")
        L.label(text="Rendering makes new ones. Your versions are copied")
        L.label(text="to a folder named 'my_edits' first.")

    def begin(self, context):
        base, names = self.edited(context)
        if names:
            keep = os.path.join(base, "my_edits", datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
            os.makedirs(keep, exist_ok=True)
            ignore = os.path.join(base, "my_edits", ".gdignore")          # Godot should not import the backups
            open(ignore, "a").close()
            for n in names:
                shutil.copy2(os.path.join(base, n), os.path.join(keep, n))
        return job_render(context)


class ST_OT_sprite_unlock(bpy.types.Operator):
    """Forget the locked frame size, so the next render can be smaller"""
    bl_idname, bl_label = "studio.sprite_unlock", "Reset Locked Size"

    def execute(self, context):
        context.scene.studio_sprite.locked = (0, 0, 0, 0)
        return {"FINISHED"}


class ST_OT_sprite_folder(bpy.types.Operator):
    """Open the folder with the finished sprites"""
    bl_idname, bl_label = "studio.sprite_folder", "Open Folder"

    def execute(self, context):
        try:
            base = base_folder(context)
        except Problem as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        while not os.path.isdir(base) and os.path.dirname(base) != base:
            base = os.path.dirname(base)
        bpy.ops.wm.path_open(filepath=base)
        return {"FINISHED"}


class ST_OT_sprite_look(bpy.types.Operator):
    """Use this look for this sprite only"""
    bl_idname, bl_label = "studio.sprite_look", "Look for This Sprite"
    look: StringProperty()

    def execute(self, context):
        context.scene.studio_sprite.look = self.look
        return {"FINISHED"}


class ST_MT_sprite_looks(bpy.types.Menu):
    bl_label = "Look for This Sprite"
    bl_description = "Use the game's look, or pick a different one for this sprite only"

    def draw(self, context):
        self.layout.operator("studio.sprite_look", text="Same as the Game").look = ""
        self.layout.separator()
        for n in list(style.LOOKS) + [l.name for l in context.scene.studio_style.custom_looks]:
            self.layout.operator("studio.sprite_look", text=n).look = n


class ST_OT_section_use(bpy.types.Operator):
    """Allow or skip this palette section for this sprite. Highlighted = allowed"""
    bl_idname, bl_label = "studio.section_use", "Use Section"
    section: StringProperty()

    def execute(self, context):
        p = context.scene.studio_sprite
        s = [n for n in p.skipped.split("\n") if n]
        s.remove(self.section) if self.section in s else s.append(self.section)
        p.skipped = "\n".join(s)
        return {"FINISHED"}


# ---------------------------------------------------------------- panels
class _Sprites:
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Sprites"


class ST_PT_sprite(_Sprites, bpy.types.Panel):
    bl_label, bl_idname = "Sprite Studio", "ST_PT_sprite"

    def draw(self, context):
        L, st, p = self.layout, context.scene.studio_style, context.scene.studio_sprite
        if not ui.game_box(L, context):
            return
        c = L.column(align=True)
        for t, i in zip(ui.summary(st), ("VIEW_CAMERA", "TEXTURE", "SHADING_RENDERED")):
            c.label(text=t, icon=i)
        b = L.box()
        b.label(text="Saved with the game", icon="FILE_TICK")
        b.use_property_split, b.use_property_decorate = True, False
        b.prop(p, "sides" if st.view == "SIDE" else "count")
        for k in ("frame_mode", "border", "anchor", "motion", "step"):
            b.prop(p, k)


class _Part(_Sprites):
    bl_parent_id = "ST_PT_sprite"

    @classmethod
    def poll(cls, context):
        return context.scene.studio_style.ready


class ST_PT_sprite_model(_Part, bpy.types.Panel):
    bl_label = "1. Model"

    def draw(self, context):
        L, p = self.layout, context.scene.studio_sprite
        L.use_property_split, L.use_property_decorate = True, False
        L.prop(p, "source")
        c = L.column(align=True)
        c.operator("studio.sprite_refresh", icon="FILE_REFRESH")
        c.operator("studio.sprite_import", icon="IMPORT")
        L.prop(p, "height")
        L.prop(p, "offset")


class ST_PT_sprite_anims(_Part, bpy.types.Panel):
    bl_label = "2. Animations"

    def draw(self, context):
        L, p = self.layout, context.scene.studio_sprite
        if not len(p.animations):
            L.label(text="Press Read Model first", icon="INFO")
            return
        r = L.row(align=True)
        r.operator("studio.sprite_select", text="All").on = True
        r.operator("studio.sprite_select", text="None").on = False
        for a in p.animations:
            c = L.column(align=True)
            c.prop(a, "enabled", text=a.name)
            if a.enabled and a.kind != "STATIC":
                r = c.row(align=True)
                r.prop(a, "start", text="")
                r.prop(a, "end", text="")
                c.prop(a, "loop", text="")


class ST_PT_sprite_colors(_Part, bpy.types.Panel):
    bl_label = "3. Colors"

    def draw(self, context):
        L, st, p = self.layout, context.scene.studio_style, context.scene.studio_sprite
        r = L.row(align=True)
        r.label(text="Look")
        r.menu("ST_MT_sprite_looks", text=p.look or "Same as the Game")
        look = style.look_values(st, p.look or None)
        if not len(p.materials):
            L.label(text="Press Read Model to list the materials", icon="INFO")
        for m in p.materials:
            b = L.box().column(align=True)
            r = b.row(align=True)
            r.prop(m, "open", text="", icon="DOWNARROW_HLT" if m.open else "RIGHTARROW", emboss=False)
            r.label(text=m.name)
            ramped = m.mode == "RAMP" or (m.mode == "GAME" and look["recolor"] == "RAMP")
            if m.team != "0":
                b.label(text=f"Team Color {m.team}", icon="COMMUNITY")
                if int(m.team) > st.team_slots:
                    b.label(text="Not used: too few team colors", icon="ERROR")
            elif ramped:
                b.prop_search(m, "ramp", st, "sections", text="", icon="COLOR")
            if m.open:
                b.prop(m, "team", text="")
                if m.team == "0":
                    b.prop(m, "mode", text="")
                if ramped or m.team != "0":
                    b.prop(m, "shift", slider=True)
        secs = style.sections_dict(st)
        if secs:
            L.label(text="Sections to use:")
            g = L.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
            skip = p.skipped.split("\n")
            for n in secs:
                g.operator("studio.section_use", text=n, depress=n not in skip).section = n


class ST_PT_sprite_output(_Part, bpy.types.Panel):
    bl_label = "4. Files"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        L, p = self.layout, context.scene.studio_sprite
        L.use_property_split, L.use_property_decorate = True, False
        L.prop(p, "sprite_name", placeholder=default_name(context))
        L.prop(p, "folder")
        L.prop(p, "background")
        c = L.column(heading="Also Save")
        for k in ("save_tres", "save_normal", "save_map", "save_teams", "save_shadow", "save_frames", "save_gif"):
            c.prop(p, k)
        if p.save_shadow:
            L.prop(p, "shadow_strength")
        if p.save_tres:
            L.prop(p, "res_folder")
        L.prop(p, "lock")
        if p.lock and any(p.locked):
            L.operator("studio.sprite_unlock", icon="X")


class ST_PT_sprite_go(_Part, bpy.types.Panel):
    bl_label = "5. Render"

    def draw(self, context):
        L, p = self.layout, context.scene.studio_sprite
        if p.task:
            L.progress(factor=p.progress, text=p.task)
            L.label(text="Press Esc to stop", icon="CANCEL")
            return
        L.prop(p, "view_dir")
        r = L.row(align=True)
        r.operator("studio.sprite_check", icon="VIEWZOOM")
        r.operator("studio.sprite_preview", icon="RESTRICT_RENDER_OFF")
        r = L.row()
        r.scale_y = 1.5
        r.operator("studio.sprite_render", icon="RENDER_ANIMATION")
        L.operator("studio.sprite_folder", icon="FILE_FOLDER")
        if p.shown and ui._icons is not None and p.shown in ui._icons:
            L.template_icon(ui._icons[p.shown].icon_id, scale=11)
        if p.info:
            c = L.box().column(align=True)
            width = max(18, int(context.region.width / (7 * context.preferences.system.ui_scale)) - 11)
            for ln in p.info.split("\n"):
                bad, words, cur, first = ln.startswith("!"), ln.lstrip("! ").split(" "), "", True
                for wd in words + [None]:
                    if wd is None or (cur and len(cur) + len(wd) > width):
                        c.label(text=cur, icon=("ERROR" if bad else "DOT") if first else "BLANK1")
                        cur, first = "", False
                    if wd is not None:
                        cur = f"{cur} {wd}".strip()


CLASSES = (ST_Anim, ST_Mat, ST_Sprite, ST_OT_sprite_refresh, ST_OT_sprite_import, ST_OT_sprite_select, ST_OT_sprite_check, ST_OT_sprite_preview,
           ST_OT_sprite_render, ST_OT_sprite_unlock, ST_OT_sprite_folder, ST_OT_sprite_look, ST_MT_sprite_looks, ST_OT_section_use, ST_PT_sprite,
           ST_PT_sprite_model, ST_PT_sprite_anims, ST_PT_sprite_colors, ST_PT_sprite_output, ST_PT_sprite_go)
