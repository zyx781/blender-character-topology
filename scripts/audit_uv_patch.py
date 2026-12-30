"""Blender 4.5 LTS. Measure one small UV part at a time. No scene writes.
Run from the skill root, pass a .blend then one or more --object exact names.
Tested on linear objects with applied transforms and on world-space copies.
"""
import argparse
import json
from pathlib import Path
import sys
import bpy
import numpy as np

def det(v,w):
    return float(v[0]*w[1]-v[1]*w[0])

def overlap_area(a,b):
    # Convex clip against the three oriented edges of b.
    area_sign = np.sign(det(b[1]-b[0],b[2]-b[0]))
    if not area_sign:
        return 0.
    poly = list(a)
    for i in range(3):
        start, edge = b[i], b[(i+1)%3]-b[i]
        prev=poly[-1]
        dp=area_sign*det(edge,prev-start)
        out=[]
        for cur in poly:
            dc=area_sign*det(edge,cur-start)
            if (dc>=0)!=(dp>=0):
                out.append(prev+(cur-prev)*(dp/(dp-dc)))
            if dc>=0:
                out.append(cur)
            prev,dp=cur,dc
        if len(out)<3:
            return 0.
        poly=out
    return abs(sum(det(poly[i]-poly[0],poly[i+1]-poly[0]) for i in range(1,len(poly)-1)))*.5

def measure(me,layer=None):
    me.calc_loop_triangles()
    xyz=np.array([v.co[:] for v in me.vertices],float)
    layer = me.uv_layers.active if layer is None else layer
    if layer is None: raise ValueError('missing UV')
    uv=np.array([v.uv[:] for v in layer.data],float)
    if not np.isfinite(uv).all(): raise ValueError('nonfinite UV')
    if not len(me.loop_triangles): raise ValueError('no triangles')
    faces=np.array([f.vertices[:] for f in me.loop_triangles])
    ids=np.array([f.loops[:] for f in me.loop_triangles])
    tri=uv[ids]
    # For each shared edge compare the UV of each endpoint, ordered by mesh vertex.
    uv_edges={}
    for p in me.polygons:
        edges=list(p.loop_indices)
        for k,i in enumerate(edges):
            j=edges[(k+1)%len(edges)]
            pair=sorted([(me.loops[q].vertex_index,q) for q in (i,j)])
            key=tuple(p[0] for p in pair)
            uv_edges.setdefault(key,[]).append((p.index,np.stack([uv[p[1]] for p in pair])))
    neighbors=[set() for p in me.polygons]
    cuts=0
    for shared in uv_edges.values():
        if len(shared)>2: raise ValueError("nonmanifold edge")
        if len(shared)!=2: continue
        (i,a),(j,b)=shared
        if np.max(abs(a-b))<1.e-6:
            neighbors[i].add(j)
            neighbors[j].add(i)
        else:
            cuts+=1
    islands=[]
    remaining=set(range(len(neighbors)))
    while remaining:
        current={remaining.pop()}
        stack=list(current)
        while stack:
            i=stack.pop()
            for j in neighbors[i]&remaining:
                remaining.remove(j)
                current.add(j)
                stack.append(j)
        islands.append(len(current))
    ratios=[]
    signed=[]
    areas=[]
    densities=[]
    for (a,b,c),(u,v,w) in zip(xyz[faces],tri):
        e,f=b-a,c-a
        e_len=np.linalg.norm(e)
        size=np.linalg.norm(np.cross(e,f))
        if size<=1e-14: raise ValueError("degenerate geometry")
        # Map coordinates in each triangle's tangent plane to UV space.
        chart=np.array([[e_len,np.dot(e,f)/e_len],[0.,size/e_len]])
        img=np.column_stack((v-u,w-u))
        area=det(v-u,w-u)
        signed.append(area)
        areas.append(size*.5)
        sv=np.linalg.svd(img@np.linalg.inv(chart),compute_uv=False)
        if sv[1]<=1e-12: raise ValueError("degenerate UV")
        ratios.append(sv[0]/sv[1])
        densities.append(np.sqrt(abs(area)/size))
    # Ratios are invariant under uniform rescale of the whole atlas.
    lo,hi=tri.min(axis=1),tri.max(axis=1)
    pairs=0
    for i,face in enumerate(tri):
        for j in np.flatnonzero(((hi[:i]>lo[i])&(lo[:i]<hi[i])).all(axis=1)):
            if overlap_area(face,tri[j])>1e-10:
                pairs+=1
    return dict(island_face_counts=sorted(islands),uv_cuts=cuts,triangles=len(ratios),median_axis_ratio=round(float(np.median(ratios)),4),
                p95_axis_ratio=round(float(np.percentile(ratios,95)),4),
                max_axis_ratio=round(float(max(ratios)),4),
                max_min_density=round(float(max(densities)/min(densities)),4),
                flipped_winding_triangles=int(sum(d<0 for d in signed)),overlap_pairs=pairs,
                outside_01_loops=int(np.any((uv< -1e-6)|(uv>1+1e-6),axis=1).sum()),
                area_m2=round(float(sum(areas)),7))


