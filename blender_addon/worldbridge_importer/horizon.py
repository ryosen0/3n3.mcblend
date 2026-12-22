"""Optional, explicitly render-only continuation outside recorded terrain.

Ocean auto mode is deliberately strict: complete resident captured square and a
continuous, topmost, flat water surface across an outer side. No recorded blocks
are changed. Manual water background uses a specifically selected source face.
"""
import json
import math
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, PointerProperty

OCEAN="wb_horizon_ocean"
WATER_MAT="wb_horizon_material"
ATM="wb_horizon_atmosphere"
CACHE="wb_horizon_coverage"
WATER_SPRITES=("minecraft:block/water_still","minecraft:block/water_flow","minecraft:block/water_overlay")
SIDES=("WEST","EAST","NORTH","SOUTH")
MAX_RUNS=200000
MAX_EDGE_INTERVALS=100000
MAX_FACES=100000

def cache_coverage(shot,manifest):
    """Cache only verified producer coverage metadata for portable .blend scenes."""
    cov=manifest.get("terrain_coverage")
    if not isinstance(cov,dict) or not isinstance(cov.get("captured_runs"),list):return False
    if len(cov["captured_runs"])>MAX_RUNS:return False
    value={k:cov.get(k) for k in ("center_chunk","radius_chunks","captured_runs","requested_columns","captured_columns","unloaded_columns","budget_omitted_columns","lost_columns")}
    try:
        _validated_runs(value)
    except (ValueError,TypeError):
        return False
    raw=json.dumps(value,separators=(",",":"))
    if len(raw)>8*1024*1024:return False
    shot[CACHE]=raw
    return True

def _validated_runs(cov):
    center=cov.get("center_chunk");radius=cov.get("radius_chunks")
    if not isinstance(center,list) or len(center)!=2 or any(type(v) is not int for v in center) or type(radius) is not int or not 0<=radius<=128:
        raise ValueError("Verified wide-capture coverage is unavailable. Re-export a complete wide shot.")
    cx,cz=center
    runs=cov.get("captured_runs")
    if not isinstance(runs,list) or not runs or len(runs)>MAX_RUNS:raise ValueError("Invalid captured coverage.")
    rows={};count=0
    for row in runs:
        if not isinstance(row,list) or len(row)!=4 or any(type(v) is not int for v in row):raise ValueError("Invalid captured coverage run.")
        z,a,b,tier=row
        if not cz-radius<=z<=cz+radius or not cx-radius<=a<=b<=cx+radius or not 0<=tier<=3:raise ValueError("Captured run outside requested square.")
        rows.setdefault(z,[]).append((a,b));count+=b-a+1
    full=count==(2*radius+1)**2 and len(rows)==2*radius+1
    for z,segments in rows.items():
        end=None
        for a,b in sorted(segments):
            if end is not None and a<=end:raise ValueError("Overlapping captured coverage.")
            if end is not None and a!=end+1:full=False
            end=b
        if segments and (min(a for a,b in segments)!=cx-radius or max(b for a,b in segments)!=cx+radius):full=False
    if type(cov.get("captured_columns")) is int and cov["captured_columns"]!=count:raise ValueError("Captured column count disagrees with runs.")
    if any((cov.get(k) or 0)>0 for k in ("unloaded_columns","budget_omitted_columns","lost_columns")):full=False
    return (min(a for v in rows.values() for a,b in v),max(b for v in rows.values() for a,b in v),min(rows),max(rows)),full,count

def _coverage(shot):
    source=shot.get("wb_region_source_sections");loaded=shot.get("wb_region_loaded_sections")
    if source is not None and loaded is not None and int(loaded)<int(source):
        raise ValueError("Partial streamed preview — load all source sections before creating a horizon.")
    if any(c.get("wb_lod_tier") is not None and c.hide_render for c in shot.children):
        raise ValueError("A captured LOD is hidden for rendering. Restore it before creating an ocean horizon.")
    if source is not None and shot.get("wb_mesh_mode")=="CHUNKS":
        keys=set()
        for obj in shot.all_objects:
            if obj.type!="MESH" or obj.get("wb_manifest")!=shot.get("wb_manifest") or obj.get("wb_block_variant"):continue
            if "wb_cx" in obj and "wb_cy" in obj and "wb_cz" in obj:keys.add((int(obj["wb_cx"]),int(obj["wb_cy"]),int(obj["wb_cz"])))
            elif obj.get("wb_static_chunk_keys"):
                for key in json.loads(obj["wb_static_chunk_keys"]):
                    if len(key)==3:keys.add(tuple(int(x) for x in key))
        if len(keys)<int(source):raise ValueError("Some original chunk sections are not resident. Load all captured regions first.")
    if shot.get("wb_region_streaming") and (source is None or loaded is None):
        raise ValueError("Cannot verify all streamed source sections are loaded.")
    if shot.get(CACHE):
        raw=shot[CACHE]
        if not isinstance(raw,str) or len(raw)>8*1024*1024:raise ValueError("Invalid cached coverage.")
        cov=json.loads(raw)
    else:
        from .region_stream import source_manifest
        try:_,data=source_manifest(shot)
        except (OSError,ValueError,KeyError) as exc:raise ValueError("Verified captured coverage unavailable; re-import this shot with the current add-on.") from exc
        cov=data.get("terrain_coverage",{})
    bounds,full,count=_validated_runs(cov)
    origin=tuple(float(x) for x in shot.get("wb_mc_origin",()))
    scale=float(shot.get("wb_scale",0))
    if len(origin)!=3 or not all(math.isfinite(x) for x in origin) or not math.isfinite(scale) or scale<=0:raise ValueError("Invalid shot coordinate anchor.")
    anchor=shot.get("wb_anchor")
    if not anchor:raise ValueError("Missing shot root.")
    cx0,cx1,cz0,cz1=bounds
    xy=((cx0*16-origin[0])*scale,((cx1+1)*16-origin[0])*scale,
        -((cz1+1)*16-origin[2])*scale,-(cz0*16-origin[2])*scale)
    return xy,full,count,scale

