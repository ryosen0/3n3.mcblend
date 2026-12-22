#!/usr/bin/env python3
"""Build optional far-terrain glTF from a real Minecraft Java world save (modern Anvil)."""
import argparse
from array import array
from collections import defaultdict
import gzip
import json
import math
from pathlib import Path
import struct
import sys
import zlib

LIMIT = 16 * 1024 * 1024
AIR = {'air', 'cave_air', 'void_air'}
COLORS = {'grass':(92,138,58), 'dirt':(128,91,60), 'sand':(215,195,139),
          'stone':(126,127,129), 'snow':(233,244,249), 'water':(51,99,176),
          'lava':(220,81,18), 'leaves':(66,109,48), 'cherry':(204,119,150),
          'bedrock':(56,58,62), 'deepslate':(75,77,83), 'netherrack':(123,63,61),
          'wood':(130,100,66), 'terracotta':(155,99,76), 'emerald':(49,134,91)}


class NBT:
    def __init__(self, data):
        self.data, self.i = memoryview(data), 0

    def take(self, n):
        if n < 0 or self.i + n > len(self.data):
            raise ValueError('truncated NBT field')
        value = self.data[self.i:self.i+n]
        self.i += n
        return value

    def scalar(self, fmt):
        return struct.unpack('>'+fmt, self.take(struct.calcsize('>'+fmt)))[0]

    def name(self):
        return self.take(self.scalar('H')).tobytes().decode('utf-8', 'replace')

    def value(self, tag, depth=0):
        if depth > 64:
            raise ValueError('NBT depth limit')
        scalars = dict(zip(range(1,7),'bhiqfd'))
        if tag in scalars:
            return self.scalar(scalars[tag])
        if tag == 8:
            return self.name()
        if tag == 10:
            out = {}
            while kind := self.scalar('B'):
                name = self.name()
                out[name] = self.value(kind, depth+1)
            return out
        if tag == 9:
            kind, count = self.scalar('B'), self.scalar('i')
            if not 0 <= count <= 1_000_000 or (count and not kind):
                raise ValueError('invalid NBT list')
            return [self.value(kind, depth+1) for _ in range(count)]
        if tag in (7,11,12):
            count = self.scalar('i')
            unit = {7:1, 11:4, 12:8}[tag]
            data = self.take(count*unit)
            if tag == 7:
                return data
            return tuple(x[0] for x in struct.iter_unpack('>i' if tag==11 else '>Q', data))
        raise ValueError(f'unknown NBT tag {tag}')

    def root(self):
        if self.scalar('B') != 10:
            raise ValueError('expected NBT compound root')
        self.name()
        return self.value(10)


def read_region(fp, header, cx, cz, folder):
    entry = int.from_bytes(header[4*((cx&31)+(cz&31)*32):][:4], 'big')
    offset, sectors = entry >> 8, entry & 255
    if offset == 0:
        return None
    if offset < 2 or not sectors:
        raise ValueError(f'invalid sector at {cx},{cz}')
    fp.seek(offset*4096)
    sizes = fp.read(5)
    if len(sizes) != 5:
        raise ValueError('incomplete chunk header')
    length, typ = struct.unpack('>IB', sizes)
    if length < 1 or length > sectors*4096-4:
        raise ValueError('bad chunk byte count')
    if typ & 128:
        ext = folder/f'c.{cx}.{cz}.mcc'
        with ext.open('rb') as external:
            packed = external.read(LIMIT+1)
        if len(packed)>LIMIT:
            raise ValueError('external chunk exceeds read limit')
    else:
        packed = fp.read(length-1)
        if len(packed) != length-1:
            raise ValueError('truncated chunk')
    typ &= 127
    if typ == 3:
        payload = packed
    elif typ in (1,2):
        decoder = zlib.decompressobj(31 if typ==1 else 15)
        payload = decoder.decompress(packed,LIMIT+1)
        if not decoder.eof or len(payload)>LIMIT:
            raise ValueError('truncated or oversized chunk stream')
    else:
        raise ValueError(f'unsupported Anvil compression {typ}')
    return NBT(payload).root()


