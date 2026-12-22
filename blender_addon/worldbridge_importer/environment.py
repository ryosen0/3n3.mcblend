"""Replay environment data and optional native sun/moon reference lamps.
The actual camera probe's sky colors/angles are retained; lamp intensity is an artistic approximation.
"""
import json,math
from pathlib import Path
import bpy
from mathutils import Vector
from .entities import Curves,empty

def bundle_for(shot,camera):
 return next((g for g in shot.children if g.get("wb_environment_camera")==camera),None)
def _linear(x):
 x=x/255
 return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4
def _rgb(value):
 return tuple(_linear((value>>shift)&255) for shift in (16,8,0))
def _light_curves(data,frames,energy,colors):
 animation=data.animation_data_create();a=bpy.data.actions.new(data.name+" Replay")
 slot=a.slots.new(id_type="LIGHT",name=data.name);animation.action=a;animation.action_slot=slot
 bag=a.layers.new("Replay").strips.new(type="KEYFRAME").channelbag(slot,ensure=True)
 for name,index,values in [("energy",0,energy)]+[("color",i,[c[i] for c in colors]) for i in range(3)]:
  curve=bag.fcurves.new(data_path=name,index=index);curve.keyframe_points.add(len(frames))
  curve.keyframe_points.foreach_set("co",[v for pair in zip(frames,values) for v in pair])
  for key in curve.keyframe_points:key.interpolation="LINEAR"
  curve.update()
def _lamp(group,anchor,rows,frames,name,angle,moon):
 lamp=bpy.data.lights.new(name,"SUN");obj=bpy.data.objects.new(name,lamp);group.objects.link(obj);obj.parent=anchor
 obj["wb_environment_reference_light"]=True;obj.rotation_mode="QUATERNION";lamp.angle=math.radians(.8 if not moon else 3)
 qs=[];energies=[];colors=[]
 for row in rows:
  theta=math.radians(float(row.get(angle,0)))
  direction=Vector((-math.sin(theta),0,math.cos(theta)))
  orient=(-direction).to_track_quat("-Z","Y")
  if qs and orient.dot(qs[-1])<0:orient.negate()
  qs.append(orient)
  above=max(0.,direction.z);rain=max(0.,min(1.,float(row.get("rain",0))))
  factor=max(0.,min(1.,float(row.get("sky_light_factor",1))))
  energies.append((.18 if moon else 3.0)*above*(1-.8*rain)*factor if row["has_sky_light"] else 0.)
  colors.append(_rgb(row["sky_light_color"]))
 Curves(obj).vector("rotation_quaternion",frames,qs)
 _light_curves(lamp,frames,energies,colors)
 return obj
def activate_environment_take(scene,camera):
 for group in scene.collection.children_recursive:
  if "wb_environment_camera" in group:
   active=group["wb_environment_camera"]==camera and group.get("wb_environment_enabled",False)
   group.hide_render=not active;group.hide_viewport=not active
