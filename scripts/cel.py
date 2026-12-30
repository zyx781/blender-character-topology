"""Editable cel materials. The original surface networks remain in each material.
This module never changes vertex positions, geometry, subdivision, cameras or bindings.
Use setup_stage only in the stand-alone photo scene, not in an artist's working scene.
"""
import math
import bpy
import numpy as np
if __package__:
    from . import builder as kit
else:
    import builder as kit

INK='CT Ink'
SUN=np.array([-.386,-.919,.476])
SUN=tuple(SUN/np.linalg.norm(SUN))
def srgb(h):
    return tuple(kit.srgb(h))+(1.,)

def role(m):
    if m.name.startswith('Iris.'): return 'iris'
    if m.name.startswith(('眼褶','眼下','眉睫','Seams')): return 'ink'
    if m.name.startswith('Nail bed'): return 'nail'
    if m.name.startswith('Skin tone'): return 'skin'
    if m.get('tone')=='hair': return 'hair'
    if m.name.startswith('Blade •'): return 'sword'
    if m.name.startswith(('Hairpin','Clasps','Fasteners','Seam accent')): return 'gold'
    if m.name.startswith(('Boot leather','Handle •','Sole midlayer','鞋底')): return 'boot'
    return 'cloth'

def connect(g,x,s):
    if isinstance(x,bpy.types.NodeSocket):
        g.links.new(x,s)
    else:
        s.default_value=x

def auto(g,nd,ox=0,oy=0):
    """Lay out only our own nodes. Existing artist nodes are never rearranged."""
    depth={}
    def col(n):
        if n not in depth:
            depth[n]=1+max([col(l.from_node) for i in n.inputs for l in i.links if l.from_node in nd],default=-1)
        return depth[n]
    for n in nd: col(n)
    rows={}
    xx=ox
    for ix in range(1+max(depth.values(),default=0)):
        used=0
        cols=[n for n in nd if depth[n]==ix]
        w=0
        for n in cols:
            n.location=(xx,oy-used)
            n.width=260 if n.type in ('GROUP','VALTORGB') else 184
            h=455 if n.type in ('NEW_GEOMETRY','TEX_COORD','VECT_MATH','MAP_RANGE','MIX_RGB','MATH') else 320
            if n.type in ('GROUP','GROUP_INPUT'):h=220+28*(len(n.inputs)+len(n.outputs))
            used+=h
            w=max(w,n.width)
        xx+=w+75

class Nodes:
    def __init__(self,tree):
        self.g=tree
        self.all=[]
    def node(self,name,label='',**props):
        n=self.g.nodes.new(name if name.startswith(('Node','Compositor')) else 'ShaderNode'+name)
        if label:n.label=label
        for k,v in props.items():setattr(n,k,v)
        self.all.append(n)
        return n
    def op(self,kind,a,b=0,c=0,label='',clamp=False):
        n=self.node('Math',label,operation=kind,use_clamp=clamp)
        for i,arg in enumerate([a,b,c]):connect(self.g,arg,n.inputs[i])
        return n.outputs[0]
    def add(self,a,b,label=''):return self.op('ADD',a,b,label=label)
    def sub(self,a,b,label=''):return self.op('SUBTRACT',a,b,label=label)
    def mul(self,a,b,label=''):return self.op('MULTIPLY',a,b,label=label)
    def mad(self,a,b,c,label='',clamp=False):return self.op('MULTIPLY_ADD',a,b,c,label=label,clamp=clamp)
    def vs(self,kind,a,b=None,c=None,label=''):
        n=self.node('VectorMath',label,operation=kind)
        connect(self.g,a,n.inputs[0])
        if b is not None:connect(self.g,b,n.inputs[3 if kind=='SCALE' else 1])
        if c is not None:connect(self.g,c,n.inputs[2])
        return n.outputs['Value' if kind in ('LENGTH','DOT_PRODUCT','DISTANCE') else 'Vector']
    def color(self,a,b,t,blend='MIX',label=''):
        n=self.node('MixRGB',label,blend_type=blend)
        for inp,x in zip(n.inputs,[t,a,b]):connect(self.g,x,inp)
        return n.outputs[0]
    def mult(self,a,b,label=''):
        return self.vs('MULTIPLY',a,b,label=label)
    def scale(self,a,t,label=''):
        return self.vs('SCALE',a,t,label=label)
    def split(self,a):
        n=self.node('SeparateXYZ')
        connect(self.g,a,n.inputs[0])
        return tuple(n.outputs)
    def ramp(self,a,stops,label):
        n=self.node('ValToRGB',label)
        r=n.color_ramp
        r.interpolation='EASE'
        for i,(x,c) in enumerate(stops):
            s=r.elements[i] if i<2 else r.elements.new(x)
            s.position=x
            s.color=srgb(c) if isinstance(c,str) else (*c,1.)
        connect(self.g,a,n.inputs['Fac'])
        return n.outputs[0]
    def smooth(self,a,b,x,label='',lo=0.,hi=1.):
        n=self.node('MapRange',label,interpolation_type='SMOOTHSTEP',clamp=True)
        for i,v in enumerate([x,a,b,lo,hi]):connect(self.g,v,n.inputs[i])
        return n.outputs[0]
    def scalar(self,x,label):
        n=self.node('Value',label)
        n.outputs[0].default_value=x
        return n.outputs[0]
    def ellipse(self,p,center,rad,label):
        v=self.vs('SUBTRACT',p,center)
        d=self.vs('LENGTH',self.mult(v,tuple(1./a for a in rad)))
        return self.smooth(1.,.0,d,label)
    def finish(self):
        seen=set()
        def visit(n):
            if n not in seen:
                seen.add(n)
                for slot in n.inputs:
                    for link in slot.links:visit(link.from_node)
        for n in self.all:
            if n.type in ('GROUP_OUTPUT','OUTPUT_MATERIAL','OUTPUT_WORLD','COMPOSITE'):visit(n)
        if not seen:raise RuntimeError('Missing output')
        live=[n for n in self.all if n in seen]
        for n in self.all:
            if n not in seen:self.g.nodes.remove(n)
        auto(self.g,live)

