## 眨眼时检查皮肤与眼片相交

使用 Blender 后台检查两只眼睛。先在无时间线控制的副本里扫过直接可调的相对形态键，再在动作文件中逐帧复查。以下命令从技能根目录运行，替换示例文件、物体和形态键名称。每次输出到新 JSON 文件。

```powershell
$check = 'scripts/audit_lid_geometry.py'
$options = @('--skin','Face','--key','Blink','--eye','Eye.L','--eye','Eye.R','--margin-mm','10')
& $blender -b --factory-startup --disable-autoexec 'study/face.blend' --python-exit-code 3 -P $check -- @options --steps 10 --out 'study/lids-steps.json'
& $blender -b --factory-startup --disable-autoexec 'study/motion.blend' --python-exit-code 3 -P $check -- @options --frames '1:72,84,96:120:2' --out 'study/lids-frames.json'
```

- `--skin` 指眼睑皮肤所在网格。两次 `--eye` 分别指定两个独立眼片或眼球网格。控制键在另一网格时加 `--control 控制物体名`。
- `--steps 10` 从 0 到 1 共测 11 档。`--frames` 保留原有动画和驱动器，按指定帧号或闭区间采样，第三个数表示步长。两种模式互斥。检查后恢复原状态，不保存工程。
- 每次采样按场景单位比例转成世界坐标毫米。在每只眼片的轴对齐包围盒各方向扩出指定毫米数，纳入包围盒与该范围相交的皮肤三角面。检查两眼区域可能重叠，计数分眼报告。
- `issues` 给出帧号、权重、眼片名与异常类型。`skin_self` 和 `eye_self` 排除共享顶点的面，`skin_eye` 检查两网格相交。按求值后的多边面对去重。`samples[].eyes[]` 保留面索引和近似世界坐标，`--examples` 可调整示例数。启用细分等修改器后，面索引对应求值结果。
- 上述命令中，退出码 0 表示采样通过，2 表示发现相交并已写报告，3 表示配置或运行异常。表面交叉检查无法判断眼睑是否露白、内部完全包覆和最近安全间隙。还需单独复核遮挡与斜面。

### 故障自测

这组命令不用角色文件。测试脚本在内存创建带父级变换、缩放及两处故意穿插的简单网格。仅第 3 帧有眼区错误，预期退出码为 2，Probe.A 检出皮肤自交，Probe.B 检出眼片与皮肤相交。将帧号改成 `1,5` 并换输出路径，预期通过。

```powershell
& $blender -b --factory-startup --disable-autoexec --python-exit-code 3 -P 'scripts/fixture_lid_geometry.py' -P 'scripts/audit_lid_geometry.py' -- --skin 'Fixture.Face' --key 'CloseTest' --eye 'Probe.A' --eye 'Probe.B' --frames '1:5:2' --out 'study/lids-negative.json'
```

