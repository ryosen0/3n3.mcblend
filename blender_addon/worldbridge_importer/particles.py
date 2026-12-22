"""Actual Minecraft quad particle streams, imported as editable animated native planes."""
import json, math, struct
from pathlib import Path
import bpy
from mathutils import Quaternion, Vector
from .entities import Curves, empty, _visibility
from .wbc import export_asset
from .camera import BASIS_Q

MAX_TRACKS=4000
MAX_SAMPLES=120_000
MAX_SPRITES=512
MAX_FILE=64*1024*1024
MAX_TEXTURE_BYTES=32*1024*1024
ROW_LAYOUT="frame,x,y,z,qx,qy,qz,qw,cqx,cqy,cqz,cqw,rqx,rqy,rqz,rqw,half_size,argb,light,offscreen"

def sidecar(camera):
    return Path(camera['wb_camera_file']).with_suffix('.particles.json')

def bundle_for(shot,camera):
    return next((g for g in shot.children if g.get('wb_particle_camera')==camera),None)

def activate_particle_take(scene,camera):
    # A user-created camera should not hide imported particles. Explicit imported take switching
    # calls this function; the controller can then target any scene camera from its dropdown.
    for g in scene.collection.children_recursive:
        if 'wb_particle_camera' in g:
            active=g['wb_particle_camera']==camera
            g.hide_render=not active
            g.hide_viewport=not active

def _quat(q):
    result=Quaternion((q[3],q[0],q[1],q[2]));result.normalize();return result

def _valid_quat(q):
    return 0.9 <= sum(v*v for v in q) <= 1.1

def _finite(value):
    return type(value) in (float,int) and math.isfinite(value)

def validate(path,camera):
    if path.stat().st_size>MAX_FILE:raise ValueError("Particle sidecar oversized")
    data=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data,dict) or data.get("format")!="wbridge-particles" or data.get("version")!=1:
        raise ValueError("Unknown particle sidecar format")
    if data.get("coordinate_system")!="minecraft" or data.get("row_layout")!=ROW_LAYOUT:
        raise ValueError("Unknown particle coordinates/row layout")
    if not camera.get("wb_shot_id") or data.get("shot_id")!=camera["wb_shot_id"]:
        raise ValueError("Particle sidecar belongs to another take")
    n=camera["wb_frame_count"]
    if data.get("frame_count")!=n or not _finite(data.get("fps")) or not math.isclose(data["fps"],camera["wb_fps"],rel_tol=1e-6):
        raise ValueError("Particle timeline mismatch")
    if type(data.get("committed_frames")) is not int or not 0<=data["committed_frames"]<=n:
        raise ValueError("Invalid committed particle frame count")
    entries=data.get("sprites");tracks=data.get("tracks")
    if not isinstance(entries,list) or len(entries)>MAX_SPRITES or not isinstance(tracks,list) or len(tracks)>MAX_TRACKS:
        raise ValueError("Invalid particle asset/track counts")
    sprites={};size_sum=0
    for s in entries:
        if not isinstance(s,dict) or not isinstance(s.get("id"),str) or not s["id"] or s["id"] in sprites:raise ValueError("Duplicate particle sprite")
        dims=(s.get("width"),s.get("height"))
        if any(type(x) is not int or not 1<=x<=1024 for x in dims):raise ValueError("Invalid particle sprite dimensions")
        path_png=export_asset(path.parent,s["file"])
        size=path_png.stat().st_size;size_sum+=size
        if size>4*1024*1024 or size_sum>MAX_TEXTURE_BYTES:raise ValueError("Particle sprite budget exceeded")
        with path_png.open('rb') as f:header=f.read(24)
        if len(header)!=24 or header[:8]!=b'\x89PNG\r\n\x1a\n' or header[12:16]!=b'IHDR' or struct.unpack(">II",header[16:24])!=dims:
            raise ValueError("Particle PNG dimensions/header mismatch")
        sprites[s["id"]]=(s,path_png)
    total=0;ids=set();owners=set()
    for track in tracks:
        if not isinstance(track,dict) or type(track.get("id")) is not int or track["id"]<=0 or track["id"] in ids:
            raise ValueError("Invalid duplicate particle track")
        ids.add(track["id"])
        owner=track.get("particle")
        if type(owner) is not int or owner<=0 or type(track.get("quad")) is not int or not 0<=track["quad"]<32:
            raise ValueError("Invalid particle/quad ID")
        owners.add(owner)
        if track.get("sprite") not in sprites or not isinstance(track.get("kind"),str) or len(track["kind"])>256:
            raise ValueError("Invalid particle track sprite/type")
        if type(track.get("camera_billboard")) is not bool or type(track.get("translucent")) is not bool:
            raise ValueError("Invalid particle layer/facing mode")
        uv=track.get("uv")
        if not isinstance(uv,list) or len(uv)!=4 or not all(_finite(u) and 0<=u<=1 for u in uv):
            raise ValueError("Invalid particle sprite crop")
        rows=track.get("frames")
        if not isinstance(rows,list) or not rows:
            raise ValueError("Empty particle track")
        total+=len(rows)
        if total>MAX_SAMPLES:raise ValueError("Particle sample cap exceeded")
        last=-1
        for row in rows:
            if not isinstance(row,list) or len(row)!=20 or not all(_finite(v) for v in row):
                raise ValueError("Malformed particle pose")
            f=row[0]
            if type(f) is not int or not last<f<n:raise ValueError("Particle frames out of sequence")
            if any(abs(v)>30_100_000 for v in row[1:4]) or not all(_valid_quat(row[i:i+4]) for i in (4,8,12)):
                raise ValueError("Invalid particle position/orientation")
            if not 0<row[16]<=256 or type(row[17]) is not int or not 0<=row[17]<2**32 or type(row[18]) is not int or not 0<=row[18]<=0xFFFFFFFF or type(row[19]) is not int or row[19] not in (0,1):
                raise ValueError("Invalid particle size/color/light")
            last=f
    if data.get("samples")!=total:
        raise ValueError("Particle sample count mismatch")
    rendered=sum(row[19]==0 for t in tracks for row in t["frames"])
    if data.get("rendered_samples")!=rendered or data.get("offscreen_samples")!=total-rendered:
        raise ValueError("Particle coverage counters mismatch")
    return data,sprites,owners

