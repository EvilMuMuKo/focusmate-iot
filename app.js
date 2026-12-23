/* service worker registration (PWA shell + push) */
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch((err) => console.warn("sw register failed", err));
}

/* FocusMate — data pipeline and HUD binding for the presence scene.
   One page, one perceptual world: the desk copilot scenario rendered as
   the sensor's own perceptual field. Desk binds live hardware when the
   bridge is reachable; every scenario can replay its validated simulation
   recording, always honestly labelled. */

import { PresenceScene } from "./scene.js";

const $ = (id) => document.getElementById(id);
let lastSnapshot = null;
let fetchFailures = 0;
let demoMode = false;
let demoData = null;
let demoClock = { t: 0, last: 0 };
let currentTab = "desk";
const SCENARIO_IDS = { desk: "desk_copilot", night: "nightguard_backrest", room: "roompulse_doorway" };
// replay offsets drop the viewer straight into the narrative rise:
// presence forms within seconds, then the story unfolds on its own
const SCENARIO_OFFSETS = { desk: 32, night: 94, room: 25 };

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
  too_close: "距离过近", posture_strain: "坐姿前倾", sedentary: "久坐", uncertain: "不确定",
  mount_check: "安装自检", restlessness: "夜间躁动", situp: "坐起风险",
  crossing: "穿越事件", occupancy_on: "房间占用", occupancy_off: "房间空闲",
  unknown: "连接中…",
};
const interventionLabels = {
  none: "无需干预，继续观察。",
  posture_prompt: "建议调整屏幕距离或坐姿。",
  posture_reset_nudge: "建议靠回椅背，重置坐姿",
  gentle_distance_nudge: "距离过近已持续确认，建议柔和后移。",
  micro_break_prompt: "久坐已达干预阈值，建议进行一次短暂微休息。",
  mount_self_check: "传感器安装姿态异常，请检查固定和遮挡。",
  watchful_waiting: "坐起状态持续，建议保持关注。",
  caregiver_check: "建议照护者确认现场状态。",
  caregiver_check_suggested: "检测到离床风险，建议照护者确认。",
  restlessness_trend_flag: "夜间活动趋势升高，当前仅记录趋势。",
  energy_control_recommendation: "建议执行照明/HVAC 节能控制。",
};
const TRIGGER_LABELS = {
  state_transition: "状态切换", close_episode: "持续过近", sedentary_onset: "久坐",
  presence_change: "在座变化", mount_check: "安装自检", heartbeat: "周期复查", manual: "手动",
};
function setPill(el, on, text) {
  if (!el) return;
  el.innerHTML = `<i></i>${text}`;
  el.classList.toggle("on", !!on);
  el.classList.toggle("off", !on);
}

/* ---------------- scene bootstrap ---------------- */
let scene = null;
try {
  scene = new PresenceScene($("scene-canvas")); window.__fmScene = scene;
} catch (err) {
  console.error("webgl init failed", err);
  $("webgl-fallback").classList.remove("hidden");
}

/* ---------------- cloud realtime config ----------------
   The token gates casual access only — it is visible in this public file by
   nature, and the relay exposes read-only telemetry. That is the honest
   threat model; nothing beyond presence data is at stake. */
const CLOUD_CONFIG = {
  baseUrl: "https://relay-124-71-203-159.focusmate.example.com",  // placeholder — replaced at deploy time
  token: "FM_CLOUD_TOKEN_PLACEHOLDER",
};

function isLocalHost() {
  const h = location.hostname;
  return h === "127.0.0.1" || h === "localhost" || h.startsWith("10.") || h.startsWith("192.168.") || h.endsWith(".local");
}

let runtimeMode = null;  // "local" | "cloud" | "demo"

async function probeCloud() {
  if (!CLOUD_CONFIG.baseUrl || CLOUD_CONFIG.baseUrl.includes("example.com")) return false;
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 2600);
    const resp = await fetch(`${CLOUD_CONFIG.baseUrl}/api/health`, { signal: ctrl.signal, cache: "no-store" });
    clearTimeout(timer);
    if (!resp.ok) return false;
    const health = await resp.json();
    return !!health.ok;
  } catch (err) {
    return false;
  }
}

function apiUrl(path) {
  if (runtimeMode === "cloud") {
    const sep = path.includes("?") ? "&" : "?";
    return `${CLOUD_CONFIG.baseUrl}${path}${sep}token=${encodeURIComponent(CLOUD_CONFIG.token)}`;
  }
  return path;
}

/* ---------------- demo playback ---------------- */
async function loadDemoData() {
  if (demoData) return demoData;
  const resp = await fetch("data/scenario_demos.json", { cache: "no-store" });
  if (!resp.ok) throw new Error("demo data missing");
  demoData = await resp.json();
  return demoData;
}

