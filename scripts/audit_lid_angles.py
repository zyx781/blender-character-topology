"""Background Blender audit for exposed eye geometry at orthographic yaw and pitch.

Positive yaw moves the viewer towards camera right. Positive pitch looks down
from above. Compare the visible eye before and after optional eyelash meshes.
All meshes are evaluated in world millimetres. The scene is never saved.
"""
from pathlib import Path
from math import radians, cos, sin, ceil, floor, isfinite
from time import perf_counter
from collections import Counter
import argparse
import json
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


DEFAULTS = ('上睑','上睫','眼睑','眼尾','下睑','下睫')
SC = bpy.context.scene
MM = 1000.0 * SC.unit_settings.scale_length


def numbers(spec):
    values = list(dict.fromkeys(float(x) for x in spec.split(',')))
    if not values or not all(map(isfinite,values)):
        raise ValueError('Expected a comma-separated list of finite values')
    return values


def camera(name):
    obj = SC.objects.get(name)
    if obj is None:
        return None
    if obj.type != 'CAMERA' or obj.data.type != 'ORTHO':
        raise ValueError(f'Expected an orthographic camera {name}')
    rotation = obj.matrix_world.to_quaternion()
    axes = [rotation @ Vector(e) for e in [(1,0,0),(0,1,0),(0,0,1)]]
    return dict(center=np.array(obj.matrix_world.translation)*MM, axes=axes,
                unit=obj.data.ortho_scale*MM/1024.)


def basis(cam, yaw, pitch):
    right,up,front = cam['axes'] if cam else (Vector((1,0,0)),Vector((0,0,1)),Vector((0,-1,0)))
    a = radians(yaw)
    b = radians(pitch)
    toward = right*sin(a) + front*cos(a)
    return (right*cos(a)-front*sin(a), up*cos(b)-toward*sin(b), toward*cos(b)+up*sin(b))


def project(cam, xyz):
    d = xyz - cam['center']
    right,up,_ = cam['axes']
    return np.column_stack((512+d@np.asarray(right)/cam['unit'], 512-d@np.asarray(up)/cam['unit']))


def mesh(obj, graph):
    ev = obj.evaluated_get(graph)
    me = ev.data
    if not len(me.polygons):
        raise ValueError('Empty surface '+obj.name)
    co = np.empty(len(me.vertices)*3, dtype='f')
    me.vertices.foreach_get('co',co)
    matrix = np.array(ev.matrix_world)
    world = (co.reshape(-1,3) @ matrix[:3,:3].T + matrix[:3,3])*MM
    if not np.isfinite(world).all():
        raise ValueError('Non-finite positions '+obj.name)
    me.calc_loop_triangles()
    tris = np.empty((len(me.loop_triangles),3), dtype=np.int32)
    polygons = np.empty(len(tris), dtype=np.int32)
    me.loop_triangles.foreach_get('vertices',tris.ravel())
    me.loop_triangles.foreach_get('polygon_index',polygons)
    return world,tris,polygons


class Surface:
    def __init__(self, parts, center):
        positions, indices, self.sections = [], [], {}
        self.label = []
        self.polygon = []
        i = j = 0
        for name,(v,f,p) in parts.items():
            positions.append(v-center)
            indices.append(f+i)
            self.sections[name] = (j, j+len(f))
            self.label.extend([name]*len(f))
            self.polygon.extend(p.tolist())
            i += len(v)
            j += len(f)
        self.tree = BVHTree.FromPolygons(np.concatenate(positions).tolist(),
                                         np.concatenate(indices).tolist(), all_triangles=True)


def assemble(names, eyes, strips, origin):
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    meshes = {name:mesh(SC.objects[name],graph) for name in names}
    eye_coords = {name:meshes[name][0] for name in eyes}
    if origin is None:
        origin = np.concatenate(list(eye_coords.values())).mean(0)
    # Bound all possible camera starting positions outside the full skin and eye geometry.
    offset = max(float(np.max(np.linalg.norm(m[0]-origin,axis=1))) for m in meshes.values()) + 10.
    decoration = Surface({n:meshes[n] for n in strips},origin) if strips else None
    return dict(origin=origin, depth=offset, eyes=eye_coords,
                face=Surface({n:meshes[n] for n in names if n not in strips},origin), decor=decoration,
                skin=Surface({names[0]:meshes[names[0]]},origin))


def bounds(x):
    return [x.min(0).round(5).tolist(),x.max(0).round(5).tolist()]


