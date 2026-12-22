"""Integrated Smart Terrain 1.1: conservative static batching in a separate render copy."""
import bpy, numpy as np, math, collections, json, os, time
from mathutils import Matrix

ATTR_BASE={".corner_edge",".corner_vert",".edge_verts",".select_edge",".select_poly",".select_vert","Tint","UVMap","custom_normal","material_index","position","sharp_edge","sharp_face","wb_emission"}
ATTR_WATER=ATTR_BASE|{"wb_water"}
TAG="wb_static_terrain_batch"
OBJ_KEYS={"wb_cx","wb_cy","wb_cz","wb_format_version","wb_lod","wb_manifest","wb_source"}
from pathlib import Path
from .render_copy_state import is_locked, require_editable, mark_render_copy, locked_camera_matches


def _selected_shot(scene):
    state = getattr(scene, "mcblend_ui", None)
    shot = state.shot if state else None
    if not shot or "wb_manifest" not in shot or "wb_mc_origin" not in shot or shot not in scene.collection.children_recursive:
        raise ValueError("Choose an imported MCBlend replay first.")
    if not scene.camera or shot.objects.get(scene.camera.name) != scene.camera:
        raise ValueError("Activate a camera from the selected replay before optimizing.")
    return shot


def _canonical_complete(scene, shot):
    """Check capture identities against the original manifest, never sampled alternatives."""
    from .region_stream import index_chunks, source_manifest, protected_columns
    from .wbc import read_manifest
    if shot.get("wb_mesh_mode", "CHUNKS") != "CHUNKS" or shot.get("wb_block_base"):
        raise ValueError("Render optimization needs original chunk meshes (no merged/manual terrain states).")
    # Reject source collections shared into another scene; batching would change both.
    descendants = {shot.as_pointer(), *(c.as_pointer() for c in shot.children_recursive)}
    if any(other != scene and any(c.as_pointer() in descendants for c in other.collection.children_recursive) for other in bpy.data.scenes):
        raise ValueError("Replay collections are shared with another scene. Make an independent shot first.")
    if shot.get("wb_region_manifest_sha256"):
        _, data = source_manifest(shot)
    else:
        # Legacy imports can be verified only while their original manifest remains available.
        data = read_manifest(Path(shot["wb_manifest"]))
        if shot.get("wb_shot_id") != data.get("shot_id"):
            raise ValueError("Legacy source manifest does not match this replay.")
    rows = index_chunks(data)
    if not rows:
        raise ValueError("The capture contains no terrain sections.")
    if shot.get("wb_region_source_sections", len(rows)) != len(rows):
        raise ValueError("Saved source-section count differs from the original capture.")
    if shot.get("wb_region_preview_columns", 0):
        raise ValueError("Sampled preview is active. Restore the exact captured source before batching.")
    loaded = {}
    manifest = shot["wb_manifest"]
    for obj in shot.all_objects:
        if obj.type != "MESH" or obj.get("wb_manifest") != manifest:
            continue
        if obj.get("wb_region_proxy"):
            if not (obj.hide_render and obj.hide_viewport):
                raise ValueError("Sampled preview is active. Restore exact source for final render.")
            # Archived hidden proxies stay untouched, even once every exact section is resident.
            continue
        if obj.get(TAG):
            raise ValueError("This replay has already been batched. Open the original editable scene.")
        if obj.get("wb_block_variant"):
            continue
        if any(k in obj for k in ("wb_preview_hidden_render", "wb_preview_hidden_viewport")):
            raise ValueError("Exact terrain is hidden by a preview. Restore exact source first.")
        if all(k in obj for k in ("wb_cx", "wb_cy", "wb_cz")):
            key = tuple(int(obj[k]) for k in ("wb_cx", "wb_cy", "wb_cz"))
            if key in loaded:
                raise ValueError("Duplicate canonical terrain sections; re-import before optimizing.")
            loaded[key] = obj
    if set(loaded) != set(rows):
        missing = len(set(rows) - set(loaded))
        extra = len(set(loaded) - set(rows))
        raise ValueError(f"Source terrain incomplete: {missing} missing, {extra} unexpected sections. Load exact source first.")
    for key, obj in loaded.items():
        tier = rows[key].get("lod", 0)
        if int(obj.get("wb_lod", 0)) != tier:
            raise ValueError("Loaded section representation differs from its canonical source tier.")
    return protected_columns(shot)


def _visible_collections(scene):
    # Collection exclusion/hiding may apply even when an object's individual hide flags are false.
    view = bpy.context.view_layer
    visible = set()
    def visit(layer, blocked=False):
        col = layer.collection
        blocked = blocked or layer.exclude or layer.hide_viewport or col.hide_render or col.hide_viewport
        if not blocked:
            visible.add(col.as_pointer())
        for child in layer.children:
            visit(child, blocked)
    if view and bpy.context.scene == scene:
        visit(view.layer_collection)
    return visible


def _far(obj, shot):
    origin = shot["wb_mc_origin"]
    cx, cz = math.floor(float(origin[0]) / 16), math.floor(float(origin[2]) / 16)
    return int(obj["wb_lod"]) >= 1 or max(abs(int(obj["wb_cx"]) - cx), abs(int(obj["wb_cz"]) - cz)) > 16


def _supported(scene):
    return bpy.app.version >= (5, 3, 0) and scene.render.engine in {"BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"}


