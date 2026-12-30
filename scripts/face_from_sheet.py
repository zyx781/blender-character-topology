"""Fit one symmetric HM08 head from calibrated sheet marks in Blender 4.5.
Load the unmodified body_from_sheet.py output. The guide layers are static.
"""
import argparse,json,sys,time
from pathlib import Path
import numpy as np
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sheet_space import Sheet,require,number
from body_from_sheet import LAYOUT
from fit_landmarks import sha,fingerprint,triangle_safety
from audit_skin import inspect

def ease(x):
    t=np.clip(x,0,1)
    return t*t*(3-2*t)

def marks(cfg,sheet):
    def pt(key):return sheet.unproject('front',cfg[key])
    inner,outer,upper,lower=[pt(k) for k in ('inner','outer','upper','lower')]
    scale=sheet.height_m/1.75
    require(4*scale<inner[0]<upper[0]<outer[0]<68*scale and
            inner[0]<lower[0]<outer[0] and 18*scale<outer[0]-inner[0]<54*scale and
            4*scale<upper[2]-lower[2]<25*scale,'Check eye width, height and panel')
    require(len(cfg['jaw'])==2 and len(cfg['brow'])==3,'Two jaw guides and three brow points required')
    jaw=[sheet.unproject('front',row) for row in cfg['jaw']]
    require(0<jaw[1][0]<jaw[0][0] and jaw[1][2]<jaw[0][2],'Jaw points must descend toward chin')
    for xy in cfg['brow']:sheet.unproject('front',xy)
    side=[sheet.unproject('side',cfg[k]) for k in ('nose','lip','chin')]
    require(lower[2]>side[0][2]>side[1][2]>side[2][2] and all(a[1]<0 for a in side),'Check nose, lip, chin and profile direction')
    require(pt('mouth')[0]>0 and abs(pt('mouth')[2]-side[1][2])<14*scale,'Review mouth height across views')
    require(4<number(cfg['iris_mm'],'iris')<26 and len(bytes.fromhex(cfg['iris_rgb']))==3,'Check iris diameter and color')
    require(isinstance(cfg['note'],str) and cfg['note'].strip(),'Record visibility and estimates')
    # Front describes expression. A side drawing often has different vertical alignment.
    center=pt('mouth_mid')
    require(abs(center[0])<3*scale and abs(center[2]-pt('mouth')[2])<7*scale,'Check mouth midline and smile')
    side[1]={1:side[1][1],2:center[2]}
    # Align corner positions and vertical opening, never force the midpoint x twice.
    return [('inner',7769,inner),('outer',7754,outer),('upper',7748,{2:upper[2]}),
            ('lower',7761,{2:lower[2]}),('nose',5054,side[0]),('lip',474,side[1]),
            ('chin',5162,{1:side[2][1]}),('jaw1',11850,{0:jaw[0][0]}),
            ('jaw2',11849,{0:jaw[1][0]})]

def propose(p,items,scale,auto):
    # Local radial interpolation, separated by dimension. Mirroring preserves the seam.
    q=p.copy()
    mask=ease((p[:,2]-p[747,2]+23*scale)/(22*scale))*ease((34*scale-p[:,1])/(38*scale))
    mask*=ease((p[:,2].max()-p[:,2])/(52*scale))
    active=mask>0
    for axis,spread in enumerate(((31,39,28) if auto else (24,25,22),(28,32,21),(19,22,13))):
        pts=[];delta=[]
        for label,i,goal in items:
            if axis not in goal:continue
            for sign in ([1,-1] if p[i,0]>.01 else [1]):
                pts.append(p[i]*[sign,1,1])
                delta.append((goal[axis]-p[i,axis])*(sign if axis==0 else 1))
        unit=np.asarray(spread)*scale
        def phi(v):
            d=(v[:,None,:]-np.asarray(pts))/unit
            return np.exp(-.5*np.sum(d*d,axis=2))
        co=np.linalg.solve(phi(np.asarray(pts))+.035*np.eye(len(pts)),delta)
        q[active,axis]+=mask[active]*(phi(p[active])@co)
    return q

def errors(p,items,sheet):
    return {label:{'vertex':i,'axes':' '.join('xyz'[k] for k in goal),
           'error_px':round(float(np.linalg.norm([p[i,k]-v for k,v in goal.items()])*sheet.ppm/1000),4)}
           for label,i,goal in items}

def average(rows):return round(float(np.mean([x['error_px'] for x in rows.values()])),4)

def intersections(me,p):
    faces=[tuple(f.vertices) for f in me.polygons]
    tree=BVHTree.FromPolygons(p.tolist(),faces)
    return {tuple(sorted((i,j))) for i,j in tree.overlap(tree) if i!=j and set(faces[i]).isdisjoint(faces[j])}

def solve(me,p,items,sheet,auto=False):
    scale=sheet.height_m/1.75
    d=propose(p,items,scale,auto)-p
    peak=float(np.max(np.linalg.norm(d,axis=1)))
    require(peak<34*scale,'Check panel registration and landmark identity')
    before=errors(p,items,sheet);old=intersections(me,p)
    attempts=[]
    for t in (1,.85,.7,.55,.4,.25):
        q=(p+d*t).astype('f').astype(float)
        quality=triangle_safety(me,p,q)
        row=dict(weight=t,peak_mm=round(peak*t,3),**quality)
        attempts.append(row)
        if peak*t>17*scale or quality['min_area_ratio']<.35 or quality['max_area_ratio']>2.8 or quality['min_normal_dot']<.18:continue
        now=intersections(me,q)
        row['new_intersections']=len(now-old)
        if now-old:continue
        after=errors(q,items,sheet)
        if average(after)>average(before):continue
        return q,dict(before=before,after=after,mean_before_px=average(before),mean_after_px=average(after),
                      attempts=attempts,original_intersections=len(old),remaining_intersections=len(now))
    raise ValueError('No safe deformation. Recheck guides. '+str(attempts))

