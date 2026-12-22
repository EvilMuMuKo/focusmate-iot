# FocusMate IoT

FocusMate 是一个隐私优先的超声波 + IMU 智能感知原型。它不拍摄人体、不录音，而是用低成本距离时间序列和传感器安装姿态，构建三条可落地、可监看、可证伪的产品链：

1. **FocusMate Desk Copilot**：桌面 presence、屏幕距离过近、久坐/微休息闭环；
2. **NightGuard Bed+Backrest**：在床/离床趋势、restlessness、坐起风险、靠背或床架姿态；
3. **RoomPulse Doorway Energy**：门口穿越、方向推断、房间 occupancy、照明/HVAC 节能建议。

> 课程原型定位：STC32/iot-dev 传感器节点 → macOS 本地边缘网关 → ThingsPanel（华为云 ECS）→ 后续华为云 MaaS/AI Agent 智能分析。

## 关键语义边界

- 超声波测距测量的是波束内**最近反射面**距离，不直接等同于人体躯干、眼睛或骨架位置。
- IMU 的 roll/pitch/yaw 是**传感器板或被附着物**姿态，不是人体关节或坐姿角度。
- presence、在床、穿越、restlessness、久坐都是概率代理变量；系统必须输出 confidence，并在证据不足时 abstain。
- RoomPulse 的 signed occupancy count 会发生漂移；空房间 exit 等计数矛盾会被显式标记，不能静默 clamp 后继续自信控制。
- 本项目不做医疗诊断、不承诺确认跌倒、不声称精确人体姿态重建。

## 架构

```text
┌────────────────────┐  USB CDC 115200   ┌────────────────────────┐
│ STC32/iot-dev node │ ────────────────▶ │ FocusMate local bridge │
│ ultrasonic + IMU   │  GET/SET/BEEP     │ Python + serial + MQTT │
│ AHT30 + BMP280     │ ◀──────────────── │ DSP + scenario engine  │
└────────────────────┘                   │ localhost dashboard    │
                                         └──────────┬─────────────┘
                                                    │ MQTT QoS1
                                                    ▼
                                          ┌────────────────┐
                                          │ ThingsPanel    │
                                          │ telemetry      │
                                          │ attributes     │
                                          │ events/commands│
                                          └────────────────┘
```

本地入口：

- 实时硬件 dashboard：`http://127.0.0.1:8787/`
- Scenario Intelligence Lab：`http://127.0.0.1:8787/lab`

Lab 不只播放 nominal demo：每个候选还内置 adversarial evidence fixtures（路人短经过、床边干扰、短暂滚出波束、浅层折返、同向尾随、对向重叠 250ms），用来直接审阅“为什么确认、为什么弃权、为什么阻止计数”。为保持首屏性能，`scenario_demos.json` 只嵌入轻量 fixture metadata；完整 adversarial waveform 独立为 `scenario_adversarial.json` 并在浏览器空闲/首次选择时懒加载。

## 三条候选链路与文档

完整“需求—场景—设计—算法—落地—监看”档案：

- [候选总览与当前 benchmark](docs/candidates/README.md)
- [01 Desk Copilot](docs/candidates/01_desk_copilot.md)
- [02 NightGuard Bed+Backrest](docs/candidates/02_nightguard_backrest.md)
- [03 RoomPulse Doorway Energy](docs/candidates/03_roompulse_doorway.md)
- [真实标注采集与 replay 协议](docs/data_collection.md)
- [17 类场景与前沿模型总研究](docs/sensing_scenarios.md)

## 硬件与协议

已按课程终端实测：

- MCU：STC32G144K246 / Ai8051U 教学终端
- USB：STC USB Serial，macOS 通常枚举为 `/dev/cu.usbmodem*`
- 串口：115200 8N1，命令-应答文本协议
- 查询：`PING`、`STATUS`、`GET UID|TEMP|PRESS|DIST|ACC|GYRO|EULER|KEY`
- 控制：`SET LED`、`SET KSTATE`、`SET LEDALL`、`BEEP <ms>`、`RESET`

