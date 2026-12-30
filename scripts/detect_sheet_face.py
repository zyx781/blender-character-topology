"""Propose HM08 guides from a calibrated horizontal anime sheet. CPU, local weights only."""
import argparse,hashlib,json,sys,time
from pathlib import Path
import numpy as np
from sheet_space import Sheet,require
WEIGHTS='e71271376406a743c01528a0460637fcc06e72aeeea583f85007cc72dc8b7a4a'
def dump(path,data):
    path.write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')

def white_background(raw):
    """Composite transparent sheets in strips to bound temporary memory."""
    if raw.shape[2]==3:return raw
    out=np.empty((*raw.shape[:2],3),np.uint8)
    for i in range(0,len(raw),96):
        block=raw[i:i+96]
        alpha=block[:,:,3:].astype(np.float32)/255.
        out[i:i+96]=np.rint(alpha*block[:,:,:3]+255*(1-alpha))
    return out

def predict(image,sheet,model):
    require(model.suffix=='.safetensors' and hashlib.sha256(model.read_bytes()).hexdigest()==WEIGHTS,
            'Expected the verified hysts HRNetV2 safetensors checkpoint')
    from anime_face_detector._landmark import load_landmark_model
    import torch
    torch.set_num_threads(4)
    h=sheet.ppm*sheet.height_m*.12
    x,y=sheet.project('front',[0,0,1000*sheet.height_m*(1-.12*.6)])
    require(h>=68,'Too few pixels for a reliable eye study')
    boxes=np.array([[x-h*s*.5,y-h*s*.5,x+h*s*.5,y+h*s*.5] for s in (.71,.83,.96)])
    m=load_landmark_model(str(model))
    raw=m.detect(image,boxes,flip_test=True)
    require(raw.shape==(3,28,3) and np.isfinite(raw).all(),'No stable landmark output')
    pts=np.median(raw,axis=0)
    drift=np.ptp(raw[:,:,:2],axis=0).max(1)
    return pts,drift,h