def _atlas_rects(shot):
    from .pack_swap import _get_rects_and_source
    rects,source=_get_rects_and_source(shot)
    w,h=tuple(source.size)
    if w<1 or h<1:raise ValueError("Source atlas dimensions unavailable.")
    out={}
    for name in WATER_SPRITES:
        row=rects.get(name)
        if row and len(row)==4:
            x,y,rw,rh=map(float,row)
            if rw>0 and rh>0:out[name]=np.array([x/w,(h-y-rh)/h,(x+rw)/w,(h-y)/h],dtype=np.float64)
    if not out:raise ValueError("No verified atlas water sprite. Re-import the shot.")
    return out

def _side_axes(side):
    # axis, boundary low/high index, along axis, outward sign
    return {"WEST":(0,0,1,-1),"EAST":(0,1,1,1),"SOUTH":(1,2,0,-1),"NORTH":(1,3,0,1)}[side]
def _side_range(side,bounds):
    return bounds[2:4] if side in ("WEST","EAST") else bounds[:2]

def _water_face(obj,p,coords,rects,scale):
    mesh=obj.data
    attr=mesh.attributes.get("wb_water")
    if not attr or attr.domain!="POINT" or len(p.vertices)!=4:return None
    ids=list(p.vertices)
    if any(attr.data[v].value<.95 for v in ids):return None
    if np.ptp(coords[:,2])>max(scale*1e-5,1e-6):return None
    area=.5*np.sum(coords[:,0]*np.roll(coords[:,1],-1)-coords[:,1]*np.roll(coords[:,0],-1))
    if area<=max(scale*scale*1e-8,1e-12):return None
    if p.material_index>=len(obj.material_slots):return None
    mat=obj.material_slots[p.material_index].material
    if not mat or mat.get("wb_render_type")!="translucent" or not mat.node_tree:return None
    uv=mesh.uv_layers.get("UVMap")
    tint=mesh.color_attributes.get("Tint")
    emission=mesh.attributes.get("wb_emission")
    if not uv or not tint or tint.domain!="POINT" or not emission or emission.domain!="POINT":return None
    corners=np.array([tuple(uv.data[i].uv) for i in p.loop_indices],dtype=np.float64)
    uvmin=corners.min(axis=0);uvmax=corners.max(axis=0);span=uvmax-uvmin
    matches=[]
    for name,rect in rects.items():
        size=rect[2:]-rect[:2]
        eps=np.maximum(size*0.06,2e-6)
        if np.all(uvmin>=rect[:2]-eps) and np.all(uvmax<=rect[2:]+eps) and np.all(span>=size*.88) and np.all(span<=size*1.12):
            matches.append(name)
    if len(matches)!=1 or np.any(span<=1e-7):return None
    # Fit the exact boundary face's orientation, phase and repeat period.
    ref=np.mean(coords[:,:2],axis=0)
    design=np.column_stack((coords[:,:2]-ref,np.ones(4)))
    repeated=(corners-uvmin)/span
    try:affine=np.linalg.lstsq(design,repeated,rcond=None)[0]
    except np.linalg.LinAlgError:return None
    if np.max(np.abs(design@affine-repeated))>1e-5 or abs(np.linalg.det(affine[:2,:]))<1e-10:return None
    return {"mat":mat,"sprite":matches[0],"level":float(np.mean(coords[:,2])),"uvmin":uvmin,"uvmax":uvmax,
            "ref":ref,"affine":affine,"tint":np.array([tuple(tint.data[v].color) for v in ids]),
            "emission":np.array([float(emission.data[v].value) for v in ids])}

def _terrain_meshes(shot):
    manifest=shot.get("wb_manifest")
    for obj in shot.all_objects:
        if obj.type!="MESH" or obj.get("wb_manifest")!=manifest or obj.get(OCEAN) or obj.get("wb_block_variant") or obj.hide_render:continue
        if obj.animation_data or obj.modifiers or obj.constraints:continue
        yield obj

