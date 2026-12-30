"""Local desktop launcher using the same background Blender engine as the CLI. No server."""
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
from tkinter import ttk,filedialog,colorchooser,messagebox

HERE=Path(__file__).resolve().parent
ASSETS=HERE.parent/'assets'
if __package__:
    from .model_spec import RANGES,COLORS,PALETTES,Settings,PRESETS
    from . import turnaround,draft
else:
    sys.path.insert(0,str(HERE))
    from model_spec import RANGES,COLORS,PALETTES,Settings,PRESETS
    import turnaround,draft

def open_local(path):
    path=Path(path).resolve()
    if not path.exists():
        return
    if os.name=='nt':
        os.startfile(str(path))
    else:
        subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(path)])

def run_exe():
    p=Path(sys.executable)
    if p.name.lower()=='pythonw.exe' and p.with_name('python.exe').exists():
        return p.with_name('python.exe')
    return p

def new_folder(base,label):
    base.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S')
    for index in range(1000):
        p=base/(stamp+'-'+label+('' if not index else '-'+str(index)))
        try:
            p.mkdir()
            return p
        except FileExistsError:
            continue
    raise FileExistsError('请选择其它输出目录。')

def launch_files(base,cfg,name,marks=None,proof=True,cel=False):
    if not name or len(name.encode('utf-8'))>44 or any(ord(c)<32 for c in name):
        raise ValueError('请填写简短角色名，最多 14 个汉字。')
    if marks:
        draft.validate(turnaround.parse(marks[0],image_file=marks[1]))
        if cfg.holding:
            raise ValueError('请先从新稿制作空手正身。')
    label=PRESETS[cfg.preset]+('持剑' if cfg.holding else '') if not marks else '新稿'
    folder=new_folder(base,label+('·三渲二' if cel else ''))
    out=folder/'人物.blend'
    settings=folder/'设置.json'
    settings.write_text(json.dumps(asdict(cfg),ensure_ascii=False,indent=2),encoding='utf-8')
    cmd=[str(run_exe()),'-X','utf8','-B',str(HERE/'create_character.py'),'--settings',str(settings),
         '--name',name,'--out',str(out),'--strict','--deep','--previews',str(folder/'多角度'),
         '--pixels','1000','--views','hero,front,side,back,portrait,arm,grip,clay,wire','--samples','12',
         '--web','--bake']
    if cel:
        cmd+=['--cel']
        cmd[cmd.index('--samples')+1]='36'
        cmd[cmd.index('--pixels')+1]='1500'
        cmd[cmd.index('--views')+1]='all'
    if marks:
        shutil.copyfile(marks[0],folder/'原稿.json')
        shutil.copyfile(marks[1],folder/'原稿.png')
        cmd+=['--sheet',str(folder/'原稿.json')]
    if proof:
        cmd+=['--proof',str(folder/'对稿')]
    return folder,cmd

