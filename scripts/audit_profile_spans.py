"""Compare horizontal alpha runs in two aligned orthographic views.

python -B audit_profile_spans.py reference.png model.png --width 1024 \
    --offset 0 --x 560 980 --rows 400 600 800 --out profile.json

Width is the displayed width of ONE input image. Offset is the displayed X at
its left edge. Y starts at the top. No warping, gap filling or resampling.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median

import numpy as np
from PIL import Image


def read_alpha(path, threshold):
    with Image.open(path) as im:
        if 'A' in im.getbands():
            alpha = im.getchannel('A')
        elif 'transparency' in im.info:
            alpha = im.convert('RGBA').getchannel('A')
        else:
            raise ValueError(f'Missing alpha channel in {path}')
        lo, hi = alpha.getextrema()
        if lo >= threshold or hi < threshold:
            raise ValueError(f'No foreground/background separation in {path}')
        pixels = np.asarray(alpha)
    return pixels, dict(path=str(path.resolve()), size_px=list(pixels.shape[::-1]),
                        sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def scan(alpha, y, args):
    h, w = alpha.shape
    unit = args.width/w
    row = math.floor((y+.5)/unit)
    if not 0 <= row < h:
        raise ValueError(f'Row {y} is outside the common image area')
    mask = alpha[row] >= args.threshold
    boundaries = np.flatnonzero(np.diff(mask, prepend=False, append=False))
    x0, x1 = args.x
    runs = []
    for start, stop in boundaries.reshape(-1,2):
        left, right = args.offset+start*unit, args.offset+stop*unit
        x, end = max(x0,left), min(x1,right)
        if end <= x:
            continue
        # Mark touching edges conservatively. A run may continue into an object
        # outside the selected window, or be clipped by the original image.
        runs.append(dict(left_px=round(float(x),5), right_px=round(float(end),5),
                         width_px=round(float(end-x),5),
                         cut_left=bool(left <= x0+1e-7 or start == 0),
                         cut_right=bool(right >= x1-1e-7 or stop == w)))
    gaps = [dict(left_px=a['right_px'],right_px=b['left_px'],
                 width_px=round(b['left_px']-a['right_px'],5))
            for a,b in zip(runs,runs[1:])]
    # "Primary" means only the widest observed span. It is never a strand ID.
    primary = max(runs,key=lambda t:t['width_px'],default=None)
    return dict(source_row=row, sample_y_px=round((row+.5)*unit,5),
                spans=runs, primary=primary, gaps=gaps)


def compare(ref, obj, y, args):
    a,b = scan(ref,y,args),scan(obj,y,args)
    flags = []
    for name, row in [('reference',a),('model',b)]:
        spans = row['spans']
        if not spans:
            flags.append(name+'_empty')
        if len(spans) > 1:
            flags.append(name+'_multiple_spans')
        if any(r['cut_left'] or r['cut_right'] for r in spans):
            flags.append(name+'_at_boundary')
    ar, br = a['spans'], b['spans']
    envelope = {'left_px':None,'right_px':None}
    if ar and br:
        for i,k in ((0,'left'),(-1,'right')):
            if not (ar[i]['cut_'+k] or br[i]['cut_'+k]):
                key = k+'_px'
                envelope[key] = round(br[i][key]-ar[i][key],5)
        if len(ar) != len(br):
            flags.append('different_span_counts')
        if max(ar[0]['left_px'],br[0]['left_px']) >= min(ar[-1]['right_px'],br[-1]['right_px']):
            flags.append('disjoint_envelopes')
    paired = None
    if not flags:
        paired = dict(envelope, width_px=round(br[0]['width_px']-ar[0]['width_px'],5),
                      center_px=round(mean(envelope.values()),5))
        if args.max_error is not None and max(map(abs,envelope.values())) > args.max_error:
            flags.append('over_endpoint_tolerance')
    return dict(row=y,reference=a,model=b,envelope_delta_px=envelope,
                paired_delta_px=paired, issues=flags,result='REVIEW' if flags else 'PASS')


def summary(rows):
    clean = [r for r in rows if r['paired_delta_px'] is not None]
    stats = {}
    if clean:
        for k in ('left_px','right_px','center_px','width_px'):
            values = [r['paired_delta_px'][k] for r in clean]
            worst = max(range(len(values)),key=lambda i:abs(values[i]))
            stats[k] = dict(mean_signed=round(mean(values),5),median_signed=round(median(values),5),
                            mean_absolute=round(mean(map(abs,values)),5),
                            max_absolute=abs(values[worst]),worst_row=clean[worst]['row'])
    return dict(rows=len(rows),paired_rows=len(clean),
                review_rows=[r['row'] for r in rows if r['issues']],
                paired_error_px=stats or None)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('reference',type=Path)
    ap.add_argument('model',type=Path)
    ap.add_argument('--width',type=float,required=True,help='Reference width of one view')
    ap.add_argument('--offset',type=float,default=0.,help='X coordinate of the left image edge')
    ap.add_argument('--x',nargs=2,metavar=('X0','X1'),type=float,help='Half-open horizontal window')
    ap.add_argument('--rows',nargs='+',required=True,type=int,help='Zero-based displayed scan lines')
    ap.add_argument('--threshold',type=int,default=128,help='Foreground when alpha >= this level')
    ap.add_argument('--max-error',type=float,help='Optional absolute error limit for either paired endpoint')
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--strict',action='store_true',help='Exit 1 after writing any REVIEW rows')
    args = ap.parse_args()
    if args.out.exists() or args.out.suffix.lower() != '.json':
        ap.error('Provide a new .json output path')
    if not (0 < args.width < math.inf and math.isfinite(args.offset)
            and math.isfinite(args.width+args.offset)):
        ap.error('Use a positive finite width and finite offset')
    if args.x is None:
        args.x = [args.offset,args.offset+args.width]
    if not args.offset <= args.x[0] < args.x[1] <= args.offset+args.width:
        ap.error('Horizontal interval outside the selected view')
    if args.max_error is not None and not 0 <= args.max_error < math.inf:
        ap.error('Invalid endpoint tolerance')
    if not 1 <= args.threshold <= 255 or len(set(args.rows)) != len(args.rows):
        ap.error('Use alpha 1..255 and distinct rows')
    try:
        ref, info_ref = read_alpha(args.reference,args.threshold)
        obj, info_obj = read_alpha(args.model,args.threshold)
        h,w = ref.shape
        H,W = obj.shape
        if abs(h*W-H*w) > max(h,w,H,W):
            raise ValueError('Different image aspect ratios, check orthographic framing')
        rows = [compare(ref,obj,y,args) for y in args.rows]
    except (OSError,ValueError) as exc:
        ap.error(str(exc))
    stats = summary(rows)
    result = 'REVIEW' if stats['review_rows'] else 'PASS'
    data = dict(result=result,reference=info_ref,model=info_obj,
                width=args.width,offset=args.offset,x=args.x,threshold=args.threshold,
                max_error_px=args.max_error,summary=stats,rows=rows,
                coordinates='Display pixels. Origin at top left plus horizontal offset. '
                            'Samples at row+0.5 using each native alpha grid. Spans are [left,right).',
                interpretation='Deltas are model minus reference. The envelope describes outer edges only. '
                               'Primary means widest span, not a matched part. Only overlapping, uncut, '
                               'single spans enter the paired summary, including any over tolerance. '
                               'Inspect occlusion and merged parts manually. PASS alone does not certify fit.')
    text = json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf-8') as f:
        f.write(text+'\n')
    for r in rows:
        print(r['row'], r['result'], 'spans', len(r['reference']['spans']),
              len(r['model']['spans']), 'envelope',r['envelope_delta_px'],','.join(r['issues']))
    print(result, 'paired',stats['paired_rows'],'/',len(rows))
    if args.strict and result != 'PASS':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