def _boundary_records(shot,bounds,scale,rects):
    tol=max(scale*1e-4,2e-5);records={side:[] for side in SIDES}
    anchor_inv=shot["wb_anchor"].matrix_world.inverted()
    for obj in _terrain_meshes(shot):
        matrix=anchor_inv @ obj.matrix_world
        box=np.array([tuple(matrix @ Vector(v)) for v in obj.bound_box])
        near=[]
        for side in SIDES:
            axis,idx,_,_= _side_axes(side)
            edge=bounds[idx]
            if box[:,axis].min()-tol<=edge<=box[:,axis].max()+tol:near.append(side)
        if not near:continue
        mesh=obj.data
        coords=np.empty(len(mesh.vertices)*3,np.float32);mesh.vertices.foreach_get("co",coords)
        m=np.array(matrix,dtype=np.float64);coords=coords.reshape(-1,3).astype(np.float64)@m[:3,:3].T+m[:3,3]
        for p in mesh.polygons:
            ids=list(p.vertices)
            if len(ids)<3:continue
            co=coords[ids]
            # Count only upward-facing surfaces. Vertical walls do not vote for a water top.
            area=.5*np.sum(co[:,0]*np.roll(co[:,1],-1)-co[:,1]*np.roll(co[:,0],-1))
            if area<=scale*scale*1e-8:continue
            matches=[]
            for side in near:
                axis,idx,along,_=_side_axes(side);edge=bounds[idx]
                low,high=_side_range(side,bounds)
                for i,j in zip(range(len(co)),[(k+1)%len(co) for k in range(len(co))]):
                    if abs(co[i,axis]-edge)>tol or abs(co[j,axis]-edge)>tol:continue
                    a=float(co[i,along]);b=float(co[j,along])
                    if a>b:a,b=b,a;i,j=j,i
                    if a<low-tol or b>high+tol or b-a<tol:continue
                    matches.append((side,max(low,a),min(high,b),i,j))
            if not matches:continue
            water=_water_face(obj,p,co,rects,scale)
            for side,a,b,i,j in matches:
                records[side].append({"a":a,"b":b,"height":max(float(co[i,2]),float(co[j,2])),
                                      "water":water,"indices":(i,j)})
                if len(records[side])>MAX_EDGE_INTERVALS:raise ValueError("Boundary analysis exceeds safety limit.")
    return records

def _dynamic_boundary(shot,bounds,scale):
    """Keep automatic skirts away from a known changing outside chunk."""
    origin=shot["wb_mc_origin"];bad=set()
    for o in shot.all_objects:
        if not o.get("wb_block_variant"):continue
        coord=None
        if "wb_cx" in o and "wb_cz" in o:coord=(int(o["wb_cx"]),int(o["wb_cz"]))
        else:
            import re
            m=re.match(r"WB (?:dynamic|state original) (-?\d+)_(-?\d+)_(-?\d+)(?:\.\d+)?$",o.name)
            if m:coord=(int(m.group(1)),int(m.group(3)))
        if coord is None:continue
        x=(coord[0]*16-origin[0])*scale;y=-(coord[1]*16-origin[2])*scale
        for side,v in (("WEST",x),("EAST",x+16*scale),("SOUTH",y-16*scale),("NORTH",y)):
            if abs(v-bounds[_side_axes(side)[1]])<scale*1e-4:bad.add(side)
    return bad

def _verified_side(records,side,bounds,scale):
    """Topmost edge intervals must be water at one flat level; no gaps or hills."""
    low,high=_side_range(side,bounds);tol=max(scale*1e-4,2e-5)
    points=sorted([low,high,*[q for r in records for q in (r["a"],r["b"])]])
    snapped=[]
    for q in points:
        if not snapped or q-snapped[-1]>tol:snapped.append(q)
    if not snapped or abs(snapped[0]-low)>tol or abs(snapped[-1]-high)>tol:return None
    # Sweep active overlap intervals, avoids a quadratic walk on very wide coastlines.
    starts=sorted(records,key=lambda r:r["a"]);idx=0;active=[];segments=[];level=None
    for a,b in zip(snapped,snapped[1:]):
        if b-a<=tol:continue
        mid=(a+b)*.5
        while idx<len(starts) and starts[idx]["a"]<=mid+tol:
            active.append(starts[idx]);idx+=1
        active=[r for r in active if r["b"]>=mid-tol]
        relevant=[r for r in active if r["a"]<=mid+tol and r["b"]>=mid-tol]
        if not relevant:return None
        height=max(r["height"] for r in relevant)
        top=[r for r in relevant if abs(r["height"]-height)<=tol]
        if not top or any(r["water"] is None or r["water"]["sprite"]!="minecraft:block/water_still" for r in top):return None
        rec=top[0];water=rec["water"]
        if level is None:level=water["level"]
        if abs(level-water["level"])>tol:return None
        def interp(q,values):
            i,j=rec["indices"];f=(q-rec["a"])/max(rec["b"]-rec["a"],tol)
            f=min(1.,max(0.,f));return np.asarray(values[i])*(1-f)+np.asarray(values[j])*f
        segments.append({"a":a,"b":b,"face":water,"tint_a":interp(a,water["tint"]),"tint_b":interp(b,water["tint"]),
                         "em_a":float(interp(a,water["emission"])),"em_b":float(interp(b,water["emission"]))})
    if not segments:return None
    return segments

def analyze_ocean(shot):
    bounds,full,_,scale=_coverage(shot)
    if not full:raise ValueError("Captured columns are incomplete. Load/re-export missing terrain; automatic ocean won't fill holes.")
    rects=_atlas_rects(shot)
    records=_boundary_records(shot,bounds,scale,rects);blocked=_dynamic_boundary(shot,bounds,scale)
    result={}
    for side in SIDES:
        if side in blocked:continue
        segments=_verified_side(records[side],side,bounds,scale)
        if segments:result[side]=segments
    return bounds,scale,result