def _require_supported(scene):
    if bpy.app.version < (5, 3, 0):
        raise ValueError("Render Optimization requires Blender 5.3 or later (exact corner-normal preservation).")
    if scene.render.engine not in {"BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"}:
        raise ValueError("Switch the render engine to EEVEE first.")


def _schema(m):
    return tuple(sorted((a.name,a.data_type,a.domain) for a in m.attributes))
def _pure_translation(o):
    return np.allclose(np.array(o.matrix_local.to_3x3()),np.eye(3),atol=1e-7,rtol=0) and np.allclose(np.array(o.matrix_parent_inverse),np.eye(4),atol=1e-7,rtol=0)
def _safe_material(m,seen=None):
    if not m or not m.node_tree:return False
    seen=seen or set()
    def walk(tree):
        if tree.as_pointer() in seen:return True
        seen.add(tree.as_pointer())
        for n in tree.nodes:
            if n.type=="GROUP" and n.node_tree and not walk(n.node_tree):return False
            if n.type=="OBJECT_INFO" and any(l.from_node==n for l in tree.links):return False
            if n.type=="TEX_COORD" and any(l.from_node==n and l.from_socket.name in {"Generated","Object","Normal"} for l in tree.links):return False
        return True
    return walk(m.node_tree)
def _dynamic_refs(scene):
    # Existing dynamic originals and variants must remain addressable by coordinate. Also keep
    # every chunk key used by any current variant, including other loaded camera takes.
    refs=set()
    for o in scene.objects:
        if not (o.get("wb_block_variant") or o.name.startswith("WB state original") or o.name.startswith("WB dynamic")):continue
        if all(k in o for k in ("wb_cx","wb_cy","wb_cz")):
            refs.add((str(o.get("wb_manifest","")),int(o["wb_cx"]),int(o["wb_cy"]),int(o["wb_cz"])))
        # Some historical variants store the key in their name, rather than properties.
        import re
        m=re.match(r"WB (?:dynamic|state original) (-?\d+)_(-?\d+)_(-?\d+)(?:\.\d+)?$",o.name)
        if m:refs.add((str(o.get("wb_manifest","")),*(int(x) for x in m.groups())))
    return refs
def candidate(o, refs, material_cache, protected, visible):
    if o.type!="MESH" or not o.name.startswith("chunk_") or set(o.keys())!=OBJ_KEYS:return False
    key=(str(o["wb_manifest"]),int(o["wb_cx"]),int(o["wb_cy"]),int(o["wb_cz"]))
    if (key in refs or ("",*key[1:]) in refs or (key[1],key[3]) in protected
            or o.get("wb_region_proxy") or "wb_preview_hidden_render" in o or "wb_preview_hidden_viewport" in o):return False
    if o.hide_render or o.hide_viewport or o.hide_get() or o.animation_data or o.modifiers or o.constraints or o.children or o.users!=1 or o.data.users!=1 or o.data.shape_keys or len(o.users_collection)!=1 or not o.parent:return False
    coll=o.users_collection[0]
    if (coll.get("wb_lod_tier") is None or coll.get("wb_block_lod_group")
            or coll.as_pointer() not in visible or not _pure_translation(o)
            or not _is_static_ancestry(o.parent) or o.library or o.data.library):return False
    m=o.data
    if set(m.attributes.keys()) not in (ATTR_BASE,ATTR_WATER):return False
    if set(m.keys()) not in ({"wb_original_vertices"},{"wb_original_vertices","wb_has_water"}):return False
    if not m.has_custom_normals or tuple(u.name for u in m.uv_layers)!=("UVMap",):return False
    if not m.polygons or any(p.loop_total!=4 or p.use_smooth for p in m.polygons):return False
    if len(m.materials)!=3 or any(slot.link not in {"DATA","OBJECT"} for slot in o.material_slots):return False
    for mat in list(m.materials)+[slot.material for slot in o.material_slots]:
        if not mat:return False
        mid=mat.as_pointer()
        if mid not in material_cache:material_cache[mid]=_safe_material(mat)
        if not material_cache[mid]:return False
    return True
def _object_signature(o):
    return (tuple(o.color),o.pass_index,o.display_type,o.show_in_front,o.visible_camera,o.visible_shadow,o.visible_diffuse,o.visible_glossy,o.visible_transmission,o.visible_volume_scatter,o.is_holdout,o.is_shadow_catcher)
