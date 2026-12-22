"""Editable fallback voxel rigs for regularly encountered vanilla entity IDs.
Not a dump of the Minecraft renderer: intentionally labelled proxies.
Uses captured head/torso angles, walk phase, attack and visibility.
"""
import math
import bpy

KINDS = {
 "pig","cow","mooshroom","sheep","chicken","zombie","husk","drowned","skeleton",
 "stray","wither_skeleton","creeper","spider","cave_spider","enderman","slime","magma_cube",
 "villager","witch","wolf","cat","rabbit","bee","bat","ghast","blaze","zombified_piglin",
 "iron_golem","snow_golem","horse","donkey","boat","oak_boat","minecart","armor_stand",
}

def _material(cache, title, rgb):
 key=(title,rgb)
 if key not in cache:
  m=bpy.data.materials.new(f"MCBlend Mob | {title}")
  m.use_nodes=True;m.diffuse_color=(*rgb,1)
  shader=m.node_tree.nodes.get("Principled BSDF");shader.inputs["Base Color"].default_value=(*rgb,1)
  shader.inputs["Roughness"].default_value=.86
  cache[key]=m
 return cache[key]

def build(collection, parent, tag, kind, rows, frames, scale, cache):
 from .entities import _box, empty, Curves, _unwrap, _relative_angle
 if kind not in KINDS:return False
 def material(label,c):return _material(cache,kind+" "+label,c)
 def joint(name, at, base=parent):
  return empty(collection,tag+" · Mob "+name,.09*scale,base,tuple(x*scale for x in at))
 def box(name,j,lo,hi,c,label="Base"):
  ob=_box(collection,tag+" · "+name,j,lo,hi,scale,material(label,c))
  ob["wb_mob_mesh"]=True
  # Each face has a local 0..1 UV; user can immediately replace material using any pixel texture.
  uv=ob.data.uv_layers.new(name="Mob UV")
  for p in ob.data.polygons:
   for i, v in zip(p.loop_indices,((0,0),(1,0),(1,1),(0,1))):uv.data[i].uv=v
  return ob
 def walk(j, phase, amp, base=0,axis=0):
  vals=[]
  for r in rows:
   v=math.cos(float(r.get("walk_phase",0))*.6662+phase)*amp*min(1,max(0,float(r.get("walk_speed",0))))
   if base and r.get("attack"):v -= .6*math.sin(math.pi*min(1,max(0,float(r["attack"]))))
   vals.append(base+v)
  Curves(j).put("rotation_euler",axis,list(zip(frames,vals)))
 def head_motion(j):
  keys=Curves(j)
  hy=_unwrap([_relative_angle(r.get("head_yaw",r["yaw"]),r.get("body_yaw",r["yaw"])) for r in rows])
  keys.put("rotation_euler",2,[(f,-math.radians(v)) for f,v in zip(frames,hy)])
  keys.put("rotation_euler",0,[(f,math.radians(r["pitch"])) for f,r in zip(frames,rows)])
 def eyes(j,W,D,H,c=(.035,.025,.020),spacing=.50):
  for sign in (-1,1):
   x=sign*W*spacing*.50
   box("Eye",j,(x-W*.085,-D/2-.008,H*.55),(x+W*.085,-D/2,H*.73),c,"Eyes")
 size_root=joint("Captured size",(0,0,0))
 body=joint("Body",(0,0,0),size_root)
 nominal=1.
 cy=_unwrap([_relative_angle(r.get("body_yaw",r["yaw"]),r["yaw"]) for r in rows])
 Curves(body).put("rotation_euler",2,list(zip(frames,[-math.radians(v) for v in cy])))
 if kind in {"pig","cow","mooshroom","sheep","wolf","cat","rabbit","horse","donkey","chicken"}:
  colors={"pig":((.86,.35,.37),(.97,.53,.52)), "cow":((.29,.13,.075),(.56,.35,.23)),
   "mooshroom":((.62,.045,.035),(.94,.80,.72)), "sheep":((.88,.84,.72),(.54,.43,.30)),
   "wolf":((.48,.49,.48),(.72,.73,.68)), "cat":((.80,.43,.14),(.99,.79,.52)),
   "rabbit":((.59,.37,.22),(.77,.59,.36)), "horse":((.31,.13,.065),(.47,.27,.15)),
   "donkey":((.43,.44,.42),(.65,.63,.55)), "chicken":((.91,.89,.76),(.98,.94,.88))}
  c,accent=colors[kind]
  isbird=kind=="chicken"
  H,W,L={"pig":(.90,.60,1.00),"cow":(1.4,.68,1.26),"mooshroom":(1.4,.68,1.26),"sheep":(1.2,.69,1.10),
   "wolf":(.79,.43,.84),"cat":(.58,.29,.71),"rabbit":(.48,.29,.52),
   "horse":(1.58,.69,1.50),"donkey":(1.41,.62,1.35),"chicken":(.69,.39,.57)}[kind]
  nominal=H
  leg=H*.43
  box("Torso",body,(-W/2,-L*.36,leg),(W/2,L*.48,H*.79),c)
  if kind in {"cow","mooshroom"}:
   box("Coat patch",body,(W/2-.008,-L*.16,leg+.03),(W/2+.003,L*.18,H*.67),(.93,.87,.72),"Patch")
   box("Top patch",body,(-W*.37,.05,H*.79),(W*.12,.28,H*.797),(.94,.87,.74),"Patch")
  hd=H*.40 if not isbird else H*.34
  hj=joint("Head",(0,-L*.39,H*.61),body)
  hw=W*.82;d=hd*.82
  box("Head",hj,(-hw/2,-d/2,0),(hw/2,d/2,hd),accent if kind in ("sheep","wolf","cat") else c,"Head")
  eyes(hj,hw,d,hd)
  muzzle=(.91,.50,.47) if kind=="pig" else ((.97,.62,.055) if isbird else accent)
  box("Snout",hj,(-hw*.32,-d*.76,hd*.12),(hw*.32,-d*.48,hd*.47),muzzle,"Muzzle")
  if kind=="pig":
   for sign in [-1,1]:
    x=sign*hw*.14
    box("Nostril",hj,(x-hw*.06,-d*.77,hd*.235),(x+hw*.06,-d*.75,hd*.33),(.25,.085,.10),"Nose")
  if kind in {"cow","mooshroom","rabbit","wolf","cat","horse","donkey"}:
   for sign in (-1,1):
    x=sign*hw*.40
    box("Ear",hj,(x-hw*.10,-d*.10,hd),(x+hw*.10,d*.12,hd+hd*(.65 if kind in {"rabbit","donkey"} else .25)),accent,"Ears")
  head_motion(hj)
  n=2 if isbird or kind=="rabbit" else 4
  for i in range(n):
   sign=-1 if i%2 else 1
   z=-L*.25 if i<2 else L*.35
   j=joint("Leg "+str(i),(sign*W*.31,z,leg),body)
   w=W*(.17 if isbird else .26)
   box("Foot",j,(-w/2,-w*.64,-leg),(w/2,w*.55,-leg*.12),(.80,.45,.06) if isbird else accent,"Leg")
   walk(j,0 if i in (0,3) else math.pi,.95 if isbird else .72)
  if isbird:
   for sign in (-1,1):
    j=joint("Wing "+str(sign),(sign*W*.47,.01,H*.6),body)
    box("Wing feather",j,(-.06,-.12,-.14),(.06,.14,.09),accent,"Feathers")
    walk(j,0,.45,axis=1)
  if kind in {"cat","wolf","horse","donkey"}:
   tail=joint("Tail",(0,L*.45,H*.68),body);box("Tail",tail,(-W*.10,0,-.03),(W*.10,L*.33,.09),accent,"Tail");walk(tail,0,.25,axis=2)
 elif kind in {"creeper","zombie","drowned","husk","skeleton","stray","wither_skeleton","enderman","villager","witch","zombified_piglin","iron_golem","snow_golem","armor_stand"}:
  zombie=kind in {"zombie","drowned","husk","zombified_piglin"}
  skel=kind in {"skeleton","stray","wither_skeleton","armor_stand"}
  tall=kind in {"enderman","iron_golem","wither_skeleton"}
  H=2.9 if kind=="enderman" else 2.55 if tall else 1.72 if kind=="creeper" else 1.90
  W=.44 if kind=="creeper" else .55 if skel or kind=="enderman" else .64
  skin=(.20,.42,.12) if zombie or kind=="creeper" else (.74,.71,.64) if skel else (.035,.025,.055) if kind=="enderman" else (.52,.31,.19)
  coat=(.06,.34,.43) if zombie else skin if skel or kind in ("creeper","enderman") else (.29,.17,.10)
  if kind=="iron_golem":skin=(.78,.77,.65);coat=skin;W=.94
  if kind=="snow_golem":skin=(.88,.89,.89);coat=skin
  nominal=H
  leg=H*(.21 if kind=="creeper" else .47);bz=H*.76
  box("Torso",body,(-W/2,-W*.28,leg),(W/2,W*.28,bz),coat,"Torso")
  hj=joint("Head",(0,0,bz),body);hw=W*.92;d=hw
  box("Head",hj,(-hw/2,-d/2,0),(hw/2,d/2,H-bz),skin,"Head")
  eyes(hj,hw,d,H-bz,(.86,.21,.95) if kind=="enderman" else (.035,.025,.02))
  if kind=="creeper":
   for lo,hi in (((-.08,-d/2-.009,.08),(.08,-d/2,.20)),((-.14,-d/2-.010,.04),(-.05,-d/2,.15)),((.05,-d/2-.010,.04),(.14,-d/2,.15))):
    box("Face",hj,lo,hi,(.02,.06,.018),"Face")
  if kind in {"villager","witch"}:box("Nose",hj,(-.063,-d*.72,.11),(.063,-d*.48,.30),(.68,.37,.21),"Nose")
  if kind=="witch":box("Hat",hj,(-hw*.62,-hw*.62,H-bz), (hw*.62,hw*.62,H-bz+.09),(.06,.045,.075),"Hat")
  head_motion(hj)
  n=4 if kind=="creeper" else 2
  for i in range(n):
   sign=1 if i%2 else -1; y=(.26 if i>=2 else -.24) if n==4 else 0
   j=joint("Leg "+str(i),(sign*W*.27,y,leg),body)
   w=W*(.21 if skel or kind=="enderman" else .41)
   box("Leg",j,(-w/2,-w*.55,-leg),(w/2,w*.55,0),(.14,.14,.42) if zombie else skin,"Legs")
   walk(j,0 if i%2==0 else math.pi,.68)
  if kind!="creeper":
   for sign in (-1,1):
    j=joint("Arm "+str(sign),(sign*W*.64,0,bz-.11),body)
    w=W*(.22 if skel or kind=="enderman" else .33);length=H*.37
    box("Sleeve",j,(-w/2,-w/2,-length*.72),(w/2,w/2,.04),coat,"Arms")
    box("Hand",j,(-w/2,-w/2,-length),(w/2,w/2,-length*.72),skin,"Hands")
    walk(j,math.pi if sign<0 else 0,.69,-1.08 if zombie or kind=="skeleton" else 0)
 elif kind in {"spider","cave_spider"}:
  c=(.14,.10,.10) if kind=="spider" else (.07,.28,.31)
  k=.65 if kind=="cave_spider" else 1.
  nominal=.68*k
  box("Body",body,(-.43*k,-.13*k,.25*k),(.43*k,.66*k,.68*k),c)
  hj=joint("Head",(0,-.35*k,.38*k),body)
  box("Head",hj,(-.30*k,-.27*k,0),(.30*k,.27*k,.30*k),c,"Head");eyes(hj,.60*k,.54*k,.30*k,(.9,.05,.055));head_motion(hj)
  for i in range(8):
   sign=1 if i>=4 else -1; j=joint("Leg "+str(i),(sign*.37*k,(-.25+(i%4)*.22)*k,.35*k),body)
   j.rotation_euler.z=sign*((i%4)-1.5)*.28
   box("Leg",j,(0 if sign>0 else -.65*k,-.06*k,-.05*k),(.65*k if sign>0 else 0,.06*k,.05*k),c,"Leg")
   walk(j,(i%2)*math.pi,.31,axis=1)
 else:
  c={"slime":(.29,.71,.15),"magma_cube":(.43,.12,.045),"bee":(.91,.65,.08),"bat":(.25,.16,.10),"ghast":(.92,.89,.85),"blaze":(.97,.57,.09)}.get(kind,(.46,.30,.14))
  dim={"ghast":2.25,"slime":.95,"magma_cube":.95,"bee":.54,"bat":.40,"blaze":.61,"minecart":.92,"boat":1.2,"oak_boat":1.2}.get(kind,.62)
  nominal=dim
  box("Body",body,(-dim/2,-dim/2,0),(dim/2,dim/2,dim),c)
  eyes(body,dim,dim,dim)
  if kind in {"bee","bat"}:
   for sign in (-1,1):
    j=joint("Wing "+str(sign),(sign*dim*.4,0,dim*.76),body)
    box("Wing",j,(0 if sign>0 else -dim*.75,-dim*.30,-.016),(dim*.75 if sign>0 else 0,dim*.30,.016),(.68,.76,.76),"Wings")
    walk(j,0,.75,axis=1)
  if kind=="ghast":
   for i in range(9):
    j=joint("Tentacle "+str(i),((i%3-1)*dim*.25,(i//3-1)*dim*.25,0),body)
    box("Tentacle",j,(-.12,-.12,-dim*.47),(.12,.12,0),c,"Tentacle");walk(j,i*.7,.35)
 scale_keys=Curves(size_root)
 factors=[]
 for r in rows:
  h=r.get("height")
  factor=float(h)/nominal if h is not None and .02<=float(h)<=128 else (.55 if r.get("baby") else 1.)
  factors.append((factor,factor,factor))
 scale_keys.vector("scale",frames,factors)
 return True
