"""Render matched orthographic portraits and an untextured cheek/jaw check in a temporary Blender session."""
from pathlib import Path
import sys, argparse, math
import bpy
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parent))
from body_from_sheet import LAYOUT
from fit_landmarks import fingerprint
def main():
 p=argparse.ArgumentParser()
 p.add_argument('--out',type=Path,required=True)
 p.add_argument('--size',type=int,default=640)
 p.add_argument('--samples',type=int,default=8)
 p.add_argument('--hide',action='append',default=[],help='Exact collection name for prop or set')
 p.add_argument('--bare-hide',action='append',default=[],help='Exact collection name for hair or collar')
 p.add_argument('--frame-mm',nargs=3,type=float,metavar=('DEPTH','HEIGHT','SPAN'),help='Reuse identical camera centre Y/Z and field width')
 p.add_argument('--optix',action='store_true')
 a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
 if not bpy.app.background or a.out.exists() or not 128<=a.size<=4096 or not 1<=a.samples<=128:raise ValueError('Use a new directory in background mode and check sampling')
 o=bpy.data.objects['Skin'];scene=bpy.context.scene
 if fingerprint(o.data)!=LAYOUT:raise ValueError('Expected HM08 layout')
 lip=o.matrix_world @ o.data.vertices[474].co
 eye=o.matrix_world @ o.data.vertices[7748].co
 if a.frame_mm:depth,height,span=[v/1000 for v in a.frame_mm]
 else:
  height=.74*eye.z+.26*lip.z;depth=eye.y*.48;span=abs(eye.z-lip.z)*4.96
 if not .1<span<.75:raise ValueError('Check frame in mm')
 for name in a.hide:bpy.data.collections[name].hide_render=True
 a.out.mkdir(parents=True)
 print('FRAME_MM',depth*1000,height*1000,span*1000,flush=True)
 if a.optix:
  pref=bpy.context.preferences.addons['cycles'].preferences
  pref.compute_device_type='OPTIX';pref.get_devices()
  for d in pref.devices:d.use=d.type=='OPTIX'
  if not any(d.use for d in pref.devices):raise ValueError('No OptiX device; run without --optix')
  scene.cycles.device='GPU'
 scene.render.engine='CYCLES';scene.cycles.samples=a.samples;scene.cycles.use_denoising=True
 scene.render.resolution_x=scene.render.resolution_y=a.size
 scene.render.resolution_percentage=100;scene.render.image_settings.file_format='PNG'
 cam=bpy.data.objects.new('Review',bpy.data.cameras.new('Review'));scene.collection.objects.link(cam);scene.camera=cam
 cam.data.type='ORTHO';cam.data.ortho_scale=span
 def shot(tag,angle,pitch):
  t,h=map(math.radians,(angle,pitch));target=Vector((lip.x,depth,height))
  cam.location=target+Vector((math.sin(t)*math.cos(h),-math.cos(t)*math.cos(h),math.sin(h)))*4
  cam.rotation_euler=(target-cam.location).to_track_quat('-Z','Y').to_euler()
  scene.render.filepath=str(a.out/(tag+'.png'));bpy.ops.render.render(write_still=True)
 shot('front',0,0);shot('angle',38,0)
 for name in a.bare_hide:bpy.data.collections[name].hide_render=True
 shot('bare',0,0);shot('profile',90,0);shot('below',25,-22)
 clay=bpy.data.materials.new('Neutral clay');clay.diffuse_color=(.52,.52,.52,1)
 bpy.context.view_layer.material_override=clay
 for obj in scene.objects:
  if obj.type=='CURVE':obj.hide_render=True
 shot('clay',35,5)
if __name__=='__main__':main()
