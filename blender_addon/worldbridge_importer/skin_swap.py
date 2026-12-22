"""Per-player skin overrides, with Blender-native material isolation."""
import re
import struct
from pathlib import Path

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .entities import entities_for

# Restrict native captures to the exact vanilla body hierarchy. Armor, capes,
# held items and arbitrary 64x64 textures must never become player skins.
_BODY = re.compile(r"^root/(?:head(?:/hat)?|body(?:/jacket)?|left_arm(?:/left_sleeve)?|right_arm(?:/right_sleeve)?|left_leg(?:/left_pants)?|right_leg(?:/right_pants)?)/\d+/[^/]+$")
_NATIVE_SKIN = re.compile(r"(?:[a-z0-9_.-]+:skins/[^ |]+|minecraft:textures/entity/player/(?:wide|slim)/[^ |]+\.png)(?:$|[ |.]\d*)")
_ORIG = "wb_skin_original_"
_LINK = "wb_skin_link_"


def player_roots(scene):
    state = scene.mcblend_ui
    shot, cam = state.shot, state.camera
    if not shot or not cam or shot.objects.get(cam.name) != cam:
        return []
    bundle = entities_for(shot, cam)
    if not bundle:
        return []
    return sorted((o for o in bundle.objects if o.get("wb_entity_type") == "minecraft:player"), key=lambda o: o.name.casefold())


def poll_player(self, obj):
    return obj in player_roots(self.id_data)


def select_player(scene):
    roots = player_roots(scene)
    selected = scene.mcblend_ui.skin_player
    if selected in roots:
        return selected
    if len(roots) == 1:
        return roots[0]
    return None


def _texture_node(material):
    if not material or not material.use_nodes or not material.node_tree:
        return None
    nodes = [n for n in material.node_tree.nodes if n.type == "TEX_IMAGE" and n.image]
    if len(nodes) != 1:
        return None
    node = nodes[0]
    w, h = node.image.size
    return node if w == h and 64 <= w <= 512 and w % 64 == 0 else None


def _original(obj, index):
    return obj.get(_ORIG + str(index), obj.material_slots[index].material)


def _native_resource(mat, node, obj):
    return bool(obj.get("wb_player_skin_resource") or _NATIVE_SKIN.search(mat.name) or
                _NATIVE_SKIN.search(str(node.image.get("wb_texture_resource", ""))))


def _skin_slots(scene, root):
    """Return original skin slots for this actor/take only; fail closed."""
    if root not in player_roots(scene):
        raise ValueError("Choose a player in the selected replay camera")
    if root.get("wb_skin_model") not in {"classic", "slim"}:
        raise ValueError("This capture has no known skin layout; re-export the replay with a captured player skin")
    bundle = entities_for(scene.mcblend_ui.shot, scene.mcblend_ui.camera)
    ident = root["wb_entity_id"]
    slots = []
    native = 0
    for obj in bundle.objects:
        if obj.type != "MESH":
            continue
        if not obj.get("wb_actual_player_part") or obj.get("wb_actual_mob_id") != ident:
            continue
        path = str(obj.get("wb_player_skin_part", obj.data.name.removeprefix("Actual ")))
        if not _BODY.match(path.split(".")[0]):
            continue
        for index in range(len(obj.material_slots)):
            mat = _original(obj, index)
            if not mat:
                continue
            node = _texture_node(mat)
            if node and _native_resource(mat, node, obj):
                native += 1
                slots.append((obj,index,mat,node.name))
    if root.get("wb_actual_player_body") and not native:
        raise ValueError("Cannot identify the captured body skin safely; edited or unsupported native material")
    # The fallback rig can become visible in frames with missing native captures.
    # Update it too, without touching its animation, UVs or geometry.
    fallback = 0
    for obj in root.children_recursive:
        if obj.type != "MESH" or bundle.objects.get(obj.name) != obj:
            continue
        for index in range(len(obj.material_slots)):
            mat = _original(obj,index)
            if not mat or not mat.name.startswith("MCBlend Skin | "):
                continue
            node = _texture_node(mat)
            if node is None:
                raise ValueError("Cannot identify the fallback skin safely; unsupported edited material")
            fallback += 1
            slots.append((obj,index,mat,node.name))
    if not slots or (root.get("wb_skin_captured") and not fallback):
        raise ValueError("No compatible editable skin slots found for this player")
    return slots


