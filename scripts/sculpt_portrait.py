# -*- coding: utf-8 -*-
"""Build an editable, unrigged stylized face from a human-reviewed design in Blender 4.5."""
import bpy, sys, math, json, bmesh
from mathutils import Vector
from pathlib import Path
import numpy as np
from numpy import sin,cos,exp,sqrt,pi,abs,clip,maximum as mx,minimum as mn
import argparse,hashlib,time
start=time.monotonic()
ap=argparse.ArgumentParser()
ap.add_argument('--design',type=Path,required=True)
ap.add_argument('--sheet',type=Path,required=True)
ap.add_argument('--out',type=Path,required=True)
ap.add_argument('--proof',action='store_true')
ap.add_argument('--no-compare',action='store_true',help='Skip the self-contained source/render HTML')
args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
if not bpy.app.background:raise ValueError("Use Blender in background mode")
cfg=json.loads(args.design.read_text('utf-8-sig'))
stamp=hashlib.sha256(args.sheet.read_bytes()).hexdigest()
if stamp!=cfg['source_sha256']:raise ValueError('Reference and design differ')
name=cfg['character']
if not name or name in ['.','..'] or any(k in name for k in '/\\:<>|?*"'):raise ValueError('Use a simple character name')
S=cfg['sculpt'];E=cfg['lid'];I=cfg['iris'];B=cfg['eyebrow'];M=cfg['mouth'];C=cfg['pigment']
# Styling can be varied independently from eye placement, expression and head pose.
# Zero preserves the previous painterly treatment. Choose each endpoint from the sheet.
finish=cfg.get('finish',{})
controls={'soft_light','pale_cheeks','soft_nose','line_lips','light_lids','quiet_iris','short_crease'}
if not isinstance(finish,dict) or set(finish)-controls:
    raise ValueError('Unknown finish control, expected '+', '.join(sorted(controls)))
for key,value in finish.items():
    if type(value) not in (int,float) or not 0<=value<=1:raise ValueError('Expected 0..1 for '+key)
def dial(key):
    weight=finish.get(key,0.)
    def at(a,b):
        if weight==0:return a
        if weight==1:return b
        return a+(b-a)*weight
    return at
light,cheek,nose,lip_style,lid_shade,detail,stroke=map(dial,(
    'soft_light','pale_cheeks','soft_nose','line_lips','light_lids','quiet_iris','short_crease'))
ref=cfg.get('reference',{})
align=ref.get('front_origin')
unit=ref.get('unit_per_pixel')
if align is not None and unit is not None:
    if not isinstance(align,list) or len(align)!=2 or not all(type(x) in (int,float) and math.isfinite(x) for x in [*align,unit]) or unit<=0:
        raise ValueError('Invalid reference.front_origin or unit_per_pixel')
root=args.out.resolve()
for k in ('width','front','back'):
    arr=np.asarray(cfg[k],float)
    if not (arr.ndim==2 and len(arr)>=4 and arr.shape[1]==2 and np.all(np.isfinite(arr)) and np.all(np.diff(arr[:,0])>0)):raise ValueError(k)
if len(set(tuple(cfg[k][i][0] for i in (0,-1)) for k in ('width','front','back')))!=1:raise ValueError('Profile ranges differ')
if any(abs(cfg['front'][j][1]-cfg['back'][j][1])>1e-6 or cfg['width'][j][1]!=0 for j in (0,-1)):raise ValueError('Profile poles must close')
for curve in (E['top'],E['bottom'],E['ink'],I['stops'],B['arc']):
    if not (curve[0][0]==0 and curve[-1][0]==1 and np.all(np.diff([p[0] for p in curve])>0)):raise ValueError('Check sampled curves')
if not 6<E['inner_x']<I['x']<E['outer_x']<62 or min(I['rx'],I['rz'],M['width'])<=0:raise ValueError('Eye or lip dimensions')
if abs(E['top'][0][1]-E['bottom'][0][1])>.00001 or abs(E['top'][-1][1]-E['bottom'][-1][1])>.00001:raise ValueError('Open canthus')
root.mkdir(parents=True,exist_ok=False)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc=bpy.context.scene
def collection(name):
    c=bpy.data.collections.new(name);sc.collection.children.link(c);return c
form=collection('01   面容')
eyes=collection('02   眼睛')
lines=collection('03   眉睫与唇线')
studio=collection('04   摄影棚')
def link(name,data,group):
    ob=bpy.data.objects.new(name,data);group.objects.link(ob);return ob
def ease(x):
    t=clip(x,0,1);return t*t*(3-2*t)
def bell(x):return exp(-x*x)
def rgb(s):
    if not isinstance(s,str):return np.asarray(s,dtype=float)
    v=np.array(list(bytes.fromhex(s)))/255
    return np.where(v<=.04045,v/12.92,((v+.055)/1.055)**2.4)
def tint(dial,a,b):
    return dial(rgb(a),rgb(b))
def blend(c,s,t):
    q=rgb(s) if type(s)==str else s
    return c+(q-c)*clip(np.asarray(t),0,1)[...,None]
def fill(x,s):return np.broadcast_to(rgb(s),np.shape(x)+(3,)).copy()
def points(*vs):return np.stack(np.broadcast_arrays(*vs),axis=-1)
def ramp(t,stops):
    u,cc=zip(*stops)
    return np.stack([np.interp(t,u,ch) for ch in np.array([rgb(s) for s in cc]).T],-1)