def plan(scene,tile_size=4,far_only=True,shot=None):
    if tile_size not in (2,4,8):raise ValueError("Choose 2, 4 or 8 chunks per tile.")
    _require_supported(scene)
    require_editable(scene)
    shot=shot or _selected_shot(scene)
    protected=_canonical_complete(scene,shot)
    refs=_dynamic_refs(scene); cache={}
    # A dynamic base or variant can depend on neighboring faces within a whole column;
    # never merge any section of a protected or observed changing column.
    protected=protected|{(x,z) for manifest,x,y,z in refs if not manifest or manifest==shot["wb_manifest"]}
    visible=_visible_collections(scene)
    groups={}
    for o in shot.all_objects:
        if o.get("wb_manifest")!=shot["wb_manifest"] or not candidate(o,refs,cache,protected,visible):continue
        far=_far(o,shot)
        if far_only and not far:continue
        c=o.users_collection[0]
        key=(c.name,o.parent.name,str(o["wb_manifest"]),int(o["wb_lod"]),far,int(o["wb_cx"])//tile_size,int(o["wb_cz"])//tile_size,_schema(o.data),tuple(m.as_pointer() for m in o.data.materials),tuple((slot.link,slot.material.as_pointer()) for slot in o.material_slots),_object_signature(o))
        groups.setdefault(key,[]).append(o)
    return [sorted(v,key=lambda o:o.name) for v in groups.values() if len(v)>1]
def arr(coll,prop,size,dtype):
    out=np.empty(len(coll)*size,dtype=dtype)
    coll.foreach_get(prop,out)
    return out.reshape(-1,size) if size>1 else out
def _read(o,origin):
    m=o.data
    coords=arr(m.vertices,"co",3,np.float32)
    offset=np.array(o.matrix_local.translation,dtype=np.float64)-origin
    v=(coords.astype(np.float64)+offset).astype(np.float32)
    # Round-off bound between old and new parent-space coordinates.
    err=np.max(np.abs(v.astype(np.float64)-coords.astype(np.float64)-offset)) if len(v) else 0
    return dict(v=v,e=arr(m.edges,"vertices",2,np.int32),lv=arr(m.loops,"vertex_index",1,np.int32),le=arr(m.loops,"edge_index",1,np.int32),ps=arr(m.polygons,"loop_start",1,np.int32),pt=arr(m.polygons,"loop_total",1,np.int32),mi=arr(m.polygons,"material_index",1,np.int32),uv=arr(m.uv_layers["UVMap"].data,"uv",2,np.float32),tint=arr(m.color_attributes["Tint"].data,"color",4,np.float32),em=arr(m.attributes["wb_emission"].data,"value",1,np.float32),water=arr(m.attributes["wb_water"].data,"value",1,np.float32) if "wb_water" in m.attributes else None,sharp_edge=arr(m.attributes["sharp_edge"].data,"value",1,np.bool_),sharp_face=arr(m.attributes["sharp_face"].data,"value",1,np.bool_),cn=arr(m.attributes["custom_normal"].data,"value",2,np.int32),normal=arr(m.corner_normals,"vector",3,np.float32),select_v=arr(m.attributes[".select_vert"].data,"value",1,np.bool_),select_e=arr(m.attributes[".select_edge"].data,"value",1,np.bool_),select_p=arr(m.attributes[".select_poly"].data,"value",1,np.bool_),err=err)
def _new_or_attr(mesh,name,dtype,domain):
    a=mesh.attributes.get(name)
    return a if a else mesh.attributes.new(name=name,type=dtype,domain=domain)
def _setattr(m,name,dtype,domain,values,prop="value"):
    _new_or_attr(m,name,dtype,domain).data.foreach_set(prop,values.ravel())
def build_batch(srcs, far=False):
    first=srcs[0]; origin=np.array(first.matrix_local.translation,dtype=np.float64)
    data=[_read(o,origin) for o in srcs]
    vo=eo=lo=0
    for d in data:
        d["e"]+=vo; d["lv"]+=vo; d["le"]+=eo; d["ps"]+=lo
        vo+=len(d["v"]);eo+=len(d["e"]);lo+=len(d["lv"])
    def cat(k):return np.concatenate([d[k] for d in data],axis=0)
    expected={k:cat(k) for k in ("v","e","lv","le","ps","pt","mi","uv","tint","em","sharp_edge","sharp_face","cn","normal","select_v","select_e","select_p")}
    if data[0]["water"] is not None:expected["water"]=cat("water")
    maxerr=max(d["err"] for d in data)
    if maxerr>0.00005:raise ValueError("World transform precision exceeds tolerance; use smaller tile size.")
    name=f"WB static LOD {int(first['wb_lod'])} [{int(first['wb_cx'])},{int(first['wb_cz'])}]"
    mesh=bpy.data.meshes.new(name)
    try:
        mesh.vertices.add(len(expected["v"]));mesh.vertices.foreach_set("co",expected["v"].ravel())
        mesh.edges.add(len(expected["e"]));mesh.edges.foreach_set("vertices",expected["e"].ravel())
        mesh.loops.add(len(expected["lv"]));mesh.loops.foreach_set("vertex_index",expected["lv"]);mesh.loops.foreach_set("edge_index",expected["le"])
        mesh.polygons.add(len(expected["ps"]));mesh.polygons.foreach_set("loop_start",expected["ps"]);mesh.polygons.foreach_set("loop_total",expected["pt"])
        for mat in first.data.materials:mesh.materials.append(mat)
        mesh.polygons.foreach_set("material_index",expected["mi"])
        mesh.polygons.foreach_set("use_smooth",np.zeros(len(expected["mi"]),dtype=np.bool_))
        mesh.update(calc_edges=False)
        uv=mesh.uv_layers.new(name="UVMap");uv.data.foreach_set("uv",expected["uv"].ravel())
        tint=mesh.color_attributes.new(name="Tint",type="FLOAT_COLOR",domain="POINT");tint.data.foreach_set("color",expected["tint"].ravel())
        _setattr(mesh,"wb_emission","FLOAT","POINT",expected["em"])
        if "water" in expected:_setattr(mesh,"wb_water","FLOAT","POINT",expected["water"]);mesh["wb_has_water"]=True
        _setattr(mesh,"sharp_edge","BOOLEAN","EDGE",expected["sharp_edge"])
        _setattr(mesh,"sharp_face","BOOLEAN","FACE",expected["sharp_face"])
        _setattr(mesh,"custom_normal","INT16_2D","CORNER",expected["cn"])
        _setattr(mesh,".select_vert","BOOLEAN","POINT",expected["select_v"])
        _setattr(mesh,".select_edge","BOOLEAN","EDGE",expected["select_e"])
        _setattr(mesh,".select_poly","BOOLEAN","FACE",expected["select_p"])
        mesh["wb_original_vertices"]=sum(int(o.data["wb_original_vertices"]) for o in srcs)
        mesh.update(calc_edges=False)
        # Re-read complete arrays. Exact UV/material/tint/emission/water/edge/corner topology + raw custom normal encoding.
        observed={"v":arr(mesh.vertices,"co",3,np.float32),"e":arr(mesh.edges,"vertices",2,np.int32),"lv":arr(mesh.loops,"vertex_index",1,np.int32),"le":arr(mesh.loops,"edge_index",1,np.int32),"ps":arr(mesh.polygons,"loop_start",1,np.int32),"pt":arr(mesh.polygons,"loop_total",1,np.int32),"mi":arr(mesh.polygons,"material_index",1,np.int32),"uv":arr(mesh.uv_layers["UVMap"].data,"uv",2,np.float32),"tint":arr(mesh.color_attributes["Tint"].data,"color",4,np.float32),"em":arr(mesh.attributes["wb_emission"].data,"value",1,np.float32),"sharp_edge":arr(mesh.attributes["sharp_edge"].data,"value",1,np.bool_),"sharp_face":arr(mesh.attributes["sharp_face"].data,"value",1,np.bool_),"cn":arr(mesh.attributes["custom_normal"].data,"value",2,np.int32),"normal":arr(mesh.corner_normals,"vector",3,np.float32),"select_v":arr(mesh.attributes[".select_vert"].data,"value",1,np.bool_),"select_e":arr(mesh.attributes[".select_edge"].data,"value",1,np.bool_),"select_p":arr(mesh.attributes[".select_poly"].data,"value",1,np.bool_)}
        if "water" in expected:observed["water"]=arr(mesh.attributes["wb_water"].data,"value",1,np.float32)
        for k in expected:
            equal=np.allclose(expected[k],observed[k],atol=0.0001,rtol=0) if k=="normal" else np.array_equal(expected[k],observed[k])
            if not equal:raise ValueError(f"{name}: preservation check failed for {k}")
        if tuple(mesh.materials)!=tuple(first.data.materials):raise ValueError("Material identity changed.")
        obj=bpy.data.objects.new(name,mesh)
        obj.parent=first.parent
        obj.location=tuple(origin.tolist())
        for dst,src in zip(obj.material_slots,first.material_slots):
            dst.link=src.link
            if src.link=="OBJECT":dst.material=src.material
        if any((a.link,a.material)!=(b.link,b.material) for a,b in zip(obj.material_slots,first.material_slots)):
            bpy.data.objects.remove(obj,do_unlink=True)
            raise ValueError("Effective resource-pack material identity changed.")
        for prop in ("color","pass_index","display_type","show_in_front","visible_camera","visible_shadow","visible_diffuse","visible_glossy","visible_transmission","visible_volume_scatter","is_holdout","is_shadow_catcher"):
            setattr(obj,prop,getattr(first,prop))
        for prop in ("wb_format_version","wb_lod","wb_manifest","wb_source"):obj[prop]=first[prop]
        obj[TAG]=True
        obj["wb_batch_far"]=bool(far)
        obj["wb_chunks"]=len(srcs);obj["wb_static_chunk_keys"]=json.dumps([[int(o["wb_cx"]),int(o["wb_cy"]),int(o["wb_cz"])] for o in srcs],separators=(",",":"))
        first.users_collection[0].objects.link(obj)
        return obj,maxerr
    except Exception:
        if mesh.users==0:bpy.data.meshes.remove(mesh)
        raise
def _batch_copy(scene,shot,groups,tile_size=4,far_only=True,progress=None):
    # This internal materialization step is reached only after saving a NEW
    # .blend via the operator. Test code may exercise it in an isolated process.
    start=time.perf_counter()
    if not groups:raise ValueError("No compatible unanimated chunk groups found. Already batched or unsupported scene.")
    made=[];original=[];err=0
    before=len(scene.objects)
    try:
        for i,srcs in enumerate(groups):
            obj,e=build_batch(srcs,_far(srcs[0],shot));made.append(obj);original.extend(srcs);err=max(err,e)
            if progress:progress(i+1,len(groups))
    except Exception:
        for o in made:
            m=o.data;bpy.data.objects.remove(o,do_unlink=True)
            if not m.users:bpy.data.meshes.remove(m)
        raise
    beforeverts=sum(len(o.data.vertices) for o in original);beforepolys=sum(len(o.data.polygons) for o in original)
    afterverts=sum(len(o.data.vertices) for o in made);afterpolys=sum(len(o.data.polygons) for o in made)
    if (beforeverts,beforepolys)!=(afterverts,afterpolys):
        for o in made:
            m=o.data;bpy.data.objects.remove(o,do_unlink=True)
            if not m.users:bpy.data.meshes.remove(m)
        raise ValueError("Geometry counts differ; original objects kept.")
    for o in original:
        m=o.data;bpy.data.objects.remove(o,do_unlink=True)
        if not m.users:bpy.data.meshes.remove(m)
    result={"before_objects":before,"after_objects":len(scene.objects),"original_chunks":len(original),"batches":len(made),"vertices":beforeverts,"polygons":beforepolys,"max_parent_position_error":float(err),"seconds":time.perf_counter()-start,"tile_size":tile_size,"far_only":far_only}
    scene["wb_static_batch_report"]=json.dumps(result)
    return result

from mathutils import Vector,Quaternion
CULL_TAG="wb_mcblend_smart_hidden"
def _curves(id):
    ad=id.animation_data
    if not ad:return {}
    if ad.drivers or ad.nla_tracks:raise ValueError(f"{id.name}: complex animation is unsupported for safe visibility analysis.")
    if not ad.action:return {}
    a=ad.action
    if hasattr(a,"fcurves"):fcs=a.fcurves
    else:fcs=[f for l in a.layers for st in l.strips for f in st.channelbag(ad.action_slot).fcurves]
    return {(f.data_path,f.array_index):f for f in fcs}
def _is_static_ancestry(obj):
    while obj:
        if obj.animation_data or obj.constraints:return False
        obj=obj.parent
    return True
def _pose_sampler(o):
    if o.constraints or not _is_static_ancestry(o.parent):
        raise ValueError(f"{o.name}: animated parent/constraint unsupported.")
    if tuple(o.scale)!=(1,1,1) or tuple(o.delta_location)!=(0,0,0) or tuple(o.delta_scale)!=(1,1,1) or tuple(o.delta_rotation_euler)!=(0,0,0) or tuple(o.delta_rotation_quaternion)!=(1,0,0,0):
        raise ValueError(f"{o.name}: non-unit scale or delta transform unsupported.")
    fcs=_curves(o)
    allowed=("location","rotation_quaternion")
    if any(not (p in allowed or p.startswith('["')) for p,i in fcs):
        raise ValueError(f"{o.name}: unsupported transform animation.")
    parent = o.parent.matrix_world @ o.matrix_parent_inverse if o.parent else Matrix.Identity(4)
    if not np.allclose(np.array(parent.to_3x3()).T@np.array(parent.to_3x3()),np.eye(3),atol=1e-6):
        raise ValueError(f"{o.name}: scaled parent unsupported.")
    if o.rotation_mode!="QUATERNION" and any(p=="rotation_quaternion" for p,i in fcs):
        raise ValueError("Unexpected rotation animation mode.")
    loc=tuple(o.location)
    rot=tuple(o.rotation_quaternion) if o.rotation_mode=="QUATERNION" else tuple(o.rotation_euler.to_quaternion())
    def evaluate(frame):
        ll=[fcs[("location",i)].evaluate(frame) if ("location",i) in fcs else loc[i] for i in range(3)]
        qq=[fcs[("rotation_quaternion",i)].evaluate(frame) if ("rotation_quaternion",i) in fcs else rot[i] for i in range(4)]
        q=Quaternion(qq);q.normalize()
        mx=parent @ (Matrix.Translation(Vector(ll)) @ q.to_matrix().to_4x4())
        return np.array(mx,dtype=np.float64)
    return evaluate
def _camera_sampler(scene):
    c=scene.camera
    if not c or c.data.type!="PERSP":raise ValueError("Perspective camera required.")
    if any(m.camera for m in scene.timeline_markers):raise ValueError("Camera cuts unsupported; use a single imported take.")
    if scene.render.use_motion_blur or c.data.dof.use_dof:raise ValueError("Motion blur or depth of field needs a broader visibility model; use batching only.")
    fcs=_curves(c.data)
    if any(p!="lens" for p,i in fcs):raise ValueError("Animated lens parameters other than focal length unsupported.")
    pose=_pose_sampler(c); lens0=float(c.data.lens)
    frame=c.data.view_frame(scene=scene)
    slopes=(min(v.x/-v.z for v in frame),max(v.x/-v.z for v in frame),min(v.y/-v.z for v in frame),max(v.y/-v.z for v in frame))
    lens_curve=fcs.get(("lens",0))
    def sample(frame):
        lens=float(lens_curve.evaluate(frame)) if lens_curve else lens0
        if not lens>0:raise ValueError("Nonpositive camera lens.")
        return pose(frame), tuple(x*lens0/lens for x in slopes)
    return sample
def _sun_samplers(scene):
    if not scene.eevee.use_shadows:return []
    samplers=[]
    for o in scene.objects:
        if o.type!="LIGHT" or o.hide_render:continue
        if o.data.type!="SUN":
            raise ValueError("Non-directional light found. Camera hiding may change shadows; use batching only.")
        pose=_pose_sampler(o)
        samplers.append(lambda f,p=pose:-p(f)[:3,2])
    return samplers
def _bounds(objects):
    lo=np.full(3,np.inf);hi=np.full(3,-np.inf)
    for o in objects:
        w=np.array(o.matrix_world,dtype=np.float64)
        b=np.array(o.bound_box,dtype=np.float64)
        b=b@w[:3,:3].T+w[:3,3]
        lo=np.minimum(lo,b.min(axis=0));hi=np.maximum(hi,b.max(axis=0))
    return (lo+hi)*.5,(hi-lo)*.5
def _planes(mx,slopes,near,far,expand):
    xmin,xmax,ymin,ymax=slopes
    px=(xmax-xmin)*expand;py=(ymax-ymin)*expand
    xmin-=px;xmax+=px;ymin-=py;ymax+=py
    right=mx[:3,0];up=mx[:3,1];forward=-mx[:3,2]
    normals=np.array([forward,-forward,right-xmin*forward,xmax*forward-right,up-ymin*forward,ymax*forward-up])
    offsets=np.array([near,-far,0,0,0,0])
    return normals,offsets
def _swept_shadow(support,offsets,normal,ray):
    dots=normal@ray
    rhs=offsets[None,:]-support
    positive=dots>1e-8;negative=dots< -1e-8;parallel=~(positive|negative)
    impossible=np.any(rhs[:,parallel]>0,axis=1) if np.any(parallel) else np.zeros(len(support),dtype=bool)
    low=np.maximum(0,np.max(rhs[:,positive]/dots[positive],axis=1)) if np.any(positive) else np.zeros(len(support))
    high=np.min(rhs[:,negative]/dots[negative],axis=1) if np.any(negative) else np.full(len(support),np.inf)
    return (~impossible)&(low<=high+1e-8)
def analyze_path(scene,groups,padding=16.0,fov_margin=.15,progress=None):
    if scene.eevee.use_raytracing or any(o.type=="LIGHT_PROBE" and not o.hide_render for o in scene.objects):
        raise ValueError("Ray tracing or light probes active: use batching only; offscreen geometry may affect reflections.")
    cam_sample=_camera_sampler(scene);sun=_sun_samplers(scene)
    cur,_=cam_sample(scene.frame_current+scene.frame_subframe)
    if np.max(np.abs(cur-np.array(scene.camera.matrix_world)))>2e-4:
        raise ValueError("Camera animation calculation did not match actual transform; no hiding.")
    bh=[_bounds(g) for g in groups]
    if not bh:raise ValueError("No compatible distant batches found.")
    centers=np.array([a for a,b in bh]);half=np.array([b for a,b in bh])+padding
    direct_any=np.zeros(len(groups),dtype=bool);guard_any=np.zeros(len(groups),dtype=bool)
    counts=[];frames=list(range(scene.frame_start,scene.frame_end+1,scene.frame_step))
    if len(frames)>100000:raise ValueError("Too many frames for bounded analysis.")
    near=float(scene.camera.data.clip_start);far=float(scene.camera.data.clip_end)
    for i,frame in enumerate(frames):
        mx,sl=cam_sample(float(frame))
        norms,offs=_planes(mx,sl,near,far,fov_margin)
        support=(centers-mx[:3,3])@norms.T+half@np.abs(norms).T
        direct=np.all(support>=offs[None,:],axis=1)
        guard=direct.copy()
        for sampler in sun:
            guard|=_swept_shadow(support,offs,norms,sampler(float(frame)))
        direct_any|=direct;guard_any|=guard
        counts.append((int(direct.sum()),int(guard.sum())))
        if progress and i%25==0:progress(i+1,len(frames))
    return direct_any,guard_any,{"frames":len(frames),"batches":len(groups),"never_direct":int((~direct_any).sum()),"never_direct_or_sun_shadow":int((~guard_any).sum()),"mean_visible_per_frame":float(np.mean([x for x,y in counts])),"mean_guarded_per_frame":float(np.mean([y for x,y in counts])),"max_direct_per_frame":max(x for x,y in counts),"max_guarded_per_frame":max(y for x,y in counts),"padding":padding,"fov_margin":fov_margin}

from bpy.props import StringProperty,BoolProperty,FloatProperty
from bpy_extras.io_utils import ExportHelper
_ANALYSIS={}
def _samefile(a,b):
    return bool(a and b and os.path.normcase(os.path.abspath(a))==os.path.normcase(os.path.abspath(b)))
def _copy_scene(scene):
    return bool(scene.get("wb_mcblend_render_copy") and scene.get("wb_static_batch_report") and bpy.data.filepath and scene.get("wb_render_copy_source") and not _samefile(bpy.data.filepath,scene.get("wb_render_copy_source")))
def _far_batches(scene):
    shot=scene.get("wb_mcblend_render_shot")
    return [o for o in shot.all_objects if o.get(TAG) and o.get("wb_batch_far") and _is_static_ancestry(o)
            and (not o.hide_render or o.get(CULL_TAG))] if shot else []
def _analysis_groups(scene,actual_only=False):
    if is_locked(scene):
        if not _copy_scene(scene) or not locked_camera_matches(scene):
            raise ValueError("Use the original editable scene for another camera take.")
        batches=_far_batches(scene)
        if batches:return [[o] for o in batches]
        raise ValueError("No compatible far terrain batches in this render copy.")
    if actual_only:raise ValueError("Create a distant-terrain render copy first.")
    return plan(scene,4,True)
def _restore_hidden(scene):
    count=0
    for o in scene.objects:
        if o.get(CULL_TAG):
            o.hide_render=False;del o[CULL_TAG];count+=1
    for k in ("wb_smart_cull_camera","wb_smart_cull_range","wb_smart_cull_report"):
        if k in scene:del scene[k]
    return count
def _cull_warning(scene):
    return bool(scene.get("wb_smart_cull_camera") and (not scene.camera or scene.get("wb_smart_cull_camera")!=scene.camera.name or list(scene.get("wb_smart_cull_range",[]))!=[scene.frame_start,scene.frame_end,scene.frame_step]))

class MCBLEND_OT_render_batch_copy(bpy.types.Operator,ExportHelper):
    bl_idname="mcblend.make_render_batch_copy"
    bl_label="Create Optimized Render Copy"
    bl_description="Save a separate .blend first, then batch verified distant static chunk meshes; leave original untouched."
    bl_options={"REGISTER"}
    filename_ext=".blend"
    filter_glob:StringProperty(default="*.blend",options={"HIDDEN"})
    all_static:BoolProperty(name="Include near static LOD0 (advanced)",description="Also batch compatible static near chunks; dynamic columns always remain separate. Default off.",default=False)
    @classmethod
    def poll(cls,context):
        return bool(context.scene and _supported(context.scene) and bpy.data.filepath and not bpy.app.is_job_running("RENDER") and not is_locked(context.scene))
    def invoke(self,context,event):
        self.filepath=os.path.splitext(bpy.data.filepath)[0]+"-render-optimized.blend"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}
    def draw(self,context):
        self.layout.prop(self,"all_static")
        self.layout.label(text="Default preserves editable near-detail chunks.")
    def execute(self,context):
        if bpy.app.is_job_running("RENDER"):
            self.report({"ERROR"},"Wait for the render or cancel it yourself before creating a copy.")
            return {"CANCELLED"}
        source=bpy.path.abspath(bpy.data.filepath)
        dest=bpy.path.abspath(self.filepath)
        if not dest.lower().endswith(".blend"):dest+=".blend"
        if not source or _samefile(source,dest) or os.path.exists(dest):
            self.report({"ERROR"},"Choose a NEW .blend filename — no overwriting.")
            return {"CANCELLED"}
        if len(context.scene.view_layers)!=1:
            self.report({"ERROR"},"Multiple View Layers: this conservative helper supports one layer only.")
            return {"CANCELLED"}
        try:
            shot=_selected_shot(context.scene)
            groups=plan(context.scene,4,not self.all_static,shot)
            if not groups:raise ValueError("No compatible static chunks found in the complete captured replay.")
            if bpy.ops.wm.save_as_mainfile(filepath=dest,compress=True,check_existing=False)!={"FINISHED"}:
                raise RuntimeError("Could not save the separate render copy.")
        except Exception as exc:
            self.report({"ERROR"},str(exc));return {"CANCELLED"}
        wm=context.window_manager
        wm.progress_begin(0,100)
        try:
            result=_batch_copy(context.scene,shot,groups,4,not self.all_static,lambda i,n:wm.progress_update(100*i/n))
            context.scene["wb_render_copy_source"]=source
            context.scene["wb_render_copy_path"]=dest
            mark_render_copy(context.scene,shot)
            context.view_layer.update()
            if bpy.ops.wm.save_as_mainfile(filepath=dest,compress=True,check_existing=False)!={"FINISHED"}:
                raise RuntimeError("Save the optimized copy with Ctrl+S.")
        except Exception as exc:
            self.report({"ERROR"},"Original remains untouched. Reopen original or new copy if needed: "+str(exc))
            return {"CANCELLED"}
        finally:
            wm.progress_end()
        self.report({"INFO"},f"Objects {result['before_objects']} → {result['after_objects']}. Render copy saved; source regions and takes locked.")
        return {"FINISHED"}

