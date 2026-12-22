"""One common Minecraft coordinate anchor for a newly imported shot."""
from pathlib import Path
import math
from functools import lru_cache
import zlib


def first_frame_players(data):
    found=[]
    for track in data.get('tracks',[]):
        if track.get('type')!='minecraft:player':continue
        samples=track.get('samples',[])
        if samples and samples[0].get('frame')==0:
            pos=tuple(float(samples[0][k]) for k in ('x','y','z'))
            if all(math.isfinite(v) for v in pos):found.append((track['id'],pos))
    return sorted(found,key=lambda v:v[0])


def first_player_y(data):
    found=first_frame_players(data)
    return (found[0][0],found[0][1][1]) if len(found)==1 else None


def _read_players(camera_data,camera_path):
    from .entities import read_entity_sidecar
    sidecar=Path(camera_path).with_suffix('.entities.json')
    if not sidecar.is_file():raise ValueError('No captured player data')
    camera={'wb_shot_id':camera_data.get('shot_id'),'wb_frame_count':len(camera_data['frames']),
            'wb_fps':float(camera_data.get('fps',30.0)),'wb_dimension':camera_data.get('dimension')}
    data=read_entity_sidecar(sidecar,camera)
    if data.get('truncated') and data.get('recorded_until_frame_exclusive',0)<1:
        raise ValueError('Frame-zero player data incomplete')
    return first_frame_players(data)


_AUTO=('AUTO','Automatic (single player)','Use the sole recorded player; otherwise use explicit fallback',0)


@lru_cache(maxsize=32)
def _cached_items(manifest_path, manifest_mtime, camera_path, camera_mtime, entity_mtime, entity_size):
    from .camera import read_camera,check_camera_pair
    from .wbc import read_manifest
    try:
        data=read_camera(camera_path);manifest=read_manifest(manifest_path)
        check_camera_pair(manifest.get('source'),manifest.get('shot_id'),data)
        choices=_read_players(data,camera_path)
        items=[_AUTO];used={0}
        for tag,(x,y,z) in choices:
            # Stable numeric enum identity if the selected file changes. Ensure no collisions.
            n=zlib.crc32(tag.encode('utf-8'))&0x7FFFFFFF
            while n in used:n=(n+1)&0x7FFFFFFF
            used.add(n)
            items.append((tag,f'Player {tag[:8]} · X {x:.1f} Y {y:.1f} Z {z:.1f}',f"Use selected player's first captured feet level, Minecraft Y={y:g}",n))
        return tuple(items)
    except (OSError,ValueError,TypeError,KeyError):return (_AUTO,)


def origin_items(manifest_path,camera_override=None):
    try:
        mp=Path(manifest_path).resolve()
        if mp.name.lower()!='manifest.json' or not mp.is_file():return (_AUTO,)
        cp=Path(camera_override).resolve() if camera_override else mp.parent/'camera.json'
        ep=cp.with_suffix('.entities.json');m,c,e=mp.stat(),cp.stat(),ep.stat()
        return _cached_items(str(mp),m.st_mtime_ns,str(cp),c.st_mtime_ns,e.st_mtime_ns,e.st_size)
    except OSError:return (_AUTO,)


def resolve_origin(manifest,camera_data,camera_path,rebase,selected_player=None):
    if not rebase:return (0.,0.,0.),'absolute','Absolute Minecraft origin requested'
    explicit=selected_player not in (None,'','AUTO')
    lo,hi=manifest['region']['min'],manifest['region']['max']
    x=(lo[0]+hi[0]+1)//2;z=(lo[2]+hi[2]+1)//2
    default=(x,float(lo[1]),z)
    if not camera_data:
        if explicit:raise ValueError('Selected origin player needs a matching camera and entity take')
        return default,'region_min','No camera take supplied'
    try:players=_read_players(camera_data,camera_path)
    except (OSError,ValueError,TypeError,KeyError) as error:
        if explicit:raise ValueError(f'Selected origin player unavailable: {error}') from error
        return default,'region_min',f'Player origin unavailable: {error}'
    if explicit:
        chosen=next((v for v in players if v[0]==selected_player),None)
        if chosen is None:raise ValueError('Selected origin player has no matching frame-zero sample; choose a current player')
        return (x,chosen[1][1],z),'player_feet',f'Chosen frame-zero player {chosen[0]}'
    if len(players)==1:
        tag,pos=players[0];return (x,pos[1],z),'player_feet',f'Captured sole frame-zero player {tag}'
    return default,'region_min','No unambiguous single frame-zero player; Y uses region minimum'
