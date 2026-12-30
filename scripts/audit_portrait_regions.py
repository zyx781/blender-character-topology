"""Measure same-camera RGBA renders on a fixed pixel grid with declared regions.

Run in external Python with numpy, Pillow and opencv-python. Read only. Does not
estimate a pose, translate, resample, adjust exposure, save images or infer identity.
"""
from pathlib import Path
import argparse, json, hashlib
import numpy as np
import cv2
from PIL import Image

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    with Image.open(path) as im:
        if im.format!='PNG' or im.mode!='RGBA':
            raise ValueError(f'Need RGBA PNG with straight alpha: {path}')
        if im.getexif().get(274,1)!=1:
            raise ValueError('Unexpected EXIF rotation. Export in canonical orientation.')
        return np.asarray(im)

def display(x):
    a=x[...,3,None].astype(np.float32)*(1./255.)
    return (x[...,:3].astype(np.float32)-128.)*a+128.

def y_ssim(A,B):
    def luma(p):
        return p[...,0].astype(np.float64)*.2126+p[...,1].astype(np.float64)*.7152+p[...,2].astype(np.float64)*.0722
    x,y=luma(A),luma(B)
    k=cv2.getGaussianKernel(11,1.5,cv2.CV_64F)
    def blur(p):
        return cv2.sepFilter2D(p,cv2.CV_64F,k,k,borderType=cv2.BORDER_REFLECT_101)
    a,b=blur(x),blur(y)
    u,v=np.maximum(0.,blur(x*x)-a*a),np.maximum(0.,blur(y*y)-b*b)
    c=blur(x*y)-a*b
    c1,c2=(.01*255.)**2,(.03*255.)**2
    return ((2*a*b+c1)/(a*a+b*b+c1))*((2*c+c2)/(u+v+c2))

def mask(q,w,h):
    # Top-left origin. An edge value of 1.0 runs to the far edge of the frame.
    if len({'rect','polygon'}&q.keys())!=1:
        raise ValueError('Each region requires exactly one rect or polygon')
    p=np.array(q.get('rect',q.get('polygon')),dtype='d')
    if not np.isfinite(p).all() or np.any((p<0)|(p>1)):
        raise ValueError('Coordinates must be normalized to [0,1]')
    m=np.zeros((h,w),np.uint8)
    if 'rect'in q:
        if p.shape!=(4,):raise ValueError('Expected four rectangle coordinates')
        x0,y0,x1,y1=np.rint(p*[w,h,w,h]).astype(int)
        if x0>=x1 or y0>=y1:raise ValueError('Reversed or empty region')
        m[y0:y1,x0:x1]=1
    else:
        if p.ndim!=2 or p.shape[1]!=2 or len(p)<3:raise ValueError('Expected polygon vertices')
        pt=np.rint(p*[w,h]).astype(np.int32)
        cv2.fillPoly(m,[pt],1)
    return m.astype(bool)

