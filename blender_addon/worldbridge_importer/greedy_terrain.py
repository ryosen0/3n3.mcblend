"""Recorded-orientation exact tiled meshing for flat, static Minecraft terrain.
Only a separate render copy; preserve actors and dynamic columns.
"""
import bpy,json,os,math
from pathlib import Path
from bpy.props import BoolProperty,StringProperty
from bpy_extras.io_utils import ExportHelper
from . import render_optimization as ro
from .render_copy_state import mark_render_copy,locked_camera_matches
import numpy as np
from collections import defaultdict
def arr(c,p,n,d):
    a=np.empty(len(c)*n,dtype=d);c.foreach_get(p,a);return a.reshape(-1,n) if n>1 else a
def plan_mesh(o, rects, scale=1.0, material_index=0):
    m=o.data
    if not m.polygons or len(m.loops)!=4*len(m.polygons):return [],None
    inds=arr(m.loops,"vertex_index",1,np.int32).reshape(-1,4)
    v=arr(m.vertices,"co",3,np.float32);p=v[inds]
    uv=arr(m.uv_layers["UVMap"].data,"uv",2,np.float32).reshape(-1,4,2)
    tint=arr(m.color_attributes["Tint"].data,"color",4,np.float32)[inds]
    normals=arr(m.corner_normals,"vector",3,np.float32).reshape(-1,4,3)
    emission=arr(m.attributes["wb_emission"].data,"value",1,np.float32)[inds]
    water=arr(m.attributes["wb_water"].data,"value",1,np.float32)[inds] if "wb_water" in m.attributes else np.zeros_like(emission)
    mi=arr(m.polygons,"material_index",1,np.int32)
    lo=p.min(axis=1);hi=p.max(axis=1);size=(hi-lo)/scale
    normsize=np.rint(size)
    mask=(np.abs(size-normsize).max(axis=1)<1e-6)&(normsize.sum(axis=1)==2)&(normsize.max(axis=1)==1)
    mask&=(mi==material_index)&(tint==tint[:,0:1]).all(axis=(1,2))&(normals==normals[:,0:1]).all(axis=(1,2))&(emission==0).all(axis=1)&(water==0).all(axis=1)
    mask&=(np.abs(normals[:,0]).max(axis=1)>0.99999)
    ulo=uv.min(axis=1);uhi=uv.max(axis=1)
    grid=defaultdict(dict); duplicates=defaultdict(set)
    for i in np.flatnonzero(mask):
        axis=int(np.argmin(size[i])); a,b=[j for j in range(3) if j!=axis]
        if axis!=2 or tuple(normals[i,0]) not in ((0.,0.,1.),(0.,0.,-1.)):continue
        e1=p[i,1,:2]-p[i,0,:2];e2=p[i,2,:2]-p[i,1,:2]
        if (e1[0]*e2[1]-e1[1]*e2[0])*normals[i,0,2]<=0:continue
        pos=lo[i]/scale
        # exact alignment only in the two in-plane directions, relative to each batch origin.
        ab=np.rint(pos[[a,b]]).astype(int)
        if np.max(np.abs(pos[[a,b]]-ab))>1e-6:continue
        box=tuple(np.rint(np.r_[ulo[i],uhi[i]]*rects[0]).astype(int))
        if box not in rects[1] or np.max(np.abs(np.r_[ulo[i],uhi[i]]*rects[0]-box))>1e-4:continue
        span=uhi[i]-ulo[i]
        if np.min(span)<=0:continue
        corners=np.rint((p[i][:,[a,b]]-lo[i,[a,b]])/scale).astype(int)
        ut=(uv[i]-ulo[i])/span;uc=np.rint(ut).astype(int)
        if np.max(np.abs(ut-uc))>1e-6:continue
        ids=corners[:,0]+2*corners[:,1]
        if sorted(ids.tolist())!=[0,1,2,3] or not (np.abs(corners-np.roll(corners,1,axis=0)).sum(axis=1)==1).all():continue
        orientation=np.empty((4,2),dtype=np.int8);orientation[ids]=uc
        if sorted(map(tuple,orientation.tolist()))!=[(0,0),(0,1),(1,0),(1,1)] or not np.array_equal(orientation[3],orientation[1]+orientation[2]-orientation[0]):continue
        if (rects[1][box].endswith('/bedrock') and normals[i,0,2]!=-1) or (rects[1][box].endswith('/grass_block_top') and normals[i,0,2]!=1):continue
        key=(axis,float(pos[axis]),tuple(normals[i,0]),tuple(tint[i,0]),box,material_index)
        cell=tuple(ab)
        if cell in grid[key]:duplicates[key].add(cell)
        grid[key][cell]=int(i)
    groups=[]
    for key,cells in grid.items():
        for cell in duplicates[key]:cells.pop(cell,None)
        for x,y in sorted(cells):
            if (x,y) not in cells:continue
            w=1
            while (x+w,y) in cells:w+=1
            h=1
            while all((x+xx,y+h) in cells for xx in range(w)):h+=1
            taken=[cells.pop((x+xx,y+yy)) for xx in range(w) for yy in range(h)]
            if len(taken)>1:groups.append((key,x,y,w,h,taken))
    return groups,dict(p=p,uv=uv,tint=tint,normal=normals,em=emission,water=water,mi=mi)


