"""Blender sidebar. The release packer puts this file at the add-on package root."""
bl_info={
    'name':'连续人物建模 · Character Topology',
    'author':'Character Topology',
    'version':(2,4,0),
    'blender':(4,5,0),
    'location':'View3D > Sidebar > 人物建模',
    'description':'创建带服装的连续皮肤人物，导入 BVH 或剑卫动捕，复查关节、步法、握持和穿插',
    'category':'Add Mesh',
}
import json
import bpy
from bpy.props import IntProperty, BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, PointerProperty, StringProperty
from .scripts import builder as kit
from importlib.util import find_spec
HAS_MOTION = find_spec(__package__ + '.scripts.capture') is not None

PALETTES=kit.PALETTES
DEFAULT=kit.default('runner')
STATES={'PASS':'通过','REVIEW':'请复核','FAIL':'发现问题','UNTESTED':'待复查'}

def fill(props,cfg):
    if props.preset!=cfg.preset:
        props.preset=cfg.preset
    props.holding=cfg.holding
    for key in kit.RANGES:
        setattr(props,key,getattr(cfg,key))
    for i,key in enumerate(kit.COLORS):
        c=getattr(cfg,key)
        setattr(props,'use_'+key,bool(c))
        setattr(props,key,tuple(kit.srgb(c or PALETTES[cfg.preset][i])))

def config(props):
    values={k:getattr(props,k) for k in kit.RANGES}
    for name in kit.COLORS:
        values[name]=kit.hex_color(getattr(props,name)) if getattr(props,'use_'+name) else ''
    return kit.Settings(preset=props.preset,holding=props.holding,**values)

def change_template(props,context):
    fill(props,kit.default(props.preset))

class CT2_Settings(bpy.types.PropertyGroup):
    mc_file:StringProperty(name='动捕文件',subtype='FILE_PATH',description='标准 .bvh 或剑卫五段数值包 .npz')
    mc_map:StringProperty(name='骨骼映射',subtype='FILE_PATH',description='可选，source 与 target 骨骼名映射 JSON')
    mc_sequence:StringProperty(name='动作分段表',subtype='FILE_PATH',options={'SKIP_SAVE'},description='自定分段 JSON。留空仅用于剑卫走跑连斩 612 帧定稿')
    mc_support:StringProperty(name='步法清单',subtype='FILE_PATH',description='按网格测支撑脚滑移与离地高度')
    mc_in:IntProperty(name='首帧',min=1,default=1)
    mc_out:IntProperty(name='末帧',min=0,default=0,description='0 表示直到源动作末尾')
    mc_fps:IntProperty(name='输出帧率',min=1,max=240,default=60)
    mc_speed:FloatProperty(name='速度',min=.1,max=4,default=1.)
    mc_yaw:FloatProperty(name='转向角度',min=-180,max=180,default=0.)
    mc_up:EnumProperty(name='源上轴',items=[('Y','Y 向上','常用 BVH'),('Z','Z 向上','Z 为竖轴')])
    mc_pin:BoolProperty(name='稳定支撑脚',default=True,description='识别低位静止区间并固定脚踝，仍需检查实际鞋底')
    mc_inplace:BoolProperty(name='原地动作',default=False,description='消除水平根位移，停用世界空间脚踝固定')
    mc_label:StringProperty(default='',options={'SKIP_SAVE'})
    preset:EnumProperty(name='造型',items=[('runner','行者 · 正身','短发、短外套、双手放松'),
                                            ('guard','剑卫 · 正身','高马尾、束腰，默认空手正身')],default='runner',update=change_template)
    holding:BoolProperty(name='右手持剑 · 派生姿势',default=False,description='基于同一份三视图的握姿，切换时请新建人物')
    custom_open:BoolProperty(name='按新三视图起稿',default=False)
    custom_sheet:StringProperty(name='标注',subtype='FILE_PATH',options={'SKIP_SAVE'},description='本地标注页导出的 JSON')
    custom_png:StringProperty(name='原图',subtype='FILE_PATH',options={'SKIP_SAVE'},description='原始 PNG。与标注同名同目录时可留空')
    name_label:StringProperty(name='角色名',default='',maxlen=40)
    deep:BoolProperty(name='再检查底网和渲染细分',default=False)
    low:BoolProperty(name='垂臂站姿，检查关节方向',default=True)
    upright:BoolProperty(name='对称正身，检查中线与前倾',default=False)
    last_pose:StringProperty(default='',options={'SKIP_SAVE'})
    tone_panel:BoolProperty(name='自定义配色',default=False)
    motion_file:StringProperty(name='动作检查清单',subtype='FILE_PATH',options={'SKIP_SAVE'})
    last_message:StringProperty(default='',options={'SKIP_SAVE'})
    last_text:StringProperty(default='',options={'SKIP_SAVE'})

