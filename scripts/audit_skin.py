"""Read-only Blender connectivity checks. Run in a separate background process."""
import argparse
import json
import math
from pathlib import Path
import re
import sys
from collections import Counter

import bpy
import bmesh
from mathutils import kdtree
from mathutils.bvhtree import BVHTree


def components(adjacency):
    seen = set()
    groups = []
    for start in adjacency:
        if start in seen:
            continue
        q = [start]
        seen.add(start)
        total = 0
        while q:
            v = q.pop()
            total += 1
            for nxt in adjacency[v]:
                if nxt not in seen:
                    q.append(nxt)
                    seen.add(nxt)
        groups.append(total)
    return sorted(groups, reverse=True)


def inspect(mesh, matrix):
    bm = bmesh.new()
    # Copy only geometry. Some evaluated meshes carry transient custom data
    # layers that can crash BMesh.from_mesh on Blender 4.5 after reloading.
    raw = bpy.data.meshes.new('Temporary geometry inspection')
    try:
        raw.from_pydata([v.co[:] for v in mesh.vertices], [e.vertices[:] for e in mesh.edges],
                        [f.vertices[:] for f in mesh.polygons])
        raw.update()
        bm.from_mesh(raw)
    finally:
        bpy.data.meshes.remove(raw)
    bm.transform(matrix)
    bm.normal_update()
    bm.verts.index_update()
    bm.faces.index_update()
    bm.edges.index_update()
    xyz = [v.co.copy() for v in bm.verts]
    if not xyz or not bm.faces or any(not math.isfinite(x) for v in xyz for x in v):
        bm.free()
        return {"invalid_geometry": True, "islands": 0, "faults": ["empty or non-finite surface"]}
    diagonal = math.sqrt(sum((max(c)-min(c))**2 for c in zip(*xyz)))
    tol = max(1e-12, diagonal*1e-7)
    tree = kdtree.KDTree(len(xyz))
    for i, co in enumerate(xyz):
        tree.insert(co, i)
    tree.balance()
    near = sum(1 for i, co in enumerate(xyz) for _, j, _ in tree.find_range(co, tol) if j < i)
    edges = {f.index: [] for f in bm.faces}
    rim = {}
    for e in bm.edges:
        if e.is_boundary:
            a, b = [v.index for v in e.verts]
            rim.setdefault(a, []).append(b)
            rim.setdefault(b, []).append(a)
        for f in e.link_faces:
            edges[f.index].extend(g.index for g in e.link_faces if g != f)
    parts = components(edges)
    loops = components(rim)
    # A welded vertex or a loose edge cannot fake a shared surface.
    defects = dict(
        loose_verts=sum(not v.link_faces for v in bm.verts),
        loose_edges=sum(e.is_wire for e in bm.edges),
        edges_with_extra_faces=sum(len(e.link_faces)>2 for e in bm.edges),
        split_vertex_fans=sum(not v.is_manifold for v in bm.verts),
        inconsistent_winding=sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
        collapsed_faces=sum(f.calc_area() <= tol**2 for f in bm.faces),
        collapsed_edges=sum(e.calc_length() <= tol for e in bm.edges),
        broken_boundary=sum(len(ns)!=2 for ns in rim.values()),
        coincident_vertices=near,
    )
    faces = [tuple(v.index for v in f.verts) for f in bm.faces]
    # Broad geometric screen; for concave polygons verify flagged pairs in edit mode.
    bvh = BVHTree.FromPolygons(xyz, faces, all_triangles=False)
    collisions = sorted({(a,b) for a,b in bvh.overlap(bvh) if a < b and set(faces[a]).isdisjoint(faces[b])})
    defects['nonadjacent_overlaps'] = len(collisions)
    faults = [k for k, count in defects.items() if count]
    if len(parts) != 1:
        faults.append('disconnected face islands')
    answer = dict(vertices=len(bm.verts), faces=len(bm.faces), edges=len(bm.edges),
                  islands=len(parts), faces_per_island=parts[:16], boundary_loop_sizes=loops,
                  polygon_sizes=dict(Counter(len(f) for f in faces)), tolerance=tol,
                  overlap_example_face_ids=collisions[:12], faults=faults, **defects)
    bm.free()
    return answer