const DEMO_AI = {
  desk_copilot: {
    summary: "示例分析：占用稳定且微动节律正常，距离处于健康区间；建议保持当前坐姿基线。",
    pattern: "stable_presence", confidence: 0.86, trigger: "state_transition",
    recommendations: ["保持当前屏幕距离", "久坐计时继续累积"], actions_executed: [],
    latency_seconds: 1.42, cost_cny: 0.0021, ts: null, demo: true,
  },
  nightguard_backrest: {
    summary: "示例分析：夜间活动功率上升但未达坐起阈值，判为躁动趋势而非离床事件，建议持续观察。",
    pattern: "restlessness_watch", confidence: 0.78, trigger: "state_transition",
    recommendations: ["保持关注趋势", "暂不通知照护者"], actions_executed: [],
    latency_seconds: 1.31, cost_cny: 0.0019, ts: null, demo: true,
  },
  roompulse_doorway: {
    summary: "示例分析：穿越方向判为进入，计数置信度中等；建议照明保持至反向穿越确认。",
    pattern: "entry_crossing", confidence: 0.72, trigger: "state_transition",
    recommendations: ["照明保持开启", "等待反向穿越"], actions_executed: [],
    latency_seconds: 1.5, cost_cny: 0.0023, ts: null, demo: true,
  },
};

function demoFrame(scenarioKey) {
  const scId = SCENARIO_IDS[scenarioKey];
  const sc = (demoData.scenarios || []).find((s) => s.id === scId) || demoData.scenarios[0];
  const series = sc.series, inference = sc.inference;
  const dur = sc.duration || series[series.length - 1].ts;
  const t = demoClock.t % dur;
  // nearest frame index
  let idx = Math.min(inference.length - 1, Math.floor(t / (sc.dt || 0.5)));
  const inf = inference[idx];
  const rawS = series[Math.min(series.length - 1, idx)];
  // trailing trend window ~90s
  const winBack = Math.max(0, idx - 180);
  const trend = inference.slice(winBack, idx + 1).filter((_, i) => i % 2 === 0).map((f) => ({
    filtered_distance: f.distance, focus_score: f.focus_score, scenario_score: f.score,
  }));
  const aiLast = { ...DEMO_AI[sc.id], ts: Date.now() / 1000 - 40 };
  return {
    raw: {
      distance: rawS.distance, roll: rawS.roll, pitch: rawS.pitch, yaw: rawS.yaw,
      temperature: rawS.temperature, humidity: rawS.humidity, pressure: 1013.0,
      sample_ts: Date.now() / 1000,
    },
    scenario: inf,
    analysis: {
      presence_state: inf.presence_confirmed ? "present" : "away",
      filtered_distance: inf.distance,
      distance_valid: inf.valid !== false,
      focus_score: inf.focus_score,
    },
    connections: { serial: { connected: false, demo: true }, mqtt: { connected: false }, cloud: {} },
    ai: {
      enabled: true, status: "running",
      total_cost_cny: 0, budget_cap_cny: 0, total_calls: 0,
      last_analysis: aiLast, demo: true,
    },
    events: [],
    series: trend,
    calibration: { status: "loaded" },
    demo: true,
    scenario_id: sc.id,
    started_at: Date.now() / 1000 - demoClock.t,
    server_ts: Date.now() / 1000,
  };
}

