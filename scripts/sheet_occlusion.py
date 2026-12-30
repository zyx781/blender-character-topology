"""Paired frontal evidence from one sheet. No image is mapped onto the mesh."""
import cv2
import numpy as np

def corroborate(pic,reg,panels,cfg,diag=None):
    cue=panels['views'].get('face',{})
    if reg.get('scale')!=1 or 'face_to_registered' not in reg or min(cue.get('eye_peak') or [0])<.79:return
    xy=np.asarray(cue['eyes'])
    if xy.shape!=(2,2):return
    pitch=float(xy[1,0]-xy[0,0]);dx,dy=delta=np.array(reg['face_to_registered'])
    if pitch<64 or cue.get('registration_max_px',100)>.035*pitch:return
    cx,cy=xy.mean(0)
    if abs((cfg['inner'][1]+cfg['lower'][1])/2-(cy+dy))>.09*pitch:return
    if not (pitch<cx<pic.shape[1]-pitch and pitch<cy<pic.shape[0]-pitch):return
    shift=np.rint(delta+reg['views']['front']['registered_to_source']).astype(int)
    # Reject mismatched expressions even when the costume or one eye is shared.
    scores=[];errors={}
    for name,(x,y),wr,hr in [('left',xy[0],.16,.13),('right',xy[1],.16,.13),
                            ('mouth',np.array(cfg['mouth_mid'])-delta,.22,.078)]:
        x,y=round(x),round(y);w,h=round(wr*pitch),round(hr*pitch);pad=max(3,round(.04*pitch))
        template=pic[y-h:y+h,x-w:x+w]
        x+=shift[0];y+=shift[1]
        region=pic[y-h-pad:y+h+pad,x-w-pad:x+w+pad]
        if region.shape[:2]!=(2*h+2*pad,2*w+2*pad) or np.std(template.mean(2))<6:return
        _,score,_,peak=cv2.minMaxLoc(cv2.matchTemplate(region,template,cv2.TM_CCOEFF_NORMED))
        if score<(.85 if name=='mouth' else .78) or np.linalg.norm(np.array(peak)-pad)>.02*pitch:return
        scores.append(round(score,4))
    # Quantify disagreements on both sides before observing a rendered face.
    for k,(l,r,t,b) in {'brow':(.26,.77,-.5,-.27),'eye':(.29,.73,-.21,.14)}.items():
        for side,sign in [('left',-1),('right',1)]:
            i,j=sorted([round(cx+sign*l*pitch),round(cx+sign*r*pitch)])
            u,v=round(cy+t*pitch),round(cy+b*pitch)
            a=pic[u:v,i:j].astype('int16');bgr=pic[u+shift[1]:v+shift[1],i+shift[0]:j+shift[0]]
            if bgr.shape!=a.shape:return
            errors[side+'_'+k]=round(float(np.mean(np.max(abs(a-bgr),2)>24)),4)
    # The reference split is made in native columns. Only even radial offsets train the arc.
    rows=np.arange(round(cy-.59*pitch),round(cy-.265*pitch))
    hits=[];rgb=[];mx=int(np.floor(cx))
    for d in range(round(.17*pitch),round(.86*pitch)):
        if d%2:continue
        pair=pic[rows[:,None],[mx-d,mx+1+d],:3];values=pair.mean(2)
        i,j=values.argmin(0)
        if abs(i-j)>.04*pitch:continue
        if any(min(k,len(rows)-1-k)<2 or v[k]>166 or np.median(v)-v[k]<52
               or (v<170).sum()>.066*pitch for k,v in [(i,values[:,0]),(j,values[:,1])]):continue
        hits.append([d+.5,(rows[i]+rows[j])/2]);rgb.extend([pair[i,0,::-1],pair[j,1,::-1]])
    if len(hits)<.16*pitch:return
    u,z=np.asarray(hits).T
    seg=max(np.split(np.arange(len(u)),np.flatnonzero(np.diff(u)>max(4,.045*pitch))+1),key=len)
    u,z=u[seg],z[seg]
    if not .34*pitch<np.ptp(u)<.65*pitch:return
    coeff=np.polyfit(u,z,2)
    if np.percentile(abs(np.polyval(coeff,u)-z),90)>.028*pitch:return
    newx=np.linspace(u.min(),u.max(),3)
    arc=np.column_stack([mx+.5+newx,np.polyval(coeff,newx)])+delta
    if arc[:,1].max()>=cfg['upper'][1]-.035*pitch:return
    cfg['brow']=arc.round(3).tolist()
    cfg['brow_rgb']=bytes(np.median(rgb,0).astype('uint8')).hex()
    cfg['paired_eyes']=True
    iris_params(pic,cfg,delta,mx+.5,pitch,diag)
    if cfg.get('cap_profile'):
        lateral=outer_turn(pic,cx,cy,pitch,delta,cfg)
        if lateral:
            cfg['outer_prior']=cfg['outer']
            cfg['outer']=lateral[:2]
            cfg['outer_arc']=lateral[2]
    # A patch on each cheek estimates the base skin tint without picking up eyes or hair.
    px=np.vstack([pic[round(cy+pitch*.23):round(cy+pitch*.32),round(cx+pitch*(d-.055)):round(cx+pitch*(d+.055)),2::-1].reshape(-1,3) for d in (-.41,.41)])
    if len(px) and np.max(np.std(px,0))<8 and np.min(np.median(px,0))>130:
        cfg['cheek_rgb']=bytes(np.median(px,0).astype('uint8')).hex()
    return dict(method='same-sheet clean face; even radial columns',samples=len(seg),guide=cfg['brow'],
          raw_brow_center=mx,fit_offsets=(u-.5).astype(int).tolist(),registration_ncc=scores,
          disagreement=errors,eye_pitch=pitch,eye_row=cy,source_sha256=reg['source_sha256'],
          offset=reg['face_to_registered'])