TAG="wb_greedy_tiled_mesh"
GRID="WB Tile Grid"
LOOKUP="WB Orientation Lookup"
MIN_UV="WB Sprite Minimum"
SPAN_UV="WB Sprite Span"
MAX_LOOKUP=2048
SPRITES={"minecraft:block/grass_block_top","minecraft:block/bedrock"}

def _rects(shot):
    from .pack_swap import _content_rects
    source=shot.get("wb_atlas_source")
    if not source or not shot.get("wb_sprite_rects"):
        raise ValueError("This capture has no validated sprite rectangle map.")
    aw,ah=map(int,source.size)
    active=shot.get("wb_active_atlas") or shot.get("wb_original_animated_atlas") or source
    if tuple(active.size)!=(aw,ah):raise ValueError("Active atlas dimensions differ.")
    # _content_rects may memoize padding; analysis does not modify the source copy.
    old_padding=shot.get("wb_verified_atlas_padding")
    try:raw=_content_rects(shot,source)
    finally:
        if old_padding is None and "wb_verified_atlas_padding" in shot:del shot["wb_verified_atlas_padding"]
    specs=[]
    for field in ("wb_original_anim_specs","wb_active_anim_specs"):
        specs.extend(json.loads(shot.get(field,"[]")))
    animated={tuple(r["rect"]) for r in specs}
    result={}
    for name in SPRITES:
        rect=raw.get(name)
        if not rect or tuple(rect) in animated:continue
        x,y,w,h=rect
        if w<1 or h<1 or min(x,y)<0 or x+w>aw or y+h>ah:continue
        by=ah-y-h
        # Both captured and active pixels are opaque; alpha-cutout grass is
        # eligible only after proving this, not from its nominal material class.
        if any(any(np.min(np.asarray(im.pixels[4*((by+j)*aw+x):4*((by+j)*aw+x+w)])[3::4])<1.0-1e-6 for j in range(h)) for im in {active,source}):
            continue
        result[(x,by,x+w,by+h)]=name
    return (np.array([aw,ah,aw,ah]),result),active

def _material_ok(mat,active):
    if not mat or not mat.node_tree or mat.get("wb_material_role")!="terrain" or mat.get("wb_render_type") not in {"opaque","cutout"}:return False
    tree=mat.node_tree
    tex=tree.nodes.get("Minecraft Block Atlas")
    if not tex or tex.type!="TEX_IMAGE" or tex.image!=active or tex.interpolation!="Closest" or tex.extension!="CLIP":return False
    link=tex.inputs["Vector"].links
    if len(link)!=1 or link[0].from_node.type!="UVMAP" or link[0].from_node.uv_map!="UVMap":return False
    # Never redirect a custom raw atlas-UV consumer alongside the texture.
    uvout=link[0].from_socket
    if any((l.to_node!=tex or l.to_socket.name!="Vector") and not l.to_node.get("wb_pack_animation") for l in uvout.links):return False
    # Native terrain graph + tagged pack animation overlays only. Unknown custom
    # material operations may depend on topology or object attributes, so skip.
    allowed={"OUTPUT_MATERIAL","BSDF_PRINCIPLED","UVMAP","TEX_IMAGE","VERTEX_COLOR","MIX_RGB","ATTRIBUTE","VALUE","MATH"}
    for n in tree.nodes:
        if n.get("wb_pack_animation"):continue
        if n.type not in allowed:return False
        if n.type=="TEX_IMAGE" and n!=tex:return False
        if n.type=="ATTRIBUTE" and n.attribute_name!="wb_emission":return False
        if n.type=="VERTEX_COLOR" and n.layer_name!="Tint":return False
        if n.type=="UVMAP" and n!=link[0].from_node:return False
    return True

