"""Load and pack an exported Minecraft skin without accessing external files."""
import struct

import bpy

from .wbc import export_asset


def skin_materials(source, spec, cache):
    if not isinstance(spec, dict) or spec.get("model") not in {"classic", "slim"}:
        raise ValueError("Invalid skin descriptor")
    path = export_asset(source.parent, spec["file"])
    if path.suffix.lower() != ".png" or path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Invalid skin PNG")
    if path not in cache:
        with path.open("rb") as f:
            header = f.read(24)
        if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            raise ValueError("Invalid skin PNG header")
        width, height = struct.unpack(">II", header[16:24])
        if width != height or not 64 <= width <= 512 or width % 64:
            raise ValueError("Skin must have a square 64-grid atlas")
        image = bpy.data.images.load(str(path), check_existing=False)
        try:
            image.pack()
        except (OSError, RuntimeError):
            bpy.data.images.remove(image, do_unlink=True)
            raise
        pair = []
        for overlay in (False, True):
            mat = bpy.data.materials.new(f"MCBlend Skin | {path.stem}" + (" Outfit" if overlay else ""))
            mat.use_nodes = True
            nodes = mat.node_tree.nodes
            tex = nodes.new("ShaderNodeTexImage")
            tex.image = image
            tex.interpolation = "Closest"
            tex.extension = "CLIP"
            tex.location = (-300, 180)
            bsdf = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
            bsdf.inputs["Roughness"].default_value = 0.8
            mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
            if overlay:
                mat.node_tree.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
            pair.append(mat)
        cache[path] = tuple(pair)
    return spec["model"], cache[path]


def skin_uv(mesh, uv_origin, dimensions):
    # 64x64 skin box net, documented by skinview3d's public model implementation.
    x, y = uv_origin
    w, h, d = dimensions
    strip = y + d
    maps = (
        (x + d + w, y, x + d + 2*w, strip),           # floor
        (x + d, y, x + d + w, strip),                # top
        (x + d, strip, x + d + w, strip + h),        # front
        (x + d + w, strip, x + 2*d + w, strip + h),  # positive x
        (x + 2*d + w, strip, x + 2*d + 2*w, strip + h), # back
        (x, strip, x + d, strip + h),                # negative x
    )
    uv = mesh.uv_layers.new(name="Skin UV")
    for face, (x0, y0, x1, y1) in zip(mesh.polygons, maps):
        corners = [(x0/64, 1-y1/64), (x1/64, 1-y1/64), (x1/64, 1-y0/64), (x0/64, 1-y0/64)]
        if face.index == 0:
            corners = [corners[i] for i in (0, 3, 2, 1)]
        for idx, value in zip(face.loop_indices, corners):
            uv.data[idx].uv = value

