@tool
class_name UIIcon
extends TextureRect
## An icon made by Icon Studio. Use it anywhere in your UI like a TextureRect.
## If the icon has animations, it plays them: set Animation, or call play("Hop").

## name -> {"texture": Texture2D, "frames": int, "fps": float, "loop": bool}. Filled in by the import script.
@export var animations: Dictionary = {}

## Which animation to show (e.g. "Static Pose").
@export var animation: String = "":
	set(value):
		animation = value
		_frame = 0
		_time = 0.0
		_show()

## Play the animation (off = hold the current frame).
@export var playing: bool = true

var _frame := 0
var _time := 0.0
var _atlas := AtlasTexture.new()


func _ready() -> void:
	texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	if animation == "" and not animations.is_empty():
		animation = str(animations.keys()[0])
	_show()


## Start an animation from its first frame.
func play(anim_name: String) -> void:
	playing = true
	animation = anim_name


func _process(delta: float) -> void:
	if not playing or not animations.has(animation):
		return
	var a: Dictionary = animations[animation]
	var n := int(a.get("frames", 1))
	if n <= 1:
		return
	_time += delta
	var step := 1.0 / maxf(float(a.get("fps", 12.0)), 0.01)
	var changed := false
	while _time >= step:
		_time -= step
		changed = true
		if _frame + 1 < n:
			_frame += 1
		elif bool(a.get("loop", true)):
			_frame = 0
	if changed:
		_show()


func _show() -> void:
	if not animations.has(animation):
		return
	var a: Dictionary = animations[animation]
	var tex: Texture2D = a.get("texture")
	if tex == null:
		return
	var n := maxi(int(a.get("frames", 1)), 1)
	var fw := float(tex.get_width()) / float(n)
	_atlas.atlas = tex
	_atlas.region = Rect2(fw * _frame, 0.0, fw, float(tex.get_height()))
	texture = _atlas
