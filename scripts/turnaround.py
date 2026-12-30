"""Read a measured front/profile/back model sheet. All pixels count from the top left."""
from dataclasses import dataclass
from pathlib import Path
from hashlib import sha256
import struct
import json
import numpy as np

ROOT=Path(__file__).resolve().parents[1]/'assets'/'turnarounds'
VIEWS=('front','profile','back')
JOINTS=('shoulder','elbow','wrist','hip','knee','ankle')

@dataclass
class Plate:
    path:Path
    data:dict
    height:float
    @property
    def scale(self):
        return self.height/(self.data['baseline']-self.data['skull'])
    def elevation(self,py):
        return (self.data['baseline']-py)*self.scale
    def line(self,label):
        return self.elevation(self.data['lines'][label])
    def joint(self,label,sign):
        xf,xp,xb,y=self.data['joints'][label]
        cf,cp,cb=self.data['centers']
        return np.array([.5*(cf-xf+xb-cb)*sign*self.scale,(xp-cp)*self.scale,self.elevation(y)])
    def halfwidth(self,label):
        return self.data['front_halfwidths'][label]*self.scale
    def depth(self,label):
        v=np.array(self.data['profile'][label])
        return (v-self.data['centers'][1])*self.scale
    def origin(self,index):
        return self.data['centers'][index],self.data['baseline']
    def xy(self,p,index):
        """Project onto the original construction drawing. X left/right, Y towards the back."""
        pts=np.asarray(p)
        a=(pts[...,0],pts[...,1],-pts[...,0])[index]
        return np.stack((self.data['centers'][index]+a/self.scale,
                         self.data['baseline']-pts[...,2]/self.scale),axis=-1)

def read(preset,height=None):
    if preset not in ('guard','runner'):
        raise ValueError('Unregistered character sheet')
    return parse(ROOT/(preset+'.json'),height)

def parse(json_file,height=None,image_file=None):
    name=Path(json_file)
    if name.stat().st_size>1024*1024:
        raise ValueError('标注文件应当小于 1 MB。')
    image=Path(image_file) if image_file else name.with_suffix('.png')
    if image.stat().st_size>64*1024*1024:
        raise ValueError('三视图 PNG 过大，请使用 64 MB 以内的原画。')
    data=json.loads(name.read_text(encoding='utf-8-sig'))
    if not isinstance(data,dict) or data.get('version')!=1:
        raise ValueError('需要第一版三视图标注格式。')
    if not isinstance(data.get('character'),str) or not data['character'].strip():
        raise ValueError('标注中缺少角色名。')
    if not (np.isfinite(float(data['nominal_cm'])) and 0<float(data['nominal_cm'])<1000):
        raise ValueError('无效的参考身高。')
    raw=image.read_bytes()
    if raw[:8]!=b'\x89PNG\r\n\x1a\n' or list(struct.unpack('>II',raw[16:24]))!=data['page']:
        raise ValueError('请使用标注时的 PNG 原图。图片大小或格式不符。')
    if sha256(raw).hexdigest().lower()!=data['sha256'].lower():
        raise ValueError('三视图与标注不匹配，请使用同一张原图和对应标注。')
    w,h=data['page']
    if not (256<=h<=8192 and w<=12288 and w*h<=36000000):
        raise ValueError('请使用 256 至 8192 像素高、总像素不超过 3600 万的三视图。')
    centers=data['centers']
    if len(centers)!=3 or not (0<centers[0]<centers[1]<centers[2]<w):
        raise ValueError('中线从左至右须为正面、朝左侧视图和背面。')
    base=data['baseline']
    if not 0<=data['skull']<base<=h:
        raise ValueError('请检查脚底基线和颅顶。')
    if base-data['skull']<.45*h:
        raise ValueError('请让角色占画面高度的 45% 以上。')
    for k in JOINTS:
        xf,xp,xb,y=data['joints'][k]
        if not (0<=xf<centers[0] and centers[0]<xp<centers[2] and centers[2]<xb<w and data['skull']<y<base):
            raise ValueError('关节标注坐标错误　'+k)
        if abs((centers[0]-xf)-(xb-centers[2]))>.022*(base-data['skull']):
            raise ValueError('正、背面的标注与中线距离不一致　'+k)
    for keys in (JOINTS[:3],JOINTS[3:]):
        if not all(data['joints'][a][3]<data['joints'][b][3] for a,b in zip(keys,keys[1:])):
            raise ValueError('关节高度次序错误　'+str(keys))
    lines=data['lines']
    if not data['skull']<lines['eye']<lines['chin']<data['joints']['shoulder'][3]<lines['belt']<data['joints']['hip'][3]:
        raise ValueError('请按从头到脚的顺序复核眼、下巴、肩、腰和髋。')
    if len(data['character'].encode('utf-8'))>44 or any(ord(ch)<32 for ch in data['character']):
        raise ValueError('三视图角色名过长或含特殊控制字符。')
    if height is not None and (not np.isfinite(height) or height<=0):
        raise ValueError('无效的建模高度。')
    return Plate(image,data,float(data['nominal_cm'] if height is None else height))

