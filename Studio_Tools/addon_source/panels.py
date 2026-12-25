"""The panels of the Capture tab. What you see depends on the choice at the top."""
import bpy
from . import sprite, style, ui
from .sprite import JOBS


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
        c = L.column(align=True)
        for t, i in zip(ui.summary(st), ("VIEW_CAMERA", "TEXTURE", "SHADING_RENDERED")):
            c.label(text=t, icon=i)
        o, k = sprite.options(context.scene), p.kind
        b = L.box()
        b.label(text="Saved with the style", icon="FILE_TICK")
        split(b)
        if k == "CHARACTER":
            b.prop(p, "sides" if st.view == "SIDE" else "count")
            for n in ("frame_mode", "border", "anchor", "motion", "step"):
                b.prop(p, n)
        elif k == "OBJECT":
            for n in ("count", "anchor", "border", "collision"):
                b.prop(o, n)
            if o.collision == "BASE":
                b.prop(o, "base_height")
        elif k == "ICON":
            b.prop(o, "size_choice")
            if o.size_choice == "CUSTOM":
                b.prop(o, "size_custom")
            for n in ("fit", "turn", "tilt", "border"):
                b.prop(o, n)
        elif k == "BUILDING":
            for n in ("make", "turn", "front_depth", "front_height", "collision"):
                b.prop(o, n)
        elif k == "GROUND":
            b.prop(o, "make")
            if o.make == "TEXTURE":
                b.prop(o, "edges")
            if o.make in ("TILES", "PLATFORM"):
                b.prop(o, "tile")
            if o.make == "TILES":
                b.prop(o, "blend")
                if o.blend:
                    b.prop(o, "wobble")
            if o.make == "PLATFORM":
                b.prop(o, "solid")
        elif k == "EFFECT":
            for n in ("glow", "loop", "step", "anchor", "border"):
                b.prop(o, n)
        else:
            b.prop(o, "turn")
            for n in ("spin_width", "spin_seconds", "spin_fps", "spin_color") if o.make == "SPIN" else ("chunk",):
                b.prop(o, n)
            if st.view == "SIDE" and o.make == "GAME":
                for n in ("speed_far", "speed_middle", "speed_near"):
                    b.prop(o, n)
            if o.make == "GAME":
                b.prop(o, "collision")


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
        c = L.column(align=True)
        c.operator("studio.sprite_refresh", icon="FILE_REFRESH")
        c.operator("studio.sprite_import", icon="IMPORT")
        c.operator("studio.sprite_clear", icon="TRASH")
        if p.kind == "CHARACTER":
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
                c.prop(a, "loop", text="")


class ST_PT_cap_items(_Part, bpy.types.Panel):
    bl_label, kinds = "What to Capture", ("OBJECT", "GROUND", "ICON")

    def draw(self, context):
        L, o = self.layout, sprite.options(context.scene)
        L.prop(o, "split", text="")
        if not len(o.items):
            L.label(text="Press Read Model first", icon="INFO")
            return
        if kind(context) == "GROUND" and o.make == "TILES" and o.blend:
            L.prop_search(o, "ground_a", o, "items", icon="TEXTURE")
            L.prop_search(o, "ground_b", o, "items", icon="TEXTURE")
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
        for i in m.places:
            b = L.box().column(align=True)
            r = b.row(align=True)
            r.label(text=i.name, icon="OUTLINER_COLLECTION" if i.kind == "COLLECTION" else "OBJECT_DATA")
            r.prop(i, "role", text="")
            if st.view == "SIDE" and i.role != "SKIP" and m.make == "GAME":
                b.prop(i, "layer")
        c = split(L.column())
        c.prop(m, "cut")
        if m.cut:
            c.prop(m, "cut_distance")
        roles = {i.role for i in m.places}
        if m.cut or (m.collision and m.make == "GAME" and st.view != "SIDE" and not roles & {"FLOOR", "COLLISION"}):
            c.prop(m, "keep_below")
            c.operator("studio.cut_floor", icon="PIVOT_CURSOR")


