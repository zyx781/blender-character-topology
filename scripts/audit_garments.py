"""Independent static garment audit, Blender 4.5+ background, no project save.

Example:
  blender -b --factory-startup --disable-autoexec actor.blend --python-exit-code 3
      -P audit_garments.py -- --skin-collection Body --cloth-collection Wardrobe
      --core-object 'BaseLayer*' --region 'waist:-80,80,-120,120,960,1130'
      --samples 4 --azimuths 8 --elevations=-20,0,20 --strict --out report.json

Coordinates are world millimetres. Triangle contacts and sampled coverage are distinct tests.
No --region or --whole-skin means geometry only, not full coverage certification.
"""
import sys
sys.dont_write_bytecode = True
import argparse
import fnmatch
import json
import math
import time
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

GEOMETRY = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}

def finite(s):
    x = float(s)
    if not math.isfinite(x):
        raise ValueError('expected finite number')
    return x

def region(s):
    name, sep, data = s.partition(':')
    values = [finite(v) for v in data.split(',')] if sep else []
    if not name.strip() or len(values) != 6 or any(a >= b for a,b in zip(values[::2], values[1::2])):
        raise argparse.ArgumentTypeError('Use NAME:xmin,xmax,ymin,ymax,zmin,zmax with lower < upper.')
    return name.strip(), values

def per_region(s):
    label,sep,pattern=s.partition('=')
    if not sep or not label.strip() or not pattern:
        raise argparse.ArgumentTypeError('Expected NAME=GLOB.')
    return label.strip(),pattern

def parse(argv):
    p = argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    for role in ('skin','cloth','core'):
        p.add_argument('--'+role+'-collection', action='append', default=[], metavar='GLOB',
                       help='Include matching collection(s) recursively. Repeat to add.')
        p.add_argument('--'+role+'-object', action='append', default=[], metavar='GLOB',
                       help='Include matching object(s) by name. Repeat to add.')
    for kind in ('object','collection'):
        p.add_argument('--region-core-'+kind,action='append',type=per_region,default=[],
                       metavar='NAME=GLOB',help='Override core filters for one region. Repeat to add.')
    coverage = p.add_mutually_exclusive_group()
    coverage.add_argument('--region', action='append', type=region, default=[], metavar='NAME:x0,x1,y0,y1,z0,z1')
    coverage.add_argument('--whole-skin', action='store_true', help='Treat all selected skin as requiring coverage.')
    p.add_argument('--samples', type=int, choices=(1,4,7), default=4, help='Samples per evaluated skin triangle.')
    p.add_argument('--sample-limit', type=int, default=0, help='Deterministic point budget per region. 0 = all.')
    p.add_argument('--azimuths', type=int, default=8, help='Horizontal directions per elevation. 0 disables.')
    p.add_argument('--elevations', type=lambda s:[finite(x) for x in s.split(',')], default=[-18.,0.,18.])
    p.add_argument('--poles', action='store_true', help='Add +Z and -Z.')
    p.add_argument('--no-normal', action='store_true', help='Omit surface-normal directions.')
    p.add_argument('--max-distance-mm', type=finite, help='Limit local core coverage distance, not assembled visibility.')
    p.add_argument('--epsilon-mm', type=finite, default=.008, help='Skin self-ray offset, not an intersection tolerance.')
    p.add_argument('--mm-per-unit', type=finite, help='Override scene unit_settings.scale_length * 1000.')
    p.add_argument('--examples', type=int, default=6)
    p.add_argument('--frame', type=int, help='Evaluate this frame, then restore the initial time.')
    p.add_argument('--clearance-stride', type=int, default=0, metavar='N',
                   help='Report nearest-body distance at every Nth evaluated garment vertex. 0 disables. No threshold.')
    p.add_argument('--strict', action='store_true', help='Raise after writing report on contact or a core leak.')
    p.add_argument('--out', required=True, type=Path)
    a = p.parse_args(argv)
    for role in ('skin','cloth'):
        if not (getattr(a,role+'_collection') or getattr(a,role+'_object')):
            p.error('Supply --'+role+'-collection and/or --'+role+'-object')
    if len({n for n,_ in a.region}) != len(a.region):
        p.error('Region labels must be unique.')
    if (a.core_collection or a.core_object) and not (a.region or a.whole_skin):
        p.error('Core filters need --region or --whole-skin.')
    for label,_ in [*a.region_core_object,*a.region_core_collection]:
        if label not in ([x for x,b in a.region] if not a.whole_skin else ['whole']):
            p.error('Unknown region for --region-core: '+label)
    if a.frame is not None and not -1048574 <= a.frame <= 1048574:
        p.error('Frame outside the Blender timeline.')
    if a.clearance_stride < 0:
        p.error('Use a non-negative clearance stride.')
    if a.azimuths < 0 or a.sample_limit < 0 or a.examples < 1 or any(not -90 < el < 90 for el in a.elevations):
        p.error('Bad sampling options. Use --poles for vertical rays.')
    if a.no_normal and not (a.azimuths or a.poles):
        p.error('No ray direction selected.')
    if any(x is not None and x <= 0 for x in [a.epsilon_mm,a.mm_per_unit,a.max_distance_mm]):
        p.error('Distances and scale must be positive.')
    if a.out.suffix.lower() != '.json' or not a.out.parent.is_dir():
        p.error('Choose a .json report in an existing directory.')
    return a

