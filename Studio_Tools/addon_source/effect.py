"""Effects: fire, smoke, magic. One direction, any part of the timeline."""
from types import SimpleNamespace
import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from . import capture, sprite, style
from .sprite import JOBS, Problem, Setup
from .style import P


class ST_Effect(bpy.types.PropertyGroup):
    home = "effects"                                              # the folder inside the Godot project
    glow: P(BoolProperty, "Glow", "For fire, magic and light: dark parts become see-through, and the effect brightens what is behind it in Godot. Turn off for smoke, dust and debris", default=True)
    loop: P(EnumProperty, "Playback", "How Godot plays the effect", items=sprite.LOOPS, default="LOOP")
    step: P(IntProperty, "Frame Step", "1 = every frame. 2 = every second frame, for smaller sheets. The playing time stays the same", default=2, min=1, max=60)
    border: P(IntProperty, "Border", "Empty pixels kept around the effect on every side", default=0, min=0, max=64)
    anchor: P(EnumProperty, "Anchor", "The point you place in Godot", items=sprite.ANCHORS, default="FLOOR")
    save_scene: P(BoolProperty, "Godot Scene", "A folder with a scene that plays the effect by itself, with the glow already set up. Drag the scene into your level. "
                  "Off = only the pictures", default=True)
    save_gif: P(BoolProperty, "Preview GIF", "Also save a small moving preview", default=True)
    save_frames: P(BoolProperty, "Single Frames", "Also save every frame as its own picture", default=False)
    look: P(StringProperty, "Look", "Empty = the game's look. Pick another look for effects only")
    folder: P(StringProperty, "Save To", "Empty = the folder named effects in your Godot project. Or choose your own folder for finished effects", subtype="DIR_PATH", options=set(style.PATH_OPTIONS))
    res_folder: StringProperty(default="res://effects")                    # only so version 3.3 can still read the style
    # about this file only
    own_range: BoolProperty(name="Choose Frames", default=False, description="Off = the whole timeline of the scene, from Start to End")
    start: IntProperty(name="First Frame", default=1, description="First frame of the effect to capture")
    end: IntProperty(name="Last Frame", default=24, description="Last frame of the effect to capture")


style.TOOLS["effect_studio"] = (sprite.GROUPS["EFFECT"], [(k, k) for k in ("glow", "loop", "step", "border", "anchor", "save_scene", "save_gif", "save_frames", "look", "folder", "res_folder")])


def setup(context, objs=None):
    S, sc = Setup(context, objs), context.scene
    o = S.o
    a, b = (o.start, o.end) if o.own_range else (sc.frame_start, sc.frame_end)
    if b < a:
        raise Problem("The last frame comes before the first frame")
    S.anims = [SimpleNamespace(kind="TIMELINE", action=None, name="default", start=a, end=b, loop=o.loop)]
    if (b - a) // o.step > 240:
        S.notes.append(f"! That is {(b - a) // o.step + 1} pictures. Most effects need 8 to 40. Turn on Choose Frames, or raise Frame Step")
    return S


def check(context):
    S = setup(context)
    swap = capture.Actions(S.objs)
    with capture.Studio(S.scene, context.view_layer, S.objs, S.cfg) as studio:
        S.super = studio.super
        S.prepare(studio)
        for i, t in enumerate(S.measure(studio, swap, S.anims)):
            yield min(.95, i / 60), "Measuring"
    S.check_size(*S.box[2:], len(S.jobs[0]["frames"]), "One frame")
    n = len(S.jobs[0]["frames"])
    for name in sprite.unbaked(S.scene, S.objs):
        S.notes.append(f"! The simulation on '{name}' isn't baked, so frames may come out wrong. Bake it first")
    fps = S.scene.render.fps / S.scene.render.fps_base / S.step
    context.scene.studio_sprite.info = "\n".join([f"{n} frames, {n / fps:.1f} seconds", f"Largest possible frame: {S.box[2]} x {S.box[3]} pixels. Empty space is cut off"] + S.notes)


def render(context):
    yield from sprite.render_sheets(context, setup(context))


def crop(img):
    ys, xs = np.nonzero(img[..., 3])
    return img[ys.min():ys.max() + 1, xs.min():xs.max() + 1] if len(ys) else img


def take(context, S):
    sc, T = context.scene, setup(context)
    T.cfg["shadow"] = False
    with capture.Studio(sc, context.view_layer, T.objs, T.cfg) as studio:
        T.super = S.super = studio.super
        T.prepare(studio)
        v = T.view(0)
        x, y = v.project(capture.world_points(studio.scene, T.objs) - T.anchor)
        box = T.fit(np.array([x.min(), x.max(), y.min(), y.max()]), T.grow + 1, False)
        part = {**sprite.one_shot(T, studio, v, T.anchor, box), "after": crop}
    return dict(parts=[part], notes=T.notes, name=f"effect_{sc.frame_current:03d}", pictures=1, label=f"frame {sc.frame_current}")


JOBS["EFFECT"] = dict(check=check, render=render, take=take, files=sprite.data_files, label="Render Effect")
CLASSES = (ST_Effect,)
