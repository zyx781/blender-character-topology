"""Isolated Cycles photography for create_character.py. Never changes a user's working scene."""
from pathlib import Path
import math
import numpy as np
import bpy
from mathutils import Vector
if __package__:
    from . import builder as kit
else:
    import builder as kit

VIEWS=('hero','front','back','side','portrait','arm','grip','clay','wire','palm','dorsal')
LABELS=('全身','正面','背面','侧面','脸部','肘与腕','持握区','无护腕','连续布线','掌侧','手背')
IDS={key:f'{i+1:02d}-{key}' for i,key in enumerate(VIEWS)}

def group(name):
    col=bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col

def add(col,name,data):
    ob=bpy.data.objects.new(name,data)
    col.objects.link(ob)
    return ob

def point(ob,pos,at):
    ob.location=pos
    ob.rotation_euler=(Vector(at)-Vector(pos)).to_track_quat('-Z','Y').to_euler()

def base_mat(name,c,roughness):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    m.diffuse_color=(*kit.srgb(c),1.)
    bs=next(x for x in m.node_tree.nodes if x.type=='BSDF_PRINCIPLED')
    bs.inputs['Base Color'].default_value=m.diffuse_color
    bs.inputs['Roughness'].default_value=roughness
    bs.inputs['Specular IOR Level'].default_value=.2
    return m

def graded(tree):
    node=tree.nodes.new
    link=tree.links.new
    xyz=node('ShaderNodeTexCoord')
    vec=node('ShaderNodeVectorMath')
    vec.operation='DISTANCE'
    vec.inputs[1].default_value=(.582,.665,0.)
    link(xyz.outputs['Window'],vec.inputs[0])
    ramp=node('ShaderNodeValToRGB')
    colors=ramp.color_ramp
    colors.interpolation='B_SPLINE'
    colors.elements[0].color=(*kit.srgb('8FA4B8'),1.)
    colors.elements[1].color=(*kit.srgb('172039'),1.)
    colors.elements[1].position=.91
    colors.elements.new(.456).color=(*kit.srgb('435675'),1.)
    link(vec.outputs['Value'],ramp.inputs['Fac'])
    xyz.location=(-1200,350)
    vec.location=(-960,370)
    ramp.location=(-708,368)
    return ramp.outputs['Color']

def stage(sc,col):
    world=sc.world=bpy.data.worlds.new('蓝灰摄影棚')
    world.use_nodes=True
    tree=world.node_tree
    node,link=tree.nodes.new,tree.links.new
    bg=next(a for a in tree.nodes if a.type=='BACKGROUND')
    end=next(a for a in tree.nodes if a.type=='OUTPUT_WORLD')
    bg.inputs[0].default_value=(.145,.178,.24,1.)
    bg.inputs[1].default_value=.38
    photo=node('ShaderNodeBackground')
    link(graded(tree),photo.inputs[0])
    photo.location=(-174,342)
    mix=node('ShaderNodeMixShader')
    ray=node('ShaderNodeLightPath')
    ray.location=(-517,749)
    mix.location=(156,255)
    end.location=(420,242)
    link(ray.outputs['Is Camera Ray'],mix.inputs[0])
    link(bg.outputs[0],mix.inputs[1])
    link(photo.outputs[0],mix.inputs[2])
    link(mix.outputs[0],end.inputs[0])
    m=base_mat('接影台','333C56',.59)
    g=m.node_tree
    node,link=g.nodes.new,g.links.new
    light=node('ShaderNodeEmission')
    light.location=(-155,374)
    link(graded(g),light.inputs[0])
    ray=node('ShaderNodeLightPath')
    ray.location=(-642,965)
    tex=node('ShaderNodeTexCoord')
    tex.location=(-1188,796)
    length=node('ShaderNodeVectorMath')
    length.operation='LENGTH'
    length.location=(-923,760)
    link(tex.outputs['Object'],length.inputs[0])
    a=node('ShaderNodeMapRange')
    a.interpolation_type='SMOOTHERSTEP'
    a.clamp=True
    a.inputs['From Min'].default_value=.381
    a.inputs['From Max'].default_value=2.024
    a.location=(-660,625)
    link(length.outputs['Value'],a.inputs[0])
    mult=node('ShaderNodeMath')
    mult.operation='MULTIPLY'
    mult.location=(-349,736)
    link(a.outputs[0],mult.inputs[0])
    link(ray.outputs['Is Camera Ray'],mult.inputs[1])
    mix=node('ShaderNodeMixShader')
    mix.location=(287,377)
    out=next(q for q in g.nodes if q.type=='OUTPUT_MATERIAL')
    out.location=(576,323)
    link(mult.outputs[0],mix.inputs[0])
    link(next(q for q in g.nodes if q.type=='BSDF_PRINCIPLED').outputs[0],mix.inputs[1])
    link(light.outputs[0],mix.inputs[2])
    link(mix.outputs[0],out.inputs[0])
    floor=bpy.data.meshes.new('地面')
    floor.from_pydata([(-60,-60,0),(60,-60,0),(60,60,0),(-60,60,0)],[],[(0,1,2,3)])
    floor.update()
    floor.materials.append(m)
    ob=add(col,'接影台',floor)
    ob.hide_select=True
    ob.display_type='WIRE'
    ob.visible_shadow=False

