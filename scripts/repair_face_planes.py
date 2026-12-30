"""Apply measured, bounded edits to a static HM08 face and inspect evaluated geometry in sheet units."""
from pathlib import Path
import argparse, json, sys, hashlib
import numpy as np
import bpy
from mathutils.bvhtree import BVHTree
sys.path.insert(0,str(Path(__file__).resolve().parent))
from body_from_sheet import LAYOUT
from fit_landmarks import fingerprint, triangle_safety
from sheet_space import require
B=bpy.data.objects
def local(c,p):return np.asarray(p)/[c['unit_m'],-c['unit_m'],-c['unit_m']]+[0,0,c['ground_row']]-[c['face_center_x'],0,0]
def world(c,p):return (np.asarray(p)-[0,0,c['ground_row']]+[c['face_center_x'],0,0])*[c['unit_m'],-c['unit_m'],-c['unit_m']]
def read(c,me):return local(c,[p.co[:] for p in me.vertices])
def tree(c,o):
 bpy.context.view_layer.update()
 geo=o.evaluated_get(bpy.context.evaluated_depsgraph_get())
 m=geo.data
 return BVHTree.FromPolygons(read(c,m).tolist(),[f.vertices[:] for f in m.polygons])
def depth(b,x,y):
 h=b.ray_cast((x,200,y),(0,-1,0))[0]
 return h.y if h else 0.
def score(c,b):
 def result(rows):
  a=np.asarray(rows,float)
  return dict(samples=np.round(a,3).tolist(),mae=round(float(np.mean(abs(a[:,1]-a[:,2]))),3),max=round(float(np.max(abs(a[:,1]-a[:,2]))),3))
 p=[[y,ref,depth(b,0,y)] for y,ref in c['profile_test']]
 j=[]
 for x,y in c['jaw_test']:
  h=[]
  for t in np.linspace(y-11,y+11,221):
   if depth(b,x,t)>=np.interp(x,*np.array(c['jaw_min_depth']).T):h.append(t)
  require(h and h[-1]<y+10.95,'Mandible range or neck cutoff invalid at x='+str(x))
  j.append([x,y,h[-1]])
 return {'profile':result(p),'jaw':result(j)}
def ease(x):
 t=np.clip(x,0.,1.)
 return t*t*(3-2*t)
def transform(c,p,eye=False):
 x,d,y=p.T;u=abs(x)
 table=c['depth_field'];h=np.asarray(table['rows'],float);a=np.array(table['x'],float)
 require(h.shape[1]==len(a)+1 and np.all(np.diff(h[:,0])>0) and np.all(np.diff(a)>0),'Check depth grid')
 # Linear depth change in a fixed reference frame, tapered into temples, neck and oral cavity.
 i=np.clip(np.searchsorted(h[:,0],y)-1,0,len(h)-2);j=np.clip(np.searchsorted(a,u)-1,0,len(a)-2)
 fx=np.clip((u-a[j])/(a[j+1]-a[j]),0,1)
 fy=np.clip((y-h[i,0])/(h[i+1,0]-h[i,0]),0,1)
 delta=sum(t*((1-fx)*h[k,j+1]+fx*h[k,j+2]) for t,k in [(1-fy,i),(fy,i+1)])
 q=p.copy()
 q[:,1]+=delta*ease((d-12)/24)
 shift=np.interp(u,*np.asarray(c['jaw_shift']).T)
 q[:,2]+=shift*ease((y-182)/24)*ease((d-3)/15)*ease((65-d)/23)*ease((232-y)/16)
 ex,ey=c['eye_x'],c['eye_row']
 w=ease((21-abs(u-ex))/9)*ease((16-abs(y-ey))/8)*ease((d-23)/19)
 q[:,0]+=np.sign(x)*((u-ex)*(c['lid_scale'][0]-1)+c['lid_shift'][0])*w
 q[:,2]+=((y-ey)*(c['lid_scale'][1]-1)+c['lid_shift'][1])*w
 # A single continuous map applies to lids, curves and eye caps.
 q[:,2]-=w*c.get('inner_lift',0)*ease((21.5-u)/10.5)*ease((175-y)/5)*ease((y-159)/10)
 if c.get('extra_lid'):
  q[:,2]+=w*ease((ey+1-y)/5)*np.interp(u-ex,*np.array(c['extra_lid']).T)
 tip,r,strength=c['nose_taper']
 q[:,0]-=x*strength*ease((r*2-u)/r)*ease((9-abs(y-tip))/6)*ease((d-42)/13)
 q[:,0]-=np.sign(x)*1.42*ease((u-20)/11)*ease((u-48)/-10)*ease((d-5)/10)*ease((204-y)/9)*ease((y-181)/10)
 q[:,2]+=c['lip_center_shift']*np.exp(-(u/c['lip_width'])**2*2)*ease((6-abs(y-198.4))/4)*ease((d-44)/10)
 q[:,0]+=np.sign(x)*np.interp(y,*np.array(c['cheek_curve']).T)*ease((u-20)/19)*ease((d+3)/21)
 return q
