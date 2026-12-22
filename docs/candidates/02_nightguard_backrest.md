# 02. NightGuard Bed+Backrest

> 在床趋势、restlessness、坐起/离床风险与靠背姿态感知。
> 当前定位：高价值但高风险候选；只做趋势与预警辅助，不做医疗诊断，不承诺确认跌倒。

## 1. 需求：为什么值得做，但必须克制

夜间照护中的核心问题不是“知道某人睡姿是什么”，而是：

1. 照护者无法持续观察夜间状态；
2. 老年人/康复期人群从床上坐起、移动到床沿、离床，是跌倒风险的前置阶段；
3. 家属/机构更相信趋势和异常预警，而不是摄像头监控；
4. 摄像头在卧室/病房天然有强烈隐私阻力。

WHO falls 资料说明跌倒对老年人群是高负担问题。但必须明确：**离床风险预警不等于跌倒检测，更不等于跌倒确认**。单点超声 + IMU 的合理定位是低成本、隐私友好的前哨层。

## 2. 场景：安装几何与物理可观测性

### 2.1 推荐安装

两个传感通道应被明确区分：

1. **超声床面通道**：传感器安装在床头上方/顶棚/侧墙，波束覆盖床面中心或上半身常见区域。
2. **IMU 附着姿态通道**：传感板固定在床背板、靠背、床架或可动家具上。此时 IMU 可以直接测量**被附着物**姿态，而不是人体关节。

这比“把传感器放床边然后声称测人体角度”严谨得多。NightGuard 的差异化恰恰是：超声看床面占用/运动代理，IMU 看家具/靠背姿态。

### 2.2 典型距离语义（顶棚示例）

假设顶棚传感器向下：

- 空床面反射距离：`d_empty`；
- 平躺身体上表面反射距离：`d_lie < d_empty`；
- 坐起时身体上表面更靠近传感器：`d_sit < d_lie`；
- 离床后重新接近空床 baseline：`d_t → d_empty`。

这只是一种几何配置。侧装/斜装会改变符号和阈值，因此安装向导不可省略。

### 2.3 可观测量与边界

| 变量 | 可观测性 | 说明 |
|---|---|---|
| 空床/有人床粗分类 | 中强 | 依赖空床 baseline 与稳定距离差 |
| gross movement / restlessness | 中 | 用 detrended oscillation/residual power 做 proxy |
| 坐起趋势 | 中 | 距离从 lying level 向 sit-up level 迁移 + duration |
| 离床事件 | 中强 | 有人 echo 回到 empty baseline，且发生在 occupied episode 后 |
| 靠背/床架角度 | 强 | IMU 附着在被测物体上，语义直接 |
| 跌倒确认 | 弱/不可承诺 | 跌倒可能发生在床外，单点床面传感看不到 |
| 呼吸/心率 | 当前不可承诺 | 需要原始波形/更高频率/专门硬件，不是当前简单距离帧 |

## 3. 设计：照护产品体验

### 3.1 告警哲学

照护告警的成本极度不对称：

- 漏掉真实离床：可能有安全事故；
- 频繁误报：照护者疲惫、关闭系统，最终更危险。

因此不能简单追求“宁多勿漏”，而要分层：

| 层级 | 触发 | 动作 |
|---|---|---|
| L0 silent trend | restlessness 增加、睡眠活动变化 | 只记录趋势，不打扰 |
| L1 watchful waiting | sit_up 持续数秒 | 本地/护士站轻提示 |
| L2 caregiver check | out_of_bed 或高风险持续 | 通知照护者检查 |
| L3 escalation | out_of_bed 持续未确认/多传感器异常 | 升级通知，需产品后期定义 |

### 3.2 隐私设计

默认上传：

- state：`empty_bed / occupied_quiet / occupied_moving / sit_up / out_of_bed / uncertain`；
- confidence；
- restlessness index；
- exit risk score；
- backrest angle；
- event timestamps。

默认不上传：

- 连续高分辨率 raw distance waveform；
- 可推断个人作息的长时原始序列；
- 任何视频/音频。

### 3.3 人机界面原则

照护场景 UI 不应做成“炫酷数据中心”而牺牲可用性：

- 夜间低亮度模式；
- 字体大、状态语义明确；
- 告警必须带原因：例如“床面回波在 4.5 秒内回到空床 baseline”；
- 必须显示传感器不可用/不确定，而不是假装在线。

## 4. 算法：在床状态、restlessness 与靠背姿态

