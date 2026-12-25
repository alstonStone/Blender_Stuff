"""The game style: one set of choices shared by every tool, saved in art_style.json."""
import hashlib
import json
import os
import re
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
                       StringProperty)
from . import hdri, palette_io, pixels

PATH_OPTIONS = {"PATH_SUPPORTS_BLEND_RELATIVE"}
TOOLS = {}          # tool name -> (function that finds its settings, [(json key, property name)])
SLOTS = []         # functions that raise "Colors per Character" when a part needs more
RENAMED = []       # functions told when a palette section gets a new name


def safe(name):
    return re.sub(r"[^\w .\-]+", "_", name).strip(" .") or "untitled"


# ---------------------------------------------------------------- where things are
def godot_root(folder):
    """The folder with project.godot in it, at or above this one."""
    p = os.path.abspath(folder)
    while not os.path.isfile(os.path.join(p, "project.godot")):
        up = os.path.dirname(p)
        if up == p:
            return None
        p = up
    return p


def full_path(v, st):
    """A folder setting as a full path. // means beside the Blender file, or beside the style as long as the Blender file isn't saved."""
    if v.startswith("//") and not bpy.data.filepath:
        return os.path.normpath(os.path.join(os.path.dirname(st.path), v[2:])) if st.path else ""
    return os.path.normpath(bpy.path.abspath(v)) if v else ""


def project(st):
    """The Godot project of this game, or None. Found by itself when the style file is inside it."""
    if st.project:
        p = full_path(st.project, st)
        return godot_root(p) or (p if os.path.isdir(p) else None) if p else None
    return godot_root(os.path.dirname(st.path)) if st.path else None


def save_folder(p, st):
    """Where a tool saves, as a full path. Without a choice it is a folder in the Godot project. Empty when nothing is known yet."""
    if p.folder:
        return full_path(p.folder, st)
    top = project(st) or os.path.dirname(bpy.data.filepath) or os.path.dirname(st.path)
    return os.path.join(top, p.home) if top else ""


def settle_folder(p, st):
    """Files from version 3.3 always name a folder. If it is the one the tool picked by itself, leave the choice to the tool again."""
    full = full_path(p.folder, st)
    if full and os.path.basename(full).lower() == p.home:
        top = godot_root(full)
        if not top or top == project(st) and os.path.dirname(full) == top:
            p.folder = ""


def get(context_or_scene):
    return getattr(context_or_scene, "scene", context_or_scene).studio_style


# ---------------------------------------------------------------- choices
VIEWS = [("TOP_DOWN", "Top-Down", "The camera looks down at the ground, from low (you see fronts) to straight overhead"),
         ("SIDE", "Side View", "The camera looks straight at the model from the side, like a platformer or fighting game")]
FLOORS = [("TRUE", "Natural", "Real proportions. Ground looks squashed from north to south, as a real camera sees it"),
          ("SQUARE", "Square", "A square floor tile stays square on screen, but everything is stretched taller")]
PPM = [(str(n), f"{n} pixels per meter", f"A 1 meter ball is {n} pixels wide. " + t) for n, t in (
    (16, "Small, chunky pixels"), (32, "Classic pixel art"), (64, "Detailed pixel art"), (128, "Very detailed, large pictures"))
    ] + [("CUSTOM", "Custom", "Type your own number of pixels per meter")]
LOOK_TYPES = [("PIXEL", "Pixel Art", "Every pixel is one solid color, with clean shapes and optional outlines"),
              ("SMOOTH", "Smooth", "Ordinary Blender rendering with soft shading and soft edges")]
BANDS = [("-1", "Blended", "The most gradual. Mixes in-between colors from your ramp, so the picture has more colors than your palette"),
         ("0", "Smooth Shading", "Uses every color of the ramp and nothing else. More colors in the ramp = more gradual. Without a ramp, light fades smoothly"),
         ("1", "1 Shade (Flat)", "No light or shadow, one color for each part"),
         ("2", "2 Shades", "Light and shadow only"), ("3", "3 Shades", "Shadow, middle and light"),
         ("4", "4 Shades", "Deep shadow, shadow, light and highlight"), ("5", "5 Shades", "The softest banded shading")]
RECOLORS = [("ORIGINAL", "Original", "Keep the model's own colors"),
            ("CLOSEST", "Closest", "Each pixel becomes the nearest color in your palette"),
            ("RAMP", "Ramp", "Each material uses one section of your palette, and the light picks the shade. "
                             "Materials you haven't set use the section closest to their color"),
            ("ONE_RAMP", "One Ramp for Everything", "The whole picture uses a single section, like an old handheld game")]
