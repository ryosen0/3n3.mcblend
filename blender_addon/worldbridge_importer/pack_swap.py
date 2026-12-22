"""Non-destructive Java resource-pack swaps for an imported Minecraft atlas."""
from collections import Counter
import json
from pathlib import Path, PurePosixPath
import re
import struct
import tempfile
import zipfile
import zlib

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

MAX_ATLAS_PIXELS = 4096 * 4096
MAX_TEXTURE_PIXELS = 4096 * 4096
MAX_MEMBER = 8 * 1024 * 1024
MAX_TEXTURE_BYTES = 192 * 1024 * 1024
MAX_ANIMATIONS = 64
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
SPRITE_NAME = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+\Z")
# Old Java packs moved textures/blocks -> textures/block and renamed these blocks.
LEGACY_BLOCK = {
    "grass_block_top": "grass_top", "grass_block_side": "grass_side",
    "grass_block_side_overlay": "grass_side_overlay", "podzol_top": "dirt_podzol_top",
    "podzol_side": "dirt_podzol_side", "oak_planks": "planks_oak", "oak_log": "log_oak",
    "oak_log_top": "log_oak_top", "oak_leaves": "leaves_oak", "birch_planks": "planks_birch",
    "birch_log": "log_birch", "birch_log_top": "log_birch_top", "birch_leaves": "leaves_birch",
    "spruce_planks": "planks_spruce", "spruce_log": "log_spruce",
    "spruce_log_top": "log_spruce_top", "spruce_leaves": "leaves_spruce",
    "sandstone": "sandstone_normal", "bricks": "brick",
}

# Classic Java terrain.png (16x16 tiles), visually checked against vanilla Java
# 1.4.7. Only clearly identifiable common static tiles are mapped; modern blocks
# without a historic equivalent remain unchanged. Opt-in avoids guessing MCPE layouts.
CLASSIC_TILES = {
    "grass_block_top": (0,0), "stone": (1,0), "dirt": (2,0),
    "grass_block_side": (3,0), "oak_planks": (4,0),
    "smooth_stone_slab_side": (5,0), "smooth_stone": (6,0),
    "bricks": (7,0), "tnt_side": (8,0), "tnt_top": (9,0), "tnt_bottom": (10,0),
    "cobweb": (11,0), "poppy": (12,0), "dandelion": (13,0), "oak_sapling": (15,0),
    "cobblestone": (0,1), "bedrock": (1,1), "sand": (2,1), "gravel": (3,1),
    "oak_log": (4,1), "oak_log_top": (5,1), "iron_block": (6,1),
    "gold_block": (7,1), "diamond_block": (8,1), "emerald_block": (9,1),
    "red_mushroom": (12,1), "brown_mushroom": (13,1), "jungle_sapling": (14,1),
    "gold_ore": (0,2), "iron_ore": (1,2), "coal_ore": (2,2),
    "bookshelf": (3,2), "mossy_cobblestone": (4,2), "obsidian": (5,2),
    "grass_block_side_overlay": (6,2), "crafting_table_top": (11,2),
    "furnace_front": (12,2), "furnace_side": (13,2), "dispenser_front": (14,2),
    "sponge": (0,3), "glass": (1,3), "diamond_ore": (2,3), "redstone_ore": (3,3),
    "oak_leaves": (4,3), "stone_bricks": (6,3), "dead_bush": (7,3),
    "crafting_table_side": (11,3), "crafting_table_front": (12,3),
    "furnace_front_on": (13,3), "furnace_top": (14,3),
    "white_wool": (0,4), "snow": (2,4), "ice": (3,4),
    "grass_block_snow": (4,4), "cactus_top": (5,4), "cactus_side": (6,4),
    "clay": (8,4), "sugar_cane": (9,4), "jukebox_side": (10,4), "jukebox_top": (11,4),
    "lily_pad": (12,4), "ladder": (3,5), "farmland": (7,5), "farmland_moist": (6,5),
    "oak_door_top": (1,5), "iron_door_top": (2,5), "oak_trapdoor": (4,5),
    "torch": (0,6), "oak_door_bottom": (1,6), "iron_door_bottom": (2,6),
    "redstone_torch": (3,6), "mossy_stone_bricks": (4,6), "cracked_stone_bricks": (5,6),
    "pumpkin_top": (6,6), "netherrack": (7,6), "soul_sand": (8,6), "glowstone": (9,6),
    "spruce_log": (4,7), "birch_log": (5,7), "pumpkin_side": (6,7),
    "carved_pumpkin": (7,7), "jack_o_lantern": (8,7), "melon_side": (8,8), "melon_top": (9,8),
    "lapis_block": (0,9), "red_wool": (1,8), "pink_wool": (2,8),
    "green_wool": (1,9), "lime_wool": (2,9), "lapis_ore": (0,10), "emerald_ore": (11,10),
    "sandstone": (0,12), "purple_wool": (1,12), "magenta_wool": (2,12),
    "spruce_planks": (6,12), "jungle_planks": (7,12), "birch_planks": (6,13),
    "end_stone": (15,10), "nether_bricks": (0,14), "sandstone_top": (0,11),
    "sandstone_bottom": (0,13),
}


