# 离线数据来源

[MakeHuman Community · MPFB](https://github.com/makehumancommunity/mpfb2/tree/30c159e4632ce72a6c0c6ec9650987cf432608cc/src/mpfb/data) ，固定版本 `30c159e4632ce72a6c0c6ec9650987cf432608cc`。

assets/hm08.zip 保留上游的 base.obj、basemesh_vertex_groups.json、rig.default.json 和 weights.default.json 文件。原 OBJ 头保留 Data Collection AB、Joel Palmius 及 Jonas Hauquier 的署名。[上游许可 C 节](https://github.com/makehumancommunity/mpfb2/blob/30c159e4632ce72a6c0c6ec9650987cf432608cc/LICENSE.md) 将基础网格、绑定和网格数据列为 CC0 1.0 资产。随附 [许可说明](../assets/LICENSE.md) 和 [CC0 全文](../assets/LICENSE.ASSETS.md)。包内不含上游插件程序。

建模从原始 body 面组读取顶点 0 到 13379，按 (x, -z, y) × 0.1 转为 Blender 米制。其他顶点只用于从关节标记计算旋转中心。原始权重用于按关节旋转计算手部测试形态。场景不生成辅助几何、独立手指或额外皮肤。

## 本地制作的资产

- 两张原创角色设定图使用内置图像生成工具绘制，提示词保留在 assets/turnarounds 下的同名 txt。行者根据正背方向校正了左右腕带。图上水平线与侧背轮廓先人工复核，再记录关节、身材和服装尺寸。JSON 的 SHA-256 对应未改动的 PNG。
- assets/characters 下两套正身与剑卫持剑派生是离线制作的 Blender 集合。身体从已有的连续 HM08 练习网格重新塑形。按标注调整中心轴、四肢关节、头部轮廓和手型，持剑派生沿用已塑好的手指与握柄空间关系。两套服装、五官细节、发型、配色和配饰由本地制作。面部轮廓线、虹膜、头发、衣物、鞋和道具可独立编辑。未使用外部展示站点的模型文件。
- 参考图以原始 PNG 嵌入模型，视口可切换。角色生成器使用已经做好的连续模板，按设定或新标注形变。默认模板是静态造型，未提供动作骨架。上游基础数据的许可说明只针对相应上游文件。
- assets/viewer.html、assets/overlay.html、assets/mark.html 以及人物工具脚本在本地制作。预览包保留 GLB 皮肤的共享顶点。网页光照与 Cycles 渲染有差异。
