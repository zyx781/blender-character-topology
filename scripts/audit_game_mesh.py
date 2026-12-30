"""Blender 4.5 background-only preflight for selected mesh objects at the saved frame.
--collection is repeatable. @root selects only objects linked directly to the scene.
Reports evaluated viewport geometry (realize geometry-node instances before checking).
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("blend", type=Path)
    p.add_argument("--collection", action="append", required=True, help="Exact name, or @root")
    p.add_argument("--recursive", action="store_true", help="Include descendants of named collections")
    p.add_argument("--max-tris", type=int, default=20000)
    p.add_argument("--max-materials", type=int, default=3)
    p.add_argument("--uv", help="Required UV map name, default is the first map (UV0)")
    p.add_argument("--ground-mm", type=float, default=0.)
    p.add_argument("--tolerance-mm", type=float, default=.1)
    p.add_argument("--out", required=True, type=Path, help="New JSON report")
    p.add_argument("--strict", action="store_true", help="Raise after writing a REVIEW report")
    opt = p.parse_args(argv)
    if opt.max_tris < 1 or opt.max_materials < 1:
        p.error("Budgets must be positive.")
    if not np.isfinite([opt.ground_mm, opt.tolerance_mm]).all() or opt.tolerance_mm < 0:
        p.error("Use finite ground and nonnegative tolerance values.")
    if opt.out.exists() or opt.out.suffix.lower() != ".json":
        p.error("Choose an unused .json output path.")
    return opt


def select(scene, opt):
    root = scene.collection
    groups, objects, active = {}, {}, set()
    for label in dict.fromkeys(opt.collection):
        choices = [root] if label == "@root" else [c for c in root.children_recursive if c.name == label]
        if len(choices) != 1:
            raise ValueError(f"Expected one collection named {label!r} in scene {scene.name!r}, found {len(choices)}")
        col = choices[0]
        collections = [col]
        if opt.recursive and col != root:
            collections.extend(col.children_recursive)
        selected = {o for c in collections for o in c.objects if o.type == 'MESH'}
        if not selected:
            raise ValueError(f"No mesh objects in selection {label!r}")
        active.update(c for c in collections if any(o in selected for o in c.objects))
        groups[label] = sorted(o.name_full for o in selected)
        objects.update({o.as_pointer(): o for o in selected})
    # Activate only paths leading to requested collections. Do not rely on current
    # selection, render flags, or the visibility of other detail levels.
    layer = bpy.context.view_layer
    def show(node):
        c = node.collection
        if c not in active and not active.intersection(c.children_recursive):
            return
        if c != root:
            if node.exclude:
                node.exclude = False
            if c.hide_viewport:
                c.hide_viewport = False
            node.hide_viewport = False
        for child in node.children:
            show(child)
    show(layer.layer_collection)
    layer.update()
    for o in objects.values():
        if o.hide_viewport:
            o.hide_viewport = False
        if o.hide_get(view_layer=layer):
            o.hide_set(False, view_layer=layer)
    layer.update()
    hidden = [o.name_full for o in objects.values() if not o.visible_get(view_layer=layer)]
    if hidden:
        raise ValueError(f"Cannot evaluate hidden objects {hidden!r}")
    return groups, sorted(objects.values(), key=lambda o: o.name_full)


def uv_info(mesh, requested):
    layers = mesh.uv_layers
    uv = layers.get(requested) if requested is not None else (layers[0] if len(layers) else None)
    info = dict(layers=[u.name for u in layers], checked=uv.name if uv else None,
                missing=uv is None, zero_area_triangles=0, nonfinite_triangles=0)
    if uv is None:
        return info
    coords = np.empty(2 * len(mesh.loops), dtype=np.float32)
    uv.data.foreach_get("uv", coords)
    faces = np.array([t.loops[:] for t in mesh.loop_triangles], dtype=np.int32)
    tri = coords.reshape(-1, 2).astype(float)[faces]
    finite = np.isfinite(tri).all(axis=(1, 2))
    info["nonfinite_triangles"] = int((~finite).sum())
    a, b, c = tri[finite].transpose(1, 0, 2)
    x, y = b - a, c - a
    area = .5 * np.abs(x[:, 0] * y[:, 1] - x[:, 1] * y[:, 0])
    info["zero_area_triangles"] = int((area <= 1e-12).sum())
    return info


def slot_info(ev, m):
    count = Counter(m.polygons[t.polygon_index].material_index for t in m.loop_triangles)
    slots, missing = [], 0
    for index in range(max(len(m.materials), max(count) + 1)):
        exists = index < len(m.materials)
        material = m.materials[index] if exists else None
        if index < len(ev.material_slots) and ev.material_slots[index].link == 'OBJECT':
            material = ev.material_slots[index].material
        if material is None:
            missing += count[index]
        if exists:
            slots.append(dict(index=index, material=material.name_full if material else None,
                              triangles=count[index]))
    return slots, missing


def bounds(lower, upper, opt):
    gap = float(lower[2] - opt.ground_mm)
    return dict(min_mm=lower.tolist(), max_mm=upper.tolist(), size_mm=(upper-lower).tolist(),
                ground_delta_mm=gap, on_ground=abs(gap) <= opt.tolerance_mm)


def inspect(obj, graph, mm, opt):
    ev = obj.evaluated_get(graph)
    mesh = ev.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
    try:
        mesh.calc_loop_triangles()
        if not len(mesh.loop_triangles):
            raise ValueError(f"No evaluated triangles: {obj.name_full}")
        world = np.asarray(ev.matrix_world)
        co = np.asarray([v.co[:] for v in mesh.vertices])
        points = (co @ world[:3, :3].T + world[:3, 3]) * mm
        if not np.isfinite(points).all():
            raise ValueError(f"Non-finite geometry: {obj.name_full}")
        slots, unassigned = slot_info(ev, mesh)
        occupied = [s for s in slots if s["triangles"] and s["material"]]
        local = np.asarray(ev.matrix_basis)
        return dict(name=obj.name_full, triangles=len(mesh.loop_triangles),
                    slots=slots, occupied_slots=len(occupied),
                    used_materials=sorted({s["material"] for s in occupied}),
                    unassigned_triangles=unassigned, uv=uv_info(mesh, opt.uv),
                    local_transform_applied=bool(np.allclose(local, np.eye(4), atol=1e-6, rtol=0)),
                    matrix_basis=local.tolist(), world=bounds(points.min(0), points.max(0), opt))
    finally:
        ev.to_mesh_clear()


def audit(opt):
    if not bpy.app.background:
        raise RuntimeError("Use a fresh Blender background process.")
    scene = bpy.context.scene
    groups, objects = select(scene, opt)
    graph = bpy.context.evaluated_depsgraph_get()
    mm = 1000 * scene.unit_settings.scale_length
    rows = [inspect(o, graph, mm, opt) for o in objects]
    mats = sorted({mat for r in rows for mat in r["used_materials"]})
    bbox = bounds(np.min([r["world"]["min_mm"] for r in rows], axis=0),
                  np.max([r["world"]["max_mm"] for r in rows], axis=0), opt)
    totals = dict(objects=len(rows), triangles=sum(r["triangles"] for r in rows),
                  slots=sum(len(r["slots"]) for r in rows),
                  occupied_slots=sum(r["occupied_slots"] for r in rows),
                  unique_materials=len(mats), materials=mats,
                  unassigned_triangles=sum(r["unassigned_triangles"] for r in rows),
                  missing_uv=[r["name"] for r in rows if r["uv"]["missing"]],
                  zero_area_uv_triangles=sum(r["uv"]["zero_area_triangles"] for r in rows),
                  nonfinite_uv_triangles=sum(r["uv"]["nonfinite_triangles"] for r in rows),
                  unapplied_transforms=[r["name"] for r in rows if not r["local_transform_applied"]],
                  world=bbox)
    checks = dict(triangles=totals["triangles"] <= opt.max_tris,
                  material_count=1 <= len(mats) <= opt.max_materials,
                  material_assignment=totals["unassigned_triangles"] == 0,
                  uv_present=not totals["missing_uv"],
                  uv_area=not (totals["zero_area_uv_triangles"] or totals["nonfinite_uv_triangles"])
                          if any(not r["uv"]["missing"] for r in rows) else None,
                  applied_transforms=not totals["unapplied_transforms"], on_ground=bbox["on_ground"])
    return dict(status="PASS" if all(checks.values()) else "REVIEW",
                source=str(opt.blend.resolve()), scene=scene.name, frame=scene.frame_current,
                blender=bpy.app.version_string, mm_per_unit=mm,
                limits=dict(triangles=opt.max_tris, material_range=[1, opt.max_materials],
                            ground_mm=opt.ground_mm, tolerance_mm=opt.tolerance_mm, uv=opt.uv or "UV0"),
                checks=checks, totals=totals, collections=groups, objects=rows)


def main():
    if not bpy.app.background:
        raise RuntimeError("Use a fresh Blender background process.")
    opt = parse(sys.argv[sys.argv.index("--")+1:])
    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()), load_ui=False, use_scripts=False)
    report = audit(opt)
    opt.out.parent.mkdir(parents=True, exist_ok=True)
    with opt.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(report["status"], report["totals"]["triangles"], "triangles", report["checks"], opt.out)
    if opt.strict and report["status"] != "PASS":
        raise RuntimeError(f"Review game mesh report: {opt.out}")


if __name__ == "__main__":
    main()

