"""Read-only search for same-scale orthographic panels on light-background anime PNG sheets."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from itertools import combinations

import cv2
import numpy as np


def load_png(src):
    data=Path(src).read_bytes()
    if data[:8]!=b'\x89PNG\r\n\x1a\n':
        raise ValueError('Use a PNG reference sheet')
    image=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_UNCHANGED)
    if image is None or image.dtype!=np.uint8 or image.ndim!=3 or image.shape[2] not in (3,4):
        raise ValueError('Expected 8-bit RGB/RGBA')
    if image.shape[2]==4:
        from detect_sheet_face import white_background
        image=white_background(image)
    return image,hashlib.sha256(data).hexdigest()


def analyse(pic):
    H,W=pic.shape[:2]
    step=max(1,round(max(W,H)/2048))
    small=pic[::step,::step].copy()
    ink=(small.min(2)<242).astype('uint8')
    ink[ink.sum(1)>.85*ink.shape[1]]=0
    _,labels,stats,_=cv2.connectedComponentsWithStats(ink)

    def component(i):
        x,y,w,h,area=map(int,stats[i])
        mask=labels[y:y+h,x:x+w]==i
        def strip(a,b):
            yy,xx=np.where(mask[round(a*h):round(b*h)])
            if not len(xx):return 0.,0.
            return float(xx.mean()),float(np.ptp(xx)+1)/h
        skull,headwidth=strip(0,.05)
        arms,armwidth=strip(.25,.47)
        knee,legwidth=strip(.62,.82)
        ankle,anklewidth=strip(.895,.95)
        toe,toewidth=strip(.97,1)
        # Mirror overlap is only a proposal cue. A matched pair can have asymmetric clothes.
        overlap=(mask & mask[:,::-1]).sum()/area
        rgb=small[y:y+round(.153*h),x:x+w].astype(np.int16)
        selection=mask[:len(rgb)]
        warm=((rgb[:,:,2]-rgb[:,:,0]>12)&(rgb[:,:,2]>157)&selection).sum()/max(1,selection.sum())
        shift=(toe-ankle)/h
        return dict(component=int(i),bbox=[step*x,step*y,min(W,step*(x+w)),min(H,step*(y+h))],
                    height=h*step,feet_y=min(H-1,step*(y+h)-1),axis_x=round(step*(x+(skull+knee)*.5),2),
                    aspect=round(w/h,4),symmetry=round(float(overlap),4),
                    toe_shift=round(shift,4),legs=round(legwidth,4),arms=round(armwidth,4),
                    crown=round(headwidth,4),ankle=round(anklewidth,4),warm=round(float(warm),4),
                    feet_width=round(toewidth,4),skew=round(abs(knee-skull)/h,4))

    large=[component(i) for i,(_,_,w,h,a) in enumerate(stats)
           if i and h>max(96,.26*len(small)) and .115<w/h<1.09 and a>.041*h*h]
    large=[r for r in large if .043<r['crown']<.26 and r['legs']<.53 and .032<r['feet_width']<.34]
    # Pick the dominant repeated scale, not the tallest accessory or illustration.
    same=lambda h:[p for p in large if abs(p['height']/h-1)<.025]
    best=max(large,key=lambda p:(len(same(p['height'])),p['height']),default=None)
    if best is None:return [],[],step
    bodies=same(best['height'])
    height=best['height']
    extras=[component(i) for i,(_,_,w,h,a) in enumerate(stats)
            if i and .08*height<=h*step<=.46*height and .063*height<w*step<.37*height and a>.12*w*h]
    return bodies,extras,step


def eye_candidates(pic,box,scale):
    """Look for two similar dark islands with room for bare forehead above and chin below."""
    x0,y0,x1,y1=box
    rgb=pic[y0:min(y1,y0+round(.24*scale)),x0:x1]
    ch=rgb.astype(np.int16)
    dark=(rgb.mean(2)<116).astype('uint8')
    _,_,stats,_=cv2.connectedComponentsWithStats(dark)
    eyes=[]
    for x,y,w,h,area in stats[1:]:
        if .012*scale<w<.046*scale and .006*scale<h<.026*scale and 1.03<w/h<4 and area>.105*w*h:
            eyes.append(tuple(float(t) for t in (x+w/2,y+h/2,w,h,area)))
    pairs=[]
    for left,right in combinations(sorted(eyes),2):
        x,y,w,h,area=left
        dx=right[0]-x
        if not (.028*scale<dx<.078*scale and abs(y-right[1])<.095*dx and 1.36<dx/w<3.6):continue
        if max(abs(np.log(np.array(right[2:])/np.array(left[2:]))))>.50:continue
        cx=x+dx*.5
        if abs(cx-(x1-x0)/2)>.2*dx:continue
        # Use forehead colour as evidence for a separate unobscured face. No fallback to a torso.
        m=int(dx*.63)
        if y<.72*dx or cx<m or cx+m>len(ch[0]):continue
        brow=ch[max(0,int(y-dx*.81)):int(y-.37*dx),int(cx)-m:int(cx)+m]
        skin=(brow[:,:,2]-brow[:,:,0]>9)&(brow[:,:,2]>155)
        if not skin.size or skin.mean()<.53:continue
        offset=.45*(w+right[2]) # use mostly iris + surrounding sclera
        eye_y=y0+(y+right[1])/2+.061*dx
        pair=[[x0+cx-offset,eye_y],[x0+cx+offset,eye_y]]
        pairs.append((pair,round(float(skin.mean()),3)))
    return pairs


def match_eyes(pic,eyes,body):
    x0,y0,x1,y1=body['bbox']
    mid=body['axis_x']
    dx=eyes[1][0]-eyes[0][0]
    r=max(6,round(.20*dx))
    seen=[];evidence=[]
    for i,(x,y) in enumerate(eyes):
        u,v=round(x),round(y)
        window=pic[v-r:v+r,u-r:u+r]
        lo=max(x0,round(mid+(i-.5)*dx-.7*dx))
        hi=min(x1,round(mid+(i-.5)*dx+.7*dx))
        region=pic[y0:min(y1,y0+int(body['height']*.19)),lo:hi]
        if window.shape[:2]!=(2*r,2*r) or min(region.shape[:2])<2*r:return None
        scores=cv2.matchTemplate(region,window,cv2.TM_CCOEFF_NORMED)
        _,peak,_,(xx,yy)=cv2.minMaxLoc(scores)
        evidence.append(round(float(peak),4))
        seen.append([xx+lo+r,yy+y0+r])
    if abs((seen[1][0]-seen[0][0])/dx-1)>.075 or abs(seen[1][1]-seen[0][1])>.07*dx:return None
    return seen,evidence


def frontal_pair(rows):
    # Equal-scale full-height views with mirror-symmetric body layout.
    winners=[]
    for a,b in combinations(rows,2):
        diff=max(abs(a[k]-b[k]) for k in ('arms','legs','aspect','ankle','feet_width'))
        if diff>.09 or min(a['legs'],b['legs'])<.09:continue
        symmetry=min(a['symmetry'],b['symmetry'])
        if symmetry<.36:continue
        winners.append((symmetry-.78*diff-.75*max(a['skew'],b['skew'])+.15*min(a['arms'],b['arms']),a,b))
    if not winners:return []
    return list(max(winners,key=lambda r:r[0])[1:])
def identify(pic):
    rows,extras,step=analyse(pic)
    H,W=pic.shape[:2]
    views={};warnings=[]
    candidates=[]
    pair=frontal_pair(rows)
    scale=rows[0]['height'] if rows else None
    if pair:
        others=[p for p in rows if p not in pair]
        # Intentional preference for a left-facing profile when both directions exist.
        sides=[p for p in others if p['legs']<min(r['legs'] for r in pair)*.82 and
               p['arms']<min(r['arms'] for r in pair)*.94 and abs(p['toe_shift'])>.012]
        if sides:
            side=max(sides,key=lambda p:(p['toe_shift']<0,p['arms'],abs(p['toe_shift'])))
            views['side']=dict(side,facing='left' if side['toe_shift']<0 else 'right',
                               status='candidate',basis='leg width + ankle to toe direction')
        elif len(others)==1:
            side=others[0]
            views['side']=dict(side,facing=None,status='review',basis='remaining view')
        for e in extras:
            if e['symmetry']<.65:continue
            for eyes,coverage in eye_candidates(pic,e['bbox'],scale):
                for front in pair:
                    match=match_eyes(pic,eyes,front)
                    if not match:continue
                    pts,peaks=match
                    if min(peaks)<.60:continue
                    candidates.append((min(peaks),front,e,eyes,coverage,pts,peaks))
        candidates.sort(key=lambda c:c[0],reverse=True)
        if candidates and not any(c[1]!=candidates[0][1] and c[0]>=candidates[0][0]-.10 for c in candidates):
            _,f,e,eyes,coverage,pts,peaks=candidates[0]
            ref=np.array(eyes);actual=np.array(pts)
            delta=(actual-ref).mean(0)
            mid=np.mean(ref,axis=0);dx=float(np.diff(ref[:,0])[0])
            x,y,x1,y1=e['bbox']
            fb=[max(x,round(mid[0]-dx*1.16)),y,min(x1,round(mid[0]+dx*1.16)),min(y1,round(mid[1]+dx*1.16))]
            views['face']=dict(bbox=fb,axis_x=round(float(mid[0]),3),eyes=ref.round(3).tolist(),
                               component=e['component'],part_bbox=e['bbox'],status='candidate',
                               forehead_ratio=coverage,eye_peak=peaks,to_front_offset=delta.round(3).tolist(),
                               registration_max_px=round(float(np.max(abs(actual-ref-delta))),3))
            views['front']=dict(f,status='candidate',eyes=pts,eye_peak=peaks,
                                axis_x=float(actual[:,0].mean()),basis='paired isolated eyes + silhouette')
            views['back']=dict(next(p for p in pair if p!=f),status='candidate',basis='opposite silhouette')
        else:
            f,b=sorted(pair,key=lambda r:r['warm'],reverse=True)
            views['front']=dict(f,status='review',basis='colour cue only')
            views['back']=dict(b,status='review',basis='colour cue only')
            warnings.append('Check front/back assignment: no unique repeated pair of unobscured eyes.')
    return dict(schema=1,page=[W,H],views=views,body_candidates=rows,component_step_px=step,warnings=warnings)


def apply_boxes(result,boxes):
    W,H=result['page'];views=result['views']
    if not isinstance(boxes,dict) or set(boxes)-{'front','side','back','face'}:raise ValueError('Unknown manual view')
    if ('front' in boxes or 'face' in boxes) and 'face' in views:
        if 'face' not in boxes:views.pop('face')
        if 'front' not in boxes and 'front' in views:
            f=views['front'];f.pop('eyes',None);f.pop('eye_peak',None);f['status']='review'
            f['basis']='changed face box'
        result['warnings'].append('Changed front/face assignment. Recheck part-to-body registration.')
    for name,item in boxes.items():
        if isinstance(item,list):item={'bbox':item}
        if not isinstance(item,dict):raise ValueError('Use bbox list or view dictionary')
        box=item['bbox']
        if len(box)!=4 or not all(type(v) is int for v in box):raise ValueError('Use four integer coordinates')
        x,y,r,b=box
        if not (0<=x<r<=W and 0<=y<b<=H):raise ValueError('Out-of-bounds panel')
        axis=item.get('axis_x',(x+r)/2)
        if not x<=axis<r:raise ValueError('Axis outside panel')
        record=dict(bbox=box,axis_x=axis,status='manual',basis='supplied box')
        if name!='face':
            foot=item.get('feet_y',b-1)
            if not y<=foot<b:raise ValueError('Baseline outside panel')
            record.update(feet_y=foot,height=b-y)
        if name=='side':
            facing=item.get('facing')
            if facing not in (None,'left','right'):raise ValueError('Use left or right')
            record.update(facing=facing)
        views[name]=record


def scan(image,digest,boxes,start):
    result=identify(image);result['sha256']=digest
    if boxes:apply_boxes(result,boxes)
    views=result['views']
    missing=[n for n in ('front','side','back') if n not in views]
    issues=result['warnings']
    if missing:issues.append('Missing full-length views: '+', '.join(missing))
    if 'face' not in views:issues.append('No verified isolated frontal face part. Use full-view landmarks or supply a face box.')
    if 'side' in views and not views['side']['facing']:issues.append('Confirm profile direction.')
    if not missing:
        scales=[views[n]['height'] for n in ('front','side','back')]
        if max(scales)/min(scales)>1.045:issues.append('Different figure scales. Register each panel independently.')
        for a,b in combinations(('front','side','back'),2):
            va,vb=views[a],views[b]
            xa,ya,ra,ba=va['bbox'];xb,yb,rb,bb=vb['bbox']
            if min(ba,bb)-max(ya,yb)>.55*min(va['height'],vb['height']) and max(xa,xb)<=min(va['axis_x'],vb['axis_x']) and max(va['axis_x'],vb['axis_x'])<min(ra,rb):
                issues.append('Both axes inside panel overlap: '+a+'/'+b)
    result['status']='review' if issues or any(v['status']=='review' for v in views.values()) else 'candidate'
    result['seconds']=round(time.perf_counter()-start,3)
    return result


def find_panels(src,boxes=None):
    start=time.perf_counter()
    image,digest=load_png(src)
    return scan(image,digest,boxes,start)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sheet',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--boxes',type=Path,help='JSON in original image coordinates')
    args=p.parse_args()
    if args.out.exists():p.error('Use a new output directory')
    boxes=json.loads(args.boxes.read_text('utf-8-sig')) if args.boxes else None
    result=find_panels(args.sheet,boxes)
    args.out.mkdir(parents=True)
    (args.out/'panels.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    print(result['status'],result['seconds'],{name:v['bbox'] for name,v in result['views'].items()})
    for issue in result['warnings']:print('REVIEW',issue)


if __name__=='__main__':main()
