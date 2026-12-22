"""Blender-native shot and camera-take workflow."""
import os
from pathlib import Path
import re

import bpy
from bpy.props import BoolProperty, CollectionProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .scene import attach_camera_take, collection_in_scene
from .camera import activate_camera_take, take_settings, scene_matches_take
from .entities import entities_for, load_entities
from .skin_swap import poll_player
from .render_copy_state import is_locked, locked_camera_matches


def is_shot(collection):
    return collection and "wb_manifest" in collection and "wb_mc_origin" in collection


def camera_takes(collection):
    if not is_shot(collection):
        return []
    return sorted(
        (obj for obj in collection.objects if obj.type == "CAMERA" and "wb_camera_file" in obj),
        key=lambda obj: obj.name.casefold(),
    )


def poll_shot(self, collection):
    return bool(is_shot(collection) and collection_in_scene(self.id_data, collection))


def poll_camera(self, obj):
    return obj.type == "CAMERA" and "wb_camera_file" in obj and bool(
        self.shot and self.shot.objects.get(obj.name) == obj
    )


def refresh_available(state):
    last = state.files[state.file_index].path if 0 <= state.file_index < len(state.files) else ""
    state.files.clear()
    state.file_index = 0
    state.source_status = ""
    if not is_shot(state.shot):
        return
    folder = Path(state.shot["wb_manifest"]).parent
    try:
        # Camera exports have stable names; never list unrelated JSON files.
        takes = [p for p in folder.iterdir() if re.fullmatch(r"camera(?:_[0-9]+)?\.json", p.name, re.I) and p.is_file()]
        takes.sort(key=lambda p: (int(p.stem.split("_")[-1]) if "_" in p.stem else 1, p.name))
    except OSError:
        state.source_status = "Export folder offline"
        return
    for i, path in enumerate(takes):
        item = state.files.add()
        item.name, item.path = path.name, str(path)
        if str(path) == last:
            state.file_index = i
    if not takes:
        state.source_status = "No camera takes in export folder"


def on_shot(state, context):
    takes = camera_takes(state.shot)
    active = state.id_data.camera
    state.camera = active if active in takes else (takes[0] if takes else None)
    refresh_available(state)
    state.region_status=""
    if is_shot(state.shot):
        origin=state.shot['wb_mc_origin']
        state.region_x=int(origin[0])//16;state.region_z=int(origin[2])//16


def select_import(context, collection_name):
    state = context.scene.mcblend_ui
    state.shot = bpy.data.collections[collection_name]


class MCBLEND_PG_take_file(bpy.types.PropertyGroup):
    path: StringProperty()


class MCBLEND_PG_scene(bpy.types.PropertyGroup):
    shot: PointerProperty(name="Imported shot", type=bpy.types.Collection, poll=poll_shot, update=on_shot)
    camera: PointerProperty(name="Imported take", type=bpy.types.Object, poll=poll_camera)
    skin_player: PointerProperty(name="Player", type=bpy.types.Object, poll=poll_player)
    files: CollectionProperty(type=MCBLEND_PG_take_file)
    file_index: IntProperty(default=0, min=0)
    source_status: StringProperty()
    region_x: IntProperty(name="Chunk X",default=0)
    region_z: IntProperty(name="Chunk Z",default=0)
    region_radius: IntProperty(name="Radius",default=4,min=0,max=128)
    region_status: StringProperty()
    match_settings: BoolProperty(
        name="Match shot settings",
        description="Use the take's FPS, frame range and resolution. Off protects an existing Blender timeline",
        default=False,
    )


class MCBLEND_UL_take_files(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        layout.label(text=item.name, icon="FILE_MOVIE")


class MCBLEND_OT_refresh_takes(bpy.types.Operator):
    bl_idname = "mcblend.refresh_takes"
    bl_label = "Refresh takes"
    bl_description = "Scan the selected shot's export folder for new camera files"

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self, context):
        refresh_available(context.scene.mcblend_ui)
        return {"FINISHED"}