def select(scene, a, role):
    """Resolve exact names first, then case-sensitive shell globs. Union matches."""
    collections = [scene.collection, *scene.collection.children_recursive]
    chosen = {}
    for kind,pool in [('collection',collections), ('object',list(scene.objects))]:
        for pat in getattr(a,role+'_'+kind):
            matches = [o for o in pool if o.name == pat] or [o for o in pool if fnmatch.fnmatchcase(o.name,pat)]
            if not matches:
                raise ValueError(f'{role} {kind} pattern matched nothing: {pat}')
            group = [o for c in matches for o in c.all_objects] if kind=='collection' else matches
            meshes = [o for o in group if o.type in GEOMETRY]
            if not meshes:
                raise ValueError(f'{role} {kind} does not contain a supported surface: {pat}')
            for o in meshes:
                if o.name in chosen and chosen[o.name] != o:
                    raise ValueError(f'Ambiguous object from linked libraries: {o.name}')
                chosen[o.name] = o
    return chosen

def render_candidates(layer):
    """Use only paths that are not excluded or hidden for render."""
    names = set()
    def walk(lc):
        if lc.exclude or lc.collection.hide_render:
            return
        names.update(o.name for o in lc.collection.objects if not o.hide_render)
        for c in lc.children:
            walk(c)
    walk(layer.layer_collection)
    return names

def mesh(o,dg,scale):
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    try:
        if not m or not len(m.polygons):
            raise ValueError('No evaluated surface: '+o.name)
        flat = np.empty(3*len(m.vertices),np.float32)
        m.vertices.foreach_get('co',flat)
        mat = np.asarray(ev.matrix_world)
        v = (flat.reshape(-1,3) @ mat[:3,:3].T + mat[:3,3])*scale
        m.calc_loop_triangles()
        ti = np.empty(3*len(m.loop_triangles),np.int32)
        m.loop_triangles.foreach_get('vertices',ti)
        f = ti.reshape(-1,3)
        det = np.linalg.det(mat[:3,:3])
        if not np.isfinite(det) or det == 0:
            raise ValueError('Singular object transform: '+o.name)
        if det < 0:
            f = f[:,[0,2,1]]
        if not np.isfinite(v).all():
            raise ValueError('Nonfinite vertices: '+o.name)
        xyz = v[f]
        keep = np.linalg.norm(np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]),axis=1)>1e-10
        if not np.any(keep):
            raise ValueError('Only degenerate triangles: '+o.name)
        return v,f[keep]
    finally:
        ev.to_mesh_clear()

def merge(pieces):
    vs,fs,n = [],[],0
    for v,f in pieces:
        vs.append(v)
        fs.append(f+n)
        n += len(v)
    return np.vstack(vs),np.vstack(fs)

def tree(data):
    v,f = data
    return BVHTree.FromPolygons(v.tolist(),f.tolist(),all_triangles=True)

def xyz(q):
    return np.asarray(q).round(5).tolist()

def bounds(q):
    return [xyz(q.min(0)),xyz(q.max(0))]

