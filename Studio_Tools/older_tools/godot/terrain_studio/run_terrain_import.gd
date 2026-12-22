@tool
extends EditorScript
## Turn Terrain Studio output into Godot resources.
## 1. Copy the Terrain Studio output folder (PNGs + JSON) into your project.
## 2. Set JSON_PATH below to one <name>_terrain_data.json / <name>_icon_data.json, or to a
##    folder: every *_terrain_data.json and *_icon_data.json in that folder is built.
## 3. Open this script in the Script editor and use File > Run (Ctrl+Shift+X).
## Ground -> a preview scene with TerrainGround patches, props/decals/buildings/rooms -> .tscn
## scenes, icons -> UIIcon scenes, floor tiles -> a TileSet. All saved next to the JSON.
## Running again rebuilds them.

const JSON_PATH := "res://terrain/props"

const Builder := preload("terrain_studio_builder.gd")


func _run() -> void:
	var paths := PackedStringArray()
	if DirAccess.dir_exists_absolute(JSON_PATH):
		for f in DirAccess.get_files_at(JSON_PATH):
			if f.ends_with("_terrain_data.json") or f.ends_with("_icon_data.json"):
				paths.append(JSON_PATH.path_join(f))
		if paths.is_empty():
			push_error("Terrain Studio: no *_terrain_data.json or *_icon_data.json files in %s" % JSON_PATH)
	else:
		paths.append(JSON_PATH)
	for path in paths:
		var out: String = Builder.build(path)
		if out != "":
			print("Terrain Studio: made ", out)
	EditorInterface.get_resource_filesystem().scan()
