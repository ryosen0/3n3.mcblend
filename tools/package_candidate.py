"""Check source versions and create an installable, source-auditable candidate package.

No downloaded game binaries/assets or local profile data are copied. This CI gate does
not run a live Minecraft replay or certify Blender rendering correctness.
"""
import argparse
import ast
import hashlib
import json
import re
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "blender_addon" / "worldbridge_importer"
INSTALL_FILES = ("INSTALL-MCBLEND.cmd", "Install-MCBlend.ps1", "install_addon.py")


def require(cond, message):
    if not cond:
        raise RuntimeError(message)


def check_source():
    props = dict(
        line.strip().split("=", 1)
        for line in (ROOT / "mod/gradle.properties").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    )
    mod_version = props["mod_version"]
    require(re.fullmatch(r"\d+\.\d+\.\d+", mod_version), "Invalid mod version")
    for folder in (ROOT / "blender_addon", ROOT / "tools", ROOT / "installer", ROOT / "qa"):
        for path in folder.rglob("*.py"):
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    module = ast.parse((ADDON / "__init__.py").read_text(encoding="utf-8"))
    info = next(ast.literal_eval(n.value) for n in module.body
                if isinstance(n, ast.Assign) and any(isinstance(x, ast.Name) and x.id == "bl_info" for x in n.targets))
    addon_version = ".".join(map(str, info["version"]))
    require(re.fullmatch(r"\d+\.\d+\.\d+", addon_version), "Invalid add-on version")
    jar_name = f"mcblend-{mod_version}.jar"
    addon_name = f"worldbridge_importer-{addon_version}.zip"
    installer = (ROOT / "installer/Install-MCBlend.ps1").read_text(encoding="utf-8")
    require(jar_name in installer and addon_name in installer, "Installer filenames disagree with source versions")
    require(f"$meta.version -ne '{mod_version}'" in installer, "Installer's mod version check is stale")
    version_pattern = "\\(" + ",\\s*".join(addon_version.split(".")) + "\\)"
    require(version_pattern in installer, "Installer's add-on version check is stale")
    for name in INSTALL_FILES:
        path = ROOT / "installer" / name
        require(path.is_file() and not path.is_symlink(), f"Missing installer file: {name}")
    mod_meta = json.loads((ROOT / "mod/src/main/resources/fabric.mod.json").read_text(encoding="utf-8"))
    require(mod_meta["id"] == "mcblend", "Unexpected mod ID")
    print(f"Source QA passed: mod {mod_version}; Blender add-on {addon_version}; Python syntax and installer alignment")
    return mod_version, addon_version, jar_name, addon_name


def package():
    mod_version, addon_version, jar_name, addon_name = check_source()
    jar = ROOT / "mod" / "build" / "libs" / jar_name
    addon = ROOT / "dist" / addon_name
    with zipfile.ZipFile(jar) as z:
        require(z.testzip() is None, "Corrupt JAR")
        meta = json.loads(z.read("fabric.mod.json"))
        require(meta["id"] == "mcblend" and meta["version"] == mod_version, "Incorrect built JAR metadata")
        require("mcblend/McblendClient.class" in z.namelist(), "No compiled MCBlend class")
        for name in z.namelist():
            require(not name.startswith(("net/minecraft/", "com/moulberry/flashback/", "assets/minecraft/")),
                    f"External game data/classes not allowed in delivered JAR: {name}")
    with zipfile.ZipFile(addon) as z:
        require(z.testzip() is None, "Corrupt add-on ZIP")
        expected = {f"worldbridge_importer/{p.name}" for p in ADDON.glob("*.py")}
        require(set(z.namelist()) == expected, "Unexpected add-on archive entries")
        module = ast.parse(z.read("worldbridge_importer/__init__.py"))
        info = next(ast.literal_eval(n.value) for n in module.body
                    if isinstance(n, ast.Assign) and any(isinstance(x, ast.Name) and x.id == "bl_info" for x in n.targets))
        require(".".join(map(str, info["version"])) == addon_version, "Built add-on version mismatch")
    target = ROOT / "dist/candidate"
    target.mkdir(exist_ok=True)
    shutil.copyfile(jar, target / jar_name)
    shutil.copyfile(addon, target / addon_name)
    bundle = target / f"3n3.mcblend-{mod_version}-{addon_version}-candidate.zip"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in INSTALL_FILES:
            z.write(ROOT / "installer" / name, name)
        for name in ("README.md", "CHANGELOG.md"):
            z.write(ROOT / name, name)
        for path in sorted((ROOT / "docs").glob("*.md")):
            require(not path.is_symlink(), "Refusing symlink documentation")
            z.write(path, f"docs/{path.name}")
        z.write(jar, jar_name)
        z.write(addon, addon_name)
        z.writestr("CANDIDATE.txt", "Experimental build. Compile and packaging validation are not equivalent to native replay and rendering QA. Use a separate Minecraft profile and Blender scene.\n")
    with zipfile.ZipFile(bundle) as z:
        require(z.testzip() is None, "Corrupt candidate bundle")
    outputs = [target / jar_name, target / addon_name, bundle]
    (target / "SHA256SUMS.txt").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in outputs), encoding="ascii")
    print(f"Verified installable candidate: {bundle.relative_to(ROOT)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--check-source", action="store_true")
    args = p.parse_args()
    if args.check_source:
        check_source()
    else:
        package()