class MCBLEND_OT_render_batch_analyze(bpy.types.Operator):
    bl_idname="mcblend.analyze_render_batch"
    bl_label="Analyze Distant Terrain"
    bl_description="Estimate 4x4 distant static terrain batches without modifying scene."
    @classmethod
    def poll(cls,context):
        return bool(context.scene and _supported(context.scene) and not is_locked(context.scene) and not bpy.app.is_job_running("RENDER"))
    def execute(self,context):
        try:
            groups=plan(context.scene,4,True); old=sum(len(g) for g in groups)
            self.report({"INFO"},f"{old} chunks can become {len(groups)} batches. Scene objects {len(context.scene.objects)} → {len(context.scene.objects)-old+len(groups)}.")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"},str(exc));return {"CANCELLED"}

class MCBLEND_OT_camera_path_analyze(bpy.types.Operator):
    bl_idname="mcblend.analyze_camera_path"
    bl_label="Analyze Camera Path"
    bl_description="Inspect all rendered animation frames with direct frustum and SUN-shadow guards, without hiding anything."
    @classmethod
    def poll(cls,context):
        return bool(context.scene and _supported(context.scene) and not bpy.app.is_job_running("RENDER"))
    def execute(self,context):
        try:
            groups=_analysis_groups(context.scene)
            direct,guard,report=analyze_path(context.scene,groups)
            _ANALYSIS[context.scene.as_pointer()]=report
            self.report({"INFO"},f"{report['never_direct']} never directly visible; {report['never_direct_or_sun_shadow']} outside camera AND sun-shadow envelope.")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"WARNING"},str(exc));return {"CANCELLED"}