class Studio:
    def __init__(self,top,dest):
        self.root=top
        self.base=Path(dest)
        self.job=None
        self.output=None
        self.status='IDLE'
        self.marks=None
        self.values={k:tk.DoubleVar(top) for k in RANGES}
        self.labels={k:tk.StringVar(top) for k in RANGES}
        self.preset=tk.StringVar(top,'guard')
        self.title=tk.StringVar(top,'剑卫')
        self.holding=tk.BooleanVar(top,False)
        self.cel=tk.BooleanVar(top,False)
        self.msg=tk.StringVar(top,'选定三视原稿后，可以直接生成，也可以调整右侧参数。')
        self.caption=tk.StringVar(top)
        self.hex={}
        self.swatches={}
        top.title('连续人物建模　·　三视图工作台')
        top.configure(bg='#edf2f6')
        top.protocol('WM_DELETE_WINDOW',self.close)
        style=ttk.Style(top)
        if 'clam' in style.theme_names():style.theme_use('clam')
        style.configure('.',font=('Microsoft YaHei UI',10),foreground='#1c3651',background='#ffffff')
        style.configure('TButton',padding=(8,5),borderwidth=1,relief='flat',background='#f2f6f9',bordercolor='#cfdae4')
        style.map('TButton',background=[('active','#dce9ef')])
        style.configure('Main.TButton',padding=(15,8),foreground='#ffffff',background='#106f65',font=('Microsoft YaHei UI',11,'bold'))
        style.map('Main.TButton',background=[('disabled','#8396a8'),('active','#0b645a')])
        style.configure('TNotebook',borderwidth=0)
        style.configure('TNotebook.Tab',padding=(10,6),background='#eff3f8')
        style.map('TNotebook.Tab',background=[('selected','#d6eee9')])
        style.configure('TScale',troughcolor='#dce7ef',background='#16766d')
        style.configure('TProgressbar',troughcolor='#e4edf3',background='#178675')
        style.configure('H.TLabel',font=('Microsoft YaHei UI',12,'bold'))
        style.configure('Sub.TLabel',font=('Microsoft YaHei UI',9),foreground='#52718b')
        style.configure('TEntry',padding=5)
        shell=ttk.Frame(top,padding=(16,12))
        shell.pack(fill='both',expand=True,padx=12,pady=12)
        head=ttk.Frame(shell);head.pack(fill='x',pady=(0,9))
        ttk.Label(head,text='三视图工作台',font=('Microsoft YaHei UI',16,'bold')).pack(side='left')
        ttk.Label(head,style='Sub.TLabel',text='正身定比例　/　检查关节　/　另存姿势').pack(side='right')
        ttk.Separator(shell).pack(fill='x')
        main=ttk.Frame(shell);main.pack(fill='both',expand=True,pady=(12,0))
        main.columnconfigure(0,weight=1)
        main.columnconfigure(1,weight=1)
        main.rowconfigure(0,weight=1)
        left=ttk.Frame(main)
        left.grid(row=0,column=0,sticky='nsew',padx=(0,18))
        line=ttk.Frame(left);line.pack(fill='x')
        ttk.Label(line,text='01　原画与模板',style='H.TLabel').pack(side='left')
        ttk.Button(line,text='标注新图',command=lambda:open_local(ASSETS/'mark.html')).pack(side='right')
        ttk.Button(line,text='载入标注',command=self.from_file).pack(side='right',padx=5)
        line=ttk.Frame(left);line.pack(fill='x',pady=(8,3))
        for k in ('guard','runner'):
            ttk.Radiobutton(line,text={'guard':'剑卫 · 高马尾','runner':'行者 · 短发'}[k],value=k,variable=self.preset,command=self.load_default).pack(side='left',padx=(0,12))
        ttk.Button(line,text='用内置稿',command=self.builtin).pack(side='right')
        self.photo=tk.Label(left,bg='white',cursor='hand2',relief='flat',bd=0)
        self.photo.pack(pady=6,expand=True)
        self.photo.bind('<Button-1>',lambda e:open_local(self.sheet.path))
        ttk.Label(left,textvariable=self.caption,wraplength=480,style='Sub.TLabel').pack(anchor='w')
        line=ttk.Frame(left);line.pack(fill='x',pady=8)
        ttk.Label(line,text='角色名　').pack(side='left')
        ttk.Entry(line,textvariable=self.title,width=17).pack(side='left')
        self.sword=ttk.Checkbutton(line,text='持剑派生',variable=self.holding,command=self.info)
        self.sword.pack(side='right')
        self.paint=ttk.Checkbutton(line,text='三渲二',variable=self.cel)
        self.paint.pack(side='right',padx=(5,8))
        right=ttk.Frame(main);right.grid(row=0,column=1,sticky='nsew',padx=(4,0))
        bar=ttk.Frame(right);bar.pack(fill='x')
        ttk.Label(bar,text='02　人物调整',style='H.TLabel').pack(side='left')
        ttk.Button(bar,text='恢复原稿',command=self.reset).pack(side='right')
        ttk.Button(bar,text='恢复正身',command=self.straight).pack(side='right',padx=5)
        tabs=ttk.Notebook(right);tabs.pack(fill='both',expand=True,pady=(10,6))
        for label,keys in [('身材',list(RANGES)[:5]),('脸型与姿势',list(RANGES)[5:]),('配色',list(COLORS))]:
            panel=ttk.Frame(tabs,padding=(11,8));tabs.add(panel,text=label)
            panel.columnconfigure(1,weight=1)
            for j,k in enumerate(keys):
                if k in COLORS:
                    ttk.Label(panel,text=COLORS[k]).grid(row=j,column=0,sticky='w',padx=(0,12),pady=5)
                    sw=tk.Button(panel,text='选择颜色',width=15,relief='flat',command=lambda key=k:self.pick(key),cursor='hand2')
                    self.swatches[k]=sw;sw.grid(row=j,column=1,sticky='ew',pady=4)
                    ttk.Button(panel,text='原色',command=lambda key=k:self.set_tone(key,'')).grid(row=j,column=2,padx=(8,0))
                else:
                    lo,hi,zh=RANGES[k]
                    ttk.Label(panel,text=zh,width=17).grid(row=j,column=0,sticky='w',pady=7)
                    s=ttk.Scale(panel,from_=lo,to=hi,variable=self.values[k],length=168)
                    s.grid(row=j,column=1,sticky='ew',padx=8)
                    self.values[k].trace_add('write',lambda *a,key=k:self.value(key))
                    ttk.Label(panel,textvariable=self.labels[k],width=7,anchor='e').grid(row=j,column=2,sticky='e')
                    s.bind('<Double-Button-1>',lambda e,key=k:self.values[key].set(getattr(self.default_settings(),key)))
        ttk.Label(right,text='双击滑块恢复该项。左侧显示原画，新模型会另存为独立文件。',style='Sub.TLabel',wraplength=406).pack(anchor='w')
        self.notice=tk.StringVar(top)
        ttk.Label(right,style='Sub.TLabel',textvariable=self.notice,wraplength=418).pack(anchor='w',pady=(4,8))
        ttk.Separator(shell).pack(fill='x',pady=(5,10))
        line=ttk.Frame(shell);line.pack(fill='x')
        self.go=ttk.Button(line,text='生成并检查人物',style='Main.TButton',command=self.start)
        self.go.pack(side='left')
        self.open3d=ttk.Button(line,text='打开 3D',command=lambda:open_local(self.output/'人物.html'),state='disabled')
        self.open3d.pack(side='left',padx=7)
        self.compare=ttk.Button(line,text='对照原画',command=lambda:open_local(self.output/'对稿'/'三视图对照.html'),state='disabled')
        self.compare.pack(side='left')
        ttk.Button(line,text='查看文件',command=self.browse).pack(side='right')
        ttk.Button(line,text='选择输出位置',command=self.choose).pack(side='right',padx=6)
        self.progress=ttk.Progressbar(shell,mode='indeterminate')
        self.progress.pack(fill='x',pady=(10,4))
        ttk.Label(shell,textvariable=self.msg,wraplength=944,style='Sub.TLabel').pack(anchor='w')
        self.load_default()
        top.update_idletasks()
        top.minsize(min(top.winfo_reqwidth(),top.winfo_screenwidth()-40),min(top.winfo_reqheight(),top.winfo_screenheight()-82))
        top.resizable(True,True)

    def value(self,k):
        self.labels[k].set(('{:.3f}' if RANGES[k][1]-RANGES[k][0]<2 else '{:.1f}').format(self.values[k].get()))
        self.info()
    def default_settings(self):
        return Settings(preset=self.preset.get(),height=float(self.sheet.data['nominal_cm']))
    def straight(self):
        self.holding.set(False)
        for k in ('turn','spread','bend','left_bend'):
            self.values[k].set(0.)
        self.info()
    def reset(self):
        self.holding.set(False)
        default=self.default_settings()
        for k,var in self.values.items():
            var.set(getattr(default,k))
        for k in COLORS:
            self.set_tone(k,'')
        self.info()
    def builtin(self):
        self.marks=None
        self.load_default()
    def load_default(self):
        if self.marks:
            sheet=draft.validate(turnaround.parse(self.marks[0],image_file=self.marks[1]))
        else:
            sheet=turnaround.read(self.preset.get())
        self.sheet=sheet
        self.title.set(sheet.data['character'])
        img=tk.PhotoImage(master=self.root,file=str(sheet.path))
        cap=520 if self.root.winfo_screenheight()>760 else 410
        factor=max(1,(img.width()+cap-1)//cap,(img.height()+345-1)//345)
        self.preview=img.subsample(factor)
        self.photo.configure(image=self.preview)
        self.sword.configure(state='normal' if self.preset.get()=='guard' and not self.marks else 'disabled')
        self.caption.set(('新稿　' if self.marks else '内置　')+sheet.data['character']+'　·　正面 / 侧面 / 背面　·　点击放大')
        self.reset()
    def from_file(self):
        anno=filedialog.askopenfilename(title='选择三视图标注',filetypes=[('三视图标注','*.json')])
        if not anno:return
        file=Path(anno)
        photo=file.with_suffix('.png')
        if not photo.is_file():
            picked=filedialog.askopenfilename(title='选择对应的 PNG 原图',filetypes=[('原画','*.png')])
            if not picked:return
            photo=Path(picked)
        try:
            self.load_marks(file,photo)
        except Exception as e:
            messagebox.showerror('无法使用这份标注',str(e))
    def load_marks(self,file,photo):
        draft.validate(turnaround.parse(file,image_file=photo))
        old=self.marks
        try:
            self.marks=(file,photo)
            self.load_default()
        except Exception:
            self.marks=old
            self.load_default()
            raise
    def set_tone(self,k,v):
        self.hex[k]=v
        sample=v or PALETTES[self.preset.get()][list(COLORS).index(k)]
        light=sum(a*int(sample[j:j+2],16) for a,j in zip((.25,.62,.13),(0,2,4)))>139
        self.swatches[k].configure(bg='#'+sample,fg='#1f2f3b' if light else 'white',text=('#'+sample if v else '原色　#'+sample))
    def pick(self,key):
        value=colorchooser.askcolor(initialcolor=self.swatches[key].cget('bg'),title='选取'+COLORS[key])[1]
        if value:self.set_tone(key,value.lstrip('#').upper())
    def config(self):
        return Settings(preset=self.preset.get(),holding=self.holding.get(),**self.hex,
                        **{k:round(float(v.get()),4) for k,v in self.values.items()})
    def can_compare(self):
        if not hasattr(self,'sheet') or self.holding.get() or self.sheet.data['page'][1]>4096:return False
        cfg=self.default_settings()
        return all(abs(self.values[n].get()-getattr(cfg,n))<.00001 for n in RANGES if n!='height')
    def info(self):
        if not hasattr(self,'notice'):return
        m='新稿会沿用所选模板的脸、发型和衣服。' if self.marks else ''
        self.notice.set(m+('将生成等比三面叠图。' if self.can_compare() else '当前为派生版，保留参考图，不计算同姿轮廓。'))
    def browse(self):
        self.base.mkdir(parents=True,exist_ok=True)
        open_local(self.output or self.base)
    def choose(self):
        d=filedialog.askdirectory(title='选择人物保存位置')
        if d:
            self.base=Path(d)
            if not self.job:self.msg.set('新模型将保存在 '+str(self.base))
    def start(self):
        if self.job:return
        try:
            folder,args=launch_files(self.base,self.config(),self.title.get().strip(),self.marks,self.can_compare(),cel=self.cel.get())
            self.output=folder
            self.status='RUNNING'
            self.start_time=time.monotonic()
            env=os.environ.copy()
            env.update(OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2',OMP_NUM_THREADS='4',PYTHONUTF8='1')
            with (folder/'运行记录.txt').open('xb') as log:
                self.job=subprocess.Popen(args,cwd=str(HERE),env=env,stdin=subprocess.DEVNULL,
                            stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            for btn in (self.go,self.open3d,self.compare):
                btn.configure(state='disabled')
            self.progress.start(18)
            self.msg.set('已开始创建模型。之后调整的参数留给下一版。')
            self.root.after(450,self.poll)
        except Exception as err:
            self.status='ERROR'
            self.msg.set('无法启动　'+str(err))
    def poll(self):
        code=self.job.poll()
        root=self.output
        report=root/'人物.json'
        page=root/'人物.html'
        proof=root/'对稿'/'三视图对照.html'
        n=len(list((root/'多角度').glob('*.png')))
        if code is None:
            elapsed=int(time.monotonic()-self.start_time)
            if n:phase='渲染近景与布线　'+str(n)+'/9'
            elif page.exists():phase='拍摄正交视图'
            elif report.exists():phase='导出可旋转模型'
            elif (root/'人物.blend').exists():phase='回读工程，检查皮肤、关节和服装'
            else:phase='导入原画，建立连续人物'
            self.msg.set(phase+'　·　'+str(elapsed)+' 秒')
            self.root.after(680,self.poll)
            return
        self.progress.stop()
        self.job=None
        self.go.configure(state='normal')
        try:
            result=json.loads(report.read_text(encoding='utf-8')) if report.exists() else {}
        except Exception:
            result={}
        if code==0 and result.get('result')=='PASS' and page.exists() and n==9:
            self.status='PASS'
            self.open3d.configure(state='normal')
            if proof.exists():self.compare.configure(state='normal')
            self.msg.set('已保存并复核　'+str(root)+'　·　可打开 3D 或查看文件。')
        else:
            self.status=result.get('result') if result.get('result') in ('FAIL','REVIEW') else 'ERROR'
            self.msg.set(('这一版需要复核，请查看人物.json。' if self.status!='ERROR' else '未完整生成，请查看运行记录.txt。')+'　'+str(root))
    def close(self):
        if self.job and self.job.poll() is None:
            if not messagebox.askyesno('正在生成','关闭窗口后，当前任务会继续生成并保存文件。确定关闭窗口吗？'):
                return
        self.root.destroy()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output-root',type=Path,default=Path.home()/'Documents'/'连续人物')
    ap.add_argument('--cel',action='store_true',help='Start with the cel option selected')
    ap.add_argument('--check',action='store_true',help='Check installed engine and UI without opening a visible window')
    args=ap.parse_args()
    root=tk.Tk()
    if args.check:
        root.withdraw()
    try:
        app=Studio(root,args.output_root)
        app.cel.set(args.cel)
        if args.check:
            import importlib.util
            if importlib.util.find_spec('bpy') is None:
                raise RuntimeError('需要含 bpy 的 Python。')
            for key in PRESETS:
                app.preset.set(key)
                app.load_default()
                if not app.can_compare() or app.config().preset!=key:
                    raise RuntimeError('无法读入模板 '+key)
            print('PASS',HERE,args.output_root,flush=True)
            root.destroy()
            return
        root.mainloop()
    except Exception as e:
        if not args.check:
            messagebox.showerror('建模工作台未能启动',str(e))
        raise

if __name__=='__main__':
    main()
