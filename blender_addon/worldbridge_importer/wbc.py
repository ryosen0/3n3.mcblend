"""wbridge file readers: manifest.json and .wbc chunk payloads (v1.0 and v1.1)."""

import json
import struct
import zlib
from pathlib import Path

import numpy as np


WBC_MAGIC = b"WBC1"
WBC_HEADER = struct.Struct("<4sHHIIII")


def read_manifest(manifest_path):
    manifest_path = Path(manifest_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    try:
        version = float(data.get("version", 0))
    except (TypeError, ValueError):
        version = 0.0
    if data.get("format") != "wbridge" or version not in (1.0, 1.1):
        raise ValueError(f"Unsupported WorldBridge manifest: format={data.get('format')} version={data.get('version')}")
    return data


def export_asset(base, name):
    rel = Path(name)
    if rel.is_absolute() or rel.drive or ".." in rel.parts:
        raise ValueError(f"Asset must be relative to the export folder: {name}")
    path = (base / rel).resolve()
    if not path.is_relative_to(base.resolve()) or not path.is_file():
        raise ValueError(f"Missing asset or asset outside the export folder: {name}")
    return path


def read_wbc(path):
    raw = Path(path).read_bytes()
    if len(raw) < WBC_HEADER.size:
        raise ValueError(f"{path}: file too small for .wbc header")
    magic, version, reserved, quad_count, n0, n1, n2 = WBC_HEADER.unpack_from(raw, 0)
    if magic != WBC_MAGIC or version not in (1, 2):
        raise ValueError(f"{path}: bad .wbc magic/version {magic!r}/{version}")
    if n0 + n1 + n2 != quad_count:
        raise ValueError(f"{path}: material quad counts do not sum to quad_count")
    meta_per_quad = 5 if version == 1 else 6
    if quad_count > 98_304:  # defensive cap, well above typical sections
        raise ValueError(f"{path}: implausible section size ({quad_count} quads)")
    expected = quad_count * (96 + meta_per_quad)
    inflater = zlib.decompressobj()
    try:
        payload = inflater.decompress(raw[WBC_HEADER.size:], expected + 1)
    except zlib.error as exc:
        raise ValueError(f"{path}: corrupt compressed chunk") from exc
    if not inflater.eof or inflater.unused_data or len(payload) != expected:
        raise ValueError(f"{path}: invalid compressed payload size")
    nv = quad_count * 4
    pos_bytes = quad_count * 48
    uv_bytes = quad_count * 32
    col_bytes = quad_count * 16
    meta_bytes = quad_count * meta_per_quad
    if len(payload) != pos_bytes + uv_bytes + col_bytes + meta_bytes:
        raise ValueError(f"{path}: decompressed size {len(payload)} != expected {pos_bytes + uv_bytes + col_bytes + meta_bytes}")

    positions = np.frombuffer(payload, dtype="<f4", count=nv * 3, offset=0).reshape(nv, 3).astype(np.float32, copy=True)
    offset = pos_bytes
    uvs = np.frombuffer(payload, dtype="<f4", count=nv * 2, offset=offset).reshape(nv, 2).astype(np.float32, copy=True)
    offset += uv_bytes
    colors = np.frombuffer(payload, dtype=np.uint8, count=nv * 4, offset=offset).reshape(nv, 4).astype(np.float32, copy=True)
    offset += col_bytes
    meta = np.frombuffer(payload, dtype=np.uint8, count=meta_bytes, offset=offset).reshape(quad_count, meta_per_quad)
    material = meta[:, 0].astype(np.uint16) | (meta[:, 1].astype(np.uint16) << 8)
    sprite = meta[:, 2].astype(np.uint16) | (meta[:, 3].astype(np.uint16) << 8)
    direction = meta[:, 4].astype(np.uint8)
    if version >= 2:
        emission = meta[:, 5].astype(np.uint8)
    else:
        emission = np.zeros(quad_count, dtype=np.uint8)
    if direction.size and direction.max() >= 6:
        raise ValueError(f"{path}: invalid normal direction")
    if not np.all(np.isfinite(positions)) or not np.all(np.isfinite(uvs)):
        raise ValueError(f"{path}: non-finite vertex or UV")
    if tuple(np.count_nonzero(material == i) for i in range(3)) != (n0, n1, n2):
        raise ValueError(f"{path}: material entries do not match the header")
    return {
        "positions": positions,
        "uvs": uvs,
        "colors": colors / 255.0,
        "material": material,
        "sprite": sprite,
        "direction": direction,
        "emission": emission,
        "header_version": version,
        "material_counts": (n0, n1, n2),
        "quad_count": quad_count,
    }
