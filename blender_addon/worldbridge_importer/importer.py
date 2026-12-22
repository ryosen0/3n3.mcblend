"""Fast numpy/foreach_set importer for wbridge v1 exports."""

import time
from pathlib import Path

import bpy
import numpy as np

from .materials import create_materials
from .wbc import export_asset, read_manifest, read_wbc

BASIS = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]], dtype=np.float32)
DIRECTION_NORMALS = np.array([
    [0.0, 0.0, -1.0],   # 0 DOWN
    [0.0, 0.0, 1.0],    # 1 UP
    [0.0, 1.0, 0.0],    # 2 NORTH
    [0.0, -1.0, 0.0],   # 3 SOUTH
    [-1.0, 0.0, 0.0],   # 4 WEST
    [1.0, 0.0, 0.0],    # 5 EAST
], dtype=np.float32)


def _index_vertices(positions, colors, normals, emission, water):
    # UVs live on corners. Only identical vertex attributes can safely share a vertex:
    # distinct normals keep hard edges, tint/alpha and emission remain exact.
    loop_count = len(positions)
    sources, indices = [], []
    head = 0
    for start in range(0, loop_count, 65536):
        stop = min(loop_count, start + 65536)
        keys = np.column_stack((positions[start:stop], colors[start:stop], normals[start:stop],
                                emission[start:stop], water[start:stop])).astype(np.float32, copy=False)
        _, first, remap = np.unique(keys, axis=0, return_index=True, return_inverse=True)
        remap = remap.reshape(-1).astype(np.int32)
        # Some baked triangles have a duplicated corner. Keep distinct loop IDs within each face,
        # as Blender doesn't support repeated vertex indices in one polygon.
        faces = remap.reshape(-1, 4)
        duplicates = np.zeros(len(remap), dtype=bool).reshape(-1, 4)
        for corner in range(1, 4):
            duplicates[:,corner] = np.any(faces[:,:corner] == faces[:,corner,None], axis=1)
        extra = np.flatnonzero(duplicates.ravel())
        remap[extra] = np.arange(len(first), len(first)+len(extra), dtype=np.int32)
        src = np.concatenate((first, extra)) + start
        sources.append(src)
        indices.append(remap + head)
        head += len(src)
    if not sources: return np.empty(0,dtype=np.int32), np.empty(0,dtype=np.int32)
    return np.concatenate(sources), np.concatenate(indices)


def _mesh_from_quads(name, positions, uvs, colors, normals, material_index, materials, loop_material_index=None, emission=None, water=None):
    nv = len(positions)
    nq = nv // 4
    emission = np.asarray(emission, dtype=np.float32) if emission is not None else np.zeros(nv, dtype=np.float32)
    water = np.repeat(water, 4).astype(np.float32) if water is not None else np.zeros(nv, dtype=np.float32)
    source, indices = _index_vertices(positions, colors, normals, emission, water)
    mesh = bpy.data.meshes.new(name)
    mesh["wb_original_vertices"] = nv
    mesh.vertices.add(len(source))
    mesh.vertices.foreach_set("co", positions[source].ravel())
    mesh.loops.add(nv)
    mesh.loops.foreach_set("vertex_index", indices)
    mesh.polygons.add(nq)
    mesh.polygons.foreach_set("loop_start", np.arange(0, nv, 4, dtype=np.int32))
    mesh.polygons.foreach_set("loop_total", np.full(nq, 4, dtype=np.int32))
    idx = material_index if loop_material_index is None else loop_material_index
    mesh.polygons.foreach_set("material_index", idx.astype(np.int32))
    mesh.polygons.foreach_set("use_smooth", np.zeros(nq, dtype=bool))
    mesh.update(calc_edges=True)

    uv = uvs.copy()
    uv[:, 1] = 1.0 - uv[:, 1]
    uv_layer = mesh.uv_layers.new(name="UVMap")
    uv_layer.data.foreach_set("uv", uv.astype(np.float32).ravel())

    tint = mesh.color_attributes.new(name="Tint", type="FLOAT_COLOR", domain="POINT")
    tint.data.foreach_set("color", colors[source].astype(np.float32).ravel())

    em_attr = mesh.attributes.new(name="wb_emission", type="FLOAT", domain="POINT")
    em_attr.data.foreach_set("value", emission[source].ravel())

    if np.any(water):
        water_attr = mesh.attributes.new(name="wb_water", type="FLOAT", domain="POINT")
        water_attr.data.foreach_set("value", water[source])
        mesh["wb_has_water"] = True

    mesh.normals_split_custom_set_from_vertices(normals[source].astype(np.float32))

    for mat in materials:
        mesh.materials.append(mat)
    return mesh