LABEL={'skin':'皮肤与五官','hair':'发束','cloth':'布料','gold':'金属','sword':'剑身','boot':'皮革','iris':'虹膜','ink':'眉睫','nail':'指甲'}
BRUSH='CT pigment'
def paint(root):
    """Add non-destructive paint channels to the existing vertices. No new faces."""
    cfg=kit.settings(root)
    runner=cfg.preset=='runner'
    s=kit.step
    for o in kit.meshes(root):
        m=o.data
        if not (o.name.startswith(('Cropped jacket','裤身','Folded silk','Belt')) or o.get('part') in ('body','hair')):
            continue
        if kit.REFERENCE not in m.attributes:continue
        source=kit._read(m.attributes[kit.REFERENCE])
        x,y,z=source.T
        xx=np.abs(x)
        out=np.zeros_like(source)
        if o.get('part')=='body':
            # Suppress spurious second edges where a recessed lip would cast a dark depth line.
            skin=kit.body(root)
            coords=(kit.positions(m)-np.asarray(skin['head_origin']))@np.array(skin['head_basis']).reshape(3,3)/(np.asarray(skin['head_axes'])*.01)
            u,v,w=coords.T
            out[:,0]=s(4.75,2.73,np.abs(u))*s(-3.8,-5.7,v)*s(2.44,1.53,abs(w+6.46))
            out[:,1]=s(7.,3.6,np.abs(u))*s(-2.,-5.,v)*s(1.8,-.28,w)*s(-10.,-6.,w)
        elif o.get('part')=='hair':
            n=len(source)
            if n%16==0 and len(m.polygons)+14==n:
                # Lock cross section, small individual phase, and root-to-tip direction.
                i=np.arange(n)
                seed=(np.sin(np.sum(source.mean(0)*np.array([242.,180.,275.])))*17.71)%1
                out[:,0]=.5+.5*np.cos((i%16)*math.pi/8.)
                out[:,1]=seed
                out[:,2]=np.floor(i/16)/(n/16-1.)
            else:out[:,0:2]=.5
        else:
            # Tapered creases, anchored to the original jacket and trouser seam positions in metres.
            # Paint a signed field. The shader controls the sharpness after subdivision.
            top=o.name.startswith('Cropped jacket')
            pant=o.name.startswith('裤身')
            marks=np.full(len(source),-4.,dtype='f')
            shine=marks.copy()
            def fold(a,b,za,zb,w,arc=0.,amp=1.,side=0,back=False,gloss=0.):
                t=((xx-a)/(b-a)).clip(-1.7,2.7)
                height=za+(zb-za)*t-4.*arc*t*(1.-t)
                radius=4.*t*(1.-t)
                val=(radius*(.80+.48*t)-np.abs((z-height)/w))*amp
                area=(s(.005,.058,y) if back else s(-.017,-.065,y))
                if side!=0:area*=s(-.004,.019,x*side)
                val=np.minimum(val,area*5.-4.)
                np.maximum(marks,val,out=marks)
                if gloss:
                    lit=radius*.86-np.abs((z-height-w*(.6+.32*radius))/(w*gloss))
                    np.maximum(shine,np.minimum(lit,area*5.-4.),out=shine)
            if top:
                shift=-.044 if runner else 0.
                fold(.042,.138,1.36+shift,1.385+shift,.006,.016,side=-1,gloss=.46)
                fold(.057,.169,1.35+shift,1.401+shift,.006,.012,side=1)
                fold(.114,.161,1.341+shift,1.434+shift,.006,-.008,side=1)
                fold(.057,.126,1.232+shift,1.286+shift,.008,.013,side=-1)
                fold(.071,.139,1.244+shift,1.271+shift,.006,.012,side=1)
                fold(.005,.116,1.197+shift,1.233+shift,.008,.016,gloss=.32,side=1)
                fold(.033,.142,1.192+shift,1.205+shift,.007,.009,side=-1)
                fold(.148,.235,1.38+shift,1.397+shift,.01,-.004)
                fold(.024,.151,1.218+shift,1.284+shift,.012,.012,back=True)
                fold(.008,.136,1.20+shift,1.216+shift,.009,.022,back=True)
                fold(.097,.162,1.226+shift,1.409+shift,.008,-.006,back=True)
            elif pant:
                fold(.031,.185,.543,.59,.015,.018,gloss=.48)
                fold(.058,.198,.609,.555,.01,.025,side=-1)
                fold(.016,.147,.51,.526,.012,.023,side=1)
                fold(.045,.173,.442,.458,.011,.011,side=-1)
                fold(.044,.195,.48,.42,.014,.009,side=1,gloss=.47)
                fold(.014,.156,.432,.383,.01,-.012)
                fold(.054,.183,.387,.425,.009,.009,side=-1)
                fold(.035,.174,.573,.541,.013,.009,back=True)
                fold(.029,.167,.41,.449,.012,.019,back=True)
            else:
                fold(.021,.137,1.12,1.151,.005,.003)
                fold(.019,.146,1.129,1.101,.005,-.004)
                fold(.009,.147,1.128,1.136,.009,.008,back=True)
            out[:,0]=np.clip((marks+1.7)*.3,0.,1.)
            out[:,1]=np.clip((shine+1.7)*.3,0.,1.)
        if BRUSH in m.attributes:
            m.attributes[BRUSH].data.foreach_set('vector',np.asarray(out,dtype='f',order='C').ravel())
        else:kit._attr(m,BRUSH,out)
        m.update()