class MCBLEND_OT_smart_hide_far(bpy.types.Operator):
    bl_idname="mcblend.smart_hide_far"
    bl_label="Smart Hide Far Batches (Experimental)"
    bl_description="Hide distant batches outside the whole camera + SUN shadow path. Optional: indirect/reflection/fog may differ."
    bl_options={"REGISTER","UNDO"}
    accept:BoolProperty(name="Accept possible lighting differences",default=False)
    padding:FloatProperty(name="World safety padding",description="Expand each batch by this many Blender units.",default=16,min=16,max=256,soft_max=64)
    fov_margin:FloatProperty(name="Field-of-view margin",description="Expand camera frustum on each side.",default=.15,min=.15,max=1,subtype="FACTOR")
    @classmethod
    def poll(cls,context):
        return bool(context.scene and _copy_scene(context.scene) and locked_camera_matches(context.scene) and _supported(context.scene) and not bpy.app.is_job_running("RENDER"))
    def invoke(self,context,event):
        self.accept=False
        return context.window_manager.invoke_props_dialog(self,width=460)
    def draw(self,context):
        l=self.layout
        l.label(text="Only distant terrain in this render copy.",icon="INFO")
        l.label(text="All rendered frames + directional SUN shadow guard.")
        l.label(text="Indirect light/reflections can still change.",icon="ERROR")
        l.label(text="Check one frame and shadows before final render.")
        l.prop(self,"padding");l.prop(self,"fov_margin");l.prop(self,"accept")
    def execute(self,context):
        if not self.accept or not _copy_scene(context.scene) or not locked_camera_matches(context.scene) or bpy.app.is_job_running("RENDER"):
            self.report({"WARNING"},"Use a separate render copy and explicitly accept lighting tradeoffs.")
            return {"CANCELLED"}
        scene=context.scene
        try:
            groups=_analysis_groups(scene,True)
            direct,guard,report=analyze_path(scene,groups,self.padding,self.fov_margin)
        except Exception as exc:
            self.report({"WARNING"},str(exc));return {"CANCELLED"}
        # Recompute successfully before changing any existing visibility tags.
        _restore_hidden(scene)
        for group,keep in zip(groups,guard):
            if not keep:
                obj=group[0];obj[CULL_TAG]=True;obj.hide_render=True
        scene["wb_smart_cull_camera"]=scene.camera.name
        scene["wb_smart_cull_range"]=[scene.frame_start,scene.frame_end,scene.frame_step]
        scene["wb_smart_cull_report"]=json.dumps(report)
        _ANALYSIS[scene.as_pointer()]=report
        self.report({"INFO"},f"Hidden {report['never_direct_or_sun_shadow']} distant batches for this take. Save only after comparison.")
        return {"FINISHED"}

