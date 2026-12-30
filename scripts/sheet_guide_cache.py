"""Reuse only local, unmodified detection JSON from an identical completed run."""
import hashlib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import sys
from detect_sheet_body import CHECKPOINT
from detect_sheet_face import WEIGHTS,make_page

SOURCES=('detect_sheet_body.py','occlusion_sheet.py','sheet_space.py','detect_sheet_face.py',
         'sheet_guide_cache.py','sheet_iris.py','one_sheet.py')
FILES=('measurement/marks.json','measurement/body_predictions.json','measurement/pose.json',
       'study/guides/body.json','study/guides/diagnostics.json','study/guides/face.json')


def digest(path):
    with path.open('rb') as f:
        h=hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
        return h.hexdigest()


def runtime():
    home=Path(__file__).resolve().parent
    detector=importlib.util.find_spec('anime_face_detector')
    if detector is None:raise ValueError('Use the anime-sheet environment')
    package=Path(detector.origin).parent
    versions={}
    for name in ('torch','numpy','onnxruntime','onnxruntime-gpu','opencv-python','opencv-python-headless'):
        try:versions[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:pass
    return dict(code={k:digest(home/k) for k in SOURCES},
                detector={p.relative_to(package).as_posix():digest(p) for p in package.rglob('*.py')},
                versions=versions,python=sys.version)


def identity(image,pose,face,height):
    if digest(pose)!=CHECKPOINT or digest(face)!=WEIGHTS:
        raise ValueError('Unexpected detection checkpoints')
    return dict(version=1,sheet=digest(image),stem=image.stem,height_cm=height,
                body_weights=CHECKPOINT,face_weights=WEIGHTS,runtime=runtime())


def store(root,key):
    if key['runtime']!=runtime():
        print('Detector changed during the run; not indexing guides.',file=sys.stderr)
        return
    if key['sheet']!=json.loads((root/'summary.json').read_text('utf8'))['sheet_sha256']:
        raise ValueError('Sheet changed during detection')
    index=dict(identity=key,files={k:digest(root/k) for k in FILES+('summary.json',)})
    with (root/'guide-index.json').open('x',encoding='utf8') as f:
        json.dump(index,f,ensure_ascii=False,indent=2)


def reuse(old,root,key):
    # Verify all bytes before copying any. Never load cached Python, Blender or HTML.
    index=json.loads((old/'guide-index.json').read_text('utf8'))
    if index['identity']!=key:
        raise ValueError('Different image, capture settings, model or detector. Rerun without --reuse-guides.')
    content={}
    for name in FILES+('summary.json',):
        raw=(old/name).read_bytes()
        if index['files'][name]!=hashlib.sha256(raw).hexdigest():
            raise ValueError('Guide changed: '+name)
        content[name]=raw
    info=json.loads(content['summary.json'])
    if info['status']!='study_pending_review' or info['sheet_sha256']!=key['sheet']:
        raise ValueError('Not an eligible complete study')
    marks=json.loads(content['measurement/marks.json'])
    if marks['sha256']!=key['sheet']:
        raise ValueError('Measurement belongs to a different sheet')
    for name in FILES:
        dest=root/name.replace('study/guides/','pending-guides/')
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as f:f.write(content[name])
    return marks,info['review_joints']


def finish(root,image):
    folder=root/'pending-guides'
    body,face,diag=[json.loads((folder/name).read_text('utf8')) for name in
                    ('body.json','face.json','diagnostics.json')]
    make_page(image,folder,body,face,diag)
    folder.rename(root/'study/guides')
