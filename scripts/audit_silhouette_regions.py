"""Measure local silhouette differences on the unchanged --proof sheet grid."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from proof import CAMERAS, paper_mask, pixels


def region(target, model, x0, x1, y0, y1):
    ref = target[y0:y1, x0:x1]
    obj = model[y0:y1, x0:x1]
    both = int(np.count_nonzero(ref & obj))
    extra = int(np.count_nonzero(obj)) - both
    missing = int(np.count_nonzero(ref)) - both
    union = both + extra + missing
    return dict(x=[x0, x1], y=[y0, y1], intersection_px=both, union_px=union,
                model_only_px=extra, sheet_only_px=missing,
                iou_pct=round(100 * both / union, 2) if union else None)


def audit(folder, sheet, view, x_range, bands):
    meta = json.loads((folder / 'proof.json').read_text(encoding='utf-8-sig'))
    digest = hashlib.sha256(sheet.read_bytes()).hexdigest()
    if digest != meta['reference_sha256'].lower():
        raise ValueError('Sheet SHA256 differs from proof.json')
    ref = pixels(sheet)
    H, W = ref.shape[:2]
    centers = meta['centers']
    if len(centers) != 3 or not (0 < centers[0] < centers[1] < centers[2] < W):
        raise ValueError('Invalid view centers in proof.json')
    if x_range is not None and not 0 <= x_range[0] < x_range[1] <= W:
        raise ValueError(f'Expected 0 <= X0 < X1 <= {W}')
    for y0, y1 in bands:
        if not 0 <= y0 < y1 <= H:
            raise ValueError(f'Expected 0 <= Y0 < Y1 <= {H}')

    i = CAMERAS.index(view)
    source = meta['views'][view]
    image = folder / (view + '.png')
    alpha = pixels(image)[:, :, 3]
    h, w = alpha.shape
    if source['cropped'] or (alpha[[0, -1], :] > .5).any() or (alpha[:, [0, -1]] > .5).any():
        raise ValueError('Clipped projection. Regenerate --proof before measuring')

    # Match proof.measure exactly. Only the reference is split at neighboring
    # center midpoints. Object spill across a split still counts in the full view.
    y = np.floor((np.arange(H) + .5) * h / H).astype(int)
    x = np.floor((np.arange(W) + .5 - centers[i]) * h / H + w * .5).astype(int)
    model = (alpha[y[:, None], x.clip(0, w-1)] > .5) & (x >= 0) & (x < w)
    ink = paper_mask(ref[:, :, :3])
    if ref.shape[2] == 4:
        ink &= ref[:, :, 3] > .35
    cuts = [0, round(.5 * (centers[0] + centers[1])),
            round(.5 * (centers[1] + centers[2])), W]
    target = ink.copy()
    target[:, :cuts[i]] = False
    target[:, cuts[i+1]:] = False
    full = region(target, model, 0, W, 0, H)
    if any(full[key] != source[key] for key in ('intersection_px', 'union_px')):
        raise ValueError('Projection counts differ from proof.json. Check the image and version')

    # Explicit X bounds replace automatic splits and apply equally to both images.
    if x_range is not None:
        target = ink
    x0, x1 = x_range or (0, W)
    rows = [region(target, model, x0, x1, y0, y1) for y0, y1 in bands or [(0, H)]]
    return dict(proof=str(folder), model_file=meta.get('file'), sheet=str(sheet),
                reference_sha256=digest, projection_sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
                page=[W, H], view=view, center_x=centers[i], baseline=meta['baseline'],
                proof_reference_x=cuts[i:i+2], explicit_x=x_range, full_view=full, regions=rows,
                note='Original sheet pixels, top-left origin, half-open ranges. '
                     'IoU uses approximate silhouettes only. Empty union has null IoU.')


def main():
    if not bpy.app.background:
        raise RuntimeError('Run in a separate Blender background process')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('proof_dir', type=Path)
    parser.add_argument('--sheet', type=Path, required=True, help='Original PNG')
    parser.add_argument('--view', choices=CAMERAS, required=True)
    parser.add_argument('--x', type=int, nargs=2, metavar=('X0', 'X1'))
    parser.add_argument('--band', type=int, nargs=2, action='append', default=[],
                        metavar=('Y0', 'Y1'), help='Half-open Y range, repeatable')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    if args.out.exists() or args.out.suffix.lower() != '.json':
        raise FileExistsError('Provide a new .json output path')
    report = audit(args.proof_dir.resolve(), args.sheet.resolve(), args.view, args.x, args.band)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf-8') as f:
        f.write(text + '\n')
    print(text)


if __name__ == '__main__':
    main()