def _protected(scene,shot):
    from .region_stream import protected_columns
    return protected_columns(shot)|{(x,z) for manifest,x,y,z in ro._dynamic_refs(scene) if not manifest or manifest==shot["wb_manifest"]}

def _eligible(scene,shot,all_static):
    protected=_protected(scene,shot)
    refs=ro._dynamic_refs(scene);visible=ro._visible_collections(scene);cache={}
    for o in shot.all_objects:
        if o.type!="MESH" or o.get(TAG) or o.get("wb_manifest")!=shot["wb_manifest"]:continue
        if o.get(ro.TAG):
            if (not o.get("wb_batch_far") and not all_static) or int(o.get("wb_lod",-1))!=0:continue
            keys=json.loads(o.get("wb_static_chunk_keys","[]"))
            if not keys or any((x,z) in protected for x,y,z in keys):continue
            if (o.hide_render or o.hide_viewport or o.hide_get() or o.animation_data or o.modifiers or o.constraints or o.children or o.users!=1 or o.data.users!=1 or o.data.shape_keys or not o.parent or len(o.users_collection)!=1 or not ro._pure_translation(o) or not ro._is_static_ancestry(o.parent) or o.users_collection[0].as_pointer() not in visible):continue
            if set(o.data.attributes.keys()) not in (ro.ATTR_BASE,ro.ATTR_WATER):continue
        elif not (all_static and int(o.get("wb_lod",-1))==0 and ro.candidate(o,refs,cache,protected,visible)):
            continue
        m=o.data
        if len(m.materials)!=3 or not m.has_custom_normals or tuple(u.name for u in m.uv_layers)!=("UVMap",) or any(p.loop_total!=4 or p.use_smooth for p in m.polygons):continue
        yield o

def _selected(scene):
    if not ro._copy_scene(scene) or not locked_camera_matches(scene):
        raise ValueError("Create an Optimized Render Copy first, using the active replay camera.")
    if scene.get("wb_smart_cull_camera"):raise ValueError("Restore smart-hidden terrain before meshing.")
    if scene.get("wb_greedy_report"):raise ValueError("This copy is already geometry-optimized.")
    shot=scene.get("wb_mcblend_render_shot")
    if not shot or len(scene.view_layers)!=1:raise ValueError("Select one render-copy shot and one view layer.")
    # Refuse shared collection graph.
    desc={shot.as_pointer(),*(c.as_pointer() for c in shot.children_recursive)}
    if any(s!=scene and any(c.as_pointer() in desc for c in s.collection.children_recursive) for s in bpy.data.scenes):
        raise ValueError("Replay collections are shared with another scene.")
    return shot

def make_plan(scene,all_static=False):
    shot=_selected(scene);rects,active=_rects(shot)
    scale=float(shot.get("wb_scale",1.0))
    if not math.isfinite(scale) or scale<=0:raise ValueError("Invalid source block scale.")
    records=[];remaining=0;cells=0
    for o in _eligible(scene,shot,all_static):
        groups=[];data=None
        for mi,slot in enumerate(o.material_slots):
            if not _material_ok(slot.material,active):continue
            role=slot.material["wb_render_type"]
            allowed={k:v for k,v in rects[1].items() if v.endswith("/grass_block_top") or role=="opaque"}
            g,data=plan_mesh(o,(rects[0],allowed),scale,mi)
            groups.extend(g)
        if groups:
            records.append((o,groups))
            cells+=sum(len(g[-1]) for g in groups)
            remaining+=sum(len(g[-1])-1 for g in groups)
    return shot,rects,active,scale,records,remaining,cells

def _layout(records):
    # Shelf packing with 1-cell replicated guard on every side. One lookup image
    # shared by all material variants. Bounded by MAX_LOOKUP^2 texels.
    entries=[(o,g) for o,groups in records for g in groups]
    entries.sort(key=lambda e:(-e[1][4],-e[1][3],e[0].name,e[1][1],e[1][2]))
    total=sum((g[3]+2)*(g[4]+2) for o,g in entries)
    width=min(MAX_LOOKUP,max(64,2**math.ceil(math.log2(max(math.sqrt(total),max((g[3]+2 for o,g in entries),default=1))))))
    x=y=row=0;locations={}
    for o,g in entries:
        w,h=g[3]+2,g[4]+2
        if w>width or h>MAX_LOOKUP:raise ValueError("Orientation tile is too large.")
        if x+w>width:x=0;y+=row;row=0
        if y+h>MAX_LOOKUP:raise ValueError("Orientation lookup exceeds safe 2048² texel budget; no geometry changed.")
        locations[(o.as_pointer(),g[-1][0])]=(x+1,y+1)
        x+=w;row=max(row,h)
    height=max(1,y+row)
    return width,height,locations

