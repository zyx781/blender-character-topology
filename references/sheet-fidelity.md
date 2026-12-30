# 同尺度起形、修形和验收

Blender 4.5 LTS，脚本在独立后台进程运行。可在完整技能目录或离线插件解压后的 continuous_character 目录使用。所有输出必须选新路径。先依 [工序表](sheet-workshop.md) 登记目标与已认可改动。

## 一　原图与工作姿势

- 使用一张等尺度、正侧背从左到右的正交 PNG，像素从左上角向右向下。角色面向负 Y，Z 向上，1 单位为 1 米。输入原图与量表都保留。先用 `assets/mark.html` 标注，或按 `assets/turnarounds/guard.json` 制作同结构量表。图像摘要可用 `(Get-FileHash -LiteralPath $sheet -Algorithm SHA256).Hash`。
- `centers` 为三视图中心横坐标。`baseline` 是同一地面，`skull` 是估计颅顶，排除发型。`nominal_cm` 或 `height_m` 是身体实际高度，两者并存必须一致。已知鞋底留量可填 `footwear_px`，沿各面竖轴从原画地面向上量，裸足原点随之上移。默认零，未能确定时写出假设。不要直接把鞋底和裸脚底当作同一处。
- 正视图从负 Y 观察，侧视默认看向画面左边。侧面朝右时用 `profile_facing` 填 `right`，小键盘 Ctrl+3。背视 Ctrl+1。传统 `profile` 截面字典保留。三面同一像素尺度，只由原图决定中心和倾角。允许通过 `registration.back` 等记录线索，不能用它追着模型调高分数。
- 旧 `create_character.py --sheet` 用带着装的起形模板，只适用于共线左向原稿。特殊登记、右向侧视或鞋底留量请走以下新路径。T 姿势、动作稿、侧背不齐、非对称站姿或明显透视，先搭参考，手工回到相同姿势。不得虚构缺失的面。

```json
{"registration":{"back":{"ground":[1193.8,1017],"up_hint":[1202.2,37],"evidence":"原图后腰结、颅顶中心和两脚中点在同一直线上"}}}
```

`ground` 和 `up_hint` 均用原图像素。只校正原图已有的刚性偏斜，真实身体侧倾应留在人物上。加载后脚本回投地面、颅顶和偏轴点核对矩阵。图中真正的姿势差异记录在量表。

## 二　只做身体

先做下面的内置异稿练习。PowerShell 7，当前目录为技能根目录。用自己的文件时改前四行和 `body_note`，切勿自动把任意动作标成中立。示例用剑卫的皮肤配行者的量表，单独读取一个 HM08 皮肤数据块。

```powershell
$bl = 'C:/Tools/Blender/blender.exe'
$skill = (Get-Location).Path
$sheet = "$skill/assets/turnarounds/runner.png"
$sourceMarks = "$skill/assets/turnarounds/runner.json"
$work = Join-Path $env:TEMP ("study-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $work | Out-Null
$opts = @('-b','--factory-startup','--disable-autoexec','--python-exit-code','1','-P')
$marks = Join-Path $work 'body.json'
$m = Get-Content -Raw -Encoding utf8 -LiteralPath $sourceMarks | ConvertFrom-Json -AsHashtable
$m.pose = 'neutral_symmetric'
$m.body_note = '原画对称斜垂臂。衣下关节为推测，未扣鞋底厚度。'
$m | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $marks -Encoding utf8NoBOM
& $bl @opts "$skill/scripts/setup_orthographic_refs.py" -- $sheet $marks "$work/guide.blend"
if ($LASTEXITCODE) { throw '先复查坐标与原图' }
& $bl @opts "$skill/scripts/body_from_sheet.py" -- --sheet $sheet --marks $marks --seed guard --out "$work/study"
if ($LASTEXITCODE) { throw '底网未通过。查看终端最后一项检查' }
```

- `joints` 依次为 shoulder、elbow、wrist、hip、knee、ankle。每项为同一解剖右侧关节的正面横坐标、侧面横坐标、背面横坐标和三面纵坐标中位数。保留原始 `observations` 三对坐标，避免中位数掩盖视图矛盾。`lines` 至少给 eye 和 chin，可给 fingertips 作复核。对称低臂成人模板的工作范围为 140–211 厘米，超出或有交叉手臂时改做独立手工底网。
- 查看 `study/body.blend`、`guides.html` 与 `study.json`。模板仅为起点。重新打开后应只有一个连续网格和三张锁定参考，脚底为零。头发、衣物、眼球、手套和武器均未添加。启用原画和前后轮廓检查间隙。检查实际手指末端、颈根到肩的落差、手臂和躯干的负形、侧腰背弧、腿部截面。踝中心、肩宽或眼线误差很小时仍需核对可见外形。
- `attempts` 是形变尝试，包括翻面、拉伸、连通性与非邻面重叠。若最终 strength 小于 1，明确列出残余偏差并手修。有摆臂折叠时先看腋下相对净空与上臂旋转，不要全局磨平。肩窝两侧短距离共同随动，远端手指共用前臂旋转。衣层不得反过来作为腰围或上臂围。
- `STUDY` 只表示初步形体已另存。保存用户确认的无衣底模，再做脸、发型和独立服装。改变网格顺序、镜像或重拓扑后重新选点。工具不会替你推断新脸或原稿中不可见的身体形状。