def localise(records, ctx, axes, front, side):
    if not records:
        return None
    pts=np.array([item[0] for item in records])
    xyz=pts+ctx['origin']
    out=dict(world_bounds_mm=bounds(xyz),samples=[])
    if front: out['front_xy_bounds_1024']=bounds(project(front,xyz))
    if side: out['side_xy_bounds_1024']=bounds(project(side,xyz))
    # Record a point near the centre and the two ends of the longest world axis.
    i=int(np.ptp(pts,axis=0).argmax())
    centre=int(np.linalg.norm(pts-pts.mean(0),axis=1).argmin())
    for j in dict.fromkeys([centre,int(pts[:,i].argmin()),int(pts[:,i].argmax())]):
        p,idx,occluder = records[j]
        near,_,face,distance=ctx['skin'].tree.find_nearest(p)
        marker=dict(world_mm=xyz[j].round(6).tolist(),eye_face=ctx['face'].polygon[idx],
                    nearest_skin_face=ctx['skin'].polygon[face],nonnegative_gap_mm=round(distance,6),
                    nearest_skin_world_mm=(np.array(near)+ctx['origin']).round(6).tolist(),
                    covered_by=occluder,neighbours={})
        if front: marker['front_xy_1024']=project(front,xyz[j:j+1])[0].round(5).tolist()
        if side: marker['side_xy_1024']=project(side,xyz[j:j+1])[0].round(5).tolist()
        r,u,w=axes
        for label,axis in [('left',-r),('right',r),('above',u),('below',-u)]:
            samples=[]
            for step in (.1,.25,.5,1.):
                # Probe in a plane through the eye hit and record skin depth relative to that eye hit.
                start=Vector(p)+axis*step+w*ctx['depth']
                _,_,fi,dist=ctx['skin'].tree.ray_cast(start,-w)
                samples.append(None if fi is None else [ctx['skin'].polygon[fi], round(dist-ctx['depth'],5)])
            marker['neighbours'][label]=samples
        out['samples'].append(marker)
    return out


def scan(ctx, name, yaw, pitch, step, phase, front, side, closed):
    axes = basis(front,yaw,pitch)
    right,up,w = axes
    d = -w
    points = ctx['eyes'][name]-ctx['origin']
    us,vs = points@np.asarray(right), points@np.asarray(up)
    cols=range(floor(us.min()/step)-1,ceil(us.max()/step)+1)
    rows=range(floor(vs.min()/step)-1,ceil(vs.max()/step)+1)
    starts=[right*((x+phase)*step)+w*ctx['depth'] for x in cols]
    low,high=ctx['face'].sections[name]
    hit=ctx['face'].tree.ray_cast
    decor=ctx['decor']
    block=decor.tree.ray_cast if decor else None
    shown=bare=0
    exposed,masked=[],[]
    covers=Counter()
    for y in rows:
        span=up*((y+phase)*step)
        for col in starts:
            start=col+span
            p,_,idx,dist=hit(start,d)
            if idx is None or idx<low or idx>=high:continue
            bare+=1
            ci=block(start,d,dist)[2] if block else None
            if ci is None:
                shown+=1
                if closed:exposed.append((p[:],idx,None))
            else:
                title=decor.label[ci]
                covers[title]+=1
                if closed:masked.append((p[:],idx,title))
    result=dict(eye=name,yaw=yaw,pitch=pitch,step_mm=step,phase=phase,
                rays=len(cols)*len(rows),skin_open=bare,visible=shown,covered=bare-shown,
                visible_mm2=round(shown*step*step,7),skin_open_mm2=round(bare*step*step,7),
                cover_objects=dict(covers.most_common()))
    if closed and bare:
        result['leaks']=localise(exposed,ctx,axes,front,side)
        result['masked']=localise(masked,ctx,axes,front,side)
    return result


