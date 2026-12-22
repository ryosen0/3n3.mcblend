'''Exact body cuboid geometry, actual UV and sampled transforms from Minecraft renderer.
Uncaptured frames retain the clearly labelled editable fallback mob rig.
'''
import json,math,struct
from pathlib import Path
import bpy
import numpy as np
from mathutils import Matrix,Vector
from .entities import Curves,empty
from .wbc import export_asset
from .importer import BASIS
MAX_FILE=192*1024*1024

def _switches(frames,duration,inverted=False):
 # Version 2 uses exact run-length spans. Never expand millions of unchanged samples.
 spans=sorted((f,f) if isinstance(f,int) else tuple(f) for f in frames)
 merged=[]
 for a,b in spans:
  if merged and a<=merged[-1][1]+1:merged[-1]=(merged[-1][0],max(merged[-1][1],b))
  else:merged.append((a,b))
 keys={0:float(inverted),1:float(inverted)}
 for a,b in merged:
  keys[a]=float(not inverted);keys[b+1]=float(inverted)
 return sorted(keys.items())

def _scale_switch(obj,frames,n,invert=False):
 keys=Curves(obj);values=_switches(frames,n,invert)
 for axis in range(3):keys.put("scale",axis,values,"CONSTANT")

def _make_material(path,label,tint=-1,glint_path=None,glowing=False,fps=30.0):
 if path.stat().st_size>8*1024*1024:raise ValueError("Mob texture too large")
 with path.open("rb") as f:h=f.read(24)
 if len(h)!=24 or h[:8]!=b"\x89PNG\r\n\x1a\n" or h[12:16]!=b"IHDR":raise ValueError("Invalid mob PNG")
 w,h=struct.unpack(">II",h[16:24])
 if not 1<=w<=4096 or not 1<=h<=4096 or w*h>4096*4096:raise ValueError("Mob texture dimensions invalid")
 image=bpy.data.images.load(str(path),check_existing=False);image.pack()
 from .pack_swap import _safe_model_id
 if _safe_model_id(label):image["wb_texture_resource"]=label
 m=bpy.data.materials.new("MCBlend Actual Mob | "+label);m.use_nodes=True;m.surface_render_method="DITHERED"
 t=m.node_tree;tex=t.nodes.new("ShaderNodeTexImage");tex.image=image;tex.interpolation="Closest";tex.extension="CLIP"
 shader=t.nodes.get("Principled BSDF");shader.inputs["Roughness"].default_value=.88
 if tint!=-1:
  value=tint&0xFFFFFFFF
  rgb=tuple((value>>shift&255)/255 for shift in (16,8,0))
  mix=t.nodes.new("ShaderNodeMixRGB");mix.blend_type="MULTIPLY";mix.inputs[0].default_value=1
  mix.inputs[2].default_value=(*rgb,1);t.links.new(tex.outputs["Color"],mix.inputs[1]);t.links.new(mix.outputs[0],shader.inputs["Base Color"])
 else:t.links.new(tex.outputs["Color"],shader.inputs["Base Color"])
 t.links.new(tex.outputs["Alpha"],shader.inputs["Alpha"])
 source=shader.inputs["Base Color"].links[0].from_socket
 if glint_path is not None:
  image=bpy.data.images.load(str(glint_path),check_existing=False);image.pack();image["wb_texture_resource"]="minecraft:textures/misc/enchanted_glint_item.png"
  co=t.nodes.new("ShaderNodeTexCoord");mapping=t.nodes.new("ShaderNodeMapping")
  mapping.label="Editable animated vanilla-glint approximation";mapping.inputs["Rotation"].default_value[2]=math.radians(15)
  mapping.inputs["Scale"].default_value=(2.0,2.0,1.0)
  for axis,speed in ((0,.45),(1,.19)):
   d=mapping.inputs["Location"].driver_add("default_value",axis).driver;d.type="SCRIPTED";d.expression=f"frame * {speed/max(fps,1):.8f}"
  t.links.new(co.outputs["UV"],mapping.inputs["Vector"])
  gl=t.nodes.new("ShaderNodeTexImage");gl.label="Original Minecraft enchanted-glint texture";gl.image=image;gl.extension="REPEAT"
  t.links.new(mapping.outputs["Vector"],gl.inputs["Vector"])
  purple=t.nodes.new("ShaderNodeMixRGB");purple.blend_type="MULTIPLY";purple.inputs[0].default_value=1;purple.inputs[2].default_value=(.51,.19,1,1);t.links.new(gl.outputs["Color"],purple.inputs[1])
  add=t.nodes.new("ShaderNodeMixRGB");add.blend_type="ADD";add.inputs[0].default_value=.55;add.label="Glint strength";t.links.new(source,add.inputs[1]);t.links.new(purple.outputs["Color"],add.inputs[2]);t.links.new(add.outputs["Color"],shader.inputs["Base Color"])
  t.links.new(purple.outputs["Color"],shader.inputs["Emission Color"]);shader.inputs["Emission Strength"].default_value=.12
  m["wb_glint_approximation"]=True
 if glowing:
  t.links.new(source,shader.inputs["Emission Color"]);shader.inputs["Emission Strength"].default_value=1.0
  m["wb_glowing_sign_text"]=True
 return m