注意：`GET ENV` 会返回两行数据；本网关使用单行响应命令（`GET TEMP`、`GET PRESS` 等）做同步轮询，避免响应错位。

## 快速开始

```bash
git clone <this-repo-url>
cd focusmate-iot
./scripts/setup.sh
cp config.example.json config.local.json
chmod 600 config.local.json
# 编辑 config.local.json，填入 ThingsPanel/MQTT 连接信息
./scripts/probe.sh
./scripts/run.sh
```

`config.local.json` 已在 `.gitignore` 中，切勿提交真实 API key、MQTT username/password 或 voucher。

## Scenario profile 与安装校准

`config.local.json` 示例：

```json
"scenario": {
  "profile": "desk_copilot",
  "fast_distance": "auto",
  "distance_poll_interval_ms": 250,
  "overrides": {}
}
```

可选 profile：

- `desk_copilot`
- `nightguard_backrest`
- `roompulse_doorway`

RoomPulse 默认启用 fast-distance 通道：distance-only 采样约 250 ms，完整 IMU/环境帧至少约 800 ms 一次。这样既不牺牲安装健康信息，也能保留穿越 waveform 的方向模板细节。

空场景校准通过 dashboard 或本地 API 启动：

```bash
curl -s -X POST http://127.0.0.1:8787/api/control \
  -H 'Content-Type: application/json' \
  -d '{"action":"start_calibration","duration_seconds":8}'
```

校准结果写入 `calibration.<profile>.local.json`（0600，默认不入库）。空场景距离取 median，噪声用 MAD 估计，roll/pitch/yaw 取 median。显式用户 overrides 优先于自动比例缩放。

## ThingsPanel 设备 provisioning

如果平台已有课程设备模板（`device_config_id`），可用脚本创建或复用设备并生成本地配置：

```bash
export THINGSPANEL_API_KEY='<do-not-commit>'
python3 scripts/provision_thingspanel_device.py \
  --base-url 'http://<ECS_IP>:8080' \
  --device-config-id '<DEVICE_CONFIG_ID>' \
  --device-number '<MCU_UID>' \
  --output config.local.json
```

脚本只会输出设备 ID/编号等非密钥信息；MQTT voucher 会写入 `config.local.json`（0600），不会打印到终端。

## MQTT 契约

上行：

- `devices/telemetry`
- `devices/attributes/{mid}`
- `devices/event/{mid}`
- `devices/command/response/{mid}`

下行订阅：

- `devices/command/{device_number}/+`
- `devices/attributes/set/{device_number}/+`
- `devices/attributes/get/{device_number}`
- `devices/telemetry/control/{device_number}`

主要遥测键：

- 课程模板兼容：`temperature/humidity/pressure/altitude/distance/accel_x/y/z/gyro_x/y/z/roll/pitch/yaw/key0/key1/led1..4/imu_ok/env_ok/online`
- FocusMate 派生：`filtered_distance/presence_code/posture_code/focus_score/sedentary_seconds/distance_valid/too_close/mount_tilted/alert_music_playing`
- Scenario 派生：`scenario_profile/scenario_state/scenario_state_label/scenario_confidence/scenario_score/scenario_risk_score/scenario_cp_posterior/scenario_intervention`
- RoomPulse 追加：`scenario_occupancy_count/scenario_occupancy_confidence/scenario_count_mismatch_count/scenario_occupancy_count_trusted/scenario_vacancy_seconds/scenario_energy_mode/scenario_doorway_blocked`
- NightGuard 追加：`scenario_restlessness_index/scenario_postural_activity_index/scenario_backrest_angle_deg`

命令：

- `beep`：`{"ms": 120}`
- `set_led`：`{"led": 2, "value": 1}`
- `set_led_all`：`{"value": 0}`
- `get_sensor`：`{"sensor": "DIST"}`
- `query_all`：`{}`
- `play_alert_music`：`{}`
- `start_calibration`：`{"duration_seconds": 8}`
- `reset_occupancy`：`{"count": 0}`

