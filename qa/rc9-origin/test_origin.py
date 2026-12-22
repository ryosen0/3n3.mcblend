import sys,tempfile,pathlib,json,struct,zlib
import bpy
ROOT=pathlib.Path(__file__).parent
sys.path.insert(0,str(ROOT.parents[1]/'blender_addon'))
import worldbridge_importer as addon
from worldbridge_importer.origin import origin_items,resolve_origin
from worldbridge_importer.scene import import_scene,attach_camera_take
addon.register()
with tempfile.TemporaryDirectory() as work:
    base=pathlib.Path(work);(base/'chunks').mkdir();img=bpy.data.images.new('Fixture atlas',width=4,height=4,alpha=True);img.pixels[:]=[1,.3,.1,1]*16;img.filepath_raw=str(base/'atlas.png');img.file_format='PNG';img.save()
    payload=struct.pack('<12f8f',0,0,0,1,0,0,1,0,1,0,0,1,0,0,.5,0,.5,.5,0,.5)+bytes([255,255,255,255]*4)+struct.pack('<HHBB',0,0,1,0)
    (base/'chunks/0_0_0.wbc').write_bytes(struct.pack('<4sHHIIII',b'WBC1',2,0,1,1,0,0)+zlib.compress(payload))
    m={'format':'wbridge','version':1.1,'source':'minecraft','shot_id':'shot','region':{'min':[0,0,0],'max':[15,15,15]},'atlas':{'file':'atlas.png','sprite_rects':{'minecraft:block/grass_block_top':[0,0,2,2]}},'sprites':['minecraft:block/grass_block_top'],'materials':[{'name':k,'render_type':k} for k in ('opaque','cutout','translucent')],'chunks':[{'cx':0,'cy':0,'cz':0,'file':'chunks/0_0_0.wbc','quads':1}]}
    path=base/'manifest.json';path.write_text(json.dumps(m));camera=base/'camera.json'
    c={'format':'wbridge-camera','version':1,'shot_id':'shot','source':'minecraft','fps':60,'frame_count':2,'frames':[{'frame':0,'x':4,'y':20,'z':5,'yaw':0,'pitch':0,'fov':70},{'frame':1,'x':4,'y':21,'z':5,'yaw':0,'pitch':0,'fov':70}]};camera.write_text(json.dumps(c))
    e={'format':'wbridge-entities','version':1,'shot_id':'shot','coordinate_system':'minecraft','frame_count':2,'fps':60,'tracks':[
       {'id':'first-player','type':'minecraft:player','samples':[{'frame':0,'x':4,'y':6.25,'z':5,'yaw':0,'pitch':0}]},
       {'id':'second-player','type':'minecraft:player','samples':[{'frame':0,'x':5,'y':12.5,'z':7,'yaw':0,'pitch':0}]}]}
    camera.with_suffix('.entities.json').write_text(json.dumps(e))
    items=origin_items(path);assert [v[0] for v in items]==['AUTO','first-player','second-player']
    assert len({v[3] for v in items})==3
    assert resolve_origin(m,c,camera,True)[1]=='region_min'
    assert resolve_origin(m,c,camera,True,'second-player')[0][1]==12.5
    try:resolve_origin(m,c,camera,True,'missing')
    except ValueError:pass
    else:raise AssertionError('stale selection was not rejected')
    native_players=bpy.app.version>=(4,5,0)
    result=import_scene(path,origin_player='second-player',include_entities=native_players)
    shot=bpy.data.collections[result['collection']]
    assert shot['wb_mc_origin'][1]==12.5 and shot['wb_origin_mode']=='player_feet'
    cam=next(o for o in shot.objects if o.type=='CAMERA');bpy.context.scene.frame_set(1)
    assert abs(cam.location.z-7.5)<1e-6
    terrain=next(o for o in shot.all_objects if o.type=='MESH' and 'wb_cx' in o);assert abs(terrain.location.z+12.5)<1e-6
    if native_players:
        actors={o['wb_entity_id']:o for o in shot.all_objects if o.get('wb_entity_type')=='minecraft:player'}
        assert abs(actors['second-player'].location.z)<1e-6 and abs(actors['first-player'].location.z+6.25)<1e-6
    cam2=base/'camera_2.json';cam2.write_text(json.dumps(c));take,_=attach_camera_take(shot,cam2,include_entities=False)
    bpy.context.scene.frame_set(1);assert abs(take.location.z-7.5)<1e-6
    e['tracks'].pop();camera.with_suffix('.entities.json').write_text(json.dumps(e))
    assert [v[0] for v in origin_items(path)]==['AUTO','first-player']
    assert resolve_origin(m,c,camera,True)[0][1]==6.25
    assert shot['wb_mc_origin'][1]==12.5 # already imported shot never changed by selector/camera source edits
print('PASS: origin selector labels, exact explicit player, ambiguity fallback, stale rejection, native terrain/camera and later take anchor',bpy.app.version_string)
addon.unregister()