for key,(lo,hi,label) in kit.RANGES.items():
    CT2_Settings.__annotations__[key]=FloatProperty(name=label,min=lo,max=hi,precision=3,
                                                     default=getattr(DEFAULT,key),step=1 if hi-lo<=2 else 10)
for i,(key,label) in enumerate(kit.COLORS.items()):
    CT2_Settings.__annotations__['use_'+key]=BoolProperty(name=label,description='勾选后使用右侧颜色',default=False)
    CT2_Settings.__annotations__[key]=FloatVectorProperty(name=label,subtype='COLOR',size=3,min=0.,max=1.,
                                        default=tuple(kit.srgb(PALETTES['runner'][i])))

def active(ctx):
    return kit.find_root(ctx.active_object)

def require(ctx):
    root=active(ctx)
    if root is None:
        raise ValueError('请选择由此插件创建的人物或其子物体。')
    return root

class Command:
    @classmethod
    def poll(cls,ctx):
        return ctx.mode=='OBJECT'
    def execute(self,ctx):
        try:
            message=self.run(ctx,ctx.scene.ct2_settings)
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}
        if message:
            self.report({'INFO'},message)
        return {'FINISHED'}

class CT2_OT_add(Command,bpy.types.Operator):
    bl_idname='ct2.add_character'
    bl_label='新建人物'
    bl_description='在 3D 游标处创建独立的人物集合，保留当前场景'
    bl_options={'REGISTER','UNDO'}
    def run(self,ctx,p):
        label=p.name_label.strip()
        if len(label.encode('utf-8'))>44:
            raise ValueError('角色名过长，请使用 14 个以内汉字或 44 个以内英文字母。')
        root=kit.create(config(p),ctx.scene.cursor.location,name=label or None)
        for obj in ctx.selected_objects:
            obj.select_set(False)
        root.select_set(True)
        ctx.view_layer.objects.active=root
        p.last_text=''
        p.last_message='已生成，请检查造型'
        return root.name+' · 已生成连续全身和配套服饰'

class CT2_OT_cel(Command,bpy.types.Operator):
    bl_idname='ct2.cel_scene'
    bl_label='按参数新建三渲二场景'
    bl_description='按面板内置模板和参数新建独立摄影场景，保留原场景。自定义三视稿请用本地工作台。F12 查看完整线条'
    bl_options={'REGISTER','UNDO'}
    def run(self,ctx,p):
        from .scripts import cel,gallery
        cfg=config(p)
        label=p.name_label.strip()
        if len(label.encode('utf-8'))>44:
            raise ValueError('请缩短角色名。')
        if ctx.window is None:
            raise RuntimeError('请在 Blender 的 3D 窗口中操作。')
        win=ctx.window
        previous=win.scene
        dst=bpy.data.scenes.new('三渲二 · '+(label or kit.PRESETS[cfg.preset]))
        try:
            win.scene=dst
            root=kit.create(cfg,name=label or None)
            gallery.lights(root)
            gallery.cameras(root,layout=False)
            cel.photo_scene(root,layout=False)
            root.select_set(True)
            ctx.view_layer.objects.active=root
            new=dst.ct2_settings
            fill(new,cfg)
            new.name_label=label
            new.last_message='按 F12 查看完整线条'
        except Exception:
            win.scene=previous
            if not dst.objects:bpy.data.scenes.remove(dst)
            raise
        return '三渲二场景已建立，按 F12 查看。原场景保留在右上角的场景列表。'

class CT2_OT_measure(Command,bpy.types.Operator):
    bl_idname='ct2.measure'
    bl_label='打开本地标注页'
    bl_description='离线标注三视图并保存 JSON。原图留在本机'
    def run(self,ctx,p):
        import webbrowser
        path=kit.DATA.parent/'mark.html'
        if not path.is_file() or not webbrowser.open(path.resolve().as_uri()):
            raise ValueError('请手动打开 assets/mark.html')
        return '已请求浏览器打开标注页。'

