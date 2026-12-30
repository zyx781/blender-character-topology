"""Blender 4.5. Compare evaluated, unrendered triangles against their original sheet.
The output HTML overlays projected geometry. No image warp, camera fit or similarity aggregate.
"""
import argparse
import base64
import hashlib
import html
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sheet_space import Sheet, NAMES, require, number
from proof import pixels, paper_mask


def raster(polys, w, h):
    """Exact union of orthographic triangles, scan-converted at pixel centres."""
    require(np.isfinite(polys).all(), 'Bad projection')
    require(w*h<=40_000_000 and w>=1 and h>=1, 'Use a smaller proof grid')
    bits=np.zeros((h,w+1),dtype=np.int32)
    for offset in range(0,len(polys),8192):
        piece=polys[offset:offset+8192]
        a,b,c=piece[np.arange(len(piece))[:,None],np.argsort(piece[:,:,1],axis=1)].transpose(1,0,2)
        def edge(p,q):
            return np.divide(q[:,0]-p[:,0],q[:,1]-p[:,1],out=np.zeros(len(p)),where=p[:,1]!=q[:,1])
        def rows(y):
            return np.ceil(np.clip(y-.5,0,h)).astype(int)
        ac=edge(a,c)
        for u,v in ((a,b),(b,c)):
            start,stop=rows(u[:,1]),rows(v[:,1])
            counts=stop-start
            if not np.any(counts):
                continue
            if counts.sum()>2_000_000:
                # Rare pathological tessellations: keep memory bounded.
                raise ValueError('Too many scan segments per batch. Reduce grid or mesh density.')
            k=np.repeat(np.arange(len(u)),counts)
            r=start[k]+np.arange(len(k))-(np.cumsum(counts)-counts)[k]
            x=a[k,0]+(r+.5-a[k,1])*ac[k]
            y=u[k,0]+(r+.5-u[k,1])*edge(u,v)[k]
            left=np.ceil(np.clip(np.minimum(x,y)-.5,0,w)).astype(int)
            right=np.ceil(np.clip(np.maximum(x,y)-.5,0,w)).astype(int)
            np.add.at(bits,(r,left),1)
            np.add.at(bits,(r,right),-1)
    return np.cumsum(bits[:,:w],axis=1,dtype=np.int32)>0


def geometry(cfg):
    selected=cfg['objects']
    require(isinstance(selected,list) and selected and all(isinstance(n,str) for n in selected)
            and len(set(selected))==len(selected),'List every visible mesh once')
    visible={o.name for o in bpy.context.scene.objects if o.type=='MESH' and o.visible_get()}
    excluded=cfg.get('omit',{})
    require(isinstance(excluded,dict) and all(isinstance(why,str) and why.strip() for why in excluded.values()),
            'Every omitted visible mesh needs a reason')
    diff=visible.symmetric_difference(set(selected)|set(excluded))
    require(not diff and set(selected).isdisjoint(excluded),'Unmatched visible meshes '+str(sorted(diff)))
    require(not any(o.visible_get() and (o.type in ('CURVE','FONT','SURFACE','META','VOLUME','CURVES')
                or o.instance_type!='NONE') for o in bpy.context.scene.objects),'Convert visible non-mesh layers or instances on a copy first')
    graph=bpy.context.evaluated_depsgraph_get()
    require(not any(o.is_instance for o in graph.object_instances),'Realize evaluated instances on a proof copy first')
    parts=[]
    for name in selected:
        o=bpy.context.scene.objects[name].evaluated_get(graph)
        me=o.to_mesh()
        try:
            me.calc_loop_triangles()
            xyz=np.empty((len(me.vertices),3),np.float32)
            indices=np.empty((len(me.loop_triangles),3),np.int32)
            me.vertices.foreach_get('co',xyz.ravel())
            me.loop_triangles.foreach_get('vertices',indices.ravel())
            require(len(indices)>0,'No triangles for '+name)
            world=np.asarray(o.matrix_world)
            parts.append(((xyz@world[:3,:3].T+world[:3,3])*1000)[indices])
        finally:
            o.to_mesh_clear()
    ranges={}
    start=0
    for name,part in zip(selected,parts):
        ranges[name]=(start,start+len(part))
        start+=len(part)
    return np.concatenate(parts), ranges


