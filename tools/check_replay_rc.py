"""Run inside Blender with the installed add-on and an empty QA scene.

blender --background --disable-autoexec --python-exit-code 1 --python tools/check_replay_rc.py -- <manifest.json> [pack.zip]
"""
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np
from worldbridge_importer import pack_swap


def curves(obj):
    ad = obj.animation_data
    bag = ad.action.layers[0].strips[0].channelbag(ad.action_slot)
    return sorted((c for c in bag.fcurves if c.data_path == "location"), key=lambda c: c.array_index)


def uv_digest(shot):
    digest = hashlib.sha256()
    for obj in pack_swap._terrain_meshes(shot):
        uv = obj.data.uv_layers.active
        if uv:
            data = np.empty(len(obj.data.loops) * 2, np.float32)
            uv.data.foreach_get("uv", data)
            digest.update(data.tobytes())
    return digest.hexdigest()


args = sys.argv[sys.argv.index("--") + 1:]
manifest = Path(args[0]).resolve(strict=True)
assert bpy.ops.import_scene.mcblend_scene(filepath=str(manifest)) == {"FINISHED"}
scene = bpy.context.scene
shot = scene.mcblend_ui.shot
models = json.loads((manifest.parent / "camera.models.json").read_bytes())
assert models["shot_id"] == shot["wb_shot_id"]
actors = {o["wb_entity_id"]: o for o in shot.all_objects if "wb_entity_id" in o}
parts = {(p["id"], p["name"]): p for p in models["parts"] if p["type"] == "minecraft:player"}
samples = 0
worst = 0.
for obj in shot.all_objects:
    if not obj.get("wb_actual_player_part") or not obj.data.name.startswith("Actual root/"):
        continue
    ident = obj["wb_actual_mob_id"]
    name = obj.data.name.removeprefix("Actual ")
    part = parts.get((ident, name)) or parts[ident, name.rsplit(".", 1)[0]]
    uv = np.array(part["uv"]).reshape(-1, 2)
    uv[:, 1] = 1 - uv[:, 1]
    assert np.allclose([v.uv[:] for v in obj.data.uv_layers.active.data], uv)
    body, actor = curves(obj), curves(actors[ident])
    assert len(body) == len(actor) == 3
    for row in part["frames"]:
        delta = np.array(row["matrix"][12:15])[[0, 2, 1]] * [1, -1, 1] * shot["wb_scale"]
        for frame in range(row["frame"] + 1, row.get("end_frame", row["frame"]) + 2):
            worst = max(worst, *(abs(c.evaluate(frame) - a.evaluate(frame) - v)
                                  for c, a, v in zip(body, actor, delta)))
            samples += 1
assert samples and worst < 0.001, (samples, worst)
print("Player samples", samples, "max position error", worst)
if len(args) > 1:
    original = uv_digest(shot)
    rects, base = pack_swap._get_rects_and_source(shot)
    changed, skipped, resized = pack_swap.apply_pack(shot, Path(args[1]).resolve(strict=True))
    assert changed and shot["wb_active_atlas"].packed_file
    assert uv_digest(shot) == original
    print("Pack", changed, "skipped", skipped, "resized", resized, "animations", shot["wb_pack_animations"])
    pack_swap.restore_pack(shot)
    assert not shot.get("wb_pack") and uv_digest(shot) == original
print("Replay checks passed")
