"""Cross sections for matching HM08 control and low meshes. Blender 4.5, read only."""
from pathlib import Path
import sys, argparse, json
import bpy as b
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
from audit_pose import estimate, controls
from audit_fit import load_model

def read(path,name,master):
    ob=load_model(path,name)
    if ob.mode!='OBJECT': raise ValueError('Save meshes in Object Mode')
    if master:
        if ob.data.shape_keys:
            for key in list(ob.data.shape_keys.key_blocks)[1:]:
                key.value=0.
        with controls(ob) as (p,_):
            v=p.copy()
    else:
        if ob.modifiers or ob.data.shape_keys:
            raise ValueError('Expected static low mesh without modifiers or shape keys')
        v=np.array([ob.matrix_world @ a.co for a in ob.data.vertices])
    ob.data.calc_loop_triangles()
    f=np.array([t.vertices[:] for t in ob.data.loop_triangles])
    return v*1000,f

def profile(mesh,start,end,levels):
    # Measurements normal to the projected limb axis. Look only at the closed
    # cross section enclosing the axis. This excludes torso, other limbs and fingers.
    verts,faces=mesh
    down=end-start
    down[1]=0
    down/=np.linalg.norm(down)
    axis=np.stack([down,[-down[2],0,down[0]],[0,1,0]])
    u=(verts-start)@axis.T
    d=u[faces,0]
    lo,hi=d.min(axis=1),d.max(axis=1)
    out=[]
    for t in levels:
        h=t+0.0000127
        tris=faces[(lo<h)&(h<hi)]
        graph={}
        for tri in tris.tolist():
            a,c=[tuple(sorted((i,k))) for i,k in zip(tri,tri[1:]+tri[:1]) if (u[i,0]>h)!=(u[k,0]>h)]
            graph.setdefault(a,[]).append(c)
            graph.setdefault(c,[]).append(a)
        found=[]
        while graph:
            first=now=next(iter(graph))
            ring=[]
            while now in graph:
                i,k=now
                ring.append(u[i,1:]+(h-u[i,0])/(u[k,0]-u[i,0])*(u[k,1:]-u[i,1:]))
                adj=graph.pop(now)
                assert len(adj)==2
                now=next((p for p in adj if p in graph),first)
            assert first in adj
            a=np.array(ring)
            c=np.roll(a,1,axis=0)
            cut=(a[:,1]>0)!=(c[:,1]>0)
            a1,c1=a[cut],c[cut]
            if sum((a1[:,0]-a1[:,1]*(c1[:,0]-a1[:,0])/(c1[:,1]-a1[:,1]))>0)%2:
                found.append(np.r_[a.min(axis=0),a.max(axis=0),np.ptp(a,axis=0)])
        if len(found)!=1: raise ValueError(f'No unique enclosing contour at {start}, {t} mm. Check posture, mesh and axis.')
        out.append(found[0])
    return np.round(out,2)

def main():
    if not b.app.background: raise RuntimeError('Use an independent background process')
    parser=argparse.ArgumentParser()
    parser.add_argument('master',type=Path)
    parser.add_argument('low',type=Path)
    parser.add_argument('--skin',default='01_Body')
    parser.add_argument('--low-skin')
    parser.add_argument('--out',required=True,type=Path)
    opt=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    base=read(opt.master,opt.skin,True)
    low=read(opt.low,opt.low_skin or opt.skin,False)
    scale=np.ptp(base[0][:,2])/1750
    if not .65<scale<1.5 or np.max(np.abs(np.stack([base[0].min(0),base[0].max(0)])-np.stack([low[0].min(0),low[0].max(0)])))>10*scale:
        raise ValueError('Check stance, meter units, origin and matching pose before sampling')
    j=estimate(base[0]/1000)
    if j['wrist.L'][0]<.34*scale or j['wrist.R'][0]>-.34*scale:
        raise ValueError('Use a neutral A or T base, not dropped or crossed arms')
    data={}
    for name,a,z,startpct,endpct in [('arm','upperarm01','wrist',.18,.98),('leg','upperleg01','foot',.145,.945),('torso',None,None,0,1)]:
        for side in (['.L','.R'] if a else ['']):
            start=j[a+side]*1000 if a else np.array([0.,0.,1320.])*scale
            end=j[z+side]*1000 if a else np.array([0.,0.,970.])*scale
            length=np.linalg.norm((end-start)[[0,2]])
            inc=5*scale
            levels=np.arange(round(length*startpct/inc),round(length*endpct/inc)+1)*inc
            p,q=[profile(m,start,end,levels) for m in [base,low]]
            data[name+side]=dict(mm=levels.round(3).tolist(),base=p.tolist(),low=q.tolist())
            print(name+side,'max abs width/depth difference in mm',np.abs(p-q).max(0)[4:].round(2))
    opt.out.parent.mkdir(parents=True,exist_ok=True)
    with opt.out.open('x',encoding='utf8') as out:
        json.dump(data,out,ensure_ascii=False,allow_nan=False)

if __name__=='__main__': main()
