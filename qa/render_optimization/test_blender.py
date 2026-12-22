"""Blender 5.3+ integration smoke. Run only on an isolated writable QA folder/process.

Usage:
 blender -b --factory-startup --python-exit-code 1 --python qa/render_optimization/test_blender.py -- <captured manifest> <new output dir>
"""
import bpy
import json
import sys
import os
import hashlib,time
from pathlib import Path
import numpy as np
from mathutils import Vector

args=sys.argv[sys.argv.index("--")+1:]
manifest=Path(args[0]).resolve()
out=Path(args[1]).resolve()
out.mkdir(parents=True,exist_ok=False)
repo=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(repo/"blender_addon"))
import worldbridge_importer as addon
addon.register()
from worldbridge_importer import render_optimization as opt, render_copy_state as lock, region_stream as regions
from worldbridge_importer.scene import import_scene
from worldbridge_importer import pack_swap as packs
scene=bpy.context.scene
scene.render.engine="BLENDER_EEVEE"
has_camera=(manifest.parent/"camera.json").is_file()
stats=import_scene(manifest,include_camera=has_camera,include_entities=has_camera,pack_atlas=True,mode="CHUNKS")
shot=bpy.data.collections[stats["collection"]]
root=shot["wb_anchor"]
if not has_camera:
 cam=bpy.data.cameras.new("QA Camera")
 cam_obj=bpy.data.objects.new("QA Camera",cam);shot.objects.link(cam_obj)
 cam_obj.parent=root;cam_obj["wb_camera_file"]="qa-camera.json"
 cam_obj.location=(10,-18,14);cam_obj.rotation_euler=(Vector((0,0,1))-cam_obj.location).to_track_quat("-Z","Y").to_euler()
 scene.camera=cam_obj;scene.frame_start=1;scene.frame_end=1
else: cam_obj=scene.camera
scene.mcblend_ui.shot=shot;scene.mcblend_ui.camera=cam_obj
bpy.context.view_layer.update()
opt._canonical_complete(scene,shot)
groups=opt.plan(scene,4,True,shot)
assert groups,"Manifest needs compatible distant source meshes"
assert all(opt._far(o,shot) for g in groups for o in g)
# The default preserves every close exact chunk, including all of its attributes.
near={o.name:(o.as_pointer(),o.data.as_pointer()) for o in shot.all_objects if o.type=="MESH" and "wb_cx" in o and o.get("wb_lod",0)==0 and not opt._far(o,shot)}
# Protect a whole column even when individual geometry is otherwise batchable.
protected=(groups[0][0]["wb_cx"],groups[0][0]["wb_cz"])
old_protected=shot.get("wb_region_protected_columns","[]")
shot["wb_region_protected_columns"]=json.dumps(sorted(regions.protected_columns(shot)|{protected}))
protected_groups=opt.plan(scene,4,True,shot)
assert not any((o["wb_cx"],o["wb_cz"])==protected for g in protected_groups for o in g)
shot["wb_region_protected_columns"]=old_protected
# A hidden archived alternate is ignored, but an active preview blocks optimization.
first=groups[0][0]
proxy=first.copy();proxy.data=first.data.copy();proxy.name="QA hidden sampled alternate";shot.objects.link(proxy)
proxy["wb_region_proxy"]=True
for key in ("cx","cy","cz"):
 proxy["wb_preview_"+key]=proxy["wb_"+key];del proxy["wb_"+key]
proxy.hide_render=True;proxy.hide_viewport=True
assert proxy not in [o for g in opt.plan(scene,4,True,shot) for o in g]
proxy.hide_render=False
try:
 opt.plan(scene,4,True,shot);raise AssertionError("Active preview accepted")
except ValueError:pass
proxy.hide_render=True
first["wb_preview_hidden_render"]=False
try:
 opt.plan(scene,4,True,shot);raise AssertionError("Hidden exact alternate accepted")
except ValueError:pass
del first["wb_preview_hidden_render"]
# Original file is saved to a new disposable QA path. The operator must make a separate copy.
orig=out/"editable.blend";copy=out/"render-copy.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(orig),compress=True)
before_sha=hashlib.sha256(orig.read_bytes()).hexdigest()
render_pairs=os.environ.get("MCBLEND_QA_RENDER")=="1"
def render(which):
 scene.frame_set(min(max(scene.frame_start,1),scene.frame_end))
 scene.render.resolution_x=960;scene.render.resolution_y=540;scene.render.resolution_percentage=100
 scene.eevee.taa_render_samples=8;scene.render.image_settings.file_format="PNG";scene.render.filepath=str(out/(which+".png"))
 start=time.perf_counter();bpy.ops.render.render(write_still=True);print(which,"render seconds",time.perf_counter()-start,flush=True)
if render_pairs:render("original")
dynamics={o.name:(o.as_pointer(),o.data.as_pointer() if o.type=="MESH" else None) for o in shot.all_objects if o.get("wb_block_variant") or o.get("wb_actual_player_part") or o.get("wb_actual_item_part") or o.get("wb_actual_mob_part") or o.get("wb_actual_block_part")}
old_poly=sum(len(o.data.polygons) for o in shot.all_objects if o.type=="MESH")
assert bpy.ops.mcblend.make_render_batch_copy(filepath=str(copy))=={"FINISHED"}
assert hashlib.sha256(orig.read_bytes()).hexdigest()==before_sha and copy.is_file()
assert lock.is_locked(scene) and shot.get(lock.SHOT_LOCK)
assert lock.locked_camera_matches(scene)
assert not bpy.ops.mcblend.region_load.poll() and not bpy.ops.mcblend.add_take.poll() and not bpy.ops.mcblend.activate_take.poll()
assert not bpy.ops.mcblend.add_block_state.poll() and not bpy.ops.import_scene.mcblend_scene.poll()
assert bpy.ops.mcblend.apply_texture_pack.poll() if hasattr(bpy.ops.mcblend,"apply_texture_pack") else True
assert all(scene.objects.get(name).as_pointer()==obj_id and scene.objects.get(name).data.as_pointer()==mesh_id for name,(obj_id,mesh_id) in near.items())
assert proxy.name in scene.objects and proxy.hide_render and proxy.hide_viewport
assert all(scene.objects.get(name).as_pointer()==ptr and (data is None or scene.objects.get(name).data.as_pointer()==data) for name,(ptr,data) in dynamics.items())
if render_pairs:render("batched")
assert sum(len(o.data.polygons) for o in shot.all_objects if o.type=="MESH")==old_poly
try:
 regions.load_missing(shot);raise AssertionError("Source load allowed after optimization")
except ValueError as exc:assert lock.LOCK_MESSAGE in str(exc)
report=json.loads(scene["wb_static_batch_report"])
print("BATCH",report,flush=True)
bpy.ops.wm.open_mainfile(filepath=str(copy))
scene=bpy.context.scene;shot=scene.get("wb_mcblend_render_shot")
assert lock.is_locked(scene) and shot.get(lock.SHOT_LOCK)
assert not bpy.ops.mcblend.region_load.poll()
assert scene.objects.get("QA hidden sampled alternate") is not None
print("PASS: optimized render copy saved/reopened, original bytes unchanged, full polygon/near/preview preservation, source operations locked",flush=True)
