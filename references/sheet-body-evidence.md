# 分件图的袖口与手臂互证

一张混排图配准后，若姿势模型在肩至踝任一关节的原始分数不超过 0.32，detect_sheet_body.py 会在同一轮保存 pose.json 和 body_evidence.json。后者由 sheet_body_evidence.py 生成。它不会改写量表、姿势置信度或遮挡侧手臂。主流程仍按原门槛返回待核查。

## 读数

- 只在原图三个视图直立、共同地面与头顶基本一致时继续。背面被发束与披风干扰时，先在原分辨率用低通抗锯齿，再按原采样比例和镜像复测，记录 back_original_min、back_retest_min、back_retest_raw。原图与复测不是两份独立标注。
- joints 中每个关节的 front_back、three_view_consistency 分别表示正背和三面在模型分数、六轮位置稳定性、关节行与正背半宽上的一致性。侧视只能测前后深度，其他两面无法直接证明该深度可信。
- 适用窄范围是白袖、深色手套、浅色袖口、露出暖色手指的低臂角色。先验证正背两对手与单个侧面可见手的指尖行，再沿侧手中心独立寻找暗亮暗三段袖口。side_cuff.xy 使用配准图像素坐标，front_back_error_px 为袖口中心到正背腕行平均值的绝对误差。support 是颜色阈值与窗口宽度组合的一致次数，不能当作网络分数。
- 用正背平均肘行附近的白袖连续截面估计 sleeve_near_elbow.x。若 conflict 为真，必须检查模型是否把侧肘放到胸前或头发上。袖筒中线不等于骨心，不能自动替换原关节。还原原始图坐标时加上 registration.json 中 side.registered_to_source 的偏移。
- status 为 review 时没有完整的衣物和手指标记。visible_cuff_and_sleeve 表示识别出可见袖口和袖筒，只供检查。错误遮挡、裙摆干扰、姿势不符、同侧双手分离或袖型不合时不得强行放宽阈值。头部起形仍可独立运行。
