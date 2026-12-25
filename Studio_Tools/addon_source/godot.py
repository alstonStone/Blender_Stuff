"""Everything for Godot: scenes, animations, tiles, team colors and the small helper scripts.
One capture is one folder: the scene on top, and all it needs in "resources". Links are relative, so the folder works anywhere in any project."""
import datetime
import json
import os
import re
import shutil
from . import output, palette_io, pixels, style

RES, EXTRA = "resources/", "extras/"
LOOPS = {"ONCE": 0, "LOOP": 1, "PINGPONG": 2}
SIDES = ("right_side", "bottom_side", "left_side", "top_side")
CORNERS = ("top_left_corner", "top_right_corner", "bottom_right_corner", "bottom_left_corner")


def write(path, text):
    """Saves a Godot file, only when something changed. Keeps the ID Godot gave it, so your scenes still find it."""
    try:
        with open(path, encoding="utf-8") as fh:
            old = fh.read()
    except (OSError, ValueError):
        old = ""
    uid = re.match(r'\[gd_\w+ [^\]\n]*?(uid="uid://\w+")', old)
    if uid:
        text = re.sub(r"\A(\[gd_\w+ [^\]\n]*)\]", lambda m: f"{m[1]} {uid[1]}]", text)
    if text != old:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)


class Folder:
    """The folder of one finished capture. Without a scene, all files are simply side by side."""
    def __init__(self, base, scene, data):
        self.base, self.scene, self.data = base, scene, data        # data = the name of the data file
        self.inner = RES if scene else ""
        self.files, self.left = [], []                               # everything made now, and scenes of the last render that weren't made again
        self.old = self.load(base, scene, data)                      # what the last render made
        os.makedirs(self.path(self.inner), exist_ok=True)

    def path(self, rel):
        return os.path.join(self.base, *rel.split("/"))

    @staticmethod
    def load(base, scene, data):
        """The data file of the last render, or nothing."""
        try:
            with open(os.path.join(base, RES if scene else "", data), encoding="utf-8") as fh:
                got = json.load(fh)
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def png(self, name, img, about=None):
        """A picture that belongs to the capture."""
        output.png(self.path(self.inner + name), img, about)
        self.files.append(self.inner + name)
        return name

    def text(self, rel, text):
        """A Godot file, seen from the main folder."""
        write(self.path(rel), text)
        self.files.append(rel)

    def extra(self, name):
        """The path for something Godot doesn't need."""
        if not self.scene:
            return self.path(name)
        os.makedirs(self.path(EXTRA), exist_ok=True)
        open(self.path(EXTRA + ".gdignore"), "a").close()            # Godot skips folders with this file in them
        return self.path(EXTRA + name)

    def finish(self, data, drop=lambda f: False, join=None):
        """Writes the data file. drop: which files of the last render to remove when they weren't made again. Files you edited stay.
        join: the names of lists that keep what earlier renders put there."""
        there = {f: s for f, s in self.old.get("files", {}).items() if os.path.isfile(self.path(f)) and f not in self.files}
        self.left = [f for f in there if f.endswith(".tscn")] if join is None else []
        for f, sha in list(there.items()) if not self.left else ():   # your game may still use an old scene, so it keeps what it needs
            if drop(f) and output.digest(self.path(f)) == sha:
                os.remove(self.path(f))
                del there[f]
        data["files"] = {f: output.digest(self.path(f)) for f in self.files}
        if join is None:
            data["files"].update({f: s for f, s in there.items() if f in self.left or drop(f)})        # look at these again next time
        else:
            data["files"] = {**there, **data["files"]}
            for k in join:
                data[k] = {**self.old.get(k, {}), **data[k]}
        with open(self.path(self.inner + self.data), "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)

    def notes(self):
        out = []
        if self.left:
            one = len(self.left) == 1
            out.append(f"! {', '.join(self.left)} {'is' if one else 'are'} from an earlier render and may not fit the new pictures. "
                       f"Delete {'it' if one else 'them'} when your game doesn't use {'it' if one else 'them'} any more")
        if self.scene and os.path.isfile(self.path(self.data)):
            out.append("Older files are still in the folder. The scene only uses its resources folder, so you can delete them "
                       "when nothing else in your game uses them")
        if self.scene and not style.godot_root(self.base):
            out.append("To use it, copy the whole folder into your Godot project")
        return out


def edited(base, data, scene):
    """Files from an earlier render that were changed by hand since, seen from the main folder."""
    out = []
    for inner in ((RES, "") if scene else ("",)):
        try:
            with open(os.path.join(base, inner, data), encoding="utf-8") as fh:
                files = json.load(fh).get("files", {})
        except (OSError, ValueError, AttributeError):
            continue
        for f, sha in files.items():
            p = os.path.join(base, *f.split("/"))
            if (inner or not scene or f.endswith(".tscn")) and os.path.isfile(p) and output.digest(p) != sha:
                out.append(f)                                        # files from version 3.3 are only replaced when they are scenes
        break
    return out


def back_up(base, names):
    """Copies files you changed to "my_edits" before they are replaced. Godot skips that folder."""
    now = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    for n in names:
        keep = os.path.join(base, "my_edits", now, *n.split("/"))
        os.makedirs(os.path.dirname(keep), exist_ok=True)
        open(os.path.join(base, "my_edits", ".gdignore"), "a").close()
        shutil.copy2(os.path.join(base, *n.split("/")), keep)


# ---------------------------------------------------------------- text files
def spot(x, y):
    return f"Vector2({x:g}, {y:g})"


def points(p):
    return "PackedVector2Array(" + ", ".join(f"{x}, {y}" for x, y in p) + ")"


def word(name):
    """A name without the characters that mean something in Godot's files."""
    return name.replace("\\", "").replace('"', "")


def node_name(name):
    return re.sub(r"[.:@/%]", "_", word(name))


class Scene:
    """Collects the parts of a scene or resource file."""
    def __init__(self, inner=""):
        self.inner, self.ext, self.sub, self.nodes, self.known = inner, [], [], [], {}

    def link(self, kind, file):
        """A reference to another file."""
        if file not in self.known:
            self.known[file] = f'ExtResource("{len(self.ext) + 1}")'
            self.ext.append(f'[ext_resource type="{kind}" path="{self.inner}{file}" id="{len(self.ext) + 1}"]')
        return self.known[file]

    def part(self, kind, text):
        """A resource that lives inside this file."""
        self.sub.append(f'[sub_resource type="{kind}" id="s{len(self.sub) + 1}"]\n{text}\n')
        return f'SubResource("s{len(self.sub)}")'

    def texture(self, file, normal=None, team=None):
        """A picture, joined with its normal map and team map when it has them."""
        if not normal and not team:
            return self.link("Texture2D", file)
        key = file, normal, team
        if key not in self.known:
            text = f"diffuse_texture = {self.link('Texture2D', file)}"
            if normal:
                text += f"\nnormal_texture = {self.link('Texture2D', normal)}"
            if team:                                                 # travels in a slot nothing else uses. Black = no shine
                text += f"\nspecular_texture = {self.link('Texture2D', team)}\nspecular_color = Color(0, 0, 0, 1)"
            self.known[key] = self.part("CanvasTexture", text)
        return self.known[key]

    def node(self, name, kind, parent=None, **props):
        at = f' parent="{parent}"' if parent else ""
        self.nodes.append(f'[node name="{node_name(name)}" type="{kind}"{at}]\n' + "".join(f"{k} = {v}\n" for k, v in props.items() if v is not None))

    def shapes(self, parent, polygons):
        """polygons: [(points, 'solid' or 'edge')]"""
        for i, (p, kind) in enumerate(polygons):
            self.node(f"Shape{i + 1}", "CollisionPolygon2D", parent, polygon=points(p), build_mode=1 if kind == "edge" else None)

    def _head(self):
        return "".join("\n".join(x) + "\n\n" for x in (self.ext, self.sub) if x)

    def scene(self):
        return "[gd_scene format=3]\n\n" + self._head() + "\n".join(self.nodes)

    def resource(self, kind, text):
        return f'[gd_resource type="{kind}" format=3]\n\n' + self._head() + "[resource]\n" + text


def _look(crisp):
    return {"texture_filter": 1} if crisp else {}                    # 1 = Nearest, which keeps pixels sharp


# ---------------------------------------------------------------- characters and effects
def sprite_frames(anims, w, h):
    """anims: [(name of every direction, frames, fps, loop, [(page, picture, normal map, team map)])]"""
    s, out = Scene(), []
    for names, frames, fps, loop, pages in anims:
        for page, *pictures in pages:
            tex = s.texture(*pictures)
            for d in range(page["count"]):
                got = []
                for f in range(frames):
                    row, col = divmod(d * frames + f, page["columns"])
                    cell = s.part("AtlasTexture", f"atlas = {tex}\nregion = Rect2({col * w}, {row * h}, {w}, {h})")
                    got.append('{\n"duration": 1.0,\n"texture": %s\n}' % cell)
                out.append('{\n"frames": [%s],\n"loop": %d,\n"name": &"%s",\n"speed": %s\n}'
                           % (", ".join(got), LOOPS[loop], word(names[page["first"] + d]), repr(float(fps))))
    return s.resource("SpriteFrames", "animations = [" + ", ".join(out) + "]\n")


def character_scene(title, frames, shadow, first, offset, shadow_offset, crisp, script):
    """The position of the scene is the anchor, normally the feet, so sorting by Y works."""
    s, first = Scene(RES), word(first)
    s.node(title, "AnimatedSprite2D", **_look(crisp), sprite_frames=s.link("SpriteFrames", frames), animation=f'&"{first}"', autoplay=f'"{first}"',
           offset=spot(*offset), script=s.link("Script", script) if script else None)
    if shadow:                                                       # one step lower, so it lies on the ground and under every character
        s.node("Shadow", "AnimatedSprite2D", ".", z_index=-1, sprite_frames=s.link("SpriteFrames", shadow), animation=f'&"{first}"',
               autoplay=None if script else f'"{first}"', offset=spot(*shadow_offset))
    return s.scene()


def effect_scene(title, frames, offset, glow, crisp):
    s = Scene(RES)
    light = s.part("CanvasItemMaterial", "blend_mode = 1\nlight_mode = 1") if glow else None          # adds light, and stays bright in the dark
    s.node(title, "AnimatedSprite2D", **_look(crisp), material=light, sprite_frames=s.link("SpriteFrames", frames), autoplay='"default"', offset=spot(*offset))
    return s.scene()


# ---------------------------------------------------------------- things that stand still
def object_scene(title, view, offset, crisp, team_map, script):
    """A picture with its shadow and collision shape. The position of the scene is the anchor, so sorting by Y works."""
    s, sh = Scene(RES), view.get("shadow")
    s.node(title, "StaticBody2D" if view["collision"] else "Node2D", **_look(crisp), script=s.link("Script", script) if script else None)
    if sh:
        s.node("Shadow", "Sprite2D", ".", z_index=-1, texture=s.texture(sh["picture"]), offset=spot(*sh["offset"]), hframes=sh["hframes"], vframes=sh["vframes"], frame=sh["frame"])
    s.node("Picture", "Sprite2D", ".", texture=s.texture(view["picture"], view.get("normal"), team_map), offset=spot(*offset),
           hframes=view["hframes"], vframes=view["vframes"], frame=view["frame"])
    if view["collision"]:
        s.node("Collision", "CollisionPolygon2D", ".", polygon=points(view["collision"]))
    return s.scene()


def map_scene(title, layers, crisp, walls=()):
    """Every picture of a map in its place. Layers that scroll at another speed use Godot's Parallax2D."""
    s = Scene(RES)
    s.node(title, "Node2D", **_look(crisp))
    for lay in layers:
        z = 10 if lay["name"] == "Near" else -10                     # behind the characters, or in front of them
        if lay["name"] == "Main":
            s.node("Main", "Node2D", ".", z_index=z)
        else:
            s.node(lay["name"], "Parallax2D", ".", z_index=z, scroll_scale=f"Vector2({lay['scroll_speed']:g}, 1)")
        for i, q in enumerate(lay["pictures"]):
            s.node(f"Picture{i + 1}", "Sprite2D", lay["name"], position=spot(q["x"], q["y"]), texture=s.texture(q["picture"], q.get("normal")), centered="false")
    if walls:
        s.node("Walls", "StaticBody2D", ".")
        s.shapes("Walls", walls)
    return s.scene()


def building_scene(title, inside, outside, walls, rooms, crisp, script):
    """The inside is drawn under characters. The outside is drawn over them, and the script fades it while a player is in one of the rooms."""
    s = Scene(RES)
    s.node(title, "Node2D", **_look(crisp), script=s.link("Script", script) if script else None)
    for node, q, z in (("Inside", inside, -1), ("Outside", outside, None)):
        if q:
            s.node(node, "Sprite2D", ".", z_index=z, position=spot(q["x"], q["y"]), texture=s.texture(q["picture"], q.get("normal")), centered="false")
    if walls:
        s.node("Walls", "StaticBody2D", ".")
        s.shapes("Walls", walls)
    if outside and rooms:
        s.node("Indoors", "Area2D", ".")
        s.shapes("Indoors", [(p, "solid") for p in rooms])
    return s.scene()


def ground_scene(title, picture, normal, w, h, crisp):
    """A patch of repeating ground. Its corners can be moved in Godot to give it any shape."""
    s = Scene(RES)
    s.node(title, "Polygon2D", z_index=-10, texture_repeat=2, **_look(crisp), texture=s.texture(picture, normal), polygon=f"PackedVector2Array(0, 0, {w}, 0, {w}, {h}, 0, {h})")
    return s.scene()


def decal_scene(title, picture, normal, offset, crisp):
    s = Scene(RES)
    s.node(title, "Sprite2D", z_index=-5, **_look(crisp), texture=s.texture(picture, normal), offset=spot(*offset))
    return s.scene()


def tileset(atlas, normal, tw, th, tiles, terrains, corners, solid):
    """A TileSet for TileMapLayer. tiles: [(column, row, terrain or None, {neighbour: terrain})]"""
    s = Scene()
    src = f"texture = {s.texture(atlas, normal)}\ntexture_region_size = Vector2i({tw}, {th})"
    a, b, c, d = -tw // 2, -th // 2, tw - tw // 2, th - th // 2
    for col, row, terrain, near in tiles:
        k = f"\n{col}:{row}/0"
        src += f"{k} = 0"
        if terrain is not None:
            src += f"{k}/terrain_set = 0{k}/terrain = {terrain}" + "".join(f"{k}/terrains_peering_bit/{n} = {v}" for n, v in near.items())
        if solid:
            src += f"{k}/physics_layer_0/polygon_0/points = PackedVector2Array({a}, {b}, {c}, {b}, {c}, {d}, {a}, {d})"
    out = f"tile_size = Vector2i({tw}, {th})\n"
    if solid:
        out += "physics_layer_0/collision_layer = 1\n"
    if terrains:
        out += f"terrain_set_0/mode = {1 if corners else 2}\n"
        for i, (n, rgb) in enumerate(terrains):
            out += f'terrain_set_0/terrain_{i}/name = "{word(n)}"\nterrain_set_0/terrain_{i}/color = Color({rgb[0]:.3f}, {rgb[1]:.3f}, {rgb[2]:.3f}, 1)\n'
    return s.resource("TileSet", out + f"sources/0 = {s.part('TileSetAtlasSource', src)}\n")


def tile_scene(title, tiles, crisp):
    """An empty layer to paint on. What you paint is saved in your own level."""
    s = Scene(RES)
    s.node(title, "TileMapLayer", z_index=-10, **_look(crisp), tile_set=s.link("TileSet", tiles))
    return s.scene()


# ---------------------------------------------------------------- team colors
SHADER = """shader_type canvas_item;
// Team colors for every picture from Studio Tools. The team map sits in the picture's specular slot.
// Red = which team color (1 to 8), +16 for the Blended look, +32 for the Smooth look. Green = shade, dark to light.
// Blue = how many shades the picture was made with, or for Smooth how much of the pixel is team color.
uniform vec4 colors[128] : source_color;
uniform vec4 first[8] : source_color;
uniform int counts[8];
uniform vec4 probe : source_color = vec4(.5, .5, .5, 1.);
varying vec4 tint;

vec3 lin(vec3 c) { return probe.r < .4 ? c : mix(pow((c + .055) / 1.055, vec3(2.4)), c / 12.92, vec3(lessThanEqual(c, vec3(.04045)))); }
vec3 back(vec3 c) { c = max(c, vec3(0.)); return probe.r < .4 ? c : mix(1.055 * pow(c, vec3(1. / 2.4)) - .055, c * 12.92, vec3(lessThanEqual(c, vec3(.0031308)))); }
vec3 oklab(vec3 c) {
	c = lin(c);
	vec3 m = pow(vec3(dot(c, vec3(.4122214708, .5363325363, .0514459929)), dot(c, vec3(.2119034982, .6806995451, .1073969566)), dot(c, vec3(.0883024619, .2817188376, .6299787005))), vec3(1. / 3.));
	return vec3(dot(m, vec3(.2104542553, .7936177850, -.0040720468)), dot(m, vec3(1.9779984951, -2.4285922050, .4505937099)), dot(m, vec3(.0259040371, .7827717662, -.8086757660)));
}
vec3 from_oklab(vec3 l) {
	vec3 m = vec3(l.x + .3963377774 * l.y + .2158037573 * l.z, l.x - .1055613458 * l.y - .0638541728 * l.z, l.x - .0894841775 * l.y - 1.2914855480 * l.z);
	m = m * m * m;
	return back(vec3(dot(m, vec3(4.0767416621, -3.3077115913, .2309699292)), dot(m, vec3(-1.2684380046, 2.6097574011, -.3413193965)), dot(m, vec3(-.0041960863, -.7034186147, 1.7076147010))));
}

vec3 swap(ivec4 t, vec3 c) {
	int slot = (t.r & 15) - 1;
	if (slot < 0 || counts[slot] < 1) return c;              // not a team part, or this team has no color for it
	int at = slot * 16, last = counts[slot] - 1;
	float shade = float(t.g) / 255.;
	if ((t.r & 32) > 0) {
		float s = shade <= .04045 ? shade / 12.92 : pow((shade + .055) / 1.055, 2.4);
		float much = s * 2. * float(t.b) / 255.;             // take the first team's color out, put the new one in
		return back(max(lin(c) - lin(first[slot].rgb) * much, vec3(0.)) + lin(colors[at + int(roundEven(float(last) * .6))].rgb) * much);
	}
	if ((t.r & 16) > 0) {
		float x = shade * float(last);
		int i = min(int(x), max(last - 1, 0));
		return from_oklab(mix(oklab(colors[at + i].rgb), oklab(colors[at + min(i + 1, last)].rgb), x - float(i)));
	}
	if (t.b < 2) return colors[at + int(roundEven(shade * float(last)))].rgb;
	return colors[at + int(roundEven(round(shade * float(t.b - 1)) * float(last) / float(t.b - 1)))].rgb;
}

void vertex() { tint = COLOR; }

void fragment() {
	ivec2 size = textureSize(TEXTURE, 0);
	vec2 p = UV * vec2(size);
	ivec2 here = clamp(ivec2(p), ivec2(0), size - 1);
	vec4 seen = texture(TEXTURE, UV), c = texelFetch(TEXTURE, here, 0);
	if (all(lessThan(abs(seen - c), vec4(.002)))) {          // hard pixels
		COLOR.rgb = swap(ivec4(round(texelFetch(SPECULAR_SHININESS_TEXTURE, here, 0) * 255.)), c.rgb) * tint.rgb;
	} else {                                                 // soft filter: swap first, blend second, so the numbers in the team map never mix
		ivec2 a = ivec2(floor(p - .5));
		vec2 f = fract(p - .5);
		vec3 total = vec3(0.);
		for (int i = 0; i < 4; i++) {
			ivec2 at = clamp(a + ivec2(i & 1, i >> 1), ivec2(0), size - 1);
			vec3 one = swap(ivec4(round(texelFetch(SPECULAR_SHININESS_TEXTURE, at, 0) * 255.)), texelFetch(TEXTURE, at, 0).rgb);
			total += one * ((i & 1) == 1 ? f.x : 1. - f.x) * ((i >> 1) == 1 ? f.y : 1. - f.y);
		}
		COLOR.rgb = total * tint.rgb;
	}
}
"""


def _colors(rows):
    return "PackedColorArray(" + ", ".join(", ".join("%.9g" % (v / 255) for v in c) + ", 1" for c in rows) + ")"


def team_material(ramps, first):
    """ramps: {number: colors} of this team. first: the same for the team the pictures were made with."""
    colors, counts, mids = [], [], []
    for i in range(1, style.MAX_TEAM + 1):
        r = [tuple(c) for c in ramps.get(i) or []]
        r = pixels.resample(r, 16).tolist() if len(r) > 16 else r
        counts.append(len(r))
        colors += r + [(0, 0, 0)] * (16 - len(r))
        mids.append(pixels.resample(first[i], 1)[0] if first.get(i) else (0, 0, 0))
    s = Scene()
    return s.resource("ShaderMaterial", f"shader = {s.link('Shader', 'team_colors.gdshader')}\nshader_parameter/colors = {_colors(colors)}\n"
                      f"shader_parameter/counts = PackedInt32Array({', '.join(map(str, counts))})\nshader_parameter/first = {_colors(mids)}\n")


def team_files(folder, name, teams, first):
    """Writes the shader, and one material for each team. teams: [(name, {number: colors})]. Returns [(name in Godot, file)]."""
    folder.text(RES + "team_colors.gdshader", SHADER)
    out, files = [], set()
    for t, ramps in teams:
        t = re.sub(r'[",:\\\s]+', " ", t).strip() or "Team"         # these characters would split Godot's list
        while t.lower() in {x.lower() for x, _ in out}:
            t += " 2"
        file = f"{name}_team_{style.safe(t).replace(' ', '_')}.tres"
        while file.lower() in files:
            file = file[:-5] + "_2.tres"
        files.add(file.lower())
        folder.text(RES + file, team_material(ramps, first))
        out.append((t, file))
    return out


def finished(folder):
    """[(main folder, data file)] of every character and object with a scene, in this folder and the ones inside it."""
    out = []
    for at, inside, files in os.walk(folder):
        inside[:] = sorted(d for d in inside if not d.startswith(".") and d not in ("my_edits", "unfinished", EXTRA[:-1]))
        if os.path.basename(at) == RES[:-1]:
            out += [(os.path.dirname(at), f) for f in sorted(files) if f.endswith(("_sprite_data.json", "_object_data.json"))]
    return out


def update_teams(folder, teams):
    """Puts these teams into every finished scene with a Team choice, without rendering. Returns (how many, how many need a new render)."""
    done = left = 0
    for base, name in finished(folder):
        F = Folder(base, True, name)
        data, colors = dict(F.old), F.old.get("team_colors") or {}
        if not (data.get("godot") or {}).get("team_choice"):
            left += bool(colors)
            continue
        back_up(base, [f for f in edited(base, name, True) if f.endswith((".gd", ".gdshader")) or is_team_file(f)])
        first = {i + 1: palette_io.hexes(" ".join(c)) for i, c in enumerate(colors["made_with"])}
        colors["teams"] = team_table(teams, len(first))
        helper(F, data, teams, first)
        F.finish(data, is_team_file, ())
        done += 1
    return done, left


def is_team_file(f):
    return "_team_" in f and f.endswith(".tres")


def is_text_file(f):
    """Scripts, animations and team colors: useless once the scene is made without them."""
    return f.startswith(RES) and f.endswith((".gd", ".gdshader", ".tres"))


def team_table(teams, count):
    return {t: [[palette_io.to_hex(c) for c in ramps.get(i + 1) or []] for i in range(count)] for t, ramps in teams}


# ---------------------------------------------------------------- helper scripts
def helper(F, data, teams, first):
    """Writes the script of a character or object, with the materials for its Team choice. teams: [(name, {number: colors})], or nothing."""
    title = data["name"].replace(" ", "_")
    made = team_files(F, title, teams, first) if teams else []
    if data["format"] == "studio_object":
        text = object_script(made)
    else:
        side = data["view"] == "side"
        dirs = data["direction_names"] if side or len(data["direction_names"]) > 1 else []
        text = character_script(title, dirs, data["ground_scale_y"], side, made, "shadow" in data, list(data["animations"]))
    F.text(RES + title + ".gd", text)
    return title + ".gd"


MADE = "## Made by Studio Tools. Every render replaces this file, so keep your own code in your own scene.\n"


def _team_choice(teams, then):
    return ("const TEAMS := {\n" + "".join(f'\t"{t}": preload("{f}"),\n' for t, f in teams) + "}\n\n## The team colors to show.\n"
            f"@export_enum({', '.join(f'{chr(34)}{t}{chr(34)}' for t, _ in teams)}) var team := \"{teams[0][0]}\":\n\tset(value):\n\t\tteam = value\n\t\t{then}\n\n")


SHADOW = '''

func _move_shadow() -> void:
	var shadow := get_node_or_null("Shadow") as AnimatedSprite2D
	if shadow:
		shadow.animation = animation
		shadow.frame = frame
'''
TURN = '''## Plays an animation, turned toward a direction such as your character's velocity.
## Without a direction it keeps facing the way it did.
func play_toward(action: StringName, direction := Vector2.ZERO) -> void:
'''
KEEP_STEP = '''	var wanted := _full_name(action)
	if wanted == animation and is_playing():
		return
	var step := frame
	var part := frame_progress
	play(wanted)
	if turning:                                 # turning around doesn't restart the step
		set_frame_and_progress(step, part)


func _full_name(action: StringName) -> StringName:
	return StringName("%s_%s" % [action, '''


def character_script(title, dirs, ground, side, teams, shadow, actions):
    """dirs: the names of the directions, or nothing when the animations have no direction in their name."""
    example, me = next((a for a in actions if "walk" in a.lower()), actions[0]), node_name(title)
    me = "$" + me if re.fullmatch(r"[^\W\d]\w*", me) else f'$"{me}"'
    out = ("@tool\n" if teams else "") + "extends AnimatedSprite2D\n" + MADE
    out += f'## In your player\'s script, inside _physics_process():  {me}.play_toward("{word(example)}", velocity)\n'
    out += "## Animations: " + ", ".join(word(a) for a in actions) + "\n\n"
    if teams:
        out += _team_choice(teams, "material = TEAMS.get(team)")
    if side and len(dirs) > 1:
        out += "var _side := &\"right\"\n"
        play = TURN + '''	var turning := is_playing() and animation == _full_name(action)
	if direction.x != 0.0:
		_side = &"left" if direction.x < 0.0 else &"right"
''' + KEEP_STEP + "_side])\n"
    elif side:
        play = TURN + '''	if direction.x != 0.0 and (direction.x < 0.0) != flip_h:
		flip_h = not flip_h
		offset.x = -offset.x
''' + ("\t\t$Shadow.flip_h = flip_h\n\t\t$Shadow.offset.x = -$Shadow.offset.x\n" if shadow else "") + '''	var wanted := StringName(action + "_right")
	if wanted != animation or not is_playing():
		play(wanted)
'''
    elif len(dirs) > 1:
        out += "const FACING: Array[StringName] = [" + ", ".join(f'&"{d}"' for d in dirs) + "]\n"
        out += "## The tilted camera shows the floor this much flatter. Needed to turn a movement into the right direction.\n"
        out += f"const FLOOR_HEIGHT := {max(ground, .01):.6f}\n\nvar _facing := 0\n"
        play = TURN + '''	var turning := is_playing() and animation == _full_name(action)
	if direction != Vector2.ZERO:
		var turn := atan2(direction.x, direction.y / FLOOR_HEIGHT) / TAU
		_facing = posmod(roundi(turn * FACING.size()), FACING.size())
''' + KEEP_STEP + "FACING[_facing]])\n"
    else:
        play = '''## Plays an animation. This character looks the same from every side, so the direction doesn't matter.
func play_toward(action: StringName, _direction := Vector2.ZERO) -> void:
	if action != animation or not is_playing():
		play(action)
'''
    if teams:
        out += '''

func _validate_property(property: Dictionary) -> void:
	if property.name == "material":             # comes from the team, so your own scenes never link into this folder
		property.usage = PROPERTY_USAGE_NONE
'''
    if teams or shadow:
        out += "\n\nfunc _ready() -> void:\n" + ("\tmaterial = TEAMS.get(team)\n" if teams else "")
        out += "\tanimation_changed.connect(_move_shadow)\n\tframe_changed.connect(_move_shadow)\n\t_move_shadow()\n" if shadow else ""
    return re.sub(r"\n{4,}", "\n\n\n", out + "\n\n" + play + (SHADOW if shadow else ""))


def object_script(teams):
    return "@tool\nextends Node2D\n" + MADE + "\n" + _team_choice(teams, "_show_team()") + '''
func _ready() -> void:
	_show_team()


func _show_team() -> void:
	if is_node_ready():
		$Picture.material = TEAMS.get(team)
'''


ROOF = "extends Node2D\n" + MADE + '''## Fades the roof and front walls away while a player is inside.

## Who opens the roof. Add your player to this group: select it, then Node > Groups.
## As long as nothing is in the group, every CharacterBody2D counts as a player.
@export var player_group: StringName = &"player"
## Seconds the roof takes to fade.
@export var fade_time := 0.25
## How much of the roof stays visible while a player is inside. 0 = nothing.
@export_range(0.0, 1.0) var visible_inside := 0.0

var _players := 0
var _tween: Tween


func _ready() -> void:
	$Indoors.body_entered.connect(_on_body.bind(1))
	$Indoors.body_exited.connect(_on_body.bind(-1))


func _is_player(body: Node) -> bool:
	if get_tree().get_first_node_in_group(player_group):
		return body.is_in_group(player_group)
	return body is CharacterBody2D


func _on_body(body: Node, change: int) -> void:
	if not is_inside_tree() or not _is_player(body):
		return
	_players = maxi(_players + change, 0)
	if _tween:
		_tween.kill()
	_tween = create_tween()
	_tween.tween_property($Outside, "modulate:a", visible_inside if _players > 0 else 1.0, fade_time)
'''
