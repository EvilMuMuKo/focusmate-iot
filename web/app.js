/* FocusMate dashboard frontend.
   Rendering contract: conclusion first, evidence second, debug in the drawer.
   The beam canvas is a physical metaphor of the ultrasonic measurement:
   the cone is the beam, the travelling arcs are pulse wavefronts, and the
   glowing arc is the nearest reflecting surface at the measured distance. */

const $ = (id) => document.getElementById(id);
let lastSnapshot = null;
let fetchFailures = 0;

function fmt(value, digits, suffix) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "--";
  return `${Number(value).toFixed(digits)}${suffix || ""}`;
}

function timeLabel(ts) {
  const d = new Date(Number(ts) * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

const presenceLabels = {
  present: "在座", away: "离开", active_focus: "活跃专注",
  too_close: "距离过近", sedentary: "久坐", uncertain: "不确定",
  mount_check: "安装自检", unknown: "连接中…",
};

const presenceSubtitles = {
  present: "稳定占用且低微动，系统持续观察中。",
  away: "距离证据不符合座位占用，计时已暂停。",
  active_focus: "占用且存在正常微动，计入专注节律。",
  uncertain: "有效回波不足或证据冲突，如实标注不确定。",
  mount_check: "传感器安装姿态偏离基线，请检查固定与遮挡。",
  unknown: "正在建立传感器链路。",
};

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

function setPill(el, on, text) {
  if (!el) return;
  el.textContent = text;
  el.classList.toggle("on", !!on);
  el.classList.toggle("off", !on);
}

/* ---------------- beam visualization ---------------- */

const beam = {
  waves: [],
  lastWaveAt: 0,
  displayDistance: null,
  targetDistance: null,
  valid: true,
  confidence: 1,
  startedAt: performance.now(),
};

function accentColor() {
  return getComputedStyle(document.body).getPropertyValue("--accent").trim() || "#77dfc0";
}

function drawBeam(now) {
  const canvas = $("beam-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  const originX = W / 2;
  const originY = H - 30;
  const maxCm = 260;
  const usableH = H - 74;
  const cmToPx = usableH / maxCm;
  const halfAngle = (21 * Math.PI) / 180;
  const accent = accentColor();

  // smooth physical follow
  if (beam.targetDistance !== null && beam.targetDistance !== undefined) {
    if (beam.displayDistance === null) beam.displayDistance = beam.targetDistance;
    beam.displayDistance += (beam.targetDistance - beam.displayDistance) * 0.09;
  }

  // cone body
  const coneLen = maxCm * cmToPx;
  const spreadX = Math.tan(halfAngle) * coneLen;
  const grad = ctx.createLinearGradient(0, originY, 0, originY - coneLen);
  grad.addColorStop(0, hexToRgba(accent, 0.14));
  grad.addColorStop(1, hexToRgba(accent, 0.0));
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.moveTo(originX, originY);
  ctx.lineTo(originX - spreadX, originY - coneLen);
  ctx.lineTo(originX + spreadX, originY - coneLen);
  ctx.closePath();
  ctx.fill();

  // cone edges
  ctx.strokeStyle = hexToRgba(accent, 0.28);
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(originX, originY);
  ctx.lineTo(originX - spreadX, originY - coneLen);
  ctx.moveTo(originX, originY);
  ctx.lineTo(originX + spreadX, originY - coneLen);
  ctx.stroke();

  // ruler arcs every 50cm
  ctx.font = "10px -apple-system, sans-serif";
  for (let cm = 50; cm <= 250; cm += 50) {
    const r = cm * cmToPx;
    ctx.strokeStyle = "rgba(255,255,255,0.055)";
    ctx.setLineDash([3, 5]);
    ctx.beginPath();
    ctx.arc(originX, originY, r, -Math.PI / 2 - halfAngle, -Math.PI / 2 + halfAngle, false);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "rgba(141,153,174,0.55)";
    const lx = originX + Math.cos(-Math.PI / 2 + halfAngle + 0.06) * r;
    const ly = originY + Math.sin(-Math.PI / 2 + halfAngle + 0.06) * r;
    ctx.fillText(`${cm}`, lx + 2, ly + 3);
  }

  // pulse wavefronts
  if (now - beam.lastWaveAt > 1150) {
    beam.waves.push({ t0: now });
    beam.lastWaveAt = now;
  }
  const waveSpeed = 150; // cm/s visual
  beam.waves = beam.waves.filter((w) => (now - w.t0) / 1000 * waveSpeed < maxCm + 20);
  for (const w of beam.waves) {
    const traveled = ((now - w.t0) / 1000) * waveSpeed;
    const r = traveled * cmToPx;
    const alpha = Math.max(0, 0.4 - traveled / maxCm * 0.4);
    ctx.strokeStyle = hexToRgba(accent, alpha);
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(originX, originY, r, -Math.PI / 2 - halfAngle, -Math.PI / 2 + halfAngle, false);
    ctx.stroke();
  }

  // reflection surface at measured distance
  if (beam.displayDistance !== null && beam.valid) {
    const d = Math.max(4, Math.min(maxCm, beam.displayDistance));
    const r = d * cmToPx;
    const strong = Math.max(0.25, Math.min(1, beam.confidence));
    // glow arc — the nearest reflecting surface
    ctx.strokeStyle = hexToRgba(accent, 0.85 * strong);
    ctx.lineWidth = 5;
    ctx.lineCap = "round";
    ctx.shadowColor = accent;
    ctx.shadowBlur = 16 * strong;
    ctx.beginPath();
    ctx.arc(originX, originY, r, -Math.PI / 2 - halfAngle * 0.8, -Math.PI / 2 + halfAngle * 0.8, false);
    ctx.stroke();
    ctx.shadowBlur = 0;
    // distance annotation at arc center
    const ax = originX;
    const ay = originY - r;
    ctx.fillStyle = hexToRgba(accent, 0.95);
    ctx.font = "700 15px -apple-system, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(`${d.toFixed(0)} cm`, ax, Math.max(ay - 10, 16));
    ctx.textAlign = "left";
  } else if (!beam.valid) {
    ctx.fillStyle = "rgba(141,153,174,0.7)";
    ctx.font = "12px -apple-system, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("无有效回波", originX, originY - coneLen * 0.5);
    ctx.textAlign = "left";
  }

  // sensor node
  ctx.fillStyle = "#1c2333";
  ctx.strokeStyle = hexToRgba(accent, 0.9);
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.roundRect(originX - 26, originY - 4, 52, 22, 6);
  ctx.fill();
  ctx.stroke();
  // emitter eyes
  ctx.fillStyle = hexToRgba(accent, 0.95);
  ctx.beginPath();
  ctx.arc(originX - 11, originY + 7, 4.5, 0, Math.PI * 2);
  ctx.arc(originX + 11, originY + 7, 4.5, 0, Math.PI * 2);
  ctx.fill();

  requestAnimationFrame(drawBeam);
}

function hexToRgba(hex, alpha) {
  const h = hex.replace("#", "").trim();
  if (h.length < 6) return `rgba(119,223,192,${alpha})`;
  const r = parseInt(h.slice(0, 2), 16);
  const g = parseInt(h.slice(2, 4), 16);
  const b = parseInt(h.slice(4, 6), 16);
  return `rgba(${r},${g},${b},${alpha})`;
}

/* ---------------- render pipeline ---------------- */

function renderConnections(connections) {
  const serial = connections.serial || {};
  const mqtt = connections.mqtt || {};
  setPill($("pill-sensor"), serial.connected, serial.connected ? "传感器 · 在线" : "传感器 · 离线");
  setPill($("pill-cloud"), mqtt.connected, mqtt.connected ? "云端 · 在线" : "云端 · 未连接");
}

function renderHero(analysis, scenario) {
  const hasScenario = scenario && scenario.state;
  const stateKey = hasScenario ? (scenario.state || "unknown") : (analysis.presence_state || "unknown");
  document.body.dataset.state = stateKey;

  $("state-label").textContent = hasScenario ? (scenario.state_label || presenceLabels[stateKey] || stateKey) : (presenceLabels[stateKey] || stateKey);
  const copy = hasScenario
    ? (interventionLabels[scenario.intervention] || interventionLabels.none)
    : (presenceSubtitles[stateKey] || "正在分析传感器输入。");
  $("state-sub").textContent = copy;

  const confidence = hasScenario && scenario.confidence !== undefined ? Number(scenario.confidence) : null;
  $("confidence-fill").style.width = confidence === null ? "0%" : `${Math.round(confidence * 100)}%`;
  $("confidence-text").textContent = confidence === null ? "置信度 --" : `置信度 ${Math.round(confidence * 100)}%`;

  const scoreValue = hasScenario ? (scenario.score ?? scenario.focus_score) : analysis.focus_score;
  const score = Math.max(0, Math.min(100, Number(scoreValue || 0)));
  $("score-value").textContent = scoreValue === undefined || scoreValue === null ? "--" : Math.round(score);
  const circumference = 2 * Math.PI * 52;
  $("score-arc").style.strokeDashoffset = String(circumference * (1 - score / 100));

  // hero metrics
  $("presence-value").textContent = presenceLabels[analysis.presence_state] || (hasScenario ? presenceLabels[stateKey] : "--") || "--";
  const displayDistance = analysis.filtered_distance ?? (scenario && scenario.distance) ?? null;
  $("distance-value").innerHTML = displayDistance === null || displayDistance === undefined
    ? "--" : `${Number(displayDistance).toFixed(1)}<small>cm</small>`;
  const microStd = scenario && scenario.features_5s && scenario.features_5s.std !== undefined ? scenario.features_5s.std : null;
  $("micro-motion").innerHTML = microStd === null ? "--" : `${Number(microStd).toFixed(2)}<small>cm/5s</small>`;
  const sedentary = Number((scenario && scenario.sedentary_seconds) || analysis.sedentary_seconds || 0);
  $("sedentary-value").innerHTML = sedentary > 1
    ? `${Math.floor(sedentary / 60)}<small>分</small>${Math.round(sedentary % 60)}<small>秒</small>`
    : "--";

  // beam targets
  const rawDist = (lastSnapshot && lastSnapshot.raw && lastSnapshot.raw.distance);
  beam.targetDistance = (displayDistance !== null && displayDistance !== undefined) ? Number(displayDistance) : (rawDist !== undefined ? Number(rawDist) : null);
  beam.valid = analysis.distance_valid !== false;
  beam.confidence = confidence === null ? 0.7 : confidence;
}

function renderScenarioCards(analysis, scenario) {
  const hasScenario = scenario && scenario.state;
  $("sc-desk-state").textContent = hasScenario ? (scenario.state_label || scenario.state) : "--";
  const dist = analysis.filtered_distance ?? (scenario && scenario.distance);
  $("sc-desk-dist").textContent = dist === null || dist === undefined ? "--" : `${Number(dist).toFixed(1)} cm`;
  $("sc-desk-intervention").textContent = hasScenario
    ? (interventionLabels[scenario.intervention] || "无需干预").replace("。", "")
    : "--";
}

const TRIGGER_LABELS = {
  state_transition: "状态切换", close_episode: "持续过近", sedentary_onset: "久坐",
  presence_change: "在座变化", mount_check: "安装自检", heartbeat: "周期复查", manual: "手动",
};

function renderAi(ai) {
  const pill = $("ai-status-pill");
  const empty = $("ai-empty");
  const body = $("ai-body");
  const line = $("ai-line");
  const lineText = $("ai-line-text");
  if (!pill) return;
  if (!ai || !ai.enabled) {
    pill.textContent = "未启用";
    pill.className = "pill pill-muted";
    empty.classList.remove("hidden");
    body.classList.add("hidden");
    line.classList.add("hidden");
    $("ai-budget").textContent = "";
    return;
  }
  const statusLabels = { running: "运行中", budget_exhausted: "预算耗尽", error_auth: "密钥错误", error_quota: "余额不足", disabled: "未启用" };
  pill.textContent = statusLabels[ai.status] || ai.status || "运行中";
  pill.className = ai.status === "running" ? "pill pill-ok" : "pill pill-warn";
  $("ai-budget").textContent = `累计 ¥${(ai.total_cost_cny || 0).toFixed(4)} / 上限 ¥${(ai.budget_cap_cny || 0).toFixed(2)} · ${ai.total_calls || 0} 次调用`;
  const last = ai.last_analysis;
  if (!last) {
    empty.classList.remove("hidden");
    body.classList.add("hidden");
    line.classList.add("hidden");
    return;
  }
  empty.classList.add("hidden");
  body.classList.remove("hidden");
  if (last.summary) {
    line.classList.remove("hidden");
    lineText.textContent = last.summary;
  } else {
    line.classList.add("hidden");
  }
  $("ai-summary").textContent = last.summary || "--";
  $("ai-pattern").textContent = last.pattern || "--";
  $("ai-confidence").textContent = last.confidence != null ? `${Math.round(last.confidence * 100)}%${last.abstain ? " · 弃权" : ""}` : "--";
  $("ai-trigger").textContent = `${TRIGGER_LABELS[last.trigger] || last.trigger || "--"} · ${last.ts ? timeLabel(last.ts) : ""}`;
  $("ai-cost").textContent = `${last.latency_seconds || "--"}s · ¥${(last.cost_cny || 0).toFixed(4)}`;
  const reco = $("ai-recommendations");
  reco.innerHTML = "";
  for (const item of (last.recommendations || []).slice(0, 2)) {
    const li = document.createElement("li");
    li.textContent = item;
    reco.appendChild(li);
  }
  const executed = (last.actions_executed || []).map((a) => a.type === "notify" ? `通知「${(a.message || "").slice(0, 18)}」` : `${a.type} led${a.led || ""}`);
  const rejected = (last.actions_rejected || []).length;
  const parts = [];
  if (executed.length) parts.push(`已执行：${executed.join("、")}`);
  if (rejected) parts.push(`校验拒绝 ${rejected} 项`);
  if (!parts.length) parts.push("本轮无动作");
  $("ai-actions").textContent = parts.join(" · ");
}

function renderDebugMetrics(raw, analysis) {
  $("temp-value").textContent = fmt(raw.temperature, 1, " °C");
  $("hum-value").textContent = fmt(raw.humidity, 1, " %");
  $("press-value").textContent = fmt(raw.pressure, 1, " hPa");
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
  $("sample-rate").textContent = raw.sample_ts ? timeLabel(raw.sample_ts) : "--";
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
  for (const event of events.slice(0, 30)) {
    const li = document.createElement("li");
    const time = document.createElement("span");
    time.className = "event-time";
    time.textContent = event.ts ? timeLabel(event.ts) : "--";
    const bodyEl = document.createElement("span");
    const detail = event.details && event.details.message ? ` · ${event.details.message}` : "";
    bodyEl.textContent = `${event.level || "info"} / ${event.message || "event"}${detail}`;
    li.append(time, bodyEl);
    list.appendChild(li);
  }
}

function drawChart(series) {
  const canvas = $("trend-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  if (!series || series.length < 2) {
    ctx.fillStyle = "rgba(141,153,174,0.6)";
    ctx.font = "12px sans-serif";
    ctx.fillText("等待数据…", 12, height / 2);
    return;
  }
  const pad = { left: 34, right: 34, top: 12, bottom: 18 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  function lineFor(key, yOf, color, widthLine) {
    ctx.strokeStyle = color;
    ctx.lineWidth = widthLine;
    ctx.beginPath();
    let started = false;
    series.forEach((pt, idx) => {
      const v = pt[key];
      if (v === null || v === undefined) return;
      const x = pad.left + (idx / (series.length - 1)) * plotW;
      const y = pad.top + plotH - yOf(Number(v)) * plotH;
      if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }
  const distanceY = (v) => Math.max(0, Math.min(1, v / 150));
  const scoreY = (v) => Math.max(0, Math.min(1, v / 100));
  lineFor("filtered_distance", distanceY, "rgba(255,159,67,0.95)", 2.2);
  lineFor("focus_score", scoreY, "rgba(119,223,192,0.95)", 2.0);
  lineFor("scenario_score", scoreY, "rgba(143,124,255,0.9)", 1.7);
}

function render(snapshot) {
  lastSnapshot = snapshot;
  const raw = snapshot.raw || {};
  const analysis = snapshot.analysis || {};
  renderConnections(snapshot.connections || {});
  renderHero(analysis, snapshot.scenario || {});
  renderScenarioCards(analysis, snapshot.scenario || {});
  renderAi(snapshot.ai || {});
  renderDebugMetrics(raw, analysis);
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
  }
}

/* ---------------- controls ---------------- */

async function sendControl(button, body, successText) {
  const result = $("control-result");
  button.disabled = true;
  result.textContent = "发送中…";
  try {
    const response = await fetch("/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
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
      cursor += duration;
    }
    result.textContent = "浏览器音高预览播放中";
  } catch (error) {
    result.textContent = "预览失败";
  } finally {
    button.disabled = false;
    window.setTimeout(() => { result.textContent = ""; }, 4200);
  }
}

async function requestAiAnalyze() {
  await sendControl($("ai-analyze-button"), { action: "ai_analyze" }, "已请求一次 AI 分析（约数秒后刷新）");
}

/* ---------------- boot ---------------- */

$("debug-toggle").addEventListener("click", () => {
  $("debug-drawer").classList.toggle("open");
});
$("debug-close").addEventListener("click", () => {
  $("debug-drawer").classList.remove("open");
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") $("debug-drawer").classList.remove("open");
});

$("beep-button").addEventListener("click", beepTest);
$("music-button").addEventListener("click", playHardwareMusic);
$("preview-button").addEventListener("click", previewMusic);
$("calibrate-button").addEventListener("click", startCalibration);
$("ai-analyze-button").addEventListener("click", requestAiAnalyze);

pollState();
window.setInterval(pollState, 1000);
requestAnimationFrame(drawBeam);
