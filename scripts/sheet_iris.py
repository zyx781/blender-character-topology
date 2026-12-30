"""Symmetric iris chromatic bands from two exposed eyes. No screen projection or face texture."""
import numpy as np

def measure(im,pts,sheet,face,diag):
    bands=[];pupils=[];data=[]
    for i,j,up,lo in [(11,13,12,15),(17,19,18,21)]:
        w=pts[j,0]-pts[i,0]
        if w<33:return
        cx=(pts[j,0]+pts[i,0])/2
        y0=pts[up,1];y1=pts[lo,1]
        if y1-y0<15:return
        cy=(y0+y1)/2
        # Keep the equatorial rows free for a later width check.
        spans=[]
        for pct in (-.13,-.105,-.075,.10,.125,.15):
            y=round(cy+w*pct)
            if y<0 or y>=len(im):return
            pair=[]
            for s in (-1,1):
                ix=round(cx)+s*np.arange(round(.14*w),round(.48*w))
                if min(ix)<0 or max(ix)>=im.shape[1]:return
                val=im[y,ix,:3].astype(float).mean(1)
                step=max(2,round(w*.045))
                if len(ix)<2*step+1:return
                d=val[step:]-val[:-step]
                good=np.flatnonzero((val[step:]>187)&(val[:-step]<159)&(d>40))
                if not len(good):break
                h=good[np.argmax(d[good])]
                pair.append((ix[h]+ix[h+step])*.5)
            if len(pair)==2:
                spans.append([np.mean(pair),np.hypot(pair[1]-pair[0],1.78*pct*w),y])
        if len(spans)<4:return
        a=np.array(spans);center,dia=np.median(a[:,:2],axis=0)
        if not (.35*w<dia<.81*w and abs(center-cx)<.12*w and np.std(a[:,1])<.082*dia and np.std(a[:,0])<.06*dia):return
        def rgb(x0,x1,t):
            y=round(y0+t*(y1-y0));r=dia*.5
            idx=round(center)+np.arange(round(x0*r),round(x1*r)+1)
            if min(idx)<0 or max(idx)>=im.shape[1] or y<1 or y+2>=len(im):raise ValueError('Clipped iris')
            return im[y-1:y+2,idx,2::-1].reshape(-1,3)
        def band(t):
            a=np.vstack([rgb(-.73,-.43,t),rgb(.43,.73,t)])
            return np.median(a,axis=0)
        bands.append(np.array([band(t) for t in [.23,.40,.58,.76,.86]]))
        pupils.append(np.median(rgb(-.13,.13,.54),0))
        data.append([float(center),float(cy),float(dia),np.asarray(spans).tolist()])
    if abs(data[0][2]-data[1][2])>.09*np.mean([r[2] for r in data]):return
    if np.max(abs(bands[0]-bands[1]))>63:return
    palette=np.median(bands,axis=0)
    if np.max(np.ptp(palette,axis=1))<26:return
    dia=float(np.mean([r[2] for r in data]))
    mm=dia*1000/sheet.ppm
    if not 5<mm<25:return
    tohex=lambda c:bytes(np.clip(c,0,255).astype('uint8')).hex()
    diag['iris_chords']=data
    face.update(iris_mm=mm,iris_bands=[tohex(c) for c in palette],pupil=tohex(np.mean(pupils,axis=0)),
                iris_anchor=[float((data[1][0]-data[0][0])*.5+sheet.origin['front'][0]),float(np.mean([r[1] for r in data]))])
