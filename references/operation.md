# 运行与验证

## 选用入口

- 本技能可独立建模与验收。旁边另有 blender-character-animation 时，打包脚本可为 Blender 插件保留原有动捕面板。动画操作使用独立动画技能。

- 本机工作台入口为 `python -B scripts/local_studio.py --output-root "我的人物"`。使用同时具有 Tk、NumPy 与 bpy 的桌面 Python。工作台通过独立进程调用建模引擎。使用模板，或先在本地标注页点 25 个点，保存 JSON 后载入原图与标注。同名 PNG 可以自动匹配。左侧永远显示原始参考图。右侧参数在点击“生成并检查人物”时生效。初次输出是静态造型。新任务生成带时间的新目录，原件保留。
- Blender 桌面端安装 `CharacterTopology-Blender.zip`。在偏好设置的插件页使用从磁盘安装，启用后在 3D 视图按 N 进入“人物建模”。以对象模式使用。新人物出现在 3D 游标位置，保留场景物体和相机。新建的集合与现有物件可能空间重合，需要先把游标移到空处。调节后点“应用到选中人物”。切换人物先读参数。重选模板或切换握剑时新建人物。手工改动原始顶点、添加形态键、共享网格或单独变换子物体后会拒绝重算。材料节点、绑定与其他自定义编辑请先存副本。
- 侧栏“按新三视图起稿”可打开本地标注页，指定 JSON 和原始 PNG 后新建比例底稿，沿用当前模板的造型细节。点“正面”“侧面”“背面”显示相应底图并对齐工作视口。也可以用数字键盘 1、3、Ctrl 加 1。显示原稿会打开视口叠加项。手臂布线按钮可临时隐藏护腕与武器。完成检查后再按一次还原显示，然后再修改形体。报告在 Blender 文本编辑器中。自带的两个正身人物自动检查中线与前倾。检查独立 HM08 网格时可以勾选“对称正身”。
- 打包使用 `python -B scripts/package_addon.py --out "release"`。生成可导入 Blender 的 ZIP 和建模技能 ZIP。若同级有动画技能，插件自动包含动作工具，并另外打包独立的动画技能 ZIP。插件与建模技能使用相同的建模模块。插件包含标注页、数据与操作面板，建模技能另含命令行、工作台、摄影和网页导出。请勿混装。

## 命令行

以下命令相对技能根目录运行。使用含 bpy 的 Python。若只装了 Blender 桌面版，后台命令写为第二种形式。文件名应为新的 .blend，预览和叠图目录必须独立且为空。避免在其他应用里打开工程时覆盖文件。

```powershell
python -B scripts/create_character.py --preset runner --strict --deep --out "A/行者.blend" --web --proof "A/对稿" --previews "A/视图" --views all
blender --background --factory-startup --python-exit-code 1 --python scripts/create_character.py -- --preset guard --strict --deep --out "B/剑卫.blend" --proof "B/对稿" --web
python -B scripts/create_character.py --preset guard --sword --height 180 --bend 12 --left-bend 5 --hair-color 282C45 --out "C/持剑.blend" --previews "C/视图" --views hero,arm,grip,palm,dorsal,clay,wire --deep --strict --web
python -B scripts/create_character.py --preset runner --sheet "原稿/新人物.json" --sheet-png "原稿/设定.png" --out "D/新稿.blend" --proof "D/对稿" --strict --deep --web
```

- `--settings` 可读取设置 JSON 或历史报告。始终保留新稿的 JSON 与 PNG，再现新稿时仍需 `--sheet`。命令行同名参数覆盖已有设置。基础身材、脸型、姿势 12 项参数与 6 组配色见 `scripts/model_spec.py`。使用 `--help` 查看范围。持剑仅用于剑卫派生版，转头、屈肘增量与展臂角度以度计。身高以厘米计。恢复正身需清除持剑及上述姿态偏移。头身和手腕等造型偏移也要归零或还原倍率才能输出原始对稿。
- `--strict` 在检查有问题时保留新工程及报告并停止后续导出。`--deep` 增查无细分与渲染细分，不代表测试过其他帧。`--web` 输出带共享顶点的 GLB、内嵌相同 GLB 的 HTML 预览和 .export.json 复核。可叠加 `--bake` 以本地 moderngl 尝试计算接触暗部。失败回退到基础光照，查看控制台。网页需要支持 WebGL 2 和 gzip 解压的浏览器。
- `--proof` 按源图分辨率渲染透明的正、侧、背面，导出单文件对照页与 proof.json。源图高度上限 4096 像素。既有对稿页可以离线使用。1、2、3 切换原画、叠图、模型，G 切换结构线。`--previews` 保存全身、五官、手掌和布线等视图。`--compute cpu` 强制 Cycles 使用 CPU。后台渲染仅在新文件保存后改材质用于检查。

## 旧工程和检查脚本

```powershell
python -B scripts/audit_skin.py "A/行者.blend" --skin "Skin" --hm08 --strict --out "A/皮肤.json"
python -B scripts/audit_pose.py "A/行者.blend" --skin Skin --upright --lean --strict --out "A/正身.json"
python -B scripts/audit_pose.py "C/持剑.blend" --standing --lean --prop "02.*" --clothes "(10|11|12|13|14|15|16).*" --grip R --strict --out "C/接触.json"
python -B scripts/audit_pose.py "B/剑卫.blend" --pole elbow.R=0,1,0 --out "B/右肘.json"
python -B scripts/self_test.py --deep --out "verify/regression.json"
```

`audit_skin.py` 的 `--skin` 是完整匹配网格对象名称的正则表达式。请列出并复核 untested_mesh_objects。整个角色只应选中一张完整皮肤，不能漏选断开的身体部分。独立手部练习可允许 `--loops 1`，必须目检唯一边界在腕口。五档 `--test-curls` 仅适用于具有 Curl.R 与 Curl.L 键的连续雕刻底网。其他模型按 `--frame` 逐帧复核。

`audit_pose.py` 的 `--skin` 是一个准确的 HM08 物体名，默认 Skin。道具和服饰按名称或直接集合名完整匹配正则，示例编号只适用于本工具对应的模板，其他工程先枚举。子项应与施工范围一致。手和刀的接触阈值 `--contact-mm` 默认为 2。只指定 `--pole` 则只检查明确声明的链。不得把方向假设错误的测试算作反向关节。

`check_export.py` 是本工具专用的 GLB 检查，可在同名 .blend、.html 和 .glb 齐全且无 .export.json 时单独重跑。检查顶点、逐面环序、边配对和连通性。通用的外部 glTF 工程应使用对应导出器的验证方法。

## 最小验收

只在隔离后台运行 self_test.py。它加载两个正身模板、一个持剑版和一个交叉标注底稿。检查正身对称和绑定原稿，注入前倾、侧倾、反肘和冲突标注，确保能检出。然后重算参数、验证复原与保护手工顶点的行为。插件更改后还需验证从真实安装包注册、撤销操作、视图切换和重新载入。每次发布均应查看实际图像和网页，不能只检查退出码。