def front(im,sheet,pts,drift,h,review):
    # Indices are image-left and image-right, ordered from inner canthus to temple.
    pairs=[[13,12,11,15,7,6,5],[17,18,19,21,8,9,10]]
    p=pts[:,:2];a=pts[:,2]
    mid=sheet.origin['front'][0]
    require(abs(p[2,0]-mid)<.075*h and abs(p[23,0]-mid)<.075*h,'Off-centre face or incorrect sheet registration')
    require(min(a[2],a[23],a[24],a[26])>.28 and np.median(a)>.48,'Face score too low')
    require(p[11,0]<p[13,0]<mid<p[17,0]<p[19,0] and p[23,1]<p[25,1]<p[2,1],'Inconsistent facial landmark order')
    reliability=a-np.minimum(.6,drift/(h*.12))
    def select(idx):
        return int(np.argmax([np.mean(reliability[np.array(row)[idx]]) for row in pairs]))
    # A stable response on a bang can still be the wrong eyelid. Compare exposed eye area.
    evidence=[]
    for ix,up,ox,lo,*rest in pairs:
        left,rightx=sorted((round(p[ix,0]),round(p[ox,0])))
        roi=im[round(p[up,1])+1:round(p[lo,1]),left:rightx]
        if not roi.size:
            evidence.append(-2.)
            continue
        lum=roi.mean(axis=2)
        evidence.append(float(np.mean(reliability[[ix,up,ox,lo]])+.38*((lum>177).mean()-(lum<78).mean())))
    e=int(np.argmax(evidence));b=select(slice(4,None))
    require(evidence[e]>.35,'No visible eye aperture')
    if abs(evidence[0]-evidence[1])>.085:review.append('eyes')
    eye=pairs[e][:4];brow=pairs[b][4:]
    require(min(a[eye])>.4 and max(drift[eye])<.068*h,'Eye landmarks unstable. Review manually.')
    def right(i):
        x,y=p[i]
        return np.array([mid+abs(x-mid),y])
    inner,upper,outer,lower=[right(i) for i in eye]
    span=outer[0]-inner[0];opening=lower[1]-upper[1]
    require(.086*h<span<.26*h and .021*h<opening<.17*h,'Check eye aperture, scale or closed eyes')
    if abs(p[brow[-1],1]-p[brow[1],1])>.021*h:review.append('brow')
    if max(drift[sum([r[4:] for r in pairs],[])])>.035*h or min(a[brow])<.6:review.append('brow')
    if max(drift[eye])>.018*h or abs(p[12,1]-p[18,1])>.023*h:review.append('eyes')
    # Brow tail may intersect hair. Preserve the original prediction in the report.
    arch=np.array([right(i) for i in brow])
    if not np.all(np.diff(arch[:,0])>0) or arch[:,1].max()>=upper[1]-.01*h:
        review.append('brow')
        if not np.all(np.diff(arch[:,0])>0):arch[:,0]=np.linspace(inner[0]-.016*h,outer[0]+.01*h,3)
        arch[:,1]=np.minimum(arch[:,1],upper[1]-.017*h)
    mouth_mid=[mid,float(.5*(p[25,1]+p[27,1]))]
    mouth=[mid+(p[26,0]-p[24,0])*.5,float((p[24,1]+p[26,1])*.5)]
    require(mouth[0]-mid>.038*h and mouth_mid[1]-lower[1]>.08*h,'Mouth position uncertain')
    if abs(p[27,1]-p[25,1])>.024*h:review.append('mouth')
    gray=im[:min(len(im),round(p[2,1]+.10*h)),:min(im.shape[1],round(mid+.4*h)+3)].mean(axis=2)
    # Maximal local dark edge below the predicted chin. Avoid collar and neck.
    ys=np.arange(round(p[2,1]-.013*h),round(p[2,1]+.049*h)+1)
    strip=np.median(gray[ys,round(mid-.027*h):round(mid+.027*h)+1],axis=1)
    candidates=np.where(strip<min(162,strip.max()-30))[0]
    chin=ys[int(candidates[0])+int(np.argmin(strip[candidates[0]:candidates[0]+max(2,round(h*.03))]))]+.5 if len(candidates) else p[2,1]+.5
    if not len(candidates):review.append('chin-line')
    jaw=[]
    for y in [mouth_mid[1]-.015*h,mouth_mid[1]+(chin-mouth_mid[1])*.25]:
        k=round(y)
        # Search from the mouth outward and find the first ink contour.
        bounds=[]
        for sign in (-1,1):
            offsets=np.arange(int(.12*h),int(.34*h))
            col=gray[k, np.rint(mid+sign*offsets).astype(int)]
            dark=np.where((col<145)&(col<np.median(col[:3])-32))[0]
            if len(dark):bounds.append(offsets[dark[0]])
        if len(bounds)<2 or np.ptp(bounds)>.038*h:review.append('jaw')
        if not bounds:raise ValueError('No visible mandibular edge')
        jaw.append([mid+np.mean(bounds),y])
    if abs((jaw[0][0]-mid)-(abs(p[3,0]-p[1,0])*.5))>.022*h:review.append('jaw')
    require(jaw[0][0]>jaw[1][0]>mid,'Jaw edge occluded or reversed')
    def patch(i,delta=0):
        x,y=np.round(p[i]).astype(int)
        return im[y-1+delta:y+2+delta,x-1:x+2,::-1].reshape(-1,3)
    x,y=np.mean(p[[eye[1],eye[3]]],axis=0)
    # Pick iris hue within the eye, rejecting skin, black outline and white glints.
    r=max(1,round(opening*.36))
    iris=im[round(y)-r:round(y)+r+1,round(x)-r:round(x)+r+1,::-1].reshape(-1,3).astype(float)
    sat=np.ptp(iris,1);lum=iris.mean(1)
    ids=(lum>40)&(lum<188)&(sat>12)
    if ids.sum()<3:
        review.append('iris-color')
        ids=(lum>35)&(lum<190)
    rgb=np.median(iris[ids],axis=0) if ids.any() else np.array([97,91,107])
    def code(row):return bytes(np.clip(row,0,255).astype(np.uint8)).hex()
    browpixels=np.concatenate([patch(i) for i in brow])
    shade=np.percentile(browpixels,23,axis=0)
    if shade.mean()>140:review.append('brow-color')
    dia=np.clip(opening*1.13,span*.345,span*.50)*1000/sheet.ppm
    require(4<dia<26,'Iris scale needs review')
    result=dict(inner=inner,outer=outer,upper=upper,lower=lower,brow=arch,jaw=jaw,
                mouth_mid=mouth_mid,mouth=mouth,iris_rgb=code(rgb),iris_mm=float(dia),brow_rgb=code(shade))
    return result,dict(eye_evidence=evidence,eye_side=['image-left','image-right'][e],brow_side=['image-left','image-right'][b],
                       eye_row=float(np.mean(p[[12,15,18,21],1])),chin_row=float(chin))

