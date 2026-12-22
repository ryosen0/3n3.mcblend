"""Native packed, nearest-neighbour atlas animation for named texture packs.
Bounded overlays over the original UVs; old static atlas remains the fallback.
"""
import bpy
import json
import numpy as np
from pathlib import Path

TAG="wb_pack_animation"

def metadata_size(animation,w,h):
 """Minecraft AnimationMetadataSection.calculateFrameSize semantics."""
 fw=animation.get("width");fh=animation.get("height")
 if fw is None and fh is None:fw=fh=min(w,h)
 elif fw is None:fw=w
 elif fh is None:fh=h
 if type(fw) is not int or type(fh) is not int or fw<1 or fh<1 or w%fw or h%fh:
  raise ValueError("Invalid animation dimensions")
 return fw,fh


def metadata_sequence(animation,w,h):
 fw,fh=metadata_size(animation,w,h);total=(w//fw)*(h//fh)
 seq=animation.get("frames")
 if seq is None:seq=list(range(total)) if total<=1024 else None
 if not isinstance(seq,list) or not seq or len(seq)>1024:raise ValueError("Animation sequence limit")
 default=animation.get("frametime",1)
 if type(default) is not int or not 1<=default<=1200:raise ValueError("Invalid animation duration")
 order=[];durations=[]
 for item in seq:
  if isinstance(item,dict):index=item.get("index");duration=item.get("time",default)
  else:index=item;duration=default
  if type(index) is not int or not 0<=index<total or type(duration) is not int or not 1<=duration<=1200:
   raise ValueError("Invalid animation frame")
  order.append(index);durations.append(duration)
 # Uniform strips use one driver regardless of length. Bound variable-time graphs.
 if len(order)>64 and len(set(durations))>1:raise ValueError("Variable animation sequence limit")
 return fw,fh,tuple(order),tuple(durations),animation.get("interpolate") is True


def prepare(archive, member, meta, temp, target_w, target_h):
 from .pack_swap import _png_size, _pixels, MAX_MEMBER
 if not meta or meta.file_size>65536 or not member or member.file_size>MAX_MEMBER:return None
 try:
  animation=json.loads(archive.read(meta)).get("animation")
  if not isinstance(animation,dict):return None
  data=archive.read(member);w,h=_png_size(data)
  fw,fh,order,durations,interpolate=metadata_sequence(animation,w,h)
  if len(order)<2 or target_w*target_h*len(order)>1048576:return None
  # The strip stores sequence order (duplicates are retained for vanilla timing).
  # Keep Blender's native image dimension limit as well as the decoded pixel budget.
  if target_h*len(order)>16384:return None
  temp.write_bytes(data)
  img=bpy.data.images.load(str(temp),check_existing=False)
  try:
   if tuple(img.size)!=(w,h):return None
   arr=_pixels(img);patches=[]
   for num in order:
    col,row=num%(w//fw),num//(w//fw)
    X=col*fw+((2*np.arange(target_w)+1)*fw//(2*target_w))
    Y=h-(row+1)*fh+((2*np.arange(target_h)+1)*fh//(2*target_h))
    patches.append(arr[Y[:,None],X[None,:]])
   return np.concatenate(patches[::-1],axis=0),durations,len(order),interpolate
  finally:bpy.data.images.remove(img,do_unlink=True)
 except (KeyError,TypeError,ValueError,OSError,RuntimeError):return None


def _node(tree,node_type,label):
 node=tree.nodes.new(node_type);node[TAG]=True;node.label=label;return node

def _math(tree,op,a,b=None):
 n=_node(tree,"ShaderNodeMath",op);n.operation=op
 for i,v in enumerate((a,b)):
  if v is None:continue
  if isinstance(v,(int,float)):n.inputs[i].default_value=v
  else:tree.links.new(v,n.inputs[i])
 return n.outputs[0]

def clean(tree):
 """Restore original outgoing atlas links, removing only our own overlay nodes."""
 marked=[n for n in tree.nodes if n.get(TAG)]
 if not marked:return
 for n in marked:
  if n.get("wb_animation_terminal") in ("Color","Alpha"):
   orig=tree.nodes.get(n.get("wb_animation_atlas",""))
   if orig is not None:
    for link in list(n.outputs[0].links):
     tree.links.new(orig.outputs[n["wb_animation_terminal"]],link.to_socket)
 for n in marked:
  try:
   if n.type=="VALUE":n.outputs[0].driver_remove("default_value")
  except (TypeError,RuntimeError):pass
 for n in marked:tree.nodes.remove(n)

def _offset_and_blend(tree,n,durations,interpolate,fps):
 """Exact integer game-tick cycle, including per-frame duration and repeated indices.
 Return strip offset, optional next-frame offset and blend factor. Native simple
 frame driver; variable duration uses compact, bounded math nodes instead of
 custom Python functions or mutable scene handlers.
 """
 if isinstance(durations,int):durations=(durations,)*n
 if len(durations)!=n or n<2 or any(d<1 for d in durations):raise ValueError("Invalid strip duration")
 total=sum(durations)
 if not interpolate and len(set(durations))==1:
  phase=_node(tree,"ShaderNodeValue","Animation time (Minecraft ticks)")
  phase.outputs[0].driver_add("default_value").driver.expression=f"1-((floor((frame-1)*{20/(fps*durations[0]):.12g})%{n})+1)/{n}"
  return phase.outputs[0],None,None
 tick=_node(tree,"ShaderNodeValue","Animation cycle tick")
 tick.outputs[0].driver_add("default_value").driver.expression=f"floor((frame-1)*{20/fps:.12g})%{total}"
 t=tick.outputs[0]
 if len(set(durations))==1:
  index=_math(tree,"FLOOR",_math(tree,"DIVIDE",t,durations[0]))
  offset=_math(tree,"SUBTRACT",1,_math(tree,"DIVIDE",_math(tree,"ADD",index,1),n))
  fac=_math(tree,"DIVIDE",_math(tree,"MODULO",t,durations[0]),durations[0]) if interpolate else None
 else:
  index=0.0;start=0.0;duration=float(durations[0]);boundary=0
  for i in range(1,n):
   boundary+=durations[i-1]
   # Tick is always integer; compare at half-tick to implement >= precisely.
   step=_math(tree,"GREATER_THAN",t,boundary-.5)
   index=_math(tree,"ADD",index,step)
   if interpolate:
    start=_math(tree,"ADD",start,_math(tree,"MULTIPLY",step,durations[i-1]))
    delta=durations[i]-durations[i-1]
    if delta:duration=_math(tree,"ADD",duration,_math(tree,"MULTIPLY",step,delta))
  offset=_math(tree,"SUBTRACT",1,_math(tree,"DIVIDE",_math(tree,"ADD",index,1),n))
  fac=_math(tree,"DIVIDE",_math(tree,"SUBTRACT",t,start),duration) if interpolate else None
 if not interpolate:return offset,None,None
 next_index=_math(tree,"MODULO",_math(tree,"ADD",index,1),n)
 nxt=_math(tree,"SUBTRACT",1,_math(tree,"DIVIDE",_math(tree,"ADD",next_index,1),n))
 return offset,nxt,fac


def install(tree, atlas, strips, fps):
 """Install editable overlays preserving original atlas UVs, alpha and tint."""
 if not tree:return
 fps=max(1e-6,fps)
 for tex in [n for n in list(tree.nodes) if n.type=="TEX_IMAGE" and n.image==atlas and not n.get(TAG)]:
  orig={k:[l.to_socket for l in list(tex.outputs[k].links)] for k in ("Color","Alpha")}
  if not any(orig.values()):continue
  if tex.inputs["Vector"].is_linked:start=tex.inputs["Vector"].links[0].from_socket
  else:start=_node(tree,"ShaderNodeTexCoord","Captured model UV").outputs["UV"]
  sep=_node(tree,"ShaderNodeSeparateXYZ","Captured atlas UV");tree.links.new(start,sep.inputs[0])
  u,v=sep.outputs["X"],sep.outputs["Y"]
  color,alpha=tex.outputs["Color"],tex.outputs["Alpha"];last={}
  for strip in strips:
   image,rect,n,durations=strip[:4]
   interpolate=bool(strip[4]) if len(strip)>4 else False
   x,y,w,h=rect;AW,AH=atlas.size[:]
   u0=x/AW;v0=(AH-y-h)/AH;uw=w/AW;vh=h/AH
   mask=_math(tree,"MULTIPLY",_math(tree,"GREATER_THAN",u,u0-1e-7),_math(tree,"LESS_THAN",u,u0+uw+1e-7))
   mask=_math(tree,"MULTIPLY",mask,_math(tree,"MULTIPLY",_math(tree,"GREATER_THAN",v,v0-1e-7),_math(tree,"LESS_THAN",v,v0+vh+1e-7)))
   uu=_math(tree,"DIVIDE",_math(tree,"SUBTRACT",u,u0),uw)
   vv=_math(tree,"DIVIDE",_math(tree,"DIVIDE",_math(tree,"SUBTRACT",v,v0),vh),n)
   offset,nxt,fac=_offset_and_blend(tree,n,durations,interpolate,fps)
   def sample(off):
    yy=_math(tree,"ADD",vv,off)
    comb=_node(tree,"ShaderNodeCombineXYZ","Animated tile UV");tree.links.new(uu,comb.inputs[0]);tree.links.new(yy,comb.inputs[1])
    t=_node(tree,"ShaderNodeTexImage",image.name);t.image=image;t.interpolation="Closest";t.extension="EXTEND";tree.links.new(comb.outputs[0],t.inputs[0])
    return t
   current=sample(offset);values={"Color":current.outputs["Color"],"Alpha":current.outputs["Alpha"]}
   if nxt is not None:
    following=sample(nxt)
    for name in values:
     inter=_node(tree,"ShaderNodeMixRGB",f"Interpolated {name}")
     tree.links.new(fac,inter.inputs[0]);tree.links.new(values[name],inter.inputs[1]);tree.links.new(following.outputs[name],inter.inputs[2])
     values[name]=inter.outputs[0]
   for name,prev in (("Color",color),("Alpha",alpha)):
    mix=_node(tree,"ShaderNodeMixRGB",f"Animated {name}");tree.links.new(mask,mix.inputs[0]);tree.links.new(prev,mix.inputs[1]);tree.links.new(values[name],mix.inputs[2])
    last[name]=mix
   color,alpha=last["Color"].outputs[0],last["Alpha"].outputs[0]
  for name,val in (("Color",color),("Alpha",alpha)):
   if name not in last:continue
   last[name]["wb_animation_terminal"]=name;last[name]["wb_animation_atlas"]=tex.name
   for target in orig[name]:tree.links.new(val,target)