def selected_shot(context):
    shot = context.scene.mcblend_ui.shot
    if not is_shot(shot) or not collection_in_scene(context.scene, shot):
        raise ValueError("Choose an imported shot in this scene first")
    return shot


class MCBLEND_OT_add_take(bpy.types.Operator, ImportHelper):
    bl_idname = "mcblend.add_take"
    bl_label = "Add Camera Take"
    bl_description = "Load or activate a camera take without re-importing the world"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".json"
    filter_glob: StringProperty(default="camera*.json;*.json", options={"HIDDEN"})
    match_settings: BoolProperty(name="Match shot settings", default=False)
    include_entities: BoolProperty(name="Import matching entity tracks", default=True)
    new_copy: BoolProperty(
        name="New copy of an existing take",
        description="Keep the edited camera and add another camera from this file",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def invoke(self, context, event):
        try:
            shot = selected_shot(context)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if not self.filepath:
            self.filepath = str(Path(shot["wb_manifest"]).parent) + os.sep
        return ImportHelper.invoke(self, context, event)

    def draw(self, context):
        self.layout.prop(self, "match_settings")
        self.layout.prop(self, "new_copy")
        self.layout.prop(self, "include_entities")

    def execute(self, context):
        try:
            shot = selected_shot(context)
            cam, reused = attach_camera_take(
                shot, bpy.path.abspath(self.filepath), match_settings=self.match_settings,
                new_copy=self.new_copy, include_entities=self.include_entities,
            )
        except (OSError, RuntimeError, TypeError, ValueError, KeyError) as exc:
            self.report({"ERROR"}, f"3n3.mcblend: {exc}")
            return {"CANCELLED"}
        context.scene.mcblend_ui.camera = cam
        if warn := cam.get("wb_entities_warning"):
            self.report({"WARNING"}, f"Take active; entity tracks skipped: {warn}")
        elif not self.match_settings and not scene_matches_take(context.scene, cam):
            self.report({"WARNING"}, "Take active. This scene's FPS, frame range or resolution differs from the take.")
        else:
            self.report({"INFO"}, ("Activated " if reused else "Added ") + cam.name)
        return {"FINISHED"}


class MCBLEND_OT_activate_take(bpy.types.Operator):
    bl_idname = "mcblend.activate_take"
    bl_label = "Activate Camera"
    bl_description = "Use an already imported take; the source JSON is not required"
    bl_options = {"REGISTER", "UNDO"}
    match_settings: BoolProperty(name="Match shot settings", default=False)

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self, context):
        try:
            shot = selected_shot(context)
            cam = context.scene.mcblend_ui.camera
            if not cam or cam not in camera_takes(shot):
                raise ValueError("Choose one of this shot's imported cameras")
            activate_camera_take(context.scene, cam, match_settings=self.match_settings)
        except (TypeError, ValueError, KeyError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class MCBLEND_OT_load_entities(bpy.types.Operator):
    bl_idname = "mcblend.load_entities"
    bl_label = "Load Entity Tracks"
    bl_description = "Read the matching entity sidecar for this take, without re-importing the world"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self, context):
        try:
            shot = selected_shot(context)
            cam = context.scene.mcblend_ui.camera
            if cam is None or cam not in camera_takes(shot):
                raise ValueError("Select an imported camera from this shot")
            bundle, _ = load_entities(shot, cam)
            if "wb_entities_warning" in cam:
                del cam["wb_entities_warning"]
        except FileNotFoundError:
            self.report({"WARNING"}, "No entity sidecar next to the original camera file")
            return {"CANCELLED"}
        except (OSError, RuntimeError, TypeError, ValueError, KeyError) as exc:
            self.report({"ERROR"}, f"3n3.mcblend: {exc}")
            return {"CANCELLED"}
        self.report({"WARNING" if bundle["wb_entity_truncated"] else "INFO"},
                    f"{bundle['wb_entity_count']} entity motion tracks loaded"
                    + (" (partial capture)" if bundle["wb_entity_truncated"] else ""))
        return {"FINISHED"}


