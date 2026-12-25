"""Buildings and rooms: one picture of the inside, and one of the outside that fades away when a player walks in."""
import time
import bpy
import numpy as np
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, StringProperty
from . import capture, godot, kinds, output, sprite, style
from .sprite import JOBS, Problem, Setup, clock
from .style import P

MAKE = [("BUILDING", "Building", "The outside and the inside. In Godot, the outside fades away while a player is inside. For a building nobody can enter, use Object"),
        ("ROOM", "Room", "Only the inside, always open to the camera")]
ROLES = [("ROOF", "Roof", "Hidden from the inside picture", 0), ("WALLS", "Walls", "Blocks characters. The front is cut away in the inside picture", 1),
         ("INSIDE", "Inside", "Floor and furniture. Never cut", 2),
         ("COLLISION", "Collision", "Never in the picture. Each box becomes a collision shape in Godot, instead of the automatic ones. Use a few simple boxes", 3),
         ("SKIP", "Skip", "Left out of the picture", 4)]


class ST_Part(bpy.types.PropertyGroup):
    kind: StringProperty()
    role: EnumProperty(name="Role", items=ROLES, default="INSIDE", description="What this is. Names with Roof, Ceiling, Wall or Collision in them are set for you")


class ST_Building(bpy.types.PropertyGroup):
    home = "buildings"                                              # the folder inside the Godot project
    make: P(EnumProperty, "Make", "What to render", items=MAKE, default="BUILDING")
    turn: P(FloatProperty, "View From", "Turns the view around the building. 0 = from the front (numpad 1), 90 = from its right side", default=0, min=-360, max=360, precision=0, step=9000)
    front_depth: P(FloatProperty, "Cut Front", "How much of the front is cut away in the inside picture, in meters. Set it a little larger than the thickness of the front wall. 0 = nothing",
                   default=.6, min=0, max=50, precision=2)
    front_height: P(FloatProperty, "Keep Below", "How much of the cut walls stays, in meters above the floor, so players still see where the wall is", default=.3, min=0, max=10, precision=2)
    collision: P(BoolProperty, "Wall Collision", "Adds simple collision shapes to the Godot scene, made from the bottom of the walls. Doorways stay open", default=True)
    save_scene: P(BoolProperty, "Godot Scene", "A folder with a scene that has the pictures, collision and the fading roof already set up. Drag the scene into your level. "
                  "Off = only the pictures", default=True)
    save_normal: P(BoolProperty, "Normal Maps", "Extra pictures that let torches and spells in Godot light the correct side of walls", default=True)
    look: P(StringProperty, "Look", "Empty = the game's look. Pick another look for buildings only")
    folder: P(StringProperty, "Save To", "Empty = the folder named buildings in your Godot project. Or choose your own folder for finished buildings", subtype="DIR_PATH",
              options=set(style.PATH_OPTIONS))
    res_folder: StringProperty(default="res://buildings")                    # only so version 3.3 can still read the style
    # about this model only
    list_by: EnumProperty(name="List By", items=kinds.LIST_BY, default="COLLECTION", description="What the list below shows", update=sprite._relist)
    places: CollectionProperty(type=ST_Part)


style.TOOLS["building_studio"] = (sprite.GROUPS["BUILDING"], [(k, k) for k in ("make", "turn", "front_depth", "front_height", "collision", "save_scene", "save_normal",
                                                                             "look", "folder", "res_folder")])


def first_role(name):
    low = name.lower()
    return next((r for w, r in (("collision", "COLLISION"), ("roof", "ROOF"), ("ceiling", "ROOF"), ("wall", "WALLS"), ("skip", "SKIP")) if w in low), "INSIDE")


def relist(context, objs):
    b = context.scene.studio_building
    want = [r[:2] for r in kinds.place_rows(context, objs, b)]
    if [(i.kind, i.name) for i in b.places] != want:
        was = {(i.kind, i.name): i.role for i in b.places}
        b.places.clear()
        for kind, name in want:
            i = b.places.add()
            i.kind, i.name = kind, name
            i.role = was.get((kind, name)) or first_role(name)


sprite.RELIST.append(relist)


