"""Optional classic face shading for captured terrain, with untouched shader bypass."""
import bpy

TAG="wb_pocket_2012_node"
def _node(tree,typ,role,x,y):
    n=tree.nodes.new(typ);n[TAG]=role;n.label="Pocket 2012 | "+role;n.location=(x,y);return n

def _find(mat,role):
    return next((n for n in mat.node_tree.nodes if n.get(TAG)==role),None)

def _math(tree,role,operation,a=None,b=None,x=0,y=0):
    n=_node(tree,"ShaderNodeMath",role,x,y);n.operation=operation
    for i,v in enumerate((a,b)):
        if v is None:continue
        if isinstance(v,(float,int)):n.inputs[i].default_value=v
        else:tree.links.new(v,n.inputs[i])
    return n.outputs[0]

def install(mat):
    tree=mat.node_tree
    amount=_find(mat,"Classic blend")
    if amount:return amount
    output=next((n for n in tree.nodes if n.type=="OUTPUT_MATERIAL" and n.is_active_output),None)
    if output is None or not output.inputs["Surface"].is_linked:return None
    original=output.inputs["Surface"].links[0].from_socket
    # Only ordinary captured terrain with its original pixel atlas/tint shader.
    if original.node.type!="BSDF_PRINCIPLED":return None
    bsdf=original.node;base=bsdf.inputs["Base Color"]
    if not base.is_linked:return None
    geo=_node(tree,"ShaderNodeNewGeometry","World face normal",-900,-1750)
    squared=_node(tree,"ShaderNodeVectorMath","Squared face normal",-650,-1750);squared.operation="MULTIPLY"
    for i in (0,1):tree.links.new(geo.outputs["Normal"],squared.inputs[i])
    dot=_node(tree,"ShaderNodeVectorMath","Top / north / east shade",-420,-1750);dot.operation="DOT_PRODUCT"
    tree.links.new(squared.outputs[0],dot.inputs[0]);dot.inputs[1].default_value=(.42,.64,1.)
    sep=_node(tree,"ShaderNodeSeparateXYZ","Downward face",-650,-1950);tree.links.new(geo.outputs["Normal"],sep.inputs[0])
    neg=_math(tree,"Bottom only","MINIMUM",sep.outputs["Z"],0,-440,-1950)
    down=_math(tree,"Bottom shade","MULTIPLY",neg,.65,-220,-1950)
    shade=_math(tree,"Face light","ADD",dot.outputs["Value"],down,0,-1750)
    mul=_node(tree,"ShaderNodeMixRGB","Pixel texture x face light",200,-1750);mul.blend_type="MULTIPLY";mul.inputs[0].default_value=1
    tree.links.new(base.links[0].from_socket,mul.inputs[1]);tree.links.new(shade,mul.inputs[2])
    emit=_node(tree,"ShaderNodeEmission","Classic diffuse / brightness",435,-1750)
    tree.links.new(mul.outputs[0],emit.inputs["Color"]);emit.inputs["Strength"].default_value=.32
    # Preserve captured block emission and cutout alpha exactly as original.
    bs=emit.outputs[0]
    ec=bsdf.inputs.get("Emission Color");es=bsdf.inputs.get("Emission Strength")
    if ec and es and (ec.is_linked or es.is_linked):
        glow=_node(tree,"ShaderNodeEmission","Original block emission",435,-1950)
        for old,new in ((ec,glow.inputs["Color"]),(es,glow.inputs["Strength"])):
            if old.is_linked:tree.links.new(old.links[0].from_socket,new)
            else:new.default_value=old.default_value
        add=_node(tree,"ShaderNodeAddShader","Captured emissive block",660,-1830)
        tree.links.new(bs,add.inputs[0]);tree.links.new(glow.outputs[0],add.inputs[1]);bs=add.outputs[0]
    alpha=bsdf.inputs["Alpha"]
    if alpha.is_linked or alpha.default_value<1:
        transparent=_node(tree,"ShaderNodeBsdfTransparent","Original transparent pixels",660,-2100)
        mask=_node(tree,"ShaderNodeMixShader","Original alpha mask",880,-1900)
        if alpha.is_linked:tree.links.new(alpha.links[0].from_socket,mask.inputs[0])
        else:mask.inputs[0].default_value=alpha.default_value
        tree.links.new(transparent.outputs[0],mask.inputs[1]);tree.links.new(bs,mask.inputs[2]);bs=mask.outputs[0]
    mix=_node(tree,"ShaderNodeMixShader","Classic blend",1110,-1750)
    tree.links.new(original,mix.inputs[1]);tree.links.new(bs,mix.inputs[2])
    tree.links.new(mix.outputs[0],output.inputs["Surface"])
    return mix

def restore(mat):
    mix=_find(mat,"Classic blend")
    if not mix:return
    tree=mat.node_tree
    source=mix.inputs[1].links[0].from_socket if mix.inputs[1].is_linked else None
    if source:
        for link in list(mix.outputs[0].links):tree.links.new(source,link.to_socket)
    for n in list(tree.nodes):
        if TAG in n:tree.nodes.remove(n)

def sync(materials,amount,brightness):
    count=0
    for mat in materials:
        if mat.get("wb_render_type") not in {"opaque","cutout"}:continue
        # Older MCBlend exports predate the material-role tag. Only recognize
        # their exact original captured atlas/vertex-tint node fingerprint.
        if mat.get("wb_material_role")!="terrain":
            nodes=mat.node_tree.nodes
            tex=nodes.get("Minecraft Block Atlas")
            if not (tex and tex.type=="TEX_IMAGE" and tex.interpolation=="Closest"
                    and any(n.type=="VERTEX_COLOR" and n.layer_name=="Tint" for n in nodes)):continue
        if amount<=0:
            restore(mat);continue
        mix=install(mat)
        if mix:
            mix.inputs[0].default_value=amount
            _find(mat,"Classic diffuse / brightness").inputs["Strength"].default_value=brightness
            count+=1
    return count
