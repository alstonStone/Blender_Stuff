"""Pieces shared by every tab: the game box, small pictures, and safe drawing."""
import bpy
import numpy as np
from bpy.utils import previews
from . import pixels, style

_icons = None


def icon(key, make, size=64):
    """A small picture for the panel. `make` returns RGBA 0-255, top row first."""
    global _icons
    if _icons is None:
        _icons = previews.new()
    if key not in _icons:
        a = make()
        h, w = a.shape[:2]
        k = max(1, size // max(h, w))
        if k > 1:
            a = a.repeat(k, 0).repeat(k, 1)
        h, w = a.shape[:2]
        n = max(h, w)
        sq = np.zeros((n, n, 4), np.float32)
        y, x = (n - h) // 2, (n - w) // 2
        sq[y:y + h, x:x + w] = a / 255.0
        sq[..., :3] *= sq[..., 3:]
        p = _icons.new(key)
        p.icon_size = p.image_size = (n, n)
        flat = sq[::-1].ravel()
        p.image_pixels_float.foreach_set(flat)
        p.icon_pixels_float.foreach_set(flat)
    return _icons[key].icon_id


def drop_icon(key):
    if _icons is not None and key in _icons:
        del _icons[key]


def ball_icon(ramp, bands):
    key = "ball" + "".join("%02x%02x%02x" % c for c in ramp) + str(bands)
    return icon(key, lambda: pixels.ball(ramp, 48, bands), 48)


def close():
    global _icons
    if _icons is not None:
        previews.remove(_icons)
        _icons = None


def game_box(layout, context):
    """The box at the top of every tab. Returns False while no game style is loaded."""
    st = context.scene.studio_style
    box = layout.box()
    if not st.ready:
        box.label(text="Start with a game style", icon="INFO")
        box.label(text="It holds the choices all tools share.")
        c = box.column(align=True)
        c.scale_y = 1.3
        c.operator("studio.style_open", icon="FILE_FOLDER")
        c.operator("studio.style_new", icon="FILE_NEW")
        return False
    row = box.row(align=True)
    row.menu("ST_MT_style", text=st.game_name, icon="PRESET")
    row.operator("studio.style_save", text="Save", icon="FILE_TICK", depress=st.dirty)
    state = style.file_state(st)
    if state == "none":
        box.label(text="Not saved to a file yet", icon="ERROR")
    elif state == "missing":
        box.label(text="Style file not found", icon="ERROR")
        box.label(text="Load it again, or press Save.")
    elif state == "newer":
        box.label(text="The style file has changed", icon="INFO")
        box.operator("studio.style_reload", icon="FILE_REFRESH")
    elif st.dirty:
        box.label(text="Unsaved changes", icon="ERROR")
    return True


class ST_MT_style(bpy.types.Menu):
    bl_label = "Game Style"
    bl_description = "Load a different style, create a new one, or save this one under another name"

    def draw(self, context):
        L = self.layout
        L.operator("studio.style_open", icon="FILE_FOLDER")
        L.operator("studio.style_new", icon="FILE_NEW")
        L.operator("studio.style_save_as", icon="FILE_TICK")


def summary(st):
    """The game's main choices, as short lines."""
    v = "Side View" if st.view == "SIDE" else "Top-Down"
    return f"{v}, {style.tilt(st):.4g}\u00b0", f"{style.ppm(st):g} px per meter", style.look_label(st)


CLASSES = (ST_MT_style,)
