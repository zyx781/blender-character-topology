"""Local single-sheet body proposal for three upright views of a standing character."""
import hashlib,json
from pathlib import Path
import cv2
import numpy as np
from sheet_space import require
CHECKPOINT='26f3a19e61304a600dfb82d1001d41d24343b89fc70a33ffc84657e0b0bf2ecf'
JOINTS=['shoulder','elbow','wrist','hip','knee','ankle']
def panels(path):
    raw=path.read_bytes()
    require(raw[:8]==b'\x89PNG\r\n\x1a\n','Use a PNG turnaround sheet')
    img=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_UNCHANGED)
    require(img is not None and img.dtype==np.uint8 and img.ndim==3 and img.shape[2] in (3,4),'Expected an 8-bit RGB or RGBA image')
    if img.shape[2]==4:
        from detect_sheet_face import white_background
        img=white_background(img)
    h,w=img.shape[:2]
    # Exact integer form of the channel-mean and darkest-channel tests.
    ink=np.empty((h,w),bool)
    for row in range(0,h,128):
        b,g,r=cv2.split(img[row:row+128])
        total=cv2.add(b,g,dtype=cv2.CV_16U)
        total=cv2.add(total,r,dtype=cv2.CV_16U)
        ink[row:row+128]=(total<705)|(cv2.min(cv2.min(b,g),r)<218)
    # Hair-thin horizontal guides should not join unrelated figures.
    ink[ink.sum(1)>.76*w]=False
    m=cv2.morphologyEx(ink.astype('uint8'),cv2.MORPH_CLOSE,np.ones((max(3,h//175),max(2,h//400)),'uint8'))
    _,lab,stats,_=cv2.connectedComponentsWithStats(m)
    candidates=[(int(i),*map(int,(x,y,x+ww,y+hh))) for i,(x,y,ww,hh,a) in enumerate(stats)
                if i and hh>.59*h and .102<ww/hh<.72 and a>.048*hh**2]
    candidates.sort(key=lambda row:row[1])
    require(len(candidates)==3,'Expected exactly three separate full-length figures. Found '+str(len(candidates)))
    require(all(a[3]<b[1]+.025*h for a,b in zip(candidates,candidates[1:])),'Silhouettes overlap')
    return img,lab,candidates,hashlib.sha256(raw).hexdigest()

def session(path):
    import onnxruntime as ort
    require(hashlib.sha256(path.read_bytes()).hexdigest()==CHECKPOINT,'Unexpected body checkpoint')
    opt=ort.SessionOptions();opt.intra_op_num_threads=3;opt.inter_op_num_threads=1
    return ort.InferenceSession(str(path),sess_options=opt,providers=['CPUExecutionProvider'])

def pose(img,lab,box,net):
    inst,l,t,r,b=box
    cx,cy=(l+r)*.5,(t+b)*.5
    # Retain the original coordinate transform and avoid walking every background pixel in Python.
    scene=np.full_like(img,255)
    cv2.copyTo(img[t:b,l:r],(lab[t:b,l:r]==inst).astype(np.uint8),scene[t:b,l:r])
    all_preds=[]
    for pad in (1.13,1.24,1.30):
        scale=256/((b-t)*pad)
        M=np.array([[scale,0,96-scale*cx],[0,scale,128-scale*cy]])
        sample=cv2.warpAffine(scene,M,(192,256),borderValue=(255,255,255))
        for rev in [False,True]:
            rgb=(sample[:,::-1] if rev else sample)[:,:,::-1]
            x=((rgb.astype('f')-[123.675,116.28,103.53])/[58.395,57.12,57.375]).transpose(2,0,1)
            a,d=net.run(None,{net.get_inputs()[0].name:x[None].astype('f')})
            px=a[0].argmax(1)*.5;py=d[0].argmax(1)*.5
            if rev:px=191-px
            score=np.minimum(a[0].max(1),d[0].max(1))
            p=np.column_stack(((px-96)/scale+cx,(py-128)/scale+cy,score))
            for j in range(1,17,2):
                if p[j,0]>p[j+1,0]:p[[j,j+1]]=p[[j+1,j]]
            all_preds.append(p)
    return np.array(all_preds)

def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')

def detect(src,model,out,height=175):
    require(140<=height<=211,'Specify nominal height in centimetres (140-211)')
    img,lab,boxes,digest=panels(src)
    h,w=img.shape[:2]
    net=session(model)
    trials=np.stack([pose(img,lab,b,net) for b in boxes])
    require(np.isfinite(trials).all(),'Invalid body predictions')
    p=np.median(trials,axis=1)
    out.mkdir(parents=True,exist_ok=False)
    save(out/'pose.json',dict(sha256=digest,page=[w,h],boxes=boxes,model_sha256=CHECKPOINT,raw=trials.round(4).tolist()))
    if p[:,5:17,2].min()<=.32 and (src.parent/'registration.json').is_file():
        # Keep diagnostic measurements separate. No guessed far arm or overwritten score.
        from sheet_body_evidence import evidence
        review=evidence(img,lab,boxes,net,trials,digest)
        save(out/'body_evidence.json',review)
    require(p[:,5:17,2].min()>.32,'Body keypoint confidence low')
    floor=np.array([b[4]-1 for b in boxes])
    base=int(np.median(floor));skull=round(float(np.median(p[:,17,1])),2)
    H=base-skull
    require(H>.55*h and np.ptp(floor)<.022*H and np.ptp(p[:,17,1])<.038*H,'Shared head and ground rows needed')
    require(all(0<b[2] and b[4]<h and b[1]>0 and b[3]<w for b in boxes),'Possible crop. Leave a clear margin.')
    pairs=p[:,5:17].reshape(3,6,2,3)
    mid=pairs.mean(2)
    ext=np.diff(pairs[:,:,:,0],axis=2)[:,:,0]/2
    require(ext[1,0]<.045*H and min(ext[[0,2],0])>.045*H,'Place the side view in the middle')
    centers=[np.median(mid[0,:,0]),np.median(mid[1,[0,5],0].tolist()+[p[1,18,0]]),np.median(mid[2,:,0])]
    offset=p[1,0,0]-centers[1]
    require(.026*H<abs(offset)<.132*H,'Ambiguous profile')
    notes=[];joints={};obs={};report={};corrections={}
    # Distinguish the visible side arm from the guessed far arm.
    for i,k in enumerate(JOINTS[1:3],1):
        arm=pairs[1,i]
        trust=np.clip((abs(arm[0,2]-arm[1,2])-.045)/.13,0.,1.)
        if trust>0:
            dx=(arm[arm[:,2].argmax(),0]-mid[1,i,0])*trust
            mid[1,i,0]+=dx
            corrections[k+'_visible_arm_dx']=round(float(dx),2)
    # High boots bias the entire foot track up. Use the lowest predicted toe
    # as a common-mode offset, keeping a small sole allowance. No x rescaling.
    gap=base-p[:,20:24,1].max(1)
    if np.all((gap>0)&(gap<.06*H)):
        dy=min(np.clip(np.median(gap)-.009*H,0,.03*H),max(0,base-.04*H-mid[:,5,1].max()))
        mid[:,5,1]+=dy
        corrections['ankle_common_dy']=round(float(dy),2)
    for i,k in enumerate(JOINTS):
        xs=[centers[0]-ext[0,i],mid[1,i,0],centers[2]+ext[2,i]]
        ys=mid[:,i,1]
        err=abs(ext[0,i]-ext[2,i])
        require(err<.022*H and np.ptp(ys)<.028*H,'Views disagree for '+k)
        q=trials[:,:,5+2*i:7+2*i,:2]
        deviations=np.linalg.norm(q-np.median(q,axis=1,keepdims=True),axis=-1)
        spread=deviations.max()
        # One swapped limb must not dictate the median. Require a majority cluster.
        support=(deviations<.027*H).sum(1).min()
        require(support>=4,'Review unstable joint '+k)
        if spread>.019*H or err>.010*H or np.ptp(ys)>.019*H or ext[1,i]>.017*H:
            notes.append(k)
        report[k]=dict(max_deviation_px=round(float(spread),2),min_support=int(support),
                       row_range_px=round(float(np.ptp(ys)),2),width_diff_px=round(float(err),2))
        joints[k]=np.round([*xs,np.median(ys)],2).tolist()
        obs[k]=np.round(np.column_stack([xs,ys]),2).tolist()
    tips=[]
    for panel in (0,2):
        inst=boxes[panel][0]
        for arm in (0,1):
            x,y=pairs[panel,2,arm,:2]
            sign=2*arm-1
            left,right=sorted([round(x-.022*H*sign),round(x+.065*H*sign)])
            yy=round(y)
            mask=lab[yy:yy+round(.15*H),max(left,0):right]==inst
            valid=np.flatnonzero(mask.sum(1)>=max(2,.003*H))
            if len(valid) and .055*H<valid[-1]<.139*H and np.diff(valid,prepend=0).max()<.006*H:
                tips.append(int(yy+valid[-1]))
    lines={}
    if len(tips)>=3 and np.ptp(tips)<.025*H:lines['fingertips']=float(np.median(tips))
    else:notes.append('fingertips')
    marks=dict(version=1,character=src.stem,sha256=digest,page=[w,h],centers=np.round(centers,2).tolist(),
               height_m=height/100,baseline=base,skull=skull,profile='left' if offset<0 else 'right',
               pose='neutral_symmetric',lines=lines,joints=joints,observations=obs,
               body_note='Automatic low A. Median head keypoint approximates skull, shoe bottom as ground. Nominal height only. Paired joints averaged under clothing.')
    save(out/'marks.json',marks)
    save(out/'body_predictions.json',dict(sha256=digest,model_sha256=CHECKPOINT,boxes=boxes,
         warnings=notes,corrections=corrections,fingertips=tips,review=report,raw=trials.round(4).tolist()))
    return marks,notes