class MCBLEND_OT_smart_restore_far(bpy.types.Operator):
    bl_idname="mcblend.smart_restore_far"
    bl_label="Restore Smart-Hidden Terrain"
    bl_description="Unhide only terrain hidden by this helper."
    bl_options={"REGISTER","UNDO"}
    @classmethod
    def poll(cls,context):
        return bool(context.scene and _copy_scene(context.scene) and not bpy.app.is_job_running("RENDER"))
    def execute(self,context):
        count=_restore_hidden(context.scene)
        self.report({"INFO"},f"Restored {count} batches.")
        return {"FINISHED"}

class MCBLEND_PT_render_optimization(bpy.types.Panel):
    bl_idname="MCBLEND_PT_render_optimization"
    bl_label="Render Optimization"
    bl_space_type="VIEW_3D"
    bl_region_type="UI"
    bl_category="MCBlend"
    bl_options={"DEFAULT_CLOSED"}
    bl_order=7
    def draw(self,context):
        l=self.layout;s=context.scene
        l.label(text=f"Scene objects: {len(s.objects)}",icon="OUTLINER_OB_MESH")
        l.label(text="Selected replay only | EEVEE unchanged")
        if not _supported(s):
            l.label(text="Requires Blender 5.3+ and EEVEE",icon="INFO")
            return
        raw=s.get("wb_static_batch_report")
        if not raw:
            l.label(text="Default: far static terrain, 4x4 tiles")
            l.label(text="Complete exact source required",icon="INFO")
            l.operator("mcblend.analyze_render_batch",icon="INFO")
            l.operator("mcblend.make_render_batch_copy",icon="FILE_BLEND")
            l.label(text="Creates a separate .blend",icon="INFO")
        else:
            try:
                r=json.loads(raw);box=l.box()
                box.label(text=f"{r['before_objects']} → {r['after_objects']} objects",icon="CHECKMARK")
                box.label(text=f"{r['polygons']:,} polygons kept")
                box.label(text="Distant only" if r.get("far_only",False) else "All static terrain")
                box.label(text="Render copy: source/takes locked",icon="LOCKED")
                box.label(text="Original remains editable")
                if not locked_camera_matches(s):
                    box.label(text="Camera changed—open original!",icon="ERROR")
            except Exception:pass
        from . import greedy_terrain
        greedy_terrain.draw(l,s)
        box=l.box();box.label(text="Camera Path Visibility")
        box.operator("mcblend.analyze_camera_path",icon="VIEW_CAMERA")
        report=_ANALYSIS.get(s.as_pointer())
        if report:
            box.label(text=f"{report['never_direct']} never directly in frame")
            box.label(text=f"{report['never_direct_or_sun_shadow']} outside sun-shadow guard")
        if _copy_scene(s):
            box.operator("mcblend.smart_hide_far",icon="RESTRICT_RENDER_ON")
            box.operator("mcblend.smart_restore_far",icon="RESTRICT_RENDER_OFF")
            box.label(text="Optional; indirect light may change.",icon="ERROR")
            if s.get("wb_smart_cull_camera"):
                box.label(text="Restore before changing camera/lights.")
            if _cull_warning(s):box.label(text="Camera/range changed — restore first!",icon="ERROR")
        else:box.label(text="Hide only on the separate render copy.")

_CLASSES=(MCBLEND_OT_render_batch_copy,MCBLEND_OT_render_batch_analyze,MCBLEND_OT_camera_path_analyze,MCBLEND_OT_smart_hide_far,MCBLEND_OT_smart_restore_far,MCBLEND_PT_render_optimization)
def register():
    for cls in _CLASSES:bpy.utils.register_class(cls)
    from . import greedy_terrain
    greedy_terrain.register()
def unregister():
    from . import greedy_terrain
    greedy_terrain.unregister()
    for cls in reversed(_CLASSES):bpy.utils.unregister_class(cls)
# Registered only by MCBlend's package lifecycle.