def _read_skin(path):
    path = Path(path)
    if path.suffix.lower() != ".png" or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Choose a local PNG skin no larger than 8 MB")
    with path.open("rb") as file:
        header = file.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("Invalid PNG skin header")
    width, height = struct.unpack(">II", header[16:24])
    if width != height or not 64 <= width <= 512 or width % 64:
        raise ValueError("Use a modern square 64-grid skin (64x64 to 512x512); convert old 64x32 skins first")
    return path, width


def _remove_unused(materials, images):
    for mat in set(materials):
        if mat and mat.get("wb_skin_override") and not mat.users:
            bpy.data.materials.remove(mat)
    for image in set(images):
        if image and image.get("wb_skin_override") and not image.users:
            bpy.data.images.remove(image)


def apply_skin(scene, root, filename, model):
    if model.lower() != root.get("wb_skin_model"):
        raise ValueError("Skin layout must match the captured player (%s). Choose a matching PNG; arm geometry is not changed." % root.get("wb_skin_model", "unknown"))
    slots = _skin_slots(scene, root)
    path, width = _read_skin(filename)
    image = bpy.data.images.load(str(path), check_existing=False)
    variants, done = {}, []
    old_img = root.get("wb_skin_override_image")
    previous = []
    try:
        if tuple(image.size) != (width,width):
            raise ValueError("Could not decode the PNG skin")
        image.pack()
        image["wb_skin_override"] = True
        image.name = "MCBlend Player Skin | " + path.stem
        for obj,index,mat,node_name in slots:
            # Clone the material and its own node tree. OBJECT link avoids modifying
            # any other object that shares this mesh or original material datablock.
            key = mat.as_pointer()
            if key not in variants:
                variant = mat.copy()
                variants[key] = variant
                variant.name = "MCBlend Player Skin | " + root.name
                variant["wb_skin_override"] = True
                tex = variant.node_tree.nodes.get(node_name)
                tex.image = image
                tex.interpolation = "Closest"
                tex.extension = "CLIP"
            slot = obj.material_slots[index]
            marker = _ORIG + str(index)
            link_marker = _LINK + str(index)
            had = marker in obj
            previous.append(slot.material)
            done.append((obj,index,slot.material,slot.link,had))
            if not had:
                obj[marker] = mat
                obj[link_marker] = slot.link
            slot.link = "OBJECT"
            slot.material = variants[key]
        root["wb_skin_override_image"] = image
        root["wb_skin_override_name"] = path.name
        root["wb_skin_override_slots"] = len(slots)
    except Exception:
        for obj,index,old,link,had in reversed(done):
            slot = obj.material_slots[index]
            slot.link = "OBJECT"
            slot.material = old
            if link == "DATA" and obj.data.materials[index] == old:
                slot.link = "DATA"
            if not had:
                del obj[_ORIG+str(index)]
                del obj[_LINK+str(index)]
        _remove_unused(variants.values(), [])
        if not image.users:
            bpy.data.images.remove(image)
        raise
    _remove_unused(previous,[old_img])
    return len(slots)


def restore_skin(scene, root):
    if root not in player_roots(scene):
        raise ValueError("Choose a player in the selected replay camera")
    if not root.get("wb_skin_override_image"):
        raise ValueError("This player has no skin override")
    bundle = entities_for(scene.mcblend_ui.shot, scene.mcblend_ui.camera)
    ident = root["wb_entity_id"]
    descendants = set(root.children_recursive)
    changes = []
    for obj in bundle.objects:
        if obj.type != "MESH" or (obj not in descendants and not (obj.get("wb_actual_player_part") and obj.get("wb_actual_mob_id") == ident)):
            continue
        for index,slot in enumerate(obj.material_slots):
            orig = obj.get(_ORIG+str(index))
            if orig:
                if not isinstance(orig,bpy.types.Material):
                    raise ValueError("Saved original skin material is unavailable")
                changes.append((obj,index,orig,obj.get(_LINK+str(index),"OBJECT"),slot.material))
    if not changes:
        raise ValueError("Original skin slots have been removed from the scene")
    if len(changes)!=root.get("wb_skin_override_slots",len(changes)):
        raise ValueError("Some original skin slots were removed; cannot safely restore only part of the player")
    image = root["wb_skin_override_image"]
    for obj,index,orig,link,old in changes:
        slot=obj.material_slots[index]
        slot.link="OBJECT"
        slot.material=orig
        # The underlying DATA material may have changed due to user editing.
        # Never overwrite it; preserve the original appearance as an override.
        if link=="DATA" and obj.data.materials[index]==orig:
            slot.link="DATA"
        del obj[_ORIG+str(index)]
        del obj[_LINK+str(index)]
    for key in ("wb_skin_override_image","wb_skin_override_name","wb_skin_override_slots"):
        del root[key]
    _remove_unused((old for _,_,_,_,old in changes),[image])
    return len(changes)