def _copy_material(face):
    source=face["mat"];mat=source.copy();mat.name=source.name+" | Ocean Horizon";mat[WATER_MAT]=True
    tree=mat.node_tree
    candidates=[n for n in tree.nodes if n.type=="UVMAP" and n.uv_map=="UVMap" and n.outputs["UV"].links]
    if len(candidates)!=1:
        bpy.data.materials.remove(mat)
        raise ValueError("Cannot safely identify one editable atlas UV source in the selected material.")
    uv=candidates[0];consumers=[l.to_socket for l in list(uv.outputs["UV"].links)]
    uv.uv_map="HorizonRepeatUV"
    sep=tree.nodes.new("ShaderNodeSeparateXYZ");sep.label="Horizon tile axes";tree.links.new(uv.outputs["UV"],sep.inputs[0])
    combine=tree.nodes.new("ShaderNodeCombineXYZ");combine.label="Repeat inside captured water sprite"
    for j in range(2):
        f=tree.nodes.new("ShaderNodeMath");f.operation="FRACT";tree.links.new(sep.outputs[j],f.inputs[0])
        mul=tree.nodes.new("ShaderNodeMath");mul.operation="MULTIPLY";mul.inputs[1].default_value=float(face["uvmax"][j]-face["uvmin"][j]);tree.links.new(f.outputs[0],mul.inputs[0])
        add=tree.nodes.new("ShaderNodeMath");add.operation="ADD";add.inputs[1].default_value=float(face["uvmin"][j]);tree.links.new(mul.outputs[0],add.inputs[0]);tree.links.new(add.outputs[0],combine.inputs[j])
    for socket in consumers:tree.links.new(combine.outputs[0],socket)
    # A copied water-look driver must reference the copied material's controls.
    if tree.animation_data:
        for curve in tree.animation_data.drivers:
            for var in curve.driver.variables:
                for target in var.targets:
                    if target.id==source:target.id=mat
    return mat

def _material_key(face):
    return face["mat"].as_pointer(),tuple(np.round(face["uvmin"],7)),tuple(np.round(face["uvmax"],7))

def _quad_data(side,bounds,extent,segment):
    axis,idx,along,sign=_side_axes(side);edge=bounds[idx]
    a,b=segment["a"],segment["b"]
    face=segment["face"];level=face["level"]
    pts=[]
    for cross,long in ((edge,a),(edge,b),(edge+sign*extent,b),(edge+sign*extent,a)):
        p=[0.,0.,level];p[axis]=cross;p[along]=long;pts.append(p)
    tint=[segment["tint_a"],segment["tint_b"],segment["tint_b"],segment["tint_a"]]
    em=[segment["em_a"],segment["em_b"],segment["em_b"],segment["em_a"]]
    return _orient(pts,tint,em,face)

def _orient(pts,tint,em,face):
    pts=np.array(pts,dtype=np.float64);tint=np.array(tint);em=np.array(em)
    signed=np.sum(pts[:,0]*np.roll(pts[:,1],-1)-pts[:,1]*np.roll(pts[:,0],-1))
    if signed<0:
        pts=pts[::-1];tint=tint[::-1];em=em[::-1]
    repeat=np.column_stack((pts[:,:2]-face["ref"],np.ones(4)))@face["affine"]
    # Ordinary atlas UV remains well-formed for resource-pack inspection; repeat map
    # takes care of arbitrarily long extension without giant tiled geometry.
    atlas_uv=np.array([[face["uvmin"][0],face["uvmin"][1]],[face["uvmax"][0],face["uvmin"][1]],
                       [face["uvmax"][0],face["uvmax"][1]],[face["uvmin"][0],face["uvmax"][1]]])
    return pts,tint,em,repeat,atlas_uv

def _ocean_collections(shot):
    return [c for c in shot.children if c.get(OCEAN)]

def remove_ocean(shot):
    mats=set()
    for col in _ocean_collections(shot):
        for obj in list(col.objects):
            if not obj.get(OCEAN):continue
            mesh=obj.data if obj.type=="MESH" else None
            if mesh:
                mats.update(slot.material for slot in obj.material_slots if slot.material and slot.material.get(WATER_MAT))
                mats.update(m for m in mesh.materials if m and m.get(WATER_MAT))
            bpy.data.objects.remove(obj,do_unlink=True)
            if mesh and not mesh.users:bpy.data.meshes.remove(mesh)
        if not col.objects and not col.children:bpy.data.collections.remove(col)
    for mat in mats:
        if mat.users==0:bpy.data.materials.remove(mat)