def _group(key,skin,cfg,bare=False):
    g=bpy.data.node_groups.new('三渲二 · '+LABEL[key],'ShaderNodeTree')
    g.interface.new_socket(name='表面',in_out='OUTPUT',socket_type='NodeSocketShader')
    tint=g.interface.new_socket(name='底色',in_out='INPUT',socket_type='NodeSocketColor')
    tint.default_value=(.5,.5,.5,1.)
    if key=='hair':
        x=g.interface.new_socket(name='发丝',in_out='INPUT',socket_type='NodeSocketFloat')
        x.default_value=.5
    f=Nodes(g)
    out=f.node('NodeGroupOutput')
    param=f.node('NodeGroupInput')
    color=param.outputs[0]
    geo=f.node('NewGeometry','模型表面')
    norm=geo.outputs['Normal']
    rot=f.node('VectorTransform','相机空间',vector_type='NORMAL',convert_from='WORLD',convert_to='CAMERA')
    connect(g,norm,rot.inputs[0])
    n=f.mult(rot.outputs[0],(1.,1.,-1.),'镜头朝向')
    nx,ny,nz=f.split(n)
    keylight=f.vs('DOT_PRODUCT',n,(-.473,.549,.689),label='左上方的主光')
    p=f.mad(keylight,.5,.5,'归一化')
    def coords():
        obj=f.node('TexCoord','物体坐标').outputs['Object']
        v=f.vs('SUBTRACT',obj,tuple(skin['head_origin']),label='头部中心')
        r=np.array(skin['head_basis']).reshape(3,3)
        axes=np.asarray(skin['head_axes'])*.01
        u=f.node('CombineXYZ','沿头部的局部坐标')
        for k in range(3):
            connect(g,f.vs('DOT_PRODUCT',v,tuple(r[:,k]/axes[k]),label='轴 '+str(k+1)),u.inputs[k])
        return u.outputs[0]
    pr=f.node('Attribute','笔触 · 顶点随形',attribute_name=BRUSH)
    brush,phase,along=f.split(pr.outputs['Vector'])
    tint=(.49,.48,.63)
    shade=.28
    if key=='ink':
        col=f.color(color,srgb('231728'),.23,label='暖墨')
        shade=0.
    elif key=='iris':
        blue=f.split(color)[2]
        col=f.mult(color,(1.035,1.058,1.10),'虹膜与眼神光')
        col=f.color(col,srgb('EFEDF2'),f.mul(f.smooth(.57,.744,blue),.53),label='眼白冷调')
        shade=0.
    elif key in ('skin','nail'):
        pos=coords()
        x,y,z=f.split(pos)
        face=f.mul(f.smooth(-11.8,-9.5,z),f.smooth(-.65,-4.8,y),'正脸区域')
        # Blend sculpted and an idealized cheek normal. Do not flatten the jaw silhouette.
        raw=color
        v=f.vs('SUBTRACT',pos,(0.,.1,-.8))
        pretend=f.vs('NORMALIZE',f.mult(v,(1.15,1.,.60)))
        R=np.asarray(skin['head_basis']).reshape(3,3)
        q=f.node('CombineXYZ','柔化脸颊')
        for k in range(3):connect(g,f.vs('DOT_PRODUCT',pretend,tuple(R[k,:])),q.inputs[k])
        cam=f.node('VectorTransform','按镜头修正脸侧',vector_type='NORMAL',convert_from='OBJECT',convert_to='CAMERA')
        connect(g,q.outputs[0],cam.inputs[0])
        face_light=f.vs('DOT_PRODUCT',cam.outputs[0],(-.48,.38,-.79),label='面部受光')
        lit=f.add(keylight,f.mul(f.sub(face_light,keylight),f.mul(face,.87)))
        value=f.mad(lit,.5,.5)
        factor=f.ramp(value,[(0,(.775,.52,.54)),(.516,(.83,.607,.57)),(.535,(.975,.97,.972)),(.802,(1.,.997,.983)),(.899,(1.01,1.,1.))],'肤色 · 明暗界线')
        rgb=np.median(kit._read(skin.data.color_attributes['Skin tint'],4)[:,:3],axis=0)
        clean=f.color(raw,tuple(rgb)+(1.,),f.mul(face,.975),label='去除次要明暗')
        base=f.vs('MULTIPLY_ADD',clean,(.912,1.076,1.1),(.164,.156,.187) if cfg.preset=='runner' else (.146,.091,.099),'暖肤色')
        center=f.vs('ABSOLUTE',pos)
        # Redness is restricted to cheeks and the bridge, away from the neck and hands.
        cheek=f.ellipse(center,(4.8,7.45,1.7),(3.9,4.,2.18),'面颊微红')
        base=f.color(base,srgb('FC816B'),f.mul(cheek,.17),label='面颊')
        col=f.mult(base,factor)
        # The small accents are shaded on the existing skin in anatomical coordinates.
        ax=f.op('ABSOLUTE',x)
        width=f.smooth(2.195,1.758,ax)
        front=f.smooth(-5.5,-6.8,y)
        bend=(.078 if cfg.preset=='runner' else -.020)+cfg.smile*.072
        track=f.sub(f.add(z,6.533),f.mul(bend,f.mul(x,x)))
        lips=f.mul(f.mul(width,front),f.smooth(.099,.047,f.op('ABSOLUTE',track),'唇线'))
        col=f.color(col,srgb('492526'),lips,label='唇线')
        under=f.ellipse(pos,(0.,-7.92,-7.59),(1.05,1.2,.17),'下唇阴影')
        col=f.color(col,srgb('BB765F'),f.mul(under,.632))
        level=f.add(z,4.797)
        radius=f.mad(level,.495,.014)
        triangle=f.op('ABSOLUTE',f.sub(x,f.mad(level,.26,.025)))
        taper=f.smooth(.068,-.048,f.sub(triangle,radius))
        top=f.smooth(.552,.467,f.add(level,f.mul(x,.295)))
        nose=f.mul(f.mul(top,taper),f.smooth(-7.74,-8.43,y))
        col=f.color(col,srgb('C27C58'),f.mul(nose,.52),label='鼻底')
        tip=f.ellipse(pos,(-.218,-9.64,-3.872),(.215,.91,.135),'鼻尖高光')
        col=f.color(col,srgb('FFF5CF'),tip)
        shade=.65
        avoid=f.ellipse(pos,(0.,-8.7,-5.24),(5.3,4.7,5.6),'五官明暗保护')
        shade_mask=f.smooth(.048,.385,avoid,lo=1.,hi=.045)
        tint=(.74,.51,.475)
    elif key=='hair':
        pos=coords()
        x,y,z=f.split(pos)
        # Offset the glints across individual locks so they break at strand boundaries.
        flow=param.outputs[1]
        plank=f.add(z,f.mul(f.mul(x,x),.028))
        axis=f.add(f.add(plank,f.mul(flow,.485)),f.mad(phase,1.14,-.408))
        noise=f.node('TexNoise','沿发束打散')
        connect(g,f.mult(pos,(1.18,.94,.23)),noise.inputs['Vector'])
        noise.inputs['Scale'].default_value=1.05
        noise.inputs['Detail'].default_value=1.
        gaps=noise.outputs['Fac']
        breaks=f.mul(f.sub(gaps,.5),1.68)
        strand=f.op('SINE',f.add(f.mul(brush,25.37),f.mul(phase,9.87)))
        size=f.add(f.mul(.573,flow),f.mad(strand,.246,-.028))
        k=f.sub(f.op('ABSOLUTE',f.add(f.sub(axis,9.43 if cfg.preset=='runner' else 9.13),breaks)),size)
        band=f.smooth(.102,-.034,k,'断续的发丝反光')
        slab=f.mul(f.smooth(.24,.59,keylight),f.smooth(.09,.5,nz))
        spec=f.mul(f.mul(slab,band),f.mul(flow,f.smooth(.274,.474,gaps)))
        grad=f.ramp(p,[(0,(.52,.425,.47)),(.52,(.62,.50,.595)),(.538,(.94,.91,.944)),(.83,(1.,.99,1.)),(.85,(1.12,1.1,1.08)),(1.,(1.19,1.17,1.14))],'发束 · 色阶')
        # Add just enough ambient colour to separate dark hair and inner ink.
        base=f.vs('MULTIPLY_ADD',color,(1.22,1.07,.998),(.0042,.0029,.0032),'暗处留色')
        col=f.mult(base,grad)
        hue=f.smooth(.03,.23,f.split(color)[0])
        pearl=f.color(srgb('929CBD'),srgb('FFBD82'),hue,label='冷暖发色')
        col=f.color(col,pearl,f.mul(spec,.47),label='发丝反光')
        edge=f.smooth(.251,.075,nz,'发束之间的细线')
        col=f.color(col,f.mult(col,(.34,.245,.36)),edge,label='发丝暗边')
        shade=.43
        tint=(.45,.423,.565)
    else:
        if key in ('gold','sword'):
            d=f.vs('DOT_PRODUCT',n,(.355,.846,.397))
            band=f.mad(d,.5,.5)
            grad=f.ramp(band,[(0,(.82,.78,.83)),(.18,(.94,.96,1.)),(.20,(.47,.40,.50)),(.425,(.39,.29,.36)),(.444,(.98,.92,.905)),(.66,(1.,1.03,1.13)),(.67,(.69,.65,.75)),(.761,(.71,.68,.78)),(.784,(1.28,1.18,1.05)),(.96,(1.12,1.06,1.))],'金属 · 反射色带')
            col=f.mult(color,grad)
            glint=f.smooth(.068,.031,f.op('ABSOLUTE',f.sub(d,.768)),'金属窄高光')
            col=f.color(col,srgb('FFF2C9' if key=='gold' else 'ECFDFF'),f.mul(glint,.82))
            shade=.36
        else:
            grad=f.ramp(p,[(0,(.395,.382,.485)),(.316,(.422,.398,.49)),(.337,(.498,.476,.6)),(.618,(.581,.56,.664)),(.638,(.989,.982,.986)),(.89,(1.012,1.005,1.01)),(.91,(1.095,1.091,1.116)),(1,(1.156,1.169,1.19))],'衣褶 · 三级明暗')
            base=f.vs('MULTIPLY_ADD',color,(1.,.98,.934),(.0076,.0073,.0078),'透气的暗部')
            col=f.mult(base,grad)
            if key=='cloth':
                darker=f.mult(col,(.412,.461,.54))
                col=f.color(col,darker,f.mul(.676,f.smooth(.439,.523,brush,'衣褶的转折')))
                col=f.scale(col,f.smooth(.419,.518,phase,'折痕亮边',lo=1.,hi=1.122))
            if key=='boot':
                highlight=f.smooth(.92,.955,keylight,'皮革反光')
                col=f.color(col,srgb('8290AD'),f.mul(highlight,.13))
            tint=(.42,.405,.553)
            shade=.57
    if key not in ('iris','ink'):
        # Restrict the rim to the illuminated upper-left edge of the surface.
        grazing=f.smooth(.315,.12,nz)
        side=f.smooth(.39,.71,f.sub(f.mul(ny,.73),f.mul(nx,.63)))
        rim=f.mul(f.mul(side,grazing),{'skin':.14,'nail':.28,'hair':.093,'gold':.64,'sword':.43,'cloth':.077,'boot':.063}[key])
        col=f.color(col,srgb('FFE8B5' if key in ('skin','nail','gold') else 'CADFFF'),rim,label='受光边缘')
    if not bare and key in ('skin','nail','cloth','hair'):
        ao=f.node('AmbientOcclusion','收拢指缝与衣领',samples=4)
        ao.inputs['Distance'].default_value=(.013 if key in ('skin','nail') else .025)*cfg.height/180.
        touch=f.smooth(.789,.23,ao.outputs['AO'],'接触暗部')
        if key in ('skin','nail'):
            touch=f.mul(touch,f.sub(1.,face))
            col=f.color(col,f.mult(col,(.568,.341,.335)),touch,label='手指和耳后留影')
        else:
            col=f.color(col,f.mult(col,(.562,.556,.675)),touch,label='衣摆与发梢留影')
    if bare:shade=0.
    if shade:
        # The ambient band is self-lit. A real Cycles sun adds only the light-facing term.
        # Contact shadows stay chromatic and never turn solid black.
        facing=f.vs('DOT_PRODUCT',norm,SUN)
        k=f.mul(f.smooth(.018,.21,facing),f.scalar(shade,'投影浓度'))
        if key in ('skin','nail'):k=f.mul(k,shade_mask)
        ambient=f.color(col,f.mult(col,tint),k,label='接触色')
        direct=f.vs('SUBTRACT',col,ambient)
        sun=f.node('BsdfDiffuse','发梢与衣褶的真实投影')
        connect(g,direct,sun.inputs['Color'])
        sun_n=f.node('CombineXYZ','主光方向')
        for i in range(3):sun_n.inputs[i].default_value=SUN[i]
        connect(g,sun_n.outputs[0],sun.inputs['Normal'])
        sun.inputs['Roughness'].default_value=0.
    else:ambient=col
    emission=f.node('Emission','画面固有色')
    connect(g,ambient,emission.inputs['Color'])
    result=emission.outputs[0]
    if shade:
        add=f.node('AddShader','色块加投影')
        connect(g,result,add.inputs[0])
        connect(g,sun.outputs[0],add.inputs[1])
        result=add.outputs[0]
    connect(g,result,out.inputs[0])
    f.finish()
    return g