def _continuous(rows):
    prev=None;out=[]
    for q in rows:
        if prev is not None and prev.dot(q)<0:q.negate()
        out.append(q);prev=q
    return out

def _material(image,key,translucent):
    # All source pixels packed; per-object animated vanilla ARGB multiplies image color and opacity.
    mat=bpy.data.materials.new("MCBlend particle | "+key)
    mat.use_nodes=True;mat.surface_render_method="DITHERED"
    mat.diffuse_color=(1,1,1,1)
    mat["wb_particle_material"]=True
    mat["wb_particle_translucent"]=translucent
    nodes=mat.node_tree.nodes;links=mat.node_tree.links;nodes.clear()
    tex=nodes.new("ShaderNodeTexImage");tex.image=image;tex.interpolation="Closest";tex.extension="CLIP";tex.label="Original Minecraft sprite"
    tex.location=(-600,120)
    data=nodes.new("ShaderNodeObjectInfo");data.location=(-600,-170);data.label="Captured ARGB per particle"
    mul=nodes.new("ShaderNodeMixRGB");mul.blend_type="MULTIPLY";mul.inputs[0].default_value=1
    mul.location=(-330,120);links.new(tex.outputs["Color"],mul.inputs[1]);links.new(data.outputs["Color"],mul.inputs[2])
    alpha=nodes.new("ShaderNodeMath");alpha.operation="MULTIPLY";alpha.location=(-330,-140)
    links.new(tex.outputs["Alpha"],alpha.inputs[0])
    if data.outputs.get("Alpha") is None:
        raise RuntimeError("Blender Object Info Alpha unavailable; particle alpha cannot be represented safely")
    links.new(data.outputs["Alpha"],alpha.inputs[1])
    if not translucent:
        cut=nodes.new("ShaderNodeMath");cut.operation="GREATER_THAN";cut.inputs[1].default_value=.1;cut.location=(-120,-140)
        links.new(alpha.outputs[0],cut.inputs[0]);opacity=cut.outputs[0]
    else:opacity=alpha.outputs[0]
    bsdf=nodes.new("ShaderNodeBsdfPrincipled");bsdf.location=(80,100)
    bsdf.inputs["Roughness"].default_value=1.0;bsdf.inputs["Specular IOR Level"].default_value=0.0
    # Native editable material; a small emission component prevents invisible dark sprites.
    # This is intentionally not a fake Minecraft lightmap. Exact packed light is kept on each object.
    if bsdf.inputs.get("Emission Color") is not None:
        links.new(mul.outputs[0],bsdf.inputs["Emission Color"]);bsdf.inputs["Emission Strength"].default_value=.25
    links.new(mul.outputs[0],bsdf.inputs["Base Color"]);links.new(opacity,bsdf.inputs["Alpha"])
    output=nodes.new("ShaderNodeOutputMaterial");output.location=(420,100);links.new(bsdf.outputs[0],output.inputs["Surface"])
    return mat

