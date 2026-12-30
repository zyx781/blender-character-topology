"""Blender 4.5 LTS. Check real deform weights, not vertex-group counts, before animation."""
from pathlib import Path
import argparse, hashlib, json, math, struct, sys
from collections import Counter
import bpy

def fingerprint(mesh):
    # Vertex order, face cycles and weights are compared separately for diagnostics.
    h=hashlib.sha256()
    h.update(struct.pack('<III',len(mesh.vertices),len(mesh.edges),len(mesh.polygons)))
    for e in mesh.edges:
        h.update(struct.pack('<II',*e.vertices))
    for f in mesh.polygons:
        h.update(struct.pack('<I',len(f.vertices)))
        h.update(struct.pack('<%dI'%len(f.vertices),*f.vertices))
    return h.hexdigest()

def check_mesh(obj,rig,deform,options):
    faults=Counter()
    examples={}
    def problem(k,index=None):
        faults[k]+=1
        if index is not None and len(examples.setdefault(k,[]))<8:
            examples[k].append(index)
    mods=[m for m in obj.modifiers if m.type=='ARMATURE']
    if len(mods)!=1:problem('armature_count')
    for m in mods:
        if m.object!=rig:problem('wrong_armature')
        if not m.show_viewport or not m.show_render:problem('armature_disabled')
        if not m.use_vertex_groups or m.use_bone_envelopes:problem('not_groups_only')
        if m.vertex_group or m.use_multi_modifier:problem('conditional_weights')
        if options.linear and m.use_deform_preserve_volume:problem('dual_quaternion')
    if not obj.data.vertices or not obj.data.polygons:problem('empty_mesh')
    tags={g.index:g.name for g in obj.vertex_groups if g.name in deform}
    digest=hashlib.sha256()
    used=Counter()
    histogram=Counter()
    maxerr=discard=0.
    discard_id=None
    for v in obj.data.vertices:
        raw=[(tags[g.group],g.weight) for g in v.groups if g.group in tags]
        if any(not math.isfinite(w) or w<0 or w>1 for _,w in raw):
            problem('invalid',v.index)
        ws=sorted((k,w) for k,w in raw if math.isfinite(w) and w>0)
        for k,w in ws:
            used[k]+=1
            digest.update(k.encode('utf8')+b'\0'+struct.pack('<If',v.index,w))
        n=len(ws)
        err=abs(math.fsum(w for _,w in ws)-1)
        maxerr=max(maxerr,err)
        histogram[n]+=1
        if not n:problem('unweighted',v.index)
        elif err>options.tolerance:problem('not_normalized',v.index)
        if n>options.max_influences:
            problem('too_many',v.index)
            tail=math.fsum(sorted((w for _,w in ws),reverse=True)[options.max_influences:])
            if tail>discard:
                discard,discard_id=tail,v.index
    return dict(vertices=len(obj.data.vertices),indices=fingerprint(obj.data),
                peak_excess_weight=discard,peak_vertex=discard_id,
                weights=digest.hexdigest(),max_error=maxerr,influences=dict(sorted(histogram.items())),
                bone_vertex_counts=dict(sorted(used.items())),
                ignored_groups=sorted(g.name for g in obj.vertex_groups if g.index not in tags),
                faults=dict(faults),examples=examples)

