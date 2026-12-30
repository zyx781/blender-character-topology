"""Blender 4.5 LTS. Inspect an unposed design and prepare a portable hem profile."""
from pathlib import Path
import sys, argparse, json
import bpy as b
import numpy as np
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from cloth_gate import require,coords,load,dump

def world(o,mm):
    m=np.array(o.matrix_world)
    return (coords(o.data)@m[:3,:3].T+m[:3,3])*mm

def components(o,idx):
    adj=[[]for v in o.data.vertices]
    for edge in o.data.edges:
        i,j=edge.vertices
        adj[i].append(j);adj[j].append(i)
    seen=set();results=[]
    for i in range(len(adj)):
        if i in seen:continue
        seen.add(i);stack=[i];part=[]
        while stack:
            v=stack.pop();part.append(v)
            for j in adj[v]:
                if j not in seen:seen.add(j);stack.append(j)
        pins=int(np.count_nonzero(idx[part]))
        results.append(dict(vertices=len(part),pins=pins))
    return results

def prepare(s,cfg,report):
    unit=s.unit_settings.scale_length*1000
    report['mm_per_unit']=unit
    r=s.objects[cfg['rig']]
    require(r.type=='ARMATURE' and cfg['pelvis']in r.data.bones,'Check armature and pelvis')
    spec=cfg['legs']+cfg.get('extra_bones',[])
    require(len(cfg['legs'])in (1,2) and len({x['bone']for x in spec})==len(spec),'Check leg assignments')
    names=[g['object']for g in cfg['garments']]+cfg['colliders']
    require(cfg['garments'] and cfg['colliders'] and len(names)==len(set(names)),'Check collider and garment list')
    for k in names:
        o=s.objects[k]
        require(o.type=='MESH' and o.visible_get() and len(o.data.polygons),'Unavailable mesh '+k)
    for item in cfg['garments']:
        o=s.objects[item['object']]
        X=world(o,unit)
        require(('pin_group'in item)!=('pin_above_mm'in item),'One pin method per panel')
        if 'pin_group'in item:
            idx=o.vertex_groups[item['pin_group']].index
            pin=np.array([any(w.group==idx and w.weight>=.999 for w in v.groups)for v in o.data.vertices])
        else:pin=X[:,2]>=item['pin_above_mm']
        panels=components(o,pin)
        report.setdefault('panels',{})[o.name]=dict(parts=panels,modifiers=[m.type for m in o.modifiers if m.show_viewport])
        require(all(0<p['pins']<p['vertices']for p in panels),'Every connected panel must have fixed and free vertices: '+o.name)
    points=np.concatenate([world(s.objects[k],unit)for k in cfg['colliders']])
    segs=np.array([[(r.matrix_world@v)[:]for v in (r.data.bones[q['bone']].head_local,r.data.bones[q['bone']].tail_local)]for q in spec])*unit
    d=segs[:,1]-segs[:,0];length=np.linalg.norm(d,axis=1)
    require(np.all(length>0),'Zero bone length')
    deltas=points[:,None,:]-segs[None,:,0,:]
    t=np.sum(deltas*d,axis=2)/length**2
    dist=np.linalg.norm(deltas-np.clip(t,0,1)[:,:,None]*d,axis=2)
    nearest=dist.argmin(axis=1)
    report['bones']={}
    for j,q in enumerate(spec):
        take=(nearest==j)&(t[:,j]>=-.03)&(t[:,j]<=1.03)
        tt=t[take,j];dd=dist[take,j]
        stats=dict(samples=len(tt),length_mm=round(float(length[j]),2))
        report['bones'][q['bone']]=stats
        if len(tt)>=8:
            radii=[]
            for f in np.linspace(0,1,5):
                cand=dd[abs(f-tt)<.185]
                if len(cand)<4:cand=dd[np.argsort(abs(tt-f))[:8]]
                radii.append(round(float(np.quantile(cand,.88)),2))
            stats['estimated_mm']=radii
            q.setdefault('radius_mm',radii)
        require('radius_mm'in q and min(q['radius_mm'])>0,'Provide measured radii for '+q['bone'])
    report['profile']=cfg

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('blend',type=Path);ap.add_argument('--profile',required=True,type=Path)
    ap.add_argument('--out',required=True,type=Path);ap.add_argument('--plan',type=Path)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(b.app.background and not a.out.exists() and a.out.suffix=='.json','New JSON required')
    if a.plan:require(a.plan.suffix=='.json' and not a.plan.exists() and a.plan.resolve()!=a.out.resolve(),'Choose a new plan')
    report={'source':str(a.blend),'status':'ERROR','scope':'Base mesh and rest bones only. Estimated radius needs review, not a surface pass.'}
    try:
        cfg=json.loads(a.profile.read_text(encoding='utf-8-sig'))
        prepare(load(a.blend),cfg,report)
        if a.plan:dump(a.plan,cfg)
        report['status']='READY'
    except Exception as exc:
        report['error']=str(exc);raise
    finally:dump(a.out,report)

