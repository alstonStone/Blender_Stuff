"""Studio Tools: turn 3D models into 2D game art with one shared style."""
import bpy
from . import building, effect, exr, godot, ground, hdri, kinds, live, output, palette, palette_io, panels, pixels, shapes, sprite, style, style_ui, ui  # noqa: F401

MODULES = (style, ui, style_ui, palette, sprite, kinds, building, ground, effect, panels, live)
GROUPS = (("studio_style", style.ST_Style), ("studio_sprite", sprite.ST_Sprite), ("studio_object", kinds.ST_Object), ("studio_icon", kinds.ST_Icon),
          ("studio_map", kinds.ST_Map), ("studio_building", building.ST_Building), ("studio_ground", ground.ST_Ground), ("studio_effect", effect.ST_Effect))


@bpy.app.handlers.persistent
def _opened(*_):
    """After opening a file: forget pictures that only existed while Blender was running. Styles are never loaded by themselves."""
    for sc in bpy.data.scenes:
        p = sc.studio_sprite
        p.task, p.progress, p.shown = "", 0, ""
        if sc.studio_style.ready:
            style.ensure(sc)
            sprite.make_room(sc)


def register():
    for m in MODULES:
        for c in m.CLASSES:
            bpy.utils.register_class(c)
    for name, group in GROUPS:
        setattr(bpy.types.Scene, name, bpy.props.PointerProperty(type=group))
    bpy.types.WindowManager.studio_live, bpy.types.WindowManager.studio_shapes = live.PROP, live.SHAPES
    bpy.types.WindowManager.studio_more = bpy.props.PointerProperty(type=ui.ST_More)
    bpy.app.handlers.load_post.append(_opened)
    style.forget_history()


def unregister():
    if _opened in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_opened)
    live.stop()
    ui.close()
    del bpy.types.WindowManager.studio_live, bpy.types.WindowManager.studio_shapes, bpy.types.WindowManager.studio_more
    for name, _ in GROUPS:
        delattr(bpy.types.Scene, name)
    for m in reversed(MODULES):
        for c in reversed(m.CLASSES):
            bpy.utils.unregister_class(c)
