"""Blender 4.5 background-only static coverage test. No edits are saved to the input."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np


def args():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("blend", type=Path)
    cli.add_argument("--skin", required=True, help="Exact name of the continuous body object")
    cli.add_argument("--wear", nargs="+", default=[], help="Exact names of this LOD's covering meshes")
    cli.add_argument("--sole", nargs="+", default=[], help="Include these boots in coverage and test ground contact")
    cli.add_argument("--box-mm", type=float, nargs=6, required=True, metavar=("X0", "X1", "Y0", "Y1", "Z0", "Z1"))
    cli.add_argument("--mirror-x", action="store_true", help="Use abs(world X) when selecting samples")
    cli.add_argument("--ground-mm", type=float, default=0.0)
    cli.add_argument("--out", type=Path, required=True, help="New JSON path")
    cli.add_argument("--strict", action="store_true", help="Raise after saving a REVIEW result")
    opt = cli.parse_args(sys.argv[sys.argv.index("--") + 1:])
    names = [opt.skin, *opt.wear, *opt.sole]
    if len(names) < 2 or len(set(names)) != len(names):
        cli.error("Supply a skin and at least one garment or boot. Do not repeat names.")
    if opt.out.exists() or opt.out.suffix.lower() != ".json":
        cli.error("Choose an unused .json path.")
    bounds = np.asarray(opt.box_mm).reshape(3, 2)
    if not np.isfinite(bounds).all() or not np.isfinite(opt.ground_mm) or np.any(bounds[:, 0] >= bounds[:, 1]):
        cli.error("Use finite, increasing bounds.")
    if opt.mirror_x and bounds[0, 0] < 0:
        cli.error("With --mirror-x, set X0 >= 0.")
    return opt, names, bounds


def mesh(obj, depsgraph, mm):
    ev = obj.evaluated_get(depsgraph)
    data = ev.to_mesh()
    try:
        data.calc_loop_triangles()
        p = np.array([ev.matrix_world @ v.co for v in data.vertices], dtype=float) * mm
        f = np.array([tri.vertices[:] for tri in data.loop_triangles], dtype=int)
        if not len(f) or not np.isfinite(p).all():
            raise ValueError(f"Empty or non-finite mesh: {obj.name}")
        return p, f, BVHTree.FromPolygons(p.tolist(), f.tolist(), all_triangles=True)
    finally:
        ev.to_mesh_clear()


def coverage(skin, cloth, bounds, mirror, down):
    p, f, body = skin
    tri = p[f]
    cen = tri.mean(axis=1)
    probes = np.concatenate([cen] + [.8 * tri[:, j] + .2 * cen for j in range(3)])
    coords = probes.copy()
    if mirror:
        coords[:, 0] = abs(coords[:, 0])
    probes = probes[np.all((coords >= bounds[:, 0]) & (coords <= bounds[:, 1]), axis=1)]
    if not len(probes) or (mirror and not (min(probes[:, 0]) < 0 < max(probes[:, 0]))):
        raise ValueError("Sample region is empty or misses one requested side. Recheck units and bounds.")
    directions = [Vector((math.cos(k * math.pi/6), math.sin(k * math.pi/6), dz)).normalized()
                  for k in range(12) for dz in (-.18, .18)]
    if down:
        directions.append(Vector((0, 0, -1)))
    # Cast to the full scene extent, including a tall boot's sole seen from the cuff.
    scene = np.concatenate([p] + [v[0] for v in cloth])
    distance = float(np.linalg.norm(np.ptp(scene, axis=0))) + 1.0
    misses = blocked = 0
    examples = []
    for pt in probes:
        point = Vector(pt)
        for d in directions:
            # Start just beyond the sampled face. Only an occluder in front of the
            # next body surface is evidence of cloth coverage along this ray.
            stop = body.ray_cast(point + d * .04, d, distance)[3]
            limit = distance if stop is None else stop + .04
            if any(tree.ray_cast(point, d, limit)[0] is not None for _, _, tree in cloth):
                continue
            if stop is not None:
                blocked += 1
                continue
            misses += 1
            if len(examples) < 10:
                examples.append(dict(world_mm=np.round(pt, 3).tolist(), direction=list(d)))
    total = len(probes) * len(directions)
    return dict(samples=len(probes), rays=total, ray_length_mm=distance, garment_hits=total-blocked-misses,
                body_occluded=blocked, exposed_candidates=misses, examples=examples)


def main():
    if not bpy.app.background:
        raise RuntimeError("Use a new Blender background process.")
    opt, names, bounds = args()
    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    layer = bpy.context.view_layer
    for name in names:
        ob = layer.objects.get(name)
        if not ob or ob.type != "MESH":
            raise ValueError(f"Missing, excluded or non-mesh object: {name}")
        # Explicit object selection lets a hidden game variant be evaluated separately.
        for col in ob.users_collection:
            if col.name in layer.layer_collection.children:
                layer.layer_collection.children[col.name].hide_viewport = False
        ob.hide_viewport = False
        ob.hide_set(False)
    layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    meshes = {}
    for name in names:
        ob = layer.objects[name]
        if not ob.visible_get():
            raise ValueError(f"Object still disabled in this view layer: {name}")
        meshes[name] = mesh(ob, graph, scene.unit_settings.scale_length * 1000)
    report = dict(source=str(opt.blend.resolve()), frame=scene.frame_current, skin=opt.skin,
                  box_mm=opt.box_mm, mirror_x=opt.mirror_x, ground_mm=opt.ground_mm,
                  triangles={k: len(v[1]) for k, v in meshes.items()}, overlaps=[], sole_checks={})
    checks = report["sole_checks"]
    for i, name in enumerate(names):
        p, _, tree = meshes[name]
        for other in names[:i]:
            hits = tree.overlap(meshes[other][2])
            if hits:
                report["overlaps"].append(dict(pair=[name, other], count=len(hits), triangle_pairs=hits[:5]))
        if name in opt.sole:
            zmin = float(np.min(p[:, 2]))
            ground = p[np.abs(p[:, 2] - opt.ground_mm) <= .1]
            checks[name] = dict(min_z_mm=zmin, on_ground=abs(zmin-opt.ground_mm) <= .1,
                                contact_vertices=len(ground),
                                contact_span_xy_mm=np.ptp(ground[:, :2], axis=0).tolist() if len(ground) else [])
    report["coverage"] = coverage(meshes[opt.skin], list(meshes.values())[1:], bounds, opt.mirror_x, bool(opt.sole))
    view = report["coverage"]
    review = (report["overlaps"] or view["exposed_candidates"] or not view["garment_hits"]
              or any(not x["on_ground"] for x in checks.values()))
    report["status"] = "REVIEW" if review else "PASS"
    opt.out.parent.mkdir(parents=True, exist_ok=True)
    with opt.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(report["status"], opt.out, report["coverage"]["rays"], "rays")
    if review and opt.strict:
        raise RuntimeError(f"Review the reported geometry or sampling region: {opt.out}")


if __name__ == "__main__":
    main()

