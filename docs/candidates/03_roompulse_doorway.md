# 03. RoomPulse Doorway Energy

> 门口穿越计数、房间占用推断与照明/HVAC 节能闭环。
> 当前定位：商业化闭环最清晰的候选；第一版只做 recommendation/supervised control，不做无保护硬控制。

## 1. 需求：为什么这是普遍且有经济价值的问题

建筑空间里大量能耗浪费来自“没人的房间仍被当作有人”：

- 会议室、办公室、卧室、教室、仓库小间灯常开；
- HVAC/新风按固定时间表运行，而不是按真实 occupancy；
- 摄像头式 occupancy sensing 在住宅、病房、办公室存在隐私阻力；
- 传统 PIR 只能感知运动，久坐/静默人员容易误判为空。

IEA 的建筑能耗资料和 occupancy-based HVAC 控制研究都说明这不是伪需求。对 B 端，价值可以直接折算为 kWh、碳排放、设备运行时长和空间利用率；对家庭用户，价值是舒适与自动化质量。

## 2. 场景：门口单节点几何

### 2.1 推荐安装

传感器安装于门框上方，朝下或略向室内倾斜：

- baseline：无人穿越时测到地面/门洞远端，记为 `d_floor`；
- 人穿越时头部/肩部进入波束，距离显著减小；
- 穿越事件表现为 depletion pulse：`q_t = d_floor - r_t > 0`。

**方向识别不是无条件的。** 单点垂直向下时，进入和离开的波形在理想情况下近似镜像，方向不可辨识。当前方案依赖：

1. 波束略向室内/室外倾斜；
2. 人体进入/离开时穿越波束的几何顺序不同；
3. 安装后标定 enter/exit 模板。

如果现场不能满足这个几何假设，只能输出 crossing count，不能输出可靠 signed occupancy count。

### 2.2 可观测量与边界

| 变量 | 可观测性 | 说明 |
|---|---|---|
| 门口穿越事件 | 强/中强 | depletion 明显、持续时间短，物理特征清楚 |
| 穿越人数（单人通过） | 中强 | 多人并排/抱物/推车会降低可靠性 |
| 穿越方向 | 中/弱 | 依赖倾斜几何与标定；必须输出 confidence |
| 房间 occupancy count | 中 | signed counting 会累计误差，需要周期性校正 |
| 空置时长 | 中强 | count 为零后相对可靠，但仍受漏检影响 |
| 静坐人员存在 | 弱 | 门口传感器看不到房间内部静坐者，只能依赖进入计数 |
| 精确身份/人数 | 不可承诺 | 无身份识别能力 |

## 3. 设计：能源控制产品闭环

### 3.1 控制分级

能源控制不能一上来就直接接管 HVAC：

| 模式 | 行为 | 适用阶段 |
|---|---|---|
| recommendation mode | 只提示“建议 setback/关闭” | 原型和初期 pilot |
| supervised control | 自动控制但有人工 override 和日志 | 小规模可信部署 |
| bounded autonomous | 只在非关键负载上自动执行，HVAC 保持边界 | 成熟后 |
| hard interlock | 安全关键控制 | 不在当前范围内 |

### 3.2 用户体验

- 显示当前状态：`crossing / occupied / vacant_grace / vacant_setback`；
- 显示 occupancy confidence，而不是只给一个计数；
- 显示节能建议的预计依据：空置时长、最近穿越、计数不确定性；
- override 必须简单、可见、可撤销；
- 能源 Dashboard 显示 kWh 估算而不是只显示“智能”。

## 4. 算法：depletion segmentation、方向模板与占用计数

### 4.1 空门洞 baseline

无人时滤波距离缓慢估计 baseline：

```text
B_t = (1 - α)B_{t-1} + αr_t
```

仅当 depletion 很小、确认没有穿越时更新，避免把人体纳入 baseline。

depletion：

```text
q_t = B_t - r_t
```

穿越开始：`q_t ≥ trigger_depletion`；结束：`q_t ≤ end_depletion` 持续一段时间。

### 4.2 事件 segmentation 与 trim

原始事件窗口包含三类样本：

1. pre-trigger baseline；
2. 真正穿越；
3. end-hold baseline。

如果直接用整个窗口估计波形形状，end-hold 会人为改变 peak position，导致方向分类错误。因此当前实现会先按 depletion 显著性 trim 事件窗口，再进行方向特征提取。

