"""Build a head-only static study after three-view face registration without inferring limb joints."""
import argparse,sys,json,time,hashlib
from pathlib import Path
import bpy,bmesh,numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
import face_from_sheet as face
from sheet_space import Sheet,require
from fit_landmarks import fingerprint,sha
from body_from_sheet import LAYOUT

def build(root,out,render=True):
    started=time.monotonic()
    require(bpy.app.background and not out.exists(),'Use Blender background and a new output folder')
    meta=face.read(root/'registration.json')
    cfg=face.read(root/'face/face.json')
    frame=face.read(root/'face/body.json')
    require(frame['markers_only'] and meta['sha256']==cfg['sheet_sha256']==frame['sha256'],'Check panel registration')
    # Replace the estimated probe's crop origin with a separate crown proxy; keep metric scale.
    conversion=frame['height_m']/(frame['baseline']-frame['skull'])
    height=frame['lines']['chin']-frame['lines']['eye']
    crown=meta['views']['front']['bbox'][1]+.09*height
    require(2.28<(frame['lines']['chin']-crown)/height<3.68,'Crown or head ornaments need review')
    frame.update(skull=crown,height_m=conversion*(frame['baseline']-crown))
    require(1.39<frame['height_m']<2.12,'Check nominal scale')
    sheet=Sheet(frame,root/'registered.png')
    require(len(cfg.get('profile_check',[]))>=20,'Too few side samples to fit a head')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    seed=Path(__file__).resolve().parents[1]/'assets/characters/guard.blend'
    body=seed.with_name('hm08-adult-f.npz')
    require(sha(body)=='46c017dc54f54723d48948a3dbc32f4754f12c90424a75fedda2597c98d9da59','Unknown study template')
    with bpy.data.libraries.load(str(seed),link=False) as (_,dst):
        dst.meshes=['HM08 • body • 13378 quads']
    me=dst.meshes[0]
    require(me and fingerprint(me)==LAYOUT and not me.shape_keys,'Invalid head source')
    me.materials.clear()
    ob=bpy.data.objects.new('Skin',me)
    sc=bpy.context.scene;sc.collection.objects.link(ob)
    bpy.context.view_layer.objects.active=ob;ob.select_set(True)
    p=np.load(body,allow_pickle=False)['coords'].astype(float)
    p[:,2]-=p[:,2].min()
    p*=sheet.height_m*1000/np.ptp(p[:,2])
    chin=sheet.unproject('front',[frame['centers'][0],frame['lines']['chin']])[2]
    eye=sheet.unproject('front',[frame['centers'][0],frame['lines']['eye']])[2]
    z_eye=np.mean(p[[7769,7754,7748,7761],2])
    H=eye-chin
    require(52<H<113 and .57<H/(z_eye-p[747,2])<1.38,'Head height out of range')
    p[:,2]=np.interp(p[:,2],(0,p[747,2],z_eye,p[:,2].max()),(0,chin,eye,sheet.height_m*1000))
    p[:,1]+=sheet.unproject('side',cfg['nose'])[1]-p[5054,1]
    # Fit a continuous taper to the two visible jaw levels. Never use the wrist/neck as a proxy.
    x,y,z=p.T
    ratios=[sheet.unproject('front',row)[0]/p[k,0] for row,k in zip(cfg['jaw'],(11850,11849))]
    taper=np.clip(1-np.mean(ratios),-.07,.32)
    p[:,0]*=1-taper*face.ease((eye-z)/(.80*H))*face.ease((z-chin+H)/(.65*H))
    # Precondition large apertures by the measured outer-corner span before the residual solve.
    # Compressing all stretch into the lash loop tends to pinch the temple and leave a brow shelf.
    initial=p.copy()
    ds=sheet.unproject('front',cfg['outer'])[0]/p[7754,0]-1
    ww=face.ease((z-chin-.25*H)/(.6*H))*face.ease((eye+H*.95-z)/(.8*H))
    ww*=face.ease((p[7614,1]-y)/(.54*H))*face.ease((1.15*H-abs(x))/(.58*H))
    p[:,0]+=x*ww*np.clip(ds,-.07,.20)
    opening=sheet.unproject('front',cfg['upper'])[2]-sheet.unproject('front',cfg['lower'])[2]
    t=np.clip(opening/(p[7748,2]-p[7761,2])-1,0,.5)
    center=.5*(p[7748,2]+p[7761,2])
    p[:,2]+=(z-center)*t*ww*np.exp(-((z-center)/(.29*H))**2)*face.ease(abs(x)/(.27*H))
    p[:,1]-=.085*H*ww*face.ease((abs(x)-.055*H)/(.20*H))*np.exp(-((z-eye)/(.31*H))**2)
    test=face.triangle_safety(me,initial,p)
    if test['min_normal_dot']<.45 or test['min_area_ratio']<.45 or test['max_area_ratio']>2.3 or face.intersections(me,p)-face.intersections(me,initial):p=initial
    me.vertices.foreach_set('co',(p*.001).astype('f').ravel());me.update()
    q,report,obs=face.fit_geometry(ob,p,cfg,sheet)
    report['pre_crop_intersections']=report.pop('remaining_intersections')
    me.vertices.foreach_set('co',(q*.001).astype('f').ravel());me.update()
    group=bpy.data.collections.new('Static face details')
    sc.collection.children.link(group)
    cams=face.preview(ob,q,group,cfg,sheet)
    jaw=face.jaw_stencil(me)(q) if cfg.get('jaw_arc') else None
    # Remove everything below the neck. No template shoulders or arms are delivered.
    bm=bmesh.new();bm.from_mesh(me)
    cutoff=(chin-.27*H)*.001
    bmesh.ops.bisect_plane(bm,geom=list(bm.verts)+list(bm.edges)+list(bm.faces),
                         plane_co=(0.,0.,cutoff),plane_no=(0.,0.,1.),clear_inner=True,dist=1e-6)
    bmesh.ops.delete(bm,geom=[v for v in bm.verts if not v.link_faces],context='VERTS')
    bm.to_mesh(me);bm.free();me.update()
    require(1000<len(me.vertices)<12000 and len(me.polygons)>1000,'Unexpected head topology')
    report['remaining_intersections']=len(face.intersections(me,np.array([v.co[:] for v in me.vertices])*1000))
    require(report['remaining_intersections']==0,'Intersections remain in head')
    ob.name='Head';me.name='Head | open neck';ob['source_sha256']=meta['source_sha256']
    sc['scope']='独立静态头部试样，颈口开放。肩以下未生成，颅顶、耳后和眉下深度待复核。'
    out.mkdir(parents=True);saved=out/'head.blend'
    coords=np.array([v.co[:] for v in me.vertices])
    bpy.ops.wm.save_as_mainfile(filepath=str(saved.resolve()),compress=True)
    bpy.ops.wm.open_mainfile(filepath=str(saved.resolve()),load_ui=False,use_scripts=False)
    head=bpy.data.objects['Head']
    require(np.allclose(coords,[v.co[:] for v in head.data.vertices],rtol=0,atol=1e-7),'Head changed on reload')
    ev=head.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    report['subdivided_intersections']=len(face.intersections(ev,np.array([v.co[:] for v in ev.vertices])*1000))
    require(report['subdivided_intersections']==0,'Check subdivided head')
    if jaw is not None:
        vertices=np.array([v.co[:] for v in ev.vertices])*1000
        delta=np.linalg.norm(jaw[:,None,:]-vertices[None],axis=2)
        ids=delta.argmin(1)
        require(len(set(ids))==len(ids) and delta.min(1).max()<sheet.height_m*.5,'Jaw identity changed')
        arc=sheet.project('front',vertices[ids])
        arc[:,0]-=sheet.origin['front'][0]
        require(np.all(np.diff(arc[:,0])>0),'Jaw orientation changed')
        report['jaw_arc']['reopened_arc']=arc.round(4).tolist()
    lens=bpy.data.objects[cams[0]]
    report['front_frame']=dict(sheet_center=sheet.project('front',np.array(lens.location)*1000).tolist(),
                               span_px=float(lens.data.ortho_scale*sheet.ppm))
    report.update(sheet_sha256=sheet.digest,profile_after=face.profile_check(head,sheet,obs),scope='head_candidate_only',reopened=True,
                  source_hash=meta['source_sha256'],vertices=len(coords),crown_estimate=crown,template='adult_f',
                  warnings=['Open neck','Crown and back of skull estimated','No body result'])
    if render:
        # The reopened static mesh and shaders stay identical across all four cameras.
        # Retain Cycles data for this render batch only, never as a file preference.
        settings=bpy.context.scene.render
        original=settings.use_persistent_data
        try:
            settings.use_persistent_data=True
            face.render(out,cams)
        finally:
            settings.use_persistent_data=original
        report['front_frame']['front_sha256']=sha(out/'front.png')
    report['study_sha256']=sha(saved)
    report['marks_sha256']=sha(root/'face/body.json')
    report['face_sha256']=sha(root/'face/face.json')
    report['seconds']=round(time.monotonic()-started,3)
    (out/'fit.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print('HEAD ONLY',len(coords),report['mean_after_px'],report['profile_after']['mean_px'])

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registration',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    a=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    build(a.registration.resolve(),a.out.resolve())