def mat(name,s,attr=False,em=.18,rough=.65,shine=.18,base=1):
    m=bpy.data.materials.new(name);m.diffuse_color=(*rgb(s),1);m.use_nodes=True
    tree=m.node_tree;bs=tree.nodes.get('Principled BSDF')
    bs.inputs['Roughness'].default_value=rough;bs.inputs['Specular IOR Level'].default_value=shine
    bs.inputs['Emission Strength'].default_value=em
    for sock in ['Base Color','Emission Color']:bs.inputs[sock].default_value=m.diffuse_color
    if attr:
        col=tree.nodes.new('ShaderNodeVertexColor');col.layer_name='Pigment';col.location=(-650,200)
        tree.links.new(col.outputs[0],bs.inputs['Emission Color'])
        mul=tree.nodes.new('ShaderNodeVectorMath');mul.operation='SCALE';mul.inputs[3].default_value=base;mul.location=(-390,270)
        tree.links.new(col.outputs[0],mul.inputs[0]);tree.links.new(mul.outputs[0],bs.inputs['Base Color'])
    return m
porcelain=mat('柔瓷 · 晨霜',C['skin'],True,light(.412,1.062),light(.649,.749),light(.17,.054),light(.732,.249))
iris=mat('湖蓝 · 绯霞','659fc7',True,light(.705,.925),light(.42,.46),light(.09,.07),light(.433,.369))
sable=mat('墨梅 · 睫毛','2f182a',True,light(.37,.49),.62,light(.092,.078),light(.75,.64))
brows=mat('眉 · 暖棕','67404a',True,.31,.68,.12,.79)
fine=mat('细线 · 胭脂','a35a56',True,light(.31,.68),.67,light(.11,.07),light(.79,.48))
dew=mat('光点','fff6ea',True,1.6,.38,.11,.32)
def mesh(name,v,faces,m,group,col=None,sub=0,weld=False):
    if not np.all(np.isfinite(v)):raise ValueError(name)
    if col is not None and not np.all(np.isfinite(col)):raise ValueError('Invalid pigment '+name)
    me=bpy.data.meshes.new(name)
    me.from_pydata((v.reshape(-1,3)*.01).tolist(),[],faces);me.update()
    me.materials.append(m)
    if col is not None:
        a=me.color_attributes.new(name='Pigment',domain='POINT',type='FLOAT_COLOR')
        c=np.broadcast_to(col,v.shape).reshape(-1,3)
        a.data.foreach_set('color',np.column_stack((c,np.ones(len(c)))).astype('f').ravel())
        me.color_attributes.active_color=a
    if weld:
        bm=bmesh.new();bm.from_mesh(me)
        bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=.000001)
        bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        bm.to_mesh(me);bm.free()
    me.polygons.foreach_set('use_smooth',np.ones(len(me.polygons),dtype=bool));me.update()
    ob=link(name,me,group)
    if sub:
        mod=ob.modifiers.new('细分','SUBSURF');mod.levels=sub;mod.render_levels=sub
    return ob
def patch(name,v,m,group,col,sub=0,rev=False,weld=False):
    h,w=v.shape[:2]
    i=np.arange(w*h).reshape(h,w)[:-1,:-1].ravel()
    f=np.stack([i,i+1,i+w+1,i+w],-1)
    if rev:f=f[:,::-1]
    return mesh(name,v,f.tolist(),m,group,col,sub,weld)
def cubic(x,keys):
    u,y=np.asarray(keys,dtype=float).T
    d=np.diff(y)/np.diff(u)
    m=np.r_[d[0],np.zeros(len(y)-2),d[-1]]
    same=d[:-1]*d[1:]>0
    m[1:-1][same]=2*d[:-1][same]*d[1:][same]/(d[:-1][same]+d[1:][same])
    i=clip(np.searchsorted(u,x)-1,0,len(y)-2)
    h=u[i+1]-u[i];t=clip((x-u[i])/h,0,1)
    return y[i]+(y[i+1]-y[i])*ease(t)+h*t*(1-t)*(m[i]*(1-t)-m[i+1]*t)
# Mandible, cheek, temple, cranium. Separate sagittal profiles preserve a rounded chin.
width=cfg['width'];sag=cfg['front'];rear=cfg['back']
def fair_profile(curve,sigma):
    # Ease changes of curvature across the cheek. Keep the poles fixed.
    zz=np.linspace(curve[0][0],curve[-1][0],3901)
    raw=cubic(zz,curve)
    win=np.arange(-4*sigma,4*sigma,zz[1]-zz[0])
    kernel=bell((win-win.mean())/(sigma*1.41421356))
    v=np.convolve(raw,kernel/kernel.sum(),'same')
    weight=ease((zz-zz[0]-sigma*3)/(sigma*3))*ease((zz[-1]-zz-sigma*3)/(sigma*3))
    values=raw+weight*(v-raw)
    return lambda z:np.interp(z,zz,values)
W=fair_profile(width,2.92)
sag_at=fair_profile(sag,3.26)
rear_at=fair_profile(rear,4.87)
def lipz(x):
    t=x/M['width']
    return M['z']+M['smile']*(.835*t*t+.165*t**4)+M['tilt']*t-lip_style(.12,.06)*bell((abs(t)-.62)/.23)+lip_style(.036,.013)*bell(t/.15)
