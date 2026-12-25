"""The panels of the Capture tab. What you see depends on the choice at the top. Rarely needed settings hide behind More Settings."""
import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from . import sprite, style, ui
from .sprite import JOBS

# Saved with the style: what is always visible, and what is under More Settings
BASIC = {"CHARACTER": ("count", "anchor", "border"), "OBJECT": ("count", "anchor", "collision"), "ICON": ("size_choice", "turn"), "MAP": ("turn", "collision"),
         "BUILDING": ("make", "collision"), "GROUND": ("make",), "EFFECT": ("glow", "loop", "step")}
MORE = {"CHARACTER": ("frame_mode", "motion", "step"), "OBJECT": ("border",), "ICON": ("fit", "tilt", "border"), "MAP": ("chunk",),
        "BUILDING": ("turn", "front_depth", "front_height"), "GROUND": (), "EFFECT": ("anchor", "border")}
SAVES = {"CHARACTER": ("save_tres", "save_normal", "save_map", "save_shadow"), "OBJECT": ("save_scene", "save_normal", "save_map", "save_shadow"),
         "ICON": ("save_normal",), "MAP": ("save_scene", "save_normal"), "BUILDING": ("save_scene", "save_normal"), "GROUND": ("save_scene", "save_normal"),
         "EFFECT": ("save_scene",)}
EXTRAS = {"CHARACTER": ("save_gif", "save_frames"), "EFFECT": ("save_gif", "save_frames")}


def kind(context):
    return context.scene.studio_sprite.kind


def split(layout):
    layout.use_property_split, layout.use_property_decorate = True, False
    return layout


class _Capture:
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "Capture"


class ST_PT_capture(_Capture, bpy.types.Panel):
    bl_label, bl_idname = "Capture", "ST_PT_capture"

    def draw(self, context):
        L, st, p = self.layout, context.scene.studio_style, context.scene.studio_sprite
        if not ui.game_box(L, context):
            return
        r = L.row()
        r.scale_y = 1.4
        r.prop(p, "kind", text="")
        L.label(text=ui.summary(st), icon="VIEW_CAMERA")
        o, k = sprite.options(context.scene), p.kind
        basic, more = list(BASIC[k]), list(MORE[k])
        if k == "CHARACTER" and st.view == "SIDE":
            basic[0] = "sides"
        elif k == "OBJECT" and o.collision == "BASE":
            basic.append("base_height")
        elif k == "ICON" and o.size_choice == "CUSTOM":
            basic.insert(1, "size_custom")
        elif k == "MAP" and o.make == "SPIN":
            basic, more = ["turn", "spin_width", "spin_seconds"], ["spin_fps", "spin_color"]
        elif k == "MAP" and st.view == "SIDE":
            more += ["speed_far", "speed_middle", "speed_near"]
        elif k == "GROUND":
            basic += {"TEXTURE": ["edges"], "DECAL": [], "TILES": ["tile", "blend"], "PLATFORM": ["tile", "solid"]}[o.make]
            more = ["wobble"] if o.make == "TILES" and o.blend else []
        b = split(L.box())
        b.label(text="Saved with the style", icon="FILE_TICK")
        for n in basic:
            b.prop(o, n)
        if more and ui.more(b, context, "capture", ui.changed(o, more)):
            for n in more:
                b.prop(o, n)


class _Part(_Capture):
    bl_parent_id = "ST_PT_capture"
    kinds = tuple(JOBS)

    @classmethod
    def poll(cls, context):
        return context.scene.studio_style.ready and kind(context) in cls.kinds


class ST_PT_cap_model(_Part, bpy.types.Panel):
    bl_label = "Model"

    def draw(self, context):
        L, p = split(self.layout), context.scene.studio_sprite
        L.prop(p, "source")
        r = L.row(align=True)
        r.operator("studio.sprite_refresh", icon="FILE_REFRESH")
        r.operator("studio.sprite_import", text="Import", icon="IMPORT")
        if p.imported:
            L.operator("studio.sprite_clear", icon="TRASH")
        if p.kind == "CHARACTER" and ui.more(L, context, "model", ui.changed(p, ("height", "offset"))):
            L.prop(p, "height")
            L.prop(p, "offset")


