"""Source-backed terrain loading. A sampled WBC is never upgraded to exact geometry."""
import hashlib
import json
from pathlib import Path


MAX_SECTIONS = 300_000
MAX_MANIFEST = 64 * 1024 * 1024


def key(entry):
    return tuple(int(entry[k]) for k in ('cx','cy','cz'))


def manifest_digest(path):
    path = Path(path)
    if path.stat().st_size > MAX_MANIFEST:
        raise ValueError('Terrain manifest too large')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def index_chunks(data):
    rows = data.get('chunks', [])
    if not isinstance(rows, list) or len(rows) > MAX_SECTIONS:
        raise ValueError('Invalid or oversized section index')
    result = {}
    for row in rows:
        if any(type(row.get(k)) is not int for k in ('cx','cy','cz','quads')):
            raise ValueError('Invalid section coordinates or count')
        section = key(row)
        tier, stride = row.get('lod', 0), row.get('sample_stride', 1)
        if (section in result or type(tier) is not int or type(stride) is not int
                or not 0 <= tier <= 3 or stride not in (1,2,4,8,16)
                or (tier==0)!=(stride==1) or not 0 < row['quads'] <= 98_304):
            raise ValueError('Invalid or duplicate section metadata')
        result[section] = row
    return result


def preview_index(data):
    """Independent sampled representation, never interchangeable with canonical WBC."""
    rows=index_chunks({'chunks':data.get('preview_chunks',[])})
    canonical=index_chunks(data)
    exact_columns={(k[0],k[2]) for k,row in canonical.items() if row.get('lod',0)==0}
    for k,row in rows.items():
        if row.get('lod',0)==0 or not row['file'].startswith('preview_chunks/') or (k[0],k[2]) not in exact_columns:
            raise ValueError('Preview geometry must have its own sampled asset and an exact source column')
    return rows


def protected_columns(shot):
    return {tuple(v) for v in json.loads(shot.get('wb_region_protected_columns','[]'))}


def remember_protected(shot,sections):
    columns=protected_columns(shot)|{(k[0],k[2]) for k in sections}
    shot['wb_region_protected_columns']=json.dumps(sorted(columns))
    return columns


def column_keys(rows,columns):
    return {k for k in rows if (k[0],k[2]) in columns}


def coverage(data, cx, cz, radius):
    """Count columns, including empty captured columns, from producer coverage runs."""
    if not 0 <= radius <= 128:
        raise ValueError('Region radius must be 0..128')
    terrain = data.get('terrain_coverage', {})
    runs = terrain.get('captured_runs')
    if not isinstance(runs, list):
        return None  # legacy compact archives do not distinguish omitted vs empty
    exact = sampled = 0
    occupied = set()
    for row in runs:
        if not isinstance(row,list) or len(row)!=4 or any(type(v) is not int for v in row):
            raise ValueError('Malformed terrain coverage')
        z, start, end, tier = row
        if start>end or not 0<=tier<=3:
            raise ValueError('Malformed terrain coverage range')
        if not cz-radius<=z<=cz+radius: continue
        for x in range(max(start,cx-radius),min(end,cx+radius)+1):
            if (x,z) in occupied: raise ValueError('Overlapping terrain coverage')
            occupied.add((x,z))
            if tier==0: exact+=1
            else: sampled+=1
    return exact,sampled,(radius*2+1)**2-exact-sampled


def initial_sections(data, radius, protected):
    center = data.get('terrain_coverage', {}).get('center_chunk')
    if not isinstance(center,list) or len(center)!=2 or any(type(v) is not int for v in center):
        raise ValueError('Streaming preview needs a wide terrain export with a captured center')
    cx,cz=center
    rows=index_chunks(data);previews=preview_index(data)
    protected_cols={(k[0],k[2]) for k in protected}
    if not previews:
        return {s for s in rows if max(abs(s[0]-cx),abs(s[2]-cz))<=radius or (s[0],s[2]) in protected_cols}
    preview_cols={(k[0],k[2]) for k in previews}
    # Any canonical column without a second representation remains resident; avoid holes.
    return {s for s in rows if (s[0],s[2]) not in preview_cols or max(abs(s[0]-cx),abs(s[2]-cz))<=radius or (s[0],s[2]) in protected_cols}