def apply(root,studio=True):
    paint(root)
    groups={}
    skin=kit.body(root)
    meshes=kit.meshes(root)
    mats={ma for o in meshes for ma in o.data.materials if ma}
    for ma in sorted(mats,key=lambda m:m.name):
        if ma.get('ct_cel'):
            raise RuntimeError('材质已包含三渲二。请在保留的原件上应用。')
        tree=ma.node_tree
        key=role(ma)
        if key not in groups:groups[key]=_group(key,skin,kit.settings(root),not studio)
        bs=next(x for x in tree.nodes if x.type=='BSDF_PRINCIPLED')
        inp=bs.inputs['Base Color']
        out=next(x for x in tree.nodes if x.type=='OUTPUT_MATERIAL' and x.is_active_output)
        n=tree.nodes.new('ShaderNodeGroup')
        n.node_tree=groups[key]
        n.name='CT · 画面'
        n.label='三渲二 · '+LABEL[key]
        n.width=238
        n.location=(out.location.x,out.location.y+480.)
        n.use_custom_color=True
        n.color=(.137,.317,.32)
        if inp.is_linked:connect(tree,inp.links[0].from_socket,n.inputs[0])
        else:n.inputs[0].default_value=ma.diffuse_color
        if key=='hair':
            index=int(ma.name.split(' ')[1][:2])
            n.inputs[1].default_value=(.17,.52,.86,.125,1.)[min(4,index)]
        switch=tree.nodes.new('ShaderNodeMixShader')
        switch.name='CT · 模式'
        switch.label='原材质  0    /    三渲二  1'
        switch.inputs[0].default_value=1.
        switch.width=222
        switch.location=(n.location.x+340,n.location.y-125.)
        connect(tree,out.inputs[0].links[0].from_socket,switch.inputs[1])
        connect(tree,n.outputs[0],switch.inputs[2])
        out.location=(switch.location.x+285,switch.location.y)
        connect(tree,switch.outputs[0],out.inputs[0])
        if studio:
            z=tree.nodes.new('ShaderNodeCameraData')
            z.location=(n.location.x-241,n.location.y+512)
            v=tree.nodes.new('ShaderNodeMath')
            v.operation='MULTIPLY_ADD'
            v.location=(n.location.x,n.location.y+523)
            v.label='轮廓深度'
            v.inputs[1].default_value=-.03125
            v.inputs[2].default_value=1.
            connect(tree,z.outputs['View Z Depth'],v.inputs[0])
            aov=tree.nodes.new('ShaderNodeOutputAOV')
            aov.aov_name=INK
            aov.label='描线'
            aov.location=(n.location.x+323,n.location.y+515)
            combine=tree.nodes.new('ShaderNodeCombineXYZ')
            combine.location=(n.location.x+229,n.location.y+535)
            aov.location.x+=241
            combine.inputs[1].default_value=1.
            combine.inputs[2].default_value={'skin':.86,'nail':.86,'hair':.36,'ink':.72,'iris':.8}.get(key,.12)
            if key=='skin':
                a=tree.nodes.new('ShaderNodeAttribute')
                a.attribute_name=BRUSH
                a.location=(n.location.x-240,n.location.y+959)
                sep=tree.nodes.new('ShaderNodeSeparateXYZ')
                sep.location=(n.location.x,n.location.y+898)
                connect(tree,a.outputs['Vector'],sep.inputs[0])
                v2=tree.nodes.new('ShaderNodeMath')
                v2.location=(n.location.x+229,n.location.y+912)
                v2.operation='MULTIPLY_ADD'
                v2.inputs[1].default_value=.2
                v2.inputs[2].default_value=.8
                connect(tree,sep.outputs[0],v2.inputs[0])
                connect(tree,v2.outputs[0],combine.inputs[2])
            connect(tree,v.outputs[0],combine.inputs[0])
            connect(tree,combine.outputs[0],aov.inputs['Color'])
        ma['ct_cel']=key
    root['ct_cel']='render' if studio else 'ambient'
    return groups

