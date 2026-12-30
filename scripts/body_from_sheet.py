"""Blender 4.5 LTS. Create a skin-only proportional study on locked orthographic guides.
Usage: -- --seed guard --sheet original.png --marks measured.json --out NEW_DIR
Uses just one HM08 skin datablock. Never append clothes, a rig or a template character.
"""
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import bpy
from mathutils import Vector, Matrix

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sheet_space import Sheet, NAMES, number, require
from setup_orthographic_refs import build
from fit_landmarks import triangle_safety, sha, fingerprint, profiles
from audit_skin import inspect
from audit_pose import estimate
from hm08 import geometry, joint_data, same_topology

KEYS=('shoulder','elbow','wrist','hip','knee','ankle')
BONES=('upperarm01','lowerarm01','wrist','upperleg01','lowerleg01','foot')
GUIDES={'eye':(7846,1154,7861,1169),'chin':(747,),'fingertips':(8787,2119)}
LAYOUT='7cdb6a41434396fb0d0342525bdc0d601188890248ecd4a8e4969406f6bab149'


def read_targets(cfg,sheet):
    require(cfg.get('version')==1 and 'sha256' in cfg and cfg.get('character','').strip(),
            'Use a version-1 character sheet and full annotation')
    require(isinstance(cfg.get('body_note'),str) and cfg['body_note'].strip(),
            'Document the pose, footwear and inferred anatomical landmarks in body_note')
    require(cfg.get('pose')=='neutral_symmetric','Use a neutral symmetric standing study only')
    h=sheet.height_m*1000
    require(1400<=h<=2110,'Seed out of tested adult scale')
    observations=cfg.get('observations',{})
    require(isinstance(observations,dict) and set(observations)<=set(KEYS),'Check observations')
    targets=[]
    notes={}
    for name in KEYS:
        x,y,b,v=cfg['joints'][name]
        raw=observations.get(name,[[x,v],[y,v],[b,v]])
        require(isinstance(raw,list) and len(raw)==3,'Expected three projections per joint')
        a,s,r=[sheet.unproject(view,row) for view,row in zip(NAMES,raw)]
        if name in observations:
            require(np.allclose([*(xy[0] for xy in raw),np.median([xy[1] for xy in raw])],[x,y,b,v],atol=.55),
                    'Joint and original clicks differ '+name)
        require(a[0]<0 and r[0]<0,'Use the same anatomical right joint, left on front, right on back')
        z=[t[2] for t in (a,s,r)]
        spread=np.ptp(z)
        dx=abs(a[0]-r[0])
        require(dx<=.022*h and spread<=.028*h, 'Inconsistent drawing or axis at '+name)
        targets.append([-(a[0]+r[0])*.5,s[1],np.median(z)])
        notes[name]=dict(source='observations' if name in observations else 'shared_row',
                         measured_px=raw,front_back_mm=round(float(dx),3),height_spread_mm=round(float(spread),3))
    t=np.array(targets)
    sh,el,wr,hip,knee,ank=t/h
    require(.045<sh[0]<.165 and sh[0]<=el[0]<wr[0] and .104<wr[0]<.344 and
            .01<hip[0]<.115 and .015<ank[0]<.17,'Need a relaxed low A pose with visible hand clearance')
    require(.70<sh[2]<.88 and .51<el[2]<.78 and .32<wr[2]<.67 and
            .41<hip[2]<.65 and .19<knee[2]<.42 and .018<ank[2]<.12 and
            min(sh[2]-el[2],el[2]-wr[2])>.07 and np.max(np.abs(t[:,1]))<h*.15,
            'Review joint proportions and profile registration')
    levels={}
    for k in GUIDES:
        if k=='fingertips' and k not in cfg['lines']:
            continue
        levels[k]=sheet.unproject('front',[cfg['centers'][0],cfg['lines'][k]])[2]
    require(t[0,2]+h*.015<levels['chin']<levels['eye']<h and .08<(h-levels['chin'])/h<.19,
            'Check chin, eye line and skull (exclude hair)')
    if 'fingertips' in levels:
        require(.045*h<t[2,2]-levels['fingertips']<.17*h,'Check middle fingertip vs wrist')
    return t,levels,notes


