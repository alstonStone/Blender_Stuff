"""Objects, maps and icons: the other kinds of capture. They use the same studio, colors and looks as characters."""
import hashlib
import json
import math
import os
import shutil
import tempfile
import time
from types import SimpleNamespace
import bpy
import numpy as np
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from . import capture, output, palette_io, shapes, sprite, style
from .sprite import JOBS, PIECE, Problem, Setup, clock
from .style import P

SPLIT = [("COLLECTION", "One per Collection", "Each collection becomes its own picture, named after the collection. Best when a model has several parts"),
         ("OBJECT", "One per Object", "Each object becomes its own picture, together with the objects parented to it"),
         ("ONE", "Everything as One", "The whole scene becomes one picture")]
VIEWS = [("1", "1 view", "Only the front. Enough for most trees, rocks and crates"), ("4", "4 views", "Front, right, back and left"),
         ("8", "8 views", "Adds the diagonals"), ("16", "16 views", "For objects that need to face almost any way")]
COLLIDE = [("NONE", "None", "Characters walk through it"),
           ("BASE", "Base Only", "Blocks characters where the object touches the ground, so they can walk behind the top of it. A tree blocks only at its trunk. "
                                 "In a level Side View this uses the whole outline"),
           ("WHOLE", "Whole Outline", "Blocks characters everywhere the picture is. For walls and platforms in Side View")]
ICON_SIZES = [(str(n), f"{n} x {n}", t) for n, t in ((16, "Tiny"), (24, "Small"), (32, "Classic inventory icon"), (48, "Large inventory icon"),
              (64, "Detailed icon"), (96, "Shop or item picture"), (128, "Portrait"), (256, "Large artwork"))] + [("CUSTOM", "Custom", "Type your own size")]
FIT = [("FIT", "Fill the Icon", "Every model is made as large as fits, so a ring and a sword look equally big"),
       ("TRUE", "True Scale", "Uses your game's pixels per meter, so a sword is bigger than a ring")]
MAKE = [("GAME", "Game Map", "Pictures of the whole place, seen from one side, ready for Godot"),
        ("SPIN", "Spin Video", "The place turning around once, as a video for social media. The light turns along with it")]
LIST_BY = [("COLLECTION", "Collections", "List your collections"), ("OBJECT", "Objects", "List every object, for models that aren't sorted into collections")]
ROLES = [("FLOOR", "Floor", "Always captured. The Cut Line never touches it", 0), ("WALLS", "Walls", "Captured. The Cut Line can slice it, when it is on", 1),
         ("COLLISION", "Collision", "Never in the picture. Each box becomes a collision shape in Godot, instead of the automatic ones. Use a few simple boxes", 3),
         ("SKIP", "Skip", "Left out of the picture. For size references, and for things you capture separately as an Object", 2)]
LAYERS = [("MAIN", "Main", "Where the characters walk"), ("FAR", "Far", "Distant scenery, such as mountains. Scrolls the slowest"),
          ("MIDDLE", "Middle", "Between the far scenery and the main layer"), ("NEAR", "Near", "In front of the characters. Scrolls faster than the main layer")]
CHUNKS = [(str(n), f"{n} x {n}", t) for n, t in ((1024, "More files, and the least memory in the game"), (2048, "A good balance for Godot"),
          (4096, "Fewer files, but more memory in the game"))]
SPIN_WIDTHS = [("270", "270 pixels", "Very chunky pixels"), ("360", "360 pixels", "Chunky pixels"), ("540", "540 pixels", "Fine pixels"),
               ("1080", "1080 pixels", "The finest, and much slower to render")]


class ST_Item(bpy.types.PropertyGroup):
    kind: StringProperty()
    use: BoolProperty(name="Capture", default=True, description="Make a picture of this")


class ST_Place(bpy.types.PropertyGroup):
    kind: StringProperty()
    role: EnumProperty(name="Role", items=ROLES, default="WALLS", description="What the map does with this. Collections named Floor, Walls or Collision are set for you")
    layer: EnumProperty(name="Layer", items=LAYERS, default="MAIN", description="How fast this scrolls when the camera moves")


class ST_Object(bpy.types.PropertyGroup):
    split: P(EnumProperty, "Make", "How the scene is divided into pictures", items=SPLIT, default="COLLECTION", update=sprite._relist)
    count: P(EnumProperty, "Views", "From how many sides the object is captured", items=VIEWS, default="1")
    anchor: P(EnumProperty, "Anchor", "The point you place in Godot. It also decides what is in front when characters walk around the object",
              items=sprite.ANCHORS, default="FLOOR")
    border: P(IntProperty, "Border", "Empty pixels kept around the object on every side", default=0, min=0, max=64)
    collision: P(EnumProperty, "Collision", "The shape that blocks characters in Godot", items=COLLIDE, default="BASE")
    base_height: P(FloatProperty, "Base Height", "Only parts lower than this block characters, in meters", default=.5, min=.01, max=100, precision=2)
    save_scene: P(BoolProperty, "Godot Scene (.tscn)", "A scene with the picture, normal map, shadow and collision shape already set up. Drag it into your level", default=True)
    save_normal: P(BoolProperty, "Normal Maps", "Extra pictures that let torches and spells in Godot light the correct side", default=True)
    save_map: P(BoolProperty, "Team Color Maps", "Extra pictures that mark the team parts, so Godot can change team colors while the game runs", default=True)
    save_teams: P(BoolProperty, "Picture per Team", "Save finished pictures for every team you tick, from one render", default=False)
    save_shadow: P(BoolProperty, "Ground Shadow", "The object's shadow on the ground, as a separate picture that is drawn underneath", default=False)
    shadow_strength: P(FloatProperty, "Shadow Strength", "How dark the ground shadow is", default=.4, min=.05, max=1)
    look: P(StringProperty, "Look", "Empty = the game's look. Pick another look for objects only")
    folder: P(StringProperty, "Save To", "Folder for finished objects. Each object gets its own folder inside it", subtype="DIR_PATH", default="//objects/",
              options=set(style.PATH_OPTIONS))
    res_folder: P(StringProperty, "Godot Folder", "Where you will put the files in your Godot project. Only needed when saving outside a Godot project", default="res://objects")
    items: CollectionProperty(type=ST_Item)
    shown: IntProperty(default=0, min=0)