def paper(tree,floor):
    tree.nodes.clear()
    f=Nodes(tree)
    uv=f.node('TexCoord')
    x,y,z=f.split(uv.outputs['Window'])
    grad=f.ramp(y,[(0,'CAD4DD'),(.31,'E8EBEB'),(.66,'F6F2E8'),(1,'D3DFE6')],'纸张底色')
    if floor:
        v=uv.outputs['Object']
        r=f.vs('LENGTH',f.mult(v,(1.45,2.8,1.)))
        blob=f.smooth(.68,.22,r)
        shadow=f.mul(blob,.22)
        c=f.color(grad,srgb('505E78'),shadow,label='脚下投影')
        dist=f.vs('LENGTH',v)
        w=f.smooth(.91,.45,dist)
        sun=f.node('BsdfDiffuse','投影细部')
        sun.inputs['Normal'].default_value=SUN
        ground=f.scale(c,f.mul(w,.39))
        connect(tree,ground,sun.inputs['Color'])
        amb=f.vs('SUBTRACT',c,ground)
        emission=f.node('Emission')
        connect(tree,amb,emission.inputs[0])
        add=f.node('AddShader')
        connect(tree,sun.outputs[0],add.inputs[0])
        connect(tree,emission.outputs[0],add.inputs[1])
        out=f.node('OutputMaterial')
        connect(tree,add.outputs[0],out.inputs[0])
    else:
        ray=f.node('LightPath')
        bg=f.node('Background')
        connect(tree,grad,bg.inputs[0])
        connect(tree,ray.outputs['Is Camera Ray'],bg.inputs[1])
        connect(tree,bg.outputs[0],f.node('OutputWorld').inputs[0])
    f.finish()