def centers(p):
    d=estimate(p)
    left=np.array([d[k+'.L'] for k in BONES])
    right=np.array([d[k+'.R'] for k in BONES])*[-1,1,1]
    return .5*(left+right)


def ramp(x,x0,x1):
    t=np.clip((x-x0)/(x1-x0),0.,1.)
    return t*t*(3-2*t)


def arm_region(mesh):
    w=np.zeros(len(mesh.vertices))
    for key,group in joint_data(geometry()[0])[1].items():
        if key.startswith(('upperarm','lowerarm','wrist','metacarpal','finger')):
            for i,v in group:
                if i<len(w):
                    w[i]+=v
    edges=np.array([e.vertices[:] for e in mesh.edges])
    i,j=np.concatenate((edges,edges[:,::-1])).T
    for _ in range(9):
        w=.4*w+.6*np.bincount(i,w[j])/np.bincount(i)
    return np.clip(w,0,1)


def segment(p,a,b,c,d):
    u=b-a
    v=d-c
    length=np.linalg.norm(u)
    factor=np.linalg.norm(v)/length
    require(.62<factor<1.55,'Check arm axes or choose a closer seed')
    R=np.array(Vector(u).rotation_difference(Vector(v)).to_matrix())
    along=np.clip((p-a)@u/(length*length),0.,1.)
    return c+(p-a)@R.T+along[:,None]*(v-R@u)


def propose(p,mesh,goal,levels,h,style=None):
    # Symmetric study. The sheet's right and left sides refer to the same anatomical half.
    x,y,z=p.T
    side=np.where(x<0,-1.,1.)
    local=p.copy()
    local[:,0]=np.abs(x)
    style={} if style is None else style
    require(isinstance(style,dict) and set(style)<={'neck_rise_mm','palm_inward_deg','evidence'},
            'Unknown form proposal')
    require(not style or (isinstance(style.get('evidence'),str) and style['evidence'].strip()),
            'Document new shape estimates in form.evidence')
    rise=number(style.get('neck_rise_mm',0),'neck_rise_mm')
    inward=number(style.get('palm_inward_deg',0),'palm_inward_deg')
    require(abs(rise)<=.018*h and abs(inward)<=12,'Use small local edits or a closer stance')
    J=centers(p)
    sh,el,wr,hip,knee,ank=J
    eye,chin=[float(np.mean(p[list(GUIDES[k]),2])) for k in ('eye','chin')]
    zs=[0,ank[2],knee[2],hip[2],sh[2],chin,eye,h]
    zd=[0,*goal[[5,4,3,0],2],levels['chin'],levels['eye'],h]
    ratios=np.diff(zd)/np.diff(zs)
    require(np.all((ratios>.42)&(ratios<2.)), 'Implausible vertical spans. Check reference or select another seed')
    target=local.copy()
    target[:,2]=np.interp(z,zs,zd)
    # Grip widths, face widths and waist remain design choices. Ignore the robe silhouette here.
    torso=(0,3,4,5)
    k=list(torso[::-1])
    spread=goal-J
    blend=ramp(z,knee[2],hip[2]+.025*h)
    w=np.interp(z,J[k,2],J[k,0])
    dx=np.interp(z,J[k,2],spread[k,0])
    lateral=np.minimum(1,local[:,0]/np.maximum(w,1))
    lateral=(1-blend)*ramp(local[:,0],0,.75*w)+blend*lateral
    head=ramp(z,sh[2],chin)
    target[:,0]+=lateral*dx*(1-head)
    target[:,1]+=np.interp(z,J[k,2],spread[k,1])*(1-head)
    upper=segment(local,sh,el,goal[0],goal[1])
    lower=segment(local,el,wr,goal[1],goal[2])
    mix=ramp(z,el[2]-.052*h,el[2]+.052*h)[:,None]
    arm=mix*upper+(1-mix)*lower
    mass=arm_region(mesh)
    # A single rigid distal rotation is used for every digit. Fingertips remain a check.
    dst=target+mass[:,None]*(arm-target)
    # Both sides of the armpit must be displaced together. An edge-only weight blur
    # makes opposite folds slide through each other when the upper arm comes down.
    distance=np.linalg.norm(local[:,[0,2]]-(sh[[0,2]]-[.008*h,.03*h]),axis=1)
    shared=.9*ramp(distance,.084*h,.035*h)*ramp(local[:,0],0,.038*h)
    dst+=(local+spread[0]-dst)*shared[:,None]
    if rise:
        require(levels['chin']-goal[0,2]>.04*h,'Check chin and outer shoulder spacing first')
        # Let the neck root rise medially, with no change to the crown or jaw.
        r=ramp(dst[:,0],.98*goal[0,0],.53*goal[0,0])
        r*=ramp(dst[:,2],goal[0,2]-.055*h,goal[0,2]+.018*h)
        r*=ramp(dst[:,2],levels['chin']-.003*h,goal[0,2]+.026*h)
        dst[:,2]+=r*rise
    if inward:
        # A small change to a resting palm is independent of the elbow centre.
        # Rotate the fingers as a unit, spread the transition over the distal forearm.
        rel=dst-goal[2]
        R=np.array(Matrix.Rotation(np.deg2rad(inward),3,'Y'))
        w=ramp(rel[:,2],.046*h,-.022*h)*mass
        dst+=((rel@R.T)-rel)*w[:,None]
    dst[:,0]*=side
    return dst,mass