def soften(c,me,q):
 # Only at the zygomatic arch, preserving the existing eye, mouth and ear loops.
 y0,x0,w=c['cheek_smooth']
 x,d,y=q.T
 weight=w*ease((abs(x)-6)/9)*ease((50-abs(x))/10)*ease((d-2)/16)*ease((y-176)/4)*ease((206-y)/10)
 weight*=np.exp(-((abs(x)-x0)/25)**2-((y-y0)/18)**2)
 edges=np.array([e.vertices[:] for e in me.edges])
 a,b=np.vstack([edges,edges[:,::-1]]).T
 n=np.maximum(1,np.bincount(a,minlength=len(q)))[:,None]
 for _ in range(7):
  avg=np.zeros_like(q);np.add.at(avg,a,q[b]);q+=(avg/n-q)*weight[:,None]*[.65,1,.67]
 return q
def set_mesh(c,o,q):
 o.data.vertices.foreach_set('co',world(c,q).astype('f').ravel())
 o.data.update()
def safe_apply(c,o,q,report):
 p=read(c,o.data)
 require(np.isfinite(q).all(),'Nonfinite deformation')
 report[o.name]=triangle_safety(o.data,p,q)
 require(report[o.name]['flips']==0 and report[o.name]['min_area_ratio']>.2,'Unsafe triangles: '+str(report[o.name]))
 set_mesh(c,o,q)
def repair(c,o,out,report):
 require(not o.data.shape_keys and not o.animation_data and not o.parent and all(m.type in ('MASK','SUBSURF') for m in o.modifiers),'Static unrigged Skin required')
 old=read(c,o.data)
 safe_apply(c,o,soften(c,o.data,transform(c,old)),report)
 report['fit']=score(c,tree(c,o))
 if c.get('round_chin'):add_chin_key(o,report,c.get('strength',1.),c['round_chin'])
 for side in ('L','R'):
  eye=B['Eye.'+side]
  safe_apply(c,eye,transform(c,read(c,eye.data),True),report)
  if c.get('eye_art'):repaint(c,eye)
 for ob in list(bpy.context.scene.objects):
  if ob.type!='CURVE' or ob.name.split('.')[0] not in c['face_curves']:continue
  for sp in ob.data.splines:
   for pt in sp.bezier_points:
    pt.co=world(c,transform(c,local(c,[pt.co[:]])))[0]
   for pt in sp.points:
    pt.co=(*world(c,transform(c,local(c,[pt.co[:3]])))[0],1)
 b=tree(c,o)
 report['after']=score(c,b)
 makeup(c,o,b,report)
 bpy.ops.wm.save_as_mainfile(filepath=str(out/'face.blend'),compress=True)
