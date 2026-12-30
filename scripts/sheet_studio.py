"""One PNG to a checked Blender study or an explicitly partial result. No original files are edited."""
import argparse,hashlib,html,json,sys,subprocess,time
from pathlib import Path
from datetime import datetime
from sheet_face_check import check,read,sha
from sheet_body_check import audit
from prepare_sheet_panels import prepare_sheet,measure_panels
HOME=Path(__file__).resolve().parent

def save(dest,data):
    with dest.open('x',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)

def face_wipe(root,meta,path,face):
    """Reproject the source field into the actual orthographic frame, solely in HTML."""
    fit=read(root/path/'fit.json')['front_frame']
    cx,cy=fit['sheet_center']; span=fit['span_px']
    img=Path(meta['sheet'])
    with img.open('rb') as f:
        import struct
        header=f.read(24)
        if not header.startswith(b'\x89PNG\r\n\x1a\n'):return ''
        width,height=struct.unpack('>II',header[16:24])
    def field(dx,dy):
        return (f'left:{50-100*(cx+dx)/span:.5f}%;top:{50-100*(cy+dy)/span:.5f}%;'
                f'width:{100*width/span:.5f}%;height:{100*height/span:.5f}%')
    offset=[0,0];second='';paired=face.get('paired_groups')
    if path.startswith('registered/'):
        reg=read(root/'registered/panels/registration.json')
        offset=reg['views']['front']['registered_to_source']
        if 'face_to_registered' in reg and reg['scale']==1:
            alt=field(*[-v for v in reg['face_to_registered']])
            second=f"""<label><input id="useInset" type="checkbox" onchange="document.getElementById('draw').style.cssText=this.checked?'{alt}':'{field(*offset)}';document.getElementById('marks').classList.toggle('paired',this.checked)"> 切换至同图无遮挡小脸</label>"""
    dots=[]
    for slot,groups in [('primary',face['groups']),('secondary',paired or face['groups'])]:
      for name,g in groups.items():
        if name in ('jaw','profile'):continue
        for t,a,b in g['trace']:
            if a is None or (b is not None and abs(a-b)<=face['tolerance_px']):continue
            x,y=(a,t) if name.endswith('iris') else (t,a)
            color='#ffc857' if b is None else '#d81b48'
            dots.append(f'<circle class="{slot}" cx="{x}" cy="{y}" r="{.004*span:.2f}" fill="{color}" stroke="white" stroke-width="{.0009*span:.2f}"/>')
    return f"""<style>#marks.paired .primary,#marks:not(.paired) .secondary{{display:none}}.wipe{{width:min(100%,510px);margin:auto}}.frame{{position:relative;overflow:hidden;aspect-ratio:1;background:white;--pct:50%}}.frame img,.frame svg,.clip{{position:absolute;inset:0;width:100%;height:100%;max-width:none}}.clip{{clip-path:inset(0 calc(100% - var(--pct)) 0 0);background:white}}.frame i{{position:absolute;left:var(--pct);height:100%;border-left:1px solid #128586}}#slider{{width:100%;accent-color:#127873}}.wipe label{{display:block}}</style>
<h2>同机位看脸</h2><div class="wipe"><div style="display:flex;justify-content:space-between"><b>左 · 原图</b><b>右 · Blender 实渲</b></div>
<div class="frame" id="frame"><img src="{path}front.png" alt="正面实渲"><div class="clip"><img id="draw" src="{html.escape(img.as_uri())}" alt="请保留原始 PNG 的路径" style="{field(*offset)}"></div><i></i>
<svg id="marks" style="display:none" viewBox="{cx-span/2} {cy-span/2} {span} {span}">{''.join(dots)}</svg></div>
<input id="slider" type="range" min="0" max="100" value="50" aria-label="原图覆盖比例" oninput="document.getElementById('frame').style.setProperty('--pct',this.value+'%')">
<label><input type="checkbox" id="toggle" onchange="document.getElementById('marks').style.display=this.checked?'block':'none'"> 标出正面五官偏差　红点超差，黄点实渲未读出</label>{second}
<small>拖动分界线下方的滑块。标记随参考切换，嘴缝固定取自全身图。下颌与侧面单独统计。原图遮挡或误识别也会产生标记。此页在本机读取源文件。</small></div>"""

def page(root,meta,face,body):
    def link(name,text):
        return '<a href="'+name+'">'+text+'</a>' if (root/name).is_file() else ''
    prefix=meta.get('folder','run')
    model=meta.get('model','')
    title={'head_only':'仅生成独立头部','body_face':'已生成静态底模','review':'需要复核'}[meta['stage']]
    s='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>三视图 · 建模检查</title>
