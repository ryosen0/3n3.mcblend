"""Shared WorldBridge materials (one atlas image, 3 materials, optional emission path)."""

import bpy


def create_materials(manifest, atlas_image, export_name, emissive_strength=3.0):
    materials = []
    for info in manifest.get("materials", []):
        mat = bpy.data.materials.new(f"WB {export_name} {info.get('name', 'material')}")
        mat.use_nodes = True
        mat["wb_material_role"] = "terrain"
        nt = mat.node_tree
        nt.nodes.clear()

        out = nt.nodes.new("ShaderNodeOutputMaterial")
        out.location = (680, 0)
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (340, 0)
        bsdf.inputs["Roughness"].default_value = 0.9
        bsdf.inputs["Specular IOR Level"].default_value = 0.2
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

        uv = nt.nodes.new("ShaderNodeUVMap")
        uv.location = (-900, 120)
        uv.uv_map = "UVMap"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-680, 160)
        tex.name = "Minecraft Block Atlas"
        tex.label = "Minecraft Block Atlas | pixel UV"
        tex.image = atlas_image
        tex.interpolation = "Closest"
        tex.extension = "CLIP"
        nt.links.new(uv.outputs["UV"], tex.inputs["Vector"])

        tint = nt.nodes.new("ShaderNodeVertexColor")
        tint.location = (-680, -160)
        tint.layer_name = "Tint"

        mul = nt.nodes.new("ShaderNodeMixRGB")
        mul.location = (-320, 60)
        mul.blend_type = "MULTIPLY"
        mul.inputs["Fac"].default_value = 1.0
        nt.links.new(tex.outputs["Color"], mul.inputs[1])
        nt.links.new(tint.outputs["Color"], mul.inputs[2])
        nt.links.new(mul.outputs["Color"], bsdf.inputs["Base Color"])

        em_attr = nt.nodes.new("ShaderNodeAttribute")
        em_attr.location = (-680, -440)
        em_attr.attribute_type = "GEOMETRY"
        em_attr.attribute_name = "wb_emission"
        strength = nt.nodes.new("ShaderNodeValue")
        strength.location = (-680, -620)
        strength.name = "Emissive Strength"
        strength.label = "Emissive Strength"
        strength.outputs[0].default_value = float(emissive_strength)
        em_mul = nt.nodes.new("ShaderNodeMath")
        em_mul.location = (-320, -480)
        em_mul.operation = "MULTIPLY"
        nt.links.new(em_attr.outputs["Fac"], em_mul.inputs[0])
        nt.links.new(strength.outputs[0], em_mul.inputs[1])
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        nt.links.new(em_mul.outputs["Value"], bsdf.inputs["Emission Strength"])
        mat["wb_emissive_strength"] = float(emissive_strength)

        render_type = info.get("render_type", "opaque")
        mat["wb_render_type"] = render_type
        if render_type == "cutout":
            clip = nt.nodes.new("ShaderNodeMath")
            clip.location = (-320, -220)
            clip.operation = "GREATER_THAN"
            clip.inputs[1].default_value = 0.5
            nt.links.new(tex.outputs["Alpha"], clip.inputs[0])
            nt.links.new(clip.outputs["Value"], bsdf.inputs["Alpha"])
            mat.surface_render_method = "DITHERED"
        elif render_type == "translucent":
            nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
            mat.surface_render_method = "BLENDED"
        else:
            mat.surface_render_method = "DITHERED"
        materials.append(mat)
    return materials
