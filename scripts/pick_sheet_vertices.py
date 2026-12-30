"""Blender 4.5. Find possible vertex correspondences for a neutral mesh, without fitting it.
Run with -- --source base.blend --mesh Skin --sheet original.png --marks points.json --out NEW_FOLDER.
The HTML is a local inspection tool. Candidates are hypotheses, never scored landmarks.
"""
import argparse
import base64
import json
from pathlib import Path
import sys

import bpy
import numpy as np

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sheet_space import Sheet, NAMES, require, number
from fit_landmarks import points, fingerprint, sha, load, marks, visible, occlusion_mesh


def propose(sheet, source, mesh, p, radius, limit):
    require(len(p) and np.isfinite(p).all(),'Invalid mesh coordinates')
    require(0<radius<=max(sheet.w,sheet.h) and type(limit) is int and 1<=limit<=24,'Invalid search size')
    tree=occlusion_mesh(mesh,p)
    uv={k:sheet.project(k,p) for k in NAMES}
    work=[]
    reserved=set()
    for m in source['landmarks']:
        ids=m.get('vertices')
        if ids is not None:
            require(isinstance(ids,list) and len(ids)>0 and all(type(i) is int and 0<=i<len(p) for i in ids),'Invalid existing index')
            reserved.update(ids)
    free=iter(j for j in range(len(p)) if j not in reserved)
    for m in source['landmarks']:
        require(m.get('vertices') is not None or m.get('role')!='pin','Specify pin vertices by hand')
        if 'vertices' not in m:
            k=next(free,None)
            require(k is not None,'Too many marks')
            work.append(dict(m,vertices=[k]))
        else:
            work.append(m)
    checked=marks(sheet,dict(source,landmarks=work),len(p))
    reports=[]
    for i,(m,q) in enumerate(zip(source['landmarks'],checked)):
        if 'vertices' in m:
            continue
        views=list(m['pixels'])
        errors=np.stack([np.linalg.norm(uv[v]-m['pixels'][v],axis=1) for v in views],axis=1)
        rms=np.sqrt((errors**2).mean(axis=1))
        eligible=np.max(errors,axis=1)<=radius
        if 'centerline_mm' in m:
            band=number(m['centerline_mm'],'centerline_mm')
            require(band>=0,'Set a non-negative distance to the sagittal plane')
            eligible &= np.abs(p[:,0])<=band
        keep=np.flatnonzero(eligible)
        idx=keep[np.argsort(rms[keep],kind='stable')]
        usable=[int(j) for j in idx if int(j) not in reserved]
        found=[]
        # Cap per mark. Do not let a vertically aligned point on the back win by distance alone.
        pool=usable[:max(160,limit*8)]
        for j in pool:
            blocked={}
            for k in views:
                hit=visible(tree,p[j],k,sheet)
                if hit is not None:
                    blocked[k]=hit
            found.append(dict(vertex=j,rms_px=round(float(rms[j]),4),
                error_px={k:round(float(e),4) for k,e in zip(views,errors[j])},
                xyz_mm=p[j].round(4).tolist(),projected={k:uv[k][j].round(3).tolist() for k in NAMES},
                hit_toward_camera_mm=blocked))
        found.sort(key=lambda a:(len(a['hit_toward_camera_mm']),a['rms_px'],a['vertex']))
        flags=[]
        if q['conflicts']: flags.append('CONFLICT')
        if len(q['target'])!=3: flags.append('UNOBSERVED_AXIS')
        if not found: flags.append('NO_CANDIDATE')
        if found and found[0]['hit_toward_camera_mm']: flags.append('POSSIBLE_OCCLUSION')
        if len(found)>1 and len(found[0]['hit_toward_camera_mm'])==len(found[1]['hit_toward_camera_mm']) and found[1]['rms_px']-found[0]['rms_px']<1.:
            flags.append('AMBIGUOUS')
        reports.append(dict(index=i,name=q['name'],role=q['role'],views=views,flags=flags,
            unobserved=''.join(k for j,k in enumerate('XYZ') if j not in q['target']),
            conflict_axes=q['conflicts'],searched=len(pool),in_radius=len(usable),candidates=found[:limit],alternatives=found[limit:]))
    require(len(reports)>0,'Omit vertices on the marks you want to look up')
    return reports,uv,tree