### 4.1 共享信号层

NightGuard 复用 `RobustDistanceTracker`：

1. valid-range/dropout audit；
2. 三点中值/Hampel 风格异常抑制；
3. 恒速 Kalman range+velocity；
4. innovation gating + corroborated raw-echo transition recovery；
5. 窗口特征和 run-length change evidence。

夜间数据的特点是慢趋势、长持续时间和低频大事件，因此必须把持续 oscillation、单调 level transition 和少数 specular/background echo jump 分开，而不是只看普通 RMS。

### 4.2 restlessness index

原始 movement power 会把“从躺下到坐起”的大趋势也当作活动，导致指数虚高；普通 RMS 也会被 1–2 秒的 specular beam miss 污染整整一个窗口。当前实现改用**上裁剪一阶差分功率**作为振荡活动证据：

```text
δ_i = (r_i - r_{i-1}) × expected_dt / (t_i - t_{i-1})
trimmed_rms_delta = sqrt(mean(lowest 80% of δ_i²))
noise_floor = min(0.8, 0.48 × measurement_noise_cm)
oscillatory_activity = clamp(
  100 × (trimmed_rms_delta - noise_floor) / (1.55 - noise_floor),
  0, 100
)
```

这里的关键不是“更复杂的滤波”，而是估计量语义不同：持续翻身会留下许多中等幅度 delta；短暂滚出波束/背景 echo 只产生少数大跳变，落在被裁剪的上尾。`measurement_noise_cm` 优先来自空场景校准的 MAD 噪声估计，合成 stress fixture 则显式携带对应噪声尺度；安静传感器噪声因此不再被伪装成低强度 restlessness。

当前语义被刻意拆开：

- `restlessness_index` 只在 `occupied_quiet / occupied_moving` 这类躺卧占用状态中输出，表示翻来覆去/gross movement proxy；
- `occupied_transition` 的 residual 主要由坐起/离床 level change 造成，因此记为转移证据，restlessness 归零；
- `sit_up` 不是睡眠 restlessness。相同 residual 会保留为 `postural_activity_index`，用于解释坐起后的不稳定/躁动风险，但不混入睡眠 restlessness 指标；
- `1.55 cm/sample` full-scale 与 `0.48 × measurement_noise` noise floor 是当前合成/台架启发值，必须用真实夜间数据重新标定；它们不是临床或睡眠医学阈值。

这解决了一个常见伪指标问题：如果把单调坐起趋势也算作 restlessness，系统会把“正在发生高风险转移”误报成“睡眠质量差/翻身多”，既误导 UI，也污染后续个性化 baseline。

### 4.3 床状态转移

当前状态：

| state | 含义 | 主要证据 |
|---|---|---|
| `empty_bed` | 初始/未占用空床 | range 接近 empty baseline |
| `occupied_quiet` | 在床且低活动 | range 偏离 empty，residual 低 |
| `occupied_moving` | 在床且活动增强 | upper-trimmed oscillatory delta 超过噪声自适应阈值 |
| `occupied_transition` | 在床但正在发生体位/距离 level transition | 显著 slope + run-length change evidence；不计入 restlessness |
| `sit_up` | 坐起趋势 | range 接近 sit-up level 并持续 |
| `out_of_bed` | 离床后床面仍为空 | occupied episode 后 echo 回到 empty baseline，latch 保持 |
| `uncertain` | 有效回波不足 | valid ratio 低 |

关键工程语义：`out_of_bed` 是一个 **latched care state**，不是“此刻床为空”的瞬时观测。只要床仍为空且此前有人在床，它就应保持，直到重新检测到占用。否则照护者会看到状态从“离床”退化成“空床”，误以为风险解除。

当前实现进一步把“瞬时 echo”与“照护语义上的在床”分开：

- 非空 echo 必须持续积累到 `bed_entry_confirm_seconds`（默认 10 s）才成为 confirmed bed occupancy；短暂护理/路过/弯腰整理床面只进入 `uncertain` 候选，不会制造后续的 false out-of-bed。
- 空床 echo 必须持续 `exit_confirm_seconds`（默认 2 s）才触发 latched `out_of_bed`；翻身短暂滚出波束或几秒 specular miss 不应拉警报。
- candidate timer 同样在确认阈值附近截顶；它是 contiguous-evidence timer，不是从系统启动开始积分的永久记忆。
- 根本边界仍然存在：如果有人在空床波束内停留超过确认时长，单点超声无法区分“护理人员/物体”与“真实上床者”。该设计只能降低短时干扰误报，不能消灭长时遮挡 ambiguity。

