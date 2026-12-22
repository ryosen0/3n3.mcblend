"""Replay entity motion: native Blender tracks and clearly labelled player proxies."""
from pathlib import Path
import json
import math

import bpy

from .player_skin import skin_materials, skin_uv

FORMAT = "wbridge-entities"
MAX_SIDECAR = 192 * 1024 * 1024
MAX_SAMPLES = 1_000_000


def sidecar_for(camera):
    base = Path(camera["wb_camera_file"])
    return base.with_name(f"{base.stem}.entities.json")


def entities_for(shot, camera):
    return next((child for child in shot.children if child.get("wb_entity_camera") == camera), None)


def activate_entity_take(scene, camera):
    for child in scene.collection.children_recursive:
        if "wb_entity_camera" in child:
            inactive = child.get("wb_entity_camera") != camera
            child.hide_viewport = inactive
            child.hide_render = inactive


def _check_numeric(raw, keys):
    result = []
    for key in keys:
        v = float(raw[key])
        if not math.isfinite(v):
            raise ValueError(f"Entity sample has invalid {key}")
        result.append(v)
    return result


def read_entity_sidecar(path, camera):
    if path.stat().st_size > MAX_SIDECAR:
        raise ValueError("Entity sidecar over the safety limit; export a shorter take")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != 1:
        raise ValueError("Unknown entity sidecar format or version")
    if data.get("coordinate_system") != "minecraft":
        raise ValueError("Entity tracks are not in Minecraft coordinates")
    if data.get("shot_id") != camera.get("wb_shot_id"):
        raise ValueError("Entity sidecar belongs to a different shot")
    duration = data.get("frame_count")
    fps = float(data.get("fps", 0))
    if duration != camera["wb_frame_count"] or not math.isclose(fps, camera["wb_fps"], rel_tol=1e-6):
        raise ValueError("Entity frame count or FPS does not match the camera take")
    dimension = data.get("dimension")
    if camera.get("wb_dimension") and dimension != camera["wb_dimension"]:
        raise ValueError("Entity and camera dimensions do not match")
    tracks = data.get("tracks")
    if not isinstance(tracks, list):
        raise ValueError("Missing entity tracks")
    total = 0
    identifiers = set()
    for track in tracks:
        if not isinstance(track, dict) or not isinstance(track.get("id"), str) or not track["id"]:
            raise ValueError("Entity track has no identifier")
        if track["id"] in identifiers or not isinstance(track.get("type"), str):
            raise ValueError("Duplicate entity identifier or missing type")
        identifiers.add(track["id"])
        samples = track.get("samples")
        if not isinstance(samples, list) or not samples:
            raise ValueError("Entity track has no samples")
        total += len(samples)
        if total > MAX_SAMPLES:
            raise ValueError("Too many entity samples; export a shorter take")
        last = -1
        for row in samples:
            if not isinstance(row, dict):
                raise ValueError("Invalid entity sample")
            frame = row.get("frame")
            if type(frame) is not int or frame <= last or frame >= duration:
                raise ValueError("Entity frames must increase within the camera range")
            last = frame
            _check_numeric(row, ("x", "y", "z", "yaw", "pitch"))
            _check_numeric(row, [p for p in ("body_yaw", "head_yaw", "walk_phase", "walk_speed", "attack", "width", "height") if p in row])
            if "visible" in row and type(row["visible"]) is not bool:
                raise ValueError("Entity visibility is invalid")
    return data


class Curves:
    """Fill native pose/visibility keyframes in batches (rather than scene updates per key)."""
    def __init__(self, obj):
        animation = obj.animation_data_create()
        action = bpy.data.actions.new(f"{obj.name} Motion")
        slot = action.slots.new(id_type="OBJECT", name=obj.name)
        animation.action = action
        animation.action_slot = slot
        layer = action.layers.new("Replay")
        strip = layer.strips.new(type="KEYFRAME")
        self.bag = strip.channelbag(slot, ensure=True)

    def put(self, path, index, values, interpolation="LINEAR"):
        curve = self.bag.fcurves.new(data_path=path, index=index)
        keys = curve.keyframe_points
        keys.add(len(values))
        keys.foreach_set("co", [v for pair in values for v in pair])
        for key in keys:
            key.interpolation = interpolation
        curve.update()

    def vector(self, path, frames, rows):
        for i, col in enumerate(zip(*rows)):
            self.put(path, i, list(zip(frames, col)))


