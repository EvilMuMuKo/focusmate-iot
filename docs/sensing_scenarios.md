# FocusMate 传感器使用场景、前沿技术与数学模型研究

日期：2026-12-22  
状态：研究/设计基线；不是医疗、工业安全或生命救助认证结论。三个已落地候选的实现档案见 `docs/candidates/`。

## 0. 核心结论

这块 `iot-dev` 节点最有价值的产品定位不是“测人体姿态角”，而是：

> **一个低成本、隐私友好的非接触空间感知节点：用超声距离时间序列感知人体/物体的存在、接近、远离、穿越、微运动和周期性动作；用 IMU 感知传感器自身安装姿态，完成波束方向校正、安装自检、移位/碰撞检测和多传感器坐标统一。**

必须先把语义边界钉死：

- 超声波测距测到的是**波束内最近有效反射面**的距离，不是人体骨架，也不是某个固定关节。
- 单点超声是一维投影观测。它能推断 presence、距离趋势、穿越事件、运动强度和某些周期动作，但不能唯一恢复三维人体姿态。
- IMU 的 roll/pitch/yaw 是**传感器板自身姿态**，不是人体躯干角。它的正确用途是安装姿态补偿、设备移位检测、波束坐标变换和平台稳定化。
- 若产品目标是精确坐姿角、睡姿分类、跌倒确认、呼吸/心率或骨架级动作识别，单点超声物理上不足；前沿方案通常是多超声阵列、毫米波雷达点云、RGB-D/视觉或可穿戴 IMU。单点超声仍可作为低成本触发层、隐私保护层和 presence 层。

因此，“发挥到极致”不是假装它能做不可能的事，而是把它在以下四层做到极致：

1. **测量层**：温度/湿度补偿声速、离群值剔除、安装角补偿、噪声协方差估计。
2. **状态层**：距离/速度/加速度状态估计，presence/absence/transition 概率状态估计。
3. **行为层**：用 HMM/HSMM/BOCPD/CWT/ROCKET 从时间序列识别久坐、离开、穿越、重复动作和异常。
4. **决策层**：用不确定性、风险代价和规则约束控制告警，而不是简单阈值轰炸。

## 1. 传感器功能利用矩阵

| 硬件能力 | 可直接测什么 | 不能单独测什么 | 算法杠杆 | 主要场景 |
| --- | --- | --- | --- | --- |
| 超声距离 `distance` | 波束内最近反射面距离、接近/远离、穿越、遮挡、周期性径向运动 | 人体三维骨架、横向位置、精确关节角、多目标身份 | 鲁棒滤波、变点检测、HMM/HSMM、CWT、DTW、ROCKET、TTC/CBF | S01–S15 |
| IMU 欧拉角/加速度/陀螺仪 | 传感器板自身姿态、安装倾斜、震动、碰撞、移位、所附着家具/设备姿态 | 未佩戴时的人体姿态；无加速度计积分长期稳定位移 | quaternion AHRS、安装漂移检测、坐标变换、平台稳定化、刚体运动约束 | S01–S17 |
| 温湿度/气压 | 声速补偿上下文、室内舒适度、环境漂移 | 空气质量全量评估、医学呼吸状态 | measurement compensation、contextual anomaly、舒适控制 | S01、S05、S07、S13 |
| 按键/LED/蜂鸣器 | 本地交互、反馈、告警、用户确认 | 复杂语音/视觉交互 | human-in-the-loop 标注、告警闭环、A/B 测试 | 所有场景 |
| MQTT/云连接 | 远程遥测、fleet 数据、设备管理 | 隐私无风险的数据收集（仍需治理） | 跨设备统计、个性化模型、模型版本管理、边缘/云协同 | 所有场景 |

这张表也暴露一个重要机会：**IMU 不必只用于桌面安装自检。若把节点刚性附着在床靠背、椅背、升降桌、机器人或实验性可穿戴位置上，IMU 就能直接测量“被附着物”的姿态；超声再提供外部距离约束。** 这才是把姿态功能发挥到极致的正确方式。

## 2. 需求普遍性证据

这些是宏观需求证据，不等于已经验证过的商业市场规模：

