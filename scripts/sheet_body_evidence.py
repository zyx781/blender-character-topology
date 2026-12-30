"""Read-only orthographic checks for upright panel sheets with pale sleeves and exposed fingers.
Independent image evidence, never a replacement for the model's raw scores or anatomical guides.
"""
import numpy as np
import cv2
from detect_sheet_body import JOINTS,pose


def digit_groups(img,labels,box,H,mid,threshold):
    idx,l,t,r,b=box
    top=max(t,round(mid-.02*H));end=min(b,round(mid+.119*H))
    if top>=end:return []
    B,G,R=cv2.split(img[top:end,l:r].astype(np.int16))
    # Warm finger interiors. Reject gold trim and desaturated pale fabric.
    skin=((R>197)&(G>179)&(B>175)&(R-G>=threshold)&(R-B>=3)&
          (G-B<10)&(G-B>-7)&(R-G<=36)&(labels[top:end,l:r]==idx))
    size=round(H*.005)|1
    joined=cv2.morphologyEx(skin.astype(np.uint8),cv2.MORPH_CLOSE,np.ones((size,size),'uint8'))
    _,L,stats,centers=cv2.connectedComponentsWithStats(joined)
    groups=[]
    for j,(x,y,w,h,area) in enumerate(stats[1:],1):
        if not (.029*H<w<.115*H and .022*H<h<.079*H and .00047*H*H<area<.004*H*H):continue
        if x+l+w>=r+1 or y==0 or y+h>=end-top:continue
        groups.append([float(centers[j,0]+l),int(top+y),int(top+y+h-1),int(w)])
    return sorted(groups)


def cuff_record(img,g,H,span):
    # Find a short light band with dark boundaries independently of the estimated wrist row.
    x,yt,tip,width=g
    k=round(.0085*H)
    start=yt-round(.065*H)
    if k<3 or start<0:return
    x0=round(x-.5*width*span);x1=round(x+.5*width*span)
    if x0<0 or x1>img.shape[1] or x1-x0<6:return
    rows=img[start:yt,x0:x1].mean((1,2))
    v=np.convolve(rows,np.ones(k)/k,'valid')
    d=round(.012*H)
    if len(v)<=2*d:return
    contrast=v[d:-d]-np.maximum(v[:-2*d],v[2*d:])
    i=int(np.argmax(contrast))+d
    y=start+i+(k-1)/2
    if contrast[i-d]<41 or v[i]<142 or min(v[i-d],v[i+d])>135 or not .035*H<tip-y<.1*H:return
    above=img[max(0,round(y-.039*H)):round(y-.026*H),x0:x1]
    if not above.size or np.mean(above)<162:return
    return [x,y,tip,float(contrast[i-d])]


def sleeve_rows(img,cuff,elbow,H):
    x,y=cuff
    lo=max(0,round(x-.05*H));hi=min(img.shape[1],round(x+.05*H))
    start=max(0,round(elbow-.017*H));end=min(round(y-.023*H),round(elbow+.017*H))
    if end-start<8:return
    B,G,R=cv2.split(img[start:end,lo:hi].astype(np.int16))
    ok=((R>=178)&(R<251)&(B-R>=0)&(B-R<27)&(abs(G-R)<11))
    mask=cv2.morphologyEx(ok.astype('uint8'),cv2.MORPH_CLOSE,np.ones((3,round(.004*H)|1),'uint8'))
    centers=[]
    for row in mask:
        xx=np.flatnonzero(row)
        runs=np.split(xx,np.flatnonzero(np.diff(xx)>1)+1)
        plausible=[p for p in runs if .018*H<len(p)<.068*H and abs(lo+np.mean(p)-x)<.022*H]
        if len(plausible)==1:centers.append(lo+np.mean(plausible[0]))
    if len(centers)<.5*len(mask) or np.percentile(centers,90)-np.percentile(centers,10)>.011*H:return
    return dict(x=round(float(np.median(centers)),2),rows=len(centers),tested=len(mask),y=round(float(elbow),2))