def check(name, graph, uv_name, limit):
    o=bpy.context.scene.objects.get(name)
    if o is None or o.type!='MESH':
        raise ValueError("Expected mesh in scene")
    if not o.visible_get():
        raise ValueError("Enable object and its collection in a test copy")
    ev=o.evaluated_get(graph)
    mesh=ev.to_mesh(preserve_all_data_layers=True,depsgraph=graph)
    try:
        mesh.calc_loop_triangles()
        if len(mesh.loop_triangles)>limit:
            raise ValueError(f"Part exceeds limit ({limit} triangles). Inspect a smaller copy.")
        layer=mesh.uv_layers.get(uv_name) if uv_name else (mesh.uv_layers[0] if mesh.uv_layers else None)
        if layer is None:
            raise ValueError("missing UV")
        from mathutils import Matrix
        matrix=Matrix.Scale(bpy.context.scene.unit_settings.scale_length,4)@ev.matrix_world
        # Apply world scale to the temporary evaluated mesh, never to the artist's file.
        mesh.transform(matrix)
        mesh.update()
        return dict(object=name,uv=layer.name,**measure(mesh,layer))
    finally:
        ev.to_mesh_clear()

def main():
    if not bpy.app.background:
        raise RuntimeError("Run in a fresh background Blender")
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("blend",type=Path)
    ap.add_argument("--object",action="append",required=True,help="Exact visible mesh name. Repeat for separate reports.")
    ap.add_argument("--uv",help="By default use first UV layer")
    ap.add_argument("--limit",type=int,default=1500,help="Maximum triangles per part, overlap testing is quadratic")
    ap.add_argument("--out",type=Path,required=True)
    opt=ap.parse_args(sys.argv[sys.argv.index("--")+1:])
    if opt.out.exists() or opt.out.suffix.lower()!=".json": ap.error("Choose a new JSON path")
    if opt.limit < 1: ap.error("Positive limit required")
    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()),load_ui=False,use_scripts=False)
    graph=bpy.context.evaluated_depsgraph_get()
    rows=[]
    for name in dict.fromkeys(opt.object):
        try:
            rows.append(check(name,graph,opt.uv,opt.limit))
        except ValueError as err:
            rows.append(dict(object=name,error=str(err)))
    report=dict(source=str(opt.blend.resolve()),frame=bpy.context.scene.frame_current,blender=bpy.app.version_string,
                scope="Within each listed object only. Compare to a control, review overlap, orientation and texture intent.",objects=rows)
    opt.out.parent.mkdir(parents=True, exist_ok=True)
    with opt.out.open("x",encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print("UV measurements",json.dumps(rows,ensure_ascii=False))
    if any("error" in row for row in rows):
        raise RuntimeError("One or more parts could not be measured. See report.")

if __name__=="__main__":
    main()

