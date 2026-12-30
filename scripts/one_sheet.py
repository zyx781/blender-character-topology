"""One original PNG -> proposed guides, editable Blender studies and review files."""
import argparse,json,sys,subprocess,time
from pathlib import Path
from detect_sheet_body import detect,save

def main():
    t=time.monotonic()
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('image',type=Path)
    ap.add_argument('--out',type=Path)
    ap.add_argument('--height-cm',type=float,default=175)
    ap.add_argument('--seed',choices=['guard','runner'],default='guard')
    ap.add_argument('--models',type=Path,default=Path(sys.prefix).parent)
    ap.add_argument('--blender',type=Path)
    ap.add_argument('--fast',action='store_true',help='use a shared Blender session and index verified guide files')
    ap.add_argument('--reuse-guides',type=Path,metavar='PRIOR_FAST_ROOT',
                    help='rebuild from an identical completed fast run, skipping only recognition')
    a=ap.parse_args()
    image=a.image.resolve(strict=True)
    blender=a.blender or next(iter(sorted(Path.cwd().glob('.tools/Blender/*/blender.exe'),reverse=True)),None)
    if not blender or not blender.is_file():ap.error('Specify --blender path/to/blender')
    root=(a.out or image.with_name(image.stem+'-study')).resolve()
    pose=a.models/'rtmpose.onnx'; face=a.models/'hrnetv2.safetensors'
    if not pose.is_file() or not face.is_file():ap.error('Specify --models directory')
    if a.reuse_guides:a.fast=True
    if a.fast:
        import sheet_guide_cache as cache
        key=cache.identity(image,pose,face,a.height_cm)
    root.mkdir(parents=True,exist_ok=False)
    folder=root/'measurement'
    if a.reuse_guides:
        m,review=cache.reuse(a.reuse_guides,root,key)
    try:
        try:
            if not a.reuse_guides:m,review=detect(image,pose,folder,a.height_cm)
        except ValueError as initial:
            if not (folder/'pose.json').exists():raise
            from occlusion_sheet import recover
            try:
                m,review=recover(image,folder,a.height_cm)
            except ValueError as secondary:
                raise ValueError(str(initial)+' / '+str(secondary)) from initial
    except ValueError as exc:
        if not (folder/'pose.json').exists():raise
        from sheet_partial import partial
        info=partial(image,face,folder,str(exc))
        cmd=[str(blender),'-b','--factory-startup','--disable-autoexec','--python-exit-code','3',
             '-P',str(Path(__file__).with_name('sheet_review_blender.py')),'--',str(image),str(folder)]
        with (root/'review.log').open('xb') as log:
            subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
        save(root/'summary.json',dict(status='review_only',reason=str(exc),omitted=info['omitted'],
            sheet_sha256=info['sha256'],total_s=round(time.monotonic()-t,2)))
        print('REVIEW ONLY. No model.',exc,folder/'review.blend')
        return 2
    elapsed=round(time.monotonic()-t,2)
    sub=root/'study'
    stages=Path(__file__).with_name('build_sheet_study.py')
    cmd=[sys.executable,'-B',str(stages),'--sheet',str(image),'--blender',str(blender),
         '--seed',a.seed,'--out',str(sub),'--full-view','--render']
    if a.fast:cmd.append('--fast')
    if a.reuse_guides:
        cmd.extend(['--marks',str(root/'pending-guides/body.json'),'--face',str(root/'pending-guides/face.json')])
    else:
        cmd.extend(['--marks',str(folder/'marks.json'),'--model',str(face),'--refine-axis'])
    with (root/'study.log').open('xb') as log:
        rc=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT).returncode
    if rc:raise RuntimeError('See '+str(root/'study.log'))
    if a.reuse_guides:cache.finish(root,image)
    def read(name):return json.loads((sub/name).read_text('utf8'))
    info=read('timings.json')
    info.update(method=m.get('occlusion_mode','pose'),shape=m.get('body_shape',a.seed),
                footwear_px=m.get('footwear_px',0))
    diag=read('guides/diagnostics.json')
    if info['method']=='paired_alpha' and read('guides/face.json').get('amber_star'):
        checker=Path(__file__).with_name('check_visible_iris.py')
        subprocess.run([sys.executable,'-B',str(checker),str(image),str(root)],check=True)
        info['compare_available']=(root/'compare.html').exists()
    info.update(total_s=round(time.monotonic()-t,2),body_s=elapsed,nominal_cm=a.height_cm,
                review_joints=review,review_face=diag['review'],status='study_pending_review')
    if a.fast:
        info.update(guides_reused=bool(a.reuse_guides))
        if a.reuse_guides:info['guides_from']=str(a.reuse_guides.resolve())
    save(root/'summary.json',info)
    if a.fast:cache.store(root,key)
    print(root,info,flush=True)
if __name__=='__main__':sys.exit(main())
