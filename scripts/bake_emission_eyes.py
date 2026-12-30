"""Bake one or more static Emission eye meshes and optionally verify the round trip.

blender -b character.blend --python-exit-code 1 -P bake_emission_eyes.py -- \
    --out eye-export --eye Eye.L left.png --eye Eye.R right.png --size 2048
Run in a dedicated background process. Never saves the scene.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import zlib

import bpy
import numpy as np


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha256(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True, help='Output directory')
    p.add_argument('--eye', action='append', nargs=2, metavar=('OBJECT', 'IMAGE.png'),
                   required=True, help='Repeat for each separate eye mesh')
    p.add_argument('--size', type=int, default=2048, help='Square UV image width in pixels')
    p.add_argument('--margin', type=int, help='Edge extension in pixels, default 3/128 of width')
    p.add_argument('--camera', help='Optional scene camera for original / reloaded / V-flipped verification')
    p.add_argument('--border', nargs=4, type=float, metavar=('LEFT','BOTTOM','RIGHT','TOP'),
                   help='Optional normalized render border using the bottom left origin')
    p.add_argument('--overwrite', action='store_true', help='Replace only named outputs')
    a = p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if a.size < 1:
        p.error('--size must be positive')
    if a.margin is None:
        a.margin = a.size * 3 // 128
    if not 0 <= a.margin < a.size:
        p.error('Require 0 <= margin < size')
    if a.border:
        x0,y0,x1,y1 = a.border
        if not a.camera or not (0<=x0<x1<=1 and 0<=y0<y1<=1):
            p.error('--border requires --camera and an increasing unit rectangle')
    if len({name for name, _ in a.eye}) != len(a.eye):
        p.error('Each eye object may only appear once')
    for _, image in a.eye:
        if any(c in image for c in '/\\:*?"<>|') or Path(image).suffix.lower() != '.png':
            p.error(f'Expected a PNG filename without directories: {image}')
    a.out = a.out.expanduser().resolve()
    a.files = [image for _, image in a.eye] + ['emission_eyes.json']
    if a.camera:
        a.files.extend(['original.png', 'reloaded.png', 'flipped_v_control.png'])
        a.files.extend(f'visible_{i:02d}.png' for i in range(1,len(a.eye)+1))
    if len(set(x.casefold() for x in a.files)) != len(a.files):
        p.error('Duplicate or reserved output filename')
    for name in a.files:
        dest = a.out/name
        if dest.is_symlink() or dest.is_dir():
            p.error(f'Unsafe output target: {dest}')
        if dest.exists() and not a.overwrite:
            p.error(f'Output exists: {dest} (use another folder or --overwrite)')
    return a


def uv_signature(obj):
    mesh = obj.data
    uv = mesh.uv_layers.active
    require(uv is not None, f'{obj.name}: missing active UV')
    require(uv.active_render, f'{obj.name}: active UV and render UV differ')
    require(len(mesh.polygons) and len(uv.data)==len(mesh.loops),
            f'{obj.name}: empty mesh or missing UV loops')
    points = np.array([p.uv[:] for p in uv.data], dtype='<f4')
    require(np.isfinite(points).all() and points.min()>=0 and points.max()<=1,
            f'{obj.name}: require finite UVs within one 0..1 tile')
    mesh.calc_loop_triangles()
    tris = mesh.loop_triangles
    require(len(tris)>0 and all(math.isfinite(t.area) and t.area>0 for t in tris),
            f'{obj.name}: empty or zero-area geometry')
    xy = points[np.array([t.loops[:] for t in tris])].astype(np.float64)
    area = np.linalg.det(xy[:,1:] - xy[:,:1]) / 2
    require(np.all(np.abs(area)>1e-14), f'{obj.name}: zero-area UV triangle')
    total = float(np.abs(area).sum())
    require(total<=1.000001, f'{obj.name}: summed UV area exceeds single tile')
    return dict(name=uv.name, loop_count=len(points), triangles=len(tris),
                mirrored_triangles=int((area<0).sum()), summed_area=total,
                min_uv=points.min(axis=0).tolist(), max_uv=points.max(axis=0).tolist(),
                sha256=hashlib.sha256(points.tobytes()).hexdigest())


def preflight(scene, name, image):
    o = scene.objects.get(name)
    require(o and o.type=='MESH', f'{name}: expected mesh in current scene')
    require(o in bpy.context.view_layer.objects.values() and not o.hide_render and not o.hide_get(),
            f'{name}: object must be visible in the active view layer')
    uv = uv_signature(o)
    require(len(o.data.materials)==1 and o.material_slots[0].link=='DATA',
            f'{name}: expected one mesh-linked material slot')
    material = o.data.materials[0]
    require(material and material.use_nodes, f'{name}: expected node material')
    output = material.node_tree.get_output_node('CYCLES')
    links = output.inputs['Surface'].links if output else []
    require(links and links[0].from_node.type=='EMISSION',
            f'{name}: expected direct Emission to active Cycles Material Output')
    require(not output.inputs['Volume'].is_linked and not output.inputs['Displacement'].is_linked,
            f'{name}: unsupported volume or displacement')
    return dict(object=name, image=image, uv=uv, source_material=material.name)


def standard(scene):
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.use_denoising = False
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_animated_seed = False
    scene.cycles.seed = 11
    scene.render.use_sequencer = False
    scene.render.use_compositing = False
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.image_settings.color_depth = '8'
    scene.render.image_settings.color_management = 'FOLLOW_SCENE'
    scene.render.dither_intensity = 0
    scene.render.use_file_extension = True
    scene.display_settings.display_device = 'sRGB'
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.view_settings.gamma = 1
    scene.view_settings.exposure = 0
    scene.view_settings.use_curve_mapping = False


def declare_srgb(path):
    # Standard + sRGB above already encoded the samples. Record the intent
    # in a PNG chunk if Blender omitted it. IDAT pixel data remains unchanged.
    raw = path.read_bytes()
    require(raw.startswith(b'\x89PNG\r\n\x1a\n') and raw[12:16]==b'IHDR', 'Invalid PNG')
    pos = 8
    while pos+12<=len(raw):
        length = struct.unpack_from('>I',raw,pos)[0]
        tag = raw[pos+4:pos+8]
        if tag in (b'sRGB', b'iCCP'):
            return
        if tag == b'IDAT':
            break
        pos += length+12
    record = b'sRGB\x00'
    chunk = struct.pack('>I',1)+record+struct.pack('>I',zlib.crc32(record))
    path.write_bytes(raw[:33]+chunk+raw[33:])


def read_png_codes(path):
    image = bpy.data.images.load(str(path),check_existing=False)
    require(image.colorspace_settings.name=='sRGB', f'PNG not decoded as sRGB: {path.name}')
    image.colorspace_settings.name = 'Non-Color'
    w,h = image.size
    buf = np.empty(w*h*4,dtype=np.float32)
    image.pixels.foreach_get(buf)
    bpy.data.images.remove(image)
    return np.rint(buf.reshape(h,w,4)[::-1,:,:3]*255).astype(np.int16)


def bake_one(scene, item, folder, args):
    obj = scene.objects[item['object']]
    original = obj.data.materials[0]
    material = original.copy()
    obj.data.materials[0] = material
    tree = material.node_tree
    for n in tree.nodes:
        n.select = False
    target = bpy.data.images.new('Emission target',width=args.size,height=args.size,
                                 alpha=False,float_buffer=True)
    require(target.colorspace_settings.name.startswith('Linear'), 'Expected a linear bake buffer')
    node = tree.nodes.new('ShaderNodeTexImage')
    node.image = target
    node.select = True
    tree.nodes.active = node
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.context.view_layer.update()
    status = bpy.ops.object.bake(type='EMIT',target='IMAGE_TEXTURES',save_mode='INTERNAL',
        use_selected_to_active=False,use_clear=True,margin_type='EXTEND',margin=args.margin,
        uv_layer=item['uv']['name'])
    require(status=={'FINISHED'}, f'{obj.name}: Cycles bake failed')
    buf = np.empty(args.size*args.size*4,dtype=np.float32)
    target.pixels.foreach_get(buf)
    rgb = buf.reshape(-1,4)[:,:3]
    require(np.isfinite(rgb).all(), f'{obj.name}: non-finite color')
    low,high = float(rgb.min()),float(rgb.max())
    require(high>0, f'{obj.name}: empty or all-black bake')
    require(low>=-1e-5 and high<=1.00001, f'{obj.name}: HDR or negative values need a float workflow')
    del buf, rgb
    path = folder/item['image']
    target.save_render(filepath=str(path),scene=scene)
    declare_srgb(path)
    obj.data.materials[0] = original
    bpy.data.materials.remove(material)
    bpy.data.images.remove(target)
    saved = read_png_codes(path)
    require(saved.shape==(args.size,args.size,3), 'PNG dimensions differ from requested size')
    require(saved.any(), f'{obj.name}: empty or all-black PNG after quantization')
    require(uv_signature(obj)==item['uv'], f'{obj.name}: UV changed')
    item.update(sha256=sha256(path),linear_min=low,linear_max=high,uv_unchanged=True)


def apply_texture(obj, path, flip_v=False):
    """Assign the reloaded sRGB texture to an independent eye mesh in memory."""
    require(obj.data.users==1, 'Mesh data must be single-user before replacing a material')
    uv = obj.data.uv_layers.active
    require(uv and uv.active_render, 'Missing active render UV')
    image = bpy.data.images.load(str(path),check_existing=True)
    require(image.colorspace_settings.name=='sRGB', 'Expected sRGB texture')
    material = bpy.data.materials.new('Emission / '+obj.name)
    material.use_nodes = True
    t = material.node_tree
    t.nodes.clear()
    u = t.nodes.new('ShaderNodeUVMap')
    u.uv_map = uv.name
    u.location = (-700,0)
    socket = u.outputs['UV']
    if flip_v:
        inv = t.nodes.new('ShaderNodeVectorMath')
        inv.location = (-500,0)
        inv.operation = 'MULTIPLY_ADD'
        inv.inputs[1].default_value = (1,-1,1)
        inv.inputs[2].default_value = (0,1,0)
        t.links.new(socket,inv.inputs[0])
        socket = inv.outputs['Vector']
    tex = t.nodes.new('ShaderNodeTexImage')
    tex.location = (-290,0)
    tex.image = image
    tex.extension = 'EXTEND'
    tex.interpolation = 'Linear'
    emit = t.nodes.new('ShaderNodeEmission')
    emit.location = (30,0)
    emit.inputs['Strength'].default_value = 1
    out = t.nodes.new('ShaderNodeOutputMaterial')
    out.location = (260,0)
    t.links.new(socket,tex.inputs['Vector'])
    t.links.new(tex.outputs['Color'],emit.inputs['Color'])
    t.links.new(emit.outputs['Emission'],out.inputs['Surface'])
    obj.data.materials[0] = material
    return material


def statistics(ref, comparison, mask):
    d = (comparison[mask]-ref[mask]).astype(np.float64)
    e = np.abs(d)
    return dict(mae=float(e.mean()),bias_rgb=d.mean(axis=0).tolist(),
                p99=float(np.percentile(e,99)),maximum=int(e.max()),
                pixels_any_channel_over_two=int(np.count_nonzero(e.max(axis=1)>2)))


def verify(scene, items, folder, args):
    scene.camera = scene.objects[args.camera]
    scene.render.use_border = bool(args.border)
    scene.render.use_crop_to_border = bool(args.border)
    if args.border:
        r = scene.render
        r.border_min_x,r.border_min_y,r.border_max_x,r.border_max_y = args.border
    scene.render.use_compositing = True
    scene.render.use_persistent_data = True
    scene.use_nodes = True
    t = scene.node_tree
    t.nodes.clear()
    bpy.context.view_layer.use_pass_object_index = True
    for o in scene.objects:
        if 1<=o.pass_index<=len(items):
            o.pass_index = 0
    layer = t.nodes.new('CompositorNodeRLayers')
    layer.layer = bpy.context.view_layer.name
    comp = t.nodes.new('CompositorNodeComposite')
    t.links.new(layer.outputs['Image'],comp.inputs['Image'])
    outputs = []
    for index,item in enumerate(items,1):
        scene.objects[item['object']].pass_index = index
        mask = t.nodes.new('CompositorNodeIDMask')
        mask.index = index
        mask.use_antialiasing = False
        t.links.new(layer.outputs['IndexOB'],mask.inputs[0])
        file = t.nodes.new('CompositorNodeOutputFile')
        file.base_path = str(folder)+os.sep
        file.file_slots[0].path = f'visible_{index:02d}_frame_'
        file.format.file_format = 'PNG'
        file.format.color_mode = 'BW'
        file.format.color_depth = '8'
        t.links.new(mask.outputs[0],file.inputs[0])
        outputs.append(file)

    def render(name):
        path = folder/name
        scene.render.filepath = str(path)
        bpy.context.view_layer.update()
        require(bpy.ops.render.render(write_still=True)=={'FINISHED'}, f'Render failed: {name}')
        return read_png_codes(path)

    ref = render('original.png')
    for node in outputs:
        t.nodes.remove(node)
    masks = []
    for i,item in enumerate(items,1):
        name = f'visible_{i:02d}.png'
        saved = list(folder.glob(f'visible_{i:02d}_frame_*.png'))
        require(len(saved)==1, 'Missing or multiple mask files')
        saved[0].rename(folder/name)
        mask = read_png_codes(folder/name)[:,:,0]>127
        require(mask.shape==ref.shape[:2] and mask.any(), f'{name}: no visible pixels for eye')
        masks.append(mask)
        item['test'] = dict(mask=name,visible_pixels=int(mask.sum()))
    for flip, label in ((False,'reloaded'),(True,'flipped_v_control')):
        for item in items:
            apply_texture(scene.objects[item['object']],folder/item['image'],flip)
        frame = render(label+'.png')
        for item,mask in zip(items,masks):
            item['test'][label] = statistics(ref,frame,mask)
    return dict(camera=args.camera, border=args.border, samples=scene.cycles.samples,
                seed=scene.cycles.seed, frame=scene.frame_current, size=list(ref.shape[1::-1]),
                units='8-bit sRGB channel codes, signed bias = test - original',
                note='V flip is a negative control. Visually inspect results, especially for symmetric textures.')


def main():
    require(bpy.app.background, 'Run only as a background Blender process')
    args = parse_args()
    scene = bpy.context.scene
    require(bpy.data.filepath and bpy.context.mode=='OBJECT','Open the source .blend in Object mode')
    source = Path(bpy.data.filepath)
    source_hash = sha256(source)
    items = [preflight(scene,*pair) for pair in args.eye]
    if args.camera:
        cam = scene.objects.get(args.camera)
        require(cam and cam.type=='CAMERA','Camera not found')
    standard(scene)
    for item in items:
        obj = scene.objects[item['object']]
        if obj.data.users>1:
            obj.data = obj.data.copy()
    report = dict(source=str(source),source_sha256=source_hash,blender=bpy.app.version_string,
                  bake='Cycles CPU EMIT',size=args.size,margin_px=args.margin,
                  color='PNG RGB8 sRGB, Standard, exposure 0, gamma 1',
                  eyes=items,verification=None)
    args.out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.eye_stage_',dir=args.out) as tmp:
        stage = Path(tmp)
        samples = scene.cycles.samples
        scene.cycles.samples = 1
        for item in items:
            bake_one(scene,item,stage,args)
        scene.cycles.samples = samples
        if args.camera:
            report['verification'] = verify(scene,items,stage,args)
        require(sha256(source)==source_hash, 'Source changed on disk during execution')
        report['source_unchanged'] = True
        (stage/'emission_eyes.json').write_text(json.dumps(report,indent=2,ensure_ascii=False,
                                                      allow_nan=False)+'\n',encoding='utf-8')
        for name in args.files:
            require((stage/name).is_file(),f'Missing staged output {name}')
        for name in args.files:
            dest = args.out/name
            if args.overwrite:
                os.replace(stage/name,dest)
            else:
                with (stage/name).open('rb') as inp, dest.open('xb') as out:
                    shutil.copyfileobj(inp,out)
    print('Emission eye handoff:',args.out/'emission_eyes.json',flush=True)


if __name__=='__main__':
    main()