def protected_sections(camera_data, manifest, camera_path):
    """A complete sidecar is required before deferring ANY camera-dependent base mesh."""
    camera_path = Path(camera_path)
    path = camera_path.with_suffix('.blocks.json')
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Streaming preview requires a complete block geometry sidecar; use Full Import')
    d=json.loads(path.read_text(encoding='utf-8'))
    if (d.get('format')!='wbridge-blocks' or d.get('version')!=1 or not manifest.get('shot_id')
            or d.get('shot_id')!=manifest['shot_id'] or camera_data.get('shot_id')!=manifest['shot_id']
            or d.get('frame_count')!=len(camera_data.get('frames',[])) or d.get('truncated')
            or d.get('initial_snapshot_complete') is not True):
        raise ValueError('Streaming preview requires a complete matching, frame-zero-validated block sidecar')
    rows=d.get('changes')
    if not isinstance(rows,list) or len(rows)>2048:
        raise ValueError('Invalid block changes in streaming preview')
    out=set()
    for r in rows:
        if not isinstance(r,dict) or any(type(r.get(k)) is not int for k in ('cx','cy','cz')):
            raise ValueError('Invalid dynamic section key')
        out.add(key(r))
    return out


def current_sections(shot):
    return {tuple(int(o[f'wb_{k}']) for k in ('cx','cy','cz')) for o in shot.all_objects
            if o.type=='MESH' and o.get('wb_manifest')==shot.get('wb_manifest')
            and 'wb_cx' in o and not o.get('wb_block_variant')}


def source_manifest(shot):
    from .wbc import read_manifest
    path=Path(shot['wb_manifest'])
    expected=shot.get('wb_region_manifest_sha256')
    if not expected or manifest_digest(path)!=expected:
        raise ValueError('Original source manifest changed or is unavailable; re-import from the original export')
    return path,read_manifest(path)


def _proxy_objects(shot):
    return [o for o in shot.all_objects if o.type=='MESH' and o.get('wb_region_proxy') and o.get('wb_manifest')==shot.get('wb_manifest')]


def add_proxy_object(path,data,row,scale,offset,mats,target,anchor=None):
    from .importer import add_chunk_object
    obj=add_chunk_object(path,data,row,scale,offset,mats,target)
    obj.name='Preview '+obj.name
    obj['wb_region_proxy']=True
    for k in ('cx','cy','cz'):
        obj[f'wb_preview_{k}']=obj[f'wb_{k}'];del obj[f'wb_{k}']
    obj['wb_preview_lod']=row['lod']
    if anchor:obj.parent=anchor
    return obj


def preview_group(shot):
    import bpy
    target=next((c for c in shot.children if c.get('wb_source_preview_group')),None)
    if target is None:
        target=bpy.data.collections.new('Source preview | sampled geometry');target['wb_source_preview_group']=True;shot.children.link(target)
    return target


def _update_proxy_count(shot):
    shot['wb_region_preview_columns']=len({(o['wb_preview_cx'],o['wb_preview_cz']) for o in _proxy_objects(shot) if not o.hide_render})


def show_exact_columns(shot,columns):
    import bpy
    from .render_copy_state import require_editable
    require_editable(bpy.context.scene,shot)
    for o in _proxy_objects(shot):
        if (o['wb_preview_cx'],o['wb_preview_cz']) in columns:o.hide_render=True;o.hide_viewport=True
    for o in shot.all_objects:
        if o.get('wb_manifest')==shot.get('wb_manifest') and 'wb_cx' in o and not o.get('wb_block_variant') and (o['wb_cx'],o['wb_cz']) in columns:
            if 'wb_preview_hidden_render' in o:
                o.hide_render=bool(o['wb_preview_hidden_render']);o.hide_viewport=bool(o['wb_preview_hidden_viewport'])
                del o['wb_preview_hidden_render'];del o['wb_preview_hidden_viewport']
    _update_proxy_count(shot)