/* ---------------- live polling ---------------- */
async function pollState() {
  try {
    const response = await fetch(apiUrl("/api/state"), { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const snapshot = await response.json();
    fetchFailures = 0;
    if (demoMode) { demoMode = false; applyModeLabels(); }
    liveSnapshot = snapshot;
  } catch (error) {
    fetchFailures += 1;
    if (fetchFailures >= 3 && !demoMode) {
      demoMode = true;
      demoClock.t = SCENARIO_OFFSETS[currentTab] || 0;
      try { await loadDemoData(); } catch (e) { console.error("demo load failed", e); }
      applyModeLabels();
    }
  }
}
let liveSnapshot = null;

function applyModeLabels() {
  const tag = $("sc-live-tag");
  const mode = $("verdict-mode");
  const ribbon = $("demo-ribbon");
  if (!tag) return;
  if (currentTab === "desk" && !demoMode) {
    tag.textContent = "LIVE";
    mode.textContent = runtimeMode === "cloud" ? "云端实时 · DESK COPILOT" : "LIVE · DESK COPILOT";
    if (ribbon) ribbon.classList.add("hidden");
  } else {
    tag.textContent = "仿真回放";
    mode.textContent = `仿真回放 · ${currentTab === "desk" ? "DESK COPILOT" : currentTab === "night" ? "NIGHTGUARD" : "ROOMPULSE"}`;
    if (ribbon) ribbon.classList.remove("hidden");
  }
}

/* ---------------- coherence mapping: evidence -> particle formation ---------------- */
function presenceCoherence(snap) {
  const sc = snap.scenario || {};
  // the particle figure IS the presence belief made visible — bind to it directly
  if (sc.presence_belief !== undefined && sc.presence_belief !== null) {
    return Math.max(0.03, Math.min(1, Number(sc.presence_belief)));
  }
  const state = sc.state || "unknown";
  if (sc.bed_occupancy_confirmed) return 0.85 + 0.15 * (sc.confidence || 0.7);
  const high = { present: 1, active_focus: 1, too_close: 1, posture_strain: 1, sedentary: 1, sit_up: 1, occupied: 0.95, crossing: 1, occupied_quiet: 1, occupied_moving: 1, occupied_transition: 0.9 };
  if (high[state]) return (0.6 + 0.4 * (sc.confidence || 0.7)) * high[state];
  if (state === "uncertain") return 0.28;
  return 0.04;
}

let prevInnovation = 0;
const debugLean = (() => { const v = new URLSearchParams(location.search).get("lean"); return v === null ? null : Number(v) * 26; })();
const debugHands = (() => { const v = new URLSearchParams(location.search).get("hands"); return v === null ? null : Number(v); })();
function driveScene(snap) {
  if (!scene) return;
  const sc = snap.scenario || {};
  const an = snap.analysis || {};
  const distCm = an.filtered_distance ?? sc.distance ?? snap.raw?.distance;
  let microStd = (sc.features_5s && sc.features_5s.std) ?? sc.f5_trimmed_rms_delta ?? null;
  if (sc.f10_movement_power !== undefined && sc.f10_movement_power !== null) {
    microStd = Math.max(microStd || 0, Math.sqrt(Math.max(0, sc.f10_movement_power)) * 0.6);
  }
  const innovation = Math.abs(sc.innovation || 0);
  const spike = innovation > 12 && innovation > prevInnovation * 1.8 && sc.valid !== false;
  prevInnovation = innovation;
  scene.update_data({
    distanceM: distCm !== null && distCm !== undefined ? Number(distCm) / 100 : null,
    microStd: microStd !== null ? Number(microStd) : null,
    coherence: presenceCoherence(snap),
    confidence: sc.confidence !== undefined ? Number(sc.confidence) : 0.5,
    state: sc.state || "unknown",
    mountDeltaDeg: sc.mount_delta_deg !== undefined ? Number(sc.mount_delta_deg) : null,
    innovationSpike: spike,
    backrestAngle: sc.backrest_angle_deg,
    postureDeviationCm: debugLean !== null ? debugLean : sc.posture_deviation_cm,
    enterCount: sc.enter_count,
    exitCount: sc.exit_count,
  });
}

/* ---------------- HUD rendering ---------------- */
function renderConnections(snapshot) {
  $("demo-ribbon").classList.toggle("hidden", !snapshot.demo);
  if (snapshot.demo) {
    setPill($("pill-sensor"), false, "仿真数据");
    setPill($("pill-cloud"), false, "云端");
    $("sample-clock").textContent = "回放时间轴";
    return;
  }
  const c = snapshot.connections || {};
  const serial = c.serial || {}, mqtt = c.mqtt || {};
  setPill($("pill-sensor"), serial.connected, serial.connected ? "传感器" : "传感器离线");
  setPill($("pill-cloud"), mqtt.connected, mqtt.connected ? "云端" : "云端离线");
}

function renderVerdict(snapshot) {
  const sc = snapshot.scenario || {};
  const stateKey = sc.state || "unknown";
  document.body.dataset.state = stateKey;
  $("state-label").textContent = sc.state_label || presenceLabels[stateKey] || stateKey;
  $("state-sub").textContent = interventionLabels[sc.intervention] || interventionLabels.none;
  const conf = sc.confidence !== undefined ? Number(sc.confidence) : null;
  $("confidence-fill").style.width = conf === null ? "0%" : `${Math.round(conf * 100)}%`;
  $("confidence-text").textContent = conf === null ? "置信度 --" : `置信度 ${Math.round(conf * 100)}%`;
}

let lastSampleTs = 0;
function renderMetrics(snapshot) {
  const sc = snapshot.scenario || {};
  const an = snapshot.analysis || {};
  const st = Number(snapshot.raw?.sample_ts || 0);
  if (st && st !== lastSampleTs) {
    lastSampleTs = st;
    const tick = $("sample-tick");
    if (tick) { tick.classList.add("flash"); window.setTimeout(() => tick.classList.remove("flash"), 160); }
  }
  if (!snapshot.demo && st) {
    const age = Math.max(0, Date.now() / 1000 - st);
    $("sample-clock").textContent = `采样 ${timeLabel(st)} · ${age < 2 ? "实时" : age.toFixed(0) + "s前"}`;
  }
  const dist = an.filtered_distance ?? sc.distance;
  $("distance-value").innerHTML = dist == null ? "--" : `${Number(dist).toFixed(1)}<small>cm</small>`;
  let microStd = (sc.features_5s && sc.features_5s.std) ?? sc.f5_trimmed_rms_delta ?? null;
  if (sc.f10_movement_power !== undefined && sc.f10_movement_power !== null) {
    microStd = Math.max(microStd || 0, Math.sqrt(Math.max(0, sc.f10_movement_power)) * 0.6);
  }
  $("micro-motion").innerHTML = microStd == null ? "--" : `${Number(microStd).toFixed(2)}<small>cm/5s</small>`;
  const sedentary = Number(sc.sedentary_seconds || 0);
  $("sedentary-value").innerHTML = sedentary > 1
    ? `${Math.floor(sedentary / 60)}<small>分</small>${Math.round(sedentary % 60)}<small>秒</small>` : "--";
  const score = sc.score ?? sc.focus_score;
  $("score-value").textContent = score == null ? "--" : Math.round(score);
}

function renderAiStrip(snapshot) {
  const ai = snapshot.ai || {};
  const line = $("ai-line");
  const last = ai.last_analysis;
  const heroText = last && (last.headline || last.summary);
  if (!heroText) { line.classList.add("hidden"); return; }
  // freshness contract: the analysis is a snapshot of the moment it was
  // triggered. If the engine state has moved on since, the strip must not
  // masquerade as a live conclusion — mark it stale or hide it.
  const now = Number(snapshot.server_ts || Date.now() / 1000);
  const ageSec = last.ts ? Math.max(0, now - last.ts) : 0;
  const currentState = (snapshot.scenario || {}).state;
  const stateMovedOn = last.engine_state && currentState && last.engine_state !== currentState;
  const stale = stateMovedOn || ageSec > 300;
  if (stale && ageSec > 600) { line.classList.add("hidden"); return; }
  line.classList.remove("hidden");
  line.dataset.mood = stale ? "stale" : (last.mood || "calm");
  const ageLabel = ageSec < 60 ? "刚刚" : ageSec < 3600 ? `${Math.round(ageSec / 60)}分钟前` : `${Math.round(ageSec / 3600)}小时前`;
  const prefix = stale ? `此前的判断 · ` : "";
  $("ai-line-text").textContent = heroText;
  const chip = line.querySelector(".ai-chip");
  if (chip) chip.textContent = stale ? `AI ${ageLabel}` : "AI";
  line.title = `${ageLabel}的分析${stateMovedOn ? " · 引擎状态已变化,等待新一轮分析" : ""}`;
}

/* ---------------- homepage calibration bar ---------------- */
let calibPrevStatus = null;
let calibDoneTimer = null;

function renderCalibBar(snapshot) {
  const bar = $("calib-bar");
  if (!bar) return;
  if (snapshot.demo) { bar.style.display = "none"; return; }
  bar.style.display = "";
  const calib = snapshot.calibration || {};
  const scenario = snapshot.scenario || {};
  const idle = $("calib-idle"), prog = $("calib-progress"), done = $("calib-done");
  const status = calib.status || "not_calibrated";

  // capture in progress: progress = samples / expected (1 Hz × duration)
  if (status === "capturing" && calib.capture) {
    idle.classList.add("hidden");
    done.classList.add("hidden");
    prog.classList.remove("hidden");
    const dur = Number(calib.capture.duration_seconds) || 20;
    const count = Number(calib.capture.sample_count) || 0;
    const pct = Math.min(99, Math.round((count / dur) * 100));
    $("calib-fill").style.width = pct + "%";
    $("calib-count").textContent = pct + "%";
    $("calib-progress-label").textContent = `采集基准中 · ${count}/${dur} · 保持自然办公`;
    calibPrevStatus = "capturing";
    return;
  }

  // capture just finished → flash done
  if (calibPrevStatus === "capturing" && status === "loaded") {
    prog.classList.add("hidden");
    idle.classList.add("hidden");
    done.classList.remove("hidden");
    const anchor = scenario.anchor_center_cm != null ? Math.round(scenario.anchor_center_cm) : null;
    $("calib-done-text").textContent = anchor != null ? `校准完成 · 基准锚点 ${anchor}cm` : "校准完成";
    if (calibDoneTimer) clearTimeout(calibDoneTimer);
    calibDoneTimer = setTimeout(() => {
      done.classList.add("hidden");
      idle.classList.remove("hidden");
    }, 7000);
    calibPrevStatus = "loaded";
    return;
  }

  // failure: honest feedback in the done slot, then back to idle
  if (status === "failed") {
    prog.classList.add("hidden");
    idle.classList.add("hidden");
    done.classList.remove("hidden");
    const err = String(calib.error || "校准失败");
    const cn = err.includes("invalid echoes") ? "采集期间波束多半为空——校准期间请保持自然在座" :
               err.includes("too unstable") ? "采集期间移动过大或曾离开——请保持在座重试" : "校准失败,请重试";
    $("calib-done-text").textContent = cn;
    const dot = document.querySelector(".calib-done-dot");
    if (dot) dot.style.background = "#f59e0b";
    if (calibDoneTimer) clearTimeout(calibDoneTimer);
    calibDoneTimer = setTimeout(() => {
      done.classList.add("hidden");
      idle.classList.remove("hidden");
      if (dot) dot.style.background = "";
    }, 7000);
    calibPrevStatus = "failed";
    return;
  }

  // idle state: copy depends on calibration quality
  prog.classList.add("hidden");
  if (done.classList.contains("hidden")) idle.classList.remove("hidden");
  const hint = $("calib-hint");
  const anchorSrc = scenario.anchor_source;
  if (status === "loaded" && calib.source === "seated_reference") {
    const anchor = scenario.anchor_center_cm != null ? Math.round(scenario.anchor_center_cm) : (calib.empty_distance_cm != null ? Math.round(calib.empty_distance_cm) : "--");
    hint.textContent = `基准 ${anchor}cm 已校准`;
    hint.classList.add("calib-ok");
    $("calib-start").textContent = "重新校准";
  } else if (anchorSrc === "bootstrap") {
    hint.textContent = "基准为临时自学习 · 建议校准";
    hint.classList.remove("calib-ok");
    $("calib-start").textContent = "校准座位基准";
  } else {
    hint.textContent = "基准未校准";
    hint.classList.remove("calib-ok");
    $("calib-start").textContent = "校准座位基准";
  }
  calibPrevStatus = status;
}

function renderDebug(snapshot) {
  const raw = snapshot.raw || {};
  const an = snapshot.analysis || {};
  $("temp-value").textContent = fmt(raw.temperature, 1, " °C");
  $("hum-value").textContent = fmt(raw.humidity, 1, " %");
  $("press-value").textContent = fmt(raw.pressure, 1, " hPa");
  $("roll-value").textContent = fmt(raw.roll, 1, "°");
  $("pitch-value").textContent = fmt(raw.pitch, 1, "°");
  $("yaw-value").textContent = fmt(raw.yaw, 1, "°");
  $("tilt-note").classList.toggle("hidden", !an.mount_tilted);

  $("uid-value").textContent = raw.uid || (snapshot.demo ? "仿真回放" : "--");
  $("port-value").textContent = raw.port || snapshot.connections?.serial?.port || "--";
  $("device-number").textContent = snapshot.connections?.cloud?.device_number || "--";
  const started = Number(snapshot.started_at || 0);
  const uptime = started ? Math.max(0, Math.round((snapshot.server_ts || Date.now() / 1000) - started)) : 0;
  $("uptime-value").textContent = `${Math.floor(uptime / 60)} 分 ${uptime % 60} 秒`;
  const errors = raw.errors ? Object.keys(raw.errors) : [];
  $("error-value").textContent = errors.length ? `${errors.length} 项` : "无";
  const calib = snapshot.calibration || {};
  const calibLabels = { loaded: "已加载", capturing: "采集中", failed: "失败", not_calibrated: "未校准" };
  $("calibration-value").textContent = calibLabels[calib.status] || calib.status || "--";
  $("sample-rate").textContent = raw.sample_ts ? timeLabel(raw.sample_ts) : "--";

  const ai = snapshot.ai || {};
  const pill = $("ai-status-pill");
  if (!ai.enabled) {
    pill.textContent = "未启用"; pill.className = "pill pill-muted";
    $("ai-empty").classList.remove("hidden");
    $("ai-body").classList.add("hidden");
  } else {
    const statusLabels = { running: "运行中", budget_exhausted: "预算耗尽", error_auth: "密钥错误", error_quota: "余额不足" };
    pill.textContent = ai.demo ? "演示样例" : (statusLabels[ai.status] || ai.status || "运行中");
    pill.className = ai.status === "running" || ai.demo ? "pill pill-ok" : "pill pill-warn";
    $("ai-budget").textContent = ai.demo ? "静态演示 · 无真实调用" :
      `累计 ¥${(ai.total_cost_cny || 0).toFixed(4)} / 上限 ¥${(ai.budget_cap_cny || 0).toFixed(2)} · ${ai.total_calls || 0} 次调用`;
    const last = ai.last_analysis;
    if (!last) {
      $("ai-empty").classList.remove("hidden");
      $("ai-body").classList.add("hidden");
    } else {
      $("ai-empty").classList.add("hidden");
      $("ai-body").classList.remove("hidden");
      const mood = last.mood || "calm";
      $("ai-body").dataset.mood = mood;
      $("ai-headline").textContent = last.headline || last.summary || "--";
      $("ai-narrative").textContent = last.narrative || (last.headline ? "" : (last.summary || ""));
      $("ai-narrative").classList.toggle("hidden", !last.narrative && !!last.headline);
      const ua = $("ai-useraction");
      if (last.user_action) { ua.textContent = "→ " + last.user_action; ua.classList.remove("hidden"); }
      else ua.classList.add("hidden");
      const legacy = $("ai-summary");
      if (legacy) legacy.remove();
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
  }

  const list = $("event-list");
  list.innerHTML = "";
  const events = snapshot.events || [];
  if (!events.length) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="event-time">--</span><span class="event-empty">${snapshot.demo ? "仿真回放模式 · 无实时事件" : "暂无事件"}</span>`;
    list.appendChild(li);
  } else {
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
}

function drawChart(series) {
  const canvas = $("trend-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const width = canvas.width, height = canvas.height;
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
  renderConnections(snapshot);
  renderVerdict(snapshot);
  renderMetrics(snapshot);
  renderAiStrip(snapshot);
  renderCalibBar(snapshot);
  renderDebug(snapshot);
  drawChart(snapshot.series || []);
  driveScene(snapshot);
}

/* ---------------- master frame loop ---------------- */
let lastFrameTs = 0;
function frame(tsMs) {
  const ts = tsMs / 1000;
  const dt = Math.min(0.05, ts - (lastFrameTs || ts));
  lastFrameTs = ts;

  let snap = null;
  if (currentTab === "desk" && !demoMode && liveSnapshot) {
    snap = liveSnapshot;
  } else if (demoData) {
    demoClock.t += dt;
    snap = demoFrame(currentTab);
  }
  if (snap) render(snap);
  if (scene) scene.step(dt || 0.016);
  requestAnimationFrame(frame);
}

/* ---------------- controls ---------------- */
async function sendControl(button, body, successText) {
  const result = $("control-result");
  button.disabled = true;
  result.textContent = "发送中…";
  try {
    if (runtimeMode !== "local") {
      result.textContent = runtimeMode === "cloud" ? "云端为只读实时通道——控制请用家中电脑打开本地看板" : "控制请求失败（演示模式无后端）";
      button.disabled = false;
      window.setTimeout(() => { result.textContent = ""; }, 4200);
      return;
    }
    const response = await fetch("/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const payload = await response.json();
    result.textContent = payload.ok ? successText : `未成功：${payload.message || payload.error || "unknown"}`;
  } catch (error) {
    result.textContent = "控制请求失败（演示模式无后端）";
  } finally {
    button.disabled = false;
    window.setTimeout(() => { result.textContent = ""; }, 4200);
  }
}

function bindControls() {
  $("debug-toggle").addEventListener("click", () => $("debug-drawer").classList.toggle("open"));
  $("debug-close").addEventListener("click", () => $("debug-drawer").classList.remove("open"));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $("debug-drawer").classList.remove("open");
  });
  $("beep-button").addEventListener("click", () => sendControl($("beep-button"), { action: "beep", ms: 120 }, "已触发一次短提示音"));
  $("music-button").addEventListener("click", () => sendControl($("music-button"), { action: "play_music" }, "已启动固定频率节奏版警告音"));
  $("calibrate-button").addEventListener("click", async () => {
    const ok = window.confirm("将进行 8 秒空场景校准。请确认超声视野内没有人体或目标物体，且传感器安装位置已经固定。继续？");
    if (!ok) return;
    await sendControl($("calibrate-button"), { action: "start_calibration", duration_seconds: 8 }, "已开始 8 秒空场景校准");
  });
  $("seated-calibrate-button").addEventListener("click", async () => {
    const ok = window.confirm("将进行 20 秒在座基准校准。请保持自然办公姿态（打字/阅读都算），系统会把这段时间的距离分布学为你的个人基准带。继续？");
    if (!ok) return;
    await sendControl($("seated-calibrate-button"), { action: "start_seated_calibration", duration_seconds: 20 }, "已开始 20 秒在座基准校准——请自然办公");
  });
  const calibStartHome = $("calib-start");
  if (calibStartHome) calibStartHome.addEventListener("click", async () => {
    const ok = window.confirm("将进行 20 秒在座基准校准。保持自然办公姿态（打字/阅读都算），系统会学习你的个人基准带。继续？");
    if (!ok) return;
    calibStartHome.disabled = true;
    try {
      const resp = await fetch("/api/control", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "start_seated_calibration", duration_seconds: 20 }),
      });
      const payload = await resp.json();
      if (!payload.ok) throw new Error(payload.message || "failed");
    } catch (err) {
      alert("校准启动失败：" + (err && err.message ? err.message : err));
    } finally {
      setTimeout(() => { calibStartHome.disabled = false; }, 2000);
    }
  });
  $("preview-button").addEventListener("click", async () => {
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
  });
  $("ai-analyze-button").addEventListener("click", () =>
    sendControl($("ai-analyze-button"), { action: "ai_analyze" }, "已请求一次 AI 分析（约数秒后刷新）"));

  // scenario tabs
  document.querySelectorAll(".sc-tab").forEach((tab) => {
    tab.addEventListener("click", async () => {
      document.querySelectorAll(".sc-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      currentTab = tab.dataset.sc;
      if (currentTab !== "desk" || demoMode) {
        try { await loadDemoData(); } catch (e) { console.error(e); }
      }
      demoClock.t = SCENARIO_OFFSETS[currentTab] || 0;
      if (scene) scene.setScenario(SCENARIO_IDS[currentTab]);
      applyModeLabels();
    });
  });

  // lab link resolution for static hosting
  if (location.hostname.endsWith("github.io")) {
    $("lab-link").href = "lab.html";
  }
}

/* ---------------- boot ---------------- */
const isStaticHost = location.hostname.endsWith("github.io") || location.protocol === "file:";
const forceDemo = new URLSearchParams(location.search).has("demo");

async function boot() {
  bindControls();
  demoClock.t = SCENARIO_OFFSETS.desk;
  runtimeMode = isLocalHost() && !isStaticHost ? "local" : null;
  if (forceDemo) {
    demoMode = true;
    fetchFailures = 99;
    try { await loadDemoData(); } catch (e) { console.error("demo load failed", e); }
    applyModeLabels();
  } else if (isStaticHost) {
    // static hosting: cloud realtime if the relay answers, demo replay otherwise
    const cloudUp = await probeCloud();
    if (cloudUp) {
      runtimeMode = "cloud";
      demoMode = false;
      fetchFailures = 0;
      applyModeLabels();
      pollState();
      window.setInterval(pollState, 1500);
      loadDemoData().catch(() => {});
    } else {
      runtimeMode = "demo";
      demoMode = true;
      fetchFailures = 99;
      try { await loadDemoData(); } catch (e) { console.error("demo load failed", e); }
      applyModeLabels();
    }
  } else {
    runtimeMode = "local";
    pollState();
    window.setInterval(pollState, 1000);
    // pre-load demo data as fallback
    loadDemoData().catch(() => {});
  }
  requestAnimationFrame(frame);
}
boot();

/* ================= session report panel ================= */
(() => {
  const panel = document.getElementById("report-panel");
  if (!panel) return;
  let minutes = 30;
  document.getElementById("report-toggle").addEventListener("click", () => panel.classList.toggle("open"));
  document.getElementById("report-close").addEventListener("click", () => panel.classList.remove("open"));
  document.querySelectorAll(".range-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".range-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      minutes = Number(btn.dataset.minutes) || 30;
    });
  });

  const STATE_COLORS = {
    active_focus: "#34d399", present: "#4ade80", disturbed: "#f59e0b",
    away: "#64748b", uncertain: "#94a3b8", mount_check: "#ef4444", initializing: "#475569",
  };

  function fmtDur(sec) {
    sec = Math.round(sec);
    if (sec < 60) return sec + "秒";
    const m = Math.floor(sec / 60), s = sec % 60;
    if (m < 60) return s ? `${m}分${s}秒` : `${m}分钟`;
    const h = Math.floor(m / 60);
    return `${h}小时${m % 60 ? (m % 60) + "分" : ""}`;
  }
  function fmtClock(ts) {
    const d = new Date(ts * 1000);
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }

  function drawCurve(curve) {
    const canvas = document.getElementById("report-curve");
    const ctx = canvas.getContext("2d");
    const W = canvas.width, H = canvas.height, pad = 8;
    ctx.clearRect(0, 0, W, H);
    if (!curve || curve.length < 2) return;
    const t0 = curve[0].ts, t1 = curve[curve.length - 1].ts, span = Math.max(1, t1 - t0);
    const x = (ts) => pad + ((ts - t0) / span) * (W - pad * 2);
    const y = (f) => H - pad - ((f == null ? 0 : f) / 100) * (H - pad * 2);
    ctx.strokeStyle = "rgba(255,255,255,.09)";
    ctx.lineWidth = 1;
    for (const frac of [0.25, 0.5, 0.75]) {
      ctx.beginPath(); ctx.moveTo(pad, H * frac); ctx.lineTo(W - pad, H * frac); ctx.stroke();
    }
    // state-colored segments
    for (let i = 1; i < curve.length; i++) {
      const a = curve[i - 1], b = curve[i];
      if (a.focus == null || b.focus == null) continue;
      ctx.strokeStyle = STATE_COLORS[b.state] || "#38bdf8";
      ctx.lineWidth = 2.2;
      ctx.beginPath(); ctx.moveTo(x(a.ts), y(a.focus)); ctx.lineTo(x(b.ts), y(b.focus)); ctx.stroke();
    }
    ctx.fillStyle = "rgba(220,228,240,.5)";
    ctx.font = "10px ui-monospace, monospace";
    ctx.fillText(fmtClock(t0), pad, H - 1);
    const endLabel = fmtClock(t1);
    ctx.fillText(endLabel, W - pad - ctx.measureText(endLabel).width, H - 1);
  }

  document.getElementById("report-generate").addEventListener("click", async () => {
    const genBtn = document.getElementById("report-generate");
    const empty = document.getElementById("report-empty");
    const body = document.getElementById("report-body");
    genBtn.disabled = true;
    genBtn.textContent = "聚合中…";
    try {
      const res = await fetch(`/api/session_report?minutes=${minutes}`, { cache: "no-store" });
      const rep = await res.json();
      if (!rep.ok) throw new Error(rep.message || rep.error || "no data");
      empty.classList.add("hidden");
      body.classList.remove("hidden");

      const occ = rep.occupancy || {}, focus = rep.focus || {}, sed = rep.sedentary || {}, dis = rep.disturbances || {};
      const cards = [
        { v: Math.round((occ.seated_ratio || 0) * 100) + "%", l: "在座占比", s: `离开 ${Math.round((occ.away_ratio || 0) * 100)}%` },
        { v: focus.mean != null ? Math.round(focus.mean) : "--", l: "平均专注", s: focus.min != null ? `最低 ${Math.round(focus.min)} · 最高 ${Math.round(focus.max)}` : "" },
        { v: fmtDur(rep.longest_focus_streak_seconds || 0), l: "最长稳定专注", s: "连续专注≥70" },
        { v: String(dis.count || 0), l: "扰动事件", s: `${dis.per_hour || 0} 次/小时` },
        { v: fmtDur(sed.longest_bout_seconds || 0), l: "最长久坐回合", s: sed.over_threshold_count ? `${sed.over_threshold_count} 次超阈值` : "均未超阈值" },
        { v: String(sed.bout_count || 0), l: "久坐回合数", s: `阈值 ${Math.round((sed.threshold_seconds || 1800) / 60)} 分钟` },
        { v: Math.round((rep.coverage || 0) * 100) + "%", l: "数据覆盖率", s: `${rep.samples} 样本 · ${rep.gap_count || 0} 处断流`, wide: true },
      ];
      document.getElementById("report-cards").innerHTML = cards.map((c) =>
        `<div class="rcard${c.wide ? " wide" : ""}"><div class="rv">${c.v}</div><div class="rl">${c.l}</div><div class="rs">${c.s || ""}</div></div>`
      ).join("");

      drawCurve(rep.focus_curve || []);

      const bouts = (sed.bouts || []).slice(-8);
      const maxDur = Math.max(60, ...bouts.map((b) => b.duration));
      document.getElementById("report-bouts").innerHTML = bouts.length
        ? bouts.map((b) => {
            const over = b.duration >= (sed.threshold_seconds || 1800);
            const w = Math.max(4, (b.duration / maxDur) * 180);
            return `<div class="bout-row"><span class="bout-label">${fmtClock(b.start)}–${fmtClock(b.end)}</span><span class="bout-bar${over ? " over" : ""}" style="width:${w}px"></span><span class="bout-label">${fmtDur(b.duration)}</span>${over ? '<span class="bout-flag">超阈值</span>' : ""}</div>`;
          }).join("")
        : '<div class="bout-row" style="color:rgba(220,228,240,.4)">窗口内无完整久坐回合</div>';

      const w = rep.window || {};
      document.getElementById("report-meta").textContent =
        `窗口 ${fmtClock(w.start || 0)}–${fmtClock(w.end || 0)} · 实际跨度 ${fmtDur(w.actual_span_seconds || 0)} · 锚点 ${rep.anchor_cm != null ? rep.anchor_cm + "cm" : "未建立"} · 生成于 ${fmtClock(rep.generated_at || 0)}`;
    } catch (err) {
      empty.classList.remove("hidden");
      body.classList.add("hidden");
      empty.textContent = "报告生成失败：" + (err && err.message ? err.message : err) + "——时段内可能还没有足够的采集数据。";
    } finally {
      genBtn.disabled = false;
      genBtn.textContent = "生成";
    }
  });
})();

/* ================= web push subscription ================= */
(() => {
  const bell = document.getElementById("push-toggle");
  if (!bell) return;

  function isIosPwa() {
    return window.navigator.standalone === true ||
      (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches);
  }
  function isIos() {
    return /iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  }
  function pushSupported() {
    return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  }

  function refreshBell() {
    if (runtimeMode !== "cloud") { bell.classList.add("hidden"); return; }
    bell.classList.remove("hidden");
    if (!pushSupported()) { bell.textContent = "通知不可用"; bell.dataset.state = "unsupported"; return; }
    if (Notification.permission === "granted") { bell.textContent = "通知已开"; bell.dataset.state = "on"; }
    else if (Notification.permission === "denied") { bell.textContent = "通知被禁"; bell.dataset.state = "denied"; }
    else { bell.textContent = "开启通知"; bell.dataset.state = "off"; }
  }

  function urlB64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const rawData = atob(base64);
    const outputArray = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; ++i) outputArray[i] = rawData.charCodeAt(i);
    return outputArray;
  }

  bell.addEventListener("click", async () => {
    if (runtimeMode !== "cloud" || !pushSupported()) return;
    if (isIos() && !isIosPwa()) {
      alert("iPhone 上需要先把本页添加到主屏幕(分享 → 添加到主屏幕),再从主屏幕图标打开,才能开启通知——这是 iOS 对网页通知的硬性要求。");
      return;
    }
    if (Notification.permission === "denied") {
      alert("通知权限被系统拒绝过——需要在系统设置里为这个网页应用重新开启。");
      return;
    }
    if (Notification.permission === "granted") {
      alert("通知已经开启。久坐超时、离开后被重新检测到时,会收到提醒。");
      return;
    }
    bell.disabled = true;
    try {
      const permission = await Notification.requestPermission();
      if (permission !== "granted") { refreshBell(); return; }
      const keyResp = await fetch(`${CLOUD_CONFIG.baseUrl}/api/push/vapid-key`, { cache: "no-store" });
      const keyPayload = await keyResp.json();
      if (!keyPayload.public_key) throw new Error("云端 push 未就绪");
      const registration = await navigator.serviceWorker.ready;
      const subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlB64ToUint8Array(keyPayload.public_key),
      });
      const resp = await fetch(`${CLOUD_CONFIG.baseUrl}/api/push/subscribe?token=${encodeURIComponent(CLOUD_CONFIG.token)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ subscription: subscription.toJSON() }),
      });
      const payload = await resp.json();
      if (!payload.ok) throw new Error(payload.error || "登记失败");
      bell.textContent = "通知已开";
      bell.dataset.state = "on";
    } catch (err) {
      alert("开启通知失败:" + (err && err.message ? err.message : err));
    } finally {
      bell.disabled = false;
      refreshBell();
    }
  });

  // refresh visibility whenever mode resolves; poll lazily
  const timer = setInterval(() => {
    refreshBell();
    if (!bell.classList.contains("hidden") || runtimeMode) clearInterval(timer);
  }, 1200);
  window.addEventListener("load", () => setTimeout(refreshBell, 2500));
})();