class CT2_OT_draft(Command,bpy.types.Operator):
    bl_idname='ct2.draft_from_sheet'
    bl_label='按新稿生成正身底模'
    bl_description='用新稿关节和轮廓尺寸调整比例，沿用所选模板服装和发型。创建新人物，保留原模型。'
    bl_options={'REGISTER','UNDO'}
    def run(self,ctx,p):
        from dataclasses import replace
        if not p.custom_sheet.strip():
            raise ValueError('请先选择三视图标注 JSON。')
        plate=kit.turnaround.parse(bpy.path.abspath(p.custom_sheet),image_file=bpy.path.abspath(p.custom_png) if p.custom_png.strip() else None)
        cfg=replace(kit.default(p.preset),height=float(plate.data['nominal_cm']))
        root=kit.create(cfg,ctx.scene.cursor.location,plate=plate)
        for o in ctx.selected_objects:
            o.select_set(False)
        root.select_set(True)
        ctx.view_layer.objects.active=root
        fill(p,cfg)
        p.last_text=''
        p.last_message='新稿已导入，请叠图复核并检查人物'
        return root.name+' · 沿用模板的服装与脸型。请继续雕刻细节。'

class CT2_OT_base(Command,bpy.types.Operator):
    bl_idname='ct2.new_base'
    bl_label='新建连续雕刻底网'
    bl_description='从原始 HM08 表面创建素模，使用面板身高。含双手屈指形态键，无配饰'
    bl_options={'REGISTER','UNDO'}
    def run(self,ctx,p):
        from .scripts.start_body import add_body
        previous=list(ctx.selected_objects)
        ob,_=add_body(ctx.scene)
        ctx.view_layer.update()
        size=.01*p.height/(ob.dimensions.z*ctx.scene.unit_settings.scale_length)
        ob.scale=(size,)*3
        ob.location=ctx.scene.cursor.location
        ob.location.z-=min(v.co.z for v in ob.data.vertices)*size
        for v in previous:
            v.select_set(False)
        ob['ct_base']=True
        p.low=False
        p.last_text=''
        p.last_message='已生成素模，可用双手屈指测试'
        return '已生成素模。请用雕刻工具编辑连续表面。'

class CT2_OT_apply(Command,bpy.types.Operator):
    bl_idname='ct2.apply_shape'
    bl_label='应用到选中人物'
    bl_description='重新计算当前模板的比例、站姿和配色。检测到手动改点后停止。可撤销'
    bl_options={'REGISTER','UNDO'}
    def run(self,ctx,p):
        root=require(ctx)
        if root.get('ct_inspection'):
            raise ValueError('请先还原护腕与布线显示。')
        if root.get('ct_cel'):
            raise ValueError('请用新参数另建三渲二场景，保留当前材质和位置。')
        kit.shape(root,config(p))
        p.last_message='比例已改，请重新检查'
        p.last_text=''
        return '已更新 '+root.name

class CT2_OT_read(Command,bpy.types.Operator):
    bl_idname='ct2.read_shape'
    bl_label='读取选中'
    bl_description='将选中角色保存的参数读入面板，不改变网格'
    bl_options={'UNDO'}
    def run(self,ctx,p):
        root=require(ctx)
        fill(p,kit.settings(root))
        p.last_text=''
        p.last_message='已读取 '+root.name
        return '已读入当前人物的造型和配色'

class CT2_OT_reset(Command,bpy.types.Operator):
    bl_idname='ct2.reset'
    bl_label='重置参数'
    bl_description='只恢复面板上的默认数值，不改变已建人物'
    bl_options={'UNDO'}
    def run(self,ctx,p):
        fill(p,kit.default(p.preset))
        return '已还原模板参数'

class CT2_OT_plate(Command,bpy.types.Operator):
    bl_idname='ct2.toggle_plate'
    bl_label='三视图参考'
    bl_description='显示或隐藏已内嵌的三视图。正视 1、右视 3、背视 Ctrl 加 1，使用数字键盘'
    bl_options={'UNDO'}
    def run(self,ctx,p):
        root=require(ctx)
        objs=kit.turnaround.guides(root)
        if len(objs)!=3:
            raise ValueError('缺少标定参考图，请检查当前角色。')
        turn_on=not any(not o.hide_viewport for o in objs)
        for a in objs:
            a.hide_viewport=not turn_on
        if turn_on and ctx.space_data and ctx.space_data.type=='VIEW_3D':
            ctx.space_data.overlay.show_overlays=True
            ctx.space_data.show_object_viewport_empty=True
        return '已显示正交底图。用数字键盘 1、3、Ctrl 加 1 对稿。' if turn_on else '已隐藏底图'