### 4.3 波形方向模板匹配

对于向内倾斜的安装几何，合成与直觉模板为：

- enter：fast attack / slow release；
- exit：slow attack / fast release。

把 depletion 归一化时间 `u ∈ [0,1]`， triangular template：

```text
T(u; a) = u/a                         , 0 < u < a
        = 1 - (u-a)/(1-a)             , a ≤ u < 1
```

enter 模板 `a=0.30`，exit 模板 `a=0.70`。计算 Pearson correlation：

```text
ρ_enter = corr(q_observed, T(u;0.30))
ρ_exit  = corr(q_observed, T(u;0.70))
template_margin = ρ_enter - ρ_exit
```

然后结合 slope asymmetry 与 peak position：

```text
direction_evidence = clamp(
  0.72 × template_margin +
  0.18 × slope_asymmetry +
  0.10 × peak_asymmetry,
  -1, 1
)
direction = enter if evidence ≥ 0 else exit
```

为什么用 Pearson correlation：它对幅度 scale 不变，更关注波形相位/形状；比单纯 threshold-crossing slope 更能抵抗 median filter lag 和 segmentation 偏差。

### 4.4 方向置信度、abstention 与 signed occupancy counter

方向分类不再是“非 enter 即 exit”。当前实现先计算：

```text
direction_guess = enter if evidence ≥ 0 else exit
direction_confidence = f(template_margin, slope/peak asymmetry, duration, sample count)
```

只有当 `direction_confidence ≥ min_direction_confidence`（当前默认约 0.55）时才更新 signed count；否则事件标记为：

```text
direction = ambiguous
count_updated = false
```

当前实现还计算 `waveform_span_cm` 与 `shape_quality`。如果 depletion 片段几乎平坦，它更可能是静态遮挡、传感器被贴住或有人长期站在波束内，而不是穿越 pulse。此时 slope/peak/template 的 tie-break 被强制清零，事件输出 `static_obstruction_suspected=true` 并 abstain；max-duration flat segment 还会把 scenario state 置为 `doorway_blocked`（门口遮挡/停留）并阻止节能控制建议。不能因为它持续触发 `max_event_seconds` 就每 10 秒重复伪造一次 enter。

`ambiguous` 事件仍是真实 crossing evidence，可用于 occupancy activity/审计，但不能假装知道方向。这个 abstention 机制比“每次硬猜然后累计错误”更符合能源控制风险。

多人重叠现在也有一阶显式证据，而不是被当成普通单人波形硬分类。系统在 raw/filtered depletion 波形上寻找 peak–valley–peak 结构，输出：

- `estimated_peak_count`；
- `peak_valley_dip_cm`；
- `secondary_peak_ratio`；
- `multi_person_overlap_suspected`；
- `overlap_blocked_count_update`。

当前默认 `overlap_policy=abstain`：如果同向尾随两人合并成一个双峰事件，系统会标记 overlap 并拒绝计数，而不是把两人错算成一人或随机猜方向。这会故意产生 undercount——例如合成 tailgating case 的 final occupancy error 为 2——但在能源控制成本矩阵里，**可审计的保守缺计数**通常比错误 signed count 更容易被人工 correction/后续传感器补救。并排或反方向重叠仍可能在低频采样下不可分；这不是已解决问题，而是被显式暴露的语义边界。

overlap detector 本身也必须抗噪声：当前实现只在 250 ms 级高采样波形上使用 3 点 median 抑制单帧 speckle，并用默认 1 s 的最小 peak separation 合并过近局部峰；在 500 ms 采样下不过度平滑，因为那会抹掉真实尾随波谷。回归用例覆盖了“高噪声单人穿越不得伪造 overlap”和“尾随双人仍需 block count update”两个方向，避免只优化一侧。

计数更新：

```text
enter → count += 1
exit  → if count > 0: count -= 1
        else: count stays 0 AND count_mismatch_count += 1
```

第三点很关键：空房间中出现 exit 意味着此前漏掉 enter，或本次 exit 是误判。若只是 `max(0, count-1)` 静默 clamp，就会把 signed-count drift 藏起来。当前实现会：

