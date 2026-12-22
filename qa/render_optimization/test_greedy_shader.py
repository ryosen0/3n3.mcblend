"""Isolated synthetic shader equivalence: real Blender EEVEE, no user scenes."""
import bpy,numpy as np,sys,types,json,os
from pathlib import Path
from mathutils import Vector
repo=Path(sys.argv[-2]);out=Path(sys.argv[-1]);out.mkdir(exist_ok=True)
sys.path.insert(0,str(repo/"blender_addon"))
import worldbridge_importer as wb
from worldbridge_importer import greedy_terrain as mod
from worldbridge_importer.materials import create_materials
from worldbridge_importer.importer import _mesh_from_quads
bpy.ops.object.select_all(action="SELECT");bpy.ops.object.delete(use_global=False)
s=bpy.context.scene
img=bpy.data.images.new("Fixture directional Atlas",width=32,height=32,alpha=True)
pixels=np.ones((32,32,4),np.float32)*.12;pixels[:,:,3]=1
# directional all 16x16 pixels distinct and neighboring atlas tiles intentionally different.
for y in range(16):
 for x in range(16):pixels[y,x,:3]=[((x*13+y*3)%17)/16,((y*7+x*5)%17)/16,((x*2+y*11)%17)/16]
img.pixels.foreach_set(pixels.ravel());img.update();img.pack()
mats=create_materials({"materials":[{"name":"opaque","render_type":"opaque"},{"name":"cutout","render_type":"cutout"},{"name":"water","render_type":"translucent"}]},img,"Fixture")
# Independent review guards: custom direct UV consumer is ineligible.
assert mod._material_ok(mats[1],img)
_tree=mats[1].node_tree; _extra=_tree.nodes.new("ShaderNodeMath");_tree.links.new(_tree.nodes.get("Minecraft Block Atlas").inputs["Vector"].links[0].from_socket,_extra.inputs[0])
assert not mod._material_ok(mats[1],img)
_tree.nodes.remove(_extra)
assert mod._material_ok(mats[1],img)
# Explicitly unlit texture sample makes small UV errors visible and avoids
# differences from screen-space shading unrelated to the orientation map.
for mat in mats[:2]:
 t=mat.node_tree;tex=t.nodes["Minecraft Block Atlas"];outn=next(n for n in t.nodes if n.type=="OUTPUT_MATERIAL");em=t.nodes.new("ShaderNodeEmission");t.links.new(tex.outputs["Color"],em.inputs[0]);t.links.new(em.outputs[0],outn.inputs["Surface"])
p=[];uv=[];tint=[];n=[];mi=[]
corners=np.array([[0,0],[1,0],[1,1],[0,1]],np.float32)
for y in range(8):
 for x in range(8):
  bits=(x+y*8)%8;coord=corners[:,::-1].copy() if bits&4 else corners.copy()
  if bits&1:coord[:,0]=1-coord[:,0]
  if bits&2:coord[:,1]=1-coord[:,1]
  pos=np.column_stack((corners+[x,y],np.zeros(4)));p.extend(pos)
  q=coord*.5;q[:,1]=1-q[:,1];uv.extend(q);tint.extend(np.ones((4,4)));n.extend([[0,0,1]]*4);mi.append(1)
mesh=_mesh_from_quads("Fixture",np.array(p,np.float32),np.array(uv,np.float32),np.array(tint,np.float32),np.array(n,np.float32),np.array(mi,np.int32),mats)
o=bpy.data.objects.new("Fixture",mesh);s.collection.objects.link(o)
rects=(np.array([32,32,32,32]),{(0,0,16,16):"minecraft:block/grass_block_top"})
groups,_=mod.plan_mesh(o,rects,1.,1)
assert len(groups)==1 and len(groups[0][-1])==64,groups
# A reversed geometric face with otherwise identical custom normals must not join.
badp=np.array(p,np.float32);baduv=np.array(uv,np.float32)
badp[:4]=badp[[0,3,2,1]];baduv[:4]=baduv[[0,3,2,1]]
badmesh=_mesh_from_quads("Fixture reversed",badp,baduv,np.array(tint,np.float32),np.array(n,np.float32),np.array(mi,np.int32),mats)
badobj=bpy.data.objects.new("Fixture reversed",badmesh)
badgroups,_=mod.plan_mesh(badobj,rects,1.,1)
assert all(0 not in group[-1] for group in badgroups), "Reversed face merged"
bpy.data.objects.remove(badobj);bpy.data.meshes.remove(badmesh)
print("RAW UV AND WINDING GUARDS PASS",flush=True)
camdata=bpy.data.cameras.new("Fixture Camera");cam=bpy.data.objects.new("Fixture Camera",camdata);s.collection.objects.link(cam);s.camera=cam
cam.location=(4,4,12);cam.rotation_euler=(Vector((4,4,0))-cam.location).to_track_quat("-Z","Y").to_euler();camdata.type="ORTHO";camdata.ortho_scale=8.5
s.render.engine="BLENDER_EEVEE_NEXT" if bpy.app.version<(5,0,0) else "BLENDER_EEVEE"
s.render.resolution_x=512;s.render.resolution_y=512;s.render.resolution_percentage=100
s.render.image_settings.file_format="PNG";s.render.image_settings.color_mode="RGBA"
s.view_settings.view_transform="Standard";s.render.film_transparent=True
def render(name):
 s.render.filepath=str(out/(name+".png"));bpy.ops.render.render(write_still=True)
 data=bpy.data.images.load(s.render.filepath,check_existing=False);a=np.empty(len(data.pixels),np.float32);data.pixels.foreach_get(a);bpy.data.images.remove(data);return a.reshape(-1,4)
before=render("before")
layout=mod._layout([(o,groups)]);iw,ih,_=layout
lookup=bpy.data.images.new("Fixture Recorded Orientation",width=iw,height=ih,alpha=True)
lookup.colorspace_settings.name="Non-Color";lookup.alpha_mode="STRAIGHT"
lp=np.zeros((ih,iw,4),np.float32);lp[:,:,3]=1
new,slots=mod._prepare(o,groups,1.,rects,layout,lp,{},lookup)
lookup.pixels.foreach_set(lp.ravel());lookup.update();lookup.pack()
o.data=new
after=render("after")
diff=np.max(np.abs(before-after),axis=1)
assert float(diff.mean())<0.002 and float(diff.max())<0.04 and float((diff>1/255+1e-6).mean())<0.02, "Unexpected shader visual difference"
print("EEVEE PIXELS",bpy.app.version_string,"diff mean",float(diff.mean()),"max",float(diff.max()),"count > 1/255",int((diff>1/255+1e-6).sum()),"polys",len(mesh.polygons),len(new.polygons),flush=True)
# Save and reopen to verify lookup pixels survived packing and UV layer definitions.
s.render.filepath=str(out/"after.png")
bpy.ops.wm.save_as_mainfile(filepath=str(out/"fixture.blend"),compress=True)
bpy.ops.wm.open_mainfile(filepath=str(out/"fixture.blend"))
assert bpy.data.images.get("Fixture Recorded Orientation").packed_file
arr=np.empty(lp.size,np.float32);bpy.data.images.get("Fixture Recorded Orientation").pixels.foreach_get(arr);assert np.array_equal(arr,lp.ravel())
print("PACK REOPEN PASS",flush=True)
