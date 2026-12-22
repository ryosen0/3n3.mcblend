import bpy,sys,math,random,numpy as np,os
from pathlib import Path
from mathutils import Vector
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'blender_addon'))
from worldbridge_importer import lookdev,materials,pocket
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
lookdev.register()
shot=bpy.data.collections.new("Synthetic Pocket Woodland");s.collection.children.link(shot)
anchor=bpy.data.objects.new("Shot Root",None);shot.objects.link(anchor);shot["wb_anchor"]=anchor;shot["wb_manifest"]="synthetic validation only";shot["wb_scale"]=1.
# original pixel textures generated from scratch, not historic copyrighted texture files
rng=np.random.default_rng(42);pix=np.zeros((16,96,4),np.float32)
palette=[(.11,.40,.12),(.39,.26,.17),(.13,.25,.055),(.27,.18,.11),(.63,.62,.56),(.07,.31,.06)]
for i,c in enumerate(palette):
  noise=rng.uniform(.72,1.25,(16,16,1));tile=np.clip(np.array(c).reshape(1,1,3)*noise,0,1)
  # image pixels linear: convert hand-chosen display sRGB into linear
  tile=np.where(tile<=.04045,tile/12.92,((tile+.055)/1.055)**2.4)
  pix[:,i*16:(i+1)*16,:3]=tile;pix[:,i*16:(i+1)*16,3]=1
# pixel-leaf gaps deliberately preserved
mask=rng.random((16,16))<.10;pix[:,5*16:6*16,3][mask]=0
img=bpy.data.images.new("Synthetic pixel atlas",width=96,height=16,float_buffer=True);img.colorspace_settings.name='Non-Color';img.pixels.foreach_set(pix.ravel());img.update()
mats=materials.create_materials({"materials":[{"name":"opaque","render_type":"opaque"},{"name":"cutout","render_type":"cutout"}]},img,"Synthetic QA")
V=[[],[]];F=[[],[]];UV=[[],[]]
def quad(coords,tile,mat=0):
  a=len(V[mat]);V[mat].extend(coords);F[mat].append((a,a+1,a+2,a+3))
  u0=(tile*16+.05)/96;u1=((tile+1)*16-.05)/96;UV[mat].extend(((u0,.003),(u1,.003),(u1,.997),(u0,.997)))
def cube(x,y,z,top,side,bottom,mat=0,skipbottom=False):
  P=[(x,y,z),(x+1,y,z),(x+1,y+1,z),(x,y+1,z),(x,y,z+1),(x+1,y,z+1),(x+1,y+1,z+1),(x,y+1,z+1)]
  for indices,tile in [((4,5,6,7),top),((0,3,2,1),bottom),((0,1,5,4),side),((1,2,6,5),side),((2,3,7,6),side),((3,0,4,7),side)]:
    if skipbottom and indices==(0,3,2,1):continue
    quad([P[t] for t in indices],tile,mat)
def h(x,y):
  return int(1.7*math.sin(x*.15)+1.2*math.cos(y*.14)+.025*y)
for x in range(-28,29):
 for y in range(-8,69):
  z=h(x,y)
  quad([(x,y,z),(x+1,y,z),(x+1,y+1,z),(x,y+1,z)],0)
  for dx,dy,coords in [(0,-1,[(x,y),(x+1,y)]),(1,0,[(x+1,y),(x+1,y+1)]),(0,1,[(x+1,y+1),(x,y+1)]),(-1,0,[(x,y+1),(x,y)])]:
   nz=h(x+dx,y+dy)
   for zz in range(nz,z):
    a,b=coords;quad([(a[0],a[1],zz),(b[0],b[1],zz),(b[0],b[1],zz+1),(a[0],a[1],zz+1)],1)
for x,y,tall,birch in [(-8,10,5,False),(3,16,5,True),(15,12,6,False),(-14,28,5,False),(7,32,5,True),(0,40,5,False),(22,28,7,False),(-3,48,5,True),(-20,55,6,True),(20,50,5,False)]:
 z=h(x,y)
 for i in range(tall):cube(x,y,z+i,3,4 if birch else 3,3)
 for i in range(-2,3):
  for j in range(-2,3):
   for k in range(tall-2,tall+1):
    if (k==tall and abs(i)+abs(j)>2) or (abs(i)==2 and abs(j)==2):continue
    cube(x+i,y+j,z+k,5,5,5,1)
