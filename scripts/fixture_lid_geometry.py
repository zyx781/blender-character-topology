"""In-memory regression fixture for audit_lid_geometry.py. Use --factory-startup without a file.

At weight 1, Probe.A has a skin self-crossing. Probe.B intersects the other eyelid.
Two distant skin faces always intersect, so the default margin must exclude them.
"""
import bpy
import sys

if not bpy.app.background or bpy.data.filepath:
    raise RuntimeError('Run on a fresh background Blender without opening a .blend')
sc = bpy.context.scene
sc.unit_settings.system='METRIC'
sc.unit_settings.scale_length=.001
root=bpy.data.objects.new('TestParent',None)
sc.collection.objects.link(root)
root.location=(36,16,120)
root.rotation_euler=(.19,0,.34)


def mesh(name, vertices, polygons, offset, scale):
    me=bpy.data.meshes.new(name)
    me.from_pydata(vertices,[],polygons)
    me.update()
    ob=bpy.data.objects.new(name,me)
    sc.collection.objects.link(ob)
    ob.parent=root
    ob.location=offset
    ob.scale=scale
    return ob


def patch(x):
    return [(x-7,0,-5),(x+7,0,-5),(x+7,0,5),(x-7,0,5)]


verts=patch(-20)+patch(20)+[(-22,2,-2),(-18,2,-2),(-20,2,3)]
verts+=patch(100)+[(98,-2,-2),(102,2,-2),(100,2,3)]
skin=mesh('Fixture.Face',verts,[(0,1,2,3),(4,5,6,7),(8,9,10),(11,12,13,14),(15,16,17)],
          (10,5,1),(1.1,.8,1.1))
for name,x in [('Probe.A',-20),('Probe.B',20)]:
    mesh(name,patch(0),[(0,1,2,3)],(10+1.1*x,5+.8*4,1),(1.1,1,1.1))
skin.shape_key_add(name='Rest',from_mix=False)
close=skin.shape_key_add(name='CloseTest',from_mix=False)
close.data[10].co.y=-1
close.data[5].co.y=6
close.data[6].co.y=6
if '--frames' in sys.argv:
    for frame,value in [(1,0.),(3,1.),(5,0.)]:
        close.value=value
        close.keyframe_insert(data_path='value',frame=frame)
    sc.frame_set(1)
bpy.context.view_layer.update()

