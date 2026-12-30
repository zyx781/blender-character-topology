"""Create separate body and facial studies using background Blender."""
import argparse,hashlib,json,subprocess,time
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('blender','sheet','marks','out'):p.add_argument('--'+k,type=Path,required=True)
    choice=p.add_mutually_exclusive_group(required=True)
    choice.add_argument('--face',type=Path,help='prepared or corrected facial guides')
    choice.add_argument('--model',type=Path,help='local HRNetV2 checkpoint for automatic guides')
    p.add_argument('--seed',choices=['guard','runner'],required=True)
    p.add_argument('--render',action='store_true')
    p.add_argument('--refine-axis',action='store_true',help='Recenter automatic body marks from facial symmetry')
    p.add_argument('--full-view',action='store_true',help='also save and recheck a full-body viewport')
    p.add_argument('--fast',action='store_true',help='share a Blender session across stages and keep file reopens')
    args=p.parse_args()
    start=time.perf_counter()
    home=Path(__file__).resolve().parent
    root=args.out.resolve()

    sheet=args.sheet.resolve()
    marks=args.marks.resolve()
    data=json.loads(marks.read_text('utf-8-sig'))
    digest=hashlib.sha256(sheet.read_bytes()).hexdigest()
    if data['sha256'].lower()!=digest or (args.face and json.loads(args.face.read_text('utf-8-sig'))['sheet_sha256'].lower()!=digest):
        p.error('Source and annotation hashes differ. Recheck the selected files.')
    if not args.blender.is_file():p.error('Blender executable not found')
    root.mkdir(parents=True,exist_ok=False)
    durations={}
    if args.model:
        from detect_sheet_face import detect
        _,diag=detect(sheet,marks,args.model,root/'guides',refine_axis=args.refine_axis)
        marks=root/'guides/body.json';args.face=root/'guides/face.json'
        durations['detection']=round(time.perf_counter()-start,3)
        print('AUTOMATIC STUDY. Review:',diag['review'],flush=True)
    opts=['--sheet',str(sheet),'--marks',str(marks)]
    def stage(name,script,extra,project=None):
        cmd=[str(args.blender.resolve()),'-b','--factory-startup','--disable-autoexec']
        if project:cmd.append(str(project))
        cmd+=['--python-exit-code','3','-P',str(home/script),'--',*opts,*extra,'--out',str(root/name)]
        t=time.perf_counter()
        log=root/(name+'.log')
        with log.open('xb') as f:rc=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT).returncode
        if rc:raise RuntimeError('Review '+str(log))
        durations[name]=round(time.perf_counter()-t,3)
    portrait=['--face',str(args.face.resolve())]+(['--render'] if args.render else [])
    if args.fast:
        cmd=[str(args.blender.resolve()),'-b','--factory-startup','--disable-autoexec',
             '--python-exit-code','3','-P',str(home/'sheet_fast_blender.py'),'--',*opts,
             '--seed',args.seed,*portrait,'--out',str(root)]
        if args.full_view:cmd.append('--full-view')
        log=root/'session.log'
        with log.open('xb') as f:rc=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT).returncode
        if rc:raise RuntimeError('Review '+str(log))
        durations.update(json.loads((root/'session.json').read_text('utf8')))
    else:
        stage('body','body_from_sheet.py',['--seed',args.seed])
        stage('portrait','face_from_sheet.py',portrait,root/'body/body.blend')
    fit=json.loads((root/'portrait/fit.json').read_text('utf8'))
    if fit['sheet_sha256']!=digest:raise RuntimeError('Sheet changed during run')
    if args.full_view and not args.fast:
        t=time.perf_counter()
        full=root/'full.blend'
        for tag,source,more in [('fit',root/'portrait/face.blend',['--copy',str(full)]),('reopen',full,[])]:
            cmd=[str(args.blender.resolve()),'-b','--factory-startup','--disable-autoexec',str(source),
                 '--python-exit-code','3','-P',str(home/'character_view.py'),'--',*more,'--shade','MATERIAL',
                 '--require','Skin','--require','Eye.L','--require','Eye.R','--strict','--report',str(root/(tag+'.json'))]
            with (root/(tag+'.log')).open('xb') as out:
                subprocess.run(cmd,stdout=out,stderr=subprocess.STDOUT,check=True)
        durations['full_view']=round(time.perf_counter()-t,3)
    durations['total']=round(time.perf_counter()-start,3)
    result=dict(seconds=durations,seed=args.seed,sheet_sha256=digest,excludes='source preparation and artistic review',automatic=bool(args.model),
                control_mean_px=fit['mean_after_px'],profile_mean_px=fit['profile_after'].get('mean_px'))
    if args.fast:result['blender_session']='shared'
    (root/'timings.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result))

if __name__=='__main__':main()
