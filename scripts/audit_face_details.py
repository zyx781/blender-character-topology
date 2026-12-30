"""Measure evaluated face details against the nearest evaluated skin triangle.

Run in background Blender. With --python-exit-code 3 the status is 0 for PASS,
2 for distance over limit and 3 for invalid input or execution errors.
"""
import argparse
import json
import math
from pathlib import Path
import sys
import time

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def points_mm(obj, me, scale):
    if not me or not len(me.vertices):
        raise ValueError(f'{obj.name}: empty evaluated geometry')
    co = np.empty(3 * len(me.vertices), dtype=np.float32)
    me.vertices.foreach_get('co', co)
    transform = np.array(obj.matrix_world, dtype=float)
    xyz = (co.reshape(-1,3) @ transform[:3,:3].T + transform[:3,3]) * scale
    if not np.isfinite(xyz).all():
        raise ValueError(f'{obj.name}: non-finite evaluated geometry')
    return xyz


def details_mm(source, graph, scale):
    obj = source.evaluated_get(graph)
    if obj.type == 'MESH':
        return points_mm(obj, obj.data, scale)
    mesh = obj.to_mesh()
    try:
        return points_mm(obj, mesh, scale)
    finally:
        obj.to_mesh_clear()


def skin_bvh(skin, graph, scale, origin):
    ob = skin.evaluated_get(graph)
    me = ob.data
    xyz = points_mm(ob, me, scale) - origin
    me.calc_loop_triangles()
    tris = me.loop_triangles
    if not len(tris):
        raise ValueError('No triangles in evaluated skin')
    indices = np.empty((len(tris),3), dtype=np.int32)
    faces = np.empty(len(tris), dtype=np.int32)
    tris.foreach_get('vertices', indices.ravel())
    tris.foreach_get('polygon_index', faces)
    tree = BVHTree.FromPolygons(xyz.tolist(),indices.tolist(),all_triangles=True)
    return tree, faces


def measure(name, xyz, origin, tree, faces, limit):
    distances = np.empty(len(xyz))
    worst = None
    peak = -1.
    for index, p in enumerate(xyz - origin):
        near, _, tri, distance = tree.find_nearest(p)
        if tri is None or not math.isfinite(distance):
            raise ValueError(f'No valid skin surface near {name} vertex {index}')
        distances[index] = distance
        if distance > peak:
            peak = distance
            worst = dict(object=name, vertex=index, distance_mm=peak,
                         world_mm=xyz[index].round(6).tolist(),
                         skin_face=int(faces[tri]), skin_triangle=int(tri),
                         nearest_world_mm=(np.array(near)+origin).round(6).tolist())
    return dict(object=name, vertices=len(xyz), over_limit=int((distances>limit).sum()),
                min_mm=float(distances.min()), p95_mm=float(np.percentile(distances,95)),
                max_mm=peak, worst=worst)


def run(args):
    start = time.perf_counter()
    if args.steps < 1 or not math.isfinite(args.max_mm) or args.max_mm < 0:
        raise ValueError('Expected --steps >= 1 and --max-mm >= 0')
    sc = bpy.context.scene
    skin = sc.objects[args.skin]
    view = bpy.context.view_layer
    if skin.type!='MESH' or skin.name not in view.objects:
        raise ValueError('Choose a skin mesh in the current view layer')
    keys = skin.data.shape_keys
    key = keys.key_blocks.get(args.key) if keys else None
    if key is None or key == keys.reference_key or key.mute or not keys.use_relative or skin.show_only_shape_key:
        raise ValueError('Choose an active unpinned relative shape key on the skin')
    pool = [o for o in view.objects if o != skin and o.type in ('MESH','CURVE','SURFACE','FONT')]
    for prefix in args.prefix:
        if not prefix.strip() or not any(o.name.startswith(prefix) for o in pool):
            raise ValueError(f'No face detail geometry for prefix {prefix!r}')
    objects = sorted((o for o in pool if o.name.startswith(tuple(args.prefix))),key=lambda o:o.name)
    scale = 1000 * float(sc.unit_settings.scale_length)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError('Invalid scene scale')
    report = dict(
        source=bpy.data.filepath, blender=bpy.app.version_string, frame=sc.frame_current,
        skin=skin.name, key=args.key, prefixes=args.prefix, objects=[o.name for o in objects],
        steps=args.steps, limit_mm=args.max_mm, mm_per_blender_unit=scale,
        notes=[
            'Unsigned closest distance to an evaluated skin triangle in world millimetres.',
            'Indices refer to evaluated geometry. Counts accumulate evaluated vertex samples across weights.',
            'Surface proximity alone cannot prove outward placement, tangential attachment or invisibility of clipping.'
        ], samples=[], over_limit=0, vertex_samples=0)
    old = key.value
    try:
        for i in range(args.steps+1):
            t = i / args.steps
            key.value=t
            view.update()
            graph = bpy.context.evaluated_depsgraph_get()
            actual = float(skin.evaluated_get(graph).data.shape_keys.key_blocks[key.name].value)
            if not math.isfinite(actual) or abs(actual-t) > 1e-5:
                raise ValueError(f'Cannot set {args.key} to {t:g}. Check drivers or slider limits')
            geometry = [(o.name,details_mm(o,graph,scale)) for o in objects]
            # The BVH uses floats. A nearby origin preserves small surface distances on translated rigs.
            origin = np.concatenate([v for _,v in geometry]).mean(axis=0)
            tree, faces = skin_bvh(skin,graph,scale,origin)
            stats = [measure(name,v,origin,tree,faces,args.max_mm) for name,v in geometry]
            maximum = max(stats,key=lambda item:item['max_mm'])
            count = sum(item['over_limit'] for item in stats)
            total = sum(item['vertices'] for item in stats)
            row = dict(weight=actual, requested=t, max_mm=maximum['max_mm'], vertices=total,
                       over_limit=count, worst=maximum['worst'], details=stats)
            report['samples'].append(row)
            report['over_limit'] += count
            report['vertex_samples'] += total
    finally:
        key.value=old
        view.update()
    top = max(report['samples'],key=lambda item:item['max_mm'])
    report['max_mm']=top['max_mm']
    report['worst']=dict(weight=top['weight'], **top['worst'])
    report['result']='FAIL' if report['over_limit'] else 'PASS'
    report['seconds']=round(time.perf_counter()-start,3)
    return report


def main():
    if not bpy.app.background:
        raise RuntimeError('Run in background Blender only')
    parser = Parser(description=__doc__)
    parser.add_argument('--skin', required=True)
    parser.add_argument('--key',default='Blink')
    parser.add_argument('--prefix',action='append',required=True)
    parser.add_argument('--steps',type=int,default=10)
    parser.add_argument('--max-mm',type=float,required=True)
    parser.add_argument('--out',required=True,type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    if args.out.suffix.lower()!='.json':
        raise ValueError('--out must be a new JSON file')
    if args.out.exists():
        raise FileExistsError(args.out)
    data=run(args)
    args.out.parent.mkdir(exist_ok=True,parents=True)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(data,f,indent=2,ensure_ascii=False,allow_nan=False)
        f.write('\n')
    print('FACE_DETAILS',data['result'],'duration',data['seconds'],'vertices',data['vertex_samples'],
          'over_limit',data['over_limit'],'worst',data['worst'],flush=True)
    if data['over_limit']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()

