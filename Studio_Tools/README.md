# Studio Tools 3.4.0

Built and tested for **Blender 5.3.1**, **5.0.1** and **Godot 4.8**.

| In this folder | What it is |
| - | - |
| `studio_tools-3.4.0.zip` | The Blender add-on: **Style**, **Palette** and **Capture** tabs. Don't unzip it |
| `examples/` | A small knight and a game style to try first |
| `gif_maker/` | The GIF Maker. Not changed in this version |
| `addon_source/` | The add-on's code, and notes for whoever continues it |


## New in 3.4

- **Characters come as a Godot scene.** Drag `Knight.tscn` into your player. It turns the way you walk, and has a **Team** choice. Both the scene and its script are optional.
- **Everything for Godot is self-contained.** Each capture is one folder: the scene on top, and all it needs in `resources`. Move or copy it anywhere.
- **Light from an HDRI,** instead of the sun. Also optional.
- **One Godot Project folder** for all tools, usually found by itself. The tool also asks before it replaces something from another .blend file.
- **Collision shapes** are drawn over the preview.
- **Shorter panels.** Rarely used settings are under **More Settings**.
- **Live Preview** can no longer get stuck, and color changes on characters show at once.
- **Fixed:** ground shadows with a gray box or with the body in them, stray lines in pictures larger than 512 pixels, team colors that were one shade off in finished sheets, and objects that got too bright beside smoke.

**Updating from 3.3:** your styles keep their settings. Files you already rendered stay where they are. New renders use the new folders.


## 1. Install or update

1. In Blender, open **Edit > Preferences > Get Extensions**.
2. Click the small arrow at the top right and choose **Install from Disk**.
3. Pick `studio_tools-3.4.0.zip`.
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
- **Godot Project** (Style tab): if your style file is inside your Godot project, the tool finds the project by itself. If not, choose the folder here. Finished files go into it, sorted into `sprites`, `objects`, `maps` and so on.
- Keep your .blend files outside the Godot project, or Godot tries to import them too.


## 3. Try the example (5 minutes)

1. Open `examples/Example_Knight.blend`.
2. In the **Capture** tab, choose **Load Style** and pick `examples/art_style.json`.
3. Set the menu at the top to **Character or Vehicle**, and press **Read Model**.
4. Under **Colors**, click the menu beside *Tunic* and choose **Main Team Color**. Do the same for *Cape*.
5. Turn on **Live Preview** at the bottom, and pick a team in **Show Team**.
6. Press **Render Sprite Sheets**.


## 4. Characters and vehicles

| Part | What to do |
| - | - |
| Model | Open your character and press **Read Model**, or use **Import**. Choose a Collection to capture only part of the file |
| Animations | Tick **every** animation your game needs. Each render makes the scene again, with what is ticked |
| Colors | Leave a part on **Automatic**, or pick a palette section, a color or a team color from its menu |
| Files | Choose what to save |
| Render | **Check** measures everything, **Render** makes the files. Esc stops it |

Your model isn't changed. The tool works in a temporary copy of the scene.

**Model rules:** 1 Blender unit is 1 meter. The front faces you in front view (numpad 1).

### Team colors

- A **team** is Red, Blue or Green. Add teams in the **Style** tab and give each one a palette section.
- A **team color** is a part of the character. Most characters only need the **Main Team Color**, for example on their clothes. A **Second Team Color** is for something extra, such as trim.
- In Godot, click the character and choose its **Team** in the Inspector. In code: `$Knight.team = "Blue"`.
- **Update Teams in Godot** (Style tab) puts changed teams and colors into everything you already rendered. Nothing is rendered again.
- Prefer finished pictures? Turn on **Files > More Settings > Sheet per Team**.

### Models without colors

Under **Colors > More Settings**, choose whether each **Material** or each **Object** gets its own color. Then pick a palette section for each one, or **Pick a Color**: its lighter and darker shades are made for you.

If your model is a single joined object, give each part its own material: in Edit Mode, select its faces, then use **+**, **New** and **Assign** in the Material tab.

### Softer shading

In the **Style** tab, under **Look > Shades**:

| Choice | Result |
| - | - |
| 1 to 5 Shades | Clear steps |
| Smooth Shading | Every color in your ramp. More colors = softer |
| Blended | The softest. Mixes colors that aren't in your palette |

**Dithering** fades between shades with dots, using only palette colors.


## 5. Your character in Godot

This part assumes you have never done it before. Turn on **Files > Godot Scene** before you render.

1. Open your project in Godot. Your character is in `sprites/Knight`. If you saved it somewhere else, copy the whole folder in.
2. Choose **Scene > New Scene**, then **Other Node**, and pick **CharacterBody2D**. Rename it to *Player*. In a top-down game, set its **Motion Mode** in the Inspector to **Floating**.
3. Drag `Knight.tscn` from the FileSystem dock onto *Player*.
4. Right-click *Player*, choose **Add Child Node**, and add a **CollisionShape2D**. In the Inspector, set its **Shape** to a small circle at the feet.
5. Right-click *Player*, choose **Attach Script**, press **Create**, and paste this in:

