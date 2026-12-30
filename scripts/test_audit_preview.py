"""Blender 4.5 background only. Pass path to the animation skill's hem_fixtures.py and a new directory."""
import bpy
import json
import sys
import copy
import runpy
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from audit_preview import inspect, require


def run(d):
    data={}
    for n in ['Reed','Cedar']:
        checks=json.loads((d/(n+'.json')).read_text(encoding='utf8'))
        plan=json.loads((d/(n+'-plan.json')).read_text(encoding='utf8'))
        base=dict(rig=checks['rig'],checks=checks,garments=plan['garments'],expected_clips=1)
        def fresh():
            require('FINISHED' in bpy.ops.wm.open_mainfile(filepath=str(d/(n+'.blend')),load_ui=False,use_scripts=False),'Load failed')
            return bpy.context.scene
        def test(key,scene,cfg,want=None):
            out=dict(issues=[])
            inspect(scene,cfg,out)
            issues=sorted({i['issue']for i in out['issues']})
            require(want in issues if want else not issues,'Unexpected issues '+key+str(issues))
            data[n+' '+key]=issues or [out['status']]
        scene=fresh()
        test('single-tier',scene,base)
        hem=plan['garments'][0]['object']
        rig=scene.objects[base['rig']]
        ob=scene.objects[hem]
        proxy=ob.copy()
        proxy.data=ob.data.copy()
        proxy.name='Preview_'+ob.name
        proxy.hide_viewport=True
        scene.collection.objects.link(proxy)
        pin=plan['garments'][0]['pin_group']
        cap=copy.deepcopy(base)
        cap.update(display={'pairs':{ob.name:proxy.name}},expected_proxies=1,expect_same_cage=[ob.name])
        test('clone',scene,cap)
        for target in (ob,proxy):
            target.shape_key_add(name='Basis')
            key=target.shape_key_add(name='Response',from_mix=False)
            key.data[1].co.y+=.002/scene.unit_settings.scale_length
        test('identical shape',scene,cap)
        key.data[1].co.y-=.002/scene.unit_settings.scale_length
        key.data[2].co.y+=.002/scene.unit_settings.scale_length
        test('displaced shape',scene,cap,'different_correction_delta')
        key.mute=True
        test('muted key',scene,cap,'mismatched_shape_controls')
        rig['OnlySomeActions']=0.
        cap['rig_properties']=['["OnlySomeActions"]']
        test('unkeyed',scene,cap,'unkeyed_control_on_switch')
        proxy.vertex_groups[pin].remove(list(range(len(proxy.data.vertices))))
        test('unanchored',scene,cap,'unanchored_or_locked_component')
        for g in proxy.vertex_groups:
            g.remove([0])
        test('unweighted',scene,cap,'unweighted')
        for mod in proxy.modifiers:
            if mod.type=='ARMATURE':
                mod.show_viewport=False
        test('disabled armature',scene,cap,'missing_or_wrong_armature')
        scene=fresh()
        del base['checks']['exclude'][next(iter(base['checks']['exclude']))]
        test('unlisted',scene,base,'incomplete_inventory')
        base['required_pairs']=[[hem,'unknown']]
        test('missing pair',scene,base,'missing_collision_pair')
    (d/'results.json').write_text(json.dumps(data,ensure_ascii=False,indent=1),encoding='utf8')
    print(len(data),'cases passed')


if __name__=='__main__':
    require(bpy.app.background,'Use background')
    fixture,folder=sys.argv[sys.argv.index('--')+1:]
    d=Path(folder).resolve()
    d.mkdir(parents=True,exist_ok=False)
    sys.argv=[fixture,'--',str(d)]
    runpy.run_path(fixture,run_name='__main__')
    run(d)