def profile(im,sheet,front,diag,h,review,alpha=None):
    # Scan from the background toward the face. Reject hair with a warm-skin test.
    eye=diag['eye_row'];height=diag['chin_row']-eye
    axis=sheet.origin['side'][0];sign=sheet.axes['side'][1]
    require(.28*h<height<.62*h,'Eye to chin too short/long')
    U=np.rint(axis+sign*np.arange(-.82*h,.09*h)).astype(int)
    require(U.min()>=0 and U.max()<im.shape[1],'Side panel clipped')
    rows=[]
    for y in range(round(eye+.17*height),round(eye+.964*height)):
        line=im[y,U,::-1].astype(float)
        if alpha is not None:
            ids=np.flatnonzero(alpha[y,U]>120)
            if len(ids):
                k=ids[0]
                patch=line[k+max(1,round(.01*h)):k+round(.048*h)]
                if k>=4 and len(patch)>3:
                    r0,g0,b0=np.median(patch,axis=0)
                    if r0>b0+9 and g0>120 and r0>160 and g0>b0-12:
                        rows.append([y+.5,U[k]+.5,float(patch.mean()),float(line[k].mean())])
            continue
        r,g,b=line.T
        skin=(r-b>13)&(r>153)&(g>98)&(r>=g+3)
        # At least four contiguous skin samples behind the outline.
        width=max(3,round(h*.031))
        start=np.flatnonzero(np.convolve(skin.astype(int),np.ones(width),'valid')>=width)
        if not len(start):continue
        j=int(start[0])
        if j<6 or j>len(U)-width-2:continue
        lum=line.mean(1)
        k=j-1
        while k>j-round(.048*h) and lum[k-1]<lum[k] and k>0:k-=1
        k=int(np.argmin(lum[max(0,k):j+1])+max(0,k))
        if lum[k]>190 or np.median(lum[max(0,k-6):k])<165:continue
        dark=lum[k+round(.027*h):k+round(.101*h)]
        if len(dark)<2:continue
        rows.append([y+.5,U[k]+.5,float(np.mean(dark)),float(lum[k])])
    require(len(rows)>.51*height,'No reliable side contour. Check facing, background, skin or hair.')
    rows=np.array(rows)
    # A silhouette can jump onto the collar or neck. Log discontinuities before measuring.
    jumps=np.flatnonzero(np.abs(np.diff(rows[:,1]))>np.maximum(.067*h,2.6*np.diff(rows[:,0])))
    if len(jumps):
        spans=np.split(rows,jumps+1)
        keep=max(spans,key=len)
        diag['edge_breaks']=[float(rows[k,0]) for k in jumps]
        review.append('side-break')
        rows=keep
        require(len(rows)>.50*height,'Disconnected profile edge')
    def part(start,end):
        sub=rows[(rows[:,0]>=eye+height*start)&(rows[:,0]<=eye+height*end)]
        require(len(sub)>=2,'Broken side contour')
        return sub
    noses=part(.205,.419)
    tip=noses[np.argmin(noses[:,1]*sign+abs(noses[:,0]-eye-height*.31)*.12)]
    near=part(.48,.703)
    cost=near[:,2]+abs(near[:,0]-(front['mouth_mid'][1]-.044*height))*2.55
    lip=near[np.argmin(cost)]
    if np.median(near[:,2])-lip[2]<12:review.append('lip')
    if alpha is not None:
        # An alpha silhouette can step sharply at the lip seam. Use depth
        # from the same scanline as the front seam instead of mixing two rows.
        locked=near[np.argmin(abs(near[:,0]-front['mouth_mid'][1]))]
        if abs(locked[0]-front['mouth_mid'][1])<=1 and abs(lip[0]-locked[0])<.035*height:
            diag['contrast_lip_xy']=[float(lip[1]),float(lip[0])]
            lip=locked
    chins=part(.794,.906)
    chin=chins[np.argmin(abs(chins[:,0]-eye-.857*height)+abs(chins[:,1]-np.median(chins[:,1])))]
    require((lip[1]-tip[1])*sign>.022*h and (chin[1]-tip[1])*sign>.042*h,'Nose/chin depth inconsistent')
    require(abs(lip[0]-front['mouth_mid'][1])<.061*h,'Side mouth disagrees with front')
    xy=lambda r:[r[1],r[0]]
    guides=[tip,lip,chin]
    check=[xy(row) for row in rows if min(abs(row[0]-v[0]) for v in guides)>1.05]
    diag.update(profile_rows=len(rows),profile_edge=rows[:,:2][:,::-1].round(2).tolist())
    return dict(nose=xy(tip),lip=xy(lip),chin=xy(chin),profile_check=check)

