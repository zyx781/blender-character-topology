"""Inspect two driven eye masks through real eyelid occlusion in an isolated Blender batch.

Read a JSON spec, emit original shader outputs as red (iris) and green (window
reflection). Blue records all visible eye geometry. Use single-material opaque
eye surfaces with scalar masks. Does not alter or save the source .blend.
"""
from pathlib import Path
import sys, json, time, hashlib, argparse, math
from mathutils import Matrix, Vector
import bpy
import numpy as np

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def check(test, why):
    if not test:
        raise ValueError(why)

def connected(sock, output, seen=None):
    seen=set() if seen is None else seen
    for link in sock.links:
        n=link.to_node
        if n==output and link.to_socket==n.inputs[0]:
            return True
        if n in seen or n.mute or not link.is_valid:
            continue
        seen.add(n)
        if any(connected(s,output,seen) for s in n.outputs):
            return True
    return False

def audit_shader(mat, spec):
    check(mat and mat.use_nodes,'Eye needs a material with shader nodes')
    tree=mat.node_tree
    dst=tree.get_output_node("CYCLES")
    check(dst and dst.inputs[0].is_linked,mat.name+' has no active surface')
    old=dst.inputs[0].links[0].from_node.name
    mask=[]
    for label in ['iris','glint']:
        n,i=spec[label]
        src=tree.nodes[n]
        check(not src.mute and isinstance(i,int) and 0<=i<len(src.outputs),n+' invalid output')
        s=src.outputs[i]
        check(s.type=='VALUE',n+' should expose a scalar channel')
        check(connected(s,dst),n+' is not connected to the surface')
        mask.append(s)
    check(mask[0]!=mask[1],'Masks must be distinct')
    mux=tree.nodes.new('ShaderNodeCombineColor')
    mux.mode='RGB'
    for i,o in enumerate(mask):
        tree.links.new(o,mux.inputs[i])
    mux.inputs[2].default_value=1.
    em=tree.nodes.new('ShaderNodeEmission')
    tree.links.new(mux.outputs[0],em.inputs[0])
    tree.links.new(em.outputs[0],dst.inputs[0])
    return dict(name=mat.name,prior_output=old,masks=[s.node.name+'.'+s.name for s in mask])

def scene_setup(s,spec):
    cam=s.objects[spec['camera']]
    check(cam.type=='CAMERA' and cam.data.type=='ORTHO','Use an orthographic front camera')
    check(not cam.constraints and not cam.parent and all(abs(x-1)<1.e-5 for x in cam.scale),'Use a free camera without constraints, parents or scale')
    eyes=[s.objects[n] for n in spec['eyes']]
    check(len(set(eyes))==len(eyes)==2,'Need screen-left and screen-right eyes')
    check(all(o.type=='MESH' and not o.hide_render and len(o.material_slots)==1 for o in eyes),'Expect two visible single material meshes')
    skin=s.objects[spec['skin']]
    check(skin.type=='MESH' and not skin.hide_render and skin.data.shape_keys,'Need visible skin with keys')
    masks=[]
    for m in dict.fromkeys(o.active_material for o in eyes):
        masks.append(audit_shader(m,spec))
    black=bpy.data.materials.new('Audit occluder')
    black.use_nodes=True
    t=black.node_tree
    em=t.nodes.new('ShaderNodeEmission')
    em.inputs[0].default_value=(0.,0.,0.,1.)
    t.links.new(em.outputs[0],t.get_output_node('CYCLES').inputs[0])
    prefixes=tuple(spec.get('occluder_prefixes',[]))
    blocked=[]
    for o in s.objects:
        if o in eyes or o.type=='CAMERA':continue
        if o==skin or (o.type in ('MESH','CURVE') and not o.hide_render and o.name.startswith(prefixes)):
            if not o.material_slots:o.data.materials.append(black)
            for sl in o.material_slots:
                sl.link='OBJECT'
                sl.material=black
            blocked.append(o.name)
        elif o.type in ('LIGHT','CURVE','MESH','FONT','VOLUME','SURFACE','CURVES','META','POINTCLOUD') or o.is_instancer:
            o.hide_render=True
    check(skin.name in blocked,'Missing skin occluder')
    for lyr in s.view_layers:lyr.material_override=None
    s.world=bpy.data.worlds.new('Black')
    s.world.color=(0.,0.,0.)
    r=s.render
    r.engine='CYCLES';s.cycles.device='CPU'
    s.cycles.samples=int(spec.get('samples',4))
    s.cycles.use_denoising=False
    s.cycles.use_adaptive_sampling=False
    s.cycles.max_bounces=0
    s.cycles.filter_width=.85
    s.cycles.seed=1
    r.use_compositing=False;r.use_sequencer=False
    r.use_motion_blur=False;r.use_stamp=False
    r.film_transparent=False;r.dither_intensity=0.
    r.use_persistent_data=True
    r.image_settings.file_format='PNG';r.image_settings.color_mode='RGB';r.image_settings.color_depth='8'
    s.view_settings.view_transform='Raw'
    s.view_settings.look='None';s.view_settings.exposure=0.;s.view_settings.gamma=1.
    s.view_settings.use_curve_mapping=False
    res=int(spec.get('resolution',1024))
    check(256<=res<=8192 and 1<=s.cycles.samples<=256,'Image settings out of bounds')
    r.resolution_x=res;r.resolution_y=res
    r.resolution_percentage=100;r.pixel_aspect_x=r.pixel_aspect_y=1.
    x0,y0,x1,y1=[int(q*res+.5) for q in spec['bounds']]
    check(0<=x0<x1<=res and 0<=y0<y1<=res and x1-x0>=32 and y1-y0>=16,'Need normalized left, top, right and bottom bounds')
    mid=int(spec.get('split',.5)*res+.5)-x0
    check(6<mid<x1-x0-6,'Horizontal split must be inside crop')
    r.use_border=True;r.use_crop_to_border=True
    r.border_min_x=(x0+.001)/res;r.border_max_x=min(1.,(x1+.001)/res)
    r.border_min_y=(res-y1+.001)/res;r.border_max_y=min(1.,(res-y0+.001)/res)
    s.camera=cam
    bpy.context.view_layer.update()
    m=cam.matrix_world.copy()
    centers=[o.matrix_world@(sum((Vector(x) for x in o.bound_box),Vector((0.,0.,0.)))/8.) for o in eyes]
    check((m.inverted()@centers[0]).x<(m.inverted()@centers[1]).x,'List eyes in camera-space left to right order')
    return dict(keys=skin.data.shape_keys.key_blocks,cam=cam,rest=m,pivot=(centers[0]+centers[1])*.5,
                masks=masks,occluders=blocked,crop=(x0,y0,x1,y1),width=x1-x0,height=y1-y0,mid=mid,res=res)

