"""Evaluate garment folds and self-intersections; optionally compare two sets.
Place next to audit_garments.py. Run inside a fresh Blender background process.
Blender -b scene.blend --python-exit-code 3 -P audit_garment_folds.py --
    --collection 'Wardrobe*' --out folds.json
"""
import sys
sys.dont_write_bytecode=True
import json,argparse,time
from pathlib import Path
import numpy as np
import bpy
sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit_garments as basis

def arguments(argv):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    for role,prefix in [('test',''),('against','against-')]:
        for kind in ['object','collection']:
            p.add_argument('--'+prefix+kind,action='append',default=[],dest=role+'_'+kind,metavar='GLOB')
    p.add_argument('--frame',type=int)
    p.add_argument('--mm-per-unit',type=basis.finite)
    p.add_argument('--examples',type=int,default=5)
    p.add_argument('--pairs-only',action='store_true',help='Skip internal checks. Requires an against set.')
    p.add_argument('--strict',action='store_true',help='Fail on any self- or inter-group contact after writing JSON.')
    p.add_argument('--strict-folds',action='store_true',help='Also fail on degenerate faces, sharp folds or topology warnings.')
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args(argv)
    if not(args.test_object or args.test_collection):p.error('No test group')
    if args.pairs_only and not(args.against_object or args.against_collection):p.error('No against group')
    if args.frame is not None and abs(args.frame)>1048574:p.error('Invalid frame')
    if args.mm_per_unit is not None and args.mm_per_unit<=0:p.error('Invalid scale')
    if args.examples<1:p.error('Expected at least one example')
    if args.out.suffix.lower()!='.json' or not args.out.parent.is_dir():p.error('Choose a .json path in an existing folder')
    return args

def geometry(o,dg,scale):
    ob=o.evaluated_get(dg)
    me=ob.to_mesh()
    try:
        if not me or not len(me.polygons):raise ValueError('No surface on '+o.name)
        xyz=np.empty(len(me.vertices)*3,np.float32)
        me.vertices.foreach_get('co',xyz)
        mat=np.asarray(ob.matrix_world)
        det=np.linalg.det(mat[:3,:3])
        if not np.isfinite(det) or det==0:raise ValueError('Singular transform on '+o.name)
        p=(xyz.reshape(-1,3)@mat[:3,:3].T+mat[:3,3])*scale
        if not np.isfinite(p).all():raise ValueError('Invalid coordinates on '+o.name)
        me.calc_loop_triangles()
        count=len(me.loop_triangles)
        tri=np.empty(count*3,np.int32)
        poly=np.empty(count,np.int32)
        sides=np.empty(len(me.polygons),np.int32)
        me.loop_triangles.foreach_get('vertices',tri)
        me.loop_triangles.foreach_get('polygon_index',poly)
        me.polygons.foreach_get('loop_total',sides)
        f=tri.reshape(-1,3)
        return p,f,poly,sides
    finally:
        ob.to_mesh_clear()

def segment_points(q,p):
    # Intersection of edges of q with the surface of p, when non-coplanar.
    a,b,c=p
    u,v=b-a,c-a
    n=np.cross(u,v)
    denom=np.dot(n,n)
    if denom<1.e-16:return
    proj=(q-a)@n
    for i,j in ((0,1),(1,2),(2,0)):
        if abs(proj[i]-proj[j])<1.e-11:continue
        t=proj[i]/(proj[i]-proj[j])
        if not -1.e-6<=t<=1.000001:continue
        x=q[i]+t*(q[j]-q[i])
        r=np.dot(np.cross(x-a,v),n)/denom
        s=np.dot(np.cross(u,x-a),n)/denom
        if min(r,s,1-r-s)>=-1.e-5:yield x

def localize(hits,a,b,examples):
    result=dict(pairs=len(hits),examples=[])
    if not hits:return result
    p,f=a[:2]
    q,g=b[:2]
    for i,j in hits[:examples]:
        x,y=p[f[i]],q[g[j]]
        pts=[*segment_points(x,y),*segment_points(y,x)]
        item=dict(evaluated_triangles=[int(i),int(j)],vertices=[f[i].tolist(),g[j].tolist()])
        if pts:item['segment_box_mm']=basis.bounds(np.asarray(pts))
        else:item['triangle_union_box_mm']=basis.bounds(np.vstack([x,y]))
        result['examples'].append(item)
    return result