OUTLINES = [("NONE", "None", "No lines"), ("DARK", "Dark", "Lines in one dark color"),
            ("TINTED", "Tinted", "Lines use a darker shade of the part they surround")]
LIGHTS = [("SUN", "Sun", "A sun and soft light from everywhere. You set every part yourself"),
          ("HDRI", "HDRI", "A panorama picture of a real place lights the model")]
RENDERERS = [("CYCLES", "Cycles", "Accurate light and shadow. Tested the most"),
             ("EEVEE", "EEVEE", "Uses your graphics card. Can be faster, with less accurate shadows")]
SIZES = [(str(n), f"{n} x {n}", t) for n, t in ((2048, "Safe for very old phones"), (4096, "Safe for phones and computers"),
         (8192, "Computers only"), (16384, "Recent computers only. The largest Godot can use"))]
LIMITS = [(str(n), f"{n} colors", f"Warn when the palette reaches {n} colors") for n in (16, 32, 64, 128, 256)]

LIGHT_PRESETS = {
    "Daylight": dict(sun_strength=2.2, sun_color=(1, 1, 1), sun_softness=0, ambient=.4, ambient_color=(1, 1, 1), fill=0, rim=0),
    "Overcast": dict(sun_strength=1.2, sun_color=(.95, .98, 1), sun_softness=30, ambient=.7, ambient_color=(.93, .96, 1), fill=.2, rim=0),
    "Sunset": dict(sun_strength=2.3, sun_color=(1, .78, .55), sun_softness=0, ambient=.36, ambient_color=(.8, .75, 1), fill=0, rim=.6),
    "Night": dict(sun_strength=1.1, sun_color=(.65, .78, 1), sun_softness=0, ambient=.3, ambient_color=(.6, .7, 1), fill=0, rim=.4)}
LOOK_KEYS = ("look_type", "bands", "recolor", "one_ramp", "outline", "outer", "lines", "thickness", "auto_dark", "dark_color",
             "cleanup", "dither", "dither_amount", "balance")
_BASE = dict(look_type="PIXEL", bands="4", recolor="RAMP", one_ramp="", outline="TINTED", outer=True, lines=True, thickness=1,
             auto_dark=True, dark_color=(.07, .06, .1), cleanup=True, dither=False, dither_amount=1.0, balance=0.0)
LOOKS = {"Original Colors": {**_BASE, "bands": "0", "recolor": "ORIGINAL", "outline": "NONE", "outer": False, "lines": False},
         "Clean": {**_BASE, "outline": "DARK"}, "Tinted Outline": dict(_BASE),
         "Four-Color Retro": {**_BASE, "recolor": "ONE_RAMP", "outline": "DARK"},
         "Flat": {**_BASE, "bands": "1", "outline": "DARK"},
         "Smooth": {**_BASE, "look_type": "SMOOTH", "bands": "0", "recolor": "ORIGINAL", "outline": "NONE", "outer": False, "lines": False}}
RETRO = [(15, 42, 28), (47, 95, 58), (127, 166, 80), (211, 224, 138)]
SECTIONS = ("Reds", "Oranges", "Yellows", "Greens", "Blues", "Purples", "Pinks", "Browns", "Skin", "Grays")


# ---------------------------------------------------------------- change tracking
_quiet = 0


class quiet:
    """While loading, property changes don't count as unsaved edits."""
    def __enter__(self):
        global _quiet
        _quiet += 1

    def __exit__(self, *_):
        global _quiet
        _quiet -= 1


def changed(self, context):
    if _quiet:
        return
    sc = self.id_data
    if isinstance(sc, bpy.types.Scene) and hasattr(sc, "studio_style"):
        with quiet():
            sc.studio_style.dirty = True


# ---------------------------------------------------------------- palette data
def _srgb255(c):
    return tuple(int(round(min(max(v, 0), 1) * 255)) for v in c)


def _hex_get(self):
    return palette_io.to_hex(_srgb255(self.color))


def _hex_set(self, value):
    got = palette_io.hexes(value)
    if got:
        self.color = [v / 255 for v in got[0]]


class ST_PalColor(bpy.types.PropertyGroup):
    color: FloatVectorProperty(name="Color", subtype="COLOR_GAMMA", size=3, min=0, max=1, update=changed,
                               description="Click to change this color with a color wheel or a hex value")
    hex: StringProperty(name="Hex", get=_hex_get, set=_hex_set, description="This color as a hex value, such as c23b36")


