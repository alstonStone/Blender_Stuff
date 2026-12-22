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
    """The box at the top of every tab. Returns False while no game style is open."""
    st = context.scene.studio_style
    box = layout.box()
    if not st.ready:
        box.label(text="Start with a game style", icon="INFO")
        box.label(text="It holds the choices all tools share.")
        box.operator("studio.style_new", icon="FILE_NEW")
        box.operator("studio.style_open", icon="FILE_FOLDER")
        if style.games():
            box.menu("ST_MT_games", text="Recent Games", icon="PRESET")
        return False
    row = box.row(align=True)
    row.menu("ST_MT_games", text=st.game_name, icon="PRESET")
    row.operator("studio.style_save", text="Save", icon="FILE_TICK", depress=st.dirty)
    if not st.path:
        box.label(text="Not saved to a file yet", icon="ERROR")
    elif st.dirty:
        box.label(text="You have unsaved style changes", icon="ERROR")
    return True


class ST_MT_games(bpy.types.Menu):
    bl_label = "Games"
    bl_description = "Switch to another game's style. Every setting in every tab changes with it"

    def draw(self, context):
        L = self.layout
        for g in style.games()[:20]:
            L.operator("studio.style_pick", text=g["name"], icon="SCENE_DATA").path = g["path"]
        if style.games():
            L.separator()
        L.operator("studio.style_new", icon="FILE_NEW")
        L.operator("studio.style_open", icon="FILE_FOLDER")
        L.operator("studio.style_save_as", icon="FILE_TICK")


def summary(st):
    """The game's main choices, as short lines."""
    v = "Side View" if st.view == "SIDE" else "Top-Down"
    return f"{v}, {style.tilt(st):.4g}\u00b0", f"{style.ppm(st):g} px per meter", style.look_label(st)


CLASSES = (ST_MT_games,)
