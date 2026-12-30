"""Geometry refinements for the symmetric static HM08 study. All mesh coordinates are mm."""
import numpy as np
from fit_landmarks import triangle_safety

def ease(x):
    t=np.clip(x,0.,1.)
    return t*t*(3-2*t)

def jaw_delta(kernel,q,scale,limit,start,rows,ppm):
    # Solve at the actual subdivision stencil. Do not extrapolate the last slope past the ear.
    K=kernel(q)*ease(abs(q[:,0,None])/(9*scale))
    G=limit(np.column_stack([q,K]))[:,3:]
    uv=np.asarray(rows)
    x,y=uv.T
    a=start[:,0]
    i=np.clip(np.searchsorted(a,x)-1,0,len(a)-2)
    f=np.clip((x-a[i])/(a[i+1]-a[i]),0,1)
    design=G[i]*(1-f[:,None])+G[i+1]*f[:,None]
    target=(np.interp(x,*start.T)-y)*1000/ppm
    # Dampen large high-frequency motion where clicks are sparse or a lock crosses the cheek.
    keep=abs(target)<11*scale
    if keep.sum()<20:return None
    A=design[keep];r=target[keep]
    D=np.diff(G,n=2,axis=0)
    R=.035*np.eye(A.shape[1])+.12*D.T@D
    weights=np.ones(len(r))
    for _ in range(3):
        co=np.linalg.solve(A.T@(A*weights[:,None])+R,A.T@(r*weights))
        weights=np.minimum(1,1.3*scale/(1.e-5+abs(A@co-r)))
    delta=K@co
    return delta*min(1,7*scale/max(1e-8,abs(delta).max()))

def smooth_planes(me,p,q,sheet,report,intersections,mandible):
    # Preserve the front aperture and centreline profile exactly; blend depth separately.
    x,y,z=q.T;u=abs(x)
    scale=sheet.height_m/1.75
    inner,top,outer,low=q[[7769,7748,7754,7761]]
    eye=outer[0]-inner[0];span=low[2]-q[474,2]
    if not (16<eye/scale<55 and 21<span/scale<68):
        report['surface']={'status':'review_scale'};return q
    fall=(low[2]-z)/span
    side=(u-inner[0])/eye
    front=ease((q[7614,1]-y)/(1.1*eye))
    # Hold actual one-ring support of the measured lower contour, including mirrored support.
    frozen=set(mandible)
    core=set(mandible)
    for face in me.polygons:
        if not core.isdisjoint(face.vertices):frozen.update(face.vertices)
    fixed=np.zeros(len(q),bool)
    positive=np.array(sorted(frozen))
    fixed[positive]=True
    # Match counterpart by location (the two halves need not have a constant index offset).
    lookup={tuple(t):i for i,t in enumerate(np.round(q/scale,2))}
    for ix in positive:
        j=lookup.get(tuple(np.round(q[ix]*[-1,1,1]/scale,2)))
        if j is not None:fixed[j]=True
    fixed|=(u<.035*eye)|(z>top[2]+.95*eye)|(z<q[474,2]-.3*eye)
    fixed[[11849,11850]]=True
    a,b=np.array([e.vertices[:] for e in me.edges]).T
    i=np.r_[a,b];j=np.r_[b,a]
    den=np.maximum(1,np.bincount(i,minlength=len(q)))[:,None]
    # Reduce abrupt under-eye ledges without dragging the lower lid or mouth corners.
    w=front*ease((side+.30)/.54)*ease((1.66-side)/.5)*ease((fall-.01)/.20)*ease((.92-fall)/.37)
    w[fixed]=0
    if np.sum(w>.13)<8:
        report['surface']={'status':'review_coverage'};return q
    cand=q.copy()
    for _ in range(6):
        n=np.zeros_like(cand);np.add.at(n,i,cand[j])
        cand+=w[:,None]*(n/den-cand)*[.27,.48,.31]
    # Smooth only forehead depth above the aperture. The eye opening, jaw and facial centre are fixed.
    brow=front*ease((z-top[2])/(.28*eye))*ease((top[2]+.95*eye-z)/(.38*eye))
    brow*=ease((1.75-side)/.55)*ease(u/(.36*eye))
    brow[fixed]=0
    for _ in range(7):
        avg=np.bincount(i,cand[j,1],minlength=len(q))/den[:,0]
        cand[:,1]+=.51*brow*(avg-cand[:,1])
    # Modest transverse curvature prior for abnormally flat eyelids, not a measured depth.
    width=outer[0]-inner[0]
    lack=max(0.,.285*width-(outer[1]-inner[1]))
    tilt=min(.17*width,lack)
    mask=front*ease((z-low[2]+.88*eye)/(.87*eye))*ease((top[2]+.99*eye-z)/(.98*eye))*ease((1.72-side)/.54)
    cand[:,1]+=mask*tilt*(ease((side+.19)/1.4)-.31)*ease(u/inner[0])
    # Narrow lateral nostril mass, preserving midline and the convex tip.
    m=ease((z-q[5054,2]+.65*eye)/(.48*eye))*ease((q[5054,2]+.46*eye-z)/(.37*eye))
    cand[:,0]-=x*.21*m*ease((.56*eye-u)/(.33*eye))*front
    # Roll the outer cheek under the orbital rim; keep all measured mandible support vertices.
    edge=ease((u-inner[0]-.46*eye)/(.76*eye))*ease((1.96-side)/.6)
    edge*=ease((fall+.35)/.52)*ease((.93-fall)/.53)*front
    cand[:,0]-=np.sign(x)*.088*eye*edge
    cand[fixed]=q[fixed]
    # Restrict the correction to the face. Mirror only the correction, never force absolute symmetry.
    D=cand-q
    active=np.flatnonzero(np.linalg.norm(D,axis=1)>1.e-8)
    for k in active:
        t=lookup.get(tuple(np.round(q[k]*[-1,1,1]/scale,2)))
        if t is None or fixed[t]:D[k]=0
    def curvature(v):
        avg=np.zeros_like(v);np.add.at(avg,i,v[j]);r=avg/den-v
        return float(np.sqrt(np.average(np.sum(r*r,axis=1),weights=w)))
    old=curvature(q);overlaps=intersections(me,q)
    def angle(v):return round(float(np.degrees(np.arctan2(v[7754,1]-v[7769,1],width))),2)
    report['surface']=dict(status='retained_input',crease_before_mm=old,canthus_before_deg=angle(q))
    for strength in (1.,.75,.48,.25):
        v=q+strength*D
        if np.linalg.norm(v-p,axis=1).max()>17*scale or curvature(v)>=old:continue
        check=triangle_safety(me,p,v)
        if check['min_area_ratio']<.35 or check['max_area_ratio']>2.8 or check['min_normal_dot']<.18:continue
        if intersections(me,v)-overlaps:continue
        report['surface'].update(status='applied',strength=strength,canthus_after_deg=angle(v),
            crease_after_mm=curvature(v),safety=check,peak_change_mm=float(np.linalg.norm(v-q,axis=1).max()))
        return v
    return q
