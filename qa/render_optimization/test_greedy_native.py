import sys,types,os,bpy,time,json,hashlib,numpy as np
from pathlib import Path
src=Path(bpy.data.filepath)
repo=Path(sys.argv[-2]).resolve();dest=Path(sys.argv[-1]).resolve()
if dest.exists():raise RuntimeError('QA output already exists; choose an empty new directory.')
dest.mkdir(parents=True,exist_ok=False)
original_hash=hashlib.sha256(src.read_bytes()).hexdigest()
sys.dont_write_bytecode=True
sys.path.insert(0,str(repo/"blender_addon"))
import worldbridge_importer as wb
from worldbridge_importer import greedy_terrain as mod
mod.register()
s=bpy.context.scene
print('SETTINGS',s.render.engine,s.render.resolution_x,s.render.resolution_y,s.render.resolution_percentage,s.frame_start,s.frame_end,s.frame_current,flush=True)
if not mod.ro._supported(s):raise RuntimeError('Source is not EEVEE.')
print('RESTORE IN MEMORY',mod.ro._restore_hidden(s),flush=True)
# Mute compositor File Output nodes only in QA memory to avoid unrelated file writes.
for tree in [getattr(s,'compositing_node_group',None),getattr(s,'node_tree',None)]:
 if not tree:continue
 for node in tree.nodes:
  if node.type=='OUTPUT_FILE':node.mute=True
original_format=s.render.image_settings.file_format
original_path=s.render.filepath
original_color=s.render.image_settings.color_mode
original_depth=s.render.image_settings.color_depth
frame0=int(s.frame_current)
span=s.frame_end-s.frame_start
frames=list(dict.fromkeys([s.frame_start+int(span*.10),s.frame_start+int(span*.50),s.frame_end-int(span*.10)]))
if len(frames)<1:frames=[frame0]
def readpng(path):
 im=bpy.data.images.load(str(path),check_existing=False)
 buf=np.empty(len(im.pixels),np.float32);im.pixels.foreach_get(buf);bpy.data.images.remove(im);return buf.reshape(-1,4)
def render(label,frame,write=True):
 s.frame_set(frame)
 s.render.image_settings.file_format='PNG';s.render.image_settings.color_mode='RGBA' if original_color=='RGBA' else 'RGB';s.render.image_settings.color_depth='8'
 s.render.filepath=str(dest/f'{label}-{frame:05d}.png')
 t=time.perf_counter();bpy.ops.render.render(write_still=write);elapsed=time.perf_counter()-t
 print('RENDER',label,frame,elapsed,flush=True)
 return elapsed
print('BEGIN BASELINE',frames,flush=True)
render('baseline-warmup',frames[0],False)
before={f:render('before',f) for f in frames}
t=time.perf_counter();p=mod.make_plan(s,True);print('PLAN',p[5],len(p[4]),time.perf_counter()-t,flush=True)
t=time.perf_counter();report=mod.apply_plan(s,p);print('APPLY',report,time.perf_counter()-t,flush=True)
# Save actual distinct optimized .blend before altering testing settings further.
s.frame_set(frame0);s.render.image_settings.file_format=original_format;s.render.filepath=str(dest/'candidate-render-output')
try:s.render.image_settings.color_mode=original_color;s.render.image_settings.color_depth=original_depth
except TypeError:pass
s['wb_render_copy_path']=str(dest/'geometry-qa.blend')
bpy.ops.wm.save_as_mainfile(filepath=str(dest/'geometry-qa.blend'),compress=True,check_existing=False)
print('SAVED QA COPY',flush=True)
render('optimized-warmup',frames[0],False)
after={f:render('after',f) for f in frames}
comparisons={}
for f in frames:
 a=readpng(dest/f'before-{f:05d}.png');b=readpng(dest/f'after-{f:05d}.png');diff=np.abs(a[:,:3]-b[:,:3]);d=diff.max(axis=1)
 comparisons[str(f)]={'mean_abs':float(diff.mean()),'max_abs':float(d.max()),'pct_gt_1_255':float((d>1/255+1e-6).mean()*100),'pct_gt_0_05':float((d>.05).mean()*100),'before_s':before[f],'after_s':after[f]}
 print('PIXEL',f,comparisons[str(f)],flush=True)
# Reload separate candidate and verify packed rotation data persists.
bpy.ops.wm.open_mainfile(filepath=str(dest/'geometry-qa.blend'))
s=bpy.context.scene;assert s.get('wb_greedy_report')
imgs=[im for im in bpy.data.images if im.name.startswith('WB Packed Recorded Orientation')];assert len(imgs)==1 and imgs[0].packed_file
assert int(json.loads(s['wb_greedy_report'])['after_polygons'])==sum(len(o.data.polygons) for o in s.objects if o.type=='MESH')
print('REOPEN PASS',tuple(imgs[0].size),flush=True)
from worldbridge_importer import pack_swap
shot=s.get('wb_mcblend_render_shot')
if shot.get('wb_pack'):pack_swap.restore_pack(shot)
ms={slot.material for o in s.objects if o.get(mod.TAG) for slot in o.material_slots if slot.material and slot.material.get('wb_greedy_material')}
assert ms and all(m.node_tree.nodes.get('WB Recorded Tile Orientation') and m.node_tree.nodes['WB Recorded Tile Orientation'].image.packed_file for m in ms)
print('PACK RESTORE PASS',len(ms),flush=True)
assert hashlib.sha256(src.read_bytes()).hexdigest()==original_hash
summary={'report':report,'frames':comparisons,'baseline_mean_s':sum(before.values())/len(before),'optimized_mean_s':sum(after.values())/len(after),'original_sha256_unchanged':True,'packed_reopen':True,'pack_restore_in_memory':True}
(dest/'qa-summary.json').write_text(json.dumps(summary,indent=2))
print('RESULT',json.dumps(summary),flush=True)