def scan(sc,opt):
    rig=sc.objects.get(opt.rig)
    if not rig or rig.type!='ARMATURE':raise ValueError('Missing armature '+opt.rig)
    if opt.collection:
        c=bpy.data.collections.get(opt.collection)
        if not c or c not in [sc.collection,*sc.collection.children_recursive]:
            raise ValueError('Collection is not in the active scene')
        obs=sorted((o for o in c.all_objects if o.type=='MESH'),key=lambda o:o.name)
    else:
        if len(set(opt.mesh))!=len(opt.mesh):raise ValueError('Duplicate mesh')
        obs=[sc.objects[n] for n in opt.mesh]
    if not obs or any(o.type!='MESH' for o in obs):raise ValueError('Expected one or more meshes')
    bones={p.name:dict(parent=p.parent.name if p.parent else None,
                       deform=p.use_deform,rest=[v for row in p.matrix_local for v in row],
                       length=p.length) for p in rig.data.bones}
    deform={n for n,b in bones.items() if b['deform']}
    results={o.name:check_mesh(o,rig,deform,opt) for o in obs}
    used=set().union(*(set(r['bone_vertex_counts']) for r in results.values()))
    issues=['mesh: '+k for k,r in results.items() if r['faults']]
    if not deform:issues.append('no_deform_bones')
    if rig.data.pose_position!='POSE':issues.append('rig_in_rest_display')
    if opt.require_all and deform-used:issues.append('unused_deform_bones')
    if opt.skin:
        if opt.skin not in results:raise ValueError('Body outside mesh scope')
        if __package__:
            from .audit_skin import check
        else:
            sys.path.insert(0,str(Path(__file__).resolve().parent))
            from audit_skin import check
        body=check([sc.objects[opt.skin]],opt.loops)
        if body['result']!='PASS':issues.append('skin_connectivity_or_pose')
    else:body=None
    return dict(issues=issues,scene=sc.name,frame=sc.frame_current,rig=rig.name,bones=bones,
                unit_m=sc.unit_settings.scale_length,mesh_count=len(obs),
                vertex_count=sum(a['vertices'] for a in results.values()),deform_count=len(deform),
                unused_deform=sorted(deform-used),parts=results,skin=body)

def compare(first,other):
    a,b=first['parts'],other['parts']
    x,y=first['bones'],other['bones']
    common=sorted(a.keys()&b.keys())
    changes=dict(mesh_set=sorted(a.keys()^b.keys()),bone_set=sorted(x.keys()^y.keys()),
                 units=abs(first['unit_m']-other['unit_m'])>1e-8,
                 topology=[k for k in common if a[k]['indices']!=b[k]['indices']],
                 weights=[k for k in common if a[k]['weights']!=b[k]['weights']],
                 hierarchy_or_deform=[],rest=[])
    for k in sorted(x.keys()&y.keys()):
        if any(x[k][p]!=y[k][p] for p in ('parent','deform')):
            changes['hierarchy_or_deform'].append(k)
        if abs(x[k]['length']-y[k]['length'])>1e-5 or max(abs(v-w) for v,w in zip(x[k]['rest'],y[k]['rest']))>1e-5:
            changes['rest'].append(k)
    return changes

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('--compare',type=Path)
    p.add_argument('--rig',required=True)
    sel=p.add_mutually_exclusive_group(required=True)
    sel.add_argument('--collection')
    sel.add_argument('--mesh',action='append')
    p.add_argument('--skin',help='Single continuous body to additionally check at the saved pose')
    p.add_argument('--loops',type=int,default=0)
    p.add_argument('--max-influences',type=int,default=4)
    p.add_argument('--tolerance',type=float,default=1e-5)
    p.add_argument('--require-all',action='store_true')
    p.add_argument('--linear',action='store_true')
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--strict',action='store_true')
    opt=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or opt.out.exists() or opt.out.suffix.lower()!='.json':p.error('Need background and a fresh .json')
    if opt.loops<0 or opt.max_influences<1 or not 0<=opt.tolerance<1:p.error('Invalid limits')
    def read(path):
        bpy.ops.wm.open_mainfile(filepath=str(path.resolve()),load_ui=False,use_scripts=False)
        return dict(file=path.name,**scan(bpy.context.scene,opt))
    original=read(opt.source)
    result=dict(source=original,max_influences=opt.max_influences,sum_tolerance=opt.tolerance,
                require_all=opt.require_all,linear_only=opt.linear,
                scope='Base deform groups and modifiers. Comparison checks indices, group weights and rest bones, not UVs, vertex positions, constraints or animation. Optional skin check at saved frame.')
    problem=bool(original['issues'])
    if opt.compare:
        other=read(opt.compare)
        diff=compare(original,other)
        result.update(other=other,changes=diff)
        problem=problem or bool(other['issues']) or any(diff.values())
    result['status']='REVIEW' if problem else 'PASS'
    opt.out.parent.mkdir(parents=True,exist_ok=True)
    with opt.out.open('x',encoding='utf8') as f:
        json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(result['status'],original['mesh_count'],'meshes,',original['vertex_count'],'vertices,',original['deform_count'],'deform bones',original['issues'][:6])
    if problem and opt.strict:raise SystemExit(2)

if __name__=='__main__':main()
