"""Measure HM08 limb bends on the deformed skin. Re-open files only in a background process."""
import argparse
from contextlib import contextmanager
from functools import lru_cache
import json
from pathlib import Path
import re
import sys

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
if __package__:
    from .hm08 import geometry, joint_data, same_topology
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from hm08 import geometry, joint_data, same_topology

CHAINS = {'elbow': ('upperarm01', 'lowerarm01', 'wrist'),
          'knee': ('upperleg01', 'lowerleg01', 'foot')}

def unit(x):
    n = float(np.linalg.norm(x))
    if not np.isfinite(n) or n < 1.e-10:
        raise ValueError('Degenerate landmark direction')
    return x/n

def as_list(x):
    return np.round(x, 7).tolist()

@lru_cache(maxsize=1)
def landmarks():
    """Fit local affine predictors, restricted to the same anatomical region.
    These are skin estimates. No stored joint properties or saved pose labels are read.
    """
    v, faces, _ = geometry()
    joint, weights = joint_data(v)
    p = np.array(v[:13380], dtype=np.float64)
    q = {}
    for suffix in ('.R', '.L'):
        for name, prefixes, radius in [
            ('upperarm01', ('upperarm','shoulder','clavicle'), .069),
            ('lowerarm01', ('upperarm','lowerarm'), .047),
            ('wrist', ('lowerarm','wrist','metacarpal'), .032),
            ('upperleg01', ('upperleg','pelvis'), .097),
            ('lowerleg01', ('upperleg','lowerleg'), .063),
            ('foot', ('foot','lowerleg'), .039),
            ('finger3-1', ('finger','metacarpal','wrist'), .025)]:
            label = name + suffix
            rest = np.array(joint(label))
            mass = np.zeros(len(p))
            for key, rows in weights.items():
                if key.startswith(prefixes) and key.endswith(suffix):
                    for i, weight in rows:
                        if i < len(p):
                            mass[i] += weight
            delta = (p-rest)/radius
            d2 = np.einsum('ij,ij->i', delta, delta)
            ids = np.flatnonzero((mass > .07) & (d2 < 5.0))
            a = np.column_stack((np.ones(len(ids)),delta[ids]))
            w = np.sqrt(np.exp(-1.8*d2[ids]) * mass[ids])
            if len(ids) < 8 or np.linalg.matrix_rank(a*w[:,None]) < 4:
                raise ValueError('Insufficient reference skin around '+label)
            c = np.linalg.pinv(a*w[:,None])[0] * w
            if np.max(abs(c @ p[ids]-rest))>1.e-6:
                raise ValueError('Unstable landmark fit '+label)
            q[label] = (ids,c)
    f = np.array(faces,dtype=int)
    return q, np.column_stack((f.ravel(),np.roll(f,-1,axis=1).ravel()))

@contextmanager
def controls(ob):
    """Temporarily bypass terminal preview subdivisions. Always restore the UI state."""
    if ob.type!='MESH' or ob.mode!='OBJECT' or not same_topology(ob.data):
        raise ValueError('Expected original HM08 indices on one skin mesh in Object mode')
    mods=[m for m in ob.modifiers if m.show_viewport]
    off=[]
    for m in mods:
        if m.type=='SUBSURF':
            off.append(m)
        elif off or m.type not in {'ARMATURE','LATTICE','SMOOTH','CORRECTIVE_SMOOTH',
                                   'SMOOTH_CORRECTIVE','LAPLACIANSMOOTH','CAST','MESH_DEFORM',
                                   'SURFACE_DEFORM','SIMPLE_DEFORM','SHRINKWRAP','DISPLACE'}:
            raise ValueError('Need preserved vertex IDs with subdivision last. Inspect modifier '+m.name)
    try:
        for mod in off:
            mod.show_viewport=False
        bpy.context.view_layer.update()
        ev=ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        if not same_topology(ev.data):
            raise ValueError('Evaluated controls no longer have HM08 correspondence')
        coords=np.empty(13380*3,dtype=np.float32)
        ev.data.vertices.foreach_get('co',coords)
        matrix=np.array(ev.matrix_world,dtype=float)
        yield coords.reshape(-1,3) @ matrix[:3,:3].T + matrix[:3,3], matrix
    finally:
        for mod in off:
            mod.show_viewport=True
        bpy.context.view_layer.update()

