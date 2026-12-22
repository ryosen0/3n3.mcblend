"""Non-destructive scene look, exact water-face targeting, and a bypassable camera grade."""
import math

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, PointerProperty


PRESETS = {
    'POCKET': dict(sun=.65, angle=.8, elevation=60, azimuth=35, ambient=.55,
                   sky=(.35,.48,.96), light=(1,1,1), water=0., water_color=(.038,.24,.62),
                   rough=1., clarity=0., waves=0., speed=.21, mist=1., mist_color=(.35,.48,.96),
                   mist_start=18, far=64, sat=1.0, exposure=0., grain=0., soften=0.,
                   classic_faces=1., classic_brightness=.43),
    'DAYLIGHT': dict(sun=2.65, angle=5.0, elevation=53, azimuth=30, ambient=.78,
                   sky=(.55,.77,1), light=(1,.96,.82), water=1., water_color=(.028,.32,.68),
                   rough=.26, clarity=.48, waves=.047, speed=.29, mist=.06, mist_color=(.65,.82,.98),
                   far=250, sat=1.15, exposure=.32, grain=0., soften=0.),
    'CINEMA': dict(sun=3.1, angle=8.5, elevation=23, azimuth=-38, ambient=.27,
                   sky=(.32,.54,.91), light=(1,.74,.47), water=1., water_color=(.023,.16,.28),
                   rough=.13, clarity=.64, waves=.11, speed=.52, mist=.13, mist_color=(.56,.66,.82),
                   far=210, sat=.95, exposure=-.04, grain=.04, soften=.02),
    'GOLDEN': dict(sun=2.2, angle=12., elevation=14, azimuth=48, ambient=.40,
                   sky=(.64,.53,.74), light=(1,.65,.36), water=1., water_color=(.07,.26,.38),
                   rough=.24, clarity=.46, waves=.065, speed=.31, mist=.15, mist_color=(.80,.58,.47),
                   far=180, sat=1.08, exposure=.10, grain=.035, soften=.035),
    'NIGHT': dict(sun=.16, angle=4., elevation=40, azimuth=-65, ambient=.14,
                   sky=(.045,.085,.24), light=(.43,.57,1.), water=1., water_color=(.022,.08,.23),
                   rough=.28, clarity=.48, waves=.07, speed=.23, mist=.11, mist_color=(.08,.12,.27),
                   far=105, sat=.9, exposure=.07, grain=.035, soften=.03),

}
TAG = "mcblend_look_node"


def _add(tree, typ, role, x=0, y=0):
    node=tree.nodes.new(typ)
    node[TAG]=role
    node.label=role
    node.location=(x,y)
    return node


def _find(tree, role):
    return next((n for n in tree.nodes if n.get(TAG)==role),None)


def _bind_wave_driver(mat,noise):
    if noise is None:return
    scene=bpy.context.scene
    sock=noise.inputs["W"]
    try:sock.driver_remove("default_value")
    except (RuntimeError,TypeError):pass
    driver=sock.driver_add("default_value").driver
    driver.type="SCRIPTED"
    var=driver.variables.new();var.name="rate";var.type="SINGLE_PROP"
    var.targets[0].id_type="MATERIAL";var.targets[0].id=mat
    var.targets[0].data_path='["mcblend_wave_speed"]'
    for name,path in (("timeline_fps","render.fps"),("fps_base","render.fps_base")):
        v=driver.variables.new();v.name=name;v.type="SINGLE_PROP"
        v.targets[0].id_type="SCENE";v.targets[0].id=scene;v.targets[0].data_path=path
    mat["mcblend_wave_speed"]=.21
    mat["wb_look_wave_fps_aware"]=True
    driver.expression="(frame-1)*rate*fps_base/timeline_fps"