def _prepare_arrays(data, scale, chunk_origin=None, world_relative=False, grass_overlays=None):
    pos = data["positions"].copy()
    if chunk_origin is not None:
        pos += np.asarray(chunk_origin, dtype=np.float32)
    if world_relative:
        pos = (pos @ BASIS.T) * scale
    else:
        pos = (pos @ BASIS.T) * scale
    uv = data["uvs"]
    col = data["colors"]
    direction = data["direction"]
    normals = np.repeat(DIRECTION_NORMALS[direction], 4, axis=0)
    # Minecraft's alpha-discard grass overlay shares exactly the same plane as the opaque side.
    # In Cycles a transparent overlay hit can skip both faces at once unless we separate them.
    if grass_overlays is not None and grass_overlays.size:
        overlay = np.repeat(np.isin(data["sprite"], grass_overlays), 4)
        pos[overlay] += normals[overlay] * (0.0015 * scale)
    emission = np.repeat(data["emission"].astype(np.float32) / 15.0, 4, axis=0)
    return pos, uv, col, normals, data["material"], emission


def add_chunk_object(manifest_path, manifest, ch, scale, offset, materials, target, water_sprites=None, grass_overlays=None):
    """Use exactly the existing WBC arrays and terrain shader slots, no UV rebaking."""
    base=Path(manifest_path).parent
    cx,cy,cz=(int(ch[k]) for k in ('cx','cy','cz'))
    data=read_wbc(export_asset(base,ch['file']))
    if data['quad_count']!=ch['quads']:
        raise ValueError(f"Manifest chunk count mismatch: {ch['file']}")
    sprites=manifest.get('sprites',[])
    water=water_sprites if water_sprites is not None else np.asarray([i for i,n in enumerate(sprites) if n in ('minecraft:block/water_still','minecraft:block/water_flow','minecraft:block/water_overlay')],np.uint16)
    grass=grass_overlays if grass_overlays is not None else np.asarray([i for i,n in enumerate(sprites) if n=='minecraft:block/grass_block_side_overlay'],np.uint16)
    pos,uv,col,normals,mat,emission=_prepare_arrays(data,scale,grass_overlays=grass)
    mesh=_mesh_from_quads(f"WB {base.name} {cx}_{cy}_{cz}",pos,uv,col,normals,mat,materials,emission=emission,water=np.isin(data['sprite'],water))
    obj=bpy.data.objects.new(f'chunk_{cx}_{cy}_{cz}',mesh)
    origin=np.array([cx*16.0,cy*16.0,cz*16.0],dtype=np.float32)
    obj.location=tuple(((origin@BASIS.T)*scale+offset).tolist())
    obj['wb_format_version']=int(manifest.get('version',1))
    obj['wb_source']=manifest.get('source','');obj['wb_manifest']=str(manifest_path)
    obj['wb_cx']=cx;obj['wb_cy']=cy;obj['wb_cz']=cz
    if 'wb_lod_tier' in target:obj['wb_lod']=target['wb_lod_tier']
    target.objects.link(obj)
    return obj


