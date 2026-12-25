"""The preview at the bottom of every tab. Color changes repaint a stored capture; only camera, light and model changes render again."""
import json
import time
import traceback
import bpy
from . import sprite, style, ui

FRESH = dict(done=None, waiting=None, since=0.0, key=None, shot=None, error="", fails=0, again=0.0)
_state = dict(FRESH, model=0, busy=False, takes=0, paints=0)


def signature(context):
    """Everything that can change the picture."""
    sc = context.scene
    p = sc.studio_sprite
    d = style.to_dict(sc, tools=False)
    return json.dumps([sc.name, d, render_key(sc), p.background, sprite.options(sc).look, p.skipped, p.show_team, _state["model"], sc.frame_current,
                       [(m.kind, m.name, m.mode, m.ramp, m.team, round(m.shift, 4), [round(c, 4) for c in m.color]) for m in p.materials],
                       [(a.name, a.enabled) for a in p.animations], [o.name for o in sprite.objects(context)]], default=str)


def render_key(sc):
    """The choices in the Capture tab that need a new render. Files to save don't matter here."""
    p, o = sc.studio_sprite, sprite.options(sc)
    out = [p.kind, p.source.name if p.source else "", p.color_by]
    for k in ("count", "sides", "anchor", "border", "split", "size_choice", "size_custom", "fit", "turn", "tilt", "cut", "cut_distance",
              "keep_below", "make", "list_by", "front_depth", "front_height", "collision", "base_height", "save_scene", "edges", "tile", "blend", "wobble", "ground_a", "ground_b", "glow"):
        v = getattr(o, k, None)
        out.append(round(v, 4) if isinstance(v, float) else v)
    if p.kind == "CHARACTER":
        out += [round(p.height, 4), [round(v, 4) for v in p.offset], [a.name for a in p.animations if a.enabled]]
    else:
        out.append(getattr(o, "shown", 0))                         # which one of the list. (A character has something else under this name)
    if p.kind in ("CHARACTER", "OBJECT"):
        out.append(p.view_dir)
    if p.kind == "BUILDING":
        out += [(i.name, i.role) for i in o.places]
    if p.kind == "MAP":
        out += [(i.name, i.role, i.layer) for i in o.places] + [[round(v, 2) for v in sc.cursor.location]]
    return out


def capture_key(S):
    """Only what needs a new render."""
    st, c = S.st, S.cfg
    light = [round(float(v), 4) for v in (c["sun"], *c["sun_color"], c["softness"], c["elevation"], c["direction"], c["fill"], c["rim"])]
    soft = [c["ambient"], *c["ambient_color"], c["samples"]] if S.smooth or S.volumes or c["softness"] else []
    light.append(c.get("hdri"))
    return json.dumps([S.scene.name, render_key(S.scene), [o.name for o in S.objs], st.view, style.tilt(st), style.square(st), style.ppm(st), c["renderer"], S.smooth, light, soft, S.grow,
                       S.scene.frame_current, _state["model"]], default=str)


def update(context, wait=False):
    """Bring the picture up to date. With wait=True, returns False instead of rendering, so a dragged slider can settle first."""
    S = sprite.Setup(context)
    key = capture_key(S)
    if key != _state["key"] or _state["shot"] is None:
        if wait:
            return False
        _state["busy"] = True
        try:
            shot = sprite.shoot_preview(context, S)
            context.view_layer.update()                            # Blender reports our own clean-up now, while nobody listens
        finally:
            _state["busy"] = False
        _state["shot"], _state["key"] = shot, key
        _state["takes"] += 1
    sprite.show(context, sprite.paint(S, _state["shot"]), _state["shot"]["name"])
    _state["paints"] += 1
    return True


@bpy.app.handlers.persistent
def _changed(scene, depsgraph):
    if _state["busy"] or sprite.Job.busy:
        return
    for u in depsgraph.updates:
        # every click on a setting is reported as a change of the whole scene, but the settings are compared anyway
        if not isinstance(u.id, bpy.types.Scene) and (u.is_updated_geometry or u.is_updated_transform or isinstance(u.id, bpy.types.Material)):
            _state["model"] += 1
            return


