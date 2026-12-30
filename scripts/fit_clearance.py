"""Conservative clothing-only corrective keys. Run on a background copy, one static pose or one Action."""
from pathlib import Path
import sys, importlib.util, argparse, json, math, os, tempfile, traceback
sys.dont_write_bytecode=True
import numpy as np
import bpy as b
spec=importlib.util.spec_from_file_location('garment_gate',Path(__file__).with_name('cloth_gate.py'))
g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
require=g.require

def matrices(o,dg):
    # Derivative from basis mesh coordinates to evaluated world, for linear skinning only.
    N=len(o.data.vertices);M=np.array(o.evaluated_get(dg).matrix_world)
    mods=[m for m in o.modifiers if m.show_viewport]
    require(all(m.show_render==m.show_viewport for m in o.modifiers),'Viewport/render modifier mismatch')
    require(not o.constraints and not o.data.shape_keys and o.data.users==1 and not o.library and not o.data.library,
            'Use a single-user, local garment with no existing shape keys or object constraints')
    if not mods:return np.broadcast_to(M[:3,:3],(N,3,3))
    require(len(mods)==1 and mods[0].type=='ARMATURE','Only a plain or single linear Armature garment is supported')
    m=mods[0]
    require(m.object and m.use_vertex_groups and not (m.use_bone_envelopes or m.use_deform_preserve_volume or m.vertex_group or m.use_multi_modifier),'Unsupported armature settings')
    rig=m.object.evaluated_get(dg);R=np.array(rig.matrix_world);T=np.linalg.inv(R)@M
    A={}
    for group in o.vertex_groups:
        p=rig.pose.bones.get(group.name)
        if p and p.bone.use_deform:
            require(p.bone.bbone_segments==1 and not p.bone.use_envelope_multiply,'Unsupported B-Bone/envelope weights')
            A[group.index]=(R@np.asarray(p.matrix@p.bone.matrix_local.inverted())@T)[:3,:3]
    out=np.zeros((N,3,3))
    for v in o.data.vertices:
        total=0
        for w in v.groups:
            if w.group in A:
                total+=w.weight;out[v.index]+=A[w.group]*w.weight
        require(total>1e-6,'Unweighted garment vertex')
        out[v.index]/=total
    require(np.max(np.linalg.cond(out))<60,'Ill-conditioned skinning')
    return out

def proposal(scene,inner,outer,gap,params,mm):
    dg=b.context.evaluated_depsgraph_get()
    body=g.Surface(inner,dg,True);cloth=g.Surface(outer,dg)
    J=matrices(outer,dg)
    require(len(cloth.X)==len(outer.data.vertices),'Vertex count changed')
    shift=np.zeros_like(cloth.X,dtype=float)
    target=gap+params['margin_mm']
    for i,pt,pos,face,sd in g.distances(body,cloth,True,target,mm,True):
        direction=(pos-pt if sd<0 else pt-pos)
        require(direction.length>1e-9,'Surface coincidence has ambiguous normal')
        normal=np.array(direction.normalized())
        ids=[i] if i<len(shift) else cloth.m.polygons[i-len(shift)].vertices
        for idx in ids:
            shift[idx]+=normal*max(0,(target-sd)/mm-float(shift[idx]@normal))
    # Spread only into the neighboring ring, never damp a constrained vertex.
    E=np.array([e.vertices[:] for e in outer.data.edges]);src,dst=np.vstack((E,E[:,::-1])).T
    total=np.zeros_like(shift)
    np.add.at(total,dst,shift[src])
    mask=(shift==0).all(1)
    shift[mask]=.48*total[mask]/np.maximum(1,np.bincount(dst,minlength=len(shift))[mask,None])
    # Relax abrupt changes in projection direction at facets, preserving outward clearance.
    minimal=shift.copy()
    size=np.linalg.norm(minimal,axis=1)
    normals=minimal/np.maximum(size[:,None],1e-12)
    den=np.maximum(1,np.bincount(dst,minlength=len(shift)))[:,None]
    for _ in range(24):
        prior=shift
        total.fill(0)
        np.add.at(total,dst,shift[src])
        shift=.32*shift+.68*total/den
        shift+=np.maximum(0,size-np.sum(shift*normals,axis=1))[:,None]*normals
        if np.max(np.abs(prior-shift))*mm<.001:break
    locked=params.get('pin_group')
    if locked:
        idx=outer.vertex_groups[locked].index
        for v in outer.data.vertices:
            if any(w.group==idx and w.weight>0 for w in v.groups):shift[v.index]=0
    peak=float(np.linalg.norm(shift,axis=1).max()*mm)
    require(peak<=params['max_mm'],'Exceeds displacement cap: %.3f mm'%peak)
    return np.linalg.solve(J,shift[:,:,None])[:,:,0],peak