class ST_Icon(bpy.types.PropertyGroup):
    split: P(EnumProperty, "Make", "How the scene is divided into icons", items=SPLIT, default="COLLECTION", update=sprite._relist)
    size_choice: P(EnumProperty, "Icon Size", "Width and height of every icon, in pixels", items=ICON_SIZES, default="64")
    size_custom: P(IntProperty, "Pixels", "Your own icon size", default=80, min=8, max=2048)
    fit: P(EnumProperty, "Scale", "How big the model is inside the icon", items=FIT, default="FIT")
    turn: P(FloatProperty, "Turn", "Turns the view around the model. 0 = the front. Positive shows more of its right side", default=30, min=-180, max=180, precision=0, step=500)
    tilt: P(FloatProperty, "Look Down", "0 = straight from the side. 90 = from above", default=25, min=0, max=90, precision=0, step=500)
    border: P(IntProperty, "Border", "Empty pixels kept around the model on every side", default=2, min=0, max=64)
    save_normal: P(BoolProperty, "Normal Maps", "Only needed when lights in Godot should shine on the icons", default=False)
    save_teams: P(BoolProperty, "Icon per Team", "Save finished icons for every team you tick, from one render", default=False)
    look: P(StringProperty, "Look", "Empty = the game's look. Pick another look for icons only")
    folder: P(StringProperty, "Save To", "Folder for finished icons", subtype="DIR_PATH", default="//icons/", options=set(style.PATH_OPTIONS))
    items: CollectionProperty(type=ST_Item)
    shown: IntProperty(default=0, min=0)


class ST_Map(bpy.types.PropertyGroup):
    make: EnumProperty(name="Make", items=MAKE, default="GAME", description="What to render")
    turn: P(FloatProperty, "View From", "Turns the view around the map. 0 = from the front (numpad 1). The light turns with it", default=0, min=-360, max=360, precision=0, step=4500)
    chunk: P(EnumProperty, "Picture Size", "Maps larger than this are saved as several pictures, so Godot only draws the ones near the camera", items=CHUNKS, default="2048")
    save_scene: P(BoolProperty, "Godot Scene (.tscn)", "A scene with every picture already in its place. Drag it into your level", default=True)
    save_normal: P(BoolProperty, "Normal Maps", "Extra pictures that let torches and spells in Godot light the correct side of walls", default=True)
    collision: P(BoolProperty, "Wall Collision", "Adds simple collision shapes to the Godot scene, made from the bottom of your Walls. Small gaps and bumps are smoothed over so "
                 "characters don't snag, and doorways stay open. In Side View, Floor and Walls are both solid", default=False)
    speed_far: P(FloatProperty, "Far Speed", "How fast the Far layer scrolls. 0 = stands still, 1 = the same speed as the main layer", default=.25, min=0, max=1)
    speed_middle: P(FloatProperty, "Middle Speed", "How fast the Middle layer scrolls. 0 = stands still, 1 = the same speed as the main layer", default=.6, min=0, max=1)
    speed_near: P(FloatProperty, "Near Speed", "How fast the Near layer scrolls. Above 1 = faster than the main layer", default=1.3, min=1, max=4)
    spin_width: P(EnumProperty, "Detail", "Pixels across the picture. The video itself is always 1080 pixels wide", items=SPIN_WIDTHS, default="540")
    spin_seconds: P(FloatProperty, "Seconds", "How long one full turn takes", default=6, min=1, max=60, precision=1)
    spin_fps: P(IntProperty, "Pictures per Second", "Higher = smoother, and slower to render", default=15, min=4, max=60)
    spin_color: P(FloatVectorProperty, "Background", "The color behind the model. Videos can't be see-through", subtype="COLOR_GAMMA", size=3, min=0, max=1, default=(.13, .14, .18))
    spin_frames: P(BoolProperty, "Single Pictures", "Also save every picture of the turn, with a see-through background", default=False)
    look: P(StringProperty, "Look", "Empty = the game's look. Pick another look for maps only")
    folder: P(StringProperty, "Save To", "Folder for finished maps. Each map gets its own folder inside it", subtype="DIR_PATH", default="//maps/", options=set(style.PATH_OPTIONS))
    res_folder: P(StringProperty, "Godot Folder", "Where you will put the files in your Godot project. Only needed when saving outside a Godot project", default="res://maps")
    # about this model only
    list_by: EnumProperty(name="List By", items=LIST_BY, default="COLLECTION", description="What the list below shows", update=sprite._relist)
    places: CollectionProperty(type=ST_Place)
    cut: BoolProperty(name="Cut Line", default=False, description="Slice away the walls between the camera and the map, so they don't hide the floor. Only the picture changes, never your model")
    cut_distance: FloatProperty(name="Cut Distance", default=0, soft_min=-200, soft_max=200, precision=1, step=100,
                                description="Where the walls are cut, in meters from the middle of the map. Positive = closer to the camera, so more of the walls stays")
    keep_below: FloatProperty(name="Keep Below Height", default=.1, soft_min=-100, soft_max=100, precision=2, step=10,
                              description="Walls lower than this are never cut, in meters. For a map that is one single piece, set it just above the floor")


SAVED = {"object_studio": ("OBJECT", ("split", "count", "anchor", "border", "collision", "base_height", "save_scene", "save_normal", "save_map", "save_teams",
                                      "save_shadow", "shadow_strength", "look", "folder", "res_folder")),
         "icon_studio": ("ICON", ("split", "size_choice", "size_custom", "fit", "turn", "tilt", "border", "save_normal", "save_teams", "look", "folder")),
         "map_studio": ("MAP", ("turn", "chunk", "save_scene", "save_normal", "collision", "speed_far", "speed_middle", "speed_near", "spin_width", "spin_seconds", "spin_fps",
                                "spin_color", "spin_frames", "look", "folder", "res_folder"))}
for _tool, (_kind, _keys) in SAVED.items():
    style.TOOLS[_tool] = (sprite.GROUPS[_kind], [(k, k) for k in _keys])


# ---------------------------------------------------------------- what is in the scene
def solid(objs):
    return any(o.type in capture.GEO or o.instance_type == "COLLECTION" for o in objs)


def rows(context, by, objs):
    """[(kind, name, objects)]: one row for each picture to make."""
    p = context.scene.studio_sprite
    if by == "ONE":
        return [("ONE", sprite.default_name(context), objs)] if solid(objs) else []
    have, out = set(objs), []
    src = p.source or context.scene.collection
    if by == "COLLECTION":
        for c in src.children:
            got = [o for o in c.all_objects if o in have]
            if solid(got):
                out.append(("COLLECTION", c.name, got))
        pool = [o for o in src.objects if o in have]
    else:
        pool = objs
    inside = set(pool)
    for o in pool:
        if o.parent is None or o.parent not in inside:
            got = [o] + [c for c in o.children_recursive if c in have]
            if solid(got):
                out.append(("OBJECT", o.name, got))
    if len(out) == 1 and p.source:                                    # an imported file: its own name says more than "Collection"
        out = [(out[0][0], sprite.default_name(context), out[0][2])]
    return out


