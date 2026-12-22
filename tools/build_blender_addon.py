"""Build the installable add-on ZIP using only Python's standard library."""
from pathlib import Path
import ast,zipfile
root=Path(__file__).resolve().parents[1]
src=root/"blender_addon/worldbridge_importer"
module=ast.parse((src/"__init__.py").read_text(encoding="utf-8"))
info=next(ast.literal_eval(n.value) for n in module.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=="bl_info" for x in n.targets))
version=".".join(map(str,info["version"]))
out=root/"dist";out.mkdir(exist_ok=True)
target=out/f"worldbridge_importer-{version}.zip"
with zipfile.ZipFile(target,"w",zipfile.ZIP_DEFLATED) as z:
 for file in sorted(src.glob("*.py")):z.write(file,"worldbridge_importer/"+file.name)
print(target)
