"""Prepare or inspect a free character view in a separate Blender process.

Use after the .blend argument. The default action is a read-only background
inspection. --live is for startup in a new interactive process, never a handler
stored in the .blend. No change to Blender preferences, lights or materials.
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion, Vector


def parse():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--copy", type=Path, help="new .blend with a fitted free view")
    mode.add_argument("--live", action="store_true", help="fit and shade in memory at startup")
    p.add_argument("--collection", action="append", default=[], help="visible character group, repeat for multiple groups")
    p.add_argument("--require", action="append", default=[], help="named mesh or curve that must be visible and in scope")
    p.add_argument("--shade", choices=("RENDERED", "MATERIAL", "SOLID"), default="RENDERED")
    p.add_argument("--report", type=Path)
    p.add_argument("--strict", action="store_true")
    args = p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if not args.live and not bpy.app.background:
        p.error("Use a separate background process, or --live for a new interactive window")
    if args.live and bpy.app.background:
        p.error("--live requires an interactive window")
    if args.copy and args.copy.suffix.lower() != '.blend':
        p.error("--copy needs a new .blend path")
    if args.report and args.report.suffix.lower() != '.json':
        p.error("--report needs a new .json path")
    for dest in (args.copy, args.report):
        if dest and dest.exists():
            raise FileExistsError(dest)
    return args


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bounds(scene, view, args):
    pool = set(scene.objects)
    if args.collection:
        grouped = set()
        for name in args.collection:
            group = bpy.data.collections[name]
            members = {o for o in group.all_objects if o in pool and o.type in {'MESH','CURVE','SURFACE','META','FONT'} and o.visible_get(viewport=view)}
            if not members:
                raise ValueError("No visible geometry in " + name)
            grouped.update(members)
        pool = grouped
    pool = {o for o in pool if o.type in {'MESH','CURVE','SURFACE','META','FONT'} and o.visible_get(viewport=view)}
    missing = set(args.require) - {o.name for o in pool}
    if missing or not pool:
        raise ValueError("No visible geometry or missing required objects " + str(sorted(missing)))
    points = []
    dg = bpy.context.evaluated_depsgraph_get()
    for obj in pool:
        ev = obj.evaluated_get(dg)
        # A bevelled curve's conservative bound_box can dwarf the actual outfit.
        mesh = ev.data if ev.type == 'MESH' else ev.to_mesh()
        try:
            if mesh is None or not len(mesh.vertices):
                if obj.name in args.require:
                    raise ValueError("Empty required geometry " + obj.name)
                continue
            arr = np.empty(len(mesh.vertices)*3, dtype=np.float32)
            mesh.vertices.foreach_get("co",arr)
            world = np.asarray(ev.matrix_world)
            points.append(arr.reshape(-1,3) @ world[:3,:3].T + world[:3,3])
        finally:
            if ev.type != 'MESH':
                ev.to_mesh_clear()
    if not points:
        raise ValueError("No evaluated points")
    xyz = np.concatenate(points)
    lo, hi = xyz.min(axis=0), xyz.max(axis=0)
    if not np.isfinite(xyz).all() or (Vector(hi)-Vector(lo)).length < 1e-7:
        raise ValueError("Invalid bounds")
    return len(points), Vector(lo), Vector(hi), xyz


def framing(rv, view, region, xyz):
    w,h = max(1,region.width),max(1,region.height)
    span = 72.*rv.view_distance/view.lens
    xy = (xyz-np.asarray(rv.view_location)) @ np.asarray(rv.view_rotation.to_matrix())[:,:2]
    fraction = xy*(max(w,h)/span)/np.array([w,h])
    return dict(width=float(np.ptp(fraction[:,0])),height=float(np.ptp(fraction[:,1])),
                outside=int((np.abs(fraction)>.5).any(axis=1).sum()))


def fit(view, region, lo, hi):
    # Blender 4.5 orthographic viewport long axis is 72 * distance / lens.
    rv = view.region_3d
    view.lock_camera = False
    view.lock_object = None
    view.lock_cursor = False
    rv.lock_rotation = False
    rv.view_perspective = 'ORTHO'
    rv.view_location = (lo+hi)*.5
    rv.view_rotation = Quaternion((1.,0.,0.),math.pi*.5)
    w, h = max(1,region.width), max(1,region.height)
    size = hi-lo
    span = 1.10*max(w,h)*max(math.hypot(size.x,size.y)/w, size.z/h)
    view.lens = 50.
    rv.view_distance = span*view.lens/72.
    view.clip_end = max(view.clip_end, 4*size.length)
    view.clip_start = min(view.clip_start, .001*size.length)
    view.overlay.show_overlays = False
    view.show_gizmo = True
    view.show_region_ui = False


def check_view(view):
    rv = view.region_3d
    problems = []
    if rv.view_perspective == 'CAMERA':
        problems.append('camera_view')
    if rv.lock_rotation:
        problems.append('rotation_locked')
    if view.lock_object or view.lock_cursor:
        problems.append('pivot_locked')
    if view.local_view:
        problems.append('local_view')
    if view.region_quadviews:
        problems.append('quad_view')
    return problems


def probe(view):
    """Temporary RNA round trip on unsaved background state, not a mouse test."""
    rv = view.region_3d
    old = rv.view_rotation.copy()
    try:
        rv.view_rotation = Quaternion((0.,0.,1.),math.radians(15)) @ old
        actual = math.degrees(old.rotation_difference(rv.view_rotation).angle)
    finally:
        rv.view_rotation = old
    return round(actual,4)

def main(args):
    src = Path(bpy.data.filepath)
    if not src.is_file():
        raise ValueError("Load a saved .blend first")
    before = digest(src)
    win = bpy.context.window or bpy.context.window_manager.windows[0]
    area = max(win.screen.areas, key=lambda item:item.width*item.height)
    report = dict(source=src.name, sha256=before, workspace=win.workspace.name,
                  editor=area.type, issues=[], blender=bpy.app.version_string,
                  scope="Saved workspace or requested in-memory state. No mouse or pixel verification.")
    problems = report['issues']
    if area.type != 'VIEW_3D':
        problems.append('largest_area_not_3d')
    else:
        view = area.spaces.active
        region = next(r for r in area.regions if r.type=='WINDOW')
        with bpy.context.temp_override(window=win,screen=win.screen,area=area,region=region):
            bpy.context.view_layer.update()
            count, lo, hi, xyz = bounds(win.scene,view,args)
            if args.live or args.copy:
                if view.local_view or view.region_quadviews:
                    raise ValueError("Use a single, non-local 3D view")
                fit(view,region,lo,hi)
                if args.live:
                    view.shading.type = args.shade
                    if args.shade == 'RENDERED':
                        view.shading.use_scene_world_render = True
                        view.shading.use_scene_lights_render = True
                    area.tag_redraw()
            problems.extend(check_view(view))
            rv = view.region_3d
            if rv.view_perspective == 'ORTHO':
                report['framing'] = framing(rv,view,region,xyz)
                if report['framing']['outside']:
                    problems.append('outside_ortho_view')
            if not problems and bpy.app.background:
                angle = probe(view)
                report['rotation_probe_deg'] = angle
                if abs(angle-15)>.01:
                    problems.append('rotation_probe_failed')
            report.update(visible_objects=count,low=list(lo),high=list(hi),pivot=list(rv.view_location),
                          projection=rv.view_perspective,shading=view.shading.type,
                          matches_requested_shading=view.shading.type==args.shade,
                          overlays=view.overlay.show_overlays,
                          distance=rv.view_distance)
            if args.copy and not problems:
                args.copy.parent.mkdir(parents=True,exist_ok=True)
                if args.copy.exists():
                    raise FileExistsError(args.copy)
                op = bpy.ops.wm.save_as_mainfile(filepath=str(args.copy.absolute()),copy=True,compress=True)
                if 'FINISHED' not in op:
                    raise RuntimeError("Could not write view copy")
                report['copy_sha256'] = digest(args.copy)
    report['source_unchanged'] = digest(src)==before
    if not report['source_unchanged']:
        problems.append('source_changed')
    report['navigation'] = 'REVIEW' if problems else 'READY'
    if args.report:
        args.report.parent.mkdir(exist_ok=True,parents=True)
        with args.report.open('x', encoding='utf8') as out:
            json.dump(report,out,ensure_ascii=False,indent=2,allow_nan=False)
    print('ORBIT',report['navigation'],report.get('shading'),problems,flush=True)
    if problems and (args.strict or args.copy or args.live):
        raise RuntimeError('Review navigation report')


if __name__ == '__main__':
    options = parse()
    if options.live:
        def after_load():
            main(options)
            return None
        bpy.app.timers.register(after_load, first_interval=.4)
    else:
        main(options)