def add_colors(section, colors):
    have = {_srgb255(c.color) for c in section.colors}
    n = 0
    for c in colors:
        if tuple(c) not in have:
            section.colors.add().color = [v / 255 for v in c]
            have.add(tuple(c))
            n += 1
    if section.sort:
        sort_section(section)
    return n


def sort_section(section):
    cols = sorted((_srgb255(c.color) for c in section.colors), key=lambda c: pixels.oklab(c)[0])
    for item, c in zip(section.colors, cols):
        item.color = [v / 255 for v in c]


def _on_add(self, context):
    if not self.add:
        return
    found = palette_io.hexes(self.add)
    self.add = ""
    if found:
        add_colors(self, found)
        changed(self, context)


def _on_sort(self, context):
    if self.sort:
        sort_section(self)
    changed(self, context)


def _on_section_name(self, context):
    st = self.id_data.studio_style
    twins = [s for s in st.sections if s.name == self.name]
    if len(twins) > 1:                                               # names must differ, materials point at them
        base, i = re.sub(r" \d+$", "", self.name) or "Section", 2
        while any(s.name == f"{base} {i}" for s in st.sections):
            i += 1
        self.name = f"{base} {i}"
        return                                                       # setting the name runs this again
    if self.prev and self.prev != self.name and not _quiet:          # materials and teams follow a renamed section
        for t in st.teams:
            for p in t.picks:
                if p.ramp == self.prev:
                    p.ramp = self.name
        if st.one_ramp == self.prev:
            st.one_ramp = self.name
        for fn in RENAMED:
            fn(self.id_data, self.prev, self.name)
    self.prev = self.name
    changed(self, context)


class ST_PalSection(bpy.types.PropertyGroup):
    name: StringProperty(name="Section Name", update=_on_section_name, description="The name of this group of colors. Materials and teams use it")
    prev: StringProperty()
    colors: CollectionProperty(type=ST_PalColor)
    sort: BoolProperty(name="Keep Dark to Light", default=True, update=_on_sort,
                       description="Sort this section from dark to light, so it works as a ramp. Turn off to arrange it by hand")
    open: BoolProperty(name="Edit Colors", default=False, description="Show every color with its hex value, and buttons to move or remove it")
    add: StringProperty(name="Add Hex", update=_on_add,
                        description="Type a hex value and press Enter to add a color. You can paste a whole list at once")


def ramp(section):
    cols = [_srgb255(c.color) for c in section.colors]
    return sorted(cols, key=lambda c: pixels.oklab(c)[0]) if section.sort else cols


def sections_dict(st):
    return {s.name: ramp(s) for s in st.sections if len(s.colors)}


def all_colors(st, only=None):
    out = []
    for n, cols in sections_dict(st).items():
        if only is None or n in only:
            out += [c for c in cols if c not in out]
    return out


# ---------------------------------------------------------------- teams
MAX_TEAM = 8


class ST_TeamPick(bpy.types.PropertyGroup):
    ramp: StringProperty(name="Palette Section", update=changed, description="The section of your palette this team uses for this team color")


_naming = False


def _on_team_name(self, context):
    if _naming:
        return
    st = self.id_data.studio_style
    if not self.name.strip() or sum(t.name.lower() == self.name.lower() for t in st.teams) > 1:
        self.name = free_team_name(st, self.name)                    # two teams with one name would overwrite each other's files
        return
    changed(self, context)


def free_team_name(st, name=""):
    """A name no team uses yet: Team 1, Team 2, or Red 2 when Red is taken."""
    base = re.sub(r" \d+$", "", name.strip()) or "Team"
    taken, i = {t.name.lower() for t in st.teams}, 1 if base == "Team" else 2
    while f"{base} {i}".lower() in taken:
        i += 1
    return f"{base} {i}"


def fix_team_names(st):
    """Version 3.1 could give two teams the same name."""
    names = [t.name.lower() for t in st.teams]
    if len(set(names)) == len(names) and all(names):
        return
    if all(re.fullmatch(r"team \d+|", n) for n in names):            # never renamed by hand: simply count again
        new = [f"Team {i + 1}" for i in range(len(names))]
    else:
        new = []
        for n in (t.name for t in st.teams):
            i, name = 2, n or "Team"
            while name.lower() in (x.lower() for x in new):
                name, i = f"{n or 'Team'} {i}", i + 1
            new.append(name)
    set_team_names(st, new)


