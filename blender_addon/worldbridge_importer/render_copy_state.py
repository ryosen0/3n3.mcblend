"""Persisted render-copy guard; no Blender state changes or handlers."""

SCENE_LOCK = "wb_mcblend_render_copy"
SHOT_LOCK = "wb_mcblend_render_locked"
LOCK_MESSAGE = "This is an optimized render copy. Open the original editable .blend for source regions, imports or camera takes."


def is_locked(scene):
    # Also recognize render copies made by the older standalone batching add-on;
    # destructive merges removed the canonical section addresses in those files.
    return bool(scene and (scene.get(SCENE_LOCK) or scene.get("wb_static_batch_report")))


def require_editable(scene, shot=None):
    if is_locked(scene) or (shot and shot.get(SHOT_LOCK)):
        raise ValueError(LOCK_MESSAGE)


def locked_camera_matches(scene):
    camera = scene.get("wb_mcblend_render_camera")
    return bool(camera and scene.camera == camera)


def mark_render_copy(scene, shot):
    scene[SCENE_LOCK] = True
    scene["wb_mcblend_render_shot"] = shot
    scene["wb_mcblend_render_camera"] = scene.camera
    shot[SHOT_LOCK] = True
