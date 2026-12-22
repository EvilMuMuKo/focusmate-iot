# 01. FocusMate Desk Copilot

> 隐私友好的桌面 presence、屏幕距离与久坐/微休息闭环。
> 当前定位：第一优先产品候选；不是医疗设备，不做摄像头级人体姿态识别。

## 1. 需求：为什么这个需求足够普遍

### 1.1 用户问题

高强度桌面工作/学习中有三个高频但难以自我察觉的问题：

1. **无意识近距离用眼**：用户把注意力放在屏幕上时，头部/躯干会逐渐前凑，自己很难持续感知距离。
2. **无意识久坐**：不是“不运动”这个抽象问题，而是局部身体长时间缺乏哪怕微小姿势变化。
3. **专注状态缺少反馈闭环**：用户想知道自己在座、离开、专注、该休息，但不想被摄像头记录，也不想穿戴额外设备。

WHO 关于身体活动不足的公共卫生证据说明“久坐/低活动”不是小众需求；青少年屏幕距离/用眼习惯也具有广泛家庭需求。见总研究文档“需求与场景证据”。

### 1.2 为什么是超声而不是摄像头

| 方案 | 优势 | 致命/主要问题 | 结论 |
|---|---|---|---|
| 摄像头 + CV | 信息量高，可做姿态 | 隐私阻力、光照/遮挡、算力与信任成本 | 不适合作为 FocusMate 默认感知 |
| 毫米波雷达 | 人体微动/存在更强 | 成本、功耗、供应链、当前原型不具备 | 高配升级路径 |
| 单点超声 | 低成本、隐私友好、距离直接、串口原型已有 | 只能看最近反射面；无法区分人体部位 | 适合做 presence/range trend/micro-motion proxy |
| 穿戴 IMU | 可测身体运动 | 需要佩戴/充电/依从性 | 不符合无感桌面产品 |

Desk Copilot 的产品机会不是“比摄像头看得更多”，而是**用更少的信息、更低的隐私成本，解决足够高频的 80% 问题**。

## 2. 场景：安装几何与可观测变量

### 2.1 推荐安装

推荐两种安装方式：

1. **显示器下缘/背部固定**：传感器朝向前下方座位区域，波束覆盖胸口/头部常见空间。
2. **桌面侧缘固定**：传感器朝向座位中心，避免被桌面边缘、键盘、水杯长期遮挡。

安装向导必须记录：

- 空座位距离 baseline `d_empty`；
- 正常坐姿距离范围 `[d_near, d_far]`；
- 传感器 roll/pitch/yaw 基线；
- 近距离阈值 `d_close`；
- 有效回波率与常见遮挡位置。

### 2.2 可观测量与不可观测量

| 变量 | 可观测性 | 解释 |
|---|---|---|
| 最近反射面距离 `z_t` | 强 | 超声 ToF 直接测量 |
| 距离变化速度 `v_t` | 中强 | 需要鲁棒滤波，不能对 raw diff 直接求导 |
| 是否有人入座 | 中强 | 利用距离区间 + 持续时间 + 微动证据联合推断 |
| 是否过近 | 中强 | 近距离持续状态可检测，但反射点不一定是脸/眼 |
| 是否久坐/低活动 | 中 | 用 detrended movement variability 作为 proxy |
| 是否“坐姿端正” | 弱/不可承诺 | 单点距离不能测脊柱或关节角 |
| 人体姿态角 | 不可观测 | IMU 测的是传感器安装载体 |
| 安装移位/遮挡 | 中 | IMU 姿态变化、baseline drift、valid echo ratio 可提示 |

## 3. 设计：产品体验与决策闭环

### 3.1 产品原则

FocusMate 不应是“监控打卡器”，而应是一个低打扰 copilot：

1. **默认不惩罚**：不用红色警报轰炸用户；先给可解释状态。
2. **分层干预**：无声可视化 → 柔光/轻提示 → 声音 → 云端通知，逐级升级。
3. **允许用户校准**：每个人的坐姿、桌面几何、屏幕尺寸不同，阈值必须可标定。
4. **显示不确定性**：confidence 低时，不把状态说得像事实。
5. **隐私优先**：本地边缘推断，云端只传状态和聚合指标。

### 3.2 状态与干预阶梯

当前实现状态：

| state | 中文展示 | 含义 | 默认干预 |
|---|---|---|---|
| `away` | 离开 | 距离证据不符合座位占用 | 无；进入低功耗/暂停计时 |
| `present` | 在座 | 稳定占用且低微动 | 无 |
| `active_focus` | 活跃专注 | 占用且存在正常微动 | 无；计入专注节律 |
| `too_close` | 距离过近 | 持续 confirmed close episode | 柔和距离提醒 |
| `sedentary` | 久坐 | 低活动持续时间超过阈值 | 微休息提示 |
| `mount_check` | 安装自检 | IMU 安装姿态偏移超限 | 安装/遮挡自检提示 |
| `uncertain` | 不确定 | 有效回波不足或证据冲突 | 不告警，只显示低置信度 |