def run(args):
    begin=perf_counter()
    if len(set([args.skin,*args.eye]))!=len(args.eye)+1:
        raise ValueError('Skin and eyes must be distinct meshes')
    if not all(isfinite(x) and x>0 for x in (MM,args.step_mm,args.closed_mm)):
        raise ValueError('Grid spacing and scene scale must be positive')
    if not all(0<=x<=1 for x in args.levels) or not all(0<=x<1 for x in args.phase):
        raise ValueError('Use blink weights in [0,1] and phases in [0,1)')
    if not all(-90<=x<=90 for x in args.pitch):
        raise ValueError('Pitch must be within -90 to 90 degrees')
    base=SC.objects[args.skin]
    keys=base.data.shape_keys
    key=keys.key_blocks.get(args.key) if keys else None
    if key is None or key.mute or key==keys.reference_key or not keys.use_relative or base.show_only_shape_key:
        raise ValueError('Use a direct, unmuted, relative blink key')
    names=[args.skin,*args.eye]
    for n in names:
        o=SC.objects[n]
        if o.type!='MESH' or o.hide_render or not o.visible_get():
            raise ValueError('Expected a visible mesh '+n)
    strips=sorted(o.name for o in SC.objects if o.name not in names and o.type=='MESH' and o.visible_get()
                  and not o.hide_render and o.name.startswith(tuple(args.prefix or DEFAULTS)))
    names.extend(strips)
    bpy.context.view_layer.update()
    front=camera(args.front)
    side=camera(args.side)
    out=dict(source=bpy.data.filepath,skin=args.skin,key=args.key,eyes=args.eye,lid_objects=strips,
             front=args.front if front else None,side=args.side if side else None,
             notes=['Yaw positive towards camera right, pitch positive from above. Front defaults to world -Y, up +Z.',
                    'skin_open uses only skin and eye meshes. visible additionally treats the named eyelid meshes as opaque.',
                    'Neighbour probes at 0.1, 0.25, 0.5, 1 mm in each screen direction store [evaluated skin polygon, relative depth mm]. Negative is closer.',
                    'Only the sampled views and grid positions are tested. Raster area is a projected estimate. No material transparency is applied.'],
             samples=[],issues=[],warnings=[])
    origin=None
    previous={}
    initial=key.value
    try:
        for level in sorted(args.levels):
            key.value=level
            ctx=assemble(names,args.eye,strips,origin)
            origin=ctx['origin']
            if abs(key.value-level)>1.e-5: raise ValueError('Shape key is driven or limited')
            closed=level==1.
            step=args.closed_mm if closed else args.step_mm
            rows=[]
            for phase in args.phase:
                for name in args.eye:
                    for yaw in args.yaw:
                        for pitch in args.pitch:
                            v=scan(ctx,name,yaw,pitch,step,phase,front,side,closed)
                            k=(name,yaw,pitch,phase)
                            note=dict(eye=name,yaw=yaw,pitch=pitch,phase=phase,level=level)
                            if closed and v['visible']:
                                out['issues'].append(dict(**note,kind='visible_at_closure',count=v['visible']))
                            if closed and v['covered']:
                                out['warnings'].append(dict(**note,kind='masked_only',count=v['covered']))
                            if k in previous and previous[k]['step_mm']==step and v['visible']>previous[k]['visible']:
                                out['warnings'].append(dict(**note,kind='increase',before=previous[k]['visible'],now=v['visible']))
                            if level==0 and not v['visible']:
                                out['warnings'].append(dict(**note,kind='already_occluded_at_rest'))
                            previous[k]=v
                            rows.append(v)
            out['samples'].append(dict(blink=level,views=rows))
            print('blink',level,'views',len(rows),'max bare',max(v['skin_open'] for v in rows),
                  'max visible',max(v['visible'] for v in rows),'elapsed',round(perf_counter()-begin,2),flush=True)
    finally:
        key.value=initial
        bpy.context.view_layer.update()
    out['origin_world_mm']=origin.round(6).tolist()
    out['result']='FAIL' if out['issues'] else 'PARTIAL' if 1. not in args.levels else 'REVIEW' if out['warnings'] else 'PASS'
    out['seconds']=round(perf_counter()-begin,3)
    return out


def main():
    if not bpy.app.background:
        raise RuntimeError('Use background Blender')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--skin',required=True)
    p.add_argument('--key',default='Blink')
    p.add_argument('--eye',action='append',required=True)
    p.add_argument('--prefix',action='append')
    p.add_argument('--front',default='head-front')
    p.add_argument('--side',default='head-side')
    p.add_argument('--yaw',type=numbers,default='-60,-45,-30,0,30,45,60')
    p.add_argument('--pitch',type=numbers,default='-45,-30,-15,0,15,30,45')
    p.add_argument('--levels',type=numbers,default='0,0.5,0.9,1')
    p.add_argument('--step-mm',type=float,default=.4)
    p.add_argument('--closed-mm',type=float,default=.2)
    p.add_argument('--phase',type=numbers,default='0.5')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--strict',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if a.out.suffix.lower()!='.json':raise ValueError('Use a new .json output')
    if a.out.exists():raise FileExistsError(a.out)
    report=run(a)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(report,f,ensure_ascii=False,indent=1,allow_nan=False)
        f.write('\n')
    print(report['result'],'issues',len(report['issues']),'warnings',len(report['warnings']),flush=True)
    if a.strict and report['result']!='PASS':raise SystemExit(2)


if __name__=='__main__':
    main()