def metrics(p,targets,levels,sheet):
    t=centers(p)
    actual=estimate(p)
    by_joint={}
    for k,b,v,g in zip(KEYS,BONES,t,targets):
        asym=actual[b+'.L']-actual[b+'.R']*[-1,1,1]
        by_joint[k]=dict(mm=v.round(3).tolist(),goal_mm=g.round(3).tolist(),
                         delta_mm=(v-g).round(3).tolist(),
                         symmetry_mm=round(float(np.linalg.norm(asym)),3),
                         error_mm=round(float(np.linalg.norm(v-g)),3))
    dif=np.linalg.norm(t-targets,axis=1)
    guides={}
    for key,z0 in levels.items():
        pos=float(np.mean(p[list(GUIDES[key]),2]))
        guides[key]=dict(goal_z_mm=round(z0,3),z_mm=round(pos,3),delta_mm=round(pos-z0,3))
    return dict(median_mm=round(float(np.median(dif)),3),max_mm=round(float(dif.max()),3),joint_estimates=by_joint,
                guides=guides,lowest_mm=round(float(p[:,2].min()),4),highest_mm=round(float(p[:,2].max()),4))

def apply_points(me,p):
    me.vertices.foreach_set('co',np.ascontiguousarray(p*.001,dtype=np.float32).ravel())
    me.update()
    bpy.context.view_layer.update()


def fit(ob,p,proposal,goal,levels,sheet):
    me=ob.data
    attempts=[]
    for factor in (1.,.875,.75,.625,.5,.375,.25):
        q=p+(proposal-p)*factor
        info=triangle_safety(me,p,q)
        attempt=dict(strength=factor,**info)
        attempts.append(attempt)
        if info['flips'] or info['min_area_ratio']<=.32 or info['max_area_ratio']>=3:
            attempt['rejected']='Distortion'
            continue
        apply_points(me,q)
        check=inspect(me,ob.matrix_world)
        attempt.update(islands=check['islands'],overlaps=check['nonadjacent_overlaps'])
        if check['faults'] or check['boundary_loop_sizes']:
            attempt['rejected']='Surface '+str(check['faults'])
            continue
        report=metrics(q,goal,levels,sheet)
        if report['median_mm']>metrics(p,goal,levels,sheet)['median_mm']+.02:
            attempt['rejected']='Worse joint estimates'
            continue
        return q,report,attempts
    raise ValueError('No safe skin study. Check pose, seed and measurements '+str(attempts))


