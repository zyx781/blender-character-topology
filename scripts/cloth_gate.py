"""Blender 4.5 LTS. Character-independent geometry checks on evaluated world meshes.
Standalone copy in each character skill. No scene modifications saved by inspection.
"""
import argparse, json, math, sys, fnmatch, itertools, html, traceback
from pathlib import Path
import bpy as b
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def number(x, lo=0):
    require(type(x) in (int,float) and math.isfinite(x) and x>=lo, 'Invalid value '+str(x))
    return x

def dump(path, data):
    path.parent.mkdir(exist_ok=True,parents=True)
    with path.open('x',encoding='utf8') as fp:
        json.dump(data,fp,ensure_ascii=False,allow_nan=False,indent=1)

def inventory(scene):
    return dict(scene=scene.name,mm_per_unit=scene.unit_settings.scale_length*1000,
        rigs=[o.name for o in scene.objects if o.type=='ARMATURE'],
        meshes=[dict(name=o.name,visible=o.visible_get(),role=o.get('qa_role',''),
             vertices=len(o.data.vertices),modifiers=[m.type for m in o.modifiers if m.show_viewport])
            for o in scene.objects if o.type=='MESH'],
        actions=[dict(name=a.name,frames=list(a.frame_range),slots=[s.identifier for s in a.slots])for a in b.data.actions])

def setup(scene,cfg):
    groups=cfg.get('roles')
    if groups=='tagged':
        groups={}
        for o in scene.objects:
            if o.type=='MESH' and o.get('qa_role'):
                groups.setdefault(o['qa_role'],[]).append(o.name)
    require(isinstance(groups,dict) and groups,'Missing roles or qa_role tags')
    objs={};used=set()
    for role,names in groups.items():
        require(role and isinstance(names,list) and names,'Empty role '+role)
        objs[role]=[]
        for name in names:
            o=scene.objects.get(name)
            require(o and o.type=='MESH' and name not in used,'Missing, duplicate or invalid mesh '+name)
            require(o.visible_get(),'Not visible in current view layer: '+name)
            objs[role].append(o);used.add(name)
    rules=[];covered=set()
    for row in cfg['pairs']:
        require(isinstance(row,dict) and not set(row)-{'inner','outer','mode','gap_mm'},'Bad pair fields')
        a,c=row['inner'],row['outer'];mode=row.get('mode','surface')
        require(mode in ('surface','solid','self') and (a==c)==(mode=='self'),'Invalid pair '+str(row))
        gap=number(row.get('gap_mm',0))
        require(mode!='self' or gap==0,'No self gap')
        covered.update([a,c])
        for x,y in itertools.product(objs[a],objs[c]):
            if mode=='self' and x!=y:continue
            require(not any({x,y}=={p,q} for p,q,*_ in rules),'Duplicate pair: '+str(row))
            rules.append((x,y,mode,gap))
    require(rules and covered==set(groups),'No rules or role without rules: '+str(set(groups)-covered))
    if cfg.get('require_inventory'):
        visible={o.name for o in scene.objects if o.type=='MESH' and o.visible_get()}
        excluded=cfg.get('exclude',{})
        require(visible-used==set(excluded),'Unaccounted or stale inventory: '+str(sorted((visible-used)^set(excluded))))
    return rules,used

def coords(mesh):
    x=np.empty(3*len(mesh.vertices),dtype=np.float32)
    mesh.vertices.foreach_get('co',x)
    return x.reshape(-1,3)

