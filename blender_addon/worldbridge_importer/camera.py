"""WorldBridge camera.json importer: animated Blender camera with per-frame keys."""

import json
import math
import time
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

from .importer import import_manifest
from .entities import activate_entity_take
from .wbc import read_manifest

# MC (x, y, z) -> Blender (x, -z, y) is a +90 degree rotation around X.
BASIS_Q = Quaternion((1.0, 0.0, 0.0), math.pi / 2.0)
SENSOR_HEIGHT = 24.0


def mc_camera_quaternion(yaw, pitch, roll):
    qy = Quaternion((0.0, 1.0, 0.0), math.pi - math.radians(yaw))
    qx = Quaternion((1.0, 0.0, 0.0), -math.radians(pitch))
    qz = Quaternion((0.0, 0.0, 1.0), math.radians(roll))
    return BASIS_Q @ (qy @ qx @ qz)


def lens_from_vertical_fov(fov_degrees):
    fov = max(0.01, min(179.0, float(fov_degrees)))
    return 0.5 * SENSOR_HEIGHT / math.tan(math.radians(fov) / 2.0)


def read_camera(camera_path):
    data = json.loads(Path(camera_path).read_text(encoding="utf-8"))
    if data.get("format") != "wbridge-camera" or data.get("version") != 1:
        raise ValueError("Unsupported WorldBridge camera format/version")
    frames = data.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("camera.json has no frames")
    if data.get("frame_count", len(frames)) != len(frames):
        raise ValueError("camera.json frame count does not match the data")
    fps = float(data.get("fps", 30.0))
    aspect = float(data.get("aspect", 16.0 / 9.0))
    if not math.isfinite(fps) or not 1 <= fps <= 240 or not math.isfinite(aspect) or aspect <= 0:
        raise ValueError("Invalid camera FPS or aspect ratio")
    dims = tuple(int(data.get(key) or 0) for key in ("width", "height"))
    if any(v < 0 or v > 65536 for v in dims) or (not all(dims) and round(1920 / aspect) > 65536):
        raise ValueError("Invalid camera resolution")
    names = ("x", "y", "z", "yaw", "pitch", "roll", "fov", "day_time", "rain_level", "thunder_level")
    optional = {"roll", "day_time", "rain_level", "thunder_level"}
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict) or frame.get("frame", index) != index:
            raise ValueError(f"Invalid frame number at camera frame {index}")
        try:
            values = [float(frame.get(k, 0) if k in optional else frame[k]) for k in names]
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(f"Invalid pose at camera frame {index}: {exc}") from exc
        if not all(map(math.isfinite, values)) or not 0 < float(frame["fov"]) < 180:
            raise ValueError(f"Invalid pose at camera frame {index}")
    return data


def check_camera_pair(world_source, world_id, camera_data):
    camera_source, camera_id = camera_data.get("source"), camera_data.get("shot_id")
    if world_source and camera_source and world_source != camera_source:
        raise ValueError(f"Geometry source is {world_source}, camera is {camera_source}")
    if (world_id or camera_id) and world_id != camera_id:
        raise ValueError("Camera take belongs to a different shot (shot_id mismatch)")


def take_settings(camera):
    try:
        fps = float(camera["wb_fps"])
        frames = int(camera["wb_frame_count"])
        width = int(camera["wb_width"])
        height = int(camera["wb_height"])
    except (KeyError, ValueError, TypeError):
        return None  # Older imported cameras can still be activated.
    return fps, frames, width, height


def scene_matches_take(scene, camera):
    spec = take_settings(camera)
    if spec is None:
        return True
    fps, frames, width, height = spec
    render = scene.render
    return (math.isclose(render.fps / render.fps_base, fps, rel_tol=1e-6)
            and (scene.frame_start, scene.frame_end) == (1, frames)
            and (render.resolution_x, render.resolution_y, render.resolution_percentage) == (width, height, 100)
            and (render.pixel_aspect_x, render.pixel_aspect_y) == (1.0, 1.0))


def activate_camera_take(scene, camera, match_settings=False):
    from .render_copy_state import require_editable
    require_editable(scene)
    if scene.objects.get(camera.name) != camera:
        raise ValueError("Camera is not linked in this scene")
    spec = take_settings(camera)
    if match_settings and spec is not None:
        fps, frames, width, height = spec
        scene.render.fps = max(1, int(round(fps)))
        scene.render.fps_base = scene.render.fps / fps
        scene.frame_start = 1
        scene.frame_end = frames
        scene.render.resolution_x = width
        scene.render.resolution_y = height
        scene.render.resolution_percentage = 100
        scene.render.pixel_aspect_x = 1.0
        scene.render.pixel_aspect_y = 1.0
        scene.frame_set(1)
    scene.camera = camera
    activate_entity_take(scene, camera)
    from .block_motion import activate_block_take
    activate_block_take(scene,camera)
    from .particles import activate_particle_take
    activate_particle_take(scene,camera)
    from .environment import activate_environment_take
    activate_environment_take(scene,camera)


