import importlib, json, struct, zlib, tempfile, pathlib, sys, hashlib
import bpy, numpy as np
ROOT=pathlib.Path(__file__).parent
sys.path.insert(0,str(ROOT.parents[1]/"blender_addon"))
import worldbridge_importer as addon
from worldbridge_importer import region_stream as rs
from worldbridge_importer.scene import import_scene

def fixture(base):
    base.mkdir();(base/'chunks').mkdir()
    img=bpy.data.images.new('Fixture atlas',width=4,height=4,alpha=True)
    img.pixels[:]=[1,.3,.1,1]*16;img.filepath_raw=str(base/'atlas.png');img.file_format='PNG';img.save()
    rows=[]
    for x,z,tier,material in [(0,0,0,0),(2,-1,0,1),(3,0,1,2)]:
        name=f'chunks/{x}_0_{z}.wbc';positions=[0,0,0,1,0,0,1,0,1,0,0,1];uv=[0,0,.5,0,.5,.5,0,.5]
        payload=struct.pack('<12f8f',*positions,*uv)+bytes([255,160,40,255]*4)+struct.pack('<HHBB',material,0,1,12)
        n=[0,0,0];n[material]=1
        (base/name).write_bytes(struct.pack('<4sHHIIII',b'WBC1',2,0,1,*n)+zlib.compress(payload))
        rows.append(dict(cx=x,cy=0,cz=z,quads=1,lod=tier,sample_stride=1 if tier==0 else 2,file=name))
    data={'format':'wbridge','version':1.1,'source':'minecraft','shot_id':'shot','region':{'min':[-16,0,-16],'max':[63,15,63]},
          'atlas':{'file':'atlas.png','sprite_rects':{'minecraft:block/grass_block_top':[0,0,2,2]}},'sprites':['minecraft:block/grass_block_top'],
          'materials':[{'name':k,'render_type':k} for k in ('opaque','cutout','translucent')], 'chunks':rows,
          'terrain_coverage':{'mode':'loaded_chunk_lod','center_chunk':[0,0],'captured_runs':[[0,0,1,0],[-1,2,2,0],[0,3,3,1]],'radius_chunks':4,'requested_columns':81,'captured_columns':4}}
    path=base/'manifest.json';path.write_text(json.dumps(data));return path,data

def arrays(o):
    m=o.data;return (tuple(tuple(v.co) for v in m.vertices),tuple(tuple(v.uv) for v in m.uv_layers['UVMap'].data),
        tuple(tuple(v.color) for v in m.color_attributes['Tint'].data),tuple(v.value for v in m.attributes['wb_emission'].data),
        tuple(p.material_index for p in m.polygons),tuple(o.location))

def find(shot,k):
    return next(o for o in shot.all_objects if o.type=='MESH' and 'wb_cx' in o and tuple(o[f'wb_{i}'] for i in ('cx','cy','cz'))==k)

addon.register()
with tempfile.TemporaryDirectory() as d:
    path,data=fixture(pathlib.Path(d)/'fixture')
    assert rs.coverage(data,0,0,1)==(2,0,7)
    assert rs.coverage(data,2,0,1)==(2,1,6)
    assert rs.initial_sections(data,1,{(2,0,-1)})=={(0,0,0),(2,0,-1)}
    full=import_scene(path,include_camera=False,stream_radius=-1)
    fullshot=bpy.data.collections[full['collection']]
    partial=import_scene(path,include_camera=False,stream_radius=1)
    shot=bpy.data.collections[partial['collection']]
    assert rs.current_sections(shot)=={(0,0,0)}
    import zipfile
    from worldbridge_importer.pack_swap import apply_pack, restore_pack
    pack=path.parent/'pack.zip'
    tile=bpy.data.images.new('Fixture replacement',width=2,height=2,alpha=True)
    tile.pixels[:]=[.1,1,.4,1]*4;tile.filepath_raw=str(path.parent/'tile.png');tile.file_format='PNG';tile.save()
    with zipfile.ZipFile(pack,'w') as archive:archive.write(tile.filepath_raw,'assets/minecraft/textures/block/grass_block_top.png')
    apply_pack(shot,pack,animate=False)
    assert rs.load_missing(shot,{(2,0,-1)})==1
    assert arrays(find(shot,(2,0,-1)))==arrays(find(fullshot,(2,0,-1)))
    active=shot['wb_active_atlas']
    for slot in find(shot,(2,0,-1)).material_slots:
        mat=slot.material
        assert mat.node_tree.nodes['Minecraft Block Atlas'].image==active

    try:rs.load_missing(shot,None,max_quads=0)
    except ValueError:pass
    else:raise AssertionError('budget must reject')
    assert rs.load_missing(shot,{(2,0,-1)})==0
    assert rs.load_missing(shot,None)==1
    assert arrays(find(shot,(3,0,0)))==arrays(find(fullshot,(3,0,0)))
    assert find(shot,(3,0,0))['wb_lod']==1
    assert rs.current_sections(shot)==rs.current_sections(fullshot)
    path.write_text(json.dumps(data)+'\n')
    try:rs.load_missing(shot,None)
    except ValueError:pass
    else:raise AssertionError('manifest mutation must reject')
    side=path.parent/'camera.blocks.json'
    side.write_text(json.dumps({'format':'wbridge-blocks','version':1,'shot_id':'shot','frame_count':1,'initial_snapshot_complete':True,'changes':[{'cx':2,'cy':0,'cz':-1}]}))
    assert rs.protected_sections({'shot_id':'shot','frames':[{}]},data,path.parent/'camera.json')=={(2,0,-1)}
    broken=json.loads(side.read_text());broken['truncated']=True;side.write_text(json.dumps(broken))
    try:rs.protected_sections({'shot_id':'shot','frames':[{}]},data,path.parent/'camera.json')
    except ValueError:pass
    else:raise AssertionError('truncated sidecar must reject')