class ST_PT_cap_colors(_Part, bpy.types.Panel):
    bl_label = "Colors"

    def draw(self, context):
        L, st, p = self.layout, context.scene.studio_style, context.scene.studio_sprite
        o = sprite.options(context.scene)
        r = L.row(align=True)
        r.label(text="Look")
        r.menu("ST_MT_sprite_looks", text=o.look or "Same as the Game")
        look = style.look_values(st, o.look or None)
        L.row(align=True).prop(p, "color_by", expand=True)
        if not len(p.materials):
            L.label(text="Press Read Model to list the parts", icon="INFO")
        for m in p.materials:
            b = L.box().column(align=True)
            r = b.row(align=True)
            r.prop(m, "open", text="", icon="DOWNARROW_HLT" if m.open else "RIGHTARROW", emboss=False)
            r.label(text=m.name, icon="OBJECT_DATA" if m.kind == "OBJECT" else "MATERIAL")
            ramped = m.mode == "RAMP" or (m.mode == "GAME" and look["recolor"] == "RAMP")
            if m.team != "0":
                b.label(text=sprite.TEAM[int(m.team)][1], icon="COMMUNITY")
            elif ramped:
                b.prop_search(m, "ramp", st, "sections", text="", icon="COLOR")
            elif m.mode == "CUSTOM":
                b.prop(m, "color", text="")
            if m.open:
                b.prop(m, "team", text="")
                if m.team == "0":
                    b.prop(m, "mode", text="")
                if ramped or m.team != "0" or m.mode == "CUSTOM":
                    b.prop(m, "shift", slider=True)
        secs = style.sections_dict(st)
        if secs:
            L.label(text="Sections to use:")
            g = L.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
            skip = p.skipped.split("\n")
            for n in secs:
                g.operator("studio.section_use", text=n, depress=n not in skip).section = n


SAVES = {"CHARACTER": ("save_tres", "save_normal", "save_map", "save_shadow", "save_frames", "save_gif"),
         "OBJECT": ("save_scene", "save_normal", "save_map", "save_shadow"), "ICON": ("save_normal",), "MAP": ("save_scene", "save_normal"),
         "BUILDING": ("save_scene", "save_normal"), "GROUND": ("save_scene", "save_normal"), "EFFECT": ("save_scene", "save_gif", "save_frames")}


class ST_PT_cap_files(_Part, bpy.types.Panel):
    bl_label = "Files"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        L, p, st = split(self.layout), context.scene.studio_sprite, context.scene.studio_style
        o, k = sprite.options(context.scene), p.kind
        spin = k == "MAP" and o.make == "SPIN"
        if k in ("CHARACTER", "MAP", "BUILDING", "GROUND", "EFFECT") or o.split == "ONE":
            L.prop(p, "sprite_name", text="Name", placeholder=sprite.default_name(context))
        L.prop(o, "folder")
        if spin:
            L.prop(o, "spin_frames")
            return
        if k in ("CHARACTER", "OBJECT", "ICON", "MAP"):
            L.prop(p, "background")
        c = L.column(heading="Also Save")
        for n in SAVES[k]:
            c.prop(o, n)
        if getattr(o, "save_shadow", False):
            L.prop(o, "shadow_strength")
        if getattr(o, "save_tres", False) or getattr(o, "save_scene", False):
            L.prop(o, "res_folder")
        if k in ("CHARACTER", "OBJECT", "ICON") and any(m.team != "0" for m in p.materials):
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
        r = L.row(align=True)
        r.operator("studio.sprite_check", icon="VIEWZOOM")
        r.operator("studio.sprite_preview", icon="RESTRICT_RENDER_OFF")
        r = L.row()
        r.scale_y = 1.5
        spin = p.kind == "MAP" and context.scene.studio_map.make == "SPIN"
        r.operator("studio.sprite_render", text="Render Spin Video" if spin else JOBS[p.kind]["label"], icon="RENDER_ANIMATION")
        L.operator("studio.sprite_folder", icon="FILE_FOLDER")
        if p.info:
            c = L.box().column(align=True)
            width = max(18, int(context.region.width / (7 * context.preferences.system.ui_scale)) - 11)
            for ln in p.info.split("\n"):
                bad, words, cur, first = ln.startswith("!"), ln.lstrip("! ").split(" "), "", True
                for wd in words + [None]:
                    if wd is None or (cur and len(cur) + len(wd) > width):
                        c.label(text=cur, icon=("ERROR" if bad else "DOT") if first else "BLANK1")
                        cur, first = "", False
                    if wd is not None:
                        cur = f"{cur} {wd}".strip()


CLASSES = (ST_PT_capture, ST_PT_cap_model, ST_PT_cap_anims, ST_PT_cap_items, ST_PT_cap_building, ST_PT_cap_frames, ST_PT_cap_map, ST_PT_cap_colors, ST_PT_cap_files, ST_PT_cap_go)
