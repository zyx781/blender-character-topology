"""Check evaluated vertex identity, face order and a three-pose shape-key transfer.

Run in a fresh Blender background process, with --python-exit-code 1.
Example arguments after --:
    --driver Face --key Blink --objects Face Lashes --out audit.json
No scene is saved. Every object must retain its evaluated topology in every pose.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def parse():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--driver',required=True,help='Object owning the primary shape key')
    ap.add_argument('--key',required=True,help='Primary relative shape key, driven manually from 0 to 1')
    sel = ap.add_mutually_exclusive_group(required=True)
    sel.add_argument('--objects',nargs='+',help='Ordered target mesh names')
    sel.add_argument('--object-list',type=Path,help='UTF-8 JSON array of target mesh names')
    ap.add_argument('--times',nargs='+',type=float,default=[.12,.25,.64,.89],
                    help='Independent test values, strictly inside (0,1) and different from 0.5')
    ap.add_argument('--max-error-mm',type=float,default=.002,help='Allowed worst Euclidean error in mm')
    ap.add_argument('--mm-per-unit',type=float,help='Override conversion from Blender world units')
    ap.add_argument('--out',required=True,type=Path,help='New JSON file, never overwritten')
    args = ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    args.out = args.out.expanduser().resolve()
    if args.out.suffix.lower()!='.json' or args.out.exists():
        ap.error('Supply a new .json path')
    if args.object_list:
        try:
            args.objects = json.loads(args.object_list.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError) as e:
            ap.error(str(e))
    if not (isinstance(args.objects,list) and args.objects
            and all(isinstance(x,str) and x.strip() for x in args.objects)
            and len(set(args.objects))==len(args.objects)):
        ap.error('Provide a nonempty list of distinct mesh names')
    if (not all(math.isfinite(t) and 0<t<1 for t in args.times)
            or len(set(map(np.float32,[0,.5,1,*args.times])))!=3+len(args.times)):
        ap.error('Test values must be finite and distinct from one another and from 0, 0.5 and 1')
    if not (math.isfinite(args.max_error_mm) and args.max_error_mm>=0):
        ap.error('Invalid error limit')
    if args.mm_per_unit is not None and not (math.isfinite(args.mm_per_unit) and args.mm_per_unit>0):
        ap.error('Invalid unit conversion')
    return args


def fingerprint(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def get_data(rows, name, width=1, floating=False):
    a = np.empty(len(rows)*width,dtype=np.float32 if floating else np.int32)
    rows.foreach_get(name,a)
    return a.reshape(-1,width) if width!=1 else a


def snap(obj, graph, label):
    """Consume the evaluated copy before updating the dependency graph again."""
    current = obj.evaluated_get(graph)
    mesh = current.to_mesh(preserve_all_data_layers=True,depsgraph=graph)
    require(mesh is not None, f'{obj.name}: evaluated mesh missing')
    try:
        require(len(mesh.vertices)>0 and len(mesh.polygons)>0, f'{obj.name}: empty evaluated mesh')
        xyz = get_data(mesh.vertices,'co',3,True)
        transform = np.asarray(current.matrix_world,dtype=np.float64)
        xyz = xyz @ transform[:3,:3].T + transform[:3,3]
        require(np.isfinite(xyz).all(),f'{obj.name}: non-finite world coordinates')
        marker = mesh.attributes.get(label)
        require(marker and marker.domain=='POINT' and marker.data_type=='FLOAT_VECTOR',
                f'{obj.name}: modifier stack did not preserve temporary point identity markers')
        markers = get_data(marker.data,'vector',3,True)
        require(len(markers)==len(xyz) and np.isfinite(markers).all(),f'{obj.name}: invalid identity markers')
        sequence = get_data(mesh.loops,'vertex_index')
        starts = get_data(mesh.polygons,'loop_start')
        mesh.calc_loop_triangles()
        tri = get_data(mesh.loop_triangles,'vertices',3)
        tri_loops = get_data(mesh.loop_triangles,'loops',3)
        require(len(tri)>0 and tri.min()>=0 and tri.max()<len(xyz),f'{obj.name}: invalid triangle stream')
        return dict(xyz=xyz,markers=markers,polygon_starts=starts,polygon_vertices=sequence,
                    triangles=tri,triangle_loops=tri_loops)
    finally:
        current.to_mesh_clear()


def changes(a,b):
    if a.shape!=b.shape:
        return dict(old_shape=list(a.shape),new_shape=list(b.shape))
    neq = a!=b
    ids = np.flatnonzero(neq.any(axis=1) if a.ndim==2 else neq)
    if len(ids):
        i=int(ids[0])
        return dict(changed_rows=len(ids),first_row=i,was=a[i].tolist(),now=b[i].tolist())
    return None


def norm_mm(vec,scale):
    return np.linalg.norm(vec,axis=1)*scale


def examine(args,objects,source,control,report,markers):
    scale = report['mm_per_unit']
    base,half,end = {},{},{}
    rows=report['objects']
    for t in [0.,.5,1.,*args.times]:
        control.value=float(t)
        bpy.context.view_layer.update()
        graph=bpy.context.evaluated_depsgraph_get()
        actual=float(source.evaluated_get(graph).key_blocks[args.key].value)
        report['evaluated_driver_values'].append([t,actual])
        require(math.isfinite(actual) and abs(actual-t)<1.e-6,
                f'Primary key requested {t}, evaluated {actual}. Check animation, mute or drivers')
        for obj in objects:
            name=obj.name
            state=snap(obj,graph,markers[obj.data.as_pointer()][1])
            xyz=state['xyz']
            if t==0.:
                base[name]=state
                unique=len(np.unique(state['markers'],axis=0))
                rows[name]=dict(vertices=len(xyz),polygons=len(state['polygon_starts']),
                                triangles=len(state['triangles']),unique_markers=unique,
                                streams_sha256={k:fingerprint(a) for k,a in state.items() if k!='xyz'},
                                max_motion_mm=0., identity_valid=unique==len(xyz),
                                polygon_order_unchanged=True,triangle_order_unchanged=True,
                                topology_changes=[],tests=[],max_error_mm=None,worst=None)
                continue
            r=rows[name]
            ref=base[name]
            diff={}
            if len(xyz)!=len(ref['xyz']):
                diff['vertices']=[len(ref['xyz']),len(xyz)]
            for field in ('markers','polygon_starts','polygon_vertices','triangles','triangle_loops'):
                delta=changes(ref[field],state[field])
                if delta:
                    diff[field]=delta
            if diff:
                r['topology_changes'].append(dict(t=t,differences=diff))
                if 'vertices' in diff or 'markers' in diff:
                    r['identity_valid']=False
                if 'polygon_starts' in diff or 'polygon_vertices' in diff:
                    r['polygon_order_unchanged']=False
                if 'triangles' in diff or 'triangle_loops' in diff:
                    r['triangle_order_unchanged']=False
            if not r['identity_valid']:
                continue
            start=ref['xyz']
            r['max_motion_mm']=max(r['max_motion_mm'],float(norm_mm(xyz-start,scale).max()))
            if t==.5:
                half[name]=xyz
            elif t==1.:
                end[name]=xyz
                r['max_end_delta_mm']=float(norm_mm(xyz-start,scale).max())
                r['max_arc_delta_mm']=float(norm_mm(half[name]-(start+xyz)/2,scale).max())
            else:
                arc=half[name]-(start+end[name])/2
                predicted=start+t*(end[name]-start)+4*t*(1-t)*arc
                errors=norm_mm(predicted-xyz,scale)
                require(np.isfinite(errors).all(),f'{name}: non-finite errors')
                i=int(errors.argmax())
                peak=float(errors[i])
                r['tests'].append(dict(t=t,max_error_mm=peak,rms_mm=float(np.sqrt(np.mean(errors**2))),
                                       vertices_over_limit=int(np.count_nonzero(errors>args.max_error_mm)),
                                       worst_vertex=i))
                if r['max_error_mm'] is None or peak>r['max_error_mm']:
                    r['max_error_mm']=peak
                    r['worst']=dict(t=t,vertex=i,predicted_world=predicted[i].tolist(),
                                    evaluated_world=xyz[i].tolist())
    for name,r in rows.items():
        failures=[]
        if not r['identity_valid']:
            failures.append('UNSTABLE_OR_AMBIGUOUS_VERTEX_IDENTITY')
            r['tests']=[]
            r['max_error_mm']=r['worst']=None
        if not r['polygon_order_unchanged']:
            failures.append('POLYGON_STREAM_CHANGED')
        if not r['triangle_order_unchanged']:
            failures.append('TRIANGLE_STREAM_CHANGED')
        verified=(r['identity_valid'] and len(r['tests'])==len(args.times)
                  and r['max_error_mm']<=args.max_error_mm)
        if r['identity_valid'] and not verified:
            failures.append('RECONSTRUCTION_LIMIT_EXCEEDED')
        r['fixed_basis_index_prerequisites']=bool(verified and r['polygon_order_unchanged'])
        r['failures']=failures
        r['status']='FAIL' if failures else 'PASS'
    report['failed_objects']=[n for n,r in rows.items() if r['failures']]
    report['static_objects']=[n for n,r in rows.items() if r['identity_valid'] and r['max_motion_mm']==0.]
    report['max_error_mm']=max((r['max_error_mm'] for r in rows.values() if r['max_error_mm'] is not None),
                               default=None)
    if all(r['identity_valid'] and r['max_motion_mm']==0. for r in rows.values()):
        report['errors'].append('NO_EVALUATED_MOTION')
    if report['failed_objects']:
        report['errors'].append('OBJECT_CHECKS_FAILED')


def run(args,report):
    require(bpy.app.background,'Run in a fresh Blender background process')
    require(bpy.context.mode=='OBJECT','Use Object mode')
    scene=bpy.context.scene
    primary=scene.objects.get(args.driver)
    require(primary and primary.type=='MESH' and primary.data.shape_keys,
            'Expected a mesh with shape keys as primary driver')
    source=primary.data.shape_keys
    control=source.key_blocks.get(args.key)
    require(source.use_relative and control and control!=source.reference_key,
            'Expected a non-basis relative shape key')
    require(not control.mute and not primary.show_only_shape_key and control.slider_min<=0 and control.slider_max>=1,
            'Primary key must be enabled, unpinned and cover [0,1]')
    objects=[]
    for name in args.objects:
        obj=bpy.context.view_layer.objects.get(name)
        require(obj and obj.type=='MESH',f'{name}: expected a mesh in the active view layer')
        objects.append(obj)
    report['mm_per_unit']=args.mm_per_unit or float(scene.unit_settings.scale_length)*1000.
    report['units_system']=scene.unit_settings.system
    require(math.isfinite(report['mm_per_unit']) and report['mm_per_unit']>0,'Invalid Blender unit scale')
    old=float(control.value)
    markers={}
    try:
        # Unique, deterministic vector labels survive ordinary interpolation
        # (including subdivision). An ambiguous or missing label fails closed.
        for obj in objects:
            data=obj.data
            ptr=data.as_pointer()
            if ptr in markers:
                continue
            attr=data.attributes.new('_morph_audit_identity','FLOAT_VECTOR','POINT')
            markers[ptr]=(data,attr.name)
            seed=np.random.default_rng(179).random(len(data.vertices)*3,dtype=np.float32)
            attr.data.foreach_set('vector',seed)
            data.update()
        examine(args,objects,source,control,report,markers)
    finally:
        control.value=old
        for data,attr_name in markers.values():
            marker=data.attributes.get(attr_name)
            if marker is not None:
                data.attributes.remove(marker)
                data.update()
        bpy.context.view_layer.update()


def main():
    args=parse()
    src=Path(bpy.data.filepath)
    original=hashlib.sha256(src.read_bytes()).hexdigest() if src.is_file() else None
    report=dict(source=str(src),source_sha256=original,blender=bpy.app.version_string,
                driver_object=args.driver,driver_key=args.key,object_order=args.objects,
                anchors=[0,.5,1],test_values=args.times,error_limit_mm=args.max_error_mm,
                frame=bpy.context.scene.frame_current,space='world',
                formula='P0+t*(P1-P0)+4*t*(1-t)*(P0.5-(P0+P1)/2)',
                evaluated_driver_values=[],objects={},errors=[],status='FAIL')
    try:
        run(args,report)
    except Exception as e:
        report['errors'].append(type(e).__name__+': '+str(e))
    if original:
        report['source_unchanged']=hashlib.sha256(src.read_bytes()).hexdigest()==original
        if not report['source_unchanged']:
            report['errors'].append('SOURCE_FILE_CHANGED')
    if not report['errors']:
        report['status']='PASS'
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf-8') as f:
        json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write('\n')
    print(report['status'],args.out,'worst mm',report.get('max_error_mm'),
          'failed objects',report.get('failed_objects',[]),flush=True)
    if report['errors']:
        raise SystemExit(' | '.join(report['errors']))


if __name__=='__main__':
    main()
