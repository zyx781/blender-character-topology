"""Run the usual body, portrait and viewport checks in one background Blender."""
import argparse
import json
from pathlib import Path
import sys
import time
import bpy

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
import body_from_sheet,face_from_sheet,character_view


def main():
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Start with a fresh background Blender')
    p=argparse.ArgumentParser()
    for key in ('sheet','marks','face','out','seed'):
        p.add_argument('--'+key,required=True)
    p.add_argument('--render',action='store_true')
    p.add_argument('--full-view',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    root=Path(a.out)
    times={}

    def run(name,fn,argv):
        print('STAGE',name,flush=True)
        saved=sys.argv
        try:
            sys.argv=[saved[0],'--',*map(str,argv)]
            fn()
        finally:
            sys.argv=saved

    # Body and portrait already reopen their own saved files, including mesh checks.
    opts=['--sheet',a.sheet,'--marks',a.marks]
    start=time.perf_counter()
    run('body',body_from_sheet.main,[*opts,'--seed',a.seed,'--out',root/'body'])
    if Path(bpy.data.filepath).resolve()!=root/'body/body.blend':
        raise RuntimeError('Body did not reopen the expected file')
    times['body']=round(time.perf_counter()-start,3)
    start=time.perf_counter()
    run('portrait',face_from_sheet.main,[*opts,'--face',a.face,'--out',root/'portrait',
                                        *(['--render'] if a.render else [])])
    times['portrait']=round(time.perf_counter()-start,3)
    if a.full_view:
        start=time.perf_counter()
        full=root/'full.blend'
        # Restore the saved UI, not the render-time camera or the in-memory layout.
        for name,source,extra in [('fit',root/'portrait/face.blend',['--copy',full]),('reopen',full,[])]:
            bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=True,use_scripts=False)
            if Path(bpy.data.filepath).resolve()!=source:
                raise RuntimeError('Reopen mismatch '+name)
            run(name,lambda:character_view.main(character_view.parse()),
                [*extra,'--shade','MATERIAL','--require','Skin','--require','Eye.L','--require','Eye.R',
                 '--strict','--report',root/(name+'.json')])
        times['full_view']=round(time.perf_counter()-start,3)
    with (root/'session.json').open('x',encoding='utf8') as f:
        json.dump(times,f,indent=2)


if __name__=='__main__':
    main()