def guides(root):
    return [o for o in root.children if o.get('ct_reference_view')]

def rescale(root,plate):
    """Full scanner pages, with individual origins at the three construction axes."""
    width,height=plate.data['page']
    for obj in guides(root):
        i=VIEWS.index(obj['ct_reference_view'])
        cx,y=plate.origin(i)
        obj.empty_display_size=width*plate.scale
        obj.empty_image_offset=(-cx/width,-(height-y)/height)

def attach(root,plate):
    """Store the original, unmodified sheet in Blender. No third-party viewer or loose paths."""
    import bpy
    from mathutils import Matrix
    image=bpy.data.images.load(str(plate.path),check_existing=False)
    image.pack()
    image.name='三视图 · '+plate.data['character']
    image.filepath_raw='//'+plate.path.name
    image['sheet_id']=plate.data['sha256']
    frame=[((1,0,0),(0,0,1),(0,-1,0)),((0,1,0),(0,0,1),(1,0,0)),
           ((-1,0,0),(0,0,1),(0,1,0))]
    for i,label in enumerate(('正视','侧视','背视')):
        obj=bpy.data.objects.new('参考 · '+label,None)
        root.users_collection[0].objects.link(obj)
        obj.parent=root
        obj.empty_display_type='IMAGE'
        obj.data=image
        obj['ct_reference_view']=VIEWS[i]
        obj.rotation_euler=Matrix(frame[i]).transposed().to_euler()
        obj.empty_image_depth='BACK'
        obj.empty_image_side='FRONT'
        obj.show_empty_image_only_axis_aligned=True
        obj.show_empty_image_orthographic=True
        obj.show_empty_image_perspective=False
        obj.use_empty_image_alpha=True
        obj.color[3]=.37
        obj.hide_render=True
        obj.hide_select=True
        obj.hide_viewport=True
    rescale(root,plate)

def compare(ob,plate,marks):
    """Compare inferred posed joint positions in all three projections. No use of the object's custom pivots."""
    inv=np.linalg.inv(np.array(ob.matrix_world,dtype=float))
    samples={}
    dist=[]
    for key,group in zip(JOINTS,('upperarm01','lowerarm01','wrist','upperleg01','lowerleg01','foot')):
        front,profile,back,y=plate.data['joints'][key]
        for sign,side in ((-1,'R'),(1,'L')):
            point=inv[:3,:3]@marks[group+'.'+side]+inv[:3,3]
            targets=[front if sign<0 else 2*plate.data['centers'][0]-front,profile,
                     back if sign<0 else 2*plate.data['centers'][2]-back]
            sample={}
            for i,view in enumerate(VIEWS):
                xy=plate.xy(point,i)
                gap=np.linalg.norm(xy-[targets[i],y])
                sample[view]=dict(xy=xy.round(2).tolist(),target=[targets[i],y],error_px=round(float(gap),3))
                dist.append(float(gap))
            samples[key+'.'+side]=sample
    return dict(joints=samples,max_error_px=round(max(dist),3),median_error_px=round(float(np.median(dist)),3),
                max_error_pct=round(100*max(dist)/(plate.data['baseline']-plate.data['skull']),3),
                note='Estimated joint centers, not surface landmarks. Front and back use opposite horizontal axes.')
