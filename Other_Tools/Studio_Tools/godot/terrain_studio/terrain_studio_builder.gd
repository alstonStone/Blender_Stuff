# Terrain Studio -> Godot builder (Godot 4.3+).
# Reads a <name>_terrain_data.json written by Terrain Studio and makes:
#   ground    -> <name>_ground_preview.tscn  (one TerrainGround patch per ground texture)
#   prop      -> <name>.tscn          (sprite, view switching, collision outline)
#   decal     -> <name>.tscn          (flat sprite drawn under characters)
#   floor     -> <name>_tileset.tres  (atlas, plus a corner terrain set for blend/hand-made tiles)
#   building  -> <name>.tscn          (Y-sorted layers, view switching, collision, roof hiding)
#   room      -> <name>.tscn
#   icon      -> <name>_icon.tscn    (UIIcon: a TextureRect that plays the icon's animations)
# Used by run_terrain_import.gd (File > Run in the Script editor).

const BUILDING_SCRIPT := preload("terrain_building.gd")
const GROUND_SCRIPT := preload("terrain_ground.gd")
const ICON_SCRIPT := preload("ui_icon.gd")

static func build(json_path: String) -> String:
	var text := FileAccess.get_file_as_string(json_path)
	if text.is_empty():
		push_error("Terrain Studio: can't read %s" % json_path)
		return ""
	var d = JSON.parse_string(text)
	if typeof(d) != TYPE_DICTIONARY or not d.has("type"):
		push_error("Terrain Studio: %s is not a Terrain Studio JSON file" % json_path)
		return ""
	var dir := json_path.get_base_dir()
	if d["type"] == "floor":
		return build_floor(d, dir)
	if d["type"] == "ground":
		return build_ground(d, dir)
	if d["type"] == "icon":
		return build_icon(d, dir)
	return build_building(d, dir)


static func build_icon(d: Dictionary, dir: String) -> String:
	var root := TextureRect.new()
	root.set_script(ICON_SCRIPT)
	root.name = str(d["sprite"]).to_pascal_case() + "Icon"
	root.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	root.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	var anims := {}
	var first := ""
	for anim_name in d["animations"]:
		var a: Dictionary = d["animations"][anim_name]
		var tex: Texture2D = load(dir.path_join(a["sheet"]))
		if tex == null:
			push_error("Terrain Studio: can't load %s. Let Godot finish importing the PNGs, then run again." % a["sheet"])
			root.free()
			return ""
		anims[anim_name] = {"texture": tex, "frames": int(a["frames"]), "fps": float(a["fps"]),
				"loop": bool(a["loop"])}
		if first == "":
			first = anim_name
	root.set("animations", anims)
	root.set("animation", first)
	var packed := PackedScene.new()
	var err := packed.pack(root)
	root.free()
	if err != OK:
		push_error("Terrain Studio: could not pack the icon (error %d)" % err)
		return ""
	var out := dir.path_join("%s_icon.tscn" % d["sprite"])
	err = ResourceSaver.save(packed, out)
	if err != OK:
		push_error("Terrain Studio: could not save %s (error %d)" % [out, err])
		return ""
	return out


static func build_ground(d: Dictionary, dir: String) -> String:
	# A preview scene: one square TerrainGround patch (2 x 2 repeats) per ground texture.
	var root := Node2D.new()
	root.name = (str(d["sprite"]) + "_ground_preview").to_pascal_case()
	var x := 0.0
	for g in d["grounds"]:
		var tex: Texture2D = load(dir.path_join(g["texture"]))
		if tex == null:
			push_error("Terrain Studio: can't load %s. Let Godot finish importing the PNGs, then run again." % g["texture"])
			root.free()
			return ""
		var patch := Polygon2D.new()
		patch.set_script(GROUND_SCRIPT)
		patch.name = str(g["name"])
		patch.color = Color(1, 1, 1, 0)
		patch.set("ground_texture", tex)
		var w := float(g["width_px"]) * 2.0
		var h := float(g["height_px"]) * 2.0
		patch.polygon = PackedVector2Array([Vector2(x, 0), Vector2(x + w, 0), Vector2(x + w, h), Vector2(x, h)])
		root.add_child(patch)
		patch.owner = root
		x += w + 64.0
	var packed := PackedScene.new()
	var err := packed.pack(root)
	root.free()
	if err != OK:
		push_error("Terrain Studio: could not pack the ground preview (error %d)" % err)
		return ""
	var out := dir.path_join("%s_ground_preview.tscn" % d["sprite"])
	err = ResourceSaver.save(packed, out)
	if err != OK:
		push_error("Terrain Studio: could not save %s (error %d)" % [out, err])
		return ""
	return out


static func _corner_terrain(v: String) -> int:
	return 1 if v == "B" else 0