def _new_uv(m,name,values):
    layer=m.uv_layers.new(name=name);layer.data.foreach_set("uv",np.asarray(values,np.float32).reshape(-1));return layer
def _node(tree,typ,name):
    n=tree.nodes.new(typ);n.name=name;n.label=name;return n
def _math(tree,op,a,b=None):
    n=_node(tree,"ShaderNodeMath","WB tile "+op);n.operation=op
    for i,v in enumerate((a,b)):
        if v is None:continue
        if isinstance(v,(int,float)):n.inputs[i].default_value=v
        else:tree.links.new(v,n.inputs[i])
    return n.outputs[0]
def _uv(tree,name):
    n=_node(tree,"ShaderNodeUVMap",name);n.uv_map=name;return n.outputs["UV"]
def _sep(tree,sock):
    n=_node(tree,"ShaderNodeSeparateXYZ","WB tile components");tree.links.new(sock,n.inputs[0]);return n.outputs[0],n.outputs[1],n.outputs[2]
def _combine(tree,x,y):
    n=_node(tree,"ShaderNodeCombineXYZ","WB tile UV");tree.links.new(x,n.inputs[0]);tree.links.new(y,n.inputs[1]);return n.outputs[0]
def _lerp(tree,a,b,t):
    return _math(tree,"ADD",a,_math(tree,"MULTIPLY",_math(tree,"SUBTRACT",b,a),t))
def _variant(mat,image,aw,ah):
    clone=mat.copy();clone.name=mat.name.split(" | Pack")[0]+" | Tiled";clone["wb_greedy_material"]=True
    # Pack machinery must never garbage-collect the orientation data. The image
    # is not identified as a resource pack; only the original block atlas is.
    t=clone.node_tree;tex=t.nodes["Minecraft Block Atlas"];old=tex.inputs["Vector"].links[0].from_socket
    destinations=[link.to_socket for link in list(old.links)]
    grid=_uv(t,GRID);gx,gy,_=_sep(t,grid)
    fx=_math(t,"FRACT",gx);fy=_math(t,"FRACT",gy)
    lookup=_node(t,"ShaderNodeTexImage","WB Recorded Tile Orientation")
    lookup.image=image;lookup.interpolation="Closest";lookup.extension="EXTEND"
    t.links.new(_uv(t,LOOKUP),lookup.inputs["Vector"])
    c=_node(t,"ShaderNodeSeparateColor","WB rotation and mirror");c.mode="RGB";t.links.new(lookup.outputs["Color"],c.inputs[0])
    rx,ry,sw=(c.outputs[i] for i in range(3))
    u=_lerp(t,fx,fy,sw);v=_lerp(t,fy,fx,sw)
    u=_lerp(t,u,_math(t,"SUBTRACT",1.,u),rx);v=_lerp(t,v,_math(t,"SUBTRACT",1.,v),ry)
    mnx,mny,_=_sep(t,_uv(t,MIN_UV));sx,sy,_=_sep(t,_uv(t,SPAN_UV))
    # Clamp only to the same sprite's outer pixel centers; nearest filtering
    # gives its original texels at every interior position, never atlas bleed.
    def sprite(q,mn,span,half):
        delta=_math(t,"MULTIPLY",q,span)
        delta=_math(t,"MAXIMUM",delta,half)
        delta=_math(t,"MINIMUM",delta,_math(t,"SUBTRACT",span,half))
        return _math(t,"ADD",mn,delta)
    uv=_combine(t,sprite(u,mnx,sx,0.5/aw),sprite(v,mny,sy,0.5/ah))
    for dst in destinations:t.links.new(uv,dst)
    return clone

class PreservationMismatch(ValueError):
    pass