def check(objs, loops):
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    rows, failures = [], []
    if len(objs) != 1:
        failures.append('expected exactly one skin object, got '+str(len(objs)))
    for ob in sorted(objs, key=lambda o:o.name):
        row = dict(name=ob.name, modifiers=[m.type for m in ob.modifiers if m.show_viewport])
        row['base'] = inspect(ob.data, ob.matrix_world)
        ev = ob.evaluated_get(deps)
        try:
            row['evaluated'] = inspect(ev.to_mesh(), ev.matrix_world)
        finally:
            ev.to_mesh_clear()
        for stage in ('base','evaluated'):
            data = row[stage]
            faults = data['faults']
            if len(data.get('boundary_loop_sizes', [])) != loops:
                faults.append('unexpected open boundary count')
            if faults:
                failures.append(ob.name+' '+stage+': '+', '.join(faults))
        rows.append(row)
    return dict(result='FAIL' if failures else 'PASS', objects=len(rows),
                base_islands=sum(r['base']['islands'] for r in rows),
                evaluated_islands=sum(r['evaluated']['islands'] for r in rows),
                expected_open_loops=loops, failures=failures, meshes=rows)


def require_hm08(chosen, report):
    """Add provenance checks to a standard skin report; never infer authoring history from geometry."""
    # Only topology-preserving deformation and the standard smooth preview are expected.
    unsafe = [(o.name, m.type) for o in chosen for m in o.modifiers
              if m.type not in {'SUBSURF','ARMATURE','CORRECTIVE_SMOOTH','LATTICE','SMOOTH',
                                'SMOOTH_CORRECTIVE','LAPLACIANSMOOTH','MESH_DEFORM','SURFACE_DEFORM',
                                'SIMPLE_DEFORM','CAST','SHRINKWRAP','DISPLACE'}]
    if unsafe:
        report['failures'].append('Unexpected modifiers on strict HM08 skin: '+str(unsafe))
        report['result']='FAIL'
    if __package__:
        from .hm08 import same_topology
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from hm08 import same_topology
    report['original_HM08_connectivity'] = len(chosen)==1 and same_topology(chosen[0].data)
    if not report['original_HM08_connectivity']:
        report['failures'].append('Base face cycles or vertex IDs differ from HM08')
        report['result']='FAIL'
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('blend', type=Path)
    ap.add_argument('--skin', required=True, help='Full-match regex for ALL skin objects in scope')
    ap.add_argument('--loops', type=int, default=0, help='Intentional boundary loops (0 for closed skin)')
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--frame', type=int)
    ap.add_argument('--test-curls', action='store_true', help='Also test both starter finger keys at five values')
    ap.add_argument('--hm08', action='store_true', help='Require the original HM08 skin face cycles and vertex IDs')
    ap.add_argument('--strict', action='store_true', help='Fail the process after writing a failing report')
    opts = ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:])
    if opts.out.suffix.lower() != '.json' or opts.out.exists():
        ap.error('Choose a new .json output file')
    exp = re.compile(opts.skin)
    bpy.ops.wm.open_mainfile(filepath=str(opts.blend.resolve()), use_scripts=False, load_ui=False)
    sc = bpy.context.scene
    if opts.frame is not None:
        sc.frame_set(opts.frame)
    meshes = [o for o in sc.objects if o.type=='MESH']
    chosen = [o for o in meshes if exp.fullmatch(o.name)]
    report = check(chosen, opts.loops)
    if opts.hm08:
        require_hm08(chosen,report)
    if opts.test_curls:
        if len(chosen)!=1 or chosen[0].data.shape_keys is None:
            ap.error('Curl tests require one skin with Curl.R and Curl.L')
        keys = chosen[0].data.shape_keys.key_blocks
        if any(n not in keys for n in ('Curl.R','Curl.L')):
            ap.error('Missing starter shape keys')
        pair = [keys['Curl.R'], keys['Curl.L']]
        values = [key.value for key in pair]
        report['curl_checks'] = []
        try:
            for target in (0., .25, .50, .75, 1.):
                for key in pair:
                    key.value=target
                current=check(chosen,opts.loops)
                result=current['meshes'][0]['evaluated']
                report['curl_checks'].append(dict(both=target, result=current['result'], evaluated=result))
                if current['failures']:
                    report['failures'].append('Curl '+str(target)+': '+str(current['failures']))
                    report['result']='FAIL'
        finally:
            for key,value in zip(pair,values):
                key.value=value
    report.update(file=opts.blend.name, blender=bpy.app.version_string, frame=sc.frame_current,
                  selector=opts.skin, untested_mesh_objects=[o.name for o in meshes if o not in chosen])
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    with opts.out.open('x',encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(report['result'], 'objects',report['objects'],'base islands',report['base_islands'],
          'evaluated islands',report['evaluated_islands'], 'issues',len(report['failures']),flush=True)
    if opts.strict and report['failures']:
        raise RuntimeError('Continuity test failed: '+str(opts.out))


if __name__=='__main__':
    main()