1. 增加 `count_mismatch_count`；
2. 把 `occupancy_count_trusted` 置为 false；
3. 将 occupancy confidence 压低到低信任区；
4. 阻止 `energy_control_recommendation`；
5. 等待运维者通过 `reset_occupancy` 显式校正。

`reset_occupancy` 不是自动漂移修正假装传感器看到了房间内部；它是人工主权操作。reset 会清零 mismatch、恢复基础 trust，但 vacancy clock 会保守地重新开始，因为人工只证明“此刻计数正确”，并不证明房间已经空了多久。

真实系统仍必须处理：

- 门口静态遮挡/人员长时间停留；
- 多人同时穿越；
- 门长时间打开；
- 推车/宠物/物体；
- 漏检导致 count drift；
- 房间有其他出入口。

因此 occupancy count 是**带噪声且需要人工/多传感器校正的状态估计**，不是事实。

### 4.5 vacancy/setback 策略

当前实现：

- `occupied` → `comfort_active`；
- count 为 0 且 vacancy 时间不足 → `grace_hold`；
- vacancy 超过阈值 → `deep_setback`；
- **只有** `deep_setback`、非 crossing、非 uncertain/mount_check、无 count mismatch、occupancy confidence 和 valid echo ratio 达到门槛时，才输出 `energy_control_recommendation`。

这意味着 grace period 只是“不要急着动作”的等待期，不会伪装成控制许可；计数矛盾或安装姿态异常也不会继续给出节能控制建议。

真正节能控制应引入成本模型：

```text
expected_saving = power_kw × vacancy_hours × uncertainty_discount
control_cost   = comfort_risk + switching_cost + occupant_annoyance
act only if expected_saving > control_cost
```

并用 override rate 作为策略是否过度激进的反馈。

### 4.6 cost-aware 计数操作点校准

仓库现在有 `focusmate.policy_calibration` 网格搜索工具，把方向置信度阈值 `min_direction_confidence` 与最小穿越深度 `min_peak_depletion_cm` 当作操作点，而不是拍脑袋常数。当前显式成本矩阵大致是：最终少/多计 1 人 cost 2.0，错误方向决策 1.5，漏检 0.5，matched abstention 0.25，count mismatch 1.0；validation cases 覆盖 nominal、高采样、高速穿越、噪声、浅折返、同向尾随、反向重叠。

当前 2-seed synthetic validation 结果：

- 默认操作点 `confidence=0.55 / peak=45 cm`：weighted cost `17.5791`；
- 当前最优网格点 `confidence=0.70 / peak=45 cm`：weighted cost `14.9050`；
- 结论只应被当作工程 prior：提高方向置信度阈值能减少错误 signed count 的代价，但会增加 abstention；真实阈值必须用 labeled replay 重新拟合。

这不是“自动调参完成”。它是把成本、case weight、abstention 代价和 final occupancy error 放到同一个可审计框架里，避免用单个 accuracy 数字掩盖能源控制的真实风险。

## 5. 落地：实时链路与工程映射

### 5.1 采样率与串口调度

方向模板依赖穿越波形的相位/形状。若只用约 1–2 Hz 全量串口轮询，快速穿越可能只剩 2–3 个有效点，模板 margin 会不稳定。bridge 因此对 `roompulse_doorway` 默认启用 fast-distance 通道：

- distance-only poll 默认约 250 ms；
- 完整帧至少约 800 ms 一次，读取 IMU/环境/按键；
- 中间 fast frame 复用缓存的 IMU/环境字段，但距离是实时新样本；
- 这保持 mount/环境健康信息，同时让穿越 waveform 有足够时间分辨率。

3-seed synthetic stress 对比：

| crossing 速度 / 采样 dt | conditional direction accuracy | abstention mean | mean occupancy error | completion latency |
|---|---:|---:|---:|---:|
| fast crossing @ 0.5 s | 1.000 | 0.083 | 0.180 人 | 5.00 s |
| fast crossing @ 0.25 s | 1.000 | 0.000 | 0.037 人 | 4.31 s |

结论：高频采样确实降低弃权率和事件期计数误差。但这仍是合成波形证据；真实人体步速、停顿、折返和多人重叠必须用标注采集验证。

最新 overlap stress 进一步说明了采样率的边界价值：

