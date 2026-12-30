"""Blender 4.5 LTS: make a reference-only .blend. Run in background with -- sheet.png measurements.json new.blend.
Pixels measured from upper left of a single front, profile, back sheet. No image editing.
"""
import bpy as b,sys,math,json,hashlib
from pathlib import Path
from mathutils import Vector, Matrix
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sheet_space import NAMES, Sheet

def height_in_meters(cfg):
    """Accept the small reference record or an unmodified turnaround annotation."""
    values = []
    for key, divisor in (('height_m', 1), ('nominal_cm', 100)):
        if key not in cfg:
            continue
        value = cfg[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{key} must be a finite positive number')
        values.append(value / divisor)
    if not values:
        raise ValueError('Provide height_m or nominal_cm')
    if len(values) == 2 and not math.isclose(*values, rel_tol=1e-9):
        raise ValueError('height_m conflicts with nominal_cm')
    return values[0]

def build(sheet,record,save=None):
    if not b.app.background: raise RuntimeError('Background process only')
    if save is not None and (save.exists() or save.suffix.lower()!='.blend'):raise FileExistsError('Provide a NEW .blend path')
    cfg=json.loads(record.read_text(encoding='utf-8-sig'))
    W,H=cfg['page'];C=cfg['centers'];B=cfg['baseline'];T=cfg['skull'];h=height_in_meters(cfg)
    basis=Sheet(cfg,sheet)
    digest=basis.digest
    b.ops.wm.read_factory_settings(use_empty=True)
    s=b.context.scene;s.unit_settings.system='METRIC';s.unit_settings.scale_length=1.
    im=b.data.images.load(str(sheet))
    if list(im.size)!=[W,H]: raise ValueError("Sheet page dimensions differ")
    im.pack();px=basis.ppm
    side_key='3' if basis.profile=='left' else 'Ctrl+3'
    c=b.data.collections.new('锁定原画 | 1 正面  '+side_key+' 侧面  Ctrl+1 背面');s.collection.children.link(c);c.hide_select=True
    for view,k,label in zip(NAMES,[0,basis.axes['side'][1]*math.pi/2,math.pi],['正','侧','背']):
        cx,cy=basis.origin[view]
        o=b.data.objects.new(label,None);c.objects.link(o);o.empty_display_type='IMAGE';o.data=im
        o.empty_display_size=max(W,H)/px;o.empty_image_offset=(-cx/W,-(H-cy)/H)
        o.location=(-math.sin(k)*h*.42,math.cos(k)*h*.42,0);o.rotation_euler=(math.pi/2,0,k)
        o.rotation_euler=(o.rotation_euler.to_matrix()@Matrix.Rotation(basis.roll[view],3,'Z')).to_euler('XYZ')
        o['view_key']=view;o['roll_deg']=math.degrees(basis.roll[view])
        o.show_empty_image_only_axis_aligned=True;o.show_empty_image_orthographic=True;o.show_empty_image_perspective=False
        o.empty_image_side='FRONT';o.empty_image_depth='FRONT';o.use_empty_image_alpha=True;o.color[3]=.46
        o.hide_select=True;o.hide_render=True;o['cx']=cx
    s['sheet_sha256']=digest;s['px_per_m']=px
    b.context.view_layer.update()
    for o in c.objects:
        ox,oy=o.empty_image_offset
        view=o['view_key']
        for p in [(0,0,0),(0,0,h),(.15,.1,h/2)]:
            u,v=basis.project(view,[a*1000 for a in p])
            q=o.matrix_world@Vector(((u+ox*W)/px,(H-v+oy*H)/px,0))
            axis,_=basis.axes[view]
            if abs(q.z-p[2])>1e-5 or abs(q[axis]-p[axis])>1e-5:
                raise ValueError('Reference matrix mismatch '+view)
    for a in b.context.screen.areas:
        if a.type=='VIEW_3D':
            sp=a.spaces.active;rv=sp.region_3d;rv.view_location=(0,0,.52*h);rv.view_rotation=(.70710678,.70710678,0,0)
            rv.view_perspective='ORTHO';rv.view_distance=h*1.17*sp.lens/72*max(1,a.width/max(1,a.height))
            sp.overlay.show_overlays=True;sp.overlay.show_ortho_grid=False;sp.overlay.show_cursor=False
    if save is not None:
        b.ops.wm.save_as_mainfile(filepath=str(save),compress=True,relative_remap=False)
    return basis
if __name__=='__main__':
    sheet,record,save=[Path(p).resolve() for p in sys.argv[sys.argv.index('--')+1:]]
    build(sheet,record,save)
