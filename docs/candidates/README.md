# FocusMate 三个最完善候选场景：需求—场景—设计—算法—落地—监看

> 状态：v1.1 产品化候选档案，对应当前算法实现、实时 bridge、安装校准、压力 benchmark 与 Scenario Intelligence Lab。
> 日期：2026-12-23。除非明确标注，所有“准确率/延迟”都只来自仓库内确定性合成 fixture 或 synthetic stress benchmark，不代表真实人体、真实床或真实门口性能。

## 0. 选择结论

从 `docs/sensing_scenarios.md` 的 17 个候选中，当前最值得投入的三条产品链是：

| 排名 | 候选 | 一句话价值 | 为什么入选 |
|---:|---|---|---|
| 1 | [FocusMate Desk Copilot](01_desk_copilot.md) | 隐私友好的桌面 presence、屏幕距离与久坐/微休息闭环 | 与现有硬件和 FocusMate 叙事最贴合；单点超声可观测性最强；可快速实机验证 |
| 2 | [NightGuard Bed+Backrest](02_nightguard_backrest.md) | 在床趋势、restlessness、坐起/离床风险与靠背姿态感知 | 照护需求强；超声 + IMU 有互补性；必须严格控制安全声称 |
| 3 | [RoomPulse Doorway Energy](03_roompulse_doorway.md) | 门口穿越计数、房间占用推断、照明/HVAC 节能 | 需求普遍且商业价值清晰；事件物理特征明显；方向识别需几何标定，不能夸大 |

这三个不是“最能宣传”的三个，而是按**需求普遍性、单传感器可观测性、数学模型成熟度、落地闭环、风险控制、监看可验证性**综合评分后的三个。

## 1. 评分矩阵

5 分最好；分数是当前工程判断，不是市场研究结论。

| 维度 | Desk Copilot | NightGuard | RoomPulse |
|---|---:|---:|---:|
| 需求普遍性与紧迫性 | 4.5 | 4.5 | 4.5 |
| 单超声+IMU 可观测性 | 4.5 | 3.8 | 4.2 |
| 数学模型成熟度 | 4.2 | 3.8 | 4.0 |
| 本地低成本落地 | 4.8 | 4.0 | 4.2 |
| 闭环价值/用户可感知收益 | 4.0 | 4.3 | 4.5 |
| 安全/监管风险可控性 | 4.5 | 3.0 | 4.0 |
| 隐私可接受性 | 4.7 | 4.5 | 4.6 |
| 验证闭环容易程度 | 4.6 | 3.5 | 4.0 |
| **加权综合** | **4.46** | **3.86** | **4.20** |

权重：需求 20%，可观测性 20%，数学成熟度 15%，落地 15%，闭环价值 15%，安全 10%，隐私 5%。因此执行顺序保持 **Desk → RoomPulse → NightGuard**，但 NightGuard 的产品差异化和 IMU 融合价值更高，所以仍列前三。

## 2. 共同语义边界

这三份档案都遵守同一条硬边界：

1. 单点超声测的是**波束内最近反射面的距离**，不是人体骨架、关节角或身份。
2. IMU roll/pitch/yaw 测的是**传感器板或被附着物**姿态，不是人体躯干姿态。
3. presence、在床、穿越、活动强度、久坐都是从距离时间序列间接推断的随机变量，必须输出置信度/不确定性。
4. 离床/久坐/过近提示可以是健康与效率辅助；不能承诺医疗诊断、确认跌倒、精确睡眠分期或精确人体姿态重建。
5. 单节点门口方向识别依赖安装几何与标定；无标定时只能输出“穿越事件”，不能声称双向人数统计可靠。
6. `occupancy_count` 是 signed-count 估计，不是事实。发生“空房间 exit”这类计数矛盾时，系统必须降低 trust 并等待人工 reset，而不是静默 clamp 后继续自信控制。

## 3. 统一算法栈

三条链共享同一套边缘推断底座：

```text
raw serial samples
  → protocol validation / timestamp alignment
  → valid-range and dropout audit
  → 3-sample median / Hampel-style outlier suppression
  → constant-velocity Kalman range+velocity estimation
  → innovation gating with persistent-transition recovery
  → window features: range / RMS delta / slope / detrended residual RMS
  → Bayesian run-length change evidence + CUSUM audit
  → scenario-specific duration/state logic
  → confidence / risk / intervention
  → local dashboard + ThingsPanel telemetry/events
```

实现位置：

- `focusmate/dsp.py`：鲁棒距离跟踪、恒速 Kalman、窗口特征、BOCPD 风格 run-length posterior、CUSUM。
- `focusmate/scenario_engine.py`：三个 scenario profile 与状态/事件推断。
- `focusmate/calibration.py`：空场景 baseline、噪声与安装姿态校准。
- `focusmate/simulation.py`：确定性合成场景、评价指标、浏览器 demo catalog。
- `focusmate/benchmark.py`：多 seed、噪声/outlier/dropout/baseline drift/穿越速度 stress benchmark。
- `focusmate/collection.py` + `focusmate/replay.py`：真实标注采集 JSONL 与离线 replay 评价闭环。
- `focusmate/bridge.py`：实时串口样本接入 scenario engine，并将结果写入本地 state 与 MQTT telemetry。
- `web/lab.html` / `web/lab.js` / `web/lab.css`：Scenario Intelligence Lab 展示层。