def load(shot,camera):
 from .scene import _transaction
 path=Path(camera["wb_camera_file"]).with_suffix(".environment.json")
 if not path.is_file():return None
 existing=bundle_for(shot,camera)
 if existing:return existing
 if path.stat().st_size>48*1024*1024:raise ValueError("Environment sidecar too large")
 d=json.loads(path.read_text(encoding="utf-8"))
 if d.get("format")!="wbridge-environment" or d.get("version")!=1 or d.get("shot_id")!=camera.get("wb_shot_id"):raise ValueError("Environment shot mismatch")
 n=camera["wb_frame_count"]
 if d.get("frame_count")!=n or not math.isclose(float(d["fps"]),camera["wb_fps"],rel_tol=1e-6):raise ValueError("Environment timeline mismatch")
 rows=d.get("frames")
 if not isinstance(rows,list) or not 1<=len(rows)<=min(n,50000):raise ValueError("Invalid environment rows")
 colors=("sky_color","fog_color","sky_light_color","cloud_color","water_fog_color")
 nums=("day_tick","sun_angle_degrees","moon_angle_degrees","star_brightness","sky_light_factor","sky_light_level","rain","thunder","fog_start","fog_end","cloud_height")
 for i,row in enumerate(rows):
  if row.get("frame")!=i or not isinstance(row.get("has_sky_light"),bool) or not isinstance(row.get("dimension"),str):raise ValueError("Invalid environment frame")
  if any(type(row.get(c)) is not int or not 0<=row[c]<=0xFFFFFFFF for c in colors):raise ValueError("Invalid environment color")
  if any(k in row and (not isinstance(row[k],(int,float)) or not math.isfinite(float(row[k]))) for k in nums):raise ValueError("Invalid environment number")
 frames=list(range(1,len(rows)+1));scene=bpy.context.scene
 with _transaction(scene):
  group=bpy.data.collections.new(camera.name+" | Replay environment (optional)");shot.children.link(group)
  group["wb_environment_camera"]=camera;group["wb_environment_enabled"]=False
  group["wb_environment_frames"]=len(rows);group["wb_environment_partial"]=bool(d.get("partial"))
  holder=empty(group,"MCBlend replay environment values",.4*float(shot["wb_scale"]),shot["wb_anchor"])
  holder["wb_dimension"]=rows[0]["dimension"];holder["wb_reference_intensity_note"]="Colors/angles recorded; lamp energy is an editable approximation"
  group["wb_environment_holder"]=holder
  keys=Curves(holder)
  for num in nums:
   if all(num in row for row in rows):
    holder[num]=float(rows[0][num]);keys.put('["'+num+'"]',0,[(f,float(row[num])) for f,row in zip(frames,rows)])
  for name in colors:
   rgb=[_rgb(row[name]) for row in rows];holder[name]=rgb[0];keys.vector('["'+name+'"]',frames,rgb)
  if rows[0]["has_sky_light"]:
   if all("sun_angle_degrees" in row for row in rows):_lamp(group,shot["wb_anchor"],rows,frames,"MCBlend Replay Sun","sun_angle_degrees",False)
   if all("moon_angle_degrees" in row for row in rows):_lamp(group,shot["wb_anchor"],rows,frames,"MCBlend Replay Moon","moon_angle_degrees",True)
  activate_environment_take(scene,scene.camera)
 return group
def try_load_environment(shot,camera):
 try:
  result=load(shot,camera)
  if "wb_environment_warning" in camera:del camera["wb_environment_warning"]
  return result
 except (ValueError,TypeError,KeyError,OSError,RuntimeError) as exc:camera["wb_environment_warning"]=str(exc);return None
class MCBLEND_OT_toggle_environment(bpy.types.Operator):
 bl_idname="mcblend.toggle_environment";bl_label="Toggle replay environment"
 bl_description="Enable or disable optional animated sun/moon reference lights. Disable independent MCBlend preset sun to avoid double lighting."
 def execute(self,context):
  state=context.scene.mcblend_ui;shot=state.shot;camera=state.camera
  group=bundle_for(shot,camera) if shot and camera else None
  if not group:return {"CANCELLED"}
  group["wb_environment_enabled"]=not bool(group.get("wb_environment_enabled"))
  activate_environment_take(context.scene,context.scene.camera)
  return {"FINISHED"}
def draw_controls(layout,shot,camera):
 group=bundle_for(shot,camera)
 if not group:
  if camera.get("wb_environment_warning"):layout.label(text="Replay environment unavailable",icon="ERROR")
  return
 layout.label(text=f"Replay environment | {group['wb_environment_frames']} frames",icon="WORLD")
 row=layout.row();row.operator("mcblend.toggle_environment",text="Reference lights on" if group["wb_environment_enabled"] else "Enable reference lights",icon="LIGHT_SUN")
 if group.get("wb_environment_partial"):layout.label(text="Environment track partial",icon="ERROR")
 layout.label(text="Reference energy is approximate; your own lighting stays editable",icon="INFO")
def register():bpy.utils.register_class(MCBLEND_OT_toggle_environment)
def unregister():bpy.utils.unregister_class(MCBLEND_OT_toggle_environment)

