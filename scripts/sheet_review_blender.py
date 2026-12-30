"""Blender: packed reference and editable points only. No skin is inferred here."""
import bpy,json,sys,math,hashlib
from mathutils import Quaternion
from pathlib import Path
src,out=map(Path,sys.argv[sys.argv.index('--')+1:])
d=json.loads((out/'front_review.json').read_text('utf8'))
assert hashlib.sha256(src.read_bytes()).hexdigest()==d['sha256']
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene
w,h=d['page']
def group(label):
    col=bpy.data.collections.new(label)
    scene.collection.children.link(col)
    return col
paper=group('01 · 原图 | 正视图')
points=group('02 · 五官候选 | 未验收')
body=group('03 · 正面关节候选')
def empty(name,x,y,size,col,style='CIRCLE'):
    o=bpy.data.objects.new(name,None)
    col.objects.link(o)
    o.empty_display_type=style
    o.empty_display_size=size*.001
    o.location=(x*.001,0,-y*.001)
    o.rotation_euler.x=math.pi/2
    o.show_in_front=True
    return o
ref=empty('原图 | 仅供量取',w/2,h/2,w,paper,'IMAGE')
ref.data=bpy.data.images.load(str(src))
ref.data.pack()
ref.empty_image_depth='BACK'
ref.show_in_front=False
ref.hide_select=True
labels={11:'画左外眼角',12:'画左上睑',13:'画左内眼角',15:'画左下睑',17:'画右内眼角',18:'画右上睑',19:'画右外眼角',21:'画右下睑',23:'鼻',2:'颏'}
markers=[]
for i,(x,y,sc) in enumerate(d['landmarks']):
    if sc<.4 or d['spread_px'][i]>d['eye_limit']:continue
    eye=i in d['eye_indices']
    o=empty(f'{i:02d} · '+labels.get(i,'五官候选'),x,y,h*(.00145 if eye else .00082),points)
    o['score']=sc
    o['spread_px']=d['spread_px'][i]
    markers.append((o.name,x,y,eye))
for name,pair in d['front_candidates'].items():
    for side,(x,y) in zip(['画左','画右'],pair):
        empty(name+' · '+side,x,y,h*.006,body)
assert markers
scene['status']='测量台 · 三面身体识别未通过，只有正面候选点'
scene['blocked']=d['reason']
scene['image_sha256']=d['sha256']
scene['omitted_front']=','.join(d['omitted'])
x,y,_=d['landmarks'][23]
for area in bpy.context.screen.areas:
    if area.type!='VIEW_3D':continue
    v=area.spaces.active
    v.region_3d.view_rotation=Quaternion((1,0,0),math.pi/2)
    v.region_3d.view_perspective='ORTHO'
    v.region_3d.view_location=(x*.001,0,-y*.001)
    v.region_3d.view_distance=h*.000115
    v.overlay.show_floor=False
    v.overlay.show_axis_x=False
    v.overlay.show_axis_y=False
    v.overlay.show_axis_z=False
    v.overlay.show_ortho_grid=False
    v.overlay.show_cursor=False
    v.overlay.show_text=False
    v.show_region_ui=False
    v.shading.background_type='VIEWPORT'
    v.shading.background_color=(.9,.9,.9)
bpy.context.preferences.filepaths.save_version=0
f=out/'review.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(f),compress=True,relative_remap=False)
bpy.ops.wm.open_mainfile(filepath=str(f),use_scripts=False)
objects=bpy.context.scene.objects
assert any(o.type=='EMPTY' and o.empty_display_type=='IMAGE' and o.data.packed_file and tuple(o.data.size)==(w,h) for o in objects)
err=max(math.hypot(objects[k].location.x*1000-u,-objects[k].location.z*1000-v) for k,u,v,e in markers)
assert err<.002 and not any(o.type=='MESH' for o in objects)
(out/'review_check.json').write_text(json.dumps(dict(markers=len(markers),eyes=sum(e for k,u,v,e in markers),
    max_coordinate_round_trip_px=err,packed=True,mode='review_only'),indent=2),encoding='utf8')