def _step(wm):
    win = wm.windows[0]
    if sprite.Job.busy or _state["busy"] or win.screen.is_animation_playing:
        return .3
    with bpy.context.temp_override(window=win):
        c, now = bpy.context, time.time()
        if not c.scene.studio_style.ready or c.mode not in {"OBJECT", "POSE"}:
            return .5
        p, n = c.scene.studio_sprite, sprite.directions(c.scene)
        if p.view_dir > n > 1:                                     # there were more directions before
            p.view_dir = n
        sig = signature(c)
        if sig == _state["done"] and not (_state["again"] and now > _state["again"]):
            _state["since"] = 0.0
            return .1
        _state["since"] = _state["since"] or now
        settled = sig == _state["waiting"] or now - _state["since"] > 2          # something may never stop changing
        _state["waiting"] = sig
        try:
            if not update(c, wait=not settled):
                return .15
            _state.update(error="", fails=0, again=0.0)
        except sprite.Problem as e:                                # something the person has to change
            _state.update(error=str(e), fails=0, again=0.0)
        except Exception as e:                                     # anything else may work the next time
            traceback.print_exc()
            n = _state["fails"] = _state["fails"] + 1
            _state.update(error=f"{e or type(e).__name__}", again=time.time() + n if n < 4 else 0.0, shot=None, key=None)
        _state["done"], _state["since"] = sig, 0.0                 # what was drawn. If something changed meanwhile, the next look notices it
        for a in win.screen.areas:
            if a.type == "VIEW_3D":
                a.tag_redraw()
    return .05


def _tick():
    wm = bpy.context.window_manager
    if not wm or not getattr(wm, "studio_live", False) or not wm.windows:
        return None
    try:
        return _step(wm)
    except Exception:                                              # never stop: a stopped preview looks like one that is up to date
        traceback.print_exc()
        return 1.0


def listen():
    """Make sure the preview is running. Also called by the panel, so it can't stay asleep."""
    if _changed not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_changed)
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=.05, persistent=True)


def start():
    _state.update(FRESH)
    listen()


def stop():
    if _changed in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_changed)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _state["shot"] = _state["key"] = None


PROP = bpy.props.BoolProperty(name="Live Preview", default=False, update=lambda self, c: start() if self.studio_live else stop(),
                              description="Keep the picture up to date while you change settings. Colors repaint at once. Camera, light and model changes "
                                          "render again, which takes longer on big models. Pauses in Edit Mode and while an animation plays")


def _shapes(self, context):
    if sprite._last.get("all"):
        sprite.draw_icons(context)


SHAPES = bpy.props.BoolProperty(name="Show Collision", default=True, update=_shapes,
                                description="Draw the collision shapes over the preview. Orange stops characters, green opens the roof. They are never part of your pictures")


class _Preview:
    bl_space_type, bl_region_type, bl_label, bl_order = "VIEW_3D", "UI", "Preview", 90

    @classmethod
    def poll(cls, context):
        return context.scene.studio_style.ready

    def draw(self, context):
        L, p, wm, st = self.layout, context.scene.studio_sprite, context.window_manager, context.scene.studio_style
        keys = [k for k in p.shown.split("|") if ui._icons is not None and k in ui._icons]
        if wm.studio_live:
            listen()
        r = L.row(align=True)
        r.prop(wm, "studio_live", toggle=True, icon="HIDE_OFF" if wm.studio_live else "HIDE_ON")
        if not wm.studio_live:
            r.operator("studio.sprite_preview", text="", icon="FILE_REFRESH")
        if sprite.directions(context.scene) > 1:
            L.prop(p, "view_dir")
        if keys and any(q[2] for q in sprite._last.get("all", [])):
            L.prop(wm, "studio_shapes")
        if p.kind in ("CHARACTER", "OBJECT", "ICON", "EFFECT") and any(m.team != "0" for m in p.materials) and len(st.teams):
            r = L.row(align=True)
            r.label(text="Show Team")
            r.menu("ST_MT_show_team", text=st.teams[min(p.show_team, len(st.teams) - 1)].name, icon="COMMUNITY")
        if wm.studio_live and _state["error"]:
            words = _state["error"].split(". ")[0]
            L.label(text=words[:44], icon="ERROR")
            if words[44:]:
                L.label(text=words[44:92], icon="BLANK1")
        texts = [q[1] for q in sprite._last.get("all", [])]
        for i, key in enumerate(keys):
            if i < len(texts) and texts[i]:
                L.label(text=texts[i])
            L.template_icon(ui._icons[key].icon_id, scale=11)
        if keys:
            L.operator("studio.frame_save", icon="IMAGE_DATA")
        elif not wm.studio_live:
            L.label(text="Turn on Live Preview", icon="INFO")


class ST_PT_live_style(_Preview, bpy.types.Panel):
    bl_category, bl_parent_id = "Style", "ST_PT_style"


class ST_PT_live_palette(_Preview, bpy.types.Panel):
    bl_category = "Palette"


class ST_PT_live_capture(_Preview, bpy.types.Panel):
    bl_category, bl_parent_id = "Capture", "ST_PT_capture"


CLASSES = (ST_PT_live_style, ST_PT_live_palette, ST_PT_live_capture)
