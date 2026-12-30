# 从一张三视图快速起脸

适用于同尺度正、侧、背横排 PNG、接近对称的成人低臂站姿。先按 [三视图校准](sheet-fidelity.md) 核对眼线、颏底、颅顶和鞋底，准备 body_from_sheet.py 的身体量表，记录原图 sha256。单独头部三视图、写实扫描、强透视、儿童比例或明显非对称的稿需要重新标定和选择拓扑。不要套用本工具的固定顶点编号。

## 拿到新图

由操作者先标点，能从现有图片量取时直接量取。放大对照时换回原图坐标。先填面部 JSON，眼和下颌使用画面右半脸，工具镜像到另一侧。下例只示意 1536 × 1024 画布，换角色时重测全部点和颜色。标注依据写入 note。

```json
{
 "sheet_sha256":"替换为原图的完整 SHA256",
 "inner":[352.5,106.5], "outer":[369.5,102.2],
 "upper":[360.5,102.5], "lower":[360.5,107.4],
 "brow":[[350,100.9],[360,97.7],[370,96.5]],
 "jaw":[[370.5,130.5],[365,136.2]],
 "mouth_mid":[344,132.1], "mouth":[353.4,131.5],
 "nose":[701.7,119.4], "lip":[712.9,130], "chin":[718.7,143.7],
 "iris_mm":10.65, "iris_rgb":"687382", "brow_rgb":"4d3338",
 "profile_check":[[709.5,124.5],[714.5,133.5],[717.5,139.5]],
 "note":"记录可见性、偏头、眉尾和遮挡推断"
}
```

- 正面先看眼裂内外角。避开睫毛尖，upper 和 lower 取瞳孔附近上下睑，约在眼宽的 45%，只约束高度。brow 依次取眉头、眉峰、眉尾。jaw 取嘴线附近及其下约 1/4 唇颏间距的外轮廓，只约束宽度。mouth_mid 和 mouth 是唇缝中点和嘴角。虹膜用实际直径毫米值，颜色用六位 sRGB。
- 侧面 nose 是鼻尖，lip 是唇缝，chin 是下巴前突点。正面定唇高，侧面定唇深，避免误改表情。下巴底点另由身体量表决定。统一坐标后仍有分歧，记录两面差异，避免挪动相机。
- profile_check 可选。挑未参与求解的可见侧面鼻唇颏边线，排除头发、睫毛及衣物。与三个侧面控制点至少隔开一像素。检查按指定高度截取细分后的皮肤，在前后方向取最前点。不使用参考图贴脸。背面用于身体对齐，无法观测正脸深度。

## 运行

```powershell
python -B "$skill/scripts/build_sheet_study.py" --blender "$blender" --sheet "$sheet" --marks "$bodyMarks" --face "$faceMarks" --seed guard --out "$newDir" --render --full-view
```

先输出 body/body.blend 和 guides.html。复核三面体态后检查 portrait/face.blend 和 fit.json。--render 输出 front、profile、oblique 三张近景。--full-view 额外生成 full.blend 并重开检查全身视口。timings.json 仅记录已标注后的机器耗时。眼片、笔色、眉睫、唇缝是三维静态辅助，修改脸型后要重新贴合。隐藏的三视图仅供对稿，交付原生版前另走 [去定妆检查](native-portrait.md)。头部预览默认近景，使用全身视口检查器时对 full.blend 操作。

只重试脸部时，保留原 body.blend 与同目录 study.json。脚本会检查输入摘要、拓扑、姿态和坐标系。使用新目录。

```powershell
& $blender -b --factory-startup --disable-autoexec "$newDir/body/body.blend" --python-exit-code 3 -P "$skill/scripts/face_from_sheet.py" -- --sheet "$sheet" --marks "$bodyMarks" --face "$faceMarks" --out "$retryDir" --render
```

报告按每个控制点的有效轴计算投影误差。控制点小误差只说明拟合生效。另看 profile_before 和 profile_after、眼角白边、斜面鼻翼体积、嘴角表情与颏颈转折。若出现翻面、强压缩和新增非邻接面相交，程序依次降低变形量，仍失败则停止。几何保护针对静态控制网格。先交底模给用户验收，依授权再做发型、服装、表情与绑定。