def trace_jaw(im,sheet,face,diag,h,review):
    """Find narrow, contrasting skin-to-neck seams on both sides, in native pixels."""
    cx=sheet.origin['front'][0];bottom=diag['chin_row']
    span=bottom-diag['eye_row']
    rows=[]
    step=max(1,round(span/174))
    last=bottom;last_x=0
    for x in range(0,round(.66*span),step):
        reach=max(4,round(.018*span))+2*(x-last_x)
        Y=np.arange(round(last-reach),round(last+max(3,.017*span))+1)
        if Y.min()<6 or Y.max()+6>=len(im):break
        ys=[]
        for sign in [-1,1]:
            k=round(cx+sign*x)
            strip=im[:round(bottom+span*.12),k-1:k+2].mean((1,2))
            stride=max(2,round(.022*span))
            if min(Y)<stride or max(Y)+stride>=len(strip):break
            # Require light skin on the upper side. Reject broad locks and flat shade.
            score=.68*strip[Y-stride]+.32*strip[Y+stride]-strip[Y]-.9*abs(Y-last)
            score[(strip[Y-stride]<180)|(strip[Y]>181)]=-1
            best=score.argmax()
            if score[best]>30:ys.append(float(Y[best]))
        if len(ys)==2 and abs(ys[0]-ys[1])<.026*span:
            y=sum(ys)/2
            if y>last+.014*span:continue
            rows.append([float(x),y]);last=y;last_x=x
        if x-last_x>.048*span:break
    if len(rows)<48 or last_x<.54*span or not .27*span<bottom-last<.65*span:
        review.append('jaw-arc');return
    # Keep one column out of three away from the curve fit.
    face['jaw_arc']=sorted(rows[::3]+rows[2::3])
    diag['jaw_check']=rows[1::3]
    diag['jaw_span_px']=last_x

def trace_lash(im,pts,face,diag):
    # Alternating columns are left unused for a separate rendered-curve comparison.
    traces=[]
    fit=[]
    for inner,outer in [(13,11),(17,19)]:
        a,b=pts[[inner,outer],:2]
        width=abs(b[0]-a[0])
        if width<40:return
        trace=[];used=[]
        for dx in range(round(.08*width),round(.98*width),3):
            u=round(a[0])+dx*(1 if b[0]>a[0] else -1)
            t=(u-a[0])/(b[0]-a[0])
            y=(1-t)*a[1]+t*b[1]
            band=np.arange(round(y-.39*width),round(y+.04*width))
            if not (0<=u<im.shape[1] and band.min()>=0 and band.max()<len(im)):return
            col=im[band,u,:3].mean(1)
            used.append(u)
            dark=np.where(col<120)[0]
            if not len(dark):continue
            for run in np.split(dark,np.flatnonzero(np.diff(dark)>1)+1):
                if len(run)>=max(2,.03*width) and run[0]>0:
                    trace.append([float(t),float(band[run[0]])]);break
        if len(trace)<max(9,.72*len(used)) or trace[-1][0]-trace[0][0]<.65:return
        fit.append(used)
        traces.append(np.interp(np.linspace(.12,.96,22),*np.array(trace).T))
    if np.median(abs(traces[0]-traces[1]))>.055*width:return
    averaged=np.mean(np.array(traces),0)
    if np.ptp(averaged)>.46*width:return
    smoothed=np.convolve(np.pad(averaged,1,mode='edge'),[.16,.68,.16],'valid')
    face['lash_edge']=np.column_stack((np.linspace(.12,.96,22),smoothed)).tolist()
    diag['lash_samples']=len(smoothed)
    diag['lash_fit_columns']=fit