def refine_lids(me,p,q,items,sheet,report,rows=None):
    """Local residual on canthi (x,z) and lids (z) only. Keep solved depth."""
    keys=['inner','outer','upper','lower']
    extras=[]
    if rows is not None:
        require(len(rows)==2,'Expected two lower-lid heights')
        for label,i,v in zip(('tear_side','temple_side'),(7763,7758),rows):
            z=sheet.unproject('front',[float(sheet.origin['front'][0]),v])[2]
            extras.append((label,i,{2:q[i,2]+.72*np.clip(z-q[i,2],-2.6,2.6)}))
    def eye_err(a):
        return average({k:r for k,r in errors(a,items,sheet).items() if k in keys})
    def projected(a):
        return {name:sheet.project('front',a[i]).round(3).tolist() for name,i,_ in items if name in keys}
    D=np.zeros_like(q)
    scale=sheet.height_m/1.75
    for ax in [0,2]:
        ctr=[];delta=[]
        for label,i,goal in items+extras:
            if label not in keys+['tear_side','temple_side'] or ax not in goal:continue
            for s in (1,-1):
                ctr.append(q[i]*[s,1,1])
                delta.append((goal[ax]-q[i,ax])*(s if ax==0 else 1))
        def kernel(a):
            diff=(a[:,None,:]-np.array(ctr))/(np.array([11,10,7])*scale)
            return np.exp(-.5*np.sum(diff**2,axis=2))
        reg=.023 if extras else .08
        D[:,ax]=kernel(q)@np.linalg.solve(kernel(np.asarray(ctr))+reg*np.eye(len(ctr)),delta)
    peak=np.linalg.norm(D,axis=1).max()
    trial=q
    before=eye_err(q)
    if peak>.01:
        existing=intersections(me,q)
        for w in [1.,.7,.4,.2]:
            candidate=q+D*min(1.,2.7*scale/peak)*w
            safety=triangle_safety(me,p,candidate)
            if safety['min_area_ratio']<.35 or safety['max_area_ratio']>2.8 or safety['min_normal_dot']<.18:continue
            if np.linalg.norm(candidate-p,axis=1).max()>17*scale:continue
            if eye_err(candidate)>=before or intersections(me,candidate)-existing:continue
            if average(errors(candidate,items,sheet))>average(errors(q,items,sheet)):continue
            trial=candidate
            break
    report['eye_refinement']=dict(before_px=before,after_px=eye_err(trial),rim_px=projected(trial),
                                  peak_mm=round(float(np.linalg.norm(trial-q,axis=1).max()),4),
                                  safety=triangle_safety(me,p,trial))
    return trial


# Matched by the HM08 topology fingerprint. This is the mandibular edge
# chain behind the two original jaw handles, not the outline of a bare neck.
MANDIBLE=[747,7448,7449,7623,7624,7593,10365,7594,7595,7596,7597,7614]

def jaw_stencil(me):
    ids=set(MANDIBLE)
    loop={i:[] for i in ids}
    neighbors={i:set() for i in ids}
    for poly in me.polygons:
        f=list(poly.vertices)
        for i in ids.intersection(f):
            j=f.index(i);loop[i].append(f)
            neighbors[i].update([f[j-1],f[(j+1)%len(f)]])
    for u,v in zip(MANDIBLE,MANDIBLE[1:]):
        require(v in neighbors[u],'Unexpected jaw connectivity')
    def limit(p):
        out=[]
        for i in MANDIBLE:
            n=len(loop[i])
            require(n==len(neighbors[i]),'Open jaw fan')
            F=p[loop[i]].mean((0,1))
            R=(p[list(neighbors[i])].mean(0)+p[i])*.5
            out.append((F+2*R+(n-3)*p[i])/n)
        return np.array(out)
    return limit

def jaw_metrics(uv,rows):
    x,y=np.asarray(rows).T
    error=np.interp(x,*uv.T)-y
    return dict(columns=len(rows),mean_px=round(float(abs(error).mean()),4),
                max_px=round(float(abs(error).max()),4))

def refine_jaw(me,p,q,rows,sheet,report,precise=False):
    limit=jaw_stencil(me)
    def proj(a):
        uv=sheet.project('front',limit(a))
        uv[:,0]-=sheet.origin['front'][0]
        require(np.all(np.diff(uv[:,0])>0),'Jaw folds over')
        return uv
    start=proj(q)
    rows=sorted(rows)
    X,Y=np.array(rows).T
    require(len(X)>=24 and np.all(np.diff(X)>0) and X[-1]<start[-1,0]*1.12,'Check jaw trace')
    usable=[r for r in rows if r[0]<start[-1,0]]
    before=jaw_metrics(start,usable)
    centers=limit(q)
    # Smooth residuals at the measured jaw, tapered toward ears, neck and midline.
    scale=sheet.height_m/1.75
    anchor=centers[1:]
    dx=start[1:,0]
    pred=np.interp(dx,X,Y)
    outer=np.polyfit(X[-12:],Y[-12:],1)
    pred=np.where(dx>X[-1],np.polyval(outer,dx),pred)
    offset=(start[1:,1]-pred)*1000/sheet.ppm
    offset=np.clip(offset,-7*scale,7*scale)
    def kernel(a):
        b=a.copy();b[:,0]=abs(b[:,0])
        d=(b[:,None,:]-anchor)/(np.array([10,16,15])*scale)
        return np.exp(-.5*(d*d).sum(2))
    D=kernel(q)@np.linalg.solve(kernel(anchor)+.16*np.eye(len(dx)),offset)
    D*=ease(abs(q[:,0])/(9*scale))
    if precise:
        from face_planes_fit import jaw_delta
        field=jaw_delta(kernel,q,scale,limit,start,usable,sheet.ppm)
        if field is not None:D=field
    best=q
    selected=0
    original=intersections(me,q)
    for weight in (1.,.68,.4):
        candidate=q.copy();candidate[:,2]+=D*weight
        quality=triangle_safety(me,p,candidate)
        if quality['min_area_ratio']<.35 or quality['max_area_ratio']>2.8 or quality['min_normal_dot']<.18:continue
        if np.linalg.norm(candidate-p,axis=1).max()>17*scale:continue
        if jaw_metrics(proj(candidate),usable)['mean_px']>=before['mean_px']:continue
        if intersections(me,candidate)-original:continue
        best=candidate;selected=weight;break
    report['jaw_arc']=dict(before=before,after=jaw_metrics(proj(best),usable),weight=selected,
        initial_arc=start.round(4).tolist(),final_arc=proj(best).round(4).tolist(),
        max_mm=round(float(np.max(abs(D))*selected),4),safety=triangle_safety(me,p,best))
    return best

def profile_check(o,sheet,observations):
    """Intersect evaluated mesh edges with horizontal planes at held-out rows."""
    if not observations:return {}
    bpy.context.view_layer.update()
    obj=o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me=obj.to_mesh()
    try:
        p=np.array([v.co[:] for v in me.vertices])*1000
        e=np.array([v.vertices[:] for v in me.edges])
        a,b=p[e].transpose(1,0,2)
        rows=[]
        for uv in observations:
            xy=sheet.unproject('side',uv);z=xy[2]
            keep=(a[:,2]>z)!=(b[:,2]>z)
            u,v=a[keep],b[keep]
            require(len(u)>0,'No mesh at profile sample height')
            y=(u[:,1]+(v[:,1]-u[:,1])*(z-u[:,2])/(v[:,2]-u[:,2])).min()
            rows.append(dict(sample=uv,delta_mm=round(float(xy[1]-y),5),error_px=round(float(abs(y-xy[1])*sheet.ppm*.001),4)))
        return dict(rows=rows,mean_px=round(float(np.mean([r['error_px'] for r in rows])),4),
                    max_px=max(r['error_px'] for r in rows))
    finally:obj.to_mesh_clear()

