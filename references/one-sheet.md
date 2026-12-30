# 从单张三视图自动起形

需要起形、分件识别和分区复核时先走 [单图建模与分区复核](sheet-studio.md)。本页记录标准三视图测量和独立起形流程。

## 快速入口

在本机 D 盘绘画目录运行。把一张原始 PNG 拖到「角色建模研究\长期学习\11-单图自动起形\拖入三视图.cmd」也可。它在该目录下新建带随机后缀的子目录。用户只需给图，代理负责运行和读回。

```powershell
Set-Location 'D:\绘画'
$py = '.\.tools\研究\anime-sheet\venv\Scripts\python.exe'
$script = "$HOME\.codex\skills\blender-character-topology\scripts\one_sheet.py"
& $py -B $script 'D:\原图\角色.png'
```

命令行默认在图旁新建「文件名-study」，已有同名目录时传 --out 指向新目录。可传 --height-cm、--seed guard 或 runner、--blender 完整程序路径、--models 权重目录。无绝对尺度时按名义 175 cm 起形，必须说明。默认使用 guard 或指定的 runner。遇到具备独立手臂轮廓、分离鞋跟及合适肩髋比的透明三视图时，另试 [遮挡恢复](occlusion.md) 的 adult_f 成年比例模板，关节预测失败仍须逐项核查。先确认人物体型是否合适。透视图、幼态比例、夸张风格、不同机位地面、遮挡严重、后视在左等条件下不能承诺直接成功。

## 输入与复核

1. 8 位 RGB 或 RGBA 横排 PNG，左正、中侧、右背，浅色或透明底，全身留边，低 A 对称站姿。先分离短横线和道具，找三个人形。三个连通块只说明布局可用，次序和面向还须核对。原始像素及摘要贯穿管线。
2. 身体采用三种裁切比例及翻转预测。按画面左右排序，比较前后半宽、三面同行高度、方向和关键点重复性。重复运行离散大或宽袖遮挡时复核 measurement/body_predictions.json 中的 warnings、corrections 和原始估计。判定为离群的单次预测也留档。侧面肘腕优先看得分较高的近臂，靴子用足尖离地偏差对踝高做有限修正。鞋底厚度和颅顶仍是估计，不能用头饰最高点当身高。手指末端仅在至少三只可测手相符时记录，未据此强拉手指。
3. [五官定位](auto-face.md) 在身体初值上裁头。两对眼角中点、鼻、唇中点、下巴给出正面中线候选，只校正自动量表。用较清楚的一侧眼睛作对称拟合，左右异色、表情不对称要另查。模型只在横向和竖向局部调整四个眼部控制点，保留深度，检查面片法线、面积、位移和新增自交。眼睑的横向位置没有被强制对齐。
4. 退出 0 时读 summary.json。study/full.blend 为可旋转静态初稿，study/portrait/face.blend 为脸部工程。查 study/body/guides.html 和 study/guides/review.html，检查三视图、额发遮挡和斜面，再看 portrait 目录的三机位图、fit.json 及 study/reopen.json。eye_refinement 量的是未细分控制网格和自动目标的误差，眼角用横纵两轴，睑点只用高度。禁止折算为相似度。
5. 常规预测与遮挡恢复都未通过且正脸足够清楚时退出 2，summary.json 为 review_only，打开 measurement/review.blend。原图打包为参考空物体，在前视正交中查看，选点后可移动。front_review.json 和 pose.json 记录初值及缺项。此分支不出人体，只保留正面可复核的线索。分图失败、正脸过小、五官次序不明或 Blender 报错则停下并查看日志。已知可靠的人工量表仍可走原 build_sheet_study.py --marks 加 --model 或 --face，勿给校正过的量表加 --refine-axis。
6. 基础形体过关后，再分别处理头发、衣装、绑定和表情。重开检查覆盖文件结构与工作区，不能代替实际旋转后的目检。自动记录与人工对照分目录，严禁用旧量表作为单图测试输入。

## 依赖

沿用五官识别的隔离环境和 HRNetV2，另用 onnxruntime 1.30.0 CPU。模型采用 [MMPose RTMPose](https://github.com/open-mmlab/mmpose/tree/main/projects/rtmpose) 的 [HALPE-26 RTMPose-m ONNX 包](https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/rtmpose-m_simcc-body7_pt-body7-halpe26_700e-256x192-4d3e73dd_20230605.zip)，按 [RTMLib](https://github.com/Tau-J/rtmlib) 对应方案取 ONNX，在本机保存为 rtmpose.onnx。脚本内校验本次实测摘要，模型及 hrnetv2.safetensors 放在虚拟环境 venv 的父目录。只做本机推理。首次部署或对外分发前核对各权重和模板的许可。
