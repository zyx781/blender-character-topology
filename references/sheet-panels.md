# 多视图混排设定页的自动分区

更适合白底或透明、正立、同一角色有重复的同尺度全身与无遮挡正脸分件的 PNG。已经是标准横排三视图时直接使用 one_sheet.py。正面旁有配件、下排才是背面等情况先用本入口定位。原图只读，输出用新的目录。

```powershell
# $v 是技能 scripts 目录，$root 是有本地权重的 anime-sheet 环境
$py = "$root\venv\Scripts\python.exe"
& $py "$v\find_sheet_panels.py" --sheet $src --out $boxesOnly
& $py "$v\prepare_sheet_panels.py" --sheet $src --out $new --height 162 --pose-model "$root\rtmpose.onnx" --face-model "$root\hrnetv2.safetensors"
```

首行脚本只做候选定位，第二个脚本包含第一步，实际使用时任选其一。身高为工作假设，单位厘米，默认 175。未传权重时仅配准。程序入口为 `find_sheet_panels.find_panels(src, boxes=None)`、`prepare_sheet_panels.prepare_sheet(src, out, boxes=None)` 和 `prepare_sheet_panels.measure_panels(out, face_model=None, pose_model=None, height=175)`。

## 看哪些结果

- `panels.json` 中 views.front、side、back、face 是原图左上角为原点的候选框，右下角不包含在内。component_step_px 是连通域采样步长，不是误差上限。全身用共同高度、镜面对称、臂展、腿宽、脚尖方向判断。侧身优先左向，可能以垂臂替代低臂；必须核对姿势。
- 露脸分件按成对暗区、额头可见性筛查，再把两眼小块分别匹配到全身正面。eye_peak 是局部相关峰，registration_max_px 是两点平移后残差，两者都不是几何准确率。eyes 是匹配窗中心，不能替代瞳心。若只有颜色线索、没有唯一眼对，正背两图仅供复核。深肤色、暖色头发、厚刘海、装饰交叠、斜站姿或强缩小都可能使定位失败。
- `registered.png` 是仅用于检测的三列输入。原图连通域在原分辨率重新提取、等高组筛查、对齐底线，仅做整像素平移，未进行非等比拉伸或替换人脸。背景为白色 RGB 加透明掩码，掩码来自轮廓提取。检查浅色衣片、镂空、断线和相接道具。`registration.json` 每列 source_to_registered、registered_to_source 为正反向平移量。原图与配准图的摘要分开记录。
- `markers.json` 将身体和脸部分别标记 candidate、review 或 blocked。身体置信度不足时看 lowest_prediction、row_spread_px 与 body/pose.json，再核对侧面肘腕、后背或被裙摆遮挡的髋。不得为了连通流程放宽门槛。若只有脸部通过，仅保留 source_face_points.json 作为原图坐标的候选。profile_check 采样来自同一侧面，不是独立盲测。
- `window.json` 和 `face/body.json` 用双眼位置反推识别窗口；其中 skull 和 height_m 为窗口参数，不能充当身体量表或直接生成角色。人脸识别从原分辨率正面提取，没有将大头分件贴在模型表面。正式接入前必须把可信身体标尺、鞋底留量和眼角标记核对到同一个注册坐标系，重新计算虹膜物理尺寸和鼻深。

## 纠正误选

两个命令均可加 `--boxes 路径.json`，只覆盖需要修正的视图。用原图像素填写实际包围框，确认侧视方向、中线和地面。下例数字仅演示格式。

```json
{"front":{"bbox":[100,50,830,1200],"axis_x":465},"side":{"bbox":[900,50,1260,1200],"axis_x":1060,"facing":"left"},"back":[1400,50,2130,1200]}
```

更换正面或脸部框会使旧的双眼局部配准失效，需重新检查身份、眼线和视角。轮廓粘连或视图本来就不是同尺度时停在候选，改用独立人工配准。无全身图时不补猜角色比例。