def refine_depth(ob,p,q,sheet,fit_rows,report):
    """Adjust forward depth only. Never select a trial on the reserved check rows."""
    def measure(trial):
        ob.data.vertices.foreach_set('co',(trial*.001).astype('f').ravel())
        ob.data.update()
        return profile_check(ob,sheet,fit_rows)
    if len(fit_rows)<5:return q
    current=measure(q)
    original=intersections(ob.data,p)
    moves=[]
    best=q.copy()
    # Trial without solver depth detects a decent seed profile, even on a new character.
    y0=q.copy();y0[:,1]=p[:,1]
    def consider(trial,tag):
        nonlocal best,current
        stats=triangle_safety(ob.data,p,trial)
        if stats['min_area_ratio']<.35 or stats['max_area_ratio']>2.8 or stats['min_normal_dot']<.18:return
        if np.linalg.norm(trial-p,axis=1).max()>17*sheet.height_m/1.75:return
        ev=measure(trial)
        if ev['mean_px']>=current['mean_px'] or intersections(ob.data,trial)-original:return
        moves.append([tag,current['mean_px'],ev['mean_px']])
        current=ev;best=trial.copy()
    consider(y0,'keep_seed_depth')
    x,y,z=best.T
    scale=sheet.height_m/1.75
    for j in range(2):
        z0=np.array([sheet.unproject('side',uv)[2] for uv in fit_rows])
        residual=np.array([a['delta_mm'] for a in current['rows']])
        # A compact smooth field around the midline, fading before the sockets and neck.
        dx=(z[:,None]-z0)/(5.2*scale)
        weights=np.exp(-.5*dx**2)
        shift=weights@np.clip(residual,-6*scale,6*scale)/(.3+weights.sum(1))
        shift*=np.exp(-(x/(19*scale))**2)*ease((-y-47*scale)/(28*scale))
        trial=best.copy();trial[:,1]+=.85*shift
        consider(trial,'profile_step_'+str(j+1))
    report['depth_refinement']=dict(steps=moves,training_rows=len(fit_rows),safety=triangle_safety(ob.data,p,best),
                                    new_intersections=len(intersections(ob.data,best)-original))
    return best

def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))

def fit_geometry(o,p,cfg,sheet):
    me=o.data
    items=marks(cfg,sheet)
    auto=cfg.get('auto_depth',False) is True
    q,report=solve(me,p,items,sheet,auto)
    print('FIT',report['mean_before_px'],report['mean_after_px'],report['attempts'][-1],flush=True)
    smooth=o.modifiers.new('Form | preview','SUBSURF');smooth.levels=1;smooth.render_levels=1
    obs=cfg.get('profile_check',[])
    for uv in obs:
        require(min(abs(sheet.unproject('side',uv)[2]-sheet.unproject('side',cfg[k])[2]) for k in ('nose','lip','chin'))*sheet.ppm*.001>1.,'Separate profile checks from fitted points')
    if auto and len(obs)>=10:
        obs,train=obs[1::2],obs[::2]
        require(len(set(tuple(x) for x in obs+train))==len(obs)+len(train),'Duplicate profile rows')
    else:train=[]
    report['profile_before']=profile_check(o,sheet,obs)
    if train:
        q=refine_depth(o,p,q,sheet,train,report)
    if cfg.get('refine_lids',False):
        rows=cfg.get('lid_rows')
        if rows is None and cfg.get('lower_edge'):
            # Anchor the two side quadrants to observed lower ink before drawing the separate strokes.
            rows=np.interp([.29,.71],*np.array(cfg['lower_edge']).T).tolist()
        q=refine_lids(me,p,q,items,sheet,report,rows)
    if cfg.get('outer_arc') and cfg.get('lower_edge') and cfg.get('refine_lids'):
        # Resolve the medial lower arc on the skin itself, not just the ink curve.
        inner,outer=q[[7769,7754]]
        pos=q[7762];u=(pos[0]-inner[0])/(outer[0]-inner[0])
        low=np.interp(u,*np.array(cfg['lower_edge']).T)
        goal=sheet.unproject('front',[float(sheet.origin['front'][0]),float(low)])[2]
        delta=np.clip(goal-pos[2]+.32,-2.25,1.2)
        dist=q-pos;dist[:,0]=abs(q[:,0])-pos[0]
        local=np.exp(-.5*np.sum((dist/[5.1,7.,5.6])**2,axis=1))
        local*=ease((abs(q[:,0])-inner[0])/6.)
        start=intersections(me,q)
        for amount in [1.,.68,.36]:
            qt=q.copy();qt[:,2]+=local*amount*delta
            safe=triangle_safety(me,p,qt)
            if safe['min_area_ratio']<.35 or safe['max_area_ratio']>2.8 or safe['min_normal_dot']<.18:continue
            if np.linalg.norm(qt-p,axis=1).max()>17*sheet.height_m/1.75 or intersections(me,qt)-start:continue
            q=qt
            report['medial_lid_mm']=round(float(amount*delta),4);break
    if cfg.get('jaw_arc'):
        q=refine_jaw(me,p,q,cfg['jaw_arc'],sheet,report,cfg.get('surface_refine'))
        # Narrow a neutral lip opening continuously. Preserve both edge loops.
        scale=sheet.height_m/1.75
        u=np.abs(q[:,0])/scale
        dy=(q[:,1]-q[474,1])/scale
        dz=(q[:,2]-q[474,2])/scale
        arc=sheet.unproject('front',cfg['mouth'])
        smile=min(2.35,max(-1.5,(arc[2]-q[474,2])/scale))
        movement=smile*ease(u/15.)-.88*np.tanh(dz/1.6)
        movement*=.20+.80*ease(u/5.)
        movement*=ease((27-u)/10)*ease((12-dy)/6)*ease((11-abs(dz))/7)
        for factor in (1.,.8,.5,.25):
            cand=q.copy();cand[:,2]+=movement*scale*factor
            safety=triangle_safety(me,p,cand)
            if safety['min_area_ratio']<.35 or safety['max_area_ratio']>2.8 or safety['min_normal_dot']<.18:continue
            if np.linalg.norm(cand-p,axis=1).max()>17*scale or intersections(me,cand)-intersections(me,q):continue
            q=cand
            report['seam']=dict(weight=factor,safety=safety)
            break
    if cfg.get('surface_refine'):
        from face_planes_fit import smooth_planes
        q=smooth_planes(me,p,q,sheet,report,intersections,MANDIBLE)
    if train or cfg.get('refine_lids',False) or cfg.get('jaw_arc') or cfg.get('surface_refine'):
        report['after']=errors(q,items,sheet)
        report['mean_after_px']=average(report['after'])
        report['remaining_intersections']=len(intersections(me,q))
    return q,report,obs