def closed(m):
    # Each undirected edge must have exactly two oppositely oriented face uses.
    counts={};owners={};neighbors=[set() for _ in m.polygons]
    for p in m.polygons:
        require(p.area>0,'Degenerate solid face on '+m.name)
        ids=list(p.vertices)
        for i,j in zip(ids,ids[1:]+ids[:1]):
            key=(min(i,j),max(i,j))
            if key in owners:
                q=owners[key];neighbors[q].add(p.index);neighbors[p.index].add(q)
            else:owners[key]=p.index
            n,d=counts.get(key,(0,0))
            counts[key]=(n+1,d+(1 if i<j else -1))
    seen={0};stack=[0]
    while stack:
        for q in neighbors[stack.pop()]:
            if q not in seen:stack.append(q);seen.add(q)
    require(len(seen)==len(neighbors),'Multiple shells in '+m.name+'. Split into separate objects under one inner role.')
    return len(counts)==len(m.edges) and all(v==(2,0) for v in counts.values())

class Surface:
    def __init__(self,o,dg,solid=False):
        ev=o.evaluated_get(dg);m=ev.data;mat=ev.matrix_world
        require(o.visible_get() and len(m.polygons)>0 and abs(mat.to_3x3().determinant())>1e-12,'Empty/hidden/singular: '+o.name)
        self.m=m;self.mat=mat.copy();self.name=o.name;self._tree=None
        if solid:require(closed(m),'Solid needs sealed consistent mesh: '+o.name)
        self.o=o;self.dg=dg
        X=coords(m);A=np.asarray(mat)
        self.X=X if mat.is_identity else X@A[:3,:3].T+A[:3,3]
        require(np.isfinite(self.X).all(),'Nonfinite vertices: '+o.name)
        self.lo=self.X.min(0);self.hi=self.X.max(0)
        if solid:
            for i,j in self.tree.overlap(self.tree):
                if i<j and set(m.polygons[i].vertices).isdisjoint(m.polygons[j].vertices):
                    raise ValueError('Self-crossing closed collider: '+o.name)
    @property
    def tree(self):
        if self._tree is None:
            self._tree=(BVHTree.FromObject(self.o,self.dg) if self.mat.is_identity
                        else BVHTree.FromPolygons(self.X,[p.vertices[:] for p in self.m.polygons]))
        return self._tree
    def center(self,i):
        return self.mat@self.m.polygons[i].center

RAYS=[Vector(x).normalized() for x in [(1,.249,.157),(-.321,1,.222),(.191,-.274,1)]]
def inside(body,pt,eps):
    votes=0
    for direction in RAYS:
        origin=pt
        for i in range(128):
            hit=body.tree.ray_cast(origin,direction)[0]
            if hit is None:break
            origin=hit+direction*eps
        else:raise ValueError('Unresolved parity on '+body.name)
        votes+=i%2
    return votes>=2

def distances(x,y,solid,gap,mm,centers=True):
    # Only points inside the expanded AABB can be inside or too close.
    X=y.X
    if centers:
        C=np.empty(len(y.m.polygons)*3,'f');y.m.polygons.foreach_get('center',C)
        A=np.array(y.mat);X=np.vstack((X,C.reshape(-1,3)@A[:3,:3].T+A[:3,3]))
    tol=.0001/mm
    mask=np.all((X>=x.lo-gap/mm-tol)&(X<=x.hi+gap/mm+tol),axis=1)
    for i in np.flatnonzero(mask):
        pt=Vector(X[i]);pos,n,face,d=x.tree.find_nearest(pt)
        require(pos is not None,'Nearest query failed')
        signed=-d if solid and d>tol and inside(x,pt,.001/mm) else d
        if signed*mm<gap-.0001 or d<=tol:
            yield int(i),pt,pos,face,signed*mm

def mmpos(pt,scale):return [round(i*scale,4)for i in pt]

