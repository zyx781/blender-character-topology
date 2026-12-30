"""Blender 4.5, read-only. Side elevation is YZ. Smaller Y faces front.
Measure projected outline clearance, not 3D collision. Input is world Z in mm.
Use exact mesh object names. No automatic thresholds or character names.
"""
import argparse, bpy, json, sys

def load_edges(name, scale, deps):
    obj=bpy.context.scene.objects.get(name)
    if obj is None or obj.type!='MESH':
        raise ValueError('Missing mesh in active scene: '+name)
    evaluated=obj.evaluated_get(deps)
    me=evaluated.to_mesh()
    try:
        points=[(evaluated.matrix_world @ v.co)*scale for v in me.vertices]
        me.calc_loop_triangles()
        ids=set()
        for tri in me.loop_triangles:
            a,b,c=tri.vertices
            for i,j in ((a,b),(b,c),(a,c)):
                ids.add((min(i,j),max(i,j)))
        return [(points[i],points[j]) for i,j in ids]
    finally:
        evaluated.to_mesh_clear()

def intersections(edges,z):
    for a,b in edges:
        if z < min(a.z,b.z) or z > max(a.z,b.z): continue
        if abs(b.z-a.z)<1.e-7:
            yield a.y
            yield b.y
        else:
            yield a.y+(b.y-a.y)*((z-a.z)/(b.z-a.z))

def measure(head,tail,levels,direction=1):
    sc=bpy.context.scene
    deps=bpy.context.evaluated_depsgraph_get()
    data={n:load_edges(n,1000.*sc.unit_settings.scale_length,deps) for n in set(head+tail)}
    if set(head)&set(tail):raise ValueError('Assign each object to one side only')
    result=[]
    for z in levels:
        rear=max(((direction*y,n)for n in head for y in intersections(data[n],z)),default=None)
        start=min(((direction*y,n)for n in tail for y in intersections(data[n],z)),default=None)
        gap=None if rear is None or start is None else round(start[0]-rear[0],2)
        result.append(dict(z_mm=z,projection_gap_mm=gap,head=rear,tail=start))
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--head',action='append',required=True)
    p.add_argument('--tail',action='append',required=True)
    p.add_argument('--z',type=float,nargs='+',required=True)
    p.add_argument('--positive-y-front',action='store_true')
    opt=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    print(json.dumps(measure(opt.head,opt.tail,opt.z,-1 if opt.positive_y_front else 1),ensure_ascii=False,indent=2))

