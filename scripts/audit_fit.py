"""Read-only HM08 fit diagnostic in Blender 4.5. Compares projected axes, never retargets the body."""
import argparse
import base64
import html
import json
import sys
from pathlib import Path
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_pose import controls, estimate, wrists, unit
from turnaround import parse, JOINTS

BONES = ('upperarm01','lowerarm01','wrist','upperleg01','lowerleg01','foot')
SIDES = ('.R','.L')
NAMES = ('肩','肘','腕','髋','膝','踝')

def load_model(path, name):
    bpy.ops.wm.open_mainfile(filepath=str(path.resolve()), load_ui=False, use_scripts=False)
    objects = [o for o in bpy.context.scene.objects if o.type=='MESH' and (not name or o.name==name)]
    if len(objects)!=1:
        raise ValueError('指定一个确切的人体网格名，候选为 '+str([o.name for o in objects]))
    return objects[0]

def projected_metrics(a):
    d=np.diff(a[:3],axis=0)
    v=a[2]-a[0]
    return [np.degrees(np.arctan2(abs(v[0]),-v[1])),*np.linalg.norm(d,axis=1)]

def compare(plate, p, marks):
    cf,cs,cb=plate.data['centers']
    # Use the front marks alone for frontal axis lengths. Do not average in back or side.
    ref=np.array([[(x-cf)*plate.scale,plate.elevation(row)]
                  for x,_,_,row in (plate.data['joints'][k] for k in JOINTS)])
    sides=np.array([[marks[b+s] for b in BONES] for s in SIDES])*100
    if not np.all(sides[0,:,0]<sides[1,:,0]) or not np.all(sides[:,0,2]>sides[:,2,2]):
        raise ValueError('请使用面向 -Y、Z 向上、双臂斜向下且不交叉的中立体型。')
    origin=np.array([sides[:,5,0].mean(),sides[:,5,1].mean()-
                     (plate.data['joints']['ankle'][1]-cs)*plate.scale,100*p[:,2].min()])
    sides-=origin
    body=sides[:,:,[0,2]].copy()
    body[1,:,0]*=-1
    mean=body.mean(0)
    target=np.diff(ref[:3],axis=0)
    rotated=[mean[0]]
    for v,w in zip(np.diff(mean[:3],axis=0),target):
        rotated.append(rotated[-1]+unit(w)*np.linalg.norm(v))
    dist=lambda q:float(np.linalg.norm(q-ref[2]))
    metrics={'reference_front_cm':ref.tolist(),'model_front_cm':mean.tolist(),
             'R_L_model_xyz_cm':sides.tolist(),'rotated_front_cm':np.array(rotated).tolist(),
             'reference_angle_deg_upper_lower_cm':projected_metrics(ref),
             'model_angle_deg_upper_lower_cm':projected_metrics(mean),
             'wrist_distance_before_after_cm':[dist(mean[2]),dist(rotated[2])],
             'model_wrist_turn_deg':[x['wrist_to_middle_knuckle_turn_deg'] for x in wrists(p,marks).values()]}
    return metrics, origin

def surface_stats(ob, points, marks):
    bpy.context.view_layer.update()
    me=ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    verts=[me.matrix_world@v.co for v in me.data.vertices]
    xyz=np.array(verts)
    if np.max(np.abs(np.stack([xyz.min(0)-points.min(0),xyz.max(0)-points.max(0)])))>.025:
        raise ValueError('低模与母版包围盒不一致，请检查站姿和世界坐标。')
    tree=BVHTree.FromPolygons(verts,[f.vertices[:] for f in me.data.polygons])
    mm=np.array([tree.find_nearest(q)[3]*1000 for q in points])
    out={}
    for k,b in zip(JOINTS,BONES):
        local=np.minimum(*[np.linalg.norm(points-marks[b+s],axis=1) for s in SIDES]) < .09
        if local.any():
            out[k]=np.percentile(mm[local],[95,100]).tolist()
    return {'triangles':sum(len(f.vertices)-2 for f in me.data.polygons),
            'control_to_low_mm_p95_max':np.percentile(mm,[95,100]).tolist(),
            'within_9cm_p95_max_mm':out}

def main():
    if not bpy.app.background:
        raise RuntimeError('仅可在独立 Blender 后台进程运行。')
    ap=argparse.ArgumentParser()
    ap.add_argument('blend',type=Path)
    ap.add_argument('--skin')
    ap.add_argument('--sheet',type=Path,required=True)
    ap.add_argument('--low',type=Path)
    ap.add_argument('--low-skin')
    ap.add_argument('--cuts',type=int,nargs=2,metavar=('FRONT_END','BACK_START'))
    ap.add_argument('--out',type=Path,required=True)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    ob=load_model(a.blend,a.skin)
    with controls(ob) as (p,_):
        marks=estimate(p)
        height=float(np.ptp(p[:,2]))*100
        if not 50<height<350 or not np.isfinite(p).all():
            raise ValueError('请检查单位，1 BU 需对应 1 米。')
        plate=parse(a.sheet,height)
        c=plate.data['centers']
        if a.cuts and not c[0]<a.cuts[0]<c[1]<a.cuts[1]<c[2]:
            raise ValueError('两条分界线应位于相邻视图中轴之间。')
        r,origin=compare(plate,p,marks)
        r.update(model_height_cm=height,sheet_sha256=plate.data['sha256'],model=a.blend.name,
                 sheet_nominal_cm=plate.data['nominal_cm'],status='REVIEW')
        poly=[list(f.vertices) for f in ob.data.polygons]
        points=(p*100-origin)/plate.scale
    if a.low:
        r['low']=surface_stats(load_model(a.low,a.low_skin),p,marks)
    a.out.mkdir(exist_ok=True,parents=True)
    text=json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)

    print(text)
    template=Path(__file__).resolve().parents[1]/'assets'/'fit_view.html'
    data={'cuts':a.cuts,'p':points.round(2).tolist(),'f':poly,'scale':plate.scale,'r':r,
          **{k:plate.data[k] for k in ('page','baseline','centers','skull','joints','lines')}}
    payload=json.dumps(data,ensure_ascii=True,separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    page=template.read_text(encoding='utf-8').replace('__FIT_DATA__',payload).replace(
        '__SHEET__',base64.b64encode(plate.path.read_bytes()).decode('ascii')).replace(
        '__TITLE__',html.escape(plate.data['character']))
    (a.out/'fit.html').write_text(page,encoding='utf-8')
    (a.out/'fit.json').write_text(text,encoding='utf-8')

if __name__=='__main__':
    main()