def trace_lower(im,pts,face,diag):
    # Fit fine lower ink separately. Hold out two of three source columns.
    arcs=[];columns=[]
    for inner,outer,low in [(13,11,15),(17,19,21)]:
        a,b=pts[[inner,outer],:2];width=abs(a[0]-b[0])
        if width<42:return
        y=pts[low,1]
        band=np.arange(round(y-.13*width),round(y+.13*width)+1)
        if band.min()<0 or band.max()>=len(im):return
        used=[];trace=[]
        for dx in range(round(.20*width),round(.84*width),3):
            x=round(a[0])+dx*(1 if b[0]>a[0] else -1)
            if x<0 or x>=im.shape[1]:return
            used.append(x);gray=im[band,x,:3].mean(1)
            ids=np.flatnonzero(gray<160)
            if not len(ids):continue
            j=ids[-1]
            if j==len(gray)-1 or max(gray[j+1:])-gray[j]<15:continue
            trace.append([(x-a[0])/(b[0]-a[0]),float(band[j])])
        if len(trace)<.72*len(used) or len(trace)<8 or trace[-1][0]-trace[0][0]<.42:return
        columns.append(used)
        arcs.append(np.interp(np.linspace(.22,.78,9),*np.array(trace).T))
    if np.max(abs(arcs[0]-arcs[1]))>.07*width:return
    values=np.mean(arcs,axis=0)
    if np.ptp(values)>.13*width:return
    face['lower_edge']=np.column_stack((np.linspace(.22,.78,9),values)).tolist()
    diag['lower_fit_columns']=columns

def clean(data):
    if isinstance(data,dict):return {k:clean(v) for k,v in data.items()}
    if isinstance(data,(list,np.ndarray)):return [clean(v) for v in data]
    if isinstance(data,(float,np.floating)):return round(float(data),3)
    return data

def make_page(src,out,body,face,diag):
    from base64 import b64encode
    template=(Path(__file__).resolve().parents[1]/'assets'/'review-sheet-face.html').read_text('utf8')
    data=dict(face=face,check=diag['review'],centers=body['centers'],skull=body['skull'],
              eye=diag['eye_row'],chin=diag['chin_row'],width=body['page'][0],height=body['page'][1],
              eyeSide=diag['eye_side'],browSide=diag['brow_side'],raw=diag['raw_points'])
    payload=json.dumps(data,ensure_ascii=False,allow_nan=False).replace('<','\\u003c')
    page=template.replace('__IMAGE__',b64encode(src.read_bytes()).decode('ascii')).replace('__GUIDES__',payload)
    (out/'review.html').write_text(page,encoding='utf8')

