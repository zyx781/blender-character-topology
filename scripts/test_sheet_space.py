"""Run with factory Blender 4.5 -b --factory-startup --disable-autoexec --python-exit-code 1 -P <this file>."""
import sys
from copy import deepcopy
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import bpy
import numpy as np
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sheet_space import Sheet, NAMES
from setup_orthographic_refs import build
from fit_landmarks import marks,review,field,profiles,stats,triangle_safety
from body_from_sheet import read_targets,garment_limits
from fit_landmarks import check_profiles
from pick_sheet_vertices import propose
from project_sheet import raster,stats as area,white_masks

HERE=Path(__file__).resolve().parents[1]/'assets'/'turnarounds'

def bad(expected,fn,*args):
    try:
        fn(*args)
    except (ValueError,FileExistsError) as e:
        assert expected in str(e),(expected,str(e))
    else:
        raise AssertionError('Failed to reject '+expected)


def run():
    assert bpy.app.background and not bpy.data.filepath
    cfg=dict(height_m=1.75,nominal_cm=175,page=[900,540],baseline=520,skull=30,centers=[150,450,750],
             profile='right',registration={'back':dict(ground=[749,520],up_hint=[753,30],evidence='fixture')})
    s=Sheet(cfg)
    p=np.array([45,-63,1420])
    assert s.project('front',p)[0]>150 and s.project('side',p)[0]>450 and s.project('back',p)[0]<750
    for v in NAMES:
        for i,x in s.unproject(v,s.project(v,p).tolist()).items():
            assert abs(x-p[i])<1e-7
    assert Sheet(dict(cfg,footwear_px=10)).project('front',[0,0,0])[1]==510
    for kw,why in [({'page':[1,0]},'page'),({'nominal_cm':174},'height'),({'footwear_px':490},'footwear'),
                   ({'profile':'sideways'},'facing'),({'skull':520},'skull'),({'profile_facing':'left'},'Conflicting'),
                   ({'registration':{'front':{'ground':[150,520]}}},'source of the centreline')]:
        bad(why,Sheet,dict(cfg,**kw))
    bad('outside',s.pixel,'front',[700,1])
    with TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for name in ('guard','runner'):
            record=HERE/(name+'.json')
            original=HERE/(name+'.png')
            legacy=json.loads(record.read_text(encoding='utf8'))
            old=Sheet(legacy,original)
            assert old.profile=='left'
            bad('hash',Sheet,dict(legacy,sha256='old'),original)
            test=dict(legacy,pose='neutral_symmetric',body_note='fixture',footwear_px=10,profile_facing='right')
            read_targets(test,Sheet(test))
            bad('neutral',read_targets,dict(test,pose='jump'),old)
            altered=deepcopy(test)
            altered['joints']['wrist'][2]-=65
            bad('Inconsistent',read_targets,altered,old)
            test['registration']={'back':{'ground':[legacy['centers'][2]-2,legacy['baseline']],
                   'up_hint':[legacy['centers'][2]+2,legacy['skull']],'evidence':'reference test'}}
            rec=tmp/(name+'.json')
            rec.write_text(json.dumps(test),encoding='utf8')
            save=tmp/(name+'.blend')
            build(original,rec,save)
            assert save.stat().st_size>0
            bad('NEW',build,original,rec,save)
            assert len(bpy.context.scene.objects)==3
            assert all(o.hide_select and o.data.packed_file for o in bpy.context.scene.objects)
        bpy.ops.wm.read_factory_settings(use_empty=True)
    # Two triangles at different depths. Front alignment is identical.
    p=np.array([[0,20,1000],[-45,20,930],[45,20,930],[-65,-10,912],[65,-10,912],[0,-10,1030]],float)
    mesh=bpy.data.meshes.new('test')
    mesh.from_pydata(p.tolist(),[],[(0,1,2),(3,4,5)])
    mesh.update()
    first=s.project('front',p[0]).tolist()
    pt=dict(name='A',role='check',vertices=[0],pixels={'front':first})
    cfg1=dict(tolerance_px=2,landmarks=[pt])
    rows=review(s,marks(s,cfg1,len(p)),p,mesh)
    assert rows[0]['status']=='OCCLUDED' and stats(rows)['front']['check']['valid']==0
    mb=dict(name='B',role='fit',vertices=[5],move='XZ',radius_mm=40,pixels={'front':s.project('front',p[5]+[5,0,0]).tolist()})
    mc=dict(name='C',role='estimate',vertices=[1],pixels={'front':first})
    md=dict(name='D',role='pin',vertices=[3],radius_mm=40)
    cfg2=dict(tolerance_px=2,landmarks=[pt,mb,mc,md])
    items=marks(s,cfg2,len(p))
    shadow=review(s,items,p,mesh)
    assert shadow[2]['status']=='ESTIMATE' and stats(shadow)['front']['estimate']['valid']==0
    delta,sc=field(p,items,3.)
    assert abs(np.linalg.norm(delta[5])-3)<1e-8 and sc<1 and np.linalg.norm(delta[3])<1e-6
    bad('unobserved',marks,s,dict(cfg2,landmarks=[dict(mb,move='Y')]),len(p))
    bad('twice',marks,s,dict(cfg2,landmarks=[pt,dict(mb,vertices=[0])]),len(p))
    both=dict(mb,pixels={'front':first,'side':[450,60]})
    bad('Inconsistent',field,p,marks(s,dict(cfg2,landmarks=[both]),len(p)),3)
    unassigned=dict(pt)
    del unassigned['vertices']
    report,_,_=propose(s,dict(cfg1,landmarks=[unassigned]),mesh,p,14,4)
    assert 'UNOBSERVED_AXIS' in report[0]['flags']
    assert report[0]['candidates'][0]['vertex']!=0 and not report[0]['candidates'][0]['hit_toward_camera_mm']
    trial=deepcopy(unassigned)
    trial['pixels']['front']=[40,20]
    report,_,_=propose(s,dict(cfg1,landmarks=[trial]),mesh,p,1,1)
    assert 'NO_CANDIDATE' in report[0]['flags']
    curve=dict(name='outline',view='front',edge='left',pixels=[[145,241],[142,245]],
               visibility_verified=True,evidence='isolated',tolerance_px=4.)
    result=profiles(s,{'profiles':[curve]},mesh,p)
    assert len(result[0]['rows'])==2
    edge=dict(curve,pixels=[[152,241],[152,245]],min_px=1,max_px=7,edge_verified=True)
    limits=garment_limits({'layer_limits':[edge]},s,mesh,p)
    assert limits[0]['counts']['OUTSIDE']==2
    wider=dict(edge,pixels=[[120,241],[120,245]],max_px=35)
    assert garment_limits({'layer_limits':[wider]},s,mesh,p)[0]['counts']['IN_BAND']==2
    bad('interval',garment_limits,{'layer_limits':[dict(edge,min_px=9)]},s,mesh,p)
    locked={'profiles':[dict(curve,protect_summary=True)]}
    check_profiles(locked,result,result)
    bad('median',check_profiles,locked,result,[dict(result[0],median_px=30)])
    bad('median',check_profiles,locked,result,[dict(result[0],worst_px=30)])
    bad('median',check_profiles,locked,result,[dict(result[0],in_band=-1)])
    bad('unobstructed',profiles,s,{'profiles':[dict(curve,visibility_verified=False)]},mesh,p)
    bad('ascending',profiles,s,{'profiles':[dict(curve,pixels=curve['pixels'][::-1])]},mesh,p)
    assert triangle_safety(mesh,p,p[[0,2,1,3,4,5]])['flips']==1
    xy=np.array([[[1.,1.],[7,1],[7,7]],[[1.,1.],[7,7],[1,7]]])
    x=raster(xy,8,8)
    assert x.sum()==36 and x[1:7,1:7].all() and np.array_equal(raster(xy[:,::-1],8,8),x)
    assert area(x,x,[0,0,8,8])['iou_pct']==100
    assert area(~x,x,[0,0,8,8])['iou_pct']==0
    assert area(x,x,[0,0,1,1])['iou_pct'] is None
    ref=np.ones((50,110,4))
    ref[12:38,35:75,:3]=.24
    boxes={'paper_samples':[[0,0,20,50],[90,0,110,50]]}
    mask,_,_=white_masks(ref,boxes)
    assert int(mask.sum())==26*40
    bad('Blank',white_masks,ref,{'paper_samples':[[0,0,20,50],[36,14,70,36]]})
    bad('distinct',white_masks,ref,{'paper_samples':[[0,0,20,50],[0,0,20,50]]})
    print('PASS body and sheet: both legacy drawings, right/back axes, footwear, conflicts, ray hits, holdouts, edge profiles, fold, raster, white masks')

if __name__=='__main__':
    run()
