"""Check lash roots, ring-based eyelid profiles and mesh self-overlaps across expressions.
Run after a saved project with Blender --background --disable-autoexec. Reads JSON for named objects.
"""
import argparse, hashlib, json, math, sys
from pathlib import Path
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for part in iter(lambda:f.read(1<<20),b''):h.update(part)
    return h.hexdigest()

def mesh(obj,dg,unit):
    ev=obj.evaluated_get(dg)
    m=ev.data
    m.calc_loop_triangles()
    triangles=np.empty(3*len(m.loop_triangles),np.int32)
    vertices=np.empty(3*len(m.vertices),np.float32)
    if not vertices.size or not triangles.size:raise ValueError("Empty mesh "+obj.name)
    m.vertices.foreach_get("co",vertices)
    m.loop_triangles.foreach_get("vertices",triangles)
    w=np.asarray(ev.matrix_world,dtype=np.float64)
    p=(vertices.reshape(-1,3)@w[:3,:3].T+w[:3,3])*unit
    t=triangles.reshape(-1,3)
    if not np.isfinite(p).all():raise ValueError("Invalid vertex data "+obj.name)
    loops=np.empty(len(m.loops),np.int32)
    corners=np.empty(len(m.polygons),np.int32)
    m.loops.foreach_get('vertex_index',loops)
    m.polygons.foreach_get('loop_total',corners)
    sig=hashlib.sha256(loops.tobytes()+corners.tobytes()).hexdigest()
    return p,t,BVHTree.FromPolygons(p.tolist(),t.tolist(),all_triangles=True),sig

def collisions(bvh,t):
    pairs=np.asarray(bvh.overlap(bvh),np.int32).reshape(-1,2)
    pairs=pairs[pairs[:,0]<pairs[:,1]]
    shared=(t[pairs[:,0]][:,:,None]==t[pairs[:,1]][:,None,:]).any(axis=(1,2))
    return pairs[~shared]