def align_reference(space,root,view,width,height):
    """Align the working viewport to the measured sheet, leaving all scene cameras untouched."""
    from mathutils import Vector
    guides=kit.turnaround.guides(root)
    plane=next((o for o in guides if o.get('ct_reference_view')==view),None)
    if not plane or space is None or space.type!='VIEW_3D':
        raise ValueError('请在 3D 视图侧栏内选择有三视图的人物。')
    if space.region_3d.view_perspective=='CAMERA' and space.lock_camera:
        raise ValueError('请先关闭「锁定摄像机到视图」，避免改变工作相机。')
    for o in guides:
        o.hide_viewport=False
    space.overlay.show_overlays=True
    space.show_object_viewport_empty=True
    ctx=space.region_3d
    cfg=kit.settings(root)
    sheet=kit.reference(root,cfg)
    mid=sheet.elevation(sheet.data['page'][1]*.5)
    ctx.view_perspective='ORTHO'
    ctx.view_rotation=plane.matrix_world.to_quaternion().normalized()
    ctx.view_location=root.matrix_world@Vector((0.,0.,mid))
    h=sheet.scale*sheet.data['page'][1]*root.matrix_world.to_scale().z
    ctx.view_distance=h*max(1.,width/max(height,1))*space.lens/72.*1.08

class CT2_OT_align(Command,bpy.types.Operator):
    bl_idname='ct2.align_reference'
    bl_label='原稿正交对齐'
    bl_description='将当前视口对准原图，显示对照参考，不移动人物'
    view:EnumProperty(name='方向',items=[('front','正面',''),('profile','侧面',''),('back','背面','')])
    def run(self,ctx,p):
        root=require(ctx)
        area=ctx.area
        region=next((r for r in area.regions if r.type=='WINDOW'),None) if area else None
        if not region:
            raise ValueError('需要工作视口。')
        align_reference(ctx.space_data,root,self.view,region.width,region.height)
        return '已按原画对齐当前视口'

class CT2_OT_wire(Command,bpy.types.Operator):
    bl_idname='ct2.toggle_wire'
    bl_label='查看手臂布线'
    bl_description='只在视口中临时隐藏护腕和道具，再次点击恢复显示'
    bl_options={'UNDO'}
    def run(self,ctx,p):
        root=require(ctx)
        skin=kit.body(root)
        space=ctx.space_data
        overlay=space.overlay if space is not None and space.type=='VIEW_3D' else None
        if root.get('ct_inspection'):
            state=json.loads(root['ct_inspection'])
            skin.show_wire=state['lines']
            skin.show_all_edges=state['edges']
            if overlay is not None and 'overlay' in state:
                overlay.show_overlays=state['overlay']
            for o in kit.meshes(root):
                if o.get('ct_id')==root['ct_id'] and o.name in state['hidden'] and o.name in ctx.view_layer.objects:
                    o.hide_set(state['hidden'][o.name])
            del root['ct_inspection']
            return '已还原视口显示'
        hidden={}
        state=dict(hidden=hidden,lines=skin.show_wire,edges=skin.show_all_edges)
        if overlay is not None:
            state['overlay']=overlay.show_overlays
            overlay.show_overlays=True
        if ctx.active_object.get('part') in ('prop','cuff'):
            ctx.view_layer.objects.active=skin
            skin.select_set(True)
        for o in kit.meshes(root):
            if o.get('part') in ('cuff','prop') and o.name in ctx.view_layer.objects:
                hidden[o.name]=o.hide_get()
                o.hide_set(True)
        root['ct_inspection']=json.dumps(state,ensure_ascii=False)
        skin.show_wire=True
        skin.show_all_edges=True
        return '已显示皮肤布线。再次点击可还原'

