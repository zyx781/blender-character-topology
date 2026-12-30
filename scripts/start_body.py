"""Build a single native skin, two hand test shapes, and a right-hand inspection camera."""
import argparse
from math import radians
from pathlib import Path
import sys
import bpy
from mathutils import Vector, Matrix

if __package__:
    from .hm08 import geometry, joint_data, same_topology
    from .audit_skin import check
    from .wire import topology_material
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from hm08 import geometry, joint_data, same_topology
    from audit_skin import check
    from wire import topology_material


def axes(joint, side):
    wrist = joint('wrist.' + side)
    tip = joint('finger3-3.' + side, 'tail')
    forward = (tip - wrist).normalized()
    radial = (joint('finger2-1.' + side) - joint('finger5-1.' + side)).normalized()
    palm = radial.cross(forward).normalized() * (1 if side=='R' else -1)
    return wrist, tip, forward, radial, palm


def curl_key(ob, points, joint, weights, side):
    # Weighted rotations of existing vertices only. Leave non-finger weights at rest.
    key = ob.shape_key_add(name='Curl.'+side, from_mix=False)
    wrist, tip, forward, radial, palm = axes(joint, side)
    for i in range(1, 6):
        prefix = 'finger'+str(i)+'-'
        transform = Matrix.Identity(4)
        for j in range(1, 4):
            bone = prefix+str(j)+'.'+side
            pivot = joint(bone)
            tangent = (joint(bone, 'tail') - pivot).normalized()
            axis = tangent.cross(palm) if i>1 else tangent.cross(forward*.9 + palm*.4 - radial*.6)
            degrees = ([13,17,15] if i==1 else [28,44,22])[j-1]
            if i>1:
                degrees *= (.84 + (i-2)*.075)
            rot = Matrix.Rotation(radians(degrees), 4, axis.normalized())
            transform = transform @ Matrix.Translation(pivot) @ rot @ Matrix.Translation(-pivot)
            vg = ob.vertex_groups.new(name=bone)
            for idx, weight in weights[bone]:
                if idx < len(key.data) and weight>0:
                    vg.add([idx], weight, 'REPLACE')
                    key.data[idx].co += weight * ((transform @ points[idx]) - points[idx])
    key.value = 0


def scene_item(sc, data, location, target):
    item = bpy.data.objects.new(data.name, data)
    sc.collection.objects.link(item)
    item.location = location
    item.rotation_euler = (target-location).to_track_quat('-Z','Y').to_euler()
    return item


def setup_view(sc, joint, curl):
    wrist, tip, forward, radial, palm = axes(joint,'R')
    center = wrist.lerp(tip,.46-.11*curl) + radial*(.009-.003*curl) + palm*(.015*curl)
    z = (palm + radial*(.32-1.94*curl) + forward*(.13+.09*curl)).normalized()
    right = (-forward).cross(z).normalized()
    up = z.cross(right)
    camera = bpy.data.cameras.new('Right hand study')
    camera.type = 'ORTHO'
    camera.ortho_scale = .237-.028*curl
    camera.clip_start, camera.clip_end = .01, .43
    sc.camera = scene_item(sc,camera,center+z*.35,center)
    sc.camera.rotation_euler = Matrix((right,up,z)).transposed().to_euler()
    for name, pos, power, size, rgb in [
        ('Key', z*.32 + up*.26 - right*.23, 6,.24,(1.,.90,.77)),
        ('Fill', z*.26 + right*.32, 2.6,.31,(.62,.77,1.)),
        ('Rim', -z*.17+up*.11+right*.21, 4,.19,(.84,.89,1.))]:
        light = bpy.data.lights.new(name,'AREA')
        light.energy, light.shape, light.size, light.color = power,'DISK',size,rgb
        scene_item(sc, light, center+pos, center)
    sc.render.engine='CYCLES'
    sc.cycles.samples=12
    sc.cycles.use_denoising=True
    sc.render.resolution_x, sc.render.resolution_y = 780, 940
    sc.render.resolution_percentage=100
    sc.world=bpy.data.worlds.new('Slate')
    sc.world.color=(.045,.068,.105)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                v = area.spaces.active
                v.region_3d.view_perspective='CAMERA'
                v.region_3d.view_location=center
                v.region_3d.view_distance=.26
                v.overlay.show_floor=False
                v.overlay.show_axis_x=False
                v.overlay.show_axis_y=False
                v.clip_start=.001


