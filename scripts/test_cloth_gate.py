"""Host Python regression suite. Use a fresh disposable output directory."""
import subprocess, argparse, hashlib, json, sys
from pathlib import Path
ap=argparse.ArgumentParser()
ap.add_argument('blender',type=Path);ap.add_argument('out',type=Path)
p=ap.parse_args();out=p.out.resolve();out.mkdir(parents=True,exist_ok=False)
src=Path(__file__).resolve().parent
def check(x,msg):
    if not x:raise RuntimeError(msg)
def call(program,*args):
    cmd=[str(p.blender),'-b','--factory-startup','--disable-autoexec','-t','3','--python-exit-code','1','-P',str(src/(program+'.py')),'--',*map(str,args)]
    r=subprocess.run(cmd,capture_output=True,encoding='utf8',errors='replace',timeout=120)
    return r.returncode,r.stdout[-1100:]+r.stderr[-1100:]
def read(k):return json.loads((out/(k+'.json')).read_text(encoding='utf8'))
def put(k,cfg):(out/(k+'.json')).write_text(json.dumps(cfg,ensure_ascii=False),encoding='utf8')
def digest(name):return hashlib.sha256((out/(name+'.blend')).read_bytes()).hexdigest()
def run(source,profile,label,status,repair=False):
    before=digest(source)
    dest=out/(label+'.blend')
    rc,log=call('fit_clearance' if repair else 'cloth_gate',out/(source+'.blend'),'--profile',out/(profile+'.json'),'--out',out/(label+'.json'),*(['--save',dest]if repair else ['--strict']))
    check(before==digest(source),'Source modified '+source)
    check((out/(label+'.json')).exists(),log)
    r=read(label)
    check(r['status']==status and (rc==0)==(status in ['CLEAN','CANDIDATE','PASS']),[label,rc,r.get('reason'),r.get('error'),log])
    check(dest.exists()==(status=='CANDIDATE'),label+' unexpected output')
    if not repair:check((out/(label+'.html')).is_file(),'HTML report absent')
    results[label]=r['status']
    return r
results={}
rc,log=call('cloth_fixtures',out)
check(rc==0,log)
for k in ('Long','Short'):
    group=run(k,k+'_set',k+'_batch','REVIEW')
    check([j['status'] for j in group['jobs']]==['REVIEW','REVIEW','PASS','REVIEW'],group)
    check(group['jobs'][0]['events'][0]['intervals']==[[2.5,2.5]],'Missed half frame')
    for kind in ('squeeze','between'):
        profile=k+'_'+kind
        r=run(k,profile,profile+'_fix','CANDIDATE',True)
        check(r['verified_max_mm']<=18.0001 and r['after']['samples']==17,r)
        run(profile+'_fix',profile,profile+'_verified','PASS')
    run(k,k+'_ordinary',k+'_clean','CLEAN',True)
    check('cap' in run(k,k+'_deep',k+'_refused','REVIEW',True)['reason'],'Expected limit')
    c=read(k+'_ordinary');c['clips']=[{'glob':'Not_present_*'}];put(k+'_empty',c)
    run(k,k+'_empty',k+'_missing_clip','ERROR')
r=run('Static','Static','Static_before','REVIEW')
peak=r['jobs'][0]['events'][0]['peak']
check('face_pairs'not in peak and peak['min_sample_mm']<0,'Expected full containment')
run('Static','Static','Static_fix','CANDIDATE',True)
run('Static_fix','Static','Static_verified','PASS')
run('Static','Static_open','bad_collider','ERROR')
run('Static','Static_missing','unknown_mesh','ERROR')
run('Fold','Fold','self_crossing','REVIEW')
run('Multi','Multi','multiple_shells','ERROR')
r=read('Long_ordinary')
r['require_inventory']=True;put('Long_strict',r)
run('Long','Long_strict','unlisted','ERROR')
r['exclude']={o:'Unrelated decorative fixture' for o in read('Long_batch')['jobs'][0]['unlisted_visible']}
put('Long_excluded',r)
run('Long','Long_excluded','declared','PASS')
r=read('Static');r['repair']['pin_group']='fixed';put('Pinned',r)
run('Static','Pinned','pins_honored','REVIEW',True)
r=read('Static');r['repair']['edge_limit']=1.00001;put('Stretch',r)
check('stretch' in run('Static','Stretch','stretch_guard','REVIEW',True)['reason'],'Stretch guard failed')
rc,log=call('cloth_views',out/'Short.blend','--report',out/'Short_batch.json','--clip','Short_between','--out',out/'problem.png')
check(rc==0 and (out/'problem.png').stat().st_size>1000,log)
results['views']='PASS'
put('checks',results)
print('PASS',len(results),'regressions',out)