def detect(sheet_path,marks_path,model,out,refine_axis=False):
    import cv2
    start=time.monotonic()
    data=json.loads(marks_path.read_text('utf-8-sig'))
    sheet=Sheet(data,sheet_path)
    require(data.get('sha256','').lower()==sheet.digest,'Body sheet checksum mismatch')
    require(max(abs(sheet.roll[v]) for v in ('front','side'))<.002,'Upright front and side panels required')
    raw=cv2.imdecode(np.fromfile(sheet_path,dtype=np.uint8),cv2.IMREAD_UNCHANGED)
    require(raw is not None and raw.dtype==np.uint8 and raw.ndim==3 and raw.shape[:2]==(sheet.h,sheet.w),'Need original 8-bit colour sheet')
    alpha=raw[:,:,3].copy() if raw.shape[2]==4 and data.get('occlusion_mode')=='paired_alpha' else None
    if raw.shape[2]==4:raw=white_background(raw)
    require(raw.shape[2]==3,'Need RGB or RGBA')
    pts,drift,h=predict(raw,sheet,model)
    review=[]
    axis_delta=0.
    if refine_axis:
        # A few pixels of pose error doubles on the mirrored eye.
        xs=pts[:,0]
        cue=np.array([xs[2],xs[23],(xs[24]+xs[26])/2,(xs[13]+xs[17])/2,(xs[11]+xs[19])/2])
        axis_delta=round(float(np.median(cue)-data['centers'][0]),3)
        require(abs(axis_delta)<.07*h and np.median(abs(cue-np.median(cue)))<.024*h,'Head off body axis or tilted')
        if abs(axis_delta)>.025*h:review.append('axis')
        data['centers'][0]=round(data['centers'][0]+axis_delta,3)
        for k,line in data['joints'].items():
            line[0]=round(line[0]+axis_delta,3)
            if k in data.get('observations',{}):
                data['observations'][k][0][0]=line[0]
        sheet=Sheet(data,sheet_path)
    face,diag=front(raw,sheet,pts,drift,h,review)
    diag['front_axis_shift_px']=axis_delta
    if refine_axis:face['refine_lids']=True
    face.update(profile(raw,sheet,face,diag,h,review,alpha))
    if data.get('body_shape')=='adult_f':
        data['side_tip']=face['nose']
        if alpha is not None:trace_jaw(raw,sheet,face,diag,h,review)
        # Inspect both eyes separately in source pixels. Only suggest a four-ray
        # highlight for warm irises with a bright core and gold lower rim.
        evidence=[]
        for i,j,k,l in [(11,13,12,15),(17,19,18,21)]:
            left,right=sorted([pts[i,0],pts[j,0]])
            t,b=pts[k,1],pts[l,1]
            def band(lo,hi,fr,to):
                return raw[round(t+lo*(b-t)):round(t+hi*(b-t)),round(left+fr*(right-left)):round(left+to*(right-left)),::-1].astype(float)
            red,green,blue=band(.65,.96,.26,.74).transpose(2,0,1)
            core=band(.4,.65,.35,.65)
            evidence.append([float(((red>195)&(green>145)&(red-blue>53)).mean()),float((core.min(2)>178).mean())])
        diag['amber_and_glint']=evidence
        if min(pts[[14,16,20,22],2])>.6 and max(drift[[14,16,20,22]])<.04*h:
            # Pair both lower-lid slopes, away from the innermost tear duct.
            face['lid_rows']=[float(np.median(pts[ix,1])) for ix in ([16,20],[14,22])]
        if min(row[0] for row in evidence)>.055 and min(row[1] for row in evidence)>.095:
            face.update(amber_star=True,lash_rgb='683639',brow_rgb='92575d')
            # Estimate dark limbus chords away from the equator. Correct for
            # off-centre sampling and soft antialiasing at the cap border.
            diam=[]
            for i,j,sign in [(11,13,-1),(17,19,1)]:
                w=pts[j,0]-pts[i,0]
                cx=(pts[i,0]+pts[j,0])/2-sign*.064*w
                for delta in [-.06,-.045,-.03,.08,.09,.11]:
                    v=round(diag['eye_row']+w*delta)
                    ends=[]
                    for dr in (-1,1):
                        ix=round(cx)+dr*np.arange(round(.19*w),round(.38*w))
                        b,g,r=raw[v,ix,:3].T
                        edge=np.where((r<155)&(g<128))[0]
                        if len(edge)>=2:
                            run=max(np.split(edge,np.flatnonzero(np.diff(edge)>1)+1),key=len)
                            if 2<=len(run)<.67*len(ix):ends.append(int(ix[run[-1]]))
                    if len(ends)==2:
                        diam.append(float(np.hypot(ends[1]-ends[0]+1,2*delta*w*.9)))
            if len(diam)>=7 and np.std(diam)<.08*np.median(diam):
                diag['iris_chord_diameters_px']=diam
                face['iris_mm']=float(np.clip(np.mean(diam)*1.04*1000/sheet.ppm,5,25))
            else:review.append('iris-width')
            review.append('iris-art')
    if refine_axis and min(pts[[11,12,13,15,17,18,19,21],2])>.42:
        face['surface_refine']=True
        if 'eyes' not in review:
            trace_lash(raw,pts,face,diag)
            trace_lower(raw,pts,face,diag)
            if not face.get('amber_star'):
                from sheet_iris import measure
                measure(raw,pts,sheet,face,diag)
        if 'jaw_arc' not in face and 'jaw' not in review and h>=220:
            trace_jaw(raw,sheet,face,diag,h,review)
    elif face.get('amber_star'):
        trace_lash(raw,pts,face,diag)
    review=sorted(set(review))
    face.update(auto_depth=True,sheet_sha256=sheet.digest,note='HRNetV2 近正脸候选，侧面轮廓单独测量。眼睛与眉毛分别选择稳定侧后镜像，虹膜尺寸为估计。关注 '+(', '.join(review) or '发丝和眼角边界'))
    data.setdefault('lines',{}).update(eye=round(diag['eye_row'],3),chin=round(diag['chin_row'],3))
    diag.update(review=review,raw_points=pts,spread_px=drift,model_sha256=WEIGHTS,elapsed=time.monotonic()-start)
    out.mkdir(parents=True,exist_ok=False)
    dump(out/'diagnostics.json',clean(diag));dump(out/'face.json',clean(face));dump(out/'body.json',data)
    make_page(sheet_path,out,data,clean(face),clean(diag))
    return clean(face),clean(diag)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('sheet','marks','model','out'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args()
    face,diag=detect(a.sheet,a.marks,a.model,a.out)
    print(diag['review'],diag['elapsed'])
