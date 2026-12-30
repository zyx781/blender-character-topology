"""Create a local camera-wire review. Images stay external and unchanged.
Example: python view_cage.py wires.json --pair front ref.png bare.png --out check.html
The review HTML should move together with the referenced images.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from urllib.parse import quote
from PIL import Image


def reference(path, view, parent):
    p=Path(path).resolve(strict=True)
    with Image.open(p)as im:
        if im.format!='PNG' or getattr(im,'n_frames',1)!=1:
            raise ValueError('Supply a still PNG')
        width,height=im.size
        if abs(width*view['height']/view['width']-height)>.501:
            raise ValueError('PNG aspect does not match the camera gate: '+p.name)
        im.verify()
    try:
        uri=quote(Path(os.path.relpath(p,parent)).as_posix(),safe='/')
    except ValueError:
        uri=p.as_uri()
    return dict(name=p.name,src=uri,size=[width,height],sha256=hashlib.sha256(p.read_bytes()).hexdigest())


def lines(entry):
    result=[]
    for seg in entry['segments']:
        if len(seg)!=4 or any(type(v) not in (int,float)or not math.isfinite(v)for v in seg):
            raise ValueError('Invalid projection')
        result.append('M{} {}L{} {}'.format(*seg))
    return ''.join(result)


def build(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('json',type=Path)
    p.add_argument('--pair',action='append',nargs=3,required=True,metavar=('CAMERA','REFERENCE','BASE'))
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args(argv)
    if args.out.exists():raise FileExistsError(args.out)
    doc=json.loads(args.json.read_text('utf-8-sig'))
    if doc['origin']!='top-left':raise ValueError('Unknown origin')
    if not doc['sourceUnchanged']:raise ValueError('Model changed during extraction')
    if len({k[0]for k in args.pair})!=len(args.pair):raise ValueError('Duplicate camera')
    pages=[]
    for cam,ref,base in args.pair:
        v=doc['cameras'][cam]
        w,h=v['width'],v['height']
        if not all(math.isfinite(j)and j>0 for j in (w,h)):raise ValueError('Invalid gate dimensions')
        a=reference(ref,v,args.out.parent.resolve())
        b=reference(base,v,args.out.parent.resolve())
        if a['size']!=b['size']:raise ValueError('PNG dimensions differ')
        pages.append(dict(camera=cam,w=w,h=h,reference=a,base=b,
                          cage=lines(v['layers']['cage']),surface=lines(v['layers']['outline']),
                          extra=''.join(lines(x)for x in v['extra'].values())))
    context={k:doc[k]for k in ('source','sha256','object','frame','basisVertices','evaluatedVertices','activeKeys','viewportRenderDifferences')}
    context['pages']=pages
    raw=json.dumps(context,allow_nan=False,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    template=Path(__file__).resolve().parent.parent/'assets/cage-view.html'
    text=template.read_text('utf-8-sig')
    if text.count('%%CAGE_DATA%%')!=1:raise ValueError('Invalid HTML template')
    args.out.parent.mkdir(exist_ok=True,parents=True)
    with args.out.open('x',encoding='utf8')as f:f.write(text.replace('%%CAGE_DATA%%',raw))
    print('VIEWS',len(pages),args.out.name)


if __name__=='__main__':
    build()

