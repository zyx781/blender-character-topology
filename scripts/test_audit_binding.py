"""Run with Blender -b --factory-startup. Only uses synthetic meshes in memory."""
import bpy
from pathlib import Path
from types import SimpleNamespace
import sys,copy
sys.path.insert(0,str(Path(__file__).resolve().parent))
from audit_binding import scan,compare
if not bpy.app.background or bpy.data.filepath:
    raise RuntimeError('Use a fresh Blender background process, without a file')
sc=bpy.context.scene
bpy.ops.object.armature_add(enter_editmode=True)
rig=bpy.context.object
for i in range(5):
    b=rig.data.edit_bones.new('Extra'+str(i))
    b.head=(i+1,0,0)
    b.tail=(i+1,0,1)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.mesh.primitive_cube_add()
o=bpy.context.object
m=o.modifiers.new('Deform','ARMATURE')
m.object=rig
gs=[o.vertex_groups.new(name=k.name) for k in rig.data.bones]
gs[0].add(list(range(8)),1,'REPLACE')
mask=o.vertex_groups.new(name='cloth mask')
mask.add([0,3,4],1,'REPLACE')
rig.data.bones[-1].use_deform=False
gs[-1].add([0],1,'REPLACE')
opt=SimpleNamespace(rig=rig.name,mesh=[o.name],collection=None,max_influences=4,
    tolerance=1.e-5,require_all=False,linear=True,skin=o.name,loops=0)
def measure():return scan(sc,opt)
def row():return measure()['parts'][o.name]
start=measure()
assert not start['issues'] and start['skin']['base_islands']==1
assert start['parts'][o.name]['influences']=={1:8}
assert not any(compare(start,measure()).values())
opt.skin=None
opt.require_all=True
assert 'unused_deform_bones' in measure()['issues']
opt.require_all=False
gs[0].remove([0])
assert row()['examples']['unweighted']==[0]
gs[0].add([0],.7,'REPLACE')
assert row()['examples']['not_normalized']==[0]
for g in gs[:5]:g.add([0],.2,'REPLACE')
assert row()['examples']['too_many']==[0]
for g in gs[:5]:g.remove([0])
gs[1].add([0],1,'REPLACE')
assert not measure()['issues'] and compare(start,measure())['weights']==[o.name]
for prop,new,code in [('object',None,'wrong_armature'),('show_viewport',False,'armature_disabled'),
        ('show_render',False,'armature_disabled'),('use_vertex_groups',False,'not_groups_only'),
        ('use_bone_envelopes',True,'not_groups_only'),('use_deform_preserve_volume',True,'dual_quaternion'),
        ('vertex_group',mask.name,'conditional_weights')]:
    old=getattr(m,prop)
    setattr(m,prop,new)
    assert code in row()['faults'],prop
    setattr(m,prop,old)
other=copy.deepcopy(start)
other['bones'][rig.data.bones[0].name]['rest'][0]+=.1
assert compare(start,other)['rest']==[rig.data.bones[0].name]
other=copy.deepcopy(start)
other['parts'][o.name]['indices']='changed'
assert compare(start,other)['topology']==[o.name]
o.modifiers.remove(m)
assert 'armature_count' in row()['faults']
print('PASS synthetic binding and change detection')
