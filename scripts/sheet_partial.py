"""Partial, non-buildable evidence when pose registration is unsafe."""
from detect_sheet_face import white_background,predict,clean
from detect_sheet_body import save,JOINTS
from sheet_space import Sheet,require
import cv2,numpy as np,json

def partial(src,model,folder,why):
    data=json.loads((folder/'pose.json').read_text('utf8'))
    b=data['boxes'];raw=np.array(data['raw'])
    med=np.median(raw,1)
    w,h=data['page']
    ground=b[0][4]-1
    top=float(med[0,17,1])
    size=ground-top
    mid=float(np.median([med[0,[j,j+1],0].mean() for j in [1,5,11,15]]))
    require(.5*h<size<h and b[0][1]<mid<b[0][3] and med[0,[5,6,11,12],2].min()>.44,'Unclear front view')
    sheet=Sheet(dict(page=[w,h],centers=[mid,*[(i[1]+i[3])/2 for i in b[1:]]],
                     height_m=1.75,baseline=ground,skull=top,sha256=data['sha256']),src)
    img=white_background(cv2.imdecode(np.fromfile(src,np.uint8),-1))
    pts,drift,f=predict(img,sheet,model)
    require(np.median(pts[:,2])>.48 and pts[11,0]<pts[13,0]<mid<pts[17,0]<pts[19,0],'Check front face or view order')
    valid={};unknown=[]
    for i,name in enumerate(JOINTS):
        idx=slice(5+i*2,7+i*2)
        found=med[0,idx]
        dev=np.linalg.norm(raw[0,:,idx,:2]-found[:,:2],axis=-1)
        if found[:,2].min()<.48 or dev.max()>.035*size or abs(found[0,1]-found[1,1])>.025*size:
            unknown.append(name)
        else:valid[name]=found[:,:2].tolist()
    out=dict(status='review_only',reason=why,sha256=data['sha256'],page=[w,h],centers=[mid],ground=ground,
             head_hint=top,front_candidates=valid,omitted=unknown,landmarks=pts,spread_px=drift,
             eye_indices=[11,12,13,15,17,18,19,21],eye_limit=.068*f)
    save(folder/'front_review.json',clean(out))
    return out
