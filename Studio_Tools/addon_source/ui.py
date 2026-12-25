"""Pieces shared by every tab: the game box, small pictures, and settings that hide until you need them."""
import bpy
import numpy as np
from bpy.props import BoolProperty
from bpy.utils import previews
from . import pixels, style

_icons = None


SHAPES = {"room": (110, 240, 120)}                                # everything else is orange


def draw(a, shapes, k):
    """Collision shapes on an enlarged copy of a picture. shapes: [(points in pixels of the picture, kind)]"""
    a, (h, w) = a.copy(), a.shape[:2]
    thick = max(2, round(max(h, w) / 160))
    for points, kind in shapes:
        p = np.asarray(points, float) * k
        for s, e in zip(p, np.roll(p, -1, 0)):
            line = s + (e - s) * np.linspace(0, 1, int(np.abs(e - s).max()) + 2)[:, None]
            for dy in range(thick):
                for dx in range(thick):
                    x, y = (np.floor(line).astype(int) + (dx - thick // 2, dy - thick // 2)).T
                    m = (x >= 0) & (y >= 0) & (x < w) & (y < h)
                    a[y[m], x[m]] = (*SHAPES.get(kind, (255, 150, 40)), 255)
    return a


def icon(key, make, size=64, shapes=()):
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
        if shapes:
            a = draw(a, shapes, k)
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
    """The game's main choices, on one line."""
    return f"{'Side View' if st.view == 'SIDE' else 'Top-Down'} {style.tilt(st):.4g}\u00b0, {style.ppm(st):g} px per meter"


# ---------------------------------------------------------------- settings that hide until you need them
TIP = "Show the settings that most captures don't need"


class ST_More(bpy.types.PropertyGroup):
    """Which More Settings are open. Forgotten when Blender closes, and never part of the style."""
    capture: BoolProperty(name="More Settings", description=TIP)
    model: BoolProperty(name="More Settings", description=TIP)
    colors: BoolProperty(name="More Settings", description=TIP)
    files: BoolProperty(name="More Settings", description=TIP)
    look: BoolProperty(name="More Settings", description=TIP)
    light: BoolProperty(name="More Settings", description=TIP)
    result: BoolProperty(name="Details", description="Show everything the last Check, Preview or Render reported")


def changed(o, names, usual=None):
    """How many of these settings differ from their usual value."""
    n = 0
    for k in names:
        q, v = o.bl_rna.properties[k], getattr(o, k)
        d = usual[k] if usual else list(q.default_array) if getattr(q, "is_array", False) else q.default
        if isinstance(v, float):
            n += abs(v - d) > 1e-4
        elif isinstance(v, (str, bool, int)):
            n += v != d
        else:
            n += any(abs(a - b) > 1e-4 for a, b in zip(v, d))
    return n


def more(layout, context, key, count=0, text="More Settings"):
    """A small arrow that opens more settings. While it is closed, it says how many of them you changed."""
    group = context.window_manager.studio_more
    on = getattr(group, key)
    r = layout.row()
    r.alignment, r.use_property_split = "LEFT", False
    r.prop(group, key, text=text + (f" ({count} changed)" if count and not on else ""), icon="DOWNARROW_HLT" if on else "RIGHTARROW", emboss=False)
    return on


def wrapped(layout, context, text):
    """A line of text that continues below when the panel is narrow. A line that starts with ! is a warning."""
    width = max(18, int(context.region.width / (7 * context.preferences.system.ui_scale)) - 11)
    bad, now, first = text.startswith("!"), "", True
    for word in text.lstrip("! ").split(" ") + [None]:
        if word is None or now and len(now) + len(word) > width:
            layout.label(text=now, icon=("ERROR" if bad else "DOT") if first else "BLANK1")
            now, first = "", False
        now = f"{now} {word or ''}".strip()


CLASSES = (ST_MT_style, ST_More)
