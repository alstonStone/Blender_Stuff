@tool
class_name TerrainGround
extends Polygon2D
## A free-form patch of repeating ground (grass, dirt, stone...).
## Draw its shape with the Polygon2D point tools: select the node, then use the
## buttons at the top of the 2D view (Create Points, Edit Points). Click to add corners,
## click the first point again to close the shape.
## The texture stays lined up with the world, so a shape can be any size and angle and
## two patches of the same ground always match. Stack patches with Z Index.

## The repeating texture from Terrain Studio (e.g. Grass.png).
@export var ground_texture: Texture2D:
	set(value):
		ground_texture = value
		queue_redraw()

## How far the edge wobbles in and out, in pixels. 0 = straight edges.
@export_range(0.0, 64.0, 0.5) var edge_wobble: float = 4.0:
	set(value):
		edge_wobble = value
		queue_redraw()

## Distance between bumps along the edge, in pixels. Smaller = more jagged.
@export_range(2.0, 256.0, 1.0) var wobble_size: float = 24.0:
	set(value):
		wobble_size = value
		queue_redraw()

## Change this number to get a different wobble pattern.
@export var wobble_seed: int = 0:
	set(value):
		wobble_seed = value
		queue_redraw()

## Snap the edge to whole pixels, for crisp pixel-art edges.
@export var pixel_snap: bool = true:
	set(value):
		pixel_snap = value
		queue_redraw()

var _last_key := ""


func _ready() -> void:
	# Polygon2D's own drawing is hidden; this script draws the textured, wobbly shape.
	color = Color(1, 1, 1, 0)
	texture = null
	texture_repeat = CanvasItem.TEXTURE_REPEAT_ENABLED
	texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	set_notify_transform(true)
	queue_redraw()


func _notification(what: int) -> void:
	if what == NOTIFICATION_TRANSFORM_CHANGED:
		queue_redraw()


func _process(_delta: float) -> void:
	# In the editor, redraw while you edit the points.
	if not Engine.is_editor_hint():
		set_process(false)
		return
	var key := var_to_str(polygon)
	if key != _last_key:
		_last_key = key
		queue_redraw()


func _draw() -> void:
	if ground_texture == null or polygon.size() < 3:
		return
	var pts := _edge_points()
	if Geometry2D.triangulate_polygon(pts).is_empty():
		pts = polygon
		if Geometry2D.triangulate_polygon(pts).is_empty():
			return
	var gt := get_global_transform()
	var tex_size := ground_texture.get_size()
	var uvs := PackedVector2Array()
	uvs.resize(pts.size())
	for i in pts.size():
		uvs[i] = (gt * pts[i]) / tex_size
	draw_colored_polygon(pts, Color.WHITE, uvs, ground_texture)


func _edge_points() -> PackedVector2Array:
	var out := PackedVector2Array()
	var n := polygon.size()
	var gt := get_global_transform()
	var inv := gt.affine_inverse()
	for i in n:
		var a: Vector2 = polygon[i]
		var b: Vector2 = polygon[(i + 1) % n]
		var edge := b - a
		var length := edge.length()
		if length < 0.001:
			continue
		var normal := Vector2(edge.y, -edge.x) / length
		var steps := maxi(1, int(ceil(length / maxf(wobble_size * 0.5, 1.0))))
		for s in steps:
			var t := float(s) / float(steps)
			var p := a.lerp(b, t)
			if edge_wobble > 0.0:
				# no wobble right at the corners, so corners stay where you put them
				var fade := clampf(minf(t, 1.0 - t) * length / wobble_size * 2.0, 0.0, 1.0)
				var world := gt * p
				p += normal * edge_wobble * fade * _noise(world / wobble_size)
			if pixel_snap:
				p = inv * (gt * p).round()
			out.append(p)
	return out


func _hash(x: int, y: int) -> float:
	var h := hash(Vector3i(x, y, wobble_seed))
	return float(h & 0xFFFF) / 32767.5 - 1.0


func _noise(v: Vector2) -> float:
	var x0 := floori(v.x)
	var y0 := floori(v.y)
	var fx := v.x - float(x0)
	var fy := v.y - float(y0)
	fx = fx * fx * (3.0 - 2.0 * fx)
	fy = fy * fy * (3.0 - 2.0 * fy)
	var top := lerpf(_hash(x0, y0), _hash(x0 + 1, y0), fx)
	var bottom := lerpf(_hash(x0, y0 + 1), _hash(x0 + 1, y0 + 1), fx)
	return lerpf(top, bottom, fy)