class ST_PT_cap_anims(_Part, bpy.types.Panel):
    bl_label, kinds = "Animations", ("CHARACTER",)

    def draw(self, context):
        L, p = self.layout, context.scene.studio_sprite
        if not len(p.animations):
            L.label(text="Press Read Model first", icon="INFO")
            return
        r = L.row(align=True)
        r.operator("studio.sprite_select", text="All").on = True
        r.operator("studio.sprite_select", text="None").on = False
        for a in p.animations:
            c = L.column(align=True)
            c.prop(a, "enabled", text=a.name)
            if a.enabled and a.kind != "STATIC":
                r = c.row(align=True)
                r.prop(a, "start", text="")
                r.prop(a, "end", text="")
                r.prop(a, "loop", text="")


class ST_PT_cap_items(_Part, bpy.types.Panel):
    bl_label, kinds = "What to Capture", ("OBJECT", "GROUND", "ICON")

    def draw(self, context):
        L, o = self.layout, sprite.options(context.scene)
        L.prop(o, "split", text="")
        if not len(o.items):
            L.label(text="Press Read Model first", icon="INFO")
            return
        if kind(context) == "GROUND" and o.make == "TILES" and o.blend:
            L.prop_search(o, "ground_a", o, "items", text="First", icon="TEXTURE")
            L.prop_search(o, "ground_b", o, "items", text="Second", icon="TEXTURE")
            return
        if len(o.items) > 1:
            r = L.row(align=True)
            r.operator("studio.items_tick", text="All").on = True
            r.operator("studio.items_tick", text="None").on = False
        c = L.column(align=True)
        for i, item in enumerate(o.items):
            r = c.row(align=True)
            r.prop(item, "use", text=item.name)
            r.operator("studio.item_show", text="", icon="HIDE_OFF" if i == o.shown else "HIDE_ON", depress=i == o.shown).index = i


class ST_PT_cap_building(_Part, bpy.types.Panel):
    bl_label, kinds = "Parts", ("BUILDING",)

    def draw(self, context):
        L, o = self.layout, context.scene.studio_building
        L.row(align=True).prop(o, "list_by", expand=True)
        if not len(o.places):
            L.label(text="Press Read Model first", icon="INFO")
        c = L.column()
        for i in o.places:
            r = c.row(align=True)
            r.label(text=i.name, icon="OUTLINER_COLLECTION" if i.kind == "COLLECTION" else "OBJECT_DATA")
            r.prop(i, "role", text="")


class ST_PT_cap_frames(_Part, bpy.types.Panel):
    bl_label, kinds = "Frames", ("EFFECT",)

    def draw(self, context):
        L, o, sc = split(self.layout), context.scene.studio_effect, context.scene
        L.prop(o, "own_range")
        c = L.column(align=True)
        if o.own_range:
            c.prop(o, "start")
            c.prop(o, "end")
        else:
            L.label(text=f"Timeline: {sc.frame_start} to {sc.frame_end}", icon="TIME")


class ST_PT_cap_map(_Part, bpy.types.Panel):
    bl_label, kinds = "Map", ("MAP",)

    def draw(self, context):
        L, m, st = self.layout, context.scene.studio_map, context.scene.studio_style
        L.row(align=True).prop(m, "make", expand=True)
        L.row(align=True).prop(m, "list_by", expand=True)
        if not len(m.places):
            L.label(text="Press Read Model first", icon="INFO")
        layers = st.view == "SIDE" and m.make == "GAME"
        c = L.column(align=not layers)
        for i in m.places:
            b = c.box().column(align=True) if layers else c
            r = b.row(align=True)
            r.label(text=i.name, icon="OUTLINER_COLLECTION" if i.kind == "COLLECTION" else "OBJECT_DATA")
            r.prop(i, "role", text="")
            if layers and i.role != "SKIP":
                b.prop(i, "layer")
        c = split(L.column())
        c.prop(m, "cut")
        if m.cut:
            c.prop(m, "cut_distance")
        roles = {i.role for i in m.places}
        if m.cut or (m.collision and m.make == "GAME" and st.view != "SIDE" and not roles & {"FLOOR", "COLLISION"}):
            c.prop(m, "keep_below")
            c.operator("studio.cut_floor", icon="PIVOT_CURSOR")


# ---------------------------------------------------------------- colors
def is_ramped(m, look):
    return m.mode == "RAMP" or m.mode == "GAME" and look["recolor"] == "RAMP"