class MCBLEND_OT_select_root(bpy.types.Operator):
    bl_idname = "mcblend.select_root"
    bl_label = "Select Shot Root"
    bl_description = "Move, rotate or scale the imported terrain and all takes together"

    def execute(self, context):
        try:
            root = selected_shot(context).get("wb_anchor")
            if not root or context.view_layer.objects.get(root.name) != root or not root.visible_get():
                raise ValueError("This shot has no visible root")
            for obj in context.selected_objects:
                obj.select_set(False)
            root.select_set(True)
            context.view_layer.objects.active = root
        except ValueError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def resolve_pasted_export(raw):
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1]
    if not value or '\n' in value or '\r' in value or "://" in value:
        raise ValueError("Copy the local path to manifest.json from Minecraft")
    path = Path(os.path.expanduser(value))
    if path.is_dir():
        path = path / "manifest.json"
    if path.name.lower() != "manifest.json" or not path.is_file():
        raise ValueError("Manifest not found. Copy the manifest.json path or choose Import Export...")
    return path.resolve()


class MCBLEND_OT_import_clipboard(bpy.types.Operator):
    bl_idname = "mcblend.import_clipboard"
    bl_label = "Import Copied Export"
    bl_description = "Paste Minecraft's copied manifest path and import world, camera and actors using safe defaults"
    bl_options = {"REGISTER", "UNDO"}
    filepath: StringProperty(options={"HIDDEN", "SKIP_SAVE"}, subtype="FILE_PATH")

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self, context):
        try:
            path = resolve_pasted_export(self.filepath or context.window_manager.clipboard)
        except (OSError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        try:
            result = bpy.ops.import_scene.mcblend_scene(filepath=str(path))
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if result != {"FINISHED"}:
            return {"CANCELLED"}
        self.report({"INFO"}, "Replay imported. Use Camera View to preview the shot.")
        return {"FINISHED"}


class MCBLEND_OT_camera_view(bpy.types.Operator):
    bl_idname = "mcblend.camera_view"
    bl_label = "Camera View"
    bl_description = "Show the active imported camera in this viewport without modifying the timeline"

    @classmethod
    def poll(cls, context):
        return bool(context.scene.camera and context.area and context.area.type == "VIEW_3D")

    def execute(self, context):
        space = context.space_data
        if space.region_3d is None:
            return {"CANCELLED"}
        space.region_3d.view_perspective = "CAMERA"
        return {"FINISHED"}


class MCBLEND_PT_shots(bpy.types.Panel):
    bl_label = "Minecraft Replay"
    bl_idname = "MCBLEND_PT_shots"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MCBlend"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        state = context.scene.mcblend_ui
        if is_locked(context.scene):
            layout.label(text="Optimized render copy",icon="LOCKED")
            layout.label(text="Source regions and takes locked")
            layout.label(text="Open original for replay edits",icon="INFO")
            if context.scene.camera:
                if context.scene.get("wb_mcblend_render_copy") and not locked_camera_matches(context.scene):
                    layout.label(text="Camera changed—open original!",icon="ERROR")
                layout.operator("mcblend.camera_view",icon="VIEW_CAMERA")
            return
        layout.label(text="1. Import from Minecraft")
        actions = layout.column(align=True)
        actions.scale_y = 1.45
        actions.operator("mcblend.import_clipboard", icon="PASTEDOWN")
        actions.operator("import_scene.mcblend_scene", text="Browse for Export...", icon="FILE_FOLDER")
        layout.separator()
        layout.prop(state, "shot", text="Replay")
        shot = state.shot
        if not is_shot(shot) or not collection_in_scene(context.scene, shot):
            layout.label(text="Choose an export's manifest.json", icon="INFO")
            return
        layout.label(text="2. Preview and edit")
        camera = state.camera
        layout.prop(state, "camera", text="Camera")
        if camera and camera in camera_takes(shot):
            settings = take_settings(camera)
            if settings:
                fps, frames, width, height = settings
                layout.label(text=f"{frames:,} frames  |  {fps:g} fps")
            active = context.scene.camera == camera
            if not active:
                op = layout.operator("mcblend.activate_take", icon="CAMERA_DATA")
                op.match_settings = state.match_settings
            else:
                row = layout.row()
                row.scale_y = 1.35
                row.operator("mcblend.camera_view", icon="VIEW_CAMERA")
            from .block_motion import initial_status
            baseline = initial_status(shot, camera)
            if baseline and baseline != "Frame-zero terrain verified":
                warn=layout.column(align=True)
                warn.alert=True
                warn.label(text="Initial terrain unverified",icon="ERROR")
                warn.label(text="Update mod and re-export")
        else:
            layout.label(text="Choose a camera", icon="INFO")
        if shot.get("wb_anchor"):
            layout.operator("mcblend.select_root", icon="EMPTY_AXIS")
        if shot.get("wb_skipped_sections", 0):
            layout.label(text="Some terrain was unavailable", icon="ERROR")


def _panel_shot(context):
    shot=context.scene.mcblend_ui.shot
    return shot if is_shot(shot) and collection_in_scene(context.scene,shot) else None


class MCBLEND_PT_camera_takes(bpy.types.Panel):
    bl_label = "Camera Takes"
    bl_idname = "MCBLEND_PT_camera_takes"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MCBlend"
    bl_options = {"DEFAULT_CLOSED"}
    bl_order = 4

    def draw(self,context):
        layout=self.layout
        if is_locked(context.scene):
            layout.label(text="Render copy: camera takes locked",icon="LOCKED")
            layout.label(text="Open the original editable scene")
            return
        state=context.scene.mcblend_ui
        shot=_panel_shot(context)
        if not shot:
            layout.label(text="Import a replay first",icon="INFO")
            return
        layout.prop(state,"match_settings")
        if state.camera and state.camera in camera_takes(shot):
            settings=take_settings(state.camera)
            if settings:
                fps,frames,width,height=settings
                layout.label(text=f"{width} x {height}  |  {frames} frames")
                if not state.match_settings and not scene_matches_take(context.scene,state.camera):
                    layout.label(text="Current timeline differs",icon="INFO")
            op=layout.operator("mcblend.activate_take",text="Use Camera and Settings",icon="CAMERA_DATA")
            op.match_settings=state.match_settings
        disk = layout.box()
        header = disk.row(align=True)
        header.label(text="Exported Takes")
        header.operator("mcblend.refresh_takes", text="", icon="FILE_REFRESH")
        if state.files:
            disk.template_list("MCBLEND_UL_take_files", "", state, "files", state, "file_index", rows=3)
            if 0 <= state.file_index < len(state.files):
                # INIT/INVOKE_DEFAULT is the default in a panel. For a known file, run directly.
                row = disk.row()
                row.operator_context = "EXEC_DEFAULT"
                op = row.operator("mcblend.add_take", text="Load Selected", icon="ADD")
                op.filepath = state.files[state.file_index].path
                op.match_settings = state.match_settings
        else:
            disk.label(text=state.source_status or "No takes found", icon="INFO")
        op = disk.operator("mcblend.add_take", text="Browse for a Take...", icon="FILE_FOLDER")
        op.match_settings = state.match_settings


class MCBLEND_OT_region_cursor(bpy.types.Operator):
    bl_idname="mcblend.region_cursor"
    bl_label="Use 3D Cursor"
    bl_description="Read Minecraft chunk coordinates under the Blender 3D cursor, respecting shot root transforms"
    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self,context):
        try:
            shot=selected_shot(context);root=shot['wb_anchor'];scale=float(shot['wb_scale'])
            pos=root.matrix_world.inverted() @ context.scene.cursor.location
            origin=shot['wb_mc_origin'];state=context.scene.mcblend_ui
            state.region_x=int((origin[0]+pos.x/scale)//16)
            state.region_z=int((origin[2]-pos.y/scale)//16)
            state.region_status=""
        except (ValueError,KeyError,TypeError) as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}
        return {'FINISHED'}


class MCBLEND_OT_region_load(bpy.types.Operator):
    bl_idname="mcblend.region_load"
    bl_label="Load Source Region"
    bl_description="Load missing meshes from the original capture. Sampled-only columns cannot become exact"
    bl_options={'REGISTER','UNDO'}
    next_batch: BoolProperty(default=False)
    inspect_only: BoolProperty(default=False)
    use_preview: BoolProperty(default=False)
    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self,context):
        from .region_stream import source_manifest,index_chunks,coverage,current_sections,load_missing,switch_preview,preview_index
        try:
            shot=selected_shot(context);state=context.scene.mcblend_ui
            _,data=source_manifest(shot); rows=index_chunks(data);loaded=current_sections(shot)
            if self.next_batch:
                selected=set();q=0
                from .region_stream import column_keys
                proxycols={(k[0],k[2]) for k in preview_index(data)}
                seen=set()
                for s in sorted(set(rows)-loaded):
                    col=(s[0],s[2])
                    if col in proxycols:
                        if col in seen:continue
                        seen.add(col);batch=column_keys(rows,{col})-loaded
                    else:batch={s}
                    n=sum(rows[k]['quads'] for k in batch)
                    if q+n>1_000_000:break
                    selected.update(batch);q+=n
                detail=None
            else:
                cx,cz,r=state.region_x,state.region_z,state.region_radius
                selected={s for s in rows if max(abs(s[0]-cx),abs(s[2]-cz))<=r}
                detail=coverage(data,cx,cz,r)
            if self.use_preview:
                cols={(s[0],s[2]) for s in selected};switched,protected=switch_preview(shot,cols)
                state.region_status=f'{switched} preview columns | {protected} protected dynamic columns'
                self.report({'INFO'},state.region_status);return {'FINISHED'}
            count=0 if self.inspect_only else load_missing(shot,selected)
            shot['wb_region_loaded_sections']=len(current_sections(shot))
            scope="surface exact" if data.get("terrain_coverage",{}).get("vertical_capture_mode")=="surface" else "exact"
            state.region_status=(f'{detail[0]} {scope} | {detail[1]} sampled | {detail[2]} unavailable' if detail else 'Source coverage unknown' if not self.next_batch else '')
            if not self.inspect_only:
                state.region_status+=f' | {count} sections loaded'
            self.report({'INFO'},state.region_status)
        except (ValueError,KeyError,TypeError,OSError,RuntimeError) as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}
        return {'FINISHED'}


