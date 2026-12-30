# 同一张混排设定图的复建

先走 [单图建模与分区复核](sheet-studio.md)。本机仅对新流程实际测得、配准完整、脸部为 candidate 或 review 的结果建立 registered/panels/panel-index.json。身体被遮挡时允许复用独立头部的测量。原来的 blocked、review 和证据不足状态照常保留。

以原图路径 $image、首次输出 $first、下一次全新输出 $next 为例。$py 为 anime-sheet 环境解释器，$v 为技能 scripts 目录，$b 为 Blender 可执行文件。两次使用相同的标定身高，示例中的 162 是银羽练习参数。

```powershell
& $py -B "$v\sheet_studio.py" "$image" --layout panels --height-cm 162 --blender "$b" --out "$first"
& $py -B "$v\sheet_studio.py" "$image" --layout panels --height-cm 162 --blender "$b" --out "$next" --reuse-guides "$first"
```

- 复用前核对原图路径与内容、标定身高、两份权重、Python 及主要依赖版本、五官识别包、分图与本地检测脚本。索引绑定本机 Windows 用户。不能通过手工补索引升级旧目录。
- 在内存中核验白名单内的配准 PNG 与量表 JSON，包含坐标映射、身体状态和置信度。核验通过后才写入新目录。不要从旧目录执行脚本、打开旧工程或套用旧图表结论。复建必须重新拟合、保存、重开、渲染四视角和复核。
- 缓存保留首次提取的时间字段。耗时比较看本次 result.json 的 wall_s，另记是否复用。不要以识别阶段节省的秒数冒充整套流程耗时。
- 缓存不匹配时去掉 --reuse-guides，换全新输出目录从原图重新测量。分件注册失败、图被修改、检测器变化或使用另一个 Windows 帐户时均不得回退旧测量。只使用自己在本机生成的缓存。此机制对误修改和混用做检查，不能防御已具备同一用户权限的任意程序。