def main():
    start=time.monotonic()
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('sheet','marks','face','out'):parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--render',action='store_true')
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(bpy.app.background and not args.out.exists(),'Use background mode and a new output folder')
    src=Path(bpy.data.filepath);srcsha=sha(src)
    body_report=read(src.with_name('study.json'))
    require(body_report['source_sha256']==srcsha and body_report['marks_sha256']==sha(args.marks),
            'Body or marks changed since body_from_sheet. Rebuild before fitting.')
    cfg=read(args.face);sheet=Sheet(read(args.marks),args.sheet)
    o=bpy.data.objects['Skin'];me=o.data
    require(o.get('sheet_sha256')==sheet.digest==cfg['sheet_sha256'].lower(),'Mismatched body, source drawing or face annotations')
    require(o.get('study_only') and fingerprint(me)==LAYOUT and not me.shape_keys and not o.modifiers and
            not o.parent and not o.constraints and not o.animation_data and not me.animation_data and me.users==1 and
            not me.materials and np.allclose(o.matrix_world,np.eye(4)),'Need the unmodified body_from_sheet Skin')
    p=np.array([v.co[:] for v in me.vertices])*1000
    require(abs(p[:,2].max()-sheet.height_m*1000)<.1 and abs(p[:,2].min())<.1,'Wrong body scale')
    q,report,obs=fit_geometry(o,p,cfg,sheet)
    coords=(q*.001).astype('f')
    me.vertices.foreach_set('co',coords.ravel());me.update()
    status=inspect(me,o.matrix_world)
    require(not status['faults'] and not status['boundary_loop_sizes'],'Skin connectivity changed')
    group=bpy.data.collections.new('Face | static guides')
    bpy.context.scene.collection.children.link(group)
    cameras=preview(o,q,group,cfg,sheet)
    args.out.mkdir(parents=True)
    save=(args.out/'face.blend').resolve()
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(save),copy=True,compress=True,relative_remap=False)
    bpy.ops.wm.open_mainfile(filepath=str(save),load_ui=False,use_scripts=False)
    me=bpy.data.objects['Skin'].data
    require(fingerprint(me)==LAYOUT and np.allclose([v.co[:] for v in me.vertices],coords,rtol=0,atol=1e-7),'Saved mesh mismatch')
    report['profile_after']=profile_check(bpy.data.objects['Skin'],sheet,obs)
    if cfg.get('jaw_arc'):
        # Confirm the projected arc on the subdivided object after file reload.
        skin=bpy.data.objects['Skin']
        deps=bpy.context.evaluated_depsgraph_get()
        calc=skin.evaluated_get(deps)
        vertices=np.array([v.co[:] for v in calc.data.vertices])*1000
        probe=jaw_stencil(skin.data)(np.array([v.co[:] for v in skin.data.vertices])*1000)
        delta=np.linalg.norm(vertices[None]-probe[:,None],axis=2)
        ix=delta.argmin(1)
        require(len(set(ix))==len(ix) and delta.min(1).max()<sheet.height_m*.5,'Check subdivided jaw identity')
        arc=sheet.project('front',vertices[ix])
        arc[:,0]-=sheet.origin['front'][0]
        require(np.all(np.diff(arc[:,0])>0),'Unordered final jaw')
        report['jaw_arc']['reopened_arc']=arc.round(4).tolist()
        report['jaw_arc']['surface_ids']=ix.tolist()
    print('PROFILE',report['profile_before'].get('mean_px'),report['profile_after'].get('mean_px'))
    report.update(input_sha256=srcsha,sheet_sha256=sheet.digest,marks_sha256=sha(args.marks),face_sha256=sha(args.face),
                  study_sha256=sha(save),notes=cfg['note'],seconds_until_reopen=round(time.monotonic()-start,3),
                  vertices=len(me.vertices),quads=len(me.polygons),scope='symmetric static study, fitted axes only')
    camera=bpy.data.objects[cameras[0]]
    report['front_frame']={'sheet_center':sheet.project('front',np.array(camera.location)*1000).tolist(),
                           'span_px':float(camera.data.ortho_scale*sheet.ppm)}
    if args.render:
        render(args.out,cameras)
        report['front_frame']['front_sha256']=sha(args.out/'front.png')
    require(sha(src)==srcsha and sha(args.sheet)==sheet.digest,'Source changed')
    report['seconds_in_script']=round(time.monotonic()-start,3)
    (args.out/'fit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')

