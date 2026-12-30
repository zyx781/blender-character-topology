# 复核加厚后的正交投影绘色 UV

只对明确用正交相机绘色、再平移到图集的网格使用本检查。普通展开、镜像复用、旋转或缩放过的 UV 岛另用 `scripts/audit_uv_patch.py`。先切到绘色时的静止帧和姿势，确认当前视图层与最终输出启用相同的修改器、细分级别和形态键。测试用当前视图层的求值结果，包含加厚的内外层和侧壁。

## 配置与执行

将下面的示例保存为 `paint.json`，替换为工程中的准确名称与数字。

```json
{
  "projection": "ORTHO",
  "camera": "Paint Ortho",
  "uv_layer": "Paint",
  "source_size": [800, 500],
  "pixel_aspect": [1.1, 1.8],
  "source_crop": [120, 150, 600, 250],
  "atlas_size": [1536, 1024],
  "max_error_texels": 0.05,
  "objects": [
    {"name": "Face A", "offset_texels": [-18.25, 119.75]},
    {"name": "Face B", "offset_texels": [660, 415]}
  ]
}
```

```powershell
blender --background --factory-startup --disable-autoexec model.blend --python-exit-code 2 --python scripts/audit_evaluated_uv.py -- --config paint.json --out report.json --strict
```

- `source_size` 是绘色帧按分辨率百分比换算后、裁切前的完整宽高。像素宽高比 `pixel_aspect` 省略时读取场景。裁切框 `source_crop` 依次为左、上、宽、高。省略时只在场景同时启用渲染边界和裁切到边界时自动换算，否则取全帧。
- 坐标从左上图像边界起算，向右、向下为正。每对象以裁切后的坐标平移 `offset_texels`，单位为图集纹素。若源矩形左上为 (x₀, y₀)，在图集落到 (u, v)，且已裁去左 L、上 T，则填 [u − x₀ + L, v − y₀ + T]。不额外加半个像素。
- 对每个求值面角，按其当前顶点索引投影，再与 (U × 图集宽, (1 − V) × 图集高) 比较欧氏距离。共享顶点的多个面角分别计数。总表汇总所有面角的中位、P95、最大、累加误差 `sum_texels` 和超限数 `over_limit`。各对象的 `worst` 给出从零起算的求值后面、多边形内角序、面角和顶点编号。
- 阈值默认 0.05 纹素，可用 `--max-error-texels` 覆盖。任一面角高于阈值即为 `FAIL`，带 `--strict` 时进程返回 1。输入或检查异常返回 2，其他情况返回 0。输出须用新路径，脚本不保存场景。

超限时先核对相机、裁切与图集偏移，再检查坐标属性是否在加厚或细分前写入。若用静止姿势查表校正，必须保持求值后点序和拓扑。即使点数相同，重新排序也要重建表。重开修正版并按原配置复测。报告保留画幅、深度裁切面或图集外的面角，不做可见性过滤，也不证明没有接缝、重叠、动画滑移或材质采样偏差。