def measure(a,b,spec):
    if a.shape!=b.shape or a.ndim!=3 or a.shape[-1]!=4:
        raise ValueError('Reference and candidate must use the same RGBA grid')
    h,w=a.shape[:2]
    if min(h,w)<11 or a.dtype!=np.uint8 or b.dtype!=np.uint8:
        raise ValueError('Expected an 8-bit RGBA grid at least 11 by 11')
    if 'size'in spec and spec['size']!=[w,h]:raise ValueError('Size does not match specification')
    regions=spec['regions']
    if not regions or not isinstance(regions,dict):raise ValueError('Missing regions')
    A,B=display(a),display(b)
    S=y_ssim(A,B)
    diff=np.abs(A-B).mean(2)
    if not np.isfinite(S).all():raise ValueError('Non-finite SSIM')
    ref=a[...,3]>=128
    cand=b[...,3]>=128
    results={}
    for name,item in regions.items():
        m=mask(item,w,h)
        union=(ref|cand)&m
        core=ref&m
        support=item.get('support','region')
        if support not in ('region','union','reference'):
            raise ValueError(f'Invalid support in {name}')
        roi={'region':m,'union':union,'reference':core}[support]
        if not core.any() or not roi.any():
            raise ValueError(f'No reference foreground in {name}')
        row=dict(pixels=int(roi.sum()),support=support,reference_coverage=float(core.sum()/m.sum()),
                 ssim_y=float(S[roi].mean()),mae_rgb=float(diff[roi].mean()),
                 p95_rgb=float(np.percentile(diff[roi],95)),alpha_iou=float((ref&cand&m).sum()/union.sum()),
                 mask_sha256=hashlib.sha256(roi.tobytes()).hexdigest())
        if 'min_ssim'in item:
            t=float(item['min_ssim'])
            if not 0<=t<=1:raise ValueError(f'Bad threshold in {name}')
            row.update(threshold=t,passed=row['ssim_y']>=t)
        results[name]=row
    gates=[v['passed'] for v in results.values() if 'passed' in v]
    return dict(grid=[w,h],scope='Appearance only. No camera or anatomy verification.',
                method='SSIM-Y 11x11 sigma 1.5, BT.709, RGB over 128, binary alpha >=128, no fitting',
                passed=all(gates) if gates else None,regions=results)

def self_test():
    # Deterministic numeric unit tests only. No image files are generated.
    a=np.zeros((96,112,4),np.uint8)
    a[10:86,22:90]=[214,209,201,255]
    a[40:48,30:53,:3]=43
    a[40:48,59:82,:3]=43
    b=a.copy()
    spec={'regions':{'eye':{'rect':[.2,.34,.8,.56],'min_ssim':.99},
                      'surface':{'polygon':[[0,0],[1,0],[1,1],[0,1]],'support':'union'}}}
    b[0,0,:3]=255
    good=measure(a,b,spec)
    assert good['passed'] and good['regions']['surface']['mae_rgb']==0.
    assert abs(good['regions']['eye']['ssim_y']-1.)<1.e-10
    bad=measure(a,np.roll(a,3,axis=1),spec)
    assert bad['passed'] is False and bad['regions']['surface']['alpha_iou']<1.
    hidden=measure(a,np.zeros_like(a),spec)
    assert hidden['passed'] is False and hidden['regions']['surface']['alpha_iou']==0.
    for x,y,r in [(a,b[1:],spec),(a,a,{'regions':{'rev':{'rect':[1,0,0,1]}}}),
                  (a,b,{'regions':{'empty':{'rect':[0,0,.02,.02]}}}),
                  (a,b,{'regions':{'bad':{'rect':[0,0,1,1],'min_ssim':1.01}}})]:
        try:measure(x,y,r)
        except ValueError:continue
        raise AssertionError('Invalid case was incorrectly accepted')
    print('PASS identity, transparent RGB, 3px translation, missing subject, dimensions, bounds, coverage, threshold')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test',action='store_true')
    for s in ('reference','render','spec','out'):p.add_argument('--'+s,type=Path)
    a=p.parse_args()
    if a.self_test:return self_test()
    if not all([a.reference,a.render,a.spec,a.out]):p.error('Supply reference, render, spec and out')
    if a.out.exists():raise FileExistsError(a.out)
    config=json.loads(a.spec.read_text(encoding='utf-8-sig'))
    files={key:sha(getattr(a,key))for key in ['reference','render','spec']}
    if config.get('reference_sha256',files['reference']).lower()!=files['reference']:
        raise ValueError('Reference checksum mismatch')
    r=measure(read(a.reference),read(a.render),config)
    r.update(sha256=files)
    a.out.parent.mkdir(exist_ok=True,parents=True)
    with a.out.open('x',encoding='utf8')as fp:json.dump(r,fp,ensure_ascii=False,allow_nan=False,indent=2)
    for k,t in r['regions'].items():print(k,round(t['ssim_y'],6),round(t['mae_rgb'],3),t.get('passed'))
    if r['passed'] is False:raise SystemExit(2)

if __name__=='__main__':main()