def estimate(p):
    mapping,_=landmarks()
    return {key:c @ p[ids] for key,(ids,c) in mapping.items()}

def bend(a,b,c,expected):
    """Signed excursion is the middle joint's offset from AC, in the intended pole plane."""
    axis=unit(c-a)
    u,v=b-a,c-b
    length=np.linalg.norm(u)+np.linalg.norm(v)
    e=unit(expected)
    normal=e-axis*(e@axis)
    err=b-a-axis*((b-a)@axis)
    angle=float(np.degrees(np.arccos(np.clip(unit(u)@unit(v),-1.,1.))))
    result={'points_bu':as_list(np.array([a,b,c])), 'turn_deg':round(angle,2),
            'lengths_bu':as_list(np.array([np.linalg.norm(u),np.linalg.norm(v)])),
            'excursion_pct':round(100.*float(np.linalg.norm(err))/length,3)}
    if np.linalg.norm(normal)<.2:
        result.update(status='REVIEW',reason='pole_parallel_to_limb')
        return result
    n=unit(normal)
    score=float(err@n)/length
    result.update(pole_world=as_list(e),signed_offset_pct=round(100*score,3))
    if score < -.033 and angle > 8:
        result.update(status='REVERSED',reason='opposite_requested_bend')
    elif angle < 8:
        result.update(status='NEAR_STRAIGHT',reason='pole_sign_unreliable')
    elif score < -.012 or (angle>24 and score<.012):
        result.update(status='REVIEW',reason='weak_or_off_plane_bend')
    else:
        result.update(status='ALIGNED')
    return result

def inspect_chains(ob,standing=False,poles=None):
    """Use standing only for upright, hands-down stances. Poles are explicit world vectors."""
    poles=dict(poles or {})
    allowed={key+'.'+k for key in CHAINS for k in ('L','R')}
    if set(poles)-allowed:
        raise ValueError('Unknown chain '+str(set(poles)-allowed))
    with controls(ob) as (p,M):
        marks=estimate(p)
    shoulder=marks['upperarm01.L']-marks['upperarm01.R']
    hip=marks['upperleg01.L']-marks['upperleg01.R']
    up=unit(marks['upperarm01.L']+marks['upperarm01.R']-marks['upperleg01.L']-marks['upperleg01.R'])
    parity=np.sign(np.linalg.det(M[:3,:3]))
    reference={'elbow':-unit(np.cross(shoulder,up))*parity, 'knee':unit(np.cross(hip,up))*parity}
    checks={}
    failures=[]
    review=[]
    for chain,parts in CHAINS.items():
        for suffix in ('.R','.L'):
            key=chain+suffix
            if key not in poles and not standing:
                continue
            a,b,c=[marks[x+suffix] for x in parts]
            explicit=key in poles
            pole=np.array(poles[key],dtype=float) if explicit else reference[chain]
            data=bend(a,b,c,pole)
            data['basis']='manual_world_pole' if explicit else 'upright_low_arms'
            if not explicit and (unit(c-a)@up > -.43 or unit(b-a)@up > -.18):
                data.update(status='REVIEW',reason='outside_standing_profile')
            if data['status']=='REVERSED':
                failures.append(key+' bends opposite to the declared pole')
            if data['status']=='REVIEW':
                review.append(key+' '+data['reason'])
            checks[key]=data
    return {'landmark_method':'HM08 localized skin fit on deformed control vertices. Estimated positions in world Blender units.',
            'profile':'standing' if standing else 'explicit', 'chains':checks,
            'issues':failures, 'review':review},p,marks