def evidence(img,labels,boxes,net,trials,digest):
    base=np.array([b[4]-1 for b in boxes])
    H=float(np.median(base)-np.median(trials[:,:,17,1]))
    out=dict(sha256=digest,scope='auxiliary observations only; original pose gate unchanged',
             status='review',net_height_px=round(H,2))
    if not H>.55*len(img) or np.ptp(base)>=.022*H or np.ptp(np.median(trials[:,:,17,1],axis=1))>=.038*H:return out
    q=trials.copy()
    # Low-pass before resampling to the network grid, preserving the original input transform.
    idx,l,t,r,b=boxes[2]
    sigma=max(1.,round((b-t)/(2*256)))
    width=4*sigma-1
    crop=np.full_like(img[t:b,l:r],255)
    cv2.copyTo(img[t:b,l:r],(labels[t:b,l:r]==idx).astype(np.uint8),crop)
    smooth=cv2.GaussianBlur(crop,(width,width),sigma)
    retry=pose(smooth,np.ones((b-t,r-l),np.uint8),(1,0,0,r-l,b-t),net)
    retry[:,:,:2]+=[l,t]
    out['back_retest_raw']=retry.round(4).tolist()
    out['back_lowpass_sigma_px']=round(sigma,3)
    out['back_original_min']=round(float(np.median(trials[2,:,5:17,2],axis=0).min()),5)
    if not np.isfinite(retry).all():return out
    out['back_retest_min']=round(float(np.median(retry[:,5:17,2],axis=0).min()),5)
    if out['back_retest_min']<=.32:return out
    q[2]=retry
    p=np.median(q,axis=1)[:,5:17].reshape(3,6,2,3)
    mid=p.mean(axis=2)
    half=np.diff(p[:,:,:,0],axis=2)[:,:,0]/2
    if half[1,0]>=.045*H or min(half[[0,2],0])<=.045*H:return out
    out['joints']={}
    for i,name in enumerate(JOINTS):
        pts=q[:,:,5+2*i:7+2*i,:2]
        dev=np.linalg.norm(pts-np.median(pts,axis=1,keepdims=True),axis=-1)
        support=(dev<.027*H).sum(1).min(1)
        low=p[:,i,:,2].min(1)
        delta=abs(half[0,i]-half[2,i])
        def agree(indices):
            rows=mid[indices,i,1]
            return bool(low[indices].min()>.32 and support[indices].min()>=4 and delta<.022*H and np.ptp(rows)<.028*H)
        out['joints'][name]=dict(centers=mid[:,i,:2].round(2).tolist(),minimum_scores=low.round(5).tolist(),
             widths=half[:,i].round(2).tolist(),support=support.tolist(),front_back=agree([0,2]),
             three_view_consistency=agree([0,1,2]),row_range=round(float(np.ptp(mid[:,i,1])),2))
    if not all(out['joints'][k]['front_back'] for k in ('wrist','elbow','shoulder')):return out
    wrist=float(np.mean(mid[[0,2],2,1]))
    elbow=float(np.mean(mid[[0,2],1,1]))
    if not .09*H> (wrist-elbow)>.027*H:return out
    samples=[]
    for th in (4,5,6):
        f,s,bk=[digit_groups(img,labels,box,H,wrist,th) for box in boxes]
        if [len(f),len(s),len(bk)]!=[2,1,2]:continue
        tips=[g[2] for g in f+s+bk]
        if np.ptp(tips)>.014*H or not .036*H<np.median(tips)-wrist<.10*H:continue
        if any(abs(sign*(pair[h][0]-p[k,2,h,0])-.05*H)>.047*H for k,pair in ((0,f),(2,bk)) for h,sign in enumerate((-1,1))):continue
        for span in (.35,.46):
            c=cuff_record(img,s[0],H,span)
            if c:samples.append(dict(threshold=th,span=span,tips=tips,cuff=np.round(c,3).tolist()))
    out['cuff_trials']=samples
    if len(samples)<4:return out
    xy=np.array([s['cuff'][:2] for s in samples])
    if np.ptp(xy,axis=0).max()>.008*H:return out
    cuff=np.median(xy,axis=0)
    if max(abs(mid[[0,2],2,1]-cuff[1]))>.028*H:return out
    out['side_cuff']=dict(xy=cuff.round(2).tolist(),support=len(samples),front_back_error_px=round(abs(cuff[1]-wrist),2),
         visible_tip_row_px=float(np.median([s['tips'] for s in samples])))
    sleeve=sleeve_rows(img,cuff,elbow,H)
    if not sleeve:return out
    sleeve['vs_pose_dx']=round(float(sleeve['x']-mid[1,1,0]),2)
    sleeve['conflict']=bool(abs(sleeve['vs_pose_dx'])>.027*H)
    out['sleeve_near_elbow']=sleeve
    out['status']='visible_cuff_and_sleeve'
    return out
