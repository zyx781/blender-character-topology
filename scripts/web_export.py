"""Export the freshly built actor as one indexed skin, a GLB and an offline inspection page."""
import base64
import gzip
import html
import json
import struct
from pathlib import Path
import bpy as b
import numpy as np
if __package__:
 from . import builder as kit
else:
 import builder as kit

def props(ma):
 return next(n for n in ma.node_tree.nodes if n.type=='BSDF_PRINCIPLED').inputs

def unit(v):
 return v/np.maximum(np.linalg.norm(v,axis=-1,keepdims=True),1.e-8)

def visibility(parts,bake):
 if bake:
  try:
   if __package__:
    from .bake_preview import visibility as sample
   else:
    from bake_preview import visibility as sample
   return sample(parts)
  except Exception as exc:
   print('Using unbaked viewer lighting:',exc,flush=True)
 return [np.full((len(p),4),255,dtype=np.uint8) for p,n,t in parts]

basisY=np.array([[1,0,0],[0,0,1],[0,-1,0]],dtype='f')
def skin_uv(o):
 m=o.data
 layer=m.uv_layers.new(name='OriginalGrid',do_init=False)
 layer.data.foreach_set('uv',np.tile(np.array([0,0,0,1,1,1,1,0],dtype='f'),len(m.polygons)))
 o.modifiers[0].uv_smooth='NONE'
def collate(root):
 b.context.view_layer.update()
 dg=b.context.evaluated_depsgraph_get()
 meshes={};mats={};groups={}
 def push(group,name,xyz,normal,tri,base,tags,uv,grid,brush):
  key=(group,name)
  row=meshes.setdefault(key,[[],[],[],[],[],[],0,[]])
  row[0].append(xyz);row[1].append(normal);row[2].append(tri.reshape(-1)+row[6]);row[3].append(base)
  if uv is not None:row[4].append(uv)
  if grid is not None:row[5].append(grid)
  row[6]+=len(xyz)
  if brush is not None:row[7].append(brush)
  mats[name]=tags
 for o in kit.meshes(root):
  c=o.users_collection[0]
  group=int(c.name[:2])
  if group>18:continue
  groups[group]=c.name
  ev=o.evaluated_get(dg);m=ev.to_mesh();m.calc_loop_triangles()
  N=len(m.vertices)
  def arr(tbl,attr,size,dt):
   vals=np.empty(len(tbl)*size,dtype=dt)
   tbl.foreach_get(attr,vals)
   return vals if size==1 else vals.reshape(-1,size)
  T=np.array(ev.matrix_world,dtype='f')
  xyz=arr(m.vertices,'co',3,'f')@T[:3,:3].T+T[:3,3]
  xyz=xyz@basisY.T
  nr=arr(m.vertices,'normal',3,'f')@T[:3,:3].T@basisY.T
  nr[np.linalg.norm(nr,axis=-1)<.01]=(0,1,0);nr=unit(nr)
  tri=arr(m.loop_triangles,'vertices',3,'i')
  slots=arr(m.loop_triangles,'material_index',1,'i')
  tint=np.ones_like(xyz)
  attr=next((m.color_attributes.get(n) for n in ('Skin tint','flow','braid') if m.color_attributes.get(n)),None)
  if attr is not None:tint=arr(attr.data,'color',4,'f')[:,:3]
  ink=m.attributes.get('CT pigment') if root.get('ct_cel') else None
  brush=arr(ink.data,'vector',3,'f') if ink is not None else None
  uv=grid=None
  if group==1:
   # One point per subdivided vertex, including the nail beds. Only the index diagonal
   # is chosen so that linear edge-distance interpolation follows original quads.
   assert o.get('part')=='body' and N==53514
   qid=arr(m.loops,'vertex_index',1,'i').reshape(-1,4)
   marks=arr(m.uv_layers['OriginalGrid'].data,'uv',2,'f')
   evmin=np.min(np.minimum(marks,1-marks),axis=1)
   grid=np.zeros(N,dtype='f');grid[qid.ravel()]=evmin
   assert np.count_nonzero(grid>.2)==13378
   assert np.all((grid[qid]>.2).sum(1)==1)
   corner=np.argmax(grid[qid],axis=1)
   cell=np.take_along_axis(qid,(corner[:,None]+np.arange(4))%4,axis=1)
   tint[tri[slots==1].ravel()]=np.array(m.materials[1].diffuse_color[:3])
   tri=cell[:,[0,1,2,0,2,3]].reshape(-1,3)
   slots=np.zeros(len(tri),dtype='i')
  if o.name.startswith('Iris.'):
   uv=np.zeros((N,2),dtype='f')
   uv[arr(m.loops,'vertex_index',1,'i')]=arr(m.uv_layers[0].data,'uv',2,'f')
   uv[:,1]=1-uv[:,1]
  for slot in np.unique(slots):
   ma=m.materials[slot];tag=ma.name
   ts=props(ma);metal=ts['Metallic'].default_value;rough=ts['Roughness'].default_value
   base=np.array(ma.diffuse_color[:3])
   if attr is not None or uv is not None:base=np.ones(3)
   rgbv=tint/np.maximum(.00001,base) if attr is not None else tint
   # glTF primitive indices are local to each material. The skin is a single material.
   take,indices=np.unique(tri[slots==slot],return_inverse=True)
   if group==1:assert len(take)==N
   tags=dict(base=base.tolist(),metal=metal,rough=rough,eye=bool(uv is not None))
   push(group,tag,xyz[take],nr[take],indices.astype('i'),rgbv[take],tags,uv[take] if uv is not None else None,grid[take,None] if grid is not None else None,brush[take] if brush is not None else (np.zeros_like(xyz[take]) if root.get('ct_cel') else None))
  ev.to_mesh_clear()
 data={key:tuple(np.concatenate(a) if a else None for a in row[:6]+row[7:]) for key,row in sorted(meshes.items())}
 return data,groups,mats
