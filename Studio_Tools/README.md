# Studio Tools 3.0

Built and tested for **Blender 5.0.1** and **Godot 4.8**.

| In this folder | What it is |
| - | - |
| `studio_tools-3.0.0.zip` | The Blender add-on: **Style**, **Palette** and **Sprites** tabs. Don't unzip it |
| `examples/` | A small knight and a game style to try first |
| `gif_maker/` | Your GIF Maker, unchanged. It reads the new sheets |
| `older_tools/` | Terrain Studio, Icon Studio and their Godot scripts. Keep using them until the new versions replace them |
| `addon_source/` | The add-on's code, for reference only |

The old `sprite_studio.py` is replaced by this add-on.


## 1. Install (once)

1. In Blender, open **Edit > Preferences > Get Extensions**.
2. Click the small arrow at the top right and choose **Install from Disk**.
3. Pick `studio_tools-3.0.0.zip`.
4. In the 3D View, press **N**. You now have the **Style**, **Palette** and **Sprites** tabs, in every file you open.

Drag the left edge of that side panel to make it wider. It is easier to read.

To update later, install the newer zip the same way.


## 2. Try the example (5 minutes)

1. Open `examples/Example_Knight.blend`.
2. In the **Style** tab, choose **Open Game Style** and pick `examples/art_style.json`.
3. In the **Sprites** tab, press **Read Model**. The animations and materials appear.
4. Under **3. Colors**, click the arrow beside *Tunic* and choose **Team Color 1**. Do the same for *Cape*.
5. Under **5. Render**, press **Preview**. A sprite appears in the panel.
6. Press **Render Sprite Sheets**. The files go to `examples/sprites/Example_Knight`.


## 3. Start your own game

1. **Style** tab > **New Game Style**. Save `art_style.json` in your **Godot project folder**.
2. Choose Top-Down or Side View, the pixels per meter and a look.
3. **Palette** tab: type hex values into a section's box and press Enter. You can paste a whole list at once.
4. Press **Save**. This stores the style, the palette and every tool's own settings.

After that, every Blender file you open picks up the same style. To switch games, use the menu beside Save.

When a style is loaded, every setting in every tab changes to match it. Settings in the box marked **Saved with the game** are part of the file too.


## 4. Make a sprite

| Step | What to do |
| - | - |
| 1. Model | Open your character and press **Read Model**, or use **Import a Model**. Choose a Collection to capture only part of the file |
| 2. Animations | Tick the ones you want. Choose Loop, Play Once or Back and Forth |
| 3. Colors | Leave a material empty to match it automatically, or pick a palette section. Click its arrow for team colors and brightness |
| 4. Files | Choose where to save. A folder inside your Godot project is best |
| 5. Render | **Check** measures everything, **Preview** shows one frame, **Render Sprite Sheets** makes the files. Esc stops it |

Your model isn't changed. The tool works in a temporary copy of the scene.

**Model rules:** 1 Blender unit is 1 meter. The front of the character faces you in front view (numpad 1).

**Modeling in gray:** give each part its own named material, then pick a palette section for each one.

**Eyes or other dark parts too light?** Lower that material's **Brightness**.


## 5. Use it in Godot

This part assumes you have never done it before.

1. Save your sprites inside the Godot project folder, or copy the whole sprite folder in. Switch to Godot and wait for the import to finish.
2. For crisp pixels: **Project > Project Settings > Rendering > Textures > Default Texture Filter > Nearest**.
3. Create a scene with a **CharacterBody2D**, and add an **AnimatedSprite2D** under it.
4. Drag `Knight_frames.tres` from the FileSystem dock onto the sprite's **Sprite Frames** setting.
5. Set the sprite's **Offset** to the numbers shown in Blender after rendering. They are also in the JSON file, under `offset`. The character's feet now stand on the node's position.
6. To make it walk, right-click the CharacterBody2D, choose **Attach Script**, and paste this in:

```gdscript
extends CharacterBody2D

const SPEED := 90.0
const DIRECTIONS := ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
const GROUND_SCALE_Y := 0.866025          # ground_scale_y in the JSON file

@onready var sprite: AnimatedSprite2D = $AnimatedSprite2D

func _physics_process(_delta: float) -> void:
	var input := Input.get_vector("ui_left", "ui_right", "ui_up", "ui_down")
	velocity = Vector2(input.x, input.y * GROUND_SCALE_Y) * SPEED
	move_and_slide()
	if input == Vector2.ZERO:
		sprite.pause()
	else:
		sprite.play("Walk_" + direction_name(velocity))

func direction_name(v: Vector2) -> String:
	var heading := atan2(v.x, v.y / GROUND_SCALE_Y)
	return DIRECTIONS[posmod(roundi(heading / (TAU / DIRECTIONS.size())), DIRECTIONS.size())]
```

This is for 8 directions, and an animation named *Walk*. The Godot add-on, which comes next, will do steps 4 to 6 for you. It will also turn on normal maps and team colors.

**Using Sprite2D instead?** Set Hframes and Vframes from the JSON. `frame = direction * frames + animation_frame`, and raising `frame` by one plays the animation, then the next direction.


## The files you get

| File | What it is |
| - | - |
| `Knight_Walk_sheet.png` | The sprite sheet |
| `Knight_Walk_normal_sheet.png` | Which way each pixel faces, for lights in Godot |
| `Knight_Walk_teammap_sheet.png` | Which pixels are team colors. Red = team color number, green = shade, blue = amount |
| `Knight_Walk_Blue_sheet.png` | A finished sheet for one team, if you ticked Sheet per Team |
| `Knight_Walk_shadow_sheet.png` | The ground shadow, if you ticked it. It has its own size and offset in the JSON |
| `Knight_Walk_preview.gif` | A quick look at the animation |
| `Knight_frames.tres` | Every animation and direction, ready for AnimatedSprite2D |
| `Knight_sprite_data.json` | Sizes, offsets, directions, speeds and team colors |

If you edit a sheet in Aseprite and render again, the tool warns you and copies your version to `my_edits` first.


## Not finished yet

- **Equipment layers** come in a later step.
- **Painted models** use Closest, or the brightness of the painting along one ramp. Splitting one painted texture into several ramps isn't built.
- **Fire and smoke** have not been tested. The Scene Timeline entry and glow backgrounds are there to try.
- **Shadows** in a level Side View aren't possible, because the camera can't see the ground.