def _prepare(o,groups,scale,rects,layout,pixels,variants,image):
    from .importer import _mesh_from_quads
    m=o.data
    _,a=plan_mesh(o,rects,scale)
    if a is None:raise ValueError("Terrain changed during geometry planning.")
    aw,ah=rects[0][:2];iw,ih,locations=layout
    used={i for g in groups for i in g[-1]}
    if len(used)!=sum(len(g[-1]) for g in groups):raise ValueError("Overlapping greedy face groups.")
    keep=np.array([i for i in range(len(m.polygons)) if i not in used],dtype=np.int32)
    attrs={k:[a[k][keep]] for k in ("p","uv","tint","normal","em","water","mi")}
    layers={k:[np.zeros((len(keep),4,2),np.float32)] for k in (GRID,LOOKUP,MIN_UV,SPAN_UV)}
    base_mats=list(m.materials);effective=[(s.link,s.material) for s in o.material_slots];extra={}
    for key,x,y,w,h,ids in groups:
        axis,plane,normal,tint,box,mi=key
        if axis!=2:raise ValueError("Only horizontal full-block faces are supported.")
        p0=a["p"][ids[0]]
        order=np.rint((p0[:,:2]-p0[:,:2].min(axis=0))/scale).astype(int)
        # Reconstruct the same CCW/CW winding and exact per-cell UV rotation.
        grid=order*np.array([w,h]);p=np.column_stack(((grid+[x,y])*scale,np.full(4,plane*scale))).astype(np.float32)
        puv=a["uv"][ids[0]];lo=puv.min(axis=0);span=puv.max(axis=0)-lo
        lx,ly=locations[(o.as_pointer(),ids[0])]
        local=np.zeros((h,w,4),np.float32);local[:,:,3]=1
        coverage=set()
        for i in ids:
            pos=a["p"][i];orig=np.rint(pos[:,:2].min(axis=0)/scale).astype(int)
            cell=tuple(orig-[x,y]);coverage.add(cell)
            corners=np.rint((pos[:,:2]-pos[:,:2].min(axis=0))/scale).astype(int)
            uv=np.rint((a["uv"][i]-lo)/span).astype(int)
            orient=np.empty((4,2),np.int32);orient[corners[:,0]+2*corners[:,1]]=uv
            swap=int(orient[1,0]==orient[0,0]);bits=np.r_[orient[0],swap]
            # Exhaustively validate the 4 captured UV corners against lookup.
            for j,(cx,cy) in enumerate(((0,0),(1,0),(0,1),(1,1))):
                pred=np.array((cy,cx) if swap else (cx,cy));pred=np.where(bits[:2],1-pred,pred)
                if not np.array_equal(pred,orient[j]):raise ValueError("Unsupported recorded UV rotation.")
            local[cell[1],cell[0],:3]=bits
        if len(coverage)!=w*h:raise ValueError("Rectangle did not cover exactly its recorded cells.")
        pixels[ly-1:ly+h+1,lx-1:lx+w+1]=np.pad(local,((1,1),(1,1),(0,0)),mode="edge")
        mat=effective[mi][1]
        if mat.as_pointer() not in variants:variants[mat.as_pointer()]=_variant(mat,image,aw,ah)
        if mi not in extra:extra[mi]=len(base_mats);base_mats.append(variants[mat.as_pointer()])
        attrs["p"].append(p[None]);attrs["uv"].append(puv[None]);attrs["tint"].append(np.broadcast_to(np.array(tint,np.float32),(1,4,4)));attrs["normal"].append(np.broadcast_to(np.array(normal,np.float32),(1,4,3)));attrs["em"].append(np.zeros((1,4),np.float32));attrs["water"].append(np.zeros((1,4),np.float32));attrs["mi"].append(np.array([extra[mi]],np.int32))
        layers[GRID].append(grid[None])
        layers[LOOKUP].append(((grid+[lx,ly])/[iw,ih])[None])
        layers[MIN_UV].append(np.broadcast_to(lo,(1,4,2)))
        layers[SPAN_UV].append(np.broadcast_to(span,(1,4,2)))
    d={k:np.concatenate(v,axis=0) for k,v in attrs.items()}
    uv=d["uv"].reshape(-1,2).copy();uv[:,1]=1-uv[:,1]
    new=_mesh_from_quads(m.name+" | tiled",d["p"].reshape(-1,3),uv,d["tint"].reshape(-1,4),d["normal"].reshape(-1,3),d["mi"],base_mats,emission=d["em"].ravel(),water=d["water"][:,0])
    try:
        new.uv_layers["UVMap"].data.foreach_set("uv",d["uv"].ravel())
        new.normals_split_custom_set(d["normal"].reshape(-1,3))
        # Validate all preserved corner data, including partial and translucent
        # unmerged faces. Reindexing vertices does not alter their attributes.
        ind=arr(new.loops,"vertex_index",1,np.int32).reshape(-1,4)
        checks=(("p",arr(new.vertices,"co",3,np.float32)[ind]),("uv",arr(new.uv_layers["UVMap"].data,"uv",2,np.float32).reshape(-1,4,2)),("tint",arr(new.color_attributes["Tint"].data,"color",4,np.float32)[ind]),("normal",arr(new.corner_normals,"vector",3,np.float32).reshape(-1,4,3)),("em",arr(new.attributes["wb_emission"].data,"value",1,np.float32)[ind]),("mi",arr(new.polygons,"material_index",1,np.int32)))
        for k,actual in checks:
            if not (np.allclose(actual,d[k],atol=1e-4,rtol=0) if k=="normal" else np.array_equal(actual,d[k])):
                raise PreservationMismatch(o.name+": preserved "+k+" differs")
        if "wb_water" in new.attributes:
            if not np.array_equal(arr(new.attributes["wb_water"].data,"value",1,np.float32)[ind],d["water"]):raise PreservationMismatch(o.name+": water attribute changed.")
        elif np.any(d["water"]):raise PreservationMismatch(o.name+": water attribute missing.")
        for name,values in layers.items():_new_uv(new,name,np.concatenate(values,axis=0))
        new.uv_layers.active=new.uv_layers["UVMap"];new.uv_layers["UVMap"].active_render=True
        new[TAG]=True
        return new,effective
    except Exception:
        if not new.users:bpy.data.meshes.remove(new)
        raise

