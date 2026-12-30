"""Orthographic eye-surface visibility in Blender. Background only, no file edits."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def samples_for(eye, graph, angle, size):
    # Fixed world grid for the whole test. Ortho camera at (sin(a), -cos(a), 0).
    a = math.radians(angle)
    front = Vector((math.sin(a), -math.cos(a), 0))
    right = Vector((math.cos(a), math.sin(a), 0))
    up = Vector((0, 0, 1))
    ob = eye.evaluated_get(graph)
    vs = [ob.matrix_world @ v.co for v in ob.data.vertices]
    if not vs:
        raise ValueError('Empty eye mesh')
    def bounds(axis):
        coords = [p.dot(axis) for p in vs]
        return min(coords), max(coords)
    x0, x1 = bounds(right)
    z0, z1 = bounds(up)
    _, near = bounds(front)
    pitch = max(x1-x0, z1-z0) / size
    if pitch < 1e-10:
        raise ValueError('Degenerate projection')
    cols = math.ceil((x1-x0)/pitch)
    rows = math.ceil((z1-z0)/pitch)
    if min(cols, rows) < 3:
        raise ValueError('Projection too thin to test')
    origin = front*(near+pitch*size*4) + right*(x0+.5*pitch) + up*(z0+.5*pitch)
    return -front, [origin + right*(i*pitch) + up*(j*pitch)
                    for i in range(cols) for j in range(rows)], pitch


def run(args):
    sc = bpy.context.scene
    if len(args.eye) != len(set(args.eye)):
        raise ValueError('Duplicate eye name')
    eyes = [sc.objects[n] for n in args.eye]
    if any(o.type != 'MESH' or o.hide_render or not o.visible_get() for o in eyes):
        raise ValueError('Choose visible mesh eyes')
    keys = [sc.objects[n].data.shape_keys.key_blocks[args.key] for n in args.lid]
    start = [k.value for k in keys]
    angles = args.angle or [-35, 0, 35]
    report = dict(blender=bpy.app.version_string, source=bpy.data.filepath,
                  note='First opaque viewport hits. Counts cover visible eye geometry, not pupil color.',
                  frame=sc.frame_current, shape_objects=args.lid, shape_key=args.key if keys else None,
                  step_count=args.steps if keys else None, views=[], issues=[])
    tests = [i/args.steps for i in range(args.steps+1)] if keys else [None]
    try:
        for value in tests:
            for k in keys:
                k.value = value
            bpy.context.view_layer.update()
            if any(abs(k.value-value) > 1e-5 for k in keys):
                raise ValueError('Driven or limited key, unable to set the requested value')
            dg = bpy.context.evaluated_depsgraph_get()
            if value == tests[0]:
                grids = []
                for eye in eyes:
                    for a in angles:
                        d, rays, spacing = samples_for(eye, dg, a, args.grid)
                        row = dict(eye=eye.name, angle_deg=a, rays=len(rays),
                                   pitch_scene_units=spacing, visible=[])
                        grids.append((eye,d,rays,row))
                        report['views'].append(row)
            for eye,d,rays,row in grids:
                row['visible'].append(sum(sc.ray_cast(dg, p, d)[4] == eye for p in rays))
    finally:
        for k,v in zip(keys,start):
            k.value = v
        bpy.context.view_layer.update()
    for row in report['views']:
        label = f"{row['eye']} / {row['angle_deg']} deg"
        counts = row['visible']
        if counts[0] == 0:
            report['issues'].append(label + ' hidden at start')
        if keys and counts[-1]:
            report['issues'].append(label + ' exposed at full closure')
        if keys and any(y > x for x,y in zip(counts, counts[1:])):
            report['issues'].append(label + ' exposure increased during closure')
    report['values'] = tests
    report['result'] = 'REVIEW' if report['issues'] else 'PASS'
    return report


def main():
    if not bpy.app.background:
        raise RuntimeError('Background Blender only')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--eye', action='append', required=True)
    ap.add_argument('--lid', action='append', default=[])
    ap.add_argument('--key', default='Blink')
    ap.add_argument('--steps', type=int, default=4)
    ap.add_argument('--grid', type=int, default=60)
    ap.add_argument('--angle', action='append', type=float)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--strict', action='store_true')
    a = ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not (8 <= a.grid <= 512 and 1 <= a.steps <= 100):
        ap.error('Use grid 8 to 512 and steps 1 to 100')
    if a.out.exists():
        raise FileExistsError(a.out)
    data = run(a)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(data['result'], [(v['eye'],v['angle_deg'],v['visible']) for v in data['views']])
    if a.strict and data['issues']:
        raise RuntimeError(str(data['issues']))


if __name__ == '__main__':
    main()