def empty(collection, name, size, parent=None, location=(0, 0, 0)):
    obj = bpy.data.objects.new(name, None)
    collection.objects.link(obj)
    obj.empty_display_type = "PLAIN_AXES"
    obj.empty_display_size = size
    obj.parent = parent
    obj.location = location
    return obj


def _unwrap(values):
    result = []
    for val in values:
        result.append(val if not result else result[-1] + (val - result[-1] + 180) % 360 - 180)
    return result


def _relative_angle(a, b):
    return (a - b + 180) % 360 - 180


def _visibility(rows, duration):
    state = False
    changes = {1: 0.0}
    last = -1
    for row in rows:
        index = row["frame"]
        if state and index > last + 1:
            changes[last + 2] = 0.0
            state = False
        show = row.get("visible", True)
        if show != state:
            changes[index + 1] = float(show)
            state = show
        last = index
    if state and last + 1 < duration:
        changes[last + 2] = 0.0
    return sorted(changes.items())


def proxy_materials():
    palette = {
        "Head and hands": (0.32, 0.22, 0.15, 1),
        "Clothing": (0.085, 0.21, 0.23, 1),
        "Trousers": (0.085, 0.105, 0.16, 1),
        "Face": (0.125, 0.09, 0.063, 1),
    }
    mats = {}
    for label, color in palette.items():
        mat = bpy.data.materials.new(f"MCBlend Proxy | {label}")
        mat.diffuse_color = color
        mat.roughness = 0.85
        mats[label] = mat
    return mats


def _box(collection, name, pivot, lo, hi, px, mat):
    x, y, z = (j * px for j in lo)
    u, v, w = (j * px for j in hi)
    points = [(x,y,z),(u,y,z),(u,v,z),(x,v,z),(x,y,w),(u,y,w),(u,v,w),(x,v,w)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)])
    mesh.update()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.parent = pivot
    return obj


def _skin_box(collection, label, pivot, lo, hi, px, pair, uv_base, uv_overlay, dims, dilation):
    base = _box(collection, label, pivot, lo, hi, px, pair[0])
    skin_uv(base.data, uv_base, dims)
    outer = _box(collection, label + " · Outfit", pivot, tuple(v-dilation for v in lo),
                 tuple(v+dilation for v in hi), px, pair[1])
    skin_uv(outer.data, uv_overlay, dims)


