"""Run only with blender -b --factory-startup --python-exit-code 1 -P test_project_cage.py."""
import sys
from pathlib import Path
import tempfile
import bpy
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
import project_cage as C


def rejected(fn,msg):
    try:
        fn()
    except ValueError as e:
        assert msg in str(e),e
        return
    raise AssertionError('Expected rejection '+msg)


def mesh(name,shapes):
    m=bpy.data.meshes.new(name)
    vertices=[];faces=[]
    for x,y,z in shapes:
        k=len(vertices)
        vertices.extend([(-x,-y,z),(x,-y,z),(x,y,z),(-x,y,z)])
        faces.append([k,k+1,k+2,k+3])
    m.from_pydata(vertices,[],faces);m.update()
    obj=bpy.data.objects.new(name,m)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def bounds(seg):
    return [min(r[d]for r in seg for d in (j,j+2))for j in (0,1)]+[max(r[d]for r in seg for d in (j,j+2))for j in (0,1)]


def run(folder):
    sc=bpy.context.scene
    sc.render.resolution_x=sc.render.resolution_y=400
    sc.render.pixel_aspect_x=sc.render.pixel_aspect_y=1.
    obj=mesh('TestMesh',[(1,.5,0),(.2,.1,-.5)])
    mesh('Behind',[(.23,.22,-.3)]);mesh('Before',[(.14,.17,.2)])
    camera=bpy.data.objects.new('Probe',bpy.data.cameras.new('Projection'))
    sc.collection.objects.link(camera)
    camera.data.type='ORTHO';camera.data.ortho_scale=4;camera.location.z=5.;sc.camera=camera
    test=folder/'sample.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(test),compress=True,relative_remap=False)
    out=folder/'result.json'
    argv=['--skin','TestMesh','--camera','Probe','--out',str(out),'--width','400',
          '--outline','Before','--outline','Behind']
    args=C.read_options(argv)
    def call():return C.export(args)['cameras']['Probe']
    data=call()
    for k in ('cage','outline'):
        seg=data['layers'][k]['segments']
        assert len(seg)==4 and bounds(seg)==[100,150,300,250],seg
    assert len(data['extra']['Before']['segments'])==4 and not data['extra']['Behind']['segments']
    obj.scale.x=-1
    assert bounds(call()['layers']['outline']['segments'])==[100,150,300,250]
    obj.scale.x=1.
    camera.data.shift_x=.1
    assert bounds(call()['layers']['cage']['segments'])==[60,150,260,250]
    camera.data.shift_x=0.;sc.render.resolution_y=300
    assert bounds(call()['layers']['cage']['segments'])==[100,100,300,200]
    sc.render.resolution_y=400;sc.render.pixel_aspect_y=2.
    assert call()['height']==800
    sc.render.pixel_aspect_y=1.
    camera.data.type='PERSP'
    rejected(call,'orthographic')
    camera.data.type='ORTHO'
    camera.data.clip_end=3.
    rejected(call,'clipped')
    camera.data.clip_end=10.
    rejected(lambda:C.read_options(argv+['--camera','Probe']),'Duplicate')
    rejected(lambda:C.read_options(argv+['--roi','0','1','.8','.7']),'ROI')
    rejected(lambda:C.read_options(argv+['--step','0']),'spacing')
    obj.shape_key_add(name='Basis');move=obj.shape_key_add(name='Shift')
    for pt in move.data:pt.co.x+=.25
    move.value=1.
    doc=C.export(args)
    assert doc['activeKeys']=={'Shift':1.}
    lay=doc['cameras']['Probe']['layers']
    assert bounds(lay['cage']['segments'])==[100,150,300,250]
    assert bounds(lay['outline']['segments'])==[125,150,325,250]
    sub=obj.modifiers.new('Preview','SUBSURF');sub.show_render=False
    assert C.export(args)['viewportRenderDifferences']==['Preview']
    out.write_text('untouched','utf-8')
    rejected(lambda:C.read_options(argv),'exists')
    assert out.read_text('utf-8')=='untouched' and C.fingerprint(test)==doc['sha256']
    print('PASS projection, occlusion, scale, camera shift, aspect, errors, shape keys, modifiers, no overwrite')


if __name__=='__main__':
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Use background mode and --factory-startup with no input file.')
    with tempfile.TemporaryDirectory(prefix='test-cage-')as td:
        run(Path(td))

