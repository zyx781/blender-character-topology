"""Parametric single-surface character creation for Blender 4.5. No external Python packages."""
from dataclasses import dataclass, asdict
from functools import lru_cache
import json
import math
import re
from pathlib import Path
from uuid import uuid4
import bpy
import numpy as np
from mathutils import Matrix

if __package__:
    from . import hm08, audit_pose, audit_skin, turnaround, draft
else:
    import hm08, audit_pose, audit_skin, turnaround, draft

VERSION = '2.0.0'
DATA = Path(__file__).resolve().parents[1]/'assets'/'characters'
if __package__:
    from .model_spec import Settings, PRESETS, RANGES, COLORS, PALETTES
else:
    from model_spec import Settings, PRESETS, RANGES, COLORS, PALETTES
PARTS = ('body','prop','face','hair','cloth','cuff','shoe')
DRESS = ('cloth','cuff','shoe')
REFERENCE = '.ct_seed'
SKIN_REFERENCE = '.ct_complexion'

def default(preset):
    ref=turnaround.read(preset)
    return Settings(preset=preset,height=float(ref.data['nominal_cm']))

def neutral(cfg):
    return (not cfg.holding and max(abs(cfg.spread),abs(cfg.bend),abs(cfg.left_bend),
                                    abs(cfg.turn))<1.e-5)

def matches_sheet(cfg):
    base=default(cfg.preset)
    return neutral(cfg) and all(abs(getattr(cfg,n)-getattr(base,n))<1.e-5 for n in RANGES if n!='height')

def positions(mesh):
    a=np.empty(len(mesh.vertices)*3,np.float32)
    mesh.vertices.foreach_get('co',a)
    return a.reshape(-1,3)

def _read(attr,count=3):
    a=np.empty(len(attr.data)*count,np.float32)
    attr.data.foreach_get('vector' if count==3 else 'color',a)
    return a.reshape(-1,count)

def _attr(mesh,name,data):
    v=mesh.attributes.new(name=name,type='FLOAT_VECTOR',domain='POINT')
    if v.name!=name:
        raise RuntimeError('Attribute already in use: '+name)
    v.data.foreach_set('vector',np.ascontiguousarray(data,dtype=np.float32).ravel())

def step(x0,x1,x):
    a=np.clip((x-x0)/(x1-x0),0.,1.)
    return a*a*(3.-2.*a)

def norm(v):
    return np.linalg.norm(v,axis=-1)

def rotation(deg,axis):
    return np.asarray(Matrix.Rotation(math.radians(float(deg)),3,axis))

def rotate(p,center,rot,w):
    return p+((p-center)@(rot.T-np.eye(3)))*np.asarray(w)[...,None]

@lru_cache(maxsize=1)
def arm_region():
    # A hand and thigh may be close in space. Never let a forearm edit spread into the leg.
    _,weights=hm08.joint_data(hm08.geometry()[0])
    out=np.zeros(13380)
    for key,rows in weights.items():
        if key.startswith(('upperarm','lowerarm','metacarpal','finger','wrist')):
            for i,w in rows:
                if i<len(out):
                    out[i]+=w
    return step(.005,.54,out)