def color_name(m, look):
    """What colors a part gets, in one or two words. Returns (text, icon)."""
    if m.team != "0":
        return f"Team: {sprite.NTH[int(m.team) - 1]}", "COMMUNITY"
    if is_ramped(m, look):
        return m.ramp or "Automatic", "COLOR"
    return {"GAME": "Automatic", "ORIGINAL": "Original", "CLOSEST": "Closest"}.get(m.mode, "Picked Color"), "COLOR"


class ST_OT_part_color(bpy.types.Operator):
    """Choose the colors of this part"""
    bl_idname, bl_label = "studio.part_color", "Part Color"
    bl_options = {"UNDO", "INTERNAL"}
    index: IntProperty()
    what: EnumProperty(items=[(n, n, "") for n in ("AUTO", "RAMP", "ORIGINAL", "CLOSEST", "CUSTOM", "TEAM")])
    ramp: StringProperty()
    team: IntProperty()

    @classmethod
    def description(cls, context, q):
        return {"AUTO": "Use the color choice from the Style tab. With a palette, this part gets the section closest to its own color",
                "RAMP": f"Use the colors of {q.ramp}. The light picks the shade", "TEAM": sprite.TEAM[q.team][2] if q.what == "TEAM" else ""}.get(
                    q.what) or next((m[2] for m in sprite.MODES if m[0] == q.what), "")

    def execute(self, context):
        m = context.scene.studio_sprite.materials[self.index]
        m.team = str(self.team) if self.what == "TEAM" else "0"
        if self.what != "TEAM":
            m.ramp = self.ramp if self.what == "RAMP" else ""
            m.mode = "GAME" if self.what == "AUTO" else self.what
        if self.what == "CUSTOM":
            m.open = True                                              # that is where the color wheel is
        return {"FINISHED"}


class ST_MT_part_color(bpy.types.Menu):
    bl_label = "Colors"
    bl_description = "Where this part gets its colors from"

    def draw(self, context):
        L, st, p, m = self.layout, context.scene.studio_style, context.scene.studio_sprite, context.studio_part
        index = next((i for i, x in enumerate(p.materials) if x == m), 0)

        def entry(text, what, **k):
            q = L.operator("studio.part_color", text=text, icon=k.get("icon", "NONE"), icon_value=k.get("value", 0))
            q.index, q.what, q.ramp, q.team = index, what, k.get("ramp", ""), k.get("team", 0)
        entry("Automatic", "AUTO", icon="COLOR")
        ramps = {n: c for n, c in style.sections_dict(st).items()}
        if ramps:
            L.separator()
            for n, c in ramps.items():
                entry(n, "RAMP", ramp=n, value=ui.ball_icon(c, 0))
        L.separator()
        entry("Pick a Color", "CUSTOM", icon="EYEDROPPER")
        entry("Original", "ORIGINAL", icon="TEXTURE")
        entry("Closest in the Palette", "CLOSEST", icon="RESTRICT_COLOR_ON")
        L.separator()
        for i in range(1, min(st.team_slots + 1, style.MAX_TEAM) + 1):
            entry(sprite.TEAM[i][1], "TEAM", team=i, icon="COMMUNITY")


class ST_PT_cap_colors(_Part, bpy.types.Panel):
    bl_label = "Colors"

    def draw(self, context):
        L, st, p = self.layout, context.scene.studio_style, context.scene.studio_sprite
        o = sprite.options(context.scene)
        r = L.split(factor=.45)
        r.label(text="Look")
        r.menu("ST_MT_sprite_looks", text=o.look or "Game Look")
        look = style.look_values(st, o.look or None)
        if not len(p.materials):
            L.label(text="Press Read Model to list the parts", icon="INFO")
        c = L.column(align=True)
        for m in p.materials:
            r = c.split(factor=.45, align=True)
            a = r.row(align=True)
            a.prop(m, "open", text="", icon="DOWNARROW_HLT" if m.open else "RIGHTARROW", emboss=False)
            a.label(text=m.name)
            r.context_pointer_set("studio_part", m)
            text, icon = color_name(m, look)
            r.menu("ST_MT_part_color", text=text, icon=icon)
            if m.open:
                b = c.box().column(align=True)
                if m.mode == "CUSTOM" and m.team == "0":
                    b.prop(m, "color", text="")
                if look["look_type"] == "PIXEL":
                    b.prop(m, "shift", slider=True)
                elif m.mode != "CUSTOM" or m.team != "0":
                    b.label(text="No more settings in the Smooth look", icon="INFO")
        secs, skip = style.sections_dict(st), p.skipped.split("\n")
        if ui.more(L, context, "colors", sum(n in skip for n in secs) + (p.color_by == "OBJECT")):
            L.row(align=True).prop(p, "color_by", expand=True)
            if secs:
                L.label(text="Sections to use:")
                g = L.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
                for n in secs:
                    g.operator("studio.section_use", text=n, depress=n not in skip).section = n