def place_rows(context, objs, m):
    """[(kind, name, objects)] for a map or building: every collection that directly holds something, or every object."""
    if m.list_by == "OBJECT":
        return [("OBJECT", o.name, [o]) for o in objs if solid([o])]
    have, out = set(objs), []

    def walk(c, top=False):
        got = [o for o in c.objects if o in have]
        if solid(got):
            out.append(("COLLECTION", "Loose Objects" if top and c == context.scene.collection else c.name, got))
        for k in c.children:
            if (k.name,) not in [(r[1],) for r in out]:
                walk(k)
    walk(context.scene.studio_sprite.source or context.scene.collection, True)
    return out


def first_role(name):
    low = name.lower()
    return next((r for w, r in (("floor", "FLOOR"), ("ground", "FLOOR"), ("wall", "WALLS"), ("collision", "COLLISION"), ("skip", "SKIP")) if low.startswith(w)), "WALLS")


def first_layer(name):
    low = name.lower()
    return next((r for w, r in (("far", "FAR"), ("middle", "MIDDLE"), ("near", "NEAR")) if low.startswith(w)), "MAIN")


def relist(context, objs):
    sc = context.scene
    for g in (sc.studio_object, sc.studio_icon, sc.studio_ground):
        want = [r[:2] for r in rows(context, g.split, objs)]
        if [(i.kind, i.name) for i in g.items] != want:
            was = {(i.kind, i.name): i.use for i in g.items}
            g.items.clear()
            for kind, name in want:
                i = g.items.add()
                i.kind, i.name, i.use = kind, name, was.get((kind, name), True)
        if g.shown >= len(g.items):
            g.shown = 0
    m = sc.studio_map
    want = [r[:2] for r in place_rows(context, objs, m)]
    if [(i.kind, i.name) for i in m.places] != want:
        was = {(i.kind, i.name): (i.role, i.layer) for i in m.places}
        m.places.clear()
        for kind, name in want:
            i = m.places.add()
            i.kind, i.name = kind, name
            i.role, i.layer = was.get((kind, name)) or (first_role(name), first_layer(name))


sprite.RELIST.append(relist)


def chosen(context):
    """[(name, objects)] of the ticked rows."""
    g = sprite.options(context.scene)
    objs = sprite.refresh(context)
    got = [(style.safe(r[1]), r[2]) for r, i in zip(rows(context, g.split, objs), g.items) if i.use]
    if not got:
        raise Problem("Nothing to capture. Press Read Model, and tick at least one item in the list" if len(g.items) else
                      "Nothing to capture. Open or import a model, and check that it isn't hidden from renders")
    names = {}
    out = []
    for n, o in got:                                                  # "Tree?" and "Tree*" would otherwise share a file
        names[n.lower()] = names.get(n.lower(), 0) + 1
        out.append((n if names[n.lower()] == 1 else f"{n}_{names[n.lower()]}", o))
    return out


def shown_item(context):
    g = sprite.options(context.scene)
    objs = sprite.refresh(context)
    r = rows(context, g.split, objs)
    if not r:
        raise Problem("Nothing to capture. Open or import a model, and check that it isn't hidden from renders")
    return style.safe(r[min(g.shown, len(r) - 1)][1]), r[min(g.shown, len(r) - 1)][2]


def still(S):
    f = S.scene.frame_current
    return [SimpleNamespace(kind="STATIC", action=None, name="Still", start=f, end=f, loop="ONCE")]


def join_data(path, data, key):
    """Adds to a data file, so rendering one model doesn't forget the others in the same folder."""
    try:
        with open(path, encoding="utf-8") as fh:
            old = json.load(fh)
        data[key] = {**old.get(key, {}), **data[key]}
        data["files"] = {**{f: s for f, s in old.get("files", {}).items() if os.path.isfile(os.path.join(os.path.dirname(path), f))}, **data["files"]}
    except (OSError, ValueError):
        pass
    write(path, data)


def join_files(path, data, base, files):
    data["files"] = {f: output.digest(os.path.join(base, f)) for f in files}
    join_data(path, data, "items")