def _player_proxy(collection, visible_root, tag, rows, frames, scale, mats, skin):
    # Approximate the 32-pixel vanilla player proportions; no original skin or baked model is supplied.
    px = 0.9375 * scale / 16
    body = empty(collection, f"{tag} · Body", 0.13 * scale, visible_root)
    head = empty(collection, f"{tag} · Head", 0.10 * scale, body, (0, 0, 24 * px))
    if skin is not None:
        _, pair = skin
        _skin_box(collection, f"{tag} · Torso", body, (-4,-2,12), (4,2,24), px,
                  pair, (16,16), (16,32), (8,12,4), 0.25)
        _skin_box(collection, f"{tag} · Head Mesh", head, (-4,-4,0), (4,4,8), px,
                  pair, (0,0), (32,0), (8,8,8), 0.5)
    else:
        _box(collection, f"{tag} · Torso Proxy", body, (-4,-2,12), (4,2,24), px, mats["Clothing"])
        _box(collection, f"{tag} · Head Proxy", head, (-4,-4,0), (4,4,8), px, mats["Head and hands"])
        for x in (-2.0, 1.0):  # Small eye marks indicate the proxy's forward axis.
            _box(collection, f"{tag} · Eye Proxy", head, (x,-4.06,3.8), (x+1,-4,4.55), px, mats["Face"])
    byaw = _unwrap([_relative_angle(r.get("body_yaw", r["yaw"]), r["yaw"]) for r in rows])
    hyaw = _unwrap([_relative_angle(r.get("head_yaw", r["yaw"]), r.get("body_yaw", r["yaw"])) for r in rows])
    body_keys = Curves(body)
    body_keys.put("rotation_euler", 2, list(zip(frames, map(lambda a: -math.radians(a), byaw))))
    head_keys = Curves(head)
    head_keys.put("rotation_euler", 0, list(zip(frames, map(lambda r: math.radians(r["pitch"]), rows))))
    head_keys.put("rotation_euler", 2, list(zip(frames, map(lambda a: -math.radians(a), hyaw))))
    slim = skin is not None and skin[0] == "slim"
    arm_width = 3 if slim else 4
    arm_center = 4 + arm_width / 2
    for name, x, height, material, phase, amplitude, arm, base_uv, outer_uv in (
        ("Left Arm",  arm_center, 22, "Clothing", math.pi, 1.0, True,  (32,48), (48,48)),
        ("Right Arm", -arm_center, 22, "Clothing", 0,       1.0, True,  (40,16), (40,32)),
        ("Left Leg",  2, 12, "Trousers", 0,       1.4, False, (16,48), (0,48)),
        ("Right Leg", -2, 12, "Trousers", math.pi, 1.4, False, (0,16),  (0,32)),
    ):
        joint = empty(collection, f"{tag} · {name}", 0.10 * scale, body, (x * px, 0, height * px))
        if skin is not None:
            limb_w = arm_width if arm else 4
            lo_z = -10 if arm else -12
            _skin_box(collection, f"{tag} · {name} Mesh", joint, (-limb_w/2,-2,lo_z),
                      (limb_w/2,2,lo_z+12), px, skin[1], base_uv, outer_uv, (limb_w,12,4), 0.25)
        elif arm:
            _box(collection, f"{tag} · {name} Proxy", joint, (-2,-2,-8), (2,2,2), px, mats[material])
            _box(collection, f"{tag} · Hand Proxy", joint, (-2,-2,-10), (2,2,-8), px, mats["Head and hands"])
        else:
            _box(collection, f"{tag} · {name} Proxy", joint, (-2,-2,-12), (2,2,0), px, mats[material])
        keys = Curves(joint)
        angles = []
        for r in rows:
            walk = min(1.0, max(0.0, r.get("walk_speed", 0)))
            bend = math.cos(r.get("walk_phase", 0) * 0.6662 + phase) * amplitude * walk
            if name == "Right Arm" and (attack := r.get("attack", 0)):
                bend -= math.sin(math.pi * min(max(attack, 0), 1)) * 0.9
            angles.append(bend)
        keys.put("rotation_euler", 0, list(zip(frames, angles)))


def _track(collection, track, anchor, origin, scale, duration, mats, skin):
    rows = track["samples"]
    frames = [r["frame"] + 1 for r in rows]
    kind = track["type"]
    suffix = track["id"][:8]
    label = kind.partition(":")[2] or kind
    tag = f"{label} {suffix}"
    root = empty(collection, tag, 0.16 * scale, anchor)
    root["wb_entity_id"] = track["id"]
    root["wb_entity_type"] = kind
    root["wb_proxy"] = kind == "minecraft:player"
    keys = Curves(root)
    keys.vector("location", frames, [((r["x"]-origin[0])*scale, -(r["z"]-origin[2])*scale, (r["y"]-origin[1])*scale) for r in rows])
    keys.put("rotation_euler", 2, list(zip(frames, [-math.radians(a) for a in _unwrap([r["yaw"] for r in rows])])))
    for label, field in (("body_yaw", "yaw"), ("head_yaw", "yaw"), ("pitch", "pitch"), ("walk_phase", ""), ("walk_speed", ""), ("attack", "")):
        vals = [float(r.get(label, r.get(field, 0))) for r in rows]
        prop = "mc_" + label
        root[prop] = vals[0]
        if any(v != vals[0] for v in vals[1:]):
            keys.put(f'["{prop}"]', 0, list(zip(frames, vals)))
    poses = list(dict.fromkeys(str(r.get("pose", "standing")) for r in rows))
    pose_indices = {pose: i for i, pose in enumerate(poses)}
    root["mc_pose_codes"] = json.dumps(poses)
    root["mc_pose"] = pose_indices[str(rows[0].get("pose", "standing"))]
    if len(poses) > 1:
        keys.put('["mc_pose"]', 0, [(f, pose_indices[str(r.get("pose", "standing"))]) for f,r in zip(frames, rows)], "CONSTANT")
    switches = _visibility(rows, duration)
    root["mc_visible"] = bool(switches[0][1])
    keys.put('["mc_visible"]', 0, switches, "CONSTANT")
    visible_root = empty(collection, f"{tag} · Visibility", 0.08 * scale, root)
    visible_keys = Curves(visible_root)
    for i in range(3):
        visible_keys.put("scale", i, switches, "CONSTANT")
    if kind == "minecraft:player":
        if skin is None and "Head and hands" not in mats:
            mats.update(proxy_materials())
        root["wb_skin_captured"] = skin is not None
        if skin is not None:
            root["wb_skin_model"] = skin[0]
        _player_proxy(collection, visible_root, tag, rows, frames, scale, mats, skin)
    else:
        from .mobs import build
        root["wb_mob_proxy"] = build(collection,visible_root,tag,kind.partition(":")[2] or kind,rows,frames,scale,mats)
        if not root["wb_mob_proxy"]:
            visible_root.empty_display_type = "ARROWS"
            visible_root.empty_display_size = 0.28 * scale


