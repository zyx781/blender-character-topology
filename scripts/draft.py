"""Fit a continuous dressed starting surface to a newly annotated neutral model sheet.

Calibration is a common deformation of the template, never a reconstruction of unseen clothing.
No vertex order, face loops, attributes, or materials are substituted.
"""
from dataclasses import replace
from pathlib import Path
import json
import numpy as np
if __package__:
    from . import turnaround as ta
else:
    import turnaround as ta

def actor_plate(root,preset,height):
    if root.get('ct_custom'):
        data=json.loads(root['ct_custom'])
        return ta.Plate(Path('custom.png'),data,float(height))
    return ta.read(preset,height)

def smooth(x,a,b):
    z=np.clip((x-a)/(b-a),0.,1.)
    return z*z*(3.-2.*z)

def validate(plate):
    """This transfer is local to humanoid A poses. Clear errors keep out-of-scope shapes editable elsewhere."""
    p=replace(plate,height=1.)
    sh,el,wr,hip,knee,ank=[p.joint(k,1) for k in ta.JOINTS]
    if not (0.048<sh[0]<.163 and sh[0]<el[0]<wr[0] and .106<wr[0]<.334 and
            .015<hip[0]<.11 and .028<ank[0]<.165):
        raise ValueError('请检查正、背面左右方位。需要手腕与躯干分开、双臂自然下斜的正身稿。')
    if not (.705<sh[2]<.891 and .503<el[2]<.77 and .32<wr[2]<.66 and
            .412<hip[2]<.618 and .202<knee[2]<.409 and .022<ank[2]<.116):
        raise ValueError('关节高度超出当前人形底网的适用范围。请核对基线和标注，特殊比例需单独塑形。')
    if max(abs(j[1]) for j in [sh,el,wr,hip,knee,ank])>.142:
        raise ValueError('侧面中心应位于脚踝附近。')
    if not (.082<1.-p.line('chin')<.186):
        raise ValueError('请确认颅顶选择了头骨顶部，排除头饰和高马尾。')
    if p.line('eye')> .983 or not hip[2]+.018 < p.line('belt') < sh[2]-.042:
        raise ValueError('请检查眼线、腰线和关节的垂直间距。')
    if min(sh[2]-el[2], el[2]-wr[2])<.072:
        raise ValueError('手臂过短或摆放角度过大，无法套用当前正身模板。')
    if not 140.<=plate.data['nominal_cm']<=211.:
        raise ValueError('模板身高范围为 140 到 211 厘米。')
    for name,raw in plate.data.get('observations',{}).items():
        if name not in ta.JOINTS or np.shape(raw)!=(3,2) or not np.isfinite(raw).all():
            raise ValueError('标注点不完整')
        a=np.asarray(raw,dtype=float)
        spread=np.ptp(a[:,1])/(p.data['baseline']-p.data['skull'])
        if spread>.028:
            raise ValueError('三面关节高度不一致，请复核 '+name)
        if not np.allclose([*a[:,0],np.median(a[:,1])],plate.data['joints'][name],atol=.55):
            raise ValueError('原始点击与标注文件不一致，请重新导出。')
    return plate

