"""Build a dressed, editable static figure, reopen it, check it and optionally photograph it."""
from pathlib import Path
import argparse
import json
from dataclasses import asdict
import sys

import bpy

if __package__:
    from . import builder as kit, gallery
else:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import builder as kit
    import gallery

def parse():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out',type=Path,required=True,help='New .blend. A .json report is always written beside it.')
    ap.add_argument('--preset',choices=kit.PRESETS)
    ap.add_argument('--sword',dest='holding',action=argparse.BooleanOptionalAction,default=None,
                    help='Optional derived guard grip. Default poses are measured neutral A poses.')
    ap.add_argument('--sheet',type=Path,help='Annotated PNG model sheet JSON. Fit a preliminary neutral figure using the selected clothing template.')
    ap.add_argument('--sheet-png',type=Path,help='Optional PNG if it does not have the same basename as --sheet')
    ap.add_argument('--settings',type=Path,help='Optional JSON configuration or previous report')
    ap.add_argument('--name',help='Name of the new collection and parent')
    ap.add_argument('--previews',type=Path,help='New or empty directory for PNGs')
    ap.add_argument('--views',help='Comma-separated list or all. Options: '+','.join(gallery.VIEWS))
    ap.add_argument('--proof',type=Path,help='Empty folder for same-scale drawing / orthographic comparisons, original neutral proportions only')
    ap.add_argument('--cel',action='store_true',help='Use cel materials, contact shading and depth contours in a new studio file')
    ap.add_argument('--web',action='store_true',help='Also export a single indexed GLB and a self-contained HTML 3D viewer')
    ap.add_argument('--bake',action='store_true',help='Optional moderngl contact shadows for the web model; falls back to neutral lighting')
    ap.add_argument('--samples',default=16,type=int)
    ap.add_argument('--pixels',default=1200,type=int,help='Height in pixels, 4:5 portrait aspect')
    ap.add_argument('--compute',choices=['auto','cpu'],default='auto')
    ap.add_argument('--deep',action='store_true',help='Also check the unsubdivided cage and render subdivision')
    ap.add_argument('--strict',action='store_true',help='Stop on REVIEW or FAIL after writing the report')
    for n,(lo,hi,label) in kit.RANGES.items():
        ap.add_argument('--'+n.replace('_','-'),type=float,help=f'{label} [{lo}, {hi}]')
    for n,label in kit.COLORS.items():
        ap.add_argument('--'+n+'-color',dest=n,help=label+' RRGGBB')
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:])
    out=args.out.resolve()
    if out.suffix.lower()!='.blend' or out.exists() or out.with_suffix('.json').exists():
        ap.error('Choose a fresh .blend path and a free matching .json path')
    if args.bake and not args.web:
        ap.error('--bake requires --web')
    if args.web and any(out.with_suffix(suffix).exists() for suffix in ('.glb','.html','.export.json')):
        ap.error('Choose fresh .glb and .html paths')
    if args.name is not None and (not args.name.strip() or len(args.name.encode('utf-8'))>44):
        ap.error('Name must contain 1 to 44 UTF-8 bytes')
    if args.views and not args.previews:
        ap.error('--views requires --previews')
    if args.previews:
        dest=args.previews.resolve()
        if (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))) or dest in (out,out.with_suffix('.json')):
            ap.error('Preview folder should be new or empty')
        if out.is_relative_to(dest):
            ap.error('Place the .blend beside the preview folder')
    if not 1<=args.samples<=512 or not 320<=args.pixels<=4096:
        ap.error('Samples 1–512, pixel height 320–4096')
    views=gallery.VIEWS if args.views=='all' else tuple((args.views or 'hero,back,side,portrait,arm,grip,clay,wire').split(','))
    if set(views)-set(gallery.VIEWS) or len(views)!=len(set(views)):
        ap.error('Unknown or duplicate view')
    if args.sheet_png and not args.sheet:
        ap.error('--sheet-png requires --sheet')
    custom=None
    if args.sheet:
        try:
            custom=kit.draft.validate(kit.turnaround.parse(args.sheet,image_file=args.sheet_png))
        except (ValueError,KeyError,OSError,TypeError) as e:
            ap.error('检查新稿标注和原图 '+str(e))
    settings={}
    if args.settings:
        document=json.loads(args.settings.read_text(encoding='utf-8-sig'))
        if not isinstance(document,dict):
            ap.error('Expected JSON object')
        prior=document.get('plate',{})
        if isinstance(prior,dict) and prior.get('custom_draft') and (not custom or prior.get('id')!=custom.data['sha256']):
            ap.error('A custom draft report requires its original --sheet and PNG')
        settings=document.get('settings',document)
        if not isinstance(settings,dict):
            ap.error('Invalid settings')
    try:
        values=asdict(kit.default(args.preset or settings.get('preset','runner')))
        if custom:
            values['height']=custom.data['nominal_cm']
        values.update(settings)
        values.update({n:getattr(args,n) for n in values if hasattr(args,n) and getattr(args,n) is not None})
        cfg=kit.Settings(**values)
    except (TypeError,ValueError) as err:
        ap.error(str(err))
    if custom and cfg.holding:
        ap.error('Use a neutral unarmed template for --sheet')
    if args.proof:
        if custom and custom.data['page'][1]>4096:
            ap.error('For --proof, choose a model sheet up to 4096 pixels high')
        folder=args.proof.resolve()
        if not kit.matches_sheet(cfg):
            ap.error('--proof requires the original neutral proportions and pose')
        if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
            ap.error('Proof folder should be new or empty')
        if out.is_relative_to(folder) or folder in (out,out.with_suffix('.json'),out.with_suffix('.glb'),out.with_suffix('.html')):
            ap.error('Keep proof and model outputs separate')
        if args.previews and (folder.is_relative_to(args.previews.resolve()) or args.previews.resolve().is_relative_to(folder)):
            ap.error('Keep proof and preview folders separate')
    return args,cfg,out,views,custom