def internal(o,data,T,examples):
    p,f,poly,sides=data
    hits=[];duplicates=0
    curve_cap=o.type=='CURVE' and o.data.use_fill_caps
    for i,j in T.overlap(T):
        if i>=j or not set(f[i]).isdisjoint(f[j]):continue
        # Curve caps use unconnected duplicates of the same geometric edge.
        # Require both exact geometric endpoints and a cap triangle vs side quad.
        if curve_cap and {sides[poly[i]],sides[poly[j]]}=={3,4}:
            if len({tuple(x)for x in p[f[i]]}&{tuple(x)for x in p[f[j]]})==2:
                duplicates+=1;continue
        hits.append((i,j))
    tri=p[f]
    n=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    lengths=np.linalg.norm(n,axis=1)
    ok=lengths>1.e-8
    n[ok]/=lengths[ok,None]
    # A triangulated polygon may itself fold even if its perimeter looks regular.
    edge=f[:,[[0,1],[1,2],[2,0]]].reshape(-1,2)
    ids=edge.min(1).astype(np.int64)*len(p)+edge.max(1)
    order=np.argsort(ids)
    codes=ids[order]
    starts=np.r_[0,np.flatnonzero(np.diff(codes))+1]
    uses=np.diff(np.r_[starts,len(codes)])
    j=starts[uses==2]
    ai,bi=order[j],order[j+1]
    a,b=ai//3,bi//3
    dots=np.einsum('ij,ij->i',n[a],n[b])
    valid=ok[a]&ok[b]
    def report(mask):
        pos=np.flatnonzero(mask)
        if not len(pos):return dict(count=0)
        loc=p[edge[ai[pos]]].mean(1)
        return dict(count=len(pos),box_mm=basis.bounds(loc),minimum_dot=round(float(dots[pos].min()),6),
                    examples_mm=basis.xyz(loc[:examples]),edge_indices=edge[ai[pos[:examples]]].tolist())
    wrong=(edge[ai,0]==edge[bi,0])
    acute=valid&(dots<-.92)
    inverted=valid&(poly[a]==poly[b])&(dots<-.33)
    review=bool(np.any(~ok) or np.any(uses>2) or np.any(wrong|acute|inverted))
    return dict(type=o.type,vertices=len(p),triangles=len(f),box_mm=basis.bounds(p[np.unique(f)]),
                self_contact=localize(hits,data,data,examples),excluded_cap_edges=duplicates,
                degenerate_triangles=int((~ok).sum()),open_edges=int((uses==1).sum()),
                multi_face_edges=int((uses>2).sum()),opposed_winding=report(wrong),
                sharp_edges=report(acute),folded_inside_polygon=report(inverted),review=review)

def evaluate(a):
    start=time.perf_counter()
    sc=bpy.context.scene
    layer=bpy.context.view_layer
    layer.update()
    dg=bpy.context.evaluated_depsgraph_get()
    scale=a.mm_per_unit or 1000.*sc.unit_settings.scale_length
    selected={k:basis.select(sc,a,k)for k in ('test','against')}
    overlap=set(selected['test'])&set(selected['against'])
    if overlap:raise ValueError('Comparison groups overlap: '+', '.join(sorted(overlap)))
    valid=basis.render_candidates(layer)
    skipped={}
    for k,items in list(selected.items()):
        skipped[k]=sorted(set(items)-valid)
        selected[k]={n:o for n,o in items.items() if n in valid}
        if items and not selected[k]:raise ValueError('No render-enabled surfaces for '+k)
    against={n:geometry(o,dg,scale) for n,o in selected['against'].items()}
    if against:
        packed=basis.merge(d[:2]for d in against.values())
        bvh=basis.tree(packed)
        ends=np.cumsum([len(g[1])for g in against.values()])
        names=list(against)
    details={};internal_hits=[];between=[];warnings=[]
    for n,o in selected['test'].items():
        data=geometry(o,dg,scale)
        T=basis.tree(data[:2])
        if not a.pairs_only:
            row=details[n]=internal(o,data,T,a.examples)
            if row['self_contact']['pairs']:internal_hits.append(n)
            if row['review']:warnings.append(n)
        if against:
            raw=T.overlap(bvh)
            if not raw:continue
            hits=np.asarray(raw,dtype=np.int64)
            owners=np.searchsorted(ends,hits[:,1],side='right')
            for k in np.unique(owners):
                other=names[k]
                pairs=hits[owners==k].copy()
                if k:pairs[:,1]-=ends[k-1]
                between.append(dict(test=n,against=other,**localize(pairs.tolist(),data,against[other],a.examples)))
    return dict(source=bpy.data.filepath or 'in-memory',frame=sc.frame_current,subframe=sc.frame_subframe,
                scene=sc.name,view_layer=layer.name,blender=bpy.app.version_string,world_mm_per_unit=scale,
                settings={k:v for k,v in vars(a).items() if k!='out'},selected={k:list(g)for k,g in selected.items()},
                skipped=skipped,checked_internally=len(details),self_intersections=internal_hits,
                review=warnings,comparison_contacts=between,details=details,
                passed=not(internal_hits or between or (a.strict_folds and warnings)),
                elapsed_s=round(time.perf_counter()-start,3))

def run(a):
    if not bpy.app.background:raise RuntimeError('Use a Blender background process')
    sc=bpy.context.scene
    frame=sc.frame_current,sc.frame_subframe
    try:
        if a.frame is not None:sc.frame_set(a.frame)
        return evaluate(a)
    finally:
        if a.frame is not None:sc.frame_set(frame[0],subframe=frame[1])

def main(argv):
    a=arguments(argv)
    report=run(a)
    a.out.write_text(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf8')
    print('Garment folds:',report['checked_internally'],'self-intersection objects',len(report['self_intersections']),
          'review',len(report['review']),'cross-group pairs',len(report['comparison_contacts']),'passed',report['passed'])
    if (a.strict or a.strict_folds) and not report['passed']:raise RuntimeError('Review '+str(a.out))
    return report

if __name__=='__main__':
    main(sys.argv[sys.argv.index('--')+1:])