def _classic_sheet(archive, temp):
    found = []
    for entry in archive.infolist():
        name = entry.filename.lower()
        parts = name.split("/")
        if (entry.is_dir() or "\\" in name or name.startswith("/") or
            any(p in {"", ".", "..", "__macosx"} or ":" in p for p in parts)):
            continue
        if len(parts) <= 2 and parts[-1] == "terrain.png":
            found.append(entry)
    root = [e for e in found if "/" not in e.filename]
    found = root or found
    if len(found) != 1 or found[0].file_size > MAX_MEMBER:
        raise ValueError("Classic format requires one terrain.png at the ZIP root (or inside one folder)")
    data = archive.read(found[0]); w, h = _png_size(data)
    if w != h or w < 256 or w % 16:
        raise ValueError("Classic terrain.png must be square, at least 256 pixels and divisible into 16 × 16 tiles")
    temp.write_bytes(data)
    image = bpy.data.images.load(str(temp), check_existing=False)
    try:
        if tuple(image.size) != (w,h):
            raise ValueError("Classic terrain.png could not be decoded")
        return _pixels(image), w//16
    finally:
        bpy.data.images.remove(image, do_unlink=True)


def _sheet_patch(sheet, tile, rect, target_w, target_h):
    col,row=rect
    x=col*tile+((2*np.arange(target_w)+1)*tile//(2*target_w))
    y=sheet.shape[0]-(row+1)*tile+((2*np.arange(target_h)+1)*tile//(2*target_h))
    return sheet[y[:,None],x[None,:]], tile>target_w or tile>target_h


def _terrain_meshes(shot):
    manifest = shot.get("wb_manifest")
    return [obj for obj in shot.all_objects if obj.type == "MESH" and obj.get("wb_manifest") == manifest]


def _images(tree, seen=None):
    if not tree:
        return
    if seen is None:
        seen = set()
    key = tree.as_pointer()
    if key in seen:
        return
    seen.add(key)
    for node in tree.nodes:
        if node.type == "TEX_IMAGE" and node.image:
            yield node.image
        elif node.type == "GROUP" and node.node_tree:
            yield from _images(node.node_tree, seen)


def _find_source(shot, atlas_path):
    found = {}
    seen = set()
    for obj in _terrain_meshes(shot):
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or mat.as_pointer() in seen:
                continue
            seen.add(mat.as_pointer())
            for img in _images(mat.node_tree):
                if not img.filepath:
                    continue
                try:
                    path = Path(bpy.path.abspath(img.filepath, library=img.library)).resolve()
                except (OSError, ValueError):
                    continue
                if path == atlas_path:
                    found[img.as_pointer()] = img
    if len(found) != 1:
        raise ValueError("Cannot identify one intact atlas. Re-import the shot with the current add-on.")
    return next(iter(found.values()))


def cache_atlas_metadata(shot, manifest, atlas_path):
    """Keep immutable source reference and exact sprite rectangles with the Blend."""
    atlas = manifest.get("atlas", {})
    rects = atlas.get("sprite_rects")
    if not isinstance(rects, dict) or not rects:
        return False
    # Export validation is strict on apply; metadata validation never blocks a terrain import.
    if len(rects) > 32768:
        return False
    try:
        image = _find_source(shot, Path(atlas_path).resolve())
    except (OSError, ValueError):
        return False
    shot["wb_sprite_rects"] = json.dumps(rects, separators=(",", ":"), ensure_ascii=True)
    shot["wb_atlas_source"] = image
    if image.packed_file:
        shot["wb_base_atlas"] = image
    return True


def _content_rects(shot, source):
    """Recover padded v1.0 sprite origins using full-quad UV bounds, even offline."""
    raw=json.loads(shot["wb_sprite_rects"])
    width,height=source.size
    rects=_valid_rects(raw,width,height)
    pad=shot.get("wb_verified_atlas_padding")
    if pad is None:
        # Match exact full tiles only. Cropped faces and fluid quads cannot vote.
        observed=set()
        budget=200000
        for obj in _terrain_meshes(shot):
            uv=obj.data.uv_layers.get("UVMap")
            count=len(obj.data.loops)
            if not uv or not count or count%4 or count>budget*4:continue
            data=np.empty(count*2,np.float32)
            uv.data.foreach_get("uv",data)
            corners=data.reshape(-1,4,2)*[width,-height]+[0,height]
            lo=corners.min(axis=1);hi=corners.max(axis=1)
            bounds=np.column_stack((lo,hi-lo))
            exact=np.abs(bounds-np.rint(bounds)).max(axis=1)<0.2
            observed.update(map(tuple,np.rint(bounds[exact]).astype(int)))
            budget-=count//4
            if len(observed)>=96 or budget<=0:break
        votes={p:sum((x+p,y+p,w,h) in observed for x,y,w,h in rects.values())
               for p in (0,1,2,4,8,16,32,64)}
        pad=max(votes,key=votes.get)
        if votes[pad]<2 or votes[pad]<=2*votes[0]:pad=0
        if any(x+pad+w>width or y+pad+h>height for x,y,w,h in rects.values()):pad=0
        if pad:shot["wb_verified_atlas_padding"]=pad
    if not pad:return raw
    return {name:[x+pad,y+pad,w,h] for name,(x,y,w,h) in rects.items()}


def _get_rects_and_source(shot):
    source = shot.get("wb_atlas_source")
    if source and shot.get("wb_sprite_rects"):
        return _content_rects(shot,source), source
    from .wbc import export_asset, read_manifest

    manifest_path = Path(shot["wb_manifest"])
    try:
        manifest = read_manifest(manifest_path)
    except FileNotFoundError as exc:
        raise ValueError("Original export is offline and this Blend has no saved sprite map") from exc
    atlas = manifest.get("atlas", {})
    if not atlas.get("sprite_rects"):
        raise ValueError("This export has no sprite map. Re-export it from Minecraft with the current mod.")
    atlas_path = export_asset(manifest_path.parent, atlas.get("file", "atlas.png"))
    if not cache_atlas_metadata(shot, manifest, atlas_path):
        raise ValueError("Could not identify the original atlas or validate the sprite map")
    return _content_rects(shot,shot["wb_atlas_source"]), shot["wb_atlas_source"]


def _valid_rects(raw, width, height):
    result = {}
    if not isinstance(raw, dict) or not raw or len(raw) > 32768:
        raise ValueError("Invalid or oversized sprite map")
    for name, rect in raw.items():
        if not isinstance(name, str) or not SPRITE_NAME.fullmatch(name):
            raise ValueError("Invalid resource ID in sprite map")
        if ".." in PurePosixPath(name.replace(":", "/")).parts:
            raise ValueError("Unsafe resource ID in sprite map")
        if not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect):
            raise ValueError(f"{name}: invalid sprite rectangle")
        x, y, w, h = rect
        if w < 1 or h < 1 or x < 0 or y < 0 or x+w > width or y+h > height:
            raise ValueError(f"{name}: sprite rectangle is outside the atlas")
        result[name] = tuple(rect)
    return result


def _candidates(resource_id):
    namespace, name = resource_id.split(":", 1)
    sub, _, leaf = name.partition("/")
    start = f"assets/{namespace}/textures/"
    yield f"{start}{name}.png"
    if sub == "block" and leaf:
        yield f"{start}blocks/{leaf}.png"
        if namespace == "minecraft":
            yield f"textures/blocks/{leaf}.png"
        if namespace == "minecraft" and leaf in LEGACY_BLOCK:
            legacy = LEGACY_BLOCK[leaf]
            yield f"{start}blocks/{legacy}.png"
            yield f"{start}block/{legacy}.png"
            yield f"textures/blocks/{legacy}.png"


def _entries(archive, wanted):
    values = {}
    priorities = {}
    all_entries = archive.infolist()
    if len(all_entries) > 100_000:
        raise ValueError("Too many entries in resource-pack ZIP")
    for entry in all_entries:
        name = entry.filename
        if entry.is_dir() or not name or "\\" in name or name.startswith("/"):
            continue
        parts = name.lower().split("/")
        if any(p in {"", ".", "..", "__macosx"} or ":" in p for p in parts):
            continue
        priority, target = 0, name.lower()
        if parts[0] not in ("assets", "textures") and len(parts)>1 and parts[1] in ("assets", "textures"):
            priority, target = 1, "/".join(parts[1:])
        if target not in wanted:
            continue
        if target not in priorities or priority < priorities[target]:
            values[target], priorities[target] = entry, priority
        elif priority == priorities[target]:
            values[target] = None  # Contradictory duplicate, never guess which folder is intended.
    return values


def _png_size(blob):
    if len(blob) < 33 or blob[:8] != PNG_MAGIC or blob[12:16] != b"IHDR":
        raise ValueError("Not a PNG")
    w, h = struct.unpack_from(">II", blob, 16)
    if w < 1 or h < 1 or max(w, h) > 16384 or w*h > MAX_TEXTURE_PIXELS:
        raise ValueError("PNG too large")
    return w, h


def _pixels(image):
    w, h = image.size
    result = np.empty(w*h*4, dtype=np.float32)
    image.pixels.foreach_get(result)
    return np.rint(np.clip(result.reshape(h, w, 4), 0.0, 1.0)*255).astype(np.uint8)


def _png_chunk(tag, body):
    return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))


