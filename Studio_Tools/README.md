# Studio Tools 3.2.0

Built and tested for **Blender 5.0.1**, **5.3.1** and **Godot 4.8**.

| In this folder | What it is |
| - | - |
| `studio_tools-3.2.0.zip` | The Blender add-on: **Style**, **Palette** and **Capture** tabs. Don't unzip it |
| `examples/` | A small knight and a game style to try first |
| `gif_maker/` | The GIF Maker, updated for this version |
| `older_tools/` | Terrain Studio, for textures, decals and tiles. Version 3.3 replaces it |
| `addon_source/` | The add-on's code, for reference only |


## New in 3.2

- The **Sprites** tab is now **Capture**. Its menu at the top asks what you are capturing: a character, an object, a map or an icon.
- **Maps of any size** render in small pieces, so a large place can't crash Blender.
- **Every team** can be saved from one render. **Show Team** switches the preview.
- **No more list of old styles.** Nothing loads by itself. Use **Load Style** or **Create New Style**.
- **Remove Model** clears the model you imported.
- Sheets carry their layout inside the PNG, so the GIF Maker reads them anywhere.

**One change in file names:** with *Sheet per Team* on, each sheet has its team's name, such as `Knight_Walk_Red_sheet.png`. The extra sheet without a team name is no longer made.


## 1. Install or update

1. In Blender, open **Edit > Preferences > Get Extensions**.
2. Click the small arrow at the top right and choose **Install from Disk**.
3. Pick `studio_tools-3.2.0.zip`.
4. Restart Blender if you had an older version.
5. In the 3D View, press **N**. You now have the **Style**, **Palette** and **Capture** tabs.

Drag the left edge of that side panel to make it wider. It is easier to read.


## 2. Styles

A style file (`art_style.json`) holds everything your game's art shares: camera, light, look, palette, teams, and each tool's settings.

| You want to | Do this |
| - | - |
| Start a game | **Create New Style**. Save it in your Godot project folder |
| Use an existing style | **Load Style** |
| Switch, or save a copy | The menu with your game's name, at the top of every tab |

- **Your main .blend file remembers everything.** Save it with Ctrl+S, and it opens with the same style and settings next time.
- **New .blend files start empty.** Press Load Style once.
- If the style file was changed somewhere else, you see a note with a Load button.


## 3. Try the example (5 minutes)

1. Open `examples/Example_Knight.blend`.
2. In the **Capture** tab, choose **Load Style** and pick `examples/art_style.json`.
3. Set the menu at the top to **Character or Vehicle**, and press **Read Model**.
4. Under **Colors**, click the arrow beside *Tunic* and choose **Main Team Color**. Do the same for *Cape*.
5. Turn on **Live Preview** at the bottom, and pick a team in **Show Team**.
6. Press **Render Sprite Sheets**.


## 4. Characters and vehicles

| Part | What to do |
| - | - |
| Model | Open your character and press **Read Model**, or use **Import a Model**. Choose a Collection to capture only part of the file |
| Animations | Tick the ones you want. Choose Loop, Play Once or Back and Forth |
| Colors | Leave a material empty to match it automatically, or pick a palette section. Click its arrow for team colors and brightness |
| Files | Choose where to save. A folder inside your Godot project is best |
| Render | **Check** measures everything, **Preview** shows one frame, **Render** makes the files. Esc stops it |

Your model isn't changed. The tool works in a temporary copy of the scene.

**Model rules:** 1 Blender unit is 1 meter. The front faces you in front view (numpad 1).

### Team colors

- A **team** is Red, Blue or Green. Add teams in the **Style** tab and give each one a palette section.
- A **team color** is a part of the character. Most characters only need the **Main Team Color**, for example on their clothes. A **Second Team Color** is for something extra, such as trim.

To get every team from one render, mark the parts, then turn on **Files > Sheet per Team** and tick your teams.

### Models without colors

Under **Colors**, choose whether each **Material** or each **Object** gets its own color. Then pick a palette section for each one. Or click its arrow and choose **Pick a Color**: its lighter and darker shades are made for you.

If your model is a single joined object, give each part its own material: in Edit Mode, select its faces, then use **+**, **New** and **Assign** in the Material tab.

### Softer shading

In the **Style** tab, under **Look > Shades**:

| Choice | Result |
| - | - |
| 1 to 5 Shades | Clear steps |
| Smooth Shading | Every color in your ramp. More colors = softer |
| Blended | The softest. Mixes colors that aren't in your palette |

**Dithering** fades between shades with dots, using only palette colors.


## 5. Objects

For trees, crates, statues and anything else that stands still.

1. Put each object in its own collection. The collection's name becomes the file name.
2. Set the menu to **Object** and press **Read Model**. Tick what you want.
3. Press **Render Objects**.

Every object gets its own folder with a **Godot scene** (`Tree.tscn`). Drag it into your level. The picture, normal map, shadow and collision shape are already set up.

