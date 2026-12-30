"""Regression fixture for audit_gaze_layers.py, requires Blender background with an empty startup file."""
from pathlib import Path
import bpy,sys,json,argparse,copy
from mathutils import Vector
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from audit_gaze_layers import run,score,audit_shader

def plate(name,center,r,y,z0,z1):
    m=bpy.data.meshes.new(name)
    m.from_pydata([(center-r,y,z0),(center+r,y,z0),(center+r,y,z1),(center-r,y,z1)],[],[(0,1,2,3)])
    m.update()
    obj=bpy.data.objects.new(name,m)
    bpy.context.scene.collection.objects.link(obj)
    return obj

def driven(skt,expr,keys):
    d=skt.driver_add('default_value').driver
    for sym,label in [('x','GazeX'),('y','GazeY'),('f','Focus')]:
        v=d.variables.new();v.name=sym;v.type='SINGLE_PROP'
        t=v.targets[0];t.id_type='KEY';t.id=keys;t.data_path='key_blocks["'+label+'"].value'
    d.type='SCRIPTED';d.expression=expr

def fixture():
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Call with --background --factory-startup and no existing file')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc=bpy.context.scene
    camera=bpy.data.cameras.new('Front')
    cam=bpy.data.objects.new('Front',camera)
    sc.collection.objects.link(cam);camera.type='ORTHO';camera.ortho_scale=2.
    cam.location=(0,-5,0)
    cam.rotation_euler=Vector((0,1,0)).to_track_quat('-Z','Y').to_euler()
    sc.camera=cam
    skin=plate('Lid',0.,1.,-.04,.23,.85)
    skin.shape_key_add(name='Basis')
    for n in ['GazeX','GazeY','Focus','Blink']:
        block=skin.shape_key_add(name=n,from_mix=False)
        if n.startswith('Gaze'):block.slider_min=-1.
        if n=='Blink':
            for v in block.data:v.co.z-=.46
    for side,sig in [('Left',1),('Right',-1)]:
        eye=plate(side,-.46*sig,.32,0.,-.18,.18)
        mat=bpy.data.materials.new(side)
        mat.use_nodes=True;eye.data.materials.append(mat)
        nd=mat.node_tree.nodes;link=mat.node_tree.links.new
        xyz=nd.new('ShaderNodeTexCoord')
        mux=nd.new('ShaderNodeCombineColor')
        for ch,(name,offset,amount)in enumerate([('Iris',0.,.1),('Glint',-.065,.075)]):
            c=nd.new('ShaderNodeCombineXYZ')
            driven(c.inputs[0],str(-.46*sig+offset)+'+'+str(amount)+'*x+'+str(sig*.03)+'*f',skin.data.shape_keys)
            driven(c.inputs[2],str(-offset)+'+0.051*y',skin.data.shape_keys)
            distance=nd.new('ShaderNodeVectorMath');distance.operation='DISTANCE'
            link(xyz.outputs['Object'],distance.inputs[0]);link(c.outputs[0],distance.inputs[1])
            r=nd.new('ShaderNodeMath');r.name=name;r.operation='LESS_THAN'
            link(distance.outputs['Value'],r.inputs[0]);r.inputs[1].default_value=.125 if not ch else .028
            link(r.outputs[0],mux.inputs[ch])
        em=nd.new('ShaderNodeEmission')
        link(mux.outputs[0],em.inputs[0])
        link(em.outputs[0],mat.node_tree.get_output_node('CYCLES').inputs[0])
    bpy.context.view_layer.update()
    return dict(skin='Lid',eyes=['Left','Right'],camera='Front',iris=['Iris',0],glint=['Glint',0],
                controls=dict(x='GazeX',y='GazeY',focus='Focus',blink='Blink'),
                bounds=[.06,.35,.94,.65],resolution=320,samples=3)

def test(out):
    out.mkdir(parents=True,exist_ok=False)
    spec=fixture()
    (out/'input.json').write_text(json.dumps(spec,indent=2),encoding='utf8')
    report=run(spec,out)
    result=score(copy.deepcopy(report))
    if result['result']!='PASS':raise AssertionError((result['issues'],result['warnings']))
    checks=[]
    for tag in ('closure','frozen_glint','focus_wrong_sign','crop','missing_eye','static_iris','half'):
        t=copy.deepcopy(report)
        x={k:v['eyes'][0] for k,v in t['views'][0]['frames'].items()}
        if tag=='closure':x['closed']['eye']['area']=1.
        elif tag=='frozen_glint':x['left']['glint']=x['neutral']['glint']
        elif tag=='focus_wrong_sign':x['focus']['iris']['center'][0]=x['neutral']['iris']['center'][0]-2
        elif tag=='crop':x['right']['edge']=8
        elif tag=='missing_eye':x['neutral']['eye']['area']=0.
        elif tag=='static_iris':x['up']['iris']=x['neutral']['iris']
        elif tag=='half':x['half']['eye']['area']=x['neutral']['eye']['area']
        assert score(t)['result']=='FAIL',tag
        checks.append(dict(case=tag,issue=t['issues'][0]))
    with (out/'test.json').open('x',encoding='utf8')as f:json.dump(dict(render=result,negative=checks),f,indent=2)
    print('PASS synthetic eye scene and',len(checks),'negative measurement fixtures')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    test(p.parse_args(sys.argv[sys.argv.index('--')+1:]).out)