干预升级逻辑：

```text
state entered
  → 0–10 s: dashboard/visual only
  → persistent: local light/soft notification
  → repeated or user-enabled: buzzer/stronger alert
  → cloud event only after edge confirmation
```

当前仓库默认**关闭自动蜂鸣器**，避免夜间扰民；这是正确默认，不应为了演示改开。

## 4. 算法：物理模型、概率估计与状态推断

### 4.1 超声测量模型

超声距离由 time-of-flight 决定：

```text
z_t = c(T_t) Δt / 2 + ε_t
c(T) ≈ 331.4 + 0.6T  (m/s)
```

但人体感知中真正观测的是：

```text
z_t = min_{r in beam} reflector_distance(r, body/furniture/objects) + multipath/ speckle / dropout
```

因此 raw distance 是混合噪声过程，不能假设高斯。典型异常包括：

- 人物/物体边缘造成的双峰跳变；
- 镜面反射导致短暂远/近异常；
- 遮挡或姿态变化导致 dropout；
- 安装移位导致慢漂移或阶跃。

### 4.2 鲁棒距离/速度估计

当前实现：`focusmate/dsp.py::RobustDistanceTracker`。

第一层：三点中值/Hampel 风格抑制。

```text
m_t = median(z_t, z_{t-1}, z_{t-2})
```

孤立 specular jump 很难连续三点保持同方向，因此会被抑制。

第二层：恒速 Kalman 状态：

```text
x_t = [r_t, v_t]^T
x_t = F x_{t-1} + w_t
F = [[1, Δt], [0, 1]]
z_t = [1, 0] x_t + ν_t
```

过程噪声采用连续白噪声加速度模型离散化。创新：

```text
y_t = z_t - r^-_{t}
S_t = P^-_{00,t} + R
NIS_t = y_t^2 / S_t
```

孤立 innovation 过大时拒绝更新；但真实 level transition（坐下/起身/穿越）与孤立 specular noise 的原始证据结构不同：前者通常会让连续两个 valid raw echo 紧密一致且共同偏离旧滤波水平，后者很少如此。当前实现把

```text
|z_t - z_{t-1}| ≤ max(1.5, 0.25·hampel)
|z_t - r̂_{t-1}| ≥ max(8.0, 1.2·hampel)
```

作为 corroborated nearest-reflector transition gate；满足时在第二个 corroborating sample reinitialize velocity，而不是多停留一个 stale-gate 样本。否则才落入连续 NIS 超限时恢复。这个恢复机制是原型的关键修正，也是 close latency 从 2.0 s 降到 1.5 s、close release false frames 从 2 降到 1 的直接原因。

### 4.3 窗口特征

对滤波距离 `r_t` 在 5/10/15 秒窗口计算：

- `range`：max-min，描述移动幅度；
- `rms_delta`：相邻差分 RMS，描述瞬时变化；
- `slope`：最小二乘趋势，区分持续靠近/远离；
- `residual_rms`：去除线性趋势后的残余波动，更接近身体微动；
- `valid_ratio`：有效回波占比，是置信度的重要组成。

### 4.4 变点证据

实现包括两条互补路径：

1. `BayesianRunLengthDetector`：Normal-Gamma predictive + run-length posterior。注意：常数 hazard 下“exact zero-run posterior”并不等于有用的告警分数；当前实现输出 **short-run posterior mass**，更适合作为近期变点证据。
2. `CuSumChangeDetector`：轻量 drift audit，用于和 BOCPD 风格证据交叉验证。

在 Desk 场景中，变点层不直接替代状态机；它用于：

- 坐下/起身过渡审计；
- 安装突变/遮挡异常提示；
- dashboard 可视化“结构变化”。

### 4.5 presence、close、sedentary 状态层

presence evidence 使用 logistic range evidence：

```text
e_t = sigmoid((presence_max - r_t) / scale)
```

然后以一阶时间常数更新 `presence_belief`。这不是人体存在真 posterior；它是可解释 proxy，必须用真实数据重新标定。

当前实现已经不把这个 EMA 直接当作占用状态：它还要经过一个**持续时间确认层**。`presence_belief ≥ 0.52` 时累积 contiguous presence candidate，达到 `presence_confirm_seconds`（默认 4 s）后才进入 confirmed occupancy；`presence_belief ≤ 0.28` 时累积 away candidate，达到 `away_confirm_seconds`（默认 3 s）后才确认离开。candidate timer 会在略高于确认阈值处截顶，避免长时间在座后遗留一个“永不清零”的积分器。效果是：路人短暂经过会形成 `uncertain` 证据，但不会被提升为在座；真正入座通常只付出约 4 秒的确认延迟。