with tempfile.TemporaryDirectory() as d:
    path,data=fixture(pathlib.Path(d)/'animated')
    cam=path.parent/'camera.json'
    camera_data={'format':'wbridge-camera','version':1,'shot_id':'shot','source':'minecraft','fps':60,'frame_count':2,'frames':[
        {'frame':0,'x':4,'y':8,'z':5,'yaw':0,'pitch':0,'fov':70},
        {'frame':1,'x':5,'y':9,'z':6,'yaw':0,'pitch':0,'fov':70}]}
    cam.write_text(json.dumps(camera_data))
    entities={'format':'wbridge-entities','version':1,'shot_id':'shot','coordinate_system':'minecraft','frame_count':2,'fps':60,'tracks':[
        {'id':'sole-player','type':'minecraft:player','samples':[{'frame':0,'x':4,'y':6.25,'z':5,'yaw':0,'pitch':0,'on_ground':True},
          {'frame':1,'x':5,'y':7.25,'z':6,'yaw':0,'pitch':0}]}]}
    ep=cam.with_suffix('.entities.json');ep.write_text(json.dumps(entities))
    blocks={'format':'wbridge-blocks','version':1,'shot_id':'shot','frame_count':2,'fps':60,'sprites':data['sprites'],
        'sprite_rects':data['atlas']['sprite_rects'],'initial_snapshot_complete':True,'initial_all_sections_validated':True,
        'initial_all_lod_columns_validated':True,'truncated':False,'changes':[{'frame':1,'cx':2,'cy':0,'cz':-1,'quads':1,'file':'chunks/2_0_-1.wbc','lod':0,'sample_stride':1}]}
    cam.with_suffix('.blocks.json').write_text(json.dumps(blocks))
    from worldbridge_importer.origin import resolve_origin
    origin,mode,_=resolve_origin(data,camera_data,cam,True)
    assert mode=='player_feet' and origin[1]==6.25
    entities['tracks'].append(dict(entities['tracks'][0],id='second-player'));ep.write_text(json.dumps(entities))
    assert resolve_origin(data,camera_data,cam,True)[1]=='region_min'
    entities['tracks'].pop();ep.write_text(json.dumps(entities))
    # Blender 4.3 predates Action slots. Exercise native terrain, player origin calculation
    # and camera import on 4.3; run the full unchanged action pipeline on >=4.5 only.
    if bpy.app.version<(4,5,0):
        static_cam=path.parent/'origin_only.json';static_cam.write_text(json.dumps(camera_data))
        static_cam.with_suffix('.entities.json').write_text(json.dumps(entities))
        result=import_scene(path,camera_path=static_cam,include_entities=False)
        origin_shot=bpy.data.collections[result['collection']]
        native_cam=next(o for o in origin_shot.objects if o.type=='CAMERA')
        bpy.context.scene.frame_set(1)
        assert origin_shot['wb_origin_mode']=='player_feet'
        assert abs(native_cam.location.z-1.75)<1e-6
        assert abs(find(origin_shot,(0,0,0)).location.z+6.25)<1e-6
        print('RC6 NATIVE TERRAIN + CAMERA ORIGIN PASS; native player/block animation requires Blender >=4.5')
        addon.unregister();sys.exit(0)
    animated=import_scene(path,stream_radius=1)
    a=bpy.data.collections[animated['collection']]
    assert a['wb_mc_origin'][1]==6.25 and a['wb_origin_mode']=='player_feet'
    assert rs.current_sections(a)=={(0,0,0),(2,0,-1)}
    assert abs(find(a,(0,0,0)).location.z+6.25)<1e-6
    camera=next(o for o in a.objects if o.type=='CAMERA')
    bpy.context.scene.frame_set(1)
    assert abs(camera.location.z-1.75)<1e-6
    root=next(o for o in a.all_objects if o.get('wb_entity_id')=='sole-player')
    assert abs(root.location.z)<1e-6
    from worldbridge_importer.block_motion import bundle_for
    bundle=bundle_for(a,camera)
    assert bundle is not None, camera.get('wb_block_warning','missing bundle')
    assert bundle['wb_block_initial_complete']
    assert rs.load_missing(a,None)==1
    assert abs(find(a,(3,0,0)).location.z+6.25)<1e-6
    # New camera take must inherit original shot origin, not select a different Y anchor.
    from worldbridge_importer.scene import attach_camera_take
    cam2=cam.with_name('camera_2.json');cam2.write_text(json.dumps(camera_data))
    take,_=attach_camera_take(a,cam2,include_entities=False)
    bpy.context.scene.frame_set(1)
    assert abs(take.location.z-1.75)<1e-6
print('RC6 NATIVE REGION TESTS PASS',bpy.app.version_string)
addon.unregister()