class Fit:
    def __init__(self,preset,target,height):
        self.height=height
        self.source=ta.read(preset,height)
        self.sheet=replace(validate(target),height=height)
        self.sa=np.array([self.source.joint(k,1) for k in ta.JOINTS])
        self.ta=np.array([self.sheet.joint(k,1) for k in ta.JOINTS])
        self.delta=self.ta-self.sa
        self.rect=([0.,*self.sa[[5,4,3],2],self.source.line('belt'),self.sa[0,2],self.source.line('chin'),height],
                   [0.,*self.ta[[5,4,3],2],self.sheet.line('belt'),self.ta[0,2],self.sheet.line('chin'),height])
        self.head_scale=(height-self.sheet.line('chin'))/(height-self.source.line('chin'))
        self.eye_dz=self.sheet.line('eye')-(height+self.head_scale*(self.source.line('eye')-height))
        self.eye_dz=float(np.clip(self.eye_dz,-.016*height,.016*height))
        w=self.sheet.data.get('front_halfwidths',{}).get('waist',0)
        self.waist=float(np.clip(w*self.sheet.scale/self.source.halfwidth('waist'),.78,1.25)) if w else 1.
        self.uniform=abs(self.head_scale-1)<1.e-8 and np.max(abs(self.delta))<1.e-8 and abs(self.eye_dz)<1.e-8 and abs(self.waist-1.)<1.e-8

    def map(self,points,role):
        if self.uniform:
            return points.copy()
        x,y,z=points.T
        h=self.height
        q=points.astype(float,copy=True)
        a=abs(x)
        # Torso axis is always x=0. The average of mirrored front and rear controls sets lateral spread.
        sh,el,wr,hip,knee,ank=self.sa
        d=self.delta
        under=smooth(z,hip[2]+.068*h,hip[2]-.036*h)
        cap=smooth(z,sh[2]-.01*h,self.source.line('chin')+.015*h)
        # Taper the thigh and pelvis extension across the midline. No split or mirror modifier.
        leg_off=np.interp(z,[ank[2],knee[2],hip[2]],d[[5,4,3],0])
        wleg=np.interp(z,[ank[2],knee[2],hip[2]],[ank[0],knee[0],hip[0]])
        torso_x=np.interp(z,[hip[2],self.source.line('belt'),sh[2]],
                          [d[3,0]/hip[0],self.waist-1,d[0,0]/sh[0]])
        dx=(1-under)*x*torso_x+under*leg_off*np.clip(x/np.maximum(.014*h,wleg),-1.,1.)
        dy=np.interp(z,[ank[2],knee[2],hip[2],sh[2]],d[[5,4,3,0],1])
        dz=np.interp(z,*self.rect)-z
        # Arm translation changes at each measured pivot. All digits and cuffs share its wrist translation.
        wx=np.interp(z,[wr[2],el[2],sh[2]],self.sa[[2,1,0],0])
        af=smooth(a,wx*.49,wx*.91)*smooth(z,sh[2]+.014*h,sh[2]-.025*h)*smooth(z,wr[2]-.204*h,wr[2]-.128*h)
        af*=smooth(a,.07*h,.12*h)+smooth(z,el[2]-.01*h,sh[2])*(1-smooth(a,.07*h,.12*h))
        arm=np.column_stack([np.interp(z,[wr[2],el[2],sh[2]],d[[2,1,0],c]) for c in range(3)])
        arm[:,0]*=np.sign(x)
        q+=np.column_stack((dx,dy,dz))*(1.-af[:,None])+arm*af[:,None]
        # The reusable face is a block-in. Preserve the silhouette of the starting haircut.
        anchor=np.array([0.,0.,h])
        hq=(points-anchor)*self.head_scale+anchor
        hq[:,1]+=d[0,1]
        eye=self.source.line('eye')
        hq[:,2]+=self.eye_dz*smooth(z,self.source.line('chin'),eye)*smooth(z,h,eye)
        if role in ('face','hair'):
            cap=np.ones_like(cap)
        return q+(hq-q)*cap[:,None]

def apply(items,skin,preset,plate):
    """Called on a freshly appended private copy before storing the immutable parameter seed."""
    def xyz(ob):
        a=np.empty(3*len(ob.data.vertices),np.float32)
        ob.data.vertices.foreach_get('co',a)
        return a.reshape(-1,3).astype(float)
    fit=Fit(preset,plate,float(xyz(skin)[:,2].max()))
    for ob in items:
        pts=fit.map(xyz(ob),ob['part'])
        if not np.isfinite(pts).all():
            raise ValueError('三视图标注引发无效坐标。')
        ob.data.vertices.foreach_set('co',np.ascontiguousarray(pts,dtype=np.float32).ravel())
        ob.data.update()
    for name in list(skin.keys()):
        if name.startswith(('shoulder.','elbow.','wrist.','hip.','knee.','ankle.','head_origin')):
            skin[name]=fit.map(np.asarray([skin[name]],dtype=float),'guide')[0].tolist()
    skin['head_axes']=(np.array(skin['head_axes'])*fit.head_scale).tolist()
    skin['head_scale']*=fit.head_scale
    skin['plate']=plate.data['sha256']
    skin['draft_source']=preset
    return fit