### 4.4 坐起/离床风险分数

当前原型 risk score 是可解释启发组合：

- `sit_up` 基线风险较高，并随持续时间增加；
- `occupied_moving` 根据 restlessness 与 change posterior 增加；
- `out_of_bed` 直接高风险；
- `uncertain` 中等风险但不强告警。

后续应改为 cost-sensitive classifier/calibrator：

```text
P(critical transition | features, history, uncertainty)
```

并以错过的离床事件和每小时误报数共同优化。

### 4.5 靠背/床架姿态

如果传感板附着在靠背/床架上：

```text
backrest_angle_t = pitch_t - pitch_baseline
```

这是**直接测量被附着物姿态**。它可以帮助：

- 判断靠背是否被抬起；
- 解释超声波束几何变化；
- 检测床架/传感器被碰撞或移位；
- 在护理床/升降床场景中形成真正高价值融合。

限制：靠背角不是人体躯干角；两者只能相关，不能混用。

## 5. 落地：系统架构与数据契约

### 5.1 实时链路

```text
STC32 ultrasonic + IMU
  → serial gateway
  → RobustDistanceTracker
  → NightGuard scenario engine
  → local state/event store
  → caregiver dashboard / ThingsPanel events
```

配置：

```json
"scenario": {
  "profile": "nightguard_backrest",
  "overrides": {
    "empty_distance_cm": 165.0,
    "lying_distance_cm": 116.0,
    "situp_distance_cm": 84.0
  }
}
```

真实部署中这些值必须来自安装向导，而不是手工猜。

### 5.2 安装校准与真人数据闭环

空场景校准已在 bridge 中实现。对 NightGuard，空床 median baseline 会映射为：

```text
empty_distance = empty
lying_distance = empty × 0.70
situp_distance = empty × 0.51
```

同时 roll/pitch 写入 mount/backrest baseline。显式用户 overrides 优先级高于比例缩放：如果护理床安装工程师已经实测 lying/sit-up distance，不应被自动校准覆盖。

限制：`0.70 / 0.51` 只是第一版几何 prior，不是临床或跨床型常数。真实部署必须用标注 replay 数据重新拟合，并分别报告顶棚、侧装、斜装几何。

采集/replay 工具：

```bash
./scripts/collect_labeled_samples.sh nightguard_backrest annotations/night_trial01.jsonl \
  --interactive --duration 300 --rate-hz 2 \
  --labels empty_bed,lying,occupied_moving,sit_up,out_of_bed \
  --mount 'ceiling over bed center'
PYTHONPATH=. ./.venv/bin/python -m focusmate.replay annotations/night_trial01.jsonl
```

默认 `annotations/` 被 gitignore。夜间真人数据尤其敏感，不应为了凑 benchmark 上传到公开仓库。

### 5.3 建议 MQTT telemetry

- `scenario_state` / `scenario_state_label`；
- `scenario_confidence`；
- `scenario_restlessness_index`；
- `scenario_backrest_angle_deg`；
- `scenario_risk_score`；
- `scenario_cp_posterior`；
- `filtered_distance`；
- `valid echo ratio` / mount diagnostics。

事件：

- `scenario_state_change`；
- `sit_up_confirmed`；
- `out_of_bed`；
- `sensor_occlusion_suspected`；
- `mount_baseline_changed`。

## 6. 监看：照护闭环指标

### 6.1 实时监看

| 指标 | 用途 |
|---|---|
| valid echo ratio | 判断遮挡/安装问题 |
| filtered distance + velocity | 观察坐起/离床趋势 |
| residual RMS / restlessness | 夜间活动趋势 |
| short-run posterior mass | 结构变化提示 |
| state age | sit-up 或 out-of-bed 持续多久 |
| backrest angle | 解释几何变化 |
| alert acknowledgement time | 照护闭环是否真的响应 |

### 6.2 离线评价

照护场景绝不能只报 accuracy。必须报告：

- sit-up detection recall / precision；
- out-of-bed detection recall / precision；
- detection latency distribution；
- false alerts per bed-night；
- missed critical transitions per bed-night；
- restlessness trend 与人工标注/actigraphy 的相关性；
- 不同床高/被褥/睡姿/体型下性能差异；
- 传感器遮挡、移位、线材松动的自检召回率。

### 6.3 当前合成 fixture 结果