def stats(target, model, box):
    x,y,X,Y=box
    a,b=target[y:Y,x:X],model[y:Y,x:X]
    both=int((a&b).sum())
    union=int((a|b).sum())
    missing=int(a.sum())-both
    extra=int(b.sum())-both
    def rows(a,b):
        # Worst scan lines ranked by unmatched width, including interior gaps.
        counts=np.count_nonzero(a^b,axis=1)
        idx=np.argsort(-counts,kind='stable')[:3]
        return [[int(y+i),int(counts[i])] for i in idx if counts[i]]
    return dict(box=box,both=both,ref_only=missing,mesh_only=extra,
                iou_pct=round(100*both/union,2) if union else None,largest_y_and_mismatch_px=rows(a,b))


def path(m):
    # A run-length SVG visualization of metrics, not an edited copy of the original.
    yy,xx=np.nonzero(np.diff(np.pad(m,((0,0),(1,1))),axis=1))
    return ''.join('M%d %dh%dv1H%dz'%(x,y,e-x,x) for x,y,e in zip(xx[::2],yy[::2],xx[1::2]))


def white_masks(ref, cfg):
    """Anchor the cut to blank paper, never to the projected mesh. For uniform, opaque sheets only."""
    samples=cfg['paper_samples']
    require(isinstance(samples,list) and len(samples)>=2, 'Mark two or more blank rectangles on separate margins')
    require(ref[:,:,3].min()>.99, 'Use alpha for transparent sheets')
    def zone(t):
        require(len(t)==4 and all(type(v) is int for v in t) and
                0<=t[0]<t[2]<=ref.shape[1] and 0<=t[1]<t[3]<=ref.shape[0] and
                (t[2]-t[0])*(t[3]-t[1])>=400, 'Bad blank paper sample')
        return ref[t[1]:t[3],t[0]:t[2],:3].reshape(-1,3)
    for k,(x1,y1,x2,y2) in enumerate(samples):
        require(all(max(x1,u)>=min(x2,U) or max(y1,v)>=min(y2,V) for u,v,U,V in samples[:k]),'Use distinct blank patches')
    paper=np.vstack([zone(t) for t in samples])
    center=np.median(paper,axis=0)
    distance=np.max(np.abs(paper-center),axis=1)
    d=float(np.max(distance))
    require(np.min(center)>.86 and d<.05,'Blank samples contain lines or uneven paper. Supply a verified alpha reference.')
    diff=np.max(np.abs(ref[:,:,:3]-center),axis=2)
    bounds=[d+.005,d+.015,d+.035]
    return (diff>bounds[1],{'blank_low':diff>bounds[0],'blank_high':diff>bounds[2]},
            {'sample_rects':samples,'median_blender_rgb':center.tolist(),'max_deviation':d,'contrast_limits':bounds})