def limb(ray):
    """Subpixel iris/sclera step. Do not require two dark pixels on a thin or lit rim."""
    if ray is None or len(ray)<6:return None
    lum=ray.mean(1)
    diff=lum[2:]-lum[:-2]
    good=np.flatnonzero((lum[2:]>196)&(lum[:-2]<172)&(diff>=60))
    if not len(good):return None
    i=good[diff[good].argmax()]
    j=i+int(lum[i+2]-lum[i+1]>lum[i+1]-lum[i])
    return j+.5

def iris_params(pic,cfg,delta,cx,pitch,diag):
    # Fit a few colour stops on the physical eye cap, including the rim and pupil.
    # No view dependent projection. Both eyes vote. Reserve the equator for edge checking.
    if not cfg.get('iris_bands') or 'iris_anchor' not in cfg:return
    ax,ay=np.array(cfg['iris_anchor'])-delta
    if not diag or len(diag.get('iris_chords',[]))!=2:return
    radius=.5*np.mean([t[2] for t in diag['iris_chords']])
    if radius<11 or not .36*pitch<ax-cx<.61*pitch:return
    stops=[-.74,-.54,-.33,-.16,.27,.39,.56,.7,.84]
    def code(c):return bytes(np.clip(c,0,255).astype('uint8')).hex()
    def sample(rad,z):
        ys=round(ay+z*radius)
        cols=np.rint([cx+side*(ax-cx)+v*radius for side in [-1,1] for v in rad]).astype(int)
        return np.median(pic[ys,cols,2::-1],0)
    pigments=[];rim=[];core=[];ring=[]
    for t in stops:
        f=np.sqrt(1-(t*.92)**2)
        pigments.append(sample(np.r_[-.68,-.6,-.53,.53,.6,.68]*f,t))
        rim.append(sample(np.r_[-.96,-.91,.91,.96]*f,t))
        core.append(sample([-.1,0,.1],t))
        ring.append(sample([-.32,-.27,.27,.32],t))
    if np.linalg.norm(core[3]-core[4])>99 or np.linalg.norm(core[3]-ring[3])<34:return
    if np.ptp(np.mean(pigments,axis=1))<45:return
    # Limiting the stops prevents a single shaded sample from producing an artificial eyelid.
    cfg['cap_profile']=dict(stops=stops,pigments=list(map(code,pigments)),rim=list(map(code,rim)),
                            pupil_ring=list(map(code,ring)),core=list(map(code,core)))

def outer_turn(pic,cx,cy,pitch,delta,cfg):
    # Observe the outer contour below the wing on two exposed faces of the lid.
    # Use only lateral runs below the ink selected for the upper edge, away from the iris.
    radius=cfg['outer'][0]-delta[0]-cx
    radial=np.arange(round(radius-.07*pitch),round(radius+.09*pitch))+.5
    if len(radial)<9:return
    mid=[];lower=[]
    for frac in [-.032,-.023,.038,.048,.058,.067]:
        row=round(cy+frac*pitch)
        edge=[]
        for sign in (-1,1):
            u=np.rint(cx+sign*radial).astype(int)
            ix=np.flatnonzero(pic[row,u].mean(1)<145)
            if len(ix)<2:break
            run=np.split(ix,np.flatnonzero(np.diff(ix)>1)+1)[0]
            if len(run)<2 or run[0]==0 or run[-1]==len(u)-1 or len(run)>.075*pitch:break
            edge.append(np.mean(radial[run]))
        if len(edge)==2 and abs(edge[0]-edge[1])<.025*pitch:
            (mid if frac<0 else lower).append([np.mean(edge),row])
    if len(mid)<2 or len(lower)<2:return
    a,b=np.mean(mid,0);l,h=np.mean(lower,0)
    if not 0<a-l<.075*pitch or abs(radius-a)>.048*pitch:return
    corner=np.array([cx+a,b])+delta
    if abs(corner[1]-cfg['outer'][1])>.046*pitch:return
    curve=np.array([cx+l,h])+delta
    return [*corner.round(3).tolist(),curve.round(3).tolist()]
