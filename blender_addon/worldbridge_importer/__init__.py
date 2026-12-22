bl_info = {
    "name": "3n3.mcblend / WorldBridge",
    "author": "3n3",
    "version": (1, 11, 1),
    "blender": (4, 5, 0),
    "location": "3D View > Sidebar > MCBlend; File > Import > 3n3.mcblend Scene",
    "description": "Import wbridge v1 block geometry exports and animated Flashback camera tracks",
    "category": "Import-Export",
}

import bpy
from . import lookdev, pack_swap, block_states
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, StringProperty, IntProperty
from bpy_extras.io_utils import ImportHelper

from .camera import import_camera
from .importer import import_manifest
from .scene import collection_in_scene, import_scene
from . import sidebar, skin_swap, render_optimization
from .render_copy_state import is_locked


class IMPORT_SCENE_OT_worldbridge(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.worldbridge"
    bl_label = "WorldBridge (manifest.json)"
    bl_description = "Import a WorldBridge v1 export from its manifest.json"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="manifest.json;*.json", options={"HIDDEN"})

    scale: FloatProperty(
        name="Scale",
        description="Blender units per Minecraft block",
        default=1.0,
        min=0.0001,
    )
    offset: FloatVectorProperty(
        name="Offset",
        description="Offset added to the imported geometry",
        size=3,
        default=(0.0, 0.0, 0.0),
        subtype="TRANSLATION",
    )
    mode: EnumProperty(
        name="Chunk handling",
        items=[
            ("CHUNKS", "One object per chunk", "Create one mesh object per .wbc chunk section"),
            ("MATERIALS", "Merge chunks by material", "Create one mesh object per material across all chunks"),
        ],
        default="CHUNKS",
    )
    emissive_strength: FloatProperty(
        name="Emissive strength",
        description="Multiplier for per-quad emission (0 disables emission)",
        default=3.0,
        min=0.0,
    )

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self, context):
        try:
            stats = import_manifest(self.filepath, scale=self.scale, offset=tuple(self.offset), mode=self.mode,
                                    emissive_strength=self.emissive_strength)
        except Exception as exc:
            self.report({"ERROR"}, f"WorldBridge import failed: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"WorldBridge: imported {stats['objects']} objects, {stats['quads']} quads in {stats['seconds']:.2f}s")
        return {"FINISHED"}


class IMPORT_SCENE_OT_worldbridge_camera(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.worldbridge_camera"
    bl_label = "WorldBridge Camera (camera.json)"
    bl_description = "Import a WorldBridge camera.json as an animated Blender camera"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="camera.json;*.json", options={"HIDDEN"})

    scale: FloatProperty(
        name="Scale",
        description="Blender units per Minecraft block (same as geometry importer)",
        default=1.0,
        min=0.0001,
    )
    offset: FloatVectorProperty(
        name="Offset",
        description="Offset added to the camera position (same as geometry importer)",
        size=3,
        default=(0.0, 0.0, 0.0),
        subtype="TRANSLATION",
    )
    link_export_folder: BoolProperty(
        name="Link to export folder",
        description="Also import manifest.json geometry from the same folder when present",
        default=True,
    )
    mode: EnumProperty(
        name="Geometry chunk handling",
        items=[
            ("CHUNKS", "One object per chunk", "Geometry import: one object per .wbc chunk section"),
            ("MATERIALS", "Merge chunks by material", "Geometry import: one object per material"),
        ],
        default="CHUNKS",
    )
    emissive_strength: FloatProperty(
        name="Emissive strength",
        description="Multiplier for per-quad emission on imported geometry (0 disables emission)",
        default=3.0,
        min=0.0,
    )

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def execute(self, context):
        try:
            stats = import_camera(self.filepath, scale=self.scale, offset=tuple(self.offset),
                                  link_export_folder=self.link_export_folder, mode=self.mode,
                                  emissive_strength=self.emissive_strength)
        except Exception as exc:
            self.report({"ERROR"}, f"WorldBridge camera import failed: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"WorldBridge: imported camera ({stats['frames']} frames, "
                              f"geometry objects {stats['geometry_objects']}) in {stats['seconds']:.2f}s")
        return {"FINISHED"}


def _origin_player_items(self,context):
    from .origin import origin_items
    if not getattr(self,'include_camera',False) or not getattr(self,'rebase',False):
        return origin_items('')
    return origin_items(bpy.path.abspath(self.filepath) if self.filepath else '',
                        bpy.path.abspath(self.camera_path) if self.camera_path else None)


class IMPORT_SCENE_OT_mcblend_scene(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.mcblend_scene"
    bl_label = "3n3.mcblend Scene (manifest.json)"
    bl_description = "Import Minecraft geometry, textures and optional Flashback camera together"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".json"
    filter_glob: StringProperty(default="manifest.json;*.json", options={"HIDDEN"})
    include_camera: BoolProperty(name="Import camera", default=True)
    include_entities: BoolProperty(name="Import matching entity tracks", default=True)
    camera_path: StringProperty(name="Camera override", subtype="FILE_PATH",
                                description="Blank uses camera.json next to the manifest")
    pack_atlas: BoolProperty(name="Pack textures into .blend", default=True)
    rebase: BoolProperty(name="Center world near Blender origin", default=True)
    scale: FloatProperty(name="Meters per block", default=1.0, min=0.0001)
    mode: EnumProperty(name="Mesh layout", items=[
        ("CHUNKS", "Chunk meshes", "Keep each chunk section editable"),
        ("MATERIALS", "Merge by material", "Fewer objects; more memory during import")])
    emissive_strength: FloatProperty(name="Emission", default=3.0, min=0.0)
    streaming_preview: BoolProperty(name="Streamed terrain preview", default=False,
        description="Leave terrain outside the preview radius on disk. A partial scene is not suitable for final render until all required regions are loaded")
    stream_radius: IntProperty(name="Preview radius (chunks)", default=16, min=1, max=128)
    origin_player: EnumProperty(name="Origin player (feet at Z=0)",items=_origin_player_items)

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not is_locked(context.scene))

    def draw(self, context):
        for name in ("include_camera", "camera_path", "include_entities", "pack_atlas", "rebase", "scale", "mode", "emissive_strength"):
            row = self.layout.row()
            row.enabled = name not in ("camera_path", "include_entities") or self.include_camera
            row.prop(self, name)

        if self.include_camera and self.rebase:
            self.layout.prop(self,"origin_player")
        self.layout.prop(self,"streaming_preview")
        if self.streaming_preview:
            self.layout.prop(self,"stream_radius")
            self.layout.label(text="Preview has missing geometry until regions are loaded",icon="ERROR")

    def execute(self, context):
        try:
            stats = import_scene(self.filepath, camera_path=bpy.path.abspath(self.camera_path) if self.camera_path else None,
                                 include_camera=self.include_camera, pack_atlas=self.pack_atlas, rebase=self.rebase,
                                 scale=self.scale, mode=self.mode, emissive_strength=self.emissive_strength,
                                 include_entities=self.include_entities,stream_radius=self.stream_radius if self.streaming_preview else -1,
                                 origin_player=self.origin_player if self.include_camera and self.rebase else None)
        except Exception as exc:
            self.report({"ERROR"}, f"3n3.mcblend: {exc}")
            return {"CANCELLED"}
        sidebar.select_import(context, stats["collection"])
        skipped = stats["skipped_sections"]
        alert = stats["entity_warning"]
        shot = bpy.data.collections[stats["collection"]]
        from .block_motion import initial_status
        baseline=initial_status(shot,context.scene.camera)
        block_alert=baseline if baseline and baseline!="Frame-zero terrain verified" else ""
        requested = shot.get("wb_coverage_requested_columns", 0)
        captured = shot.get("wb_coverage_captured_columns", 0)
        coverage = (f"{captured:,}/{requested:,} columns captured" if requested
                    else f"{skipped} skipped sections")
        self.report({"WARNING" if skipped or alert or block_alert or captured < requested else "INFO"},
                    f"{stats['quads']:,} quads | {stats['frames']} camera frames | "
                    f"{stats['entities']} entities | {coverage}"
                    + (f" | Entity import: {alert}" if alert else "") + (f" | {block_alert}" if block_alert else ""))
        return {"FINISHED"}


def menu_func_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_mcblend_scene.bl_idname)
    self.layout.operator(IMPORT_SCENE_OT_worldbridge.bl_idname, text="WorldBridge (manifest.json)")
    self.layout.operator(IMPORT_SCENE_OT_worldbridge_camera.bl_idname, text="WorldBridge Camera (camera.json)")


def register():
    from . import environment
    environment.register()
    lookdev.register()
    pack_swap.register()
    block_states.register()
    bpy.utils.register_class(IMPORT_SCENE_OT_mcblend_scene)
    bpy.utils.register_class(IMPORT_SCENE_OT_worldbridge)
    bpy.utils.register_class(IMPORT_SCENE_OT_worldbridge_camera)
    sidebar.register()
    skin_swap.register()
    render_optimization.register()
    from . import horizon
    horizon.register()
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)


def unregister():
    from . import environment
    environment.unregister()
    block_states.unregister()
    pack_swap.unregister()
    lookdev.unregister()
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    from . import horizon
    horizon.unregister()
    render_optimization.unregister()
    skin_swap.unregister()
    sidebar.unregister()
    bpy.utils.unregister_class(IMPORT_SCENE_OT_worldbridge_camera)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_worldbridge)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_mcblend_scene)


