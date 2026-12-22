# FocusMate IoT

FocusMate 是一个隐私友好的桌面 presence / posture copilot 原型：它不拍摄人体，而是用超声波距离时间序列推断“在座、离开、过近/疑似趴桌”，同时读取环境数据和传感器板姿态，并把数据接入 ThingsPanel/MQTT。

> 课程原型定位：STC32/iot-dev 传感器节点 → macOS 本地网关 → ThingsPanel（华为云 ECS）→ 后续华为云 MaaS/AI Agent 智能分析。

## 关键语义边界

- 超声波测距测量的是传感器视野内最近反射物距离，不直接等同于人体躯干位置。
- IMU 的 roll/pitch/yaw 是**传感器板自身姿态**，不是人体关节或坐姿角度。
- 人体状态只能从距离变化间接推断；本项目把结果标为 `present / away / uncertain` 和 `too_close`，不声称精确识别坐姿。
- 安装方式决定效果：建议把传感器固定在桌面/显示器边缘，正对胸前或头肩区域，先跑基线再调阈值。

## 架构

```text
┌────────────────────┐  USB CDC 115200   ┌────────────────────────┐
│ STC32/iot-dev node │ ────────────────▶ │ FocusMate local bridge │
│ ultrasonic + IMU   │  GET/SET/BEEP     │ Python + serial + MQTT │
│ AHT30 + BMP280     │ ◀──────────────── │ localhost dashboard    │
└────────────────────┘                   └──────────┬─────────────┘
                                                     │ MQTT QoS1
                                                     ▼
                                           ┌────────────────┐
                                           │ ThingsPanel    │
                                           │ telemetry      │
                                           │ attributes     │
                                           │ events/commands│
                                           └────────────────┘
```

本地看板：`http://127.0.0.1:8787`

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

然后打开：

```text
http://127.0.0.1:8787
```

`config.local.json` 已在 `.gitignore` 中，切勿提交真实 API key、MQTT username/password 或 voucher。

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

命令：

- `beep`：`{"ms": 120}`
- `set_led`：`{"led": 2, "value": 1}`
- `set_led_all`：`{"value": 0}`
- `get_sensor`：`{"sensor": "DIST"}`
- `query_all`：`{}`
- `play_alert_music`：`{}`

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

- `GET /api/state`：完整实时状态、事件、趋势序列
- `GET /api/health`：串口/MQTT/API 健康
- `GET /api/music`：公开警告音曲谱元数据
- `POST /api/control`：本地控制

示例：

```bash
curl -s http://127.0.0.1:8787/api/health
curl -s -X POST http://127.0.0.1:8787/api/control \
  -H 'Content-Type: application/json' \
  -d '{"action":"play_music"}'
```

## 验证

```bash
python3 -m compileall -q focusmate
PYTHONPATH=. ./.venv/bin/python -m unittest discover -s tests -v
./scripts/probe.sh
curl -s http://127.0.0.1:8787/api/health
```

验收清单见 [docs/acceptance.md](docs/acceptance.md)。

## 场景与算法研究

传感器可观测性边界、17 类应用场景、超声/IMU 数学模型、前沿论文基线、实验验证路线和产品优先级见 [docs/sensing_scenarios.md](docs/sensing_scenarios.md)。核心原则：单点超声适合做隐私友好的 presence/距离/运动强度/穿越感知；IMU 用于传感器自身姿态与安装补偿，不把二者夸大为精确人体骨架姿态测量。

## 仓库安全规则

- 不提交 `config.local.json`、API key、MQTT password、voucher、cookie 或云平台 secret。
- 公开仓库只放 `config.example.json` 占位符。
- 若误提交密钥，立即在 ThingsPanel/云平台轮换，而不能只删除后续 commit。

## License

MIT，见 [LICENSE](LICENSE)。