def lights(root):
    sc=bpy.context.scene
    col=group('摄影棚 · 光')
    sc.render.engine='CYCLES'
    sc.cycles.max_bounces=5
    sc.cycles.use_denoising=True
    sc.view_settings.view_transform='AgX'
    sc.view_settings.look='AgX - Medium High Contrast'
    sc.view_settings.exposure=-.29
    sc.render.image_settings.file_format='PNG'
    sc.render.image_settings.color_mode='RGB'
    sc.render.film_transparent=False
    sc.render.use_persistent_data=True
    sc.unit_settings.system='METRIC'
    sc.unit_settings.length_unit='CENTIMETERS'
    size=kit.settings(root).height/178.
    for name,loc,at,power,width,tint in [
        ('窗光',(-1.52,-1.93,2.60),(0,-.04,1.41),89,1.34,(1.,.812,.732)),
        ('柔光',(1.81,-1.35,1.55),(0,0,1.12),32,1.57,(.67,.77,1.)),
        ('轮廓光',(-1.05,1.32,2.19),(0,0,1.15),127,.84,(.47,.62,1.)),
        ('发梢',(1.85,.92,2.15),(0,0,1.46),116,.85,(1.,.695,.495)),
        ('足尖',(-1.16,-1.02,.96),(0,0,.18),14,.95,(.69,.77,1.)),
        ('眼神光',(.34,-1.19,1.82),(0,-.11,1.62),6.1,.55,(1.,.949,.838)),
        ('顶光',(.08,.05,3.23),(0,0,.26),41,.94,(.81,.88,1.))]:
        data=bpy.data.lights.new(name,'AREA')
        data.energy=power*size**2
        data.size=width*size
        data.shape='DISK'
        data.color=tint
        ob=add(col,name,data)
        point(ob,np.array(loc)*size,np.array(at)*size)
    stage(sc,col)
    bpy.context.view_layer.update()

def cloud(objects):
    data=[]
    for ob in objects:
        a=np.asarray(ob.matrix_world)
        data.append(kit.positions(ob.data)@a[:3,:3].T+a[:3,3])
    return np.vstack(data)

def cameras(root,layout=True):
    col=group('摄影棚 · 镜头')
    result={}
    cfg=kit.settings(root)
    h=cfg.height/178.
    skin=kit.body(root)
    p=cloud(kit.meshes(root))
    # Use one portrait aspect for the entire proof set so saved cameras stay usable in the editor.
    aspect=.8
    def make(key,az,el,xyz,margin=1.12,span=0.,bias=0.):
        az,el=np.radians([az,el])
        c,s=math.cos(az),math.sin(az)
        right=np.array([c,s,0])
        front=np.array([s*math.cos(el),-c*math.cos(el),math.sin(el)])
        up=np.cross(front,right)
        R=np.stack((right,up,front),axis=1)
        uvw=np.asarray(xyz).reshape(-1,3)@R
        lo,hi=uvw.min(0),uvw.max(0)
        size=max(span,margin*max((hi-lo)[0]/aspect,(hi-lo)[1]))
        center=(lo+hi)*.5
        center[0]+=np.clip(bias,-.5,.5)*(size*aspect-(hi-lo)[0])
        center=center@R.T
        tag=IDS[key]+' · '+LABELS[VIEWS.index(key)]
        data=bpy.data.cameras.new(tag)
        data.type='ORTHO'
        data.ortho_scale=size
        data.passepartout_alpha=1.
        ob=add(col,tag,data)
        point(ob,center+front*4.,center)
        ob['ct_view']=key
        result[key]=ob
        return ob
    make('hero',14.,5.6,p,1.093,bias=.138 if cfg.holding else 0.)
    on_sheet=kit.matches_sheet(cfg)
    plate=kit.reference(root,cfg)
    mid=plate.elevation(plate.data['page'][1]*.5)
    for key,ang in [('front',0.),('back',180.),('side',90.)]:
        if on_sheet:
            make(key,ang,0.,[0.,0.,mid],span=plate.scale*plate.data['page'][1])
        else:
            make(key,ang,0.,p,1.093)
    make('portrait',12.+cfg.turn,3.8,np.array(skin['head_origin'])+[0.,0.,.003*h],span=.477*h*cfg.head)
    sh,el,wr=[np.array(skin[x+'.R']) for x in ('shoulder','elbow','wrist')]
    center=np.array(skin.get('grip_origin',wr+.31*(wr-el)))
    for key in ('arm','clay','wire'):
        make(key,-100.,4.,[el+.37*(sh-el),el,wr,center+.75*(center-wr)],margin=1.39,span=.63*h)
    for key,angle in [('grip',17.),('palm',34. if cfg.holding else 49.),('dorsal',-119.)]:
        make(key,angle,5.,center+[0.,0.,.018*h],span=(.325 if cfg.holding else .367)*h)
    sc=bpy.context.scene
    sc.camera=result['front' if on_sheet else 'hero']
    sc.render.resolution_x=1280
    sc.render.resolution_y=1600
    sc.render.resolution_percentage=100
    sc.cycles.samples=32
    for screen in (bpy.data.screens if layout else ()): 
        for area in screen.areas:
            if area.type=='VIEW_3D':
                space=area.spaces.active
                space.overlay.show_overlays=False
                space.region_3d.view_distance=2.6*h
                space.region_3d.view_location=(0.,0.,.91*h)
                space.region_3d.view_perspective='CAMERA'
                space.shading.color_type='MATERIAL'
                space.shading.show_cavity=True
                space.shading.cavity_type='WORLD'
    bpy.context.view_layer.update()
    return result