def import_manifest(manifest_path, scale=1.0, offset=(0.0, 0.0, 0.0), mode="CHUNKS", emissive_strength=3.0, pack_atlas=False,
                    group_lods=False, included_sections=None):
    from .render_copy_state import require_editable
    require_editable(bpy.context.scene)
    t0 = time.perf_counter()
    manifest_path = Path(manifest_path).resolve()
    base = manifest_path.parent
    manifest = read_manifest(manifest_path)
    export_name = base.name
    atlas_path = export_asset(base, manifest.get("atlas", {}).get("file", "atlas.png"))
    atlas_image = bpy.data.images.load(str(atlas_path), check_existing=not pack_atlas)
    atlas_image.colorspace_settings.name = "sRGB"
    if pack_atlas:
        atlas_image.pack()

    scene = bpy.context.scene
    collection = bpy.data.collections.new(export_name)
    scene.collection.children.link(collection)
    collection["wb_manifest"] = str(manifest_path)
    collection["wb_format_version"] = int(manifest.get("version", 1))
    collection["wb_source"] = manifest.get("source", "")

    materials = create_materials(manifest, atlas_image, export_name, emissive_strength=emissive_strength)
    offset = np.asarray(offset, dtype=np.float32)
    scale = float(scale)
    source = manifest.get("source", "")
    version = int(manifest.get("version", 1))
    chunks = manifest.get("chunks", [])
    from .region_stream import key, manifest_digest,preview_index,add_proxy_object,preview_group,_update_proxy_count
    collection["wb_region_manifest_sha256"]=manifest_digest(manifest_path)
    collection["wb_region_source_sections"]=len(chunks)
    collection["wb_mesh_mode"]=mode
    for i, material in enumerate(materials): collection[f"wb_region_material_{i}"]=material
    proxy_rows=[]
    if included_sections is not None:
        included_cols={(k[0],k[2]) for k in included_sections}
        proxy_rows=[row for k,row in preview_index(manifest).items() if (k[0],k[2]) not in included_cols]
        chunks=[c for c in chunks if key(c) in included_sections]
    collection["wb_region_loaded_sections"]=len(chunks)
    water_sprites = np.asarray([i for i,n in enumerate(manifest.get("sprites", []))
                                if n in ("minecraft:block/water_still", "minecraft:block/water_flow", "minecraft:block/water_overlay")],
                               dtype=np.uint16)
    grass_overlays = np.asarray([i for i,n in enumerate(manifest.get("sprites", []))
                                 if n=="minecraft:block/grass_block_side_overlay"], dtype=np.uint16)
    def is_water(data):
        return np.isin(data["sprite"], water_sprites) if water_sprites.size else np.zeros(data["quad_count"],dtype=bool)
    total_quads = 0
    objects = []
    coverage = manifest.get("terrain_coverage")
    from .horizon import cache_coverage
    cache_coverage(collection, manifest)
    terrain_groups = {}
    if isinstance(coverage, dict) and coverage.get("mode") == "loaded_chunk_lod":
        for key in ("radius_chunks", "requested_columns", "loaded_columns", "captured_columns",
                    "unloaded_columns", "budget_omitted_columns", "lost_columns", "y_min", "y_max", "surface_omitted_sections"):
            if type(coverage.get(key)) is int:
                collection[f"wb_coverage_{key}"] = coverage[key]
        collection["wb_vertical_capture_mode"]=coverage.get("vertical_capture_mode","full" if coverage.get("full_height_geometry") else "legacy")
        if group_lods:
            # Trust explicit emitted tier metadata, not world distance or player position.
            for ch in chunks:
                tier = ch.get("lod")
                stride = ch.get("sample_stride")
                if type(tier) is not int or tier < 0 or type(stride) is not int or stride < 1:
                    continue
                key = (tier, stride)
                if key not in terrain_groups:
                    group = bpy.data.collections.new(f"LOD {tier} | {stride} block grid")
                    collection.children.link(group)
                    group["wb_lod_tier"] = tier
                    group["wb_lod_stride"] = stride
                    terrain_groups[key] = group

    def group_for(ch):
        return terrain_groups.get((ch.get("lod"), ch.get("sample_stride")), collection)

    if mode == "MATERIALS":
        per_material = {}
        for ch in chunks:
            data = read_wbc(export_asset(base, ch["file"]))
            if data["quad_count"] != ch["quads"]:
                raise ValueError(f"Manifest chunk count mismatch: {ch['file']}")
            origin = (ch["cx"] * 16, ch["cy"] * 16, ch["cz"] * 16)
            pos, uv, col, normals, mat, emission = _prepare_arrays(data, scale, origin, world_relative=True, grass_overlays=grass_overlays)
            total_quads += data["quad_count"]
            water = is_water(data)
            for m in range(len(materials)):
                sel = mat == m
                if not np.any(sel):
                    continue
                qsel = np.repeat(sel, 4)
                group = group_for(ch)
                bucket = per_material.setdefault((group.name, m),
                                                 {"pos": [], "uv": [], "col": [], "nrm": [], "emi": [], "water": [], "n": 0})
                bucket["n"] += 1
                bucket["pos"].append((pos[qsel] + offset).astype(np.float32))
                bucket["uv"].append(uv[qsel])
                bucket["col"].append(col[qsel])
                bucket["nrm"].append(normals[qsel])
                bucket["emi"].append(emission[qsel])
                bucket["water"].append(water[sel])
        for (group_name, m), bucket in per_material.items():
            if not bucket["pos"]:
                continue
            pos = np.concatenate(bucket["pos"], axis=0)
            uv = np.concatenate(bucket["uv"], axis=0)
            col = np.concatenate(bucket["col"], axis=0)
            nrm = np.concatenate(bucket["nrm"], axis=0)
            emission = np.concatenate(bucket["emi"], axis=0)
            nq = len(pos) // 4
            mat_name = manifest["materials"][m].get("name", f"material_{m}")
            mesh = _mesh_from_quads(f"WB {export_name} {mat_name}", pos, uv, col, nrm, None, [materials[m]],
                                    loop_material_index=np.zeros(nq, dtype=np.int32), emission=emission,
                                    water=np.concatenate(bucket["water"]))
            obj = bpy.data.objects.new(f"{export_name}_{mat_name}", mesh)
            obj.location = (0.0, 0.0, 0.0)
            obj["wb_format_version"] = version
            obj["wb_source"] = source
            obj["wb_manifest"] = str(manifest_path)
            obj["wb_merged_material"] = mat_name
            obj["wb_chunks"] = bucket["n"]
            target = bpy.data.collections[group_name]
            if target != collection:
                obj["wb_lod"] = target["wb_lod_tier"]
            target.objects.link(obj)
            objects.append(obj)
    else:
        for ch in chunks:
            obj=add_chunk_object(manifest_path,manifest,ch,scale,offset,materials,group_for(ch),water_sprites,grass_overlays)
            objects.append(obj)
            total_quads+=ch['quads']

    if proxy_rows:
        target=preview_group(collection)
        for row in proxy_rows:
            obj=add_proxy_object(manifest_path,manifest,row,scale,offset,materials,target)
            objects.append(obj)
        _update_proxy_count(collection)
    elapsed = time.perf_counter() - t0
    print(f"WorldBridge: imported {len(objects)} objects, {total_quads} quads, mode={mode}, "
          f"scale={scale}, {elapsed:.2f}s from {manifest_path}")
    return {"objects": len(objects), "quads": total_quads, "seconds": elapsed, "collection": collection.name}