def write(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def file_name(name, *more):
    return "_".join([name, *(style.safe(m) for m in more)]).replace(" ", "_")


# ---------------------------------------------------------------- objects
def hull(pts, most=12):
    """The outline around flat points, as whole numbers, with at most `most` corners."""
    p = sorted(set(map(tuple, np.rint(pts).astype(int).tolist())))
    if len(p) < 3:
        return []

    def half(q):
        out = []
        for c in q:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (c[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (c[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(c)
        return out[:-1]
    h = half(p) + half(p[::-1])
    while len(h) > most:                                               # drop the corner that matters least
        area = [abs((h[i - 1][0] - h[i][0]) * (h[(i + 1) % len(h)][1] - h[i][1]) - (h[i - 1][1] - h[i][1]) * (h[(i + 1) % len(h)][0] - h[i][0])) for i in range(len(h))]
        h.pop(area.index(min(area)))
    return h if len(h) > 2 else []


def collision(S, view, pts):
    kind = S.o.collision
    if kind == "NONE":
        return []
    q = pts - S.anchor
    if kind == "BASE" and not S.level:
        q = q[pts[:, 2] <= S.low + S.o.base_height].copy()
        q[:, 2] = S.low - S.anchor[2]
    x, y = view.project(q)
    return hull(np.column_stack([x, -y]))


def object_check(context):
    items = chosen(context)
    out, notes = [], []
    for k, (name, objs) in enumerate(items):
        yield k / len(items), f"Measuring {name}"
        S = Setup(context, objs)
        with capture.Studio(S.scene, context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            S.prepare(studio)
            for _ in S.measure(studio, capture.Actions(S.objs), still(S)):
                pass
        w, h = S.box[2:]
        out.append(f"{name}: {w} x {h} pixels, {S.tall:.2f} m tall")
        S.check_size(w, h, len(S.dirs), name)
        output.layout(len(S.dirs), 1, w, h, int(S.st.max_size))
        notes += S.notes
    context.scene.studio_sprite.info = "\n".join([f"{len(items)} to capture"] + out + notes)


def object_render(context):
    items, started, notes = chosen(context), time.time(), []
    top = sprite.root_folder(context)
    for k, (name, objs) in enumerate(items):
        S = Setup(context, objs)
        base = os.path.join(top, name)
        os.makedirs(base, exist_ok=True)
        yield k / len(items), f"{name}: measuring"
        with capture.Studio(S.scene, context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            S.prepare(studio)
            for _ in S.measure(studio, capture.Actions(S.objs), still(S)):
                pass
            n, (w, h) = len(S.dirs), S.box[2:]
            S.check_size(w, h, n, name)
            pages = output.layout(n, 1, w, h, int(S.st.max_size))
            spages = output.layout(n, 1, *S.shadow_box[2:], int(S.st.max_size)) if S.shadow else None
            pts, canvas = capture.world_points(studio.scene, S.objs), S.canvas()
            cells, normals, maps, shadows, shapes = [], [], [], [], []
            for i, d in enumerate(S.dirs):
                yield (k + i / n) / len(items), f"{name}: view {i + 1} of {n}"
                v = S.view(d[2])
                ready = S.grab(studio, v, S.anchor, canvas)
                if S.shadow:
                    shadows.append([S.crop(S.shadow_picture(ready[0]), canvas, S.shadow_box)])
                for box, a in zip((cells, normals, maps), S.color(S.shade(ready))):
                    box.append([S.crop(a, canvas, S.box)])
                shapes.append(collision(S, v, pts))
        files = []

        def save(kind, data, pg, fw, fh):
            names = []
            for i, g in enumerate(pg):
                rel = file_name(name, *([kind] if kind else []), *([str(i + 1)] if len(pg) > 1 else [])) + ".png"
                output.png(os.path.join(base, rel), output.build(g, data, 1, fw, fh),
                           output.about(1, S.dirs[g["first"]:g["first"] + g["count"]], fw, fh, 1, "ONCE", g["columns"]))
                files.append(rel)
                names.append(rel)
            return names
        teams = sprite.teams_to_save(S)
        by_team = {t: save(t, [[sprite.in_team(S, c[0], m[0], r)] for c, m in zip(cells, maps)], pages, w, h) for t, r in teams}
        main = next(iter(by_team.values())) if by_team else save("", cells, pages, w, h)
        norm = save("normal", normals, pages, w, h) if S.o.save_normal else None
        tmap = save("teammap", maps, pages, w, h) if S.has_team and S.o.save_map else None
        shad = save("shadow", shadows, spages, *S.shadow_box[2:]) if S.shadow else None

        def cell(pg, i):
            """Which picture view i is in, and where."""
            j = next(j for j, g in enumerate(pg) if g["first"] <= i < g["first"] + g["count"])
            return j, pg[j]["columns"], pg[j]["rows"], i - pg[j]["first"]
        l, t = S.box[:2]
        data = {"format": "studio_object", "version": 1, "tool": output.TOOL, "name": name, "pixels_per_meter": round(S.ppm, 4), "frame_width": w, "frame_height": h,
                "offset": [l + w / 2, -(t - h / 2)], "views": []}
        if S.shadow:
            sl, st, sw, sh = S.shadow_box
            data["shadow"] = {"frame_width": sw, "frame_height": sh, "offset": [sl + sw / 2, -(st - sh / 2)]}
        res = sprite.godot_folder(S, base, name) if S.o.save_scene else ""
        for i, d in enumerate(S.dirs):
            j, c, r, f = cell(pages, i)
            one = {"name": d[1], "angle": d[2], "picture": main[j], "hframes": c, "vframes": r, "frame": f, "collision": [list(q) for q in shapes[i]]}
            if norm:
                one["normal"] = norm[j]
            if tmap:
                one["team_map"] = tmap[j]
            if by_team:
                one["teams"] = {q: names[j] for q, names in by_team.items()}
            if shad:
                j2, c2, r2, f2 = cell(spages, i)
                one["shadow"] = {"picture": shad[j2], "hframes": c2, "vframes": r2, "frame": f2, "offset": data["shadow"]["offset"]}
            data["views"].append(one)
            if S.o.save_scene:
                for q in by_team or [None]:
                    title = file_name(name, *([q] if q else []), *([d[1]] if n > 1 else []))
                    output.object_scene(os.path.join(base, title + ".tscn"), res, title, {**one, "picture": one["teams"][q] if q else one["picture"]}, data["offset"], not S.smooth)
                    files.append(title + ".tscn")
        if S.has_team:
            data["team_colors"] = {t.name: [[palette_io.to_hex(c) for c in r or []] for r in sprite.team_ramps(S.st, t).values()] for t in S.st.teams}
        data["files"] = {f: output.digest(os.path.join(base, f)) for f in files}
        write(os.path.join(base, f"{name}_object_data.json"), data)
        notes += [x for x in S.notes if x not in notes]
        sprite.show(context, [(cells[0][0], "")], name)
    context.scene.studio_sprite.info = "\n".join([f"Finished in {clock(time.time() - started)}", f"Saved in {top}", f"{len(items)} captured"] + notes)


def object_take(context, S):
    name, objs = shown_item(context)
    T = Setup(context, objs)
    T.cfg["shadow"] = T.shadow = False
    d = T.dirs[min(S.p.view_dir, len(T.dirs)) - 1]
    with capture.Studio(T.scene, context.view_layer, T.objs, T.cfg) as studio:
        T.super = S.super = studio.super
        T.prepare(studio)
        v = T.view(d[2])
        x, y = v.project(capture.world_points(studio.scene, T.objs) - T.anchor)
        box = T.fit(np.array([x.min(), x.max(), y.min(), y.max()]), T.grow + T.border, False)
        part = sprite.one_shot(T, studio, v, T.anchor, box)
    return dict(parts=[part], notes=T.notes, name=f"{name}_{d[1]}", pictures=1, label=f"{name}, view {d[1]}, {box[2]} x {box[3]} pixels, {T.tall:.2f} m tall")


def object_files(context):
    top = sprite.root_folder(context)
    return [os.path.join(top, n, f"{n}_object_data.json") for n, _ in chosen(context)]


# ---------------------------------------------------------------- icons
def icon_size(o):
    return o.size_custom if o.size_choice == "CUSTOM" else int(o.size_choice)


def icon_shot(context, S, name, label=""):
    size, room = icon_size(S.o), icon_size(S.o) - 2 * (S.border + S.grow)
    if room < 4:
        raise Problem("The Border and outline leave no room for the model. Make the icon larger, or the Border smaller")
    with capture.Studio(S.scene, context.view_layer, S.objs, S.cfg) as studio:
        S.super = studio.super
        S.prepare(studio)
        pts, d = capture.world_points(studio.scene, S.objs), S.dirs[0]
        one = S.view(d[2], 1.0)
        x, y = one.project(pts)
        wide = max(np.ptp(x), np.ptp(y), 1e-6)
        S.ppm = room / wide if S.o.fit == "FIT" else style.ppm(S.st)
        if wide * S.ppm > room + 1:
            S.notes.append(f"! {name} needs {math.ceil(wide * S.ppm) + size - room} pixels at true scale, so its edges are cut off")
        mid = one.right * (x.min() + x.max()) / 2 + one.up * (y.min() + y.max()) / 2
        return sprite.one_shot(S, studio, S.view(d[2]), mid, (-(size // 2), size // 2, size, size), label)


def icon_check(context):
    items = chosen(context)
    o = context.scene.studio_icon
    n = len([t for t in context.scene.studio_style.teams if t.use]) if o.save_teams and Setup(context).has_team else 1
    yield .5, "Counting"
    context.scene.studio_sprite.info = "\n".join([f"{len(items) * n} icons of {icon_size(o)} x {icon_size(o)} pixels"] + [name for name, _ in items[:12]]
                                                 + ([f"and {len(items) - 12} more"] if len(items) > 12 else []))


def icon_render(context):
    items, started, notes, icons, files = chosen(context), time.time(), [], {}, []
    top = sprite.root_folder(context)
    os.makedirs(top, exist_ok=True)

    def save(rel, a):
        output.png(os.path.join(top, rel), a)
        files.append(rel)
        return rel
    for k, (name, objs) in enumerate(items):
        yield k / len(items), f"Icon {k + 1} of {len(items)}: {name}"
        S = Setup(context, objs)
        shot = icon_shot(context, S, name)
        img, normal, tmap = S.color(S.shade(shot["ready"]))
        teams = sprite.teams_to_save(S)
        by_team = {t: save(file_name(name, t) + ".png", sprite.in_team(S, img, tmap, r)) for t, r in teams}
        icons[name] = {"picture": next(iter(by_team.values())) if by_team else save(file_name(name) + ".png", img)}
        if by_team:
            icons[name]["teams"] = by_team
        if S.o.save_normal:
            icons[name]["normal"] = save(file_name(name, "normal") + ".png", normal)
        notes += [x for x in S.notes if x not in notes]
        sprite.show(context, [(img, "")], name)
    join_data(os.path.join(top, "icon_data.json"), {"format": "studio_icons", "version": 1, "tool": output.TOOL, "icons": icons,
                                                    "files": {f: output.digest(os.path.join(top, f)) for f in files}}, "icons")
    context.scene.studio_sprite.info = "\n".join([f"Finished in {clock(time.time() - started)}", f"Saved in {top}", f"{len(files)} files"] + notes)


def icon_take(context, S):
    name, objs = shown_item(context)
    T = Setup(context, objs)
    part = icon_shot(context, T, name)
    return dict(parts=[part], notes=T.notes, name=name, pictures=1, label=f"{name}, {part['box'][2]} x {part['box'][3]} pixels")


def icon_files(context):
    return [os.path.join(sprite.root_folder(context), "icon_data.json")]


# ---------------------------------------------------------------- maps
def level_of(meshes):
    """The height of most of the floor."""
    z, area = [], []
    for v, tri in meshes:
        a, b, c = (v[tri[:, k]] for k in range(3))
        n = np.cross(b - a, c - a)
        up = np.abs(n[:, 2]) > .7 * np.linalg.norm(n, axis=1)
        z.append(((a + b + c) / 3)[up, 2])
        area.append(np.abs(n[up, 2]))
    if not z or not len(np.concatenate(z)):
        return None
    z, area = np.concatenate(z), np.concatenate(area)
    order = np.argsort(z)
    if area.sum() <= 0:
        return None
    z, area = z[order], area[order].cumsum()
    low, high = z[np.searchsorted(area, area[-1] * .5)], z[-1]
    return float(low if low < high else high)


def loose_parts(v, tri):
    """The separate boxes inside one object."""
    v, tri = shapes.weld(v, tri)
    own = np.arange(len(v))
    while True:
        new = own.copy()
        low = new[tri].min(1)
        for k in range(3):
            np.minimum.at(new, tri[:, k], low)
        if (new == own).all():
            break
        own = new
    return [v[own == k] for k in np.unique(own[tri])]


class Blocks:
    """Collision for a place, in pixels from the anchor. y points down, as in Godot."""
    def __init__(self, scene, view, anchor, walls, boxes=(), floors=(), level=None, side=False):
        self.view, self.anchor, self.side = view, np.asarray(anchor, float), side
        self.across, self.deep = view.right, np.array([-math.sin(view.a), math.cos(view.a), 0.])
        found = level_of(capture.world_meshes(scene, floors)) if floors else None
        self.floor = found if found is not None else level if level is not None else 0.0
        self.grid, self.mask = shapes.section(self.turned(capture.world_meshes(scene, list(walls) + (list(floors) if side else []))), self.heights) if walls or side else (None, None)
        self.boxes = capture.world_meshes(scene, boxes) if boxes else []

    def turned(self, meshes):
        if not self.side:
            return meshes
        return [(np.column_stack([v @ self.across, v[:, 2], v @ self.deep]), t) for v, t in meshes]

    def heights(self, v):
        if self.side:                                                 # characters walk through the middle of the scene
            return [1e-4]
        low = max(float(v[:, 2].min()), self.floor)
        return [low + .15, low + .4] if low < self.floor + 1 else []      # lamps and arches above your head don't block

    def pixels(self, pts):
        """Flat points in meters -> whole pixels."""
        p = np.outer(pts[:, 0], self.across) + np.outer(pts[:, 1], [0, 0, 1]) if self.side else np.column_stack([pts, np.full(len(pts), self.floor)])
        x, y = self.view.project(p - self.anchor)
        out = []
        for q in np.rint(np.column_stack([x, -y])).astype(int).tolist():
            if not out or q != out[-1]:
                out.append(q)
        return out[:-1] if len(out) > 1 and out[0] == out[-1] else out

    def walls(self):
        """[(points, 'solid' or 'edge')]"""
        if self.boxes:
            out = []
            for v, tri in self.boxes:
                for p in loose_parts(v, tri):
                    if not self.side:
                        p = p.copy()
                        p[:, 2] = self.floor
                    x, y = self.view.project(p - self.anchor)
                    h = hull(np.column_stack([x, -y]))
                    if h:
                        out.append(([list(q) for q in h], "solid"))
            return out
        if self.mask is None:
            return []
        return [(q, kind) for q, kind in ((self.pixels(p), kind) for p, kind in shapes.outlines(self.grid, self.mask)) if len(q) > 2]

    def rooms(self):
        return [q for q in (self.pixels(p) for p in shapes.rooms(self.grid, self.mask)) if len(q) > 2] if self.mask is not None else []


class Layer:
    """One layer of a map, ready to be captured. Most maps have only one."""
    def __init__(self, context, key, objs, walls, middle, spin=False):
        self.key, S = key, Setup(context, objs)
        self.S, m = S, S.o
        S.cfg["cut"] = dict(walls=set(walls), center=middle, distance=m.cut_distance, keep=m.keep_below) if m.cut and walls else None
        if spin:
            S.cfg["sun_at"] = math.radians(-m.turn)
        self.context, self.view = context, None

    def studio(self):
        return capture.Studio(self.S.scene, self.context.view_layer, self.S.objs, self.S.cfg)

    def measure(self, studio, ppm=None):
        """Sets the scale and finds the area of the whole layer. The point 0, 0, 0 in Blender stays 0, 0 in Godot."""
        S = self.S
        S.super, S.anchor = studio.super, np.zeros(3)
        S.ppm = ppm or style.ppm(S.st)
        self.view = v = S.view(S.dirs[0][2])
        studio.slice(v)
        self.pts = capture.world_points(studio.scene, studio.shown())
        if not len(self.pts):
            raise Problem("The Cut Line removes the whole map. Lower Cut Distance, or raise Keep Below Height")
        studio.reach = float(np.linalg.norm(self.pts, axis=1).max())
        x, y = v.project(self.pts)
        self.box = S.fit(np.array([x.min(), x.max(), y.min(), y.max()]), S.grow + 1, False)
        return self.box


def layers(context, spin=False):
    """The layers of the map, from back to front."""
    sc, m = context.scene, context.scene.studio_map
    objs = sprite.refresh(context)
    got, walls = {}, {}
    apart = sc.studio_style.view == "SIDE" and not spin
    for (_, _, members), i in zip(place_rows(context, objs, m), m.places):
        if i.role not in ("SKIP", "COLLISION"):
            key = i.layer if apart else "MAIN"
            got.setdefault(key, []).extend(o for o in members if o not in got.get(key, []))
            walls.setdefault(key, []).extend(members if i.role == "WALLS" else ())
    if not got:
        raise Problem("Nothing to capture. Every row in the list is set to Skip or Collision" if len(m.places) else
                      "Nothing to capture. Open or import a model, and check that it isn't hidden from renders")
    main = capture.world_points(sc, got.get("MAIN") or next(iter(got.values())))
    if not len(main):
        raise Problem("The map has no visible geometry")
    middle = (main.min(0) + main.max(0)) / 2
    return [Layer(context, k, got[k], walls[k], middle, spin) for k in ("FAR", "MIDDLE", "MAIN", "NEAR") if k in got]


def map_walls(context, L):
    """Collision for the map, or nothing when it isn't asked for."""
    sc, m = context.scene, context.scene.studio_map
    got = {"FLOOR": [], "WALLS": [], "COLLISION": []}
    for (_, _, members), i in zip(place_rows(context, sprite.refresh(context), m), m.places):
        if i.role in got and (i.role == "COLLISION" or sc.studio_style.view != "SIDE" or i.layer == "MAIN"):
            got[i.role] += members
    if not m.save_scene or not (got["COLLISION"] or m.collision):
        return []
    side = sc.studio_style.view == "SIDE"
    out = Blocks(sc, L.view, L.S.anchor, got["WALLS"], got["COLLISION"], got["FLOOR"], m.keep_below, side).walls()
    if not out:
        L.S.notes.append("! No collision shapes were made. " + ("In Side View, the Floor or Walls must cross the middle of the scene (Y = 0)" if side
                                                                 else "Give at least one row the Walls role, and check that the walls reach the floor"))
    return out


def coverage(studio, view, box, cell):
    """Which pieces of the area have something in them. Empty ones don't need a render."""
    l, t, w, h = box
    nx, ny = -(-w // cell), -(-h // cell)
    grid = np.zeros((ny + 1, nx + 1), int)
    for v, tri in capture.world_meshes(studio.scene, studio.shown()):
        x, y = view.project(v)
        col, row = (x - l)[tri], (t - y)[tri]
        a, b = (np.clip(np.floor((e - 3) / cell), 0, n - 1).astype(int) for e, n in ((col.min(1), nx), (row.min(1), ny)))
        c, d = (np.clip(np.floor((e + 3) / cell), 0, n - 1).astype(int) for e, n in ((col.max(1), nx), (row.max(1), ny)))
        for yy, xx, s in ((b, a, 1), (d + 1, c + 1, 1), (b, c + 1, -1), (d + 1, a, -1)):
            np.add.at(grid, (yy, xx), s)
    return grid.cumsum(0).cumsum(1)[:-1, :-1] > 0


def plan(L, studio, chunk):
    """[(column, row, x, y, width, height, [(x, y, width, height)])]: the pictures to save, and the pieces to render for each."""
    l, t, w, h = L.box
    full = coverage(studio, L.view, L.box, PIECE)
    out = []
    for r, y in enumerate(range(0, h, chunk)):
        for c, x in enumerate(range(0, w, chunk)):
            cw, ch = min(chunk, w - x), min(chunk, h - y)
            bits = [(px, py, min(PIECE, cw - px), min(PIECE, ch - py)) for py in range(0, ch, PIECE) for px in range(0, cw, PIECE)
                    if full[(y + py) // PIECE, (x + px) // PIECE]]
            if bits:
                out.append((c, r, x, y, cw, ch, bits))
    return out


def piece(L, studio, x, y, w, h):
    """One finished piece. It is rendered slightly larger, so lines and clean-up match its neighbours exactly."""
    S, m = L.S, L.S.grow + 4
    l, t = L.box[0] + x - m, L.box[1] - y + m
    raw = studio.shoot(L.view, S.anchor, (l, t, w + 2 * m, h + 2 * m))
    got = S.color(S.shade(S.settle(raw, L.view), (-t % 4, l % 4)))
    return [a[m:-m, m:-m] for a in got[:2]]


def total(plans):
    return sum(len(p[6]) for ps in plans for p in ps)


def map_check(context):
    m, p = context.scene.studio_map, context.scene.studio_sprite
    if m.make == "SPIN":
        n = spin_count(m)
        L = layers(context, True)[0]
        yield .3, "Timing one picture"
        with L.studio() as studio:
            size = spin_area(L, studio)
            t = time.time()
            L.S.grab(studio, L.view, L.S.anchor, L.box)
            t = time.time() - t
        p.info = "\n".join([f"Video: 1080 x {size[1] * 1080 // size[0]} pixels, {m.spin_seconds:g} seconds", f"Pictures to render: {n}  (about {clock(n * t)})"] + L.S.notes)
        return
    out, pieces, files, t = [], 0, 0, None
    todo = layers(context)
    for L in todo:
        yield .2, "Measuring"
        with L.studio() as studio:
            w, h = L.measure(studio)[2:]
            ps = plan(L, studio, int(m.chunk))
            pieces, files = pieces + total([ps]), files + len(ps)
            out.append((f"{title(L.key)} layer: " if len(todo) > 1 else "Whole map: ") + f"{w:,} x {h:,} pixels")
            if L.key == "MAIN" or t is None:
                yield .5, "Timing one piece"
                c = ps[len(ps) // 2]
                t = time.time()
                piece(L, studio, c[2] + c[6][0][0], c[3] + c[6][0][1], *c[6][0][2:])
                t = time.time() - t
    out += [f"Pictures to save: {files}" + (", plus as many normal maps" if m.save_normal else ""), f"Pieces to render: {pieces}  (about {clock(pieces * t)})"]
    p.info = "\n".join(out)


def title(key):
    return key.capitalize()


def settings_code(L, extra):
    """Changes when anything about the picture changes. An unfinished map only carries on when it is still the same."""
    S = L.S
    d = style.to_dict(S.scene)
    d.pop("tools", None)
    h = hashlib.sha1(json.dumps([d, extra, L.box, S.look, S.p.background, sorted(S.sections),
                                 [(str(k), v["mode"], v["base"], v["ramp"], v["shift"], v["textured"], v["glow"]) for k, v in S.mats.items()]], default=str).encode())
    h.update(np.rint(L.pts * 1000).astype(np.int64).tobytes())
    return h.hexdigest()


def map_render(context):
    m, p = context.scene.studio_map, context.scene.studio_sprite
    if m.make == "SPIN":
        yield from spin_render(context)
        return
    name, base = sprite.default_name(context), sprite.base_folder(context)
    chunk, started, notes, files, saved = int(m.chunk), time.time(), [], [], []
    half = os.path.join(base, "unfinished")
    os.makedirs(half, exist_ok=True)
    open(os.path.join(half, ".gdignore"), "a").close()
    yield 0, "Measuring the map"
    todo = layers(context)
    counts = []
    for L in todo:                                                     # how much work is there, and does it fit?
        with L.studio() as studio:
            L.measure(studio)
            L.S.check_size(min(L.box[2], chunk), min(L.box[3], chunk), 1, "One picture of the map")
            counts.append(total([plan(L, studio, chunk)]))
        yield 0, "Measuring the map"
    code = "".join(settings_code(L, [m.turn, m.chunk, m.cut, m.cut_distance, m.keep_below, L.key]) for L in todo)
    note = os.path.join(half, "settings.txt")
    try:
        with open(note, encoding="ascii") as fh:
            again = fh.read() == code
    except OSError:
        again = False
    if not again:
        for f in os.listdir(half):
            if f.endswith((".npz", ".txt")):
                os.remove(os.path.join(half, f))
        with open(note, "w", encoding="ascii") as fh:
            fh.write(code)
    all_pieces, done, fresh, carried, t0 = sum(counts), 0, 0, 0, None
    for L in todo:
        S, tag = L.S, [] if L.key == "MAIN" else [L.key.lower()]
        pictures = []
        with L.studio() as studio:
            L.measure(studio)
            l, t = L.box[:2]
            grid = plan(L, studio, chunk)
            for c, r, x, y, cw, ch, bits in grid:
                img, nor = np.zeros((ch, cw, 4), np.uint8), np.zeros((ch, cw, 4), np.uint8)
                nor[..., :3] = 128, 128, 255
                for px, py, w, h in bits:
                    keep = os.path.join(half, f"{L.key}_{x + px}_{y + py}.npz")
                    try:
                        with np.load(keep) as z:
                            got = z["a"], z["b"]
                        carried += 1
                    except (OSError, ValueError, KeyError, EOFError):
                        t0 = t0 or time.time()
                        got = piece(L, studio, x + px, y + py, w, h)
                        fresh += 1
                        with open(keep + ".tmp", "wb") as fh:
                            np.savez_compressed(fh, a=got[0], b=got[1])
                        os.replace(keep + ".tmp", keep)
                    img[py:py + h, px:px + w], nor[py:py + h, px:px + w] = got
                    done += 1
                    left = f", about {clock((time.time() - t0) / fresh * (all_pieces - done))} left" if fresh else ""
                    yield done / all_pieces, f"Piece {done} of {all_pieces}{left}"
                if not img[..., 3].any():
                    continue
                rel = file_name(name, *tag, *([str(c), str(r)] if len(grid) > 1 else [])) + ".png"
                output.png(os.path.join(base, rel), img)
                files.append(rel)
                one = {"picture": rel, "x": int(l + x), "y": int(-(t - y)), "width": cw, "height": ch}
                if m.save_normal:
                    one["normal"] = rel[:-4] + "_normal.png"
                    output.png(os.path.join(base, one["normal"]), nor)
                    files.append(one["normal"])
                pictures.append(one)
                sprite.show(context, [(small(img), "")], f"{name}_{c}_{r}")
        speed = 1.0 if L.key == "MAIN" else {"FAR": m.speed_far, "MIDDLE": m.speed_middle, "NEAR": m.speed_near}[L.key]
        saved.append({"name": title(L.key), "scroll_speed": round(speed, 4), "pictures": pictures})
        notes += [x for x in S.notes if x not in notes]
    S = todo[0].S
    S.notes = []
    flat = 1.0 if style.square(S.st) else math.sin(math.radians(style.tilt(S.st)))
    data = {"format": "studio_map", "version": 1, "tool": output.TOOL, "name": name, "pixels_per_meter": round(S.ppm, 4),
            "camera_tilt_degrees": round(style.tilt(S.st), 3), "view_angle": m.turn, "ground_scale_y": round(flat, 6),
            "origin": "The point 0, 0, 0 in Blender is at 0, 0", "layers": saved}
    if m.save_scene:
        res, walls = sprite.godot_folder(S, base, name), map_walls(context, next((L for L in todo if L.key == "MAIN"), todo[0]))
        if walls:
            data["collision"] = [{"points": p, "kind": k} for p, k in walls]
            S.notes.append(f"{len(walls)} collision shape{'s' if len(walls) != 1 else ''}")
        output.map_scene(os.path.join(base, file_name(name) + ".tscn"), res, file_name(name), saved, not S.smooth, S.st.view == "SIDE", walls)
        files.append(file_name(name) + ".tscn")
    old = os.path.join(base, f"{name}_map_data.json")
    try:                                                                # pictures of an earlier, larger version of this map
        with open(old, encoding="utf-8") as fh:
            for f in set(json.load(fh).get("files", {})) - set(files):
                if os.path.isfile(os.path.join(base, f)):
                    os.remove(os.path.join(base, f))
    except (OSError, ValueError):
        pass
    data["files"] = {f: output.digest(os.path.join(base, f)) for f in files}
    write(old, data)
    shutil.rmtree(half, ignore_errors=True)
    n = sum(len(x["pictures"]) for x in saved)
    p.info = "\n".join([f"Finished in {clock(time.time() - started)}", f"Saved in {base}", f"{n} picture{'s' if n != 1 else ''}, {all_pieces} pieces rendered"]
                       + ([f"{carried} pieces were already done from last time"] if carried else []) + notes + S.notes)


def small(img, most=384):
    k = max(1, -(-max(img.shape[:2]) // most))
    return img[::k, ::k]


def map_take(context, S):
    """The whole map scaled down, and a close-up at the real size."""
    parts, notes = [], []
    m = context.scene.studio_map
    L = next((x for x in layers(context) if x.key == "MAIN"), None) or layers(context)[0]
    with L.studio() as studio:
        full = L.measure(studio)
        real = L.S.ppm
        k = min(1.0, 360 / max(full[2:]))
        L.measure(studio, real * k)
        parts.append(sprite.one_shot(L.S, studio, L.view, L.S.anchor, L.box, "Whole map, scaled down" if k < 1 else "Whole map, at real size"))
        if k < 1 and m.make == "GAME":
            L.S.ppm = real
            v = L.S.view(L.S.dirs[0][2])
            x, y = (float(q) for q in v.project(np.array(context.scene.cursor.location)))
            l, t, w, h = full
            inside = l < x < l + w and t - h < y < t
            if not inside:
                x, y = l + w / 2, t - h / 2
            parts.append(sprite.one_shot(L.S, studio, v, L.S.anchor, (int(x) - 120, int(y) + 90, 240, 180),
                                         "Real pixels, at the 3D cursor" if inside else "Real pixels, in the middle"))
    S.super = L.S.super
    return dict(parts=parts, notes=notes + L.S.notes, name="close_up" if len(parts) > 1 else "map", pictures=len(parts), label=f"{full[2]:,} x {full[3]:,} pixels in total")


def map_files(context):
    return [os.path.join(sprite.base_folder(context), f"{sprite.default_name(context)}_map_data.json")]


# ---------------------------------------------------------------- spin video
def spin_count(m):
    return max(8, round(m.spin_seconds * m.spin_fps))


def spin_area(L, studio):
    """One frame size that fits every angle. Returns (width, height)."""
    S = L.S
    L.measure(studio)
    pts = capture.world_points(studio.scene, L.S.objs)
    mid = (pts.min(0) + pts.max(0)) / 2
    S.anchor = np.array([mid[0], mid[1], pts[:, 2].min()])
    q = pts - S.anchor
    r = max(float(np.linalg.norm(q[:, :2], axis=1).max()), 1e-6)
    studio.reach = float(np.linalg.norm(pts, axis=1).max())
    wide = int(S.o.spin_width)
    S.ppm = (wide - 2 * (S.grow + 4)) / (2 * r)
    L.view = S.view(S.o.turn)
    up = [S.view(a).project(q)[1] for a in range(0, 360, 10)]
    lo, hi = min(u.min() for u in up), max(u.max() for u in up)
    pad = S.grow + 4 + (wide // 40)
    b, t = math.floor(lo) - pad, math.ceil(hi) + pad
    step = 1080 // wide
    while (t - b) * step % 2 or (t - b) % 2:
        t += 1
    L.box = (-(wide // 2), t, wide, t - b)
    return wide, t - b


def spin_render(context):
    m, p = context.scene.studio_map, context.scene.studio_sprite
    name, base = sprite.default_name(context), sprite.base_folder(context)
    os.makedirs(base, exist_ok=True)
    n, started = spin_count(m), time.time()
    yield 0, "Measuring"
    L = layers(context, True)[0]
    S = L.S
    back = np.array([round(c * 255) for c in m.spin_color], float)
    tmp = tempfile.mkdtemp(prefix="studio_tools_")
    try:
        with L.studio() as studio:
            wide, high = spin_area(L, studio)
            S.check_size(wide, high, 1, "One picture of the video")
            for i in range(n):
                v = S.view(m.turn + i * 360 / n)
                studio.slice(v)
                img = S.color(S.shade(S.grab(studio, v, S.anchor, L.box)))[0]
                if m.spin_frames:
                    output.png(os.path.join(base, "spin_frames", f"{file_name(name)}_spin_{i:03d}.png"), img)
                a = img[..., 3:] / 255
                flat = np.rint(img[..., :3] * a + back * (1 - a)).astype(np.uint8)
                k = 1080 // wide
                output.png(os.path.join(tmp, f"{i + 1:04d}.png"), flat.repeat(k, 0).repeat(k, 1))
                if i == 0:
                    sprite.show(context, [(img, "")], f"{name}_spin")
                yield (i + 1) / n * .95, f"Picture {i + 1} of {n}, about {clock((time.time() - started) / (i + 1) * (n - i - 1))} left"
        yield .97, "Making the video"
        path = os.path.join(base, file_name(name) + "_spin.mp4")
        output.video(path, tmp, n, m.spin_fps, 1080, high * (1080 // wide))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    p.info = "\n".join([f"Finished in {clock(time.time() - started)}", f"Saved in {base}", f"Video: {os.path.basename(path)}"] + S.notes)


# ---------------------------------------------------------------- buttons
class ST_OT_item_show(bpy.types.Operator):
    """Show this one in the preview"""
    bl_idname, bl_label = "studio.item_show", "Show in Preview"
    index: IntProperty()

    def execute(self, context):
        sprite.options(context.scene).shown = self.index
        return {"FINISHED"}


class ST_OT_items_tick(bpy.types.Operator):
    """Tick or untick everything in the list"""
    bl_idname, bl_label = "studio.items_tick", "Tick"
    on: BoolProperty()

    def execute(self, context):
        for i in sprite.options(context.scene).items:
            i.use = self.on
        return {"FINISHED"}


class ST_OT_cut_floor(bpy.types.Operator):
    """Sets Keep Below Height just above the 3D cursor. Shift + right-click on your floor first, to put the cursor there"""
    bl_idname, bl_label = "studio.cut_floor", "Set From 3D Cursor"

    def execute(self, context):
        context.scene.studio_map.keep_below = context.scene.cursor.location.z + .1
        return {"FINISHED"}


JOBS["OBJECT"] = dict(check=object_check, render=object_render, take=object_take, files=object_files, label="Render Objects")
JOBS["ICON"] = dict(check=icon_check, render=icon_render, take=icon_take, files=icon_files, label="Render Icons")
JOBS["MAP"] = dict(check=map_check, render=map_render, take=map_take, files=map_files, label="Render Map")
CLASSES = (ST_Item, ST_Place, ST_Object, ST_Icon, ST_Map, ST_OT_item_show, ST_OT_items_tick, ST_OT_cut_floor)