def apply_plan(scene,plan):
    shot,rects,active,scale,records,reduction,cells=plan
    if not records:raise ValueError("No compatible flat static surfaces found.")
    layout=_layout(records);iw,ih,_=layout
    image=bpy.data.images.new("WB Packed Recorded Orientation",width=iw,height=ih,alpha=True,float_buffer=False)
    image.colorspace_settings.name="Non-Color";image.alpha_mode="STRAIGHT"
    pixels=np.zeros((ih,iw,4),np.float32);pixels[:,:,3]=1
    variants={};made=[];skipped=[];before=sum(len(o.data.polygons) for o in scene.objects if o.type=="MESH")
    try:
        for o,groups in records:
            try:
                mesh,slots=_prepare(o,groups,scale,rects,layout,pixels,variants,image)
            except PreservationMismatch as exc:
                # Refuse this entire mesh (including all its original partial faces).
                skipped.append(str(exc));continue
            made.append((o,mesh,slots,o.data))
        if not made:raise ValueError("No compatible meshes passed preservation validation.")
        image.pixels.foreach_set(pixels.reshape(-1));image.update();image.pack()
        if not image.packed_file:raise ValueError("Could not pack recorded rotations.")
        # Verify no quantization or color-space conversion changed recorded bits.
        check=np.empty(pixels.size,np.float32);image.pixels.foreach_get(check)
        if not np.array_equal(check,pixels.ravel()):raise ValueError("Orientation map pixel verification failed.")
        accepted=sum(len(old.polygons)-len(new.polygons) for o,new,slots,old in made)
        if accepted<=0 or accepted>reduction:raise ValueError("Unexpected polygon reduction.")
    except Exception:
        for o,new,slots,old in made:
            if not new.users:bpy.data.meshes.remove(new)
        for mat in variants.values():
            if not mat.users:bpy.data.materials.remove(mat)
        if not image.users:bpy.data.images.remove(image)
        raise
    swapped=[]
    try:
        for o,new,slots,old in made:
            swapped.append((o,new,slots,old))
            o.data=new
            for slot,(link,mat) in zip(o.material_slots,slots):
                slot.link=link
                if link=="OBJECT":slot.material=mat
            o[TAG]=True
        after=sum(len(o.data.polygons) for o in scene.objects if o.type=="MESH")
        if before-after!=accepted:raise ValueError("Scene polygon count differs from verified plan.")
    except Exception:
        for o,new,slots,old in reversed(swapped):
            o.data=old
            for slot,(link,mat) in zip(o.material_slots,slots):
                slot.link=link
                if link=="OBJECT":slot.material=mat
            if TAG in o:del o[TAG]
        for o,new,slots,old in made:
            if not new.users:bpy.data.meshes.remove(new)
        for mat in variants.values():
            if not mat.users:bpy.data.materials.remove(mat)
        if not image.users:bpy.data.images.remove(image)
        raise
    for o,new,slots,old in made:
        if not old.users:bpy.data.meshes.remove(old)
    for mat in variants.values():
        if not mat.users:bpy.data.materials.remove(mat)
    report={"before_polygons":before,"after_polygons":after,"removed":accepted,"planned_removed":reduction,"meshes":len(made),"skipped_meshes":len(skipped),"skipped_examples":skipped[:5],"orientation_texture":[iw,ih]}
    scene["wb_greedy_report"]=json.dumps(report)
    return report