def lines(sc,ink=1.):
    sc.use_nodes=True
    sc.render.use_compositing=True
    sc.render.use_freestyle=False
    tr=sc.node_tree
    tr.nodes.clear()
    f=Nodes(tr)
    layer=bpy.context.view_layer
    a=layer.aovs.add()
    a.name=INK
    a.type='COLOR'
    rl=f.node('CompositorNodeRLayers','画面与深度')
    rl.layer=layer.name
    layer.update()
    def m(op,left,right,label='',clip=False):
        n=f.node('CompositorNodeMath',label,operation=op,use_clamp=clip)
        connect(tr,left,n.inputs[0]);connect(tr,right,n.inputs[1])
        return n.outputs[0]
    def width(k,input):
        node=f.node('CompositorNodeDilateErode','线宽',mode='DISTANCE',distance=k)
        connect(tr,input,node.inputs[0])
        return node.outputs[0]
    sep=f.node('CompositorNodeSeparateColor','深度 · 覆盖 · 色型')
    connect(tr,rl.outputs[INK],sep.inputs[0])
    depth,cover,tone=sep.outputs[0],sep.outputs[1],sep.outputs[2]
    er=width(-1,cover)
    outer=m('SUBTRACT',width(1,cover),er,'外轮廓')
    far=m('SUBTRACT',depth,width(-1,depth))
    near=m('SUBTRACT',width(1,depth),depth)
    def cutoff(v,s):
        return m('MULTIPLY',m('MULTIPLY',m('SUBTRACT',v,.000192),2350.,'遮挡',True),s)
    inner=m('ADD',cutoff(far,.72),cutoff(near,.57),'内部线',True)
    inside=m('MULTIPLY',inner,m('GREATER_THAN',er,.9999))
    total=m('MAXIMUM',inside,outer,'里外分线')
    keep=m('MAXIMUM',m('LESS_THAN',width(2,tone),.937),m('LESS_THAN',width(-2,cover),.18),'保留侧脸轮廓')
    total=m('MULTIPLY',total,keep,'唇线不重复勾边')
    edge=f.node('CompositorNodeAntiAliasing','柔化线沿')
    connect(tr,total,edge.inputs[0])
    amount=m('MULTIPLY',edge.outputs[0],ink,'墨线深浅')
    mix=f.node('CompositorNodeMixRGB','深靛描边',blend_type='MIX')
    connect(tr,amount,mix.inputs[0])
    connect(tr,rl.outputs['Image'],mix.inputs[1])
    color=f.node('CompositorNodeMixRGB','根据材质调墨',blend_type='MIX')
    connect(tr,m('MULTIPLY',width(1,tone),1.),color.inputs[0])
    color.inputs[1].default_value=srgb('111125')
    color.inputs[2].default_value=srgb('4C272C')
    connect(tr,color.outputs[0],mix.inputs[2])
    alpha=f.node('CompositorNodeSetAlpha','保留底图透明度',mode='REPLACE_ALPHA')
    connect(tr,mix.outputs[0],alpha.inputs[0])
    connect(tr,rl.outputs['Alpha'],alpha.inputs[1])
    out=f.node('CompositorNodeComposite')
    connect(tr,alpha.outputs[0],out.inputs[0])
    f.finish()

