"""Blender 4.5 background, no blend supplied. Does not save any data."""
from pathlib import Path
import sys
import bpy
import numpy as np
from itertools import product

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from project_sheet import shared_outline,pair_notes
from sheet_space import Sheet
from trial_sections import curve,transform,bands_for,contacts,quality


def bad(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError(fn.__name__+' accepted a bad input')


def test_opposite():
    # One pixel per mm. The visual left of the front must be on the right in the back.
    sheet=Sheet(dict(height_m=1.75,page=[1800,2000],centers=[300,900,1500],
                     baseline=1900,skull=150,profile='left'))
    mask=np.zeros((2000,1800),bool)
    mask[1840:1890,230:280]=True
    mask[1840:1890,1520:1570]=True
    tri=np.array([[[-70.,0,10],[-20.,0,10],[-20.,0,60]],
                  [[-70.,0,10],[-20.,0,60],[-70.,0,60]]])
    def check(m,box=(-100,0,100,100)):
        return shared_outline(sheet,dict(primary=m),tri,list(box))
    good=check(mask)
    t=good['thresholds']['primary']
    assert t['reference_pair_pct']==t['weaker_view_ceiling_pct']==t['front_pct']==t['back_pct']==100.
    other=mask.copy();other[:,1500:]=False;other[1840:1890,1530:1580]=True
    out=check(other)
    a=out['thresholds']['primary']
    assert a['front_only_px']==a['back_only_px']==500
    assert [a['reference_pair_pct'],a['weaker_view_ceiling_pct'],a['front_pct']]==[66.667,83.333,100.]
    assert '&lt;html&gt;' in pair_notes({'opposite_regions':{'<html>':out}})
    bad(check,mask,(-500,0,150,100))
    bad(check,mask,(0,0,0,100))
    bad(check,mask,(1,0,50,100))
    # Exhaustive for all nonempty 3-cell masks.
    sets=[{i for i,x in enumerate(v) if x} for v in product((0,1),repeat=3) if any(v)]
    def j(a,b):return len(a&b)/len(a|b)
    assert all(2*min(j(a,m),j(b,m))<=1+j(a,b)+1e-8 for a,b,m in product(sets,repeat=3))


def test_motion():
    cfg={'sections':[[0,20,1,1,0,1,0],[100,20,2,1.1,1,1,-5],[150,20,0,1,0,1,0]],'fore_ramp_mm':[-80,-5]}
    c=curve(cfg)
    bad(curve,dict(cfg,sections=cfg['sections'][::-1]))
    bad(curve,dict(cfg,fore_ramp_mm=[1,0]))
    bad(curve,dict(cfg,sections=cfg['sections'][:1]+[[1,1,0,1,1,1,-6]]))
    p=np.array([[20,-80,100],[-20,-80,100],[25,20,0],[30,30,175]],float)
    q=transform(p,c)
    assert np.allclose(q,[[22,-79,95],[-22,-79,95],[26,20,0],[30,30,175]])
    bad(transform,np.array([[0,0,0.]],float),c)
    edges=np.array([[0,1],[1,2],[2,0]],int)
    bad(bands_for,p,edges,[20])
    bad(bands_for,p,edges,[190])
    a=np.array([[10,0,0],[12,0,0],[10,0,2],[10,0,110.]],float)
    b=transform(a,c,bands_for(a,edges,[80]))
    assert np.allclose((b-a)[:3],(transform(a,c)-a)[:3].mean(axis=0))
    t=np.array([[0,1,2]])
    moving=np.ones(4,bool)
    assert quality(a,a,t,edges,moving)['normal_reversals']==0
    assert quality(a,a[[0,2,1,3]],t,edges,moving)['normal_reversals']==1
    cross=np.array([[10.5,-1,.5],[10.5,1,.5],[10.5,1,.7]])
    fixed=('fixed',cross,t,np.zeros(3,bool))
    assert contacts([fixed,('moving',a,t,moving)])=={'fixed / moving':1}
    assert not contacts([fixed,('moved',a+3,t,moving)])
    assert not contacts([fixed,('still',a,t,~moving)])


if __name__=='__main__':
    assert bpy.app.background and not bpy.data.filepath
    test_opposite()
    test_motion()
    print('PASS: opposing references, bounds, rigid sections, flip and intersection controls')

