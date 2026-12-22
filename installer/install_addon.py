from pathlib import Path
import bpy,sys,shutil,traceback,re
args=sys.argv[sys.argv.index("--")+1:]
if len(args)!=2:raise RuntimeError("Installer expects addon ZIP and backup directory")
archive=Path(args[0]).resolve(strict=True)
match=re.fullmatch(r"worldbridge_importer-(\d+)\.(\d+)\.(\d+)\.zip",archive.name)
if not match:raise RuntimeError("Cannot determine expected add-on version from package filename")
expected_version=tuple(int(n) for n in match.groups())
user_root=Path(bpy.utils.resource_path('USER')).resolve()
config=Path(bpy.utils.user_resource('CONFIG',create=True)).resolve()
if config!=(user_root/'config').resolve():raise RuntimeError('Blender USER and CONFIG locations disagree; refusing to save preferences')
import os
expected=os.environ.get('MCBLEND_INSTALL_TEST_ROOT')
if expected and user_root!=Path(expected).resolve():raise RuntimeError('Test profile is not isolated; refusing to save preferences')
backup=Path(args[1]).resolve();backup.mkdir(parents=True,exist_ok=True)
root=Path(bpy.utils.user_resource("SCRIPTS",path="addons",create=True)).resolve()
target=root/"worldbridge_importer"
if target.exists() and (target.is_symlink() or not target.resolve().is_relative_to(root)):
 raise RuntimeError("Refusing to overwrite an addon linked outside the user's Blender add-ons directory")
old=backup/"previous-worldbridge_importer"
pref=config/"userpref.blend"
if target.exists():shutil.copytree(target,old)
if pref.is_file():shutil.copy2(pref,backup/"previous-userpref.blend")
try:
 assert bpy.ops.preferences.addon_install(filepath=str(archive),overwrite=True)=={"FINISHED"}
 assert bpy.ops.preferences.addon_enable(module="worldbridge_importer")=={"FINISHED"}
 import worldbridge_importer
 if tuple(worldbridge_importer.bl_info.get('version',()))!=expected_version:
  raise RuntimeError(f'The enabled Blender add-on is not MCBlend {expected_version}; found {worldbridge_importer.bl_info.get("version")}')
 assert bpy.ops.wm.save_userpref()=={"FINISHED"}
except Exception:
 if target.exists() and not target.is_symlink() and target.resolve().is_relative_to(root):
  failed=backup/"failed-worldbridge_importer"
  if not failed.exists():shutil.move(str(target),str(failed))
 if old.exists() and not target.exists():shutil.copytree(old,target)
 previous=backup/"previous-userpref.blend"
 if previous.is_file():shutil.copy2(previous,pref)
 traceback.print_exc()
 raise
print("MCBLEND_INSTALL_OK")

