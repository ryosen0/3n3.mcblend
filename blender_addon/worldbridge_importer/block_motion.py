'''Automatic timeline of actual WBC section geometry saved at committed replay output frames.'''
import json, math
from pathlib import Path
import bpy
import numpy as np
from .entities import Curves,empty
from .wbc import read_manifest,read_wbc,export_asset
from .importer import BASIS,_prepare_arrays,_mesh_from_quads

def sidecar(camera):
 return Path(camera['wb_camera_file']).with_suffix('.blocks.json')

def bundle_for(shot,camera):
 return next((g for g in shot.children if g.get('wb_block_camera')==camera),None)

def initial_status(shot,camera):
 # Saved pre-RC3 scenes lack this flag. Never silently certify their
 # static paused-playhead geometry as the replay's initial state.
 if camera is None:return None
 bundle=bundle_for(shot,camera)
 if bundle is None:
  return None
 if bundle.get('wb_block_initial_complete'):
  return "Frame-zero terrain verified"
 return bundle.get('wb_block_initial_warning',"Initial terrain unverified. Re-export from the replay start.")

def _initial_capture_status(data):
 # New producer revalidates all captured detailed + LOD geometry.
 if 'initial_snapshot_complete' in data:
  if type(data['initial_snapshot_complete']) is not bool:
   raise ValueError('Malformed initial terrain metadata')
  complete=data['initial_snapshot_complete'] and data.get('initial_all_sections_validated') is True and data.get('initial_all_lod_columns_validated') is True
  return complete,("" if complete else "Frame-zero capture incomplete. Re-export from replay start.")
 # Legacy compact shots that actually validated all sections had no LOD.
 compact=data.get('initial_all_sections_validated') is True and data.get('coverage')=='compact_model_and_fluid' and not data.get('truncated',False)
 return compact,("" if compact else "Legacy export: initial terrain unverified. Update Minecraft mod and re-export.")

def restore_base(scene):
 for o in scene.objects:
  if 'wb_block_original_hidden_render' in o:
   o.hide_render=bool(o['wb_block_original_hidden_render'])
   o.hide_viewport=bool(o['wb_block_original_hidden_viewport'])
   del o['wb_block_original_hidden_render'];del o['wb_block_original_hidden_viewport']

def activate_block_take(scene,camera):
 restore_base(scene)
 for g in scene.collection.children_recursive:
  if 'wb_block_camera' not in g:continue
  active=g['wb_block_camera']==camera
  g.hide_render=not active;g.hide_viewport=not active
  for name in json.loads(g.get('wb_block_lod_children','[]')):
   layer=bpy.data.collections.get(name)
   if layer:layer.hide_render=not active;layer.hide_viewport=not active
  if active:
   for name in json.loads(g.get('wb_block_base_names','[]')):
    o=scene.objects.get(name)
    if o:
     o['wb_block_original_hidden_render']=o.hide_render
     o['wb_block_original_hidden_viewport']=o.hide_viewport
     o.hide_render=True;o.hide_viewport=True

def _visibility(pivot,start,end):
 c=Curves(pivot);keys=[(1,float(start==1))]
 if start>1:keys.append((start,1.))
 if end is not None:keys.append((end,0.))
 for i in range(3):c.put('scale',i,keys,'CONSTANT')

