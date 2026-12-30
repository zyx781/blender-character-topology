"""Read an uninterrupted matte boundary from a known interior line, without resizing.

A single run covers one span in one direction. Input indices are zero-based native
pixel indices. Coordinates and tolerance use units of --width per full image width.
No alignment, opaque-run selection, gap filling, RGB matching or hole repair.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import mean
from PIL import Image


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def alpha(path):
    with Image.open(path) as im:
        if 'A' not in im.getbands() and 'transparency' not in im.info:
            raise ValueError(f'No alpha in {path.name}')
        if getattr(im, 'n_frames', 1) != 1:
            raise ValueError('Use an individual frame')
        return im.convert('RGBA').getchannel('A')


def crossing(values, start, direction, threshold):
    """Coordinate in source pixels. Positive direction increases the reported coordinate."""
    v=values[start]
    if v < threshold:
        return None, 'seed_outside'
    for k in range(start+direction, len(values) if direction>0 else -1, direction):
        w=values[k]
        if w < threshold:
            fraction=(threshold-w)/(v-w)
            return k+.5-direction*fraction, None
        v=w
    return None,'no_exit'


def profile(plane, vertical, i):
    # Pillow's data includes the original alpha values without a color transform.
    n,m=plane.size
    return plane.crop((i,0,i+1,m) if vertical else (0,i,n,i+1)).tobytes()


def stats(rows):
    good=[r for r in rows if r['delta'] is not None]
    errors=[abs(r['delta']) for r in good]
    return dict(requested=len(rows),measured=len(good),within_limit=sum(r['status']=='in_limit' for r in rows),
                invalid_reference=sum(bool(r['ref_issue']) for r in rows),
                invalid_model=sum(bool(r['model_issue']) for r in rows),
                max_abs=max(errors,default=None),mae=mean(errors) if errors else None,
                bias=mean(r['delta'] for r in good)if good else None,
                worst_index=max(good,key=lambda r:abs(r['delta']))['index'] if good else None,
                passed=bool(rows) and all(r['status']=='in_limit' for r in rows))


def scan(reference,model,*,width,indices,seed,direction,thresholds,limit):
    if reference.size!=model.size or reference.mode!='L' or model.mode!='L':
        raise ValueError('Mismatched pixel grids or input mode')
    if direction not in ('down','up','left','right'):
        raise ValueError('Unknown direction')
    vertical=direction in ('up','down')
    step=1 if direction in ('down','right') else -1
    count,length=reference.size if vertical else reference.size[::-1]
    lo,hi=indices
    if not 0<=lo<=hi<count or not 0<=seed<length:
        raise ValueError('Index or seed outside the native grid')
    if not math.isfinite(width) or width<=0 or not math.isfinite(limit) or limit<0:
        raise ValueError('Invalid width or tolerance')
    if not thresholds or len(set(thresholds))!=len(thresholds) or any(not 0<t<=255 for t in thresholds):
        raise ValueError('Use distinct alpha thresholds in [1,255]')
    scale=width/reference.width
    cases={}
    for t in thresholds:
        rows=[]
        for i in range(lo,hi+1):
            r,er=crossing(profile(reference,vertical,i),seed,step,t)
            m,em=crossing(profile(model,vertical,i),seed,step,t)
            delta=None if er or em else (m-r)*scale
            # Equal pixel offsets can differ by one rounding bit at integer boundaries.
            if delta is not None and abs(abs(delta)-limit)<=4*math.ulp(max(1.,abs(m*scale),abs(r*scale))):
                delta=math.copysign(limit,delta)
            status='reference_unresolved' if er else 'model_unresolved' if em else (
                'in_limit' if abs(delta)<=limit else 'out_of_limit')
            rows.append(dict(index=i,coordinate=(i+.5)*scale,threshold=t,
                      reference=None if er else r*scale,model=None if em else m*scale,
                      delta=delta,ref_issue=er,model_issue=em,status=status))
        cases[str(t)]=dict(summary=stats(rows),rows=rows)
    return dict(size=list(reference.size),width=width,unit_per_pixel=scale,
                direction=direction,scan_axis='y' if vertical else 'x',
                seed_index=seed,native_bounds_inclusive=[lo,hi],limit=limit,
                cases=cases,passed=all(v['summary']['passed']for v in cases.values()))


def run(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('reference',type=Path)
    p.add_argument('model',type=Path)
    p.add_argument('--direction',choices=('left','right','up','down'),required=True)
    p.add_argument('--indices',type=int,nargs=2,required=True,metavar=('FIRST','LAST'))
    p.add_argument('--seed',type=int,required=True)
    p.add_argument('--thresholds',type=int,nargs='+',default=[128])
    p.add_argument('--width',type=float,required=True)
    p.add_argument('--limit',type=float,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--csv',type=Path)
    p.add_argument('--strict',action='store_true')
    args=p.parse_args(argv)
    if args.out.exists() or (args.csv and (args.csv.exists() or args.csv.resolve()==args.out.resolve())):
        raise FileExistsError('Select new output paths')
    before=[fingerprint(f)for f in (args.reference,args.model)]
    doc=scan(alpha(args.reference),alpha(args.model),width=args.width,indices=args.indices,
             seed=args.seed,direction=args.direction,thresholds=args.thresholds,limit=args.limit)
    if before!=[fingerprint(f)for f in (args.reference,args.model)]:
        raise RuntimeError('Input changed during measurement')
    doc.update(reference=args.reference.name,model=args.model.name,ref_sha256=before[0],model_sha256=before[1],
               origin='top-left',scope='First contiguous alpha exit from a known interior seed. Positive delta means right or down. One result per threshold, including missing exits.')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf-8')as f:
        json.dump(doc,f,ensure_ascii=False,indent=1,allow_nan=False)
    if args.csv:
        args.csv.parent.mkdir(parents=True,exist_ok=True)
        with args.csv.open('x',encoding='utf-8-sig',newline='')as f:
            writer=None
            for case in doc['cases'].values():
                if not writer:
                    writer=csv.DictWriter(f,fieldnames=list(case['rows'][0]));writer.writeheader()
                writer.writerows(case['rows'])
    for key,case in doc['cases'].items():
        s=case['summary']
        print(key,s['within_limit'],'/',s['requested'],'max',s['max_abs'],'MAE',s['mae'])
    return 2 if args.strict and not doc['passed'] else 0


if __name__=='__main__':
    raise SystemExit(run())

