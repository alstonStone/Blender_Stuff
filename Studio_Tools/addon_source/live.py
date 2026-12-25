"""The preview at the bottom of every tab. Color changes repaint a stored capture; only camera, light and model changes render again."""
import json
import time
import bpy
from . import sprite, style, ui

_state = dict(done=None, waiting=None, key=None, shot=None, model=0, busy=False, quiet=0.0, error="", takes=0, paints=0)


def signature(context):
    """Everything that can change the picture."""
    sc = context.scene
    p = sc.studio_sprite
    d = style.to_dict(sc)
    d.pop("tools", None)
    return json.dumps([sc.name, d, render_key(sc), p.background, sprite.options(sc).look, p.skipped, p.show_team, _state["model"], sc.frame_current,
                       [(m.kind, m.name, m.mode, m.ramp, m.team, round(m.shift, 4), [round(c, 4) for c in m.color]) for m in p.materials],
                       [(a.name, a.enabled) for a in p.animations]], default=str)


def render_key(sc):
    """The choices in the Capture tab that need a new render. Files to save don't matter here."""
    p, o = sc.studio_sprite, sprite.options(sc)
    out = [p.kind, p.source.name if p.source else "", p.color_by]
    for k in ("count", "sides", "anchor", "border", "split", "shown", "size_choice", "size_custom", "fit", "turn", "tilt", "cut", "cut_distance",
              "keep_below", "make", "list_by", "front_depth", "front_height", "edges", "tile", "blend", "wobble", "ground_a", "ground_b", "glow"):
        v = getattr(o, k, None)
        out.append(round(v, 4) if isinstance(v, float) else v)
    if p.kind == "CHARACTER":
        out += [round(p.height, 4), [round(v, 4) for v in p.offset], [a.name for a in p.animations if a.enabled]]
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
    return json.dumps([S.scene.name, render_key(S.scene), st.view, style.tilt(st), style.square(st), style.ppm(st), c["renderer"], S.smooth, light, soft, S.grow,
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
            _state["shot"], _state["key"] = sprite.shoot_preview(context, S), key
            _state["takes"] += 1
        finally:
            _state["busy"], _state["quiet"] = False, time.time() + .4     # Blender reports our own clean-up as changes
    sprite.show(context, sprite.paint(S, _state["shot"]), _state["shot"]["name"])
    _state["paints"] += 1
    return True


@bpy.app.handlers.persistent
def _changed(scene, depsgraph):
    if _state["busy"] or sprite.Job.busy or time.time() < _state["quiet"]:
        return
    for u in depsgraph.updates:
        if u.is_updated_geometry or u.is_updated_transform or isinstance(u.id, bpy.types.Material):
            _state["model"] += 1
            return


def _tick():
    wm = bpy.context.window_manager
    if not wm or not getattr(wm, "studio_live", False) or not wm.windows:
        return None
    win = wm.windows[0]
    if sprite.Job.busy or _state["busy"] or win.screen.is_animation_playing:
        return .3
    with bpy.context.temp_override(window=win):
        c = bpy.context
        if not c.scene.studio_style.ready or c.mode not in {"OBJECT", "POSE"}:
            return .5
        try:
            sig = signature(c)
            if sig == _state["done"]:
                return .1
            settled = sig == _state["waiting"]
            _state["waiting"] = sig
            if not update(c, wait=not settled):
                return .15
            _state["done"], _state["error"] = signature(c), ""
        except (sprite.Problem, ValueError, RuntimeError, OSError) as e:
            _state["done"], _state["error"] = _state["waiting"], str(e)
        for a in win.screen.areas:
            if a.type == "VIEW_3D":
                a.tag_redraw()
    return .05


def start():
    _state.update(done=None, waiting=None, shot=None, key=None, error="")
    if _changed not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_changed)
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=.05, persistent=True)


def stop():
    if _changed in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_changed)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _state["shot"] = _state["key"] = None


PROP = bpy.props.BoolProperty(name="Live Preview", default=False, update=lambda self, c: start() if self.studio_live else stop(),
                              description="Keep the picture up to date while you change settings. Colors repaint at once. Camera, light and model changes "
                                          "render again, which takes longer on big models. Pauses in Edit Mode and while an animation plays")


class _Preview:
    bl_space_type, bl_region_type, bl_label, bl_order = "VIEW_3D", "UI", "Preview", 90

    @classmethod
    def poll(cls, context):
        return context.scene.studio_style.ready

    def draw(self, context):
        L, p, wm, st = self.layout, context.scene.studio_sprite, context.window_manager, context.scene.studio_style
        r = L.row(align=True)
        r.prop(wm, "studio_live", toggle=True, icon="HIDE_OFF" if wm.studio_live else "HIDE_ON")
        if not wm.studio_live:
            r.operator("studio.sprite_preview", text="", icon="FILE_REFRESH")
        if p.kind in ("CHARACTER", "OBJECT"):
            L.prop(p, "view_dir")
        if p.kind in ("CHARACTER", "OBJECT", "ICON", "EFFECT") and any(m.team != "0" for m in p.materials) and len(st.teams):
            r = L.row(align=True)
            r.label(text="Show Team")
            r.menu("ST_MT_show_team", text=st.teams[min(p.show_team, len(st.teams) - 1)].name, icon="COMMUNITY")
        if wm.studio_live and _state["error"]:
            L.label(text=_state["error"].split(". ")[0][:60], icon="ERROR")
        keys = [k for k in p.shown.split("|") if ui._icons is not None and k in ui._icons]
        texts = [t for _, t in sprite._last.get("all", [])]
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