| adversarial case | dt | 关键结果 |
|---|---:|---|
| opposite-direction overlap | 0.5 s | conditional direction accuracy 0.500，final occupancy error 1；低频下反方向重叠仍可能错分 |
| opposite-direction overlap | 0.25 s | conditional direction accuracy 1.000，final occupancy error 0，但 mean abstention 约 0.333；高采样让波形证据足够可分，同时仍保留诚实弃权 |
| tailgating enter pair | 0.5/0.25 s | 检测为 1 个 merged overlap event，`overlap_blocked_count_update=true`，final occupancy error 2；这是保守弃权导致的 undercount，不是把双人伪装成可靠单人计数 |
| shallow reversal | 0.5/0.25 s | final occupancy error 0；浅 depletion 折返不再被误算为完整穿越 |

2026-12-23 实机 smoke 还暴露并修复了一个调度问题：固定 200 ms loop tick 会把名义 250 ms fast-distance 实际拖成约 400 ms。改为按下一次 deadline 睡眠后，STC32 实机 51 帧序列 median frame dt 约 `0.257 s`、max `0.265 s`。同一实机静态遮挡场景还暴露了 flat-waveform false enter，已通过 shape-quality abstention 修复；修复后实机状态稳定为 `doorway_blocked`，enter count 保持 0，control intervention 保持 none。这正是“实机 smoke 比合成 fixture 更重要”的原因。

### 5.2 当前代码映射

| 层 | 文件/类 | 状态 |
|---|---|---|
| baseline/depletion | `ScenarioEngine._update_roompulse` | 已实现第一版 |
| event segmentation | `ScenarioEngine._complete_crossing` | 已实现 |
| direction template | `_triangle_template` + Pearson correlation | 已实现 |
| overlap evidence | `estimate_depletion_peak_count` + rate-adaptive impulse suppression + overlap abstention | 已实现；只估计 multiplicity evidence，不声称可靠人数识别 |
| orientation audit | `infer_beam_orientation` in replay | 已实现；用标注 enter/exit 的 signed template margin 给出安装方向建议 |
| occupancy counter | `enter_count/exit_count/occupancy_count` + mismatch/reset | 已实现；空房 exit 不再静默 clamp |
| policy calibration | `focusmate.policy_calibration` | 已实现 synthetic cost-aware grid search |
| energy mode | `comfort_active/grace_hold/deep_setback` | 已实现 |
| 实时 bridge | `focusmate/bridge.py` | 已接入；RoomPulse 默认 250 ms fast-distance |
| 合成验证 | `simulate_roompulse` | 已实现 |

### 5.3 配置

```json
"scenario": {
  "profile": "roompulse_doorway",
  "overrides": {
    "baseline_distance_cm": 210.0,
    "trigger_depletion_cm": 28.0,
    "beam_tilted_inside": true,
    "vacancy_setback_seconds": 180.0
  }
}
```

真实安装必须标定：

- 门高/地面距离；
- 波束倾斜方向；
- enter/exit 波形模板；
- trigger/end depletion；
- 多人/物体异常模板。

离线 replay 现在能辅助波束方向标定：`infer_beam_orientation` 会匹配标注 enter/exit 与检测到的 crossing，排除 overlap/static obstruction/traversal-evidence 不合格样本后，检查 signed template margin 是否与 `beam_tilted_inside` 假设一致。输出包含 usable enter/exit pair count、agreement ratio、confidence 和 `suggested_beam_tilted_inside`。它只给 operator suggestion，不会自动改写安装参数；至少需要有 enter 和 exit 两类样本，不能只看一种方向。

### 5.4 上行数据契约

建议 telemetry：

- `scenario_state`；
- `scenario_confidence`；
- `scenario_occupancy_count`；
- `scenario_occupancy_confidence`；
- `scenario_vacancy_seconds`；
- `scenario_energy_mode`；
- `baseline_distance`；
- `depletion_cm`。

事件：

- `doorway_crossing`：direction、direction confidence、duration、peak depletion、template correlations；
- `scenario_state_change`：occupied/vacant/setback transitions；
- `occupancy_count_uncertain`：计数置信度低于阈值。

## 6. 监看：算法、能源与控制闭环

### 6.1 实时监看