def garment_limits(cfg,sheet,mesh,points):
    """Signed drawing-space allowance to a garment edge. Does not infer a skin target."""
    specs=cfg.get('layer_limits',[])
    require(isinstance(specs,list),'layer_limits must be an array')
    if not specs:
        return []
    spans=[]
    for d in specs:
        lo=number(d['min_px'],'min_px')
        hi=number(d['max_px'],'max_px')
        require(0<=lo<hi,'Check garment interval')
        require(d.get('edge_verified') is True and isinstance(d.get('evidence'),str) and d['evidence'].strip(),
                'Verify the visible clothing edge and note obstructions')
        spans.append(dict(d,visibility_verified=True,tolerance_px=hi))
    out=[]
    for spec,r in zip(specs,profiles(sheet,{'profiles':spans},mesh,points)):
        lo,hi=spec['min_px'],spec['max_px']
        sign=1 if r['edge'] in ('top','left') else -1
        samples=[]
        for row in r['rows']:
            gap=sign*row['delta_px']
            samples.append(dict(edge_px=row['target_px'],skin_px=row['mesh_px'],gap_px=gap,
                         status='OUTSIDE' if gap<0 else 'TIGHT' if gap<lo else 'WIDE' if gap>hi else 'IN_BAND'))
        summary={k:sum(x['status']==k for x in samples) for k in ('OUTSIDE','TIGHT','WIDE','IN_BAND')}
        out.append(dict(name=r['name'],view=r['view'],edge=r['edge'],min_px=lo,max_px=hi,counts=summary,
                        evidence=r['evidence'],rows=samples))
    return out


def boundary(mask):
    """Raster boundary between adjacent pixel centres. Do not touch the original sheet."""
    y,x=np.nonzero(np.diff(np.pad(mask.astype(bool),((0,0),(1,1))),axis=1))
    Y,X=np.nonzero(np.diff(np.pad(mask.astype(bool),((1,1),(0,0))),axis=0))
    return (''.join('M%d %dv1'%(i,j) for i,j in zip(x,y))+
            ''.join('M%d %dh1'%(i,j) for i,j in zip(X,Y)))


