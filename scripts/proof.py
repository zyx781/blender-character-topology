"""Make an unretouched, same-scale overlay from a reopened static figure and a measured sheet."""
from pathlib import Path
import base64
import html
import json
import numpy as np
import bpy

if __package__:
    from . import builder as kit, gallery
else:
    import builder as kit
    import gallery

HTML=Path(__file__).resolve().parents[1]/'assets'/'overlay.html'
CAMERAS=('front','side','back')

def pixels(path):
    image=bpy.data.images.load(str(path),check_existing=False)
    try:
        w,h=image.size
        a=np.empty(len(image.pixels),np.float32)
        image.pixels.foreach_get(a)
        return a.reshape(h,w,-1)[::-1].copy()
    finally:
        bpy.data.images.remove(image)

def data_uri(path):
    return 'data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode('ascii')

def paper_mask(rgb):
    """Keep light panels and neutral shoes. Suppress long straight construction lines only on paper."""
    chroma=np.ptp(rgb,axis=2)
    minimum=rgb.min(2)
    paper=(minimum>.27)&(chroma<.076)
    # The margins describe the paper and horizontal guide color on that scanline.
    n=max(4,rgb.shape[1]//30)
    margin=np.concatenate([rgb[:,n//2:n,:],rgb[:,-n:-n//2,:]],axis=1)
    bg=np.median(margin,axis=1)
    contrast=np.max(bg[:,None,:]-rgb,axis=2)
    return (~paper)|(contrast>.105)

def measure(plate,paths):
    """Compare projected silhouettes. Light gray guide lines are excluded on the supplied white sheets."""
    ref=pixels(plate.path)
    width,height=plate.data['page']
    c=plate.data['centers']
    # Blender's PNG decoder returns scene-linear RGB for sRGB imports.
    rgb=ref[:,:,:3]
    ink=paper_mask(rgb)
    if ref.shape[2]==4:
        ink&=ref[:,:,3]>.35
    bounds=[0,round(.5*(c[0]+c[1])),round(.5*(c[1]+c[2])),width]
    data={}
    for i,key in enumerate(CAMERAS):
        alpha=pixels(paths[key])[:,:,3]
        h,w=alpha.shape
        y=np.floor((np.arange(height)+.5)*h/height).astype(int)
        x=np.floor((np.arange(width)+.5-c[i])*h/height+w*.5).astype(int)
        mask=(alpha[y[:,None],x.clip(0,w-1)]>.5)&(x>=0)&(x<w)
        target=ink.copy()
        target[:,:bounds[i]]=False
        target[:,bounds[i+1]:]=False
        inter=int((target&mask).sum())
        union=int((target|mask).sum())
        row=dict(iou_pct=round(100*inter/max(union,1),2),intersection_px=inter,union_px=union)
        for name,src in [('sheet',target),('model',mask)]:
            yy,xx=np.nonzero(src)
            if not len(xx):
                raise ValueError('Empty projection '+key+' '+name)
            row[name+'_bounds_px']=[int(xx.min()),int(yy.min()),int(xx.max()),int(yy.max())]
        row['cropped']=bool((alpha[[0,-1],:]>.5).any() or (alpha[:,[0,-1]]>.5).any())
        data[key]=row
    area=sum(item['union_px'] for item in data.values())
    score=100*sum(item['intersection_px'] for item in data.values())/max(area,1)
    return dict(views=data,iou_pct=round(score,2),
                note='Silhouette intersection / union on the original sheet grid. Approximate light-background mask. Not a similarity score for anatomy, materials, face or identity.')

def generate(root,folder,report,samples=16,compute='auto',custom=None):
    cfg=kit.settings(root)
    if not kit.matches_sheet(cfg):
        raise ValueError('Only use the original upright, unarmed shape for the reference comparison')
    plate=kit.reference(root,cfg)
    if custom:
        if custom.data['sha256']!=plate.data['sha256']:
            raise ValueError('Mismatch with the supplied sheet')
        plate.path=custom.path
    folder=folder.resolve()
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError(folder)
    folder.mkdir(exist_ok=True,parents=True)
    sc=bpy.context.scene
    rd=sc.render
    cams={o['ct_view']:o for o in sc.objects if o.type=='CAMERA' and 'ct_view' in o}
    floor=bpy.data.objects['接影台']
    prev=(sc.camera,rd.resolution_x,rd.resolution_y,rd.resolution_percentage,rd.film_transparent,
          rd.image_settings.color_mode,rd.filepath,floor.hide_render,sc.cycles.samples,sc.cycles.device)
    paths={key:folder/(key+'.png') for key in CAMERAS}
    W,H=plate.data['page']
    try:
        rd.resolution_x,rd.resolution_y=3*H//4,H
        rd.resolution_percentage=100
        rd.film_transparent=True
        rd.image_settings.color_mode='RGBA'
        floor.hide_render=True
        sc.cycles.samples=samples
        print('Overlay',gallery.device(compute),flush=True)
        for key,path in paths.items():
            sc.camera=cams[key]
            if abs(sc.camera.data.ortho_scale-H*plate.scale)>.00001:
                raise RuntimeError('The projection has changed, check '+key)
            rd.filepath=str(path)
            try:
                bpy.ops.render.render(write_still=True)
            except RuntimeError:
                if sc.cycles.device=='CPU':
                    raise
                sc.cycles.device='CPU'
                bpy.ops.render.render(write_still=True)
    finally:
        (sc.camera,rd.resolution_x,rd.resolution_y,rd.resolution_percentage,rd.film_transparent,
         rd.image_settings.color_mode,rd.filepath,floor.hide_render,sc.cycles.samples,sc.cycles.device)=prev
    fit=measure(plate,paths)
    fit.update(file=report['file'],plate=report['plate'],centers=plate.data['centers'],
               baseline=plate.data['baseline'],reference_sha256=plate.data['sha256'])
    (folder/'proof.json').write_text(json.dumps(fit,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    if any(item['cropped'] for item in fit['views'].values()):
        raise RuntimeError('Clipped projection, inspect the reference baseline and hair height before delivery')
    content=HTML.read_text(encoding='utf-8')
    content=content.replace('aspect-ratio:3/2',f'aspect-ratio:{W}/{H}')
    content=content.replace('width:50%;top:0',f'width:{100*(3*H//4)/W:.8f}%;top:0')
    for j,cx in enumerate(plate.data['centers']):
        content=content.replace('@@X'+str(j)+'@@',str(100*cx/W))
    heading=html.escape(plate.data['character'])+(' · 比例底稿' if custom else '')
    p=report['plate']['overlay']
    numbers=[fit['views'][k]['iou_pct'] for k in CAMERAS]
    model=''
    for idx,(key,path) in enumerate(paths.items()):
        model+='<img alt="'+key+'" style="left:'+str(100*plate.data['centers'][idx]/W)+'%" src="'+data_uri(path)+'">'
    axes=[(label,plate.data['joints'][k][3]) for k,label in
          zip(kit.turnaround.JOINTS,('肩','肘','腕','髋','膝','踝'))]
    axes.extend([('颅顶',plate.data['skull']),('地面',plate.data['baseline'])])
    axes.extend([('颏',plate.data['lines']['chin']),('腰',plate.data['lines']['belt'])])
    guides=''.join(f'<i style="top:{y*100/H:.5f}%"><b>{label}</b></i>' for label,y in axes)
    guides+=''.join(f'<em style="left:{x*100/W:.5f}%"></em>' for x in plate.data['centers'])
    for tag,value in [('NAME',heading),('HEIGHT',f'{cfg.height:g}'),('MODEL',model),
                      ('SHEET',data_uri(plate.path)),('GUIDES',guides),('MEDIAN',p['median_error_px']),
                      ('MAX',p['max_error_px']),('IOU',fit['iou_pct']),('FRONT',numbers[0]),
                      ('SIDE',numbers[1]),('BACK',numbers[2])]:
        content=content.replace('@@'+tag+'@@',str(value))
    (folder/'三视图对照.html').write_text(content,encoding='utf-8')
    print('Silhouette IoU',numbers,flush=True)
    return fit