def add_body(sc):
    """Build directly from the CC0 body surface. No scene reset or lighting changes."""
    points,faces,corners = geometry()
    joint,weights = joint_data(points)
    m=bpy.data.meshes.new('HM08 • body only')
    m.from_pydata(points[:13380], [], faces)
    m.update()
    if not same_topology(m):
        raise RuntimeError('Unexpected skin topology')
    uvs=m.uv_layers.new(name='UVMap')
    for loop,uv in zip(uvs.data,corners,strict=True):
        loop.uv = uv
    ob=bpy.data.objects.new('Skin',m)
    sc.collection.objects.link(ob)
    ob.select_set(True)
    bpy.context.view_layer.objects.active=ob
    ob['source']='MPFB HM08 group body | CC0 | 30c159e4632ce72a6c0c6ec9650987cf432608cc'
    ob['inspect']='Use Curl.R / Curl.L shape keys, values 0–1. Select a face in Edit Mode and press L over the palm.'
    for face in m.polygons:
        face.use_smooth=True
    ob.show_wire=True
    ob.show_all_edges=True
    mat=bpy.data.materials.new('Stoneware')
    mat.use_nodes=True
    mat.diffuse_color=(.61,.47,.36,1)
    bs=mat.node_tree.nodes.get('Principled BSDF')
    bs.inputs['Base Color'].default_value=mat.diffuse_color
    bs.inputs['Roughness'].default_value=.68
    m.materials.append(mat)
    ob.shape_key_add(name='Basis')
    for side in ('R','L'):
        curl_key(ob,points,joint,weights,side)
    ob.active_shape_key_index=1
    sub=ob.modifiers.new('Surface preview','SUBSURF')
    sub.levels=sub.render_levels=1
    sub.show_only_control_edges=True
    # Keep the source joint weights available as selection masks, including arms and feet.
    for name,assignments in weights.items():
        if ob.vertex_groups.get(name) is not None:
            continue
        valid=[(i,w) for i,w in assignments if i<len(m.vertices) and w>0]
        if valid:
            group=ob.vertex_groups.new(name=name)
            for i,w in valid:
                group.add([i],float(w),'REPLACE')
    return ob,joint


def create(curl=0.):
    if not bpy.app.background:
        raise RuntimeError('Use the add-on in interactive Blender.')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc=bpy.context.scene
    ob,joint=add_body(sc)
    setup_view(sc,joint,curl)
    return ob


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--preview',type=Path,help='Optional new PNG of right hand')
    ap.add_argument('--wire',action='store_true',help='Show quad edges on PNG only')
    ap.add_argument('--curl',type=float,default=0,help='Set right hand test shape from 0 to 1')
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:])
    if not 0<=args.curl<=1:
        ap.error('curl must be in [0,1]')
    if args.wire and not args.preview:
        ap.error('--wire requires --preview')
    for f,ext in ((args.out,'.blend'),(args.preview,'.png')):
        if f:
            if f.suffix.lower()!=ext or f.exists():
                ap.error('Select a fresh '+ext+' path')
            f.parent.mkdir(parents=True,exist_ok=True)
    ob=create(args.curl)
    ob.data.shape_keys.key_blocks['Curl.R'].value=args.curl
    verdict=check([ob],0)
    if verdict['result']!='PASS':
        raise RuntimeError(str(verdict['failures']))
    bpy.ops.wm.save_as_mainfile(filepath=str(args.out.resolve()),compress=True)
    if args.preview:
        if args.wire:
            topology_material(ob)
        bpy.context.scene.render.filepath=str(args.preview.resolve())
        bpy.ops.render.render(write_still=True)
    print('PASS | 1 skin | 13378 original quads |',args.out,flush=True)


if __name__=='__main__':
    main()