class Plan:
    """The two pictures, and the point they share: the middle of the building's front, on the floor."""
    def __init__(self, context):
        sc, b = context.scene, context.scene.studio_building
        self.b, self.context, self.has = b, context, {r[0]: [] for r in ROLES}
        for (_, _, members), i in zip(kinds.place_rows(context, sprite.refresh(context), b), b.places):
            self.has[i.role] += members
        body = self.has["WALLS"] + self.has["INSIDE"]
        if not body:
            raise Problem("Nothing to capture. Give your walls the Walls role, and the floor and furniture the Inside role")
        self.inside = Setup(context, body)
        self.outside = Setup(context, body + self.has["ROOF"]) if b.make == "BUILDING" else None
        self.notes = self.inside.notes
        self.scene, S = sc, self.inside
        S.ppm = style.ppm(S.st)
        view = S.view(S.dirs[0][2])
        toward = np.array([np.sin(view.a), -np.cos(view.a), 0.])            # level with the ground, toward the camera
        shell = capture.world_points(sc, self.has["WALLS"] or body)
        if not len(shell):
            raise Problem("The building has no visible geometry")
        side, depth = shell @ view.right, shell @ toward
        flat = kinds.level_of(capture.world_meshes(sc, self.has["INSIDE"])) if self.has["INSIDE"] else None
        self.floor = max(flat, float(shell[:, 2].min())) if flat is not None else float(shell[:, 2].min())
        self.anchor = view.right * (side.min() + side.max()) / 2 + toward * depth.max() + np.array([0, 0, self.floor])
        if self.has["WALLS"] and b.front_depth > 0:
            S.cfg["cut"] = dict(walls=set(self.has["WALLS"]), center=self.anchor, distance=-b.front_depth, keep=self.floor + b.front_height)
        for T in (self.inside, self.outside):
            if T:
                T.ppm, T.anchor = S.ppm, self.anchor
        if not self.has["WALLS"]:
            self.notes.append("! No row has the Walls role, so nothing is cut away and nothing blocks characters")
        if self.outside and not self.has["ROOF"]:
            self.notes.append("! No row has the Roof role. Players would see inside from outside")

    def pictures(self):
        return [(n, S) for n, S in (("Outside", self.outside), ("Inside", self.inside)) if S]

    def shoot(self, S, use):
        """Opens the studio and calls use(studio, view, area)."""
        with capture.Studio(S.scene, self.context.view_layer, S.objs, S.cfg) as studio:
            S.super = studio.super
            v = S.view(S.dirs[0][2])
            studio.slice(v)
            pts = capture.world_points(studio.scene, studio.shown()) - self.anchor
            studio.reach = float(np.linalg.norm(pts, axis=1).max())
            x, y = v.project(pts)
            box = S.fit(np.array([x.min(), x.max(), y.min(), y.max()]), S.grow, False)
            return use(studio, v, box)

    def shapes(self):
        """What blocks characters [(points, kind)], and where the roof opens [points]."""
        S, b = self.inside, self.b
        k = kinds.Blocks(self.scene, S.view(S.dirs[0][2]), self.anchor, self.has["WALLS"], self.has["COLLISION"], (), self.floor, S.st.view == "SIDE")
        rooms = k.rooms() if self.outside else []
        if self.outside and not rooms:                                    # no closed room: use the middle of the building
            pts = capture.world_points(self.scene, self.has["WALLS"] or S.objs)
            pts[:, 2] = self.floor
            x, y = k.view.project((pts - pts.mean(0)) * .8 + pts.mean(0) - self.anchor)
            rooms = [r for r in [[list(q) for q in kinds.hull(np.column_stack([x, -y]))]] if r]
            self.notes.append("! No closed room was found, so the roof opens near the middle of the building. Walls with gaps wider than 1.6 m count as open")
        return k.walls() if b.collision or self.has["COLLISION"] else [], rooms


