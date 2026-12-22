import bpy,sys,numpy as np,json,math,os
from pathlib import Path
from mathutils import Vector
repo=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(repo/"blender_addon"))
from worldbridge_importer import horizon,materials
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
horizon.register()
shot=bpy.data.collections.new("Synthetic Measured Ocean");s.collection.children.link(shot)
anchor=bpy.data.objects.new("Shot Root",None);shot.objects.link(anchor)
shot["wb_anchor"]=anchor;shot["wb_manifest"]="synthetic:test:manifest"
shot["wb_mc_origin"]=(0.,0.,0.);shot["wb_scale"]=1.
shot["wb_region_source_sections"]=9;shot["wb_region_loaded_sections"]=9;shot["wb_mesh_mode"]="CHUNKS"
manifest={"terrain_coverage":{"center_chunk":[0,0],"radius_chunks":1,"captured_runs":[[z,-1,1,0] for z in (-1,0,1)],"requested_columns":9,"captured_columns":9,"unloaded_columns":0,"budget_omitted_columns":0,"lost_columns":0},
          "materials":[{"name":"opaque","render_type":"opaque"},{"name":"cutout","render_type":"cutout"},{"name":"translucent","render_type":"translucent"}]}
assert horizon.cache_coverage(shot,manifest)
atlas=bpy.data.images.new("Synthetic packed atlas",width=64,height=64,float_buffer=False)
pix=np.ones((64,64,4),np.float32)*.6;pix[:,:,3]=1
# Rect x0 y0 w16 h16 denotes top-left tile.
for y in range(48,64):
 for x in range(16):
  pix[y,x]=(.04+(x%4)*.009,.24+(y%5)*.011,.36+((x+y)%5)*.016,1)
atlas.pixels.foreach_set(pix.ravel());atlas.update()
shot["wb_atlas_source"]=atlas;shot["wb_sprite_rects"]=json.dumps({"minecraft:block/water_still":[0,0,16,16]})
shot["wb_verified_atlas_padding"]=0
mats=materials.create_materials(manifest,atlas,"Synthetic")
water=mats[2];land=mats[0]
uvs=np.array([[0,.75],[.25,.75],[.25,1.],[0,1.]],np.float32)
def section(cx,cz,waterflag=True):
 x=cx*16;y=-(cz+1)*16;z=0.5 if waterflag else 2.
 mesh=bpy.data.meshes.new(f"Chunk mesh {cx},{cz}")
 mesh.from_pydata([(x,y,z),(x+16,y,z),(x+16,y+16,z),(x,y+16,z)],[],[(0,1,2,3)]);mesh.update()
 mesh.materials.append(water if waterflag else land)
 uv=mesh.uv_layers.new(name="UVMap");uv.data.foreach_set("uv",uvs.ravel())
 tint=mesh.color_attributes.new(name="Tint",type="FLOAT_COLOR",domain="POINT");tint.data.foreach_set("color",np.tile([.85,.95,1.,1.],4).astype(np.float32))
 mesh.attributes.new(name="wb_emission",type="FLOAT",domain="POINT").data.foreach_set("value",np.zeros(4,np.float32))
 mesh.attributes.new(name="wb_water",type="FLOAT",domain="POINT").data.foreach_set("value",np.full(4,float(waterflag),np.float32));mesh["wb_has_water"]=waterflag
 o=bpy.data.objects.new(f"chunk_{cx}_0_{cz}",mesh);shot.objects.link(o);o.parent=anchor
 o["wb_manifest"]=shot["wb_manifest"];o["wb_cx"]=cx;o["wb_cy"]=0;o["wb_cz"]=cz;o["wb_lod"]=0
 return o
chunks={(cx,cz):section(cx,cz) for cx in (-1,0,1) for cz in (-1,0,1)}
bpy.context.view_layer.update()
bounds,scale,sides=horizon.analyze_ocean(shot)
print("OCEAN",bounds,{k:len(v) for k,v in sides.items()},flush=True)
assert set(sides)==set(horizon.SIDES)
assert all(len(v)==3 for v in sides.values())
count=horizon.build_ocean(shot,bounds,scale,sides,128)
assert count==16
col=horizon._ocean_collections(shot)[0];assert sum(len(o.data.polygons) for o in col.objects)==16
for o in col.objects:
 assert o.parent==anchor and o.get("wb_manifest")==shot["wb_manifest"]
 assert o.data.uv_layers.get("HorizonRepeatUV") and o.data.attributes.get("wb_water")
 assert o.data.materials[0]!=water and o.data.materials[0].get(horizon.WATER_MAT)
 for p in o.data.polygons:
  co=[o.data.vertices[v].co for v in p.vertices]
  assert all(abs(v.z-.5)<1e-6 for v in co)
  center=sum(co,Vector())/len(co)
  assert center.x<=bounds[0] or center.x>=bounds[1] or center.y<=bounds[2] or center.y>=bounds[3]