def polar(t,z):
    x=W(z)*sin(t);u=abs(x)
    a=sag_at(z);b=rear_at(z);half=.5*(b-a)
    # A continuous tangent at both temples allows the cheek to turn into the cranium.
    k=S['temple']*ease((z+70)/40)*(1-.9*ease((z-31)/69))
    p=cos(t);y=a+half*((1-p)-k*p*np.where(p>=0,1-p,(1+p)**2))
    gate=ease((p-.055)/.5)
    def g(xc,zc,rx,rz):return bell((u-xc)/rx)*bell((z-zc)/rz)
    # Model the brow bone, infraorbital pad and a small continuous nose.
    ox=I['x'];tip=S['tip_z'];mz=M['z']
    shape=S['eye_depth']*g(ox,3,20,13.8)-1.1*g(ox,22,22,11.2)
    shape-=S['cheek']*g(S['cheek_x'],-16,22.7,15.7)+.87*g(45,-26,16,17)
    shape+=.38*g(51,18,13,18)+.21*g(35,-39,15,17)
    shape-=S['bridge']*g(0,tip+8,6.61,13.94)+1.16*g(0,tip+16,8.1,17)
    shape-=S['tip_depth']*g(0,tip,6.33,6.18)+1.24*g(0,tip-2,3.12,7.28)
    shape-=S['alar']*g(5.08,tip-2.6,3.37,2.86)
    shape+=nose(.63,.18)*g(3.96,tip-4.83,1.53,1.62)+nose(.42,.16)*g(7.15,tip-3.2,2.05,2.82)
    shape+=.16*g(0,mz+10.72,1.91,5.35)
    shape-=.18*g(2.11,mz+10,2.07,5.66)+.76*g(0,mz+2,18.78,10.1)
    shape-=S['chin']*g(0,mz-17.7,13.1,6.92)
    shape+=.29*g(0,mz-8.29,9.8,3.9)
    q=z-lipz(x);lip=bell((u/(M['width']*.917))**2)
    shape-=S['lip_volume']*lip*(1.19*bell((q-1.22-.31*bell((u-3)/2.3))/1.96)+1.60*bell((q+1.86)/2.3))
    shape+=lip_style(.39,.23)*bell(q/.77)*lip+lip_style(.76,.50)*g(M['width'],mz+M['smile'],2.78,2.25)
    return points(x,y+gate*shape,z)
def plane(x,z):
    return polar(np.arcsin(clip(x/W(z),-.999999,.999999)),z)
inner=np.arcsin(E['inner_x']/W(E['top'][0][1]));outer=np.arcsin(E['outer_x']/W(E['top'][-1][1]))
def lids(t):
    u=clip(t,0,1)
    return cubic(u,E['bottom']),cubic(u,E['top'])
floor_lid,ceiling_lid=lids(np.linspace(0,1,265)[1:-1])
if not np.all(ceiling_lid>floor_lid):raise ValueError('Lids cross inside the open eye')
def rails(sign,t,d=0,up=True):
    low,high=lids(t)
    z=high+d if up else low-d
    p=polar(sign*(inner+(outer-inner)*t),z)
    r=mx(0,sin(pi*clip(t,0,1)))**.49
    p[...,1]+=r*((-.85*bell((d-.27)/1.61)+.43*bell((d-4.45)/1.48)) if up else (-.6*bell((d-.27)/1.61)+.214*bell((d-2.4)/1.76)-.44*bell((d-4.9)/3.23)))
    return p
def tone(p,t):
    x,y,z=np.moveaxis(p,-1,0)
    u=abs(x);front=ease((-y-6)/34)
    def g(a,b,w,h):return bell((u-a)/w)*bell((z-b)/h)*front
    c=fill(x,C['skin'])
    c=blend(c,'efb4ad',cheek(.26,.14)*ease((u-45)/24)+.19*ease((4+y)/47))
    c=blend(c,'ea9897',cheek(.21,.077)*ease((-z-51)/24))
    c=blend(c,'ffedde',g(5,-38,42,32)*.27)
    c=blend(c,C['blush'],cheek(.32,.105)*g(38,-18,15.36,8.41)+cheek(.125,.044)*g(27,-15,26,9.11))
    c=blend(c,'ffb2ae',cheek(.19,.033)*g(0,-18,24,6.2))
    tip=S['tip_z'];mz=M['z']
    c=blend(c,'e99a8f',nose(.43,.197)*g(0,tip+nose(-1.9,.98),nose(7.26,3.56),nose(5.37,5.98)))
    c=blend(c,'cd796e',nose(.22,.01)*g(3.13,tip-4.51,5.38,1.91))
    c=blend(c,'b4695e',nose(.33,.015)*g(3.69,tip-4.6,1.34,.48))
    c=blend(c,'fff5e0',nose(.52,.018)*g(0,tip+1.98,3.12,1.65))
    c=blend(c,'f5b3b2',lid_shade(.23,.09)*g(15,3,7,6))
    a,b=lids(t);f=ease((u-E['inner_x']+9)/12)*ease((E['outer_x']+9-u)/10)*front
    c=blend(c,'bc737c',(lid_shade(.28,.186)*bell((z-b-2.03)/4.58)+lid_shade(.18,.074)*bell((z-b-1.23)/9.36)+lid_shade(.242,.078)*bell((z-a+.53)/3.6))*f)
    c=blend(c,'ffefdb',.225*bell((z-a+2.67)/1.36)*f)
    c=blend(c,'c77972',lip_style(.21,.127)*g(M['width'],mz+1.62,3.02,2.52))
    v=z-lipz(x);fall=clip(1-(u/(M['width']*1.021))**1.61,0,1)
    c=blend(c,'eb8882',lip_style(.27,.049)*g(0,mz-.69,M['width'],4.2))
    top=fall*(2.12+.68*bell((u-3.4)/2.43))
    c=blend(c,'c65668',lip_style(.44,.116)*ease((top-v+.71)/1.6)*ease((v+.72)/1.04)*ease(fall/.26))
    c=blend(c,C['lip'],lip_style(.55,.135)*ease((v+fall*3.86+.73)/1.77)*ease((.8-v)/1.46)*ease(fall/.35))
    c=blend(c,'b0394a',lip_style(.37,.155)*bell(v/1.15)*ease(fall/.22))
    c=blend(c,'ffcdc2',lip_style(.52,.039)*g(1.08,mz-2.47,5.55,.93))
    c *= (1+nose(0,.04)*g(3.8,tip-4.5,6.0,3.72))[...,None]
    return c
