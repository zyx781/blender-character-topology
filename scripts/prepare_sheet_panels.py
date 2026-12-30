"""Export equal-scale component masks plus RGB inputs for marker detection only."""
import argparse,hashlib,json,time
from pathlib import Path
import cv2
import numpy as np
from find_sheet_panels import load_png,scan


def extract(pic,view,step):
    H,W=pic.shape[:2]
    x,y,r,b=view['bbox']
    pad=step*2 if view['status']!='manual' else 0
    x=max(0,x-pad);y=max(0,y-pad);r=min(W,r+pad);b=min(H,b+pad)
    roi=pic[y:b,x:r]
    ink=(roi.min(2)<242).astype('uint8')
    ink[ink.sum(1)>.92*len(ink[0])]=0
    _,labels,stats,_=cv2.connectedComponentsWithStats(ink)
    score=[]
    for i,(u,v,w,h,area) in enumerate(stats[1:],1):
        if h<.82*(b-y) or area<.036*h*h or not u+x<view['axis_x']<u+x+w:continue
        score.append((area,i))
    if not score:raise ValueError('Cannot isolate a complete panel at '+str(view['bbox']))
    score.sort(reverse=True)
    if len(score)>1 and score[1][0]>.5*score[0][0]:raise ValueError('Multiple large objects in panel ROI')
    chosen=score[0][1]
    u,v,w,h=map(int,stats[chosen,:4])
    region=np.s_[v:v+h,u:u+w]
    selected=labels[region]==chosen
    # Preserve disconnected internal details bounded by the selected contour.
    exterior=np.pad((~selected).astype('uint8'),1,constant_values=1)
    cv2.floodFill(exterior,None,(0,0),2)
    selected=exterior[1:-1,1:-1]!=2
    image=np.full((h,w,3),255,np.uint8)
    image[selected]=roi[region][selected]
    return np.dstack((image,selected.astype('uint8')*255)),[x+u,y+v,x+u+w,y+v+h]


def prepare_sheet(src,out,boxes=None,decoded=None):
    src=Path(src);out=Path(out)
    if out.exists():raise FileExistsError('Use a new output directory')
    t0=time.perf_counter()
    pic,sha=decoded if decoded is not None else load_png(src)
    panels=scan(pic,sha,boxes,t0)
    out.mkdir(parents=True)
    (out/'panels.json').write_text(json.dumps(panels,indent=2,ensure_ascii=False),encoding='utf8')
    views=panels['views']
    names=['front','side','back']
    if any(n not in views or views[n]['status']=='review' for n in names) or not views['side']['facing'] or any('overlap' in w for w in panels['warnings']):
        raise ValueError('Review panels.json and supply explicit boxes for uncertain views')
    crops=[extract(pic,views[n],panels['component_step_px']) for n in names]
    heights=[len(a) for a,b in crops]
    if max(heights)/min(heights)>1.045:raise ValueError('Check common panel scale')
    pad=round(.06*max(heights))
    stride=max(a.shape[1] for a,b in crops)+2*pad
    floor=max(heights)+pad
    if (floor+pad)*stride*3>100000000:raise ValueError('Registered sheet too large')
    scene=np.zeros((floor+pad,stride*3,4),np.uint8)
    scene[:,:,:3]=255
    data=dict(source=str(src.resolve()),source_sha256=sha,page=[scene.shape[1],scene.shape[0]],floor=floor-1,
              profile=views['side']['facing'],scale=1,views={},scope='machine-readable landmarks only')
    for j,(n,(crop,(x,y,r,b))) in enumerate(zip(names,crops)):
        h,w=crop.shape[:2]
        xx=j*stride+(stride-w)//2
        yy=floor-h
        scene[yy:yy+h,xx:xx+w]=crop
        dx,dy=xx-x,yy-y
        data['views'][n]=dict(source_bbox=[x,y,r,b],bbox=[xx,yy,xx+w,yy+h],source_to_registered=[dx,dy],
                             registered_to_source=[-dx,-dy],axis_x=round(views[n]['axis_x']+dx,3))
    face=views.get('face')
    if face and face.get('to_front_offset'):
        data['face_to_registered']=np.round(np.asarray(face['to_front_offset'])+
                data['views']['front']['source_to_registered'],3).tolist()
    ok,png=cv2.imencode('.png',scene,[cv2.IMWRITE_PNG_COMPRESSION,2])
    if not ok:raise ValueError('Cannot encode reference mask')
    png.tofile(str(out/'registered.png'))
    data['sha256']=hashlib.sha256(png).hexdigest()
    data['seconds']=round(time.perf_counter()-t0,3)
    (out/'registration.json').write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf8')
    return data


