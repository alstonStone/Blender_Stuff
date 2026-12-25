"""The Style tab."""
import json
import os
import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper
from . import godot, hdri, sprite, style, ui


def redraw(context):
    for w in getattr(context.window_manager, "windows", ()):
        for a in w.screen.areas:
            a.tag_redraw()


class ST_OT_style_new(bpy.types.Operator, ExportHelper):
    """Create a style file for a new game. Your Godot project folder is a good place for it"""
    bl_idname, bl_label = "studio.style_new", "Create New Style"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})
    game_name: StringProperty(name="Game Name", default="My Game", description="The name of your game")

    def invoke(self, context, event):
        self.filepath = "art_style.json"
        return super().invoke(context, event)

    def draw(self, context):
        self.layout.prop(self, "game_name")

    def execute(self, context):
        if os.path.exists(self.filepath):
            self.report({"ERROR"}, "A style file is already there. Use Load Style, or choose another folder")
            return {"CANCELLED"}
        sc = context.scene
        with style.quiet():
            for name in ("studio_style",):
                p = getattr(sc, name)
                for prop in p.bl_rna.properties:
                    if prop.identifier not in ("rna_type", "name"):
                        p.property_unset(prop.identifier)
            p.game_name = self.game_name
        style.ensure(sc)
        style.save(sc, self.filepath)
        redraw(context)
        self.report({"INFO"}, f"Created the style for {self.game_name}")
        return {"FINISHED"}


def _load(op, context, path):
    try:
        style.load(context.scene, path)
    except (ValueError, OSError) as e:
        op.report({"ERROR"}, f"Could not load the style: {e}")
        return {"CANCELLED"}
    redraw(context)
    op.report({"INFO"}, f"Loaded the style for {context.scene.studio_style.game_name}")
    return {"FINISHED"}


class ST_OT_style_open(bpy.types.Operator, ImportHelper):
    """Load an art_style.json file. Every tab changes to match it. Files from the older tools work too"""
    bl_idname, bl_label = "studio.style_open", "Load Style"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        return _load(self, context, self.filepath)


class ST_OT_style_reload(bpy.types.Operator):
    """Load the style file again, with the changes that were made to it somewhere else"""
    bl_idname, bl_label = "studio.style_reload", "Load the Newer Version"

    def invoke(self, context, event):
        if context.scene.studio_style.dirty:
            return context.window_manager.invoke_confirm(
                self, event, title="Unsaved changes", message="Loading the file again loses your unsaved style changes.", confirm_text="Load Anyway")
        return self.execute(context)

    def execute(self, context):
        return _load(self, context, context.scene.studio_style.path)


class ST_OT_style_save_as(bpy.types.Operator, ExportHelper):
    """Save the style to a new file"""
    bl_idname, bl_label = "studio.style_save_as", "Save Style As"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        path = context.scene.studio_style.path
        self.filepath = path if os.path.isdir(os.path.dirname(path)) else os.path.basename(path.replace("\\", "/")) or "art_style.json"
        return super().invoke(context, event)

    def execute(self, context):
        style.ensure(context.scene)
        style.save(context.scene, self.filepath)
        redraw(context)
        self.report({"INFO"}, "Style saved")
        return {"FINISHED"}


class ST_OT_style_save(bpy.types.Operator):
    """Save every shared setting, the palette and each tool's own settings to this game's style file"""
    bl_idname, bl_label = "studio.style_save", "Save Style"

    def invoke(self, context, event):
        path = context.scene.studio_style.path
        if not path or not os.path.isdir(os.path.dirname(path)):
            return bpy.ops.studio.style_save_as("INVOKE_DEFAULT")
        return self.execute(context)

    def execute(self, context):
        st = context.scene.studio_style
        if not st.path:
            self.report({"ERROR"}, "Choose where to save it first, with Save Style As")
            return {"CANCELLED"}
        style.save(context.scene, st.path)
        redraw(context)
        self.report({"INFO"}, f"Saved the style for {st.game_name}")
        return {"FINISHED"}


class ST_OT_look(bpy.types.Operator):
    """Use this look. You can change its settings afterwards"""
    bl_idname, bl_label = "studio.look", "Use Look"
    look: StringProperty()

    def execute(self, context):
        style.apply_look(context.scene.studio_style, self.look)
        return {"FINISHED"}