# Two half-surfaces share the eye corners and the full midface. No flat mask or pasted face.
theta=np.r_[np.linspace(0,inner,25)[:-1],np.linspace(inner,outer,85)[:-1],np.linspace(outer,pi/2,54)[:-1],np.linspace(pi/2,pi,78)]
theta=np.r_[-theta[:0:-1],theta]
t=(abs(theta)-inner)/(outer-inner)
lo,hi=lids(t)
def lin(a,b,n):return a+(b-a)*np.linspace(0,1,n)[:,None]+np.zeros_like(theta)
def half(top):
    edge=hi if top else lo
    if top:
        z=np.vstack([lin(edge,31,41)[:-1],lin(31,78,34)[:-1],lin(78,width[-1][0]-4,24)[:-1],lin(width[-1][0]-4,width[-1][0],18)]) 
    else:
        z=np.vstack([lin(width[0][0],width[0][0]+6,27)[:-1],lin(width[0][0]+6,-56,25)[:-1],lin(-56,-18,96)[:-1],lin(-18,edge,40)])
    p=polar(theta,z)
    on=(t>0)&(t<1)
    d=(z[:,on]-edge[on])*(1 if top else -1)
    p[:,on]=rails(np.sign(theta[on]),t[on],d,top)
    return p,tone(p,t)
p,c=half(False);p2,c2=half(True)
# Collapse the two poles before welding. Local chin relief otherwise splits the axis.
p[0,:,1]=np.median(p[0,:,1])
p2[-1,:,1]=np.median(p2[-1,:,1])
head=patch(name+'  |  Face',np.concatenate((p,p2)),porcelain,form,np.concatenate((c,c2)),0,False,False)
# Delete connecting eye quads and weld the meridian seam.
bm=bmesh.new();bm.from_mesh(head.data);bm.faces.ensure_lookup_table()
k=(len(p)-1)*(len(theta)-1)
bmesh.ops.delete(bm,geom=[bm.faces[k+j] for j in range(len(theta)-1)],context='FACES_ONLY')
bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=.0000007)
bmesh.ops.delete(bm,geom=[e for e in bm.edges if not e.link_faces],context='EDGES')
bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
bm.to_mesh(head.data);bm.free();head.data.update()

def thread(name,pts,radius,col,m=fine,group=lines,sides=8):
    # Smooth tapered elliptical section, aligned to the path in image space.
    delta=np.gradient(pts,axis=0)
    K=points(-delta[:,2],0,delta[:,0]);K/=np.linalg.norm(K,axis=1)[:,None]+1e-10
    s=np.linspace(0,2*pi,sides+1)[:,None]
    surf=pts+np.asarray(radius)[...,None]*(cos(s)[...,None]*K+sin(s)[...,None]*[0,-.7,0])
    return patch(name,surf,m,group,col,1,False,True)
def curve(name,co,r0,r1,col,m=sable):
    t=np.linspace(0,1,17);u=t[:,None];a,b,c=co
    xyz=(1-u)**2*a+2*u*(1-u)*b+u**2*c
    thread(name,xyz,.008+r0*(1-t)**r1,blend(fill(t,col),'733744',t*.48),m)
def glint(c,X,Z,xc,zc,w,h,pigment,alpha=1,slant=0):
    r=np.hypot((X-xc+slant*(Z-zc))/w,(Z-zc)/h)
    return blend(c,pigment,alpha*ease((1.05-r)/.36))
if np.min(np.subtract(*lids(np.linspace(.01,.99,100))[::-1]))<=0:raise ValueError('Crossed lid arcs')
def calligraphy(label,sign,control,thickness,shade1,shade2):
    # Four points on the skin as an independent swept quadratic-width strip.
    u=np.linspace(0.,1.,27);t=u[:,None];h=1-t
    a,b,c,d=control
    path=h**3*a+3*h*h*t*b+3*h*t*t*c+t**3*d
    col=blend(fill(u,shade1),shade2,.19+.65*u)
    thread(label,path,.016+thickness*mx(0,1-u)**.83,col,sable)
