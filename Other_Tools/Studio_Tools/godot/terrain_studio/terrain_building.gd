@tool
extends Node2D
## A building or room made by Terrain Studio.
## Put it under a Node2D with Y Sort Enabled, next to your player, so the player
## walks in front of and behind the walls correctly.

## Which view to show (0 = the first in view_names, usually S).
@export var view: int = 0:
	set(value):
		view = maxi(value, 0)
		_apply_view()

## Players walk inside (roof and front walls hide when a player enters).
@export var enterable: bool = false
## Nodes in this group trigger the roof hiding.
@export var player_group: StringName = &"player"
## How see-through the front walls get while a player is inside (0 = gone).
@export_range(0.0, 1.0) var front_wall_alpha: float = 0.25
## Seconds the roof and walls take to fade.
@export var fade_time: float = 0.25

@export_group("Data from Terrain Studio")
@export var view_names: PackedStringArray
@export var layer_names: PackedStringArray
@export var layer_positions: Dictionary
@export var layer_offsets: Dictionary
@export var footprints: Array

var _inside := 0
var _tween: Tween


func _ready() -> void:
	_apply_view()
	if Engine.is_editor_hint():
		return
	var area := get_node_or_null("Inside") as Area2D
	if area:
		area.body_entered.connect(_on_body_entered)
		area.body_exited.connect(_on_body_exited)


## Show a view by name, e.g. set_view_name("E").
func set_view_name(view_name: String) -> void:
	var i := view_names.find(view_name)
	if i >= 0:
		view = i


func _apply_view() -> void:
	if get_child_count() == 0 or view >= view_names.size():
		return
	for layer_name in layer_names:
		var s := get_node_or_null(NodePath(layer_name)) as Sprite2D
		if s == null:
			continue
		if view < s.hframes * s.vframes:
			s.frame = view
		if layer_positions.has(layer_name) and view < layer_positions[layer_name].size():
			s.position = layer_positions[layer_name][view]
			s.offset = layer_offsets[layer_name][view]
	if view < footprints.size():
		for path in ["Collision/Shape", "Inside/Shape"]:
			var shape := get_node_or_null(path) as CollisionPolygon2D
			if shape:
				shape.polygon = footprints[view]


func _on_body_entered(body: Node) -> void:
	if body.is_in_group(player_group):
		_inside += 1
		_fade(true)


func _on_body_exited(body: Node) -> void:
	if body.is_in_group(player_group):
		_inside = maxi(_inside - 1, 0)
		if _inside == 0:
			_fade(false)


## Hide the roof and fade the front walls (true), or show them again (false).
func set_player_inside(inside: bool) -> void:
	_inside = 1 if inside else 0
	_fade(inside)


func _fade(inside: bool) -> void:
	var roof := get_node_or_null("roof") as CanvasItem
	var front := get_node_or_null("front_walls") as CanvasItem
	if roof == null and front == null:
		return
	if _tween:
		_tween.kill()
	_tween = create_tween().set_parallel(true)
	if roof:
		_tween.tween_property(roof, "modulate:a", 0.0 if inside else 1.0, fade_time)
	if front:
		_tween.tween_property(front, "modulate:a", front_wall_alpha if inside else 1.0, fade_time)
