#!/usr/bin/env python3
"""Read-only validator for a 3n3.mcblend export. Uses Python's standard library."""
import argparse
import json
import math
from pathlib import Path
import struct
import sys
import zlib

HEADER = struct.Struct("<4sHHIIII")
PNG = b"\x89PNG\r\n\x1a\n"
MAX_QUADS_PER_SECTION = 98_304


def require(ok, message):
    if not ok:
        raise ValueError(message)


def asset(root, name):
    rel = Path(name)
    require(not rel.is_absolute() and not rel.drive and ".." not in rel.parts,
            f"Asset is not relative: {name}")
    file = (root / rel).resolve()
    require(file.is_relative_to(root) and file.is_file(), f"Missing export asset: {name}")
    return file


def obj(file):
    data = json.loads(file.read_text(encoding="utf-8-sig"))
    require(isinstance(data, dict), f"{file.name}: expected a JSON object")
    return data


def png_dimensions(file):
    with file.open("rb") as fp:
        data = fp.read(24)
    require(len(data) == 24 and data[:8] == PNG and data[8:16] == b"\0\0\0\rIHDR",
            f"{file.name}: invalid PNG header")
    return struct.unpack(">II", data[16:])


def validate_camera(file, manifest):
    camera = obj(file)
    require(camera.get("format") == "wbridge-camera" and camera.get("version") == 1,
            f"{file.name}: unsupported format")
    shot, take = manifest.get("shot_id"), camera.get("shot_id")
    require(shot == take, f"{file.name}: shot_id does not match the manifest")
    source = camera.get("source")
    require(not (source and manifest.get("source") and source != manifest["source"]),
            f"{file.name}: geometry and camera come from different sources")
    frames = camera.get("frames")
    require(isinstance(frames, list) and frames and camera.get("frame_count", len(frames)) == len(frames),
            f"{file.name}: missing frames or inconsistent frame count")
    fps = float(camera.get("fps", 30))
    require(math.isfinite(fps) and 1 <= fps <= 240, f"{file.name}: invalid FPS")
    attrs = ("x", "y", "z", "yaw", "pitch", "fov")
    for number, frame in enumerate(frames):
        require(isinstance(frame, dict) and frame.get("frame", number) == number,
                f"{file.name}: invalid frame {number}")
        require(all(math.isfinite(float(frame[k])) for k in attrs) and 0 < float(frame["fov"]) < 180,
                f"{file.name}: invalid pose at frame {number}")
        require(math.isfinite(float(frame.get("roll", 0))), f"{file.name}: invalid roll at frame {number}")
    return {"file": file.name, "frames": len(frames), "fps": fps,
            "seconds": len(frames) / fps, "mode": camera.get("mode"),
            "tag_matches": bool(shot and shot == take)}


def chunk_count(file, expected):
    with file.open("rb") as fp:
        raw = fp.read(HEADER.size)
        require(len(raw) == HEADER.size, f"{file.name}: truncated chunk header")
        magic, version, reserved, count, m0, m1, m2 = HEADER.unpack(raw)
        require(magic == b"WBC1" and version in (1, 2),
                f"{file.name}: unsupported chunk version")
        require(count == expected == m0 + m1 + m2 and 0 <= count <= MAX_QUADS_PER_SECTION,
                f"{file.name}: invalid geometry count")
        expected_bytes = count * (101 if version == 1 else 102)
        inflater = zlib.decompressobj()
        packed = fp.read(expected_bytes + 65_536)
        require(not fp.read(1), f"{file.name}: excess compressed bytes")
        data = inflater.decompress(packed, expected_bytes + 1)
        require(inflater.eof and not inflater.unused_data and len(data) == expected_bytes,
                f"{file.name}: incomplete or invalid compressed geometry")
    return count


def inspect(path):
    if path.is_dir():
        path = path / "manifest.json"
    path = path.resolve()
    manifest = obj(path)
    require(manifest.get("format") == "wbridge" and float(manifest.get("version", 0)) in (1, 1.1),
            "Unsupported manifest format")
    atlas = manifest.get("atlas", {})
    dimensions = png_dimensions(asset(path.parent, atlas.get("file", "atlas.png")))
    require(dimensions == (atlas.get("width", dimensions[0]), atlas.get("height", dimensions[1])),
            "Atlas dimensions differ from manifest")
    quads, seen = 0, set()
    for entry in manifest["chunks"]:
        coords = tuple(entry[k] for k in ("cx", "cy", "cz"))
        require(coords not in seen, f"Duplicate chunk section: {coords}")
        seen.add(coords)
        quads += chunk_count(asset(path.parent, entry["file"]), entry["quads"])
    require(quads == manifest.get("stats", {}).get("quads_total", quads), "Incorrect total quad count")
    warnings, camera_errors, takes = [], [], []
    skipped = len(manifest.get("skipped_sections", []))
    if skipped:
        warnings.append(f"{skipped} unloaded chunk sections were not exported")
    for p in sorted(path.parent.glob("camera*.json")):
        try:
            take = validate_camera(asset(path.parent, p.name), manifest)
            takes.append(take)
        except (OSError, ValueError, TypeError, KeyError) as err:
            camera_errors.append(str(err))
    return {"ok": not camera_errors, "manifest": str(path), "minecraft": manifest.get("minecraft_version"),
            "source": manifest.get("source"), "world_tick": manifest.get("world_tick"),
            "sections": len(seen), "quads": quads, "atlas": dimensions, "takes": takes,
            "warnings": warnings, "errors": camera_errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="export folder or its manifest.json")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    args = parser.parse_args()
    try:
        report = inspect(args.export)
    except (OSError, ValueError, TypeError, KeyError, struct.error, zlib.error, OverflowError) as err:
        report = {"ok": False, "errors": [str(err)]}
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        if "sections" in report:
            print(f"{report['source']} | {report['sections']:,} sections | {report['quads']:,} quads")
            for take in report["takes"]:
                print(f"{take['file']}: {take['frames']:,} frames at {take['fps']:g} fps")
            for warning in report["warnings"]:
                print("WARNING:", warning)
        for error in report.get("errors", []):
            print("ERROR:", error, file=sys.stderr)
        if report["ok"]:
            print("OK")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