for sign,side in [(-1,'R'),(1,'L')]:
    t,s=np.meshgrid(np.linspace(0,1,265),np.linspace(0,1,153))
    low=rails(sign,t,0,False);top=rails(sign,t,0,True)
    ob=low+(top-low)*s[...,None]
    x,y,z=np.moveaxis(ob,-1,0)
    xc=sign*I['x']+I['gaze'];zc=I['z']
    X=(x-xc)/I['rx'];Z=(z-zc)/I['rz']
    R=np.hypot(X,Z);A=np.arctan2(Z,X)
    y+=.12-E['bulge']*(4*s*(1-s))*mx(0,sin(pi*t))**.79-.46*ease((1-R)/.61)
    c=fill(x,'fffdfb')
    c=blend(c,'edb6ae',lid_shade(.41,.18)*ease((abs(t-.5)-.269)/.224))
    c=blend(c,'b89fc4',.212*ease((s-.34)/.58))
    c=blend(c,'846985',lid_shade(.64,.42)*ease((s-.652)/.32))
    # Iris gradients follow the curved scleral patch. All detail is object-space pigment.
    h=clip(.508-.5*Z,0,1)
    ocean=ramp(h,I['stops'])
    rays=.41*sin(51*A+4.3*R)+.31*sin(75*A-6*R)+.17*cos(91*A+6.1*R)+.45*sin(20*A-3*R)
    ocean=mx(0,ocean*(1+(detail(.076,.036)*rays*ease((.995-R)/.25))[...,None]))
    ocean=blend(ocean,I.get('spark','7df7ff'),.38*bell((R-.818)/.043)*ease((Z+.035)/.4))
    ocean=blend(ocean,I.get('spark','a1eeff'),.42*bell((Z-.57+.22*X**2)/.075)*ease((.865-R)/.13))
    ocean=blend(ocean,I.get('glow','ffb9d3'),.38*bell((R-.61)/.092)*ease((.019-Z)/.27))
    edge=ramp(h,[(0,'271630'),(.34,I['edge']),(.54,'343157'),(.72,I.get('edge_mid','783869')),(.92,I.get('edge_low','d38b94')),(1,'ae6367')])
    c=blend(c,edge,ease((1.015-R)/.052))
    c=blend(c,ocean,ease((.925+.043*ease(-Z/.55)-R)/.09))
    pr=np.hypot(X,(Z-.042)*I.get('pupil_ratio',.664))
    # Fine broken radial streaks between the limbus and the central ring.
    foil=mx(0,sin(A*35+R*3.4)+.53*cos(A*23-R*3.9)-.42)
    c=blend(c,I.get('glow','ffd1ce'),detail(.176,.058)*foil*bell((R-.65)/.17)*ease((.1-Z)/.36))
    rim=ramp(h,[(.18,'503565'),(.45,I['ring']),(.68,I.get('ring_low','d56793')),(.86,'fdacbc')])
    c=blend(c,rim,ease((.432-pr)/.102))
    core=blend(fill(X,I['pupil']),I.get('pupil_top','4b95c9'),.82*ease((Z+.16)/.62))
    core=blend(core,I.get('pupil_base','dbfff7'),.48*ease((-Z+.045)/.31))
    c=blend(c,core,ease((detail(.269,.277)-pr)/detail(.067,.061)))
    c=blend(c,I.get('pool','fff6ed'),I.get('luster',.88)*bell((Z+.695)/detail(.222,.255))*bell(X/detail(.56,.58))*ease((.928-R)/.142))
    c=blend(c,I.get('spark','a8f9ff'),.21*bell((pr-.318)/.025)*ease((Z-.135)/.4))
    c=blend(c,tint(detail,'241731','262344'),detail(.47,.27)*ease((s-.665)/.328)*ease((1.016-R)/.04))
    c=glint(c,X,Z,-.14,.502,.107,.024,'a5eaff',.62,-.1)
    c=glint(c,X,Z,.53,.378,.114,.023,'6ee9ff',.64,-.31)
    for dx,dz,rad in [(-.45,.29,.045),(.65,.28,.036),(.43,.446,.047),(-.29,.39,.025),(.64,-.48,.028),(-.44,-.57,.054),(.32,-.57,.026)]:
        c=glint(c,X,Z,dx,dz,rad,.86*rad,'fffbea',detail(.9,.21))
    gx,gz=I['glint']
    c=glint(c,X,Z,gx,gz,.258,.236,'a9daff',.38,-.24)
    c=glint(c,X,Z,gx,gz,.164,.15,rgb('fffcf8')*1.48,1,-.32)
    c=glint(c,X,Z,gx+.192,gz+.126,.057,.045,'fffffd',detail(.94,.52))
    c=glint(c,X,Z,.548,-.311,.077,.085,rgb('fff7e1')*1.25,detail(.98,.56))
    c=glint(c,X,Z,.51,-.178,.037,.032,'fffff3',detail(.97,.44))
    patch('瞳 · 曲面虹膜  '+side,ob,iris,eyes,c,0,sign<0,True)
    # Broad top arch, turning down at the outer canthus. Shell extends over the opening.
    ts=np.linspace(0,1,110);w=cubic(ts,E['ink'])
    v=np.linspace(0,1,9)[:,None];d=(.959-v)*w
    line=rails(sign,ts,d,True)
    line[...,1]-=.32+.335*sin(pi*v)
    col=ramp(ts,[(0,'764047'),(.17,'402534'),(.32,C['lash']),(.55,'39273c'),(.84,C['lash']),(1,'472335')])
    col=blend(col,'49344b',.28*bell((v-.71)/.12))
    patch('圆拱上睑  '+side,line,sable,lines,col,1,sign>0)
    # Wing tapers independently from, but meets, the corner. Tip aligns with the lower lid, not the brow.
    a=rails(sign,np.asarray(.895),1.37,True);a[1]-=.57
    b=rails(sign,np.asarray(.981),1.86,True);b[1]-=.68
    wing=E['wing']
    end=rails(sign,np.asarray(1.),0,True)+[sign*wing,.51,.41]
    calligraphy('睫尾  '+side,sign,[a,b,b+[sign*wing*.62,-.16,-1.27],end],2.376,C['lash'],'3b2027')
    a=rails(sign,np.asarray(.764),3.32,True);a[1]-=.5
    calligraphy('挑睫  '+side,sign,[a,a+[sign*2.54,-.19,-.56],a+[sign*4.15,-.15,.52],a+[sign*stroke(5.4,5.75),.13,stroke(2.15,2.11)]],stroke(1.37,1.52),C['lash'],'321d2a')
    a=rails(sign,np.asarray(.675),4.12,True);a[1]-=.37
    calligraphy('细睫  '+side,sign,[a,a+[sign*.61,-.19,.08],a+[sign*1.26,-.23,.23],a+[sign*1.8,.12,1.26]],.45,C['lash'],'482631')
    # Broken lower line: a pale waterline, a russet centre, a short outer sweep.
    rr=rails(sign,ts,0,False);rr[:,1]-=.255
    cc=ramp(ts,[(0,'e6b4af'),(.2,'f3c7bb'),(.32,'b96763'),(.46,'a9574b'),(.66,'ad5d52'),(.765,'e3a498'),(.82,'d29381'),(.935,'6e3432'),(1,'42202c')])
    rad=np.interp(ts,[0,.16,.257,.42,.57,.68,.764,.83,.89,.994,1],stroke(
        np.array([.04,.08,.17,.484,.42,.215,.068,.134,.552,1.46,1.49]),
        np.array([.018,.033,.165,.495,.437,.131,.034,.026,.222,1.83,1.89])))
    thread('下睑 · 暖赭  '+side,rr,rad,cc)
    # Curve through the real canthus so the wing cannot detach in oblique views.
    bottom=rails(sign,np.asarray(.949),0,False);bottom[1]-=.47
    bridge=rails(sign,np.asarray(1.),0,True);bridge[1]-=.47
    upper=rails(sign,np.asarray(.953),1.68,True);upper[1]-=.73
    u=np.linspace(0,1,18)
    aa=u[:,None]
    joint=(1-aa)**2*bottom+2*aa*(1-aa)*(bridge+[sign*.79,-.23,.12])+aa**2*upper
    thread('外眼角  '+side,joint,np.interp(u,[0,.43,.74,1],[.75,1.35,1.44,1.07]),blend(fill(u,'6e322f'),C['lash'],u),sable)
    a=rails(sign,np.asarray(stroke(.852,.826)),0,False);a[1]-=.39
    curve('短下睫  '+side,[a,a+[sign*1.13,-.19,-1.44],a+[sign*stroke(3.07,3.13),-.20,stroke(-2.47,-1.87)]],stroke(.86,.96),stroke(1.26,1.35),'643432')
    a=np.linspace(.058,stroke(.689,.477),58)
    crease=rails(sign,a,cubic(a,E['ink'])+stroke(1.71,1.25)+stroke(.39,.35)*cos(5*a),True);crease[:,1]-=.204
    cc=ramp(a,[(.049,'da9686'),(.279,tint(stroke,'ac6559','bb7764')),(.7,'da9088')])
    thread('柔褶  '+side,crease,.018+stroke(.383,.386)*mx(0,sin(pi*(a-a[0])/np.ptp(a)))**.726,cc)
    a=np.linspace(.193,.706,44);water=rails(sign,a,1.057,False);water[:,1]-=.19
    thread('卧蚕光  '+side,water,.019+.15*sin(pi*(a-a[0])/np.ptp(a)),fill(a,'fff0de'))
    t=np.linspace(0,1,76)
    x=sign*(B['start']+(B['end']-B['start'])*t)
    z=cubic(t,B['arc'])+B.get('asymmetry',.18)*sign*bell((t-.2)/.46)
    v=np.linspace(-1,1,9)[:,None]
    rad=B['width']*mx(0,sin(pi*t))**.55*(1.59-1.284*t)+.018
    q=plane(x,z+v*rad);q[...,1]-=.32+.16*(1-v*v)
    c=ramp(t,[(0,'875855'),(.14,C['brow']),(.342,'472f35'),(.663,'4b353c'),(1,'805451')])
    c=blend(c,'ab716c',.226*ease(v-.01))
    patch('轻眉  '+side,q,brows,lines,c,1,sign<0)
    for j in range(3):
        i=j*1.12
        a=plane(sign*(B['start']+.11+i),z[0]-.32+.104*i);a[1]-=.47
        b=plane(sign*(B['start']+2.12+i),z[0]+.75+.12*i);b[1]-=.58
        d=plane(sign*(B['start']+4.61+i),z[0]+1.24+.11*i);d[1]-=.47
        curve('眉锋  '+side,[a,b,d],.068+.011*j,.66,'765355',brows)