def section(p,origin,axis,limit):
    """Measure planar calipers in 90 directions on the local skin; invariant to arm roll."""
    _,edges=landmarks()
    a=unit(axis)
    d=p-origin
    t=d @ a
    valid=(t[edges[:,0]]<0)&(t[edges[:,1]]>=0)
    i,j=edges[valid].T
    f=t[i]/(t[i]-t[j])
    pts=d[i]+(d[j]-d[i])*f[:,None]
    pts=pts[np.linalg.norm(pts,axis=1)<limit]
    if len(pts)<6:
        return None
    e=unit(np.cross(a,np.eye(3)[int(np.argmin(abs(a)))]))
    q=np.linspace(0.,np.pi,90,endpoint=False)
    extent=np.ptp(pts@(e[:,None]*np.cos(q)+np.cross(a,e)[:,None]*np.sin(q)),axis=0)
    return np.array([extent.min(),extent.max()])

def wrists(p,marks,lean=False):
    result={}
    for side in ('.R','.L'):
        elbow,wrist,knuckle=[marks[k+side] for k in ('lowerarm01','wrist','finger3-1')]
        length=np.linalg.norm(elbow-wrist)
        toward=unit(elbow-wrist)
        distal=unit(wrist-knuckle)
        values=[]
        for t in (-.16,-.06,0.,.06,.12,.24,.38):
            axis=unit(toward+distal) if t==0 else (toward if t>0 else distal)
            w=section(p,wrist+axis*t*length,axis,length*(.24 if t<0 else .218))
            values.append(None if w is None else as_list(w))
        item={'status':'REVIEW','axial_fraction':[-.16,-.06,0.,.06,.12,.24,.38],
              'min_max_calipers_bu':values,
              'wrist_to_middle_knuckle_turn_deg':round(float(np.degrees(
                  np.arccos(np.clip(distal@toward,-1.,1.)))),2)}
        if None not in values and np.min(values)>1.e-9:
            dia=np.sqrt(np.prod(np.array(values),axis=1))
            narrow=float(min(dia[1:4]))
            ratio=narrow/dia[5]
            item.update(waist_to_forearm=round(ratio,4),waist_to_palm=round(narrow/dia[0],4),
                        waist_over_forearm_length=round(narrow/length,4),status='MEASURED')
            notes=[]
            if (ratio>.932 and narrow/dia[0]>.82) or (lean and narrow/length>.18 and narrow/dia[0]>.78):
                notes.append('weak wrist taper')
            if ratio<.59 or narrow/length<.115 or (lean and narrow/length<.15 and narrow/dia[0]<.70):
                notes.append('abrupt narrowing')
            if item['wrist_to_middle_knuckle_turn_deg']>(36 if lean else 51):
                notes.append('check hand axis and grip')
            if notes:
                item.update(status='REVIEW',reason=', '.join(notes))
        else:
            item['reason']='incomplete local skin section'
        result['wrist'+side]=item
    return result

def proportions(p,marks):
    up=unit(marks['upperarm01.R']+marks['upperarm01.L']-marks['upperleg01.R']-marks['upperleg01.L'])
    _,weights=joint_data(geometry()[0])
    head=np.array([i for i,w in weights['head'] if i<13380 and w>.50],int)
    proj=p@up
    height=float(np.ptp(proj))
    head_span=float(np.ptp(proj[head]))
    shoulder=float(np.linalg.norm(marks['upperarm01.R']-marks['upperarm01.L']))
    data={'axial_skin_height_bu':round(height,6),'projected_head_region_bu':round(head_span,6),
          'shoulder_span_bu':round(shoulder,6),'projected_head_count':round(height/max(head_span,1.e-9),2)}
    for label,seq in CHAINS.items():
        totals=np.array([[np.linalg.norm(marks[y+s]-marks[x+s]) for x,y in zip(seq,seq[1:])]
                         for s in ('.R','.L')])
        data[label+'_segment_asymmetry_pct']=np.round(
            abs(totals[0]-totals[1])/np.maximum(totals.mean(axis=0),1.e-10)*100,2).tolist()
    return data

