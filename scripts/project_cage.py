"""Project the Blender control cage and evaluated occluding contours for a neutral portrait.

Orthographic cameras only. The display plane uses a full, uncropped output gate with
a user-defined width. No background/reference image is read, moved or rendered.
The control cage uses Basis coordinates. The silhouette uses the active evaluated
mesh. These are different surfaces. Self-occlusion is sampled, not a fit score.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_options(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--skin', required=True, help='Primary mesh object')
    p.add_argument('--camera', action='append', required=True)
    p.add_argument('--outline', action='append', default=[], help='Extra mesh or curve, repeatable')
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--width', type=int, default=1024)
    p.add_argument('--step', type=float, default=.5, help='Maximum distance between visibility samples in screen units')
    p.add_argument('--depth-tolerance', type=float, default=.04, help='Depth tolerance in screen units')
    p.add_argument('--roi', nargs=4, type=float, default=[0., 0., 1., 1.],
                   metavar=('X_MIN','Y_MIN','X_MAX','Y_MAX'))
    p.add_argument('--frame', type=int)
    args = p.parse_args(argv)
    x0,y0,x1,y1 = args.roi
    require(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, 'ROI must be normalized and ordered')
    require(16 <= args.width <= 16384 and .08 <= args.step <= 4 and
            0 <= args.depth_tolerance <= .5,'Unsupported width, spacing or depth tolerance')
    require(len(set(args.camera)) == len(args.camera), 'Duplicate camera')
    require(len(set(args.outline + [args.skin])) == len(args.outline)+1, 'Duplicate mesh')
    require(not args.out.exists(), 'Output already exists. Choose a new path.')
    return args


class Gate:
    """Project world coordinates to the full camera frame in square screen units."""
    def __init__(self, camera, scene, options):
        require(camera.type == 'CAMERA' and camera.data.type == 'ORTHO',
                camera.name+' must be an orthographic camera')
        matrix = camera.matrix_world.normalized()
        require(matrix.to_3x3().determinant() > 0., 'Reflected camera')
        self.world = np.array(matrix, dtype=float)
        self.local = np.linalg.inv(self.world)
        fr = np.array([list(v) for v in camera.data.view_frame(scene=scene)])
        self.x0,self.y0 = fr[:,0].min(),fr[:,1].max()
        self.scale = (fr[:,0].max()-self.x0) / options.width
        self.shape = np.array([options.width,(self.y0-fr[:,1].min())/self.scale])
        self.roi = np.tile(self.shape,2) * np.array(options.roi)
        self.near,self.far = camera.data.clip_start,camera.data.clip_end
        self.settings = dict(matrix=self.world.tolist(), scale=camera.data.ortho_scale,
                             width=options.width, height=round(float(self.shape[1]),6),
                             gate=[float(self.x0),float(self.y0),float(self.scale)],
                             roi=self.roi.tolist())

    def project(self, points):
        return np.column_stack(((points[:,0]-self.x0)/self.scale,(self.y0-points[:,1])/self.scale))


class Geo:
    def __init__(self, obj, gate, basis=False):
        require(obj.type in ('MESH','CURVE'),obj.name+' is not a mesh or curve')
        require(not basis or obj.type=='MESH','Basis requires a mesh')
        me=obj.data if basis else obj.to_mesh()
        try:
            require(len(me.polygons)>0,obj.name+' has no faces')
            pos=np.empty(3*len(me.vertices),'f')
            blocks = me.shape_keys.key_blocks if basis and me.shape_keys else None
            (blocks[0].data if blocks else me.vertices).foreach_get('co',pos)
            m=gate.local @ np.array(obj.matrix_world)
            self.vertices=pos.reshape(-1,3) @ m[:3,:3].T + m[:3,3]
            require(np.isfinite(self.vertices).all(),'Non-finite point')
            depths=-self.vertices[:,2]
            require(depths.min()>gate.near and depths.max()<gate.far,
                    obj.name+' is clipped in depth. Choose another camera or object.')
            self.uv=gate.project(self.vertices)
            # Test geometric face orientation. A negative object scale is handled
            # as a mirrored mesh, so outward-facing normals stay outward.
            normals=np.empty(3*len(me.polygons),'f')
            me.polygons.foreach_get('normal',normals)
            toward=(normals.reshape(-1,3) @ np.linalg.inv(m[:3,:3])[:,2]) > 0
            edge=np.empty(2*len(me.edges),'i')
            me.edges.foreach_get('vertices',edge)
            self.edge=edge.reshape(-1,2)
            loop_edges=np.empty(len(me.loops),'i')
            loops=np.empty(len(me.polygons),'i')
            me.loops.foreach_get('edge_index',loop_edges)
            me.polygons.foreach_get('loop_total',loops)
            self.fwd=np.bincount(loop_edges[np.repeat(toward,loops)],minlength=len(self.edge))
            self.all=np.bincount(loop_edges,minlength=len(self.edge))
            self.tree=BVHTree.FromPolygons(self.vertices.tolist(),
                          [list(t.vertices)for t in me.loop_triangles],all_triangles=True)
        finally:
            if not basis:
                obj.to_mesh_clear()


def lines(geo,gate,args,mode,skin=None):
    # The control mesh is tested against itself, not against subdivided skin.
    select=geo.fwd>0
    if mode!='cage':
        select &= (geo.fwd<geo.all) | (geo.all==1)
    candidate=geo.edge[select]
    s,t=geo.uv[candidate[:,0]],geo.uv[candidate[:,1]]
    keep=(np.maximum(s,t)>=gate.roi[:2]).all(axis=1) & (np.minimum(s,t)<=gate.roi[2:]).all(axis=1)
    candidate=candidate[keep]
    trees=[geo.tree] if skin is None else [geo.tree,skin.tree]
    parts=[]; samples=0; eps=gate.scale*args.depth_tolerance
    direction=Vector((0.,0.,-1.))
    for i,j in candidate:
        a,b=geo.uv[i],geo.uv[j]
        span=math.hypot(*(b-a))
        if span<.015:
            continue
        n=math.ceil(span/args.step)
        p=geo.vertices[i];q=(geo.vertices[j]-p)/n
        start=None;samples+=n
        for r in range(n+1):
            visible=False
            if r<n:
                x,y,z=p+q*(r+.5)
                # A ray ending just before this edge reports only nearer surfaces.
                origin=Vector((x,y,0.))
                visible=all(tree.ray_cast(origin,direction,max(0.,-z-eps))[0] is None for tree in trees)
            if visible and start is None:
                start=r
            elif not visible and start is not None:
                aa=a+(b-a)*(start/n);bb=a+(b-a)*(r/n)
                parts.append([round(float(d),3)for d in (*aa,*bb)])
                start=None
    return dict(edges_considered=len(candidate),samples=samples,segments=parts)


def object_in_layer(name):
    obj=bpy.context.view_layer.objects.get(name)
    require(obj is not None,name+' missing from active view layer')
    return obj


def export(args):
    scene=bpy.context.scene
    path=Path(bpy.data.filepath)
    require(path.is_file(),'Open a saved project first')
    stamp=fingerprint(path)
    view=bpy.context.view_layer
    if args.frame is not None:
        scene.frame_set(args.frame)
    view.update()
    deps=bpy.context.evaluated_depsgraph_get()
    obj=object_in_layer(args.skin)
    require(obj.type=='MESH','Skin must be a mesh')
    key=obj.data.shape_keys
    posed={k.name:float(k.value)for k in list(key.key_blocks)[1:]if abs(k.value)>1.e-6} if key else {}
    cameras={}
    for name in args.camera:
        camera=object_in_layer(name).evaluated_get(deps)
        gate=Gate(camera,scene,args)
        control=Geo(obj,gate,True)
        evaluated=Geo(obj.evaluated_get(deps),gate)
        layers=dict(cage=lines(control,gate,args,'cage'),outline=lines(evaluated,gate,args,'outline'))
        require(layers['cage']['segments'] and layers['outline']['segments'],
                name+' has no usable lines in ROI')
        extra={}
        for item in args.outline:
            extra[item]=lines(Geo(object_in_layer(item).evaluated_get(deps),gate),gate,args,'outline',evaluated)
        cameras[name]=dict(**gate.settings,layers=layers,extra=extra)
        print(name, 'cage', len(layers['cage']['segments']), 'contour',
              len(layers['outline']['segments']), 'extra', sum(len(v['segments'])for v in extra.values()))
    require(fingerprint(path)==stamp,'Source file changed')
    return dict(source=path.name,sha256=stamp,sourceUnchanged=True,
                object=obj.name,frame=scene.frame_current,activeKeys=posed,
                activeModifiers=[m.name for m in obj.modifiers if m.show_viewport],
                viewportRenderDifferences=[m.name for m in obj.modifiers if m.show_viewport!=m.show_render],
                basisVertices=len(obj.data.vertices),evaluatedVertices=len(evaluated.vertices),
                origin='top-left',spacing=args.step,depthTolerance=args.depth_tolerance,
                cameras=cameras,
                scope=['Full gate, excludes render crop and compositor. ROI selects edges by bounding box.',
                       'Basis wires use undeformed positions and the object transform. Outlines use evaluated viewport geometry.',
                       'Visibility is sampled. Extra meshes are hidden by themselves and the skin, not by each other, hair, or alpha.',
                       'This is an inspection layer, not a matching percentage.'])


def main():
    args=read_options(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    data=export(args)
    args.out.parent.mkdir(exist_ok=True,parents=True)
    with args.out.open('x',encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    print('EXPORTED',args.out.name,args.out.stat().st_size)


if __name__=='__main__':
    main()