def add_chin_key(o,report,amount=1.,spec=None):
 # Normalise by measured mouth-to-chin height and mandibular width. No pixel template.
 require(0<=amount<=1,'Strength outside 0..1')
 require(not o.data.shape_keys and not o.animation_data and not o.parent and not o.data.library and o.data.users==1,'Need a single-user static unrigged skin')
 require(all(m.type in ('MASK','SUBSURF') for m in o.modifiers),'Only Mask and Subsurf supported')
 p=np.array([v.co[:] for v in o.data.vertices],float)*1000
 chin,lip,angle=p[[747,474,7614]]
 height=lip[2]-chin[2];width=angle[0]-chin[0]
 require(12<height<62 and 24<width<99 and 1.05<width/height<3.7 and abs(lip[0]-chin[0])<2 and lip[1]<angle[1],'Review facial axes and chin landmarks')
 spec=spec or {}
 reach=spec.get('reach',34);drop=spec.get('shorten',2.4);swell=spec.get('width',.28);full=spec.get('fullness',.66)
 require(20<=reach<=44 and 0<=drop<=4 and 0<=swell<=.45 and 0<=full<=1.6,'Check round_chin tuning')
 x=(p[:,0]-chin[0])*32.4/width
 d=(chin[1]-p[:,1])*17.7/height+46
 y=(lip[2]-p[:,2])*17.7/height
 u=abs(x)
 # Hold the lip seam, upper face, throat, and sides of the jaw fixed.
 w=ease((y-.8)/10)*ease((29-y)/11)*ease((d-5)/19)*ease((40-u)/11)
 delta=np.zeros_like(p)
 delta[:,0]=x*swell*np.exp(-(u/(reach*.54))**2)*width/32.4
 delta[:,2]=(drop*np.exp(-(u/(reach*.31))**2)-full*np.exp(-((u-reach*.61)/(reach*.35))**2))*height/17.7
 delta[:,1]=(-1.65*np.exp(-((u-10)/10)**2)+.64*np.exp(-(u/4)**2))*ease((d-20)/19)*height/17.7
 q=p+w[:,None]*delta
 # Smooth only the transitional arc, never the mouth rim.
 edges=np.array([e.vertices[:] for e in o.data.edges])
 a,b=np.vstack([edges,edges[:,::-1]]).T
 n=np.maximum(1,np.bincount(a,minlength=len(p)))[:,None]
 for _ in range(3):
  avg=np.zeros_like(q);np.add.at(avg,a,q[b])
  q+=(avg/n-q)*(.22*w*ease((u-6)/9)*ease((55-d)/17))[:,None]
 changed=np.linalg.norm(q-p,axis=1)>1e-5
 require(20<changed.sum()<1400 and not changed[[474,5054,7769,7754,7748,7761]].any(),'Unexpected region of influence')
 metrics=[]
 for t in (.25,.5,.75,1.):
  m=triangle_safety(o.data,p,p+t*(q-p));metrics.append(m)
  require(m['flips']==0 and m['min_area_ratio']>.28 and m['max_area_ratio']<3.5,'Unsafe chin deformation')
 o.shape_key_add(name='Basis',from_mix=False)
 k=o.shape_key_add(name='下颌 · 圆润度',from_mix=False)
 k.data.foreach_set('co',(q*.001).astype('f').ravel())
 k.slider_min=0.;k.slider_max=1.;k.value=amount;o.active_shape_key_index=1
 o.data.update();bpy.context.view_layer.update()
 report['chin']={'key':k.name,'value':amount,'affected':int(changed.sum()),'tip_lift_mm':round(float(q[747,2]-p[747,2])*amount,3),'safety':metrics}
