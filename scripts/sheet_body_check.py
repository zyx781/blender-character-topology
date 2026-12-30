"""Compare a saved Blender model with a fixed three-view sheet, below the chin.
Use the anime-sheet Python for the public CLI. No camera fitting or .blend writes.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sheet_space import Sheet, NAMES, require

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def write(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False),encoding='utf-8')

def project(marks, out, h):
    """Blender worker. Rasterize all visible, evaluated mesh and curve surfaces."""
    import bpy
    from project_sheet import raster
    sheet = Sheet(read(marks))
    scale = h/sheet.h
    graph = bpy.context.evaluated_depsgraph_get()
    require(not any(item.is_instance and not (item.parent and item.parent.type=='CURVE'
                and item.object.type=='MESH' and item.parent.name==item.object.name)
                for item in graph.object_instances),
            'Realize instances in a proof copy first')
    parts, labels = [], []
    for ob in bpy.context.visible_objects:
        if ob.type in ('CAMERA','LIGHT','LIGHT_PROBE','ARMATURE','EMPTY','LATTICE','SPEAKER'):
            continue
        require(ob.type in ('MESH','CURVE','FONT','SURFACE'), 'Unsupported visible geometry: '+ob.name)
        ev = ob.evaluated_get(graph)
        me = ev.to_mesh()
        try:
            me.calc_loop_triangles()
            if not len(me.loop_triangles):
                continue
            xyz = np.empty((len(me.vertices),3),np.float32)
            tri = np.empty((len(me.loop_triangles),3),np.int32)
            me.vertices.foreach_get('co',xyz.ravel())
            me.loop_triangles.foreach_get('vertices',tri.ravel())
            m = np.asarray(ev.matrix_world)
            parts.append(((xyz@m[:3,:3].T+m[:3,3])*1000.)[tri])
            labels.append(ob.name)
        finally:
            ev.to_mesh_clear()
    require(parts,'Need visible surfaces')
    world = np.concatenate(parts)
    parts.clear()
    info = dict(objects=labels,triangles=len(world),frame=bpy.context.scene.frame_current,
                registration=sheet.calibration(),source=bpy.data.filepath)
    result={}
    for view in NAMES:
        # Project into sheet space first. Padding preserves off-page false positives.
        uv = (sheet.project(view,world)+.5)*scale
        require(np.isfinite(uv).all(),'Non-finite projection')
        lo = np.floor(uv.min(axis=(0,1))).astype(int)-2
        hi = np.ceil(uv.max(axis=(0,1))).astype(int)+2
        w,hh=hi-lo
        require(0<w<3*h and 0<hh<3*h,'Model extent outside expected scale; hide props or check units')
        result[view]=raster(uv-lo,w,hh)
        result[view+'_corner']=lo
    np.savez(out/'projected.npz',**result)
    write(out/'geometry.json',info)

def reference(sheet,path,h):
    import cv2
    image = cv2.imdecode(np.fromfile(path,dtype=np.uint8),cv2.IMREAD_UNCHANGED)
    require(image is not None and image.ndim==3 and image.shape[2] in (3,4)
            and image.dtype==np.uint8 and image.shape[:2]==(sheet.h,sheet.w),
            'Expected marked 8-bit RGB(A) sheet at original size')
    scale = h/sheet.h
    w = round(sheet.w*scale)
    require(0<w<=5*h,'Expected one row of three characters')
    alpha = image.shape[2]==4 and np.mean(image[::8,::8,3]<96)>.15
    source = image[:,:,3] if alpha else image[:,:,:3]
    reduced = cv2.resize(source,(w,h),interpolation=cv2.INTER_AREA)
    if alpha:
        mask = reduced>=128
        ambiguous = (reduced>=89)&(reduced<166)
    else:
        reduced = reduced.min(2)
        if np.median(reduced)<235:
            return None,'Expected light paper or transparent background'
        mask = reduced<224
        ambiguous = (reduced>=210)&(reduced<238)
    # Remove only long isolated guides, never alter the mask to match the model.
    row_total=mask.sum(axis=1)
    med=np.median(np.lib.stride_tricks.sliding_window_view(np.pad(row_total,5,mode='edge'),11),axis=1)
    guides=(row_total>.78*w)|((row_total>.48*w)&(row_total-med>.25*w))
    if guides.sum()>.04*h:
        return None,'Figures too wide or overlapping to isolate'
    mask[guides] = False
    n=max(1,int(round(h*.002)))
    if guides.any():
        links=cv2.morphologyEx(mask.astype(np.uint8),cv2.MORPH_CLOSE,np.ones((2*n+3,1),np.uint8))
        mask[guides]=links[guides]>0
    links=cv2.morphologyEx(mask.astype(np.uint8),cv2.MORPH_CLOSE,np.ones((2*n+1,2*n+1),np.uint8))
    _,labels,stats,_=cv2.connectedComponentsWithStats(links)
    main = sorted([i for i,(x,y,ww,hh,a) in enumerate(stats) if i and hh>.58*h and a>.034*hh*hh],
                  key=lambda i:stats[i,0])
    if len(main)!=3:
        return None,'Expected three isolated full-height figures, found '+str(len(main))
    figures={}
    for view,i in zip(NAMES,main):
        x,y,ww,hh,_=map(int,stats[i])
        axis=sheet.origin[view][0]*scale
        if not x<axis<x+ww or not .06<ww/hh<1.1:
            return None,'Check panel assignment or axis: '+view
        if x<=0 or y<=0 or x+ww>=w or y+hh>=h:
            return None,'Reference cropped at edge: '+view
        yx=np.s_[y:y+hh,x:x+ww]
        target=(labels[yx]==i)&mask[yx]
        figures[view]=(target,np.array([x,y]))
    ignored=int(np.count_nonzero(mask)-sum(t.sum() for t,_ in figures.values()))
    evidence=dict(mode='alpha' if alpha else 'light_paper',grid=[w,h],scale=scale,
                  ignored_foreground_fraction=ignored/max(1,int(mask.sum())),
                  uncertain_over_foreground=float(ambiguous.sum()/max(1,mask.sum())),
                  guide_rows=int(guides.sum()))
    return figures,evidence

def boundaries(mask):
    import cv2
    fg=mask.astype(np.uint8)
    return (fg-cv2.erode(fg,np.ones((3,3),np.uint8)))>0

def measure(view, sheet, marks, figure, model, scale, out):
    import cv2
    (ref,a),(pred,b)=figure,model
    lo=np.minimum(a,b)-3
    hi=np.maximum(a+ref.shape[::-1],b+pred.shape[::-1])+3
    width,height=map(int,hi-lo)
    require(width*height<25000000,'Unexpectedly distant model or registration')
    def place(mask,corner):
        x,y=corner-lo
        z=np.zeros((height,width),bool)
        z[y:y+mask.shape[0],x:x+mask.shape[1]]=mask
        return z
    r=place(ref,a)
    m=place(pred,b)
    # Anatomical row coordinates, including registration roll. Band cuts are
    # applied *after* boundary extraction, so they cannot create matching edges.
    ox,oy=sheet.origin[view]
    ux,uy=sheet.up[view]
    row=sheet.base-sheet.sole_px-ux*((np.arange(width)+lo[0]+.5)/scale-.5-ox)-uy*((np.arange(height)[:,None]+lo[1]+.5)/scale-.5-oy)
    chin=marks['lines']['chin']
    edges=[chin]+[marks['joints'][t][3] for t in ('hip','knee','ankle')]+[float('inf')]
    require(all(np.isfinite(edges[:-1])) and all(a<b for a,b in zip(edges,edges[1:])),
            'Check common chin, hip, knee and ankle heights')
    er,em=boundaries(r),boundaries(m)
    def dist(edge):
        return cv2.distanceTransform((~edge).astype(np.uint8),cv2.DIST_L2,cv2.DIST_MASK_PRECISE)
    dr,dm=dist(er),dist(em)
    tolerance=max(1.,.003*sheet.ppm*sheet.height_m*scale)
    # Float values are deliberately unrounded for strict >95% decisions.
    def band(y0,y1):
        area=(row>=y0)&(row<y1)
        ref_area=int((r&area).sum());pred_area=int((m&area).sum())
        overlap=int((r&m&area).sum())
        fp=dr[em&area];fn=dm[er&area]
        union=ref_area+pred_area-overlap
        precision=float((fp<=tolerance).mean()) if len(fp) else 0.
        recall=float((fn<=tolerance).mean()) if len(fn) else 0.
        f1=2*precision*recall/(precision+recall) if precision+recall else 0.
        return dict(reference_px=ref_area,model_px=pred_area,intersection_px=overlap,
                    iou=overlap/union if union else 0.,edge_f1=f1,
                    edge_precision=precision,edge_recall=recall,
                    edge_p95_sheet_px=float(np.percentile(np.r_[fp,fn],95)/scale) if len(fp)+len(fn) else None,
                    measurable=ref_area>20 and len(fn)>10)
    score=band(chin,float('inf'))
    score['bands']={k:band(x,y) for k,x,y in zip(('upper','hip_knee','knee_ankle','feet'),edges,edges[1:])}
    score['edge_tolerance_sheet_px']=tolerance/scale
    image=np.full((height,width,3),249,np.uint8)
    image[r|m]=[224,224,224]
    image[r&m&(row>=chin)]=[119,99,82]
    image[r&~m&(row>=chin)]=[59,132,230]
    image[m&~r&(row>=chin)]=[191,172,32]
    cv2.imencode('.png',image)[1].tofile(out/(view+'.png'))
    return score

def audit(sheet,marks,blend,blender,out,reference_kind='dressed',model_kind='base',grid=1536):
    """Compute diagnostics without modifying the input files. Pass paths or strings."""
    start=time.perf_counter()
    sheet,marks,blend,blender=[Path(x).resolve(strict=True) for x in (sheet,marks,blend,blender)]
    out=Path(out).resolve()
    require({reference_kind,model_kind}<={'base','dressed','unknown'},'Invalid model or reference scope')
    require(600<=grid<=3072,'Use a grid height between 600 and 3072')
    cfg=read(marks)
    require('sha256' in cfg,'Missing reference hash')
    frame=Sheet(cfg,sheet)
    out.mkdir(parents=True,exist_ok=False)
    report=dict(status='unassessable',gate_passed=False,views={},sheet_sha256=frame.digest,
                marks_sha256=hashlib.sha256(marks.read_bytes()).hexdigest(),
                blend_sha256=hashlib.sha256(blend.read_bytes()).hexdigest(),
                reference_kind=reference_kind,model_kind=model_kind,
                metric='Projected visible geometry below chin; not anatomical, hidden, material or character similarity.',
                threshold=.95)
    def finish(status,reason):
        report.update(status=status,reason=reason,elapsed_s=round(time.perf_counter()-start,3))
        write(out/'body_check.json',report)
        return report
    h=min(grid,frame.h)
    ref,evidence=reference(frame,sheet,h)
    if ref is None:
        return finish('unassessable',evidence)
    report['segmentation']=evidence
    cmd=[str(blender),'-b','--factory-startup','--disable-autoexec',str(blend),
         '--python-exit-code','3','-P',str(Path(__file__).resolve()),'--',
         'project',str(marks),str(out),str(h)]
    with (out/'blender.log').open('xb') as log:
        result=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT)
    if result.returncode:
        return finish('unassessable','Check Blender worker in blender.log')
    if report['blend_sha256']!=hashlib.sha256(blend.read_bytes()).hexdigest():
        return finish('unassessable','Model changed during check')
    meta=read(out/'geometry.json')
    report.update(triangles=meta['triangles'],object_count=len(meta['objects']))
    with np.load(out/'projected.npz',allow_pickle=False) as pack:
        for view in NAMES:
            report['views'][view]=measure(view,frame,cfg,ref[view],(pack[view],pack[view+'_corner']),h/frame.h,out)
    if reference_kind!=model_kind or 'unknown' in (reference_kind,model_kind):
        return finish('scope_mismatch','Diagnostic only: unknown layers or clothing obscures underlying anatomy.')
    if h<800 or evidence['ignored_foreground_fraction']>.015 or evidence['uncertain_over_foreground']>.10:
        return finish('unassessable','Inspect reference resolution, extra art or foreground segmentation.')
    units=[u for item in report['views'].values() for u in [item,*item['bands'].values()]]
    if not all(u['measurable'] for u in units):
        return finish('unassessable','Some bands have insufficient visible boundaries')
    report['gate_passed']=all(min(u['iou'],u['edge_f1'])>.95 for u in units)
    if report['gate_passed']:
        return finish('silhouette_pass','Visible outline only. Verify layer selection, registration and shading separately.')
    return finish('silhouette_below_goal','At least one view or region did not exceed 95% on both metrics.')

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ('sheet','marks','blend','blender','out'):
        ap.add_argument('--'+name,type=Path,required=True)
    for name,default in [('reference-kind','dressed'),('model-kind','base')]:
        ap.add_argument('--'+name,choices=['base','dressed','unknown'],default=default)
    ap.add_argument('--grid',type=int,default=1536)
    r=audit(**vars(ap.parse_args()))
    print(r['status'], {v:round(data['iou'],4) for v,data in r['views'].items()},r['elapsed_s'])

if __name__=='__main__':
    if '--' in sys.argv and sys.argv[sys.argv.index('--')+1:][:1]==['project']:
        _,marks,out,h=sys.argv[sys.argv.index('--')+1:]
        project(Path(marks),Path(out),int(h))
    else:
        main()