def setup_stage(sc):
    from mathutils import Vector
    sc.render.engine='CYCLES'
    sc.view_settings.view_transform='Standard'
    sc.view_settings.look='None'
    sc.view_settings.exposure=0.
    sc.view_settings.gamma=1.
    sc.cycles.max_bounces=0
    sc.cycles.use_denoising=False
    sc.cycles.use_adaptive_sampling=False
    sc.cycles.samples=16
    sc.cycles.filter_width=1.38
    sc.cycles.use_light_tree=False
    sc.render.use_persistent_data=True
    for o in sc.objects:
        if o.type=='LIGHT':
            o.hide_render=True
            o.hide_set(True)
        elif o.name.startswith('接影台') and o.type=='MESH':
            paper(o.data.materials[0].node_tree,True)
        elif o.get('part')=='face':
            o.visible_shadow=False
    paper(sc.world.node_tree,False)
    sc.world.name='淡彩背景'
    data=bpy.data.lights.new('三渲二 · 光','SUN')
    data.energy=math.pi
    data.angle=.009
    light=bpy.data.objects.new('三渲二 · 光',data)
    light.rotation_euler=Vector(SUN).to_track_quat('Z','Y').to_euler()
    light.location=tuple(3*np.array(SUN))
    sc.collection.objects.link(light)
    lines(sc,.985)
    sc['ct_cel']=True
    bpy.context.view_layer.update()