def guide_page(a,cfg,report,sheet,p,q,mesh,goal):
    from project_sheet import raster
    import base64
    mesh.calc_loop_triangles()
    tris=np.array([tr.vertices[:] for tr in mesh.loop_triangles])
    def sides(t):
        return np.vstack((t*[-1,1,1],t))
    data=dict(page=cfg['page'],character=cfg['character'],report=report,layers={},panels=dict(sheet.bounds))
    for view in NAMES:
        layer=dict(axes={'goal':sheet.project(view,sides(goal)).round(4).tolist()})
        lo,hi=sheet.bounds[view]
        for key,arr in [('before',p),('after',q)]:
            proj=sheet.project(view,arr)
            require(np.min(proj[:,0])>=-.02 and np.max(proj[:,0])<=sheet.w+.02 and np.min(proj[:,1])>=-.02 and
                    np.max(proj[:,1])<=sheet.h+.02,'Expand margin or review registration for '+view)
            # A wide source stance may cross an imaginary panel midpoint in blank space.
            lo,hi=max(0,min(lo,float(proj[:,0].min())-5)),min(sheet.w,max(hi,float(proj[:,0].max())+5))
            data['panels'][view]=[lo,hi]
            mask=raster(proj[tris],sheet.w,sheet.h)
            layer[key]=boundary(mask)
            layer['axes'][key]=sheet.project(view,sides(centers(arr))).round(4).tolist()
        data['layers'][view]=layer
    js=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c').replace('>',r'\u003e')
    template=(Path(__file__).resolve().parents[1]/'assets'/'body-guide.html').read_text(encoding='utf-8')
    raw=a.sheet.read_bytes()
    require(sha(a.sheet)==sheet.digest,'Sheet changed while making the guide')
    return template.replace('@@SHEET@@',base64.b64encode(raw).decode('ascii')).replace('@@DATA@@',js)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ('sheet','marks','out'):
        ap.add_argument('--'+name,required=True,type=Path)
    ap.add_argument('--seed',required=True,choices=('guard','runner'))
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(bpy.app.background and not a.out.exists(),'Use a new output directory and background mode')
    cfg_id=sha(a.marks)
    cfg=json.loads(a.marks.read_text(encoding='utf-8-sig'))
    require(a.sheet.read_bytes()[:8]==bytes.fromhex('89504e470d0a1a0a'),'Use the original PNG')
    sheet=Sheet(cfg,a.sheet)
    goal,levels,notes=read_targets(cfg,sheet)
    h=sheet.height_m*1000
    base=Path(__file__).resolve().parents[1]/'assets'/'characters'/(a.seed+'.blend')
    lib_id=sha(base)
    build(a.sheet.resolve(),a.marks.resolve())
    # Only the skin data block is requested. No hidden clothing or accessories in the scene.
    with bpy.data.libraries.load(str(base),link=False) as (_,dest):
        dest.meshes=['HM08 • body • 13378 quads']
    me=dest.meshes[0]
    require(me and not me.library and same_topology(me) and fingerprint(me)==LAYOUT and not me.shape_keys,
            'Unknown seed. Stop before reusing vertex IDs')
    me.materials.clear()
    me.name='HM08 | continuous quad study'
    sc=bpy.context.scene
    ob=bpy.data.objects.new('Skin',me)
    sc.collection.objects.link(ob)
    bpy.context.view_layer.objects.active=ob
    ob.select_set(True)
    ob['study_only']=True
    ob['sheet_sha256']=sheet.digest
    ob['seed']=a.seed
    sc['body_note']=cfg['body_note']
    p=np.array([v.co[:] for v in me.vertices],dtype=float)
    if cfg.get('body_shape')=='adult_f':
        shape=base.with_name('hm08-adult-f.npz')
        require(sha(shape).lower()=='46c017dc54f54723d48948a3dbc32f4754f12c90424a75fedda2597c98d9da59','Unknown adult shape')
        p=np.load(shape,allow_pickle=False)['coords']
        ob['shape_sha256']=sha(shape)
        ob['body_shape']='adult_f'
        p[:,1]-=p[5054,1]-sheet.unproject('side',cfg['side_tip'])[1]*.001*np.ptp(p[:,2])/sheet.height_m
    p[:,2]-=p[:,2].min()
    p*=h/p[:,2].max()
    if cfg.get('body_shape')=='adult_f':
        edges=np.array([e.vertices[:] for e in me.edges])
        i,j=np.concatenate((edges,edges[:,::-1])).T
        m=ramp(p[:,2]/h,.028,.012)*ramp((p[:,1]-p[5054,1])/h,.027,.001)
        for _ in range(2):
            av=np.column_stack([np.bincount(i,a[j])/np.bincount(i) for a in p.T])
            p+=.38*m[:,None]*(av-p)
        p[:,2]-=p[:,2].min()
        p*=h/p[:,2].max()
        # Bring the rest arms closer to low A, preserving fingers as a rigid group.
        mass=arm_region(me)
        sh=centers(p)[0]
        side=np.sign(p[:,0])
        half=p.copy();half[:,0]=abs(p[:,0])
        rotation=np.array(Matrix.Rotation(np.deg2rad(14),3,'Y'))
        change=(half-sh)@rotation.T-(half-sh)
        change[:,0]*=side
        p+=change*(mass*ramp(abs(p[:,0]),.075*h,.136*h))[:,None]
        # Stylised base: taper the neck and distribute jaw narrowing across
        # the lower face before the local lid and profile solver.
        x,y,z=p.T
        chin=p[747,2];eye=p[7748,2]
        neck=ramp(z,sh[2]-.025*h,sh[2]+.05*h)*ramp(z,chin+.045*h,chin)
        jaw=ramp(z,eye,chin)*ramp(z,chin-.022*h,chin)
        face=ramp(-y,-.005*h,.038*h)
        p[:,0]*=1-.21*neck-.19*jaw*face
        p[:,1]-=neck*.15*(y-p[747,1]*.42)
        # Smooth the width change where the upper arm meets the shoulder.
        trunk=ramp(z,sh[2]-.20*h,sh[2]-.08*h)*ramp(z,sh[2]+.03*h,sh[2])
        p[:,0]*=1-.056*trunk*(1-mass)

    apply_points(me,p)
    check0=inspect(me,ob.matrix_world)
    require(not check0['faults'] and not check0['boundary_loop_sizes'],'Invalid seed topology')
    proposal,_=propose(p,me,goal,levels,h,cfg.get("form"))
    q,after,attempts=fit(ob,p,proposal,goal,levels,sheet)
    require(abs(q[:,2].min())<.02 and abs(q[:,2].max()-h)<.02,'Check crown or sole')
    before=metrics(p,goal,levels,sheet)
    # Fail on malformed garment intervals before starting the output folder.
    garment_limits(cfg,sheet,me,p)
    garment_limits(cfg,sheet,me,q)
    for positions in (p,q):
        for view in NAMES:
            uv=sheet.project(view,positions)
            require(np.min(uv[:,0])>=-.02 and np.max(uv[:,0])<=sheet.w+.02 and
                    np.min(uv[:,1])>=-.02 and np.max(uv[:,1])<=sheet.h+.02,
                    'Check the margin, stance or registration for '+view+' '+str(uv.min(0))+' '+str(uv.max(0))+' '+str(attempts[-1]))
    require(sha(base)==lib_id and sha(a.marks)==cfg_id and sha(a.sheet)==sheet.digest,'Input changed during operation')
    a.out.mkdir(parents=True,exist_ok=False)
    save=(a.out/'body.blend').resolve()
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(save),compress=True,copy=True,relative_remap=False)
    bpy.ops.wm.open_mainfile(filepath=str(save),load_ui=False,use_scripts=False)
    objects=list(bpy.context.scene.objects)
    bodies=[o for o in objects if o.type=='MESH']
    guides=[o for o in objects if o.type=='EMPTY' and o.get('view_key') in NAMES]
    require(len(bodies)==1 and len(guides)==3 and all(o.data.packed_file and o.hide_select for o in guides),
            'Need one continuous body and three locked originals')
    check=bodies[0]
    pts=np.array([v.co[:] for v in check.data.vertices])*1000
    require(not check.parent and not check.modifiers and not check.data.shape_keys and
            fingerprint(check.data)==LAYOUT and np.allclose(check.matrix_world,np.eye(4),atol=1e-7)
            and np.max(np.abs(pts-q))<.002,'Reopen mismatch')
    result=dict(status='STUDY',mesh=check.name,pose_note=cfg['body_note'],sheet_sha256=sheet.digest,marks_sha256=cfg_id,
                source_sha256=sha(save),seed=a.seed,seed_sha256=lib_id,layout_sha256=LAYOUT,
                before=before,after=after,attempts=attempts,registration=sheet.calibration(),
                joints_input=notes,count=len(pts),quads=len(check.data.polygons),
                caveat='Estimated joint axes, not visible surface accuracy. Verify shape before dressing.')
    result['form']=cfg.get('form',{})
    result['layer_limits']={k:garment_limits(cfg,sheet,check.data,v) for k,v in [('before',p),('after',pts)]}
    result['review_regions']=[v['name'] for v in result['layer_limits']['after'] if v['counts']['IN_BAND']!=len(v['rows'])]
    page=guide_page(a,cfg,result,sheet,p,pts,check.data,goal)
    (a.out/'guides.html').write_text(page,encoding='utf8')
    (a.out/'study.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    print('STUDY','review regions',result['review_regions'],a.seed,'strength',attempts[-1]['strength'],'median estimated joint offset in mm',
          before['median_mm'],'->',after['median_mm'],'max',after['max_mm'],'guides',after['guides'])

if __name__=='__main__':
    main()