def evaluated_surface(objs,spans=None):
    verts,faces=[],[]
    dg=bpy.context.evaluated_depsgraph_get()
    for ob in objs:
        ev=ob.evaluated_get(dg)
        if ev.type!='MESH':
            raise ValueError('Evaluate mesh objects only: '+ob.name)
        m=ev.data
        matrix=np.array(ev.matrix_world)
        pts=np.empty(len(m.vertices)*3,dtype=np.float32)
        m.vertices.foreach_get('co',pts)
        xyz=pts.reshape(-1,3) @ matrix[:3,:3].T + matrix[:3,3]
        base=len(verts)
        if spans is not None:
            spans.append((len(faces),ob.name))
        verts.extend(xyz.tolist())
        faces.extend([tuple(base+i for i in pg.vertices) for pg in m.polygons])
    if not faces:
        raise ValueError('No faces in collision selection')
    return BVHTree.FromPolygons(verts,faces),np.asarray(verts)

@lru_cache(maxsize=2)
def hand_regions(side):
    _,weights=joint_data(geometry()[0])
    groups=np.zeros((13380,5))
    for name,rows in weights.items():
        if name.startswith('finger') and name.endswith('.'+side):
            for i,w in rows:
                if i<13380:
                    groups[i,int(name[6])-1]+=w
    return np.where(groups.max(axis=1)>.39,groups.argmax(axis=1)+1,0)

def sample_grip(controls_xyz,skin_xyz,prop,marks,side):
    from mathutils.kdtree import KDTree
    wrist=marks['wrist.'+side]
    length=np.linalg.norm(marks['lowerarm01.'+side]-wrist)
    near=np.flatnonzero(np.linalg.norm(controls_xyz-wrist,axis=1)<length)
    tree=KDTree(len(near))
    for i in near:
        tree.insert(controls_xyz[i],int(i))
    tree.balance()
    regions=hand_regions(side)
    samples=skin_xyz[np.linalg.norm(skin_xyz-wrist,axis=1)<.9*length]
    # Assign samples to local control weights. Grip distances are only proximity evidence.
    labels=np.array([regions[tree.find(pt)[1]] for pt in samples])
    mm=bpy.context.scene.unit_settings.scale_length*1000.
    gaps=np.array([prop.find_nearest(v)[3] for v in samples])*mm
    result={}
    for i,name in enumerate(('palm_zone','thumb','index','middle','ring','little')):
        xs=gaps[labels==i]
        result[name]={'samples':len(xs),'nearest_mm':round(float(xs.min()),4) if len(xs) else None,
                      'within_1mm':int((xs<=1.).sum())}
    return result

