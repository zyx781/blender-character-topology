"""Run standalone with Blender background factory startup. All meshes are synthetic.
No scene or user data is saved. Optional -- --out summary.json emits a compact test log.
"""
import sys
sys.dont_write_bytecode=True
import bpy, argparse, tempfile, json, contextlib, io
from pathlib import Path
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base))
import audit_garments as A

def collection(name,parent):
    c=bpy.data.collections.new(name)
    parent.children.link(c)
    return c

def mesh(name,coll,p,f):
    m=bpy.data.meshes.new(name)
    m.from_pydata(p,[],f)
    m.update()
    obj=bpy.data.objects.new(name,m)
    coll.objects.link(obj)
    return obj

def sheet(name,coll,x0,x1,y0,y1,z):
    return mesh(name,coll,[(x0,y0,z),(x1,y0,z),(x1,y1,z),(x0,y1,z)],[(0,1,2,3)])

def check(value,why):
    if not value:raise AssertionError(why)

def synthetic(directory):
    sc=bpy.context.scene
    if bpy.data.filepath or not bpy.app.background:raise RuntimeError('Use background factory startup and no .blend file.')
    if any(c.name.startswith('QA.') for c in bpy.data.collections):raise ValueError('Use a fresh process.')
    sc.unit_settings.scale_length=.001
    sc.frame_set(7,subframe=.25)
    body=collection('QA.Body',sc.collection)
    depth=collection('QA.Skin.Nested',body)
    wardrobe=collection('QA.Wardrobe',sc.collection)
    panels=collection('QA.Tight',wardrobe)
    panels2=collection('QA.Inner',panels)
    other=collection('QA.Outer',wardrobe)
    hidden=collection('QA.Hidden',wardrobe)
    hidden.hide_render=True
    excluded=collection('QA.Excluded',wardrobe)
    controls=collection('QA.Controls',sc.collection)
    sc.view_layers[0].layer_collection.children[wardrobe.name].children[excluded.name].exclude=True
    vertices=[(i*.5-4,j*.5-4,0) for j in range(17) for i in range(17)]
    faces=[(j*17+i,j*17+i+1,(j+1)*17+i+1,(j+1)*17+i)for j in range(16)for i in range(16)]
    skin=mesh('QA.Skin',depth,vertices,faces)
    skin.scale=(-1.,1.,1.)
    left=sheet('QA.Panel.L',panels2,-6.,-.375,-6,6,1.2)
    right=sheet('QA.Panel.R',panels2,.375,6.,-6,6,1.2)
    # Double link must not duplicate contact or selection counts.
    panels.objects.link(left)
    cover=sheet('QA.OuterCoat',other,-7,7,-7,7,4)
    sheet('QA.HiddenCover',hidden,-7,7,-7,7,.6)
    sheet('QA.ExcludedCover',excluded,-7,7,-7,7,.5)
    sheet('QA.Invisible',panels,-7,7,-7,7,.4).hide_render=True
    sheet('QA.Occluder',controls,-.45,.45,-5.,5.,.6)
    sheet('QA.FarPatch',controls,8.,12.,-4.,4.,0.)
    sheet('QA.Another',controls,-4,4,-4,4,1.)
    mesh('QA.Crossing',controls,[(2.71,-2.2,-1.),(2.71,2.2,-1.),(2.71,2.2,1.),(2.71,-2.2,1.)],[(0,1,2,3)])
    mesh('QA.CrossingFar',controls,[(9.55,-2.,-1.),(9.55,2.,-1.),(9.55,2.,1.),(9.55,-2.,1.)],[(0,1,2,3)])
    loose=mesh('QA.Loose',controls,[(-1.,-1.,2.),(1.,-1.,2.),(1.,1.,2.),(-1.,1.,2.),(0.,0.,0.)],[(0,1,2,3)])
    flat=sheet('QA.Flat',controls,-4.,4.,-4.,4.,1.)
    flat.scale.z=0.
    moving=sheet('QA.Moving',controls,-5,5,-5,5,2.)
    moving.location.x=0.;moving.keyframe_insert(data_path='location',frame=1)
    moving.location.x=20.;moving.keyframe_insert(data_path='location',frame=12)
    bpy.context.view_layer.update()
    root=['--skin-collection','QA.Bod?','--cloth-collection','QA.Ward*']
    core=['--core-object','QA.Panel.*']
    whole=['--whole-skin','--azimuths','0']
    gap=['--region','缝:-.31,.31,-3,3,-.1,.1','--azimuths','0']
    side=['--region','侧:-3.8,-1,-3,3,-.1,.1']
    bare=['--skin-object','QA.Skin','--cloth-collection','QA.Tight']
    journal=[]
    def run(test,args,expect=None,text=None):
        out=directory/(test+'.json')
        cmd=args+['--out',str(out)]
        r=None
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                r=A.run(A.parse(cmd))
            except (ValueError,RuntimeError,SystemExit)as e:
                if expect is None or not isinstance(e,expect) or (text and text not in str(e)):raise
                journal.append(dict(test=test,rejected=type(e).__name__))
            else:
                if expect is not None:raise AssertionError('Did not reject '+test)
                journal.append(dict(test=test,accepted=True,passed=r['passed'],pairs=r['triangle_pairs']))
        check(sc.frame_current==7 and abs(sc.frame_subframe-.25)<1e-6,'Time not restored at '+test)
        if r is not None:
            json.dumps(r,ensure_ascii=False,allow_nan=False)
        return r
    r=run('nest-and-deduplicate',root+['--cloth-object','QA.Panel.L'])
    check(r['scope']=='contacts_only' and not r['coverage'] and r['passed'],'Geometry-only scope')
    check(set(r['selected']['cloth'])=={'QA.Panel.L','QA.Panel.R','QA.OuterCoat'},'Recursive selection or duplicates')
    check(set(r['skipped']['cloth'])=={'QA.HiddenCover','QA.ExcludedCover','QA.Invisible'},'Skipped paths')
    check(abs(r['world_mm_per_unit']-1.)<1e-5,'Scene units')
    r=run('coat-masks-gap',root+whole)
    check(r['passed'] and r['coverage']['whole']['sampled']==512*4,'Mirrored skin or full coat')
    r=run('isolated-gap',root+core+gap)
    row=r['coverage']['缝']
    check(not r['passed'] and row['isolated']['points']==row['sampled'] and row['assembled']['points']==0,'Outer layer hid the inner gap')
    check(row['isolated']['examples'][0]['toward_observer']==[0.,0.,1.],'Negative determinant normals')
    r=run('assembled-gap',bare+gap)
    check(not r['passed'] and r['coverage']['缝']['assembled']['points']>0,'Opening missed with no overcoat')
    r=run('core-override',root+core+gap+side+['--region-core-object','缝=QA.Outer*','--region-core-collection','侧=QA.Tig*'])
    check(r['passed'] and r['coverage']['缝']['core_key']=='core@缝' and r['coverage']['侧']['core_key']=='core@侧','Per-window core')
    r=run('distance-censor',root+gap+['--max-distance-mm','1.9'])
    check(not r['passed'] and r['coverage']['缝']['assembled']['points']==0,'Local distance incorrectly clipped whole outfit')
    r=run('body-self-occlusion',bare+gap+['--skin-object','QA.Occluder'])
    check(r['passed'] and r['coverage']['缝']['self_occluded_after_core_miss']==row['sampled'],'Body occlusion lost')
    r=run('pole-and-limit',root+['--whole-skin','--samples','7','--sample-limit','37','--no-normal','--poles','--azimuths','0'])
    check(r['passed'] and r['coverage']['whole']['available']==512*7 and r['coverage']['whole']['rays']==37,'Sample budget or pole')
    r=run('cross-layer-ownership',root+['--skin-object','QA.FarPatch','--cloth-object','QA.Crossing*'])
    check(not r['passed'] and r['triangle_pairs']>0 and {(v['skin'],v['cloth'])for v in r['contacts']}=={('QA.Skin','QA.Crossing'),('QA.FarPatch','QA.CrossingFar')},'Triangle ownership')
    r=run('loose-point', ['--skin-object','QA.Skin','--cloth-object','QA.Loose','--clearance-stride','1','--mm-per-unit','1'])
    check(r['clearance']['QA.Loose']['samples']==4 and r['clearance']['QA.Loose']['unsigned_min_mm']==2.,'Loose vertex polluted gap')
    motion=['--skin-object','QA.Skin','--cloth-object','QA.Moving']+whole
    check(run('frame-one',motion+['--frame','1'])['passed'],'Moving panel at 1')
    check(not run('frame-twelve',motion+['--frame','12'])['passed'],'Moving panel at 12')
    run('unknown-selector',root+['--cloth-object','QA.Missing*'],ValueError,'matched nothing')
    run('empty-zone',root+['--frame','12','--region','empty:88,90,1,2,-1,1'],ValueError,'No evaluated samples')
    run('overlapping-roles',root+['--cloth-object','QA.Skin'],ValueError,'disjoint')
    run('hidden-only',root+whole+['--core-object','QA.HiddenCover'],ValueError,'No active geometry')
    run('foreign-core',root+whole+['--core-object','QA.Another'],ValueError,'subset')
    run('singular',root+['--cloth-object','QA.Flat'],ValueError,'Singular')
    run('no-directions',root+whole+['--no-normal'],SystemExit)
    run('no-facing',root+['--whole-skin','--no-normal','--azimuths','4','--elevations','0'],ValueError,'No outward rays')
    run('invalid-box',root+['--region','bad:3,1,0,1,0,1'],SystemExit)
    run('duplicate-zone',root+side+side,SystemExit)
    run('unknown-window',root+side+['--region-core-object','缝=QA.OuterCoat'],SystemExit)
    run('unscoped-filter',root+core,SystemExit)
    for key,opts in [('strict-contact',root+['--cloth-object','QA.Crossing']),('strict-opening',bare+gap)]:
        out=directory/(key+'.json')
        with contextlib.redirect_stdout(io.StringIO()):
            try:A.main(opts+['--strict','--out',str(out)])
            except RuntimeError as e:
                check('Review garment report' in str(e),'Unexpected failure')
            else:raise AssertionError('Strict mode did not fail')
        check(out.exists() and not json.loads(out.read_text(encoding='utf8'))['passed'],'Strict mode failed before writing')
        journal.append(dict(test=key,report_before_raise=True))
    return journal

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--out',type=Path)
    a=parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if a.out and a.out.suffix.lower()!='.json':raise ValueError('Expected .json')
    with tempfile.TemporaryDirectory(prefix='qa-',dir=base)as tmp:
        journal=synthetic(Path(tmp))
    report=dict(blender=bpy.app.version_string,fixture='Synthetic 8 x 8 mm skin grid, 0.75 mm gap, overcoat, mirrored pose, animated overlay and crossing plates',passed=True,checks=len(journal),results=journal)
    if a.out:
        a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('PASS synthetic garment audit:',len(journal),'checks')

if __name__=='__main__':main()

