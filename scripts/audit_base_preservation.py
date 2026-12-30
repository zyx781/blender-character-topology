"""Read two saved, neutral Blender projects and check base geometry and cameras.

Call with --background --factory-startup and no open file. Material changes and
additional outfit objects are allowed. Inspects the evaluated viewport graph at
the saved pose, not render-time tessellation or cloth simulation.
"""
from pathlib import Path
import bpy
import sys, argparse, hashlib, json, math
import numpy as np

def filehash(p):
    h=hashlib.sha256()
    with p.open('rb')as fp:
        for chunk in iter(lambda:fp.read(1<<20),b''):h.update(chunk)
    return h.hexdigest()

def ints(items,key,steps=1):
    buf=np.empty(len(items)*steps,dtype=np.int32)
    items.foreach_get(key,buf)
    return buf

def topology(mesh):
    h=hashlib.sha256()
    h.update(np.array([len(p)for p in (mesh.vertices,mesh.edges,mesh.loops,mesh.polygons)],dtype='<i8').tobytes())
    for values in [ints(mesh.edges,'vertices',2),ints(mesh.loops,'vertex_index'),ints(mesh.polygons,'loop_start')]:
        h.update(values.astype('<i4',copy=False).tobytes())
    return h.hexdigest()

def coords(seq,matrix,mm):
    p=np.empty(len(seq)*3,dtype=np.float32)
    seq.foreach_get('co',p)
    xyz=(p.reshape(-1,3)@matrix[:3,:3].T+matrix[:3,3])*mm
    if not xyz.size or not np.isfinite(xyz).all():
        raise ValueError('Empty or non-finite mesh')
    return xyz

def visible(scene):
    out=set()
    def walk(layer):
        c=layer.collection
        if c.hide_render or layer.exclude:return
        for o in c.objects:
            if o.type in ('MESH','CURVE','SURFACE') and not o.hide_render:out.add(o.name)
        for child in layer.children:walk(child)
    walk(bpy.context.view_layer.layer_collection)
    return out

def camera(o,mm,render):
    if not o or o.type!='CAMERA' or o.data.type!='ORTHO':return None
    c=o.data
    rot=np.asarray(o.matrix_world.normalized().to_3x3())
    return dict(orientation=rot.tolist(),location_mm=(np.asarray(o.matrix_world.translation)*mm).tolist(),
                ortho_scale_mm=float(c.ortho_scale*mm),shift=[c.shift_x,c.shift_y],fit=c.sensor_fit,
                aspect=render.resolution_x*render.pixel_aspect_x/(render.resolution_y*render.pixel_aspect_y))

def capture(path,args,requested=None):
    if bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)!={'FINISHED'}:raise RuntimeError(path)
    sc=bpy.context.scene
    loaded_mode=bpy.context.mode
    if getattr(args,'object_mode',False) and loaded_mode!='OBJECT':
        if not bpy.ops.object.mode_set.poll() or bpy.ops.object.mode_set(mode='OBJECT')!={'FINISHED'}:
            raise RuntimeError('Could not evaluate in Object Mode: '+str(path))
        if bpy.context.mode!='OBJECT':
            raise RuntimeError('Unexpected mode for '+str(path))
    bpy.context.view_layer.update()
    dg=bpy.context.evaluated_depsgraph_get()
    mm=sc.unit_settings.scale_length*1000.
    vis=visible(sc)
    names=requested if requested is not None else set([args.skin]+args.part)|(vis if args.all_base else set())
    if not names:raise ValueError('No base objects')
    cam={n:camera(sc.objects.get(n),mm,sc.render)for n in args.camera}
    data={}
    for n in sorted(names):
        o=sc.objects.get(n)
        if o is None or n not in vis or o.type not in ('MESH','CURVE','SURFACE'):continue
        ev=o.evaluated_get(dg)
        mesh=ev.to_mesh(preserve_all_data_layers=True,depsgraph=dg)
        try:
            record=dict(kind=o.type,evaluated=coords(mesh.vertices,np.asarray(ev.matrix_world),mm),
                        faces=topology(mesh),keys={},settings={},source_topology=None)
        finally:ev.to_mesh_clear()
        if o.type=='MESH':
            mx=np.asarray(o.matrix_world)
            record['source']=coords(o.data.vertices,mx,mm)
            record['source_topology']=topology(o.data)
            if o.data.shape_keys:
                keys=o.data.shape_keys
                record['mode']=bool(keys.use_relative)
                for k in keys.key_blocks:
                    record['keys'][k.name]=coords(k.data,mx,mm)
                    record['settings'][k.name]=[k.relative_key.name if k.relative_key else None,k.value,k.mute,k.vertex_group]
        data[n]=record
    meta=dict(name=path.name,scene=sc.name,frame=sc.frame_current,subframe=sc.frame_subframe,mm_per_unit=mm,
              visible=len(vis),cameras=cam,version=bpy.app.version_string,
              loaded_mode=loaded_mode,measured_mode=bpy.context.mode)
    return names,meta,data