def neutral_alignment(ob,p,marks):
    """Test only a declared symmetric A-pose. Measurements come from deformed vertices, not saved pivots."""
    world=np.array(ob.matrix_world,float)[:3,:3]
    lateral=world[:,0].copy()
    lateral[2]=0.
    lateral=unit(lateral)
    up=np.array([0.,0.,1.])
    depth=np.cross(up,lateral)
    height=float(np.ptp(p[:,2]))
    if height<1.e-9:
        raise ValueError('Invalid standing height')
    mm=1000.*bpy.context.scene.unit_settings.scale_length
    pairs=[('shoulder','upperarm01'),('hip','upperleg01'),('elbow','lowerarm01'),
           ('wrist','wrist'),('knee','lowerleg01'),('ankle','foot')]
    pivot=.5*(marks['foot.R']+marks['foot.L'])
    summary={};issues=[];review=[]
    for label,key in pairs:
        a,b=[marks[key+suffix] for suffix in ('.R','.L')]
        mid=(a+b)*.5
        diff=b-a
        dx,dy,dz=diff@lateral,diff@depth,diff@up
        offset=(mid-pivot)@lateral
        angle=float(np.degrees(np.arctan2(dz,abs(dx))))
        twist=float(np.degrees(np.arctan2(dy,abs(dx))))
        summary[label]=dict(level_difference_mm=round(float(dz*mm),3),
            level_angle_deg=round(angle,3),yaw_deg=round(twist,3),
            lateral_midpoint_mm=round(float(offset*mm),3),
            depth_midpoint_mm=round(float((mid-pivot)@depth*mm),3))
        if abs(angle)>1.6 or abs(twist)>3. or abs(offset)>.012*height:
            issues.append('neutral '+label+' tilted, twisted or off the stance axis')
        elif abs(angle)>.64 or abs(twist)>1.4 or abs(offset)>.006*height:
            review.append('check neutral '+label+' alignment')
    rest=np.asarray(geometry()[0][:len(p)])
    cap=p[rest[:,2]>rest[:,2].max()-.055]
    head=float((cap.mean(0)-pivot)@lateral)
    if abs(head)>.012*height:
        issues.append('head off neutral stance axis')
    elif abs(head)>.005*height:
        review.append('check head over both feet')
    # Equal shoulders cannot detect a lean in profile. Check feet, hip, shoulder and head in depth.
    # Preserve a natural S curve. These allowances are for the standing model sheet, not action poses.
    head_depth=float((cap.mean(0)-pivot)@depth)
    sh=.5*(marks['upperarm01.R']+marks['upperarm01.L'])
    hip=.5*(marks['upperleg01.R']+marks['upperleg01.L'])
    spine=sh-hip
    trunk_pitch=float(np.degrees(np.arctan2(spine@depth,spine@up)))
    depth_checks={'head':head_depth,'shoulder':float((sh-pivot)@depth),'hip':float((hip-pivot)@depth)}
    for label,displacement in depth_checks.items():
        if abs(displacement)>.084*height:
            issues.append('neutral '+label+' outside standing depth range')
        elif abs(displacement)>.056*height:
            review.append('check neutral '+label+' in profile')
    if abs(trunk_pitch)>12.:
        issues.append('neutral trunk pitched in profile')
    elif abs(trunk_pitch)>7.75:
        review.append('check neutral trunk in profile')
    soles=[p[(rest[:,2]<.025)&(s*rest[:,0]>0.),2] for s in (-1,1)]
    foot_diff=abs(float(min(soles[1])-min(soles[0])))
    if foot_diff>.004*height:
        issues.append('feet at different heights')
    elif foot_diff>.0015*height:
        review.append('check foot levels')
    return dict(result='FAIL' if issues else 'REVIEW' if review else 'PASS',pairs=summary,
                head_off_axis_mm=round(head*mm,3),foot_level_difference_mm=round(foot_diff*mm,3),
                head_depth_from_ankles_mm=round(head_depth*mm,3),trunk_pitch_deg=round(trunk_pitch,3),
                assumptions='Symmetric upright A-pose. World Z vertical, object X lateral. Height-relative art-direction tolerances.',
                issues=issues,review=review)

def audit(ob,standing=False,poles=None,prop=(),clothes=(),grip=None,lean=False,contact_mm=2.,upright=False):
    if upright:
        standing=True
    if not standing and not poles:
        raise ValueError('Choose a pose expectation: standing or explicit poles')
    if grip and (grip not in ('R','L') or not prop):
        raise ValueError('A grip test needs a prop and a side')
    if not np.isfinite(contact_mm) or contact_mm<0.:
        raise ValueError('Invalid threshold')
    if ob in prop or ob in clothes or set(prop)&set(clothes):
        raise ValueError('Skin, prop and clothing selections must be disjoint')
    r,p,marks=inspect_chains(ob,standing,poles)
    if upright:
        alignment=r['alignment']=neutral_alignment(ob,p,marks)
        r['issues'].extend(alignment['issues'])
        r['review'].extend(alignment['review'])
    r.update(skin=ob.name,frame=bpy.context.scene.frame_current,
             scale_length=bpy.context.scene.unit_settings.scale_length,
             proportions=proportions(p,marks),wrist_profile='lean' if lean else 'general',
             wrists=wrists(p,marks,lean),contact_checks={},blender=bpy.app.version_string)
    r['review'] += [k+' '+row.get('reason','') for k,row in r['wrists'].items() if row['status']=='REVIEW']
    for name in ('elbow','knee'):
        if max(r['proportions'][name+'_segment_asymmetry_pct'])>13:
            r['review'].append('check left/right length difference: '+name)
    if prop or clothes:
        names={'skin':[]}
        skin,xyz=evaluated_surface([ob],names['skin'])
        surfs={'skin':skin}
        from bisect import bisect_right
        from collections import Counter
        def object_at(key,face):
            span=names[key]
            return span[bisect_right(span,(face+1,))-1][1]
        for key,items in [('prop',prop),('clothes',clothes)]:
            if not items:
                continue
            r[key+'_objects']=[o.name for o in items]
            names[key]=[]
            surfs[key]=evaluated_surface(items,names[key])[0]
            for prev in list(surfs)[:-1]:
                pairs=surfs[prev].overlap(surfs[key])
                r['contact_checks'][prev+'_vs_'+key]=len(pairs)
                if pairs:
                    pair_names=Counter((object_at(prev,a),object_at(key,b)) for a,b in pairs)
                    r.setdefault('contact_details',{})[prev+'_vs_'+key]=[
                        dict(first=a,second=b,pairs=count) for (a,b),count in pair_names.most_common(32)]
                    r['issues'].append(prev+' vs '+key+' intersecting surface pairs: '+str(len(pairs)))
        if grip:
            proximity=sample_grip(p,xyz,surfs['prop'],marks,grip)
            r['grip']={'side':grip,'near_mm':contact_mm,'sampled_nearest':proximity}
            near={name for name,v in proximity.items() if v['nearest_mm'] is not None and v['nearest_mm']<=contact_mm}
            if not near:
                r['issues'].append('no sampled hand contact within declared grip gap')
            elif 'thumb' not in near or len(near-{'thumb','palm_zone'})<2:
                r['review'].append('inspect thumb opposition and grip contact')
    r['result']='FAIL' if r['issues'] else 'REVIEW' if r['review'] else 'PASS'
    return r