def unpack(data, bits, index):
    count=64//bits
    return (data[index//count] >> ((index%count)*bits)) & ((1<<bits)-1)


def sampled_chunk(chunk, step, clip, mode, min_y):
    if chunk.get('DataVersion',0) < 2844 or 'sections' not in chunk:
        raise ValueError('expected a Minecraft Java 1.18+ chunk')
    sections = {}
    for bar in chunk['sections']:
        states=bar.get('block_states',{})
        palette=states.get('palette',[])
        if palette:
            sections[bar['Y']]=([str(x['Name']).split(':',1)[-1] for x in palette],
                                 states.get('data',()),max(4,(len(palette)-1).bit_length()))
    if not sections:
        return []
    def block(x,y,z):
        col=sections.get(y//16)
        if not col:
            return 'air'
        pal,data,bits=col
        return pal[0] if not data else pal[unpack(data,bits,((y&15)*16+z)*16+x)]
    min_y=min_y if min_y is not None else int(chunk.get('yPos',min(sections)))*16
    max_section=(max(sections)+1)*16-1
    hmaps=chunk.get('Heightmaps',{})
    best=hmaps.get('MOTION_BLOCKING_NO_LEAVES' if mode=='ground' else 'WORLD_SURFACE')
    bits=max(1,(max_section-min_y+2).bit_length())
    # Match the actual long count; dimensions can have trailing all-air sections absent.
    if best and math.ceil(256/(64//bits))!=len(best):
        bits=next((b for b in range(5,13) if math.ceil(256/(64//b))==len(best)),0)
    out=[]
    lo,hi=max(clip[0],min_y),min(clip[1],max_section)
    for z in range(0,16,step):
        for x in range(0,16,step):
            sx,sz=x+step//2,z+step//2
            y=min(hi,min_y+unpack(best,bits,16*sz+sx)-1) if best and bits else hi
            while y>=lo:
                state=block(sx,y,sz)
                if state not in AIR and not (mode=='ground' and (state in ('water','lava') or state.endswith('_leaves'))):
                    out.append((x,z,y+1,state))
                    break
                y-=1
    return out


def color(name):
    for material in ('cherry','snow','bedrock','deepslate','netherrack','water','lava','leaves',
                     'sand','grass','dirt','terracotta','wood','stone'):
        if material in name:
            return COLORS[material]
    if 'log' in name or 'planks' in name:
        return COLORS['wood']
    return COLORS['stone']


def tiers(text, inner, radius):
    values=[tuple(map(int,item.split(':'))) for item in text.split(',')]
    if (not values or values[-1][0]!=radius or
        any(not inner<outer<=radius or step not in (1,2,4,8,16) for outer,step in values) or
        any(a[0]>=b[0] or a[1]>b[1] for a,b in zip(values,values[1:]))):
        raise ValueError('tiers must increase, start outside the near radius, end at radius, and use nondecreasing 1/2/4/8/16 block stride')
    return values


def write_glb(path, buckets, origin, scale, metadata, skirt):
    doc={'asset':{'version':'2.0','generator':'3n3.mcblend world LOD'},'scene':0,
         'scenes':[{'nodes':[]}],'nodes':[],'meshes':[],'bufferViews':[],'accessors':[],
         'materials':[{'name':'Far terrain (approximate surface colours)','pbrMetallicRoughness':
                       {'metallicFactor':0,'roughnessFactor':1}}],'buffers':[{}],'extras':metadata}
    buf=bytearray()
    def accessor(data, comp, count, kind, normalized=False, bounds=None):
        while len(buf)%4:buf.append(0)
        ix=len(doc['bufferViews'])
        doc['bufferViews'].append({'buffer':0,'byteOffset':len(buf),'byteLength':len(data)})
        buf.extend(data)
        a={'bufferView':ix,'componentType':comp,'count':count,'type':kind}
        if normalized:a['normalized']=True
        if bounds:a.update(min=bounds[0],max=bounds[1])
        doc['accessors'].append(a)
        return len(doc['accessors'])-1
    ox,oy,oz=origin
    for (tier,tx,tz),quads in sorted(buckets.items()):
        pos,rgba,ix=array('f'),bytearray(),array('I')
        lo=[math.inf]*3;hi=[-math.inf]*3
        def face(points, rgb):
            i=len(pos)//3
            for x,y,z in points:
                p=((x-ox)*scale,(y-oy)*scale,(z-oz)*scale)
                pos.extend(p)
                for k,v in enumerate(p):
                    lo[k]=min(lo[k],v);hi[k]=max(hi[k],v)
                rgba.extend((*rgb,255))
            ix.extend((i,i+1,i+2,i,i+2,i+3))
        for x,y,z,sz,name in quads:
            rgb=color(name)
            a,b,c,d=(x,y,z),(x,y,z+sz),(x+sz,y,z+sz),(x+sz,y,z)
            face((a,b,c,d),rgb)
            if skirt:
                for v,w in ((a,b),(b,c),(c,d),(d,a)):
                    down=lambda p:(p[0],p[1]-skirt,p[2])
                    face((w,v,down(v),down(w)),tuple(int(k*.78) for k in rgb))
        if sys.byteorder!='little':
            pos.byteswap();ix.byteswap()
        primitive={'attributes':{'POSITION':accessor(pos.tobytes(),5126,len(pos)//3,'VEC3',bounds=(lo,hi)),
                                 'COLOR_0':accessor(rgba,5121,len(rgba)//4,'VEC4',True)},
                   'indices':accessor(ix.tobytes(),5125,len(ix),'SCALAR'),'material':0}
        name=f'World LOD {tier} | tile {tx},{tz}'
        doc['meshes'].append({'name':name,'primitives':[primitive]})
        doc['nodes'].append({'name':name,'mesh':len(doc['meshes'])-1})
        doc['scenes'][0]['nodes'].append(len(doc['nodes'])-1)
    doc['buffers'][0]['byteLength']=len(buf)
    while len(buf)%4:buf.append(0)
    js=json.dumps(doc,separators=(',',':'),ensure_ascii=True).encode()
    js+=b' '*(-len(js)%4)
    header=struct.pack('<4sII',b'glTF',2,12+8+len(js)+8+len(buf))
    with path.open('xb') as fp:
        fp.write(header+struct.pack('<I4s',len(js),b'JSON')+js)
        fp.write(struct.pack('<I4s',len(buf),b'BIN\0'))
        fp.write(buf)


def build(a):
    tiers_list=tiers(a.tiers,a.inner,a.radius)
    if not (0<=a.inner<a.radius<=128 and a.y[0]<=a.y[1] and -2048<=a.y[0]<=a.y[1]<=2048
            and 0<a.scale<=1000 and 1<=a.max_faces<=2_000_000 and 0<=a.skirt<=64
            and all(abs(v)<=30_000_000 for v in a.center)):
        raise ValueError('invalid radius, vertical bounds, scale, skirt depth or maximum faces')
    region=a.world/'region' if (a.world/'region').is_dir() else a.world
    if not region.is_dir():
        raise ValueError('pass the original save folder or its dimension region directory')
    origin=tuple(a.origin or (0,0,0))
    if a.align_manifest:
        manifest=json.loads(a.align_manifest.read_text(encoding='utf-8-sig'))
        lo,hi=manifest['region']['min'],manifest['region']['max']
        origin=((lo[0]+hi[0]+1)//2,lo[1],(lo[2]+hi[2]+1)//2)
    cx,cz=(a.center[0]//16,a.center[1]//16)
    scanned=0;bad=[];surfaces=0;by_tier=defaultdict(int);buckets=defaultdict(list)
    for rz in range((cz-a.radius)//32,(cz+a.radius)//32+1):
        for rx in range((cx-a.radius)//32,(cx+a.radius)//32+1):
            p=region/f'r.{rx}.{rz}.mca'
            if not p.is_file():continue
            with p.open('rb') as fp:
                header=fp.read(8192)
                if len(header)!=8192:
                    bad.append(f'{p.name}: short region header')
                    continue
                for z in range(max(cz-a.radius,rz*32),min(cz+a.radius,rz*32+31)+1):
                    for x in range(max(cx-a.radius,rx*32),min(cx+a.radius,rx*32+31)+1):
                        dist=max(abs(cx-x),abs(cz-z))
                        if dist<=a.inner:continue
                        index,step=next((i+1,st) for i,(r,st) in enumerate(tiers_list) if dist<=r)
                        try:
                            chunk=read_region(fp,header,x,z,region)
                            if chunk is None:continue
                            if chunk.get('xPos')!=x or chunk.get('zPos')!=z:
                                raise ValueError('chunk coordinates mismatch')
                            cells=sampled_chunk(chunk,step,a.y,a.surface,a.min_y)
                        except (ValueError,TypeError,KeyError,IndexError,OSError,zlib.error) as error:
                            bad.append(f'{x},{z}: {error}')
                            continue
                        scanned+=1
                        if cells:
                            bucket=buckets[index,x//8,z//8]
                            for xx,zz,height,state in cells:
                                bucket.append((x*16+xx,height,z*16+zz,step,state))
                            by_tier[index]+=1
                            surfaces+=len(cells)
                            if surfaces*(5 if a.skirt else 1)>a.max_faces:
                                raise ValueError('face budget exceeded; use larger stride or disable skirts')
    count=(2*a.radius+1)**2-(2*a.inner+1)**2
    report={'source':'original-world-save','center_chunk':[cx,cz],'radius_chunks':a.radius,
            'inner_omitted':a.inner,'origin_minecraft':origin,'scale':a.scale,'tiers':tiers_list,
            'requested':count,'read':scanned,'with_surface':sum(by_tier.values()),'missing_or_invalid':count-scanned,
            'chunks_by_tier':dict(by_tier),'issue_count':len(bad),'issues':bad[:30],'surface_quads':surfaces}
    if not buckets and not a.report_only:
        print(json.dumps(report),flush=True)
        raise ValueError('No real saved terrain found in the selected ring')
    if not a.report_only:write_glb(a.output,buckets,origin,a.scale,report,a.skirt)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('world',type=Path,help='local original world save or dimension region directory')
    p.add_argument('--center',nargs=2,type=int,required=True,metavar=('X','Z'),help='Minecraft block coordinates')
    p.add_argument('--inner',type=int,default=8,help='keep this radius to the detailed replay exporter')
    p.add_argument('--radius',type=int,default=128)
    p.add_argument('--tiers',default='32:2,64:4,128:8',help='outer chunk radius:block stride pairs')
    p.add_argument('--align-manifest',type=Path,help='match MCBlend default Blender shot origin')
    p.add_argument('--origin',nargs=3,type=int,help='manual Minecraft origin (mutually exclusive with --align-manifest)')
    p.add_argument('--scale',type=float,default=1)
    p.add_argument('--min-y',type=int,help='override bottom of dimension used to decode stored heights')
    p.add_argument('--y',nargs=2,type=int,default=(-64,319),metavar=('LOW','HIGH'))
    p.add_argument('--surface',choices=('visible','ground'),default='visible')
    p.add_argument('--max-faces',type=int,default=400000)
    p.add_argument('--skirt',type=int,default=0,help='optional vertical depth in blocks to reduce LOD cracks')
    p.add_argument('--output',type=Path,default=Path('world-lod.glb'))
    p.add_argument('--report-only',action='store_true',help='check coverage without writing a model')
    a=p.parse_args()
    if a.align_manifest and a.origin:p.error('choose --align-manifest or --origin, not both')
    try:
        report=build(a)
    except (ValueError, KeyError, TypeError, OSError, struct.error) as exc:
        print(f'LOD: {exc}',file=sys.stderr)
        return 2
    print(json.dumps(report,indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())