def preview(o,q,group,cfg,sheet):
    sc=bpy.context.scene
    def link(name,data):
        ob=bpy.data.objects.new(name,data)
        group.objects.link(ob)
        return ob
    def color(code):
        v=np.array(list(bytes.fromhex(code)))/255.
        return np.where(v<.04045,v/12.92,((v+.055)/1.055)**2.4)
    def mat(name,code,mix=.35,attr=None):
        m=bpy.data.materials.new(name)
        m.diffuse_color=(*color(code),1);m.use_nodes=True
        nodes=m.node_tree.nodes;links=m.node_tree.links
        bs=nodes.get('Principled BSDF');bs.inputs['Roughness'].default_value=.79
        bs.inputs['Specular IOR Level'].default_value=.12
        for socket in ['Base Color','Emission Color']:bs.inputs[socket].default_value=m.diffuse_color
        bs.inputs['Emission Strength'].default_value=mix
        if attr:
            a=nodes.new('ShaderNodeVertexColor');a.layer_name=attr;a.location=(-510,220)
            for socket in ['Base Color','Emission Color']:links.new(a.outputs[0],bs.inputs[socket])
        return m
    skin=mat('Study | skin','f5d4c8',.32,'SkinTone')
    if cfg.get('surface_refine') and cfg.get('lash_edge'):
        # A restrained self-lit component keeps anime ink readable in three-quarter view.
        # Lower reflected energy by the same amount; no view-driven texture.
        nodes=skin.node_tree.nodes;links=skin.node_tree.links
        bs=next(n for n in nodes if n.type=='BSDF_PRINCIPLED')
        factor=nodes.new('ShaderNodeVectorMath');factor.operation='SCALE';factor.location=(-248,320)
        factor.inputs['Scale'].default_value=.64
        links.new(bs.inputs['Base Color'].links[0].from_socket,factor.inputs[0])
        links.new(factor.outputs[0],bs.inputs['Base Color'])
        bs.inputs['Emission Strength'].default_value=.57
    x,y,z=q.T;u=abs(x);front=ease((-y-30)/35)
    def g(v,width):return np.exp(-(v/width)**2)
    cheek=g(u-q[7748,0]*1.22,19)*g(z-q[7761,2]+10,10)*front
    mouth=g(u,19)*g(z-q[474,2],3.7)*front
    nose=g(u,6)*g(z-q[5054,2]+3,5)*front
    jaw=ease((q[747,2]+23-z)/27)*ease((z-q[747,2]+80)/50)*ease((y+83)/40)
    tone=np.tile(color(cfg.get('cheek_rgb','f5d4c8')),(len(x),1))
    if cfg.get('cheek_rgb') and cfg.get('surface_refine') and cfg.get('lash_edge'):
        # Scale the reflected component for pale flat illustration lighting.
        tone*=np.array([1.,.987,.985])
        cheek*=.45;mouth*=.53;nose*=.9
        factor.inputs['Scale'].default_value=.43
        bs.inputs['Emission Strength'].default_value=.725
        # Subtle ink on a grazing normal. The effect follows the surface in arbitrary views.
        weight=nodes.new('ShaderNodeLayerWeight');weight.location=(-885,-170)
        fringe=nodes.new('ShaderNodeMapRange');fringe.location=(-690,-160)
        fringe.interpolation_type='SMOOTHERSTEP'
        fringe.inputs['From Min'].default_value=.807;fringe.inputs['From Max'].default_value=.95
        links.new(weight.outputs['Facing'],fringe.inputs[0])
        edge_ink=nodes.new('ShaderNodeMixRGB');edge_ink.location=(-430,70)
        edge_ink.inputs[2].default_value=(*color('493237'),1)
        ramp=nodes.new('ShaderNodeMath');ramp.operation='MULTIPLY';ramp.location=(-535,-380)
        links.new(fringe.outputs[0],ramp.inputs[0])
        links.new(factor.inputs[0].links[0].from_node.outputs['Alpha'],ramp.inputs[1])
        links.new(ramp.outputs[0],edge_ink.inputs[0])
        links.new(factor.inputs[0].links[0].from_socket,edge_ink.inputs[1])
        links.new(edge_ink.outputs[0],factor.inputs[0]);links.new(edge_ink.outputs[0],bs.inputs['Emission Color'])
    for tint,weight in [('f09d9b',cheek*.30),('da857e',mouth*.33),('d57164',nose*.28),('bd877b',jaw*.59)]:
        tone+=(color(tint)-tone)*weight[:,None]
    if cfg.get('jaw_arc'):
        chain=jaw_stencil(o.data)(q)
        refy=np.interp(u,chain[:,0],chain[:,1])
        refz=np.interp(u,chain[:,0],chain[:,2])
        scale=sheet.height_m/1.75
        fade=ease((chain[-1,0]+6*scale-u)/(18*scale))*ease((z-q[747,2]+85*scale)/(48*scale))
        # Contact shadow under a 3D edge chain, fixed to the skin as it rotates.
        dist=(.84*(refz-z)+.57*(y-refy))/scale
        shade=fade*ease((dist+2)/9)*ease((refz+10*scale-z)/(8*scale))*ease((25*scale-y)/(39*scale))
        tone+=(color('a76268')-tone)*(.59*shade[:,None])
        # Keep the rear lip folds dark when the jaw is viewed from below.
        cavity=ease((44-u/scale)/7)*ease((46-abs(z-q[474,2])/scale)/7)
        cavity*=ease(((y-q[474,1])/scale-25)/15)*ease((22*scale-y)/(12*scale))
        # Restrict the pigment to the connected inner wall, excluding nearby chin folds.
        interior=np.zeros(len(x),bool);interior[710]=True
        a,b=np.array([e.vertices[:] for e in o.data.edges]).T
        for _ in range(18):
            pair=interior[a]|interior[b]
            interior[a[pair]]=True;interior[b[pair]]=True
            interior&=cavity>0
        cavity*=interior
        tone+=(color('6e383d')-tone)*cavity[:,None]
        # Shade the narrow inner lip strip visible in a low-angle view.
        seam=(z-q[474,2])/scale-1.9*ease(u/(15*scale))
        inset=(y-q[474,1])/scale-4.6*(u/(14*scale))**2
        strip=ease((19-u/scale)/5)*ease((3.3-abs(seam+.3))/2.15)
        strip*=ease((inset+1.65)/2.4)*ease((17-inset)/6)
        tone+=(color('905058')-tone)*(.52*strip*ease((17-u/scale)/9))[:,None]
    attr=o.data.color_attributes.new(name='SkinTone',type='FLOAT_COLOR',domain='POINT')
    contour=np.ones(len(x))
    if cfg.get('cheek_rgb'):
        # Suppress the ridge at the outer brow and the inside of the nostrils.
        contour*=.035+.965*ease((q[7748,2]+3-z)/24)
        contour*=1-.96*ease((17-u)/11)*ease((z-q[474,2])/9)
    attr.data.foreach_set('color',np.column_stack([tone,contour]).astype('f').ravel())
    o.data.materials.append(skin);o.data.polygons.foreach_set('use_smooth',np.ones(len(o.data.polygons),dtype=bool))
    ink=mat('Study | lashes',cfg.get('lash_rgb','31202c'),.28);brow=mat('Study | brow',cfg.get('brow_rgb','4d3338'))
    lip=mat('Study | mouth','914e4a');eye=mat('Study | iris','eae6e8',.6,'Iris')
    bpy.context.view_layer.update()
    ev=o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    surf=ev.to_mesh()
    tree=BVHTree.FromPolygons([(v.co*1000)[:] for v in surf.vertices],[tuple(f.vertices) for f in surf.polygons])
    ev.to_mesh_clear()
    def hit(x,z,depth=.36):
        v=tree.ray_cast((x,-400,z),(0,1,0))[0]
        require(v is not None,'Facial guide falls beyond skin')
        return [x,v.y-depth,z]
    def stroke(name,pts,radii,m):
        c=bpy.data.curves.new(name,'CURVE');c.dimensions='3D';c.resolution_u=5
        c.bevel_depth=.001;c.bevel_resolution=3;c.use_fill_caps=True
        s=c.splines.new('BEZIER');s.bezier_points.add(len(pts)-1)
        for v,point,r in zip(s.bezier_points,pts,radii):
            v.co=np.asarray(point)*.001;v.radius=float(r);v.handle_left_type=v.handle_right_type='AUTO'
        link(name,c);c.materials.append(m)
    rim=[7769,7768,7772,7767,7766,7765,7748,7747,7749,7750,7751,7752,7753,7754,
         7755,7756,7757,7758,7759,7760,7761,7762,7763,7764,7771,7770]
    rad=cfg['iris_mm']/2
    base=color(cfg['iris_rgb'])
    for sign,label in [(1,'L'),(-1,'R')]:
        ring=q[np.array(rim)-(0 if sign==1 else 6692)]
        # Eye cap embedded under the actual lid rim. Its pupil is fixed for modelling.
        cx=(ring[6,0]+ring[20,0])*.5-sign*1.52
        cz=(ring[6,2]+ring[20,2])*.5+.62
        def basis(x,z):return np.column_stack((np.ones(len(x)),x-cx,z-cz,(x-cx)**2,(z-cz)**2,(x-cx)*(z-cz)))
        coef=np.linalg.lstsq(basis(ring[:,0],ring[:,2]),ring[:,1],rcond=None)[0]
        coef[3:5]=np.clip(coef[3:5],[.008,.006],[.028,.026])
        # Bound the surface at every rim sample to keep the limbus behind the lid.
        center=np.array([cx,coef[0],cz])
        s=np.arange(len(ring)*4)*.25
        edge=np.column_stack([np.interp(s,np.arange(len(ring)+1),np.r_[a,a[0]]) for a in ring.T])
        u=np.linspace(0,1.135,65)[1:,None,None]
        pts=(center+u*(edge-center)).reshape(-1,3)
        pts=np.vstack((center,pts))
        x,y,z=pts.T
        raw=basis(x,z)@coef
        rho=np.r_[0,np.repeat(u[:,0,0],len(edge))]
        y[:]=raw+1.03+(y-raw)*ease((rho-.52)/.46)+5.2*ease((rho-.92)/.21)
        n=len(edge);faces=[]
        for j in range(64):
            for i in range(n):
                a=1+j*n+i;d=1+j*n+(i+1)%n
                f=(0,a,d) if j==0 else (a-n,a,d,d-n)
                faces.append(f[::-1] if sign==1 else f)
        mesh=bpy.data.meshes.new('Eye.'+label);mesh.from_pydata((pts/1000).tolist(),[],faces)
        mesh.update();mesh.materials.append(eye)
        mesh.polygons.foreach_set('use_smooth',np.ones(len(faces),dtype=bool))
        dx=(x-cx)/rad;dz=(z-cz)/rad;r=np.hypot(dx,dz*.9)
        rgb=np.tile(color('fff7f2'),(len(x),1))*(1-.29*ease((dz+.15)/.95)[:,None])
        def tint(target,w):
            rgb[:]+=(target-rgb)*np.asarray(w)[:,None]
        tint(color('221c2b'),ease((1.06-r)/.13))
        tint(base*(.5+1.35*ease((.4-dz)/1.25))[:,None],ease((.91-r)/.13))
        tint(color('161523'),ease((.51-np.hypot(dx,dz*.77))/.12))
        tint(color('fffcfa')*1.5,ease((.205-np.hypot(dx+.37,dz-.28))/.095))
        tint(color('e2faff'),ease((.105-np.hypot(dx-.48,dz+.38))/.07))
        if cfg.get('amber_star'):
            # A radial pigment field on the curved eye cap. No reference texture.
            r=np.hypot(dx,dz*.88)
            rgb[:]=color('fff7f1')*(1-.38*ease((dz+.2)/.83))[:,None]
            tint(color('693639'),ease((1.04-r)/.095))
            glaze=ease((.34-dz)/1.03)
            tint(color('6d3540')+(color('ffbd53')-color('6d3540'))*glaze[:,None],ease((.9-r)/.095))
            tint(color('ffe889'),ease((.86-r)/.12)*ease((-.22-dz)/.35))
            star=(np.sqrt(abs(dx)/.69)+np.sqrt(abs(dz+.055)/.71))
            tint(color('b94e20'),ease((1.35-star)/.25))
            tint(color('ffc446'),ease((1.16-star)/.24))
            tint(color('fff6da')*1.2,ease((1.01-star)/.3))
            tint(color('fff8ff'),.85*ease((.25-np.hypot(dx+.44,dz-.38))/.07))
            tint(color('fff8ed'),.9*ease((.11-np.hypot(dx-.56,dz-.28))/.055))
            tint(color('ffeae8'),.86*ease((.08-np.hypot(dx+.58,dz+.28))/.05))

        if cfg.get('iris_bands') and not cfg.get('amber_star'):
            guide=sheet.unproject('front',cfg['iris_anchor'])
            # Shade the physical cap in object space, using five sampled pigments and one pupil hue.
            dx=(x-sign*guide[0])/rad;dz=(z-guide[2])/rad
            r=np.hypot(dx,.91*dz)
            rgb[:]=color('fffaf8')*(1-.22*ease((dz+.12)/.9))[:,None]
            tint(color('312239'),ease((1.035-r)/.074))
            bands=np.array([color(t) for t in cfg['iris_bands']])
            pigment=np.stack([np.interp(-dz,[-.54,-.2,.16,.52,.72],v) for v in bands.T],axis=1)
            tint(pigment,ease((.868-r)/.101))
            pupil=color(cfg['pupil'])
            tint(color('372237'),ease((.41-np.hypot(dx,dz*.77))/.08))
            tint(pupil,ease((.29-np.hypot(dx,dz*.70))/.08))
            tint(color('fffffe')*1.14,ease((.177-np.hypot(dx+.59,dz-.14))/.066))
            tint(color('fff8f3'),ease((.105-np.hypot(dx-.51,dz+.44))/.06))
        if cfg.get('cap_profile') and cfg.get('iris_bands') and not cfg.get('amber_star'):
            profile=cfg['cap_profile']
            def stops(name):
                bands=np.asarray([color(v) for v in profile[name]])
                return np.stack([np.interp(-dz,profile['stops'],v) for v in bands.T],axis=1)
            # The top of a lit anime iris is cooler and darker. The lower rim borrows
            # its own pigment from the sheet rather than a uniform black outline.
            rgb[:]=color('faf9fc')*(1-.15*ease((dz+.05)/.9))[:,None]
            r=np.hypot(dx,dz*.963)
            rim_tint=stops('rim')*(.23+.65*ease((.05-dz)/.52))[:,None]
            tint(rim_tint,ease((1.032-r)/.086))
            tint(stops('pigments')*.945,ease((.891+.063*ease((-.09-dz)/.48)-r)/.110))
            cup=np.hypot(dx,(dz-.077)*.635)
            tint(stops('pupil_ring')*.79,ease((.405-cup)/.104))
            tint(color(profile['core'][3])*.96,ease((.251-cup)/.072))
            tint(color('fffefa'),.74*ease((.31-np.hypot(dx,(dz+.55)*1.5))/.29))
            tint(color('faffff')*1.18,ease((.184-np.hypot(dx+.648,dz+.020))/.08))
            tint(color('fffbf9'),ease((.083-np.hypot(dx-.51,dz+.38))/.047))
        attr=mesh.color_attributes.new(name='Iris',type='FLOAT_COLOR',domain='POINT')
        attr.data.foreach_set('color',np.column_stack([rgb,np.ones(len(x))]).astype('f').ravel())
        mesh.color_attributes.active_color=attr
        link('Eye.'+label,mesh)
        top=ring[:12].copy();top[:,1]-=1.76
        top[-2:,2]-=[.12,.24]
        top=np.vstack((top,top[-1]+[sign*2.5,-.36,.94]))
        radii=np.array([.06,.28,.52,.65,.87,1.02,1.12,1.24,1.26,1.29,1.03,.64,.025])
        if cfg.get('amber_star') or cfg.get('lash_edge'):
            radii*=min(1.56,max(1.04,abs(ring[13,0]-ring[0,0])*.047))
            # Medial lashes taper at the tear duct even on very wide eyes.
            radii[:5]*=np.linspace(.65,1,5)
            top[:,2]+=radii*.52
            top[-1]=top[-2]+[sign*5.4,-.1,2.65]
            for j in range(5,len(top)):
                top[j,1]=min(top[j,1],hit(top[j,0],top[j,2],.62)[1])
            for j in (() if cfg.get('lash_edge') else (7,10)):
                start=top[j].copy()
                path=[start]
                for dx,dz in [(1.55,1.75),(2.74,4.35)]:
                    tip=hit(start[0]+sign*dx,start[2]+dz,.66)
                    tip[1]=min(tip[1],start[1]-.25)
                    path.append(tip)
                stroke(f'Lash.{label}.{j}',path,[1.08,.67,.045],ink)
            radii[10:12]=[1.45,1.02]
            if cfg.get('lash_edge'):
                arc=np.asarray(cfg['lash_edge'])
                f=(top[:,0]-ring[0,0])/(ring[13,0]-ring[0,0])
                for j in range(3,12):
                    ztarget=sheet.unproject('front',[float(sheet.origin['front'][0]),float(np.interp(f[j],*arc.T))])[2]
                    delta=np.clip(ztarget-top[j,2]-radii[j],(-1.15 if j<=4 else -.5),2.25)
                    top[j,2]+=.52*delta
                    radii[j]=max(.20,radii[j]+.48*delta)
                    top[j,1]=min(top[j,1],hit(top[j,0],top[j,2],.5)[1])
                # Preserve an open tear duct. Fade ink and lift it less near the inner canthus.
                medial=np.clip((.24-f[:5])/.16,0,1)
                top[:5,2]-=medial*.32*radii[:5]
                radii[:5]*=1-.30*medial
                top[-1]=top[-2]+[sign*3.3,-.22,1.48]
                # A tapered sweep from the upper lid, following actual surface depth.
                for j in (() if cfg.get('cap_profile') else (6,8)):
                    start=top[j].copy()
                    path=[start]
                    arc_z=sheet.unproject('front',[float(sheet.origin['front'][0]),float(np.interp(f[j],*arc.T))])[2]
                    reach=np.clip(arc_z-start[2]+.66,2.4,5.4)
                    for dx,dz in [(.75,.46*reach),(1.6,reach)]:
                        tip=hit(start[0]+sign*dx,start[2]+dz,.66)
                        tip[1]=min(tip[1],start[1]-.18)
                        path.append(tip)
                    stroke(f'Wing.{label}.{j}',path,[1.06,.8,.03],ink)
        if cfg.get('cap_profile') and cfg.get('lash_edge'):
            # Follow the convex upper arch and taper the outer corner along the canthus.
            span=abs(ring[13,0]-ring[0,0])
            k=np.clip((top[:-1,0]-ring[0,0])/(ring[13,0]-ring[0,0]),0,1)
            top[:-1,2]+=.022*span*np.sin(k*np.pi)
            top[-1]=top[-2]+[sign*span*.238,-.38,-.144*span]
            radii[-2]=max(.88,radii[-2]*1.10)
            top[-2,0]+=sign*.061*span
            top[1:4,2]+=[.18,.21,.22]
            top[0,0]-=sign*span*.049
            top[1,0]-=sign*span*.033
            top[0,2]+=.35
            j=9
            root=top[j].copy()
            tip=hit(root[0]+sign*.151*span,root[2]+.133*span,.46)
            tip[1]=min(tip[1],root[1]-.32)
            stroke('Sweep.'+label,[root,(root+tip)*.5+[0,-.1,-.33],tip],[1.61,1.14,.02],ink)
        stroke('Upper.'+label,top,radii,ink)
        if cfg.get('lash_edge'):
            # Bridge the curved iris-side rim to the lid. The band tracks actual
            # depth rather than a second line floating in front of the eye.
            start=ring[:12].copy()
            start[:,1]-=.42
            start[:,2]+=.12
            verts=np.stack((start,top[:-1]),axis=1).reshape(-1,3)
            faces=[(2*i,2*i+2,2*i+3,2*i+1) for i in range(11)]
            if sign<0:faces=[f[::-1] for f in faces]
            band=bpy.data.meshes.new('Lid rim.'+label)
            band.from_pydata((verts*.001).tolist(),[],faces);band.update()
            band.materials.append(ink)
            link('Lid rim.'+label,band)
        bottom=ring[13:23].copy();bottom[:,1]-=1.12
        if cfg.get('amber_star') or cfg.get('lash_edge'):
            stroke('Corner.'+label,[top[-2],ring[12]-[0,2.1,0],bottom[0],bottom[1]],[1.05,1.1,.72,.25],ink)
        br=[.12,.27,.37,.47,.5,.43,.36,.26,.15,.01]
        if cfg.get('iris_bands') and not cfg.get('amber_star'):
            # Follow the lower aperture farther towards the medial corner on large irides.
            bottom=ring[13:25].copy();bottom[:,1]-=1.12
            br=[.12,.27,.37,.47,.52,.56,.58,.60,.59,.53,.36,.02]
        if cfg.get('lower_edge'):
            # Use matched source gradients; keep the stroke on the real lid near the canthus.
            frac=(bottom[:,0]-ring[0,0])/(ring[13,0]-ring[0,0])
            lower=np.asarray(cfg['lower_edge'])
            for j in range(4,len(bottom)):
                if frac[j]>.83:continue
                weight=min(1,max(0,(frac[j]-.11)/.13))
                target=sheet.unproject('front',[float(sheet.origin['front'][0]),float(np.interp(frac[j],*lower.T))])[2]
                br[j]=max(br[j],.43*weight*sheet.height_m/1.75)
                depth_limit=.92 if len(bottom)>10 else .52
                bottom[j,2]+=weight*np.clip(target+br[j]-bottom[j,2],-depth_limit,.81)
        if cfg.get('cap_profile') and cfg.get('lash_edge') and len(br)==12:
            br=np.array(br)*np.array([1.5,1.6,1.25,1.12,.52,.93,.97,.95,.93,.56,.24,.15])
            # Taper a wedge at the temporal canthus without moving the iris or socket.
            if cfg.get('outer_arc'):
                observed=sheet.unproject('front',cfg['outer_arc'])
                bottom[2,0]+=.6*np.clip(sign*observed[0]-bottom[2,0],-1,1)
                bottom[2,2]+=.6*np.clip(observed[2]-bottom[2,2],-1,1)
            lower_turn=bottom[4].copy()
            a=bottom[0].copy();a[1]-=.64
            path=[top[-2],a+[sign*.34,-.18,.62],bottom[2],bottom[3],lower_turn]
            stroke('Temple.'+label,path,[1.27,1.93,1.35,.65,.06],mat('Study | outer lid '+label,'543538'))
            lower_ink=mat('Study | lower lid '+label,'984f44',.39)
            stroke('Lower.'+label,bottom,br,lower_ink)
            # The crease and outer lash each remain an editable 3D curve.
            path=[]
            for j in range(3,9):
                tx,ty,tz=top[j]
                path.append(hit(tx,tz+radii[j]+.043*span,.37))
            stroke('Fold.'+label,path,[.02,.35,.53,.45,.29,.03],mat('Study | crease '+label,'be8774'))
            root=bottom[4]
            stroke('Outer.'+label,[root,root+[sign*1.52,-.36,-1.03],root+[sign*3.65,-.62,-1.89]],[.74,.56,.02],lower_ink)
        else:stroke('Lower.'+label,bottom,br,brow)
        b0,b1,b2=[sheet.unproject('front',r) for r in cfg['brow']]
        require(0<b0[0]<b1[0]<b2[0] and min(v[2] for v in (b0,b1,b2))>ring[6,2],'Check eyebrow placement')
        path=[];radii=[]
        for t in np.linspace(0,1,13):
            a,b,w=(b0,b1,2*t) if t<.5 else (b1,b2,2*t-1)
            z=b0[2]*(1-t)**2+(4*b1[2]-b0[2]-b2[2])*t*(1-t)+b2[2]*t*t
            path.append(hit(sign*(a[0]*(1-w)+b[0]*w),z,.62))
            radii.append(np.interp(t,[0,.14,.42,.68,1],[.28,1.44,1.6,1.04,.02]))
        if cfg.get('paired_eyes'):radii=np.asarray(radii)*.73+.099
        stroke('Brow.'+label,path,radii,brow)
    end=sheet.unproject('front',cfg['mouth'])
    mid=q[474,2];ts=np.linspace(-1,1,41)
    path=[hit(t*end[0],mid+(end[2]-mid)*t*t,.57) for t in ts]
    # Bridge the lip seam with a shallow smooth envelope, not a ray into the mouth cavity.
    for i,t in enumerate(ts):
        x,y,z=path[i]
        path[i][1]=min(hit(x,z+dz,.49)[1] for dz in (-1.,-.5,0,.5,1.))
    path=np.array(path)
    path[:,1]=np.convolve(np.pad(path[:,1],2,mode='edge'),[.1,.2,.4,.2,.1],'valid')
    if cfg.get('paired_eyes'):
        path[:,2]+=.09*ts**2
        stroke('Mouth',path,[.055+.31*(1-abs(t)**16)+.10*abs(t) for t in ts],mat('Study | soft mouth','a96859'))
    else:stroke('Mouth',path,[.06+.44*(1-abs(t)**16)+.18*abs(t) for t in ts],lip)
    ridge=q[5054,2]
    line=[hit(.54+.32*t*t,ridge+t*1.75,.22) for t in np.linspace(-1,1,11)]
    if not cfg.get('paired_eyes'):stroke('Nose | turn',line,[.04+.31*(1-t*t) for t in np.linspace(-1,1,11)],mat('Study | nose','bc8073'))
    for ob in bpy.data.objects:
        if ob.type=='EMPTY' and ob.empty_display_type=='IMAGE':ob.hide_set(True);ob.hide_render=True
    focal=Vector((0,-.008,(sheet.height_m+q[747,2]*.001)*.5))
    width=(sheet.height_m-q[747,2]*.001)*1.26
    cams=[]
    views=[('front',(0,-1,0)),('oblique',(.62,-.785,0)),('profile',(1 if sheet.profile=='left' else -1,0,0))]
    if cfg.get('jaw_arc') or cfg.get('surface_refine'):views.append(('underside',(.32,-.87,-.38)))
    for name,xyz in views:
        ob=link(name,bpy.data.cameras.new(name));ob.data.type='ORTHO';ob.data.ortho_scale=width
        ob.location=focal+Vector(xyz)*2;ob.rotation_euler=(focal-ob.location).to_track_quat('-Z','Y').to_euler()
        ob.hide_set(True);cams.append(ob.name)
    sc.camera=bpy.data.objects[cams[0]]
    for idx,(xyz,power,size) in enumerate([((-.48,-.53,.67),14,.56),((.62,-.56,.26),6,.68),((.19,.64,.55),16,.45)]):
        light=link('Studio',bpy.data.lights.new('Studio','AREA'))
        light.location=focal+Vector(xyz);light.rotation_euler=(-Vector(xyz)).to_track_quat('-Z','Y').to_euler()
        light.data.energy=power*.238;light.data.shape='DISK';light.data.size=size;light.hide_set(True)
    sc.world=bpy.data.worlds.new('Neutral');sc.world.use_nodes=True;sc.world.node_tree.nodes['Background'].inputs[0].default_value=(.32,.31,.34,1)
    sc.render.engine='CYCLES';sc.cycles.samples=12;sc.cycles.use_denoising=True
    sc.render.resolution_percentage=100;sc.render.resolution_x=sc.render.resolution_y=720
    sc.view_settings.view_transform='Standard';sc.render.image_settings.file_format='PNG'
    sc['stage']='静态起形。眉眼与唇线是另件，调整皮肤后重新贴合。未绑定。'
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type!='VIEW_3D':continue
            v=area.spaces.active;rv=v.region_3d
            v.overlay.show_overlays=False;v.shading.type='MATERIAL';rv.view_perspective='ORTHO'
            rv.view_rotation=sc.camera.rotation_euler.to_quaternion();rv.view_location=focal;rv.view_distance=width*1.19
            v.clip_start=.001;v.lock_camera=False
    bpy.context.view_layer.update()
    return cams

def render(out,cameras):
    sc=bpy.context.scene
    prefs=bpy.context.preferences.addons['cycles'].preferences
    try:
        prefs.compute_device_type='OPTIX';prefs.get_devices()
        if any(d.type=='OPTIX' for d in prefs.devices):
            for dev in prefs.devices:dev.use=dev.type=='OPTIX'
            sc.cycles.device='GPU';sc.cycles.denoiser='OPTIX'
    except (TypeError,RuntimeError):pass
    for name in cameras:
        sc.camera=bpy.data.objects[name];sc.render.filepath=str((out/(name+'.png')).resolve())
        bpy.ops.render.render(write_still=True)

if __name__=='__main__':main()
