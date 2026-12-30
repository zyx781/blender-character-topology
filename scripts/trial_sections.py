"""Blender 4.5. Reversible shared section trial for static, unbound, aligned garment stacks."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils.bvhtree import BVHTree
import numpy as np

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sheet_space import number,require

KEY='Layer trial'
SAMPLES=(0,.25,.5,.75,1.)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def curve(cfg):
    rows=cfg['sections']
    require(isinstance(rows,list) and len(rows)>=2 and all(isinstance(r,list) and len(r)==7 for r in rows),
            'Each section requires [z,half_center,spread,x_scale,dy,y_scale,front_dz]')
    a=np.array([[number(v,'section') for v in r] for r in rows],float)
    require(np.all(np.diff(a[:,0])>0) and np.all(a[:,1]>=0),'Check height order and segment centres')
    require(np.all(a[:,[3,5]]>0) and np.all(np.diff(a[:,0]+a[:,6])>0),'Folding section profile')
    ramp=cfg['fore_ramp_mm']
    require(isinstance(ramp,list) and len(ramp)==2,'Specify Y from full to no vertical adjustment')
    far,near=(number(v,'ramp') for v in ramp)
    require(far<near,'Expected front Y < back Y')
    return a,far,near


def transform(p,table,bands=None):
    a,far,near=table
    x,y,z=p.T
    t,mid,spread,sx,dy,sy,drop=a.T
    def at(q):return np.interp(z,t,q)
    active=(z>=t[0])&(z<=t[-1])
    lateral=at(spread)+(np.abs(x)-at(mid))*(at(sx)-1)
    require(not np.any((np.abs(x)<1e-6)&active&(np.abs(lateral)>1e-6)), 'Ambiguous lateral move at midline')
    fade=np.clip((near-y)/(near-far),0,1)
    fade=fade*fade*(3-2*fade)
    delta=np.stack([np.sign(x)*lateral,at(dy)+y*(at(sy)-1),fade*at(drop)],axis=-1)
    delta[~active]=0
    if bands is not None:
        for k in np.unique(bands):
            sel=bands==k
            delta[sel]=delta[sel].mean(axis=0)
    dest=p+delta
    require(np.isfinite(dest).all() and not np.any(x*dest[:,0]<-1e-5),'Crossed the centre plane')
    require(float(dest[:,2].min())>=min(0.,float(z.min()))-1e-4,'Ground crossed')
    return dest


def bands_for(p,edges,cuts):
    if cuts is None:return None
    require(isinstance(cuts,list),'Rigid height boundaries must form an array')
    heights=np.array([number(v,'boundary') for v in cuts])
    require(np.all(np.diff(heights)>0),'Rigid bands must ascend')
    bands=np.searchsorted(heights,p[:,2])
    require(len(np.unique(bands))==len(cuts)+1,'Empty rigid group')
    require(np.all(bands[edges[:,0]]==bands[edges[:,1]]),'Rigid boundary cuts a mesh edge')
    return bands


def points(mesh):
    a=np.empty(3*len(mesh.vertices),dtype=np.float32)
    mesh.vertices.foreach_get('co',a)
    return a.reshape(-1,3).astype(float)*1000


def tris(mesh):
    mesh.calc_loop_triangles()
    t=np.empty(len(mesh.loop_triangles)*3,dtype=np.int32)
    mesh.loop_triangles.foreach_get('vertices',t)
    return t.reshape(-1,3)


def quality(p,q,t,edges,affected):
    def dist(a):return np.linalg.norm(a,axis=-1)
    sel=affected[edges].any(axis=1)
    faces=t[affected[t].any(axis=1)]
    require(len(faces)>0 and np.any(sel),'Empty moving section')
    def lengths(v):
        e=edges[sel]
        return dist(v[e[:,1]]-v[e[:,0]])
    def norm(v):
        a,b,c=v[faces].transpose(1,0,2)
        return np.cross(b-a,c-a)
    a,b=norm(p),norm(q)
    require(lengths(p).min()>1e-7 and dist(a).min()>1e-8,'Degenerate source')
    ratio=lengths(q)/lengths(p)
    dot=(a*b).sum(axis=1)
    return dict(edge_min=float(ratio.min()),edge_max=float(ratio.max()),
                edge_change_p95=float(np.percentile(abs(ratio-1),95)),
                normal_reversals=int((dot<=0).sum()),max_mm=float(dist(q-p).max()),
                min_area_ratio=float((dist(b)/dist(a)).min()))


def contacts(records):
    # Each record is (name, world_mm, evaluated_triangles, changed_vertex_mask).
    # Fixed-fixed pairs and topological neighbours are not counted.
    verts=[];faces=[];moving=[];ids=[];offset=0
    for i,(_,v,f,active) in enumerate(records):
        verts.append(v);faces.append(f+offset);moving.append(active[f].any(axis=1))
        ids.append(np.full(len(f),i));offset+=len(v)
    v=np.concatenate(verts)
    f=np.concatenate(faces)
    touched=np.concatenate(moving)
    idx=np.concatenate(ids)
    tree=BVHTree.FromPolygons(v.tolist(),f.tolist(),all_triangles=True)
    result={}
    for i,j in tree.overlap(tree):
        if j<=i or not (touched[i] or touched[j]):continue
        if idx[i]==idx[j] and set(f[i]).intersection(f[j]):continue
        label=' / '.join(sorted((records[idx[i]][0],records[idx[j]][0])))
        result[label]=result.get(label,0)+1
    return result


def link(keys,lead):
    master=keys[lead]
    for name,k in keys.items():
        if name==lead:continue
        d=k.driver_add('value').driver
        d.type='AVERAGE'
        var=d.variables.new()
        var.type='SINGLE_PROP'
        var.targets[0].id_type='KEY'
        var.targets[0].id=master.id_data
        var.targets[0].data_path=master.path_from_id('value')


def freeze(objects,names,cfg,table):
    fixed=[];work={};keys={}
    rigid=cfg.get('rigid_by_height_mm',{})
    require(isinstance(rigid,dict) and set(rigid)<=set(names) and all(isinstance(v,list) for v in rigid.values()),'Bad rigid list')
    for o in objects:
        require(not o.modifiers and not o.data.shape_keys and not o.animation_data and not o.data.animation_data and
                not o.parent and not o.constraints and not o.library and not o.data.library,
                'Use a static local working copy without rig, parents, modifiers or keys: '+o.name)
        require(np.allclose(np.array(o.matrix_world),np.eye(4),atol=1e-6,rtol=0),'Apply transforms in the working copy')
        p=points(o.data)
        t=tris(o.data)
        if o.name not in names:
            fixed.append((o.name,p,t,np.zeros(len(p),bool)))
            continue
        require(o.data.users==1 and len(t)>0,'Target must own a nonempty mesh')
        edges=np.array([e.vertices[:] for e in o.data.edges],int)
        bands=bands_for(p,edges,rigid.get(o.name))
        for row in table[0][[0,-1]]:
            z=row[0]
            if p[:,2].min()<z<p[:,2].max():
                require(np.allclose(row[2:],[0,1,0,1,0],atol=1e-8),'An interior end section must fade to identity')
        q=transform(p,table,bands)
        active=np.linalg.norm(p-q,axis=1)>.0001
        require(active.any(),'No movement for '+o.name)
        work[o.name]=(p,q,t,edges,active)
        o.shape_key_add(name='Basis',from_mix=False)
        key=o.shape_key_add(name=KEY,from_mix=False)
        key.data.foreach_set('co',(q/1000).astype(np.float32).ravel())
        keys[o.name]=key
    return keys,work,fixed


def sample(factor,work,fixed,lead,allowed,limit):
    scene=bpy.context.scene
    master=scene.objects[lead].data.shape_keys.key_blocks[KEY]
    master.value=factor
    master.id_data.update_tag()
    bpy.context.view_layer.update()
    dg=bpy.context.evaluated_depsgraph_get()
    records=fixed.copy()
    audit={}
    problems=[]
    for name,(p,q,t,e,active) in work.items():
        obj=scene.objects[name].evaluated_get(dg)
        me=obj.to_mesh()
        try:
            actual=points(me)
            require(np.allclose(actual,p+factor*(q-p),atol=.0005,rtol=0),'Key synchronisation failed: '+name)
            stat=quality(p,actual,t,e,active)
            audit[name]=stat
            if stat['normal_reversals'] or stat['min_area_ratio']<limit:problems.append('face: '+name)
            if max(stat['edge_max']-1,1-stat['edge_min'])>allowed:problems.append('strain: '+name)
            records.append((name,actual,tris(me),active))
        finally:
            obj.to_mesh_clear()
    crossings=contacts(records)
    if crossings:problems.append('overlap')
    return dict(value=factor,problems=problems,overlap_pairs=crossings,objects=audit)


def main():
    require(bpy.app.background,'Background only')
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('source','plan','out'):
        ap.add_argument('--'+k,type=Path,required=True)
    o=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    cfg=json.loads(o.plan.read_text(encoding='utf-8-sig'))
    require(not o.out.exists() and o.source.suffix.lower()=='.blend','Choose a new output directory and a source blend')
    require(cfg['source_sha256']==digest(o.source) and cfg['pose_verified'] is True and cfg['reason'].strip(),
            'Verify the neutral copy, source hash and design intent')
    names=cfg['targets']
    lead=cfg['master']
    require(isinstance(names,list) and all(isinstance(s,str) and s.strip() for s in names)
            and len(set(names))==len(names) and lead in names,'Check object names')
    table=curve(cfg)
    allowed=number(cfg['max_edge_change'],'max edge change')
    limit=number(cfg['min_area_ratio'],'minimum area ratio')
    require(0<allowed<1 and 0<limit<=1,'Invalid thresholds')
    bpy.ops.wm.open_mainfile(filepath=str(o.source.resolve()),load_ui=False,use_scripts=False)
    scene=bpy.context.scene
    require(abs(scene.unit_settings.scale_length-1)<1e-6 and scene.unit_settings.system!='IMPERIAL','Use metres')
    objs=[obj for obj in scene.objects if obj.visible_get()]
    require(not any(obj.type in ('CURVE','CURVES','SURFACE','TEXT','FONT','META','VOLUME','ARMATURE') or
                    obj.instance_type!='NONE' for obj in objs),'Use static meshes in the verified view layer')
    meshes=[obj for obj in objs if obj.type=='MESH']
    require(set(names)<={o.name for o in meshes},'A target is missing or hidden')
    keys,work,fixed=freeze(meshes,names,cfg,table)
    link(keys,lead)
    audit=[sample(f,work,fixed,lead,allowed,limit) for f in SAMPLES]
    report=dict(source_sha256=cfg['source_sha256'],plan_sha256=digest(o.plan),master=lead,
                shape_key=KEY,targets=names,visible_mesh_count=len(meshes),checks=audit,status='REVIEW')
    o.out.mkdir(parents=True,exist_ok=False)
    if not any(a['problems'] for a in audit):
        dest=o.out/'trial.blend'
        require(bpy.ops.wm.save_as_mainfile(filepath=str(dest.resolve()),compress=True,relative_remap=True,copy=True)=={'FINISHED'},'Save failed')
        bpy.ops.wm.open_mainfile(filepath=str(dest.resolve()),load_ui=False,use_scripts=False)
        again=[sample(f,work,fixed,lead,allowed,limit) for f in SAMPLES]
        require(audit==again,'Reopen changed the evaluated mesh')
        report.update(status='STUDY',reopen_verified=True,trial_sha256=digest(dest))
    (o.out/'sections.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(report['status'],[(a['value'],len(a['problems'])) for a in audit])
    if report['status']!='STUDY':raise RuntimeError('Unsafe geometry. See sections.json. No trial saved.')


if __name__=='__main__':main()