def check(x,y,mode,gap,mm):
    if np.any(x.lo>y.hi+gap/mm) or np.any(y.lo>x.hi+gap/mm):return None
    hits=x.tree.overlap(y.tree)
    if mode=='self':
        hits=[(i,j)for i,j in hits if i<j and set(x.m.polygons[i].vertices).isdisjoint(x.m.polygons[j].vertices)]
    problem={}
    if hits:
        i,j=min(hits)
        problem.update(face_pairs=len(hits),faces=[i,j],face_centers_mm=[mmpos(x.center(i),mm),mmpos(y.center(j),mm)])
    if mode=='solid' or gap:
        count=0;worst=math.inf
        for i,pt,pos,face,value in distances(x,y,mode=='solid',gap,mm):
            count+=1
            if value<worst:
                worst=value
                problem.update(min_sample_mm=round(value,5),sample_mm=mmpos(pt,mm),inner_face=face,
                  outer_sample=('vertex' if i<len(y.X) else 'face_center'),index=i if i<len(y.X) else i-len(y.X))
        if count:problem.update(bad_samples=count)
    return problem or None

def jobs(cfg):
    if 'clips' not in cfg:
        return [{'name':'saved scene','start':cfg.get('start',b.context.scene.frame_current),'end':cfg.get('end',cfg.get('start',b.context.scene.frame_current))}]
    out=[]
    require(isinstance(cfg['clips'],list),'clips must be a list')
    for row in cfg['clips']:
        require(isinstance(row,dict) and not set(row)-{'action','glob','start','end','slot','name','companions'},'Invalid clip fields')
        require(('action'in row)!=('glob'in row),'Specify action or glob')
        if 'glob' in row:
            names=sorted(a.name for a in b.data.actions if fnmatch.fnmatchcase(a.name,row['glob']))
            require(names,'No actions match '+row['glob'])
            for n in names:out.append(dict(row,action=n,name=n))
        else:out.append(dict(row,name=row.get('name',row['action'])))
    require(out and len(set(q['name']for q in out))==len(out),'Empty clips or duplicate job names')
    return out

def attach(owner,name,slot=None):
    a=b.data.actions.get(name)
    require(a is not None,'Missing action '+name)
    ad=owner.animation_data_create()
    require(not any(not t.mute for t in ad.nla_tracks),'Active NLA on '+owner.name)
    slots=[s for s in a.slots if not slot or slot==s.identifier]
    require(len(slots)==1,'Provide an unambiguous slot for '+name)
    ad.action=a;ad.action_slot=slots[0]
    require(ad.action_slot==slots[0],'Slot assignment failed '+name)
    return a,slots[0]

def activate(scene,cfg,job):
    if 'action' in job:
        rig=scene.objects[cfg['rig']]
        require(rig.type=='ARMATURE' and rig.data.pose_position=='POSE' and rig.visible_get(),'Expected visible posing armature')
        a,slot=attach(rig,job['action'],job.get('slot'))
        curves=[fc for l in a.layers for st in l.strips for bag in st.channelbags if bag.slot_handle==slot.handle for fc in bag.fcurves if not fc.mute and len(fc.keyframe_points)+len(fc.sampled_points)]
        require(curves,'No curves in selected action slot')
        for fc in curves:
            v=rig.path_resolve(fc.data_path)
            if hasattr(v,'__len__'):require(fc.array_index<len(v),'Bad F-curve index: '+fc.data_path)
            else:require(fc.array_index==0,'Bad scalar F-curve index: '+fc.data_path)
        lo,hi=a.frame_range
        start=job.get('start',math.floor(lo));end=job.get('end',math.ceil(hi))
        require(math.floor(lo)<=start<=end<=math.ceil(hi),'Clip range outside Action')
        for comp in job.get('companions',[]):
            keys=scene.objects[comp['object']].data.shape_keys
            require(keys is not None,'Missing shape keys')
            attach(keys,comp['action'],comp.get('slot'))
    else:
        start=job['start'];end=job['end']
    require(type(start)==type(end)==int and -1048574<=start<=end<=1048574,'Invalid inclusive interval')
    steps=cfg.get('substeps',1)
    require(type(steps)==int and steps in (1,2,4),'substeps must be 1, 2 or 4')
    return [i/steps for i in range(start*steps,end*steps+1)]

def seek(scene,t):
    scene.frame_set(math.floor(t),subframe=t-math.floor(t))
    require(abs(scene.frame_current+scene.frame_subframe-t)<.00001,'Frame clamped')