class ST_OT_look_save(bpy.types.Operator):
    """Save the current look settings under a name, inside this game's style"""
    bl_idname, bl_label = "studio.look_save", "Save Look As"
    look: StringProperty(name="Name", default="My Look", description="The name of your look")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        st, n = context.scene.studio_style, self.look.strip()
        if not n or n in style.LOOKS:
            self.report({"ERROR"}, "Choose a different name. The built-in looks can't be replaced")
            return {"CANCELLED"}
        item = st.custom_looks.get(n) or st.custom_looks.add()
        item.name, item.data = n, json.dumps(style.look_values(st))
        st.look_name = n
        return {"FINISHED"}


class ST_OT_look_remove(bpy.types.Operator):
    """Remove this saved look from the game's style"""
    bl_idname, bl_label = "studio.look_remove", "Remove Saved Look"

    @classmethod
    def poll(cls, context):
        st = context.scene.studio_style
        return st.look_name in st.custom_looks

    def execute(self, context):
        st = context.scene.studio_style
        st.custom_looks.remove(st.custom_looks.find(st.look_name))
        st.look_name = "Custom"
        return {"FINISHED"}


class ST_MT_looks(bpy.types.Menu):
    bl_label = "Looks"
    bl_description = "Ready-made looks, plus the ones you saved for this game"

    def draw(self, context):
        for n in style.LOOKS:
            self.layout.operator("studio.look", text=n).look = n
        if len(context.scene.studio_style.custom_looks):
            self.layout.separator()
            for l in context.scene.studio_style.custom_looks:
                self.layout.operator("studio.look", text=l.name, icon="USER").look = l.name


class ST_OT_light(bpy.types.Operator):
    """Set the sun, ambient, fill and rim light in one click. The sun's position stays where it is"""
    bl_idname, bl_label = "studio.light", "Use Light"
    preset: StringProperty()

    def execute(self, context):
        for k, v in style.LIGHT_PRESETS[self.preset].items():
            setattr(context.scene.studio_style, k, v)
        return {"FINISHED"}


class ST_MT_lights(bpy.types.Menu):
    bl_label = "Light Presets"
    bl_description = "Ready-made light settings"

    def draw(self, context):
        for n in style.LIGHT_PRESETS:
            self.layout.operator("studio.light", text=n).preset = n


class ST_OT_light_sun(bpy.types.Operator):
    """Light from a sun, with soft light from everywhere. You set every part yourself"""
    bl_idname, bl_label = "studio.light_sun", "Sun"

    def execute(self, context):
        context.scene.studio_style.light_from = "SUN"
        return {"FINISHED"}


class ST_OT_light_hdri(bpy.types.Operator, ImportHelper):
    """Light from an HDRI, a panorama picture of a real place. A copy is kept in a folder named hdri beside your style file"""
    bl_idname, bl_label = "studio.light_hdri", "Choose HDRI"
    filter_glob: StringProperty(default="*.hdr;*.exr", options={"HIDDEN"})
    display_type: bpy.props.EnumProperty(items=[("T", "Pictures", "", 0, 3)], options={"HIDDEN"})      # show small pictures in the file window
    again: bpy.props.BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        return "Choose another HDRI file" if properties.again else cls.__doc__

    def invoke(self, context, event):
        st = context.scene.studio_style
        now = style.full_path(st.hdri_file, st)
        if not self.again and os.path.isfile(now):
            self.filepath = now
            return self.execute(context)
        home = os.path.dirname(st.path or bpy.data.filepath)
        folder = next((f for f in (os.path.join(home, "hdri"), home) if home and os.path.isdir(f)), os.path.expanduser("~"))
        self.filepath = os.path.join(folder, "")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        st = context.scene.studio_style
        if not os.path.isfile(self.filepath) or not self.filepath.lower().endswith((".hdr", ".exr")):
            self.report({"ERROR"}, "Choose a file that ends in .hdr or .exr")
            return {"CANCELLED"}
        try:
            hdri.analyse(self.filepath)
        except (RuntimeError, ValueError, OSError):
            self.report({"ERROR"}, "Blender can't read that file as an HDRI")
            return {"CANCELLED"}
        st.hdri_file, problem = hdri.adopt(self.filepath, st.path)
        st.light_from = "HDRI"
        if problem:
            self.report({"WARNING"}, f"The HDRI stays where it is, because it couldn't be copied: {problem}")
        return {"FINISHED"}