def set_team_names(st, names):
    """Without the check for doubles, which would stumble over names that are about to change."""
    global _naming
    _naming = True
    try:
        for t, n in zip(st.teams, names):
            t.name = n
    finally:
        _naming = False


class ST_Team(bpy.types.PropertyGroup):
    name: StringProperty(name="Team Name", update=_on_team_name, description="Used in file names, such as Red or Blue")
    use: BoolProperty(name="Save This Team", default=True, update=changed, description="Save finished sheets in this team's colors with every render")
    picks: CollectionProperty(type=ST_TeamPick)


def fit_teams(st):
    if not len(st.teams):
        st.teams.add().name = "Team 1"
    fix_team_names(st)
    for t in st.teams:
        while len(t.picks) < MAX_TEAM:
            t.picks.add()


def _on_slots(self, context):
    if not _quiet:
        for fn in SLOTS:
            fn(self.id_data)
    changed(self, context)


class ST_Look(bpy.types.PropertyGroup):
    data: StringProperty()


def P(kind, name, tip, **k):
    k.setdefault("update", changed)
    return kind(name=name, description=tip, **k)


class ST_Style(bpy.types.PropertyGroup):
    ready: BoolProperty()
    dirty: BoolProperty()
    made: StringProperty()
    path: StringProperty()
    stamp: StringProperty()
    palette_file: StringProperty()
    project: P(StringProperty, "Godot Project", "The folder of your Godot project. Found by itself when your style file is inside it. "
               "Finished files go into it, sorted into folders such as sprites and maps", subtype="DIR_PATH", options=set(PATH_OPTIONS))
    game_name: P(StringProperty, "Game Name", "The name of your game. Also used for the name of the palette file", default="My Game")

    view: P(EnumProperty, "View", "How the game's camera looks at the world", items=VIEWS, default="TOP_DOWN")
    tilt_top: P(FloatProperty, "Angle", "15 = low, you see mostly fronts. 90 = straight down, you see only tops", default=60, min=15, max=90, precision=1)
    tilt_side: P(FloatProperty, "Tilt", "0 = level, the floor is just a line, like Mario. Higher shows the top of the floor, like a fighting game",
                 default=0, min=0, max=30, precision=1)
    floor_shape: P(EnumProperty, "Floor Shape", "How the ground looks on screen", items=FLOORS, default="TRUE")
    ppm_choice: P(EnumProperty, "Pixels", "How many pixels 1 meter takes up. Use one value for the whole game", items=PPM, default="32")
    ppm_custom: P(IntProperty, "Pixels per Meter", "Your own number of pixels for 1 meter", default=48, min=1, max=1024)

    light_from: P(EnumProperty, "Light From", "Where the light comes from", items=LIGHTS, default="SUN")
    hdri_file: P(StringProperty, "HDRI", "The panorama picture that lights the model", subtype="FILE_PATH", options=set(PATH_OPTIONS))
    hdri_turn: P(FloatProperty, "Turn", "Turns the light around the model, so its brightest spot comes from another side", default=0, min=-180, max=180, precision=0, step=500)
    hdri_bright: P(FloatProperty, "Brightness", "Higher = brighter. Every HDRI starts about as bright as the default sun", default=1, min=.25, max=4, precision=2, step=5)
    sun_strength: P(FloatProperty, "Sun Strength", "Higher = brighter lit sides and stronger contrast with the shadows", default=2.2, min=0, max=20)
    sun_color: P(FloatVectorProperty, "Sun Color", "The color of the sunlight. A Ramp ignores it, because its colors come from your palette",
                 subtype="COLOR", size=3, min=0, max=1, default=(1, 1, 1))
    sun_softness: P(FloatProperty, "Softness", "0 = shadows with hard edges. Higher = softer edges, and slower renders", default=0, min=0, max=90)
    elev_top: P(FloatProperty, "Sun Height", "Low = long shadows and lit sides. High = short shadows and lit tops", default=40, min=5, max=90)
    dir_top: P(FloatProperty, "Sun Direction", "Where the light comes from on screen. Negative = from the left, positive = from the right", default=-35, min=-180, max=180)
    elev_side: P(FloatProperty, "Sun Height", "Low = lit fronts. High = lit tops", default=40, min=5, max=90)
    dir_side: P(FloatProperty, "Sun Direction", "Where the light comes from on screen. Negative = from the left, positive = from the right", default=-12, min=-180, max=180)
    ambient: P(FloatProperty, "Ambient Light", "Soft light from everywhere. Higher = brighter shadows", default=.4, min=0, max=5)
    ambient_color: P(FloatVectorProperty, "Ambient Color", "The color of the light inside the shadows. A Ramp ignores it", subtype="COLOR", size=3, min=0, max=1, default=(1, 1, 1))
    fill: P(FloatProperty, "Fill Light", "Brightens the side facing away from the sun", default=0, min=0, max=10)
    rim: P(FloatProperty, "Rim Light", "Brightens the edges from behind, so the model stands out", default=0, min=0, max=10)

    look_name: StringProperty(default="Tinted Outline")
    custom_looks: CollectionProperty(type=ST_Look)
    look_type: P(EnumProperty, "Look", "The kind of picture to make", items=LOOK_TYPES, default="PIXEL")
    bands: P(EnumProperty, "Shades", "How many steps the light has, from shadow to highlight", items=BANDS, default="4")
    recolor: P(EnumProperty, "Colors", "Where the colors of the picture come from", items=RECOLORS, default="RAMP")
    one_ramp: P(StringProperty, "Section to Use", "The palette section used for the whole picture. Empty = a classic set of four greens")
    outline: P(EnumProperty, "Outline", "The kind of lines drawn around shapes", items=OUTLINES, default="TINTED")
    outer: P(BoolProperty, "Outside", "Draw the line around the whole model", default=True)
    lines: P(BoolProperty, "Between Parts", "Draw lines where one part passes in front of another, such as an arm over the body", default=True)
    thickness: P(IntProperty, "Thickness", "Width of the line around the outside, in pixels", default=1, min=1, max=8)
    auto_dark: P(BoolProperty, "Darkest in Palette", "The dark outline takes the darkest color in your palette", default=True)
    dark_color: P(FloatVectorProperty, "Outline Color", "The color of the dark outline", subtype="COLOR_GAMMA", size=3, min=0, max=1, default=(.07, .06, .1))
    cleanup: P(BoolProperty, "Clean Up", "Remove lone pixels, and pixels that blink for a single frame", default=True)
    dither: P(BoolProperty, "Dithering", "Fades between shades with a dot pattern, so few colors look like more", default=False)
    dither_amount: P(FloatProperty, "Dither Strength", "Low = dots only where two shades meet. High = dots fade across the whole surface",
                     default=1, min=.05, max=1, subtype="FACTOR")
    balance: P(FloatProperty, "Brightness", "Higher = more of the model uses its light shades. Lower = more uses its dark shades", default=0, min=-1, max=1)

    sections: CollectionProperty(type=ST_PalSection)
    color_limit: P(EnumProperty, "Color Limit", "Warn when the palette reaches this many colors. You can still add more", items=LIMITS, default="32")
    team_slots: P(IntProperty, "Colors per Character", "How many parts of one character change with the team. 1 = only a main color. "
                  "2 = also a second color, such as trim. This isn't the number of teams", default=2, min=1, max=MAX_TEAM, update=_on_slots)
    teams: CollectionProperty(type=ST_Team)

    scripts: P(BoolProperty, "Helper Scripts", "Godot scenes come with a small script when it helps: it turns characters the way they walk, adds a Team choice, and opens roofs. "
               "Off = no code at all, so you write your own. Counts for your whole game", default=True)
    renderer: P(EnumProperty, "Renderer", "The Blender renderer every tool uses", items=RENDERERS, default="EEVEE")
    samples: P(IntProperty, "Quality", "Used by the Smooth look and by soft shadows. Higher = less grain, but slower", default=64, min=1, max=4096)
    max_size: P(EnumProperty, "Largest Picture", "Bigger sheets are split into several pictures", items=SIZES, default="4096")


