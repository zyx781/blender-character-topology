# 从建模到动画的显示档预检

在第一次全库检查、换骨架、重做代理或新增衣物修形后，用 Blender 4.5 LTS 后台运行。脚本只在内存中切换显示档，保留原工程。它校验动作入口、显示档、绑定和修形控制。实际接触和过渡仍要逐段检查。

```powershell
& $blender -b --factory-startup --disable-autoexec -t 2 --python-exit-code 1 -P .\scripts\audit_preview.py -- .\character.blend --profile .\handoff.json --out .\handoff-result.json --strict
```

## 准备 handoff.json

按项目实际名称配置。以下样例有 1 对代理、1 个片段和 1 个排除项。

```json
{
  "rig": "PlayerRig",
  "display": {"pairs":{"Robe":"RobeLight"},"lattices":[]},
  "subdivision_cap":{"Legs":2},
  "expected_clips":1,
  "expected_proxies":1,
  "expect_same_cage":["Robe"],
  "garments":[{"object":"Robe","pin_group":"Belt"}],
  "required_pairs":[["Legs","Robe"],["Robe","Robe"]],
  "checks":{
    "roles":{"legs":["Legs"],"outer":["Robe"]},
    "pairs":[{"inner":"legs","outer":"outer"},{"inner":"outer","outer":"outer","mode":"self"}],
    "exclude":{"Backdrop":"仅作背景"},
    "clips":[{"action":"Sit","name":"坐下","start":1,"end":42}]
  }
}
```

- 先用 [衣物检查](cloth-gate.md) 做盘点。checks 中只用精细档对象名。声明所有可见网格或逐件提供排除理由。roles 和 pairs 决定检测范围，required_pairs 独立列重要对象组合，防止漏掉内外层、护具和自交。明确排除项不属于碰撞结论。
- 无代理可省略 display、expected_proxies、expect_same_cage。只降低细分时写 subdivision_cap，值为预览档启用的细分上限。高低档拓扑相同且依赖逐顶点拷贝时才填 expect_same_cage。display 也可以是包含 pairs 和 lattices 的内嵌 JSON 文本块名。仅支持以隐藏对象、晶格和限制细分切档的方案。
- 默认检查所有角色组的骨骼权重。存在刚性附件时用 skinned 显式列出应当蒙皮的精细档对象。garments 里的衣片始终检查绑定。每个连通片必须兼有固定点和自由点。固定方式沿用 [衣摆交接](dynamic-hem.md)。
- 工作台有内嵌清单时，省略 checks.clips，顶层 catalog 填文本块名或对象。bank 是数组，每行用 name、act、a、z 对应片段名、动作、起始帧和结束帧，有多个槽时填 slot。分段复用同一动作也按片段计数。若清单包含 companions 对象名到形态键动作名的映射，另填 companion_actions 数组指明在哪些骨架动作启用。也可在 checks.clips 的单行中使用 companions 列表，逐项写 object、action、可选 slot。拒绝通配符和重复片段名。
- 驱动器直接引用主骨架的单属性会自动加入控制清单，需额外验证的路径用 rig_properties 数组列出。先查每段是否有控制曲线，再在播放测试中检查实际的入场、淡出、清零与下一段第一帧。存在曲线不保证取值正确。运行时自定义开关和非骨架脚本控制须单独验证。

## 看报告

READY 表示完成预检。REVIEW 表示清单遗漏、跨档控制不一致或需复核的差异。ERROR 表示输入或执行错误。--strict 会让后二者返回非零退出码。对照 catalog 的片段数、action_count 的动作槽数、tiers 的各档对象表和 objects 的绑定与修改器。修形控制点相同的两档按各自 Basis 比较位移，峰值差超过 0.05 毫米记录复查。独立烘焙过的代理允许造型差异，先核对对应动作的最终表面，再决定保留或重做。不同拓扑只比较控制接口，不逐点传递。两档需分别验收，不能用精细档的通过结果覆盖预览档。

跨角色回归使用动作技能的样本生成器，传入新目录。

```powershell
& $blender -b --factory-startup --disable-autoexec -t 2 --python-exit-code 1 -P .\scripts\test_audit_preview.py -- ..\blender-character-animation\scripts\hem_fixtures.py .\preview-tests-new
```

## 同拓扑的修形偏移差异

只在已确认控制点顺序、面索引、局部轴向和修形语义相同，且作品确实需要相同位移时使用 scripts/sync_key_offsets.py。先查报告并比较两档的 Basis，选定经过验收的一档作来源。源和目标各自保留自己的 Basis，迁移的只有显式列出的相对位移。不同拓扑、蒙版键、受保护键或共享目标网格会被拒绝。

```python
# Blender 4.5 LTS 后台副本。source 和 target 是 bpy.types.Object
from sync_key_offsets import sync
# 两个毫米限值由本角色的实测差异和已确认容差给出
plan = sync(source, target, approved_names, limit_mm=delta_limit, rest_limit_mm=basis_limit)
print(plan)
# 人工确认来源、方向和最大改动后才执行写入内存
# sync(source, target, approved_names, limit_mm=delta_limit, rest_limit_mm=basis_limit, apply=True)
```

再次执行预检，并针对该键激活的动作、接缝及相邻服装层检查两档最终衣面，包含半帧。确认衣摆轮廓及接触都符合需要后另存。可用 test_sync_key_offsets.py 验证只读、阈值、拓扑不符和写入前整组检查。