## 千本樱风格警告音

调研结论：公开曲谱资料通常把《千本桜》记为 D minor/F major、4/4，速度约 154 BPM。项目内置的是一个**短开场动机风格 excerpt**，参考简化数字谱中 `5-5-2-1-2-1` 与 `4-3` 下行收束的轮廓，并非完整歌曲转录；公开仓库不放完整商业歌曲谱。

当前课程固件只暴露 `BEEP <ms>`，硬件输出固定 4 kHz 方波，不能选择音高。因此实现分两层：

1. **硬件节奏版**：用同一节奏触发固定频率鸣响；默认关闭自动播放，避免夜间或共享空间扰民。启用后可在过近/疑似趴桌告警时播放。
2. **音高抽象层**：`focusmate/buzzer_music.py` 保留 frequency/duration 曲谱；看板的“试听音高预览”用浏览器 WebAudio 播放真实音高。若未来固件支持 `TONE <hz> <ms>`，同一曲谱可直接升级为旋律版。

相关配置（`enabled` 默认为 0，需要你明确打开才会自动发声）：

```json
"alert_music": {
  "enabled": 0,
  "pattern": "senbonzakura_warning",
  "cooldown_seconds": 25,
  "tone_command_enabled": 0
}
```

## 本地 API

- `GET /api/state`：完整实时状态、事件、趋势序列、scenario snapshot、校准状态
- `GET /api/health`：串口/MQTT/API 健康
- `GET /api/music`：公开警告音曲谱元数据
- `POST /api/control`：本地控制

示例：

```bash
curl -s http://127.0.0.1:8787/api/health
curl -s -X POST http://127.0.0.1:8787/api/control \
  -H 'Content-Type: application/json' \
  -d '{"action":"reset_occupancy","count":0}'
```

## 验证

```bash
python3 -m compileall -q focusmate
PYTHONPATH=. ./.venv/bin/python -m unittest discover -s tests -v
python3 -m focusmate.simulation
PYTHONPATH=. python3 -m focusmate.benchmark --output web/data/stress_benchmark.json
./scripts/probe.sh
curl -s http://127.0.0.1:8787/api/health
```

浏览器验收（需要本机 Chrome 以 `--remote-debugging-port=9222` 启动，且 bridge 已运行）：

```bash
node scripts/check_lab_browser.mjs --url http://127.0.0.1:8787/lab --out /tmp/focusmate-shots --width 1440 --height 1000
node scripts/check_lab_browser.mjs --url http://127.0.0.1:8787/lab --out /tmp/focusmate-shots --width 390 --height 844
```

当前回归 baseline：60/60 unit tests PASS；deterministic fixture 与 stress benchmark 数值见 [docs/candidates/README.md](docs/candidates/README.md)。这些是合成验证，不是真实人体/房间性能声明。

## 真实数据采集与离线 replay

```bash
./scripts/collect_labeled_samples.sh desk_copilot annotations/desk_trial01.jsonl \
  --duration 120 --rate-hz 2 \
  --schedule 0=away,20=present,60=too_close,90=present,110=away
PYTHONPATH=. ./.venv/bin/python -m focusmate.replay annotations/desk_trial01.jsonl
```

`annotations/` 默认 gitignore。详细 label ontology、train/calibration/test 规则和失败模式清单见 [docs/data_collection.md](docs/data_collection.md)。

## 仓库安全规则

- 不提交 `config.local.json`、`calibration.*.local.json`、API key、MQTT password、voucher、cookie 或云平台 secret。
- 不提交 `annotations/` 下的真人标注数据。
- 公开仓库只放 `config.example.json` 占位符。
- 若误提交密钥，立即在 ThingsPanel/云平台轮换，而不能只删除后续 commit。

## License

MIT，见 [LICENSE](LICENSE)。