class MCBLEND_OT_swap_skin(bpy.types.Operator, ImportHelper):
    bl_idname="mcblend.swap_skin"
    bl_label="Choose Skin PNG..."
    bl_description="Change only this player's skin. Original pose, animation and textures stay intact"
    bl_options={"REGISTER","UNDO"}
    filename_ext=".png"
    filter_glob:StringProperty(default="*.png",options={"HIDDEN"})
    model:EnumProperty(name="PNG layout",items=[("classic","Classic (4px arms)","Steve-style wide arms"),("slim","Slim (3px arms)","Alex-style slim arms")],default="classic")

    @classmethod
    def poll(cls,context):
        root=select_player(context.scene)
        return bool(root and root.get("wb_skin_model") in ("classic","slim"))

    def invoke(self,context,event):
        root=select_player(context.scene)
        self.model=root.get("wb_skin_model","classic")
        return ImportHelper.invoke(self,context,event)

    def draw(self,context):
        self.layout.prop(self,"model")
        self.layout.label(text="Match the captured player's arm type",icon="INFO")

    def execute(self,context):
        try:
            root=select_player(context.scene)
            if root is None:
                raise ValueError("Select an imported player first")
            n=apply_skin(context.scene,root,bpy.path.abspath(self.filepath),self.model)
        except (OSError,ValueError,TypeError,RuntimeError,KeyError) as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}
        self.report({"INFO"},f"Skin applied to {root.name} ({n} slots); saved inside .blend")
        return {"FINISHED"}


class MCBLEND_OT_restore_skin(bpy.types.Operator):
    bl_idname="mcblend.restore_skin"
    bl_label="Restore Original Skin"
    bl_description="Remove this player's custom skin and restore the captured materials"
    bl_options={"REGISTER","UNDO"}

    @classmethod
    def poll(cls,context):
        root=select_player(context.scene)
        return bool(root and root.get("wb_skin_override_image"))

    def execute(self,context):
        try:
            root=select_player(context.scene)
            if root is None:
                raise ValueError("Select an imported player first")
            restore_skin(context.scene,root)
        except (ValueError,TypeError,RuntimeError,KeyError) as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}
        self.report({"INFO"},"Original skin restored")
        return {"FINISHED"}


class MCBLEND_PT_player_skins(bpy.types.Panel):
    bl_idname="MCBLEND_PT_player_skins"
    bl_label="Player Skins"
    bl_space_type="VIEW_3D"
    bl_region_type="UI"
    bl_category="MCBlend"
    bl_order=1

    def draw(self,context):
        layout=self.layout
        roots=player_roots(context.scene)
        if not roots:
            layout.label(text="Import a replay with players",icon="INFO")
            return
        if len(roots)>1:
            layout.prop(context.scene.mcblend_ui,"skin_player",text="Player")
        root=select_player(context.scene)
        if not root:
            layout.label(text="Choose a player",icon="INFO")
            return
        layout.label(text=root.name,icon="OUTLINER_OB_ARMATURE")
        model=root.get("wb_skin_model","unknown")
        layout.label(text={"classic":"Classic / 4px arms","slim":"Slim / 3px arms"}.get(model,"Skin layout unavailable"))
        if model not in ("classic","slim"):
            layout.label(text="Re-export with a captured skin",icon="INFO")
            return
        row=layout.row()
        row.scale_y=1.3
        row.operator("mcblend.swap_skin",icon="FILE_IMAGE")
        if root.get("wb_skin_override_image"):
            layout.label(text=root.get("wb_skin_override_name","Custom skin"),icon="CHECKMARK")
            layout.operator("mcblend.restore_skin",icon="LOOP_BACK")
        else:
            layout.label(text="Original captured skin",icon="CHECKMARK")
        layout.label(text="No replay re-export needed",icon="INFO")


classes=(MCBLEND_OT_swap_skin,MCBLEND_OT_restore_skin,MCBLEND_PT_player_skins)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