class MCBLEND_OT_greedy_copy(bpy.types.Operator,ExportHelper):
    bl_idname="mcblend.make_geometry_optimized_copy";bl_label="Create Geometry-Optimized Copy"
    bl_description="Create another .blend with actual fewer polygons: full static bedrock and grass top, exact recorded texture orientation. Original editable and prior render copy stay unchanged."
    bl_options={"REGISTER"}
    filename_ext=".blend"
    filter_glob:StringProperty(default="*.blend",options={"HIDDEN"})
    all_static:BoolProperty(name="Include nearby static surfaces",default=False,description="Also optimize unchanged near grass and bedrock. Dynamic columns and actors are always untouched.")
    @classmethod
    def poll(cls,context):
        return bool(context.scene and ro._copy_scene(context.scene) and ro._supported(context.scene) and not context.scene.get("wb_greedy_report") and not context.scene.get("wb_smart_cull_camera") and not bpy.app.is_job_running("RENDER"))
    def invoke(self,context,event):
        self.filepath=os.path.splitext(bpy.data.filepath)[0]+"-geometry.blend"
        context.window_manager.fileselect_add(self);return {"RUNNING_MODAL"}
    def draw(self,context):
        self.layout.prop(self,"all_static")
        self.layout.label(text="Texture rotation data is packed. No decimation.")
    def execute(self,context):
        source=bpy.path.abspath(bpy.data.filepath);dest=bpy.path.abspath(self.filepath)
        if not dest.lower().endswith(".blend"):dest+=".blend"
        if ro._samefile(source,dest) or os.path.exists(dest):self.report({"ERROR"},"Use a new .blend filename.");return {"CANCELLED"}
        try:
            _selected(context.scene)
            if bpy.ops.wm.save_as_mainfile(filepath=dest,compress=True,check_existing=False)!={"FINISHED"}:raise RuntimeError("Could not save separate copy.")
            # Plan after save-as: save handlers may change scene data and face IDs.
            plan=make_plan(context.scene,self.all_static)
            if plan[5]<=0:raise ValueError("No compatible full static surfaces to optimize; new copy remains unchanged.")
            report=apply_plan(context.scene,plan)
            context.scene["wb_render_copy_path"]=dest
            context.view_layer.update()
            if bpy.ops.wm.save_as_mainfile(filepath=dest,compress=True,check_existing=False)!={"FINISHED"}:raise RuntimeError("Save the new copy with Ctrl+S.")
            self.report({"INFO"},f"Polygons: {report['before_polygons']:,} to {report['after_polygons']:,}. Old files untouched.")
            return {"FINISHED"}
        except Exception as e:self.report({"ERROR"},str(e));return {"CANCELLED"}

def draw(layout,scene):
    box=layout.box();box.label(text="Actual Polygon Reduction (Experimental)")
    if scene.get("wb_greedy_report"):
        report=json.loads(scene["wb_greedy_report"])
        box.label(text=f"{report['before_polygons']:,} to {report['after_polygons']:,} faces",icon="CHECKMARK")
    elif ro._copy_scene(scene):
        if scene.get("wb_smart_cull_camera"):
            box.label(text="Restore Smart-Hidden Terrain first.",icon="ERROR")
        else:box.operator("mcblend.make_geometry_optimized_copy",icon="MOD_DECIM")
        box.label(text="Static full-block grass and bedrock only.")
        box.label(text="Recorded UV rotations preserved.")
    else:box.label(text="Create the first render copy above.")

def register():bpy.utils.register_class(MCBLEND_OT_greedy_copy)
def unregister():bpy.utils.unregister_class(MCBLEND_OT_greedy_copy)