def sensitivity(ref,mode):
    if mode=='alpha':
        return {'alpha_'+str(k):ref[:,:,3]>=k for k in (.35,.65)}
    rgb=ref[:,:,:3]
    n=max(4,rgb.shape[1]//30)
    bg=np.median(np.concatenate([rgb[:,n//2:n,:],rgb[:,-n:-n//2,:]],axis=1),axis=1)
    contrast=np.max(bg[:,None,:]-rgb,axis=2)
    tinted=(np.ptp(rgb,axis=2)>=.076)|(rgb.min(2)<=.27)
    return {'contrast_'+str(k):((contrast>k)|tinted)&(ref[:,:,3]>.35) for k in (.055,.15)}


def extra_sources(projected, parts, model, target, regions):
    # Overlapping projections are diagnostic, never added to the total.
    mask=model&~target
    height,width=mask.shape
    groups={name:[] for name in regions}
    if not mask.any():
        return groups
    for name,(start,stop) in parts.items():
        t=projected[start:stop]
        x,y=np.maximum(0,np.floor(t.min(axis=(0,1)))).astype(int)
        X,Y=np.minimum([width,height],np.ceil(t.max(axis=(0,1)))).astype(int)
        if X<=x or Y<=y or not mask[y:Y,x:X].any():
            continue
        hit=raster(t-[x,y],int(X-x),int(Y-y))&mask[y:Y,x:X]
        for tag,area in regions.items():
            l,b,r,u=area['box']
            l,r=max(x,l),min(X,r)
            b,u=max(y,b),min(Y,u)
            if l<r and b<u:
                n=int(hit[b-y:u-y,l-x:r-x].sum())
                if n>0:
                    groups[tag].append([name,n])
    return {tag:sorted(v,key=lambda item:-item[1]) for tag,v in groups.items()}


def shared_outline(sheet, masks, tri, box):
    """One XZ lattice for a front and a reversed back. Values are conditional on
    the mark-up, threshold and crop; internal details are deliberately ignored."""
    require(isinstance(box,list) and len(box)==4,'Expected [xmin,zmin,xmax,zmax] in mm')
    left,floor,right,top=[number(x,'common box') for x in box]
    scale=sheet.ppm/1000
    w,h=round((right-left)*scale),round((top-floor)*scale)
    require(min(w,h)>=2 and w*h<=8_000_000,'Invalid common projection size')
    cols=left+(np.arange(w,dtype=float)+.5)/scale
    planes={}
    for view in ('front','back'):
        lo,hi=sheet.bounds[view]
        planes[view]={key:np.zeros((h,w),bool) for key in masks}
        for y in range(0,h,128):
            rows=top-(np.arange(y,min(h,y+128))+.5)/scale
            x,z=np.meshgrid(cols,rows)
            uv=sheet.project(view,np.stack([x,np.zeros_like(x),z],axis=-1))
            require(uv[...,0].min()>=lo and uv[...,0].max()<hi and uv[...,1].min()>=0 and
                    uv[...,1].max()<sheet.h,'Common projection is clipped in '+view)
            a,b=np.floor(uv).astype(int).transpose(2,0,1)
            for key,arr in masks.items():
                planes[view][key][y:y+len(rows)]=arr[b,a]
    model=raster(np.stack([tri[...,0]-left,top-tri[...,2]],axis=-1)*scale,w,h)
    result={}
    def iou(a,b):return float((a&b).sum()/(a|b).sum())
    for k in masks:
        a,b=planes['front'][k],planes['back'][k]
        require(a.any() and b.any(),'No common reference data in this region')
        # Removing M outside A|B cannot hurt IoU. Inside that union the sum
        # of the two symmetric differences is at least |A xor B|.
        ab=iou(a,b)
        both_limit=(1+ab)/2
        f,r=iou(a,model),iou(b,model)
        require(min(f,r)<=both_limit+1e-10,'Inconsistent common-grid comparison')
        result[k]=dict(reference_pair_pct=round(100*ab,3),weaker_view_ceiling_pct=round(100*both_limit,3),
                       front_pct=round(100*f,3),back_pct=round(100*r,3),
                       front_only_px=int((a&~b).sum()),back_only_px=int((b&~a).sum()))
    return dict(box_mm=box,grid_px=[w,h],pixels_per_mm=scale,thresholds=result)


def pair_notes(calibration):
    pairs=calibration.get('opposite_regions',{})
    if not pairs:return ''
    notes=[]
    for tag,record in pairs.items():
        settings=record['thresholds']
        d=settings['primary']
        limits=[q['weaker_view_ceiling_pct'] for q in settings.values()]
        notes.append(f"<tr><td>{html.escape(tag)}</td><td>{d['reference_pair_pct']:.2f}</td>"
                     f"<td>{d['front_pct']:.2f} / {d['back_pct']:.2f}</td>"
                     f"<td>≤ {d['weaker_view_ceiling_pct']:.2f}</td><td>{min(limits):.2f}–{max(limits):.2f}</td></tr>")
    return ('<h2>原稿两面能否相容</h2><p>把背面反转，按已登记的地面与轴线放到同一张正交网格。'
            '在同姿、同层、同尺度下，单一立体外形从相反方向投出的剪影相同。'
            '数值仅适用于本采样网格和遮罩，不含五官、颜色或图案，也不代表角色完成度。</p>'
            '<div style="overflow-x:auto"><table><thead><tr><th>共同区间</th><th>原稿互叠 %</th>'
            '<th>模型正 / 背 %</th><th>较低一面上限 %</th><th>阈值变化下的上限 %</th>'
            '</tr></thead><tbody>'+''.join(notes)+'</tbody></table></div>')


def measure(sheet,ref,tri,cfg,parts=None):
    require(ref.shape[2]==4, "Four channels expected from Blender PNG")
    mode=cfg['mask']
    require(mode in ('paper','alpha','white'),'Choose alpha, white or paper')
    calibration={}
    if mode=='alpha':
        require(ref.shape[-1]==4 and np.any(ref[:,:,3]<.05),'Transparent reference required')
        ink=ref[:,:,3]>=.5
    elif mode=='white':
        ink,variants,calibration=white_masks(ref,cfg)
    else:
        ink=paper_mask(ref[:,:,:3])
        if ref.shape[2]>3:
            ink &= ref[:,:,3]>.35
    require(ink.mean()>.002 and ink.mean()<.85,'Inspect reference background and mask')
    require(set(cfg['regions'])==set(NAMES),'Check all three views')
    data={}
    if mode!="white":
        variants=sensitivity(ref,mode)
    paths={}
    for view in NAMES:
        lo,hi=map(round,sheet.bounds[view])
        uv=sheet.project(view,tri)
        l,t=uv.min(axis=(0,1))
        r,b=uv.max(axis=(0,1))
        require(l>=0 and r<=sheet.w and t>=0 and b<=sheet.h,
                'Projection clipped at sheet edge: '+view+' '+str([l,t,r,b]))
        model=raster(uv,sheet.w,sheet.h)
        target=ink.copy()
        target[:,:lo]=False
        target[:,hi:]=False
        require(target.any() and model.any(),'Empty projection or reference '+view)
        full=stats(target,model,[0,0,sheet.w,sheet.h])
        regions={}
        require(cfg['regions'][view],'Supply localized review regions')
        for name,box in cfg['regions'][view].items():
            require(len(box)==4 and all(type(v) is int for v in box) and
                    lo<=box[0]<box[2]<=hi and 0<=box[1]<box[3]<=sheet.h,'Bad region '+view+' '+name)
            regions[name]=stats(target,model,box)
        if parts:
            groups=extra_sources(uv,parts,model,target,regions)
            for tag,group in groups.items():
                regions[tag]['candidate_meshes']=group
        data[view]=dict(crop=[min(lo,math.floor(l)),0,max(hi,math.ceil(r)),sheet.h],full=full,
                        outside_panel_px=int(model[:,:lo].sum()+model[:,hi:].sum()),
                        outline_px=np.round([l,t,r,b],3).tolist(), regions=regions)
        sensitivity_report={}
        for name,arr in variants.items():
            j=arr.copy()
            j[:,:lo]=False
            j[:,hi:]=False
            sensitivity_report[name]={'iou_pct':stats(j,model,full['box'])['iou_pct'],
                                      'mask_xor_px':int((j^target).sum())}
        data[view]['sensitivity']=sensitivity_report
        paths[view]=(path(target&~model),path(model&~target),path(target&model))
    if 'opposite_regions_mm' in cfg:
        regions=cfg['opposite_regions_mm']
        require(isinstance(regions,dict) and regions and all(k.strip() for k in regions),'Name each opposing-view region')
        calibration['opposite_regions']={tag:shared_outline(sheet,dict(primary=ink,**variants),tri,box)
                                          for tag,box in regions.items()}
    return data,paths,calibration

def web(out, ref, sheet, cfg, data, paths, calibration=None):
    uri='data:image/png;base64,'+base64.b64encode(ref.read_bytes()).decode('ascii')
    label={'front':'正面','side':'侧面','back':'背面'}
    sections=[]
    for v,d in data.items():
        x0,_,x1,h=d['crop']
        a,b,i=paths[v]
        rows=[]
        for k,m in d['regions'].items():
            x,y,X,Y=m['box']
            rect=f'{x} {y} {X-x} {Y-y}'
            subs=m.get('candidate_meshes',[])
            tip='、'.join(n.strip()+'（'+str(v)+'）' for n,v in subs[:4]) or '没有超出原稿的几何投影'
            rows.append(f'<tr><td><button title="{html.escape(tip)}" data-tip="{html.escape(tip)}" data-box="{rect}">{html.escape(k)}</button></td>'
                        f'<td>{m["iou_pct"] if m["iou_pct"] is not None else "—"}</td>'
                        f'<td>{m["ref_only"]}</td><td>{m["mesh_only"]}</td></tr>')
        home=f'{x0} 0 {x1-x0} {h}'
        vv=[k['iou_pct'] for k in d['sensitivity'].values() if k['iou_pct'] is not None]+[d["full"]["iou_pct"]]
        sections.append(f"""<article><div class="title"><b>{label[v]}</b><span>整面轮廓 IoU　{d["full"]["iou_pct"]}%</span>
<button data-box="{home}">全身</button></div>
<svg viewBox="{home}" role="img" aria-label="{label[v]}模型投影与原稿差异">
<defs><clipPath id="keep-{v}"><rect x="{x0}" y="0" width="{x1-x0}" height="{h}"/></clipPath></defs>
<g clip-path="url(#keep-{v})"><use href="#ref" class="original"/><path fill="#39536b" class="agree" d="{i}"/>
<g class="diff"><path fill="#d74a29" d="{a}"/><path fill="#008786" d="{b}"/></g></g></svg>
<p style="font-size:13px">分割阈值对照　{min(vv):.2f}–{max(vv):.2f}%</p>
<p class="candidates">点分区查看青色区域涉及的网格</p>
<table><thead><tr><th>点选放大</th><th>IoU %</th><th>原画独有</th><th>模型独有</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></article>""")
    desc=html.escape(cfg['pose_note'])
    title=html.escape(cfg['character'])
    page="""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>三面校形 · """+title+"""</title>
<style>*{box-sizing:border-box}body{margin:0;background:#f4f3ef;color:#203344;font:15px/1.55 "Microsoft YaHei UI",sans-serif}
main{margin:auto;padding:22px;max-width:1490px}h1{font-size:26px;letter-spacing:1px;margin:0}p{margin:6px 0 12px;color:#495967}
header,.title{display:flex;gap:14px;flex-wrap:wrap;align-items:center;justify-content:space-between}header{margin-bottom:13px}
aside{display:flex;gap:18px;align-items:center;flex-wrap:wrap}label{display:flex;gap:7px;align-items:center}
section{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}article{background:white;border:1px solid #d9dcda;border-radius:10px;padding:12px}
.title b{font-size:19px}svg{display:block;background:white;width:100%;height:clamp(330px,55vh,680px);margin:6px auto}
.diff{opacity:var(--diff,.86)}.original{opacity:var(--ref,.72)}.agree{opacity:var(--agree,0)}
.candidates{background:#eef6f3;color:#194e4c;border-radius:5px;padding:7px 9px;line-height:1.5;font-size:13px;min-height:55px}table{width:100%;font-size:13px;border-collapse:collapse;font-variant-numeric:tabular-nums}
td,th{font-weight:400;text-align:right;padding:5px 3px;border-top:1px solid #e7ebe9}
th{color:#677686}td:first-child,th:first-child{text-align:left}
button{border:1px solid #d7e2df;background:#f2f7f6;padding:5px 9px;color:#156661;border-radius:6px;font:inherit;cursor:pointer}
button:hover,button.active{color:white;background:#1f625e}input{accent-color:#215f60}
@media(max-width:910px){section{grid-template-columns:1fr}main{padding:12px}}
</style><main><h1>"""+title+"""　/　三面校形</h1>
<p>"""+desc+"""</p>
<header><aside><strong style="color:#c74423">橙　只有原画</strong><strong style="color:#007875">青　只有模型</strong>
<span>单位为原图像素</span></aside>
<aside><label>底稿<input type="range" min="0" max="100" value="72" data-bind="ref"></label>
<label>差异<input type="range" min="0" max="100" value="86" data-bind="diff"></label>
<label>重叠<input type="range" min="0" max="100" value="0" data-bind="agree"></label></aside></header>
<svg width="0" height="0" style="position:absolute;width:0;height:0"><defs><image id="ref" width=\""""+str(sheet.w)+'" height="'+str(sheet.h)+'" href="'+uri+'''"/></defs></svg>
<section>'''+''.join(sections)+'''</section>
<p>每个视角均保留整张原稿对应分区。IoU 为投影交集面积除以并集面积，颜色差、神态和衣料细节另查。区域可相互覆盖，不能平均成角色完成度。对照范围只反映分割阈值变化，浅色衣料、纸面噪声和发丝会影响结果。涉及的网格按各自覆盖的青色像素排序，最多列四个，前后层可重叠，不能相加或据此断定穿模。</p>
'''+pair_notes(calibration or {})+'''
</main>
<script>for(const input of document.querySelectorAll('input'))input.oninput=()=>document.documentElement.style.setProperty('--'+input.dataset.bind,input.value/100);
for(const button of document.querySelectorAll('button'))button.onclick=()=>{const a=button.closest('article');a.querySelector('svg').setAttribute('viewBox',button.dataset.box);
a.querySelector('.candidates').textContent=button.dataset.tip||'点分区查看青色区域涉及的网格';
a.querySelectorAll('button').forEach(b=>b.classList.toggle('active',b===button))}</script></html>'''
    out.write_text(page,encoding='utf-8')


def main():
    require(bpy.app.background,'Background only')
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('source','sheet','marks','out'):
        ap.add_argument('--'+k,type=Path,required=True)
    o=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(not o.out.exists(),'Select a new output directory')
    cfg=json.loads(o.marks.read_text(encoding='utf-8-sig'))
    require(cfg.get('neutral_verified') is True and cfg['pose_note'].strip() and cfg['character'].strip(),
            'Use a verified reference pose and name pose differences')
    require('sha256' in cfg and o.sheet.read_bytes()[:8]==bytes.fromhex('89504e470d0a1a0a'),'Use the original hashed PNG')
    sheet=Sheet(cfg,o.sheet)
    bpy.ops.wm.open_mainfile(filepath=str(o.source.resolve()),load_ui=False,use_scripts=False)
    s=bpy.context.scene
    require(abs(s.unit_settings.scale_length-1)<1e-6,'Use metric scale 1')
    if 'frame' in cfg:
        require(type(cfg['frame']) is int and s.frame_start<=cfg['frame']<=s.frame_end,'Invalid frame')
        s.frame_set(cfg['frame'])
    bpy.context.view_layer.update()
    ref=pixels(o.sheet.resolve())
    require(ref.shape[:2]==(sheet.h,sheet.w) and ref.shape[-1]>=3,'Pixel dimensions changed')
    tri,parts=geometry(cfg)
    data,paths,calibration=measure(sheet,ref,tri,cfg,parts)
    result=dict(sheet_sha256=sheet.digest,source_sha256=hashlib.sha256(o.source.read_bytes()).hexdigest(),
                config_sha256=hashlib.sha256(o.marks.read_bytes()).hexdigest(),frame=s.frame_current,triangles=len(tri),
                objects=cfg['objects'],omit=cfg.get('omit',{}),registration=sheet.calibration(),
                mask=cfg['mask'],mask_evidence=calibration,pose_note=cfg['pose_note'],views=data)
    o.out.mkdir(parents=True,exist_ok=False)
    web(o.out/'compare.html',o.sheet,sheet,cfg,data,paths,calibration)
    (o.out/'metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    print('Projected',len(tri),'triangles. IoU per view:',[d['full']['iou_pct'] for d in data.values()])

if __name__=='__main__':
    main()
