# 三视图自动定位五官

适用范围与 [快速起脸](fast-face.md) 相同，另要求横排同尺度、正面和侧面竖直、脸部可见、浅色背景和肤色较暖的动漫设定图。先检查面向与标尺。面对写实、浓重遮挡、明显歪头、肤色与背景接近、张口、闭眼或强不对称设定时改用人工局部核验。脸部模型只应用于正面。侧面独立检查折线，背面仅用于身体标定。

## 输入与命令

准备原图 PNG 和 body_from_sheet.py 的身体量表。需保留原图 SHA256、三面中心线、朝向、颅顶和脚底、身高与六组关节估点。lines 可为空对象，已有的眼线和颏底会在副本里被预测值替换。不要预读旧五官坐标作为预测输入。不能把同名角色的其他画稿直接共用量表。

本机在 D 盘绘画目录使用独立虚拟环境，继承系统 Python 3.14、NumPy、OpenCV 和 torch 2.15 CPU，附加 anime-face-detector 0.1.0、torchvision 0.28.0、safetensors 0.8.0、huggingface-hub 2.4.0。使用 [hysts 的 HRNetV2](https://huggingface.co/hysts/anime-face-detector-hrnetv2/tree/9b3435248b26aeb82e2a8578fe9d86d5d57158af)，只接受脚本登记的 safetensors 摘要。依赖包的 _landmark 接口需要固定版本。没有安装该环境时仍可使用手工入口。推理只读本地文件。

```powershell
$envRoot = 'D:\绘画\.tools\研究\anime-sheet'
$py = "$envRoot\venv\Scripts\python.exe"
$model = "$envRoot\hrnetv2.safetensors"
$skill = "$HOME\.codex\skills\blender-character-topology"
& $py -B "$skill\scripts\build_sheet_study.py" --blender "$blender" --sheet "$sheet" --marks "$bodyMarks" --model "$model" --seed guard --out "$newDir" --render --full-view
```

只生成候选时运行 detect_sheet_face.py 并提供 --sheet、--marks、--model、--out。完整流程用 --model 与 --face 二选一。输出目录必须为新目录。若识别失败，先看画面中轴和侧向，不要放宽变形保护。

## 检查顺序

1. 先看 guides/review.html 与 diagnostics.json。模型用三个尺度框和镜像测试，保留 28 点中位数及漂移量。比较左右侧模型响应与眼内明暗分布，挑选一侧后镜像。上睑和眉毛分开，睫尖不算眼角。模型响应不是校准过的概率。两个眼形不同或被刘海遮挡时，优先检查 eyes、brow。虹膜直径及色彩只作候选。
2. 侧面从背景向肤色连续区搜索描边，发现断裂时保留最长连续段，登记 edge_breaks。下巴到颈部、衣领和发丝易混淆。检查 nose、lip、chin 与 jaw。眼线和颏底在 guides/body.json 里。页面仅能改 14 个脸部控制点，身体中轴或眼线错误要修改相应的量表。
3. 若只改五官，导出 face-fixed.json，将 --model 改成 --face 并把 --marks 指向 guides/body.json，使用新目录。需要手工控制侧脸时将 auto_depth 设为 false 并复查 profile_check。改动不自动写回 Blender。审核前不要把候选当成定稿。
4. auto_depth 为 true 且有至少十行轮廓时，偶数下标行用于细调模型前后深度，奇数下标行只做检查。每轮检查网格面积、法向、位移和相交。profile_before 和 profile_after 仅相对同图测得的保留行，不能作为人工独立真值。少于十行不细调，已有手工量表默认维持原行为。
5. 重开 portrait/face.blend 与 full.blend，检查两只眼与鼻唇的正面、斜面和侧面，尤其是眼角白边、眼尾上扬量、嘴角和颏颈交界。报告自动定位、人工修正、未通过样本和实际耗时。不要把拟合点偏差换算成整脸相似度。静态辅助眼片不能替代会眨眼和转动的眼球。