def install(obj,times,values):
    basis=obj.shape_key_add(name='Basis',from_mix=False)
    track=[]
    for i,v in enumerate(values):
        if abs(v).max()<1e-10:continue
        key=obj.shape_key_add(name='Clearance_%03d'%i,from_mix=False)
        key.data.foreach_set('co',(g.coords(obj.data)+v).astype('f').ravel())
        if len(times)==1:key.value=1.;continue
        for j in [i-1,i,i+1]:
            t=times[j] if 0<=j<len(times) else (times[0]-1 if j<0 else times[-1]+1)
            key.value=float(j==i);key.keyframe_insert('value',frame=t)
        track.append(key.name)
    if track:
        a=obj.data.shape_keys.animation_data.action
        a.name='ClothCorrection · '+obj.name
        for fc in a.fcurves:
            for p in fc.keyframe_points:p.interpolation='LINEAR'
            fc.update()
        return a.name
    return None

def run(opt,report):
    scene=g.load(opt.blend);cfg=json.loads(opt.profile.read_text(encoding='utf-8-sig'))
    report['profile']=cfg
    g.validate(cfg)
    jobs=g.jobs(cfg)
    require(len(jobs)==1,'Repair a single clip only')
    job=jobs[0];times=g.activate(scene,cfg,job)
    require(len(times)<=600,'Split long clips into short corrections')
    require(len(times)>1 or ('action'not in job and not b.data.actions),'One-frame fixes require a static project')
    if len(times)>1:require('action' in job,'Specify an Action for a moving garment')
    g.seek(scene,times[0]);rules,_=g.setup(scene,cfg)
    spec=cfg['repair']
    require(set(spec)<={'inner','outer','max_mm','margin_mm','pin_group','edge_limit'},'Unknown repair fields')
    require(g.number(spec['max_mm'])>0 and 0<g.number(spec['margin_mm'])<=spec['max_mm'],'Choose positive margin and cap')
    number_limit=g.number(spec.get('edge_limit',1.35),1.)
    chosen=[(o,p,gap)for o,p,mode,gap in rules if mode=='solid' and
         any(z['inner']==spec['inner'] and z['outer']==spec['outer'] and
             ((cfg['roles']=='tagged' and o.get('qa_role')==z['inner'] and p.get('qa_role')==z['outer']) or
             (isinstance(cfg['roles'],dict) and o.name in cfg['roles'][z['inner']] and p.name in cfg['roles'][z['outer']]))for z in cfg['pairs'])]
    require(len(chosen)==1,'Repair requires a single solid collider and a single separate garment')
    body,cloth,gap=chosen[0]
    require(len(cloth.data.vertices)*len(times)<4000000,'Split clip or simplify clothing first')
    require(not any(o==cloth for o,p,mode,dist in rules if mode=='solid'),'Do not move a solid collider')
    report['target']=cloth.name
    # Re-evaluate the source between all keyed samples, then use these finer samples for verification.
    verify=dict(cfg,substeps=min(4,cfg.get('substeps',1)*2))
    before=g.scan(scene,verify,job);report['before']=before
    if before['status']=='PASS':
        report['status']='CLEAN';return
    require(any(e['objects']==[body.name,cloth.name] for e in before['events']),'No detectable fault in repair pair')
    mm=scene.unit_settings.scale_length*1000;values=[];world=[]
    for t in times:
        g.seek(scene,t);v,peak=proposal(scene,body,cloth,gap,spec,mm)
        values.append(v);world.append(peak)
    require(max(world)>0,'No correctable vertices. Increase substeps or repair folds manually.')
    report['proposed_max_mm']=max(world)
    report['companion_action']=install(cloth,times,values)
    extra=g.activate(scene,verify,job)
    def positions(sc,gar,t):
        g.seek(sc,t)
        surf=g.Surface(gar,b.context.evaluated_depsgraph_get())
        require(not g.check(surf,surf,'self',0,mm),'Garment has non-neighbor self contact. Inspect folds')
        return surf.X.copy()
    # Check after serialization and measure the actual maximum movement, including interpolation.
    g.seek(scene,times[0]);b.context.preferences.filepaths.save_version=0
    opt.save.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=str(opt.save.parent),prefix='cloth_review_') as tmp:
        candidate=Path(tmp)/'verify.blend'
        # Open fresh to test the correction and the companion action without relying on live state.
        b.ops.wm.save_as_mainfile(filepath=str(candidate),compress=True,relative_remap=True)
        scene=g.load(candidate);after=g.scan(scene,verify,job);report['after']=after
        require(after['status']=='PASS','Residual contact, invalid animation or secondary conflict')
        corrected=[positions(scene,scene.objects[report['target']],t)for t in extra]
        scene=g.load(opt.blend);g.activate(scene,verify,job)
        mv=0.;stretch=1.
        cloth=scene.objects[report['target']]
        cloth.data.calc_loop_triangles()
        i,j,k=np.asarray([tri.vertices[:] for tri in cloth.data.loop_triangles]).T
        def normals(x):return np.cross(x[j]-x[i],x[k]-x[i])
        def lengths(x):return np.linalg.norm(x[src]-x[dst],axis=1)
        src,dst=np.asarray([e.vertices[:] for e in cloth.data.edges]).T
        for v,t in zip(corrected,extra):
            u=positions(scene,cloth,t)
            mv=max(mv,float(np.linalg.norm(v-u,axis=1).max())*mm)
            require(np.all((normals(u)*normals(v)).sum(axis=1)>0),'Degenerate or flipped face. Inspect pose')
            a0,a1=lengths(u),lengths(v)
            require(min(a0.min(),a1.min())>0,'Collapsed garment edge')
            stretch=max(stretch,float(np.maximum(a1/a0,a0/a1).max()))
        report['worst_edge_factor']=stretch
        require(stretch<=number_limit,'Excess cloth stretch')
        report['verified_max_mm']=mv
        require(mv<=spec['max_mm']+.0001,'Movement cap exceeded between keys')
        scene=g.load(candidate);g.seek(scene,times[0])
        require(not opt.save.exists(),'Output already exists')
        require('FINISHED' in b.ops.wm.save_as_mainfile(filepath=str(opt.save.resolve()),compress=True,relative_remap=True),'Save failed')
    report['status']='CANDIDATE';report['output']=str(opt.save.resolve())

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('blend',type=Path)
    for key in ('profile','save','out'):ap.add_argument('--'+key,type=Path,required=True)
    opt=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(b.app.background and opt.save.suffix=='.blend' and opt.out.suffix=='.json' and not opt.save.exists() and not opt.out.exists(),'Use a new .blend and .json in background')
    report=dict(status='REVIEW',source=str(opt.blend.resolve()),scope='Isolated clip only. Companion keys follow scene time. Review silhouette and motion before adopting.')
    try:run(opt,report)
    except Exception as ex:report['reason']=str(ex);traceback.print_exc()
    g.dump(opt.out,report)
    print(report['status'],report.get('reason',''))
    if report['status']=='REVIEW':raise RuntimeError('Review required: '+str(opt.out))
if __name__=='__main__':main()