def orient(ctx,yaw,pitch):
    cam=ctx['cam'];mx=ctx['rest']
    axis=mx.to_3x3()
    rot=Matrix.Rotation(math.radians(yaw),4,axis@Vector((0,1,0)))@Matrix.Rotation(-math.radians(pitch),4,axis@Vector((1,0,0)))
    mat=Matrix.Translation(ctx['pivot'])
    cam.matrix_world=mat@rot@mat.inverted()@mx
    bpy.context.view_layer.update()

def measure(raster,offset):
    y,x=np.indices(raster.shape[:2],dtype=np.float64)
    x+=offset+.5;y+=.5
    ans={}
    for i,layer in enumerate(['iris','glint','eye']):
        weight=raster[:,:,i].astype(np.float64)
        area=weight.sum()
        ans[layer]=dict(area=round(float(area),4),
            center=[round(float((q*weight).sum()/area),4)for q in (x,y)]if area>.04 else None)
    edge=raster[:,:,2]>.025
    ans['edge']=int(edge[0].sum()+edge[-1].sum()+edge[:,0].sum()+edge[:,-1].sum())
    return ans

def render(ctx,target):
    bpy.context.scene.render.filepath=str(target)
    if bpy.ops.render.render(write_still=True)!={'FINISHED'}:raise RuntimeError('Render cancelled')
    im=bpy.data.images.load(str(target),check_existing=False)
    try:
        im.colorspace_settings.name='Non-Color'
        w,h=im.size[:]
        check((w,h)==(ctx['width'],ctx['height']),f'Unexpected crop size {w} by {h}')
        p=np.empty(w*h*4,np.float32)
        im.pixels.foreach_get(p)
        a=p.reshape(h,w,4)[::-1,:,:3]
        mid=ctx['mid']
        return [measure(a[:,:mid],0),measure(a[:,mid:],mid)]
    finally:bpy.data.images.remove(im)
def sample(spec):
    for name,k,v in [('neutral',None,0),('left','x',-1),('right','x',1),('up','y',1),('down','y',-1),
                     ('focus','focus',1),('half','blink',.5),('closed','blink',1),('close_screen_left','wink0',1),('close_screen_right','wink1',1)]:
        if k is None or k in spec['controls']:
            yield name,dict()if k is None else {k:v}
    if spec.get('corner_checks',False):
        for x in (-1,1):
            for y in (-1,1):
                for t in [.65,1.]:
                    yield f'corner{x}_{y}_{int(100*t)}',dict(x=x,y=y,blink=t,focus=1. if 'focus'in spec['controls']else 0.)

def rotate_sets(angles):
    check(angles and list(angles[0])==[0,0] and len(angles)<=45,'Start with [0,0], then add up to 44 views')
    for yaw,pitch in angles:
        check(all(math.isfinite(v)and abs(v)<=75 for v in (yaw,pitch)),'Unusable angle')
        yield yaw,pitch