def main():
    a,cfg,out,views,custom=parse()
    if not bpy.app.background:
        raise RuntimeError('Use the sidebar add-on in the UI. Run this script in a separate background process.')
    out.parent.mkdir(exist_ok=True,parents=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root=kit.create(cfg,name=a.name,plate=custom)
    gallery.lights(root)
    gallery.cameras(root)
    if a.cel:
        if __package__:
            from . import cel
        else:
            import cel
        cel.photo_scene(root)
    root.select_set(True)
    bpy.context.view_layer.objects.active=root
    if out.exists():
        raise FileExistsError(out)
    bpy.ops.wm.save_as_mainfile(filepath=str(out),compress=True)
    bpy.ops.wm.open_mainfile(filepath=str(out),use_scripts=False,load_ui=False)
    root=next(o for o in bpy.context.scene.objects if o.get('ct_version'))
    report=kit.inspect_character(root,a.deep)
    if a.cel:
        if not root.get('ct_cel') or not bpy.context.scene.get('ct_cel') or not bpy.context.view_layer.aovs.get(cel.INK):
            raise RuntimeError('三渲二材质或轮廓通道缺失。')
        report['shader']='Cycles / CT pigment / CT Ink'
    report.update(file=out.name,reopened=True,packed_images=[i.name for i in bpy.data.images if i.packed_file])
    with out.with_suffix('.json').open('x',encoding='utf-8') as f:
        json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print('Check',report['result'],report['issues'],report['review'],flush=True)
    if a.strict and report['result']!='PASS':
        raise RuntimeError('Inspect '+str(out.with_suffix('.json')))
    if a.web:
        if __package__:
            from . import web_export, check_export
        else:
            import web_export, check_export
        web_export.export(root,out.with_suffix('.glb'),a.bake)
        check_export.write(root,out.with_suffix('.glb'))
    if a.proof:
        if __package__:
            from . import proof
        else:
            import proof
        proof.generate(root,a.proof,report,a.samples,a.compute,custom)
    if a.previews:
        gallery.render(root,a.previews,views,a.samples,a.pixels,a.compute)
    print(report['result'],str(out),flush=True)

if __name__=='__main__':
    main()
