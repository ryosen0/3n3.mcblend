"""Import a complete, portable WorldBridge scene in one pass."""
from contextlib import contextmanager
import math
import os
from pathlib import Path

import bpy

from .camera import activate_camera_take, check_camera_pair, import_camera, read_camera
from .importer import import_manifest
from .entities import activate_entity_take, try_load_entities
from .wbc import read_manifest, export_asset
from .render_copy_state import require_editable


@contextmanager
def _transaction(scene):
    # Only track datablocks this importer creates. Existing VFX and atlas images are not touched.
    groups = [getattr(bpy.data, name) for name in
              ("objects", "collections", "meshes", "curves", "cameras", "lights", "actions", "materials", "images")]
    before = [{x.as_pointer() for x in group} for group in groups]
    render = scene.render
    attrs = ("fps", "fps_base", "resolution_x", "resolution_y", "resolution_percentage",
             "pixel_aspect_x", "pixel_aspect_y")
    settings = {name: getattr(render, name) for name in attrs}
    start, end, frame, sub, cam = (scene.frame_start, scene.frame_end, scene.frame_current,
                                  scene.frame_subframe, scene.camera)
    try:
        yield
    except Exception:
        for group, snapshot in zip(groups, before):
            for block in list(group):
                if block.as_pointer() not in snapshot:
                    group.remove(block, do_unlink=True)
        for key, value in settings.items():
            setattr(render, key, value)
        scene.camera = cam
        activate_entity_take(scene, cam)
        from .block_motion import activate_block_take
        activate_block_take(scene,cam)
        from .particles import activate_particle_take
        activate_particle_take(scene,cam)
        from .environment import activate_environment_take
        activate_environment_take(scene,cam)
        if start > scene.frame_end:
            scene.frame_end = end
        scene.frame_start, scene.frame_end = start, end
        scene.frame_set(frame, subframe=sub)
        raise


def collection_in_scene(scene, collection):
    if not scene or not collection:
        return False
    return scene.collection == collection or collection in scene.collection.children_recursive



def _offset(origin, scale):
    x, y, z = origin
    return (-x * scale, z * scale, -y * scale)


def attach_camera_take(collection, camera_path, match_settings=False, new_copy=False, include_entities=True):
    scene = bpy.context.scene
    require_editable(scene,collection)
    if not collection_in_scene(scene, collection) or "wb_mc_origin" not in collection:
        raise ValueError("Select an imported 3n3.mcblend shot")
    camera = Path(camera_path).resolve()
    expected = os.path.normcase(str(camera))
    if not new_copy:
        for obj in collection.objects:
            path = obj.get("wb_camera_file")
            if obj.type == "CAMERA" and path and os.path.normcase(path) == expected:
                activate_camera_take(scene, obj, match_settings=match_settings)
                if include_entities:
                    try_load_entities(collection, obj)
                from .block_motion import try_load_block_motion
                try_load_block_motion(collection,obj)
                from .particles import try_load_particles
                try_load_particles(collection,obj)
                from .environment import try_load_environment
                try_load_environment(collection,obj)
                from .pack_swap import inherit_pack
                inherit_pack(collection)
                return obj, True
    data = read_camera(camera)
    check_camera_pair(collection.get("wb_source"), collection.get("wb_shot_id"), data)
    anchor = collection.get("wb_anchor")
    if anchor and collection.objects.get(anchor.name) != anchor:
        raise ValueError("Shot root was unlinked; restore it before loading another take")
    scale = float(collection["wb_scale"])
    with _transaction(scene):
        result = import_camera(
            camera, scale=scale, offset=_offset(collection["wb_mc_origin"], scale),
            link_export_folder=False, collection=collection, validated_data=data,
            parent=anchor, match_settings=match_settings,
        )
    cam = bpy.data.objects[result["camera"]]
    if include_entities:
        try_load_entities(collection, cam)
    from .block_motion import try_load_block_motion
    try_load_block_motion(collection,cam)
    from .particles import try_load_particles
    try_load_particles(collection,cam)
    from .environment import try_load_environment
    try_load_environment(collection,cam)
    from .pack_swap import inherit_pack
    inherit_pack(collection)
    return cam, False