def validate(path,camera,manifest):
 if path.stat().st_size>16*1024*1024:raise ValueError('Block sidecar oversized')
 d=json.loads(path.read_text(encoding='utf-8'))
 if not isinstance(d,dict) or d.get('format')!='wbridge-blocks' or d.get('version')!=1:raise ValueError('Unknown block sidecar')
 if not camera.get('wb_shot_id') or d.get('shot_id')!=camera['wb_shot_id']:raise ValueError('Block sidecar shot mismatch')
 n=camera['wb_frame_count']
 if d.get('frame_count')!=n or not math.isclose(float(d.get('fps',0)),camera['wb_fps'],rel_tol=1e-6):raise ValueError('Block sidecar timeline mismatch')
 sprites=d.get('sprites');rows=d.get('changes')
 original=manifest.get('sprites',[])
 if not isinstance(sprites,list) or sprites[:len(original)]!=original or len(sprites)>32768:raise ValueError('Block sidecar sprite table mismatch')
 if not isinstance(rows,list) or len(rows)>2048:raise ValueError('Invalid or oversized block changes')
 lo,hi=manifest['region']['min'],manifest['region']['max'];last={};out={};tiers={}
 for e in rows:
  if not isinstance(e,dict) or any(type(e.get(k)) is not int for k in ('frame','cx','cy','cz','quads')):raise ValueError('Malformed block state')
  key=(e['cx'],e['cy'],e['cz']);frame=e['frame'];quads=e['quads']
  if not 0<=frame<n or frame<=last.get(key,-1) or not 0<=quads<=1_000_000:raise ValueError('Invalid block frame sequence')
  if any(k<lo[i]//16 or k>hi[i]//16 for i,k in enumerate(key)):raise ValueError('Block section outside original bounds')
  tier=e.get('lod',0);stride=e.get('sample_stride',1)
  if type(tier) is not int or type(stride) is not int or not 0<=tier<=3 or stride not in (1,2,4,8,16) or (tier==0)!=(stride==1):raise ValueError('Invalid LOD metadata')
  if key in tiers and tiers[key]!=(tier,stride):raise ValueError('Mixed LOD for section')
  tiers[key]=(tier,stride)
  last[key]=frame
  if quads>0:
   file=export_asset(path.parent,e['file'])
   if file.stat().st_size>32*1024*1024:raise ValueError('Block variant oversized')
   wb=read_wbc(file)
   if wb['quad_count']!=quads or np.any(wb['sprite']>=len(sprites)):raise ValueError('Block variant data mismatch')
  else:wb=None
  out.setdefault(key,[]).append((frame+1,wb))
 return d,out,tiers

def load_block_motion(shot,camera):
 from .render_copy_state import require_editable
 require_editable(bpy.context.scene,shot)
 from .scene import _transaction
 from .pack_swap import _valid_rects
 if shot.get('wb_block_base'):raise ValueError('Remove manual terrain states before loading automatic block motion')
 existing=bundle_for(shot,camera)
 if existing:return existing
 path=sidecar(camera);manifest=read_manifest(Path(shot['wb_manifest']))
 d,groups,tiers=validate(path,camera,manifest)
 initial_complete,initial_warning=_initial_capture_status(d)
 if shot.get('wb_region_manifest_sha256') and shot.get('wb_mesh_mode')=='CHUNKS':
  # Dynamic columns are protected for every attached camera take, not just individual sections.
  from .region_stream import load_missing,remember_protected,index_chunks,column_keys
  columns=remember_protected(shot,groups)
  if groups:
   load_missing(shot,column_keys(index_chunks(manifest),columns),max_quads=4_000_000)
 originals={tuple(int(o[f'wb_{v}']) for v in ('cx','cy','cz')):o for o in shot.all_objects
            if o.type=='MESH' and o.get('wb_manifest')==shot['wb_manifest'] and 'wb_cx' in o and not o.get('wb_block_variant')}
 if not originals and groups:raise ValueError('Import chunk meshes to enable section animations')
 if any(o.get('wb_merged_material') for o in shot.all_objects if o.get('wb_manifest')==shot['wb_manifest']):raise ValueError('Block states need chunk meshes, not merged materials')
 atlas=shot.get('wb_atlas_source') or shot.get('wb_base_atlas')
 if atlas is None and groups:raise ValueError('Re-export original atlas with sprite map for block variants')
 if atlas:
  rects=_valid_rects(d.get('sprite_rects'),*atlas.size[:])
  base_rects=json.loads(shot.get('wb_sprite_rects','{}'))
  if any(tuple(v)!=rects.get(k) for k,v in base_rects.items()):raise ValueError('Block variant sprite UV mismatch')
 else:rects={}
 scale=float(shot['wb_scale']);origin=np.asarray(shot['wb_mc_origin'],np.float32);offset=-(origin@BASIS.T)*scale
 sprites=d['sprites'];water=np.asarray([i for i,v in enumerate(sprites) if v in ('minecraft:block/water_still','minecraft:block/water_flow','minecraft:block/water_overlay')],np.uint16)
 grass=np.asarray([i for i,v in enumerate(sprites) if v=='minecraft:block/grass_block_side_overlay'],np.uint16)
 shared=next((list(o.data.materials) for o in originals.values() if len(o.data.materials)==3),None)
 if groups and shared is None:raise ValueError('Missing original terrain materials')
 anchor=shot['wb_anchor'];scene=bpy.context.scene
 with _transaction(scene):
  bundle=bpy.data.collections.new(camera.name+' | Block geometry');shot.children.link(bundle)
  bundle['wb_block_camera']=camera;bundle['wb_block_variants']=sum(len(v) for v in groups.values())
  bundle['wb_block_truncated']=bool(d.get('truncated'))
  bundle['wb_block_initial_complete']=initial_complete
  if initial_warning:bundle['wb_block_initial_warning']=initial_warning
  bundle['wb_lod_variants']=int(d.get('lod_variants',0))
  bundle['wb_block_base_names']=json.dumps([originals[k].name for k in groups if k in originals])
  lodgroups={};lod_children=[]
  for key,states in groups.items():
   label='%d_%d_%d'%key
   target=bundle;tier,stride=tiers[key]
   if tier>0:
    if (tier,stride) not in lodgroups:
     parent=next((c for c in shot.children if c.get('wb_lod_tier')==tier and c.get('wb_lod_stride')==stride),None)
     if parent is None:
      parent=bpy.data.collections.new(f'LOD {tier} | {stride} block grid');shot.children.link(parent);parent['wb_lod_tier']=tier;parent['wb_lod_stride']=stride
     target=bpy.data.collections.new(camera.name+f' | dynamic LOD {tier}');parent.children.link(target)
     target['wb_block_lod_group']=True;lod_children.append(target.name);lodgroups[(tier,stride)]=target
    else:target=lodgroups[(tier,stride)]
   if key in originals and states[0][0]>1:
    original=originals[key];base=original.copy();target.objects.link(base)
    base.name='WB state original '+label;base['wb_block_variant']=True
    base.hide_render=False;base.hide_viewport=False
    base.animation_data_clear()
    pivot=empty(target,'Block base '+label,.02*scale,anchor)
    base.parent=pivot
    _visibility(pivot,1,states[0][0])
   for i,(frame,wb) in enumerate(states):
    if wb is None:continue
    pos,uv,col,normals,mat,em=_prepare_arrays(wb,scale,None,world_relative=False,grass_overlays=grass)
    mesh=_mesh_from_quads('WB dynamic '+label,pos,uv,col,normals,mat,shared,emission=em,water=np.isin(wb['sprite'],water))
    pivot=empty(target,f'Block state {label} @ {frame}',.02*scale,anchor)
    o=bpy.data.objects.new('WB dynamic '+label,mesh);target.objects.link(o);o.parent=pivot
    o.location=tuple(((np.asarray(key,np.float32)*16@BASIS.T)*scale+offset).tolist())
    o['wb_manifest']=shot['wb_manifest'];o['wb_block_variant']=True
    if tier>0:o['wb_lod']=tier
    _visibility(pivot,frame,states[i+1][0] if i+1<len(states) else None)
  bundle['wb_block_lod_children']=json.dumps(lod_children)
  if rects:shot['wb_sprite_rects']=json.dumps({k:list(v) for k,v in rects.items()})
 if initial_warning:camera['wb_block_initial_warning']=initial_warning
 elif 'wb_block_initial_warning' in camera:del camera['wb_block_initial_warning']
 activate_block_take(scene,scene.camera);scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)
 return bundle

def try_load_block_motion(shot,camera):
 path=sidecar(camera)
 if not path.is_file():return None
 try:
  b=load_block_motion(shot,camera)
 except (OSError,ValueError,RuntimeError,TypeError,KeyError) as e:
  camera['wb_block_warning']=str(e);return None
 if 'wb_block_warning' in camera:del camera['wb_block_warning']
 return b
