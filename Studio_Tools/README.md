# Sprite Studio 2.4 + Terrain Studio 1.1 + Icon Studio 1.0: how to use them

Versions in this package (December 2026): Sprite Studio 2.4, Terrain Studio 1.1, Icon Studio 1.0,
Godot scripts: terrain_studio_builder.gd, terrain_building.gd, terrain_ground.gd, ui_icon.gd,
run_terrain_import.gd.
Sprite GIF Maker (gif_maker/sprite_gif_maker.py): GIF + MP4 previews of sprite sheets, 8 to 64 directions,
with Compass layouts (a compact circle that can spin a big copy in the middle, or a square ring).

Your game world is made of separate pieces, each placed freely in Godot:

| Piece | Make it with | In Godot it becomes |
|---|---|---|
| Ground (grass, dirt, stone) | Terrain Studio: **Ground Texture** | `TerrainGround` shapes you draw, any size or angle, stacked with Z Index |
| Ground details (dirt patches, puddles, cracks) | Terrain Studio: **Decal** | Flat sprites placed anywhere, under characters |
| Objects (trees, rocks, stairs) | Terrain Studio: **Prop** | Scenes with a sprite and a collision outline at the base |
| Buildings and rooms | Terrain Studio: **Building / Room** | Layered scenes; the roof hides when the player walks in |
| Characters and vehicles | **Sprite Studio** | `CharacterBody2D` + sprite sheet (8, 16, 32 or 64 directions) |
| UI icons (items, portraits, buttons) | **Icon Studio** | `UIIcon` nodes (a TextureRect that can animate) |

Nothing is locked to a grid. Characters move freely and bump into collision shapes.

---

## Part 1: Blender

### Install the scripts (each time you open the studio file)
1. Open your studio `.blend`, switch to the **Scripting** workspace, open `sprite_studio.py`,
   `terrain_studio.py` and `icon_studio.py` in the Text Editor, and press **Run Script** (▶)
   for each.
2. In the 3D View press **N**. You get **Sprites**, **Terrain** and **Icons** tabs.
3. Click **Set Up / Go To Terrain Studio**. Terrain work happens in its own scene called
   "Terrain Studio" and never touches Sprite Studio's scene.