print("OCEAN_GEOMETRY_PASS",count,flush=True)
# Existing shader remains unchanged; pack core sees horizon mesh.
from worldbridge_importer import pack_swap
assert not any(n.label=="Repeat inside captured water sprite" for n in water.node_tree.nodes)
assert all(o in pack_swap._terrain_meshes(shot) for o in col.objects)
replacement=bpy.data.images.new("Replacement atlas",width=64,height=64)
slots,ptrs=pack_swap._slots_using(shot,(atlas,))
assert all(any(item[0]==o for item in slots) for o in col.objects)
pack_swap._assign(slots,ptrs,replacement)
slots,ptrs=pack_swap._slots_using(shot,(replacement,))
assert all(any(item[0]==o for item in slots) for o in col.objects)
assert all(any(n.label=="Repeat inside captured water sprite" for n in o.material_slots[0].material.node_tree.nodes) for o in col.objects)
pack_swap._assign(slots,ptrs,atlas)
assert all(any(item[0]==o for item in pack_swap._slots_using(shot,(atlas,))[0]) for o in col.objects)
# Restore original effective slots before subsequent boundary checks.
for o in chunks.values():o.material_slots[0].link="DATA"
print("PACK_REMAP_PASS",flush=True)

horizon.remove_ocean(shot);assert not horizon._ocean_collections(shot)
# Land on one corner invalidates both corresponding ocean sides.
o=chunks[(-1,-1)]
for v in o.data.vertices:v.co.z=3
o.data.attributes["wb_water"].data.foreach_set("value",np.zeros(4,np.float32))
o.data.materials[0]=land;o.data.update();bpy.context.view_layer.update()
_,_,sides=horizon.analyze_ocean(shot)
print("LAND",list(sides),flush=True);assert set(sides)=={"EAST","SOUTH"}
# Incomplete streaming and missing captured column can't be mistaken for an edge.
shot["wb_region_loaded_sections"]=8
try:horizon.analyze_ocean(shot);raise AssertionError("Partial preview accepted")
except ValueError:pass
shot["wb_region_loaded_sections"]=9
bad=json.loads(shot[horizon.CACHE]);bad["captured_runs"]=[[z,-1,1,0] for z in (-1,0)]+[[1,-1,0,0]];bad["captured_columns"]=8
shot[horizon.CACHE]=json.dumps(bad)
try:horizon.analyze_ocean(shot);raise AssertionError("Incomplete coverage accepted")
except ValueError:pass
horizon.cache_coverage(shot,manifest)
print("PARTIAL_GUARD_PASS",flush=True)
# Existing compositor chain is left intact and is restored after removal.
if bpy.app.version>=(5,0,0):
 tree=bpy.data.node_groups.new("Existing","CompositorNodeTree");tree.interface.new_socket(name="Image",in_out="OUTPUT",socket_type="NodeSocketColor");s.compositing_node_group=tree
 rl=tree.nodes.new("CompositorNodeRLayers");out=tree.nodes.new("NodeGroupOutput")
else:
 s.use_nodes=True;tree=s.node_tree
 rl=next(n for n in tree.nodes if n.type=="R_LAYERS");out=next(n for n in tree.nodes if n.type=="COMPOSITE")
h=tree.nodes.new("CompositorNodeHueSat");h.label="Existing color look";tree.links.new(rl.outputs["Image"],h.inputs["Image"]);tree.links.new(h.outputs[0],out.inputs["Image"])
before=s.view_layers[0].use_pass_z
horizon.apply_atmos(s)
n=horizon._atmos_node(s);assert n
assert h.inputs["Image"].links[0].from_node==n and n.inputs["Image"].links[0].from_node==rl
assert out.inputs["Image"].links[0].from_node==h
s.mcblend_horizon.atmos_enabled=False;assert n.inputs["Strength"].default_value==0
horizon.remove_atmos(s)
assert h.inputs["Image"].links[0].from_node==rl and out.inputs["Image"].links[0].from_node==h
assert s.view_layers[0].use_pass_z==before
print("ATMOS_CHAIN_PASS",flush=True)
print("ALL_HORIZON_QA_PASS",flush=True)