def compare(a,b,epsilon):
    if a is None or b is None or a.shape!=b.shape:return dict(matches=False,reason='missing geometry or count mismatch')
    dist=np.linalg.norm(a-b,axis=1)
    i=int(np.argmax(dist))
    return dict(points=len(a),max_mm=float(dist[i]),worst_index=i,beyond=int(np.sum(dist>epsilon)),matches=bool(dist[i]<=epsilon))

def run(args):
    if not bpy.app.background or bpy.data.filepath:raise RuntimeError('Start a fresh background process without a file')
    if not math.isfinite(args.tolerance_mm)or args.tolerance_mm<0:raise ValueError('Bad tolerance')
    if args.out.exists():raise FileExistsError(args.out)
    for obj in (args.base,args.variant):
        if obj.suffix.lower()!='.blend' or not obj.is_file():raise ValueError(obj)
    if args.base.samefile(args.variant):raise ValueError('Supply two distinct files')
    hashes=[filehash(p)for p in (args.base,args.variant)]
    names,base,A=capture(args.base,args)
    _,other,B=capture(args.variant,args,names)
    eps=args.tolerance_mm
    problems=[]
    detail={}
    for n in sorted(names):
        if n not in A or n not in B:
            problems.append([n,'absent or disabled on '+('base'if n not in A else 'variant')])
            continue
        a,b=A[n],B[n]
        raw=a['source_topology']==b['source_topology']
        live=a['faces']==b['faces']
        row=dict(type=a['kind'],source_indices_equal=raw,evaluated_indices_equal=live,
                 evaluated=compare(a['evaluated'],b['evaluated'],eps))
        if not raw or not live or a['kind']!=b['kind']:problems.append([n,'topology or type'])
        if not row['evaluated']['matches']:problems.append([n,'evaluated vertices'])
        if n==args.skin and a['kind']!='MESH':problems.append([n,'skin must be a mesh'])
        if 'source'in a:
            row['source']=compare(a['source'],b.get('source'),eps)
            if not row['source']['matches']:problems.append([n,'source vertices'])
        if a['settings']!=b['settings']or a.get('mode')!=b.get('mode'):problems.append([n,'key names, values, masks or relative basis'])
        row['keys']={}
        for k in sorted(set(a['keys'])|set(b['keys'])):
            q=compare(a['keys'].get(k),b['keys'].get(k),eps)
            row['keys'][k]=q
            if not q['matches']:problems.append([n,'key '+k])
        detail[n]=row
    for n in args.camera:
        a,b=base['cameras'][n],other['cameras'][n]
        if not a or not b or a['fit']!=b['fit'] or any(not np.allclose(a[k],b[k],rtol=0.,atol=1e-6) for k in ('orientation','location_mm','shift','ortho_scale_mm','aspect')):
            problems.append([n,'missing orthographic camera or different projection setup'])
    if any(filehash(p)!=h for p,h in zip((args.base,args.variant),hashes)):raise ValueError('Inputs changed')
    base['sha256'],other['sha256']=hashes
    report=dict(base=base,variant=other,source_files_unchanged=True,selected=len(names),checked=len(detail),
                tolerance_mm=eps,scope='Saved pose and evaluated viewport, indexed mesh positions plus shape keys, not appearance or full animation',
                objects=detail,issues=problems,passed=not problems)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf8')as f:json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print('BASE_AUDIT',len(detail),'of',len(names),'objects.',len(problems),'issues.',problems[:3],flush=True)
    if args.strict and problems:raise RuntimeError('Review base preservation report')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('base','variant','out'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--skin',required=True)
    p.add_argument('--all-base',action='store_true')
    p.add_argument('--part',action='append',default=[])
    p.add_argument('--camera',action='append',default=[])
    p.add_argument('--tolerance-mm',type=float,default=.001)
    p.add_argument('--object-mode',action='store_true',help='Evaluate both inputs in Object Mode and report original modes. Does not save either project.')
    p.add_argument('--strict',action='store_true')
    run(p.parse_args(sys.argv[sys.argv.index('--')+1:]))