### Set the art style once
1. In the **Art Style** box, set Art Resolution, Camera Tilt, Floor Shape and the light.
   For a MOBA look use **Floor Shape: True Camera View** and **Camera Tilt: 60**
   (Sprite Studio's defaults). Square stretches everything taller by 1 / sin(tilt).
   In True view, multiply north-south movement by `ground_scale_y` (in the character's JSON).
2. Click **Save**. This writes `art_style.json`.
3. In Sprite Studio's tab, point to the same file and click **Load**.

Every tool now renders at the same scale, camera angle and light.
Hover over any setting to see what it changes.

### Ground from textures you find online
1. Download a texture set. Delit/albedo sets from Poly Haven or ambientCG are free (CC0).
2. In **Texture Tools**, pick the colour map (e.g. `rocky_ground_diff_2k.jpg`) and click
   **Make Texture Seamless**. You get `..._seamless.png` copies of the colour map and its
   matching normal/roughness maps, all stitched along the same cut.
3. In a new `.blend`, make a **plane at Z = 0**, any size (10 x 10 m is a good start).
   Use the seamless maps at real-world scale; repeating them inside the plane is fine now.
   Add 3D detail if you like (pebbles, grass clumps).
4. Put each ground type in its own collection ("Grass", "Dirt"), or keep one per file.
5. In Terrain Studio choose **What to Capture: Ground Texture**, Import Model, Render.
   * **Make Edges Match: Stitch** works with any texture. The whole area repeats only every
     10 m (or whatever size you made), so repetition is hard to spot.
   * **Even Out Brightness** removes lighting differences bigger than that many meters.

Output: one PNG per ground, e.g. `Grass.png`.

### Props (trees, rocks, stairs)
* One prop per collection ("Oak", "Rock_1", "Stairs"); model them anywhere in the file.
* **Views**: 4 or 8 is plenty for rocks and trees. You pick one view per placed copy in Godot.
* **Collision: Ground Outline** follows where the object touches the ground (a tree's trunk,
  not its canopy), so characters can walk behind tall things.
* **Walkable** (stairs, bridges, rugs): no collision, always drawn under characters.
* **Ground Shadow: Own Layer** saves the shadow as a separate sheet (needs Cycles).

### Decals
Flat things with see-through edges: a dirt patch, a puddle. One per collection, usually 1 view.

### Characters and vehicles in 16, 32 or 64 directions
In Sprite Studio set **Directions** to 8, 16, 32 or 64. Direction 0 is S (facing down the screen),
counting toward E; `direction_angles_degrees` in the JSON lists every angle.
32 suits cars, 64 big ships and vehicles (each doubling halves the "jump" at the ends of a long
object, but doubles the sheet size and render time; 64 is the practical maximum).

Sheets are always in reading order (left to right, then top to bottom), which is how Godot
numbers a Sprite2D's frames:

    frame = direction * frames + animation_frame          (a still image: frame = direction)

Set the sprite's **Hframes** and **Vframes** to `hframes` and `vframes` from the JSON. Very tall
sheets put several directions on each row (`directions_per_row`) to stay under 16384 px, but the
frame numbers are the same either way.
```gdscript
# From the character's JSON: directions, frames (per animation), ground_scale_y
func show_heading(sprite: Sprite2D, velocity: Vector2, anim_frame: int) -> void:
	# Undo the camera's foreshortening first, so the heading is the real direction on the ground.
	var heading := atan2(velocity.x, velocity.y / ground_scale_y)    # 0 = S, PI/2 = E
	var d := posmod(roundi(heading / (TAU / directions)), directions)
	sprite.frame = d * frames + anim_frame
```

### UI icons (Icon Studio)
1. Click **Set Up / Go To Icon Studio**, then **Load** the art style.
2. Import any model file. Your character, prop and building files work as they are.
   One icon per collection, or the whole file.
3. **Look Down** and **Turn**: 0 and 0 is straight face-on. Try Look Down 10-20 and
   Turn 20-30 so things look less flat.
4. **Light: Match Game View** keeps the sun where it is relative to the viewer in the game,
   so icons look lit like the object does on screen.
5. **Size: Fit to Icon Size** fills e.g. 64 x 64. **True Game Scale** keeps sizes comparable
   (times Size Multiplier).
6. **Outline** (rounded or square) helps icons read on any background. With the shared palette
   it uses the palette's darkest colour.
7. Tick **Static Pose** and/or animations. Animated icons become a strip of frames; the size is
   fitted over every frame so the icon doesn't jitter.

### Pixel Art Look (all subjects)
* **Supersample 2x or 4x**: much cleaner pixels from photo textures. 4x is slower.
* **Colours: Limit Colours** picks the best N colours per render.
  **Use Art Style Palette** snaps everything to one shared palette. Make it from a palette
  PNG (e.g. from lospec.com) or from any image with **Make Palette From Image**, then
  **Save** the art style so the palette is shared.
* **Clean Stray Pixels** removes single-pixel speckle.

---

## Part 2: Godot (4.3 or newer)

### One-time setup
1. **Copy the scripts into your project.** In your computer's file manager, copy the
   `terrain_studio` folder (the four `.gd` files) into your Godot project folder.
   Godot picks them up automatically; you'll see `res://terrain_studio/` in the FileSystem dock.
   No plugin to install.
2. **Project > Project Settings > Rendering > Textures > Default Texture Filter = Nearest**,
   so pixel art stays crisp.
3. **Project > Project Settings > Rendering > 2D > Snap 2D Transforms to Pixel = On**
   (turn on "Advanced Settings" at the top right of Project Settings to see it).

### Bring in what you rendered
1. Copy a Terrain Studio output folder (PNGs + JSON) into your project, e.g. `res://terrain/props/`.
   Wait for the import bar at the bottom right to finish.
2. Double-click `terrain_studio/run_terrain_import.gd` to open it in the Script editor.
3. Change `JSON_PATH` to that folder (or to one `_terrain_data.json` file).
4. Menu **File > Run** (Ctrl+Shift+X). The Output panel lists what was made:
   * Props, decals, buildings, rooms: one `.tscn` scene each, next to the JSON.
   * Ground: `<name>_ground_preview.tscn`, a ready-made patch of each ground to look at.
   * Icons (from Icon Studio's folder): `<item>_icon.tscn`, a UIIcon ready for your UI.
   * Floor tiles: a TileSet `.tres`.

### Draw ground
1. In your map scene, add a node (**+** or Ctrl+A), search for **TerrainGround**, add it.
2. In the Inspector set **Ground Texture** to your `Grass.png`.
3. With the node selected, use the point tools in the toolbar above the 2D view:
   **Create Points** (click to add corners, click the first point to close), then **Edit Points**.
4. Add more TerrainGround nodes for paths and patches; higher **Z Index** draws on top.
   Shapes can be any angle. The texture always lines up with the world, so pixels never get
   rotated and two patches of the same ground always match.
5. **Edge Wobble** gives natural, wavy edges (in pixels); 0 = straight edges.
   Change **Wobble Seed** for a different pattern.

### Use an icon in your UI
Drag `<item>_icon.tscn` into a UI scene (inside a Control, e.g. a HBoxContainer).
It works like a TextureRect. For animated icons, set **Animation** in the Inspector,
or from code: `$SwordIcon.play("Spin")`.

### Suggested map layout
```
Map (Node2D)
├─ Ground (Node2D)                 ← TerrainGround nodes, Z Index -20 .. -10
├─ Decals (Node2D)                 ← decal scenes (they draw under characters by themselves)
├─ NavigationRegion2D              ← for minion/AI pathfinding (bake after placing props)
└─ World (Node2D, Y Sort Enabled)  ← props, buildings, the player, enemies
```
* **Place a prop:** drag its `.tscn` from the FileSystem dock into `World`. In the Inspector,
  set **View** (0 = S; with 8 views: 0 S, 1 SE, 2 E, 3 NE, 4 N, 5 NW, 6 W, 7 SW).
  Its collision shape turns with it.
* **Player:** a `CharacterBody2D` in `World`, with a small `CollisionShape2D` circle at the
  feet. The sprite's pin is at the feet, so Y-sorting works with every prop.
* **Enterable buildings:** add your player to the group `player`
  (Node dock > Groups). Walking in hides the roof and fades the front walls.
  Add wall collision yourself, so doorways are where you want them.
* **Pathfinding:** select the NavigationRegion2D, draw its outline around the map,
  then **Bake NavigationPolygon**. It cuts out every prop's collision shape.

### Good to know
* The camera angle is fixed for the whole game: the art is pre-rendered from one tilt.
  Follow and zoom freely, but don't rotate the camera.
* Don't rotate prop scenes; pick a View instead. Rotating a pre-rendered sprite tilts its
  trunk and its lighting.
* Don't scale TerrainGround nodes; move their points instead (scaling would stretch the texture).
