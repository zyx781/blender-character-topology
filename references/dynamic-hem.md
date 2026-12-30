# 动态衣摆的建模交接

适用 Blender 4.5 LTS。用于已有骨架的开襟、长外套、半裙和叠穿下摆。没有骨架时先按 [静态衣物检查](cloth-gate.md) 建好分层以及中立姿态的间隙。不要为了跑脚本拼接身体、强行切开连续网格或改骨名。

## 先排除版型和权重问题

1. 保留原工程，在副本检查中立、屈髋、收膝、交叉步与坐姿。先看身体与裤腿，再看裤腿与外摆、外摆与靴筒，最后看叠层和自身。衣摆挡住膝盖时，确认裤子下没有露肤。身体穿裤腿先处理版型、膝弯权重或动作过折，避免只把外摆撑大。
2. 把要跟随的连续主衣片放在 garments 首项，后续项用于与它贴近的装饰片。每个独立连通片必须有固定点和自由点。腰线顶点组满权固定，向下平滑减到 0。无顶点组时仅水平腰线可用 pin_above_mm，按原始网格的世界 Z 毫米计，二选一。斜腰、偏置、分片优先用组。若衣片焊在身体上，先手工设置局部控制或形态键，不把整个人作为主衣摆。
3. 在中立姿态记录工程的骨盆、大腿、必要的小腿骨和相邻实体。检查场景单位和对象变换。colliders 选局部裤腿与护胫等对象，躯干和手可只列入验收表，避免它们干扰截面估算。全身单一碰撞物、宽松裤、偏心骨、高跟靴需要人工复核各截面。

## 可复制的最小输入

将以下配置保存为 design.json，替换为本工程的名称和范围。数值只用于演示。两腿次序保持一致，单个引导骨也可工作。

```json
{
 "rig":"Atlas","pelvis":"Pelvis","action":"Step","start":1,"end":35,
 "legs":[{"bone":"Lift.L"},{"bone":"Lift.R"}],
 "colliders":["Thigh.L","Thigh.R"],
 "garments":[{"object":"Coat","pin_group":"seam"}],
 "rest_frames":[1,2,3,33,34,35],
 "clearance_mm":8,"max_displacement_mm":95,"edge_limit":1.5
}
```

在本技能目录运行 PowerShell，输出文件须为新路径。

```powershell
& $blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P .\scripts\hem_prepare.py -- .\source.blend --profile .\design.json --out .\structure.json --plan .\plan.json
```

structure.json 按衣片给出连通块、固定点、修改器，按骨给出长度与采样数。脚本取原始碰撞网格顶点，用最近骨轴分组，在骨头至骨尾的五个截面估计径向距离第 88 百分位。它不会自动包含细分、厚度、极端姿势下的突起。样本稀疏时需实测。用骨的 radius_mm 数组显式覆盖，至少两个正数，头尾之间等距插值。小腿等附加骨写入 extra_bones，格式同 legs。

READY 只表示准备完成。复核最大横截面、最窄部位和衣片间距后，交付 plan.json、原始工程与 checks.json 给动画技能。checks.json 按静态检查的 roles 和 pairs 格式，声明所有衣片自身、衣片两两之间、每个碰撞物与每片衣物。给每个衣片单独建角色分组。把靴筒、护膝、身体等实际扫过的网格加入检查。只有列入检查的部分才有结论。