def load_entities(shot, camera):
    from .render_copy_state import require_editable
    require_editable(bpy.context.scene,shot)
    from .scene import _transaction

    if shot.objects.get(camera.name) != camera or "wb_mc_origin" not in shot:
        raise ValueError("Select an imported camera from this shot")
    existing = entities_for(shot, camera)
    if existing is not None:
        return existing, True
    path = sidecar_for(camera)
    data = read_entity_sidecar(path, camera)
    mats, skin_cache = {}, {}
    scene = bpy.context.scene
    with _transaction(scene):
        bundle = bpy.data.collections.new(f"{camera.name} | Entity Tracks")
        shot.children.link(bundle)
        bundle["wb_entity_camera"] = camera
        bundle["wb_entity_count"] = len(data["tracks"])
        bundle["wb_player_proxy_count"] = sum(t["type"] == "minecraft:player" for t in data["tracks"])
        bundle["wb_entity_file"] = str(path)
        bundle["wb_entity_truncated"] = data.get("truncated", False) is True
        if bundle["wb_entity_truncated"]:
            bundle["wb_entity_recorded_frames"] = data.get("recorded_until_frame_exclusive") or 0
        root = shot.get("wb_anchor")
        actual_skins, missing_skins = 0, 0
        for track in data["tracks"]:
            skin = None
            if track.get("skin") is not None and track["type"] == "minecraft:player":
                try:
                    skin = skin_materials(path, track["skin"], skin_cache)
                    actual_skins += 1
                except (OSError, RuntimeError, TypeError, ValueError, KeyError):
                    missing_skins += 1
            _track(bundle, track, root, shot["wb_mc_origin"], shot["wb_scale"], data["frame_count"], mats, skin)
        bundle["wb_mob_mesh_count"] = sum(bool(o.get("wb_mob_proxy")) for o in bundle.objects)
        bundle["wb_locator_count"] = sum("wb_entity_type" in o and o["wb_entity_type"] != "minecraft:player" and not o.get("wb_mob_proxy") for o in bundle.objects)
        bundle["wb_player_skin_count"] = actual_skins
        bundle["wb_skin_fallback_count"] = missing_skins
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    from .entity_models import load as load_actual
    try:
        load_actual(shot,camera,bundle)
    except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
        bundle["wb_actual_model_warning"]=str(exc)
    activate_entity_take(scene, scene.camera)
    return bundle, False


def try_load_entities(shot, camera):
    path = sidecar_for(camera)
    if not path.is_file():
        return None
    try:
        bundle, _ = load_entities(shot, camera)
    except (OSError, RuntimeError, TypeError, ValueError, KeyError) as exc:
        camera["wb_entities_warning"] = str(exc)
        return None
    if "wb_entities_warning" in camera:
        del camera["wb_entities_warning"]
    return bundle