def deform(src,part,cfg,ref):
    """A single continuous deformation field, with rigid distal frames for fingers and held items.
    Source and rest data use meters. Height normalization is the final operation.
    """
    p=np.array(src,dtype=np.float64,copy=True)
    x,y,z=p.T.copy()
    middle=0.
    offset=x-middle
    # These local shape edits are also applied to every lid, eyelash, lip line and hair root.
    if part in ('body','face','hair','guide','cloth') and z.max()>1.46:
        origin=np.array(ref['head_origin'])
        R=np.array(ref['head_basis']).reshape(3,3)
        unit=np.array(ref.get('head_axes',ref['head_scale']))*.01
        h=(p-origin)@R/unit
        u,v,w=h.T.copy()
        ab=np.abs(u)
        jaw=step(-.6,-5.9,w)*step(-12.,-8.3,w)*step(1.,-3.,v)
        h[:,0]+=u*(cfg.jaw-1.)*jaw
        # Keep the eyeball, tear duct and eyelid rim on the same spatial mapping.
        eye=step(5.5,1.9,np.hypot((ab-3.59)*.74,w))*step(-1.,-5.,v)*step(0.,.84,ab)
        h[:,0]+=(ab-3.59)*np.sign(u)*eye*(cfg.eyes-1.)
        h[:,2]+=w*eye*(cfg.eyes-1.)
        h[:,2]+=.29*cfg.smile*step(.24,2.22,ab)*step(4.1,2.58,ab)*np.exp(-((w+6.65)/1.31)**2)*step(-4.,-6.,v)
        # Feather along the neck and below the jaw, never at a visible face seam.
        f=1. if part in ('hair','face') else step(origin[2]-.148,origin[2]-.095,z)*step(.166,.110,np.abs(offset))
        scalp=origin+(h*unit*cfg.head)@R.T
        axis=origin+R@np.array([0.,.012,-.077])
        turned=rotate(scalp,axis,rotation(cfg.turn,'Z'),1.)
        p+=(turned-p)*np.asarray(f)[...,None]
    # Move the wrist cross section only. Tip and palm positions must stay relative to the grip.
    if cfg.wrist!=1. and part in ('body','cuff','guide'):
        for side in ('R','L'):
            wrist=np.array(ref['wrist.'+side])
            axis=np.array(ref['elbow.'+side])-wrist
            axis/=norm(axis)
            q=p-wrist
            t=q@axis
            r=q-t[:,None]*axis
            g=step(-.021,.002,t)*step(.098,.011,t)*step(.071,.047,norm(r))
            p+=r*((cfg.wrist-1.)*g)[:,None]
    # Each side has one humeral frame, one elbow plane and one moving radius / ulna frame.
    # Translation of the whole distal frame keeps the sword straight and the approved grip fixed.
    if part in ('body','cuff','guide','prop') or part=='cloth' and z.max()>1.17:
        for sign,k,delta in [(-1,'R',cfg.bend),(1,'L',cfg.left_bend)]:
            if part=='prop' and sign>0:
                continue
            shoulder=np.array(ref['shoulder.'+k])
            elbow=np.array(ref['elbow.'+k])
            hand=np.array(ref['wrist.'+k])
            a=(elbow-shoulder)/norm(elbow-shoulder)
            b=(hand-elbow)/norm(hand-elbow)
            hinge=np.cross(a,b)
            hinge/=norm(hinge)
            arm=step(.164,.238,offset*sign)*step(1.52,1.32,z)*step(.665,.748,z)
            if part=='body':
                arm*=arm_region()
            elif part=='prop':
                arm=np.ones(len(p))
            elif part=='cloth':
                arm*=step(1.12,1.22,z)
            if delta:
                weight=arm*step(-.046,.052,(p-elbow)@((a+b)/norm(a+b)))
                if part=='prop':
                    weight=arm
                p=rotate(p,elbow,rotation(delta,tuple(hinge)),weight)
            if cfg.spread:
                p=rotate(p,shoulder,rotation(-sign*cfg.spread,'Y'),arm)
    if part not in ('face','hair'):
        # Linear near the chest, constant beyond the shoulder to protect finger spacing.
        side=np.sin(np.clip(offset/.216,-1.,1.)*(np.pi/2))
        mask=step(1.498,1.425,z)*(.31+.69*step(.87,1.26,z))
        mask=np.maximum(mask,step(.166,.221,np.abs(offset))*step(.57,.69,z)*step(1.49,1.41,z))
        if part=='prop':
            side,mask=-1.,1.
        p[:,0]+=.166*(cfg.build-1.)*mask*side
        p[:,1]+=(cfg.build-1.)*.35*(y+.003)*step(.249,.153,np.abs(offset))*step(1.49,1.397,z)*step(.76,1.2,z)
    p[:,2]+=.01*cfg.legs*(step(.153,.672,z) if part!='prop' else 1.)
    return p

