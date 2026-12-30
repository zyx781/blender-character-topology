"""Render one reported frame from four sides in a scratch scene in background Blender."""
import sys, json, math, argparse, importlib.util
from pathlib import Path
import bpy as b
sys.dont_write_bytecode=True
import numpy as np
from mathutils import Vector,Matrix
spec=importlib.util.spec_from_file_location('garment_gate',Path(__file__).with_name('cloth_gate.py'))
g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
ap=argparse.ArgumentParser()
ap.add_argument('blend',type=Path);ap.add_argument('--report',type=Path,required=True)
ap.add_argument('--clip');ap.add_argument('--event',type=int,default=0)
ap.add_argument('--angle',type=float,default=0);ap.add_argument('--out',type=Path,required=True)
opt=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
g.require(b.app.background and opt.out.suffix=='.png' and not opt.out.exists(),'New PNG required in background')
data=json.loads(opt.report.read_text(encoding='utf8'));cfg=data['profile']
scene=g.load(opt.blend)
rec=next(j for j in data['jobs'] if j.get('events')and (not opt.clip or j['name']==opt.clip))
job=next(j for j in g.jobs(cfg)if j['name']==rec['name'])
g.require(0<=opt.event<len(rec['events']),'Event index out of range')
ev=rec['events'][opt.event];frame=ev['peak']['frame']
g.require(frame in g.activate(scene,cfg,job),'Selected frame not in the same clip')
g.seek(scene,frame);g.setup(scene,cfg)
graph=b.context.evaluated_depsgraph_get()
shapes=[g.Surface(scene.objects[k],graph)for k in ev['objects']]
a,c=shapes
hits=a.tree.overlap(c.tree)
if a.o==c.o:
    hits=[(i,j)for i,j in hits if i<j and set(a.m.polygons[i].vertices).isdisjoint(a.m.polygons[j].vertices)]
mark=[{p[i] for p in hits}for i in range(2)]
if ev['mode']=='solid' or ev['gap_mm']:
    bad=set()
    for idx,pt,pos,face,dist in g.distances(a,c,ev['mode']=='solid',ev['gap_mm'],scene.unit_settings.scale_length*1000):
        mark[0].add(face)
        if idx<len(c.X):bad.add(idx)
        else:mark[1].add(idx-len(c.X))
    if bad:mark[1].update(f.index for f in c.m.polygons if not bad.isdisjoint(f.vertices))
if a.o==c.o:
    mark[0]|=mark[1];shapes=[a]
def material(name,color):
    m=b.data.materials.new(name);m.diffuse_color=(*color,1.);return m
palette=[material('inner',(.045,.23,.43)),material('outer',(.81,.76,.61)),material('contact',(1.,.045,.012))]
allxyz=np.vstack([sh.X for sh in shapes])
center=Vector((allxyz.min(axis=0)+allxyz.max(axis=0))*.5)
size=max(np.ptp(allxyz[:,2]),np.linalg.norm(np.ptp(allxyz[:,:2],axis=0)))*1.08
g.require(size>0 and math.isfinite(size),'Invalid bounds')
out=b.data.scenes.new('Garment review')
out.render.engine='BLENDER_WORKBENCH'
out.display.shading.color_type='MATERIAL';out.display.shading.light='STUDIO'
out.display.shading.show_cavity=True;out.display.shading.cavity_type='WORLD'
out.display.shading.background_type='WORLD'
out.world=b.data.worlds.new('Slate');out.world.color=(.043,.067,.103)
out.render.resolution_x=1200;out.render.resolution_y=1200;out.render.resolution_percentage=100
out.display.render_aa='5';out.render.image_settings.file_format='PNG'
out.view_settings.view_transform='Standard'
for i,sh in enumerate(shapes):
    m=sh.m.copy();m.materials.clear();m.materials.append(palette[i]);m.materials.append(palette[2])
    m.polygons.foreach_set('material_index',np.array([int(j in mark[i])for j in range(len(m.polygons))],dtype=np.int32))
    for j in range(4):
        o=b.data.objects.new('angle_'+str(j),m);out.collection.objects.link(o)
        shift=Matrix.Translation(Vector(((j%2-.5)*size,0,(.5-j//2)*size)))
        rot=Matrix.Rotation(math.radians(opt.angle+j*90),4,'Z')
        o.matrix_world=shift@rot@Matrix.Translation(-center)@sh.mat
cam=b.data.objects.new('Contact camera',b.data.cameras.new('orthographic'));out.collection.objects.link(cam)
cam.data.type='ORTHO';cam.data.ortho_scale=size*2;cam.location=(0,-4*size,0);cam.rotation_euler.x=math.pi*.5
cam.data.clip_start=size*.01;cam.data.clip_end=size*10;out.camera=cam
opt.out.parent.mkdir(parents=True,exist_ok=True);out.render.filepath=str(opt.out.resolve())
b.ops.render.render(scene=out.name,write_still=True)
g.require(opt.out.is_file(),'Render failed')
print(rec['name'],frame,ev['objects'],'highlighted faces',[len(t)for t in mark])

