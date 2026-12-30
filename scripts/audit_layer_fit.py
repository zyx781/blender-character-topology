"""Compare evaluated garment distance to the closest selected layer. Blender 4.5+."""
import argparse, bpy, hashlib, json, sys
from pathlib import Path
from mathutils.bvhtree import BVHTree
from array import array

def mesh(obj, graph, scale):
    if obj.type != 'MESH':
        raise TypeError(obj.name)
    e = obj.evaluated_get(graph)
    if not e.data.polygons:
        raise ValueError('Empty mesh: '+obj.name)
    return ([(e.matrix_world @ v.co)*scale for v in e.data.vertices],
            [tuple(p.vertices) for p in e.data.polygons])

def quantiles(ds):
    vals = sorted(ds)
    def q(f):
        x=f*(len(vals)-1)
        i=int(x)
        return round(vals[i]+(x-i)*(vals[min(i+1,len(vals)-1)]-vals[i]),4)
    return {k:q(p) for k,p in [('min',0),('p10',.1),('median',.5),('p90',.9),('max',1)]}

def pose_snapshot(s,graph,name):
    rig=s.objects[name].evaluated_get(graph)
    if rig.type!='ARMATURE':raise ValueError('Expected armature')
    return {p.name:tuple(v for row in (rig.matrix_world@p.matrix) for v in row) for p in rig.pose.bones}

def evaluate(path, args, ids=None, expected=None):
    bpy.ops.wm.open_mainfile(filepath=str(path.resolve()),load_ui=False,use_scripts=False)
    s=bpy.context.scene
    s.frame_set(args.frame)
    graph=bpy.context.evaluated_depsgraph_get()
    scale=s.unit_settings.scale_length*1000
    pts,faces=mesh(s.objects[args.outer],graph,scale)
    digest=hashlib.sha256(array('I',[len(pts),len(faces)]).tobytes())
    for face in faces:
        digest.update(array('I',[len(face),*face]).tobytes())
    sig=digest.hexdigest()
    pose=pose_snapshot(s,graph,args.rig) if args.rig else {}
    stamp=(sig,float(scale),pose)
    if expected:
        if sig!=expected[0]:raise ValueError('Outer topology differs. Do not compare by index.')
        if abs(scale-expected[1])>1e-6:raise ValueError('Different scene units')
        if pose.keys()!=expected[2].keys():raise ValueError('Different pose bone set')
        moved=[k for k in pose if max(abs(a-b) for a,b in zip(pose[k],expected[2][k]))>1e-5]
        if moved:raise ValueError('Pose differs at requested frame: '+str(moved[:10]))
    if ids is None:
        box=args.box_mm
        ids=[i for i,p in enumerate(pts) if not box or all(box[2*j]<=p[j]<=box[2*j+1] for j in range(3))]
        if not ids:
            raise ValueError('Empty selection in millimetres')
    trees={name:BVHTree.FromPolygons(*mesh(s.objects[name],graph,scale)) for name in args.inner}
    hits={n:0 for n in trees}
    ds=[]
    for i in ids:
        d,k=min((tree.find_nearest(pts[i])[3],n) for n,tree in trees.items())
        hits[k]+=1
        ds.append(d)
    return dict(file=path.name, scene=s.name, surface_mm=quantiles(ds),nearest_counts=hits,
                max_vertex=ids[ds.index(max(ds))], min_vertex=ids[ds.index(min(ds))]),ids,stamp,ds

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--compare',type=Path)
    p.add_argument('--rig',help='Require equal evaluated bone matrices across compared files')
    p.add_argument('--frame',type=int,required=True)
    p.add_argument('--outer',required=True)
    p.add_argument('--inner',action='append',required=True)
    p.add_argument('--box-mm',nargs=6,type=float)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or args.out.exists() or args.outer in args.inner or len(set(args.inner))!=len(args.inner):
        p.error('Needs background, a fresh output and distinct layers')
    before,ids,stamp,ds=evaluate(args.source,args)
    result=dict(frame=args.frame, outer=args.outer, box_mm=args.box_mm, topology=stamp[0],rig=args.rig, pose_checked=bool(args.rig and args.compare),
                samples=len(ids), before=before,scope='Unsigned distances, sampled at evaluated vertices. No collision or containment verdict.')
    if args.compare:
        after,_,_,other=evaluate(args.compare,args,ids,stamp)
        result.update(after=after, delta_mm=quantiles([y-x for x,y in zip(ds,other)]))
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2,ensure_ascii=False,allow_nan=False)
    print('samples',len(ids),before['surface_mm'],result.get('after',{}).get('surface_mm'))

if __name__=='__main__':main()
