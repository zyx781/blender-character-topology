"""Standalone Python 3.10+ or Blender 4.5. Build an offline comparison from a fit_landmarks report."""
import argparse
import base64
import hashlib
import html
import json
from pathlib import Path
import struct
import sys

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';img-src data:;style-src 'unsafe-inline';script-src 'unsafe-inline'">
<title>原画对照 · 形体复查</title>
<style>
*{box-sizing:border-box}body{background:#f4f3ef;margin:0;color:#142932;font:15px/1.6 'Microsoft YaHei UI',sans-serif;font-variant-numeric:tabular-nums}main{max-width:1380px;margin:auto;padding:24px}
h1{margin:0;font-size:25px}h2{font-size:18px;margin:6px 0 4px}p{color:#506471;margin:4px 0 10px}
.flex{display:flex;align-items:center;gap:12px;flex-wrap:wrap}section{display:grid;grid-template-columns: minmax(310px,1.2fr) minmax(424px,1fr);gap:18px;align-items:start}
article{background:white;border:1px solid #d9dedc;border-radius:10px;padding:15px;min-width:0}header{display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}
button,select{border:1px solid #c5d0d0;padding:5px 9px;font:inherit;border-radius:6px;background:white;color:inherit;cursor:pointer}button:hover,button.active{background:#174f54;color:white}
figure{margin:0;position:sticky;top:4px;min-width:0}svg{background:#fafafa;border-radius:6px;display:block;width:100%;height:clamp(310px,54vh,660px)}label{font-weight:600}input{accent-color:#095f5b}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #dde3e2;text-align:right;padding:6px 3px}tr :first-child{text-align:left}tbody tr:hover,tr.sel{background:#e9f5f2}td button{border:0;background:none;text-align:left;padding:2px 4px}
.review{color:#ab441f;font-weight:600}.good{color:#006a65}.unknown{color:#6a6972}
.band{margin:10px 0;background:#e9f1ef;padding:8px 12px;border-radius:7px}#summary{font-weight:600}
details{margin-top:8px}summary{cursor:pointer}small{color:#53636c}
@media(max-width:850px){section{grid-template-columns:1fr}figure{position:static}main{padding:12px}}
</style>
<main><h1 id="who"></h1><p id="scope"></p>
<section><figure><article><header><h2 id="head"></h2><div class="flex">
<label style="color:#cb4926"><input id="before" type="checkbox" checked>调整前</label>
<label style="color:#007873"><input id="after" type="checkbox" checked>试调后</label>
<label><input id="dot" type="checkbox" checked>原画标点</label></div></header>
<svg id="art" role="img" aria-label="原图与投影对照" xmlns="http://www.w3.org/2000/svg">
<image id="paper" href="data:image/png;base64,_PNG_" x="0" y="0"/><g id="paths"></g></svg>
<div class="band" id="summary" aria-live="polite"></div>
<div class="flex"><button id="zoomIn">放大</button><button id="zoomOut">缩小</button><button id="reset">恢复视野</button></div>
<p id="ev"></p></article></figure>
<article><h2>沿可见边缘复查</h2><div id="profileTabs" class="flex"></div>
<h2>逐点对照</h2><div class="flex" id="tabs"></div>
<p>点名称查看原图上的位置。数字是投影到目标的距离，单位为像素。</p>
<table><thead><tr><th>标记</th><th>用途</th><th>原始</th><th>试调</th><th>容差</th><th>判读</th></tr></thead><tbody id="body"></tbody></table>
<div id="foot" class="band"></div>
<small>修形点参与求解，复核点仅用于核验，推定、冲突、当前物件中有遮挡的点不计入同组统计。发束等其他物件需分开检查。多视图中的同一点会有多次投影。局部误差不能换算为整个人物的还原度。</small></article></section>
<details><summary>记录与复查范围</summary><p id="info"></p></details></main>
<script>
const data=_DATA_,D=id=>document.getElementById(id),ns="http://www.w3.org/2000/svg";
const names={front:'正面',side:'侧面',back:'背面'},roles={check:'复核',estimate:'推定',fit:'修形'},states={CONFLICT:'冲突',OCCLUDED:'遮挡复核',ESTIMATE:'推定',IN_BAND:'范围内',REVIEW:'待查'};
const svg=D('art'),group=D('paths'),pointTable=D('body'),old='#e44f25',now='#007e79';let current=null,scale=1;
const z=data.res,src=z.before,dst=z.after||src,curves=z.profiles||[],later=z.profiles_after||curves;
D('who').textContent=data.character;D('scope').textContent=z.pose;D('paper').setAttribute('width',data.page[0]);D('paper').setAttribute('height',data.page[1]);
D('info').textContent=z.mesh+' · '+z.count+' 顶点 · 第 '+z.frame+' 帧 · '+z.px_per_m.toFixed(2)+' 像素/米。原图 SHA-256 '+z.sheet_sha256+'。单个网格投影，线为采样截面之间的连线。仅在确定无遮挡的轮廓使用。';
if(!z.after){D('after').checked=false;D('after').parentElement.hidden=true}
const text=(tag,content,p)=>{const e=document.createElement(tag);e.textContent=content;p.appendChild(e);return e};
function el(tag,attrs){const e=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);group.appendChild(e);return e}
function set(a,b,reset=true){current=[a,b];if(reset)scale=1;draw()}
function draw(){
 const [k,i]=current;group.replaceChildren();let dots=[],a=[],b=[],descr='',short='',evidence='';
 if(k==='curve'){
   const p=curves[i],q=later[i];a=p.rows.map(x=>x.mesh_px);b=q.rows.map(x=>x.mesh_px);dots=p.rows.map(x=>x.target_px);
   descr=names[p.view]+' · '+p.name; evidence=p.evidence;
   short=dots.length+' 条截线，绝对偏差中位数 '+p.median_px.toFixed(2)+(z.after?' → '+q.median_px.toFixed(2):'')+' px，最大 '+p.worst_px.toFixed(2)+(z.after?' → '+q.worst_px.toFixed(2):'')+' px。';
 }else{
   let r=src[i],s=dst[i];a=[r.mesh_px];b=[s.mesh_px];dots=[r.target_px];descr=names[r.view]+' · '+r.name;
   short=roles[r.role]+'点　'+r.error_px.toFixed(2)+(z.after?' → '+s.error_px.toFixed(2):'')+' px　'+states[s.status];
   evidence='原图坐标 ('+r.target_px.join(', ')+')。模型 ('+r.mesh_px.join(', ')+')'+(z.after?' → ('+s.mesh_px.join(', ')+')':'')+'。';
 }
 const all=[...a,...b,...dots],xs=all.map(p=>p[0]),ys=all.map(p=>p[1]),w=Math.max(...xs)-Math.min(...xs),h=Math.max(...ys)-Math.min(...ys);
 const R=(Math.max(w,h,k==='curve'?22:36)*.75+6)*scale,mid=t=>(Math.max(...t)+Math.min(...t))/2;
 const cx=mid(xs),cy=mid(ys);
 svg.setAttribute('viewBox',[cx-R,cy-R,R*2,R*2].join(' '));
 const line=(arr,c)=>el('polyline',{points:arr.map(v=>v.join(',')).join(' '),fill:'none',stroke:c,'stroke-width':2.6,'stroke-linejoin':'round','vector-effect':'non-scaling-stroke'});
 const dot=(p,c,t,fill)=>el('circle',{cx:p[0],cy:p[1],r:t*R/24,fill,stroke:c,'stroke-width':1.4,'vector-effect':'non-scaling-stroke'});
 if(k==='curve'){
   if(D('before').checked)line(a,old);if(D('after').checked)line(b,now);
   if(D('dot').checked)dots.forEach(p=>dot(p,'#142932',.195,'white'))
 }else{
   if(D('dot').checked)dot(dots[0],'#24333c',.84,'#ffffff67');
   if(D('before').checked){line([dots[0],a[0]],old);dot(a[0],'#ffffff',.52,old)}
   if(D('after').checked){line([dots[0],b[0]],now);dot(b[0],'white',.34,now)}
 }
 D('head').textContent=descr;D('summary').textContent=short;D('ev').textContent=evidence;
 document.querySelectorAll('tr[data-p]').forEach(t=>t.classList.toggle('sel',k==='pt'&&t.dataset.p===String(i)));
 document.querySelectorAll('#profileTabs button').forEach((t,j)=>t.classList.toggle('active',k==='curve'&&j===i));
}
function table(view,first=true){
 pointTable.replaceChildren();let initial=null,ok=0,total=0,oldok=0;
 document.querySelectorAll('#tabs button').forEach(t=>t.classList.toggle('active',t.dataset.view===view));
 src.forEach((r,i)=>{
   if(view&&r.view!==view)return;let s=dst[i],tr=document.createElement('tr');tr.dataset.p=i;pointTable.appendChild(tr);
   if(initial===null)initial=i;
   let td=document.createElement('td');tr.appendChild(td);
   text('button',(view?'':names[r.view]+' · ')+r.name,td).onclick=()=>set('pt',i);
   [roles[r.role],r.error_px.toFixed(2),z.after?s.error_px.toFixed(2):'—',r.tolerance_px].forEach(t=>text('td',t,tr));
   text('td',states[s.status],tr).className=s.status==='IN_BAND'?'good':s.status==='REVIEW'?'review':'unknown';
   if(s.role==='check'&&['IN_BAND','REVIEW'].includes(r.status)&&['IN_BAND','REVIEW'].includes(s.status)){total++;ok+=Number(s.status==='IN_BAND');oldok+=Number(r.status==='IN_BAND')}
 });
 D('foot').textContent='复核投影在容差内　'+(total?oldok+' / '+total+(z.after?' → '+ok+' / '+total:''):'没有可计数的复核点');
 if(first&&initial!==null)set('pt',initial)
}
for(const [k,v] of Object.entries({'':'全部',...names})){
 if(k&&!src.some(r=>r.view===k))continue;
 let t=text('button',v,D('tabs'));t.dataset.view=k;t.onclick=()=>table(k)
}
curves.forEach((p,i)=>{text('button',p.name,D('profileTabs')).onclick=()=>set('curve',i)});
if(!curves.length)D('profileTabs').previousElementSibling.hidden=true;
D('zoomIn').onclick=()=>{scale=Math.max(.17,scale/1.5);draw()};D('zoomOut').onclick=()=>{scale=Math.min(10,scale*1.5);draw()};D('reset').onclick=()=>set(...current);
document.querySelectorAll('input').forEach(t=>t.onchange=draw);table('',!curves.length);if(curves.length)set('curve',0)
</script></html>"""


def make(sheet,marks,report,out):
    cfg=json.loads(marks.read_text(encoding='utf-8-sig'))
    res=json.loads(report.read_text(encoding='utf-8-sig'))
    buf=sheet.read_bytes()
    if hashlib.sha256(buf).hexdigest()!=res['sheet_sha256'] or hashlib.sha256(marks.read_bytes()).hexdigest()!=res['marks_sha256']:
        raise ValueError('Mismatch between report, sheet or annotations')
    if not buf.startswith(bytes.fromhex('89504e470d0a1a0a')) or list(struct.unpack('>II',buf[16:24]))!=cfg['page']:
        raise ValueError('Expected original PNG')
    if not res['before'] or (res.get('after') and len(res['before'])!=len(res['after'])):
        raise ValueError('Invalid report')
    data=dict(res=res,character=cfg.get('character',res['mesh']),page=cfg['page'])
    details=json.dumps(data,allow_nan=False,ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e')
    page=PAGE.replace('_PNG_',base64.b64encode(buf).decode('ascii')).replace('_DATA_',details)
    if out.suffix.lower()!='.html':
        raise ValueError('Use a new HTML file')
    with out.open('x',encoding='utf-8') as fp:
        fp.write(page)
    print('Created',out)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for x in ('sheet','marks','report','out'):
        ap.add_argument('--'+x,required=True,type=Path)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
    make(args.sheet,args.marks,args.report,args.out)