def switch_preview(shot,columns,max_quads=1_000_000):
    import bpy,numpy as np
    from .render_copy_state import require_editable
    require_editable(bpy.context.scene,shot)
    from .importer import BASIS
    from .scene import _transaction
    from .pack_swap import inherit_pack
    path,data=source_manifest(shot);rows=preview_index(data)
    if shot.get('wb_mesh_mode')!='CHUNKS' or shot.get('wb_block_base'):raise ValueError('Preview switching requires original chunk meshes and no manual states')
    available={(k[0],k[2]) for k in rows}; protected=protected_columns(shot)
    chosen=set(columns)&available-protected
    if not chosen:return 0,len(set(columns)&protected)
    existing={tuple(int(o[f'wb_preview_{k}']) for k in ('cx','cy','cz')):o for o in _proxy_objects(shot)}
    missing=column_keys(rows,chosen)-existing.keys()
    if sum(rows[k]['quads'] for k in missing)>max_quads:raise ValueError('Preview region exceeds batch budget')
    scale=float(shot['wb_scale']);offset=-(np.asarray(shot['wb_mc_origin'],np.float32)@BASIS.T)*scale
    mats=[shot.get(f'wb_region_material_{i}') for i in range(3)]
    if not all(mats):raise ValueError('Terrain materials unavailable')
    with _transaction(bpy.context.scene):
        target=preview_group(shot)
        for k in sorted(missing):existing[k]=add_proxy_object(path,data,rows[k],scale,offset,mats,target,shot['wb_anchor'])
        inherit_pack(shot)
    # Keep every original mesh and its user edits. Visibility only changes after successful proxy load.
    for k,o in existing.items():
        if (k[0],k[2]) in chosen:o.hide_render=False;o.hide_viewport=False
    for o in shot.all_objects:
        if o.get('wb_manifest')==shot.get('wb_manifest') and 'wb_cx' in o and not o.get('wb_block_variant') and (o['wb_cx'],o['wb_cz']) in chosen:
            if 'wb_preview_hidden_render' not in o:
                o['wb_preview_hidden_render']=o.hide_render;o['wb_preview_hidden_viewport']=o.hide_viewport
            o.hide_render=True;o.hide_viewport=True
    _update_proxy_count(shot)
    return len(chosen),len(set(columns)&protected)


def load_missing(shot, sections=None, max_quads=1_000_000):
    """Restore only absent source meshes, no destruction, one WBC read at a time."""
    import bpy
    from .render_copy_state import require_editable
    require_editable(bpy.context.scene,shot)
    from .importer import add_chunk_object, BASIS
    from .scene import _transaction
    from .pack_swap import inherit_pack
    import numpy as np
    path,data=source_manifest(shot)
    if shot.get('wb_mesh_mode')!='CHUNKS':
        raise ValueError('Region streaming requires Chunk Meshes layout')
    if shot.get('wb_block_base'):
        raise ValueError('Region streaming is unavailable with manual block states')
    rows=index_chunks(data)
    loaded=current_sections(shot)
    requested=set(rows) if sections is None else set(sections)&rows.keys()
    # A proxy spans a whole column; all canonical sections must be present before hiding it.
    columns={(k[0],k[2]) for k in requested}
    proxy_columns={(k[0],k[2]) for k in preview_index(data)}
    requested|=column_keys(rows,columns&proxy_columns)
    wanted=sorted(requested-loaded)
    if sum(rows[s]['quads'] for s in wanted)>max_quads:
        raise ValueError('Selected region exceeds the loading budget; choose a smaller region')
    if not wanted:
        show_exact_columns(shot,columns)
        return 0
    scale=float(shot['wb_scale']); origin=np.asarray(shot['wb_mc_origin'],np.float32)
    offset=-(origin@BASIS.T)*scale
    anchor=shot.get('wb_anchor')
    if not anchor: raise ValueError('Missing shot origin')
    mats=[shot.get(f'wb_region_material_{i}') for i in range(3)]
    if not all(mats):raise ValueError('Original terrain materials unavailable')
    groups={(c.get('wb_lod_tier'),c.get('wb_lod_stride')):c for c in shot.children if 'wb_lod_tier' in c}
    # Reject missing WBC files up front. Each binary is validated on read and rollback protects scene.
    from .wbc import export_asset
    for s in wanted: export_asset(path.parent,rows[s]['file'])
    sprites=data.get('sprites',[])
    water=np.asarray([i for i,n in enumerate(sprites) if n in ('minecraft:block/water_still','minecraft:block/water_flow','minecraft:block/water_overlay')],np.uint16)
    grass=np.asarray([i for i,n in enumerate(sprites) if n=='minecraft:block/grass_block_side_overlay'],np.uint16)
    with _transaction(bpy.context.scene):
        for s in wanted:
            row=rows[s]; tier=row.get('lod',0); stride=row.get('sample_stride',1)
            target=groups.get((tier,stride))
            if target is None:
                target=bpy.data.collections.new(f'LOD {tier} | {stride} block grid')
                target['wb_lod_tier']=tier;target['wb_lod_stride']=stride
                shot.children.link(target);groups[(tier,stride)]=target
            obj=add_chunk_object(path,data,row,scale,offset,mats,target,water,grass)
            obj.parent=anchor
        # Normally reuse the active shared material slots; pack inheritance also handles no resident meshes.
        inherit_pack(shot)
    show_exact_columns(shot,columns)
    shot['wb_region_loaded_sections']=len(current_sections(shot))
    shot['wb_quads']=sum(rows[s]['quads'] for s in current_sections(shot) if s in rows)
    return len(wanted)
