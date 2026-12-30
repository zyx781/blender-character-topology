# 服装接触、遮盖与内部翻折

配合 [分层贴合](layer-fit.md) 使用。先在独立底模确认肩峰、锁骨端点、后颈、手臂轴与袖口应对齐的位置。正面相同的袖山从侧后方可能相差很大。修后肩时固定正面投影轮廓和袖口接缝，先调前后深度，再在锁骨和三角肌之间分配过渡环线。领章、光丝、金属嵌片、衬里和袖壳分开选择。

## 准备

在独立的 Blender 后台进程读已有工程，先保存角色原件。选择器使用物件名或集合名的 glob 模式。报告写到新路径，预先建好父目录。输入坐标是世界毫米，默认按场景单位 scale_length 乘 1000。先确认朝向、物理尺寸和变形姿势。下列尺寸仅示范参数。

```powershell
blender -b --factory-startup --disable-autoexec actor.blend --python-exit-code 3 -P scripts/audit_garments.py -- --skin-object Skin --cloth-collection 'Wardrobe*' --core-object 'BaseLayer*' --region 'waist:-80,80,-120,120,960,1130' --samples 4 --azimuths 8 --elevations=-20,0,20 --strict --out waist.json
blender -b --factory-startup --disable-autoexec actor.blend --python-exit-code 3 -P scripts/audit_garment_folds.py -- --collection 'Wardrobe*' --out folds.json
blender -b --factory-startup --disable-autoexec actor.blend --python-exit-code 3 -P scripts/audit_garment_folds.py -- --object 'LongHair*' --against-object 'Sleeve*' --pairs-only --strict --out sleeve-check.json
```

## 读结果

- [audit_garments.py](../scripts/audit_garments.py) 分开判断实际三角面接触和采样遮盖。--region 采用 名称:x最小,x最大,y最小,y最大,z最小,z最大。选择必须承担遮盖的内层作为 core，以免外套、发束或小饰片暂时挡住漏洞。没指定区域或 --whole-skin 时只报告几何检查。露肩、开衩等设计区域不要求整片覆盖。省略 --strict 时要主动读取 passed 和实际测试区域。
- [audit_garment_folds.py](../scripts/audit_garment_folds.py) 区分单个连通域内部自交、域间接触、面内折叠与相邻面锐折。--pairs-only 只测两组之间，不证明同组内部没有交叉。--strict 在自交或跨组接触时返回非零，--strict-folds 进一步检查折面及拓扑警告。见到报告中的例外要回到对应物件和三角面查看。
- 发根植入、眼线叠片和扣件嵌合可能有设计接触。按物件、数量和功能列明，保留其余警告。修每个接触之前先检查面法线、接缝厚度和面序。尖端折角需要近照，不能只用一个阈值自动判坏。
- 中性姿势、抬臂、屈肘、扭胯和风吹发束分别检查。只测一帧时在报告中说明范围。换装之后还要回看被衣领或刘海遮住的肤色，隐藏物件时一并移除对应的假阴影。

使用独立空白场景复测 [合成用例](../scripts/test_audit_garments.py)。

```powershell
blender -b --factory-startup --disable-autoexec --python-exit-code 3 -P scripts/test_audit_garments.py -- --out garment-fixtures.json
```
