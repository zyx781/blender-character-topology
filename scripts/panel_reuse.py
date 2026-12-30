"""Local, data-only cache for the panel recognizers. Never reuses a mesh, HTML, or a check."""
import ast
import base64
import ctypes
import hashlib
import importlib.metadata
import json
import struct
import sys
import tempfile
from pathlib import Path
from sheet_guide_cache import identity, digest
from sheet_space import require

INDEX='panel-index.json'
FILES=('registered.png','panels.json','registration.json','markers.json','source_face_points.json',
       'window.json','face/body.json','face/diagnostics.json','face/face.json')
OPTIONAL=('body/pose.json','body/body_predictions.json','body/marks.json','body/body_evidence.json')
HOME=Path(__file__).resolve().parent


def _runtime_code():
    # Follow the local Python imports, including lazy imports inside measurement functions.
    pending=['sheet_body_evidence','sheet_occlusion','panel_reuse','find_sheet_panels','prepare_sheet_panels','detect_sheet_face','detect_sheet_body']
    result={}
    while pending:
        name=pending.pop()
        path=HOME/(name+'.py')
        if name in result or not path.is_file():continue
        raw=path.read_bytes()
        result[name]=hashlib.sha256(raw).hexdigest()
        for node in ast.walk(ast.parse(raw)):
            if isinstance(node,ast.Import):pending.extend(a.name.split('.')[0] for a in node.names)
            elif isinstance(node,ast.ImportFrom) and node.module:pending.append(node.module.split('.')[0])
    return result


def panel_identity(src,models,height):
    models=Path(models)
    path=Path(src).resolve(strict=True)
    require(140<=height<=211,'Check nominal height')
    key=identity(path,models/'rtmpose.onnx',models/'hrnetv2.safetensors',float(height))
    key.update(panel_version=1,source=str(path),panel_code=_runtime_code(),
               python_path=str(Path(sys.executable).resolve()))
    for module in ('Pillow','safetensors','torchvision','scipy'):
        try:key['runtime']['versions'][module]=importlib.metadata.version(module)
        except importlib.metadata.PackageNotFoundError:pass
    return key


def _dpapi(raw,seal):
    """Bind an index digest to this local Windows user without storing an application key."""
    if sys.platform!='win32':raise ValueError('Local panel index requires Windows')
    class Blob(ctypes.Structure):
        _fields_=[('size',ctypes.c_uint32),('buf',ctypes.c_void_p)]
    data=ctypes.create_string_buffer(raw)
    inp=Blob(len(raw),ctypes.addressof(data))
    out=Blob()
    api=ctypes.windll.crypt32
    func=api.CryptProtectData if seal else api.CryptUnprotectData
    # Disallow interactive prompts. The blob contains a digest only.
    if not func(ctypes.byref(inp),None,None,None,None,1,ctypes.byref(out)):
        raise ValueError('Panel index is damaged or belongs to another Windows account')
    try:return ctypes.string_at(out.buf,out.size)
    finally:ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.buf))