close episode 使用阈值 + 滞后 + 持续时间确认：

```text
enter: r_t ≤ d_close
exit:  r_t > d_close + hysteresis
confirm: continuous close time ≥ close_confirm_seconds
```

sedentary 不直接等于“距离不变”，而是：

```text
occupied AND low detrended movement variability for duration ≥ sedentary_seconds
```

当前实现用 15 秒窗口 `range ≤ sedentary_range_cm` 作为演示第一版；更合理的后续版本应使用 `residual_rms + micro-movement count + valid_ratio` 的联合证据。

## 5. 落地：实时链路与工程映射

### 5.1 当前代码映射

| 层 | 文件/类 | 状态 |
|---|---|---|
| 串口协议 | `focusmate/serial_gateway.py`, `protocol.py` | 已实现并实机验证过 |
| 鲁棒信号层 | `focusmate/dsp.py` | 已实现 |
| Desk 状态层 | `focusmate/scenario_engine.py::_update_desk` | 已实现第一版 |
| 实时 bridge | `focusmate/bridge.py` | 已接入 scenario engine |
| 本地 state | `focusmate/state_store.py` | 已包含 `scenario` snapshot/series |
| MQTT 上行 | `focusmate/mqtt_gateway.py` | scenario state/score/event 可上行 |
| 演示数据 | `focusmate/simulation.py` | 已生成 deterministic fixture |
| 压力 benchmark | `focusmate/benchmark.py` | 已实现 nominal/high noise/dropout stress |
| 安装校准 | `focusmate/calibration.py` + bridge calibration action | 已实现空场景 baseline/噪声/姿态捕获 |
| 真实采集/replay | `focusmate/collection.py` + `focusmate/replay.py` | 已实现 JSONL 标注闭环第一版 |
| 展示 | `web/lab.*` | Scenario Intelligence Lab v1.1；桌面/移动 CDP 验证通过 |

### 5.2 配置

`config.example.json`：

```json
"scenario": {
  "profile": "desk_copilot",
  "overrides": {}
}
```

生产部署应把演示阈值改成真实时间尺度：

- `sedentary_seconds`：演示为几十秒，真实应为 30–60 分钟量级；
- `close_confirm_seconds`：建议 1–3 秒起步，真实标定后调整；
- `presence_response_seconds`：决定入座/离开响应与稳定性的折中。

### 5.3 安装校准与数据闭环

当前安装校准不是文档设想，而是已实现的第一版闭环：

1. dashboard 发起 `start_calibration` 后，bridge 在空场景下采样固定窗口；
2. `summarize_empty_scene()` 要求至少 5 个有效距离样本；
3. 空场景距离取 median，距离噪声用 MAD × 1.4826 并设置下限，roll/pitch/yaw 取 median；
4. `ScenarioEngine.apply_calibration()` 按 profile 做比例缩放：
   - `presence_max = empty × 0.60`；
   - `away_min = max(presence_max + 10 cm, empty × 0.80)`；
   - `too_close = empty × 0.23`；
   - roll/pitch 成为 mount baseline。
5. **显式用户 overrides 不被校准覆盖**。比例缩放只是几何 prior，不应当覆盖专家/部署者明确输入。
6. 校准文件默认是本地 `calibration.<profile>.local.json`，0600 且不入库。

真实数据闭环也已经具备工具层：

```bash
./scripts/collect_labeled_samples.sh desk_copilot annotations/desk_trial01.jsonl \
  --duration 120 --rate-hz 2 \
  --schedule 0=away,20=present,60=too_close,90=present,110=away
PYTHONPATH=. ./.venv/bin/python -m focusmate.replay annotations/desk_trial01.jsonl
```

这使“安装校准 → 真人标注 → 离线 replay → 阈值/模型修正 → 回归测试”成为可重复流程，而不是一次性调参。

### 5.4 云端数据契约

建议上行：

- `scenario_profile`；
- `scenario_state` / `scenario_state_label`；
- `scenario_confidence`；
- `scenario_score` / `scenario_risk_score`；
- `scenario_cp_posterior`；
- `filtered_distance`；
- `distance_valid`；
- `sedentary_seconds`；
- mount/self-check diagnostics。

不建议默认上行：

- 连续高频率 raw ultrasound waveform；
- 可识别个人习惯的长时原始序列；
- 未经用户显式开启的调试数据。

## 6. 监看：产品、算法与系统指标

### 6.1 实时监看 KPI

| 层 | 指标 | 目标/用途 |
|---|---|---|
| sensing | valid echo ratio | 低于阈值时降低 confidence，不强判 |
| signal | NIS / outlier rate | 判断环境反射异常或滤波失配 |
| signal | filtered distance / velocity | 主趋势可视化 |
| state | presence belief | 解释占用判断 |
| state | close seconds / sedentary seconds | 解释持续时间触发 |
| mount | roll/pitch baseline delta | 安装移位/遮挡自检 |
| alert | alerts/hour, snooze rate | 告警疲劳核心指标 |
| cloud | MQTT latency, reconnect count | 链路健康 |