def ppm(st):
    return float(st.ppm_custom if st.ppm_choice == "CUSTOM" else st.ppm_choice)


def tilt(st):
    return st.tilt_side if st.view == "SIDE" else st.tilt_top


def square(st):
    return st.view == "TOP_DOWN" and st.floor_shape == "SQUARE"


def sun(st):
    return (st.elev_side, st.dir_side) if st.view == "SIDE" else (st.elev_top, st.dir_top)


def dark(st):
    cols = all_colors(st)
    if st.auto_dark and cols:
        return min(cols, key=lambda c: pixels.oklab(c)[0])
    return _srgb255(st.dark_color)


# ---------------------------------------------------------------- looks
def look_values(st, name=None):
    """The settings of a look, by name, or the current ones."""
    if name:
        if name in LOOKS:
            return dict(LOOKS[name])
        item = st.custom_looks.get(name)
        if item:
            return {**_BASE, **json.loads(item.data)}
    return {k: (tuple(round(float(v), 6) for v in getattr(st, k)) if k == "dark_color" else getattr(st, k)) for k in LOOK_KEYS}


def apply_look(st, name):
    for k, v in look_values(st, name).items():
        try:
            setattr(st, k, v)
        except (TypeError, ValueError):
            pass
    st.look_name = name


def same_look(a, b):
    return all((all(abs(x - y) < 1e-3 for x, y in zip(a[k], b[k])) if k == "dark_color" else
                (abs(a[k] - b[k]) < 1e-4 if isinstance(a[k], float) else a[k] == b[k])) for k in LOOK_KEYS)