def measure_panels(out,face_model=None,pose_model=None,height=175,decoded=None):
    """Keep body and face independent. A probe's inferred crop centre is not a skull measurement."""
    t0=time.perf_counter();out=Path(out)
    panels=json.loads((out/'panels.json').read_text('utf8'))
    info=json.loads((out/'registration.json').read_text('utf8'))
    src=out/'registered.png'
    if not 140<=height<=211:raise ValueError('Nominal height outside adult range')
    if info['source_sha256']!=panels['sha256'] or hashlib.sha256(src.read_bytes()).hexdigest()!=info['sha256']:
        raise ValueError('Reference file mismatch')
    summary={'registered_sha256':info['sha256'],'body':'not_requested','face':'not_requested'}
    def body_pass():
        summary={}
        import detect_sheet_body
        try:
            marks,notes=detect_sheet_body.detect(src,Path(pose_model),out/'body',height=height)
            summary.update(body='review' if notes else 'candidate',body_notes=notes)
        except ValueError as err:
            summary.update(body='blocked',body_reason=str(err))
            raw=out/'body'/'pose.json'
            if raw.exists():
                poses=np.median(np.asarray(json.loads(raw.read_text('utf8'))['raw']),axis=1)
                conf=poses[:,5:17,2]
                poorest=np.argmin(conf,axis=1)
                summary['lowest_prediction']={n:{'joint':detect_sheet_body.JOINTS[int(j)//2],
                      'confidence':round(float(conf[i,j]),5)} for i,(j,n) in enumerate(zip(poorest,('front','side','back')))}
                summary['row_spread_px']={k:round(float(np.ptp(poses[:,5+2*i:7+2*i,1].mean(1))),2)
                      for i,k in enumerate(detect_sheet_body.JOINTS)}
        return summary
    def face_pass():
        summary={}
        from detect_sheet_face import detect
        views=info['views']
        eyes=panels['views']['front'].get('eyes')
        if eyes:
            # The detector's prior centres its local crop 7.2% below the supplied top.
            row=float(np.mean(np.asarray(eyes)[:,1]))+views['front']['source_to_registered'][1]
            crop_anchor=round((row-.072*info['floor'])/.928,2)
            summary['window_source']='matched eyes'
        else:
            crop_anchor=views['front']['bbox'][1]
            summary['window_source']='silhouette top; verify manually'
        # Keep nominal scale independent from the virtual crop origin.
        physical_span=info['floor']-views['front']['bbox'][1]
        virtual_span=info['floor']-crop_anchor
        probe=dict(version=1,character='markers_only',sha256=info['sha256'],page=info['page'],
             height_m=height/100*virtual_span/physical_span,profile=info['profile'],skull=crop_anchor,
             baseline=info['floor'],centers=[views[n]['axis_x'] for n in ('front','side','back')],
             joints={},body_note='Detection window only. No anatomy, joints or fitted body. Do not use as body marks.',
             markers_only=True,occlusion_mode='paired_alpha')
        p=out/'window.json'
        with p.open('x',encoding='utf8') as f:json.dump(probe,f,ensure_ascii=False,indent=2)
        try:
            face,diag=detect(src,p,Path(face_model),out/'face',refine_axis=True)
            brow=None
            if 'face_to_registered' in info:
                from sheet_occlusion import corroborate
                pic,digest=decoded if decoded is not None else load_png(info['source'])
                if digest!=info['source_sha256']:raise ValueError('Changed source sheet')
                brow=corroborate(pic,info,panels,face,diag)
            if brow:
                from detect_sheet_face import dump,make_page
                diag['cutaway_brow']=brow
                dump(out/'face/diagnostics.json',diag);dump(out/'face/face.json',face)
                make_page(src,out/'face',json.loads((out/'face/body.json').read_text('utf8')),face,diag)
                summary['brow']=brow
            # These coordinates refer to the unmodified full figure, not the isolated face inset.
            sides={'nose','lip','chin','profile_check'}
            def lift(key):
                view=views['side' if key in sides else 'front']
                return (np.array(face[key])+view['registered_to_source']).round(3).tolist()
            keys=('inner','outer','upper','lower','brow','jaw','mouth_mid','mouth','nose','lip','chin','profile_check')
            native={k:lift(k) for k in keys if k in face}
            native.update(source_sha256=info['source_sha256'],sheet=str(info['source']),
                          units='original image pixels; primary front and side views',status='candidate')
            (out/'source_face_points.json').write_text(json.dumps(native,indent=2,ensure_ascii=False),encoding='utf8')
            summary.update(face='review' if diag['review'] else 'candidate',face_notes=diag['review'],
                           profile_rows=len(native.get('profile_check',[])))
        except ValueError as err:
            summary.update(face='blocked',face_reason=str(err))
        return summary
    if pose_model and face_model:
        from concurrent.futures import ThreadPoolExecutor
        # The two passes use separate output folders and independent model sessions.
        with ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(body_pass)
            summary.update(face_pass())
            summary.update(job.result())
    elif pose_model:summary.update(body_pass())
    elif face_model:summary.update(face_pass())
    summary['seconds']=round(time.perf_counter()-t0,3)
    (out/'markers.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sheet',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--boxes',type=Path)
    p.add_argument('--face-model',type=Path)
    p.add_argument('--pose-model',type=Path)
    p.add_argument('--height',type=float,default=175,help='Nominal cm, default 175')
    args=p.parse_args()
    boxes=json.loads(args.boxes.read_text('utf-8-sig')) if args.boxes else None
    result=prepare_sheet(args.sheet,args.out,boxes)
    print(result['page'],result['seconds'])
    if args.face_model or args.pose_model:print(measure_panels(args.out,args.face_model,args.pose_model,args.height))

if __name__=='__main__':main()