def intersections(skin,cloth,body,nmax):
    """BVH triangle-pair overlap, grouped by both participants. Centroids localize a pair."""
    ends = np.cumsum([len(g[1]) for g in skin.values()])
    skin_names = list(skin)
    records = []
    for name,data in cloth.items():
        hits = tree(data).overlap(body)
        if not hits:
            continue
        a,b = np.array(hits,dtype=np.int64).T
        owner = np.searchsorted(ends,b,side='right')
        v,f = data
        for ix in np.unique(owner):
            use = owner==ix
            ia,ib = np.unique(a[use]),np.unique(b[use])
            centers = v[f[ia]].mean(1)
            records.append(dict(cloth=name,skin=skin_names[ix],pairs=int(use.sum()),
                                cloth_triangles=len(ia),skin_triangles=len(ib),
                                cloth_centroid_box_mm=bounds(centers),
                                examples_mm=xyz(centers[:nmax])))
    return records

def probes(skin,box,count,limit):
    """Select only triangles whose box intersects the requested box, then test each point."""
    v,f = skin
    tri = v[f]
    if box is not None:
        lo,hi = np.asarray(box[::2]),np.asarray(box[1::2])
        tri = tri[np.all((tri.max(1)>=lo)&(tri.min(1)<=hi),axis=1)]
    c = tri.mean(1)
    n = np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    n /= np.linalg.norm(n,axis=1)[:,None]
    candidates = [c]
    if count>=4:
        candidates.extend(.82*tri[:,j]+.18*c for j in range(3))
    if count==7:
        candidates.extend(.48*tri[:,j]+.48*tri[:,(j+1)%3]+.04*c for j in range(3))
    points = np.vstack(candidates)
    normals = np.tile(n,(count,1))
    if box is not None:
        keep = np.all((points>=lo)&(points<=hi),axis=1)
        points,normals = points[keep],normals[keep]
    available = len(points)
    if limit and available>limit:
        ids = np.floor((np.arange(limit)+.5)*available/limit).astype(int)
        points,normals = points[ids],normals[ids]
    return points,normals,available

def directions(a):
    if not a.no_normal:
        yield None
    for el in sorted(set(a.elevations)):
        pitch = math.radians(el)
        for i in range(a.azimuths):
            yaw = math.tau*i/a.azimuths
            yield Vector((math.sin(yaw)*math.cos(pitch),-math.cos(yaw)*math.cos(pitch),math.sin(pitch)))
    if a.poles:
        yield Vector((0,0,-1))
        yield Vector((0,0,1))

def coverage(a,zone,box,skin,body,core,all_clothes):
    points,normals,available = probes(skin,box,a.samples,a.sample_limit)
    if not len(points):
        raise ValueError(f'No evaluated samples in {zone}. Check units, bounds and pose.')
    counts = np.zeros(len(points),np.int32)
    subsets = {k:dict(rays=0,examples=[]) for k in ('isolated','assembled')}
    flags = {k:np.zeros(len(points),bool) for k in subsets}
    blocked = 0
    def miss(which,i,d):
        row = subsets[which]
        row['rays'] += 1
        if not flags[which][i] and len(row['examples'])<a.examples:
            row['examples'].append(dict(world_mm=xyz(points[i]),toward_observer=xyz(d)))
        flags[which][i] = True
    for direction in directions(a):
        if direction is None:
            ids = np.arange(len(points))
        else:
            facing = normals@np.asarray(direction)
            ids = np.flatnonzero((facing>1e-4)&(facing<.999999 if not a.no_normal else True))
        counts[ids] += 1
        for ix in ids:
            i = int(ix)
            p = Vector(points[i])
            d = direction if direction is not None else Vector(normals[i])
            # Do not offset the cloth ray. Very close thin layers still count.
            if (core.ray_cast(p,d,a.max_distance_mm) if a.max_distance_mm else core.ray_cast(p,d))[0] is not None:
                continue
            if body.ray_cast(p+d*a.epsilon_mm,d)[0] is not None:
                blocked += 1
                continue
            miss('isolated',i,d)
            if all_clothes.ray_cast(p,d)[0] is None:
                miss('assembled',i,d)
    if not counts.any():
        raise ValueError(f'No outward rays for {zone}. Enable normals or change the directions.')
    for k,val in subsets.items():
        val['points'] = int(flags[k].sum())
        if val['points']:
            val['box_mm'] = bounds(points[flags[k]])
    return dict(box_mm=box,available=available,sampled=len(points),tested_points=int((counts>0).sum()),
                rays=int(counts.sum()),self_occluded_after_core_miss=blocked,**subsets)

