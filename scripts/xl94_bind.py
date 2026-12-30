"""Blender 4.5 LTS, background -- ASSET_DIR PLAN.json NEW.blend. T-pose only."""
import bpy as b, sys, json, math
from pathlib import Path
from mathutils import Vector, Matrix
from mathutils.kdtree import KDTree
lib,plan,out=map(Path,sys.argv[sys.argv.index('--')+1:])
assert b.app.background and out.suffix=='.blend' and not out.exists()
spec=json.loads(plan.read_text(encoding='utf-8-sig'))
ref=json.loads((lib/'XL94.json').read_text(encoding='utf-8-sig'))
B=ref['bones']
assert spec['mode'] in ('TEMPLATE','BIND')
if spec['mode']=='TEMPLATE':b.ops.wm.read_factory_settings(use_empty=True)
s=b.context.scene
assert not any(o.type=='ARMATURE' for o in s.objects) and ref['rig'] not in b.data.objects
assert s.unit_settings.scale_length==1
s.unit_settings.system='METRIC';s.render.fps=60;s.render.fps_base=1
with b.data.libraries.load(str(lib/'XL94.blend'),link=False) as (src,dst):dst.objects=[ref['rig']]
rig=dst.objects[0];s.collection.objects.link(rig)
rig.show_in_front=True;rig.hide_set(False);rig.hide_viewport=False;rig.data.display_type='OCTAHEDRAL'
rig.data.pose_position='POSE'
assert rig.matrix_world.is_identity and set(rig.data.bones.keys())==set(B)
def select(obj):
 b.ops.object.select_all(action='DESELECT');obj.select_set(True);b.context.view_layer.objects.active=obj
select(rig)
scale=spec['height']/1.75
assert .5<scale<2
def axis(keys,base):
 v=[spec.get(k,x*scale) for k,x in zip(keys,base)]
 assert all(math.isfinite(x)for x in v) and all(a<b for a,b in zip(v,v[1:]))
 def warp(t):
  t0=abs(t);j=next((i for i,x in enumerate(base) if x>=t0 and i),len(base)-1)
  return math.copysign(v[j-1]+(t0-base[j-1])*(v[j]-v[j-1])/(base[j]-base[j-1]),t)
 return warp
X=axis(['origin','hip_x','shoulder_x','elbow_x','wrist_x','fingertip_x'],[0,.082,.176,.43,.642,.82])
Z=axis(['origin','ankle_z','knee_z','hip_z','shoulder_z','head_z','height'],[0,.103,.532,.95,1.43,1.57,1.75])
assert not spec.get('origin',0)
def warp(p):return Vector((X(p[0]),p[1]*spec.get('depth_scale',scale),Z(p[2])))
b.ops.object.mode_set(mode='EDIT')
for k,r in B.items():
 eb=rig.data.edit_bones[k];eb.use_connect=False
 eb.head=warp(r['head']);eb.tail=warp(r['tail'])
 assert eb.length>.001,k
 eb.align_roll(Matrix(r['A']).col[2])
for k,r in B.items():
 eb=rig.data.edit_bones[k]
 if r['connect']:
  assert (eb.head-eb.parent.tail).length<1e-5
  eb.use_connect=True
b.ops.object.mode_set(mode='OBJECT')
for k,r in B.items():
 p=rig.pose.bones[k]
 assert (p.parent and p.parent.name)==r['parent'] and p.bone.use_deform==r['deform'] and p.rotation_mode==r['rotation_mode']
 assert all(c.target==rig for c in p.constraints if hasattr(c,'target') and c.subtarget)