# Shallow closed smile without a heavy lip outline.
s=np.linspace(-1,1,103);x=M['width']*s;z=lipz(x)
v=np.linspace(-1,1,7)[:,None]
w=.016+lip_style(.316,.298)*mx(0,1-s*s)**.79+lip_style(.268,.213)*bell((abs(s)-.861)/.173)
p=plane(x,z+w*v);p[...,1]-=.26
c=ramp(s,[(-1,'cb7a75'),(-.809,tint(lip_style,'9d4642','ba746c')),(-.37,M['color']),(0,tint(lip_style,'c76c69','ce8a7d')),(.46,M['color']),(.81,tint(lip_style,'9b4140','ba746c')),(1,'bb6a67')])
patch('含笑 · 唇隙',p,fine,lines,c,1)
for x1,x2,height,thick in [(-3.17,-.64,-2.21,.126),(.12,1.11,-2.19,.074)]:
    a=np.linspace(0,1,19);x=x1+(x2-x1)*a
    p=plane(x,lipz(x)+height+.15*(a-.5)**2);p[:,1]-=.186
    thread('唇珠  ·  细光',p,lip_style(.009,.007)+lip_style(1,.21)*thick*sin(pi*a),fill(x,'ffe2cf'))
# Sculpted auricle, helix and inner ridge, attached at the temples.
for side,label in [(-1,'R'),(1,'L')]:
    a,r=np.meshgrid(np.linspace(0,2*pi,93),np.linspace(0,pi,63))
    q=sin(r);u=q*cos(a);h=q*sin(a)
    x=cfg['ear']['x']+cfg['ear']['size']*(10.59*u+7.13*h+1.36*u*h-1.45*h*h-1.02)
    z=cfg['ear']['z']+cfg['ear']['size']*(20.55*h+1.87*u)
    y=-2.71+7.86*u-2.3*h-10.29*cos(r)
    gate=ease(cos(r)*4)
    ridge=bell((q-.823)/.15);d=factor=bell((u-.28)/.24)*bell((h-.052)/.49)
    y+=gate*(4.12*d-3.88*ridge-3.46*bell((u-.5-.32*h)/.114)*bell((h+.045)/.53))
    c=fill(x,'f8d4c9');c=blend(c,'cd7372',gate*(.57*d+.19*ease((1-q)/.21)))
    c=blend(c,'ffdfd3',.73*ridge*gate)
    c=blend(c,'da7b75',.62*gate*bell((u-.39)/.11)*bell((h+.039)/.31))
    patch('耳廓  '+label,points(side*x,y,z),porcelain,form,c,1,side>0,True)
