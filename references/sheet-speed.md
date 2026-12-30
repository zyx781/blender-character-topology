# 单图建模加速

同一张三视图反复调脸时，第一次用 --fast，以后用 --reuse-guides 指向第一次的完整输出目录。默认入口仍可使用独立的 Blender 进程。两种加速方式均保留原有的测量可用性判断、保存与重开核验、原设置下的多角度渲染和视口检查。不能把耗时改善解释为相似度改善。

```powershell
# $py 为本机 anime-sheet 环境，$v 为本技能 scripts，$b 为 Blender 程序路径。
& $py -B "$v\one_sheet.py" "$image" --blender "$b" --fast --out "$first"
& $py -B "$v\one_sheet.py" "$image" --blender "$b" --reuse-guides "$first" --out "$next"
```

- 每次指定新的输出目录。--fast 在独立后台 Blender 进程内依次执行底模、面部、视口适配及重开步骤。底模和脸部各自保存和重载，再重新读取带界面的脸部工程及全身工程。若要排查个别阶段，查看 study/session.log 或去掉加速选项，换新目录运行常规流程。build_sheet_study.py 也接受 --fast，可与 --face 人工量表或 --model 自动定位配合。
- --reuse-guides 自动启用 --fast，只复用自己在本机生成、带 guide-index.json 的成功测量。检测脚本、本地识别包源码、解释器和主要依赖版本、两份权重、原图内容和文件名主体、名义身高、测量 JSON 和 summary.json 均参与检查。改图、修改过量表或更新识别逻辑后重新运行 --fast。手调量表走 build_sheet_study.py --marks 和 --face。不得手改索引，也不应载入来源不明的目录。
- 复测重新生成测量页，使用校正后的中线，跳过重复的身体和五官识别，不复用旧 Blender 模型、渲染图或验收结果。summary.json 的 guides_reused 区分两种来源。复用时 automatic 为 false，表示本次没有执行五官网络。diagnostics.json 的 elapsed 为第一次识别耗时，本次用 summary.json 的 total_s，报告时注明输入图尺寸、硬件、是否复用。另计原图准备、人工复检和额外独立验收。
- 不同机器和 GPU 的速度会有差异。回归时用相同原图、参数和软件版本分别运行常规与加速路径，重新打开 body、face、full 三份工程核对细分坐标、眼部曲线及可见测量结果。压缩后的 .blend 文件摘要可能不同。