def select(scene,regex):
    if not regex:
        return []
    exp=re.compile(regex)
    items=[o for o in scene.objects if o.type=='MESH' and (exp.fullmatch(o.name) or
           any(exp.fullmatch(c.name) for c in o.users_collection))]
    if not items:
        raise ValueError('No mesh object or collection matches '+regex)
    return items

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('blend',type=Path)
    cli.add_argument('--skin',default='Skin',help='Exact name of an intact HM08 skin')
    cli.add_argument('--standing',action='store_true',help='Expect relaxed arms down, standing knees forward')
    cli.add_argument('--pole',action='append',default=[],metavar='elbow.R=x,y,z')
    cli.add_argument('--upright',action='store_true',help='Require a centered symmetric low-arm modeling stance. Implies --standing.')
    cli.add_argument('--lean',action='store_true',help='Additional wrist alerts for slim stylized standing bodies')
    cli.add_argument('--prop',help='Full-match regex of prop objects or their direct collections')
    cli.add_argument('--clothes',help='Full-match regex of clothing objects or their direct collections')
    cli.add_argument('--grip',choices=('R','L'))
    cli.add_argument('--contact-mm',type=float,default=2.)
    cli.add_argument('--frame',type=int)
    cli.add_argument('--out',required=True,type=Path)
    cli.add_argument('--strict',action='store_true',help='Exit with error on FAIL or REVIEW')
    args=cli.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:])
    if args.out.exists() or args.out.suffix.lower()!='.json':
        cli.error('Choose a fresh .json path')
    poles={}
    for spec in args.pole:
        name,sep,values=spec.partition('=')
        v=np.array([float(x) for x in values.split(',')])
        if not sep or len(v)!=3 or name in poles:
            cli.error('Expected one vector per joint: --pole elbow.R=0,1,0')
        poles[name]=unit(v)
    if not poles and not (args.standing or args.upright):
        cli.error('Specify --standing or one or more --pole values')
    bpy.ops.wm.open_mainfile(filepath=str(args.blend.resolve()),use_scripts=False,load_ui=False)
    sc=bpy.context.scene
    if args.frame is not None:
        sc.frame_set(args.frame)
    report=audit(sc.objects[args.skin],args.standing,poles,select(sc,args.prop),select(sc,args.clothes),
                 args.grip,args.lean,args.contact_mm,args.upright)
    report['file']=args.blend.name
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf-8') as f:
        json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(report['result'],{k:v['status'] for k,v in report['chains'].items()},report['issues'],report['review'])
    if args.strict and report['result']!='PASS':
        raise RuntimeError('Check pose report '+str(args.out))
if __name__=='__main__':
    main()