def build_ocean(shot,bounds,scale,sides,extent_blocks,manual=False):
    extent=float(extent_blocks)*scale
    if not sides or not math.isfinite(extent) or not 1<=extent_blocks<=4096:raise ValueError("No verified ocean side or invalid extent.")
    batches={}
    def append(face,quad):
        k=_material_key(face);record=batches.setdefault(k,{"face":face,"quads":[]});record["quads"].append(quad)
    for side,segments in sides.items():
        for seg in segments:append(seg["face"],_quad_data(side,bounds,extent,seg))
    # Fill outer corner squares only when both adjacent sides are confirmed at same level.
    for a,b,x,y,sx,sy in (("WEST","SOUTH",bounds[0],bounds[2],-1,-1),("WEST","NORTH",bounds[0],bounds[3],-1,1),
                         ("EAST","SOUTH",bounds[1],bounds[2],1,-1),("EAST","NORTH",bounds[1],bounds[3],1,1)):
        if a not in sides or b not in sides:continue
        sa=sides[a][0] if sy<0 else sides[a][-1];sb=sides[b][0] if sx<0 else sides[b][-1]
        fa,fb=sa["face"],sb["face"]
        if abs(fa["level"]-fb["level"])>max(scale*1e-5,1e-6) or _material_key(fa)!=_material_key(fb):continue
        z=fa["level"];ca=sa["tint_a"] if sy<0 else sa["tint_b"];cb=sb["tint_a"] if sx<0 else sb["tint_b"]
        tint=(ca+cb)*.5;em=(sa["em_a"]+sb["em_a"])*.5
        append(fa,_orient([(x,y,z),(x+extent*sx,y,z),(x+extent*sx,y+extent*sy,z),(x,y+extent*sy,z)],[tint,ca,tint,cb],[em]*4,fa))
    faces=sum(len(r["quads"]) for r in batches.values())
    if not faces or faces>MAX_FACES:raise ValueError("Ocean continuation exceeds mesh limit.")
    # Build new tagged collection first. Original terrain stays untouched even on failure.
    col=bpy.data.collections.new("MCBlend | Ocean Horizon (visual background)")
    col[OCEAN]=True;shot.children.link(col)
    made=[];meshmade=[];matmade=[]
    try:
        for rec in batches.values():
            quads=rec["quads"];mat=_copy_material(rec["face"]);matmade.append(mat)
            pts=np.concatenate([q[0] for q in quads]).astype(np.float32)
            mesh=bpy.data.meshes.new("MCBlend | Ocean Horizon Mesh");meshmade.append(mesh)
            mesh.from_pydata(pts.tolist(),[],[tuple(range(i,i+4)) for i in range(0,len(pts),4)]);mesh.update()
            mesh.materials.append(mat)
            uv=mesh.uv_layers.new(name="UVMap");uv.data.foreach_set("uv",np.concatenate([q[4] for q in quads]).astype(np.float32).ravel())
            repeat=mesh.uv_layers.new(name="HorizonRepeatUV");repeat.data.foreach_set("uv",np.concatenate([q[3] for q in quads]).astype(np.float32).ravel())
            tint=mesh.color_attributes.new(name="Tint",type="FLOAT_COLOR",domain="POINT");tint.data.foreach_set("color",np.concatenate([q[1] for q in quads]).astype(np.float32).ravel())
            em=mesh.attributes.new(name="wb_emission",type="FLOAT",domain="POINT");em.data.foreach_set("value",np.concatenate([q[2] for q in quads]).astype(np.float32).ravel())
            wa=mesh.attributes.new(name="wb_water",type="FLOAT",domain="POINT");wa.data.foreach_set("value",np.ones(len(pts),np.float32))
            mesh["wb_has_water"]=True
            obj=bpy.data.objects.new("MCBlend | Ocean Horizon (visual)",mesh);made.append(obj)
            col.objects.link(obj);obj.parent=shot["wb_anchor"]
            obj[OCEAN]=True;obj["wb_manifest"]=shot["wb_manifest"];obj["wb_horizon_visual_only"]=True
        # Replace only older generated collections after successful creation.
        olds=[c for c in _ocean_collections(shot) if c!=col]
        col[OCEAN]=False
        remove_ocean(shot)
        col[OCEAN]=True
        col["wb_horizon_sides"]=",".join(sides);col["wb_horizon_extent_blocks"]=float(extent_blocks);col["wb_horizon_manual"]=bool(manual)
    except Exception:
        for o in made:
            if o.name in bpy.data.objects:bpy.data.objects.remove(o,do_unlink=True)
        for mesh in meshmade:
            if not mesh.users:bpy.data.meshes.remove(mesh)
        for mat in matmade:
            if not mat.users:bpy.data.materials.remove(mat)
        if col.name in bpy.data.collections:bpy.data.collections.remove(col)
        raise
    return faces

def selected_water_background(context,shot,side):
    bounds,_,_,scale=_coverage(shot)
    obj=context.active_object
    if context.mode!="OBJECT" or not obj or obj.type!="MESH" or obj.get("wb_manifest")!=shot.get("wb_manifest") or obj.get(OCEAN) or obj.get("wb_block_variant"):
        raise ValueError("Select exactly one flat water face in an imported terrain mesh, return to Object Mode, then apply.")
    selected=[p for p in obj.data.polygons if p.select]
    if len(selected)!=1:raise ValueError("Select exactly ONE water face in Edit Mode, then return to Object Mode.")
    p=selected[0];matrix=shot["wb_anchor"].matrix_world.inverted() @ obj.matrix_world
    co=np.array([tuple(matrix @ obj.data.vertices[v].co) for v in p.vertices])
    face=_water_face(obj,p,co,_atlas_rects(shot),scale)
    if face is None:raise ValueError("Selected face is not a verified flat full-tile water surface.")
    tint=face["tint"].mean(axis=0);em=float(face["emission"].mean())
    result={}
    for s in SIDES if side=="ALL" else (side,):
        a,b=_side_range(s,bounds);result[s]=[{"a":a,"b":b,"face":face,"tint_a":tint,"tint_b":tint,"em_a":em,"em_b":em}]
    return bounds,scale,result


