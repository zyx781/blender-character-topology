# 身体可见剪影复核

用户希望凭一张三视图核对身体和成衣时，用本工具在后台读取已保存的 .blend。它检查正、侧、背三面的颏下轮廓，不保存 Blender 工程，也不通过调整相机、缩放肢体来提高得分。

## 调用

沿用单图起形的 Python（NumPy、OpenCV）和 Blender 4.5。$sheet 是原三视图 PNG，$study 是 one_sheet.py 一次完整输出的目录，$out 是尚未创建的独立目录。必须先核对原图和模型的比例、中心线、正侧背顺序、朝向和足底原点。成衣工程使用自身建模时的量表，赤足模型量表中的鞋底留量不能直接套给穿鞋工程。

```powershell
$check = "$HOME\.codex\skills\blender-character-topology\scripts\sheet_body_check.py"
& $py -B $check --sheet $sheet --marks "$study\study\guides\body.json" --blend "$study\study\full.blend" --blender $b --out $out
```

默认按穿衣参考对底模，仅给出差异诊断。成衣对成衣显式加 --model-kind dressed。两者都是可比较的无遮挡底模时加 --reference-kind base。任一来源不明确时将该侧设为 unknown。不能为了取得通过状态而改层次标签。独立使用时量表须含三视图约定的 sha256、page、centers、baseline、skull、height_m 或 nominal_cm、lines.chin 和 joints 中 hip、knee、ankle 的共同行，另保留 profile、footwear_px、registration 等原始标定项。

## 读取结果

- 动作完成后读取 body_check.json 的 status 和 gate_passed。命令执行成功只表示检查结束。scope_mismatch 表示遮挡或层次不同，数值仅用于判断差异出现在哪一段。unassessable 表示轮廓、分辨率或场景不可用。silhouette_below_goal 表示至少有一面或一段未超过目标。silhouette_pass 只表示可见轮廓达到下述条件。
- front.png、side.png、back.png 的灰色为颏以上排除区，深蓝灰为共有轮廓，橙色为仅参考图有，青色为仅模型有。先检查颜色是否来自头发、飘带、鞋跟、袖子、道具或姿势偏差。不要用这些区域直接缩放裸身。
- 固定三面各查整体和四个高度带，分别是颏到髋、髋到膝、膝到踝、踝以下。分界行只用于统计，不是关节准确度。每一项都要求面积交并比 iou 和双向边界 edge_f1 严格大于 0.95，不相互平均。边界从全图提取再分带，容差为净身高的 0.3%，最少一个复核网格像素。报告给出实际容差、双向召回与精度、合并边界距离 95 分位，距离折回原图像素。这是一组工程复核条件，不能换算成整个人物的相似度。
- 默认网格高不超过 1536，--grid 可调至 3072。低于 800、主体缺失、无法分出三个完整人物、余图过多或透明/白底阈值不稳时不签收。输出 segmentation 记录阈值敏感区与未纳入的前景。必须目视核对漏掉的白衣和独立飘件。若原图有分件或相邻角色，先取得已核对的整洁三面标尺。
- geometry.json 列出参与的对象、三角面数和标尺。工具取当前帧视口可见的求值网格与曲线表面，忽略图像空物体和灯光。复杂实例先在检查副本中实现，关闭道具、地板、背景板。半透明材质与透明发片按几何外形计算，不能据此认定实渲、材质、五官、背部厚度、衣下身体或拓扑合格。