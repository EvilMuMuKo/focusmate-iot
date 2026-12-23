# FocusMate 验收清单

## 静态与单元验证

- [x] `python3 -m compileall -q focusmate` PASS
- [x] `PYTHONPATH=. ./.venv/bin/python -m unittest discover -s tests -v` PASS（8 tests）
- [x] `.gitignore` 覆盖 `config.local.json`、`.venv`、日志与运行态文件 PASS

## 传感器链路

- [x] 自动发现 `/dev/cu.usbmodem*` PASS
- [x] `PING` 返回 `OK PONG` PASS
- [x] `GET UID` 与实际 MCU UID 一致 PASS
- [x] `GET TEMP/PRESS/DIST/ACC/GYRO/EULER/KEY/STATUS` 全部有响应 PASS
- [x] `STATUS` 中 `imu=1 env=1` PASS

## 本地桥接与看板

- [x] `GET /api/health` 返回 `serial=true mqtt=true` PASS
- [x] `GET /api/state` 持续更新 raw/analysis/series/events PASS
- [x] Chrome headless 1440×1100 渲染检查 PASS
- [x] 本地蜂鸣器控制 `{"action":"beep","ms":120}` 返回 `OK BEEP 120` PASS
- [x] 手动警告音 `{"action":"play_music"}` 返回 `alert music started` PASS
- [x] `GET /api/music` 返回 2 个 pattern；千本樱风格 pattern 为 154 BPM、18 notes、约 4.0s PASS

## ThingsPanel/MQTT 云端链路

- [x] 新设备身份创建成功，device_number 与当前 MCU UID 一致 PASS
- [x] 设备在 ThingsPanel 显示 online/active PASS
- [x] 云端 current telemetry 可见 34 个键，包括 `filtered_distance` 与 `focus_score` PASS
- [x] ThingsPanel 命令 API 下发 `query_all` PASS
- [x] 本地事件流收到 `query_all` 并返回 `poll scheduled` PASS

## 数据质量与告警行为

- [x] 超声边缘跳动时不会逐秒产生 `distance_alarm` 告警风暴 PASS（三点中位数 + 回差 + 确认延时）
- [x] 持续远离后过近状态只清除一次 PASS（单元测试）
- [x] 非水平安装不会误报绝对倾斜；只相对启动基线检测位移 PASS（单元测试）
- [ ] 实际桌面安装后的阈值校准 NOT RUN（需要按真实坐姿/离座场景采样）
- [ ] 长时间久坐阈值验证 NOT RUN（默认 45 分钟，需要长时间实测）

## 边界与未验证项

- 未验证床垫/床边场景；当前安装链路和语义更适合桌面 presence。
- 未验证多人体/多人同时进入超声视野的场景。
- 未实现真正多音高蜂鸣；需要固件暴露频率控制接口或更换/重刷蜂鸣器驱动。
- 千本樱风格警告音只包含短动机 excerpt；完整歌曲涉及版权，不放入公开仓库。

## AI 分析层（DeepSeek 后端闭环）

- [x] 单元测试 17 项 PASS（决策校验白名单/弃权语义/置信度门槛/预算帽/错误退避/脉冲恢复）
- [x] 蜂鸣器类型不在动作白名单，`beep`/`play_music` 一律 `type_not_whitelisted` 拒绝 PASS（单元测试）
- [x] DeepSeek 真实 API 端到端：状态切换自然触发 → 分析 → 审计落盘 PASS
- [x] 手动触发完整闭环：analysis → guardrail → `led_pulse led1` 真实执行 6s → 自动熄灭恢复（led_mask 归零）PASS
- [x] 语义增量验证：模型从零微动证据识别 `static_obstruction` 并对引擎过近判定提出异议 PASS
- [x] 证据不足时物理动作被 `engine_evidence_insufficient` 正确拦截 PASS（首轮 uncertain 状态）
- [x] 预算持久化：累计成本跨重启保留（`ai_budget.local.json`），上限 ¥2.0 自动停飞 PASS
- [x] 单次调用成本约 ¥0.002（输入约 800 tokens / 输出约 180 tokens）PASS
- [x] Dashboard AI 面板渲染（布局/状态/预算/建议/执行记录）PASS，浏览器检查零 console 错误
- [x] Scenario Lab 已部署 GitHub Pages：https://evilmumuko.github.io/focusmate-iot/ PASS（数据文件 200、页面零错误）
- [ ] 久坐场景的真实长时间 AI 干预验证 NOT RUN（需要真实久坐会话）
- [ ] heartbeat 周期复查路径 NOT RUN（默认 20 分钟间隔，尚未自然触发）