```gdscript
extends CharacterBody2D

func _physics_process(_delta: float) -> void:
	velocity = Input.get_vector("ui_left", "ui_right", "ui_up", "ui_down") * 90.0
	move_and_slide()
	if velocity:
		$Knight.play_toward("Walk", velocity)
	else:
		$Knight.pause()
```

6. Press **F6** and walk with the arrow keys.

- *Walk* is the name of the animation. With an *Idle* animation, use `$Knight.play_toward("Idle")` instead of `pause()`.
- Keep your own code in *Player*. Rendering again replaces everything in the `sprites/Knight` folder, and *Player* uses the new pictures by itself.
- **Can't see the shadow?** Select your ground in Godot and set **CanvasItem > Ordering > Z Index** to -10. Maps and tiles made with this tool already have that.

### Without the script, or without the scene

| Setting under Files | What you get |
| - | - |
| Godot Scene and Helper Scripts on | The scene, with `play_toward` and the Team choice |
| Helper Scripts off | The same scene without any code. Play the animations yourself: `$Knight.play("Walk_SE")` |
| Godot Scene off | Only the pictures and a data file, to set up your own way |

**Helper Scripts** counts for your whole game. It also decides whether roofs open by themselves.

**Using a Sprite2D with only the pictures?** Set Hframes and Vframes from the data file. `frame = direction * frames + animation_frame`. The Offset is shown in Blender after rendering.


## 6. Objects

For trees, crates, statues and anything else that stands still.

1. Put each object in its own collection. The collection's name becomes the file name.
2. Set the menu to **Object** and press **Read Model**. Tick what you want.
3. Press **Render Objects**.
4. In Godot, drag `Tree.tscn` into your level. The picture, normal map, shadow and collision shape are already set up.

**Collision:** *Base Only* blocks characters where the object touches the ground, so they can walk behind a tree's crown. **Base Height** sets how much of the bottom counts. The preview shows the shape in orange.


## 7. Maps and arenas

1. Set the menu to **Map or Arena** and press **Read Model**.
2. Give each row a role:

| Role | What happens |
| - | - |
| Floor | Always captured. The Cut Line never touches it |
| Walls | Captured, and the Cut Line can slice it |
| Skip | Left out. For size references, and for things you capture as an Object |
| Collision | Never in the picture. Its boxes become collision shapes in Godot |

Collections whose names start with *Floor*, *Walls* or *Collision* are set for you. If everything is in one collection, switch the list from **Collections** to **Objects**.

3. Press **Check**. It shows the size, the number of pictures and about how long it takes.
4. Press **Render Map**. If you stop it with Esc, or the computer turns off, press the button again to carry on.

You get a Godot scene with every picture in its place. The point 0, 0, 0 in Blender is at 0, 0 in Godot.

The preview shows the whole map scaled down, plus a close-up at real pixel size. The close-up follows the 3D cursor (Shift + right-click to move it).

### Collision

There are two ways to stop characters from walking through walls:

- **Wall Collision** (a checkbox, off by default): makes simple shapes from the bottom of your **Walls**. Gaps and bumps smaller than about half a meter are smoothed over, so characters don't snag. Doorways stay open.
- **A collection named *Collision*:** put a few simple boxes in it. They become the collision shapes and never appear in the picture. If you have one, it is used instead of the checkbox.

The preview shows the shapes in orange. Don't edit them in the map's own scene, because rendering again replaces that file.

In a one-piece map without a Floor row, set **Keep Below** just above the floor. The shapes are taken from there.

In Side View, the shapes come from the middle of the scene (Y = 0), where the characters walk. Floor and Walls are both solid.

### Cut Line

Slices away walls that hide the floor. Only the picture changes, never your model.

- **Cut Distance:** 0 cuts through the middle of the map. Higher keeps more of the wall nearest the camera.
- **Keep Below:** walls lower than this are never cut. If your map is one single piece, set it just above the floor. The button takes the height from the 3D cursor.

### Characters behind things

A map is a flat picture, so characters are always in front of it. Set anything they can walk behind to **Skip**, and capture it as an **Object**. In Godot, put your characters and objects under a **Node2D** with **Y Sort Enabled** turned on.

### Side View

Each row also gets a layer: **Far**, **Middle**, **Main** or **Near**. The Godot scene scrolls them at different speeds.

### Spin Video

Makes an MP4 of the place turning around once, for social media.


## 8. Buildings and rooms

1. Sort the model into collections named **Walls**, **Roof** and **Inside** (floor and furniture). Or switch the list to **Objects** and give each one a role.
2. Set the menu to **Building or Room** and press **Read Model**.
3. Press **Render Building**, and drag the `.tscn` into your level.

| Setting | What it does |
| - | - |
| Make | *Building* has an outside that fades. *Room* only has the inside |
| Cut Front | How much of the front is cut away in the inside picture. A little more than the front wall's thickness |
| Keep Below | How much of the cut wall stays, so players still see where it is |