def _encode_atlas(pixels, path):
    h, w, _ = pixels.shape
    # Blender pixels are bottom-left; PNG rows and captured sprite rectangles are top-left.
    rows = np.zeros((h, w*4+1), dtype=np.uint8)
    rows[:, 1:] = pixels[::-1].reshape(h, w*4)
    header = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    path.write_bytes(PNG_MAGIC + _png_chunk(b"IHDR", header)
                     + _png_chunk(b"IDAT", zlib.compress(rows.tobytes(), 5)) + _png_chunk(b"IEND", b""))


def _packed(pixels, path, title, source):
    _encode_atlas(pixels, path)
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.name = title
        image.alpha_mode = "STRAIGHT"
        image.colorspace_settings.name = source.colorspace_settings.name
        image.pack()
        # Make Blender's future "unpack" target relative to the project, not a deleted temp file.
        label = re.sub(r"[^a-zA-Z0-9._-]+", "-", title).strip(".-")[:96] or "atlas"
        image.filepath_raw = f"//textures/MCBlend-{label}.png"
    except Exception:
        bpy.data.images.remove(image, do_unlink=True)
        raise
    return image


def _one_texture(archive, entry, meta, temp, target_w, target_h, assume_square_strip=True):
    if not entry or entry.file_size > MAX_MEMBER:
        raise ValueError("Missing or oversized texture")
    data = archive.read(entry)
    w, h = _png_size(data)
    fw, fh, frame = w, h, 0
    if meta and meta.file_size <= 65536:
        animation = json.loads(archive.read(meta)).get("animation", {})
        if animation:
            from .pack_anim import metadata_size
            fw,fh=metadata_size(animation,w,h)
            sequence=animation.get("frames")
            if isinstance(sequence,list) and sequence:
                frame=sequence[0]
                if isinstance(frame,dict):frame=frame.get("index")
                if type(frame) is not int:raise ValueError("Invalid first frame")
    elif assume_square_strip and h>w and h%w==0 and target_w==target_h:
        fw,fh=w,w
    if fw<1 or fh<1 or fw>w or fh>h or w%fw or h%fh or not 0<=frame<(w//fw)*(h//fh):
        raise ValueError("Invalid animation dimensions")
    target_w,target_h=target_w or fw,target_h or fh
    if target_w*target_h>MAX_TEXTURE_PIXELS:raise ValueError("Texture dimensions exceed budget")
    col,row=frame%(w//fw),frame//(w//fw)
    X=col*fw+((2*np.arange(target_w)+1)*fw//(2*target_w))
    Y=h-(row+1)*fh+((2*np.arange(target_h)+1)*fh//(2*target_h))
    temp.write_bytes(data)
    image=bpy.data.images.load(str(temp),check_existing=False)
    try:
        if tuple(image.size)!=(w,h):raise ValueError("PNG decode failed")
        patch=_pixels(image)[Y[:,None],X[None,:]]
    finally:bpy.data.images.remove(image,do_unlink=True)
    return patch,(fw>target_w or fh>target_h)


def _matches(tree, atlas_ptrs):
    return any(i.as_pointer() in atlas_ptrs for i in _images(tree))


def _remap_tree(tree, atlas_ptrs, replace, copies):
    # Material.copy() does not duplicate reusable nested shader groups.
    for node in tree.nodes:
        if node.type == "TEX_IMAGE" and node.image and node.image.as_pointer() in atlas_ptrs:
            node.image = replace
        elif node.type == "GROUP" and _matches(node.node_tree, atlas_ptrs):
            group = node.node_tree
            key = group.as_pointer()
            if key not in copies:
                clone = group.copy()
                copies[key] = clone
                _remap_tree(clone, atlas_ptrs, replace, copies)
            node.node_tree = copies[key]


def _slots_using(shot, sources):
    target_sets = {g.as_pointer() for g in shot.children_recursive}
    target_sets.add(shot.as_pointer())
    atlas_ptrs = {source.as_pointer() for source in sources if source}
    slots, matching_materials = [], {}
    for obj in _terrain_meshes(shot):
        for index, slot in enumerate(obj.material_slots):
            mat = slot.material
            if not mat:
                continue
            key = mat.as_pointer()
            if key not in matching_materials:
                matching_materials[key] = _matches(mat.node_tree, atlas_ptrs)
            if matching_materials[key]:
                if any(c.as_pointer() not in target_sets for c in obj.users_collection):
                    raise ValueError("Shot terrain is shared with another collection; make it single-user before swapping")
                slots.append((obj, index, mat))
    if not slots:
        raise ValueError("No terrain shader in this shot still references its atlas")
    return slots, atlas_ptrs


MODEL_ID=re.compile(r"([a-z0-9_.-]+:textures/[a-z0-9_./-]+\.png)(?:$|[ |.]|\d)")
MODEL_FLAGS=("wb_actual_block_part","wb_actual_item_part","wb_actual_mob_part","wb_actual_player_part","wb_actual_particle_part")


def _safe_model_id(value):
    """Normalize actual resource paths or namespaced vanilla sprite IDs.
    Particle exports use names like minecraft:particle/flame, not PNG paths.
    """
    if not isinstance(value,str) or not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+",value):return None
    ns,path=value.split(":",1)
    if any(v in ("",".","..") for v in path.split("/")):return None
    if not path.startswith("textures/"):
        if not path.startswith(("particle/","block/","item/","entity/")):return None
        path="textures/"+path
    if not path.endswith(".png"):path+=".png"
    return ns+":"+path


def _direct_candidates(resource):
    namespace,name=resource.split(":",1);start=f"assets/{namespace}/"
    yield start+name
    # Legacy Java packs used plural names for block/item folders.
    for modern,old in (("textures/item/","textures/items/"),("textures/block/","textures/blocks/")):
        if name.startswith(modern):
            alternate=old+name[len(modern):]
            yield start+alternate
            if namespace=="minecraft":yield alternate
    if namespace=="minecraft":yield name


def _direct_sources(shot):
    """Return original model/particle PNGs referenced by imported slots only.
    New exports explicitly tag each image. The conservative legacy fallback
    uses the exact type/path embedded in an old actual-model material name.
    """
    targets={shot.as_pointer(),*(c.as_pointer() for c in shot.children_recursive)}
    result={}
    for obj in shot.all_objects:
        if obj.type!="MESH" or (not any(obj.get(k) for k in MODEL_FLAGS) and "wb_particle_track" not in obj):continue
        for index,slot in enumerate(obj.material_slots):
            mat=slot.material
            if not mat:continue
            sources={im.as_pointer():im for im in _images(mat.node_tree) if not im.get("wb_animation_owner")}
            explicit=[(im,_safe_model_id(im.get("wb_texture_resource"))) for im in sources.values()]
            explicit=[(im,name) for im,name in explicit if name]
            if not explicit and len(sources)==1:
                particle=_safe_model_id(obj.get("wb_particle_sprite"))
                if particle:explicit=[(next(iter(sources.values())),particle)]
                elif mat.name.startswith("MCBlend Actual Mob | "):
                    match=MODEL_ID.search(mat.name)
                    name=_safe_model_id(match.group(1)) if match else None
                    if name:explicit=[(next(iter(sources.values())),name)]
            for image,name in explicit:
                if any(c.as_pointer() not in targets for c in obj.users_collection):
                    raise ValueError("A captured model is shared across shots; make it single-user before swapping")
                key=image.as_pointer()
                item=result.setdefault(key,{"image":image,"base":image.get("wb_direct_base") or image,"name":name,"slots":[]})
                if item["name"]!=name:raise ValueError("One model texture has conflicting resource identities")
                item["slots"].append((obj,index,mat))
    return list(result.values())


def _remap_tree_multi(tree,replacements,copies,signature):
    from .pack_anim import clean
    for node in list(tree.nodes):
        if node.type=="TEX_IMAGE" and node.image and node.image.as_pointer() in replacements:
            node.image=replacements[node.image.as_pointer()]
        elif node.type=="GROUP" and _matches(node.node_tree,set(replacements)):
            original=node.node_tree;key=(original.as_pointer(),signature)
            if key not in copies:
                clone=original.copy();copies[key]=clone
                clean(clone)
                _remap_tree_multi(clone,replacements,copies,signature)
            node.node_tree=copies[key]


def _assign_many(plans):
    """Build slot-specific variants in one reversible transaction.
    A slot can reference more than one resource. Shared materials, meshes and
    nested shader groups remain untouched in every other collection.
    """
    from .pack_anim import clean,install
    slot_plans={}
    for slots,ptrs,image,strips in plans:
        for obj,index,mat in slots:
            key=(obj.as_pointer(),index)
            record=slot_plans.setdefault(key,[obj,index,mat,{},{}])
            for ptr in ptrs:record[3][ptr]=image
            if strips:record[4][image.as_pointer()]=(image,strips)
    variants,groups,old_slots={}, {}, []
    try:
        for obj,index,mat,remap,anims in slot_plans.values():
            signature=tuple(sorted((ptr,img.as_pointer()) for ptr,img in remap.items()))
            animsig=tuple(sorted((ptr,tuple(s[0].as_pointer() for s in strips)) for ptr,(_,strips) in anims.items()))
            key=(mat.as_pointer(),signature,animsig)
            if key not in variants:
                variant=mat.copy();variants[key]=variant
                variant.name=f"{mat.name.split(' | Pack')[0]} | Pack"
                variant["wb_pack_material"]=True
                clean(variant.node_tree)
                ad=variant.node_tree.animation_data
                if ad:
                    for curve in ad.drivers:
                        for variable in curve.driver.variables:
                            for target in variable.targets:
                                if target.id==mat:target.id=variant
                _remap_tree_multi(variant.node_tree,remap,groups,signature)
                scene=bpy.context.scene
                fps=scene.render.fps/scene.render.fps_base
                for _,(image,strips) in anims.items():
                    install(variant.node_tree,image,strips,fps)
            slot=obj.material_slots[index]
            old_slots.append((slot,slot.link,slot.material))
            slot.link="OBJECT";slot.material=variants[key]
    except Exception:
        for slot,link,mat in reversed(old_slots):
            slot.link=link;slot.material=mat
        for mat in variants.values():bpy.data.materials.remove(mat,do_unlink=True)
        for group in groups.values():
            if not group.users:bpy.data.node_groups.remove(group)
        raise
    for mat in {old for _,_,old in old_slots}:
        if mat.get("wb_pack_material") and mat.users==0:bpy.data.materials.remove(mat)


def _assign(slots,source_ptrs,image,strips=()):
    _assign_many([(slots,source_ptrs,image,strips)])


def _original_strip_specs(shot):
    result=[]
    raw=shot.get("wb_original_anim_specs")
    if not raw:return result
    rects=_content_rects(shot,shot["wb_atlas_source"]) if shot.get("wb_atlas_source") else {}
    for i,rec in enumerate(json.loads(raw)):
        rec["rect"]=rects.get(rec["name"],rec["rect"])
        image=shot.get(f"wb_original_anim_{i:03d}")
        if image:result.append((rec["name"],(image,tuple(rec["rect"]),rec["n"],tuple(rec["durations"]),rec["interpolate"])))
    return result


def _remember_original(shot,atlas,records):
    shot["wb_original_animated_atlas"]=atlas
    meta=[]
    for i,(name,strip) in enumerate(records):
        image,rect,n,durations,interp=strip
        shot[f"wb_original_anim_{i:03d}"]=image
        meta.append({"name":name,"rect":rect,"n":n,"durations":durations,"interpolate":interp})
    shot["wb_original_anim_specs"]=json.dumps(meta,separators=(",",":"))


def _clear_active_refs(shot):
    for key in list(shot.keys()):
        if key.startswith(("wb_active_anim_","wb_active_direct_")):del shot[key]


def _remember_active(shot,world,dplans):
    _clear_active_refs(shot)
    info=[]
    for i,(_,strip) in enumerate(world):
        image,rect,n,durations,interp=strip
        shot[f"wb_active_anim_{i:03d}"]=image
        info.append({"rect":rect,"n":n,"durations":durations,"interpolate":interp})
    shot["wb_active_anim_specs"]=json.dumps(info,separators=(",",":"))
    info=[];seen=set()
    for _,_,image,strips in dplans:
        name=image.get("wb_texture_resource")
        if not image.get("wb_pack_direct") or not name or name in seen:continue
        seen.add(name);i=len(info)
        shot[f"wb_active_direct_image_{i:03d}"]=image
        rec={"name":name}
        if strips:
            strip,rect,n,durations,interp=strips[0]
            shot[f"wb_active_direct_strip_{i:03d}"]=strip
            rec.update(rect=rect,n=n,durations=durations,interpolate=interp)
        info.append(rec)
    shot["wb_active_direct_specs"]=json.dumps(info,separators=(",",":"))


def _active_world_strips(shot):
    if not shot.get("wb_active_atlas"):
        return [strip for _,strip in _original_strip_specs(shot)]
    result=[]
    for i,rec in enumerate(json.loads(shot.get("wb_active_anim_specs","[]"))):
        image=shot.get(f"wb_active_anim_{i:03d}")
        if image:result.append((image,tuple(rec["rect"]),rec["n"],tuple(rec["durations"]),rec["interpolate"]))
    return result


def inherit_pack(shot):
    """Apply the already-packed current look to newly imported takes/section meshes.
    No source pack or export folder access is needed for the texture assignment.
    """
    plans=[];created=[]
    current=shot.get("wb_active_atlas") or shot.get("wb_original_animated_atlas")
    base=shot.get("wb_base_atlas");source=shot.get("wb_atlas_source")
    if current:
        originals=tuple(im for im in (base,source) if im and im!=current)
        if originals:
            try:slots,ptrs=_slots_using(shot,originals)
            except ValueError:slots=[];ptrs=set()
            if slots:plans.append((slots,ptrs,current,_active_world_strips(shot)))
    replacements={}
    for i,rec in enumerate(json.loads(shot.get("wb_active_direct_specs","[]"))):
        image=shot.get(f"wb_active_direct_image_{i:03d}")
        strip=shot.get(f"wb_active_direct_strip_{i:03d}")
        if image:
            strips=[(strip,tuple(rec["rect"]),rec["n"],tuple(rec["durations"]),rec["interpolate"])] if strip else []
            replacements[rec["name"]]=(image,strips)
    if replacements:
        with tempfile.TemporaryDirectory(prefix="mcblend-take-") as tmp:
            tmp=Path(tmp)
            try:
                for item in _direct_sources(shot):
                    source,base,name=item["image"],item["base"],item["name"]
                    if source.get("wb_pack_direct") or name not in replacements:continue
                    active,strips=replacements[name]
                    # Preserve the new take's own original PNG for an exact revert.
                    image=_packed(_pixels(active),tmp/"take-resource.png",f"MCBlend Pack | {name}",active)
                    image["wb_texture_resource"]=name;image["wb_pack_direct"]=True
                    image["wb_direct_base"]=base;image["wb_pack_owner"]=shot.name;created.append(image)
                    plans.append((item["slots"],{source.as_pointer()},image,strips))
                _assign_many(plans)
            except Exception:
                _dispose_created(reversed(created));raise
    elif plans:_assign_many(plans)


def _dispose_created(images):
    for image in images:
        if image and image.name in bpy.data.images and not image.users:bpy.data.images.remove(image)


def _native_direct_plan(shot,archive,amap,items,tmp,animate,spent,animation_count):
    plans=[];created=[];changed=skipped=anim_count=anim_skipped=decoded=0
    # Sprite rectangle equals the whole image. UVs are normalized, so retain HD
    # model texture resolution instead of resampling it to the old texture size.
    try:
        for item in items:
            source,base,name=item["image"],item["base"],item["name"]
            member=next((p for p in _direct_candidates(name) if p in amap),None)
            ent=amap.get(member)
            if member is None:
                if source!=base:plans.append((item["slots"],{source.as_pointer()},base,()))
                continue
            if not ent or ent.file_size>MAX_MEMBER or spent+ent.file_size>MAX_TEXTURE_BYTES:
                skipped+=1
                if source!=base:plans.append((item["slots"],{source.as_pointer()},base,()))
                continue
            spent+=ent.file_size
            try:
                meta=amap.get(member+".mcmeta")
                patch,_=_one_texture(archive,ent,meta,tmp/"model-src.png",None,None,False)
            except (OSError,ValueError,TypeError,RuntimeError,zipfile.BadZipFile):
                skipped+=1
                if source!=base:plans.append((item["slots"],{source.as_pointer()},base,()))
                continue
            decoded+=patch.nbytes
            if decoded>MAX_TEXTURE_BYTES:raise ValueError("Decoded model texture budget exceeded")
            fixed_base=base
            if not base.packed_file:
                fixed_base=_packed(_pixels(base),tmp/"model-original.png",f"MCBlend Original | {name}",base)
                fixed_base["wb_texture_resource"]=name;created.append(fixed_base)
            replacement=_packed(patch,tmp/"model-replacement.png",f"MCBlend Pack | {name}",base)
            replacement["wb_texture_resource"]=name
            replacement["wb_pack_direct"]=True
            replacement["wb_direct_base"]=fixed_base
            replacement["wb_pack_owner"]=shot.name
            created.append(replacement)
            strips=[]
            if animate and meta and animation_count+anim_count<MAX_ANIMATIONS:
                from .pack_anim import prepare
                h,w,_=patch.shape
                anim=prepare(archive,ent,meta,tmp/"model-animation.png",w,h)
                if anim is not None:
                    pixels,durations,n,interp=anim
                    anim_img=_packed(pixels,tmp/"model-strip.png",f"MCBlend Animated | {name}",base)
                    anim_img["wb_animation_owner"]=shot.name
                    created.append(anim_img);strips=[(anim_img,(0,0,w,h),n,durations,interp)]
                    anim_count+=1
                else:anim_skipped+=1
            elif animate and meta:anim_skipped+=1
            plans.append((item["slots"],{source.as_pointer()},replacement,strips));changed+=1
    except Exception:
        _dispose_created(reversed(created));raise
    return plans,created,changed,skipped,anim_count,anim_skipped


def apply_pack(shot,path,pack_format="NAMED",animate=True,original=False):
    path=Path(path)
    if path.suffix.lower() not in {".zip",".jar",".mcpack"} or not path.is_file():
        raise ValueError("Choose a local resource ZIP or client JAR (textures only)")
    direct=_direct_sources(shot)
    mapping=source=base=old=None;slots=[];ptrs=set()
    try:
        mapping,source=_get_rects_and_source(shot)
        base=shot.get("wb_base_atlas") or source
        old=shot.get("wb_active_atlas")
        slots,ptrs=_slots_using(shot,(base,old,source,shot.get("wb_original_animated_atlas")))
    except (ValueError,OSError,KeyError):
        if not direct:raise
    rects={}
    if slots:
        width,height=base.size
        if not 1<=width*height<=MAX_ATLAS_PIXELS:raise ValueError("Original atlas exceeds the 16-megapixel pack-swap limit")
        rects=_valid_rects(mapping,width,height)
        overlap_count=Counter(rects.values())
        taken=np.zeros((height,width),dtype=np.bool_)
        baseline=shot.get("wb_original_animated_atlas") or base
        converted=_pixels(baseline)
    names={name:tuple(_candidates(name)) for name in rects}
    wanted={p+suffix for candidates in names.values() for p in candidates for suffix in ("",".mcmeta")}
    for item in direct:wanted.update(p+suffix for p in _direct_candidates(item["name"]) for suffix in ("",".mcmeta"))
    changed=skipped=softened=spent=anim_skipped=0
    direct_changed=direct_skipped=direct_anim=0
    new_base=replacement=None;animations=[];records=[];created=[];plans=[];replaced_names=set()
    old_images=[i for i in bpy.data.images if i.get("wb_animation_owner")==shot.name or i.get("wb_pack_owner")==shot.name]
    with tempfile.TemporaryDirectory(prefix="mcblend-atlas-") as tmp:
        tmp=Path(tmp)
        try:
            with zipfile.ZipFile(path) as archive:
                if pack_format not in ("NAMED","CLASSIC"):raise ValueError("Unknown pack format")
                amap=_entries(archive,wanted)
                sheet,tile=_classic_sheet(archive,tmp/"terrain.png") if pack_format=="CLASSIC" else (None,0)
                for name,candidates in names.items():
                    member=next((p for p in candidates if p in amap),None)
                    key=CLASSIC_TILES.get(name.removeprefix("minecraft:block/")) if name.startswith("minecraft:block/") else None
                    if member is None and (sheet is None or key is None):continue
                    ent=amap.get(member)
                    x,y,w,h=rects[name];low=height-y-h
                    if (overlap_count[rects[name]]>1 or taken[low:low+h,x:x+w].any() or
                        (member is not None and (not ent or spent+ent.file_size>MAX_TEXTURE_BYTES or ent.file_size>MAX_MEMBER))):
                        skipped+=1;continue
                    try:
                        if member is not None:
                            spent+=ent.file_size;meta=amap.get(member+".mcmeta")
                            patch,downsampled=_one_texture(archive,ent,meta,tmp/"sprite.png",w,h)
                            if animate and meta and len(animations)<MAX_ANIMATIONS:
                                from .pack_anim import prepare
                                animated=prepare(archive,ent,meta,tmp/"sprite-animation.png",w,h)
                                if animated is not None:animations.append((animated,rects[name],name))
                                else:anim_skipped+=1
                            elif animate and meta:anim_skipped+=1
                        else:patch,downsampled=_sheet_patch(sheet,tile,key,w,h)
                    except (OSError,RuntimeError,TypeError,ValueError,zipfile.BadZipFile):
                        skipped+=1;continue
                    converted[low:low+h,x:x+w]=patch;taken[low:low+h,x:x+w]=True
                    changed+=1;softened+=int(downsampled);replaced_names.add(name)
                # Reuse the captured native animations for unchanged world sprites.
                if animate and not original:
                    records=[(name,strip) for name,strip in _original_strip_specs(shot) if name not in replaced_names]
                for (pixels,durations,n,interp),rect,name in animations:
                    if len(records)>=MAX_ANIMATIONS:anim_skipped+=1;continue
                    image=_packed(pixels,tmp/"animation.png",f"MCBlend Animated | {name}",base)
                    image["wb_animation_owner"]=shot.name;created.append(image)
                    records.append((name,(image,rect,n,durations,interp)))
                dplans,dcreated,direct_changed,direct_skipped,direct_anim,dskipped=_native_direct_plan(shot,archive,amap,direct,tmp,animate,spent,len(records))
                anim_skipped+=dskipped;created+=dcreated;plans+=dplans
            if not changed and not direct_changed:
                raise ValueError("No usable textures match this shot. Check that the affected blocks or entities are present. Audio-only packs cannot change textures.")
            if slots:
                if not base.packed_file:
                    new_base=_packed(_pixels(base),tmp/"original.png",f"{shot.name} | Original atlas",base);created.append(new_base)
                # Even a model-only pack resets the prior pack's terrain to the original.
                replacement=_packed(converted,tmp/"pack.png",f"{shot.name} | {path.stem}",base)
                replacement["wb_pack_atlas"]=True;created.append(replacement)
                plans.append((slots,ptrs,replacement,[strip for _,strip in records]))
            _assign_many(plans)
        except Exception:
            _dispose_created(reversed(created));raise
    if slots:
        shot["wb_base_atlas"]=new_base or base
        shot["wb_active_atlas"]=replacement
        if original:_remember_original(shot,replacement,records)
    _remember_active(shot,records,dplans)
    shot["wb_pack"]=path.name
    shot["wb_pack_changed"]=changed+direct_changed
    shot["wb_pack_world_changed"]=changed
    shot["wb_pack_models_changed"]=direct_changed
    shot["wb_pack_skipped"]=skipped+direct_skipped
    shot["wb_pack_downsampled"]=softened
    shot["wb_pack_animations"]=len(records)+direct_anim
    shot["wb_pack_animation_skipped"]=anim_skipped
    _dispose_created(old_images)
    if old and old.get("wb_pack_atlas") and old.users==0:bpy.data.images.remove(old)
    return changed+direct_changed,skipped+direct_skipped,softened


def restore_pack(shot):
    if not shot.get("wb_pack"):raise ValueError("This shot has no applied pack")
    base=shot.get("wb_original_animated_atlas") or shot.get("wb_base_atlas")
    old=shot.get("wb_active_atlas")
    plans=[]
    if base and old:
        slots,ptrs=_slots_using(shot,(old,))
        plans.append((slots,ptrs,base,[strip for _,strip in _original_strip_specs(shot)]))
    for item in _direct_sources(shot):
        if item["image"]!=item["base"]:
            plans.append((item["slots"],{item["image"].as_pointer()},item["base"],()))
    _assign_many(plans)
    _clear_active_refs(shot)
    for key in ("wb_active_atlas","wb_pack","wb_pack_changed","wb_pack_world_changed","wb_pack_models_changed","wb_pack_skipped","wb_pack_downsampled","wb_pack_animations","wb_pack_animation_skipped"):
        if key in shot:del shot[key]
    _dispose_created([i for i in bpy.data.images if i.get("wb_animation_owner")==shot.name or i.get("wb_pack_owner")==shot.name])
    if old and old.get("wb_pack_atlas") and old.users==0:bpy.data.images.remove(old)


def _shot(context):
    from .sidebar import selected_shot
    return selected_shot(context)


class MCBLEND_OT_apply_texture_pack(bpy.types.Operator, ImportHelper):
    bl_idname = "mcblend.apply_texture_pack"
    bl_label = "Apply Resource Pack"
    bl_description = "Replace this shot's existing textures from a Java resource-pack ZIP; keep original UVs"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip;*.jar;*.mcpack", options={"HIDDEN"})

    pack_format: EnumProperty(name="Texture format", items=[
        ("NAMED","Named textures (Java / legacy folders)","PNG resources in assets or supported textures/blocks folders"),
        ("CLASSIC","Classic Java terrain.png","Explicit opt-in: classic 16×16 tile mapping; unmapped modern textures remain original"),
    ], default="NAMED")

    animate: BoolProperty(name="Animate supported texture strips", default=True,
                          description="Pack timed animation sequences and supported interpolation into the Blend")
    def draw(self, context):
        self.layout.prop(self, "pack_format")
        self.layout.prop(self, "animate")

    def execute(self, context):
        try:
            changed, skipped, scaled = apply_pack(_shot(context), bpy.path.abspath(self.filepath),self.pack_format,self.animate)
        except (OSError, ValueError, TypeError, RuntimeError, KeyError, zipfile.BadZipFile) as e:
            self.report({"ERROR"}, f"3n3.mcblend: {e}")
            return {"CANCELLED"}
        self.report({"WARNING" if skipped else "INFO"},
                    f"{changed} textures replaced | {scaled} resized | {skipped} skipped")
        return {"FINISHED"}


class MCBLEND_OT_restore_texture_pack(bpy.types.Operator):
    bl_idname = "mcblend.restore_texture_pack"
    bl_label = "Restore Original Textures"
    bl_description = "Restore original captured textures, including terrain and models, without changing your shaders or geometry"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            restore_pack(_shot(context))
        except (ValueError, RuntimeError) as e:
            self.report({"ERROR"}, f"3n3.mcblend: {e}")
            return {"CANCELLED"}
        self.report({"INFO"}, "Original textures restored")
        return {"FINISHED"}


class MCBLEND_PT_texture_pack(bpy.types.Panel):
    bl_label = "Texture Pack"
    bl_idname = "MCBLEND_PT_texture_pack"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MCBlend"
    bl_options = {"DEFAULT_CLOSED"}
    bl_order = 2

    def draw(self, context):
        try:
            shot = _shot(context)
        except ValueError:
            self.layout.label(text="Select an imported shot", icon="INFO")
            return
        self.layout.operator("mcblend.apply_texture_pack", text="Apply Pack ZIP…", icon="FILE_ARCHIVE")
        if shot.get("wb_pack"):
            self.layout.label(text=shot["wb_pack"], icon="TEXTURE")
            self.layout.label(text=f"{shot['wb_pack_changed']} textures · packed in .blend")
            self.layout.label(text=f"World {shot.get('wb_pack_world_changed',0)} | Models {shot.get('wb_pack_models_changed',0)}")
            if (n := shot.get("wb_pack_downsampled")):
                self.layout.label(text=f"{n} resized to existing atlas slots", icon="INFO")
            if shot.get("wb_pack_animations"):
                self.layout.label(text=f"{shot['wb_pack_animations']} animated textures",icon="TIME")
            if shot.get("wb_pack_animation_skipped"):
                self.layout.label(text="Some animation strips exceed limits",icon="INFO")
            self.layout.operator("mcblend.restore_texture_pack", icon="LOOP_BACK")
        else:
            self.layout.label(text="Original captured textures")


classes = (MCBLEND_OT_apply_texture_pack, MCBLEND_OT_restore_texture_pack, MCBLEND_PT_texture_pack)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