def profile(p,t,width):
    """Numbered consecutive rings only. Reject an accidental divisor or reordering."""
    if type(width)!=int or width<3 or len(p)%width or len(p)<3*width:
        raise ValueError("Expected three or more complete rings")
    ids=np.arange(len(p),dtype=np.int64).reshape(-1,width)
    edges=t[:,[0,1,1,2,2,0]].reshape(-1,2).astype(np.int64)
    def edge_id(a,b):
        return np.minimum(a,b)*len(p)+np.maximum(a,b)
    if np.max(np.ptp(t//width,axis=1))>1 or not np.isin(
        edge_id(ids,np.roll(ids,1,axis=1)),edge_id(*edges.T)).all():
        raise ValueError("Indices do not follow successive complete ring perimeters")
    bands=edges//width
    bridge=np.min(bands[bands[:,0]!=bands[:,1]],axis=1)
    if len(np.unique(bridge))!=len(ids)-1:
        raise ValueError("Disconnected ring sequence")
    d=np.diff(p[ids].mean(axis=1),axis=0)
    length=np.linalg.norm(d,axis=1)
    direction=d/np.maximum(length[:,None],1.e-12)
    bend=np.degrees(np.arccos(np.clip((direction[:-1]*direction[1:]).sum(axis=1),-1.,1.)))
    return dict(count=len(ids),min_step_mm=float(length.min()),shortest_from=int(length.argmin()),
                peak_turn_deg=float(bend.max()) if length.min()>1.e-12 else None,
                peak_ring=int(bend.argmax())+1 if length.min()>1.e-12 else None)

def describe(obj,cache,rec,band=False):
    p,t,a=cache[obj]
    if not band:
        roots=np.asarray(rec['root'])
        if roots.min()<0 or roots.max()>=len(p):raise IndexError("Root outside evaluated mesh "+obj)
        ring=np.isin(t,roots).any(axis=1)
        if not ring.any():raise ValueError("Root has no incident faces "+obj)
    hits=collisions(a,t)
    attached={}
    for label in rec.get('supports',[]):
        pairs=np.asarray(a.overlap(cache[label][2]),np.int32).reshape(-1,2)
        attached[label]=dict(total=len(pairs),root=int(ring[pairs[:,0]].sum()))
    avoided={s:len(a.overlap(cache[s][2]))for s in rec.get('avoid',[])}
    u=p[t]
    area=np.linalg.norm(np.cross(u[:,1]-u[:,0],u[:,2]-u[:,0]),axis=1)*.5
    if not isinstance(rec.get("closed",False),bool):raise ValueError("closed must be true or false")
    # The local origin reduces cancellation on small shells far from the origin.
    local=u-p.mean(axis=0)
    volume=float(np.einsum('ij,ij->',local[:,0],np.cross(local[:,1],local[:,2]))/6.)
    topology=None
    defects=[]
    if rec.get("closed",False):
        edges=t[:,[0,1,1,2,2,0]].reshape(-1,2).astype(np.int64)
        fw=edges[:,0]*len(p)+edges[:,1]
        rev=edges[:,1]*len(p)+edges[:,0]
        topology=len(np.unique(fw))==len(fw) and np.array_equal(np.sort(fw),np.sort(rev))
        if not topology:defects.append('open_or_bad_winding')
        if volume<=0:defects.append('nonpositive_volume')
    if hits.size:defects.append('self_intersection')
    if area.min()<=1.e-12:defects.append('degenerate')
    if not band and not any(c['root'] for c in attached.values()):defects.append('no_root_contact')
    if any(avoided.values()):defects.append('avoid_contact')
    result=dict(signed_volume_mm3=volume if topology else None,closed_oriented=topology,self_hits=len(hits),first_pairs=hits[:3].tolist(),min_area_mm2=float(area.min()),
                supports=attached,avoid=avoided,issues=defects)
    if band:
        width=rec['ring_size']
        metrics=profile(p,t,width)
        if metrics['peak_ring'] is None:defects.append('collapsed_centres')
        metrics['intersecting_rings']=np.unique(t[hits]//width).tolist()
        result['profile']=metrics
    return result

def validate(conf,sc):
    names=set()
    if not conf.get('targets') and not conf.get('bands'):raise ValueError("Select a lash or a band")
    objects=set()
    for kind,rec in ((k,r) for k in ('targets','bands') for r in conf.get(k,[])):
        n=rec['object']
        if n in names:raise ValueError("Duplicate "+n)
        names.add(n)
        if kind=='bands':
            if 'supports' in rec or 'root' in rec or 'ring_size' not in rec:
                raise ValueError("Bands require ring_size and exclude root/supports")
            group=rec.get('avoid',[])+[n]
        else:
            group=rec['supports']+rec['avoid']+[n]
            root=rec['root']
            if not rec['supports'] or not root or any(type(i)!=int for i in root) or len(set(root))!=len(root):raise ValueError("Invalid root indices or supports "+n)
        if len(set(group))!=len(group):raise ValueError("Invalid attachment or avoid set "+n)
        objects.update(group)
        for obj in group:
            o=sc.objects.get(obj)
            if not o or o.type!='MESH' or o.hide_render or o.hide_viewport or obj not in bpy.context.view_layer.objects:raise ValueError("Expected an enabled mesh "+obj)
            if any(m.show_render!=m.show_viewport for m in o.modifiers):raise ValueError("Modifier visibility mismatch "+obj)
    return sorted(objects)

def run(args):
    src=Path(bpy.data.filepath)
    if not bpy.app.background or bpy.context.mode!='OBJECT' or not src.is_file():raise RuntimeError("Open a saved project in Object Mode, in a background process")
    if args.out.exists():raise FileExistsError(args.out)
    if not 2<=args.steps<=2000:raise ValueError("Use 2 to 2000 intervals")
    conf=json.loads(args.config.read_text('utf-8-sig'));sha=digest(src);script=digest(Path(__file__))
    sc=bpy.context.scene;unit=sc.unit_settings.scale_length*1000.
    names=validate(conf,sc)
    checks=[(r,k=='bands')for k in ('targets','bands')for r in conf.get(k,[])]
    head=sc.objects[conf['controller']];keys=head.data.shape_keys.key_blocks
    motion=conf.get('motion',['Blink']);gaze=conf.get('vertical','GazeY')
    values=args.gaze if args.gaze is not None else [-1.,0.,1.]
    if not motion or not values or any(not math.isfinite(i) for i in values):raise ValueError("Invalid grid")
    params=[*motion,gaze]
    if len(set(params))!=len(params) or len(set(values))!=len(values):raise ValueError("Repeated controller or sample")
    before={k:float(keys[k].value)for k in params}
    topo={};rows=[];bad=[];stats={}
    try:
        for key in motion:
            for y in values:
                for step in range(args.steps+1):
                    pose={p:0. for p in params}
                    pose[key]=step/args.steps;pose[gaze]=y
                    for k,v in pose.items():keys[k].value=v
                    head.data.update();bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get()
                    if any(abs(keys[k].value-v)>1.e-6 for k,v in pose.items()):raise ValueError("Controller overwritten or out of range")
                    cache={}
                    for n in names:
                        o=sc.objects[n];block=o.data.shape_keys
                        if block and block.animation_data and any(not c.driver.is_valid for c in block.animation_data.drivers):raise ValueError("Invalid shape driver "+n)
                        p,t,tree,indices=mesh(o,dg,unit);cache[n]=(p,t,tree)
                        sig=[len(p),len(t),indices]
                        if topo.setdefault(n,sig)!=sig:raise ValueError("Evaluated indices change "+n)
                    recs={}
                    for rec,band in checks:
                        n=rec['object'];v=describe(n,cache,rec,band);recs[n]=v
                        stat=stats.setdefault(n,dict(cases=0,peak_self_hits=0,min_area_mm2=None,counts={}))
                        if band:
                            metrics=v['profile']
                            peak=metrics['peak_turn_deg']
                            if peak is not None and peak>stat.get('peak_turn_deg',-1):
                                stat.update(peak_turn_deg=peak,peak_turn_row=len(rows),peak_ring=metrics['peak_ring'])
                            stat['min_step_mm']=min(stat.get('min_step_mm',float('inf')),metrics['min_step_mm'])
                        stat['cases']+=1;stat['peak_self_hits']=max(stat['peak_self_hits'],v['self_hits'])
                        stat['min_area_mm2']=min(stat['min_area_mm2']or v['min_area_mm2'],v['min_area_mm2'])
                        for err in v['issues']:stat['counts'][err]=stat['counts'].get(err,0)+1
                        if v['issues']:bad.append([len(rows),n,v['issues']])
                    rows.append(dict(motion=key,pose=pose,results=recs))
                print("LASHES",key,y,len(rows),len(bad),flush=True)
    finally:
        for k,v in before.items():keys[k].value=v
        head.data.update();bpy.context.view_layer.update()
    if digest(src)!=sha:raise RuntimeError("Project changed during check")
    report=dict(status='PASS'if not bad else 'REVIEW',source=src.name,sha256=sha,config=digest(args.config),
                program=script,version=bpy.app.version_string,frame=sc.frame_current,unchanged=True,
                scope='Discrete evaluated meshes, non-shared-index self-overlaps. Only targets test root contacts. Band turn angles are diagnostic, not quality scores. No shading, clearance or containment test.',
                sample_count=len(rows),objects=topo,summary=stats,problems=bad,rows=rows)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf8')as f:json.dump(report,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    print(report['status'],len(rows),len(stats),len(bad),flush=True)
    if bad and args.strict:raise RuntimeError("Review lash report")
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--steps',type=int,default=20)
    parser.add_argument('--gaze',type=float,action='append')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--strict',action='store_true')
    run(parser.parse_args(sys.argv[sys.argv.index('--')+1:]))