def _tree(scene):
    if bpy.app.version>=(5,0,0):return scene.compositing_node_group
    return scene.node_tree if scene.use_nodes else None

def _atmos_node(scene):
    t=_tree(scene)
    return next((n for n in t.nodes if n.get(ATM)),None) if t else None

def _new_comp(scene):
    modern=bpy.app.version>=(5,0,0)
    if modern:
        t=bpy.data.node_groups.new("MCBlend | Horizon compositor","CompositorNodeTree")
        t.interface.new_socket(name="Image",in_out="OUTPUT",socket_type="NodeSocketColor")
        scene.compositing_node_group=t
        out=t.nodes.new("NodeGroupOutput")
        rl=t.nodes.new("CompositorNodeRLayers")
        t.links.new(rl.outputs["Image"],out.inputs["Image"])
    else:
        scene.use_nodes=True;t=scene.node_tree
        rl=next((n for n in t.nodes if n.type=="R_LAYERS"),None)
        out=next((n for n in t.nodes if n.type=="COMPOSITE"),None)
        if rl is None:rl=t.nodes.new("CompositorNodeRLayers")
        if out is None:out=t.nodes.new("CompositorNodeComposite")
        if not out.inputs["Image"].is_linked:t.links.new(rl.outputs["Image"],out.inputs["Image"])
    t["wb_horizon_created_compositor"]=True
    return t

def _atmos_group():
    modern=bpy.app.version>=(5,0,0)
    g=bpy.data.node_groups.new("MCBlend | Atmospheric Edge","CompositorNodeTree")
    def sock(name,in_out="INPUT",typ="NodeSocketFloat",default=None,lo=None,hi=None):
        s=g.interface.new_socket(name=name,in_out=in_out,socket_type=typ)
        if default is not None:s.default_value=default
        if lo is not None:s.min_value=lo
        if hi is not None:s.max_value=hi
        return s
    sock("Image","OUTPUT","NodeSocketColor")
    sock("Image","INPUT","NodeSocketColor")
    sock("Depth","INPUT","NodeSocketFloat")
    sock("Start",default=64.,lo=0.,hi=1e6)
    sock("End",default=256.,lo=.001,hi=1e6)
    sock("Strength",default=.92,lo=0.,hi=1.)
    sock("Color","INPUT","NodeSocketColor",(.52,.63,.75,1.))
    i=g.nodes.new("NodeGroupInput");i.location=(-600,0)
    o=g.nodes.new("NodeGroupOutput");o.location=(600,0)
    ramp=g.nodes.new("ShaderNodeMapRange" if modern else "CompositorNodeMapRange");ramp.label="Atmospheric distance";ramp.location=(-350,-160)
    if hasattr(ramp,"clamp"):ramp.clamp=True
    elif hasattr(ramp,"use_clamp"):ramp.use_clamp=True
    if hasattr(ramp,"interpolation_type"):
        try:ramp.interpolation_type="SMOOTHSTEP"
        except (TypeError,ValueError):pass
    ramp.inputs["To Min"].default_value=0.
    for a,b in (("Depth","Value"),("Start","From Min"),("End","From Max"),("Strength","To Max")):g.links.new(i.outputs[a],ramp.inputs[b])
    mix=g.nodes.new("ShaderNodeMixRGB" if modern else "CompositorNodeMixRGB");mix.blend_type="MIX";mix.label="Distant atmospheric color";mix.location=(-50,20)
    g.links.new(ramp.outputs[0],mix.inputs[0]);g.links.new(i.outputs["Image"],mix.inputs[1]);g.links.new(i.outputs["Color"],mix.inputs[2])
    # Preserve the input alpha exactly for users with transparent film.
    sep=g.nodes.new("CompositorNodeSeparateColor");sep.mode="RGB";sep.location=(-300,220)
    g.links.new(i.outputs["Image"],sep.inputs[0])
    alpha=sep.outputs.get("Alpha")
    if alpha is None:raise ValueError("Compositor cannot preserve image alpha.")
    setalpha=g.nodes.new("CompositorNodeSetAlpha");setalpha.location=(250,20)
    if hasattr(setalpha,"mode"):
        try:setalpha.mode="REPLACE_ALPHA"
        except (TypeError,ValueError):pass
    if setalpha.inputs.get("Mode"):
        try:setalpha.inputs["Mode"].default_value="Replace Alpha"
        except (TypeError,ValueError):pass
    g.links.new(mix.outputs[0],setalpha.inputs["Image"]);g.links.new(alpha,setalpha.inputs["Alpha"])
    g.links.new(setalpha.outputs[0],o.inputs["Image"])
    return g

