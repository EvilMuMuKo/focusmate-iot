# FocusMate 真实标注数据采集与 Replay 协议

> 目的：把算法从“合成 fixture 能跑”推进到“真实安装、真人动作、真实失败模式可证伪”。本文件是数据采集契约，不是性能声明。

## 1. 隐私原则

1. 只记录超声距离、IMU、环境和少量按键/设备状态；不记录图像、音频、姓名、身份或可定位信息。
2. 默认输出到 `annotations/`；该目录已 gitignore，不得为了示例直接提交真人数据。
3. 操作员 label 应使用抽象标签（如 `present`），不要写入真实姓名、病历、房间号或身份信息。
4. 若未来需要分享数据，先做脱敏、聚合、时间戳归一化和参与者授权确认。
5. 视频只能作为本地辅助标注参考；默认不上传、不入库。

## 2. JSONL schema

采集器输出 append-only JSONL，每行一个对象：

| type | 含义 | 关键字段 |
|---|---|---|
| `metadata` | 会话元信息 | `schema_version/profile/operator/mount/rate_hz/privacy_boundary` |
| `label_event` | 标注切换或人工事件 | `ts/elapsed_seconds/label/source` |
| `sample` | 一帧传感样本 | `ts/elapsed_seconds/label/sample` |
| `collection_error` | 采集错误 | `error` |
| `summary` | 会话摘要 | `samples/label_counts/valid_distance_ratio/distance_min/max` |

`sample` 内保留原始串口字段，包括 `distance/roll/pitch/yaw/temp/humidity/pressure/key` 等；离线 replay 会重新经过 `RobustDistanceTracker` 和 scenario engine，而不是复用采集时的任何在线推断结果。

## 3. 采集命令

### Desk Copilot：固定脚本标注

```bash
./scripts/collect_labeled_samples.sh desk_copilot annotations/desk_trial01.jsonl \
  --duration 120 --rate-hz 2 \
  --schedule 0=away,20=present,60=too_close,90=present,110=away \
  --operator MuKo \
  --mount 'monitor lower edge, beam toward torso/head space'
```

建议动作：

1. `away`：离开座位，保持 20 秒；
2. `present`：正常坐姿工作；
3. `too_close`：明显前凑但保持安全舒适；
4. `present`：恢复正常距离；
5. `away`：离开。

### NightGuard：交互标注

```bash
./scripts/collect_labeled_samples.sh nightguard_backrest annotations/night_trial01.jsonl \
  --interactive --duration 300 --rate-hz 2 \
  --labels empty_bed,lying,occupied_moving,sit_up,out_of_bed \
  --mount 'ceiling above bed center' \
  --notes 'controlled rehearsal, no medical use'
```

交互模式中数字键 1–5 对应 label，`q` 结束。建议动作顺序：空床 → 上床静躺 → 翻身/移动 → 坐起 → 离床 → 返回。

### RoomPulse：穿越标注

```bash
./scripts/collect_labeled_samples.sh roompulse_doorway annotations/door_trial01.jsonl \
  --interactive --duration 180 --rate-hz 4 \
  --labels vacant,occupied,enter_event,exit_event \
  --mount 'door header, beam tilted inside 10 degrees'
```

当前 replay 的二分类评价主要使用 `vacant/occupied`。`enter_event/exit_event` 可先作为审计标注；后续应扩展为事件级 cross/direction precision-recall 评估，而不是只看逐帧 occupancy。

## 4. Replay 与指标

```bash
PYTHONPATH=. ./.venv/bin/python -m focusmate.replay annotations/desk_trial01.jsonl
```

默认输出：

```text
annotations/desk_trial01.inference.jsonl
```

其中最后一行 `metrics` 包括：

- `binary_labeled_frames`：可映射为 occupied/vacant truth 的帧数；
- `binary_scored_frames`：引擎给出非 uncertain 判断的帧数；
- `binary_uncertain_frames`：引擎 abstain 的帧数；
- `binary_accuracy/precision/recall`；
- `confusion`；
- `valid_distance_ratio`；
- `event_count`；
- `final_state`。

uncertain 不计入 accuracy 分母是刻意的：系统“拒绝判断”不能被偷偷算作正确，也不能和强判错误混为一谈。报告时必须同时给出 uncertain ratio。

## 5. Train / calibration / test 规则

为了避免“用测试集调参然后宣称泛化”：

1. **train/dev**：用于观察波形、选择特征和模型结构；
2. **calibration**：用于阈值、时间常数、conformal/cost-aware 参数；
3. **test**：冻结后只评估一次或少量预注册评估；
4. 优先使用 leave-one-person-out、leave-one-room-out、leave-one-mount-out；
5. 每个场景至少保留一个完全未触碰的 installation。

最低首轮目标不是大样本，而是可证伪：

| 场景 | 最小受控采集 |
|---|---|
| Desk | 3 人 × 2 桌面 × 3 sessions，含前凑/离开/静止/正常微动 |
| NightGuard | 3 人 × 2 床高/床型 × 完整动作脚本，先 silent mode |
| RoomPulse | 3 人 × 2 门宽/安装角，enter/exit 各 30+ 次，另含停顿/折返/双人跟随 |

## 6. 必须记录的失败模式

- Desk：水杯/书本/椅背遮挡、多人从旁边经过、用户趴桌但反射点不是头部；
- NightGuard：被褥吸收、坐床边、护理人员介入、宠物上床、床架角度变化；
- RoomPulse：双人并排、前后跟随、门口停留、折返、抱物/推车、门半开、地面材质变化。

这些失败模式比平均准确率更重要：它们决定阈值、abstention、安装向导和是否需要多节点/毫米波升级。

## 7. 当前限制

- replay v1 只做 binary occupied/vacant frame-level 指标；事件级 latency、direction precision/recall、count drift per hour 还需要进一步实现。
- 交互标注依赖操作员反应，事件边界会有数百毫秒到秒级误差；后续应支持 post-hoc label correction。
- 4 Hz 采集仍低于真正超声 raw echo 级别；它适用于产品级距离帧，不适合研究雷达式微多普勒或呼吸波形。