### 关节落对了还要看皮肤能否装进衣服

先保留最初量表。衣缝可能位于肩关节的外上方，踝口也可能高于踝骨。不要只按关节误差选方案。对照肩缝下的上臂宽度、肩颈坡度、肘后线、指尖、鞋面与鞋跟。若修了肩后手指偏出，复查前臂轴和手掌自然垂向，不要伸缩每根指头。

为 `body_from_sheet.py` 量表添加可选字段。数值仅示意，图中衣料和底网之间的合理余量由该稿的布料、折边、分辨率与不确定度决定。左右对称的工作姿势才能试调下面的角度。肩颈上升值作用于内侧肩根，掌内收角绕 Y 轴镜像分布，手指保持一体。两个字段均默认 0。写明图像依据，不要把某个角色的设置照抄成默认值。

```json
{
  "form":{"neck_rise_mm":22,"palm_inward_deg":3.3,"evidence":"肩缝低于颈根，原稿垂腕向内。属于试调。"},
  "layer_limits":[
    {"name":"前侧肩线","view":"front","edge":"top","pixels":[[245,196],[250,194],[255,193],[260,190]],"min_px":2,"max_px":14,"edge_verified":true,"evidence":"白袖上沿，避开发丝。"},
    {"name":"侧面鞋跟","view":"side","edge":"right","pixels":[[794,953],[793,963],[795,973]],"min_px":2,"max_px":18,"edge_verified":true,"evidence":"靴跟外沿，避开裤脚。"}
  ]
}
```

在 `guides.html` 点部位名看原图边界。在 `study.json` 看 `layer_limits.after` 每条取样的有符号间距及 `review_regions`。top/bottom 使用按横坐标递增的列，left/right 使用按纵坐标递增的行，像素对永远为 [横,纵]。只测该视图的全网格最外沿，另一只手、头或衣片取得极值时作废。OUTSIDE 为皮肤越界，TIGHT 为余量不足，WIDE 说明可能过松。对照模板初态和试调结果。严禁扩大容差来掩盖越界。最后在已穿戴模型上单独查 3D 层间距离与运动穿插。

## 三　按语义核对表面

在同一图的量表副本加入下列字段。尺寸示例仅说明格式，不能照搬到别的图。`neutral_verified` 为实际确认过对稿姿势，`pose_note` 记录例外。所有工具都要核对原图摘要。

```json
{
  "neutral_verified":true, "pose_note":"垂臂对稿。头部无转动，遮挡的外眼角单列。",
  "tolerance_px":3, "max_holdout_loss_px":0.2,
  "landmarks":[
    {"name":"唇缝中央","role":"fit","pixels":{"front":[344,132],"side":[713,131]},"move":"YZ","centerline_mm":1,"radius_mm":57},
    {"name":"鼻端","role":"check","pixels":{"side":[702,120]},"centerline_mm":1},
    {"name":"左外眦","role":"estimate","pixels":{"front":[368,100]}}
  ],
  "profiles":[{"name":"鼻底到上唇","view":"side","edge":"left","pixels":[[704,121.5],[705.5,122.5]],"tolerance_px":2.5,"guard_px":0.25,"visibility_verified":true,"evidence":"侧面最外沿，未被发丝覆盖"}]
}
```

- `fit` 为控制点，`check` 仅作复核，`estimate` 仅作说明，`pin` 不给像素，手动填 `vertices` 和 `radius_mm` 固定局部中心。不同角色和拓扑不可复用编号。顶点可为一组，比较其均值。约束同一标记优先在多面复测。仅正背两面无法决定 Y。各面共同坐标的推断差距超过两倍容差时先复查，禁止求平均硬改。
- 缺少 `vertices` 时先用 `pick_sheet_vertices.py`。仅适用于预先标好的像素。候选基于像素偏差与本物件射线遮挡。三视图核对解剖点后手选，保留一开始的点号，禁止每轮重选最近的点。`centerline_mm` 仅用于确属正中的点，限定与矢状面的距离。第 1 组之外仍可查更多候选。目标不在列表时，回 Blender 通过布线确认。遮挡的复核标记可以保留，计数时单列。单件检查不能判断别的物件遮挡。
- 手动取点时，把 `--fingerprint` 给出的 mesh、count、layout_sha256、source_sha256 加入量表，并为每个标记写 `vertices` 数组。来源变了必须核实顶点与语义再更新摘要。求值改变面序或拓扑会拒绝用旧点。
- `profiles` 可省略。仅适用于同一孤立物件的可见最外沿，left/right 按行、top/bottom 按列依次递增。横断会先碰到别的部位时换方法。`guard_px` 逐行限制恶化量。还可在每段轮廓填 `protect_summary` 为 true，禁止中位误差、最坏误差或容差内数量任一退步。轮廓与表面点分开统计。