def _sync_atmos(state,context):
    scene=state.id_data;n=_atmos_node(scene)
    if not n:return
    n.inputs["Start"].default_value=float(state.atmos_start)
    n.inputs["End"].default_value=max(float(state.atmos_end),float(state.atmos_start)+.001)
    n.inputs["Strength"].default_value=float(state.atmos_strength) if state.atmos_enabled else 0.
    n.inputs["Color"].default_value=state.atmos_color

def apply_atmos(scene):
    state=scene.mcblend_horizon
    if _atmos_node(scene):
        state.atmos_enabled=True;_sync_atmos(state,None);return
    tree=_tree(scene)
    if tree and len(tree.nodes):
        candidates=[n for n in tree.nodes if n.type=="R_LAYERS" and n.scene in (None,scene) and n.outputs["Image"].is_linked]
        if len(candidates)!=1:raise ValueError("Atmosphere needs one connected Render Layers image in this scene. Existing compositor was not changed.")
        if bpy.app.version>=(5,0,0) and tree.users>1:
            tree=tree.copy();scene.compositing_node_group=tree
    else:tree=_new_comp(scene)
    rl=next(n for n in tree.nodes if n.type=="R_LAYERS" and n.scene in (None,scene) and n.outputs["Image"].is_linked)
    layer=scene.view_layers.get(rl.layer)
    if layer is None:raise ValueError("Render Layers view layer not found.")
    old_depth=bool(layer.use_pass_z);old_links=[l.to_socket for l in list(rl.outputs["Image"].links)]
    group=None;node=None
    try:
        layer.use_pass_z=True
        if "Depth" not in rl.outputs:raise ValueError("Depth pass unavailable.")
        group=_atmos_group()
        node=tree.nodes.new("CompositorNodeGroup");node.node_tree=group
        node.name="MCBlend | Atmospheric Edge";node.label="MCBlend Atmospheric Edge (visual only)";node.width=260
        node.location=(rl.location.x+220,rl.location.y-220)
        node[ATM]=True;node["wb_horizon_previous_depth"]=old_depth;node["wb_horizon_view_layer"]=layer.name
        tree.links.new(rl.outputs["Image"],node.inputs["Image"]);tree.links.new(rl.outputs["Depth"],node.inputs["Depth"])
        for dst in old_links:tree.links.new(node.outputs["Image"],dst)
        state.atmos_enabled=True;_sync_atmos(state,None)
    except Exception:
        if node:
            for dst in old_links:tree.links.new(rl.outputs["Image"],dst)
            tree.nodes.remove(node)
        if group and group.users==0:bpy.data.node_groups.remove(group)
        layer.use_pass_z=old_depth
        raise

def remove_atmos(scene):
    tree=_tree(scene);node=_atmos_node(scene)
    if not node:return
    group=node.node_tree;old_depth=bool(node.get("wb_horizon_previous_depth",True))
    layer=scene.view_layers.get(node.get("wb_horizon_view_layer",""))
    source=node.inputs["Image"].links[0].from_socket if node.inputs["Image"].is_linked else None
    depth=node.inputs["Depth"].links[0].from_socket if node.inputs["Depth"].is_linked else None
    if source:
        for link in list(node.outputs["Image"].links):tree.links.new(source,link.to_socket)
    tree.nodes.remove(node)
    if group and group.users==0:bpy.data.node_groups.remove(group)
    if layer and not old_depth and depth and not depth.is_linked:layer.use_pass_z=False
    if tree.get("wb_horizon_created_compositor") and len(tree.nodes)==2 and len(tree.links)==1:
        if bpy.app.version>=(5,0,0):
            scene.compositing_node_group=None
            if tree.users==0:bpy.data.node_groups.remove(tree)
        else:scene.use_nodes=False

class MCBLEND_HorizonSettings(bpy.types.PropertyGroup):
    extent_blocks:FloatProperty(name="Ocean extent (blocks)",default=256,min=1,max=4096,soft_max=1024)
    manual_side:EnumProperty(name="Background side",items=[("ALL","All sides","Explicit visual background only")]+[(x,x.title(),"") for x in SIDES],default="ALL")
    status:bpy.props.StringProperty(default="")
    atmos_enabled:BoolProperty(name="Enabled",default=True,update=_sync_atmos)
    atmos_start:FloatProperty(name="Fade start (Blender units)",default=64,min=0,max=1e6,soft_max=2048,update=_sync_atmos)
    atmos_end:FloatProperty(name="Fade end (Blender units)",default=256,min=.001,max=1e6,soft_max=4096,update=_sync_atmos)
    atmos_strength:FloatProperty(name="Atmosphere strength",default=.92,min=0,max=1,update=_sync_atmos)
    atmos_color:FloatVectorProperty(name="Horizon color",size=4,subtype="COLOR",min=0,max=1,default=(.52,.63,.75,1),update=_sync_atmos)

def _shot(context):
    from .sidebar import selected_shot
    return selected_shot(context)

class MCBLEND_OT_analyze_ocean(bpy.types.Operator):
    bl_idname="mcblend.analyze_ocean_horizon";bl_label="Analyze Ocean Boundary"
    def execute(self,context):
        try:
            _,_,sides=analyze_ocean(_shot(context))
            status=("Verified flat ocean sides: "+", ".join(sides)) if sides else "No complete level water side verified."
            context.scene.mcblend_horizon.status=status;self.report({"INFO"},status)
            return {"FINISHED"}
        except Exception as exc:
            self.report({"WARNING"},str(exc));return {"CANCELLED"}