- **久坐与运动不足**：WHO 2024 年报告估计 2022 年全球约 31% 成人、约 18 亿人未达到建议身体活动水平；久坐干预和微休息提醒具有普遍需求。来源：[WHO 2024](https://www.who.int/news/item/26-06-2024-nearly-1-8-billion-adults-at-risk-of-disease-from-not-doing-enough-physical-activity)，[Lancet Global Health 2024](https://doi.org/10.1016/S2214-109X(24)00150-5)。
- **跌倒与居家照护**：WHO 估计 2023 年全球约 84.2 万人死于跌倒，跌倒是第二大非故意伤害死亡原因，老年人占比最高。卧室、卫生间等隐私敏感空间尤其需要非视觉传感。来源：[WHO Falls fact sheet](https://www.who.int/news-room/fact-sheets/detail/falls)。
- **康复需求**：WHO 估计全球约 24 亿人可能从康复服务中受益，居家依从性监测是长期需求。来源：[WHO Rehabilitation](https://www.who.int/news-room/fact-sheets/detail/rehabilitation)。
- **建筑能耗**：IEA 估计建筑约占全球最终能源需求 30%；占用感知可驱动照明/HVAC 节能。实测研究中占用控制 HVAC 周均节能约 17–24%，但静止/睡眠 occupant false negative 是主要风险。来源：[IEA buildings](https://www.iea.org/reports/energy-efficiency-2025/buildings)，[Applied Energy 2021](https://doi.org/10.1016/j.apenergy.2021.117987)，[Energy and Buildings 2024](https://doi.org/10.1016/j.enbuild.2024.115161)。
- **居家办公/混合办公**：远程和混合办公使桌面人体工学、久坐、屏幕距离和居家环境质量成为长期问题；已有调查把居家办公环境和健康/生产力关联起来。示例来源：[Teleworking cross-sectional study 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11264928/)。

## 3. 前沿研究基线：别人已经证明什么、还没解决什么

### 2.1 超声人体感知的已验证能力

| 方向 | 代表证据 | 对本项目的启示 |
| --- | --- | --- |
| 办公活动识别 | 4 个 first-reflection 超声传感器可区分静坐、打字、书写、站立；受控实验中 sedentary activities 平均准确率超过 85%，全体活动超过 80%。[EMBC 2017](https://doi.org/10.1109/embc.2017.8037844) | 当前单点版本可做 presence/接近/活动强度；细分打字/书写通常需要阵列或更强几何约束。 |
| 单点顶视活动强度 | 单个 ceiling-mounted ToF 超声传感器的一维距离序列，经连续小波变换和功率特征，可区分不同生理强度活动；静止与极静态文书活动仍难区分。[MetroLivEnv 2026](https://doi.org/10.1109/metrolivenv70468.2026.11659870) | 单点超声的合理目标首先是“强度/存在感/异常”，不是细粒度动作标签。 |
| 床上活动监测 | first-reflection 超声可检测睡眠中的床上活动，与腕部加速度计/床旁手机估计有显著相关。[EMBC 2016](https://doi.org/10.1109/embc.2016.7591832) | 床上 gross movement/restlessness 是可行场景；不能自动推出睡眠分期或呼吸疾病诊断。 |
| 离床前行为 | 超声振荡传感器 + 气压床垫可识别无人、静卧、移动，并在临床样本上提前检测离床前行为。[IEICE 2010 PDF](https://www.jstage.jst.go.jp/article/transinf/E93.D/3/E93.D_3_542/_pdf) | 离床预警是真实需求；但高可靠系统通常需要床体压力/阵列/多模态冗余。 |
| 门口人数/方向 | Doorjamb 用 doorway 上方超声测高和穿越序列做房间级 tracking，3000+ 次实验平均约 90% 房间级准确率。[SenSys 2012](https://doi.org/10.1145/2426656.2426687)；2022 年单超声接收器入口方向分类可报告很高准确率，但硬件/信号链不同。[ICPR 2022](https://www.computer.org/csdl/proceedings-article/icpr/2022/09955643/1IHpYn8W5na) | 门口穿越计数是很适合超声的普遍场景；方向识别依赖安装几何与信号形态，不能只靠一个瞬时距离阈值。 |
| 居家康复 | 线性 first-reflection 超声阵列可区分上肢运动平面、范围和速度，五类平均准确率超过 91%。[EMBC 2017](https://doi.org/10.1109/embc.2017.8036958) | 康复依从性是强场景；单板可做一维重复动作计数和幅度估计，多维质量评估需阵列。 |
| 超声传感误差 | 超声测距误差受温度、湿度、目标角度、波束宽度、反射材质、多径影响；角度补偿可显著降低误差。综述：[Review of Ultrasonic Ranging Methods 2022](https://pmc.ncbi.nlm.nih.gov/articles/PMC9025471/) | 必须把声速补偿、安装角和波束几何写进模型，而不是把 `distance` 当作理想直线尺。 |

### 2.2 当前更前沿但不应混淆的技术

- **毫米波雷达**：在跌倒检测、姿态估计、呼吸/心率方面远强于单点超声，因为可获得 range-Doppler-angle、点云和微多普勒。2024 年综述显示 CNN/RNN 与 range-Doppler/point-cloud 方法已是主流。[Radar-Based Fall Detection Survey 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11507471/)，[Radar point cloud healthcare review 2024](https://doi.org/10.1109/jsen.2024.3452110)。
- **视觉/RGB-D 骨架**：姿态精度最高之一，但隐私、光照、算力、部署接受度差。
- **可穿戴 IMU**：姿态估计直接，但需要佩戴、充电、依从性；不适合“无感监护”。
- **多超声阵列/主动 sonar**：成本低于毫米波且隐私友好，是这块板最自然的升级方向；阵列能解决一部分角度模糊和多目标问题。

结论：**单点超声最适合做隐私友好的低维行为状态估计；毫米波/阵列/视觉才适合骨架级姿态。** 产品架构上可把单点超声作为低成本感知基座，把毫米波作为高配升级。

## 4. 传感器数学基础

### 3.1 声速、飞行时间与距离

若固件返回的是飞行时间 `tau`，理想距离为：

```text
d = c(T, RH, p) * tau / 2
```

干燥空气的一阶近似：

```text
c ≈ 331.45 + 0.607 Tc   [m/s]
```

更完整的模型把温度、相对湿度、气压和 CO2 浓度都作为输入；在普通室内，温度是一阶主导项，湿度是次要修正，气压短期变化通常更小。由于这块板同时有 AHT30/BMP280，应该做两件事：

1. 先确认固件是否已经内部补偿温度，避免重复补偿；
2. 若固件只给固定声速换算距离，在网关层记录温度/湿度并计算 corrected distance。

工程上可把测量写成：

```text
z_t = h(x_t, q_t, env_t) + v_t + b_t
```

- `z_t`：原始距离观测；
- `x_t`：目标/人体反射面状态；
- `q_t`：传感器板姿态四元数；
- `env_t`：温湿度/气压；
- `v_t`：常规噪声；
- `b_t`：多径、遮挡、错误首反射、软材料吸收等偏差或离群项。

### 3.2 波束锥几何与“最近反射面”模型

超声不是激光线。发射能量近似一个带主瓣/旁瓣的锥形波束。若波束半角为 `theta/2`，一次读数通常意味着：

```text
在锥形区域内存在某个有效反射面，其沿波束坐标的最短可检测距离约为 z。
```

因此读数带来的不是点 `p`，而是一个距离壳/扇形区域约束。若传感器坐标系波束轴为 `b_s`，世界坐标方向为：

```text
b_w = R(q_t) b_s
```

其中 `R(q_t)` 是 IMU 姿态旋转矩阵。若传感器俯仰角为 `phi`，只有在“目标面近似垂直于波束轴”时，才可粗略把斜距换算成垂向/水平分量：

```text
d_vertical ≈ z cos(phi)
d_horizontal ≈ z sin(phi)
```

人体不是规则平面，这两个公式只能用于安装标定和一阶几何解释，不能当作人体骨架测量。

### 3.3 IMU 姿态估计与安装漂移

IMU 的正确状态变量是传感器板姿态，不是人体姿态。可用四元数 `q` 表示方向，避免欧拉角万向锁。低成本 MEMS 常用：

- Madgwick gradient-descent filter；
- Mahony complementary filter；
- EKF/UKF 姿态滤波。

Madgwick 论文报告静态 RMS 误差低于约 0.8°、动态低于约 1.7°（具体取决于硬件与实验条件），适合低算力嵌入式。[Madgwick 2011](https://doi.org/10.1109/icorr.2011.5975346)。

在本产品中，IMU 至少有五个高价值用途：

1. 把波束轴从传感器坐标变换到房间/桌面坐标；
2. 自动检测安装倾斜是否超出场景可用范围；
3. 判断传感器被撞动、挪动、掉落或被遮挡后的重新标定；
4. 如果装在机器人/移动平台/升降桌上，进行平台姿态补偿；
5. 在多节点系统中统一坐标系，避免每个节点的 distance 语义不一致。

### 3.4 噪声混合模型与鲁棒滤波

超声读数常出现尖峰、丢回声、多径和前景遮挡。单一高斯噪声不够，建议用混合模型：

```text
v_t ~ (1 - epsilon) N(0, sigma^2) + epsilon U(outlier_range)
```

或者 Student-t 重尾分布。工程管线：

1. **Hampel/median filter** 去除孤立尖峰；
2. **innovation gating**：若 `|z_t - z_pred|` 超过 `k sqrt(S_t)`，把该读数降级或暂不入滤波；
3. **constant-velocity Kalman filter** 估计距离和径向速度：

```text
x_t = [r_t, dr_t]^T
x_t = F x_{t-1} + w_t,   F = [[1, dt], [0, 1]]
z_t = H x_t + v_t,       H = [1, 0]
```

4. 对穿越/坐下/跌倒式突变，纯 Kalman 会滞后；应并行运行 BOCPD/CUSUM，把“状态突变”作为显式事件。

### 3.5 行为状态：HMM 与 HSMM

presence、在床、静坐、穿越等状态有持续时间结构，不能只逐帧分类。设隐状态：

```text
s_t ∈ {absent, present_static, present_active, approaching, leaving, transition}
```

观测特征：

```text
y_t = [z_med, dr, rms_delta, spectral_power, valid_ratio, mount_tilt]
```

HMM 使用转移矩阵 `A` 和发射概率 `p(y_t|s_t)`；但普通 HMM 的状态持续时间隐含几何分布，和“久坐 45 分钟”“睡觉数小时”不符。更合适的是 HSMM，显式建模持续时间：

```text
p(d | s = sit)  ~  long-tail / lognormal / gamma
p(d | s = crossing) ~ short duration
```

D-HSMM 已被用于 occupancy pattern detection，并报告优于传统 HMM/HSMM。[D-HSMM 2016](https://doi.org/10.1109/ntms.2016.7792429)。

### 3.6 变点检测：CUSUM 与 BOCPD

“坐下、站起、离床、穿越门口、跌倒后静止”本质上是生成分布突变。可并行使用：

- **CUSUM**：简单、低算力，适合 MCU/边缘；
- **BOCPD**：在线递推当前 run length 后验 `p(r_t | y_1:t)`，能输出概率而非硬阈值。[Adams & MacKay 2007](https://arxiv.org/abs/0710.3742)。

推荐策略：MCU/网关上先跑 CUSUM/规则门控，云端或本地 Python 跑 BOCPD 做高置信事件分割。

### 3.7 时间序列分类与自监督学习

当有足够标注数据后，可把窗口序列映射到行为类别：

```text
w_i = [z_{t-W+1}, ..., z_t, dr_..., tilt_...]
label_i ∈ {sit, stand, leave, cross, exercise, writing, typing, ...}
```

轻量优先级：

1. 手工特征 + logistic/ridge/SVM；
2. DTW/template matching，适合动作模板少、样本少；
3. ROCKET/MINIROCKET + ridge classifier，计算成本低且小数据表现强；ROCKET 论文显示在 UCR benchmark 上以很低计算成本达到强基线。[ROCKET 2020](https://doi.org/10.1007/s10618-020-00701-z)；
4. InceptionTime/小型 CNN，数据更多时使用；
5. TS2Vec 等自监督表示，适合标注稀缺场景。[TS2Vec AAAI 2022](https://arxiv.org/abs/2106.10466)。

关键验证必须用 **leave-one-subject-out / leave-one-environment-out**，否则模型可能只是记住房间背景。

### 3.8 异常检测与告警置信度

安全/照护产品最怕 false alarm 和 missed alarm。建议把异常定义为：

```text
score_t = negative_log_likelihood(y_t | normal_behavior_model)
```

再用 conformal calibration 把分数转成经验 p-value 或置信区间，从而控制长期误报率。2024 年 conformal anomaly detection 已能在 CPS/time-series 场景给出有限样本 false-alarm 界限。[CODiT 2024](https://dl.acm.org/doi/10.1145/3648005)，[Cross-conformal anomaly detection 2024](https://arxiv.org/html/2402.16388v2)。

告警决策不应只比较分数和阈值，而应最小化期望代价：

```text
action = argmin_a E[cost(a, true_state) | observations]
```

例如：

- 误报吵醒用户：代价高；
- 漏报离床：代价更高；
- 仅是久坐提醒：可以延迟、低强度提示。

### 3.9 接近风险与控制

若 `r` 是目标距离，`dr < 0` 表示接近，则时间到接触可近似为：

```text
TTC = r / max(-dr, epsilon)
```

对于人机共域安全，不能只靠瞬时距离，应估计速度分布和不确定性。更严格的形式是 control barrier function：

```text
h(x) = r - r_min >= 0
要求：dh/dt + alpha(h) >= 0
```

在人位置不确定时可用 chance-constrained / risk-tunable CBF，把“以至少 `1-epsilon` 概率满足安全距离”作为约束。前沿参考：[Safe Human–Robot Collaboration With Risk Tunable CBF 2025](https://doi.org/10.1109/tmech.2025.3572047)。

当前单点超声只能做辅助预警，不能作为认证安全链条的唯一传感器。

## 5. 场景组合总览

符号：

- **A**：当前单板可直接做 MVP；
- **B**：单板可做，但强依赖安装几何、标定和数据验证；
- **C**：需要多节点/阵列/额外传感器或新硬件才能可靠。

| ID | 场景 | 普遍需求 | 单板可行性 | 核心算法 | 产品价值 |
| --- | --- | --- | --- | --- | --- |
| S01 | 桌面专注/坐姿风险 copilot | 高 | A | robust KF + HSMM + BOCPD | FocusMate 主场景，隐私友好 |
| S02 | 儿童屏幕距离与学习护眼 | 高 | A/B | hierarchical personalization + exposure dose | 家庭刚需，易形成闭环提醒 |
| S03 | 久坐与微休息教练 | 高 | A | HSMM duration model + hazard model | 与 WHO 久坐问题直接对应 |
| S04 | 在床/离床预警 | 高 | B | HSMM + BOCPD + sequence model | 照护价值大，但需冗余验证 |
| S05 | 睡眠 gross movement/restlessness | 中高 | B | CWT + spectral power + actigraphy comparison | 非接触睡眠趋势，不做医疗诊断 |
| S06 | 卫生间/卧室隐私安全异常 | 高 | B/C | conformal anomaly + no-motion timer | 隐私优势明显；跌倒确认需毫米波/阵列 |
| S07 | occupancy-driven HVAC/lighting | 高 | A/B | Bayesian occupancy + MPC cost control | 节能价值清晰，适合 B 端/家庭 |
| S08 | 门口穿越计数/房间级 tracking | 高 | B | height profile + point process + room graph HMM | 低成本人流/居家位置估计 |
| S09 | 居家上肢康复依从性 | 高 | B | rep segmentation + DTW/ROCKET + range/speed features | 非视觉、低依从性负担 |
| S10 | 健身/坐站训练计数 | 中高 | B | autocorrelation + peak detection + CWT | 低成本动作计数，不评估关节角 |
| S11 | 无接触手势/近距离交互 | 中 | A/B | radial motion HMM + DTW | 卫生、无障碍、嵌入式交互 |
| S12 | 人机接近预警/协作安全辅助 | 高 | B/C | robust velocity + TTC + chance-CBF | 工业价值高，但不能单独认证 |
| S13 | 物体/空间占用、仓储/垃圾箱/货架 | 高 | A | background subtraction + change detection + occupancy grid | 非人类但极普遍，最稳定商业化场景之一 |
| S14 | 安装自检、移位/遮挡/ tamper detection | 高 | A | IMU quaternion + baseline map + drift detection | 所有场景的可靠性底座 |
| S15 | 多节点区域定位/空间行为理解 | 高 | C | multilateration + occupancy grid + distributed fusion | 同一硬件规模化后的自然升级 |
| S16 | 姿态感知家具/病床/升降桌 | 高 | B | quaternion tilt + occupancy conditional state machine | 把 IMU 从“自检”升级为产品感知维度 |
| S17 | 可穿戴/可附着超声-IMU 运动节点 | 中高 | C | rigid-body kinematics + range constraints + EKF/factor graph | 实验性最大化利用两类传感，但需重新封装与供电 |

## 6. 场景详案

### S01. 桌面专注/坐姿风险 copilot

**普遍需求**：学生、远程办公、知识工作者长时间面对屏幕；需要 presence、久坐、过近、趴桌风险提醒，但不愿意被摄像头监控。

**安装几何**：固定在显示器下沿/桌面边缘，距胸肩/头部目标约 40–90 cm，波束尽量正对 torso-center，避免键盘、水杯、书架进入主瓣。

**可观测信号**：

- `z_t`：最近反射距离；
- `dr_t`：接近/远离速度；
- `rms_delta(W)`：窗口内位移 RMS，代表运动强度；
- `valid_ratio(W)`：有效回声比例；
- `mount_tilt`：安装姿态漂移；
- 温湿度/气压：补偿与舒适度上下文。

**数学机制**：

1. Hampel + robust Kalman 估计 `r, dr`；
2. HSMM 状态：`absent / seated_static / seated_active / leaning_close / leaving`；
3. BOCPD 检测坐下、离开、突然凑近；
4. focus score 只能定义为**行为代理分数**，例如：

```text
focus_proxy = w1 P(present) + w2 stable_posture + w3 non_sedentary_break_compliance - w4 close_exposure
```

不能说它测量真实认知专注。

**告警机制**：用代价模型分层：瞬时过近只记录，持续 `T_close` 才轻提醒；长时间静态才休息提醒；传感器移位只提示校准，不误报人体异常。

**验证指标**：presence event F1、away detection latency、每小时误报数、过近持续时间估计 MAE、leave-one-user-out 稳定性。

**边界**：不能判断颈椎角、腰椎角或真实坐姿；只能推断“更近/更远离/静止/离开”。

### S02. 儿童屏幕距离与学习护眼

**普遍需求**：儿童学习/看屏幕距离过近、持续时间长，是家庭高频痛点。相比“坐姿矫正”，距离管理更可观测。

**产品差异**：儿童身高、椅子、桌面差异大，不能用固定成人阈值。应做个性化分层模型：

```text
theta_i ~ N(mu_population, tau^2)
theta_i | data_i ~ posterior after calibration
```

即先从人群先验开始，再用个体几天数据更新阈值，避免前几天误报过多。

**核心算法**：

- 用 robust quantile regression 估计个体正常距离分布 `Q_z(0.5)`、`Q_z(0.1)`；
- 不是每次瞬时越过阈值就报警，而累计 exposure dose：

```text
D_close(t) = integral max(0, d_safe - r(u)) du
```

- 用 HSMM 区分“短暂捡东西/经过”与“持续趴近学习”。

**额外利用 IMU**：儿童碰动传感器很常见；若安装角突然变化，应暂停告警并提示重新校准，而不是把距离变化误判为儿童凑近。

### S03. 久坐与微休息教练

**普遍需求**：WHO 数据表明运动不足是全球问题；桌面场景最直接的闭环是“识别久坐 → 提醒微休息 → 记录执行”。

**算法机制**：

- HSMM duration model 显式建模 `sedentary` 时长；
- hazard model 估计继续久坐的风险/不舒适度：

```text
h(t) = h0(t) exp(beta^T x_t)
```

其中 `x_t` 可包含连续静坐时间、距离静止程度、当天累计静坐、环境舒适度。
- 微休息确认不能只看瞬时离开；应要求 presence 状态切换 + 最短离开时长。

**传感器功能利用**：distance 提供 presence 与运动强度，IMU 检查传感器是否被碰歪导致“假静止/假离开”，ENV 可作为舒适度上下文；蜂鸣器/LED 则承担低打扰闭环反馈。

**产品闭环**：不是“你坐了 45 分钟”这种机械提醒，而是：

1. 识别静态专注段；
2. 在自然停顿点提醒；
3. 用户离座/起身后确认完成；
4. 统计每日 sedentary fragmentation。

**边界**：不能估计能量消耗、肌肉疲劳或脊柱负荷。

### S04. 在床/离床预警

**普遍需求**：老人、儿童、术后/康复人群的夜间离床照护；卧室摄像头接受度低。

**安装几何**：

- 顶视：安装在床正上方或床头上方，测床面/人体最高点距离变化；
- 侧视：安装在床侧，测人体占据床面后反射距离变化；
- 若检测“离床前行为”，侧向+床沿几何更有信息量。

**状态模型**：

```text
empty_bed / occupied_quiet / occupied_moving / sitting_up / edge_transition / out_of_bed
```

这些状态不能逐帧硬分，应使用：

- BOCPD 检测进入/离开的大尺度分布变化；
- HSMM 建模 quiet sleep 的长持续时间与 transition 的短持续时间；
- sequence model 检测 `occupied_moving -> sitting_up -> edge_transition -> out` 的顺序。

**传感器功能利用**：

- distance：床面占用与高度/位置变化；
- distance variance：翻身和移动强度；
- IMU：安装倾斜或掉落，防止夜间误报；
- ENV：房间温湿度上下文，辅助舒适度而非医疗判断。

**边界**：单板超声不能可靠证明跌倒或医学意义上的离床风险；高风险照护应加床垫压力、PIR、毫米波或多节点冗余。

### S05. 睡眠 gross movement / restlessness 趋势

**普遍需求**：用户想无感记录睡眠规律，不想戴设备；但多数人不需要临床级 PSG，只需要趋势。

**可做目标**：

- in-bed / out-of-bed；
- gross movement count；
- restlessness index；
- sleep routine regularity；
- 长时间无运动后的 uncertain 状态。

**算法**：

1. 用 CWT 把一维距离序列变成 time-frequency scalogram；
2. 提取低频大尺度动作功率、谱熵、零交叉率、RMS displacement；
3. 与腕部 actigraphy 或用户睡眠日记做相关性验证；
4. 用 TS2Vec/ROCKET 做弱监督分类，但必须 leave-one-subject-out。

**传感器功能利用**：distance 方差/频谱表征翻身与大动作，IMU 排除床架或支架震动、掉落造成的假运动，ENV 用于解释闷热/干燥夜晚的行为漂移。

**不可做/高风险目标**：

- 不能直接做睡眠分期；
- 不能诊断睡眠呼吸暂停；
- 常规脉冲式低成本超声的距离分辨率和被子衰减通常不足以稳定测呼吸微动。亚毫米超声研究存在，但硬件和信号链不同。[submillimeter ultrasonic respiration 2023](https://doi.org/10.1063/5.0156997)。

### S06. 卫生间/卧室隐私安全异常

**普遍需求**：卫生间跌倒风险高且摄像头不可接受；卧室也高度隐私敏感。低成本非视觉传感器有天然优势。

**合理目标**：不是“确认跌倒”，而是“异常风险升级”：

```text
sudden_distance_collapse + prolonged_no_motion + unusual_time + occupancy_uncertainty
```

**算法**：

- BOCPD 识别瞬时高度/距离分布突变；
- no-motion timer 统计低运动持续时间；
- conformal anomaly detection 校准 normal pattern，输出有有限误报约束的 alarm p-value；
- 多阶段告警：本地提示 → 用户确认 → 云端联系人/护理端。

**传感器功能利用**：distance 捕获占用和突变，IMU 判断传感器掉落/移位，按键可作为用户主动取消误报的 human-in-the-loop 信号，蜂鸣器用于本地确认提示。

**为什么需要 C 级升级**：跌倒姿态复杂、遮挡强、地面反射复杂。单点超声盲区很大。毫米波 radar survey 已显示 range-Doppler/angle 特征更适合跌倒。[Radar fall survey 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11507471/)。

### S07. occupancy-driven HVAC / lighting / device control

**普遍需求**：建筑能耗大，无人在场时照明/空调/显示器/加湿器运行是典型浪费。

**核心难点**：普通 motion sensor 对静止 occupant false negative。2024 年家庭 HVAC field test 报告 occupancy sensor overall accuracy 83.8%，但睡眠午夜 FNR 接近 100%，说明“只看运动”会严重伤害舒适性。[Energy and Buildings 2024](https://doi.org/10.1016/j.enbuild.2024.115161)。

**数学机制**：

把 presence 作为 Bayesian state，而非 motion trigger：

```text
P(present_t | z_1:t, motion_1:t, time_of_day, recent_history)
```

- HSMM 建模“人在但静止”的长持续时间；
- absence timeout 不应固定，而应从个体历史学习；
- HVAC 控制用 constrained MPC：

```text
minimize E[energy_cost + lambda * discomfort_cost]
subject to P(present and uncomfortable) < epsilon
```

**传感器功能利用**：distance 捕获人体微动与空间占用，IMU 维持安装姿态可信度，ENV 同时服务声速补偿和热舒适上下文；云链路可把多房间 occupancy 聚合给能源控制策略。

**超声优势**：相比 PIR，超声能更敏感地捕捉微小运动；相比摄像头，隐私友好。ENV 传感器还能直接参与舒适模型。

### S08. 门口穿越计数 / 房间级 tracking

**普遍需求**：家庭房间级自动化、办公空间利用率、医院/养老机构人流统计、卫生间占用统计。

**安装几何**：门框上方垂直向下。人穿越时，距离先从“地面距离”跳到“头顶/肩部距离”，再恢复。高度近似：

```text
height ≈ mounting_height - z_min
```

**单点方向的物理线索**：单个正下方波束的方向信息弱，但穿越时人体肩/头/身体遮挡形状和进入/离开边缘不完全对称；若门框两侧有墙面/家具几何不对称，信号会带方向偏置。更可靠做法是：

- 一个节点两侧斜置；
- 两个节点时分复用；
- 或单节点加 servo/多波束阵列。

**算法**：

- background subtraction + peak/valley segmentation；
- crossing event point process；
- direction HMM；
- room graph HMM：把每个房间作为节点、每个门作为边，多个 doorway crossing 序列推断 room-level location。Doorjamb 已证明该方向可行。[SenSys 2012](https://doi.org/10.1145/2426656.2426687)。

**传感器功能利用**：distance 形成穿越高度/遮挡轮廓，IMU 检测门框振动和安装角漂移；若多节点部署，IMU 还用于统一各节点坐标方向，蜂鸣器/LED 可用于安装时实时校准反馈。

**验证指标**：crossing count error、direction accuracy、多人并排失败率、房间级 tracking accuracy。

### S09. 居家上肢康复依从性

**普遍需求**：WHO 康复需求巨大；居家训练最大问题之一是依从性和动作质量难追踪。摄像头/穿戴设备都有接受度成本。

**可做目标**：

- 是否完成训练；
- 次数、节奏、幅度、速度；
- 是否出现明显代偿性躯干前移；
- 训练计划完成率。

**安装几何**：传感器固定在桌/墙上，正对动作主要运动方向；用户手/前臂/躯干作为反射目标。

**算法机制**：

1. robust Kalman 平滑距离和速度；
2. peak/valley segmentation 计 rep；
3. DTW 把动作序列与标准模板对齐，容忍速度差异；DTW 基础见 [Sakoe & Chiba 1978](https://doi.org/10.1109/TASSP.1978.1163055)；
4. ROCKET/ridge classifier 区分正确/代偿动作；
5. 用几何先验约束特征：range、plane consistency、speed symmetry。

**传感器功能利用**：distance 测量动作幅度、速度和节奏，IMU 校验传感器固定件是否随动作震动或移位；按键可作为“开始/结束训练”标注，蜂鸣器给节奏反馈。

文献中超声阵列对上肢运动平面/范围/速度分类超过 91%，说明方向正确；但单板只能覆盖一维或少量几何约束动作。[EMBC 2017](https://doi.org/10.1109/embc.2017.8036958)。

### S10. 健身/坐站训练计数

**普遍需求**：深蹲、坐站、靠墙静蹲起立、拉伸等重复动作需要计数和节奏反馈；很多用户不想戴手表。

**可做动作**：沿传感器轴向有明显大尺度位移的动作，例如 sit-to-stand、靠近/远离墙面、俯身/起立。

**算法**：

- autocorrelation 估计周期；
- peak detection + refractory period 计次数；
- CWT/scalogram 处理非平稳节奏；
- 用 IMU 确保传感器没有被震动或搬动。

**传感器功能利用**：distance 是主运动序列；IMU 在这里不是人体姿态传感，而是用于识别传感器支架被震动、踢动或晃动，避免把平台运动误当作用户动作。

**不能做**：单点超声不能恢复膝/髋/踝角度。文献中的 squat joint angle tracking 需要身体佩戴超声发射器和多个固定接收锚点，再利用 inverse kinematics，和当前固定单节点不是同一硬件模式。[Sensors 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4481970/)。

### S11. 无接触手势 / proximity-aware interaction

**普遍需求**：厨房/医院/工业场景手不干净、不便于触摸；无障碍交互也需要非接触输入。

**适合的手势**：

- approach / retreat；
- dwell near；
- push-pull；
- double approach；
- radial speed/depth control。

**不适合单点超声的手势**：左右/旋转/复杂轨迹，因为横向位置在锥形波束内严重不可观。三维手势文献通常使用多接收器、range-Doppler map 或 A-mode 多通道。[Ultrasound 3-D gesture 2023](https://doi.org/10.1109/tim.2023.3235438)，[ultrasonic hand gesture 2020](https://doi.org/10.1109/jsen.2020.3004252)。

**算法**：

- radial distance sequence segmentation；
- DTW/HMM 模板识别；
- ROCKET 小窗口分类；
- IMU 用于确保交互面板安装方向一致。

### S12. 人机接近预警 / 协作安全辅助

**普遍需求**：机器人、AGV、自动化设备、家用升降设备附近需要低成本接近预警。

**可观测**：人体/物体进入波束、径向接近速度、停留时间。

**算法**：

1. robust Kalman 估计 `r, dr, ddr`；
2. 计算 probabilistic TTC，而不是点估计：

```text
TTC = r / max(-dr, epsilon)
P(TTC < tau | posterior)
```

3. 风险分层：distance-only warning、velocity-aware slow-down、uncertainty-aware stop；
4. 若接入控制器，可用 chance-constrained CBF 作为形式化安全层。

**传感器功能利用**：distance/velocity 是风险状态，IMU 把安装在机械臂、AGV 或升降机构上的传感器波束实时变换到机器坐标系，同时检测碰撞和安装松动；蜂鸣器/LED 是第一层本地报警。

**限制**：单点窄波束覆盖太小，无法看到侧面/背后接近者；因此只能作为辅助预警，不能作为 ISO 安全认证唯一传感链。若做真正协作安全，需要多传感器覆盖、冗余诊断和安全 rated control。

### S13. 物体/空间占用、仓储、垃圾箱、货架、桌面物品

**普遍需求**：不限于人体。库存、补货、垃圾箱满溢、桌面占位、设备是否在位，都是低成本距离传感最直接的应用。

**为什么它是最稳定场景**：物体通常静止、形状固定、背景可控，比人体行为更容易建模。

**算法**：

- 背景建模：`z_empty` 作为 baseline；
- change detection：CUSUM/BOCPD；
- occupancy grid/inverse sensor model：若云台上扫描或多节点布置，可把每次测距解释为 cone 内 occupied/free 概率更新。超声 occupancy mapping 早有机器人学基础。[Probabilistic ultrasonic mapping 2017](https://doi.org/10.1016/j.procs.2017.01.146)；
- 长时间稳定性：用 IMU 检测支架位移，避免把支架变化误判为库存变化。

### S14. 安装自检、移位/遮挡/tamper detection

这是所有场景的“可靠性底座”，本身也能成为产品功能。

**问题**：低成本传感器常被碰动、掉落、遮挡、重新摆放；如果不检测，算法会把安装变化当成人体行为。

**算法**：

1. 用 quaternion/roll/pitch 建立安装姿态 baseline `q0`；
2. 计算姿态偏差 geodesic angle：

```text
delta_theta = 2 arccos(|<q_t, q0>|)
```

3. 距离背景建模：空房间/空桌面时学习 baseline reflection map；
4. 联合判断：
   - `delta_theta` 突变但 background distance 不变：可能只是震动；
   - `delta_theta` 和 background distance 同时突变：安装移位；
   - `delta_theta` 不变但 distance 长期贴近小值：可能遮挡；
5. 触发重新校准流程，而不是继续输出不可信人体推断。

### S15. 多节点区域定位/空间行为理解

**升级逻辑**：单板验证需求后，最自然的硬件升级不是立刻换雷达，而是把同一节点复制成 2–4 个低成本节点，做阵列/分布式覆盖。

**数学模型**：

- 若多个节点观测同一反射点，可做 range-only localization：

```text
min_x sum_i (||x - a_i|| - z_i)^2
```

但反射式超声并不保证每个节点看到同一身体部位，且首反射目标可能不同，因此不能天真套 GPS 多边定位。
- 更稳的是 zone occupancy / grid fusion：把每个节点的 cone 观测转为房间网格 occupied/free 概率，再做 binary Bayes fusion。
- 对行为识别，阵列时间序列可直接输入 ROCKET/InceptionTime；文献中的 office/rehab 高准确率基本都依赖阵列而非单点。

**传感器功能利用**：每个节点的 distance 提供局部 cone/range 证据，IMU 提供节点朝向与安装漂移，使云端能把多个一维观测投到共同房间坐标；ENV 差异还能帮助识别节点所处微环境。

**前沿方向**：多节点边缘推理 + 联邦学习/自监督预训练。原始距离序列不出房间，只上传模型梯度或脱敏特征，可强化隐私卖点。

### S16. 姿态感知家具 / 病床靠背 / 升降桌

**普遍需求**：病床靠背角度、护理床状态、人体工学椅/升降桌、婴儿床和康复床都需要知道“家具姿态 + 是否有人 + 人是否在安全位置”。这类需求比直接测人体姿态更可观测，因为 IMU 可以刚性附着在被测家具上。

**安装方式**：节点刚性固定在椅背、病床靠背、升降桌或显示器支架上；超声朝向用户/床面/参考反射面。此时 IMU 直接测量**家具部件姿态**，这是合法且高价值的姿态语义。

**传感器功能利用**：

- IMU：家具活动部件角度、震动、异常撞击、卡滞；
- distance：是否有人、人与靠背/桌面的距离、是否处于危险夹持/碰撞区域；
- buzzer/LED：本地提示；
- MQTT：护理站/楼宇端状态上报。

**数学机制**：

1. 静止时用加速度计估计重力方向，动态时用 gyro+accel quaternion filter 估计 `q_t`；
2. 安装校准阶段学习传感器坐标到家具法向量/转轴的固定变换 `q_mount`；
3. 若 `n_b` 是家具局部法向量，世界法向量近似为：

```text
n_w = R(q_t) R(q_mount) n_b
```

4. 靠背/桌面相对垂直或水平基准的角度由 `n_w` 与基准向量夹角得到；若底座也会动，需要第二个节点或底座参考传感器，否则只能测相对世界姿态，不能唯一分解 hinge angle。
5. 联合状态不是单独 angle 或 occupancy，而是乘积状态：

```text
s_t = occupancy_state × furniture_angle_bin × motion_state
```

例如 `occupied × reclined × moving_fast` 与 `empty × reclined × static` 的风险含义完全不同。

**产品动作**： occupied 时限制过快姿态变化、提醒靠背角度、记录护理床使用状态、检测用户是否靠在正确区域。

**验证指标**：家具角 RMSE、occupied classification F1、危险状态识别延迟、传感器脱落/松动检出率。

**边界**：它测的是家具姿态，不是人体脊柱姿态；人体坐姿仍只能从距离分布间接推断。

### S17. 可穿戴/可附着超声-IMU 运动节点（实验性）

**定位**：这是“把传感器功能发挥到极致”的研究型方向，不是当前桌面 FocusMate 的直接功能。当前硬件有 USB 供电/体积/封装限制，真正产品化需要电池、无线、外壳和固定方式 redesign。

**核心思想**：把节点刚性附着在人体某个 segment、康复器械或运动设备上。IMU 直接测该 segment 的姿态，超声提供到外部参考面/锚点的一维距离约束。这样 IMU 的语义不再是安装自检，而是真正的刚体姿态测量。

**可做目标**：

- 简化版躯干/上肢 segment orientation；
- 康复动作的 range、speed、repeat count；
- 设备/器械姿态与人体接近状态；
- 步态或深蹲中的一维距离约束，用来抑制惯导漂移。

**数学机制**：

状态向量可写为：

```text
x_t = [q_t, b_g_t, p_t, v_t]
```

- `q_t`：segment orientation；
- `b_g_t`：gyro bias；
- `p_t, v_t`：segment 位置/速度（若场景需要）。

IMU 姿态传播：

```text
q_t = q_{t-1} ⊗ delta_q(omega_t - b_g_t)
```

超声距离提供非线性量测约束：

```text
z_t = ||p_t - p_anchor|| + v_t
```

但对当前**反射式**单节点而言，`p_anchor` 和反射点并不是稳定已知点，波束方向窄、反射面材质变化都会导致观测关联不确定。因此更现实的用法是把超声当作一维 range/occupancy constraint，而不是绝对定位器。若未来改成主动发射器/接收锚点结构，才可使用标准的 range-only EKF、particle filter、Gaussian mixture filter 或 factor graph。

已有研究表明，超声 time-of-flight 与 IMU 在人体运动跟踪中具有互补性：IMU 测姿态/短时运动，超声 ToF 提供相对距离约束，可辅助 stride/motion 估计。[Semi-continuous ultrasonic ToF + IMU tracking](https://pmc.ncbi.nlm.nih.gov/articles/PMC8037013/)。

**验证指标**：angle RMSE、rep counting accuracy、range constraint 对 drift 的降低比例、佩戴舒适度/脱落率、跨用户泛化。

**边界**：单节点无法恢复全身骨架；这只能作为低成本 segment-level sensing 或多节点系统的组成单元。

## 7. 建议的统一算法架构

```text
raw serial samples
  -> protocol validation / timestamp alignment
  -> environmental compensation audit
  -> Hampel/median outlier rejection
  -> robust state estimation: distance, velocity, validity covariance
  -> mount-attitude correction and tamper detection
  -> event layer: CUSUM/BOCPD events
  -> behavior layer: HSMM + lightweight classifier
  -> uncertainty layer: conformal calibration / posterior confidence
  -> decision layer: cost-aware alert policy
  -> local dashboard + ThingsPanel telemetry
```

建议把每个场景做成 profile，而不是重写一套系统：

```json
{
  "scenario": "desk_focus",
  "mount": "monitor_front",
  "target_range_cm": [35, 100],
  "features": ["distance", "velocity", "rms_delta", "valid_ratio", "mount_tilt"],
  "state_model": "hsmm",
  "event_model": "bocpd",
  "alert_policy": "cost_sensitive",
  "privacy_mode": "edge_only_features"
}
```

## 8. 实验与验证路线

### Phase 0：传感器计量学标定

目标：先知道这块板到底测得准不准。

- 用卷尺/激光尺做 ground truth，覆盖 20–200 cm，每 10 cm 一档；
- 每种距离重复 30 次，记录 mean、bias、std、outlier rate；
- 改变目标材质：人体衣物、木板、书本、布料、金属、窗帘；
- 改变入射角：0°、15°、30°、45°；
- 改变温湿度条件，验证是否需要补偿；
- 扫出有效波束覆盖图，而不是引用未知 datasheet 波束角。

输出：`bias(d, angle, material)`、`sigma(d)`、outlier model、有效安装窗口。

### Phase 1：三个主场景 baseline

优先选：

1. desk focus/presence；
2. bed occupancy/gross movement；
3. doorway crossing。

每个场景至少采集：

- 5–10 个不同人员/物体或多次重复；
- 每个 session 10–30 分钟；
- 手工/视频标注 ground truth，视频只本地用于标注，不上传；
- leave-one-person-out 与 leave-one-day-out 两种切分。

### Phase 2：算法 benchmark

统一比较：

1. 当前阈值规则；
2. median/Hampel + hysteresis；
3. robust Kalman + HSMM；
4. ROCKET/ridge；
5. 小型 CNN/TS2Vec（若数据足够）。

指标：

- presence/event F1；
- balanced accuracy / macro F1；
- false alarms per hour；
- missed critical events；
- detection latency；
- distance/velocity MAE；
- calibration time；
- CPU/memory/latency；
- 跨环境性能下降。

### Phase 3：不确定性与告警质量

- 对 alert 做 conformal calibration；
- 报告 false alarm rate 的置信区间，而不是只报单次准确率；
- 引入 cost-sensitive evaluation：错过离床和误报久坐不能用同一权重。

## 9. 当前仓库实施快照与下一步优先级

截至 2026-12-23，前面几项已经不是纯设想：

- **已完成**：三点 median/Hampel 风格抑制、恒速 Kalman、innovation gating、persistent-transition recovery、valid-ratio dropout 计量。
- **已完成**：run-length posterior / CUSUM 变点证据第一版；bounded tail 对齐有回归测试。
- **已完成**：`desk_copilot / nightguard_backrest / roompulse_doorway` 三个 scenario profile 接入实时 bridge。
- **已完成**：空场景安装校准，包含 median empty baseline、MAD 噪声、roll/pitch/yaw baseline；显式 overrides 优先。
- **已完成**：RoomPulse 250 ms fast-distance 采样、方向低置信 abstention、signed-count mismatch/reset、deep-setback 控制许可门控。
- **已完成**：真实标注 JSONL 采集器和离线 replay v1；默认真人数据不入库。
- **已完成**：确定性 fixture、多 seed stress benchmark、Scenario Intelligence Lab 桌面/移动浏览器验证。

下一步不再重复已实现基础设施，按下面顺序推进：

1. **P0：真实数据证伪**：用采集/replay 工具跑 Desk、NightGuard、RoomPulse 的最小受控数据集；先把失败模式收集完整。
2. **P0：安装方向标定向导**：尤其 RoomPulse enter/exit 模板符号和 Desk/NightGuard 距离 envelope。
3. **P1：事件级 replay 指标**：crossing direction precision/recall、count drift/hour、sit-up/out-of-bed latency distribution，而不只 binary frame accuracy。
4. **P1：HSMM/Bayesian duration layer**：替代仍偏启发式的 duration/state 规则。
5. **P1：conformal/cost-aware alert calibration**：把告警从“规则触发”升级为“有置信度和代价约束的风险判断”。
6. **P2：ROCKET/ridge baseline**：在真实标注数据足够后与传统滤波/规则模型比较。
7. **P2：多节点 `node_id` 抽象**：协议和 analytics 先支持多节点，即使当前只有一个节点。
8. **P3：毫米波/阵列升级验证**：只在单点超声被真实数据证明不足后投入，而不是先验堆硬件。

## 10. 参考文献与继续阅读

### 超声人体/空间感知

- [Office activity classification using first-reflection ultrasonic echolocation, EMBC 2017](https://doi.org/10.1109/embc.2017.8037844)
- [Contactless on-bed activity sensing using first-reflection echolocation, EMBC 2016](https://doi.org/10.1109/embc.2016.7591832)
- [Home-based upper extremity rehabilitation support using a contactless ultrasonic sensor, EMBC 2017](https://doi.org/10.1109/embc.2017.8036958)
- [Towards a first-reflection ultrasonic sensor array for compensatory movement identification in stroke sufferers](https://doi.org/10.1109/pccc.2016.7820611)
- [A Measurement Framework for Distinguishing Human Activities Using Time-Frequency Analysis of Ultrasonic Sensors Data](https://doi.org/10.1109/metrolivenv70468.2026.11659870)
- [Development of a non-invasive ultrasonic sensor network for measurement of human activities](https://doi.org/10.21014/actaimeko.v14i2.2061)
- [Doorjamb: unobtrusive room-level tracking of people in homes using doorway sensors](https://doi.org/10.1145/2426656.2426687)
- [Hardware-Efficient Ultrasonic Entrance Counting](https://www.computer.org/csdl/proceedings-article/icpr/2022/09955643/1IHpYn8W5na)
- [Review of Ultrasonic Ranging Methods and Their Current Challenges](https://pmc.ncbi.nlm.nih.gov/articles/PMC9025471/)

### 姿态/状态估计与数学模型

- [Madgwick: Estimation of IMU and MARG orientation using a gradient descent algorithm](https://doi.org/10.1109/icorr.2011.5975346)
- [Adams & MacKay: Bayesian Online Changepoint Detection](https://arxiv.org/abs/0710.3742)
- [D-HSMM occupancy pattern detection](https://doi.org/10.1109/ntms.2016.7792429)
- [Interacting multiple model methods in target tracking: survey](https://doi.org/10.1109/7.640267)
- [A Gaussian Mixture Filter for Range-Only Tracking](https://doi.org/10.1109/tac.2010.2072590)
- [Towards Human Motion Tracking Enhanced by Semi-Continuous Ultrasonic Time-of-Flight Measurements](https://pmc.ncbi.nlm.nih.gov/articles/PMC8037013/)
- [Lower Extremity Joint Angle Tracking with Wireless Ultrasonic Sensors during a Squat Exercise](https://pmc.ncbi.nlm.nih.gov/articles/PMC4481970/)

### 时间序列学习与异常检测

- [ROCKET: exceptionally fast and accurate time series classification using random convolutional kernels](https://doi.org/10.1007/s10618-020-00701-z)
- [InceptionTime: Finding AlexNet for Time Series Classification](https://arxiv.org/abs/1909.04939)
- [TS2Vec: Towards Universal Representation of Time Series](https://arxiv.org/abs/2106.10466)
- [Isolation Forest](https://doi.org/10.1109/icdm.2008.17)
- [Cross-conformal anomaly detection](https://arxiv.org/html/2402.16388v2)
- [CODiT: OOD detection in dependent data with conformal guarantees](https://dl.acm.org/doi/10.1145/3648005)

### 毫米波/升级路径与安全控制

- [Radar-Based Fall Detection: A Survey, 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11507471/)
- [Advancements in Radar Point Cloud Processing for Healthcare and Assisted Living, 2024](https://doi.org/10.1109/jsen.2024.3452110)
- [Human Behavior Analysis Using Radar Data: A Survey, 2024](https://doi.org/10.1109/access.2024.3474100)
- [Safe Human–Robot Collaboration With Risk Tunable Control Barrier Functions, 2025](https://doi.org/10.1109/tmech.2025.3572047)

### 需求与场景证据

- [WHO: Nearly 1.8 billion adults at risk from insufficient physical activity](https://www.who.int/news/item/26-06-2024-nearly-1-8-billion-adults-at-risk-of-disease-from-not-doing-enough-physical-activity)
- [WHO: Falls](https://www.who.int/news-room/fact-sheets/detail/falls)
- [WHO: Rehabilitation](https://www.who.int/news-room/fact-sheets/detail/rehabilitation)
- [IEA: Buildings and energy demand](https://www.iea.org/reports/energy-efficiency-2025/buildings)
- [Occupancy-based HVAC control side-by-side study](https://doi.org/10.1016/j.apenergy.2021.117987)
- [Long-term field testing of occupancy presence sensors and HVAC savings](https://doi.org/10.1016/j.enbuild.2024.115161)

## 11. 最终判断

如果只允许选一个主产品方向，优先级建议是：

1. **桌面 presence/久坐/屏幕距离 copilot**：与当前硬件、FocusMate 叙事和单板能力最匹配，能最快验证；
2. **门口/房间 occupancy 与节能控制**：需求普遍、技术可行性高、B 端价值清晰；
3. **床上活动/离床趋势**：价值很大，但要用严肃验证和冗余传感边界控制风险；
4. **康复/健身依从性**：有明确文献支撑，适合作为第二产品曲线；
5. **姿态感知家具/护理床/升降桌**：能真正把 IMU 变成产品级姿态输入，是被低估的高杠杆方向；
6. **安全/跌倒**：只先做隐私异常预警，不承诺确认跌倒；高配路线应引入毫米波或多节点阵列。

真正能把这块传感器“发挥到极致”的关键不是堆功能名，而是把每个功能都拆成：**可观测变量 → 物理测量模型 → 概率状态估计 → 行为推断 → 不确定性感知决策 → 严格验证指标**。这才是一个有数学地基、可迭代成产品的路线。