def scan(scene,cfg,job):
    times=activate(scene,cfg,job);seek(scene,times[0])
    rules,used=setup(scene,cfg);mm=scene.unit_settings.scale_length*1000.
    graph=b.context.evaluated_depsgraph_get();events={};bad=0
    objects={o for x,y,*_ in rules for o in (x,y)}
    solids={x for x,_,mode,_ in rules if mode=='solid'}
    motion=0;origin=None;steps=cfg.get('substeps',1)
    for t in times:
        seek(scene,t)
        if cfg.get('require_inventory'):
            visible={o.name for o in scene.objects if o.type=='MESH' and o.visible_get()}
            require(visible==used|set(cfg.get('exclude',{})),'Visibility changed on frame '+str(t))
        shapes={o:Surface(o,graph,o in solids) for o in objects}
        if 'action'in job:
            rig=scene.objects[cfg['rig']].evaluated_get(graph)
            now=np.array([rig.matrix_world@p.matrix for p in rig.pose.bones])
            require(now.size and np.isfinite(now).all(),'Invalid pose')
            if origin is None:origin=now
            motion=max(motion,float(np.max(abs(now-origin))))
        any_bad=False
        for index,(x,y,mode,gap) in enumerate(rules):
            info=check(shapes[x],shapes[y],mode,gap,mm)
            if not info:continue
            any_bad=True
            rec=events.setdefault(index,dict(objects=[x.name,y.name],mode=mode,gap_mm=gap,intervals=[],samples=0,peak={}))
            rec['samples']+=1;ranges=rec['intervals']
            if ranges and t-ranges[-1][1]==1/steps:ranges[-1][1]=t
            else:ranges.append([t,t])
            def severity(v):return (-v.get('min_sample_mm',1e30),v.get('face_pairs',0))
            if not rec['peak'] or severity(info)>severity(rec['peak']):rec['peak']=dict(frame=t,**info)
        bad+=int(any_bad)
    still='action'in job and len(times)>1 and motion<1e-6
    return dict(name=job['name'],status='REVIEW' if bad or still else 'PASS',first=times[0],last=times[-1],
        samples=len(times),pairs=len(rules),mm_per_unit=mm,failed_samples=bad,no_rig_motion=still,
        checked=sorted(used),unlisted_visible=sorted(o.name for o in scene.objects if o.type=='MESH' and o.visible_get() and o.name not in used),events=list(events.values()))

def webpage(path,report):
    esc=lambda v:html.escape(str(v))
    rows=[];counts={}
    for j in report.get('jobs',[]):
        for ev in j.get('events')or [{}]:
            if ev:
                pair=' / '.join(ev['objects'])
                stat=counts.setdefault(pair,[0,0]);stat[0]+=1;stat[1]+=ev['samples']
            peak=ev.get('peak',{})
            note=' / '.join(ev.get('objects',[])) or j.get('error') or ('骨架没有运动' if j.get('no_rig_motion')else '')
            rows.append('<tr class="'+j['status']+'">'+''.join('<td>'+esc(v)+'</td>' for v in
                [j['name'],j['status'],j.get('samples',''),note,ev.get('intervals',''),peak.get('frame',''),peak.get('face_pairs',''),peak.get('min_sample_mm',''),peak.get('sample_mm',peak.get('face_centers_mm',''))])+'</tr>')
    ranking=''.join('<li>'+esc(name)+'　'+str(v[0])+' 个片段，'+str(v[1])+' 个接触采样</li>'for name,v in sorted(counts.items(),key=lambda row:row[1],reverse=True))
    content="""<!doctype html><meta charset="utf-8"><title>衣物接触检查</title>
<style>body{font:15px system-ui;color:#203143;background:#f5f7fa;margin:4%}table{border-collapse:collapse;background:white;width:100%}th,td{text-align:left;padding:12px;border-bottom:1px solid #d9e1ea}th{background:#1b3849;color:white}.PASS td:nth-child(2){color:#086452}.REVIEW td:nth-child(2),.ERROR{color:#ac360a}p{line-height:1.7}</style>
<h1>衣物接触检查 · """+esc(report['status'])+'</h1><p>'+esc(report['source'])+'　'+esc(report.get('summary',report.get('error','')))+"""</p>
<p>仅覆盖列出的物体、实际采样时刻与当前视口精度。负间距表示采样点位于封闭内层内部。表面相交可能包含设计接触。位置取问题采样点或示例面中心，单位为毫米。</p>
"""+('<h2>重复接触部位</h2><ul>'+ranking+'</ul>'if ranking else '')+"""<table><tr><th>片段</th><th>结果</th><th>采样数</th><th>部位或错误</th><th>异常帧区间</th><th>重点帧</th><th>相交面对</th><th>最小采样间距</th><th>世界坐标</th></tr>"""+''.join(rows)+'</table>'
    with path.open('x',encoding='utf8') as fp:fp.write(content)