class MCBLEND_OT_apply_ocean(bpy.types.Operator):
    bl_idname="mcblend.apply_ocean_horizon";bl_label="Create Ocean Continuation";bl_options={"REGISTER","UNDO"}
    manual:BoolProperty(default=False)
    accept:BoolProperty(name="Use selected water as invented visual background",default=False)
    def invoke(self,context,event):
        if not self.manual:return self.execute(context)
        self.accept=False;return context.window_manager.invoke_props_dialog(self,width=440)
    def draw(self,context):
        self.layout.label(text="Outside capture only. Not recovered Minecraft terrain.",icon="ERROR")
        self.layout.prop(self,"accept")
    def execute(self,context):
        try:
            shot=_shot(context);state=context.scene.mcblend_horizon
            if self.manual:
                if not self.accept:raise ValueError("Explicit visual-background confirmation is required.")
                bounds,scale,sides=selected_water_background(context,shot,state.manual_side)
            else:bounds,scale,sides=analyze_ocean(shot)
            if not sides:raise ValueError("No complete flat ocean side verified; use Atmospheric Edge or explicit selected-water background.")
            faces=build_ocean(shot,bounds,scale,sides,state.extent_blocks,self.manual)
            state.status=f"Visual ocean horizon: {len(sides)} sides, {faces:,} quads"
            self.report({"INFO"},state.status);return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"},str(exc));return {"CANCELLED"}

class MCBLEND_OT_remove_ocean(bpy.types.Operator):
    bl_idname="mcblend.remove_ocean_horizon";bl_label="Remove Ocean Continuation";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        try:remove_ocean(_shot(context));context.scene.mcblend_horizon.status=""
        except Exception as exc:self.report({"ERROR"},str(exc));return {"CANCELLED"}
        return {"FINISHED"}

class MCBLEND_OT_apply_atmosphere(bpy.types.Operator):
    bl_idname="mcblend.apply_horizon_atmosphere";bl_label="Apply Atmospheric Edge";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        try:apply_atmos(context.scene)
        except Exception as exc:self.report({"ERROR"},str(exc));return {"CANCELLED"}
        return {"FINISHED"}

class MCBLEND_OT_remove_atmosphere(bpy.types.Operator):
    bl_idname="mcblend.remove_horizon_atmosphere";bl_label="Remove Atmospheric Edge";bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        remove_atmos(context.scene);return {"FINISHED"}

class MCBLEND_PT_horizon(bpy.types.Panel):
    bl_label="Render Horizon";bl_idname="MCBLEND_PT_horizon";bl_space_type="VIEW_3D";bl_region_type="UI";bl_category="MCBlend";bl_options={"DEFAULT_CLOSED"};bl_order=7
    def draw(self,context):
        l=self.layout;state=context.scene.mcblend_horizon
        l.label(text="Visual rendering beyond captured terrain",icon="INFO")
        box=l.box();box.label(text="Ocean Continuation")
        try:
            shot=_shot(context)
            box.prop(state,"extent_blocks");box.operator("mcblend.analyze_ocean_horizon",icon="INFO")
            op=box.operator("mcblend.apply_ocean_horizon",icon="ADD");op.manual=False
            for col in _ocean_collections(shot):
                box.label(text=col.get("wb_horizon_sides",""))
                box.prop(col,"hide_render",text="Render ocean",invert_checkbox=True)
                box.prop(col,"hide_viewport",text="Show ocean",invert_checkbox=True)
                box.operator("mcblend.remove_ocean_horizon",icon="X")
            if state.status:box.label(text=state.status)
            sub=box.box();sub.label(text="Manual visual background")
            sub.label(text="Select one flat water face, then Object Mode.")
            sub.prop(state,"manual_side")
            op=sub.operator("mcblend.apply_ocean_horizon",text="Use Selected Water Face…");op.manual=True
        except ValueError:box.label(text="Select an imported shot")
        box=l.box();box.label(text="Atmospheric Edge (land or ocean)")
        if _atmos_node(context.scene):
            box.prop(state,"atmos_enabled");box.prop(state,"atmos_start");box.prop(state,"atmos_end");box.prop(state,"atmos_strength");box.prop(state,"atmos_color")
            box.operator("mcblend.remove_horizon_atmosphere",icon="X")
        else:box.operator("mcblend.apply_horizon_atmosphere",icon="ADD")
        box.label(text="Distance color masks the edge, not new terrain.")

_CLASSES=(MCBLEND_HorizonSettings,MCBLEND_OT_analyze_ocean,MCBLEND_OT_apply_ocean,MCBLEND_OT_remove_ocean,MCBLEND_OT_apply_atmosphere,MCBLEND_OT_remove_atmosphere,MCBLEND_PT_horizon)
def register():
    for cls in _CLASSES:bpy.utils.register_class(cls)
    bpy.types.Scene.mcblend_horizon=PointerProperty(type=MCBLEND_HorizonSettings)
def unregister():
    if hasattr(bpy.types.Scene,"mcblend_horizon"):del bpy.types.Scene.mcblend_horizon
    for cls in reversed(_CLASSES):bpy.utils.unregister_class(cls)