当前确定性 fixture：

- strict bed occupancy accuracy：`0.972`；
- decision-only bed occupancy accuracy：`1.000`，coverage：`0.969`；
- exit latency：`0.5 s`（相对于床面完全为空标签）；
- false exit frames：`0`；
- sit-up detected：`true`；
- sit-up first timestamp：约 `101 s`；
- restlessness peak：`90.5 / 100`，发生在 `occupied_moving`；安静段 synthetic sensor noise 被噪声地板压到约 0；`sit_up` 帧的 restlessness 为 0，残余振荡单独作为 postural activity 解释。

当前 3-seed synthetic stress benchmark：

| case | strict occupancy accuracy mean | decision accuracy mean | coverage mean | false exit frames |
|---|---:|---:|---:|---:|
| nominal / high noise | 0.972 | 1.000 | ≈0.965–0.969 | 0 |
| dropout / noise+dropout | 0.966 | 1.000 | ≈0.959–0.963 | 0 |
| bedside walk-bys | 1.000 | 1.000 | ≈1.000 | 0 |
| brief beam miss | 0.925 strict / 1.000 decision | 1.000 | ≈0.925 | 0 |

两个 adversarial case 的含义：

1. `bedside walk-bys`：床 initially empty，两次 6–8 秒床边干扰不得确认 occupancy，也不得产生 out-of-bed latch。
2. `brief beam miss`：confirmed occupant 短暂滚出波束 1.5 s，系统允许 abstain/uncertain，但不得误报离床；恢复后也不得把少数 level jump 当作持续 restlessness。strict accuracy 较低主要来自这些诚实 abstention 帧；decision accuracy 与 coverage 必须一起读。

限制：合成数据没有真实被褥吸收、多人体反射、宠物、护理人员长时间介入、床外跌倒等复杂情况。以上只是 regression evidence，不是照护场景性能证明。

## 7. 验证路线

### Phase A：无人体台架

1. 空床 baseline：不同床高、被褥材质、床单颜色/材质。
2. 枕头/毯子/人体模型：确认反射 envelope。
3. 靠背角度变化：验证 IMU 附着角与超声几何漂移。

### Phase B：受控真人

- 至少 5–10 名参与者；
- 动作脚本：上床、静躺、翻身、坐起、床沿停留、离床、返回；
- 本地标注，不上传视频；
- 分开报告成人/儿童/不同体型。

### Phase C：真实夜间 pilot

- 先 silent mode 运行 7–14 晚，不告警；
- 用人工日记/护理记录校准事件；
- 再进入 caregiver-in-the-loop 告警模式；
- 监测每床夜误报、确认率、关闭率。

## 8. 风险、伦理与合规边界

1. **不是医疗设备**：除非未来走完整合规路径，不应宣称诊断/预防跌倒。
2. **不能确认跌倒**：离床后跌倒发生在床外，当前传感器大概率看不到。
3. **告警疲劳是安全风险**：误报过多会导致照护者忽略真实事件。
4. **隐私敏感等级高**：卧室数据必须最小化、边缘化、可删除。
5. **用户/家属知情**：需要明确说明传感器看到什么、看不到什么。

## 9. 迭代 backlog

### P0

- 把空床/躺卧/坐起比例校准包装成真正的分步安装向导。
- 用 silent-mode 真人夜间 JSONL replay 验证 `out_of_bed` latch、sit-up 提前量和误报率。
- restlessness/postural activity 非线性刻度，避免长时间饱和。

### P1

- 夜间 silent-mode 数据采集与人工标注工具。
- conformal/cost-sensitive alert calibration。
- 靠背角对超声距离的 geometry compensation。

### P2

- 多节点床侧/床尾冗余。
- 毫米波雷达升级路径，用于呼吸/体动/床外跌倒线索。
- 与护士站/家庭通知系统的 supervised escalation 工作流。

## 10. 最终判断

NightGuard 是三个候选中价值最高但责任风险也最高的一条。它真正的技术亮点不是“超声神奇地识别睡眠”，而是两个更扎实的点：

1. 用单点超声对床面占用和 gross movement 做隐私友好的概率代理；
2. 用 IMU **真正测量床/靠背/家具姿态**，把姿态语义从人体误区中解放出来。

如果坚持“趋势 + 预警 + 不确定性感知”，它可以成为有差异化竞争力的照护辅助产品；如果夸大为跌倒确认或医疗级睡眠监测，就会在安全和信任上失败。