def look_label(st):
    known = st.look_name in LOOKS or st.look_name in st.custom_looks
    if not known:
        return st.look_name or "Custom"
    return st.look_name + ("" if same_look(look_values(st), look_values(st, st.look_name)) else " (changed)")


# ---------------------------------------------------------------- file
FIELDS = [("game_name", "game_name"), ("view", "view"), ("top_down.camera_tilt_degrees", "tilt_top"), ("top_down.floor_shape", "floor_shape"),
          ("top_down.sun_elevation_degrees", "elev_top"), ("top_down.sun_direction_degrees", "dir_top"),
          ("side_view.camera_tilt_degrees", "tilt_side"), ("side_view.sun_elevation_degrees", "elev_side"),
          ("side_view.sun_direction_degrees", "dir_side"), ("light.sun_strength", "sun_strength"), ("light.sun_color", "sun_color"),
          ("light.shadow_softness_degrees", "sun_softness"), ("light.ambient_strength", "ambient"), ("light.ambient_color", "ambient_color"),
          ("light.fill_strength", "fill"), ("light.rim_strength", "rim"),
          ("light.source", "light_from"), ("light.hdri_turn_degrees", "hdri_turn"), ("light.hdri_brightness", "hdri_bright"), ("color_limit", "color_limit"),
          ("team_colors.per_character", "team_slots"), ("godot_helper_scripts", "scripts"), ("renderer", "renderer"), ("render_quality", "samples"),
          ("max_picture_size", "max_size"), ("look.name", "look_name")] + [("look." + k, k) for k in LOOK_KEYS]
OLD = {"camera_tilt_degrees": "tilt_top", "floor_shape": "floor_shape", "sun_strength": "sun_strength",
       "sun_elevation_degrees": "elev_top", "sun_direction_degrees": "dir_top", "ambient_strength": "ambient"}


def plain(v):
    if isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, float):
        return round(v, 5)
    return [round(float(x), 5) for x in v]


def put(d, key, v):
    *head, last = key.split(".")
    for k in head:
        d = d.setdefault(k, {})
    d[last] = v


def pick(d, key):
    for k in key.split("."):
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def assign(target, attr, v):
    """Set one property from JSON. Wrong or outdated values are skipped, not fatal."""
    prop = target.bl_rna.properties.get(attr)
    if v is None or prop is None:
        return
    try:
        if prop.type == "ENUM":
            v = str(v)
        elif prop.type == "INT":
            v = int(v)
        elif prop.type == "FLOAT" and not getattr(prop, "is_array", False):
            v = float(v)
        setattr(target, attr, v)
    except (TypeError, ValueError):
        print(f"Studio Tools: skipped '{attr}' in the style file, because {v!r} is not a valid value")


def to_dict(scene, tools=True):
    st = scene.studio_style
    d = {"format": "art_style", "version": 2, "pixels_per_meter": ppm(st)}
    if d["pixels_per_meter"].is_integer():
        d["pixels_per_meter"] = int(d["pixels_per_meter"])
    for key, attr in FIELDS:
        put(d, key, plain(getattr(st, attr)))
    d["max_picture_size"], d["color_limit"] = int(st.max_size), int(st.color_limit)
    d["light"]["hdri_file"] = store_path(full_path(st.hdri_file, st), st)
    # the names the first versions of the tools used, for the view in use
    d.update(camera_tilt_degrees=plain(tilt(st)), floor_shape=st.floor_shape, sun_strength=plain(st.sun_strength),
             sun_elevation_degrees=plain(sun(st)[0]), sun_direction_degrees=plain(sun(st)[1]), ambient_strength=plain(st.ambient))
    d["saved_looks"] = {l.name: json.loads(l.data) for l in st.custom_looks}
    d["palette"] = [palette_io.to_hex(c) for c in all_colors(st)]
    d["palette_sections"] = [{"name": s.name, "dark_to_light": s.sort, "colors": [palette_io.to_hex(c) for c in ramp(s)]} for s in st.sections]
    d["palette_file"] = st.palette_file
    d["team_colors"]["teams"] = [{"name": t.name, "sections": [p.ramp for p in t.picks[:st.team_slots]], "save": t.use} for t in st.teams]
    if not tools:
        return d
    d["godot_project"] = store_path(full_path(st.project, st), st)
    d["tools"] = {}
    for tool, (find, fields) in TOOLS.items():
        p = find(scene)
        d["tools"][tool] = {}
        for key, attr in fields:
            v = getattr(p, attr)
            if attr == "folder":                                       # version 3.3 needs a folder here
                v, d["tools"][tool]["folder_automatic"] = store_path(save_folder(p, st), st), not v
            put(d["tools"][tool], key, plain(v))
    return d