def load(shot,camera,bundle):
 from .scene import _transaction
 path=Path(camera["wb_camera_file"]).with_suffix(".models.json")
 if not path.is_file():return 0
 if path.stat().st_size>MAX_FILE:raise ValueError("Model tracks file exceeds limit")
 d=json.loads(path.read_text(encoding="utf-8"))
 if d.get("format")!="wbridge-entity-models" or d.get("version") not in (1,2) or d.get("shot_id")!=camera.get("wb_shot_id"):raise ValueError("Model sidecar shot mismatch")
 duration=camera["wb_frame_count"]
 if d.get("frame_count")!=duration or not math.isclose(float(d["fps"]),camera["wb_fps"],rel_tol=1e-6):raise ValueError("Model timeline mismatch")
 actors={o["wb_entity_id"]:o for o in bundle.objects if "wb_entity_id" in o}
 parts=d.get("parts");textures=d.get("textures")
 if not isinstance(parts,list) or len(parts)>4000 or not isinstance(textures,dict) or len(textures)>256:raise ValueError("Invalid model sidecar")
 validated=[];total=0;expanded=0
 for part in parts:
  is_block=part.get("category")=="block_entity"
  if is_block:
   if not isinstance(part.get("id"),str) or not str(part.get("type","")).startswith("mcblend:block_entity/"):raise ValueError("Invalid block entity type")
  else:
   if part.get("id") not in actors:continue
   if actors[part["id"]].get("wb_entity_type")!=part.get("type"):raise ValueError("Mob type mismatch")
  verts=np.asarray(part["vertices"],np.float64);uv=np.asarray(part["uv"],np.float64)
  if verts.ndim!=1 or not 12<=len(verts)<=288 or len(verts)%12 or len(uv)!=len(verts)//3*2 or not np.all(np.isfinite(verts)) or not np.all(np.isfinite(uv)):raise ValueError("Bad cuboid geometry")
  rows=part["frames"];last=-1;total+=len(rows)
  if total>300000 or not rows:raise ValueError("Model frame budget")
  for row in rows:
   f=row.get("frame")
   vals=np.asarray(row.get("matrix"),np.float64)
   end=row.get("end_frame",f)
   if d["version"]==1 and end!=f:raise ValueError("Unexpected compressed row in version 1")
   if type(f) is not int or type(end) is not int or not last<f<=end<duration or vals.shape!=(16,) or not np.all(np.isfinite(vals)) or not all(math.isfinite(float(row[k])) for k in ("x","y","z")):raise ValueError("Invalid cuboid pose")
   last=end;expanded+=end-f+1
   if expanded>2_000_000:raise ValueError("Expanded pose sample budget")
  texture=export_asset(path.parent,textures[part["texture"]])
  if "text" in part and (not is_block or not isinstance(part["text"],str) or not 1<=len(part["text"])<=256):
   raise ValueError("Invalid sign text metadata")
  if "glint_texture" in part:
   if part["glint_texture"]!="minecraft:textures/misc/enchanted_glint_item.png":raise ValueError("Invalid enchantment glint asset")
   glint_path=export_asset(path.parent,textures[part["glint_texture"]])
   if glint_path.stat().st_size>8*1024*1024:raise ValueError("Glint texture too large")
  validated.append((part,verts.reshape(-1,3),uv.reshape(-1,2),texture))
 if not validated:return 0
 B=Matrix([list(row) for row in BASIS]).to_4x4();invB=B.inverted()
 scale=float(shot["wb_scale"]);origin=Vector(shot["wb_mc_origin"]);anchor=shot["wb_anchor"]
 # Legacy exports sometimes added a view-space translation to camera.pos.
 # Keep local renderer poses and follow the matching world-space entity track.
 anchors={}
 if d.get("entity_anchor") is None:
  for ident,actor in actors.items():
   ad=actor.animation_data
   if not ad or not ad.action:continue
   bag=ad.action.layers[0].strips[0].channelbag(ad.action_slot)
   curves={c.array_index:c for c in bag.fcurves if c.data_path=="location"}
   if len(curves)==3:anchors[ident]=[curves[i] for i in range(3)]
 mats={};actual={};blocks={};items={};block_parts=0;item_parts=0
 scene=bpy.context.scene
 with _transaction(scene):
  for part,verts,uv,texture in validated:
   key=(part["texture"],int(part.get("tint",-1)),part.get("glint_texture"),bool(part.get("text_glowing")))
   if key not in mats:
    glint=export_asset(path.parent,textures[key[2]]) if key[2] else None
    mats[key]=_make_material(texture,key[0],key[1],glint,key[3],camera["wb_fps"])
   # Use original cuboid vertices, renderer UVs and per-frame pose; no fabricated cuboids.
   coords=(verts@BASIS.T*scale).tolist()
   faces=[tuple(range(i,i+4)) for i in range(0,len(coords),4)]
   mesh=bpy.data.meshes.new("Actual "+part["name"]);mesh.from_pydata(coords,[],faces);mesh.update()
   layer=mesh.uv_layers.new(name="Minecraft UV")
   for polygon in mesh.polygons:
    for li in polygon.loop_indices:
     u,v=uv[li];layer.data[li].uv=(u,1-v)
   mesh.materials.append(mats[key])
   label=part["type"].split(":")[-1]+" "+part["name"]
   pivot=empty(bundle,label+" • visibility",.025*scale,anchor)
   obj=bpy.data.objects.new(label,mesh);bundle.objects.link(obj);obj.parent=pivot
   is_block=part.get("category")=="block_entity"
   is_item=part.get("category")=="item"
   if is_block:
    obj["wb_actual_block_part"]=True;obj["wb_actual_block_id"]=part["id"];obj["wb_actual_block_type"]=part["type"];block_parts+=1
   elif is_item:
    obj["wb_actual_item_part"]=True;obj["wb_actual_item_id"]=part["id"];obj["wb_actual_item_type"]=part["type"];item_parts+=1
   else:
    obj["wb_actual_mob_part"]=True;obj["wb_actual_mob_id"]=part["id"]
    if part["type"]=="minecraft:player":
     obj["wb_actual_player_part"]=True
     from .skin_swap import _BODY,_NATIVE_SKIN
     if _BODY.match(part["name"]) and _NATIVE_SKIN.search(part["texture"]):
      obj["wb_player_skin_resource"]=part["texture"]
      obj["wb_player_skin_part"]=part["name"]
   if "glint_texture" in part:obj["wb_enchantment_glint"]=True
   if "text" in part:
    obj["wb_sign_text"]=part["text"];obj["wb_sign_native_bitmap"]=bool(part.get("text_native_bitmap"))
    obj["wb_sign_glowing"]=bool(part.get("text_glowing"))
    # Alternate editable Blender text curve uses the native captured pose, but not the exact bitmap typeface.
    curve=bpy.data.curves.new("Editable sign | "+part["text"][:24],"FONT");curve.body=part["text"];curve.size=8.0*scale
    editor=bpy.data.objects.new("TEXT EDIT | "+part["text"][:24],curve);bundle.objects.link(editor);editor.parent=obj
    editor.location=(float(min(verts[:,0])+3)*scale,.0002*scale,float(min(verts[:,1])+10)*scale)
    editor.rotation_euler[0]=-math.pi/2
    editor.hide_render=True;editor.hide_viewport=True;editor["wb_sign_editable_alternate"]=True
    obj["wb_sign_editable_object"]=editor.name
   frames=[];loc=[];rot=[];sizes=[];spans=[]
   for row in part["frames"]:
    # JOML serializes column-major 4x4. Translation is model-local in Minecraft block units.
    a=np.array(row["matrix"],dtype=np.float64).reshape(4,4,order="F")
    m=Matrix(a.tolist())
    relative=Vector((float(row["x"]),float(row["y"]),float(row["z"])))-origin
    track=anchors.get(part["id"]) if not is_item and not is_block and part["name"].startswith("root/") else None
    if not track:m.translation+=relative
    converted=B@m@invB;converted.translation*=scale
    position,q,size=converted.decompose()
    if rot and q.dot(rot[-1])<0:q.negate()
    start=row["frame"]+1;end=row.get("end_frame",row["frame"])+1;spans.append((start,end))
    samples=range(start,end+1) if track else ((start,end) if end>start else (start,))
    for frame in samples:
     anchored=position+Vector(tuple(c.evaluate(frame) for c in track)) if track else position
     frames.append(frame);loc.append(anchored);rot.append(q);sizes.append(size)
   obj.rotation_mode="QUATERNION";keys=Curves(obj)
   keys.vector("location",frames,loc);keys.vector("rotation_quaternion",frames,rot);keys.vector("scale",frames,sizes)
   _scale_switch(pivot,spans,duration)
   (blocks if is_block else items if is_item else actual).setdefault(part["id"],[]).extend(spans)
  # Keep fallback geometry available when a recorded mob was outside actual rendering.
  proxy_replacements=dict(actual)
  proxy_replacements.update({id:frames for id,frames in items.items() if actors[id].get("wb_entity_type")=="minecraft:item"})
  for id,frames in proxy_replacements.items():
   actor=actors[id]
   vis=next((o for o in actor.children if o.name.endswith("· Visibility")),None)
   if vis:
    original=[o for o in vis.children]
    if original:
     proxy=empty(bundle,actor.name+" • fallback visibility",.02*scale,vis)
     for child in original:child.parent=proxy
     _scale_switch(proxy,frames,duration,True)
   if id in actual:
    actor["wb_actual_player_body" if actor.get("wb_entity_type")=="minecraft:player" else "wb_actual_mob_body"]=True
  players={id for id in actual if actors[id].get("wb_entity_type")=="minecraft:player"}
  player_parts=sum(part.get("type")=="minecraft:player" and not part.get("category") for part,_,_,_ in validated)
  bundle["wb_actual_players"]=len(players);bundle["wb_actual_player_parts"]=player_parts
  bundle["wb_actual_mobs"]=len(actual)-len(players);bundle["wb_actual_parts"]=len(validated)-block_parts-item_parts-player_parts
  bundle["wb_actual_blocks"]=len(blocks);bundle["wb_actual_block_parts"]=block_parts
  bundle["wb_actual_items"]=len(items);bundle["wb_actual_item_parts"]=item_parts
  bundle["wb_actual_moving_parts"]=sum(part["name"].startswith("moving_") for part,_,_,_ in validated)
  bundle["wb_actual_sign_lines"]=sum("text" in part for part,_,_,_ in validated)
  bundle["wb_actual_sign_bitmap_lines"]=sum(bool(part.get("text_native_bitmap")) for part,_,_,_ in validated)
  bundle["wb_actual_glint_parts"]=sum("glint_texture" in part for part,_,_,_ in validated)
  bundle["wb_model_stored_pose_rows"]=total;bundle["wb_model_source_samples"]=expanded
  bundle["wb_model_capture_partial"]=bool(d.get("warning") or d.get("block_entity_budget_reached"))
  if d.get("warning"):bundle["wb_model_capture_warning"]=str(d["warning"])[:300]
 scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)
 return len(actual)