def import_scene(manifest_path, camera_path=None, include_camera=True, pack_atlas=True,
                 rebase=True, scale=1.0, mode="CHUNKS", emissive_strength=3.0, include_entities=True, stream_radius=-1, origin_override=None, origin_player=None):
    require_editable(bpy.context.scene)
    manifest_path = Path(manifest_path).resolve()
    base = manifest_path.parent
    data = read_manifest(manifest_path)
    atlas_path = export_asset(base, data.get("atlas", {}).get("file", "atlas.png"))
    # Validate file references before creating anything; binary validation happens during the import.
    for entry in data.get("chunks", []):
        export_asset(base, entry["file"])
    scale = float(scale)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("Scale must be finite and positive")
    explicit = bool(camera_path)
    camera = Path(camera_path).resolve() if explicit else base / "camera.json"
    camera_data = read_camera(camera) if include_camera and (explicit or camera.is_file()) else None
    if camera_data:
        check_camera_pair(data.get("source"), data.get("shot_id"), camera_data)
    from .origin import resolve_origin
    origin,origin_mode,origin_reason=resolve_origin(data,camera_data,camera,rebase,origin_player)
    if origin_override is not None:
        origin=tuple(float(v) for v in origin_override)
        if len(origin)!=3 or not all(math.isfinite(v) for v in origin):raise ValueError('Invalid inherited shot origin')
        origin_mode='inherited';origin_reason='Same origin as parent shot'
    offset=_offset(origin,scale)
    included=None;protected=set()
    if stream_radius>=0:
        if mode!='CHUNKS':raise ValueError('Streaming preview requires chunk meshes')
        from .region_stream import initial_sections, protected_sections
        protected=protected_sections(camera_data,data,camera) if camera_data else set()
        included=initial_sections(data,int(stream_radius),protected)
        if not included:raise ValueError('Preview contains no geometry; choose a bigger radius')
    with _transaction(bpy.context.scene):
        stats = import_manifest(manifest_path, scale=scale, offset=offset, mode=mode,
                                emissive_strength=emissive_strength, pack_atlas=pack_atlas, group_lods=True, included_sections=included)
        collection = bpy.data.collections[stats["collection"]]
        # Save the sprite map at import so packs can still be changed after moving the .blend.
        from .pack_swap import cache_atlas_metadata
        cache_atlas_metadata(collection, data, atlas_path)
        collection["wb_region_streaming"] = included is not None
        if protected:
            from .region_stream import remember_protected
            remember_protected(collection,protected)
        collection["wb_mc_origin"] = origin
        collection["wb_origin_mode"]=origin_mode
        collection["wb_origin_reason"]=origin_reason
        collection["wb_scale"] = scale
        collection["wb_quads"] = stats["quads"]
        collection["wb_atlas_packed"] = pack_atlas
        if data.get("shot_id"):
            collection["wb_shot_id"] = data["shot_id"]
        anchor = bpy.data.objects.new(f"{collection.name} | Shot Root", None)
        anchor.empty_display_type = "PLAIN_AXES"
        anchor.empty_display_size = 0.6
        collection.objects.link(anchor)
        collection["wb_anchor"] = anchor
        for obj in collection.all_objects:
            if obj.type == "MESH":
                obj.parent = anchor
        stats["skipped_sections"] = len(data.get("skipped_sections", []))
        collection["wb_skipped_sections"] = stats["skipped_sections"]
        stats["frames"] = 0
        stats["entities"] = 0
        stats["entity_warning"] = ""
        if camera_data:
            result = import_camera(camera, scale=scale, offset=offset, link_export_folder=False,
                                   collection=collection, validated_data=camera_data, parent=anchor)
            stats["frames"] = result["frames"]
            if include_entities:
                cam = bpy.data.objects[result["camera"]]
                bundle = try_load_entities(collection, cam)
                if bundle is not None:
                    stats["entities"] = bundle["wb_entity_count"]
                stats["entity_warning"] = cam.get("wb_entities_warning", "")
            from .block_motion import try_load_block_motion
            try_load_block_motion(collection,bpy.data.objects[result["camera"]])
            from .particles import try_load_particles
            try_load_particles(collection,bpy.data.objects[result["camera"]])
            from .environment import try_load_environment
            try_load_environment(collection,bpy.data.objects[result["camera"]])
        if data.get("animated_pack"):
            try:
                from .pack_swap import apply_pack
                apply_pack(collection,export_asset(base,data["animated_pack"]),animate=True,original=True)
                collection["wb_original_animations"]=True
            except (OSError,ValueError,TypeError,RuntimeError,KeyError) as exc:
                collection["wb_original_animation_warning"]=str(exc)
    return stats