def local_edges(sheet, mesh, p, tree, report, uv):
    # Draw only local edges whose two ends are visible, plus the candidate points themselves.
    # Keep all projections, including unmarked views. Omitted edges are not evidence of a hole.
    edges=np.empty((len(mesh.edges),2),dtype=np.int32)
    mesh.edges.foreach_get('vertices',edges.ravel())
    out={}
    for view in NAMES:
        xy=uv[view]
        nearby=np.zeros(len(p),dtype=bool)
        # Include alternatives, grouping nearby centres in 24 px cells for dense meshes.
        cells=set()
        for item in report:
            for c in item['candidates']+item['alternatives']:
                cells.add(tuple(np.round(xy[c['vertex']]/24).astype(int)))
        for cell in cells:
            nearby|=np.max(np.abs(xy-np.asarray(cell)*24),axis=1)<=72
        keep=np.zeros(len(p),dtype=bool)
        for j in np.flatnonzero(nearby):
            keep[j]=visible(tree,p[j],view,sheet) is None
        good=edges[keep[edges].all(axis=1)]
        out[view]=xy[good].reshape(-1,4).round(2).tolist()
    return out


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ('source','sheet','marks','out'):
        ap.add_argument('--'+arg,type=Path,required=True)
    ap.add_argument('--mesh',required=True)
    ap.add_argument('--radius-px',type=float,default=14.)
    ap.add_argument('--limit',type=int,default=8)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(bpy.app.background and not a.out.exists(),'Background only. Select a fresh output directory')
    original=sha(a.source)
    mark_id=sha(a.marks)
    cfg=json.loads(a.marks.read_text(encoding='utf-8-sig'))
    sheet=Sheet(cfg,a.sheet)
    require('sha256' in cfg and a.sheet.read_bytes()[:8]==bytes.fromhex('89504e470d0a1a0a'),'Use the hashed sheet PNG')
    require(cfg.get('neutral_verified') is True and isinstance(cfg.get('pose_note'),str) and cfg['pose_note'].strip(),
            'Verify and describe the neutral pose first')
    ob=load(a.source.resolve(),a.mesh)
    img=bpy.data.images.load(str(a.sheet.resolve()),check_existing=False)
    require(list(img.size)==cfg['page'],'Wrong original dimensions')
    bpy.data.images.remove(img)
    meta=dict(mesh=ob.name,count=len(ob.data.vertices),layout_sha256=fingerprint(ob.data),source_sha256=original)
    require(all(k not in cfg or cfg[k]==v for k,v in meta.items()),'Stale file or vertex mapping')
    p=points(ob)
    report,uv,tree=propose(sheet,cfg,ob.data,p,a.radius_px,a.limit)
    local=local_edges(sheet,ob.data,p,tree,report,uv)
    data=dict(status='MANUAL_REVIEW',sheet_sha256=sheet.digest,marks_sha256=mark_id,
              frame=bpy.context.scene.frame_current,registration=sheet.calibration(),**meta,
              radius_px=a.radius_px,limit=a.limit,proposals=report)
    js=json.dumps(dict(reports=report,edges=local,src=dict(cfg,**meta)),ensure_ascii=False,allow_nan=False,
                  separators=(',',':')).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    page=(Path(__file__).resolve().parents[1]/'assets'/'pick-vertices.html').read_text(encoding='utf-8')
    page=page.replace('@@SHEET@@',base64.b64encode(a.sheet.read_bytes()).decode('ascii')).replace('@@DATA@@',js)
    require(sha(a.source)==original and sha(a.sheet)==sheet.digest and sha(a.marks)==mark_id,'Input changed')
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/'candidates.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
    (a.out/'choose.html').write_text(page,encoding='utf-8')
    print('MANUAL_REVIEW',len(report),'unassigned landmarks, no automatic selection.')

if __name__=='__main__':
    main()
