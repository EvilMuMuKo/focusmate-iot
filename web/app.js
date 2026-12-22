const $ = (id) => document.getElementById(id);

const presenceLabels = {
  unknown: "状态未知",
  present: "在座",
  away: "离开",
  uncertain: "不确定"
};

const presenceSubtitles = {
  unknown: "还没有足够距离样本，正在建立基线。",
  present: "检测到桌面附近持续目标；坐姿判断仅来自距离序列推断。",
  away: "超声视野内没有稳定人体/物体反射，或距离已超过离开阈值。",
  uncertain: "距离落在过渡区，或超声短暂无回波；建议结合安装位置校准阈值。"
};

let lastSnapshot = null;
let fetchFailures = 0;

function fmt(value, digits = 1, unit = "") {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "--";
  return `${Number(value).toFixed(digits)}${unit}`;
}

function fmtInt(value, unit = "") {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "--";
  return `${Math.round(Number(value))}${unit}`;
}

function timeLabel(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function setPill(el, ok, text, warnWhenNotOk = true) {
  el.classList.remove("ok", "warn", "bad");
  el.classList.add(ok ? "ok" : (warnWhenNotOk ? "warn" : "bad"));
  el.textContent = text;
}

function renderConnections(connections) {
  const serial = connections.serial || {};
  const mqtt = connections.mqtt || {};
  setPill($("pill-sensor"), serial.connected, serial.connected ? "传感器 · 在线" : "传感器 · 离线");
  setPill($("pill-cloud"), mqtt.connected, mqtt.connected ? "云端 · 在线" : "云端 · 未连接");
}

function renderHero(analysis, scenario) {
  const hasScenario = scenario && scenario.state;
  const state = analysis.presence_state || "unknown";
  const interventionLabels = {
    none: "无需干预，继续观察。",
    posture_prompt: "建议调整屏幕距离或坐姿。",
    gentle_distance_nudge: "距离过近已持续确认，建议柔和后移。",
    micro_break_prompt: "建议进行一次短暂微休息。",
    mount_self_check: "传感器安装姿态异常，请检查固定和遮挡。",
    watchful_waiting: "坐起状态持续，建议保持关注。",
    caregiver_check: "建议照护者确认现场状态。",
    caregiver_check_suggested: "检测到离床风险，建议照护者确认。",
    restlessness_trend_flag: "夜间活动趋势升高，当前仅记录趋势。",
    energy_control_recommendation: "建议执行照明/HVAC 节能控制。",
  };
  $("state-label").textContent = hasScenario ? (scenario.state_label || scenario.state) : (presenceLabels[state] || state);
  const confidenceText = hasScenario && scenario.confidence !== undefined ? `置信度 ${Math.round(Number(scenario.confidence) * 100)}%。` : "";
  $("state-subtitle").textContent = hasScenario
    ? `${interventionLabels[scenario.intervention] || interventionLabels.none}${confidenceText}`
    : (presenceSubtitles[state] || "正在分析传感器输入。");
  const scoreValue = hasScenario ? scenario.score : analysis.focus_score;
  const score = Number(scoreValue || 0);
  $("score-value").textContent = scoreValue === undefined ? "--" : Math.round(score);
  $("score-ring").style.setProperty("--score", Math.max(0, Math.min(100, score)));
}

function renderMetrics(raw, analysis) {
  const displayDistance = analysis.filtered_distance ?? raw.distance;
  $("distance-value").textContent = displayDistance === null || displayDistance === undefined ? "--" : Number(displayDistance).toFixed(1);
  const distanceNote = analysis.distance_valid
    ? (analysis.too_close ? "距离低于过近阈值，可能为趴桌/凑近" : "距离回波有效")
    : "当前无有效超声回波";
  $("distance-note").textContent = distanceNote;

  $("presence-value").textContent = presenceLabels[analysis.presence_state] || "--";
  const sedentary = Number(analysis.sedentary_seconds || 0);
  $("sedentary-value").textContent = sedentary > 0 ? `微活动不足 ${Math.floor(sedentary / 60)} 分 ${Math.round(sedentary % 60)} 秒` : "久坐计时 --";
  $("movement-value").textContent = `15 秒距离波动 ${fmt(analysis.movement_range_15s_cm, 2, " cm")}`;

  $("temp-value").textContent = fmt(raw.temperature, 1, " °C");
  $("humidity-value").textContent = fmt(raw.humidity, 1, " %");
  $("pressure-value").textContent = fmt(raw.pressure, 1, " hPa");

  $("roll-value").textContent = fmt(raw.roll, 1, "°");
  $("pitch-value").textContent = fmt(raw.pitch, 1, "°");
  $("yaw-value").textContent = fmt(raw.yaw, 1, "°");
  $("tilt-note").classList.toggle("hidden", !analysis.mount_tilted);
}

function renderSystem(raw, snapshot) {
  $("uid-value").textContent = raw.uid || "--";
  $("port-value").textContent = raw.port || snapshot.connections?.serial?.port || "--";
  $("device-number").textContent = snapshot.connections?.cloud?.device_number || "--";
  const started = Number(snapshot.started_at || 0);
  const uptime = started ? Math.max(0, Math.round((snapshot.server_ts || Date.now() / 1000) - started)) : 0;
  $("uptime-value").textContent = `${Math.floor(uptime / 60)} 分 ${uptime % 60} 秒`;
  const errors = raw.errors ? Object.keys(raw.errors) : [];
  $("error-value").textContent = errors.length ? `${errors.length} 项` : "无";
  const calibration = snapshot.calibration || {};
  const calibrationLabels = { loaded: "已加载", capturing: "采集中", failed: "失败", not_calibrated: "未校准" };
  $("calibration-value").textContent = calibrationLabels[calibration.status] || calibration.status || "--";
  const sampleTs = raw.sample_ts ? timeLabel(raw.sample_ts) : "--";
  $("sample-rate").textContent = `最后采样 ${sampleTs}`;
}

function renderEvents(events) {
  const list = $("event-list");
  list.innerHTML = "";
  if (!events || !events.length) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="event-time">--</span><span class="event-empty">暂无事件</span>`;
    list.appendChild(li);
    return;
  }
  for (const event of events.slice(0, 12)) {
    const li = document.createElement("li");
    const time = document.createElement("span");
    time.className = "event-time";
    time.textContent = event.ts ? timeLabel(event.ts) : "--";
    const body = document.createElement("span");
    const detail = event.details && event.details.message ? ` · ${event.details.message}` : "";
    body.textContent = `${event.level || "info"} / ${event.message || "event"}${detail}`;
    li.append(time, body);
    list.appendChild(li);
  }
}

function drawChart(series) {
  const canvas = $("trend-canvas");
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight || 230;
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);

  const pad = { left: 42, right: 42, top: 18, bottom: 28 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  ctx.strokeStyle = "rgba(255,255,255,0.07)";
  ctx.lineWidth = 1;
  ctx.font = "11px -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.fillStyle = "rgba(141,153,174,0.85)";
  for (let i = 0; i <= 4; i += 1) {
    const y = pad.top + (plotH * i) / 4;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
    ctx.stroke();
  }

  const rows = (series || []).filter((r) => r && r.ts);
  if (rows.length < 2) {
    ctx.fillStyle = "rgba(141,153,174,0.8)";
    ctx.fillText("等待足够样本绘制趋势…", pad.left, pad.top + 28);
    return;
  }

  const minTs = rows[0].ts;
  const maxTs = rows[rows.length - 1].ts;
  const span = Math.max(1, maxTs - minTs);
  const xFor = (ts) => pad.left + ((ts - minTs) / span) * plotW;
  const distanceY = (v) => pad.top + plotH - (Math.max(0, Math.min(150, v)) / 150) * plotH;
  const scoreY = (v) => pad.top + plotH - (Math.max(0, Math.min(100, v)) / 100) * plotH;

  function lineFor(key, yFor, color, widthPx) {
    ctx.beginPath();
    let started = false;
    for (const row of rows) {
      const value = row[key];
      if (value === null || value === undefined || Number.isNaN(Number(value))) {
        started = false;
        continue;
      }
      const x = xFor(row.ts);
      const y = yFor(Number(value));
      if (!started) {
        ctx.moveTo(x, y);
        started = true;
      } else {
        ctx.lineTo(x, y);
      }
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = widthPx;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.stroke();
  }

  lineFor("filtered_distance", distanceY, "rgba(255,159,67,0.95)", 2.2);
  lineFor("focus_score", scoreY, "rgba(119,223,192,0.95)", 2.0);
  lineFor("scenario_score", scoreY, "rgba(143,124,255,0.9)", 1.7);

  ctx.fillStyle = "rgba(141,153,174,0.85)";
  ctx.fillText("150cm", 6, pad.top + 4);
  ctx.fillText("0", 28, pad.top + plotH + 4);
  ctx.fillText("100", width - 32, pad.top + 4);
  ctx.fillText("score", width - 46, pad.top + plotH + 4);
}

function render(snapshot) {
  lastSnapshot = snapshot;
  const raw = snapshot.raw || {};
  const analysis = snapshot.analysis || {};
  renderConnections(snapshot.connections || {});
  renderHero(analysis, snapshot.scenario || {});
  renderMetrics(raw, analysis);
  renderSystem(raw, snapshot);
  renderEvents(snapshot.events || []);
  drawChart(snapshot.series || []);
}

async function pollState() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const snapshot = await response.json();
    fetchFailures = 0;
    render(snapshot);
  } catch (error) {
    fetchFailures += 1;
    if (fetchFailures > 2) {
      setPill($("pill-local"), false, "本地看板 · API 失联", false);
    }
  }
}

async function sendControl(button, body, successText) {
  const result = $("control-result");
  button.disabled = true;
  result.textContent = "发送中…";
  try {
    const response = await fetch("/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    const payload = await response.json();
    result.textContent = payload.ok ? successText : `未成功：${payload.message || payload.error || "unknown"}`;
  } catch (error) {
    result.textContent = "控制请求失败";
  } finally {
    button.disabled = false;
    window.setTimeout(() => { result.textContent = ""; }, 4200);
  }
}

async function beepTest() {
  await sendControl($("beep-button"), { action: "beep", ms: 120 }, "已触发一次短提示音");
}

async function playHardwareMusic() {
  await sendControl($("music-button"), { action: "play_music" }, "已启动固定频率节奏版警告音");
}

async function startCalibration() {
  const button = $("calibrate-button");
  const ok = window.confirm("将进行 8 秒空场景校准。请确认超声视野内没有人体或目标物体，且传感器安装位置已经固定。继续？");
  if (!ok) return;
  await sendControl(button, { action: "start_calibration", duration_seconds: 8 }, "已开始 8 秒空场景校准");
}

async function previewMusic() {
  const button = $("preview-button");
  const result = $("control-result");
  button.disabled = true;
  result.textContent = "加载曲谱…";
  try {
    const response = await fetch("/api/music", { cache: "no-store" });
    const payload = await response.json();
    const pattern = (payload.patterns || []).find((p) => p.key === "senbonzakura_warning") || (payload.patterns || [])[0];
    if (!pattern) throw new Error("missing pattern");
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    const ctx = new AudioCtx();
    const start = ctx.currentTime + 0.06;
    let cursor = start;
    for (const note of pattern.notes) {
      const duration = Math.max(0.03, note.duration_ms / 1000);
      if (note.frequency_hz > 0) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "square";
        osc.frequency.setValueAtTime(note.frequency_hz, cursor);
        gain.gain.setValueAtTime(0.0001, cursor);
        gain.gain.exponentialRampToValueAtTime(0.08, cursor + 0.012);
        gain.gain.exponentialRampToValueAtTime(0.0001, cursor + duration);
        osc.connect(gain).connect(ctx.destination);
        osc.start(cursor);
        osc.stop(cursor + duration + 0.02);
      }
      cursor += (note.duration_ms + note.gap_ms) / 1000;
    }
    result.textContent = "正在播放浏览器音高预览";
    window.setTimeout(() => ctx.close(), Math.ceil((cursor - start) * 1000) + 250);
  } catch (error) {
    result.textContent = "音高预览失败";
  } finally {
    button.disabled = false;
    window.setTimeout(() => { result.textContent = ""; }, 5200);
  }
}

window.addEventListener("resize", () => {
  if (lastSnapshot) drawChart(lastSnapshot.series || []);
});

$("beep-button").addEventListener("click", beepTest);
$("music-button").addEventListener("click", playHardwareMusic);
$("preview-button").addEventListener("click", previewMusic);
$("calibrate-button").addEventListener("click", startCalibration);
pollState();
window.setInterval(pollState, 1000);
