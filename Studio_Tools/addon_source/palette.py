"""Palette Studio: the Palette tab."""
import os
import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper
from . import palette_io, pixels, style, ui

TYPES = [("gpl", "GPL", "The format these tools use. Keeps your sections, and Aseprite opens it"),
         ("hex", "HEX", "A plain list of hex values, as used by Lospec"),
         ("png", "PNG", "A tiny picture with one pixel for each color"),
         ("pal", "PAL", "An older list format many pixel art programs read"),
         ("ase", "ASE", "Adobe swatches, for Photoshop and Illustrator. Not an Aseprite drawing")]


def _st(context):
    return context.scene.studio_style


class ST_OT_section_add(bpy.types.Operator):
    """Add a new section for another group of colors"""
    bl_idname, bl_label = "studio.section_add", "Add a Section"

    def execute(self, context):
        s = _st(context).sections.add()
        s.name = "New Section"
        s.open = True
        style.changed(_st(context), context)
        return {"FINISHED"}


class ST_OT_section_edit(bpy.types.Operator):
    """Move or remove this section"""
    bl_idname, bl_label = "studio.section_edit", "Edit Section"
    index: IntProperty()
    action: EnumProperty(items=[("UP", "Move Up", "Move this section up"), ("DOWN", "Move Down", "Move this section down"),
                                ("REMOVE", "Remove", "Remove this section and its colors"), ("CLEAR", "Clear", "Remove every color in this section")])

    @classmethod
    def description(cls, context, p):
        return {"UP": "Move this section up", "DOWN": "Move this section down", "REMOVE": "Remove this section and its colors",
                "CLEAR": "Remove every color in this section"}[p.action]

    def execute(self, context):
        s = _st(context).sections
        if self.action == "REMOVE":
            s.remove(self.index)
        elif self.action == "CLEAR":
            s[self.index].colors.clear()
        else:
            s.move(self.index, min(max(self.index + (-1 if self.action == "UP" else 1), 0), len(s) - 1))
        style.changed(_st(context), context)
        return {"FINISHED"}


class ST_OT_color_edit(bpy.types.Operator):
    """Move or remove this color"""
    bl_idname, bl_label = "studio.color_edit", "Edit Color"
    section: IntProperty()
    index: IntProperty()
    action: EnumProperty(items=[("UP", "Move Up", ""), ("DOWN", "Move Down", ""), ("REMOVE", "Remove", "")])

    @classmethod
    def description(cls, context, p):
        return {"UP": "Move this color up", "DOWN": "Move this color down", "REMOVE": "Remove this color"}[p.action]

    def execute(self, context):
        c = _st(context).sections[self.section].colors
        if self.action == "REMOVE":
            c.remove(self.index)
        else:
            c.move(self.index, min(max(self.index + (-1 if self.action == "UP" else 1), 0), len(c) - 1))
        style.changed(_st(context), context)
        return {"FINISHED"}


class ST_OT_suggest(bpy.types.Operator):
    """Suggest a full ramp from one color: cooler shadows and warmer highlights. Nothing changes unless you press OK"""
    bl_idname, bl_label = "studio.suggest_ramp", "Suggest a Ramp"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(options={"HIDDEN"})
    color: FloatVectorProperty(name="Start From", subtype="COLOR_GAMMA", size=3, min=0, max=1, default=(.76, .23, .21),
                               description="The main color. It stays in the ramp exactly as it is")
    count: IntProperty(name="Number of Colors", default=4, min=2, max=16,
                       description="How many colors the ramp should have. More = more gradual shading, but fewer colors left for the rest of your palette")
    shift: FloatProperty(name="Hue Shift", default=1, min=0, max=2, description="0 = only darker and lighter. Higher = cooler shadows and warmer highlights")
    replace: BoolProperty(name="Replace This Section's Colors", default=True, description="Off = add the suggested colors to the ones already there")

    def colors(self):
        return [tuple(int(v) for v in c) for c in pixels.suggest_ramp(style._srgb255(self.color), self.count, self.shift)]

    def invoke(self, context, event):
        r = style.ramp(_st(context).sections[self.index])
        if r:
            self.color = [v / 255 for v in r[int(round((len(r) - 1) * .6))]]
        return context.window_manager.invoke_props_dialog(self, width=320, confirm_text="Use This Ramp")

    def draw(self, context):
        L, r = self.layout, self.colors()
        row = L.row()
        row.template_icon(ui.ball_icon(r, 0), scale=5)
        names = row.column(align=True)
        for i in range(0, len(r), 4):
            names.label(text="  ".join(palette_io.to_hex(c) for c in r[i:i + 4]))
        for p in ("color", "count", "shift", "replace"):
            L.prop(self, p)

    def execute(self, context):
        s = _st(context).sections[self.index]
        if self.replace:
            s.colors.clear()
        style.add_colors(s, self.colors())
        style.changed(_st(context), context)
        return {"FINISHED"}