<style>body{font:16px/1.55 "Microsoft YaHei",sans-serif;color:#20333b;background:#f3f7f7;margin:0 auto;padding:4%;max-width:1040px}h2{margin-top:34px}nav{display:flex;flex-wrap:wrap;gap:10px}a{color:#176371;text-decoration:none}nav a{background:white;padding:8px 14px;border-radius:6px}.shots{display:flex;flex-wrap:wrap;margin:22px 0}.shots a{flex:1;min-width:150px;text-align:center}.shots img{display:block;width:100%}table{border-collapse:collapse;width:100%;background:white;font-size:14px}th,td{text-align:left;padding:9px;border-bottom:1px solid #dbe4e6}.met{color:#13705c}.miss,.insufficient{color:#9a4216}small{letter-spacing:.1em;color:#55737b}</style>'''
    s+=f'<small>BLENDER　/　三视图复核　 ·　{meta["wall_s"]} 秒</small><h1>{title}</h1><nav>'
    s+=link(model,'打开模型')+link(prefix+'/compare.html','同机位叠图')+link('face_check.json','脸部数据')+link('body/body_check.json','身体数据')+link('registered/panels/source_face_points.json','原图坐标')+link(prefix+'/measurement/review.blend','复核工作台')+'</nav>'
    if meta.get('reason'):s+='<p>'+html.escape(str(meta['reason']))+'</p>'
    if (root/'registered/panels/body/body_evidence.json').is_file():
        data=read(root/'registered/panels/body/body_evidence.json')
        if data.get('side_cuff') and data.get('sleeve_near_elbow'):
            s+=f"<p>侧袖口与正背腕行相差 {data['side_cuff']['front_back_error_px']} px。侧面袖筒与姿势模型给出的肘部横向距离为 {data['sleeve_near_elbow']['vs_pose_dx']} px。"
            s+=link('registered/panels/body/body_evidence.json','查看手臂互证')+'</p>'
    if face:
        path=prefix+('/head/' if meta['stage']=='head_only' else '/study/portrait/')
        s+='<div class="shots">'+''.join(link(path+n+'.png','<img src="'+path+n+'.png">'+label) for n,label in [('front','正面'),('oblique','斜侧'),('profile','侧面'),('underside','仰视')])+'</div>'
        s+=face_wipe(root,meta,path,face)
        names={'jaw':'下颌标志曲线','profile':'侧面鼻唇颏','mouth':'嘴缝','lash':'上睫线','lower':'下眼睑','iris':'虹膜边界','brow':'眉弧'}
        s+=f'<h2>脸部 · 可见特征</h2><p>参考图两眼中心间距 {face["eye_separation_px"]} px，容差为该间距的 3%，即 {face["tolerance_px"]} px。每项须有足够覆盖，且超过 97% 的有效参考采样在容差内。左、右按画面方向。像素平均误差只统计两侧都有读数的位置，缺失的模型读数按未命中处理。</p>'
        def table(groups):
            s=''
            s+='<table><tr><th>区域</th><th>可读 / 计划</th><th>命中 / 可读</th><th>平均误差 px</th><th>结果</th></tr>'
            for k,g in groups.items():
                label=''.join({'left':'左','right':'右',**names}[i] for i in k.split('_'))
                state=g['state'];note={'met':'达到容差要求','miss':'仍有偏差','insufficient':'证据不足'}[state]
                err=g['mae_px'] if g['mae_px'] is not None else '—'
                s+=f'<tr><td>{label}</td><td>{g["source"]} / {g["planned"]}</td><td>{g["within"]} / {g["source"]}</td><td>{err}</td><td class="{state}">{note}</td></tr>'
            return s+'</table>'
        if face.get('paired_groups'):
            info=face['paired_evidence'];colors=face['eye_rgb_mae']
            paired=face['paired_groups']
            passed=sum(v['state']=='met' for v in paired.values())
            corr='、'.join(str(z) for z in info['registration_ncc'])
            s+=f'<h3>分件辅助复核　{passed} / {len(paired)} 项满足位置容差</h3>'
            s+=f'<p>同图小脸与正面两眼和嘴缝的匹配相关系数依次为 {corr}。双眼和眉弧取无遮挡分件，嘴缝、下颌与侧脸仍取主视图。眉弧用交错列复查，虹膜用保留扫描行识别色阶边界。点击上方的「切换至同图无遮挡小脸」可对照实渲。眼窝深度、下颌和斜面仍需人工验收。</p>'
            s+=table(paired)
            if colors:
                s+=f"<p>双眼固定区域 RGB 平均绝对误差（0 到 255，越低越接近）　左 {colors['left']['eye']:.2f}，右 {colors['right']['eye']:.2f}。其中眼尾分别为 {colors['left']['outer']:.2f} 和 {colors['right']['outer']:.2f}。该误差包含形状、明暗、颜色和材质差异。</p>"
            count=sum(v['state']=='met' for v in face['groups'].values())
            s+=f"<details open><summary>原有全身图检测　{count} / {len(paired)} 项满足位置容差</summary>"
            s+='<p>保留原有固定色阈值和带发正面检查，方便与旧版同口径复查。刘海边缘可能被误识别为眉毛或睫毛。下表为全部原读数。</p>'
            s+=table(face['groups'])+'</details>'
            values='　'.join(f"{name} {v['within']}/{v['source']}" for name,v in zip(['左','右'],face['full_iris_gradient'].values()))
            s+='<p>用同一种色阶边界算法复测带发正面虹膜，命中数与可读数为 '+values+'。此项单独记录。</p>'
        else:
            s+=table(face['groups'])
        s+='<p>同图复测只反映局部对齐。眉眼受遮挡、面部体积、低角度观感和表情仍需目视判断。拟合标记、实渲边缘和保留行不能直接换算成角色相似度。</p>'
        flags=face['issues']+face['diagnostics']
        if flags:s+='<p>需复核的检测项　'+html.escape(' / '.join(flags))+'</p>'
    if body:
        notes={'unassessable':'轮廓证据不足，暂不判定。','scope_mismatch':'底模与设定图的着装层次不一致或尚未核实。下图仅供定位，不能据此推算被挡住的身体轮廓。','silhouette_pass':'可见轮廓检查通过，内部结构和材质需另看。','silhouette_below_goal':'至少一处剪影或边界未达到要求。'}
        s+='<h2>身体 · 颏底以下</h2><p>'+notes[body['status']]+'</p><div class="shots">'
        for key,name in [('front','正面'),('side','侧面'),('back','背面')]:
            n='body/'+key+'.png'
            s+=link(n,'<img src="'+n+'">'+name)
        s+='</div>'
        if body['status'].startswith('silhouette_'):
            s+='<p>同层次的每个视角、每个高度带，轮廓交并比与双向边界 F1 都需大于 95%。</p>'
    (root/'report.html').write_text(s+'</html>',encoding='utf8')

def main():
    t=time.monotonic()
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('image',type=Path);ap.add_argument('--out',type=Path)
    ap.add_argument('--models',type=Path,default=Path(sys.prefix).parent)
    ap.add_argument('--blender',type=Path)
    ap.add_argument('--height-cm',type=float,default=175)
    ap.add_argument('--layout',choices=['auto','triplet','panels'],default='auto')
    ap.add_argument('--reference-kind',choices=['base','dressed','unknown'],default='unknown')
    ap.add_argument('--reuse-guides',type=Path)
    a=ap.parse_args();src=a.image.resolve(strict=True)
    b=a.blender or next(iter(sorted(Path.cwd().glob('.tools/Blender/*/blender.exe'),reverse=True)),None)
    if not b or not b.is_file():ap.error('Specify --blender')
    if not 140<=a.height_cm<=211:ap.error('Check nominal height')
    out=(a.out or src.with_name(src.stem+datetime.now().strftime('-study-%Y%m%d-%H%M%S-%f'))).resolve()
    out.mkdir(parents=True,exist_ok=False)
    report=dict(sheet=str(src),source_sha256=sha(src),stage='review',height_cm=a.height_cm,similarity=None)
    face=body=None
    def run(args,log):
        with (out/log).open('xb') as f:rc=subprocess.run([str(x) for x in args],stdout=f,stderr=subprocess.STDOUT).returncode
        return rc
    def finish():
        if sha(src)!=report['source_sha256']:raise RuntimeError('Sheet changed during run')
        report['wall_s']=round(time.monotonic()-t,3)
        save(out/'result.json',report);page(out,report,face,body)
        print(json.dumps(report,ensure_ascii=False))
        return 0 if report['stage']=='body_face' else 2
    def regular(ref,folder):
        args=[sys.executable,'-B',HOME/'one_sheet.py',ref,'--blender',b,'--out',folder,'--models',a.models,'--height-cm',a.height_cm,'--fast']
        if a.reuse_guides and not panels:
            prior=a.reuse_guides
            if (prior/'run/guide-index.json').is_file():prior=prior/'run'
            args+=['--reuse-guides',prior]
        return run(args,folder.name+'.log')
    folder=out/'run';ref=src
    panels=a.layout=='panels'
    decoded=None
    if a.layout=='auto' and a.reuse_guides:
        panels=any((a.reuse_guides/f).exists() for f in ['registered/panels/panel-index.json','panel-index.json'])
    if a.layout=='auto' and not a.reuse_guides:
        # Quickly distinguish repeated full-length figures on several rows from a horizontal triplet.
        with src.open('rb') as r:header=r.read(26)
        if len(header)==26 and header[25]==2 and int.from_bytes(header[16:20],'big')>=2400:
            import cv2
            from find_sheet_panels import load_png
            decoded=load_png(src)
            grid=decoded[0][::8,::8];H=len(grid)
            stats=cv2.connectedComponentsWithStats((grid.min(2)<241).astype('uint8'))[2][1:]
            rows=stats[(stats[:,3]>.26*H)&(stats[:,3]<.62*H)]
            panels=(len(rows)>=5 and not (stats[:,3]>.75*H).any()
                    and (rows[:,1]<.2*H).sum()>=3 and (rows[:,1]>.27*H).sum()>=1)
            if not panels:decoded=None
    if not panels:
        rc=regular(src,folder)
        if rc:
            log=(out/'run.log').read_text('utf8',errors='replace')
            if not a.reuse_guides and a.layout=='auto' and any(msg in log for msg in ('Expected exactly three','Silhouettes overlap','REVIEW ONLY. No model.')):
                panels=True
            elif rc==2 and (folder/'summary.json').is_file():
                report['reason']=read(folder/'summary.json')['reason'];return finish()
            else:raise RuntimeError('Review '+str(out/'run.log'))
    if panels:
        folder=out/'registered';report['folder']=folder.name
        p=folder/'panels'
        from panel_reuse import panel_identity,index_panels,reuse_panels
        ref=p/'registered.png'
        try:
            if a.reuse_guides:
                info=reuse_panels(src,p,a.models,a.height_cm,a.reuse_guides)
                report['guides_reused']=True
            else:
                if decoded is None:
                    from find_sheet_panels import load_png
                    decoded=load_png(src)
                if decoded[1]!=report['source_sha256']:raise ValueError('Changed input during registration')
                key=panel_identity(src,a.models,a.height_cm)
                # Import the landmark runtime while decoding the connected components.
                from concurrent.futures import ThreadPoolExecutor
                import importlib
                with ThreadPoolExecutor(max_workers=1) as pool:
                    runtime=pool.submit(importlib.import_module,'anime_face_detector._landmark')
                    prepare_sheet(src,p,decoded=decoded)
                    runtime.result()
                info=measure_panels(p,a.models/'hrnetv2.safetensors',a.models/'rtmpose.onnx',a.height_cm,decoded)
                index_panels(src,p,a.models,a.height_cm,key)
                report['guides_reused']=False
            report['recognition_s']=round(time.monotonic()-t,3)
        except ValueError as ex:
            report['reason']='分图或缓存待核对。'+str(ex);return finish()
        if info['body']=='blocked' or regular(ref,folder/'full'):
            report['reason']='身体标尺没有通过三面一致性检查，保留原图检测结果。'+('身体关键点置信度偏低。' if info.get('body_reason')=='Body keypoint confidence low' else str(info.get('body_reason','')))
            if info['face'] in ('candidate','review'):
                rc=run([b,'-b','--factory-startup','--disable-autoexec','--python-exit-code','3','-P',HOME/'sheet_head_only.py','--','--registration',p,'--out',folder/'head'],'head.log')
                if rc:report['reason']+=' 头部计算也需检查，详见 head.log。';return finish()
                report.update(stage='head_only',model='registered/head/head.blend')
                face=check(ref,folder,decoded);save(out/'face_check.json',face)
                report['paired_visible_tests']=face.get('paired_visible_tests_passed')
                report['visible_tests']=face['all_visible_tests_passed']
            return finish()
        folder=folder/'full';report['folder']='registered/full'
    report.update(stage='body_face',model=str((folder/'study/full.blend').relative_to(out).as_posix()))
    face=check(ref,folder);save(out/'face_check.json',face)
    body=audit(ref,folder/'study/guides/body.json',folder/'study/full.blend',b,out/'body',a.reference_kind,'base')
    report.update(visible_tests=face['all_visible_tests_passed'],silhouette=body['status'],build_seconds=read(folder/'summary.json')['total_s'])
    return finish()

if __name__=='__main__':sys.exit(main())