# Inspection and photography. Helpers are invisible when the model is orbited.
world=bpy.data.worlds.new('薄暮');sc.world=world;world.use_nodes=True
nt=world.node_tree;nt.nodes.clear();N=nt.nodes;L=nt.links
output=N.new('ShaderNodeOutputWorld')
amb=N.new('ShaderNodeBackground');amb.inputs[0].default_value=(.57,.60,.77,1);amb.inputs[1].default_value=.32
plate=N.new('ShaderNodeBackground');tc=N.new('ShaderNodeTexCoord');sep=N.new('ShaderNodeSeparateXYZ')
L.new(tc.outputs['Window'],sep.inputs[0])
grad=N.new('ShaderNodeValToRGB');ramp1=grad.color_ramp;ramp1.elements[0].color=(*rgb(C['backdrop'][0]),1);ramp1.elements[1].color=(*rgb(C['backdrop'][2]),1)
ramp1.elements.new(.54).color=(*rgb(C['backdrop'][1]),1)
L.new(sep.outputs[1],grad.inputs[0]);L.new(grad.outputs[0],plate.inputs[0])
layer=N.new('ShaderNodeLightPath');sw=N.new('ShaderNodeMixShader')
L.new(layer.outputs[0],sw.inputs[0]);L.new(amb.outputs[0],sw.inputs[1]);L.new(plate.outputs[0],sw.inputs[2]);L.new(sw.outputs[0],output.inputs[0])
def aim(ob,pt):ob.rotation_euler=(Vector(pt)-ob.location).to_track_quat('-Z','Y').to_euler()
def panel(n,pos,size,w,tint):
    data=bpy.data.lights.new(n,'AREA');data.energy=w;data.color=tint;data.shape='DISK';data.size=size
    ob=link(n,data,studio);ob.location=pos;aim(ob,(0,-.45,0));ob.hide_set(True)
panel('柔光',(-2.7,-4.15,3.65),4.75,305,(1.,.865,.793))
panel('浅蓝反射',(3.25,-3.16,1.02),4.1,126,(.774,.86,1.))
panel('侧缘 · 薰衣草',(2.14,1.4,1.93),2.5,149,(.76,.80,1.))
panel('侧缘 · 杏色',(-2.45,.72,.23),2.5,97,(1.,.674,.502))
panel('柔和回光',(0,-2.9,-2.6),3.77,50,(1.,.754,.691))
def camera(n,deg,width,center,tilt):
    d=bpy.data.cameras.new(n);d.type='ORTHO';d.ortho_scale=width
    ob=link(n,d,studio);ang=math.radians(deg)
    ob.location=Vector(center)+Vector((sin(ang),-cos(ang),tilt))*5
    aim(ob,center);ob.hide_set(True);return ob
cam=cfg['camera']
portrait=camera('肖像',cam['yaw'],cam['scale'],(0,cam['focus_y'],cam['height']),.034)
front=camera('正面',0,1.704,(0,-.42,-.086),0)
camera('左斜侧',-36,1.916,(0,-.32,-.083),.022)
camera('右斜侧',36,1.916,(0,-.32,-.083),.022)
camera('侧面',90,2.028,(0,.024,-.048),0)
camera('微仰',-18,1.866,(0,-.36,-.096),-.239)
sc.camera=front if align is not None else portrait
sc.render.engine='CYCLES'
sc.render.image_settings.file_format='PNG';sc.render.image_settings.color_mode='RGB'
sc.render.film_transparent=False;sc.render.resolution_percentage=100
sc.render.resolution_x=1540;sc.render.resolution_y=1410
sc.cycles.samples=9 if args.proof else 42;sc.cycles.use_denoising=True;sc.cycles.max_bounces=5
sc.cycles.use_adaptive_sampling=True;sc.cycles.adaptive_threshold=.014
sc.view_settings.view_transform='Standard';sc.view_settings.exposure=-.46
try:
    prefs=bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type='OPTIX';prefs.get_devices()
    if any(d.type=='OPTIX' for d in prefs.devices):
        for d in prefs.devices:d.use=d.type=='OPTIX'
        sc.cycles.device='GPU';sc.cycles.denoiser='OPTIX'