class ST_OT_sort_sections(bpy.types.Operator):
    """Make a first guess at which section every color belongs to. Your own section names are kept only if they match"""
    bl_idname, bl_label = "studio.sort_sections", "Sort Into Sections"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        st = _st(context)
        cols = style.all_colors(st)
        with style.quiet():
            style.set_sections(st, style.sort_into_sections(cols))
            for s in st.sections:
                s.sort = True
        style.changed(st, context)
        return {"FINISHED"}


def image_colors(path, limit):
    """Colors of an image in reading order. Pictures with too many are reduced to the best few."""
    img = bpy.data.images.load(path)
    try:
        w, h = img.size
        a = np.empty(w * h * img.channels, np.float32)
        img.pixels.foreach_get(a)
        a = a.reshape(h, w, img.channels)[::-1]
        if img.channels < 3:
            a = np.repeat(a[..., :1], 3, 2)
        if a.shape[2] == 4:
            a = a[a[..., 3] > .5]
        a = np.rint(a.reshape(-1, a.shape[-1])[:, :3] * 255).astype(np.uint8)
    finally:
        bpy.data.images.remove(img)
    if len(a) == 0:
        raise ValueError("That image is completely see-through")
    u, first = np.unique(a, axis=0, return_index=True)
    if len(u) > 256:
        return [tuple(int(v) for v in c) for c in pixels.reduce_colors(a, limit)], len(u)
    return [tuple(int(v) for v in u[i]) for i in np.argsort(first)], len(u)


class ST_OT_palette_import(bpy.types.Operator, ImportHelper):
    """Load a palette from a .gpl, .hex, .png, .pal or .ase file. A photo or drawing also works: its best colors are picked for you"""
    bl_idname, bl_label = "studio.palette_import", "Import Palette"
    filter_glob: StringProperty(default="*.gpl;*.hex;*.png;*.pal;*.ase;*.aseprite;*.jpg;*.jpeg;*.webp;*.bmp", options={"HIDDEN"})
    mode: EnumProperty(name="Colors", items=[("REPLACE", "Replace My Palette", "Remove the current colors first"),
                                             ("ADD", "Add to My Palette", "Keep the current colors and add the new ones")], default="REPLACE",
                       description="What happens to the colors you already have")

    def execute(self, context):
        st = _st(context)
        style.ensure(context.scene)
        try:
            if os.path.splitext(self.filepath)[1].lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
                cols, total = image_colors(self.filepath, int(st.color_limit))
                secs, grouped = [("Imported", cols)], False
                note = f" The picture has {total} colors, so the best {len(cols)} were picked." if total > len(cols) else ""
            else:
                _, secs, grouped = palette_io.read(self.filepath)
                note = ""
        except (ValueError, OSError, RuntimeError, IndexError) as e:
            self.report({"ERROR"}, f"Could not import that palette: {e}")
            return {"CANCELLED"}
        with style.quiet():
            if self.mode == "REPLACE":
                style.set_sections(st, secs)
            else:
                for n, cols in secs:
                    s = st.sections.get(n)
                    if s is None:
                        s = st.sections.add()
                        s.name, s.sort = n, grouped
                    style.add_colors(s, cols)
        style.changed(st, context)
        n = sum(len(c) for _, c in secs)
        self.report({"INFO"}, f"Imported {n} colors.{note}" + ("" if grouped else " Press Sort Into Sections to group them."))
        return {"FINISHED"}


