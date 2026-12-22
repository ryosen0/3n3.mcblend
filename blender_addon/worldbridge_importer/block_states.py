"""Optional precise terrain state keys from individually exported terrain snapshots.
No invented block models: actual WBC geometry, packed atlas, original camera and entities.
The current Minecraft exporter does not create these snapshots automatically.
"""
from pathlib import Path
import bpy
from bpy.props import IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper
from .scene import _transaction, import_scene
from .wbc import read_manifest
from .entities import Curves
from .render_copy_state import is_locked, require_editable

def _snapshot_roots(shot):
 base=shot.get("wb_block_base")
 if not base:return []
 return [base]+[c["wb_anchor"] for c in shot.children if c.get("wb_block_state_frame") and c.get("wb_anchor")]

def _key_states(shot):
 roots=sorted(_snapshot_roots(shot),key=lambda o:o["wb_block_state_frame"])
 scene=bpy.context.scene
 for i,root in enumerate(roots):
  old=root.animation_data.action if root.animation_data else None
  if old:root.animation_data_clear()
  curves=Curves(root)
  start=int(root["wb_block_state_frame"])
  keys=[(1,0. if i else 1.)]
  if start>1:keys.append((start,1.))
  if i<len(roots)-1:keys.append((int(roots[i+1]["wb_block_state_frame"]),0.))
  for axis in range(3):curves.put("scale",axis,keys,"CONSTANT")
  if old and old.users==0:bpy.data.actions.remove(old)
 scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)

def add_state(shot,path,frame):
 require_editable(bpy.context.scene,shot)
 if any(c.get("wb_block_camera") for c in shot.children):
  raise ValueError("Automatic block tracks already loaded for this shot")
 frame=int(frame)
 if frame<=1 or frame>250000:raise ValueError("Choose a terrain-change frame after frame 1")
 if shot.get("wb_manifest") is None or shot.get("wb_anchor") is None:
  raise ValueError("Import a base shot first")
 if any(int(o["wb_block_state_frame"])==frame for o in _snapshot_roots(shot)):
  raise ValueError("A terrain state already exists at this frame")
 base=read_manifest(Path(shot["wb_manifest"]))
 state=read_manifest(Path(path))
 if base.get("region")!=state.get("region"):
  raise ValueError("Snapshot region must exactly match base shot; use the same bounds")
 if base.get("source")!=state.get("source") or (base.get("dimension") and state.get("dimension")!=base.get("dimension")):
  raise ValueError("Snapshot source/dimension differs from this shot")
 if state.get("skipped_sections"):
  raise ValueError("Snapshot includes unloaded sections; capture a fully loaded compact region")
 if base.get("terrain_coverage") or state.get("terrain_coverage"):
  raise ValueError("Animated states currently require a compact, non-LOD snapshot")
 scene=bpy.context.scene
 with _transaction(scene):
  out=import_scene(path,include_camera=False,include_entities=False,pack_atlas=True,
   rebase=tuple(shot["wb_mc_origin"])!=(0,0,0),scale=shot["wb_scale"],mode="CHUNKS",origin_override=shot["wb_mc_origin"])
  child=bpy.data.collections[out["collection"]];new_root=child["wb_anchor"]
  if tuple(child["wb_mc_origin"])!=tuple(shot["wb_mc_origin"]):
   raise ValueError("Snapshot origin differs from base shot")
  # New snapshot was imported as a separate scene collection. Move it inside the shot.
  if scene.collection.children.get(child.name)==child:scene.collection.children.unlink(child)
  shot.children.link(child)
  child["wb_block_state_frame"]=frame
  new_root["wb_block_state_frame"]=frame
  new_root.parent=shot["wb_anchor"];new_root.location=(0,0,0)
  base_root=shot.get("wb_block_base")
  if base_root is None:
   base_root=bpy.data.objects.new("MCBlend | Terrain at frame 1",None)
   shot.objects.link(base_root);base_root.parent=shot["wb_anchor"];base_root.empty_display_size=.12
   base_root["wb_block_state_frame"]=1
   # Only the base terrain; preserve cameras and actor hierarchies.
   terrain=[o for o in shot.all_objects if o.type=="MESH" and o.get("wb_manifest")==shot["wb_manifest"] and o.parent==shot["wb_anchor"]]
   for o in terrain:o.parent=base_root
   shot["wb_block_base"]=base_root
  _key_states(shot)
 return child

class MCBLEND_OT_add_block_state(bpy.types.Operator,ImportHelper):
 bl_idname="mcblend.add_block_state"
 bl_label="Add Terrain State"
 bl_description="Import another exact terrain snapshot at the chosen frame while keeping camera and actors"
 filename_ext=".json"
 filter_glob:StringProperty(default="manifest.json;*.json",options={"HIDDEN"})
 frame:IntProperty(name="Show state from frame",min=2,default=2,max=250000)
 @classmethod
 def poll(cls, context):
  return bool(context.scene and not is_locked(context.scene))

 def invoke(self,context,event):
  self.frame=max(2,context.scene.frame_current)
  return ImportHelper.invoke(self,context,event)
 def draw(self,context):self.layout.prop(self,"frame")
 def execute(self,context):
  try:
   from .sidebar import selected_shot
   add_state(selected_shot(context),bpy.path.abspath(self.filepath),self.frame)
  except (ValueError,TypeError,KeyError,RuntimeError,OSError) as e:
   self.report({"ERROR"},str(e));return {"CANCELLED"}
  self.report({"INFO"},"Terrain snapshot keyed; camera and actor animation retained")
  return {"FINISHED"}

def register():bpy.utils.register_class(MCBLEND_OT_add_block_state)
def unregister():bpy.utils.unregister_class(MCBLEND_OT_add_block_state)