def _mesh(label,uv,material):
    # Same corners and UV assignment as vanilla QuadParticleRenderState.renderRotatedQuad.
    u0,u1,v0,v1=uv
    mesh=bpy.data.meshes.new(label+" billboard")
    mesh.from_pydata(((1,-1,0),(1,1,0),(-1,1,0),(-1,-1,0)),[],((0,1,2,3),));mesh.update()
    layer=mesh.uv_layers.new(name="Minecraft sprite crop")
    for d,coords in zip(layer.data,((u1,1-v1),(u1,1-v0),(u0,1-v0),(u0,1-v1))):d.uv=coords
    mesh.materials.append(material)
    return mesh

def _orientation_constraint(pivot,controller):
    c=pivot.constraints.new("COPY_ROTATION");c.name="Optional camera-facing particles"
    c.target=controller;c.target_space="WORLD";c.owner_space="WORLD";c.mix_mode="REPLACE"
    c.influence=0.0
    drv=c.driver_add("influence").driver;drv.type="SCRIPTED"
    v=drv.variables.new();v.name="follow";v.type="SINGLE_PROP";v.targets[0].id=controller;v.targets[0].data_path='["wb_follow_camera"]'
    drv.expression="follow"
    return c

def load_particles(shot,camera):
    from .scene import _transaction
    existing=bundle_for(shot,camera)
    if existing:return existing
    path=sidecar(camera);data,sprites,owners=validate(path,camera)
    scale=float(shot["wb_scale"]);origin=shot["wb_mc_origin"];anchor=shot["wb_anchor"]
    scene=bpy.context.scene
    mats={};images={};meshes={}
    with _transaction(scene):
        bundle=bpy.data.collections.new(camera.name+" | Particles");shot.children.link(bundle)
        bundle["wb_particle_camera"]=camera;bundle["wb_particle_tracks"]=len(data["tracks"])
        bundle["wb_particle_owners"]=len(owners);bundle["wb_particle_samples"]=int(data["samples"])
        bundle["wb_particle_offscreen_samples"]=int(data.get("offscreen_samples",0))
        bundle["wb_particle_partial"]=bool(data.get("partial")) or data["committed_frames"]!=data["frame_count"]
        controller=empty(bundle,"Particle Camera Orientation",.07*scale)
        controller["wb_follow_camera"]=False
        controller["wb_particle_controller"]=True
        controller.id_properties_ui("wb_follow_camera").update(description="Use target camera orientation for captured screen-aligned particles; retain original rolls")
        con=controller.constraints.new("COPY_ROTATION");con.name="Particle camera target"
        con.target=camera;con.target_space="WORLD";con.owner_space="WORLD";con.mix_mode="REPLACE"
        bundle["wb_particle_controller"]=controller
        for track in data["tracks"]:
            sid=track["sprite"];desc,png=sprites[sid]
            if sid not in images:
                image=bpy.data.images.load(str(png),check_existing=False);image.name=f"WB Particle {desc.get('name',sid)}"
                if tuple(image.size)!=(desc["width"],desc["height"]):raise ValueError("Decoded particle sprite dimensions mismatch")
                image.pack();images[sid]=image
                from .pack_swap import _safe_model_id
                if _safe_model_id(desc.get("texture_resource")):image["wb_texture_resource"]=desc["texture_resource"]
            mat_key=(sid,track["translucent"])
            if mat_key not in mats:mats[mat_key]=_material(images[sid],desc.get("name",sid),track["translucent"])
            mesh_key=(mat_key,tuple(track["uv"]))
            label=f"Particle {track['particle']}.{track['quad']} {track['kind']}"
            if mesh_key not in meshes:meshes[mesh_key]=_mesh(label,track["uv"],mats[mat_key])
            pivot=empty(bundle,label+" motion",.015*scale,anchor)
            obj=bpy.data.objects.new(label,meshes[mesh_key]);bundle.objects.link(obj);obj.parent=pivot
            obj["wb_actual_particle_part"]=True;obj["wb_particle_id"]=track["particle"];obj["wb_particle_quad"]=track["quad"]
            obj["wb_particle_track"]=track["id"];obj["wb_particle_sprite"]=desc.get("name",sid)
            obj["wb_particle_billboard"]=track["camera_billboard"]
            rows=track["frames"];frames=[r[0]+1 for r in rows]
            loc=[((r[1]-origin[0])*scale,-(r[3]-origin[2])*scale,(r[2]-origin[1])*scale) for r in rows]
            pivot.rotation_mode="QUATERNION";obj.rotation_mode="QUATERNION"
            pc=Curves(pivot);oc=Curves(obj);pc.vector("location",frames,loc)
            # Default exactly replays the original world quaternion. Eligible particles preserve
            # recorded camera-relative roll and use optional controller orientation instead.
            if track["camera_billboard"]:
                orient=_continuous([BASIS_Q@_quat(r[8:12]) for r in rows])
                relative=_continuous([_quat(r[12:16]) for r in rows])
                oc.vector("rotation_quaternion",frames,relative)
                _orientation_constraint(pivot,controller)
            else:
                orient=_continuous([BASIS_Q@_quat(r[4:8]) for r in rows])
            pc.vector("rotation_quaternion",frames,orient)
            show=[(0,0.)]+_visibility([{"frame":r[0]} for r in rows],data["frame_count"])
            if show[-1][0]<data["frame_count"]+1:show.append((data["frame_count"]+1,0.))
            for i in range(3):pc.put("scale",i,show,"CONSTANT")
            oc.vector("scale",frames,[(r[16]*scale,)*3 for r in rows])
            rgba=[tuple(((r[17]>>shift)&255)/255.0 for shift in (16,8,0,24)) for r in rows]
            oc.vector("color",frames,rgba)
            obj["wb_particle_packed_light"]=int(rows[0][18]);obj["wb_particle_offscreen"]=int(rows[0][19])
            oc.put('["wb_particle_packed_light"]',0,[(f,int(row[18])) for f,row in zip(frames,rows)],"CONSTANT")
            oc.put('["wb_particle_offscreen"]',0,[(f,int(row[19])) for f,row in zip(frames,rows)],"CONSTANT")
    activate_particle_take(scene,scene.camera)
    scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)
    return bundle

def try_load_particles(shot,camera):
    if not sidecar(camera).is_file():return None
    try:
        bundle=load_particles(shot,camera)
    except (OSError,ValueError,RuntimeError,TypeError,KeyError,OverflowError) as exc:
        camera["wb_particle_warning"]=str(exc);return None
    if "wb_particle_warning" in camera:del camera["wb_particle_warning"]
    return bundle

def draw_controls(layout,shot,camera):
    b=bundle_for(shot,camera)
    if b is None:
        if camera.get("wb_particle_warning"):layout.label(text="Particles not imported",icon="ERROR")
        return
    row=layout.row();row.label(text=f"{b['wb_particle_tracks']} particle quads | {b['wb_particle_samples']} samples",icon="PARTICLES")
    if b.get("wb_particle_partial"):layout.label(text="Particle capture is partial",icon="ERROR")
    controller=b.get("wb_particle_controller")
    if controller is not None:
        layout.prop(controller,'["wb_follow_camera"]',text="Particles face target camera")
        con=controller.constraints.get("Particle camera target")
        if controller.get("wb_follow_camera") and con is not None:
            layout.prop(con,"target",text="Particle camera")

