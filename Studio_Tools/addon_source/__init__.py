"""Studio Tools: turn 3D models into 2D game art with one shared style."""
import os
import bpy
from . import exr, output, palette, palette_io, pixels, sprite, style, style_ui, ui  # noqa: F401

MODULES = (style, ui, style_ui, palette, sprite)


@bpy.app.handlers.persistent
def _opened(*_):
    """After opening a file: bring back the game's style, so it stays the same in every file of the project."""
    for sc in bpy.data.scenes:
        st = sc.studio_style
        sp = sc.studio_sprite
        sp.task, sp.progress, sp.shown = "", 0, ""
        path = st.path if st.ready else (style.games()[0]["path"] if style.games() else "")
        if st.dirty and st.ready:
            continue
        if path and os.path.isfile(path):
            try:
                style.load(sc, path) if st.ready or sc == bpy.context.scene else None
            except (ValueError, OSError) as e:
                print("Studio Tools: could not load the game style:", e)


def _first_time():
    if bpy.data.scenes and not bpy.context.scene.studio_style.ready:
        _opened()


def register():
    for m in MODULES:
        for c in m.CLASSES:
            bpy.utils.register_class(c)
    bpy.types.Scene.studio_style = bpy.props.PointerProperty(type=style.ST_Style)
    bpy.types.Scene.studio_sprite = bpy.props.PointerProperty(type=sprite.ST_Sprite)
    bpy.app.handlers.load_post.append(_opened)
    bpy.app.timers.register(_first_time, first_interval=.3)


def unregister():
    if _opened in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_opened)
    if bpy.app.timers.is_registered(_first_time):
        bpy.app.timers.unregister(_first_time)
    ui.close()
    del bpy.types.Scene.studio_style, bpy.types.Scene.studio_sprite
    for m in reversed(MODULES):
        for c in reversed(m.CLASSES):
            bpy.utils.unregister_class(c)
