# Blender 角色建模 · blender-character-topology

从角色三视图制作可编辑的 Blender 角色，分阶段检查眼神、脸型、连续底模和服饰。技能入口在 [SKILL.md](SKILL.md)。

## 安装到 Codex

在 Windows PowerShell 中执行以下命令。需要先登录具有仓库读取权限的 GitHub 账号。已有同名技能时，先备份本地修改。

```powershell
gh repo clone zyx781/blender-character-topology "$HOME\.codex\skills\blender-character-topology"
```

新开一个 Codex 会话，在对话中使用 `$blender-character-topology`。例如，可以给出三视图并提出以下要求。

> 请用 $blender-character-topology 按这张三视图制作角色。先还原脸型、眼神和嘴角，打开 Blender 给我检查正面与斜面。底模确认以后再做服装，保留原工程。

## 运行与复核

- 建模脚本使用 Blender 自带的 Python。当前制作环境为 Blender 4.5 LTS。
- [单图起形](references/one-sheet.md) 和 [分区复核](references/sheet-studio.md) 说明了外部 Python 环境、HRNet、RTMPose 等依赖。仓库不附带本机虚拟环境或外部识别权重。文档中的本机路径为示例。
- [脸部与神态](references/art-directed-face.md) 说明如何从同机位检查眼睛、脸部轮廓以及斜面。遮挡处需结合其他视图判断。
- [底模检查](references/body-fit.md)、[衣物贴合](references/layer-fit.md) 和 [自由旋转查看](references/character-view.md) 分别对应身体、穿戴和交付环节。

如已将 Blender 添加到 PATH，可在仓库根目录执行后台自检。它会用随附的角色模板测试建模和检查流程。

```powershell
$report = Join-Path $env:TEMP ("blender-skill-" + [guid]::NewGuid() + ".json")
blender --background --factory-startup --disable-autoexec --python-exit-code 3 --python scripts/self_test.py -- --deep --out "$report"
```

## 内容范围

`scripts/` 提供工具脚本，`references/` 存放制作与复核指南，`assets/` 包含示例、模板及其许可说明，`agents/` 存放技能显示配置。请参阅 [随附资源的许可说明](assets/LICENSE.md)。

本仓库保存通用技能及随附示例。具体角色的工程、原始设定图和单独制作的项目脚本留在项目目录中。自动检测结果用于辅助起形，最终外观需要在 Blender 中逐项复核。
