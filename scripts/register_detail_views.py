"""Fit detail views to full-size originals using SIFT and RANSAC.

python -B register_detail_views.py --pair front full.png detail.png --out fit.json
Repeat --pair LABEL FULL DETAIL for each independent view. Requires numpy and
opencv-python. No image is modified. Coordinates refer to the original files.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np


def features(path, info, limit):
    # imdecode handles Windows paths that are not representable in the system code page.
    raw = path.read_bytes()
    info.update(path=str(path.resolve()), sha256=hashlib.sha256(raw).hexdigest())
    im = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise ValueError(f'Cannot decode image {path}')
    if im.dtype == np.uint16:
        im = (im >> 8).astype(np.uint8)
    if im.dtype != np.uint8:
        raise ValueError('Use an 8-bit or 16-bit integer image')
    gray = im if im.ndim == 2 else cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    if im.ndim == 3 and im.shape[2] == 4:
        # Hidden RGB in transparent texels must not contribute correspondences.
        gray = ((gray.astype(np.uint16) * im[:, :, 3] + 127) // 255).astype(np.uint8)
    h, w = gray.shape
    info['size_px'] = [w, h]
    if min(w,h) < 8:
        raise ValueError('Image too small for SIFT')
    if max(w,h) > limit:
        factor = limit / max(w,h)
        dst = (max(1,round(w*factor)), max(1,round(h*factor)))
        gray = cv2.resize(gray, dst, interpolation=cv2.INTER_AREA)
    wh = np.array(gray.shape[::-1])
    info['analysis_px'] = wh.tolist()
    kp, desc = cv2.SIFT_create(contrastThreshold=.014).detectAndCompute(gray, None)
    info['sift_count'] = len(kp)
    if desc is None or len(kp) < 2:
        raise ValueError(f'Insufficient SIFT features in {path.name}')
    # Return to the unscaled pixel-centre convention independently on each axis.
    points = (np.array([k.pt for k in kp]) + .5) * ([w,h] / wh) - .5
    return points, desc


def matches(detail, full):
    p, d = detail
    q, f = full
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward = matcher.knnMatch(d, f, k=2)
    reverse = {m.queryIdx: m.trainIdx for m in matcher.match(f, d)}
    # Collapse multiple orientations detected at a single image position.
    selected, used_p, used_q = [], set(), set()
    for m,n in sorted(forward, key=lambda pair: pair[0].distance):
        i,j = m.queryIdx, m.trainIdx
        if m.distance >= .72*n.distance or reverse.get(j) != i:
            continue
        u,v = tuple(np.rint(p[i])), tuple(np.rint(q[j]))
        if u in used_p or v in used_q:
            continue
        used_p.add(u)
        used_q.add(v)
        selected.append((p[i],q[j]))
    return np.array(selected,dtype=np.float64).reshape(-1,2,2)


def solve(pairs, row, args):
    issues = row['issues']
    row['correspondences'] = len(pairs)
    if len(pairs) < args.min_inliers:
        issues.append('Too few unique correspondences')
        return
    src, dst = pairs[:,0,:].copy(), pairs[:,1,:].copy()
    M, keep = cv2.estimateAffinePartial2D(
        src, dst, method=cv2.RANSAC, ransacReprojThreshold=args.tolerance,
        maxIters=5000, confidence=.999, refineIters=20)
    if M is None or keep is None or not np.isfinite(M).all():
        issues.append('RANSAC could not fit a finite similarity transform')
        return
    mask = keep.ravel().astype(bool)
    a,b = src[mask],dst[mask]
    n = len(a)
    theta = math.degrees(math.atan2(M[1,0], M[0,0]))
    scale = math.hypot(M[0,0],M[1,0])
    row.update(inliers=n, inlier_fraction=n/len(src), rotation_deg=theta,
               similarity_scale=scale, similarity_matrix_diagnostic=M.tolist())
    if n < args.min_inliers:
        issues.append('Too few RANSAC inliers')
    if n < .35*len(src):
        issues.append('Fewer than 35% of the candidate matches agree')
    if abs(theta) > args.max_rotation:
        issues.append('Rotation exceeds --max-rotation')
    if not math.isfinite(scale) or scale <= 0:
        issues.append('Invalid similarity scale')
        return
    if args.scale_range and not args.scale_range[0] <= scale <= args.scale_range[1]:
        issues.append('Scale outside --scale-range')
    if n < 3:
        return
    w,h = row['detail']['size_px']
    hull = cv2.convexHull(a.astype(np.float32))
    area = cv2.contourArea(hull)/(w*h)
    row['inlier_hull_fraction_detail'] = area
    if area < .01:
        issues.append('Inliers cover less than 1% of the detail image or are nearly collinear')

    # Use the length of the similarity basis, not its cosine-weighted X entry.
    # Retest the intended axis-aligned mapping after discarding rotation.
    offset = np.median(b - scale*a,axis=0)
    residual = np.linalg.norm(scale*a + offset - b,axis=1)
    row['residual_px'] = dict(zip(('median','p95','maximum'),
                                    np.percentile(residual,[50,95,100]).tolist()))
    if row['residual_px']['p95'] > args.tolerance:
        issues.append('Scale and translation alone exceed the full-image pixel tolerance')
    if not issues:
        row.update(result='PASS',scale=scale,offset_px=offset.tolist())


def register(label, full, detail, args):
    row = dict(label=label, result='REVIEW', full={}, detail={}, issues=[],
               scale=None, offset_px=None)
    try:
        a = features(Path(detail),row['detail'],args.max_side)
        b = features(Path(full),row['full'],args.max_side)
        solve(matches(a,b),row,args)
    except (OSError,ValueError,cv2.error) as exc:
        row['issues'].append(str(exc))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair', nargs=3, action='append', required=True,
                        metavar=('LABEL','FULL','DETAIL'))
    parser.add_argument('--max-rotation',type=float,default=1.,help='Absolute rotation limit in degrees')
    parser.add_argument('--scale-range',nargs=2,type=float,metavar=('LOW','HIGH'),
                        help='Optional expected range for full pixels per detail pixel')
    parser.add_argument('--tolerance',type=float,default=2.,help='RANSAC threshold and p95 limit in full-image pixels')
    parser.add_argument('--min-inliers',type=int,default=12)
    parser.add_argument('--max-side',type=int,default=3072,help='Working image long-side limit for SIFT only')
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--strict',action='store_true',help='Exit nonzero after writing a REVIEW report')
    args = parser.parse_args()
    labels = [p[0].strip() for p in args.pair]
    if not all(labels) or len(set(labels)) != len(labels):
        parser.error('Use distinct nonempty view labels')
    if not 0 <= args.max_rotation <= 180 or not 0 < args.tolerance < math.inf:
        parser.error('Use 0..180 degrees and a positive finite tolerance')
    if args.min_inliers < 3 or args.max_side < 64:
        parser.error('Minimum supported --min-inliers is 3 and --max-side is 64')
    if args.scale_range and not 0 < args.scale_range[0] <= args.scale_range[1] < math.inf:
        parser.error('Require 0 < LOW <= HIGH for the scale range')
    if args.out.suffix.lower() != '.json' or args.out.exists():
        parser.error('Provide a new .json output path')
    cv2.setNumThreads(4)
    cv2.setRNGSeed(0)
    rows = [register(*pair,args) for pair in args.pair]
    result = 'PASS' if all(r['result']=='PASS' for r in rows) else 'REVIEW'
    data = dict(result=result,opencv=cv2.__version__,
                mapping='full_px = scale * detail_px + offset_px',
                coordinates='Original image pixels. Top-left pixel centre (0,0), +X right, +Y down. Positive angles clockwise.',
                note='Independent fits. Use only PASS mappings. Inlier errors are measured on matched features, not the entire silhouette or model.',
                settings={k:v for k,v in vars(args).items() if k not in ('out','pair','strict')},
                views=rows)
    text = json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf-8') as f:
        f.write(text+'\n')
    for r in rows:
        if r['issues']:
            print(r['label'],'REVIEW',', '.join(r['issues']))
        else:
            print(r['label'],'PASS',f"scale={r['scale']:.8f}",
                  'offset_px=',np.round(r['offset_px'],3).tolist(),
                  f"rotation_deg={r['rotation_deg']:.5f}",
                  f"inliers={r['inliers']}/{r['correspondences']}",
                  f"p95_px={r['residual_px']['p95']:.3f}")
    if args.strict and result != 'PASS':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