| 指标 | 用途 |
|---|---|
| baseline drift | 检测安装变化/地面遮挡/温度漂移 |
| depletion pulse shape | 判断穿越质量和方向证据 |
| template corr enter/exit | 方向分类可解释性 |
| crossing count rate | 空间使用强度 |
| occupancy confidence | 是否足以驱动控制 |
| vacancy seconds | 节能策略输入 |
| override count/rate | 用户是否否定自动化 |
| actuator command latency | 未来闭环控制健康度 |

### 6.2 离线评价

必须报告：

- crossing precision/recall；
- direction accuracy（分安装几何报告）；
- signed count drift per hour/day；
- final occupancy error；
- false vacancy控制次数；
- kWh saving estimate；
- comfort complaints/override rate；
- 多人、推车、宠物、门半开场景下的 degradation。

### 6.3 当前合成 fixture 结果

当前确定性 fixture：

- truth crossing count：`4`；
- detected crossing count：`4`；
- conditional direction accuracy：`1.000`；
- direction abstention：`0 / 4`；
- mean occupancy error：`0.056` 人；max：`1.0` 人；
- final occupancy count：`0`；
- truth final occupancy count：`0`；
- final occupancy error：`0`。

max occupancy error 为 1 主要来自穿越完成确认延迟期间的瞬时计数滞后；mean 很小说明稳态偏差低。后续评估可以把“事件期 latency error”和“稳态 count drift”拆开，避免把它们混成一个数。

关键限制：这里的方向波形是按“内倾波束 fast/slow 模板”生成的，因此 direction accuracy 高是**自洽 fixture 结果**，不是实际人体门口统计能力证明。真实环境可能出现多人重叠、非匀速穿越、门扇反射、地面材质变化。

## 7. 验证路线

### Phase A：无人门口台架

1. 测空门洞 baseline 稳定性；
2. 不同地面材质/地毯/瓷砖/木地板；
3. 门全开/半开/关门状态；
4. 纸箱/推车/宠物大小物体穿越。

### Phase B：真人受控穿越

- 至少 5 名参与者；
- 不同身高、步速、携带物、衣物；
- 单人 enter/exit 各 50+ 次；
- 双人跟随、并排、停留、折返；
- 安装角度 0°/5°/10°/15°对比，验证方向模板是否随几何稳定。

### Phase C：房间 pilot

1. recommendation-only 运行 1–2 周；
2. 人工/其他 occupancy 参考记录 ground truth；
3. 计算 count drift、override 预测、节能潜力；
4. 只对非关键照明做 supervised control；
5. 达到稳定性后才考虑 HVAC 边界控制。

## 8. 风险与失败模式

1. **方向可辨识性被夸大**：这是最大技术风险。必须把 direction confidence 暴露给用户。
2. **signed count drift**：漏检一次就会长期错误。需要周期性 correction。
3. **多人重叠**：单点波束无法可靠分割并排人体。
4. **宠物/推车/清洁设备**：可能产生类人的 depletion pulse。
5. **HVAC 控制舒适性风险**：误判空置会造成用户强烈反感，必须保留 grace/override。
6. **安全关键负载不可控**：不能控制医院/工业/消防相关关键设备。

## 9. 迭代 backlog

### P0

- 安装方向标定向导：让用户走 enter/exit 各 5 次，自动学习模板符号并写入本地校准。
- 用真实标注穿越 replay 验证 250 ms fast-distance 对真人 waveform 的收益。
- 增加多人重叠/门半开/宠物/推车 fixture。

### P1

- occupancy count drift correction：结合时间表/长期 vacancy/外部 PIR。
- conformal uncertainty for direction classifier。
- energy saving estimator 与 override feedback loop。

### P2

- 双传感器/阵列 doorway beam，提升方向和多人分辨。
- 与房间内部 presence 节点融合，消除“门口计数看不到静坐者”的结构性弱点。
- HVAC demand-control ventilation 的真实接入接口。

## 10. 最终判断

RoomPulse 是三条候选中商业闭环最直观的一条：节能价值可量化，穿越事件物理特征清晰，隐私接受度高。但它的成败取决于是否诚实处理方向识别和计数漂移。正确路线不是宣传“单超声精准人数统计”，而是：

```text
高质量 crossing detection
+ geometry-aware direction inference
+ explicit confidence/abstention
+ drift-aware occupancy estimation
+ supervised energy control
```

如果能做到这条链，RoomPulse 会比普通 PIR occupancy sensor 更有解释力，也比摄像头方案更容易被隐私敏感场景接受。