def repaint(c,ob):
 cfg=c['eye_art']
 image=bpy.data.images.get(cfg['file'])
 if not image:
  path=Path(c['source'])
  require(path.is_file() and path.name==cfg['file'],'Need the iris detail sheet')
  image=bpy.data.images.load(str(path))
 W,H=image.size[:]
 require([W,H]==cfg['dimensions'] and image.channels==4,'Check sheet size and channels')
 coords=read(c,ob.data)
 u=(abs(coords[:,0])-cfg['pupil'][0])/cfg['half'][0]
 v=(coords[:,2]-cfg['pupil'][1])/cfg['half'][1]
 rad=np.hypot(u,v)
 sx,sy=np.array([W,H])/cfg['canvas']
 # Sample the marked iris rectangle. Bulk access avoids repeatedly decoding each row.
 cx,cy=cfg['center'];rx,ry=cfg['radius']
 x,y=(cx+rx*u)*sx-.5,(cy+ry*v)*sy-.5
 keep=rad<1.015
 require(keep.sum()>100,'Eye artwork lies outside eye mesh')
 a,b=int(x[keep].min()),int(x[keep].max())+2
 j,k=int(y[keep].min()),int(y[keep].max())+2
 require(0<=a<b<=W and 0<=j<k<=H and (b-a)*(k-j)<4000000,'Invalid iris crop')
 raw=np.empty(W*H*4,dtype='f')
 image.pixels.foreach_get(raw)
 rect=raw.reshape(H,W,4)[::-1][j:k,a:b,:3].copy()
 del raw
 if not image.is_float and image.colorspace_settings.name=='sRGB':rect=np.where(rect<=.04045,rect/12.92,((rect+.055)/1.055)**2.4)
 xx=np.clip(x-a,0,b-a-1.001);yy=np.clip(y-j,0,k-j-1.001)
 ix=xx.astype(int);iy=yy.astype(int)
 tint=sum((abs(1-dx-(xx-ix))*abs(1-dy-(yy-iy)))[:,None]*rect[iy+dy,ix+dx] for dx in (0,1) for dy in (0,1))
 white=np.array([.99,.966,.966])*(1-.27*ease((.08-v)/.78)[:,None])
 color=white+(tint-white)*ease((1.015-rad)/.066)[:,None]
 for x0,y0,r in cfg.get('glints',[]):
  # Screen left highlight on both eyes; independent of camera after baking.
  f=ease((r+.04-np.hypot(u*np.sign(coords[:,0])-x0,v-y0))/.072)
  color+=(1.12-color)*f[:,None]
 layer=ob.data.color_attributes.get('Iris')
 require(layer and layer.domain=='POINT','Need the curved eye cap with Iris color data')
 layer.data.foreach_set('color',np.c_[color,np.ones(len(color))].astype('f').ravel())
def makeup(c,o,b,report):
 for ob in list(bpy.context.scene.objects):
  name=ob.name.split('.')[0]
  if ob.type!='CURVE' or name not in c['face_curves']:continue
  for sp in ob.data.splines:
   for pt in list(sp.bezier_points)+list(sp.points):
    x,d,y=local(c,pt.co[:3]);u=abs(x)
    if name=='Mouth':
     y=c['mouth_row']-c['lip_lift']*(u/c['lip_width'])**2
     # Keep the visible seam in front of both lip edges, not behind the mouth opening.
     d=max(depth(b,x,y+j) for j in (-.56,-.28,0,.28,.56))+.15
     pt.radius*=.93
    elif name=='Brow':
     pt.radius*=.75;d=depth(b,x,y)+.19
    elif name=='淡褶':
     y=158.9+.032*(u-20)**2
     d=depth(b,x,y)+.12;pt.radius*=.66
    elif name not in ['Upper','Lower','Nose | turn']:
     d=depth(b,x,y)+.32
    else:continue
    pt.co=tuple(world(c,[x,d,y]))+tuple(pt.co[3:])
 if c.get('tint_nose'):
  # Geometry-local blend for the stylised face. Keep form shading on chin and temples.
  mat=o.active_material
  require(mat and mat.use_nodes,'A node material is needed for the face')
  attr=o.data.color_attributes.get('SkinTone')
  require(attr and attr.domain=='POINT','Point-domain SkinTone required')
  x,d,y=read(c,o.data).T
  mask=ease((d-22)/18)*ease((y-112)/22)*ease((219-y)/13)*ease((44-abs(x))/17)
  mask*=.43+.54*ease((14-abs(x))/6)*ease((14-abs(y-c['nose_taper'][0]))/5)
  a=o.data.attributes.new('FaceSoft','FLOAT','POINT')
  a.data.foreach_set('value',mask.astype('f'))
  n=mat.node_tree.nodes;l=mat.node_tree.links.new
  out=next(k for k in n if k.type=='OUTPUT_MATERIAL' and k.is_active_output)
  old=out.inputs[0].links[0].from_socket
  def new(kind,x,y):
   k=n.new('ShaderNode'+kind);k.location=(x,y);return k
  layer=new('VertexColor',155,510);layer.layer_name='SkinTone'
  fac=new('Attribute',395,740);fac.attribute_name='FaceSoft'
  emission=new('Emission',400,490);emission.inputs[1].default_value=.966
  mix=new('MixShader',630,360);out.location=(860,350)
  l(layer.outputs[0],emission.inputs[0]);l(fac.outputs[2],mix.inputs[0]);l(old,mix.inputs[1]);l(emission.outputs[0],mix.inputs[2]);l(mix.outputs[0],out.inputs[0])
