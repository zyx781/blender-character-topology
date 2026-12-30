"""Factory-startup background test scene. One eye has optional cover, the other exposes a slit."""
import bpy
assert bpy.app.background and not bpy.data.filepath
bpy.context.scene.unit_settings.system='METRIC'
bpy.context.scene.unit_settings.scale_length=.001

def make(name,rects):
    v=[];f=[]
    for x,dx,y,z0,z1 in rects:
        i=len(v)
        v.extend([(x-dx,y,z0),(x+dx,y,z0),(x+dx,y,z1),(x-dx,y,z1)])
        f.append((i,i+1,i+2,i+3))
    me=bpy.data.meshes.new(name)
    me.from_pydata(v,[],f);me.update()
    ob=bpy.data.objects.new(name,me)
    bpy.context.scene.collection.objects.link(ob)
    return ob

face=make('TestSkin',[(x,7,-1,z0,z1) for x in (10,-10) for z0,z1 in [(-7,-2),(2,7)]])
make('TestEye.L',[(10,3,0,-2,2)])
make('TestEye.R',[(-10,3,0,-2,2)])
make('TestCover',[(-10,6,-1.1,-.65,.65)])
face.shape_key_add(name='Basis',from_mix=False)
for name,gap in [('Clean',-.1),('Gap',.36)]:
    k=face.shape_key_add(name=name,from_mix=False)
    for i in [0,8]:
        for j in [2,3]:k.data[i+j].co.z=-gap
        for j in [4,5]:k.data[i+j].co.z=gap
bpy.context.view_layer.update()