for index,mat in enumerate(mats):
 mesh=bpy.data.meshes.new("Woodland voxels "+str(index));mesh.from_pydata(V[index],[],F[index]);mesh.update();mesh.materials.append(mat)
 uv=mesh.uv_layers.new(name="UVMap");uv.data.foreach_set("uv",np.array(UV[index],np.float32).ravel())
 tint=mesh.color_attributes.new(name="Tint",type="FLOAT_COLOR",domain="POINT");tint.data.foreach_set("color",np.ones(len(mesh.vertices)*4,np.float32))
 em=mesh.attributes.new("wb_emission","FLOAT","POINT");em.data.foreach_set("value",np.zeros(len(mesh.vertices),np.float32))
 ob=bpy.data.objects.new(mesh.name,mesh);shot.objects.link(ob);ob.parent=anchor
cam=bpy.data.cameras.new("Camera");co=bpy.data.objects.new("Camera",cam);s.collection.objects.link(co);s.camera=co
co.location=(0,-6,5.5);co.rotation_euler=(Vector((0,26,2))-co.location).to_track_quat("-Z","Y").to_euler();cam.lens=25
s.render.engine="BLENDER_EEVEE" if bpy.app.version>=(5,0,0) else "BLENDER_EEVEE_NEXT";s.render.resolution_x=872;s.render.resolution_y=654;s.render.resolution_percentage=100;s.render.image_settings.file_format='PNG';s.eevee.taa_render_samples=16
# Stable default color-management across both runs.
state=s.mcblend_look
old=dict(sun=1.65, angle=3.0, elevation=42, azimuth=35, ambient=.48,sky=(.41,.63,.94), light=(1,.88,.68),water=1.,water_color=(.038,.24,.62),rough=.36,clarity=.30,waves=.035,speed=.21,mist=.27,mist_color=(.49,.68,.91),far=115,sat=1.10,exposure=.10,grain=.13,soften=.11)
for k,v in old.items():setattr(state,k,v)
lookdev.install(s,shot)
def render(name):
 s.render.filepath=str(root/'qa'/'pocket'/name);bpy.ops.render.render(write_still=True);print("RENDER_PASS",name,flush=True)
if os.environ.get("POCKET_RENDER")=="1" and not (root/"qa"/"pocket"/"2012-before.png").exists():render("2012-before.png")
for k,v in lookdev.PRESETS["POCKET"].items():setattr(state,k,v)
lookdev.sync(state,s)
assert state.classic_count==2
assert s.render.engine in {"BLENDER_EEVEE","BLENDER_EEVEE_NEXT"} and s.eevee.taa_render_samples==16
for mat in mats:
 assert pocket._find(mat,"Classic blend").inputs[0].default_value==1
 assert pocket._find(mat,"Classic diffuse / brightness")
 assert mat.node_tree.nodes["Minecraft Block Atlas"].interpolation=="Closest"
 if mat.get("wb_render_type")=="cutout":assert pocket._find(mat,"Original alpha mask")
assert state.mist==1 and state.far==64 and state.grain==0 and state.water==0
if os.environ.get("POCKET_RENDER")=="1":render("2012-after.png")
from worldbridge_importer import pack_swap
replacement=bpy.data.images.new("Replacement atlas",width=96,height=16)
# Use the same slot remap operation as resource packs.
for ob in shot.all_objects:
 if ob.type=="MESH":ob["wb_manifest"]=shot["wb_manifest"]
slots,ptrs=pack_swap._slots_using(shot,(img,))
pack_swap._assign(slots,ptrs,replacement)
slots,ptrs=pack_swap._slots_using(shot,(replacement,))
assert all(pocket._find(mat,"Classic blend") for _,_,mat in slots)
pack_swap._assign(slots,ptrs,img)
print("POCKET_PACK_REMAP_PASS",flush=True)
state.classic_faces=0
assert all(not pocket._find(slot.material,"Classic blend") for ob in shot.all_objects if ob.type=="MESH" for slot in ob.material_slots)
# Source material graph was never shared externally; original slots are restored.
for ob in shot.all_objects:
 if ob.type=="MESH":
  for slot in ob.material_slots:slot.link="DATA"
for mat in mats:pocket.restore(mat)
assert all(not pocket._find(mat,"Classic blend") for mat in mats)
for mat in mats:
 assert next(n for n in mat.node_tree.nodes if n.type=="OUTPUT_MATERIAL").inputs["Surface"].links[0].from_node.type=="BSDF_PRINCIPLED"
print("POCKET_QA_PASS",flush=True)
