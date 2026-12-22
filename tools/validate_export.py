"""Portable validation for a complete MCBlend synthetic export."""
import argparse,json,math
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument("export",nargs="?",default="sample-export");args=p.parse_args()
root=Path(args.export).resolve(strict=True)
def file(name):
 target=(root/name).resolve(strict=True)
 if not target.is_file() or not target.is_relative_to(root):raise ValueError("Unsafe/missing relative asset "+str(name))
 return target
def read(name):return json.loads(file(name).read_text(encoding="utf-8"))
m=read("manifest.json");c=read("camera.json");models=read("camera.models.json");particles=read("camera.particles.json");env=read("camera.environment.json");blocks=read("camera.blocks.json")
n=c["frame_count"]
assert all(x["shot_id"]==c["shot_id"] and x["frame_count"]==n for x in (models,particles,env,blocks))
for chunk in m["chunks"]:file(chunk["file"])
for asset in models["textures"].values():file(asset)
for asset in particles["sprites"]:file(asset["file"])
for state in blocks["changes"]:
 if state["quads"]:file(state["file"])
poses=rows=0
for part in models["parts"]:
 last=-1
 for row in part["frames"]:
  a=row["frame"];b=row.get("end_frame",a)
  assert last<a<=b<n and len(row["matrix"])==16 and all(math.isfinite(x) for x in row["matrix"])
  last=b;poses+=b-a+1;rows+=1
assert poses==models["source_pose_samples"] and rows==models["stored_pose_rows"]
assert sum(len(t["frames"]) for t in particles["tracks"])==particles["samples"]
assert len(env["frames"])==n and all(row["frame"]==i for i,row in enumerate(env["frames"]))
print(f"PASS: {n} frames / {len(models['parts'])} model parts / {poses} poses / {particles['samples']} particle samples / {len(blocks['changes'])} terrain variants")