def store_path(full, st):
    """Files and folders are saved relative to the style file, so the project can move between computers."""
    if os.name != "nt" and re.match(r"[A-Za-z]:[\\/]", full):
        return full                                                    # chosen on a Windows computer, so leave it for that one
    if full and st.path:
        try:
            return os.path.relpath(full, os.path.dirname(st.path)).replace("\\", "/")
        except ValueError:
            pass
    return full.replace("\\", "/")


def set_sections(st, sections):
    st.sections.clear()
    for n, cols in sections:
        s = st.sections.add()
        s.name = n
        s.sort = False
        for c in cols:
            s.colors.add().color = [v / 255 for v in c]
        ls = [pixels.oklab(c)[0] for c in cols]
        s.sort = all(a <= b + 1e-6 for a, b in zip(ls, ls[1:]))


def ensure(scene):
    st = scene.studio_style
    with quiet():
        have = {s.name for s in st.sections}
        if not have:
            for n in SECTIONS:
                st.sections.add().name = n
        fit_teams(st)
        if st.ready and not st.made and not st.is_property_set("renderer"):
            st.renderer = "CYCLES"                                     # what this style used before version 3.3 changed the default
        if st.ready and [int(v) for v in re.findall(r"\d+", st.made)[:2]] < [3, 4]:
            for find, _ in TOOLS.values():
                settle_folder(find(scene), st)
        st.ready, st.made = True, "3.4"
        for fn in SLOTS:
            fn(scene)


def from_dict(scene, d, folder=""):
    st = scene.studio_style
    with quiet():
        old, st.made = int(d.get("version", 1)) < 2, "3.4"
        st.project = beside(d.get("godot_project") or "", folder)
        st.hdri_file = beside(pick(d, "light.hdri_file") or "", folder, "")
        for key, attr in FIELDS:                                       # choices that older files don't have yet
            if attr in ("light_from", "hdri_turn", "hdri_bright", "scripts") and pick(d, key) is None:
                st.property_unset(attr)
        if "renderer" not in d:
            st.renderer = "CYCLES"                                     # files from before the choice existed
        if old:
            for key, attr in OLD.items():
                assign(st, attr, d.get(key))
        for key, attr in FIELDS:
            assign(st, attr, pick(d, key))
        n = d.get("pixels_per_meter")
        if n:
            whole = str(int(n)) if float(n).is_integer() else ""
            if whole in {i[0] for i in PPM}:
                st.ppm_choice = whole
            else:
                st.ppm_choice, st.ppm_custom = "CUSTOM", max(1, int(round(float(n))))
        if "saved_looks" in d:
            st.custom_looks.clear()
            for n, v in d["saved_looks"].items():
                l = st.custom_looks.add()
                l.name, l.data = n, json.dumps(v)
        st.palette_file = d.get("palette_file", "") or ""
        file = os.path.join(folder, st.palette_file) if st.palette_file else ""
        secs = d.get("palette_sections")
        if file and os.path.isfile(file):                               # the .gpl is the master copy
            try:
                _, got, _ = palette_io.read(file)
                empty = [(s["name"], []) for s in secs or [] if s["name"] not in {g[0] for g in got}]
                order = {s["name"]: i for i, s in enumerate(secs or [])}
                set_sections(st, sorted(got + empty, key=lambda s: order.get(s[0], 999)))
            except (ValueError, OSError) as e:
                print("Studio Tools: could not read the palette file:", e)
                secs and set_sections(st, [(s["name"], palette_io.hexes(" ".join(s["colors"]))) for s in secs])
        elif secs is not None:
            set_sections(st, [(s["name"], palette_io.hexes(" ".join(s["colors"]))) for s in secs])
        elif d.get("palette"):
            set_sections(st, sort_into_sections(palette_io.hexes(" ".join(d["palette"]))))
        for s in secs or []:
            if s["name"] in st.sections:
                st.sections[s["name"]].sort = bool(s.get("dark_to_light", True))
        teams = pick(d, "team_colors.teams")
        if teams:
            st.teams.clear()
            for t in teams:
                item = st.teams.add()
                item.use = bool(t.get("save", True))
                while len(item.picks) < MAX_TEAM:
                    item.picks.add()
                for p, r in zip(item.picks, t["sections"]):
                    p.ramp = r
            set_team_names(st, [str(t["name"]) for t in teams])         # doubles are fixed by ensure, once all are here
        for tool, (find, fields) in TOOLS.items():
            p = find(scene)
            for key, attr in fields:
                v = pick(d, f"tools.{tool}.{key}")
                if attr != "folder":
                    assign(p, attr, v)
                elif v is not None:
                    auto = pick(d, f"tools.{tool}.folder_automatic")
                    p.folder = "" if auto else beside(v, folder)
                    if auto is None:                                   # from before version 3.4
                        settle_folder(p, st)
        ensure(scene)
        st.dirty = False