static func build_floor(d: Dictionary, dir: String) -> String:
	var size := Vector2i(int(d["tile_width"]), int(d["tile_height"]))
	var ts := TileSet.new()
	ts.tile_size = size
	var has_terrain: bool = d.has("terrains")
	if has_terrain:
		ts.add_terrain_set()
		ts.set_terrain_set_mode(0, TileSet.TERRAIN_MODE_MATCH_CORNERS)
		ts.add_terrain(0)
		ts.set_terrain_name(0, 0, str(d["terrains"]["A"]))
		ts.set_terrain_color(0, 0, Color(0.3, 0.7, 0.3))
		ts.add_terrain(0)
		ts.set_terrain_name(0, 1, str(d["terrains"]["B"]))
		ts.set_terrain_color(0, 1, Color(0.7, 0.5, 0.25))

	var src := TileSetAtlasSource.new()
	src.texture = load(dir.path_join(d["atlas"]))
	if src.texture == null:
		push_error("Terrain Studio: can't load %s. Let Godot finish importing the PNGs, then run again." % d["atlas"])
		return ""
	src.texture_region_size = size
	ts.add_source(src)

	for t in d["tiles"]:
		var coords := Vector2i(int(t["column"]), int(t["row"]))
		src.create_tile(coords)
		if not (has_terrain and t.has("corners")):
			continue
		var td: TileData = src.get_tile_data(coords, 0)
		var c: Dictionary = t["corners"]
		var b_count := 0
		for k in ["NW", "NE", "SE", "SW"]:
			if c[k] == "B":
				b_count += 1
		td.terrain_set = 0
		td.terrain = 1 if b_count >= 2 else 0
		td.set_terrain_peering_bit(TileSet.CELL_NEIGHBOR_TOP_LEFT_CORNER, _corner_terrain(c["NW"]))
		td.set_terrain_peering_bit(TileSet.CELL_NEIGHBOR_TOP_RIGHT_CORNER, _corner_terrain(c["NE"]))
		td.set_terrain_peering_bit(TileSet.CELL_NEIGHBOR_BOTTOM_RIGHT_CORNER, _corner_terrain(c["SE"]))
		td.set_terrain_peering_bit(TileSet.CELL_NEIGHBOR_BOTTOM_LEFT_CORNER, _corner_terrain(c["SW"]))

	var out := dir.path_join("%s_tileset.tres" % d["sprite"])
	var err := ResourceSaver.save(ts, out)
	if err != OK:
		push_error("Terrain Studio: could not save %s (error %d)" % [out, err])
		return ""
	return out


static func _vec(a) -> Vector2:
	return Vector2(float(a[0]), float(a[1]))


static func _poly(points) -> PackedVector2Array:
	var p := PackedVector2Array()
	for pt in points:
		p.append(_vec(pt))
	return p


static func build_building(d: Dictionary, dir: String) -> String:
	var root := Node2D.new()
	root.name = str(d["sprite"]).to_pascal_case()
	root.set_script(BUILDING_SCRIPT)
	root.y_sort_enabled = true

	var views: Array = d["views"]
	var order: Array = d["layer_draw_order"]
	var positions := {}
	var offsets := {}
	for layer_name in order:
		var L: Dictionary = d["layers"][layer_name]
		var s := Sprite2D.new()
		s.name = layer_name
		s.texture = load(dir.path_join(L["sheet"]))
		if s.texture == null:
			push_error("Terrain Studio: can't load %s. Let Godot finish importing the PNGs, then run again." % L["sheet"])
			s.free()
			root.free()
			return ""
		s.centered = false
		s.vframes = views.size()
		s.z_index = int(L["z_index"])
		s.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
		var pos := []
		var off := []
		for v in L["per_view"]:
			pos.append(_vec(v["position"]))
			off.append(_vec(v["offset"]))
		positions[layer_name] = pos
		offsets[layer_name] = off
		root.add_child(s)
		s.owner = root

	var footprints := []
	for v in d["per_view"]:
		footprints.append(_poly(v["footprint"]))

	var enterable: bool = d.get("enterable", false)
	var collision: String = str(d.get("collision", "area" if enterable else "rect"))
	if collision == "none":
		pass
	elif enterable:
		# Players walk inside: an area that hides the roof and fades the front walls.
		# Wall collision is yours to add (doors depend on your design).
		var area := Area2D.new()
		area.name = "Inside"
		var shape := CollisionPolygon2D.new()
		shape.name = "Shape"
		area.add_child(shape)
		root.add_child(area)
		area.owner = root
		shape.owner = root
	else:
		var body := StaticBody2D.new()
		body.name = "Collision"
		var shape := CollisionPolygon2D.new()
		shape.name = "Shape"
		body.add_child(shape)
		root.add_child(body)
		body.owner = root
		shape.owner = root

	root.set("view_names", PackedStringArray(views))
	root.set("layer_names", PackedStringArray(order))
	root.set("layer_positions", positions)
	root.set("layer_offsets", offsets)
	root.set("footprints", footprints)
	root.set("enterable", enterable)
	root.set("view", 0)

	var packed := PackedScene.new()
	var err := packed.pack(root)
	root.free()
	if err != OK:
		push_error("Terrain Studio: could not pack the scene (error %d)" % err)
		return ""
	var out := dir.path_join("%s.tscn" % d["sprite"])
	err = ResourceSaver.save(packed, out)
	if err != OK:
		push_error("Terrain Studio: could not save %s (error %d)" % [out, err])
		return ""
	return out
