"""Source-backed terrain loading. A sampled WBC is never upgraded to exact geometry."""
import hashlib
import json
from pathlib import Path


MAX_SECTIONS = 200_000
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
    return {s for s in index_chunks(data) if max(abs(s[0]-cx),abs(s[2]-cz))<=radius or s in protected}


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


def load_missing(shot, sections=None, max_quads=1_000_000):
    """Restore only absent source meshes, no destruction, one WBC read at a time."""
    import bpy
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
    wanted=sorted(requested-loaded)
    if sum(rows[s]['quads'] for s in wanted)>max_quads:
        raise ValueError('Selected region exceeds the loading budget; choose a smaller region')
    if not wanted: return 0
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
    shot['wb_region_loaded_sections']=len(current_sections(shot))
    shot['wb_quads']=sum(rows[s]['quads'] for s in current_sections(shot) if s in rows)
    return len(wanted)
