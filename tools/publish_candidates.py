"""Publish only explicitly reviewed, successful CI artifacts as immutable prereleases.

Runs in this repository's trusted candidate-branch workflow. No external secrets
are used, no stable tag or release is modified, and existing tags are never rebuilt.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REPO = "ryosen0/3n3.mcblend"
BRANCH = "rc/v1.0.1"
WORKFLOW = 464128727
MANIFEST = ROOT / ".github/prereleases.json"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def gh(*args):
    return subprocess.check_output(["gh", *args], cwd=ROOT)


def api(path):
    return json.loads(gh("api", f"repos/{REPO}/{path}"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(entry):
    require(re.fullmatch(r"v1\.(?:0\.1|1\.0)-rc[1-9]\d*", entry["tag"]), "Not an allowed candidate tag")
    require(re.fullmatch(r"[0-9a-f]{40}", entry["commit"]), "Invalid commit")
    for key in ("mod", "addon"):
        require(re.fullmatch(r"\d+\.\d+\.\d+", entry[key]), "Invalid component version")
    for key in ("run_id", "bundle_id", "components_id"):
        require(type(entry[key]) is int and entry[key] > 0, "Invalid run or artifact ID")
    for key in ("bundle_digest", "components_digest"):
        require(re.fullmatch(r"[0-9a-f]{64}", entry[key]), "Invalid digest")
    require(isinstance(entry["notes"], str) and 0 < len(entry["notes"]) < 1200, "Invalid release notes")


def artifact(entry, role, expected):
    artifact_id = entry[f"{role}_id"]
    meta = api(f"actions/artifacts/{artifact_id}")
    name = "mcblend-candidate-" if role == "bundle" else "mcblend-components-"
    require(meta["name"] == name + entry["commit"], "Unexpected artifact name")
    run = meta["workflow_run"]
    require(run["id"] == entry["run_id"] and run["head_sha"] == entry["commit"]
            and run["head_branch"] == BRANCH and not meta["expired"], "Artifact is not from the approved run")
    require(meta["digest"] == "sha256:" + entry[f"{role}_digest"], "Artifact digest does not match reviewed metadata")
    data = gh("api", f"repos/{REPO}/actions/artifacts/{artifact_id}/zip")
    require(digest(data) == entry[f"{role}_digest"], "Downloaded artifact digest mismatch")
    from io import BytesIO
    with zipfile.ZipFile(BytesIO(data)) as z:
        require(set(z.namelist()) == expected and len(z.namelist()) == len(expected), "Unexpected archive members")
        require(z.testzip() is None, "Corrupt CI artifact")
        return {path: z.read(path) for path in expected}


def verify_files(entry, files):
    names = {f"mcblend-{entry['mod']}.jar", f"worldbridge_importer-{entry['addon']}.zip",
             f"3n3.mcblend-{entry['mod']}-{entry['addon']}-candidate.zip"}
    require(set(files) == names | {"SHA256SUMS.txt"}, "Unexpected candidate files")
    sums = {}
    for line in files["SHA256SUMS.txt"].decode("ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([a-zA-Z0-9.\-_]+)", line)
        require(match is not None, "Malformed checksum")
        hexdigest, name = match.groups()
        require(name not in sums, "Duplicate checksum")
        sums[name] = hexdigest
    require(set(sums) == names, "Checksum file does not list exact expected assets")
    for name in names:
        require(digest(files[name]) == sums[name], f"Asset checksum mismatch: {name}")
    from io import BytesIO
    bundle = next(name for name in names if name.startswith("3n3.mcblend-"))
    with zipfile.ZipFile(BytesIO(files[bundle])) as z:
        require(z.testzip() is None, "Installer bundle CRC mismatch")
        for name in names - {bundle}:
            require(z.read(name) == files[name], f"Installer component mismatch: {name}")
    return sums


def verify_release(entry, release, sums, files=None):
    tag = entry["tag"]
    require(release["tag_name"] == tag and release["prerelease"] and not release["draft"], "Existing release is not approved prerelease")
    ref = api(f"git/ref/tags/{tag}")
    require(ref["object"]["type"] == "commit" and ref["object"]["sha"] == entry["commit"], "Existing tag points to different object")
    assets = {a["name"]: a for a in release["assets"]}
    require(set(assets) == set(sums), "Unexpected release asset list")
    for name, expected in sums.items():
        require(assets[name].get("digest") == f"sha256:{expected}" and assets[name]["state"] == "uploaded",
                f"Uploaded release asset mismatch: {name}")
        if files is not None:
            require(assets[name]["size"] == len(files[name]), f"Uploaded release asset size mismatch: {name}")
    print(f"Verified prerelease {tag}: {release['html_url']}", flush=True)


def publish(entry):
    validate(entry)
    tag = entry["tag"]
    commit = entry["commit"]
    run_id = entry["run_id"]
    run = api(f"actions/runs/{run_id}")
    require(run["head_sha"] == commit and run["head_branch"] == BRANCH and run["workflow_id"] == WORKFLOW
            and run["status"] == "completed" and run["conclusion"] == "success" and run["event"] == "push",
            "Run is not the reviewed successful candidate build")
    # Never replace an existing release or tag, even if its assets differ.
    existing = [r for r in api("releases?per_page=100") if r["tag_name"] == tag]
    if existing:
        release = existing[0]
        ref = api(f"git/ref/tags/{tag}")
        require(ref["object"]["type"] == "commit" and ref["object"]["sha"] == commit
                and release["prerelease"] and not release["draft"], "Existing release or tag differs; refusing to replace")
        print(f"Already published {tag}; no changes made.", flush=True)
        return
    refs = subprocess.run(["git", "ls-remote", "--exit-code", "origin", f"refs/tags/{tag}"], cwd=ROOT,
                          capture_output=True, text=True)
    require(refs.returncode == 2, "Tag already exists or remote tag lookup failed")
    bundle_name = f"3n3.mcblend-{entry['mod']}-{entry['addon']}-candidate.zip"
    mod_name = f"mcblend-{entry['mod']}.jar"
    addon_name = f"worldbridge_importer-{entry['addon']}.zip"
    bundle = artifact(entry, "bundle", {bundle_name, "SHA256SUMS.txt"})
    components = artifact(entry, "components", {mod_name, addon_name, "SHA256SUMS.txt"})
    require(bundle["SHA256SUMS.txt"] == components["SHA256SUMS.txt"], "CI checksum files disagree")
    files = bundle | components
    sums = verify_files(entry, files)
    sums["SHA256SUMS.txt"] = digest(files["SHA256SUMS.txt"])
    with tempfile.TemporaryDirectory(prefix="mcblend-approved-release-") as temp:
        stage = Path(temp)
        for name, content in files.items():
            (stage / name).write_bytes(content)
        notes = stage / "notes.md"
        notes.write_text(
            f"**Experimental development candidate, not a stable release.**\n\n"
            f"Minecraft mod {entry['mod']} / Blender add-on {entry['addon']}.\n\n"
            f"{entry['notes']}\n\n"
            f"Use separate Minecraft/Blender test profiles.\n\n"
            f"Verified CI run: https://github.com/{REPO}/actions/runs/{run_id}\n"
            f"Source commit: {commit}\n", encoding="utf-8")
        subprocess.run(["gh", "release", "create", tag, *[str(stage / n) for n in sorted(files)],
                        "--repo", REPO, "--target", commit, "--title", f"3n3.mcblend {tag}",
                        "--notes-file", str(notes), "--prerelease", "--latest=false"], check=True, cwd=ROOT)
        verify_release(entry, api(f"releases/tags/{tag}"), sums, files)


def main():
    entries = json.loads(MANIFEST.read_text(encoding="utf-8"))
    require(len(entries) <= 30 and len({e["tag"] for e in entries}) == len(entries), "Invalid release manifest")
    for entry in entries:
        publish(entry)


if __name__ == "__main__":
    main()