def clearance(cloth,body,stride):
    out={}
    for name,(v,f) in cloth.items():
        # Only vertices that participate in a triangle count. No loose-vertex false alarms.
        ids=np.unique(f)[::stride]
        distance,vid=min((float(body.find_nearest(v[i])[3]),int(i)) for i in ids)
        out[name]=dict(samples=len(ids),unsigned_min_mm=round(distance,6),vertex=vid,world_mm=xyz(v[vid]))
    return out

def run(a):
    if not bpy.app.background:
        raise RuntimeError('Use a new Blender background process.')
    scene = bpy.context.scene
    old = (scene.frame_current,scene.frame_subframe)
    try:
        if a.frame is not None:
            scene.frame_set(a.frame)
        return evaluate(a)
    finally:
        if a.frame is not None:
            scene.frame_set(old[0], subframe=old[1])

def evaluate(a):
    started = time.perf_counter()
    scene = bpy.context.scene
    scale = a.mm_per_unit or scene.unit_settings.scale_length*1000.
    selected = {key:select(scene,a,key) for key in ('skin','cloth','core')}
    per_zone={}
    for label,_ in [*a.region_core_object,*a.region_core_collection]:
        if label in per_zone:continue
        sub=argparse.Namespace(core_object=[p for n,p in a.region_core_object if n==label],
                               core_collection=[p for n,p in a.region_core_collection if n==label])
        key='core@'+label
        selected[key]=select(scene,sub,'core')
        per_zone[label]=key
    if set(selected['skin']) & set(selected['cloth']):
        raise ValueError('Skin and garment selections must be disjoint.')
    for key in ['core', *per_zone.values()]:
        if not set(selected[key]) <= set(selected['cloth']):
            raise ValueError(f'{key} must be a subset of selected garments.')
    layer = bpy.context.view_layer
    layer.update()
    valid = render_candidates(layer)
    graph = bpy.context.evaluated_depsgraph_get()
    skipped = {}
    for role in selected:
        if not selected[role]:
            continue
        skipped[role] = sorted(set(selected[role])-valid)
        selected[role] = {n:o for n,o in selected[role].items() if n in valid}
        if not selected[role]:
            raise ValueError('No active geometry remains for '+role)
    data = {role:{n:mesh(o,graph,scale) for n,o in selected[role].items()} for role in ('skin','cloth')}
    skin = merge(data['skin'].values())
    body = tree(skin)
    contacts = intersections(data['skin'],data['cloth'],body,a.examples)
    gaps=clearance(data['cloth'],body,a.clearance_stride) if a.clearance_stride else {}
    zones = [('whole',None)] if a.whole_skin else a.region
    visibility = {}
    if zones:
        all_clothes = tree(merge(data['cloth'].values()))
        default_core = tree(merge(data['cloth'][n] for n in selected['core'])) if selected['core'] else all_clothes
        for name,box in zones:
            key=per_zone.get(name)
            core=tree(merge(data['cloth'][n] for n in selected[key])) if key else default_core
            visibility[name] = coverage(a,name,box,skin,body,core,all_clothes)
            visibility[name]['core_key']=key or ('core' if selected['core'] else 'cloth')
    exposure = any(v['isolated']['points'] for v in visibility.values())
    result = dict(source=bpy.data.filepath or 'in-memory',frame=scene.frame_current,subframe=scene.frame_subframe,
                  blender=bpy.app.version_string,scene=scene.name,view_layer=layer.name,clearance=gaps,
                  world_mm_per_unit=scale,skin_box_mm=bounds(skin[0]),selected={k:list(v) for k,v in selected.items()},
                  skipped=skipped,settings={k:v for k,v in vars(a).items() if k!='out'},
                  triangle_pairs=sum(r['pairs'] for r in contacts),contacts=contacts,coverage=visibility,
                  scope='contacts_and_sampled_coverage' if zones else 'contacts_only',
                  passed=not contacts and not exposure,elapsed_s=round(time.perf_counter()-started,3))
    return result

def main(argv):
    a = parse(argv)
    result = run(a)
    a.out.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf-8')
    print('Garment audit:',result['scope'],'passed',result['passed'],'contact pairs',result['triangle_pairs'],
          'zones',len(result['coverage']),'report',a.out,flush=True)
    if a.strict and not result['passed']:
        raise RuntimeError('Review garment report: '+str(a.out))
    return result

if __name__=='__main__':
    main(sys.argv[sys.argv.index('--')+1:])