except (ValueError,RuntimeError,TypeError):pass
bpy.context.view_layer.update()
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active=head
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type!='VIEW_3D':continue
        v=area.spaces.active;rv=v.region_3d
        v.overlay.show_overlays=False;v.show_gizmo=False;v.clip_start=.002;v.clip_end=500
        v.shading.type='MATERIAL'
        v.shading.use_scene_lights=True;v.shading.use_scene_world=True
        v.shading.studiolight_background_alpha=1.
        rv.view_perspective='ORTHO';rv.view_rotation=sc.camera.rotation_euler.to_quaternion()
        rv.view_location=(0,-.36,-.052);rv.view_distance=1.84
        v.lock_camera=False
sc.name=name+'  /  Portrait';head['design']=cfg['design'];head['source_sha256']=stamp
bpy.data.texts.new('面部设计.json').write(json.dumps(cfg,ensure_ascii=False,indent=2))
# Geometry check before saving.
def audit(ob):
    mesh=ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    co=np.empty(len(mesh.vertices)*3,dtype='f');mesh.vertices.foreach_get('co',co)
    assert np.isfinite(co).all()
    bm=bmesh.new();bm.from_mesh(mesh)
    boundary=[e for e in bm.edges if e.is_boundary]
    rim=set(v for e in boundary for v in e.verts);loops=[]
    while rim:
        stack=[rim.pop()];size=0
        while stack:
            v=stack.pop();size+=1
            for edge in v.link_edges:
                w=edge.other_vert(v)
                if edge.is_boundary and w in rim:rim.remove(w);stack.append(w)
        loops.append(size)
    print('HEAD',len(mesh.vertices),sorted(loops),'nonmanifold junctions',sum(len(e.link_faces)>2 for e in bm.edges),flush=True)
    out={'lid_loops':sorted(loops),'junctions':sum(len(e.link_faces)>2 for e in bm.edges),'v':len(bm.verts),'degenerate':sum(f.calc_area()<=1e-13 for f in bm.faces)}
    bm.free()
    if out['junctions'] or len(loops)!=2 or out['degenerate']:raise ValueError(str(out))
    return out
qa=audit(head)
sc.render.filepath='//'+('正面' if sc.camera==front else name)+'.png'
dest=root/(name+'.blend')
bpy.ops.wm.save_as_mainfile(filepath=str(dest),compress=True)
bpy.ops.wm.open_mainfile(filepath=str(dest),load_ui=False,use_scripts=False)
sc=bpy.context.scene
reopened=bpy.data.objects[name+'  |  Face']
if qa!=audit(reopened) or reopened.get('source_sha256')!=stamp:raise RuntimeError('Changed after reopening')
qa['mesh_count']=sum(ob.type=='MESH' for ob in sc.objects)
qa['sha256']=hashlib.sha256(dest.read_bytes()).hexdigest()
qa['reference_sha256']=stamp
qa['images']=[]
sc.render.use_persistent_data=True
for n,w,h in [('肖像',1640,1540),('正面',1450,1300),('左斜侧',1200,1080),('右斜侧',1200,1080),('侧面',1200,1080),('微仰',1200,1080)]:
    sc.camera=bpy.data.objects[n]
    sc.render.resolution_x=w;sc.render.resolution_y=h
    sc.render.resolution_percentage=54 if args.proof else 100
    file=(name if n=='肖像' else n)+'.png'
    sc.render.filepath=str(root/file)
    bpy.ops.render.render(write_still=True)
    qa['images'].append(file)
    if n=='正面':
        # Pixels per design unit, using the real raster size, independent of pupil fit.
        import struct
        with (root/file).open('rb') as png:
            png.seek(16)
            rw,rh=struct.unpack('>II',png.read(8))
        width=sc.camera.data.ortho_scale*100
        center_z=sc.camera.location.z*100
        density=max(rw,rh)/width
        origin=[rw/2-sc.camera.location.x*100*density,rh/2+center_z*density]
        qa['frame']={'width':width,'center_z':center_z,'resolution':[rw,rh],
                     'render_origin':origin,'pixels_per_unit':density}
qa['comparison']=None
if align is not None and unit is not None and not args.no_compare:
    import importlib.util
    spec=importlib.util.spec_from_file_location('portrait_compare',Path(__file__).with_name('portrait_compare.py'))
    compare=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compare)
    page=compare.build_comparison(sheet=args.sheet,render=root/'正面.png',sheet_center=align,
        render_center=origin,sheet_span=1/unit,render_span=density,
        out=root/'神态对照.html',title=name+' · 正面神态对照')
    qa['comparison']={'file':page.name,'sheet_origin':align,'unit_per_pixel':unit}

qa['seconds']=round(time.monotonic()-start,2)
(root/'check.json').write_text(json.dumps(qa,ensure_ascii=False,indent=2),encoding='utf8')
print('VERIFIED',qa,flush=True)
