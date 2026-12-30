"""Blender 4.5. Measure a neutral mesh against fixed orthographic landmarks.
Optional bounded, reversible shape-key proposal for a single unbound continuous skin.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sheet_space import Sheet, NAMES, number, require
from audit_skin import inspect


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(2**20), b''):
            h.update(block)
    return h.hexdigest()


def fingerprint(me):
    # Vertex count alone does not protect against reordering or a new retopology.
    h = hashlib.sha256()
    h.update(np.array([len(me.vertices),len(me.edges),len(me.polygons)], dtype='<i8').tobytes())
    for seq,key in ((me.loops,'vertex_index'), (me.polygons,'loop_total')):
        x = np.empty(len(seq),dtype=np.int32)
        seq.foreach_get(key,x)
        h.update(x.astype('<i4',copy=False).tobytes())
    return h.hexdigest()


def points(ob):
    geo = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    require(fingerprint(geo.data) == fingerprint(ob.data), 'Evaluated vertex order/topology changed')
    return np.array([geo.matrix_world @ v.co for v in geo.data.vertices])*1000


def marks(sheet, cfg, size):
    seen = set()
    result = []
    for m in cfg['landmarks']:
        key = m['name']
        require(isinstance(key,str) and key.strip() and key not in seen, 'Missing or duplicate name')
        seen.add(key)
        role = m['role']
        require(role in ('fit','check','estimate','pin'), 'Set role explicitly')
        ids = m['vertices']
        require(isinstance(ids,list) and ids and all(type(i) is int and 0<=i<size for i in ids)
                and len(set(ids))==len(ids), 'Invalid marker vertices '+key)
        uv = m.get('pixels',{})
        require(isinstance(uv,dict) and set(uv)<=set(NAMES), 'Unknown view '+key)
        require(bool(uv) == (role!='pin'), 'Only pins omit pixels')
        tol = number(m.get('tolerance_px',cfg['tolerance_px']),key)
        require(tol>0, 'Need a positive tolerance')
        world = defaultdict(list)
        for view, xy in uv.items():
            for axis,val in sheet.unproject(view,xy).items():
                world[axis].append(val)
        target = {axis:float(np.mean(v)) for axis,v in world.items()}
        spread = {axis:(max(v)-min(v))*sheet.ppm*.001 for axis,v in world.items() if len(v)>1}
        conflicts = ['XYZ'[k] for k,e in spread.items() if e>2*tol+1e-7]
        axes = m.get('move','XYZ')
        require(isinstance(axes,str) and axes and set(axes)<=set('XYZ') and len(set(axes))==len(axes),'Invalid move axes')
        if role == 'fit':
            require(any('XYZ'[k] in axes for k in target),'Cannot fit an unobserved axis')
        radius = number(m.get('radius_mm',0),key)
        require(role not in ('fit','pin') or radius>0,'Set radius_mm explicitly for '+key)
        result.append(dict(name=key,role=role,vertices=ids,pixels=uv,tolerance_px=tol,
                           target=target,conflicts=conflicts,spread=spread,radius_mm=radius,move=axes))
    require(any(m['role'] in ('fit','check') for m in result),'No measured landmarks')
    used=set()
    for m in result:
        if m['role']=='estimate':
            continue
        require(used.isdisjoint(m['vertices']),'The same vertex cannot appear twice. Use one marker with multiple views.')
        used.update(m['vertices'])
    return result


def visible(tree, p, view, sheet):
    # One mesh only. True grazing hits and near-contact folds need a visual check.
    d=Vector({'front':(0,-1,0),'back':(0,1,0),'side':(sheet.axes['side'][1],0,0)}[view])
    hit,_,_,dist=tree.ray_cast(Vector(p)+d*.05,d)
    return None if hit is None else round(float(dist)+.05,3)


def occlusion_mesh(mesh, p):
    mesh.calc_loop_triangles()
    polygons=[t.vertices[:] for t in mesh.loop_triangles]
    require(polygons,'Need a surface')
    return BVHTree.FromPolygons(p.tolist(),polygons,all_triangles=True)


def review(sheet, items, p, mesh):
    # Visibility is limited to the nominated mesh, before hair, clothing or shading.
    tree=occlusion_mesh(mesh,p)
    rows = []
    for m in items:
        q = p[m['vertices']].mean(axis=0)
        for view, expected in m['pixels'].items():
            uv = sheet.project(view,q)
            error = uv-expected
            mag = float(np.linalg.norm(error))
            hits={str(j):t for j in m['vertices'] if (t:=visible(tree,p[j],view,sheet)) is not None}
            status = ('ESTIMATE' if m['role']=='estimate' else 'CONFLICT' if m['conflicts']
                      else 'OCCLUDED' if hits
                      else 'IN_BAND' if mag<=m['tolerance_px'] else 'REVIEW')
            change = { 'XYZ'[k]:round(v-q[k],3) for k,v in sheet.unproject(view,expected).items() }
            rows.append(dict(name=m['name'],role=m['role'],view=view,target_px=expected,hit_toward_camera_mm=hits,
                             mesh_px=uv.round(3).tolist(),error_px=round(mag,4),
                             suggest_mm=change,tolerance_px=m['tolerance_px'],status=status))
    return rows


def profiles(sheet,cfg,mesh,p):
    """Intersect the evaluated edges with each pixel scanline. Only use ONE isolated object."""
    seq=cfg.get('profiles',[])
    require(isinstance(seq,list), 'profiles must be an array')
    if not seq:
        return []
    edges=np.empty(2*len(mesh.edges),np.int32)
    mesh.edges.foreach_get('vertices',edges)
    edges=edges.reshape(-1,2)
    need=set()
    data=[]
    for spec in seq:
        view,name,side=spec['view'],spec['name'],spec['edge']
        require(view in NAMES and side in ('left','right','top','bottom'),'Bad profile view/edge')
        require(isinstance(name,str) and name.strip() and name not in need,'Duplicate profile name')
        need.add(name)
        axis=int(side in ('top','bottom'))
        test=np.array([sheet.pixel(view,pt) for pt in spec['pixels']])
        require(2<=len(test)<=1024 and np.all(np.diff(test[:,1-axis])>0),
                'Sort distinct profile rows/columns in ascending order')
        require(spec.get('visibility_verified') is True and spec['evidence'].strip(),
                'Use an unobstructed same-layer profile only')
        tol=number(spec['tolerance_px'],'profile tolerance')
        require(tol>0,'Bad profile tolerance')
        uv=sheet.project(view,p)
        a,b=uv[edges[:,0]],uv[edges[:,1]]
        u,v=a[:,1-axis],b[:,1-axis]
        low,high=np.minimum(u,v),np.maximum(u,v)
        rows=[]
        for pt in test:
            w=pt[1-axis]
            mask=(low<=w)&(high>=w)&(high>low)
            require(mask.any(),'Empty section '+name+' at '+str(w))
            x=a[mask,axis]+(w-u[mask])/(v[mask]-u[mask])*(b[mask,axis]-a[mask,axis])
            loc=pt.copy()
            loc[axis]=x.min() if side in ('left','top') else x.max()
            offset=loc[axis]-pt[axis]
            rows.append(dict(target_px=pt.tolist(),mesh_px=loc.round(4).tolist(),delta_px=round(float(offset),4)))
        errors=[abs(r['delta_px']) for r in rows]
        data.append(dict(name=name,view=view,edge=side,rows=rows,tolerance_px=tol,
                         in_band=sum(e<=tol for e in errors),median_px=round(float(np.median(errors)),4),
                         worst_px=max(errors),evidence=spec['evidence']))
    return data


def stats(rows):
    out = {}
    for view in NAMES:
        out[view]={}
        for role in ('fit','check','estimate'):
            vals = [r for r in rows if r['view']==view and r['role']==role]
            x = [r['error_px'] for r in vals if r['status'] in ('IN_BAND','REVIEW')]
            out[view][role]=dict(labeled=len(vals),valid=len(x),
                in_band=sum(r['status']=='IN_BAND' for r in vals),
                conflicts=sum(r['status']=='CONFLICT' for r in vals),
                occluded=sum(r['status']=='OCCLUDED' for r in vals),
                median_px=round(float(np.median(x)),4) if x else None,
                worst_px=max(x) if x else None)
    return out


def field(p, items, max_mm):
    active=[m for m in items if m['role'] in ('fit','pin')]
    require(0 < len(active) <= 160 and any(m['role']=='fit' for m in active), 'Need 1..160 controls')
    require(not any(m['conflicts'] for m in active), 'Inconsistent projections. Check original views before moving vertices.')
    bases=[]
    for m in active:
        c=p[m['vertices']].mean(axis=0)
        r=np.linalg.norm(p-c,axis=1)/m['radius_mm']
        bases.append(np.maximum(0,1-r)**4*(4*r+1))
    kernels=np.stack(bases,axis=1)
    record=np.stack([kernels[m['vertices']].mean(axis=0) for m in active])
    # A missing axis is constrained to its original value at the corresponding control.
    desired=np.zeros((len(active),3))
    for i,m in enumerate(active):
        for k,v in m['target'].items():
            if 'XYZ'[k] in m['move']:
                desired[i,k]=v-p[m['vertices'],k].mean()
    require(np.linalg.cond(record)<1e5,'Duplicate, poorly supported or nearly coincident controls')
    delta=kernels@np.linalg.solve(record,desired)
    maximum=float(np.max(np.linalg.norm(delta,axis=1)))
    require(np.isfinite(delta).all() and maximum>1e-6,'Empty or invalid correction')
    scale=min(1.,max_mm/maximum)
    return delta*scale, scale


def triangle_safety(mesh,p,q):
    mesh.calc_loop_triangles()
    tri=np.array([t.vertices[:] for t in mesh.loop_triangles])
    def normals(x):
        a,b,c=x[tri].transpose(1,0,2)
        return np.cross(b-a,c-a)
    a,b=normals(p),normals(q)
    prev=np.linalg.norm(a,axis=1)
    now=np.linalg.norm(b,axis=1)
    require(np.all(prev>1e-9) and np.all(now>1e-9),'Degenerate triangle')
    cos=np.sum(a*b,axis=1)/(prev*now)
    ratio=now/prev
    return {'min_normal_dot':float(cos.min()),'min_area_ratio':float(ratio.min()),
            'max_area_ratio':float(ratio.max()),'flips':int((cos<=0).sum())}

def safe_trial(ob, src, cfg, sheet, p, controls, before, cap):
    require(0<cap<=sheet.height_m*10,'Use a positive limit no larger than 1% of stature (mm)')
    require(len(ob.modifiers)==0 and not ob.data.shape_keys and not ob.parent and not ob.constraints
            and ob.data.users==1 and not ob.animation_data and not ob.data.animation_data
            and not ob.library and not ob.data.library,'Trial requires a single-user, unbound base with no modifiers or animation')
    require(np.allclose(ob.matrix_world,np.eye(4),atol=1.e-6),'Apply transforms on the working copy first')
    require(cfg.get('neutral_verified') is True and cfg.get('source_sha256','').lower()==sha(src),
            'Trial needs a verified neutral pose and frozen source hash')
    require(any(m['role']=='check' and m['status'] in ('IN_BAND','REVIEW') for m in before),
            'Reserve independent visible checks')
    require(not any(m['role']=='fit' and m['status']=='OCCLUDED' for m in before),
            'Fit points must be visible on the nominated surface')
    a=set(i for m in controls if m['role'] in ('fit','pin') for i in m['vertices'])
    b=set(i for m in controls if m['role']=='check' for i in m['vertices'])
    require(a.isdisjoint(b),'Check vertices cannot be used as controls')
    base=inspect(ob.data,ob.matrix_world)
    require(not base['faults'] and not base['boundary_loop_sizes'],'Expected a single closed continuous skin')
    delta,scale=field(p,controls,cap)
    ob.shape_key_add(name='Basis', from_mix=False)
    key=ob.shape_key_add(name='Reference adjustment',from_mix=False)
    key.data.foreach_set('co',((p+delta)*.001).astype(np.float32).ravel())
    result={'largest_step_mm':float(np.linalg.norm(delta,axis=1).max()),'step_scale':scale,
            'changed_vertices':int((np.linalg.norm(delta,axis=1)>1.e-4).sum()),'checks':[]}
    for value in (.25,.5,.75,1.):
        key.value=value
        ob.data.update()
        bpy.context.view_layer.update()
        q=points(ob)
        require(np.max(np.abs(q-(p+delta*value)))<.002,'Unexpected evaluated position')
        quality=triangle_safety(ob.data,p,q)
        require(not quality['flips'] and quality['min_area_ratio']>.35 and quality['max_area_ratio']<2.8,
                'Surface folded or overstretched. Reduce the step or adjust support radii.')
        ev=ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        skin=inspect(ev.data,ev.matrix_world)
        require(not skin['faults'] and not skin['boundary_loop_sizes'],
                'Skin continuity or collision failure at '+str(value)+': '+str(skin['faults']))
        result['checks'].append(dict(value=value,islands=skin['islands'],overlaps=skin['nonadjacent_overlaps'],**quality))
    after=review(sheet,controls,q,ob.data)
    require(not any(u['status'] in ('IN_BAND','REVIEW') and v['status']=='OCCLUDED' for u,v in zip(before,after)),
            'Previously visible landmark hidden after trial')
    require(sum(i['error_px']**2 for i in after if i['role']=='fit') <
            sum(i['error_px']**2 for i in before if i['role']=='fit'),'No net improvement on fit controls')
    guard=number(cfg.get('max_holdout_loss_px',.5),'max_holdout_loss_px')
    require(guard>=0,'Non-negative holdout margin required')
    worse=[u['name']+'@'+u['view'] for u,v in zip(before,after) if u['role']=='check'
           and u['status'] in ('IN_BAND','REVIEW') and (v['error_px']-u['error_px']>guard or
           (u['status']=='IN_BAND' and v['status']!='IN_BAND'))]
    require(not worse, 'Held-out points regressed: '+str(worse))
    return after, result, q


def load(file, name):
    bpy.ops.wm.open_mainfile(filepath=str(file),load_ui=False,use_scripts=False)
    ob=bpy.context.scene.objects.get(name)
    require(ob is not None and ob.type=='MESH','Name a mesh in the active scene')
    require(abs(bpy.context.scene.unit_settings.scale_length-1)<1.e-6, 'Expected one metre per Blender unit')
    bpy.context.view_layer.update()
    return ob


def check_profiles(cfg,initial,after):
    for u,v in zip(initial,after):
        spec=next(x for x in cfg['profiles'] if x['name']==u['name'])
        lock=spec.get('guard_px')
        if lock is not None:
            margin=number(lock,'guard_px')
            require(margin>=0 and all(abs(y['delta_px'])<=abs(x['delta_px'])+margin
                                     for x,y in zip(u['rows'],v['rows'])), 'Protected profile regressed '+u['name'])
        if 'protect_summary' in spec:
            require(type(spec['protect_summary']) is bool,'protect_summary must be boolean')
        if spec.get('protect_summary'):
            require(v['in_band']>=u['in_band'] and v['median_px']<=u['median_px'] and v['worst_px']<=u['worst_px'],
                    'Protected median, maximum or coverage regressed '+u['name'])


def scan_steps(ob,src,cfg,sheet,p,controls,before,initial,steps):
    """Run independent bounded trials. No saving, scoring or use of checks as fit inputs."""
    require(bpy.app.background and ob.data.shape_keys is None,'Compare only a plain base in a background process')
    require(2<=len(steps)<=10 and len(set(steps))==len(steps) and
            all(0<cap<=sheet.height_m*10 for cap in steps),'Give 2..10 different positive trial caps up to 1 percent of height')
    rows=[]
    for cap in sorted(steps):
        row={'cap_mm':cap}
        try:
            after,quality,q=safe_trial(ob,src,cfg,sheet,p,controls,before,cap)
            profile_after=profiles(sheet,cfg,ob.data,q)
            row.update(largest_step_mm=quality['largest_step_mm'],
                       checks_in_band=sum(m['role']=='check' and m['status']=='IN_BAND' for m in after),
                       check_review=sum(m['role']=='check' and m['status']=='REVIEW' for m in after),
                       check_occluded=sum(m['role']=='check' and m['status']=='OCCLUDED' for m in after),
                       min_area_ratio=min(m['min_area_ratio'] for m in quality['checks']),
                       profiles=[{k:r[k] for k in ('name','in_band','median_px','worst_px')} for r in profile_after])
            check_profiles(cfg,initial,profile_after)
            row['status']='REVIEW_CANDIDATE'
        except ValueError as exc:
            row.update(status='REJECTED',reason=str(exc))
        finally:
            # Each case starts with the same static vertices. Never clear existing keys.
            if ob.data.shape_keys is not None:
                ob.shape_key_clear()
            ob.data.update()
            bpy.context.view_layer.update()
            require(ob.data.shape_keys is None and np.max(np.abs(points(ob)-p))<.002,'Could not reset trial geometry')
        rows.append(row)
    return rows


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source',required=True,type=Path)
    ap.add_argument('--mesh',required=True)
    ap.add_argument('--marks',type=Path)
    ap.add_argument('--sheet',type=Path)
    ap.add_argument('--out',type=Path)
    mode=ap.add_mutually_exclusive_group()
    mode.add_argument('--fingerprint',action='store_true')
    mode.add_argument('--trial-mm',type=float)
    mode.add_argument('--compare-mm',type=float,nargs='+',help='Compare several caps in memory without saving a blend')
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(bpy.app.background, 'Background only')
    src=args.source.resolve(strict=True)
    source_hash=sha(src)
    ob=load(src,args.mesh)
    meta=dict(mesh=ob.name,source_sha256=source_hash,layout_sha256=fingerprint(ob.data),count=len(ob.data.vertices))
    if args.fingerprint:
        require(args.trial_mm is None,'No trials in fingerprint mode')
        print(json.dumps(meta,ensure_ascii=False))
        return
    require(args.sheet and args.marks and args.out, 'Need --sheet, --marks and a NEW --out folder')
    mark_id=sha(args.marks)
    cfg=json.loads(args.marks.read_text(encoding='utf-8-sig'))
    require(cfg.get('mesh',args.mesh)==args.mesh and cfg.get('count',meta['count'])==meta['count'],'Wrong mesh or vertex count')
    require('sha256' in cfg and cfg['layout_sha256']==meta['layout_sha256'],'Need sheet hash and matching vertex layout')
    require(cfg.get('neutral_verified') is True and isinstance(cfg.get('pose_note'),str) and
            cfg['pose_note'].strip(),'Verify sheet pose, document differences, then enable comparison')
    sheet=Sheet(cfg,args.sheet)
    im=bpy.data.images.load(str(args.sheet.resolve()), check_existing=False)
    require(tuple(im.size)==(sheet.w,sheet.h),'Actual sheet dimensions differ from manifest')
    bpy.data.images.remove(im)
    require(not args.out.exists(),'Use a fresh output folder')
    p=points(ob)
    require(np.isfinite(p).all(),'Bad points')
    require(cfg.get('source_sha256',source_hash)==source_hash, 'Recorded source no longer matches')
    controls=marks(sheet,cfg,len(p))
    before=review(sheet,controls,p,ob.data)
    report=dict(**meta,sheet_sha256=sheet.digest,marks_sha256=mark_id,registration=sheet.calibration(),
                px_per_m=sheet.ppm,frame=bpy.context.scene.frame_current,pose=cfg['pose_note'],
                before=before,by_view=stats(before),profiles=profiles(sheet,cfg,ob.data,p),status='MEASURED',
                conflicts={m['name']:m['conflicts'] for m in controls if m['conflicts']},
                absent_views=[view for view in NAMES if not any(r['view']==view and r['status'] in ('IN_BAND','REVIEW') for r in before)])
    if args.compare_mm is not None:
        report['candidates']=scan_steps(ob,src,cfg,sheet,p,controls,before,report['profiles'],args.compare_mm)
        report['status']='COMPARED'
    if args.trial_mm is not None:
        after,quality,q=safe_trial(ob,src,cfg,sheet,p,controls,before,args.trial_mm)
        profile_after=profiles(sheet,cfg,ob.data,q)
        check_profiles(cfg,report['profiles'],profile_after)
        report.update(after=after,after_by_view=stats(after),profiles_after=profile_after,quality=quality,status='TRIAL')
    args.out.mkdir(parents=True,exist_ok=False)
    if args.trial_mm is not None:
        save=(args.out/'trial.blend').resolve()
        bpy.context.preferences.filepaths.save_version=0
        bpy.ops.wm.save_as_mainfile(filepath=str(save),compress=True,copy=True,relative_remap=True)
        ob=load(save,args.mesh)
        require(fingerprint(ob.data)==meta['layout_sha256'] and np.max(np.abs(points(ob)-q))<.002,'Reopen mismatch')
        report['trial_sha256']=sha(save)
    require(sha(src)==source_hash and sha(args.marks)==mark_id and sha(args.sheet)==sheet.digest,
            'Input changed during audit')
    (args.out/'landmarks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(report['status'],len(before),'projections. Diagnostics only, not a likeness score.')

if __name__=='__main__':
    main()