def _water_group(mat):
    tree=mat.node_tree
    factor=_find(tree,'Water amount')
    if factor:
        if not mat.get("wb_look_wave_fps_aware"):_bind_wave_driver(mat,_find(tree,"Wave shape"))
        return factor
    out=next((n for n in tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    if out is None or not out.inputs['Surface'].links:
        return None
    original=out.inputs['Surface'].links[0].from_socket
    attr=_add(tree,'ShaderNodeAttribute','Water face mask',-490,-950)
    attr.attribute_name='wb_water'
    factor=_add(tree,'ShaderNodeMath','Water amount',-200,-940)
    factor.operation='MULTIPLY'
    tree.links.new(attr.outputs['Fac'],factor.inputs[0])
    noise=_add(tree,'ShaderNodeTexNoise','Wave shape',-470,-1130)
    noise.noise_dimensions='4D'
    noise.inputs['Scale'].default_value=7
    noise.inputs['Detail'].default_value=2
    _bind_wave_driver(mat,noise)
    bump=_add(tree,'ShaderNodeBump','Water ripples',-140,-1140)
    bump.inputs['Distance'].default_value=.15
    tree.links.new(noise.outputs['Fac'],bump.inputs['Height'])
    shader=_add(tree,'ShaderNodeBsdfPrincipled','Water finish',130,-880)
    shader.inputs['IOR'].default_value=1.333
    shader.inputs['Coat Weight'].default_value=.25
    tree.links.new(bump.outputs['Normal'],shader.inputs['Normal'])
    color=_add(tree,'ShaderNodeMixRGB','Water tint blend',-145,-1310)
    color.inputs[0].default_value=.67
    base=next((n for n in tree.nodes if n.type=='MIX_RGB' and n.blend_type=='MULTIPLY'),None)
    if base:tree.links.new(base.outputs[0],color.inputs[1])
    else:color.inputs[1].default_value=(.03,.22,.38,1)
    tree.links.new(color.outputs[0],shader.inputs['Base Color'])
    tree.links.new(color.outputs[0],shader.inputs['Emission Color'])
    shader.inputs['Emission Strength'].default_value=.24
    mix=_add(tree,'ShaderNodeMixShader','Water only',540,-380)
    tree.links.new(factor.outputs[0],mix.inputs[0])
    tree.links.new(original,mix.inputs[1])
    tree.links.new(shader.outputs[0],mix.inputs[2])
    tree.links.new(mix.outputs[0],out.inputs['Surface'])
    return factor


def _get_tree(scene, create=False):
    # Blender 5.0 made compositor node trees reusable standalone data blocks.
    if bpy.app.version >= (5,0,0):
        tree=scene.compositing_node_group
        if tree is None and create:
            tree=bpy.data.node_groups.new("MCBlend | Camera compositor","CompositorNodeTree")
            scene.compositing_node_group=tree
            tree.interface.new_socket(name="Image",in_out="OUTPUT",socket_type="NodeSocketColor")
        if create and tree is not None and tree.users>1:
            tree=tree.copy()
            scene.compositing_node_group=tree
        return tree
    if create:scene.use_nodes=True
    return scene.node_tree


def _camera_nodes(scene):
    modern=bpy.app.version >= (5,0,0)
    tree=_get_tree(scene,True)
    bypass=_find(tree,'MCBlend camera effect')
    if bypass:return tree
    if modern:
        out=next((n for n in tree.nodes if n.type=='GROUP_OUTPUT' and n.is_active_output),None)
        if out is None:
            out=tree.nodes.new('NodeGroupOutput')
        socket=next((i for i in out.inputs if i.bl_idname=='NodeSocketColor'),None)
        if socket is None:
            tree.interface.new_socket(name="Image",in_out="OUTPUT",socket_type="NodeSocketColor")
            socket=next(i for i in out.inputs if i.bl_idname=='NodeSocketColor')
    else:
        out=next((n for n in tree.nodes if n.type=='COMPOSITE'),None)
        if out is None:out=tree.nodes.new('CompositorNodeComposite')
        socket=out.inputs['Image']
    layer=next((n for n in tree.nodes if n.type=='R_LAYERS' and n.scene in (None,scene)),None)
    if layer is None:layer=tree.nodes.new('CompositorNodeRLayers')
    prior=socket.links
    source=prior[0].from_socket if prior else layer.outputs['Image']
    hue=_add(tree,'CompositorNodeHueSat','Colour and exposure',0,-460)
    tree.links.new(source,hue.inputs['Image'])
    blur=_add(tree,'CompositorNodeBlur','Lens softness',245,-460)
    if hasattr(blur,'filter_type'):blur.filter_type='GAUSS'
    tree.links.new(hue.outputs['Image'],blur.inputs['Image'])
    haze=_add(tree,'ShaderNodeMapRange' if modern else 'CompositorNodeMapRange','Haze distance',0,-745)
    vl=scene.view_layers.get(layer.layer)
    if vl is not None:
        vl.use_pass_z=True
        if 'Depth' in layer.outputs:tree.links.new(layer.outputs['Depth'],haze.inputs['Value'])
    if hasattr(haze,'clamp'):haze.clamp=True
    elif hasattr(haze,'use_clamp'):haze.use_clamp=True
    blend_node='ShaderNodeMixRGB' if modern else 'CompositorNodeMixRGB'
    mist=_add(tree,blend_node,'Distance haze',485,-460)
    tree.links.new(haze.outputs[0],mist.inputs[0])
    tree.links.new(blur.outputs['Image'],mist.inputs[1])
    if modern:
        texture=_add(tree,'ShaderNodeTexNoise','Film grain pattern',258,-805)
        texture.noise_dimensions='4D'
        texture.inputs['Scale'].default_value=225
        texture.inputs['Detail'].default_value=0
        texture.inputs['W'].driver_add('default_value').driver.expression='frame * 0.317'
        # Noise is evaluated natively over compositor image coordinates.
        grain_output=texture.outputs['Factor']
    else:
        texture=_add(tree,'CompositorNodeTexture','Film grain pattern',258,-805)
        tex=bpy.data.textures.new('MCBlend fine grain',type='CLOUDS')
        tex.noise_scale=.0075;tex.noise_depth=0;texture.texture=tex
        texture.inputs['Offset'].driver_add('default_value',0).driver.expression='frame * 0.317'
        grain_output=texture.outputs['Color']
    grain=_add(tree,blend_node,'Film grain strength',720,-450)
    grain.blend_type='SOFT_LIGHT'
    tree.links.new(mist.outputs[0],grain.inputs[1])
    tree.links.new(grain_output,grain.inputs[2])
    bypass=_add(tree,blend_node,'MCBlend camera effect',950,-380)
    tree.links.new(source,bypass.inputs[1])
    tree.links.new(grain.outputs[0],bypass.inputs[2])
    tree.links.new(bypass.outputs[0],socket)
    return tree


def selected(scene):
    state=getattr(scene,'mcblend_ui',None)
    shot=state.shot if state else None
    return shot if shot and shot.get('wb_anchor') and shot.get('wb_manifest') else None


def _ensure_light(shot):
    lighting=next((c for c in shot.children if c.get('wb_look_lighting')),None)
    if lighting is None:
        lighting=bpy.data.collections.new('MCBlend | Lighting')
        lighting['wb_look_lighting']=True
        shot.children.link(lighting)
    sun=next((o for o in lighting.objects if o.get('wb_look_sun')),None)
    if sun is None:
        lamp=bpy.data.lights.new('MCBlend Sun','SUN')
        sun=bpy.data.objects.new('MCBlend Sun',lamp)
        lighting.objects.link(sun)
        sun['wb_look_sun']=True
        sun.parent=shot['wb_anchor']
    return sun


def water_materials(shot):
    seen=set()
    for obj in shot.all_objects:
        if obj.type!='MESH' or not obj.data.get('wb_has_water'):continue
        for slot in obj.material_slots:
            mat=slot.material
            if mat and mat.get('wb_render_type')=='translucent' and mat.as_pointer() not in seen:
                seen.add(mat.as_pointer())
                yield mat


def _surface_materials(shot):
    """Only captured materials that are not shared by objects outside this shot."""
    own={o.as_pointer() for o in shot.all_objects}
    candidates={}
    for obj in shot.all_objects:
        if obj.type!="MESH":continue
        for slot in obj.material_slots:
            mat=slot.material
            if mat and mat.use_nodes and (mat.get("wb_render_type") or
                   mat.name.startswith("MCBlend Actual Mob | ") or mat.get("wb_model_material")):
                candidates[mat.as_pointer()]=mat
    if not candidates:return []
    for obj in bpy.data.objects:
        if obj.as_pointer() in own or obj.type!="MESH":continue
        for slot in obj.material_slots:
            if slot.material:candidates.pop(slot.material.as_pointer(),None)
    return list(candidates.values())


def _surface_restore(mat):
    import json
    raw=mat.get("wb_look_surface_original")
    if not raw:return
    tree=mat.node_tree
    for node_name,socket,value in json.loads(raw):
        node=tree.nodes.get(node_name) if tree else None
        if not node:continue
        inp=node.outputs.get("Value") if socket=="__OUTPUT__" else node.inputs.get(socket)
        if inp is not None and (socket=="__OUTPUT__" or not inp.is_linked):inp.default_value=value
    del mat["wb_look_surface_original"]


def _surface_sync(shot,state):
    import json
    count=0
    for mat in _surface_materials(shot):
        if not state.surface_controls:
            _surface_restore(mat);continue
        tree=mat.node_tree;old=mat.get("wb_look_surface_original")
        saved=json.loads(old) if old else [];keys={(x[0],x[1]) for x in saved};changed=False
        for node in tree.nodes:
            if node.get(TAG):continue # water finish is independently adjustable
            targets=[]
            if node.type=="BSDF_PRINCIPLED":
                targets=[("Roughness",state.surface_roughness),("Specular IOR Level",state.surface_specular)]
            if node.type=="VALUE" and node.name=="Emissive Strength":targets=[("__OUTPUT__",state.block_glow)]
            for name,val in targets:
                sock=node.outputs.get("Value") if name=="__OUTPUT__" else node.inputs.get(name)
                if sock is None or (name!="__OUTPUT__" and sock.is_linked):continue
                if (node.name,name) not in keys:saved.append([node.name,name,float(sock.default_value)]);keys.add((node.name,name))
                sock.default_value=val;changed=True
        if changed:mat["wb_look_surface_original"]=json.dumps(saved,separators=(",",":"));count+=1
    state.surface_count=count


def _isolate_shared_water(shot):
    own={o.as_pointer() for o in shot.all_objects}
    outside={slot.material.as_pointer() for obj in bpy.data.objects if obj.type=="MESH" and obj.as_pointer() not in own for slot in obj.material_slots if slot.material}
    variants={}
    for obj in shot.all_objects:
        if obj.type!="MESH" or not obj.data.get("wb_has_water"):continue
        for slot in obj.material_slots:
            mat=slot.material
            if not mat or mat.get("wb_render_type")!="translucent" or mat.as_pointer() not in outside:continue
            key=mat.as_pointer()
            if key not in variants:
                variant=mat.copy();variant.name=mat.name+" | Shot Water"
                if _find(variant.node_tree,"Wave shape"):
                    _bind_wave_driver(variant,_find(variant.node_tree,"Wave shape"))
                variants[key]=variant
            slot.link="OBJECT";slot.material=variants[key]


def install(scene, shot):
    state=scene.mcblend_look
    if state.owned_world is None:
        state.owned_world=bpy.data.worlds.new('MCBlend | Sky Color')
        state.owned_world.use_nodes=True
    if scene.world != state.owned_world:
        state.previous_world=scene.world
    _ensure_light(shot)
    _camera_nodes(scene)
    _isolate_shared_water(shot)
    for mat in water_materials(shot):_water_group(mat)
    state.owned_shot=shot
    state.active=True
    sync(state,scene)
    return sum(1 for _ in water_materials(shot))


def sync(state, scene):
    if not state.active:return
    shot=state.owned_shot
    if shot:
        for collection in shot.children:
            if not collection.get('wb_look_lighting'):continue
            for obj in collection.objects:
                if obj.get('wb_look_sun'):
                    obj.data.energy=state.sun
                    obj.data.angle=math.radians(state.angle)
                    obj.data.color=state.light
                    obj.rotation_euler=(math.radians(90-state.elevation),0,math.radians(state.azimuth))
        for mat in water_materials(shot):
            tree=mat.node_tree
            amount=_find(tree,'Water amount')
            if amount is None:continue
            amount.inputs[1].default_value=state.water
            shader=_find(tree,'Water finish')
            shader.inputs['Roughness'].default_value=state.rough
            shader.inputs['Transmission Weight'].default_value=state.clarity
            _find(tree,'Water tint blend').inputs[2].default_value=(*state.water_color,1)
            _find(tree,'Water ripples').inputs['Strength'].default_value=state.waves
            mat['mcblend_wave_speed']=state.speed if mat.get('wb_look_wave_fps_aware') else state.speed*scene.render.fps_base/scene.render.fps
            _find(tree,'Water tint blend').inputs[0].default_value=state.water_tint
            shader.inputs['Emission Strength'].default_value=state.water_glow
    if shot:
        _surface_sync(shot,state)
        from . import pocket
        state.classic_count=pocket.sync(_surface_materials(shot),state.classic_faces,state.classic_brightness)
    if state.owned_world:
        if state.use_sky:
            scene.world=state.owned_world
            background=next(n for n in state.owned_world.node_tree.nodes if n.type=='BACKGROUND')
            background.inputs[0].default_value=(*state.sky,1)
            background.inputs[1].default_value=state.ambient
        elif scene.world==state.owned_world:
            scene.world=state.previous_world
    tree=_get_tree(scene)
    if tree and _find(tree,'MCBlend camera effect'):
        _find(tree,'MCBlend camera effect').inputs[0].default_value=float(state.use_camera)
        grade=_find(tree,'Colour and exposure')
        grade.inputs['Saturation'].default_value=state.sat
        grade.inputs['Value'].default_value=2**state.exposure
        blur=_find(tree,'Lens softness')
        if isinstance(blur.inputs['Size'].default_value,float):
            # Legacy compositor blur uses pixel dimensions and a scalar multiplier.
            blur.size_x=blur.size_y=round(2.0*state.soften)
            blur.inputs['Size'].default_value=1.0
        else:blur.inputs['Size'].default_value=(2.0*state.soften,)*2
        fog=_find(tree,'Haze distance')
        scale=float(shot.get('wb_scale',1)) if shot else 1
        fog.inputs['From Min'].default_value=min(state.mist_start,state.far-1)*scale
        fog.inputs['From Max'].default_value=max(state.mist_start+1,state.far)*scale
        fog.inputs['To Max'].default_value=state.mist
        _find(tree,'Distance haze').inputs[2].default_value=(*state.mist_color,1)
        _find(tree,'Film grain strength').inputs[0].default_value=state.grain


def _update(state, context):
    sync(state, state.id_data)


def num(name, default, lo, hi):
    return FloatProperty(name=name,default=default,min=lo,max=hi,update=_update)


def col(name, default):
    return FloatVectorProperty(name=name,default=default,min=0,max=1,size=3,subtype='COLOR',update=_update)


class MCBLEND_PG_look(bpy.types.PropertyGroup):
    preset: EnumProperty(name='Look',items=[
        ('POCKET','Pocket 2012','Classic pixel face shading, cold sky and short distance fog'),
        ('CINEMA','Cinema','Directional lighting, clearer water and a clean camera'),
        ('DAYLIGHT','Daylight','Clean vibrant editing look without grain or softness'),
        ('GOLDEN','Golden Hour','Warm sunset lighting'),
        ('NIGHT','Moonlit Night','Cool nighttime lighting')])
    active: BoolProperty(default=False,options={'HIDDEN'})
    surface_controls: BoolProperty(name="Adjust Materials",default=False,update=_update)
    surface_count: bpy.props.IntProperty(default=0,options={'HIDDEN'})
    surface_roughness: num("Roughness",.90,0,1)
    surface_specular: num("Specular",.20,0,1)
    block_glow: num("Block Emission",3.0,0,20)
    water_tint: num("Water Tint Strength",.67,0,1)
    water_glow: num("Water Emission",.24,0,2)

    classic_faces: num("Classic Face Shading",0.,0,1)
    classic_brightness: num("Classic Face Brightness",.32,.05,2.)
    classic_count: bpy.props.IntProperty(default=0,options={'HIDDEN'})
    mist_start: num("Haze Start (blocks)",8,0,4095)

    advanced: BoolProperty(name='Fine Tuning',default=False)
    use_camera: BoolProperty(name='Camera Effects',default=True,update=_update)
    use_sky: BoolProperty(name='Custom Sky Color',default=True,update=_update)
    owned_shot: PointerProperty(type=bpy.types.Collection)
    owned_world: PointerProperty(type=bpy.types.World)
    previous_world: PointerProperty(type=bpy.types.World)
    sun: num('Sun Intensity',1.65,0,20)
    angle: num('Shadow Softness',3,0,45)
    elevation: num('Sun Elevation',42,-10,90)
    azimuth: num('Sun Azimuth',35,-180,180)
    ambient: num('Sky Fill',.48,0,5)
    sky: col('Sky Color',(.41,.63,.94))
    light: col('Sun Color',(1,.88,.68))
    water: num('Water Effects',.85,0,1)
    water_color: col('Water Color',(.038,.20,.43))
    rough: num('Water Roughness',.42,0,1)
    clarity: num('Water Clarity',.2,0,1)
    waves: num('Ripple Strength',.035,0,1)
    speed: num('Ripple Speed',.21,0,8)
    mist: num('Haze',.27,0,1)
    mist_color: col('Haze Color',(.49,.68,.91))
    far: num('Haze Distance (blocks)',115,9,4096)
    sat: num('Saturation',1.1,0,2)
    exposure: num('Exposure',.1,-3,3)
    grain: num('Grain',.13,0,1)
    soften: num('Image Softness',.19,0,2)


class MCBLEND_OT_apply_look(bpy.types.Operator):
    bl_idname='mcblend.apply_look'
    bl_label='Apply Look'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,context):
        return selected(context.scene) is not None

    def execute(self, context):
        scene=context.scene
        state=scene.mcblend_look
        if state.active:
            bpy.ops.mcblend.disable_look()
        state.active=False
        state.water_tint=.67;state.water_glow=.24
        state.classic_faces=0.;state.classic_brightness=.32;state.mist_start=8
        for k,v in PRESETS[state.preset].items():setattr(state,k,v)
        count=install(scene,selected(scene))
        self.report({'INFO'},'Look applied' if count else 'Look applied. No water in this region.')
        return {'FINISHED'}


class MCBLEND_OT_disable_look(bpy.types.Operator):
    bl_idname='mcblend.disable_look'
    bl_label='Disable Look'
    bl_options={'REGISTER','UNDO'}

    def execute(self, context):
        scene=context.scene
        state=scene.mcblend_look
        if scene.world==state.owned_world:scene.world=state.previous_world
        tree=_get_tree(scene)
        if tree:
            node=_find(tree,'MCBlend camera effect')
            if node:node.inputs[0].default_value=0
        shot=state.owned_shot
        if shot:
            from . import pocket
            for mat in _surface_materials(shot):
                _surface_restore(mat);pocket.restore(mat)
            state.classic_count=0
            state.surface_count=0
            for c in shot.children:
                if c.get('wb_look_lighting'):
                    for o in c.objects:
                        if o.get('wb_look_sun'):o.data.energy=0
            for mat in water_materials(shot):
                n=_find(mat.node_tree,'Water amount')
                if n:n.inputs[1].default_value=0
        state.active=False
        state.owned_shot=None
        return {'FINISHED'}


class MCBLEND_PT_look(bpy.types.Panel):
    bl_label='Lighting and Camera Look'
    bl_idname='MCBLEND_PT_look'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='MCBlend'
    bl_options={'DEFAULT_CLOSED'}
    bl_order=3

    def draw(self,context):
        layout=self.layout
        state=context.scene.mcblend_look
        if selected(context.scene) is None:
            layout.label(text='Import a shot first',icon='INFO')
            return
        layout.prop(state,'preset')
        layout.operator('mcblend.apply_look',icon='SHADING_RENDERED')
        if not state.active:return
        layout.label(text='Camera effects are visible in renders',icon='INFO')
        for k in ('sun','water','mist','grain'):
            layout.prop(state,k,slider=True)
        layout.prop(state,'advanced')
        if state.advanced:
            for title,keys in [('Lighting',('angle','elevation','azimuth','light','use_sky','ambient','sky')),
                               ('Water',('water_color','water_tint','rough','clarity','waves','speed','water_glow')),
                               ('Camera',('use_camera','mist_color','mist_start','far','sat','exposure','soften'))]:
                box=layout.box()
                box.label(text=title)
                for key in keys:box.prop(state,key)
        box=layout.box()
        box.label(text='Classic Pocket face shading')
        box.prop(state,'classic_faces')
        if state.classic_faces>0:
            box.prop(state,'classic_brightness')
            box.label(text=f'Captured materials: {state.classic_count}')
            box.label(text='Lower blend to use custom lights', icon='INFO')
        box.prop(state,'surface_controls')
        if state.surface_controls:
            box.label(text=f"Materials: {state.surface_count}")
            for key in ('surface_roughness','surface_specular','block_glow'):box.prop(state,key)
            box.label(text="Shared shaders are preserved",icon='INFO')
        layout.operator('mcblend.disable_look',icon='LOOP_BACK')


CLASSES=(MCBLEND_PG_look,MCBLEND_OT_apply_look,MCBLEND_OT_disable_look,MCBLEND_PT_look)


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.Scene.mcblend_look=PointerProperty(type=MCBLEND_PG_look)


def unregister():
    del bpy.types.Scene.mcblend_look
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)


