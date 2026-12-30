## 微小面饰随动检查

颊光、雀斑等独立小网格可随眨眼逐档测量。用可直接调节相对形态键的工程副本，替换下面的模型路径、物体名和面饰前缀。输出选一个新 JSON 文件。

```powershell
& $blender -b --factory-startup --disable-autoexec 'study/face.blend' --python-exit-code 3 -P 'scripts/audit_face_details.py' -- --skin Skin --key Blink --prefix '颊光' --steps 10 --max-mm 0.05 --out 'study/cheek-distance.json'
```

- `--steps 10` 从 0 到 1 测 11 档。可重复指定 `--prefix`，匹配当前视图层中名称以该文本开头的网格、曲线、曲面和文字。每个前缀都须命中。
- 每一档重新求值皮肤和面饰，应用物体世界变换并按场景单位换算毫米。测量每个面饰顶点到最近皮肤三角面的三维直线距离。按面饰的实际厚度指定 `--max-mm`，示例的 0.05 毫米仅适用于很薄的颊光。
- `max_mm` 为全部采样的最大距离，`over_limit` 累计各档超限的顶点次数。用 `worst` 定位权重、物体、求值后顶点编号及最近皮肤面。逐档明细在 `samples[].details[]`。
- 上述命令返回 0 表示全部通过，2 表示有超限点且报告已写出，3 表示参数或执行异常。脚本恢复控制键原值，不保存工程。

距离不区分表里。贴得近仍可能陷入皮肤或沿皮面滑动。还要对照开眼、半闭和闭眼时的斜面近照。