def load(path):
    require(path.is_file() and path.suffix.lower()=='.blend','Expected .blend file')
    require('FINISHED'in b.ops.wm.open_mainfile(filepath=str(path.resolve()),load_ui=False,use_scripts=False),'Load failed')
    return b.context.scene

def validate(cfg):
    require(not set(cfg)-{'roles','pairs','rig','clips','start','end','substeps','notes','repair','require_inventory','exclude'},'Unknown configuration fields')
    require(type(cfg.get('require_inventory',False))==bool,'require_inventory is boolean')
    exclusions=cfg.get('exclude',{})
    require(isinstance(exclusions,dict) and all(isinstance(s,str) and s.strip() for s in exclusions.values()),'Each exclusion needs a reason')
    require(not exclusions or cfg.get('require_inventory'),'Use require_inventory with exclusions')
    require('clips' not in cfg or not {'start','end'}&set(cfg),'Put clip ranges inside clips')
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('blend',type=Path)
    ap.add_argument('--out',required=True,type=Path)
    ap.add_argument('--strict',action='store_true')
    cmd=ap.add_mutually_exclusive_group(required=True)
    cmd.add_argument('--inventory',action='store_true')
    cmd.add_argument('--profile',type=Path)
    opt=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    out=opt.out;web=out.with_suffix('.html')
    require(b.app.background and out.suffix=='.json' and not out.exists() and not web.exists(),'Use background and new JSON/HTML paths')
    result=dict(source=str(opt.blend.resolve()),status='ERROR',jobs=[],scope='Evaluated viewport, declared meshes and samples only. Face centers are examples, not contact coordinates. Solid test samples outer vertices and face centers only.')
    try:
        sc=load(opt.blend)
        if opt.inventory:
            dump(out,inventory(sc));return
        cfg=json.loads(opt.profile.read_text(encoding='utf-8-sig'))
        result['profile']=cfg
        validate(cfg)
        queue=jobs(cfg)
        for idx,job in enumerate(queue):
            try:
                if idx:sc=load(opt.blend)
                record=scan(sc,cfg,job)
            except Exception as ex:
                traceback.print_exc();record=dict(name=job['name'],status='ERROR',error=str(ex))
            result['jobs'].append(record)
            print(record['status'],record['name'],record.get('samples',0),flush=True)
        states=[j['status']for j in result['jobs']]
        result['status']='ERROR' if 'ERROR'in states else 'REVIEW' if 'REVIEW'in states else 'PASS'
        result['summary']='　'.join(k+' '+str(states.count(k))for k in ['PASS','REVIEW','ERROR'])
    except Exception as ex:
        traceback.print_exc();result.update(status='ERROR',error=str(ex))
    dump(out,result);webpage(web,result)
    if result['status']=='ERROR' or (opt.strict and result['status']!='PASS'):
        raise RuntimeError(result['status']+' See '+str(out))

if __name__=='__main__':main()