## 4. 当前实现状态

### 已完成 v1.1

- 三个场景 profile 已进入实时 bridge。
- 空场景安装校准可捕获、保存、加载并按 profile 应用；用户显式 overrides 优先于校准比例缩放。
- RoomPulse 默认启用 250 ms 高频超声采样；IMU/环境量以低频完整帧缓存合并，不为方向波形牺牲安装健康信息。
- dropout valid-ratio、NIS/outlier、mount self-check、方向低置信 abstention、signed-count mismatch/reset 均已实现并有回归测试。
- deep setback 之前不会输出 `energy_control_recommendation`；grace period 不伪装成控制许可。
- Desk occupancy 改为 contiguous duration-confirmed 状态层；短暂路人经过只进入 `uncertain`，不再被 EMA 直接提升为在座。
- NightGuard 改为 confirmed-entry/confirmed-exit 床状态机；床边短干扰不产生 out-of-bed latch，短暂 beam miss 不误报离床。
- RoomPulse shallow-reversal gate、static-obstruction shape gate、multi-person peak/overlap evidence 与 abstention 已实现；同向尾随双人不再被伪装成可靠单人计数。
- RoomPulse replay 可从标注 enter/exit 的 signed template margin 推断安装波束方向建议；cost-aware operating-point grid search 已生成 `web/data/policy_calibration.json`。
- 共享 tracker 现在把“两个连续 raw echo 紧密一致且共同偏离滤波水平”识别为 corroborated nearest-reflector transition，在第二个 corroborating sample 恢复，而不是多停留一个 stale-gate 样本；孤立 specular jump 仍被抑制。
- NightGuard restlessness 改为 noise-adaptive upper-trimmed delta index：短暂 beam miss 不再污染后续 5 秒窗口，安静 sensor noise 也不伪装成睡眠活动。
- Scenario Intelligence Lab 已由浏览器 CDP 验证：桌面/移动无 console error、无 `undefined/NaN`、keyboard roving tabs 可用、reduced-motion/reduced-transparency/high-contrast media 生效，前景 rAF 约 165 fps（测试机 Chrome/1440×1000）。
- 合成 fixture 与 stress benchmark 均已生成到 `web/data/`。
- 真实标注数据采集与 replay 工具已实现；默认 `annotations/` 被 gitignore，避免误提交真人数据。
- 当前单元测试：60/60 PASS。

## 5. 当前 deterministic fixture 指标

运行：

```bash
PYTHONPATH=. python3 -m focusmate.simulation
PYTHONPATH=. ./.venv/bin/python -m unittest discover -s tests -v
```

`strict accuracy` 把 abstain/uncertain 帧也算作未正确决策；`decision accuracy` 只在系统给出语义决策时计分，必须和 coverage 一起读。

| 场景 | 指标 | 当前值 | 解释 |
|---|---|---:|---|
| Desk | strict / decision presence accuracy | 0.982 / 1.000 | 合成 fixture 中在座/离开帧分类；coverage 0.980 |
| Desk | close latency | 1.5 s | 从近距离 episode 开始到确认状态；包含滤波与确认延迟 |
| Desk | false close / false occupied frames | 1 / 0 | close release 的单一边界帧仍需确认延迟；occupancy 不错认 |
| Desk | sedentary transition events | 1 | 演示压缩时长下检测到一次低活动持续状态 |
| NightGuard | strict / decision occupancy accuracy | 0.972 / 1.000 | coverage 0.969；abstention 不伪装成决策 |
| NightGuard | exit latency / false exit frames | 0.5 s / 0 | confirmed-exit dwell 后的合成结果 |
| NightGuard | sit-up detected | yes | 能在坐起过渡后进入 sit_up 状态 |
| NightGuard | restlessness peak | 90.5 / 100 | noise-adaptive robust index；仍需真实夜间数据重新标定 |
| RoomPulse | crossing count | 4 / 4 | 合成四次穿越全部检出 |
| RoomPulse | conditional direction accuracy | 1.000 | 只对方向置信度足够的 decision 计分；abstention 单独报告 |
| RoomPulse | direction abstention rate | 0.000 | 当前 nominal fixture 未弃权；overlap/fast stress 会暴露弃权 |
| RoomPulse | final occupancy error | 0 | 合成序列最终计数正确 |
| RoomPulse | mean/max occupancy error | 0.054 / 1.0 人 | 误差主要来自穿越完成确认延迟期间的瞬时计数，不代表长期稳态偏差 |

这些数字的价值是防止算法回归，而不是宣传材料。真实宣称必须等人体与房间采集验证。

## 6. Synthetic stress benchmark

运行：

```bash
PYTHONPATH=. python3 -m focusmate.benchmark --output web/data/stress_benchmark.json
```

当前 3 seeds × 多 stress case 的关键结果：