class MCBLEND_PT_terrain_details(bpy.types.Panel):
    bl_label = "Terrain and Block States"
    bl_idname = "MCBLEND_PT_terrain_details"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MCBlend"
    bl_options = {"DEFAULT_CLOSED"}
    bl_order = 5

    def draw(self,context):
        layout=self.layout
        shot=_panel_shot(context)
        if not shot:
            layout.label(text="Import a replay first",icon="INFO")
            return
        layout.label(text=("Packed textures" if shot.get("wb_atlas_packed") else "Linked textures"),icon="PACKAGE")
        if shot.get('wb_origin_mode'):
            y=shot['wb_mc_origin'][1]
            layout.label(text=f"Z=0 at Minecraft Y={y:g}",icon="CHECKMARK" if shot['wb_origin_mode']=='player_feet' else "INFO")
            if shot['wb_origin_mode']=='region_min':layout.label(text="Fallback: no unique frame-zero player",icon="INFO")
        pieces=shot.get("wb_quads")
        if pieces is not None:
            layout.label(text=f"{pieces:,} quads")
        count=shot.get("wb_skipped_sections",0)
        if count:
            layout.label(text=f"{count} sections not loaded",icon="ERROR")

        if "wb_coverage_requested_columns" in shot:
            ground = layout.box()
            radius = shot.get("wb_coverage_radius_chunks", 0)
            ground.label(text=f"Terrain | radius {radius} chunks", icon="MESH_GRID")
            if shot.get('wb_vertical_capture_mode')=='surface':
                ground.label(text="Surface-only exact model geometry",icon="INFO")
                omitted_y=shot.get('wb_coverage_surface_omitted_sections',0)
                ground.label(text=f"{omitted_y:,} underground sections not archived",icon="INFO")
                ground.label(text="Cave shots require Full/caves re-export",icon="ERROR")
            wanted = shot["wb_coverage_requested_columns"]
            loaded = shot.get("wb_coverage_loaded_columns", 0)
            captured = shot.get("wb_coverage_captured_columns", 0)
            ground.label(text=f"{captured:,} captured | {loaded:,} loaded")
            ground.label(text=f"{wanted:,} requested columns")
            unloaded = shot.get("wb_coverage_unloaded_columns", 0)
            omitted = shot.get("wb_coverage_budget_omitted_columns", 0)
            lost = shot.get("wb_coverage_lost_columns", 0)
            if unloaded or omitted or lost:
                ground.label(text=f"{unloaded:,} unloaded | {omitted:,} budget | {lost:,} lost", icon="ERROR")
            for layer in sorted((c for c in shot.children if "wb_lod_tier" in c),
                                key=lambda c: (c["wb_lod_tier"], c["wb_lod_stride"])):
                row = ground.row(align=True)
                row.label(text=f"LOD {layer['wb_lod_tier']}  |  grid {layer['wb_lod_stride']}")
                row.prop(layer, "hide_viewport", text="", icon_only=True, invert_checkbox=True)
                row.prop(layer, "hide_render", text="", icon_only=True, invert_checkbox=True)

        if is_locked(context.scene):
            layout.label(text="Render copy: source regions locked",icon="LOCKED")
            layout.label(text="Open original for region loading")
            return

        if shot.get('wb_region_manifest_sha256') and shot.get('wb_mesh_mode')=='CHUNKS':
            region=layout.box();region.label(text="Source-backed regions",icon="MESH_GRID")
            total=shot.get('wb_region_source_sections',0);loaded=shot.get('wb_region_loaded_sections',0)
            region.label(text=f"{loaded:,} / {total:,} sections loaded",icon="ERROR" if loaded<total else "CHECKMARK")
            active_preview=shot.get('wb_region_preview_columns',0)
            if active_preview:region.label(text=f'{active_preview} sampled preview columns visible',icon='INFO')
            if loaded<total or active_preview:
                region.label(text="Load exact source for final cinematic render",icon="ERROR")
            state=context.scene.mcblend_ui
            row=region.row(align=True);row.prop(state,'region_x');row.prop(state,'region_z')
            region.prop(state,'region_radius');region.operator('mcblend.region_cursor')
            op=region.operator('mcblend.region_load',text='Check Source Coverage');op.inspect_only=True
            region.operator('mcblend.region_load',text='Use Exact Source Region')
            op=region.operator('mcblend.region_load',text='Use Coarse Preview Region');op.use_preview=True
            op=region.operator('mcblend.region_load',text='Load Next 1M-Quad Batch');op.next_batch=True
            if state.region_status:region.label(text=state.region_status)
            region.label(text="Sampled-only geometry needs re-export for exact detail",icon="INFO")

        states = layout.box()
        states.label(text="Block states (manual snapshots)",icon="TIME")
        states.operator("mcblend.add_block_state",icon="ADD")
        states.label(text="Same compact export bounds required",icon="INFO")
        for c in sorted((c for c in shot.children if c.get("wb_block_state_frame")),key=lambda c:c["wb_block_state_frame"]):
            states.label(text=f"Frame {c['wb_block_state_frame']}: {c.name}")