class ST_OT_team_add(bpy.types.Operator):
    """Add a team"""
    bl_idname, bl_label = "studio.team_add", "Add Team"

    def execute(self, context):
        st = context.scene.studio_style
        name = style.free_team_name(st)
        st.teams.add().name = name
        style.fit_teams(st)
        style.changed(st, context)
        return {"FINISHED"}


class ST_OT_team_remove(bpy.types.Operator):
    """Remove this team"""
    bl_idname, bl_label = "studio.team_remove", "Remove Team"
    index: bpy.props.IntProperty()

    def execute(self, context):
        st = context.scene.studio_style
        if len(st.teams) > 1:
            st.teams.remove(self.index)
            style.changed(st, context)
        return {"FINISHED"}


class ST_OT_teams_update(bpy.types.Operator):
    """Put the teams and colors above into every character and object you already rendered, without rendering again. For scenes that have a Team choice"""
    bl_idname, bl_label = "studio.teams_update", "Update Teams in Godot"

    def execute(self, context):
        sc, st = context.scene, context.scene.studio_style
        top = style.project(st)
        folders = [top] if top else {style.save_folder(p, st) for p in (sc.studio_sprite, sc.studio_object)}
        teams = [(t.name, sprite.team_ramps(st, t)) for t in st.teams]
        try:
            got = [godot.update_teams(f, teams) for f in folders if os.path.isdir(f)]
        except OSError as e:
            self.report({"ERROR"}, f"Could not update the teams: {e}")
            return {"CANCELLED"}
        done, left = (sum(g[i] for g in got) for i in (0, 1))
        text = f"Updated {done} scene{'s' if done != 1 else ''}" if done else "Found no scene with a Team choice"
        if left:
            text += f". {left} need{'s' if left == 1 else ''} a new render first, with Godot Scene, Helper Scripts and Team Color Maps on"
        self.report({"INFO"} if done else {"WARNING"}, text)
        return {"FINISHED"}


# ---------------------------------------------------------------- panels
class _Style:
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Style"


class ST_PT_style(_Style, bpy.types.Panel):
    bl_label, bl_idname = "Game Style", "ST_PT_style"

    def draw(self, context):
        L, st = self.layout, context.scene.studio_style
        if not ui.game_box(L, context):
            return
        L.use_property_split, L.use_property_decorate = True, False
        L.prop(st, "game_name", text="Name")
        c = L.column(align=True)
        c.use_property_split = False
        c.row(align=True).prop(st, "view", expand=True)
        if st.view == "TOP_DOWN":
            L.prop(st, "tilt_top")
            L.prop(st, "floor_shape")
        else:
            L.prop(st, "tilt_side")
        L.prop(st, "ppm_choice")
        if st.ppm_choice == "CUSTOM":
            L.prop(st, "ppm_custom")
        top = style.project(st)
        L.prop(st, "project", placeholder=os.path.basename(top) if top else "None found")
        if st.project and not (top and os.path.isfile(os.path.join(top, "project.godot"))):
            L.label(text="No project.godot in that folder", icon="ERROR")


class _Child(_Style):
    bl_parent_id = "ST_PT_style"

    @classmethod
    def poll(cls, context):
        return context.scene.studio_style.ready


class ST_PT_look(_Child, bpy.types.Panel):
    bl_label = "Look"

    def draw(self, context):
        L, st = self.layout, context.scene.studio_style
        r = L.row(align=True)
        r.menu("ST_MT_looks", text=style.look_label(st), icon="SHADING_RENDERED")
        r.operator("studio.look_save", text="", icon="ADD")
        r.operator("studio.look_remove", text="", icon="REMOVE")
        L.use_property_split, L.use_property_decorate = True, False
        c = L.column()
        c.use_property_split = False
        c.row(align=True).prop(st, "look_type", expand=True)
        if st.look_type == "PIXEL":
            L.prop(st, "bands")
        L.prop(st, "recolor")
        if st.recolor == "ONE_RAMP":
            L.prop_search(st, "one_ramp", st, "sections")
        if st.look_type == "SMOOTH" and st.recolor in ("RAMP", "ONE_RAMP"):
            L.label(text="Smooth uses Original or Closest", icon="INFO")
        L.prop(st, "outline")
        dots = st.look_type == "PIXEL" and st.bands not in ("-1", "1")
        if dots:
            L.prop(st, "dither")
            if st.dither:
                L.prop(st, "dither_amount", text="Strength", slider=True)
        lines = st.outline != "NONE"
        hidden = (("outer", "lines") if lines else ()) + (("thickness",) if lines and st.outer else ()) + (("auto_dark",) if st.outline == "DARK" else ())
        hidden += ("cleanup", "balance") if st.look_type == "PIXEL" else ()
        known = st.look_name in style.LOOKS or st.look_name in st.custom_looks
        if hidden and ui.more(L, context, "look", ui.changed(st, hidden, style.look_values(st, st.look_name) if known else None)):
            names = {"outer": "Line Outside", "lines": "Lines Between Parts", "thickness": "Line Thickness"}
            for n in hidden:
                L.prop(st, n, slider=n == "balance", **({"text": names[n]} if n in names else {}))
                if n == "auto_dark" and not st.auto_dark:
                    L.prop(st, "dark_color")