**Collision:** *Base Only* blocks characters where the object touches the ground, so they can walk behind a tree's crown. **Base Height** sets how much of the bottom counts.


## 6. Maps and arenas

1. Set the menu to **Map or Arena** and press **Read Model**.
2. Give each row a role:

| Role | What happens |
| - | - |
| Floor | Always captured. The Cut Line never touches it |
| Walls | Captured, and the Cut Line can slice it |
| Skip | Left out. For size references, and for things you capture as an Object |

Collections whose names start with *Floor* or *Walls* are set for you. If everything is in one collection, switch the list from **Collections** to **Objects**.

3. Press **Check**. It shows the size, the number of pictures and about how long it takes.
4. Press **Render Map**. If you stop it with Esc, or the computer turns off, press the button again to carry on.

You get a Godot scene with every picture in its place. The point 0, 0, 0 in Blender is at 0, 0 in Godot.

**Preview** shows the whole map scaled down, plus a close-up at real pixel size. The close-up follows the 3D cursor (Shift + right-click to move it).

### Cut Line

Slices away walls that hide the floor. Only the picture changes, never your model.

- **Cut Distance:** 0 cuts through the middle of the map. Higher keeps more of the wall nearest the camera.
- **Keep Below Height:** walls lower than this are never cut. If your map is one single piece, set it just above the floor. The button takes the height from the 3D cursor.

### Characters behind things

A map is a flat picture, so characters are always in front of it. Set anything they can walk behind to **Skip**, and capture it as an **Object**. In Godot, put your characters and objects under a **Node2D** with **Y Sort Enabled** turned on.

### Side View

Each row also gets a layer: **Far**, **Middle**, **Main** or **Near**. The Godot scene scrolls them at different speeds.

### Spin Video

Makes an MP4 of the place turning around once, for social media.


## 7. Icons

1. Set the menu to **Icon or UI**. Each collection becomes one icon.
2. Choose the size, and the angle with **Turn** and **Look Down**.
3. **Fill the Icon** makes everything as large as fits. **True Scale** keeps a sword bigger than a ring.


## 8. Live Preview

Turn it on at the bottom of any tab. Colors, looks and teams repaint at once. Changing the camera, the light or the model renders again, which takes a moment longer. It pauses in Edit Mode and while an animation plays.

**Save This Frame** saves exactly what you see as a single PNG.


## 9. Characters in Godot

This part assumes you have never done it before.

1. Save your sprites inside the Godot project folder, or copy the whole sprite folder in. Switch to Godot and wait for the import to finish.
2. For crisp pixels: **Project > Project Settings > Rendering > Textures > Default Texture Filter > Nearest**.
3. Create a scene with a **CharacterBody2D**, and add an **AnimatedSprite2D** under it.
4. Drag `Knight_frames.tres` from the FileSystem dock onto the sprite's **Sprite Frames** setting. With teams, use `Knight_Red_frames.tres`.
5. Set the sprite's **Offset** to the numbers shown in Blender after rendering. The character's feet now stand on the node's position.
6. Right-click the CharacterBody2D, choose **Attach Script**, and paste this in:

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

This is for 8 directions, and an animation named *Walk*.

**Using Sprite2D instead?** Set Hframes and Vframes from the JSON. `frame = direction * frames + animation_frame`.


## 10. GIF Maker

- **New sheets** are read correctly even after you move or rename them.
- **Older sheets** need their JSON file beside them. Without it, type the number of **Directions** and **Frames per animation**. Names with *Static_Pose* are read as still.
- In **Circle** and **Square**, the outside ring stands still. The middle sprite plays and turns, and the ring highlights the direction it shows.
- **Speed 0** stops completely.


## The files you get

| File | What it is |
| - | - |
| `Knight_Walk_sheet.png` | The sprite sheet |
| `Knight_Walk_Red_sheet.png` | A finished sheet for one team |
| `..._normal...png` | Which way each pixel faces, for lights in Godot |
| `..._teammap...png` | Which pixels are team colors. Red = team color number, green = shade, blue = amount |
| `..._shadow...png` | The ground shadow |
| `Knight_frames.tres` | Every animation and direction, ready for AnimatedSprite2D |
| `Tree.tscn`, `Arena.tscn` | Finished Godot scenes for objects and maps |
| `Arena_0_0.png`, `Arena_1_0.png` | The pictures of a large map: column, then row |
| `..._data.json` | Sizes, offsets, positions, speeds and team colors |

If you edit a file and render again, the tool warns you and copies your version to `my_edits` first.


## Not finished yet

- **Version 3.3:** buildings and rooms, ground and tiles, and effects.
- **After that:** the Godot add-on. It will load only the parts of a large map near the camera. For now, a map scene loads all its pictures.
- **Equipment layers** come in a later step.
- **Fire and smoke** have not been tested.
- **Shadows** in a level Side View aren't possible, because the camera can't see the ground.