if spec['mode']=='BIND':
 skin=s.objects[spec['skin']];layers=[s.objects[k] for k in spec.get('transfer',[])]
 assert skin not in layers and len(layers)==len(set(layers))
 for o in [skin]+layers:
  assert o.type=='MESH' and o.visible_get() and o.matrix_world.is_identity and not o.parent and o.data.users==1 and o.data.vertices
  assert not any(m.type=='ARMATURE' for m in o.modifiers) and not (set(o.vertex_groups.keys()) & set(B))
 verts=skin.data.vertices
 assert abs(max(v.co.z for v in verts)-spec['height'])<.026
 assert abs(max(v.co.x for v in verts)-X(.82))<.045 and abs(min(v.co.x for v in verts)+X(.82))<.045,'Confirm T-pose hand landmarks'
 adj=[[]for v in verts]
 for e in skin.data.edges:
  i,j=e.vertices;adj[i].append(j);adj[j].append(i)
 seen={0};stack=[0]
 while stack:
  for i in adj[stack.pop()]:
   if i not in seen:seen.add(i);stack.append(i)
 assert len(seen)==len(verts),'Skin must be connected'
 for p in rig.data.bones:
  if p.name.startswith(('Pony','Hem','ElbowBend','WristBend','ForearmTwist')):p.use_deform=False
 skin.select_set(True)
 status=b.ops.object.parent_set(type='ARMATURE_AUTO')
 assert 'FINISHED' in status
 for p in rig.data.bones:p.use_deform=B[p.name]['deform']
 def normalized(pairs):
  pairs=sorted(((k,v)for k,v in pairs if v>1e-6),key=lambda x:-x[1])[:4]
  total=sum(v for k,v in pairs)
  assert total>1e-6,'Unweighted vertex. Repair heat weights before proceeding'
  return [(k,v/total)for k,v in pairs]
 def assign(o,table):
  for g in list(o.vertex_groups):
   if g.name in B:o.vertex_groups.remove(g)
  groups={k:o.vertex_groups.new(name=k)for k in sorted({k for row in table for k,v in row})}
  for i,row in enumerate(table):
   for k,v in row:groups[k].add([i],v,'REPLACE')
  mod=next(m for m in o.modifiers if m.type=='ARMATURE')
  mod.use_deform_preserve_volume=False
 names={g.index:g.name for g in skin.vertex_groups if g.name in B and B[g.name]['deform']}
 table=[normalized((names[g.group],g.weight)for g in v.groups if g.group in names)for v in verts]
 # Share arm rotation locally. Keep all off-arm, hand digit and non-skin influences separate.
 for v in verts:
  row=dict(table[v.index]);side='.L' if v.co.x>0 else '.R'
  u,l,h=['UpperArm'+side,'LowerArm'+side,'Hand'+side]
  E=rig.data.bones[l].head_local;W=rig.data.bones[h].head_local
  t=(v.co-E).dot(W-E)/(W-E).length_squared
  for aux,sources,center,width,amount in [('ElbowBend',[u,l],0,.22,.52),('WristBend',[l,h],1,.16,.47),('ForearmTwist',[l],.80,.57,.58)]:
   factor=amount*max(0,1-abs((t-center)/width))**1.5
   if not factor:continue
   moved=0
   for k in sources:
    if k in row:
     moved+=row[k]*factor;row[k]*=1-factor
   if moved:row[aux+side]=moved
  table[v.index]=normalized(row.items())
 assign(skin,table)
 tree=KDTree(len(verts))
 for v in verts:tree.insert(v.co,v.index)
 tree.balance()
 for o in layers:
  weights=[]
  for v in o.data.vertices:
   near=tree.find_n(v.co,4);acc={}
   for co,idx,dist in near:
    for k,w in table[idx]:acc[k]=acc.get(k,0)+w/(dist**2+1e-9)
   weights.append(normalized(acc.items()))
  o.modifiers.new('XL94','ARMATURE').object=rig;o.parent=rig;assign(o,weights)
 select(rig)
 print('WEIGHTS',len(verts),len(layers))
for area in b.context.screen.areas:
 if area.type=='VIEW_3D':
  view=area.spaces.active;view.region_3d.view_location=(0,0,spec['height']*.5)
  view.region_3d.view_rotation=(.70710678,.70710678,0.,0.);view.region_3d.view_distance=2.65*scale;view.region_3d.view_perspective='ORTHO'
b.context.view_layer.update()
b.ops.wm.save_as_mainfile(filepath=str(out.resolve()),compress=True)
print('OK',len(rig.data.bones),sum(p.use_deform for p in rig.data.bones))