```powershell
$base = "$work/study/body.blend"
& $bl @opts "$skill/scripts/fit_landmarks.py" -- --source $base --mesh Skin --fingerprint
& $bl @opts "$skill/scripts/pick_sheet_vertices.py" -- --source $base --mesh Skin --sheet $sheet --marks "$work/points.json" --out "$work/pick"
# 用 pick/choose.html 保存已核对的 reviewed-landmarks.json，把下行路径改成实际位置
$marked = "$work/reviewed-landmarks.json"
& $bl @opts "$skill/scripts/fit_landmarks.py" -- --source $base --mesh Skin --sheet $sheet --marks $marked --out "$work/read"
# 可选。独立试算 2–10 档位移上限，读取 landmarks.json 中的 candidates，只写报告
& $bl @opts "$skill/scripts/fit_landmarks.py" -- --source $base --mesh Skin --sheet $sheet --marks $marked --out "$work/steps" --compare-mm 1 2 3 4
# 只在确认要试改时执行。示例把单次位移限制为 3 毫米
& $bl @opts "$skill/scripts/fit_landmarks.py" -- --source $base --mesh Skin --sheet $sheet --marks $marked --out "$work/test" --trial-mm 3
python -B "$skill/scripts/landmark_report.py" --sheet $sheet --marks $marked --report "$work/test/landmarks.json" --out "$work/landmarks.html"
```

默认只读。`--compare-mm` 在独立进程内每档从原始坐标开始，用同一组控制点试算，结束时恢复。REJECTED 记录不通过原因，REVIEW_CANDIDATE 仍需查看复核点、遮挡、形变和轮廓。先满足预定边界和复核要求，再选更小、更稳定的位移。根据复核结果反复调整后，不能称为盲测，验收再留一批未参与试调的视角和部位。

试改仅用于原点、单位变换、无绑定无修改器无形态键的单用户闭合连续底网。每次上限不超过身高的 1%。形态键 `Reference adjustment` 从 0 到 1，在四档复查，复开后核实顶点。三角翻转、极端拉伸、非邻面相交、可见点被遮挡或复核点退步超限时中止。仅修正目标轴上的控制点，周围受影响的点仍需逐面核查。不要为通过而扩大容差或删掉退步的点。

## 四　着装后的轮廓

若正背面无法同时对齐，先读 [相反视图与穿戴层试调](section-trial.md)，用 `opposite_regions_mm` 将原稿自身的差异与模型差异分开。保留争议点，避免牺牲衣下解剖或关节空间。

同一份登记副本中加上 `character`、`neutral_verified`、`pose_note`、`mask`、`objects` 和 `regions`。列表写场景中实际可见的网格精确名称，排除项用 `omit` 逐件写理由。曲线、实例先在副本转成可核对的网格。按需要明确 `frame`。以下仅示范分区字段，方框为原图像素左上、右下，右下不含。

```json
{"objects":["Skin","Hair","Robe"],"omit":{"Floor":"校准用地面"},"mask":"white",
 "paper_samples":[[3,5,60,200],[1450,5,1510,200]],
 "regions":{"front":{"头颈":[225,0,460,200]},"side":{"肩袖":[635,145,903,325]},"back":{"后腰":[1050,325,1350,424]}}}
```

```powershell
& $bl @opts "$skill/scripts/project_sheet.py" -- --source "$work/clothed.blend" --sheet $sheet --marks "$work/regions.json" --out "$work/clothed_review"
```

先查 `compare.html` 叠图和 `metrics.json` 的版本、部件、区域与阈值敏感性。透明原件用 `alpha`，均匀白纸用 `white`，给至少两块互不重叠、各 ≥400 像素的已核实留白。`paper` 仅作旧稿粗诊。渐变背景、空白处有文字、边缘太浅或透明发片都会影响结果。着装投影取求值三角面的并集，不处理纹理透明、描边和材质。相邻面串入、面板切到发尾时先修分区。重叠候选部件的像素数不可相加。

**验收口径**　只在目标清晰、全稿同版同姿态、遮罩可信时，才可报告某面轮廓的交并比。若用户希望冲刺 95% 或 99%，先约定该数字指轮廓或留出点覆盖等哪项指标，按正、侧、背各自检查并列出最弱项、容差和阈值波动。缺失视图、已改变的设计和估计点均明列。脸型、眼神、侧厚、发束留白、手型、穿戴和动态观感必须另验。不得承诺任意三视图可自动获得相同比例的角色还原度。
