"""Read-only Blender 4.5 preview/production-layer handoff; geometry intersections are a separate test."""
from pathlib import Path
import bpy
import argparse
import hashlib
import json
import math
import sys
import numpy as np


def require(ok, why):
    if not ok:
        raise ValueError(why)


def data(value):
    if isinstance(value, str):
        return json.loads(bpy.data.texts[value].as_string())
    return value


def digest(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()


def driver_info(key, rig, trouble):
    controls, entries = set(), []
    ad = key.animation_data
    if not ad:
        return [], controls
    for fc in ad.drivers:
        key.path_resolve(fc.data_path)
        dr = fc.driver
        deps = []
        if fc.mute or not dr.is_valid or not fc.is_valid:
            trouble('driver_disabled_or_invalid', key.name, fc.data_path)
        for var in dr.variables:
            targets = []
            for ref in var.targets:
                target = ref.id
                if target is None:
                    trouble('unresolved_target', key.name, fc.data_path)
                elif var.type == 'SINGLE_PROP':
                    target.path_resolve(ref.data_path)
                    if target == rig:
                        controls.add(ref.data_path)
                if target and ref.bone_target and getattr(target,'type','') == 'ARMATURE':
                    require(ref.bone_target in target.pose.bones, 'Missing target bone '+ref.bone_target)
                targets.append([target.name if target else None, ref.data_path, ref.bone_target,
                                ref.transform_type, ref.transform_space, ref.rotation_mode])
            deps.append([var.name, var.type, targets])
        entries.append([fc.data_path, fc.array_index, dr.type, dr.expression if dr.type=='SCRIPTED' else '', deps])
    return sorted(entries), controls


def signature(o, rig, pin, trouble):
    raw = o.data
    n = len(raw.vertices)
    require(n>0 and len(raw.polygons)>0, 'Empty mesh '+o.name)
    edges = np.empty((len(raw.edges), 2), np.int32)
    raw.edges.foreach_get('vertices', edges.ravel())
    topo = hashlib.sha256(n.to_bytes(8,'little') + edges.tobytes()).hexdigest()
    modifiers, arms = [], []
    for mod in o.modifiers:
        item = dict(name=mod.name, type=mod.type, viewport=mod.show_viewport, render=mod.show_render)
        if mod.type == 'ARMATURE':
            item.update(rig=mod.object.name if mod.object else None, groups=mod.use_vertex_groups,
                        dual_quaternion=mod.use_deform_preserve_volume, mask=mod.vertex_group, envelopes=mod.use_bone_envelopes)
            if mod.show_viewport:
                arms.append(mod.object)
        elif mod.type == 'SUBSURF':
            item.update(level=mod.levels)
        elif mod.type == 'LATTICE':
            item.update(lattice=mod.object.name if mod.object else None)
        elif mod.type == 'NODES':
            item.update(tree=mod.node_group.name if mod.node_group else None)
        modifiers.append(item)
    rec = dict(vertices=n, edges=len(edges), topology=topo, modifiers=modifiers,
               active_armatures=[a.name if a else None for a in arms])
    if arms:
        groups={g.index:g.name for g in o.vertex_groups
                if g.name in rig.data.bones and rig.data.bones[g.name].use_deform}
        rows = [sorted((groups[g.group], round(g.weight,7)) for g in v.groups
                       if g.group in groups and g.weight>0) for v in raw.vertices]
        sums=np.array([sum(w for bone,w in row) for row in rows])
        zero=np.flatnonzero(sums<1.e-6)
        rec['weights']=dict(digest=digest(rows), missing=len(zero), missing_examples=zero[:8].tolist(),
                            max_influences=max(map(len, rows)), outside_unit_sum=int(np.sum(abs(sums-1)>.001)),
                            groups=sorted({bone for row in rows for bone,w in row}))
    if pin:
        require(('pin_group' in pin)!=('pin_above_mm' in pin),'One pin method required for '+o.name)
        if 'pin_group' in pin:
            index=o.vertex_groups[pin['pin_group']].index
            w=np.array([next((g.weight for g in v.groups if g.group==index),0.) for v in raw.vertices])
        else:
            unit=1000*bpy.context.scene.unit_settings.scale_length
            w=np.array([float((o.matrix_world@v.co).z*unit>=pin['pin_above_mm']) for v in raw.vertices])
        adj=[[] for _ in range(n)]
        for i,j in edges:
            adj[i].append(j)
            adj[j].append(i)
        seen=set()
        parts=[]
        for root in range(n):
            if root in seen:
                continue
            queue=[root]
            seen.add(root)
            for i in queue:
                for j in adj[i]:
                    if j not in seen:
                        seen.add(j)
                        queue.append(int(j))
            fixed=int((w[queue]>=.999).sum())
            free=int((w[queue]<=.001).sum())
            parts.append(dict(first=root,total=len(queue),fixed=fixed,free=free))
            if not fixed or not free:
                trouble('unanchored_or_locked_component',o.name,root)
        rec['pins']=dict(parts=parts,digest=hashlib.sha256(w.astype('f').tobytes()).hexdigest())
    keys=raw.shape_keys
    controls=set()
    rec['shapes']=[]
    rec['key_nla']=[]
    if keys:
        rec['relative']=keys.use_relative
        rec['drivers'],controls=driver_info(keys,rig,trouble)
        if o.show_only_shape_key:
            trouble('solo_key_enabled',o.name,o.active_shape_key_index)
        if keys.animation_data:
            ad=keys.animation_data
            rec['key_action']=ad.action.name if ad.action else None
            rec['key_nla']=[t.name for t in ad.nla_tracks if not t.mute]
            if rec['key_nla']:
                trouble('unresolved_nla',o.name,rec['key_nla'])
        arr=np.empty((n,3),'f')
        for k in keys.key_blocks:
            k.data.foreach_get('co',arr.ravel())
            require(np.isfinite(arr).all(),'Nonfinite shape '+o.name+' '+k.name)
            if k==keys.reference_key:
                basis=arr.copy()
                continue
            rec['shapes'].append(dict(name=k.name,mute=k.mute,group=k.vertex_group,
                                      relative=k.relative_key.name,minimum=k.slider_min,maximum=k.slider_max,
                                      max_offset=float(np.linalg.norm(arr-basis,axis=1).max())))
    return rec,controls


def shape_delta(first, second, mm):
    """Compare corrective displacements, not the different baked base positions."""
    def coords(block, out):
        block.data.foreach_get('co',out.ravel())
        return out
    a,b=(o.data.shape_keys for o in (first,second))
    x=np.empty((len(first.data.vertices),3),'f')
    y=np.empty_like(x)
    basis=coords(a.reference_key,x)-coords(b.reference_key,y)
    for ka,kb in zip(a.key_blocks,b.key_blocks):
        if ka!=a.reference_key:
            d=coords(ka,x)-coords(kb,y)-basis
            yield float(np.linalg.norm(d,axis=1).max())*mm,ka.name


def curves(owner, name, slot=None):
    a=bpy.data.actions[name]
    slots=[s for s in a.slots if not slot or s.identifier==slot]
    require(len(slots)==1 and slots[0].target_id_type in ('UNSPECIFIED',owner.id_type),'Wrong or ambiguous slot '+name)
    paths=set()
    for layer in a.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                if bag.slot_handle!=slots[0].handle:
                    continue
                for fc in bag.fcurves:
                    if fc.mute or (fc.group and fc.group.mute) or not(len(fc.keyframe_points)+len(fc.sampled_points)):
                        continue
                    value=owner.path_resolve(fc.data_path)
                    require(fc.array_index<(len(value) if hasattr(value,'__len__') else 1),'Bad component '+name+' '+fc.data_path)
                    paths.add(fc.data_path)
    require(paths,'No active curves for '+name)
    return paths

def inspect(scene,cfg,out):
    def trouble(reason, name, details):
        out['issues'].append(dict(issue=reason,object=name,detail=details))

    require(not set(cfg)-{'rig','display','subdivision_cap','catalog','checks','garments','skinned',
                          'rig_properties','required_pairs','expected_clips','companion_actions',
                          'expect_same_cage','expected_proxies'},'Unknown configuration fields')
    rig=scene.objects[cfg['rig']]
    require(rig.type=='ARMATURE' and rig.visible_get() and rig.data.pose_position=='POSE','Expected a visible posing rig')
    if rig.animation_data and any(not t.mute for t in rig.animation_data.nla_tracks):
        trouble('unresolved_nla',rig.name,'Active NLA tracks')
    display=data(cfg.get('display',{}))
    require(not set(display)-{'pairs','lattices'},'Display accepts pairs and lattices')
    pairs=display.get('pairs',{})
    require(isinstance(pairs,dict) and len(set(pairs.values()))==len(pairs)
            and not set(pairs)&set(pairs.values()),'Proxy list must be one-to-one')
    require(len(pairs)==cfg.get('expected_proxies',len(pairs)), 'Proxy count mismatch')
    for n in [*pairs,*pairs.values()]:
        require(scene.objects[n].type=='MESH','Invalid mesh '+n)
    for n in display.get('lattices',[]):
        require(scene.objects[n].type=='LATTICE','Invalid lattice '+n)
    checks=cfg['checks']
    require(checks.get('rig',rig.name)==rig.name,'Check list belongs to another rig')
    roles=checks['roles']
    require(isinstance(roles,dict) and roles and all(type(x)==list and x for x in roles.values()),'Explicit object lists required')
    names=[n for group in roles.values() for n in group]
    excluded=checks.get('exclude',{})
    require(len(names)==len(set(names)) and not set(names)&set(excluded),'Duplicate or excluded mesh')
    require(all(isinstance(v,str) and v.strip() for v in excluded.values()),'Missing exclusion reason')
    require(not (set(names)|set(excluded))&set(pairs.values()),'Use production names for checks and exclusions')
    coverage=set()
    for p in checks['pairs']:
        require(not set(p)-{'inner','outer','mode','gap_mm'},'Unknown collision pair fields')
        gap=p.get('gap_mm',0)
        require(type(gap) in (int,float) and math.isfinite(gap) and gap>=0,'Check gap_mm')
        ia,ib=p['inner'],p['outer']
        require(ia!=ib or gap==0,'Self gap is unsupported')
        require(p.get('mode','surface') in ('self','surface','solid') and (ia==ib)==(p.get('mode')=='self'),'Bad pair mode')
        for n in roles[ia]:
            for m in roles[ib]:
                if ia==ib and n!=m:
                    continue
                key=tuple(sorted([n,m]))
                require(key not in coverage,'Duplicate pair '+str(key))
                coverage.add(key)
    require(coverage and set(names)=={n for pair in coverage for n in pair},'Object without any collision rule')
    pinned={i['object']:i for i in cfg.get('garments',[])}
    require(len(pinned)==len(cfg.get('garments',[])) and set(pinned)<=set(names),'Duplicate or unchecked garment')
    for n,m in cfg.get('required_pairs',[]):
        if tuple(sorted([n,m])) not in coverage:
            trouble('missing_collision_pair',n,m)
    protected=set(cfg.get('skinned',names)) | set(pinned)
    require(protected<=set(names)|set(pairs),'Unknown skinned mesh')
    bank=data(cfg.get('catalog',{}))
    if bank:
        require(not any(k in checks for k in ('clips','start','end')),'Choose catalog or explicit clips')
    clips=bank.get('bank',checks.get('clips',[]))
    require(clips and len(clips)==cfg.get('expected_clips',len(clips)),'Wrong clip count')
    expanded=[]
    for i,row in enumerate(clips):
        action=row.get('act',row.get('action'))
        a=bpy.data.actions[action]
        lo=row.get('a',row.get('start',math.floor(a.frame_range[0])))
        hi=row.get('z',row.get('end',math.ceil(a.frame_range[1])))
        require(type(lo)==type(hi)==int and math.floor(a.frame_range[0])<=lo<=hi<=math.ceil(a.frame_range[1]),'Bad interval '+a.name)
        require(not row.get('glob'),'Expand clips explicitly before preflight')
        record=dict(index=i,name=row.get('name',a.name),action=a.name,start=lo,end=hi,slot=row.get('slot'),loop=row.get('loop'))
        expanded.append(record)
    require(len({x['name'] for x in expanded})==len(expanded),'Duplicate clip label')
    controls=set(cfg.get('rig_properties',[]))
    companions=bank.get('companions',{})
    require(not companions or cfg.get('companion_actions'),'Map companion tracks to the relevant actions')
    local_companions={}
    for i,row in enumerate(clips):
        for link in row.get('companions',[]):
            require(not set(link)-{'object','action','slot'},'Unknown companion fields')
            target=link['object']
            require(target not in pairs.values(),'Declare production mesh for companion')
            local_companions.setdefault(target,[]).append((i,link['action'],link.get('slot')))
    require(set(cfg.get('companion_actions',[]))<={x['action'] for x in expanded},'Unknown companion owner action')
    require(not set(companions)&set(pairs.values()),'Expected production names for companion keys')
    targets=set(names)|set(pairs)|set(companions)|set(local_companions)
    for name in set(targets):
        if name not in scene.objects:
            raise ValueError('Missing object '+name)
    out.update(catalog=expanded,display=display,collision_pair_count=len(coverage),unit_mm=1000*scene.unit_settings.scale_length,
               rig=rig.name,tiers={},objects={},mapping={},exclude=excluded)
    caps=cfg.get('subdivision_cap',{})
    require(set(caps)<=targets and all(type(level)==int and 0<=level<=11 for level in caps.values()),'Bad subdivision cap')
    for mode in (['production','preview'] if pairs or caps or display.get('lattices') else ['production']):
        fast=mode=='preview'
        rename=pairs if fast else {}
        for n,z in pairs.items():
            scene.objects[n].hide_viewport=fast
            scene.objects[z].hide_viewport=not fast
        for n in display.get('lattices',[]):
            scene.objects[n].hide_viewport=fast
        if fast:
            for n,level in caps.items():
                mods=[m for m in scene.objects[rename.get(n,n)].modifiers if m.type=='SUBSURF' and m.show_viewport]
                require(mods,'No active subdivision for '+n)
                for m in mods:
                    m.levels=min(m.levels,level)
        bpy.context.view_layer.update()
        visible={o.name for o in scene.objects if o.type=='MESH' and o.visible_get()}
        expected={rename.get(n,n) for n in names}
        skip={rename.get(n,n) for n in excluded}
        missing=(expected|skip|{rename.get(n,n)for n in targets})-visible
        extra=visible-expected-skip
        entry=out['tiers'][mode]=dict(roles={k:[rename.get(n,n) for n in arr] for k,arr in roles.items()},
                                       missing=sorted(missing),unlisted=sorted(extra),companions={},evaluated={})
        entry['clip_companions']=[]
        if missing or extra:
            trouble('incomplete_inventory',mode,dict(missing=sorted(missing),unlisted=sorted(extra)))
        dg=bpy.context.evaluated_depsgraph_get()
        for n in sorted(targets):
            actual=rename.get(n,n)
            o=scene.objects[actual]
            require(o.type=='MESH',actual+' is not a mesh')
            if actual not in out['objects']:
                rec,refs=signature(o,rig,pinned.get(n),trouble)
                out['objects'][actual]=rec
                controls.update(refs)
                if n in protected:
                    if rec['active_armatures']!=[rig.name]:
                        trouble('missing_or_wrong_armature',actual,rec['active_armatures'])
                    if rec.get('weights',{}).get('missing'):
                        trouble('unweighted',actual,rec['weights']['missing_examples'])
                    if rec.get('weights',{}).get('outside_unit_sum'):
                        trouble('non_unit_weights',actual,rec['weights']['outside_unit_sum'])
                    if any(m['type']=='ARMATURE' and m['viewport'] and not m['groups'] for m in rec['modifiers']):
                        trouble('armature_vertex_groups_disabled',actual,'Check weight binding')
            if o.visible_get():
                ev=o.evaluated_get(dg)
                count=len(ev.data.vertices)
                entry['evaluated'][actual]=dict(vertices=count,faces=len(ev.data.polygons),
                        subdivisions=[m.levels for m in o.modifiers if m.type=='SUBSURF' and m.show_viewport])
                if not count or not ev.data.polygons:
                    trouble('empty_evaluated_mesh',actual,mode)
            for index,action,slot in local_companions.get(n,[]):
                keys=o.data.shape_keys
                require(keys is not None,'Missing shape keys '+actual)
                curves(keys,action,slot)
                entry['clip_companions'].append(dict(index=index,object=actual,action=action,slot=slot))
            if n in companions:
                keys=o.data.shape_keys
                require(keys is not None,'Missing shape keys '+actual)
                curves(keys,companions[n])
                entry['companions'][actual]=companions[n]
    require(set(cfg.get('expect_same_cage',[]))<=set(pairs),'Unknown same-cage requirement')
    for n,z in pairs.items():
        a,b=[out['objects'][v] for v in (n,z)]
        same=a['topology']==b['topology']
        out['mapping'][n]=dict(proxy=z,same_cage=same)
        if not same and n in cfg.get('expect_same_cage',[]):
            trouble('cage_changed',n,z)
        for k in ['active_armatures','relative','drivers','key_action','key_nla']+(['pins','weights'] if same else []):
            if a.get(k)!=b.get(k):
                trouble('mismatched_'+k,n,z)
        def schema(rec):
            return [{k:v for k,v in row.items()if k!='max_offset'}for row in rec['shapes']]
        if schema(a)!=schema(b):
            trouble('mismatched_shape_controls',n,z)
        elif same and a['shapes']:
            error,key=max(shape_delta(scene.objects[n],scene.objects[z],out['unit_mm']))
            out['mapping'][n].update(peak_delta_mm=error,peak_key=key)
            if error>.05:
                trouble('different_correction_delta',n,dict(key=key,peak_mm=error))
    out['property_paths']=sorted(controls)
    for path in controls:
        rig.path_resolve(path)
    cache={}
    for row in expanded:
        k=(row['action'],row['slot'])
        if k not in cache:
            cache[k]=curves(rig,*k)
        row['missing_controls']=sorted(controls-cache[k])
        if row['missing_controls']:
            trouble('unkeyed_control_on_switch',row['name'],row['missing_controls'])
    out['action_count']=len(cache)
    out['clip_count']=len(expanded)
    out['companion_actions']=cfg.get('companion_actions',[])
    out['status']='REVIEW' if out['issues'] else 'READY'


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('blend',type=Path)
    ap.add_argument('--profile',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--strict',action='store_true')
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(bpy.app.background and args.out.suffix=='.json' and not args.out.exists(),'Background and new JSON required')
    report=dict(status='ERROR',issues=[],source=str(args.blend.resolve()),
                scope='Inventory, modifier and control handoff only. No motion samples or collision verdict.')
    try:
        cfg=json.loads(args.profile.read_text(encoding='utf-8-sig'))
        require(args.blend.is_file() and args.blend.suffix.lower()=='.blend','Use a saved blend file')
        require('FINISHED'in bpy.ops.wm.open_mainfile(filepath=str(args.blend.resolve()),load_ui=False,use_scripts=False),'Load failed')
        report['profile']=cfg
        inspect(bpy.context.scene,cfg,report)
    except Exception as exc:
        report['error']=str(exc)
        import traceback
        traceback.print_exc()
    args.out.parent.mkdir(exist_ok=True,parents=True)
    with args.out.open('x',encoding='utf8')as fp:
        json.dump(report,fp,ensure_ascii=False,allow_nan=False,indent=1)
    print(report['status'],len(report['issues']),args.out)
    if report['status']=='ERROR' or args.strict and report['status']!='READY':
        raise RuntimeError('Check '+str(args.out))


if __name__=='__main__':
    main()
