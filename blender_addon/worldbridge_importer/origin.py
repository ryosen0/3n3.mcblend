"""One common Minecraft coordinate anchor for a newly imported shot."""
from pathlib import Path
import math


def first_player_y(data):
    tracks=data.get('tracks',[])
    found=[]
    for track in tracks:
        if track.get('type')!='minecraft:player':continue
        samples=track.get('samples',[])
        if samples and samples[0].get('frame')==0:
            y=float(samples[0]['y'])
            if math.isfinite(y):found.append((track['id'],y))
    if len(found)==1:return found[0]
    return None


def resolve_origin(manifest,camera_data,camera_path,rebase):
    if not rebase:return (0.,0.,0.),'absolute','Absolute Minecraft origin requested'
    lo,hi=manifest['region']['min'],manifest['region']['max']
    x=(lo[0]+hi[0]+1)//2;z=(lo[2]+hi[2]+1)//2
    default=(x,float(lo[1]),z)
    if not camera_data:return default,'region_min','No camera take supplied'
    sidecar=Path(camera_path).with_suffix('.entities.json')
    if not sidecar.is_file():return default,'region_min','No captured player data; Y uses region minimum'
    try:
        from .entities import read_entity_sidecar
        camera={'wb_shot_id':camera_data.get('shot_id'),'wb_frame_count':len(camera_data['frames']),
                'wb_fps':float(camera_data.get('fps',30.0)),'wb_dimension':camera_data.get('dimension')}
        data=read_entity_sidecar(sidecar,camera)
        if data.get('truncated') and data.get('recorded_until_frame_exclusive',0)<1:
            return default,'region_min','Frame-zero player data incomplete; Y uses region minimum'
        player=first_player_y(data)
        if player:
            tag,y=player
            return (x,y,z),'player_feet',f'Captured sole frame-zero player {tag}'
        return default,'region_min','No unambiguous single frame-zero player; Y uses region minimum'
    except (OSError,ValueError,TypeError,KeyError) as error:
        return default,'region_min',f'Player origin unavailable: {error}'