def device(method):
    # Only the disposable offline rendering process may choose a local compute backend.
    scene=bpy.context.scene
    scene.cycles.device='CPU'
    if method=='cpu':
        return 'CPU'
    for name in ('OPTIX','CUDA','HIP','METAL','ONEAPI'):
        try:
            p=bpy.context.preferences.addons['cycles'].preferences
            p.compute_device_type=name
            devices=p.get_devices_for_type(name)
            if any(d.type==name for d in devices):
                for d in devices:
                    d.use=d.type==name
                scene.cycles.device='GPU'
                return name
        except (KeyError,TypeError,RuntimeError,AttributeError):
            continue
    return 'CPU'

def render(root,folder,views,samples,height,compute):
    """Called only after the CLI has saved, re-opened and checked the project."""
    if __package__:
        from .wire import topology_material
    else:
        from wire import topology_material
    folder=folder.resolve()
    folder.mkdir(parents=True,exist_ok=True)
    sc=bpy.context.scene
    objs=kit.meshes(root)
    skin=kit.body(root)
    cameras={o['ct_view']:o for o in sc.objects if o.type=='CAMERA' and 'ct_view' in o}
    sc.render.resolution_x=round(.8*height)
    sc.render.resolution_y=height
    sc.cycles.samples=samples
    sc.cycles.use_denoising=not sc.get('ct_cel',False)
    active=device(compute)
    print('Compute',active,flush=True)
    def photograph(key):
        path=folder/(IDS[key]+'.png')
        if path.exists():
            raise FileExistsError(path)
        sc.camera=cameras[key]
        sc.render.filepath=str(path)
        try:
            bpy.ops.render.render(write_still=True)
        except RuntimeError:
            if sc.cycles.device=='CPU':
                raise
            sc.cycles.device='CPU'
            bpy.ops.render.render(write_still=True)
        if not path.is_file() or path.stat().st_size<512:
            raise IOError('Missing image '+str(path))
        print('View:',key,path,flush=True)
    for key in VIEWS:
        if key in views and key not in ('wire','clay'):
            photograph(key)
    if 'wire' in views or 'clay' in views:
        # Same camera as "arm". Remove the bracer for inspection. Hands remain part of the full skin.
        for o in objs:
            if o['part'] in ('cuff','prop'):
                o.hide_render=True
        if sc.get('ct_cel'):
            # Keep technical inspection passes free of screen contours and directional stylization.
            sc.render.use_compositing=False
            sc.cycles.use_denoising=True
            sc.cycles.max_bounces=4
            sc.view_settings.view_transform='AgX'
            sc.view_settings.look='AgX - Medium High Contrast'
            sc.view_settings.exposure=-.29
            for ob in sc.objects:
                if ob.type=='LIGHT':
                    ob.hide_render=(ob.data.type=='SUN')
            for ma in {m for ob in objs for m in ob.data.materials if m}:
                sw=ma.node_tree.nodes.get('CT · 模式')
                if sw:sw.inputs[0].default_value=0.
        clay=base_mat('造型检查','C7AC9D',.58)
        for i in range(len(skin.data.materials)):
            skin.data.materials[i]=clay
        if 'clay' in views:
            photograph('clay')
        if 'wire' in views:
            topology_material(skin)
            photograph('wire')