def check(context):
    plan, out = Plan(context), []
    for n, S in plan.pictures():
        yield .5, f"Measuring the {n.lower()}"
        w, h = plan.shoot(S, lambda studio, v, box: box[2:])
        out.append(f"{n}: {w} x {h} pixels")
        S.check_size(w, h, 1, n, 16384 ** 2)
    walls, rooms = plan.shapes()
    if plan.b.collision or plan.has["COLLISION"]:
        out.append(f"Collision shapes: {len(walls)}")
    if plan.outside:
        out.append(f"Rooms where the roof opens: {len(rooms)}")
    context.scene.studio_sprite.info = "\n".join(out + plan.notes)


def render(context):
    plan, b, started = Plan(context), context.scene.studio_building, time.time()
    name, got = sprite.default_name(context), {}
    F = godot.Folder(sprite.base_folder(context), b.save_scene, f"{name}_building_data.json")
    limit = int(plan.inside.st.max_size)
    for i, (n, S) in enumerate(plan.pictures()):
        yield i / 2, f"Rendering the {n.lower()}"

        def use(studio, v, box):
            S.check_size(box[2], box[3], 1, n)
            if max(box[2:]) > limit:
                raise Problem(f"The {n.lower()} is {box[2]} x {box[3]} pixels, larger than the largest picture ({limit}). Capture it as a Map, use fewer pixels per meter, "
                              "or raise Largest Picture in the Style tab")
            return S.color(S.shade(S.grab(studio, v, self_anchor, box))), box
        self_anchor = plan.anchor
        (img, normal, _), box = plan.shoot(S, use)
        q = {"picture": F.png(kinds.file_name(name, n.lower()) + ".png", img), "x": int(box[0]), "y": int(-box[1]), "width": box[2], "height": box[3]}
        if b.save_normal:
            q["normal"] = F.png(q["picture"][:-4] + "_normal.png", normal)
        got[n] = q
        sprite.show(context, [(img, n)], f"{name}_{n}")
    yield .95, "Making the collision shapes"
    S = plan.inside
    walls, rooms = plan.shapes()
    data = {"format": "studio_building", "version": 1, "tool": output.TOOL, "name": name, "pixels_per_meter": round(S.ppm, 4), "view_angle": b.turn,
            "anchor": "The middle of the building's front, on the floor", "inside": got["Inside"], "outside": got.get("Outside"),
            "collision": [{"points": p, "kind": t} for p, t in walls], "rooms": rooms}
    if F.scene:
        title, script = kinds.file_name(name), None
        if S.st.scripts and plan.outside and rooms:
            script = title + ".gd"
            F.text(godot.RES + script, godot.ROOF)
        F.text(title + ".tscn", godot.building_scene(title, got["Inside"], got.get("Outside"), walls, rooms, not S.smooth, script))
        data["godot"] = {"scenes": [title + ".tscn"]}
        if plan.outside and not script:
            plan.notes.append("Without the helper script the roof doesn't open by itself. The area named Indoors tells your own script when a player is inside")
    data["made_from"] = sprite.made_from(context)
    F.finish(data, godot.is_text_file)
    context.scene.studio_sprite.info = "\n".join([f"Finished in {clock(time.time() - started)}", f"Collision shapes: {len(walls)}"] + plan.notes + F.notes() + [f"Saved in {F.base}"])


def take(context, S):
    plan, parts = Plan(context), []
    for n, T in plan.pictures():
        parts.append(plan.shoot(T, lambda studio, v, box: sprite.one_shot(T, studio, v, plan.anchor, box, n)))
        S.super = T.super
    if kinds.blocks(context.scene) or plan.outside and plan.b.save_scene:
        walls, rooms = plan.shapes()
        for part in parts:                                                # the area that opens the roof belongs to the outside
            both = walls + [(q, "room") for q in rooms] if part["label"] == "Outside" else walls
            part["shapes"] = [(sprite.on_picture(q, part["box"]), kind) for q, kind in both]
    w, h = parts[0]["box"][2:]
    return dict(parts=parts, notes=plan.notes, name="building", pictures=len(parts), label=f"{w} x {h} pixels")


def data_files(context):
    return [(sprite.base_folder(context), f"{sprite.default_name(context)}_building_data.json")]


JOBS["BUILDING"] = dict(check=check, render=render, take=take, files=data_files, label="Render Building")
CLASSES = (ST_Part, ST_Building)