def bare_skin_report(ob,low,upright=False):
    if ob is None or ob.type!='MESH':
        raise ValueError('请选择一张完整皮肤网格，或选择插件生成的人物。')
    report=kit.audit_skin.check([ob],0)
    report['scope']='Only the active mesh. This does not verify the rest of the scene or the authoring process.'
    report['untested_mesh_objects']=[o.name for o in bpy.context.scene.objects if o.type=='MESH' and o!=ob]
    if kit.hm08.same_topology(ob.data):
        kit.audit_skin.require_hm08([ob],report)
        if low and report['result']=='PASS':
            pose=kit.audit_pose.audit(ob,standing=True,lean=True,upright=upright)
            report['pose']=pose
            report['result']=pose['result']
    return report

class CT2_OT_check(Command,bpy.types.Operator):
    bl_idname='ct2.check'
    bl_label='检查人物'
    bl_description='检查皮肤连通性、姿势、握持、穿插。将 JSON 报告写到当前文件的文本编辑器'
    bl_options={'UNDO'}
    def run(self,ctx,p):
        root=active(ctx)
        report=kit.inspect_character(root,p.deep) if root else bare_skin_report(ctx.active_object,p.low,p.upright)
        text=bpy.data.texts.new('人物检查 · '+(root or ctx.active_object).name+'.json')
        text.write(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        p.last_text=text.name
        verdict=report['result']
        scope='全身' if root else '选中网格'
        msg=scope+' · '+STATES[verdict]
        chains=report.get('pose',{}).get('chains',{})
        if 'elbow.R' in chains and 'elbow.L' in chains:
            msg+=f" · 右肘 {chains['elbow.R']['turn_deg']:.1f}° · 左肘 {chains['elbow.L']['turn_deg']:.1f}°"
        info=report.get('pose',{}).get('alignment')
        p.last_pose=''
        if info:
            q=info['pairs']
            s,h=abs(q['shoulder']['level_difference_mm']),abs(q['hip']['level_difference_mm'])
            p.last_pose=f"高差　肩 {s:.2f}　髋 {h:.2f} mm"
            if 'trunk_pitch_deg' in info:
                p.last_pose+=f"　躯干 {info['trunk_pitch_deg']:.1f}°"
        self.report({'INFO'} if verdict=='PASS' else {'WARNING'},msg+'  '+text.name)

class CT2_OT_motion(Command,bpy.types.Operator):
    bl_idname='ct2.motion'
    bl_label='检查当前帧和相邻帧'
    bl_description='按动作清单检查前后各一帧、碰撞、地面与骨骼跳转。报告保存在文本编辑器'
    def run(self,ctx,p):
        from .scripts.audit_motion import run
        if not p.motion_file.strip():raise ValueError('请先选择动作检查 JSON 文件')
        with open(bpy.path.abspath(p.motion_file),encoding='utf-8-sig') as src:
            cfg=json.load(src)
        sc=ctx.scene
        t,sub=sc.frame_current,sc.frame_subframe
        if not sc.frame_start<=t<=sc.frame_end:raise ValueError('当前帧超出播放范围')
        cfg.update(start=max(sc.frame_start,t-1),end=min(sc.frame_end,t+1),loop=False)
        try:
            result=run(sc,cfg)
        finally:
            sc.frame_set(t,subframe=sub)
        report=bpy.data.texts.new('动作复查_%04d.json'%t)
        report.write(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
        p.last_text=report.name
        if result['events']:
            self.report({'WARNING'},'需要复查 · '+next(iter(result['events'])))
        return '%s · %d–%d 帧 · %s'%(result['status'],result['first'],result['last'],report.name)

class CT2_PT_main(bpy.types.Panel):
    bl_idname='CT2_PT_modeler'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='人物建模'
    bl_label='连续人物建模'
    bl_order=1
    def draw(self,ctx):
        layout=self.layout
        p=ctx.scene.ct2_settings
        root=active(ctx)
        layout.prop(p,'preset',text='')
        if p.preset=='guard':
            layout.prop(p,'holding')
        layout.prop(p,'name_label')
        layout.prop(p,'custom_open',icon='TRIA_DOWN' if p.custom_open else 'TRIA_RIGHT',emboss=False)
        if p.custom_open:
            box=layout.box()
            box.operator('ct2.measure',icon='IMAGE_DATA')
            box.prop(p,'custom_sheet')
            box.prop(p,'custom_png')
            box.label(text='沿用模板脸型、发型与服饰')
            box.operator('ct2.draft_from_sheet',icon='ADD')
        row=layout.row(align=True)
        col=row.column(align=True)
        col.enabled=bool(root)
        col.operator('ct2.read_shape')
        row.operator('ct2.reset')
        for title,attrs in [('身材',('height','head','build','legs','wrist')),
                            ('面部',('jaw','eyes','smile')),('站姿',('turn','spread','bend','left_bend'))]:
            box=layout.box()
            box.label(text=title)
            col=box.column(align=True)
            for attr in attrs:
                col.prop(p,attr,slider=True)
        layout.prop(p,'tone_panel',icon='TRIA_DOWN' if p.tone_panel else 'TRIA_RIGHT',emboss=False)
        if p.tone_panel:
            box=layout.box()
            for c in kit.COLORS:
                row=box.row(align=True)
                row.prop(p,'use_'+c)
                side=row.row()
                side.enabled=getattr(p,'use_'+c)
                side.prop(p,c,text='')
        row=layout.row()
        row.scale_y=1.35
        row.operator('ct2.add_character',icon='ADD')
        layout.operator('ct2.cel_scene',icon='RENDER_STILL')
        layout.operator('ct2.new_base',icon='MESH_DATA')
        if root:
            box=layout.box()
            box.label(text=root.name,icon='OUTLINER_OB_EMPTY')
            row=box.row()
            same=kit.settings(root).preset==p.preset and kit.settings(root).holding==p.holding
            row.enabled=not root.get('ct_inspection') and not root.get('ct_cel') and same
            row.operator('ct2.apply_shape',icon='FILE_REFRESH')
            if not same:
                box.label(text='已换模板，请新建或读取选中')
            showing=any(not a.hide_viewport for a in kit.turnaround.guides(root))
            box.operator('ct2.toggle_plate',text='隐藏三视图' if showing else '显示三视图',icon='IMAGE_DATA')
            angles=box.row(align=True)
            for v,label in [('front','正面'),('profile','侧面'),('back','背面')]:
                angles.operator('ct2.align_reference',text=label).view=v
            box.operator('ct2.toggle_wire',text='还原视口显示' if root.get('ct_inspection') else '查看手臂布线',icon='MOD_WIREFRAME')
            box.prop(p,'deep')
        elif ctx.active_object and ctx.active_object.type=='MESH':
            mesh=ctx.active_object.data
            if ctx.active_object.get('ct_base') and mesh.shape_keys:
                box=layout.box()
                box.label(text='屈指测试')
                for k,label in [('Curl.R','右手'),('Curl.L','左手')]:
                    if k in mesh.shape_keys.key_blocks:
                        box.prop(mesh.shape_keys.key_blocks[k],'value',text=label,slider=True)
            layout.prop(p,'low')
            if p.low:
                layout.prop(p,'upright')
            layout.label(text='只检查当前皮肤网格')
        else:
            layout.label(text='在 3D 游标处新建人物')
        row=layout.row()
        row.enabled=bool(root or ctx.active_object and ctx.active_object.type=='MESH')
        row.operator('ct2.check',text='检查人物' if root else '检查选中皮肤',icon='VIEWZOOM')
        if HAS_MOTION:
            audit=layout.box()
            audit.prop(p,'motion_file')
            audit.operator('ct2.motion',icon='TIME')
        if p.last_message:
            layout.label(text=p.last_message)
        if p.last_text:
            if p.last_pose:layout.label(text=p.last_pose)
            layout.label(text=p.last_text,icon='TEXT')

class CT2_OT_capture(Command,bpy.types.Operator):
    bl_idname='ct2.capture'
    bl_label='动捕操作'
    bl_options={'UNDO'}
    task:EnumProperty(name='操作',items=[('SCAN','读取','仅读取文件和映射'),('BAKE','烘焙','新建独立动作并切换播放范围'),
        ('RESTORE','还原','切回原始动作、帧率与时间范围'),('CHECK','快速检查','检查手肘与步法'),('FULL','逐帧复查','逐帧求值碰撞，长片段需要等待')])
    def run(self,ctx,p):
        from .scripts import capture
        if self.task=='SCAN':
            rig,_,info,_=capture.prepare(ctx,p)
            capture.report(p,'动捕预检',info)
            msg=f"{info['mapped']} 骨 · {info['frames']} 帧 · {info['fps']} fps"
        elif self.task=='BAKE':
            info=capture.bake(ctx,p)
            msg=f"已烘焙 {info['frames']} 帧 · {info['fps']} fps"
        elif self.task=='RESTORE':
            msg='已还原 · '+capture.restore(ctx)
        else:
            result=capture.check(ctx,p,self.task=='FULL')
            msg={'PASS':'清单通过','REVIEW':'请复核','SAMPLED':'已采样'}[result['status']]+' · '+p.last_text
        p.mc_label=msg
        return msg

class CT2_OT_sequence(Command,bpy.types.Operator):
    bl_idname='ct2.sequence'
    bl_label='检查走跑、发力与收招'
    bl_description='逐帧测量所选骨架，生成分段报告。留空用剑卫定稿。长片段需等待'
    def run(self,ctx,p):
        from .scripts import audit_sequence, capture
        rig=capture.select(ctx)
        if p.mc_sequence:
            profile=capture.json_file(p.mc_sequence)
        else:
            if (ctx.scene.frame_start,ctx.scene.frame_end)!=(1,612) or rig.name!='剑卫 · 动作控制':
                raise ValueError('当前动作需要自定分段表。请按落脚和出招时刻填写 JSON')
            profile=audit_sequence.load()
        result=audit_sequence.inspect(ctx.scene,rig,profile)
        capture.report(p,'动作分段复查',result)
        label={'PASS':'分段通过','REVIEW':'请复核','SAMPLED':'已采样'}[result['status']]
        p.mc_label=f"{label} · {len(result['phases'])} 段 · {p.last_text}"
        return p.mc_label

class CT2_PT_capture(bpy.types.Panel):
    bl_idname='CT2_PT_capture'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='人物建模'
    bl_label='真人动捕'
    bl_order=0
    def draw(self,ctx):
        box=self.layout
        p=ctx.scene.ct2_settings
        def cmd(row,code,label):
            row.operator('ct2.capture',text=label).task=code
        box.label(text='选择已绑定的骨架或人物网格',icon='ARMATURE_DATA')
        box.prop(p,'mc_file',text='')
        if p.mc_file.lower().endswith('.npz'):
            box.label(text='剑卫五段 · 204 帧 / 60 fps')
            box.label(text='Reallusion · 仅限非商业使用',icon='INFO')
        else:
            box.prop(p,'mc_map')
            row=box.row(align=True)
            row.prop(p,'mc_in');row.prop(p,'mc_out')
            row=box.row(align=True)
            row.prop(p,'mc_fps',text='帧率');row.prop(p,'mc_speed')
            row=box.row(align=True)
            row.prop(p,'mc_up',text='');row.prop(p,'mc_yaw',text='转向')
            row=box.row(align=True);row.prop(p,'mc_inplace')
            part=row.row();part.enabled=not p.mc_inplace;part.prop(p,'mc_pin')
        cmd(box,'SCAN','1　预检骨架与源帧')
        cmd(box,'BAKE','2　烘焙为新动作')
        cmd(box,'RESTORE','切回原动作与帧率')
        qc=box.box()
        qc.label(text='3　复查动作',icon='VIEWZOOM')
        qc.prop(p,'mc_support');qc.prop(p,'motion_file',text='碰撞清单')
        cmd(qc,'CHECK','快速检查肘、握柄与步法')
        cmd(qc,'FULL','全程碰撞检查 · 需要等待')
        seg=box.box()
        seg.label(text='动作衔接与收招',icon='ACTION')
        seg.prop(p,'mc_sequence')
        if not p.mc_sequence:
            seg.label(text='留空仅适用剑卫 612 帧定稿')
        seg.operator('ct2.sequence',icon='TIME')
        if p.mc_label:box.label(text=p.mc_label)
        if p.last_text:box.label(text=p.last_text,icon='TEXT')

CLASSES=(CT2_Settings,CT2_OT_add,CT2_OT_cel,CT2_OT_measure,CT2_OT_draft,CT2_OT_base,CT2_OT_apply,CT2_OT_read,CT2_OT_reset,CT2_OT_plate,CT2_OT_align,CT2_OT_wire,CT2_OT_check,CT2_PT_main)
if HAS_MOTION:
    CLASSES+=(CT2_OT_motion,CT2_OT_capture,CT2_OT_sequence,CT2_PT_capture)

def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.ct2_settings=PointerProperty(type=CT2_Settings)

def unregister():
    del bpy.types.Scene.ct2_settings
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