def srgb(hex_string):
    c=np.frombuffer(bytes.fromhex(hex_string.lstrip('#')),dtype=np.uint8)/255.
    return np.where(c<=.04045,c/12.92,((c+.055)/1.055)**2.4)

def hex_color(rgb):
    c=np.clip(rgb,0.,1.)
    v=np.where(c<.0031308,12.92*c,1.055*c**(1./2.4)-.055)
    return ''.join(f'{int(x):02X}' for x in np.round(v*255.))

def materials(objs):
    return {s.material for o in objs for s in o.material_slots if s.material and s.material.get('tone') in COLORS}

def colorize(objs,skin,cfg):
    mats=materials(objs)
    for m in mats:
        if 'ct_rgb' not in m:
            m['ct_rgb']=list(m.diffuse_color[:3])
        keys={'hair':'Silk 01','skin':'Skin tone','panel':'Jacket • yoke','cloth':'Jacket • field',
              'accent':'Belt fabric','trim':'Seam accent'}
        if 'ct_main' not in m:
            m['ct_main']=m.name.startswith(keys[m['tone']])
    anchors={m['tone']:np.asarray(m['ct_rgb']) for m in mats if m['ct_main']}
    for m in mats:
        tone=m['tone']
        requested=getattr(cfg,tone)
        original=np.array(m['ct_rgb'])
        rgb=original
        if requested:
            ratio=(original+.002)/(anchors.get(tone,original)+.002)
            ratio=ratio*.29+(ratio@np.array([.2126,.7152,.0722]))*.71
            rgb=srgb(requested)*ratio
        m.diffuse_color=(*np.clip(rgb,0.,1.),1.)
        bs=next((n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED'),None)
        if bs is not None:
            bs.inputs['Base Color'].default_value=(*np.clip(rgb,0.,1.),1.)
    mesh=skin.data
    point_rgb=_read(mesh.attributes[SKIN_REFERENCE])
    if cfg.skin:
        base=np.median(point_rgb,axis=0)
        point_rgb=np.clip(point_rgb/np.maximum(base,1.e-6)*srgb(cfg.skin),0.,1.)
    rgba=np.ones((len(point_rgb),4),np.float32)
    rgba[:,:3]=point_rgb
    mesh.color_attributes['Skin tint'].data.foreach_set('color',rgba.ravel())

def find_root(obj):
    while obj:
        if obj.get('ct_version') and obj.get('ct_settings'):
            return obj
        obj=obj.parent
    return None

def meshes(root):
    return [o for o in root.children_recursive if o.type=='MESH']

def body(root):
    bodies=[o for o in meshes(root) if o.get('part')=='body']
    if len(bodies)!=1:
        raise RuntimeError(f'需要一张连续皮肤，当前找到 {len(bodies)} 张。')
    return bodies[0]

def reference(root,cfg):
    return draft.actor_plate(root,cfg.preset,.01*cfg.height)

def settings(root):
    return Settings(**json.loads(root['ct_settings']))

def _coordinates(objs,skin,ref,cfg):
    raw={ob:deform(_read(ob.data.attributes[REFERENCE]),ob['part'],cfg,ref) for ob in objs}
    # One unit is a metre in the local library, independent of the receiving scene scale.
    factor=.01*cfg.height/raw[skin][:,2].max()
    return {o:np.ascontiguousarray(p*factor,dtype='f') for o,p in raw.items()},factor

def _record(ob):
    return {k:float(ob[k]) if isinstance(ob[k],(int,float)) else list(ob[k])
            for k in ob.keys() if k.startswith(('shoulder.','elbow.','wrist.','hip.','knee.','ankle.',
                                                 'head_','grip_'))}

def _validate(root,objs,skin,cfg,ref):
    if root.get('ct_version')!=VERSION or settings(root).preset!=cfg.preset or settings(root).holding!=cfg.holding:
        raise ValueError('更换模板或版本时请使用「新建人物」，保留原造型。')
    if len(objs)!=root['ct_count'] or any(o.get('ct_id')!=root['ct_id'] for o in objs):
        raise ValueError('层级已修改。请保留手调版，另建新人物。')
    if not hm08.same_topology(skin.data):
        raise ValueError('原始皮肤布线已变化，停止重算。')
    for o in objs:
        if o.data.shape_keys or o.data.users>1 or o.data.library or o.parent!=root:
            raise ValueError('发现形态键、共享网格或已改动的层级。为保留编辑，请新建人物。')
        if REFERENCE not in o.data.attributes or o.get('part') not in PARTS or o.mode!='OBJECT':
            raise ValueError('需要原始参考坐标和物体模式，未修改现有网格。')
        if not np.allclose(np.asarray(o.matrix_local),np.eye(4),atol=1.e-6):
            raise ValueError('子物体位置已单独调整。请移动整个角色的总控，或新建人物。')
    if SKIN_REFERENCE not in skin.data.attributes or 'Skin tint' not in skin.data.color_attributes:
        raise ValueError('缺少肤色数据，停止重算。')
    before,_=_coordinates(objs,skin,ref,settings(root))
    for ob,xyz in before.items():
        if not np.allclose(positions(ob.data),xyz,rtol=1.e-6,atol=1.e-6):
            raise ValueError('检测到手动编辑的顶点，保留原件。请新建人物。对象 '+ob.name)

def shape(root,cfg,initial=False):
    """Change dimensions from saved reference coordinates; refuse to replace hand-sculpted meshes."""
    objs=meshes(root)
    skin=body(root)
    ref=json.loads(root['ct_reference'])
    if not initial:
        _validate(root,objs,skin,cfg,ref)
    updated,factor=_coordinates(objs,skin,ref,cfg)
    if not all(np.isfinite(p).all() for p in updated.values()):
        raise ValueError('Invalid geometry')
    keys=[k for k in ref if '.' in k or k.endswith('_origin')]
    guides=deform(np.array([ref[k] for k in keys]),'guide',cfg,ref)*factor
    for k,row in zip(keys,guides):
        skin[k]=row.tolist()
    skin['head_basis']=(rotation(cfg.turn,'Z')@np.array(ref['head_basis']).reshape(3,3)).ravel().tolist()
    skin['head_scale']=ref['head_scale']*cfg.head*factor
    skin['head_axes']=(np.array(ref['head_axes'])*cfg.head*factor).tolist()
    if 'grip_basis' in ref:
        # Transform three short local axes with the same rigid mapping used on the prop.
        xyz=deform(np.vstack([ref['grip_origin'],np.asarray(ref['grip_origin'])+
                   np.array(ref['grip_basis']).reshape(3,3).T*.01]),'prop',cfg,ref)
        skin['grip_origin']=(xyz[0]*factor).tolist()
        skin['grip_basis']=((xyz[1:]-xyz[0]).T*100.).ravel().tolist()
    for o,p in updated.items():
        o.data.vertices.foreach_set('co',p.ravel())
        for mod in o.modifiers:
            prop={'BEVEL':'width','SOLIDIFY':'thickness'}.get(mod.type)
            if prop and 'ct_'+prop in o:
                setattr(mod,prop,o['ct_'+prop]*factor)
        o.data.update()
    colorize(objs,skin,cfg)
    turnaround.rescale(root,reference(root,cfg))
    root['ct_settings']=cfg.json()
    root['ct_last_check']='UNTESTED'
    bpy.context.view_layer.update()
    return root

def create(cfg,position=(0,0,0),name=None,plate=None):
    """Append only this kit's local collection. The caller's file, cameras and world stay intact."""
    sheet=turnaround.read(cfg.preset)
    if plate is not None:
        if cfg.holding:
            raise ValueError('请先按新三视图建立空手底稿，握姿留到定型后。')
        draft.validate(plate)
    source=DATA/(cfg.preset+('_sword' if cfg.holding else '')+'.blend')
    if not source.is_file():
        raise FileNotFoundError(source)
    sc=bpy.context.scene
    scale=float(sc.unit_settings.scale_length)
    if not scale>0:
        raise ValueError('Invalid scene units')
    col=root=None
    previous=set(bpy.data.objects)
    try:
        with bpy.data.libraries.load(str(source),link=False) as (a,dst):
            if 'Character' not in a.collections:
                raise ValueError('Character library incomplete')
            dst.collections=['Character']
        col=dst.collections[0]
        if col is None:
            raise ValueError('Could not append character')
        label=name or (plate.data['character'] if plate is not None else PRESETS[cfg.preset])
        col.name='人物 · '+label
        sc.collection.children.link(col)
        root=bpy.data.objects.new('总控 · '+label,None)
        col.objects.link(root)
        root.empty_display_type='CIRCLE'
        root.empty_display_size=.185
        root['ct_version']=VERSION
        root['ct_id']=uuid4().hex
        objs=[o for o in col.all_objects if o!=root]
        root['ct_count']=len(objs)
        for o in objs:
            if o in previous or o.type!='MESH' or o.get('part') not in PARTS:
                raise ValueError('Unexpected library item '+o.name)
            o.parent=root
            o['ct_id']=root['ct_id']
            for m in o.modifiers:
                prop={'BEVEL':'width','SOLIDIFY':'thickness'}.get(m.type)
                if prop:
                    o['ct_'+prop]=getattr(m,prop)
        bpy.context.view_layer.update()
        skin=body(root)
        if not hm08.same_topology(skin.data):
            raise ValueError('This is not a continuous HM08 surface')
        if skin.get('plate')!=sheet.data['sha256'] or skin.get('pose_kind')!=('grip' if cfg.holding else 'neutral'):
            raise ValueError('三视图与造型模版不匹配，请按当前原画重新标定。')
        if plate is not None:
            root['ct_template_sheet']=sheet.data['sha256']
            root['ct_custom']=json.dumps(plate.data,ensure_ascii=False,allow_nan=False)
            draft.apply(objs,skin,cfg.preset,plate)
            sheet=plate
        for o in objs:
            _attr(o.data,REFERENCE,positions(o.data))
        root['ct_plate']=sheet.data['sha256']
        _attr(skin.data,SKIN_REFERENCE,_read(skin.data.color_attributes['Skin tint'],4)[:,:3])
        root['ct_reference']=json.dumps(_record(skin))
        turnaround.attach(root,turnaround.Plate(sheet.path,sheet.data,.01*cfg.height))
        root.location=position
        root.scale=(1./scale,)*3
        return shape(root,cfg,initial=True)
    except Exception:
        # Limit rollback to this failed import. Never purge or reset the receiving scene.
        if col:
            nested=list(col.children_recursive)
            for o in list(col.all_objects):
                if o not in previous:
                    bpy.data.objects.remove(o,do_unlink=True)
            for child in nested:
                if child.users==1:
                    bpy.data.collections.remove(child)
            bpy.data.collections.remove(col)
        raise

def _face_distances(face,skin,height):
    """Detect eye assemblies that drift off a modeled head. Geometry overlaps at lid edges are intentional."""
    bvh,_=audit_pose.evaluated_surface([skin])
    result=[]
    dg=bpy.context.evaluated_depsgraph_get()
    mm=1000.*bpy.context.scene.unit_settings.scale_length
    for o in face:
        ev=o.evaluated_get(dg)
        a=np.array(ev.matrix_world)
        q=positions(ev.data)
        p=q[::max(1,len(q)//172)]@a[:3,:3].T+a[:3,3]
        if not len(p):
            result.append(dict(name=o.name,status='REVIEW',reason='no geometry'))
            continue
        gaps=np.asarray([bvh.find_nearest(v)[3] for v in p])*mm
        result.append(dict(name=o.name,samples=len(p),nearest_mm=round(float(gaps.min()),3),
                           median_mm=round(float(np.median(gaps)),3),
                           status='REVIEW' if gaps.min()>height*.0116 else 'MEASURED'))
    return result

def inspect_character(root,deep=False,lean=True):
    """Check the saved actor in world space. Deep also measures cage and render subdivision levels."""
    obs=meshes(root)
    cfg=settings(root)
    skin=body(root)
    clothes=[o for o in obs if o.get('part') in DRESS]
    face=[o for o in obs if o.get('part')=='face']
    prop=[o for o in obs if o.get('part')=='prop']
    omitted=[o.name for o in obs if o.get('part') not in PARTS or o.get('ct_id')!=root['ct_id']]
    issues=[]
    review=[]
    if len(obs)!=root['ct_count'] or omitted:
        review.append('Check hierarchy, missing or unclassified objects: '+str(omitted))
    if cfg.holding and not prop:
        issues.append('Missing grip prop')
    if not clothes or not face:
        issues.append('Missing clothing or facial objects')
    topo=audit_skin.require_hm08([skin],audit_skin.check([skin],0))
    result=dict(tool=VERSION,blender=bpy.app.version_string,frame=bpy.context.scene.frame_current,
                settings=asdict(cfg),character=root.name,skin=skin.name,topology=topo,issues=issues,review=review,
                roles={k:[o.name for o in obs if o.get('part')==k] for k in PARTS},
                outside_character=[o.name for o in bpy.context.scene.objects if o.type=='MESH' and o not in obs],
                note='One generated actor. Displayed pose only. Hair, makeup and clothing layer-on-layer contacts are outside the intersection test.')
    issues.extend(topo['failures'])
    if topo['result']=='PASS':
        def run(stage,extras):
            r=audit_pose.audit(skin,True,prop=prop,clothes=clothes,grip='R' if prop else None,lean=lean,upright=neutral(cfg))
            if extras:
                r['facial_fit']=_face_distances(face,skin,cfg.height)
                review.extend(stage+' facial contact: '+t['name'] for t in r['facial_fit'] if t['status']=='REVIEW')
            issues.extend(stage+' '+x for x in r['issues'])
            review.extend(stage+' '+x for x in r['review'])
            return r
        result['pose']=run('viewport',True)
        result['plate']=dict(id=root['ct_plate'],neutral=neutral(cfg),original_proportions=matches_sheet(cfg))
        if root.get('ct_custom'):
            result['plate'].update(custom_draft=True,template=cfg.preset,
                    note='The fitting transfers annotated proportions. Hair, clothing and face are inherited from the template.')
        sheets=turnaround.guides(root)
        if len(sheets)!=3 or any(not obj.data or not obj.data.packed_file or obj.data.get('sheet_id')!=root['ct_plate'] for obj in sheets):
            review.append('检查三面参考与打包原图')
        if matches_sheet(cfg):
            with audit_pose.controls(skin) as (p,_):
                estimate=audit_pose.estimate(p)
            comparison=turnaround.compare(skin,reference(root,cfg),estimate)
            result['plate']['overlay']=comparison
            if comparison['max_error_pct']>2.:
                review.append('joint differs by more than 2% of standing height from measured sheet')
        if deep:
            result['extra_levels']={}
            mods=[(m,m.levels,m.show_viewport) for o in obs for m in o.modifiers if m.type=='SUBSURF']
            try:
                for stage in ('cage','render'):
                    for m,level,enabled in mods:
                        m.show_viewport=False if stage=='cage' else m.show_render
                        m.levels=level if stage=='cage' else m.render_levels
                    bpy.context.view_layer.update()
                    r=run(stage,stage=='render')
                    if stage=='render':
                        test=audit_skin.check([skin],0)
                        r['surface']=test
                        issues.extend('render '+f for f in test['failures'])
                    result['extra_levels'][stage]=r
            finally:
                for m,level,enabled in mods:
                    m.levels=level
                    m.show_viewport=enabled
                bpy.context.view_layer.update()
    result['result']='FAIL' if issues else 'REVIEW' if review else 'PASS'
    root['ct_last_check']=result['result']
    return result