class ST_OT_palette_export(bpy.types.Operator, ExportHelper):
    """Save the palette for another program"""
    bl_idname, bl_label = "studio.palette_export", "Export Palette"
    filename_ext = ""
    kind: EnumProperty(name="Type", items=TYPES, default="gpl", description="The kind of file to save")
    filter_glob: StringProperty(default="*.gpl;*.hex;*.png;*.pal;*.ase", options={"HIDDEN"})

    def invoke(self, context, event):
        self.filepath = style.safe(_st(context).game_name) + "_palette"
        return super().invoke(context, event)

    def check(self, context):
        base, ext = os.path.splitext(self.filepath)
        want = (base if ext.lower().lstrip(".") in {t[0] for t in TYPES} else self.filepath) + "." + self.kind
        if want != self.filepath:
            self.filepath = want
            return True
        return False

    def execute(self, context):
        st = _st(context)
        self.check(context)
        try:
            palette_io.write(self.filepath, st.game_name, [(s.name, style.ramp(s)) for s in st.sections])
        except (ValueError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Saved {os.path.basename(self.filepath)}")
        return {"FINISHED"}


def warnings(section_colors):
    """Shades too close to tell apart."""
    out = []
    for a, b in zip(section_colors, section_colors[1:]):
        if a == b:
            out.append(f"{palette_io.to_hex(a)} is in here twice")
        elif np.linalg.norm(pixels.oklab(a) - pixels.oklab(b)) < .022:
            out.append(f"{palette_io.to_hex(a)} and {palette_io.to_hex(b)} look almost the same")
    return out


class ST_PT_palette(bpy.types.Panel):
    bl_label, bl_idname = "Palette Studio", "ST_PT_palette"
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Palette"

    def draw(self, context):
        L, st = self.layout, _st(context)
        if not ui.game_box(L, context):
            return
        n, limit = len(style.all_colors(st)), int(st.color_limit)
        r = L.row()
        r.alert = n >= limit
        r.label(text=f"{n} of {limit} colors" + (": over the limit" if n > limit else ": limit reached" if n == limit else ""),
                icon="ERROR" if n >= limit else "COLOR")
        L.prop(st, "color_limit", text="Limit")
        r = L.row(align=True)
        r.operator("studio.palette_import", text="Import", icon="IMPORT")
        r.operator("studio.palette_export", text="Export", icon="EXPORT")
        bands = max(int(st.bands), 0) if st.look_type == "PIXEL" else 0
        for i, s in enumerate(st.sections):
            b = L.box()
            r = b.row(align=True)
            r.prop(s, "open", text="", icon="DOWNARROW_HLT" if s.open else "RIGHTARROW", emboss=False)
            r.prop(s, "name", text="")
            o = r.operator("studio.suggest_ramp", text="", icon="SHADERFX")
            o.index = i
            cols = style.ramp(s)
            if cols:
                r = b.row(align=True)
                r.template_icon(ui.ball_icon(cols, bands), scale=2.4)
                g = r.grid_flow(row_major=True, columns=6, even_columns=True, align=True)
                g.scale_y = 1.2
                for c in s.colors:
                    g.prop(c, "color", text="")
            b.prop(s, "add", text="", icon="ADD", placeholder="Add hex colors")
            if s.open:
                for k, c in enumerate(s.colors):
                    r = b.row(align=True)
                    r.prop(c, "color", text="")
                    r.prop(c, "hex", text="")
                    if not s.sort:
                        for act, ic in (("UP", "TRIA_UP"), ("DOWN", "TRIA_DOWN")):
                            o = r.operator("studio.color_edit", text="", icon=ic)
                            o.section, o.index, o.action = i, k, act
                    o = r.operator("studio.color_edit", text="", icon="X")
                    o.section, o.index, o.action = i, k, "REMOVE"
                b.prop(s, "sort")
                r = b.row(align=True)
                for act, t, ic in (("UP", "Up", "TRIA_UP"), ("DOWN", "Down", "TRIA_DOWN"), ("CLEAR", "Clear", "TRASH"), ("REMOVE", "Remove", "X")):
                    o = r.operator("studio.section_edit", text=t, icon=ic)
                    o.index, o.action = i, act
            for w in warnings(cols):
                b.label(text=w, icon="INFO")
        L.operator("studio.section_add", icon="ADD")
        L.operator("studio.sort_sections", icon="SORTSIZE")


CLASSES = (ST_OT_section_add, ST_OT_section_edit, ST_OT_color_edit, ST_OT_suggest, ST_OT_sort_sections, ST_OT_palette_import,
           ST_OT_palette_export, ST_PT_palette)