def write(root,glb,bake):
 modelname=root.name.split(' · ',1)[-1]
 skin=kit.body(root)
 mod=skin.modifiers[0]
 original=mod.uv_smooth
 try:
  skin_uv(skin)
  geo,groups,mats=collate(root)
 finally:
  mod.uv_smooth=original
  if 'OriginalGrid' in skin.data.uv_layers:
   skin.data.uv_layers.remove(skin.data.uv_layers['OriginalGrid'])
  b.context.view_layer.update()
 total=sum(len(v[0])for v in geo.values())
 total_tris=sum(len(v[2])//3 for v in geo.values())
 print('parts',len(geo),'vertices',total,'triangles',total_tris,flush=True)
 occlusion=visibility([v[:3] for v in geo.values()],bake)
 # Wrist views can hide the cuffs and sword independently. Store their actual
 # directional shadow changes per skin vertex to avoid a dark baked-in seam.
 assert next(iter(geo))[0]==1
 shadow={}
 for name,exclude in [('_FREE_WRIST',(12,)),('_FREE_GRIP',(2,)),('_FREE_BOTH',(2,12))]:
  if not bake or not any(k[0] in exclude for k in geo):
   shadow[name]=occlusion[0]
  elif (name=='_FREE_BOTH' and 2 not in groups):
   shadow[name]=shadow['_FREE_WRIST']
  else:
   shadow[name]=visibility([v[:3] for k,v in geo.items() if k[0] not in exclude],bake)[0]
  assert shadow[name].shape==occlusion[0].shape
 doc=dict(asset=dict(version='2.0',generator='Blender 4.5 / HM08 standing study'),scene=0,scenes=[dict(name=modelname,nodes=[])],
          nodes=[],meshes=[],materials=[],images=[],textures=[],samplers=[dict(magFilter=9729,minFilter=9987,wrapS=33071,wrapT=33071)],
          accessors=[],bufferViews=[])
 data=bytearray()
 def view(buf,target=None):
  dst=len(doc['bufferViews'])
  index=dict(buffer=0,byteOffset=len(data),byteLength=len(buf))
  if target:index['target']=target
  doc['bufferViews'].append(index)
  data.extend(buf);data.extend(b'\0'*(-len(data)%4))
  return dst
 def acc(a,fmt,ty,normalized=False,bounds=False):
  scalar=fmt=='SCALAR'
  ix=len(doc['accessors'])
  d=dict(bufferView=view(a.tobytes(),34963 if scalar else 34962),componentType=ty,count=len(a),type=fmt)
  if normalized:d['normalized']=True
  if bounds:d.update(min=a.min(0).tolist(),max=a.max(0).tolist())
  doc['accessors'].append(d)
  return ix
 idx={};meshes={}
 for i,((group,tag),(p,nr,t,tint,uv,grid,brush)) in enumerate(geo.items()):
  if tag not in idx:
   a=mats[tag]
   pbr=dict(baseColorFactor=a['base']+[1.],metallicFactor=a['metal'],roughnessFactor=a['rough'])
   ma=dict(name=tag,doubleSided=True,pbrMetallicRoughness=pbr)
   if a['eye']:
    im=next(im for im in b.data.images if im.name.startswith(tag))
    key=len(doc['images'])
    doc['images'].append(dict(name=tag,bufferView=view(im.packed_file.data),mimeType='image/png'))
    doc['textures'].append(dict(sampler=0,source=key))
    pbr['baseColorTexture']=dict(index=key)
    ma['emissiveTexture']=dict(index=key);ma['emissiveFactor']=[.275,.275,.275]
   idx[tag]=len(doc['materials']);doc['materials'].append(ma)
  if group not in meshes:
   k=len(doc['nodes']);meshes[group]=k
   doc['scenes'][0]['nodes'].append(k)
   name='Skin' if group==1 else groups[group]
   doc['nodes'].append(dict(name=name,mesh=k,extras=dict(layer=group)))
   doc['meshes'].append(dict(name=name,primitives=[],extras=dict(layer=group)))
  assert np.isfinite(p).all() and np.isfinite(nr).all() and t.max()<len(p)
  occ=occlusion[i].copy()
  if uv is not None:occ[:]=255
  # Preserve linear per-vertex dye and low-frequency ambient shading in other viewers.
  color=np.ones((len(p),4),dtype='f')
  color[:,:3]=np.clip(tint*(.53+.47*occ[:,:1]/255),0,1)
  attributes={'POSITION':acc(p.astype('<f4'),'VEC3',5126,bounds=True),
              'NORMAL':acc(nr.astype('<f4'),'VEC3',5126),
              'COLOR_0':acc(np.rint(65535*color).astype('<u2'),'VEC4',5123,True),
              '_VISIBILITY':acc(occ.astype('u1'),'VEC4',5121,True)}
  if brush is not None:
   assert len(brush)==len(p) and np.isfinite(brush).all()
   if np.any(brush):
    tone=np.zeros((len(p),4),dtype='u1')
    tone[:,:3]=np.rint(np.clip(brush,0.,1.)*255).astype('u1')
    attributes['_BRUSH']=acc(tone,'VEC4',5121,True)
  if uv is not None:attributes['TEXCOORD_0']=acc(uv.astype('<f4'),'VEC2',5126)
  if grid is not None:
   packed=np.zeros((len(p),4),dtype='u1');packed[:,0]=np.rint(grid[:,0]*510).astype('u1')
   attributes['_GRID']=acc(packed,'VEC4',5121,True)
   for tag2,case in shadow.items():attributes[tag2]=acc(case.astype('u1'),'VEC4',5121,True)
  ids=acc(t.astype('<u4'),'SCALAR',5125)
  doc['meshes'][meshes[group]]['primitives'].append(dict(attributes=attributes,indices=ids,material=idx[tag]))
 doc['buffers']=[dict(byteLength=len(data))]
 hdr=json.dumps(doc,ensure_ascii=False,separators=(',',':')).encode('utf-8');hdr+=b' '*(-len(hdr)%4)
 packed=struct.pack('<4sIIII',b'glTF',2,28+len(hdr)+len(data),len(hdr),0x4e4f534a)+hdr+struct.pack('<II',len(data),0x004e4942)+data
 with glb.open('xb') as f:
  f.write(packed)
 print('glb',glb,glb.stat().st_size,'materials',len(idx),'draws',len(geo),flush=True)

 return modelname,packed

def export(root,glb,bake=False):
 glb=Path(glb)
 page=glb.with_suffix('.html')
 for p in glb,page:
  if p.exists():
   raise FileExistsError(p)
 modelname,packed=write(root,glb,bake)
 skin=kit.body(root)
 cfg=kit.settings(root)
 h=cfg.height/178.
 def v(name):
  return np.array(skin[name])@basisY.T
 def target(name,yaw,pitch,pos,hh,ww):
  return [name,yaw,pitch,pos.round(5).tolist(),round(hh*h,4),round(ww*h,4)]
 views=[['全身',14.,5.6],['正面',0.,0.],['侧面',90.,0.],['背面',180.,0.],
    target('面部',12+cfg.turn,4.,v('head_origin'),.45*cfg.head,.38*cfg.head),
    target('右腕',23,4.,.55*v('wrist.R')+.45*v('grip_origin') if cfg.holding else 1.19*v('wrist.R')-.19*v('elbow.R'),.38,.34),
    target('左腕',31,6.,1.19*v('wrist.L')-.19*v('elbow.L'),.412,.37),
    target('肩肘',8,2.,.25*sum(v(k+'.'+s) for s in ('R','L') for k in ('shoulder','elbow')),.62,.99),
    target('右肘',-100,4.,.62*v('elbow.R')+.38*v('wrist.R'),.72,.57)]
 template='cel.html' if root.get('ct_cel') else 'viewer.html'
 src=(Path(__file__).resolve().parents[1]/'assets'/template).read_text(encoding='utf-8')
 if root.get('ct_cel'):
  transform=np.asarray(skin['head_basis']).reshape(3,3).T@basisY.T / (np.asarray(skin['head_axes'])[:,None]*.01)
  rgb=np.median(kit._read(skin.data.color_attributes['Skin tint'],4)[:,:3],axis=0)
  config=dict(origin=v('head_origin').tolist(),head=transform.T.ravel().tolist(),runner=cfg.preset=='runner',
              lips=(.078 if cfg.preset=='runner' else -.020)+cfg.smile*.072,tone=rgb.tolist(),height=cfg.height/100.)
  src=src.replace('__PAINT__',json.dumps(config,ensure_ascii=True,allow_nan=False))
 def foot(label):
  p=v('ankle.'+label)[[0,2]]+np.array([-.022 if label=='R' else .011,.067])*h
  return ','.join(f'{n:.5f}' for n in p)
 # Escape text literally. Template tokens can never be injected as markup by a supplied label.
 label=html.escape(modelname+(' · 比例底稿' if root.get('ct_custom') else ''),quote=True).replace('_','&#95;')
 for token,value in [('__FOOT_L__',foot('L')),('__FOOT_R__',foot('R')),('__VIEWS__',json.dumps(views,ensure_ascii=False)),
                     ('__SWORD__',json.dumps(cfg.holding)),('__NAME__',label),
                     ('__DESC__',f"连续全身　/　{cfg.height:g} cm　/　{len(skin.data.polygons):,} 四边面")]:
  src=src.replace(token,value)
 with page.open('x',encoding='utf-8') as f:
  f.write(src.replace('__INLINE__',base64.b64encode(gzip.compress(packed,compresslevel=3,mtime=0)).decode('ascii')))
 print('Viewer:',page,flush=True)
