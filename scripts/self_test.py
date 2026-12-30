"""Background end-to-end verification on fresh generated figures. Pass --deep for final-cage checks."""
from pathlib import Path
import argparse
import json
import sys
from dataclasses import replace
import math
import tempfile

import bpy
import numpy as np
if __package__:
    from . import builder as kit
else:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import builder as kit

def require(condition,msg):
    if not condition:
        raise RuntimeError('Test failed: '+str(msg))

def run(deep):
    if not bpy.app.background:
        raise RuntimeError('Run this test in an isolated background process only')
    passes={}
    for label,preset,armed,custom in [
        ('guard','guard',False,None),('runner','runner',False,None),
        ('grip','guard',True,None),('draft','guard',False,'runner')]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        cfg=replace(kit.default(preset),holding=armed)
        plate=None
        if custom:
            plate=kit.turnaround.read(custom)
            cfg=replace(cfg,height=plate.height)
        root=kit.create(cfg,plate=plate)
        studio=kit.turnaround.guides(root)
        require(len(studio)==3 and len({o.data for o in studio})==1 and studio[0].data.packed_file,'packed reference')
        body=kit.body(root)
        orig=kit.positions(body.data)
        r=kit.inspect_character(root,deep)
        require(r['result']=='PASS',str(r['issues'])+str(r['review']))
        require(r['topology']['original_HM08_connectivity'],'original face cycles')
        row={'connectivity':True,'result':r['result']}
        if not armed:
            alignment=r['pose']['alignment']
            require(abs(alignment['head_off_axis_mm'])<1.,'head displacement')
            require(abs(alignment['pairs']['shoulder']['level_difference_mm'])<1.,'shoulders')
            require(abs(alignment['pairs']['hip']['level_difference_mm'])<1.,'hips')
            row['max_error_pct']=r['plate']['overlay']['max_error_pct']
            require(row['max_error_pct']<2.,'joint calibration')
            for axis in (0,1):
                root.rotation_euler[axis]=math.radians(9.)
                bpy.context.view_layer.update()
                tilted=kit.audit_pose.audit(body,upright=True)
                require(tilted['alignment']['result']=='FAIL','undetected tilt on axis '+str(axis))
                root.rotation_euler[axis]=0.
                bpy.context.view_layer.update()
            row['both_tilts_detected']=True
        else:
            row['grip']=r['pose']['grip']['sampled_nearest']
            require(r['pose']['contact_checks']['skin_vs_prop']==0,'sword collision')
        if not custom:
            new=replace(cfg,turn=12.,bend=10.,left_bend=6.,head=1.024,wrist=1.011)
            kit.shape(root,new)
            require(not np.array_equal(orig,kit.positions(body.data)),'parameter edit')
            kit.shape(root,cfg)
            require(np.allclose(orig,kit.positions(body.data),atol=1e-6),'cumulative deformation')
        body.data.vertices[241].co.x+=.021
        try:
            kit.shape(root,cfg)
        except ValueError as e:
            require('手动编辑' in str(e),'unexpected change error')
        else:
            raise RuntimeError('Hand edits were not preserved')
        row['manual_edit_preserved']=True
        passes[label]=row
        print(label,'PASS',flush=True)
    opposite=kit.audit_pose.bend(np.array([0.,0.,1.]),np.array([0.,-.15,.5]),np.array([0.,0.,0.]),np.array([0.,1.,0.]))
    require(opposite['status']=='REVERSED','inverted elbow')
    with tempfile.TemporaryDirectory() as td:
        f=Path(td)/'study.json'
        original=kit.turnaround.read('guard')
        inconsistent=json.loads(json.dumps(original.data))
        inconsistent['joints']['wrist'][2]-=82.
        f.write_text(json.dumps(inconsistent),encoding='utf-8')
        try:
            kit.turnaround.parse(f,image_file=original.path)
        except ValueError:
            pass
        else:
            raise RuntimeError('Conflicting front/back landmarks accepted')
    return dict(result='PASS',version=kit.VERSION,blender=bpy.app.version_string,deep=deep,
                reversed_elbow_detected=True,bad_landmark_rejected=True,actors=passes)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--out',required=True,type=Path)
    a.add_argument('--deep',action='store_true')
    options=a.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:])
    if options.out.exists() or options.out.suffix.lower()!='.json':
        a.error('Choose a fresh JSON file')
    report=run(options.deep)
    options.out.parent.mkdir(exist_ok=True,parents=True)
    with options.out.open('x',encoding='utf-8') as f:
        json.dump(report,f,indent=2,ensure_ascii=False,allow_nan=False)
    print('PASS',options.out,flush=True)