class MCBLEND_PT_advanced_take(bpy.types.Panel):
    bl_label = "Replay Data and Effects"
    bl_idname = "MCBLEND_PT_advanced_take"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MCBlend"
    bl_options = {"DEFAULT_CLOSED"}
    bl_order = 6

    def draw(self,context):
        layout=self.layout
        state=context.scene.mcblend_ui
        shot=_panel_shot(context)
        if not shot or not state.camera or state.camera not in camera_takes(shot):
            layout.label(text="Choose a replay camera",icon="INFO")
            return
        saved=layout
        from .block_motion import bundle_for
        blocks=bundle_for(shot,state.camera)
        if blocks is not None:
            saved.label(text=f"{blocks['wb_block_variants']} automatic block states",icon="TIME")
            if blocks.get("wb_block_truncated"):saved.label(text="Block states are partial",icon="ERROR")
            from .block_motion import initial_status
            baseline=initial_status(shot,state.camera)
            if baseline=="Frame-zero terrain verified":
                saved.label(text=baseline,icon="CHECKMARK")
            else:
                saved.label(text="Initial terrain unverified",icon="ERROR")
                saved.label(text="Update mod and re-export")

        elif state.camera.get("wb_block_warning"):
            saved.label(text="Block motion not imported",icon="ERROR")
        from .particles import draw_controls
        draw_controls(saved,shot,state.camera)
        from .environment import draw_controls as environment_controls
        environment_controls(saved,shot,state.camera)
        bundle = entities_for(shot, state.camera)
        if bundle is not None:
            saved.label(text=f"{bundle['wb_entity_count']} tracks | {bundle['wb_player_proxy_count']} player rigs")
            if bundle.get("wb_actual_players"):
                saved.label(text=f"{bundle['wb_actual_players']} actual player models | {bundle['wb_actual_player_parts']} parts",icon="MESH_CUBE")
            if bundle.get("wb_actual_items"):
                saved.label(text=f"{bundle['wb_actual_items']} item owners | {bundle['wb_actual_item_parts']} parts",icon="MESH_CUBE")
            if bundle.get("wb_actual_blocks"):
                saved.label(text=f"{bundle['wb_actual_blocks']} block entities | {bundle['wb_actual_block_parts']} parts",icon="MESH_CUBE")
            if bundle.get("wb_actual_mobs"):
                saved.label(text=f"{bundle['wb_actual_mobs']} actual mob bodies · {bundle['wb_actual_parts']} parts",icon="MESH_CUBE")
            if bundle.get("wb_actual_moving_parts",0):saved.label(text=f"{bundle['wb_actual_moving_parts']} moving block parts",icon="TIME")
            if bundle.get("wb_actual_sign_lines",0):saved.label(text=f"{bundle['wb_actual_sign_lines']} sign lines",icon="FONT_DATA")
            if bundle.get("wb_actual_glint_parts",0):saved.label(text=f"{bundle['wb_actual_glint_parts']} enchantment glint parts",icon="SHADING_RENDERED")
            if bundle.get("wb_model_capture_partial"):saved.label(text="Models partially captured",icon="ERROR")
            if bundle.get("wb_actual_model_warning"):
                saved.label(text="Actual mob models unavailable",icon="ERROR")
            if bundle.get("wb_mob_mesh_count"):
                saved.label(text=f"{bundle['wb_mob_mesh_count']} editable mob rigs", icon="ARMATURE_DATA")
            if bundle.get("wb_locator_count"):
                saved.label(text=f"{bundle['wb_locator_count']} types shown as locators", icon="INFO")
            if bundle.get("wb_player_skin_count"):
                saved.label(text=f"{bundle['wb_player_skin_count']} captured skins")
            if bundle.get("wb_skin_fallback_count"):
                saved.label(text="Some skins could not be loaded", icon="ERROR")
            if bundle.get("wb_entity_truncated"):
                saved.label(text="Entity capture was truncated", icon="ERROR")
        else:
            if state.camera.get("wb_entities_warning"):
                saved.label(text="Entity sidecar does not match", icon="ERROR")
            saved.operator("mcblend.load_entities", icon="ARMATURE_DATA")


classes = (
    MCBLEND_PG_take_file, MCBLEND_PG_scene, MCBLEND_UL_take_files,
    MCBLEND_OT_refresh_takes, MCBLEND_OT_add_take, MCBLEND_OT_activate_take,
    MCBLEND_OT_select_root, MCBLEND_OT_load_entities, MCBLEND_OT_import_clipboard,
    MCBLEND_OT_camera_view, MCBLEND_OT_region_cursor, MCBLEND_OT_region_load, MCBLEND_PT_shots, MCBLEND_PT_camera_takes,
    MCBLEND_PT_terrain_details, MCBLEND_PT_advanced_take,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.mcblend_ui = PointerProperty(type=MCBLEND_PG_scene)


def unregister():
    del bpy.types.Scene.mcblend_ui
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