### 6.2 离线评价指标

必须分开报告：

- presence accuracy / balanced accuracy；
- close episode precision/recall；
- close detection latency；
- sedentary prompt precision 与用户接受率；
- false alerts per hour；
- leave-one-person-out 和 leave-one-desk-out 泛化；
- 不同椅子/衣服材质/桌面遮挡下的性能下降。

### 6.3 当前合成 fixture 结果

当前确定性 fixture：

- strict presence accuracy：`0.982`；
- decision-only presence accuracy：`1.000`，coverage：`0.980`（`uncertain` 帧不计入 decision accuracy）；
- close latency：`1.5 s`；
- false close frames：`1`；
- false occupied frames：`0`；
- sedentary transition events：`1`。

这里的 strict accuracy 把 transition 边界的语义错配也算进去；decision-only accuracy 则回答“系统一旦给出占用/离开判断时有多可靠”。两者必须和 coverage 一起报告，不能只看一个漂亮数字。

当前 3-seed synthetic stress benchmark：

| case | strict presence accuracy mean | decision accuracy mean | coverage mean | false occupied frames |
|---|---:|---:|---:|---:|
| nominal / high noise / dropout / noise+dropout | 0.982 | 1.000 | 0.980 | 0 |
| brief passers-by | 1.000 | 1.000 | ≈0.991 | 0 |

`brief passers-by` 是新增 adversarial case：两次 4–6 秒近距离经过空桌面，系统只允许进入 `uncertain`，不得确认 occupancy，也不得产生 close alert。这说明 duration-aware occupancy 层解决了早期 EMA 会把长一点的路过误判成在座的问题；但它仍不能解决“水杯/书本长期静止反射”与“人长时间静止”之间的根本单点观测 ambiguity。

限制：这些仍是合成扰动包络内的 regression evidence，不是真实桌面性能证明。

## 7. 验证与实验路线

### Phase A：工程台架

1. 固定传感器，静态空座位采集 10 分钟：估计噪声 σ、dropout、baseline drift。
2. 放置椅背/衣物/人体模型，测量距离 envelope。
3. 手动制造边缘跳变，验证 median/Hampel + recovery 不产生告警风暴。

### Phase B：真人受控采集

- 至少 5 名参与者，每人 3 个 session；
- 每个 session 包含：进入、正常坐姿、前凑、恢复、静止、离开；
- 手工标注或本地视频辅助标注，视频不上传；
- leave-one-person-out 切分。

### Phase C：真实桌面 field test

- 至少 3 个不同桌面/椅子/显示器布局；
- 运行 5–10 个工作日；
- 统计误报/漏报/用户 snooze/关闭率；
- 比较“无提示”和“有提示”下的近距离用眼时长、久坐打断次数。

## 8. 风险、边界与失败模式

1. **反射点不稳定**：用户以为测“眼睛距离”，实际可能是胸口、手臂、书、杯子的最近反射。UI 必须写“proximity proxy”，不能写“眼睛距屏幕”。
2. **桌面杂物遮挡**：水瓶/书本可能形成稳定近距离反射，造成 false close。需要安装向导和 baseline audit。
3. **久坐不等于不动**：打字/阅读可能动作很小；低活动提示应柔和且可 snooze。
4. **过度告警会破坏产品**：告警疲劳比漏报更致命。需要 cost-aware policy。
5. **不能声称坐姿矫正**：除非引入更多传感器或视觉/毫米波，单点超声不能验证脊柱姿态。

## 9. 迭代 backlog

### P0

- 把已实现的空场景校准包装成真正可引导的安装向导，并加入遮挡/反射物检查。
- 用真实标注 replay 数据重标定 presence/close/sedentary 参数。
- UI 中持续明确 proximity proxy 语义，避免被理解为眼睛到屏幕的精确距离。

### P1

- 用 `residual_rms + zero-crossing/micro-movement count` 替代简单 range 久坐判据。
- conformal/cost-aware alert threshold。
- 多桌面 envelope 自适应。

### P2

- ROCKET/ridge baseline 对比规则/滤波模型。
- 毫米波或多超声阵列升级路径。
- 用户个性化专注节律模型。

## 10. 最终判断

Desk Copilot 是当前最完整、最贴近 FocusMate 原始愿景的候选。它的优势不在于“单点超声能看穿人体”，而在于它把一个低成本、低隐私风险的物理量变成了一组**可解释、可验证、足够有用**的桌面行为代理变量。只要坚持 uncertainty-first 和 privacy-first，它有条件成为第一个真实落地闭环。