| 场景 / case | 结果 | 解释 |
|---|---|---|
| Desk nominal / high noise / dropout / noise+dropout | strict accuracy 0.982；decision accuracy 1.000；coverage 0.980 | 在当前合成噪声包络内决策层稳定；coverage 与 abstention 同时报告 |
| Desk brief passers-by | strict/decision accuracy 1.000；false occupied 0；coverage ≈0.991 | 4–6 秒路人经过不再被确认为在座 |
| NightGuard nominal/high-noise | strict 0.972；decision 1.000；false exit 0 | 高噪声下仍有边界 abstention，但不误报离床 |
| NightGuard dropout/noise+dropout | strict 0.966；decision 1.000；false exit 0 | dropout 影响 coverage，不制造 catastrophic exit false alarm |
| NightGuard bedside walk-bys | strict/decision 1.000；false exit 0 | 床边短干扰不会形成 out-of-bed latch |
| NightGuard brief beam miss | strict 0.925；decision 1.000；coverage 0.925；false exit 0 | 短暂滚出波束会诚实 abstain，但不误报离床 |
| RoomPulse fast crossing @ 0.5 s | conditional direction accuracy 1.000；abstention mean 0.083；mean occupancy error 0.180 | 系统宁愿弃权也不强判，但计数误差暴露采样率限制 |
| RoomPulse fast crossing @ 0.25 s | abstention 0；mean occupancy error 0.037；completion latency 4.31 s vs 5.00 s | 证明 250 ms 高频超声通道对方向波形有实际算法价值 |
| RoomPulse opposite overlap @ 0.5 s | direction accuracy 0.500；final occupancy error 1 | 低频下反方向重叠仍是硬边界 |
| RoomPulse opposite overlap @ 0.25 s | direction accuracy 1.000；final occupancy error 0；abstention mean ≈0.333 | 高采样显著提高可分性，但仍保留诚实弃权 |
| RoomPulse tailgating pair | 1 个 merged overlap event；count update blocked；final occupancy error 2 | 保守弃权造成可审计 undercount，优于把双人伪装成可靠单人计数 |
| RoomPulse shallow reversal | final occupancy error 0 | 浅折返不再被误计为完整穿越 |

关键工程结论：RoomPulse 的 250 ms fast-distance mode 不是性能噱头，而是方向模板可辨识性的采样率前提；如果只能 1 Hz 全量轮询，方向分类应更保守甚至禁用 signed count。

## 7. 三条链的共同产品原则

1. **先解释，再告警**：每个状态必须能回答“为什么这么判断”：距离、变化点、持续时间、valid echo ratio、安装角。
2. **先建议，后控制**：尤其 HVAC/照护场景，第一版只做 recommendation/supervised control，不做无人工 override 的硬控制。
3. **隐私默认最小化**：边缘完成推断；云上传状态、分数、事件和诊断，不上传连续原始波形，除非用户明确开启调试模式。
4. **告警成本不对称**：离床漏报代价高，久坐误报代价低但会造成疲劳；不能用同一个阈值哲学。
5. **可逆标定**：空场景 baseline、安装角、波束方向、门槛都需要安装向导和周期性自检。
6. **不确定性可行动化**：低置信方向 abstain；计数矛盾要求人工 reset；回声质量不足禁止节能控制建议。

## 8. 数据闭环工具

采集（本地 JSONL，默认不入库）：

```bash
./scripts/collect_labeled_samples.sh desk_copilot annotations/desk_trial01.jsonl \
  --duration 120 --rate-hz 2 \
  --schedule 0=away,20=present,60=too_close,90=present,110=away \
  --operator MuKo --mount 'monitor lower edge'
```

交互标注模式下数字键 1–9 可切换 label，`q` 结束。回放评价：

```bash
PYTHONPATH=. ./.venv/bin/python -m focusmate.replay annotations/desk_trial01.jsonl
```

详细标签 ontology 与 train/calibration/test 规则见 [../data_collection.md](../data_collection.md)。

## 9. 下一步 P0/P1

1. 用真实采集数据重新标定 presence/close/doorway template/bed state 参数。
2. 把 replay 的 beam-orientation suggestion 包装成安装方向标定向导：让用户走 enter/exit 各 5 次，operator 确认后写入本地配置。
3. 门半开、宠物/推车和床边坐卧边界 fixture；多人 overlap 需要真实 waveform 检验当前 peak–valley 证据。
4. 用 labeled replay 替换 synthetic validation，重新跑 cost-aware operating-point calibration；逐步引入 conformal/online calibration。
5. 多节点 `node_id` 抽象，避免后续多传感器时重构协议。
6. 真实 MQTT/ThingsPanel 云端字段和 command schema 验证。

## 10. 阅读顺序

1. [01 Desk Copilot](01_desk_copilot.md)
2. [02 NightGuard Bed+Backrest](02_nightguard_backrest.md)
3. [03 RoomPulse Doorway Energy](03_roompulse_doorway.md)
4. 回到 [17 场景总研究](../sensing_scenarios.md) 查看论文与长线路线。