def _signature(info):
    raw=json.dumps(info,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return hashlib.sha256(b'sheet-panels-v1\0'+raw).digest()


def _snapshot(folder,key):
    # Fixed local names only. Never follow filenames supplied by a serialized index.
    files={}
    for name in FILES+OPTIONAL:
        p=folder/name
        if name in OPTIONAL and not p.exists():continue
        require(p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(folder.resolve()),'Missing or redirected: '+name)
        require(p.stat().st_size<=(420000000 if name.endswith('.png') else 8000000),'Unexpected file size')
        files[name]=p.read_bytes()
    return files,dict(identity=key,files={n:hashlib.sha256(b).hexdigest() for n,b in files.items()})


def _validate(files,key):
    def obj(name):
        result=json.loads(files[name])
        require(isinstance(result,dict),'Malformed panel data: '+name)
        return result
    panels=obj('panels.json')
    reg=obj('registration.json')
    summary=obj('markers.json')
    face=obj('face/face.json')
    window=obj('window.json')
    body=obj('face/body.json')
    original=obj('source_face_points.json')
    sha=hashlib.sha256(files['registered.png']).hexdigest()
    require(reg['sha256']==sha==summary['registered_sha256']==face['sheet_sha256']==body['sha256']==window['sha256'],
            'Mixed registration and measurement files')
    require(panels['sha256']==reg['source_sha256']==original['source_sha256']==key['sheet'] and
            original['sheet']==reg['source']==key['source'],'Source sheet differs')
    require(reg['scale']==1 and panels['status']=='candidate' and reg['profile'] in ('left','right'),
            'Only automatically registered sheets are eligible')
    image=files['registered.png']
    require(image[:8]==b'\x89PNG\r\n\x1a\n' and list(struct.unpack('>II',image[16:24]))==reg['page']==window['page']==body['page'],
            'Invalid registered frame')
    for name in ('front','side','back'):
        view=reg['views'][name]
        dx,dy=view['source_to_registered']
        require(view['registered_to_source']==[-dx,-dy] and
                [x+d for x,d in zip(view['source_bbox'],[dx,dy,dx,dy])]==view['bbox'] and
                panels['views'][name]['status'] not in ('manual','review'),'Panel mapping needs review')
    height=100*window['height_m']*(reg['floor']-reg['views']['front']['bbox'][1])/(reg['floor']-window['skull'])
    require(abs(height-key['height_cm'])<1e-5 and window['height_m']==body['height_m'] and
            body['markers_only'] is True and reg['profile']==window['profile']==body['profile'],'Changed metric frame')
    require(summary['face'] in ('candidate','review') and summary['body'] in ('candidate','review','blocked')
            and obj('face/diagnostics.json')['model_sha256']==key['face_weights'],'Incomplete face data')
    if summary['body']!='blocked':require('body/marks.json' in files,'Missing body measurement')
    for name in OPTIONAL:
        if name in files:
            data=obj(name)
            require(data.get('sha256',sha)==sha and data.get('model_sha256',key['body_weights'])==key['body_weights'],
                    'Body data differs')
    return summary


def index_panels(src,p,models,height,key):
    """Only the caller completing fresh detection can register a result. Do not upgrade legacy folders."""
    p=Path(p)
    try:
        if key!=panel_identity(src,models,height):raise ValueError('Detector changed while running')
        files,info=_snapshot(p,key)
        _validate(files,key)
        record=dict(index=info,receipt=base64.b64encode(_dpapi(_signature(info),True)).decode('ascii'))
        with (p/INDEX).open('x',encoding='utf8') as f:json.dump(record,f,ensure_ascii=False,indent=2)
    except (ValueError,OSError,KeyError,TypeError,ArithmeticError,struct.error) as exc:
        print('Panel result not indexed:',exc,file=sys.stderr)


def reuse_panels(src,p,models,height,prior):
    """Copy a validated in-memory snapshot atomically into a new work folder."""
    p=Path(p);old=Path(prior).resolve()
    if not (old/INDEX).is_file():old=old/'registered'/'panels'
    if p.exists():raise FileExistsError('Choose an unused panel folder')
    try:
        marker=old/INDEX
        require(marker.is_file() and marker.stat().st_size<1000000,'No compatible local panel index')
        receipt=marker.read_bytes()
        record=json.loads(receipt)
        info=record['index']
        require(_dpapi(base64.b64decode(record['receipt'],validate=True),False)==_signature(info),'Index edited')
        key=panel_identity(src,models,height)
        require(key==info['identity'],'Changed source, detector, dependency, model or height')
        files,current=_snapshot(old,key)
        require(current==info,'Panel data has changed')
        summary=_validate(files,key)
    except (ValueError,OSError,KeyError,TypeError,ArithmeticError,struct.error) as exc:
        raise ValueError('Cannot reuse panels. Rerun without --reuse-guides. '+str(exc)) from exc
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='panel-',dir=p.parent) as temp:
        folder=Path(temp)/'validated'
        for name,data in files.items():
            dest=folder/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as f:f.write(data)
        (folder/INDEX).write_bytes(receipt)
        folder.rename(p)
    return summary
