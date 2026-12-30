from pathlib import Path
import sys,json,hashlib,cv2,numpy as np
src=Path(sys.argv[1]);root=Path(sys.argv[2]);s=root/'study'
read=lambda p:json.loads(p.read_text('utf8'))
im=cv2.imdecode(np.fromfile(src,'uint8'),-1)
m=read(s/'guides/body.json')
if m['sha256']!=hashlib.sha256(src.read_bytes()).hexdigest():raise ValueError('Input changed')
img=cv2.imdecode(np.fromfile(s/'portrait/front.png','uint8'),1)
c=m['centers'][0];mid=(m['skull']+m['lines']['chin'])/2;sc=(m['lines']['chin']-m['skull'])*1.26/img.shape[0]
di=read(s/'guides/diagnostics.json');raw=np.asarray(di['raw_points'])
fit=read(s/'portrait/fit.json');body=read(s/'body/study.json')
height=m['baseline']-m['skull']-m.get('footwear_px',0)
assert not read(s/'reopen.json')['issues']
assert fit['remaining_intersections']==0 and fit['eye_refinement']['safety']['flips']==0
assert body['attempts'][-1]['overlaps']==0
def plane(pts,i):
 return ((pts+.5-img.shape[0]*.5)*sc+[c,mid]) if i else pts
def edge(x0,x1,eye,side):
 width=x1-x0
 result=[]
 for i,v in enumerate([im,img]):
  x=(x0+x1)*.5-side*.068*width
  unit=1 if not i else sc
  if i:x=(x-c)/sc+img.shape[0]/2
  spans=[]
  for y in np.linspace(eye-.017*width,eye+.063*width,7):
   row=round(y if not i else (y-mid)/sc+img.shape[0]/2)
   bounds=[]
   for d in (-1,1):
    ids=np.arange(round(width*.19/unit),round(width*.395/unit))*d+round(x)
    pixels=v[row,ids,2::-1].astype(float)
    # Outer edge of the dark limbal ring. Reject warm, light skin.
    good=np.where((pixels[:,0]<159)&(pixels[:,1]<130))[0]
    if len(good)<2:break
    bounds.append(ids[good[-1]])
   if len(bounds)==2:
    spans.append([float(plane(np.array([a,row]),i)[0]) for a in bounds])
  if len(spans)<4:return None
  result.append(np.median(spans,axis=0))
 a,b=result
 return dict(reference=a.round(2).tolist(),render=b.round(2).tolist(),centre_dx_px=round(float(b.mean()-a.mean()),2),
             width_delta_px=round(float(np.ptp(b)-np.ptp(a)),2),width_abs_pct=round(100*float(abs(np.ptp(b)-np.ptp(a))/np.ptp(a)),2))
iris={label:edge(raw[ii,0],raw[jj,0],di['eye_row'],sg) for label,ii,jj,sg in [('image_left',11,13,-1),('image_right',17,19,1)]}
checks=dict(sha256=m['sha256'],iris=iris,profile_rows=len(fit['profile_after']['rows']),profile_mean_px=fit['profile_after']['mean_px'],
 profile_max_px=fit['profile_after']['max_px'],joints_estimated_to_mesh_px={k:round(v['error_mm']*height/(1000*m['height_m']),2) for k,v in body['after']['joint_estimates'].items()},
 eye_control_mean_px=fit['eye_refinement']['after_px'],reopened=True,overlaps=0,
 exclusions=['hair','covered wrist','outfit','heels','unseen depth'],status='no global percentage')

def upper_edge(src,rend,points,cx,mid,scale):
    errors={}
    for side,i,j in [('left',13,11),('right',17,19)]:
        delta=[];fine=[]
        span=abs(points[i,0]-points[j,0])
        for t in np.arange(.1,1,.024):
            x,y=(points[i,:2]*(1-t)+points[j,:2]*t)
            ys=np.arange(round(y-.40*span),round(y+.035*span))
            def edge(image,is_render):
                u=round((x-cx)/scale+(image.shape[1]-1)/2) if is_render else round(x)
                v=np.rint((ys-mid)/scale+(image.shape[0]-1)/2).astype(int) if is_render else ys
                if min(v)<0 or max(v)>=len(image) or u<1 or u>=image.shape[1]-1:return None
                intensity=image[v,u-1:u+2,:3].mean((1,2))
                indices=np.where(intensity<120)[0]
                if not len(indices):return None
                for run in np.split(indices,np.flatnonzero(np.diff(indices)>1)+1):
                    if len(run)>=3 and run[0]>0:return float(ys[run[0]])
            a,b=edge(src,False),edge(rend,True)
            if a is not None and b is not None:
                fine.append([round(t,2),a,b]);delta.append(b-a)
        if len(delta)>=24:
            diff=np.array(delta)
            errors[side]=dict(count=len(delta),mean_px=round(float(abs(diff).mean()),3),
                bias_px=round(float(diff.mean()),3),samples=fine)
    return errors

if 'jaw_arc' in fit and 'jaw_check' in di:
    arc=np.array(fit['jaw_arc']['reopened_arc'])
    x,y=np.array(di['jaw_check']).T
    valid=(x>=arc[0,0])&(x<=arc[-1,0])
    if valid.any():
        e=np.abs(np.interp(x[valid],*arc.T)-y[valid])
        checks['jaw']=dict(columns=int(valid.sum()),mean_px=round(float(e.mean()),4),
                           max_px=round(float(e.max()),4),metric='held columns vs subdivided landmark chain')
    checks['upper_lash']=upper_edge(im,img,raw,c,mid,sc)
(root/'visible_checks.json').write_text(json.dumps(checks,indent=2),encoding='utf8')
from base64 import b64encode
if all(iris.values()):
    left,right=iris.values()
    msg=f"深色虹膜边缘按原图像素对比。画面左眼宽度差 {left['width_delta_px']:+.2f} px，右眼 {right['width_delta_px']:+.2f} px。侧面鼻唇颏保留 {checks['profile_rows']} 行作检查，平均水平偏差 {checks['profile_mean_px']:.2f} px。"
    template=(Path(__file__).resolve().parents[1]/'assets'/'review-visible-iris.html').read_text('utf8')
    page=template.replace('__DATA__',json.dumps([c,mid,sc,di['eye_row']])).replace('__RESULT__',msg).replace('__SRC__','"data:image/png;base64,'+b64encode(src.read_bytes()).decode()+'"')
    low='<img class="wide" alt="仰视检查" src="study/portrait/underside.png">' if (s/'portrait/underside.png').exists() else ''
    page=page.replace('__LOW_VIEW__',low)
    (root/'compare.html').write_text(page,encoding='utf8')