def import_camera(camera_path, scale=1.0, offset=(0.0, 0.0, 0.0), link_export_folder=True, mode="CHUNKS",
                  emissive_strength=3.0, collection=None, validated_data=None, parent=None, match_settings=True):
    from .render_copy_state import require_editable
    require_editable(bpy.context.scene,collection)
    t0 = time.perf_counter()
    camera_path = Path(camera_path).resolve()
    base = camera_path.parent
    data = validated_data if validated_data is not None else read_camera(camera_path)
    frames = data["frames"]
    export_name = base.name
    geometry_objects = 0
    if link_export_folder and collection is None:
        manifest_path = base / "manifest.json"
        if manifest_path.is_file():
            manifest = read_manifest(manifest_path)
            check_camera_pair(manifest.get("source"), manifest.get("shot_id"), data)
            stats = import_manifest(manifest_path, scale=scale, offset=offset, mode=mode, emissive_strength=emissive_strength)
            geometry_objects = stats["objects"]
            collection = bpy.data.collections.get(stats["collection"])
        else:
            print(f"WorldBridge: link to export folder requested but {manifest_path} does not exist")
    if collection is None:
        collection = bpy.data.collections.new(f"{export_name} Camera")
        bpy.context.scene.collection.children.link(collection)

    scale = float(scale)
    offset = Vector(tuple(offset))
    scene = bpy.context.scene
    fps = float(data.get("fps", 30.0))
    width = int(data.get("width") or 0)
    height = int(data.get("height") or 0)
    aspect = float(data.get("aspect") or (16.0 / 9.0))
    if width <= 0 or height <= 0:
        width = 1920
        height = max(4, int(round(width / aspect)))

    take_name = f"{collection.name} · {camera_path.stem}"
    cam_data = bpy.data.cameras.new(take_name)
    cam_data.sensor_fit = "VERTICAL"
    cam_data.sensor_height = SENSOR_HEIGHT
    cam_data.clip_start = 0.05
    cam_obj = bpy.data.objects.new(take_name, cam_data)
    collection.objects.link(cam_obj)
    cam_obj.rotation_mode = "QUATERNION"
    if parent is not None:
        cam_obj.parent = parent

    pref = bpy.context.preferences.edit
    old_interpolation = pref.keyframe_new_interpolation_type
    pref.keyframe_new_interpolation_type = "LINEAR"
    prev_q = None
    try:
        for idx, frame in enumerate(frames):
            frame_number = idx + 1
            loc = Vector((float(frame["x"]), -float(frame["z"]), float(frame["y"]))) * scale + offset
            q = mc_camera_quaternion(float(frame["yaw"]), float(frame["pitch"]), float(frame.get("roll", 0.0)))
            if prev_q is not None and prev_q.dot(q) < 0.0:
                q.negate()
            prev_q = q
            cam_obj.location = loc
            cam_obj.rotation_quaternion = q
            cam_obj.keyframe_insert(data_path="location", frame=frame_number)
            cam_obj.keyframe_insert(data_path="rotation_quaternion", frame=frame_number)
            cam_data.lens = lens_from_vertical_fov(frame["fov"])
            cam_data.keyframe_insert(data_path="lens", frame=frame_number)
            cam_obj["mc_day_time"] = int(round(float(frame.get("day_time", 0))))
            cam_obj.keyframe_insert(data_path='["mc_day_time"]', frame=frame_number)
            cam_obj["mc_rain"] = float(frame.get("rain_level", 0.0))
            cam_obj.keyframe_insert(data_path='["mc_rain"]', frame=frame_number)
            cam_obj["mc_thunder"] = float(frame.get("thunder_level", 0.0))
            cam_obj.keyframe_insert(data_path='["mc_thunder"]', frame=frame_number)
    finally:
        pref.keyframe_new_interpolation_type = old_interpolation

    cam_obj["wb_camera_format"] = data.get("format", "wbridge-camera")
    if data.get("shot_id"):
        cam_obj["wb_shot_id"] = data["shot_id"]
    if data.get("dimension"):
        cam_obj["wb_dimension"] = data["dimension"]
    cam_obj["wb_format_version"] = int(data.get("version", 1))
    cam_obj["wb_source"] = data.get("source", "")
    cam_obj["wb_mode"] = data.get("mode", "")
    cam_obj["wb_fps"] = fps
    cam_obj["wb_width"] = width
    cam_obj["wb_height"] = height
    cam_obj["wb_frame_count"] = len(frames)
    cam_obj["wb_replay_start_tick"] = int(data.get("replay_start_tick", 0))
    cam_obj["wb_replay_end_tick"] = int(data.get("replay_end_tick", 0))
    cam_obj["wb_camera_file"] = str(camera_path)
    cam_obj["wb_export_folder"] = str(base)
    cam_obj["wb_has_environment"] = any(("day_time" in fr or "rain_level" in fr) for fr in frames)
    # Make the newly created animation evaluate at the current edit frame immediately.
    if not match_settings:
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    activate_camera_take(scene, cam_obj, match_settings=match_settings)
    collection["wb_camera_imported"] = True
    elapsed = time.perf_counter() - t0
    print(f"WorldBridge: imported camera with {len(frames)} keyframes (fps={fps}, {width}x{height}, "
          f"geometry_objects={geometry_objects}) in {elapsed:.2f}s from {camera_path}")
    return {"camera": cam_obj.name, "frames": len(frames), "geometry_objects": geometry_objects, "seconds": elapsed,
            "collection": collection.name}

