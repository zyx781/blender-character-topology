"""Orthographic RGBA fallback. Require matched front/back isolated arms and a side hand."""
import cv2,json,hashlib
import numpy as np
from sheet_space import require
from detect_sheet_body import save,JOINTS

def recover(src,out,height):
    data=json.loads((out/'pose.json').read_text('utf8'))
    w,h=data['page'];b=data['boxes']
    raw=src.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==data['sha256'],'Changed PNG')
    im=cv2.imdecode(np.frombuffer(raw,np.uint8),-1)
    require(im.shape==(h,w,4) and (im[:,:,3]<10).mean()>.2,'Require isolated transparent figures')
    A=im[:,:,3]>120
    p=np.median(data['raw'],1)
    require(p[[0,2]][:,[5,6,11,12,13,14,15,16],2].min()>.43,'Insufficient torso or leg evidence')
    base=int(np.median([r[4] for r in b]))-1
    top=float(p[0,17,1]);H=base-top
    require(.6*h<H<h and np.ptp([r[4] for r in b])<.012*H and
            abs(top-p[2,17,1])<.038*H and all(r[2]>0 and r[4]<h for r in b),'Body scale or margins')
    def spans(i,y):
        l=max(0,b[i][1]-3);r=min(w,b[i][3]+3)
        a=np.flatnonzero(np.diff(A[round(y),l:r],prepend=False,append=False)).reshape(-1,2)+l
        return a[a[:,1]-a[:,0]>.001*H]
    def feet(i):
        f=spans(i,base-.018*H)
        require(len(f)==2 and np.all(np.diff(f,axis=1)>.015*H),'Two feet required')
        return f.mean(1)
    f,g=feet(0),feet(2);front=f.mean();back=g.mean()
    require(abs(front-p[0,18,0])<.017*H and abs(back-p[2,18,0])<.017*H,'Body not upright')
    require(abs(p[1,0,0]-p[1,18,0])>.023*H and abs(p[1,5,0]-p[1,6,0])<.08*H,'Unclear middle profile')
    facing=1 if p[1,0,0]<p[1,18,0] else -1
    sy=float(np.median(p[[0,2],5:7,1]))
    require(.13<(sy-top)/H<.24,'Shoulder height')
    def sample(i,sign,y):
        u=spans(i,y)
        if len(u)<2:return
        edge=u[-1] if sign==1 else u[0]
        c=[front,None,back][i]
        return (edge.mean()-c)*sign,edge[1]-edge[0]
    candidates=[]
    step=max(1,round(H/1100))
    for sign in (-1,1):
        series=[]
        for y in range(round(sy+.139*H),round(sy+.247*H),step):
            u=sample(0,sign,y);v=sample(2,-sign,y)
            if u is None or v is None:continue
            if max(abs(np.subtract(u,v)))>.009*H:continue
            radius,width=np.mean([u,v],0)
            if .116*H<radius<.29*H and .011*H<width<.05*H:series.append([y,radius,width])
        if len(series)<.046*H/step:continue
        a=np.array(series)
        for y,r,t in a:
            # Wrist waist sits between a wider forearm and the heel of the palm.
            def part(d,e):
                return a[(a[:,0]-y>d*H)&(a[:,0]-y<e*H)]
            arm,hand,mid=part(-.032,-.018),part(.013,.027),part(-.003,.003)
            if min(len(arm),len(hand))<.008*H/step or len(mid)<3:continue
            thick=np.median(mid[:,2])
            if np.median(arm[:,2])<1.14*thick or np.median(hand[:,2])<1.09*thick:continue
            if not .012*H<thick<.036*H or np.ptp(mid[:,1])>.013*H:continue
            candidates.append((thick,y,sign,r))
    require(candidates,'No front/back matching wrist taper')
    width,wy,sign,wr=min(candidates)
    def tip(i,d):
        for y in range(int(wy),round(wy+.128*H)):
            t=sample(i,d,y)
            if t is None or abs(t[0]-wr)>.056*H:return y-1
        return wy
    tips=[tip(0,sign),tip(2,-sign)]
    require(np.ptp(tips)<.009*H and .052*H<np.mean(tips)-wy<.12*H,'Check finger length')
    ey=.48*sy+.52*wy
    elbows=[sample(k,o,ey) for k,o in [(0,sign),(2,-sign)]]
    require(all(u is not None and .02*H<u[1]<.07*H for u in elbows),'No paired elbows')
    er=np.mean([u[0] for u in elbows])
    require(np.ptp([u[0] for u in elbows])<.009*H,'Elbows disagree')
    sh=np.median([abs(p[i,j,0]-c) for i,c in [(0,front),(2,back)] for j in (5,6)])
    require(sh<er<wr and abs(er-(sh+wr)/2)<.032*H,'Unstable arm chain')
    def leading(y):
        v=spans(1,y)
        require(len(v)>0,'No side edge')
        return v[0,0] if facing==1 else v[-1,1]
    # Locate separated glove fingers before using the wrist-height contour.
    fingers=[leading(y) for y in range(round(wy+.06*H),int(np.mean(tips)),step) if len(spans(1,y))>=3]
    require(len(fingers)>=4 and .008*H<(leading(wy)-np.median(fingers))*facing<.08*H,'Side glove evidence missing')
    side_w=leading(wy)+facing*.55*width
    side_sh=np.median([p[1,18,0],p[1,6,0],p[1,5,0]])
    side_el=side_sh*.55+side_w*.45
    ky=np.median(p[:,13:15,1]);ay=np.median(p[:,15:17,1]);hy=np.median(p[:,11:13,1])
    def lower(i,y,guess):
        a=spans(i,y)
        a=a[(np.diff(a,axis=1).ravel()>.018*H)&(np.diff(a,axis=1).ravel()<.11*H)]
        require(len(a)>0,'No unambiguous lower limb')
        x=a.mean(1)
        best=x[np.argmin(abs(x-guess))]
        require(abs(best-guess)<.035*H,'Check leg registration')
        return best
    side_ank=lower(1,ay,p[1,15:17,0].mean())
    side_knee=lower(1,ky,p[1,13:15,0].mean())
    side=(side_sh+side_ank)/2
    # A skirt can merge with the outer thigh. Only use inner edges, plus side diameter.
    inner=[]
    for i,c in [(0,front),(2,back)]:
        seg=spans(i,ky)
        ends=seg[np.diff(seg,axis=1).ravel()>.026*H].ravel()
        require(len(ends)>=4 and ends.min()<c<ends.max(),'Inner knee edges missing')
        gap=min(ends[ends>c])-max(ends[ends<c])
        require(0<gap<.09*H,'Check inner leg clearance')
        inner.append(gap/2)
    sidewidth=min(spans(1,ky),key=lambda span:abs(span.mean()-side_knee))
    kr=np.mean(inner)+.5*np.ptp(sidewidth)
    require(abs(kr-np.median(np.ptp(p[[0,2],13:15,0],axis=1))/2)<.024*H,'Knees disagree')
    ar=np.mean([np.ptp(f),np.ptp(g)])/2
    hr=np.median([abs(p[i,j,0]-c) for i,c in [(0,front),(2,back)] for j in (11,12)])
    joints={k:np.round([front-r,x,back+r,y],2).tolist() for k,r,x,y in zip(JOINTS,
        (sh,er,wr,hr,kr,ar),(side_sh,side_el,side_w,p[1,11:13,0].mean(),side_knee,side_ank),
        (sy,ey,wy,hy,ky,ay))}
    shoe=0
    # Elevated heel separated from the forefoot by visible background.
    low=spans(1,base-.014*H)
    if len(low)==2 and low[1,0]-low[0,1]>.018*H and base-ay>.068*H:
        shoe=round(min(base-ay-.054*H,.044*H),2)
        require(shoe>0,'Footwear estimate')
    marks=dict(footwear_px=shoe,version=1,character=src.stem,sha256=data['sha256'],page=[w,h],centers=np.round([front,side,back],2).tolist(),
        height_m=height/100,baseline=base,skull=round(top,2),profile='left' if facing==1 else 'right',
        pose='neutral_symmetric',lines=dict(fingertips=float(np.mean(tips))),joints=joints,
        body_note='Estimated symmetric low A, shoe ground. Occlusion recovery from matched silhouettes. Elbow depth interpolated. Review hips, ankles, wrist depth, cranial top.',
        occlusion_mode='paired_alpha')
    notes=['shoulder','elbow','hip','wrist_depth','heels','skull']
    if shoe and .98<sh/hr<1.76 and .063<sh/H<.105:
        marks['body_shape']='adult_f'
        notes.append('template_choice')
    save(out/'body_predictions.json',dict(method='paired_alpha',warnings=notes,visible_front='left' if sign<0 else 'right',
        shoe_estimate_px=shoe,tips=tips,wrist_width=float(width),finger_rows=len(fingers),side_hand_edge=int(leading(wy)),
        raw_wrist_y=p[:,9:11,1].round(2).tolist(),occluded_arm='mirrored',side_elbow='interpolated'))
    save(out/'marks.json',marks)
    return marks,notes