def photo_scene(root,layout=True):
    """In a newly generated, isolated file with one character and the gallery set."""
    sc=bpy.context.scene
    if sc.get('ct_cel') or any(r.get('ct_version') and r!=root for r in sc.objects):
        raise ValueError('请为单个模型另存三渲二版。')
    apply(root)
    setup_stage(sc)
    sc.cycles.preview_samples=8
    sc.cycles.samples=64
    sc.render.resolution_x=1536
    sc.render.resolution_y=1920
    sc.render.filepath='//'
    sc.render.use_file_extension=True
    for screen in (bpy.data.screens if layout else ()): 
        for area in screen.areas:
            if area.type=='VIEW_3D':
                sp=area.spaces.active
                sp.overlay.show_overlays=False
                sp.shading.type='MATERIAL'
                sp.shading.use_scene_lights=True
                sp.shading.use_scene_world=True
    txt=bpy.data.texts.new('阅读 · 三渲二')
    txt.write('三渲二  /  静态角色\n\nF12 渲染当前相机，使用 Cycles 以及合成中的轮廓线。\n材质预览用于观察色块。最终阴影和线条以渲染结果为准。\n材质节点中可进入对应的三渲二组编辑色阶、反光与肤色。\n合成器的「墨线深浅」控制轮廓浓度。\n深度轮廓为本工程的米制尺寸和相机距离设置。\n头部局部坐标和衣褶笔触以当前静态姿势为基准。\n\n人体为一张连续底网。服装、头发、眼睛、眉睫与装具独立。\n未加入骨骼绑定或动作。\n')
    bpy.context.view_layer.update()
    return root
