"""Compare the generated study to its input drawing. Scores describe visible traces only."""
from pathlib import Path
import argparse, hashlib, json, time
import cv2
import numpy as np

def read(path):return json.loads(path.read_text('utf-8-sig'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def require(ok,msg):
    if not ok:raise ValueError(msg)

def sha_source_matches(srcsha,reg,cue,digest):
    return (srcsha==cue['source_sha256']==reg['source_sha256'] and digest==reg['sha256']
            and cue['offset']==reg.get('face_to_registered') and reg.get('scale')==1)

def eye_residuals(pic,img,frame,cue):
    # Fixed windows independent of the generated eyelid. Report colours separately from position.
    ipd=cue['eye_pitch']
    x0=cue['raw_brow_center']+.5;y0=cue['eye_row']
    Y,X=np.mgrid[round(y0-.28*ipd):round(y0+.19*ipd),round(x0-.83*ipd):round(x0+.83*ipd)]
    dx,dy=cue['offset'];cx,cy=frame['sheet_center'];scale=len(img)/frame['span_px']
    x=(X+dx-cx)*scale+(len(img)-1)/2
    y=(Y+dy-cy)*scale+(len(img)-1)/2
    if x.min()<0 or x.max()>=img.shape[1]-1 or y.min()<0 or y.max()>=len(img)-1:return None
    src=pic[Y,X,:3].astype(float)
    actual=cv2.remap(img,x.astype('f'),y.astype('f'),cv2.INTER_LINEAR)
    err=np.mean(abs(actual-src),axis=2)
    result={}
    for sign,name in [(-1,'left'),(1,'right')]:
        u=sign*(X-x0)/ipd;v=(Y-y0)/ipd
        areas={'eye':(u>.24)&(u<.815),'iris':((u-.475)**2+(v+.01)**2<=.145**2),
               'outer':(u>.638)&(u<.815)&(abs(v+.072)<.126),'upper':(u>.25)&(u<=.638)&(v<-.114)}
        result[name]={k:round(float(err[mask].mean()),3) for k,mask in areas.items()}
    return result

def check(sheet,root,decoded=None):
    t0=time.perf_counter()
    s=root/'study';g=s/'guides';p=s/'portrait'
    head=(root/'head/head.blend').is_file()
    if head:g=root/'panels/face';p=root/'head'
    body=read(g/'body.json');diag=read(g/'diagnostics.json');face=read(g/'face.json')
    fit=read(p/'fit.json');verify=read(s/'reopen.json') if not head else None
    digest=sha(sheet)
    require(digest==body['sha256'].lower()==fit['sheet_sha256'].lower()==face['sheet_sha256'].lower(),'Mismatched sheet or study')
    require(sha(g/'body.json')==fit['marks_sha256'] and sha(g/'face.json')==fit['face_sha256'],'Changed marks')
    require(sha(p/('head.blend' if head else 'face.blend'))==fit['study_sha256'],'Study mesh changed, rerun render review')
    if not head:require(sha(s/'full.blend')==verify['sha256'],'Full view changed, reopen it before measuring')
    src=cv2.imdecode(np.fromfile(sheet,np.uint8),-1)
    img=cv2.imdecode(np.fromfile(p/'front.png',np.uint8),1)
    require(src is not None and img is not None and list(src.shape[:2][::-1])==body['page'],'Missing image or invalid frame')
    shared=fit.get('front_frame')
    require(shared and img.shape[0]==img.shape[1],'Run face_from_sheet with the current camera report')
    if shared.get('front_sha256'):require(sha(p/'front.png')==shared['front_sha256'],'Changed render')
    cx,cy=shared['sheet_center'];sc=shared['span_px']/img.shape[1]
    pts=np.array(diag['raw_points'])[:,:2]
    ipd=float(np.mean(pts[[17,19],0])-np.mean(pts[[11,13],0]))
    require(12<ipd<.4*body['page'][0],'Invalid eye span')
    tol=.03*ipd
    groups={}
    def group(tag,rows,expected,min_valid,kind):
        # Invalid or absent render samples count as misses. Reference omissions count against coverage.
        known=[r for r in rows if r[1] is not None]
        hits=[r for r in known if r[2] is not None]
        err=[abs(float(a)-float(b)) for _,a,b in hits]
        coverage=len(known)/max(expected,1)
        valid=len(known)>=min_valid and coverage>=.75
        correct=sum(e<=tol for e in err)
        pct=correct/len(known) if known else None
        groups[tag]=dict(source=len(known),rendered=len(hits),planned=expected,within=correct,
            coverage=round(coverage,4),pck=round(pct,5) if pct is not None else None,
            mae_px=round(float(np.mean(err)),3) if err else None,max_px=round(max(err),3) if err else None,
            state='insufficient' if not valid else ('met' if pct>.97 else 'miss'),
            method=kind,trace=[[round(float(v),3) if v is not None else None for v in r] for r in rows])
    def pixels(col,row,rend):
        if rend:
            col=np.rint((col-cx)/sc+(img.shape[1]-1)*.5).astype(int)
            row=np.rint((row-cy)/sc+(img.shape[0]-1)*.5).astype(int)
        im=img if rend else src
        if np.min(row)<0 or np.max(row)>=len(im) or np.min(col)<0 or np.max(col)>=im.shape[1]:return None
        a=im[row,col].astype(float)
        if a.shape[-1]==4:a=255+(a[:,:3]-255)*(a[:,3:4]/255)
        return a[:,:3]
    def runs(ix):
        return np.split(ix,np.flatnonzero(np.diff(ix)>1)+1) if len(ix) else []
    def vertical(u,y,radius,rend,mode):
        band=np.arange(round(y-radius),round(y+radius)+1)
        a=pixels(u,band,rend)
        if a is None or len(a)<5:return None
        gray=a.mean(1)
        if mode=='lash':
            for run in runs(np.flatnonzero(gray<120)):
                if len(run)>=max(2,round(.031*width)) and run[0]>0:return int(band[run[0]])
            return None
        if mode=='lower':
            # Lower eyeliner or bottom of limbal ring. Reject flat cheek shading.
            for run in runs(np.flatnonzero(gray<160))[::-1]:
                if run[-1]<len(band)-1 and np.max(gray[run[-1]+1:])-gray[run[-1]]>15:return int(band[run[-1]])
            return None
        # Track a distinct narrow contrast ridge. Flat skin, locks and cut-off strokes are unknown.
        low=int(np.argmin(gray))
        if low==0 or low==len(gray)-1:return None
        base=min(np.max(gray[:low]),np.max(gray[low+1:]))
        if base-gray[low]<27:return None
        ink=np.maximum(0,base-gray-.38*(base-gray[low]))
        for run in runs(np.flatnonzero(ink>0)):
            if low in run and len(run)<.68*len(band):return np.average(band[run],weights=ink[run])
        return None

    for side,(i,j,lo,brow) in enumerate([(13,11,15,[7,6,5]),(17,19,21,[8,9,10])]):
        key=['left','right'][side]
        a,b=pts[[i,j]];width=abs(a[0]-b[0]);sign=np.sign(b[0]-a[0])
        skipped=set(diag.get('lash_fit_columns',[[],[]])[side])
        lower_fit=set(diag.get('lower_fit_columns',[[],[]])[side])
        lash=[];lower=[]
        for dx in range(round(.1*width),round(.975*width)):
            u=round(a[0])+int(sign)*dx
            if u not in skipped:
                y=a[1]+(b[1]-a[1])*dx/width-.175*width
                lash.append([u]+[vertical(u,y,.215*width,r,'lash') for r in (0,1)])
            if .23<=dx/width<=.79 and u not in lower_fit:
                lower.append([u]+[vertical(u,pts[lo,1],.13*width,r,'lower') for r in (0,1)])
        group(key+'_lash',lash,len(lash),10,'contrast edge, excludes direct lash fit columns')
        group(key+'_lower',lower,len(lower),10,'lower dark edge outside directly sampled fit columns')
        rows=[]
        for u in range(round(min(pts[brow,0])),round(max(pts[brow,0]))+1,2):
            y=np.interp(u,*pts[sorted(brow)].T)
            rows.append([u]+[vertical(u,y,.077*ipd,r,'brow') for r in (0,1)])
        group(key+'_brow',rows,len(rows),9,'narrow ridge, hair may occlude')
        # Preserve both boundaries per scanline; never rescale or recenter the render on the iris.
        rows=[];xc=.5*(a[0]+b[0])-sign*.068*width
        for row in range(round(diag['eye_row']-.019*width),round(diag['eye_row']+.064*width)+1):
            for dr in (-1,1):
                u=round(xc)+dr*np.arange(round(width*.19),round(width*.395))
                vals=[]
                for rend in (0,1):
                    rgb=pixels(u,row,rend) if len(u) else None
                    good=None
                    if rgb is not None:
                        dark=np.where((rgb[:,2]<159)&(rgb[:,1]<130))[0]
                        if len(dark)>=2 and dark[-1]<len(u)-1:good=int(u[dark[-1]])
                    vals.append(good)
                rows.append([row,*vals])
        group(key+'_iris',rows,len(rows),8,'horizontal limbal boundaries in central rows')
    x,y=face['mouth_mid'];w=face['mouth'][0]-x
    rows=[[u]+[vertical(u,y,.053*ipd,r,'mouth') for r in (0,1)] for u in range(round(x-.9*w),round(x+.9*w)+1)]
    group('mouth',rows,len(rows),10,'lip seam contrast centre')
    rows=fit.get('profile_after',{}).get('rows',[])
    require(not set(tuple(x['sample']) for x in rows).intersection(map(tuple,face.get('profile_check',[])[::2])) or not fit.get('depth_refinement'),'Training row reused')
    group('profile',[[r['sample'][1],0,r['error_px']] for r in rows],len(rows),12,'reserved side rows, evaluated silhouette error')
    jaw=diag.get('jaw_check',[]);arc=np.array(fit.get('jaw_arc',{}).get('reopened_arc',[]))
    require(not set(x for x,y in jaw).intersection(x for x,y in face.get('jaw_arc',[])),'Training jaw column reused')
    group('jaw',[[x,y,np.interp(x,*arc.T) if len(arc)>1 and arc[0,0]<=x<=arc[-1,0] else None] for x,y in jaw],
          len(jaw),16,'reserved columns vs subdivided anatomical curve')
    paired=gradient=regions=None
    cue=diag.get('cutaway_brow',{})
    if head and face.get('paired_eyes') and cue.get('fit_offsets'):
        from find_sheet_panels import load_png
        from sheet_occlusion import limb
        reg=read(root/'panels'/'registration.json')
        pic,srcsha=decoded if decoded is not None else load_png(reg['source'])
        require(sha_source_matches(srcsha,reg,cue,digest),'Mismatched panel coordinates')
        regions=eye_residuals(pic,img,shared,cue)
        full=groups
        gradient={}
        groups=full.copy()
        # Read the clean view at the same coordinates for both eyes. Never pick the better score.
        offx,offy=cue['offset']; pitch=cue['eye_pitch']
        original_pixels=pixels
        def inset(col,row,rend):
            if rend:return original_pixels(col,row,True)
            col=np.rint(np.asarray(col)-offx).astype(int)
            row=np.rint(np.asarray(row)-offy).astype(int)
            if np.min(row)<0 or np.max(row)>=len(pic) or np.min(col)<0 or np.max(col)>=pic.shape[1]:return None
            return pic[row,col].astype(float)
        pixels=inset
        for side,(i,j,lo) in enumerate([(13,11,15),(17,19,21)]):
            key=['left','right'][side]
            a,b=pts[[i,j]];width=abs(a[0]-b[0]);sign=np.sign(b[0]-a[0])
            for feature in ['lash','lower']:
                rows=[]
                for u,_,_ in full[key+'_'+feature]['trace']:
                    u=int(u);dx=abs(u-round(a[0]))
                    center=a[1]+(b[1]-a[1])*dx/width-.175*width if feature=='lash' else pts[lo,1]
                    band=(.215 if feature=='lash' else .13)*width
                    rows.append([u]+[vertical(u,center,band,r,feature) for r in (0,1)])
                group(key+'_'+feature,rows,len(rows),10,'same held columns on independent cutaway')
            rows=[]
            for step in range(round(.27*pitch),round(.78*pitch)):
                if step%2==0:continue
                require(step not in cue['fit_offsets'],'Reused brow fit column')
                u=int(round(cue['raw_brow_center']+side+sign*step+offx))
                center=cue['eye_row']+offy-.402*pitch
                rows.append([u]+[vertical(u,center,.156*pitch,r,'brow') for r in (0,1)])
            group(key+'_brow',rows,len(rows),9,'odd native radial offsets, excludes brow fit columns')
            rows=[];cleaned=[]
            xc=.5*(a[0]+b[0])-sign*.068*width
            excluded=set()
            if 'iris_chords' in diag:
                excluded={int(t[2]) for t in diag['iris_chords'][side][3]}
            for row in range(round(diag['eye_row']-.019*width),round(diag['eye_row']+.064*width)+1):
                if row in excluded:continue
                for dr in (-1,1):
                    u=round(xc)+dr*np.arange(round(width*.155),round(width*.485))
                    vals=[limb(inset(u,row,r)) for r in (0,1)]
                    rows.append([row]+[None if v is None else float(u[0]+dr*v) for v in vals])
                    # The full view is tested again with precisely the same optical method.
                    v=limb(original_pixels(u,row,False))
                    cleaned.append([row,None if v is None else float(u[0]+dr*v),rows[-1][-1]])
            group(key+'_iris',cleaned,len(cleaned),8,'full frontal view, limbal gradient')
            gradient[key+'_iris']=groups[key+'_iris']
            group(key+'_iris',rows,len(rows),8,'same gradient detector on both sides of both images; fit rows excluded')
        paired=groups
        groups=full
        pixels=original_pixels
    issues=[]
    if not head and (verify['issues'] or verify['navigation']!='READY'):issues.append('reopen')
    if head and (not fit['reopened'] or fit['subdivided_intersections']):issues.append('head_reopen')
    if fit['remaining_intersections'] or (not head and read(s/'body/study.json')['attempts'][-1]['overlaps']):issues.append('overlap')
    if not all((p/(n+'.png')).is_file() for n in ['front','profile','oblique','underside']):issues.append('missing_angles')
    if tol<1:issues.append('subpixel_tolerance')
    passed=not issues and all(v['state']=='met' for v in groups.values())
    return dict(sha256=digest,metric='PCK within 3% of reference eye-centre separation; strict per region. Not identity similarity.',
        eye_separation_px=round(ipd,3),tolerance_px=round(tol,4),threshold=.97,
        paired_groups=paired,paired_visible_tests_passed=(not issues and all(v['state']=='met' for v in paired.values())) if paired else None,
        paired_evidence=cue if paired else None,eye_rgb_mae=regions,full_iris_gradient=gradient,
        diagnostics=diag.get('review',[]),issues=issues,groups=groups,all_visible_tests_passed=passed,
        status='manual_angle_review' if passed else 'review_required',global_similarity=None,
        seconds=round(time.perf_counter()-t0,3))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sheet',type=Path,required=True);parser.add_argument('--study',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    a=parser.parse_args()
    result=check(a.sheet,a.study)
    with a.out.open('x',encoding='utf8') as f:json.dump(result,f,ensure_ascii=False,allow_nan=False,indent=2)
    print(result['status'],{k:(v['state'],v['mae_px']) for k,v in result['groups'].items()})
if __name__=='__main__':main()
