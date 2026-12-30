"""Generate geometric clothing checks on original armatures without third-party data."""
import bpy as b, math, sys, json
from pathlib import Path
from mathutils import Vector
d=Path(sys.argv[-1]);d.mkdir(parents=True,exist_ok=True)
def put(name,data):
 with (d/(name+'.json')).open('x',encoding='utf8') as fp:json.dump(data,fp,ensure_ascii=False,indent=1)
def shell(name,center,r,height,dx,role):
 b.ops.mesh.primitive_uv_sphere_add(segments=18,ring_count=12,radius=1,location=center)
 o=b.context.object;o.name=name;o['qa_role']=role
 for v in o.data.vertices:
  v.co.x*=r;v.co.y*=r*.85;v.co.z*=height
 o.location.x+=dx
 return o
def bind(o,rig,bone):
 vg=o.vertex_groups.new(name=bone);vg.add(range(len(o.data.vertices)),1.,'REPLACE')
 mod=o.modifiers.new('Linear','ARMATURE');mod.object=rig
def save(name):
 assert not (d/(name+'.blend')).exists()
 b.ops.wm.save_as_mainfile(filepath=str(d/(name+'.blend')),compress=True)
def rigged(name,unit,radius,height,base,rig_name,names,reverse):
 b.ops.wm.read_factory_settings(use_empty=True)
 s=b.context.scene;s.unit_settings.system='METRIC';s.unit_settings.scale_length=unit
 scale=1/unit;O=Vector(base)*scale;H=height*scale
 arm=b.data.armatures.new('bones');rig=b.data.objects.new(rig_name,arm);s.collection.objects.link(rig)
 rig.location=O;b.context.view_layer.objects.active=rig;rig.select_set(True)
 b.ops.object.mode_set(mode='EDIT')
 for i,n in enumerate(names):
  p=arm.edit_bones.new(n);p.head=(0,0,0);p.tail=(0,0,H*.4)
  if i:p.parent=arm.edit_bones[names[0]]
 b.ops.object.mode_set(mode='OBJECT')
 # Distinct body and loose garment layers. Offset their origins, keep outward normals.
 torso=shell('trunk'if not reverse else '上身B',O+Vector((0,0,H*.65)),radius*scale,H*.23,0,'skin')
 coat=shell('jacket'if not reverse else '薄罩衣',torso.location,(radius+.014)*scale,H*.23+.018*scale,0,'shell')
 shift=Vector((.04,.01,0))*scale;coat.location+=shift
 for v in coat.data.vertices:v.co-=shift
 bind(torso,rig,names[-1]);bind(coat,rig,names[0])
 b.ops.mesh.primitive_uv_sphere_add(segments=12,ring_count=8,radius=H*.078,location=O+Vector((0,0,H*.93)))
 b.context.object.name='Crown'
 for sign in [-1,1]:
  for dz,x,rad,ht in [(.285,.076,.072,.26),(.66,radius+.07,.055,.19)]:
   b.ops.mesh.primitive_uv_sphere_add(segments=10,ring_count=7,radius=1,location=O+Vector((sign*x*scale,0,H*dz)))
   for v in b.context.object.data.vertices:v.co=(v.co.x*rad*scale,v.co.y*rad*scale,v.co.z*ht*H)
 ad=rig.animation_data_create();pb=rig.pose.bones[names[-1]]
 for label,amp in [('ordinary',.003),('squeeze',.023),('between',.023),('deep',.060)]:
  a=b.data.actions.new(name+'_'+label);a.use_fake_user=True;ad.action=a
  for f,u in [(1,0),(2,.25),(3 if label!='between' else 2.5,1),(4 if label!='between' else 3,.25),(5,0)]:
   pb.location.x=amp*u*scale*(-1 if reverse else 1);pb.keyframe_insert('location',frame=f)
  for fc in a.fcurves:
   for p in fc.keyframe_points:p.interpolation='LINEAR'
 s.frame_start=1;s.frame_end=5;s.frame_set(1)
 save(name)
 basecfg=dict(roles='tagged',pairs=[dict(inner='skin',outer='shell',mode='solid',gap_mm=2)],rig=rig.name,substeps=2)
 put(name+'_set',dict(basecfg,clips=[{'glob':name+'_*'}]))
 for label in ('squeeze','between','deep','ordinary'):
  put(name+'_'+label,dict(basecfg,clips=[dict(action=name+'_'+label)],repair=dict(inner='skin',outer='shell',max_mm=18,margin_mm=2)))
rigged('Long',1.,.149,1.89,(-.81,.08,0),'Mover',['corset','lumbar'],False)
rigged('Short',.01,.19,1.49,(.22,-.9,.03),'木偶骨架',['腰.A','过渡.B','胸腔.C'],True)
b.ops.wm.read_factory_settings(use_empty=True)
inner=shell('closed',(1.1,2.0,.5),.20,.283,0,'core')
b.ops.mesh.primitive_grid_add(x_subdivisions=10,y_subdivisions=10,size=.020,location=(1.1,2.,.778))
patch=b.context.object;patch.name='inside';patch['qa_role']='patch'
pins=patch.vertex_groups.new(name='fixed');pins.add(list(range(len(patch.data.vertices))),1.,'REPLACE')
save('Static')
cfg=dict(roles='tagged',pairs=[dict(inner='core',outer='patch',mode='solid',gap_mm=1)],repair=dict(inner='core',outer='patch',max_mm=15,margin_mm=1.6))
put('Static',cfg)
put('Static_open',dict(roles='tagged',pairs=[dict(inner='patch',outer='core',mode='solid')]))
put('Static_missing',dict(roles={'core':['missing'],'patch':['inside']},pairs=cfg['pairs']))

b.ops.wm.read_factory_settings(use_empty=True)
m=b.data.meshes.new('fold')
m.from_pydata([(-1,0,0),(1,0,0),(0,1,0),(0,.5,-1),(.01,.5,1),(0,-.1,.25)],[],[(0,1,2),(3,4,5)])
o=b.data.objects.new('pleat',m);o['qa_role']='drape';b.context.scene.collection.objects.link(o)
save('Fold')
put('Fold',dict(roles='tagged',pairs=[dict(inner='drape',outer='drape',mode='self')]))

b.ops.wm.read_factory_settings(use_empty=True)
for i in (-1,1):
 b.ops.mesh.primitive_cube_add(size=.2,location=(.02*i,0,.01*i))
 b.context.object['qa_role']='core'
for ob in b.context.scene.objects:ob.select_set(True)
b.ops.object.join()
b.context.object['qa_role']='core'
b.ops.mesh.primitive_grid_add(x_subdivisions=5,y_subdivisions=5,size=.04,location=(0.,0.,.02))
b.context.object['qa_role']='patch'
save('Multi')
put('Multi',cfg)

