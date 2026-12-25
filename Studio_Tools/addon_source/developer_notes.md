# Studio Tools: notes for whoever continues the code (written for an AI session without memory of the chat)

State: 3.4.0, built and tested 2026-12-24. This folder is the add-on's complete source. `../README.md` is the user's manual.

## The user and his rules (they beat everything else here)

Game developer, Godot 4.8, Blender 5.3.1, Linux and Windows, beginner in Godot, time zone America/Chicago.

1. K.I.S.S. Plain words. Every setting and every dropdown choice has a tooltip that says what it does to the final picture.
2. Show a plan and wait for his OK before a new version. Test for real. Say plainly what could not be tested.
3. Nothing loads by itself. Only Load Style and Create New Style load a style. A saved .blend remembers its settings.
4. Never change his model, scene or originals. Everything temporary is undone, also after an error or Esc.
5. What he switched off stays off. Old styles keep their values, unknown JSON keys survive, 3.3 must be able to read a newer JSON.
6. Everything for Godot is self-contained: one folder, the scene on top, all it needs in `resources`, only relative links.
7. Generated scenes and generated code are optional (his words: "I want the option to not use AI assisted tools if needed"): **Godot Scene** per kind of capture, **Helper Scripts** for the whole game. With Helper Scripts off no .gd and no .gdshader is written.
8. HDRI is optional, Sun is the default. Wall Collision for maps is off by default. EEVEE is the default for new styles only.
9. No mirroring, no node graphs, no queue of characters, .blend only, no spinning camera in the game, no copy of Pixor.
10. Live Preview stays at the bottom of every tab. Smaller picture files are "never a concern of mine".

His own style: 64 pixels per meter, 30 degrees, Cycles, 64 directions, Border 1, Anchor = Center of the Scene, all extra files off, own folder. It must look the same after every update.

## How a picture is made

`sprite.Setup` collects the settings -> `capture.Studio` copies the scene, adds camera, lamps, clay light layer -> uncompressed EXR read by `exr.py` -> `pixels.reduce` (4 x 4 samples to one pixel, every pixel belongs to one part) -> `Setup.shade` and `Setup.color` (pure numpy). `settle()` is the slow half and doesn't depend on colors, so the live preview only repaints for color changes.

- Passes: `data`, `light` (clay, only lamps), `shadow` (clay ground, the model is invisible to the camera, one lamp set so flat ground is exactly 1). With smoke, `data` and `light` are separate renders.
- Use `temp_override(scene=t)` for rendering. `use_persistent_data` crashes 5.3.1 when the size changes.
- Pictures larger than `PIECE` (512) are captured in pieces. Depth is measured from the anchor, never from the camera, or lines appear between pieces.
- Directions: S = 0 degrees, E = 90, N = 180, W = 270. More than 16 directions are named by angle (`005.62`).
- HDRI (`hdri.py`): the brightest spot becomes a normal sun lamp, the rest 9 numbers per color, evaluated from the surface direction. No noise, no seams, the same in both renderers. The Smooth look and smoke use the real picture as the world. Brightness is evened out with a white ball, never with the model.

## Godot (`godot.py`)

- `Folder` writes everything, `finish()` writes the data file with a digest per file. `edited()` finds files changed by hand, `back_up()` copies them to `my_edits`. `write()` keeps the uid Godot put into a file, otherwise his scenes warn about invalid UIDs.
- Scenes left over from an earlier choice are never deleted, and keep the files they need. A note tells him.
- Team colors: the team map travels in the specular slot of a `CanvasTexture`, black specular color = no shine. The shader swaps first and blends second. `pixels.recolor` and the shader must give identical results.

| channel of the team map | pixel looks | Smooth |
| - | - | - |
| red | team color number, +16 when Blended | number + 32 |
| green | shade, 0 dark to 255 light | brightness |
| blue | number of shades the picture was made with | how much of the pixel is team color |

- `_validate_property` hides `material`, otherwise Godot writes a link into `resources` into his own scene.
- Shadows sit on z_index -1. They are invisible when his ground is on 0. Maps and tiles made here are on -10.
- `SPECULAR_SHININESS` can't be written in 4.8. In HDR 2D the colors arrive linear, the `probe` uniform detects it.
- **Update Teams in Godot** writes the team files and scripts again from the data files (`made_with` = the colors the pictures were made with).

## Blender traps

- A click on any setting reports the whole Scene as changed (depsgraph). `live._changed` ignores Scene-only reports.
- `live.py`: a timer that must never stop. It catches everything, retries three times, and the panel wakes it up again. The user reported in 3.3 that Direction 3 and higher needed Live Preview off and on. It could never be reproduced (real windows of 5.0.1 and 5.3.1, his own files). Every way to get stuck that was found is closed. If he sees it again, the panel shows the reason: ask for that text.
- `layout.panel()` can't be used inside a box. In a split layout set `use_property_split = False` for the arrow row (`ui.more`).
- An enum with an update callback also runs on load and undo, so the Sun and HDRI choices are buttons.
- `bpy.path.abspath("//...")` without a saved file is relative to where Blender was started. Use `style.full_path`.

## Tried and rejected

Raw HDRI light for pixel looks (speckled, 10 times slower). One shared teams folder (breaks rule 6). Fixed `res://` links (break when a folder is copied). Collision or movement inside the character scene (a render would overwrite his changes). `show_behind_parent` for shadows (paints one character's shadow over the next). Few-color PNGs (29% on disk, 0% in the game).

## Checked for 3.4

- Without an HDRI, colors, normals and hard shadows are identical to 3.3 (knight in four looks, his Wizard with his style).
- Team colors in Godot against finished sheets: 0 pixels different, at most 1 of 255 for Blended and Smooth. Forward+ and Compatibility.
- 50 scenes of every kind: identical in a second project with spaces in the path and in an exported game.
- `play_toward`: 0 wrong directions, repeated attacks start again, shadow always in step.
- Live preview: 16 forced failures in both Blender windows, 150 random steps compared with fresh renders, 0 wrong.
- Real clicks: color menu, both questions before replacing files, HDRI file window, render, Esc, team choice in the Godot editor.
- Not tested: Windows, a real graphics card, his own HDRIs.

## Next

Godot add-on that loads map pieces near the camera. A look at his screen recording with voice-over. Equipment layers. Advanced collision much later. Idea, not discussed: the preview pinned in a corner of the 3D view.