def run(spec,folder):
    check(bpy.app.background,'Use an isolated Blender background process')
    check({'x','y','blink'}<=set(spec['controls']),'Missing essential controls')
    check(len(set(spec['controls'].values()))==len(spec['controls']),'Each control must have a distinct name')
    s=bpy.context.scene
    ctx=scene_setup(s,spec)
    keys=ctx['keys']
    check(all(n in keys and abs(keys[n].value)<1e-6 for n in spec['controls'].values()),'Start in a neutral pose')
    report=dict(scene=s.name,version=bpy.app.version_string,config=spec,views=[],issues=[],warnings=[],
                bounds=ctx['crop'],split=ctx['mid'],masks=ctx['masks'],occluders=ctx['occluders'])
    start=time.perf_counter()
    for i,(a,b) in enumerate(rotate_sets(spec.get('angles',[[0,0]]))):
        orient(ctx,a,b)
        table={}
        for label,state in sample(spec):
            for alias,k in spec['controls'].items():
                keys[k].value=state.get(alias,0)
            bpy.context.view_layer.update()
            for alias,k in spec['controls'].items():
                check(abs(keys[k].value-state.get(alias,0))<=1e-5,'Not independently controllable '+k)
            path=folder/f'{i:02}_{label}.png'
            table[label]=dict(pose=state,file=path.name,eyes=render(ctx,path),sha256=digest(path))
            print('PROBE',i,label,round(time.perf_counter()-start,2),flush=True)
        report['views'].append(dict(yaw=a,pitch=b,frames=table,camera=[list(row) for row in ctx['cam'].matrix_world]))
    for alias,k in spec['controls'].items():keys[k].value=0.
    return report

def score(report):
    spec=report['config']
    step=spec.get('min_shift',1.)
    check(math.isfinite(step) and step>0,'Minimum displacement must be positive')
    for i,view in enumerate(report['views']):
        frames=view['frames'];view['deltas']=[]
        for j,name in enumerate(spec['eyes']):
            def add(tag,why,error=True):
                report['issues' if error else 'warnings'].append(dict(view=i,eye=name,pose=tag,note=why))
            eye={k:v['eyes'][j] for k,v in frames.items()}
            base=eye['neutral']
            for layer in ('eye','iris','glint'):
                if base[layer]['area']<(.8 if layer=='glint' else 10.):add('neutral','no usable '+layer)
            for k,r in eye.items():
                if r['edge']:add(k,'ROI clips the eye or reaches the split')
                pose=frames[k]['pose']
                closed=pose.get('blink')==1. or pose.get('wink'+str(j))==1.
                if closed and r['eye']['area']>.04:add(k,'eye geometry visible at closure')
                if not closed and r['eye']['area']<1.:add(k,'eye fully occluded before closure')
                if k.startswith('close_screen_')and not closed and abs(r['eye']['area']-base['eye']['area'])>max(1.,base['eye']['area']*.025):add(k,'wink affects other eye')
            if not eye['closed']['eye']['area']<eye['half']['eye']['area']<base['eye']['area']:
                add('half','expected intermediate coverage')
            delta={}
            def drift(tag,dim,sig):
                d={}
                for layer in ('iris','glint'):
                    old,current=base[layer]['center'],eye[tag][layer]['center']
                    if old is None or current is None:
                        add(tag,layer+' is occluded',layer=='iris' or (tag in ('left','right') and i==0))
                        continue
                    v=sig*(current[dim]-old[dim]);d[layer]=round(v,4)
                    limit=step if layer=='iris' else step*.45
                    if tag=='focus':limit*=.5
                    if v<limit:add(tag,layer+' center has insufficient or reversed displacement',layer=='iris' or tag in ('left','right','focus'))
                delta[tag]=d
            for tag,dim,sig in [('left',0,-1),('right',0,1),('up',1,-1),('down',1,1)]:drift(tag,dim,sig)
            if 'focus' in eye:drift('focus',0,1 if j==0 else -1)
            view['deltas'].append(delta)
    report['result']='FAIL' if report['issues'] else 'REVIEW' if report['warnings'] else 'PASS'
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--spec',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--strict',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    src=Path(bpy.data.filepath)
    check(src.is_file(),'Open a saved, neutral source .blend')
    initial=digest(src)
    spec=json.loads(a.spec.read_text(encoding='utf-8-sig'))
    a.out.mkdir(parents=True,exist_ok=False)
    report=score(run(spec,a.out))
    check(initial==digest(src),'Source file changed')
    report.update(source=src.name,sha256=initial,spec_sha256=digest(a.spec),source_unchanged=True)
    (a.out/'report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
    print('AUDIT',report['result'],len(report['views']),'views',len(report['issues']),'issues',len(report['warnings']),'warnings',flush=True)
    if a.strict and report['result']!='PASS':raise RuntimeError('See report.json')
if __name__=='__main__':main()