def beside(v, folder, end=os.sep):
    """A path from the style file as a full path."""
    if not v or not folder or os.path.isabs(v) or re.match(r"[A-Za-z]:", v):
        return v
    return os.path.normpath(os.path.join(folder, v)) + end


def sort_into_sections(colors):
    out = {n: [] for n in SECTIONS}
    for c in colors:
        out[pixels.section_for(c)].append(c)
    return [(n, sorted(c, key=lambda v: pixels.oklab(v)[0])) for n, c in out.items()]


def merge(a, b):
    """Keep anything in the file that this version doesn't know about."""
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict) and k not in ("saved_looks",):
            merge(a[k], v)
        else:
            a[k] = v
    return a


def save(scene, path):
    st = scene.studio_style
    path = os.path.abspath(bpy.path.abspath(path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with quiet():
        if st.light_from == "HDRI":
            st.hdri_file = hdri.adopt(full_path(st.hdri_file, st), path)[0]
        st.path = path
        colors = [(s.name, ramp(s)) for s in st.sections if len(s.colors)]
        if colors:
            st.palette_file = st.palette_file or safe(st.game_name).replace(" ", "_") + "_palette.gpl"
            palette_io.write(os.path.join(os.path.dirname(path), st.palette_file), st.game_name, colors)
    d = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
        except (ValueError, OSError):
            d = {}
    merge(d, to_dict(scene))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=2)
    os.replace(tmp, path)
    with quiet():
        st.dirty, st.stamp = False, fingerprint(path)


def load(scene, path):
    path = os.path.abspath(bpy.path.abspath(path))
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    if not isinstance(d, dict) or not ("pixels_per_meter" in d or d.get("format") == "art_style"):
        raise ValueError("That file is not an art style file")
    with quiet():
        scene.studio_style.path = path
        if "game_name" not in d:
            d["game_name"] = os.path.basename(os.path.dirname(path)) or "My Game"
    from_dict(scene, d, os.path.dirname(path))
    with quiet():
        scene.studio_style.stamp = fingerprint(path)


# ---------------------------------------------------------------- was the file changed somewhere else?
_seen = {}


def fingerprint(path):
    """A short code for what the file holds now. Empty when there is no file."""
    try:
        when = os.path.getmtime(path)
        if _seen.get(path, (None,))[0] != when:
            with open(path, "rb") as fh:
                _seen[path] = when, hashlib.sha1(fh.read()).hexdigest()
        return _seen[path][1]
    except OSError:
        return ""


def file_state(st):
    """'none' = never saved, 'missing' = the file is gone, 'newer' = changed outside this Blender file, 'same' = up to date."""
    if not st.path:
        return "none"
    now = fingerprint(st.path)
    return "missing" if not now else "same" if now == st.stamp or not st.stamp else "newer"


def forget_history():
    """Earlier versions kept a list of every style you opened. Delete it."""
    try:
        os.remove(os.path.join(bpy.utils.extension_path_user(__package__, create=False), "studio_games.json"))
    except (ValueError, AttributeError, OSError):
        pass


CLASSES = (ST_PalColor, ST_PalSection, ST_TeamPick, ST_Team, ST_Look, ST_Style)