# ---------------------------------------------------------------- files and rendering
class ST_PT_cap_files(_Part, bpy.types.Panel):
    bl_label = "Files"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        L, p, st = split(self.layout), context.scene.studio_sprite, context.scene.studio_style
        o, k = sprite.options(context.scene), p.kind
        if k in ("CHARACTER", "MAP", "BUILDING", "GROUND", "EFFECT") or o.split == "ONE":
            L.prop(p, "sprite_name", text="Name", placeholder=sprite.default_name(context))
        if k == "MAP" and o.make == "SPIN":
            L.prop(o, "spin_frames")
            L.prop(o, "folder", placeholder=o.home)
            return
        c = L.column(heading="Save")
        for n in SAVES[k]:
            c.prop(o, n)
            if n in ("save_tres", "save_scene") and getattr(o, n) and k in ("CHARACTER", "OBJECT", "BUILDING"):
                c.prop(st, "scripts")
        shadow, teams = getattr(o, "save_shadow", False), k in ("CHARACTER", "OBJECT", "ICON") and any(m.team != "0" for m in p.materials)
        hidden = EXTRAS.get(k, ()) + (("shadow_strength",) if shadow else ()) + (("save_teams",) if teams else ()) + ("folder",)
        if not ui.more(L, context, "files", ui.changed(o, hidden) + (k != "BUILDING" and p.background != "TRANSPARENT") + (k == "CHARACTER" and p.lock)):
            return
        L.prop(o, "folder", placeholder=o.home)
        if k in ("CHARACTER", "OBJECT", "ICON", "MAP"):
            L.prop(p, "background")
        if shadow:
            L.prop(o, "shadow_strength")
        for n in EXTRAS.get(k, ()):
            L.prop(o, n)
        if teams:
            c = L.column(heading="Teams")
            c.prop(o, "save_teams")
            if o.save_teams:
                for t in st.teams:
                    c.prop(t, "use", text=t.name)
        if k == "CHARACTER":
            L.prop(p, "lock")
            if p.lock and any(p.locked):
                L.operator("studio.sprite_unlock", icon="X")


class ST_PT_cap_go(_Part, bpy.types.Panel):
    bl_label = "Render"

    def draw(self, context):
        L, p = self.layout, context.scene.studio_sprite
        if p.task:
            L.progress(factor=p.progress, text=p.task)
            L.label(text="Press Esc to stop", icon="CANCEL")
            return
        r = L.row()
        r.scale_y = 1.5
        spin = p.kind == "MAP" and context.scene.studio_map.make == "SPIN"
        r.operator("studio.sprite_render", text="Render Spin Video" if spin else JOBS[p.kind]["label"], icon="RENDER_ANIMATION")
        r = L.row(align=True)
        r.operator("studio.sprite_check", icon="VIEWZOOM")
        r.operator("studio.sprite_folder", icon="FILE_FOLDER")
        to = sprite.where(context)
        if to:
            L.label(text="Saves to " + to, icon="CHECKMARK")
        lines = [ln for ln in p.info.split("\n") if ln]
        if not lines:
            return
        c = L.box().column(align=True)
        short = lines[:3] + [ln for ln in lines[3:] if ln.startswith("!")]        # warnings are never hidden
        for ln in short:
            ui.wrapped(c, context, ln)
        rest = [ln for ln in lines if ln not in short]
        if rest and ui.more(c, context, "result", 0, "Details"):
            for ln in rest:
                ui.wrapped(c, context, ln)


CLASSES = (ST_OT_part_color, ST_MT_part_color, ST_PT_capture, ST_PT_cap_model, ST_PT_cap_anims, ST_PT_cap_items, ST_PT_cap_building, ST_PT_cap_frames, ST_PT_cap_map,
           ST_PT_cap_colors, ST_PT_cap_files, ST_PT_cap_go)
