"""Test evaluated eyelid geometry and two eye surfaces in background Blender.

Use --steps N to sample a directly editable shape key from 0 to 1, or --frames
1:48:2,60 to read the existing timeline. The scene is never saved. Exit codes
with Blender --python-exit-code 3 are 0 pass, 2 intersections, 3 setup/error.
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


def read_frames(spec):
    """Comma-separated frames and inclusive ascending start:end[:step] ranges."""
    frames = {}
    for field in spec.split(','):
        nums = [int(x) for x in field.split(':')]
        if len(nums) == 1:
            frames[nums[0]] = None
        elif len(nums) in (2, 3):
            start, end = nums[:2]
            step = nums[2] if len(nums) == 3 else 1
            if end < start or step < 1:
                raise ValueError(f'Invalid frame range {field!r}')
            frames.update(dict.fromkeys(range(start, end + 1, step)))
        else:
            raise ValueError(f'Invalid frame list {field!r}')
    return list(frames)


class Mesh:
    """Triangulation evaluated after modifiers, with the original evaluated face IDs."""
    def __init__(self, obj, graph, mm):
        self.obj = obj.evaluated_get(graph)
        me = self.obj.data
        if not me.polygons:
            raise ValueError(f'{obj.name}: empty evaluated mesh')
        co = np.empty(3 * len(me.vertices), dtype='f')
        me.vertices.foreach_get('co', co)
        m = np.asarray(self.obj.matrix_world, dtype=float)
        if np.linalg.matrix_rank(m[:3, :3]) < 3:
            raise ValueError(f'{obj.name}: singular world transform')
        self.xyz = (co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]) * mm
        if not np.isfinite(self.xyz).all():
            raise ValueError(f'{obj.name}: invalid world coordinates')
        me.calc_loop_triangles()
        tris = me.loop_triangles
        self.tri = np.empty((len(tris), 3), dtype=np.int32)
        self.face = np.empty(len(tris), dtype=np.int32)
        tris.foreach_get('vertices', self.tri.ravel())
        tris.foreach_get('polygon_index', self.face)
        pts = self.xyz[self.tri]
        self.lo = pts.min(axis=1)
        self.hi = pts.max(axis=1)
        self.cache = {}

    def corners(self, i):
        if i not in self.cache:
            self.cache[i] = frozenset(self.obj.data.polygons[i].vertices[:])
        return self.cache[i]


class Patch:
    """Local BVH. Shifting to the eye centre reduces float error on translated rigs."""
    def __init__(self, mesh, center, mask=None):
        self.m = mesh
        ids = np.arange(len(mesh.tri)) if mask is None else np.flatnonzero(mask)
        if not len(ids):
            raise ValueError(f'{mesh.obj.name}: eye AABB plus margin contains no mesh triangles')
        self.ids = ids
        indices, inverse = np.unique(mesh.tri[ids].ravel(), return_inverse=True)
        self.tree = BVHTree.FromPolygons(
            (mesh.xyz[indices] - center).tolist(),
            inverse.reshape(-1, 3).tolist(), all_triangles=True)

    def check(self, other, cap):
        same = self is other
        a, b = self.m, other.m
        hits = {}
        for u, v in self.tree.overlap(other.tree):
            if same and u >= v:
                continue
            i, j = self.ids[u], other.ids[v]
            f, g = int(a.face[i]), int(b.face[j])
            if same and (f == g or not a.corners(f).isdisjoint(a.corners(g))):
                continue
            key = (min(f,g), max(f,g)) if same else (f,g)
            if key in hits:
                continue
            hits[key] = (i, j)
        examples = []
        for f, g in sorted(hits)[:cap]:
            i, j = hits[f, g]
            # This marker is the centre of the common triangle bounding box,
            # not the exact triangle-triangle contact point.
            xyz = (np.maximum(a.lo[i], b.lo[j]) + np.minimum(a.hi[i], b.hi[j])) * .5
            examples.append(dict(faces=[f,g], approx_world_mm=xyz.round(5).tolist()))
        return dict(count=len(hits), examples=examples)


def inspect_eye(skin, eye, margin, cap):
    lo, hi = eye.lo.min(0) - margin, eye.hi.max(0) + margin
    center = (lo + hi) * .5
    mask = ((skin.lo <= hi) & (skin.hi >= lo)).all(axis=1)
    face = Patch(skin, center, mask)
    iris = Patch(eye, center)
    checks = {
        'skin_self': face.check(face, cap),
        'skin_eye': face.check(iris, cap),
        'eye_self': iris.check(iris, cap),
    }
    return dict(eye=eye.obj.name, aabb_world_mm=[lo.round(5).tolist(),hi.round(5).tolist()],
                skin_triangles=len(face.ids), eye_triangles=len(iris.ids), **checks)


def run(args):
    start = time.perf_counter()
    sc = bpy.context.scene
    if len(args.eye) != 2 or len(set([args.skin, *args.eye])) != 3:
        raise ValueError('Provide two distinct --eye objects and one separate --skin')
    if not math.isfinite(args.margin_mm) or args.margin_mm < 0 or args.examples < 0:
        raise ValueError('Use a non-negative, finite margin and example count')
    if args.steps is not None and args.steps < 1:
        raise ValueError('Use --steps >= 1')
    skin = sc.objects[args.skin]
    eyes = [sc.objects[name] for name in args.eye]
    controller = sc.objects[args.control or args.skin]
    for obj in [skin, *eyes, controller]:
        if obj.type != 'MESH' or obj.name not in bpy.context.view_layer.objects:
            raise ValueError(f'{obj.name}: expected a mesh in the current view layer')
    keys = controller.data.shape_keys
    key = keys.key_blocks.get(args.key) if keys else None
    if key is None or key == keys.reference_key or key.mute:
        raise ValueError(f'{controller.name}: missing, muted or reference key {args.key}')
    if controller.show_only_shape_key or not keys.use_relative:
        raise ValueError('Expected unpinned relative shape keys')
    mm = float(sc.unit_settings.scale_length) * 1000
    if not math.isfinite(mm) or mm <= 0:
        raise ValueError('Invalid scale_length')
    old = (sc.frame_current, sc.frame_subframe, key.value)
    timeline = args.frames is not None
    levels = read_frames(args.frames) if timeline else np.linspace(0., 1., (args.steps or 10)+1)
    report = dict(
        source=bpy.data.filepath, blender=bpy.app.version_string,
        mode='frames' if timeline else 'steps', skin=skin.name, control=controller.name,
        key=key.name, eyes=args.eye, margin_mm=args.margin_mm, mm_per_blender_unit=mm,
        notes=[
            'All coordinates are in world mm. Example positions approximate the contact region.',
            'Distinct evaluated polygon pairs per eye. Self tests skip polygons sharing any vertex.',
            'Local skin triangles have bounding boxes meeting the expanded eye AABB. The two regions may overlap.',
            'Only evaluated geometry is tested. No visibility, material, topology completeness or clearance assertion.',
        ],
        samples=[], issues=[])
    try:
        for value in levels:
            if timeline:
                sc.frame_set(value)
            else:
                key.value = float(value)
            bpy.context.view_layer.update()
            graph = bpy.context.evaluated_depsgraph_get()
            weight = float(controller.evaluated_get(graph).data.shape_keys.key_blocks[key.name].value)
            if not math.isfinite(weight) or (not timeline and abs(weight - value) > 1e-5):
                raise ValueError('Blink weight is limited or driven. Use --frames on an animated file.')
            row = dict(frame=sc.frame_current, subframe=round(sc.frame_subframe,6),
                       weight=round(weight,6), eyes=[])
            head = Mesh(skin, graph, mm)
            for eye in eyes:
                stats = inspect_eye(head, Mesh(eye, graph, mm), args.margin_mm, args.examples)
                row['eyes'].append(stats)
                for name in ('skin_self','skin_eye','eye_self'):
                    count = stats[name]['count']
                    if count:
                        report['issues'].append(dict(frame=row['frame'], weight=row['weight'],
                                                     eye=eye.name, test=name, pairs=count))
            report['samples'].append(row)
    finally:
        if timeline:
            sc.frame_set(old[0], subframe=old[1])
        else:
            key.value = old[2]
        bpy.context.view_layer.update()
    report['result'] = 'FAIL' if report['issues'] else 'PASS'
    report['seconds'] = round(time.perf_counter() - start, 3)
    return report


def main():
    if not bpy.app.background:
        raise RuntimeError('Run in background Blender')
    parser = Parser(description=__doc__)
    parser.add_argument('--skin', required=True)
    parser.add_argument('--control', help='Mesh with the blink shape key. Defaults to --skin')
    parser.add_argument('--key', default='Blink')
    parser.add_argument('--eye', action='append', required=True)
    parser.add_argument('--margin-mm', type=float, default=10)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--steps', type=int, help='N equal intervals, N+1 samples, default 10')
    group.add_argument('--frames', help='Timeline frame numbers and inclusive ranges, e.g. 1:20:2,35')
    parser.add_argument('--examples', type=int, default=8)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    if args.out.suffix.lower() != '.json':
        raise ValueError('--out must be a new .json file')
    if args.out.exists():
        raise FileExistsError(args.out)
    report = run(args)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open('x',encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write('\n')
    print('LID_GEOMETRY',report['result'],'samples',len(report['samples']),
          'issues',len(report['issues']),'seconds',report['seconds'],flush=True)
    for issue in report['issues'][:8]:
        print(issue,flush=True)
    if report['issues']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()