def main():
 args=argparse.ArgumentParser(description=__doc__)
 args.add_argument('--guide',type=Path,help='Project calibration JSON; required unless using --round-only')
 args.add_argument('--out',type=Path,required=True,help='New directory')
 mode=args.add_mutually_exclusive_group()
 mode.add_argument('--measure',action='store_true')
 mode.add_argument('--round-only',action='store_true',help='Adjust mandible only using local HM08 measurements')
 args.add_argument('--strength',type=float,default=1.)
 a=args.parse_args(sys.argv[sys.argv.index('--')+1:])
 require(0<=a.strength<=1,'Use a strength in [0,1]')
 require(a.guide or a.round_only,'Provide a guide or --round-only')
 require(not(a.round_only and a.guide),'--round-only does not need a guide')
 o=B.get('Skin')
 require(o and o.type=='MESH' and fingerprint(o.data)==LAYOUT,'Expected HM08 Skin with original loop order')
 require(np.allclose(np.array(o.matrix_world),np.eye(4)),'Use world-space HM08 mesh')
 require(bpy.data.filepath and not a.out.exists(),'Load saved source and use a new output directory')
 report={'source':bpy.data.filepath,'units':'sheet pixels for profile and jaw, mm for tip lift'}
 if a.round_only:
  add_chin_key(o,report,a.strength)
  a.out.mkdir(parents=True)
  bpy.ops.wm.save_as_mainfile(filepath=str(a.out/'face.blend'),compress=True)
 else:
  c=json.loads(a.guide.read_text('utf-8-sig'));c['strength']=a.strength
  require(c['unit_m']>0,'unit_m must be positive')
  report['before']=score(c,tree(c,o))
  if not a.measure:
   # Stylisation grids have an exact pixel frame and may never be reused blindly.
   digest=hashlib.sha256(Path(bpy.data.filepath).read_bytes()).hexdigest()
   require(digest.upper() in [s.upper() for s in c.get('source_sha256',[])],'Guide is for a different base file; recalibrate instead of transferring a character preset')
   for tag in ['Eye.L','Eye.R']:
    ob=B.get(tag)
    require(ob and not ob.data.shape_keys and np.allclose(np.array(ob.matrix_world),np.eye(4)) and ob.data.users==1,'Check static eye cap '+tag)
  a.out.mkdir(parents=True)
  if not a.measure:repair(c,o,a.out,report)
 (a.out/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 print('CHECK',report.get('chin',{}).get('affected'),{k:{t:v[t]['mae'] for t in v} for k,v in report.items() if k in ['before','after','fit']})
if __name__=='__main__':main()
