"""One-time promotion of the explicitly approved v1.1.0-rc3 to stable v1.2."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile

from publish_candidates import (
    ROOT, REPO, BRANCH, WORKFLOW, api, artifact, digest, gh, require,
    validate, verify_files, verify_release,
)
from package_candidate import check_source

TAG = "v1.2"
RC = "v1.1.0-rc3"
SOURCE = "292b1b7b1df65ada83cd6676b271521d3c467bd2"
EXPECTED_BUNDLE = "5615de66a078d76b1a3eebdd7bac23110a8fa277c809abaa5ae0f66a61b5151d"
EXPECTED_ADDON = "62b824c8ab995929c57c310e2c835defd9d85ea9c1111d7510f13295d22f4b73"
MOD, ADDON = "mcblend-0.8.7.jar", "worldbridge_importer-1.11.3.zip"
CANDIDATE = "3n3.mcblend-0.8.7-1.11.3-candidate.zip"
STABLE = "3n3.mcblend-v1.2.zip"
SUMS = "SHA256SUMS.txt"
INSTALL = ("INSTALL-MCBLEND.cmd", "Install-MCBlend.ps1", "install_addon.py")


def build_release(files):
    require(digest(files[CANDIDATE]) == EXPECTED_BUNDLE, "Approved RC3 bundle hash differs")
    require(digest(files[ADDON]) == EXPECTED_ADDON, "Approved RC3 addon hash differs")
    with zipfile.ZipFile(BytesIO(files[CANDIDATE])) as candidate:
        originals = {n: candidate.read(n) for n in INSTALL}
        for name in INSTALL:
            # Git checkout line endings may differ from the originating runner.
            require(originals[name].replace(b"\r\n", b"\n") ==
                    (ROOT/"installer"/name).read_bytes().replace(b"\r\n", b"\n"),
                    f"Installer differs from approved source: {name}")
    content = {**originals, MOD: files[MOD], ADDON: files[ADDON],
               "README.md": (ROOT/"README.md").read_bytes(),
               "CHANGELOG.md": (ROOT/"CHANGELOG.md").read_bytes()}
    for doc in sorted((ROOT/"docs").glob("*.md")):
        require(not doc.is_symlink(), "Refusing symlink documentation")
        content[f"docs/{doc.name}"] = doc.read_bytes()
    content["RELEASE.txt"] = (
        "3n3.mcblend v1.2\n"
        "Promoted unchanged Minecraft mod 0.8.7 and Blender add-on 1.11.3 from "
        "the verified v1.1.0-rc3.\n"
        "Only the stable package documentation was refreshed. Back up projects "
        "and profiles before updating. See docs/V1.1-VALIDATION.md for scope.\n"
    ).encode()
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(content.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 22, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    release = {MOD: files[MOD], ADDON: files[ADDON], STABLE: buf.getvalue()}
    with zipfile.ZipFile(BytesIO(release[STABLE])) as z:
        require(z.testzip() is None and set(z.namelist()) == set(content),
                "Stable package failed integrity test")
        require(z.read(MOD) == files[MOD] and z.read(ADDON) == files[ADDON],
                "Component bytes changed during promotion")
    release[SUMS] = "".join(f"{digest(data)}  {name}\n" for name, data in
                            sorted(release.items())).encode("ascii")
    return release


def main():
    check_source()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(api("git/ref/heads/main")["object"]["sha"] == head,
            "The stable workflow must run from the current main commit")
    # Only documentation/publication files may differ from the approved source.
    subprocess.run(["git", "diff", "--exit-code", SOURCE, head, "--",
                    "mod", "blender_addon", "installer", "qa", "tests",
                    "tools/build_blender_addon.py", "tools/package_candidate.py"],
                   check=True, cwd=ROOT)
    manifest = json.loads((ROOT/".github/prereleases.json").read_text())
    entry = next(e for e in manifest if e["tag"] == RC)
    validate(entry)
    require(entry["commit"] == SOURCE and entry["mod"] == "0.8.7" and
            entry["addon"] == "1.11.3" and entry["run_id"] == 51118744817,
            "RC3 approval does not match the pinned release")
    run = api(f"actions/runs/{entry['run_id']}")
    require(run["head_sha"] == SOURCE and run["head_branch"] == BRANCH and
            run["workflow_id"] == WORKFLOW and run["status"] == "completed" and
            run["conclusion"] == "success", "Pinned RC3 build was not successful")
    bundle = artifact(entry, "bundle", {CANDIDATE, SUMS})
    parts = artifact(entry, "components", {MOD, ADDON, SUMS})
    require(bundle[SUMS] == parts[SUMS], "Candidate checksums differ")
    files = bundle | parts
    sums = verify_files(entry, files)
    sums[SUMS] = digest(files[SUMS])
    verify_release(entry, api(f"releases/tags/{RC}"), sums, files)
    release = build_release(files)
    existing = [r for r in api("releases?per_page=100") if r["tag_name"] == TAG]
    if existing:
        raise RuntimeError("Stable release already exists; refusing to modify it")
    refs = subprocess.run(["git", "ls-remote", "--exit-code", "origin", f"refs/tags/{TAG}"],
                          cwd=ROOT, capture_output=True, text=True)
    require(refs.returncode == 2, "Stable tag exists or tag check failed")
    notes = """**Stable v1.2 — Minecraft mod 0.8.7 / Blender add-on 1.11.3**

Promoted from the tested v1.1.0-rc3 binaries after production-user acceptance.
Download the full installer ZIP or the separate mod and Blender components.

- One-button Flashback export, validated frame-zero state, animated blocks and held items.
- Exact terrain archive with adjustable preview LOD and source-backed regions.
- Surface / Full-caves capture, player-foot origin, horizon controls and optional render-copy optimization.
- Reworked Pocket 2012 preset and reversible player skin / resource-pack controls.
- Optional experimental polygon reduction; no promised render speed improvement.

Minecraft 1.21.11, Flashback 0.39.10, Fabric Loader 0.20.1+, Blender 5.3.1 / EEVEE.
Known limits and actual test results: [validation](https://github.com/ryosen0/3n3.mcblend/blob/v1.2/docs/V1.1-VALIDATION.md).
Camera FX is not included. See README and SHA256SUMS.txt in the downloads.
"""
    with tempfile.TemporaryDirectory(prefix="mcblend-v12-") as directory:
        stage = Path(directory)
        for name, data in release.items():
            (stage/name).write_bytes(data)
        (stage/"notes.md").write_text(notes, encoding="utf-8")
        gh("release", "create", TAG, *[str(stage/n) for n in sorted(release)],
           "--repo", REPO, "--target", head, "--title", "3n3.mcblend v1.2",
           "--notes-file", str(stage/"notes.md"), "--latest")
    published = api(f"releases/tags/{TAG}")
    require(not published["draft"] and not published["prerelease"], "Stable release is not public")
    require(api(f"git/ref/tags/{TAG}")["object"]["sha"] == head, "Stable tag differs")
    require(api("releases/latest")["tag_name"] == TAG, "v1.2 is not latest")
    assets = {a["name"]: a for a in published["assets"]}
    require(set(assets) == set(release), "Unexpected public asset list")
    for name, data in release.items():
        require(assets[name]["digest"] == "sha256:" + digest(data) and
                assets[name]["size"] == len(data) and assets[name]["state"] == "uploaded",
                f"Public asset integrity mismatch: {name}")
    print("Verified stable release:", published["html_url"], flush=True)


if __name__ == "__main__":
    main()
