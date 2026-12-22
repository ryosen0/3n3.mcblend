import sys, pathlib, tempfile, json, struct, zlib, math
import bpy,numpy as np
ROOT=pathlib.Path(__file__).parent
sys.path.insert(0,str(ROOT.parents[1]/'blender_addon'))
import worldbridge_importer as addon
from worldbridge_importer import region_stream as rs
from worldbridge_importer.scene import import_scene

def wbc(path,positions,material=0):
    n=len(positions);uv=[0,0,.5,0,.5,.5,0,.5]*n
    payload=struct.pack('<%df'% (n*12),*[v for q in positions for v in q])+struct.pack('<%df'%(n*8),*uv)+bytes([255,160,40,255]*4*n)+struct.pack('<HHBB',material,0,1,11)*n
    counts=[0,0,0];counts[material]=n
    path.write_bytes(struct.pack('<4sHHIIII',b'WBC1',2,0,n,*counts)+zlib.compress(payload))
    return n

def fixture(base):
    base.mkdir();(base/'chunks').mkdir();(base/'preview_chunks').mkdir()
    img=bpy.data.images.new('Fixture atlas',width=4,height=4,alpha=True);img.pixels[:]=[1,.3,.1,1]*16;img.filepath_raw=str(base/'atlas.png');img.file_format='PNG';img.save()
    # Near ground, far exact stepped roof plus wall and second vertical section, and far-only sampled surface.
    source=[];previews=[]
    plane=[0,0,0,1,0,0,1,0,1,0,0,1]
    roof=[0,4,0,1,5,0,1,5,1,0,4,1]
    wall=[0,0,0,0,4,0,0,4,1,0,0,1]
    for x,y,z,tier,quads in [(0,0,0,0,[plane]),(17,0,0,0,[plane,roof,wall]),(17,1,0,0,[roof,wall]),(18,0,0,1,[plane])]:
        file=f'chunks/{x}_{y}_{z}.wbc';n=wbc(base/file,quads);source.append(dict(cx=x,cy=y,cz=z,quads=n,lod=tier,sample_stride=1 if tier==0 else 2,file=file))
    file='preview_chunks/17_0_0.wbc';n=wbc(base/file,[plane]);previews.append(dict(cx=17,cy=0,cz=0,quads=n,lod=1,sample_stride=2,file=file))
    data={'format':'wbridge','version':1.1,'source':'minecraft','shot_id':'shot','region':{'min':[-16,0,-16],'max':[303,31,31]},'atlas':{'file':'atlas.png','sprite_rects':{'minecraft:block/grass_block_top':[0,0,2,2]}},'sprites':['minecraft:block/grass_block_top'],'materials':[{'name':k,'render_type':k} for k in ('opaque','cutout','translucent')],'chunks':source,'preview_chunks':previews,'terrain_coverage':{'mode':'loaded_chunk_lod','vertical_capture_mode':'surface','full_height_geometry':False,'surface_omitted_sections':12,'center_chunk':[0,0],'captured_runs':[[0,0,0,0],[0,17,17,0],[0,18,18,1]],'radius_chunks':18,'requested_columns':1369,'captured_columns':3}}
    path=base/'manifest.json';path.write_text(json.dumps(data));return path,data

def find(shot,k):return next(o for o in shot.all_objects if o.type=='MESH' and 'wb_cx' in o and tuple(o[f'wb_{i}'] for i in ('cx','cy','cz'))==k)

def parity(a,b):
    for p,q in zip(a.data.vertices,b.data.vertices):assert tuple(p.co)==tuple(q.co)
    assert len(a.data.polygons)==len(b.data.polygons)
    assert [tuple(u.uv) for u in a.data.uv_layers['UVMap'].data]==[tuple(u.uv) for u in b.data.uv_layers['UVMap'].data]
    assert [v.value for v in a.data.attributes['wb_emission'].data]==[v.value for v in b.data.attributes['wb_emission'].data]

addon.register()
with tempfile.TemporaryDirectory() as d:
    path,data=fixture(pathlib.Path(d)/'fixture')
    assert rs.initial_sections(data,1,set())=={(0,0,0),(18,0,0)}
    assert rs.initial_sections(data,1,{(17,1,0)})==set(rs.index_chunks(data))
    assert rs.coverage(data,17,0,1)==(1,1,7)
    full=import_scene(path,include_camera=False);fullshot=bpy.data.collections[full['collection']]
    assert fullshot['wb_vertical_capture_mode']=='surface' and fullshot['wb_coverage_surface_omitted_sections']==12
    partial=import_scene(path,include_camera=False,stream_radius=1);shot=bpy.data.collections[partial['collection']]
    assert rs.current_sections(shot)=={(0,0,0),(18,0,0)}
    proxy=rs._proxy_objects(shot)[0]
    import zipfile
    from worldbridge_importer.pack_swap import apply_pack
    pack=path.parent/'dual-pack.zip'
    tile=bpy.data.images.new('Fixture replacement',width=2,height=2,alpha=True)
    tile.pixels[:]=[.1,1,.4,1]*4;tile.filepath_raw=str(path.parent/'tile.png');tile.file_format='PNG';tile.save()
    with zipfile.ZipFile(pack,'w') as archive:archive.write(tile.filepath_raw,'assets/minecraft/textures/block/grass_block_top.png')
    apply_pack(shot,pack,animate=False)
    assert not proxy.hide_render and shot['wb_region_preview_columns']==1
    assert rs.load_missing(shot,{(17,0,0)})==2 # restore both sections before replacing whole-column proxy
    assert proxy.hide_render and proxy.hide_viewport and shot['wb_region_preview_columns']==0
    for k in [(17,0,0),(17,1,0)]:parity(find(shot,k),find(fullshot,k))
    assert len(find(shot,(17,0,0)).data.polygons)==3 and len(proxy.data.polygons)==1
    for obj in [proxy,find(shot,(17,0,0)),find(shot,(17,1,0))]:
        assert all(slot.material.node_tree.nodes['Minecraft Block Atlas'].image==shot['wb_active_atlas'] for slot in obj.material_slots)
    assert rs.switch_preview(shot,{(17,0)})==(1,0)
    assert not proxy.hide_render and find(shot,(17,0,0)).hide_render and find(shot,(17,1,0)).hide_render
    assert rs.load_missing(shot,{(17,0,0)})==0 and proxy.hide_render and not find(shot,(17,1,0)).hide_render
    rs.remember_protected(shot,{(17,1,0)})
    assert rs.switch_preview(shot,{(17,0)})==(0,1)
    assert proxy.hide_render and not find(shot,(17,1,0)).hide_render
    assert rs.switch_preview(shot,{(18,0)})==(0,0) # no exact archive behind far-only geometry
    assert rs.current_sections(shot)==set(rs.index_chunks(data))
    # Full import can opt into coarse preview on demand, then restore exact with no duplicate meshes.
    assert rs.switch_preview(fullshot,{(17,0)})==(1,0)
    assert rs.load_missing(fullshot,{(17,0,0)})==0
    assert len(rs._proxy_objects(fullshot))==1 and rs._proxy_objects(fullshot)[0].hide_render
    bad=dict(data,preview_chunks=[dict(data['preview_chunks'][0],cx=18)])
    try:rs.preview_index(bad)
    except ValueError:pass
    else:raise AssertionError('sampled-only source mislabeled as exact archive')
print('PASS: native dual exact/proxy staged structure, full-column restore, no duplicate, toggle, dynamic protection, sampled-only refusal',bpy.app.version_string)
addon.unregister()