**Doors:** make the opening at least 0.8 m wide. In the preview, orange stops characters and green opens the roof.

**In Godot:** put the building and your characters under the same **Node2D** with **Y Sort Enabled** turned on.

**Who opens the roof:** every CharacterBody2D, until you add something to a group named `player`. Then only that group does. Select your player, open the **Node** tab beside the Inspector, choose **Groups**, and add `player`.


## 9. Ground and tiles

Put each ground in its own collection, as a flat plane. Set the menu to **Ground or Tiles** and choose what to make.

| Make | How to model it | In Godot |
| - | - | - |
| **Repeating Texture** | A flat plane, about 4 x 4 m | Drag the `.tscn` into your level. Move its corners to give it any shape |
| **Decal** | A flat patch of any shape | Drag the `.tscn` into your level |
| **Floor Tiles** | One plane for each kind of ground. A 4 x 4 m plane becomes 16 tiles | Drag the `.tscn` into your level, and paint with the **TileMap** tab at the bottom |
| **Platform Tiles** | One block, 3 tiles wide and 3 tall, facing the front view (numpad 1) | The same, but paint with the **Terrains** tab. Godot picks the right edges and corners |

- What you paint is saved in your own level, so rendering again never removes it.
- **Tile Size** is 1 meter to start with. Change it in the panel.
- **Edges:** use *Blend Edges* for grass and dirt, and *Already Repeats* for bricks and planks.
- **Blend Two Grounds** makes the 16 tiles for painting one ground into another, such as dirt into grass. Paint them with the **Terrains** tab.
- **Square tiles:** in the Style tab, set **Floor Shape** to **Square**. With *Natural*, a tile is a little less tall than it is wide.


## 10. Effects

1. Animate your effect, or bake its simulation.
2. Set the menu to **Effect** and press **Read Model**.
3. Turn **Glow** on for fire and magic, or off for smoke and dust.
4. Under **Frames**, use the whole timeline or choose a part of it. 8 to 40 pictures is plenty.
5. Press **Render Effect**. The `.tscn` plays by itself.


## 11. Icons

1. Set the menu to **Icon or UI**. Each collection becomes one icon.
2. Choose the size, and the angle with **Turn**.
3. Under **More Settings**, **Fill the Icon** makes everything as large as fits. **True Scale** keeps a sword bigger than a ring.


## 12. Light from an HDRI

An HDRI is a panorama picture of a real place. Its light can replace the sun.

1. In the **Style** tab, open **Light** and press **HDRI**. Choose a `.hdr` or `.exr` file.
2. **Turn** moves the light around your model. **Brightness** does what it says.
3. Press **Sun** to go back. Your sun settings are still there.

A copy of the file is kept in a folder named `hdri` beside your style file, so your game stays complete when you move it.

In pixel looks, your colors still come from your palette. The HDRI decides where the light and shadow fall. In the Smooth look, the model also takes on the color of the light. If it looks grainy there, set the **Renderer** to **EEVEE**.


## 13. Live Preview

Turn it on at the bottom of any tab. Colors, looks and teams repaint at once. Changing the camera, the light or the model renders again, which takes a moment longer. It pauses in Edit Mode and while an animation plays.

- **Show Collision** draws the collision shapes over the picture. They are never part of your files.
- **Save This Frame** saves exactly what you see as a single PNG, without those shapes.


## 14. GIF Maker

- **New sheets** are read correctly even after you move or rename them. You find them in the `resources` folder of each capture.
- **Older sheets** need their JSON file beside them. Without it, type the number of **Directions** and **Frames per animation**. Names with *Static_Pose* are read as still.
- In **Circle** and **Square**, the outside ring stands still. The middle sprite plays and turns, and the ring highlights the direction it shows.
- **Speed 0** stops completely.


## The files you get

```
sprites/Knight/
    Knight.tscn        the scene. The only file you need to touch
    resources/         everything the scene uses
    extras/            preview GIFs and single frames. Godot skips this folder
    my_edits/          your versions of files you changed, when you render again
```

| In `resources` | What it is |
| - | - |
| `Knight_Walk_sheet.png` | The sprite sheet |
| `..._normal...png` | Which way each pixel faces, for lights in Godot |
| `..._teammap...png` | Which pixels are team colors |
| `..._shadow...png` | The ground shadow |
| `Knight_frames.tres` | Every animation and direction, named and timed |
| `Knight.gd`, `team_colors.gdshader`, `Knight_team_Red.tres` | The helper script and the team colors |
| `Arena_0_0.png`, `Arena_1_0.png` | The pictures of a large map: column, then row |
| `..._data.json` | Sizes, offsets, positions, speeds and team colors |


## Not finished yet

- **Next:** a Godot add-on that loads only the parts of a large map near the camera. For now, a map scene loads all its pictures.
- **Equipment layers** come in a later step.
- **Collision** is simple on purpose. Bridges and upper floors need their own shapes in your level.
- **Shadows** in a level Side View aren't possible, because the camera can't see the ground.
- **Not tested here:** Windows, and a real graphics card.