class ST_PT_light(_Child, bpy.types.Panel):
    bl_label = "Light"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        L, st = self.layout, context.scene.studio_style
        real = st.light_from == "HDRI"
        r = L.row(align=True)
        r.operator("studio.light_sun", icon="LIGHT_SUN", depress=not real)
        r.operator("studio.light_hdri", text="HDRI", icon="WORLD", depress=real)
        if real:
            file = style.full_path(st.hdri_file, st)
            r = L.row(align=True)
            r.label(text=os.path.basename(file) if os.path.isfile(file) else f"Not found: {os.path.basename(file)}", icon="IMAGE_DATA" if os.path.isfile(file) else "ERROR")
            r.operator("studio.light_hdri", text="", icon="FILE_FOLDER").again = True
            L.use_property_split, L.use_property_decorate = True, False
            L.prop(st, "hdri_turn")
            L.prop(st, "hdri_bright", slider=True)
            if st.look_type == "SMOOTH" and st.renderer == "CYCLES":
                L.label(text="Looks grainy? Try EEVEE under Rendering", icon="INFO")
            return
        L.menu("ST_MT_lights", icon="LIGHT_SUN")
        L.use_property_split, L.use_property_decorate = True, False
        side = "side" if st.view == "SIDE" else "top"
        c = L.column(align=True)
        c.prop(st, "dir_" + side)
        c.prop(st, "elev_" + side)
        c.prop(st, "sun_strength")
        c.prop(st, "ambient")
        hidden = ("sun_softness", "sun_color", "ambient_color", "fill", "rim")
        if ui.more(L, context, "light", ui.changed(st, hidden)):
            c = L.column(align=True)
            for n in hidden:
                c.prop(st, n)


class ST_PT_teams(_Child, bpy.types.Panel):
    bl_label = "Team Colors"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        L, st = self.layout, context.scene.studio_style
        L.label(text="Mark parts in the Capture tab", icon="INFO")
        L.prop(st, "team_slots")
        for i, t in enumerate(st.teams):
            b = L.box()
            r = b.row(align=True)
            r.prop(t, "name", text="")
            if len(st.teams) > 1:
                r.operator("studio.team_remove", text="", icon="X").index = i
            for k, p in enumerate(t.picks[:st.team_slots]):
                b.prop_search(p, "ramp", st, "sections", text=sprite.NTH[k])
        L.operator("studio.team_add", icon="ADD")
        if st.scripts:
            L.operator("studio.teams_update", icon="FILE_REFRESH")


class ST_PT_output(_Child, bpy.types.Panel):
    bl_label = "Rendering"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        L, st = self.layout, context.scene.studio_style
        L.use_property_split, L.use_property_decorate = True, False
        L.prop(st, "renderer")
        if st.look_type == "SMOOTH" or st.sun_softness > 0:
            L.prop(st, "samples")
        L.prop(st, "max_size")


CLASSES = (ST_OT_style_new, ST_OT_style_open, ST_OT_style_reload, ST_OT_style_save_as, ST_OT_style_save, ST_OT_look, ST_OT_look_save,
           ST_OT_look_remove, ST_MT_looks, ST_OT_light, ST_MT_lights, ST_OT_light_sun, ST_OT_light_hdri, ST_OT_team_add, ST_OT_team_remove, ST_OT_teams_update, ST_PT_style, ST_PT_look,
           ST_PT_light, ST_PT_teams, ST_PT_output)
