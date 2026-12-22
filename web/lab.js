/* FocusMate Scenario Intelligence Lab
   Vanilla web platform: Canvas2D, Pointer Events, View Transitions,
   CSS container queries, spring motion and accessibility-first controls. */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const STATE_LABELS_ZH = {
  away: "离开", present: "在座", active_focus: "活跃专注", too_close: "距离过近", sedentary: "久坐",
  mount_check: "安装自检", uncertain: "不确定", initializing: "初始化",
  empty_bed: "空床", occupied_quiet: "在床·安静", occupied_moving: "在床·活动", occupied_transition: "在床·转移",
  sit_up: "坐起", out_of_bed: "离床", crossing: "门口穿越", occupied: "房间占用", vacant_grace: "空置宽限",
  vacant_setback: "节能 setback",
};


const TRUTH_LABELS_ZH = {
  away: "离开", transition_in: "进入座位", present: "在座", too_close: "过近", sedentary: "低活动", transition_out: "离开座位",
  empty_bed: "空床", entering: "上床", occupied_quiet: "在床·安静", occupied_moving: "在床·活动",
  sit_up_transition: "坐起转移", sit_up: "坐起", exit_transition: "离床转移", empty_after_exit: "离床后空床",
  crossing_enter: "穿越·进入", crossing_exit: "穿越·离开", occupied: "房间占用", vacant: "房间空置",
  walkby: "短暂经过", bedside_walkby: "床边干扰", shallow_reversal: "浅层折返",
};


const REASON_LABELS_ZH = {
  "attachment attitude changed beyond configured tolerance": "安装载体姿态变化超过容差",
  "valid echo ratio too low for trustworthy desk-state inference": "有效回声比例不足，桌面状态不可信",
  "range evidence inconsistent with a seated occupant": "距离证据不符合在座目标",
  "confirmed close-range episode with hysteresis": "近距离事件已通过确认与迟滞",
  "low movement variability sustained beyond duration threshold": "低运动变异持续时间超过阈值",
  "occupied with normal micro-movement": "在座且存在正常微活动",
  "occupied with stable range evidence": "在座且距离证据稳定",
  "insufficient range evidence": "距离证据不足",
  "valid echo ratio too low for bed-state inference": "有效回声比例不足，床态不可信",
  "bed remains empty after an occupied episode": "占用事件后床面保持为空",
  "occupied echo collapsed to empty-bed baseline within exit window": "占用回声在离床窗口内回到空床 baseline",
  "range matches empty-bed baseline": "距离匹配空床 baseline",
  "target moved toward ceiling-mounted sensor consistent with sitting up": "目标向顶棚/床头传感器靠近，符合坐起几何",
  "dominant range trend indicates enter/sit/exit transition rather than oscillatory movement": "主导距离趋势更像上床/坐起/离床转移，而非反复活动",
  "elevated detrended oscillation power": "去趋势后的振荡功率升高",
  "stable occupied range": "占用距离稳定",
  "valid echo ratio too low for trustworthy occupancy inference": "有效回声比例不足，占用推断不可信",
  "doorway sensor attachment attitude changed beyond tolerance": "门口传感器安装姿态变化超过容差",
  "range depletion exceeds doorway trigger": "距离缺损超过门口穿越触发阈值",
  "signed doorway count indicates occupied room": "signed count 指示房间仍被占用",
  "room empty but within energy setback delay": "房间为空，但仍在节能延迟宽限期",
  "vacancy duration exceeds energy setback delay": "空置时长超过节能 setback 延迟",
  "presence candidate has not sustained long enough to confirm occupancy": "在座候选证据尚未持续足够时间，暂不确认 occupancy",
  "presence is fading but away dwell has not confirmed departure": "在座证据正在消退，但离开持续时长尚未确认",
  "bed occupancy candidate has not sustained long enough to confirm presence": "床面非空候选尚未持续足够时间，暂不确认在床",
  "empty-bed echo has not persisted long enough to confirm exit": "空床回声尚未持续足够时间，暂不确认离床",
  "bed remains empty after confirmed occupancy": "确认在床后，床面持续回到空床 baseline",
  "sustained flat depletion indicates doorway obstruction or someone dwelling in the beam": "持续平坦 depletion 表明门口遮挡或有人停留在波束内",
};

const COST_LABELS_ZH = {
  final_occupancy_error_per_person: "最终人数误差",
  mean_occupancy_error: "平均人数误差",
  wrong_direction_decision: "错误方向计数",
  truth_miss: "漏检穿越",
  matched_abstention: "弃权成本",
  false_count_update: "虚假计数更新",
  count_mismatch: "计数矛盾",
};

const METRIC_LABELS_ZH = {
  presence_accuracy: "strict 在座准确率", presence_decision_accuracy: "决策在座准确率", presence_coverage: "在座决策覆盖率", presence_abstained_frames: "在座弃权帧",
  false_occupied_frames: "误认在座帧", close_latency_seconds: "过近检测延迟", false_close_frames: "误报过近帧", sedentary_transition_events: "久坐转移事件", frames: "回归帧数",
  bed_occupancy_accuracy: "strict 在床准确率", bed_occupancy_decision_accuracy: "决策在床准确率", bed_occupancy_coverage: "在床决策覆盖率", bed_occupancy_abstained_frames: "在床弃权帧",
  false_exit_frames: "误报离床帧", exit_latency_seconds: "离床延迟", exit_lead_seconds: "离床提前量", exit_signed_offset_seconds: "离床 signed offset",
  situp_detected: "坐起检出", situp_first_ts: "首次坐起时间", restlessness_peak: "活动指数峰值",
  truth_crossing_count: "真实穿越数", detected_crossing_count: "检测穿越数", direction_decision_count: "方向决策数", direction_abstention_count: "方向弃权数",
  direction_abstention_rate: "方向弃权率", direction_accuracy: "条件方向准确率", final_occupancy_count: "最终占用数", truth_final_occupancy_count: "真实最终占用",
  final_occupancy_error: "最终占用误差", mean_abs_occupancy_error: "平均占用误差", max_abs_occupancy_error: "最大占用误差", mean_completion_latency_seconds: "平均完成延迟",
  wrong_direction_decisions: "错误方向决策", count_updating_crossing_count: "计数更新穿越", overlap_suspected_count: "疑似重叠事件", overlap_blocked_count: "重叠阻止计数",
  static_obstruction_count: "静态遮挡事件", false_crossing_count: "虚假穿越数", truth_miss_count: "漏检穿越数", final_count_mismatch_count: "最终计数矛盾",
};

const CURATED_METRIC_KEYS = {
  desk_copilot: [
    "presence_accuracy", "presence_decision_accuracy", "presence_coverage", "false_occupied_frames",
    "close_latency_seconds", "false_close_frames", "sedentary_transition_events", "frames",
  ],
  nightguard_backrest: [
    "bed_occupancy_accuracy", "bed_occupancy_decision_accuracy", "bed_occupancy_coverage", "false_exit_frames",
    "exit_latency_seconds", "situp_detected", "restlessness_peak", "frames",
  ],
  roompulse_doorway: [
    "truth_crossing_count", "detected_crossing_count", "direction_accuracy", "direction_abstention_rate",
    "final_occupancy_error", "mean_abs_occupancy_error", "overlap_blocked_count", "mean_completion_latency_seconds",
  ],
};

const CHAIN_ITEMS = [
  ["demand", "需求"],
  ["scene", "场景"],
  ["design", "设计"],
  ["algorithm", "算法"],
  ["deployment", "落地"],
  ["monitoring", "监看"],
];

const app = {
  catalog: null,
  scenarios: [],
  stress: null,
  policy: null,
  activeIndex: 0,
  activeVariantKey: "nominal",
  variantLoadingKey: null,
  variantRequestToken: 0,
  adversarialCatalog: null,
  adversarialPromise: null,
  adversarialError: null,
  chainKey: "demand",
  time: 0,
  frameIndex: 0,
  playing: true,
  speed: 8,
  scrubbing: false,
  motionPaused: false,
  particles: [],
  staticLayer: null,
  sceneSize: { width: 0, height: 0, dpr: 1 },
  timelineSize: { width: 0, height: 0, dpr: 1 },
  needsStaticRender: true,
  lastDomFrame: -1,
  lastTimestamp: performance.now(),
  confidenceSpring: null,
  scoreSpring: null,
};

class SpringValue {
  constructor(value = 0, response = 0.42, dampingRatio = 1.0) {
    this.value = value;
    this.target = value;
    this.velocity = 0;
    this.response = response;
    this.dampingRatio = dampingRatio;
  }

  setTarget(target) {
    this.target = Number.isFinite(target) ? target : this.target;
  }

  tick(dt) {
    if (prefersReducedMotion.matches || app.motionPaused) {
      this.value = this.target;
      this.velocity = 0;
      return this.value;
    }
    const omega = (2 * Math.PI) / Math.max(0.12, this.response);
    const stiffness = omega * omega;
    const damping = 2 * this.dampingRatio * omega;
    const step = Math.min(0.04, Math.max(0.001, dt));
    const acceleration = -stiffness * (this.value - this.target) - damping * this.velocity;
    this.velocity += acceleration * step;
    this.value += this.velocity * step;
    if (Math.abs(this.value - this.target) < 0.0005 && Math.abs(this.velocity) < 0.0005) {
      this.value = this.target;
      this.velocity = 0;
    }
    return this.value;
  }
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function hexToRgb(hex) {
  const normalized = hex.replace("#", "");
  const value = parseInt(normalized.length === 3 ? normalized.split("").map((x) => x + x).join("") : normalized, 16);
  return { r: (value >> 16) & 255, g: (value >> 8) & 255, b: value & 255 };
}

function alpha(hex, opacity) {
  const { r, g, b } = hexToRgb(hex);
  return `rgba(${r}, ${g}, ${b}, ${opacity})`;
}

function roundedRect(ctx, x, y, width, height, radius) {
  const r = Math.min(radius, width / 2, height / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + width, y, x + width, y + height, r);
  ctx.arcTo(x + width, y + height, x, y + height, r);
  ctx.arcTo(x, y + height, x, y, r);
  ctx.arcTo(x, y, x + width, y, r);
  ctx.closePath();
}

function fitCanvas(canvas, sizeState) {
  const rect = canvas.getBoundingClientRect();
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const width = Math.max(1, Math.round(rect.width));
  const height = Math.max(1, Math.round(rect.height));
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
  }
  sizeState.width = width;
  sizeState.height = height;
  sizeState.dpr = dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return ctx;
}

function formatSeconds(value) {
  return `${Math.max(0, value).toFixed(1)}s`;
}

function formatMetricValue(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") {
    if (Number.isInteger(value)) return String(value);
    return value.toFixed(Math.abs(value) < 10 ? 2 : 1).replace(/\.0+$/, "");
  }
  return String(value);
}

function metricLabel(key) {
  return METRIC_LABELS_ZH[key] || key.replace(/_/g, " ");
}

function currentScenario() {
  const base = app.scenarios[app.activeIndex];
  if (!base || app.activeVariantKey === "nominal") return base;
  const variant = (base.variants || []).find((item) => item.variant_key === app.activeVariantKey);
  if (!variant) return base;
  return {
    ...base,
    ...variant,
    title: `${base.short_title || base.title} · ${variant.title}`,
    subtitle: variant.subtitle || base.subtitle,
    base_title: base.title,
    is_adversarial: true,
  };
}

function frameAt(index = app.frameIndex) {
  const scenario = currentScenario();
  if (!scenario) return null;
  return scenario.inference[clamp(index, 0, scenario.inference.length - 1)];
}

function truthAt(index = app.frameIndex) {
  const scenario = currentScenario();
  if (!scenario) return null;
  return scenario.series[clamp(index, 0, scenario.series.length - 1)];
}

function indexForTime(scenario, time) {
  return clamp(Math.floor(time / scenario.dt), 0, scenario.inference.length - 1);
}

function setAccent(hex) {
  const { r, g, b } = hexToRgb(hex);
  document.documentElement.style.setProperty("--accent", hex);
  document.documentElement.style.setProperty("--accent-rgb", `${r}, ${g}, ${b}`);
}

async function boot() {
  app.confidenceSpring = new SpringValue(0, 0.44, 1.0);
  app.scoreSpring = new SpringValue(0, 0.50, 1.0);
  bindStaticControls();
  try {
    const response = await fetch("data/scenario_demos.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    app.catalog = await response.json();
    app.scenarios = app.catalog.scenarios;
    if (!app.scenarios.length) throw new Error("scenario catalog is empty");
    const frameTotal = app.scenarios.reduce((sum, scenario) => sum + (scenario.inference || []).length + (scenario.variants || []).reduce((variantSum, variant) => variantSum + ((variant.inference || []).length || variant.frame_count || 0), 0), 0);
    $("#proof-frames").textContent = frameTotal.toLocaleString("zh-CN");
    $("#proof-scenarios").textContent = String(app.scenarios.length);
    renderScenarioNavigation();
    selectScenario(0, { immediate: true });
    loadStressBenchmark();
    loadPolicyCalibration();
    primeAdversarialCatalog();
    requestAnimationFrame(tick);
  } catch (error) {
    showLoadError(error);
  }
}


function integrateAdversarialCatalog(catalog) {
  const grouped = catalog.variants_by_scenario || {};
  app.scenarios.forEach((base) => {
    const shells = new Map((base.variants || []).map((variant) => [variant.variant_key, variant]));
    base.variants = (grouped[base.id] || []).map((variant) => ({
      ...(shells.get(variant.variant_key) || {}),
      ...variant,
    }));
  });
  app.adversarialCatalog = catalog;
  app.adversarialError = null;
  return catalog;
}

function ensureAdversarialCatalog() {
  if (app.adversarialCatalog) return Promise.resolve(app.adversarialCatalog);
  if (!app.adversarialPromise) {
    app.adversarialPromise = fetch("data/scenario_adversarial.json", { cache: "no-store" })
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
      })
      .then((catalog) => integrateAdversarialCatalog(catalog))
      .catch((error) => {
        app.adversarialError = error.message;
        app.adversarialPromise = null;
        throw error;
      });
  }
  return app.adversarialPromise;
}

function primeAdversarialCatalog() {
  const start = () => {
    ensureAdversarialCatalog().catch(() => {
      // The edge gallery is progressive enhancement; nominal replay stays usable
      // even if the optional lazy payload is unavailable.
    });
  };
  if ("requestIdleCallback" in window) window.requestIdleCallback(start, { timeout: 1800 });
  else window.setTimeout(start, 700);
}

async function loadStressBenchmark() {
  try {
    const response = await fetch("data/stress_benchmark.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    app.stress = await response.json();
  } catch (error) {
    app.stress = { error: error.message };
  }
  renderStressBenchmark();
}

async function loadPolicyCalibration() {
  try {
    const response = await fetch("data/policy_calibration.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    app.policy = await response.json();
  } catch (error) {
    app.policy = { error: error.message };
  }
  renderPolicyCalibration();
}

function showLoadError(error) {
  const shell = $("#stage-shell");
  shell.innerHTML = `
    <div style="padding: 42px; max-width: 720px">
      <h2 style="margin-top:0">Scenario demo catalog 加载失败</h2>
      <p style="color:var(--muted);line-height:1.7">请通过本地服务访问，例如 <code>./scripts/run.sh</code> 后打开 <code>http://127.0.0.1:8787/lab</code>。错误：${escapeHtml(error.message)}</p>
    </div>`;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
}

function bindRovingTabs(container, selector, activate) {
  container.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    const tabs = $$(selector, container);
    if (!tabs.length) return;
    const current = Math.max(0, tabs.indexOf(document.activeElement));
    let next = current;
    if (event.key === "ArrowRight") next = (current + 1) % tabs.length;
    if (event.key === "ArrowLeft") next = (current - 1 + tabs.length) % tabs.length;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = tabs.length - 1;
    event.preventDefault();
    tabs[next].focus();
    activate(next, tabs[next]);
  });
}

function bindStaticControls() {
  $("#play-button").addEventListener("click", () => {
    app.playing = !app.playing;
    updatePlayButton();
  });
  $("#restart-button").addEventListener("click", () => {
    app.time = 0;
    app.frameIndex = 0;
    app.playing = true;
    updatePlayButton();
    updateTimelineDom(true);
  });
  $("#speed-button").addEventListener("click", () => {
    const speeds = [4, 8, 16, 32];
    const next = speeds[(speeds.indexOf(app.speed) + 1) % speeds.length];
    app.speed = next;
    $("#speed-button").textContent = `${next}×`;
  });
  $("#motion-toggle").addEventListener("click", (event) => {
    app.motionPaused = !app.motionPaused;
    document.body.classList.toggle("motion-paused", app.motionPaused);
    event.currentTarget.setAttribute("aria-pressed", String(app.motionPaused));
    event.currentTarget.textContent = app.motionPaused ? "恢复动效" : "暂停动效";
  });

  bindRovingTabs($("#scenario-tabs"), ".scenario-tab", (index) => selectScenario(index));
  bindRovingTabs($("#variant-tabs"), ".variant-tab", (index) => {
    const tabs = $$(".variant-tab", $("#variant-tabs"));
    if (tabs[index]) tabs[index].click();
  });
  bindRovingTabs($("#chain-tabs"), ".chain-tab", (index, tab) => {
    app.chainKey = (CHAIN_ITEMS[index] || CHAIN_ITEMS[0])[0];
    renderChainTabs();
    const replacement = $$(".chain-tab", $("#chain-tabs"))[index];
    if (replacement) replacement.focus();
  });

  const range = $("#scrub-range");
  range.addEventListener("input", () => {
    const scenario = currentScenario();
    if (!scenario) return;
    app.time = (Number(range.value) / 1000) * scenario.duration;
    app.frameIndex = indexForTime(scenario, app.time);
    updateTimelineDom(true);
  });

  const timelineWrap = $("#timeline-wrap");
  timelineWrap.addEventListener("pointerdown", (event) => {
    if (!currentScenario()) return;
    timelineWrap.setPointerCapture(event.pointerId);
    app.scrubbing = true;
    updateTimelineTooltip(event);
    scrubToPointer(event);
  });
  timelineWrap.addEventListener("pointermove", (event) => {
    updateTimelineTooltip(event);
    if (app.scrubbing) scrubToPointer(event);
  });
  timelineWrap.addEventListener("pointerleave", () => hideTimelineTooltip());
  const finishScrub = (event) => {
    if (!app.scrubbing) return;
    app.scrubbing = false;
    try { timelineWrap.releasePointerCapture(event.pointerId); } catch (_) { /* pointer may already be released */ }
  };
  timelineWrap.addEventListener("pointerup", finishScrub);
  timelineWrap.addEventListener("pointercancel", finishScrub);

  window.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key) || event.metaKey || event.ctrlKey || event.altKey) return;
    const interactive = event.target && event.target.closest && event.target.closest("input, textarea, select, button, a, [role='tab']");
    if (interactive) return;
    const scenario = currentScenario();
    if (!scenario) return;
    event.preventDefault();
    const frames = event.shiftKey ? 10 : 1;
    const direction = event.key === "ArrowRight" ? 1 : -1;
    app.time = clamp(app.time + direction * frames * scenario.dt, 0, scenario.duration);
    app.frameIndex = indexForTime(scenario, app.time);
    app.playing = false;
    updatePlayButton();
    updateTimelineDom(true);
  });

  window.addEventListener("resize", () => {
    app.needsStaticRender = true;
  }, { passive: true });
}

function updateTimelineTooltip(event) {
  const scenario = currentScenario();
  const tooltip = $("#timeline-tooltip");
  if (!scenario || !tooltip) return;
  const wrap = $("#timeline-wrap");
  const rect = wrap.getBoundingClientRect();
  const u = clamp((event.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
  const time = u * scenario.duration;
  const index = indexForTime(scenario, time);
  const frame = frameAt(index);
  const sample = truthAt(index);
  if (!frame || !sample) return;
  const localX = clamp(event.clientX - rect.left, 8, Math.max(8, rect.width - 196));
  const localY = clamp(event.clientY - rect.top - 12, 8, Math.max(8, rect.height - 92));
  const state = frame.state_label || STATE_LABELS_ZH[frame.state] || frame.state || "—";
  tooltip.innerHTML = `
    <strong>${escapeHtml(formatSeconds(frame.ts))} · ${escapeHtml(state)}</strong>
    <span><em>raw</em><b>${escapeHtml(formatMetricValue(sample.distance))} cm</b></span>
    <span><em>filtered</em><b>${escapeHtml(formatMetricValue(frame.distance))} cm</b></span>
    <span><em>change</em><b>${escapeHtml(formatMetricValue(frame.cp_probability))} posterior</b></span>`;
  tooltip.style.transform = `translate3d(${Math.round(localX + 12)}px, ${Math.round(localY)}px, 0)`;
  tooltip.classList.add("visible");
}

function hideTimelineTooltip() {
  const tooltip = $("#timeline-tooltip");
  if (tooltip) tooltip.classList.remove("visible");
}

function scrubToPointer(event) {
  const scenario = currentScenario();
  const rect = $("#timeline-wrap").getBoundingClientRect();
  const u = clamp((event.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
  app.time = u * scenario.duration;
  app.frameIndex = indexForTime(scenario, app.time);
  updateTimelineDom(true);
}

function updatePlayButton() {
  const button = $("#play-button");
  button.setAttribute("aria-pressed", String(app.playing));
  button.setAttribute("aria-label", app.playing ? "暂停播放" : "继续播放");
}

function renderScenarioNavigation() {
  const tabs = $("#scenario-tabs");
  const cards = $("#scenario-cards");
  tabs.innerHTML = "";
  cards.innerHTML = "";

  app.scenarios.forEach((scenario, index) => {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "scenario-tab";
    tab.id = `scenario-tab-${scenario.id}`;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", "stage-shell");
    tab.style.setProperty("--tab-accent", scenario.accent);
    tab.textContent = scenario.short_title;
    tab.addEventListener("click", () => selectScenario(index));
    tabs.appendChild(tab);

    const card = document.createElement("article");
    card.className = "scenario-card";
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    card.setAttribute("aria-label", `选择 ${scenario.title}`);
    card.style.setProperty("--card-accent", scenario.accent);
    card.innerHTML = `
      <span class="card-index">Candidate 0${index + 1}</span>
      <h3>${escapeHtml(scenario.title)}</h3>
      <p>${escapeHtml(scenario.subtitle)}</p>
      <span class="card-persona">${escapeHtml(scenario.persona)}</span>
      <div class="card-outcome">${escapeHtml(scenario.outcome)}</div>
    `;
    card.addEventListener("click", () => selectScenario(index));
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        selectScenario(index);
      }
    });
    card.addEventListener("pointermove", (event) => {
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--mx", `${((event.clientX - rect.left) / rect.width) * 100}%`);
      card.style.setProperty("--my", `${((event.clientY - rect.top) / rect.height) * 100}%`);
    });
    cards.appendChild(card);
  });
}

function selectScenario(index, options = {}) {
  const update = () => {
    const previousNormalized = currentScenario() ? app.time / currentScenario().duration : 0;
    app.activeIndex = index;
    app.activeVariantKey = "nominal";
    app.variantLoadingKey = null;
    app.variantRequestToken += 1;
    const scenario = currentScenario();
    setAccent(scenario.accent);
    app.time = options.immediate ? 0 : previousNormalized * scenario.duration;
    app.frameIndex = indexForTime(scenario, app.time);
    app.lastDomFrame = -1;
    app.needsStaticRender = true;
    app.chainKey = "demand";
    renderActiveScenario();
  };

  if (!options.immediate && document.startViewTransition && !prefersReducedMotion.matches && !app.motionPaused) {
    document.startViewTransition(update);
  } else {
    update();
  }
}

function selectVariant(key) {
  if (app.activeVariantKey === key && app.variantLoadingKey !== key) return;
  const base = app.scenarios[app.activeIndex];
  if (!base) return;
  const requestToken = ++app.variantRequestToken;
  const variant = (base.variants || []).find((item) => item.variant_key === key);
  if (key !== "nominal" && !variant) return;

  const applySelection = () => {
    if (requestToken !== app.variantRequestToken) return;
    app.variantLoadingKey = null;
    app.activeVariantKey = key;
    const selected = currentScenario();
    app.time = key === "nominal" ? 0 : Math.max(0, Number(selected?.focus_ts || 0) - 1.5);
    app.frameIndex = selected ? indexForTime(selected, app.time) : 0;
    app.playing = true;
    updatePlayButton();
    renderActiveScenario();
  };

  if (key !== "nominal" && variant && !variant.series) {
    app.variantLoadingKey = key;
    renderVariantTabs();
    ensureAdversarialCatalog()
      .then(() => applySelection())
      .catch((error) => {
        if (requestToken !== app.variantRequestToken) return;
        app.variantLoadingKey = null;
        renderVariantTabs();
        const caption = $("#scene-caption");
        if (caption) caption.textContent = `Adversarial fixture 加载失败：${error.message}`;
      });
    return;
  }
  applySelection();
}

function renderVariantTabs() {
  const container = $("#variant-tabs");
  const base = app.scenarios[app.activeIndex];
  if (!container || !base) return;
  const variants = [
    { variant_key: "nominal", title: "Nominal regression" },
    ...(base.variants || []),
  ];
  container.innerHTML = "";
  variants.forEach((variant) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "variant-tab";
    button.setAttribute("role", "tab");
    const loading = variant.variant_key === app.variantLoadingKey;
    button.classList.toggle("loading", loading);
    button.setAttribute("aria-selected", String(variant.variant_key === app.activeVariantKey));
    button.setAttribute("aria-busy", String(loading));
    button.tabIndex = variant.variant_key === app.activeVariantKey ? 0 : -1;
    button.textContent = loading ? `${variant.title} · 加载中` : variant.title;
    button.addEventListener("click", () => selectVariant(variant.variant_key));
    container.appendChild(button);
  });
}

function renderActiveScenario() {
  const scenario = currentScenario();
  $$(".scenario-tab").forEach((tab, index) => {
    tab.setAttribute("aria-selected", String(index === app.activeIndex));
    tab.tabIndex = index === app.activeIndex ? 0 : -1;
  });
  $$(".scenario-card").forEach((card, index) => {
    card.classList.toggle("active", index === app.activeIndex);
    card.setAttribute("aria-pressed", String(index === app.activeIndex));
  });
  renderVariantTabs();
  $("#active-title").textContent = scenario.title;
  $("#scene-caption").textContent = scenario.insight || scenario.subtitle;
  $("#scene-badge").textContent = scenario.badge || "NOMINAL REGRESSION";
  $("#timeline-legend").textContent = scenario.id === "roompulse_doorway" ? "色块为穿越事件；虚线=未计数 · 底部彩条=状态" : "拖动或按 ← → 精确移动 · 底部彩条=状态";
  renderChainTabs();
  renderMetrics();
  renderEvents();
  renderEvidence();
  renderStressBenchmark();
  seedParticles();
  updateTimelineDom(true);
  updateInferenceDom(true);
}

function renderChainTabs() {
  const container = $("#chain-tabs");
  container.innerHTML = "";
  CHAIN_ITEMS.forEach(([key, label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chain-tab";
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(key === app.chainKey));
    button.tabIndex = key === app.chainKey ? 0 : -1;
    button.textContent = label;
    button.addEventListener("click", () => {
      app.chainKey = key;
      renderChainTabs();
    });
    container.appendChild(button);
  });
  renderChainPanel();
}

function renderChainPanel() {
  const scenario = currentScenario();
  const active = CHAIN_ITEMS.find(([key]) => key === app.chainKey) || CHAIN_ITEMS[0];
  const panel = $("#chain-panel");
  panel.innerHTML = `
    <h3>${escapeHtml(active[1])}</h3>
    <p>${escapeHtml(scenario.chain[active[0]])}</p>
    <span class="chain-note">${escapeHtml(scenario.time_compression_note)}</span>
  `;
}

function renderMetrics() {
  const scenario = currentScenario();
  const container = $("#metric-grid");
  container.innerHTML = "";
  const preferred = CURATED_METRIC_KEYS[scenario.id] || [];
  const seen = new Set();
  const entries = [];
  preferred.forEach((key) => {
    if (Object.prototype.hasOwnProperty.call(scenario.metrics, key) && typeof scenario.metrics[key] !== "object") {
      entries.push([key, scenario.metrics[key]]);
      seen.add(key);
    }
  });
  Object.entries(scenario.metrics).forEach(([key, value]) => {
    if (!seen.has(key) && typeof value !== "object" && entries.length < 8) entries.push([key, value]);
  });
  entries.slice(0, 8).forEach(([key, value]) => {
    const tile = document.createElement("div");
    tile.className = "metric-tile";
    tile.innerHTML = `<span>${escapeHtml(formatMetricValue(value))}</span><small>${escapeHtml(metricLabel(key))}</small>`;
    container.appendChild(tile);
  });
}

function describeEvent(event) {
  if (event.type === "doorway_crossing") {
    const directionCopy = event.direction === "enter" ? "进入" : event.direction === "exit" ? "离开" : "方向存疑";
    const confidence = Number.isFinite(Number(event.direction_confidence)) ? `${Math.round(event.direction_confidence * 100)}%` : "—";
    const caveats = [];
    if (event.count_updated === false) caveats.push("未更新计数");
    if (event.multi_person_overlap_suspected) caveats.push(`重叠峰 ×${event.estimated_peak_count || 2}`);
    if (event.traversal_evidence_ok === false) caveats.push("穿越深度不足");
    if (event.static_obstruction_suspected) caveats.push("静态遮挡");
    return {
      title: `${directionCopy}穿越 · confidence ${confidence}`,
      detail: `${formatSeconds(event.ts)} · duration ${event.duration_seconds}s · occupancy ${event.occupancy_count}${caveats.length ? " · " + caveats.join(" · ") : ""}`,
    };
  }
  if (event.type === "scenario_state_change") {
    return {
      title: `${STATE_LABELS_ZH[event.previous] || event.previous} → ${STATE_LABELS_ZH[event.state] || event.state}`,
      detail: `${formatSeconds(event.ts)} · ${REASON_LABELS_ZH[event.reason] || event.reason || "state transition"}`,
    };
  }
  return {
    title: event.label || event.type || "event",
    detail: formatSeconds(event.ts || 0),
  };
}

function renderEvents() {
  const scenario = currentScenario();
  const list = $("#event-list");
  list.innerHTML = "";
  const events = [...scenario.events]
    .filter((event) => event.type)
    .slice(-10)
    .reverse();
  events.forEach((event) => {
    const item = document.createElement("li");
    const copy = describeEvent(event);
    item.innerHTML = `<strong>${escapeHtml(copy.title)}</strong><small>${escapeHtml(copy.detail)}</small>`;
    list.appendChild(item);
  });
}


function renderStressBenchmark() {
  const target = $("#stress-summary");
  const scenario = currentScenario();
  if (!target || !scenario) return;
  if (!app.stress) {
    target.textContent = "正在加载 stress benchmark…";
    return;
  }
  if (app.stress.error) {
    target.innerHTML = `<div class="stress-note">stress_benchmark.json 尚未生成或加载失败：${escapeHtml(app.stress.error)}。运行 <code>python3 -m focusmate.benchmark</code> 可重新生成。</div>`;
    return;
  }
  const cases = (app.stress.scenarios || {})[scenario.id] || {};
  const caseNames = {
    nominal: "标称噪声",
    high_noise_outliers: "高噪声 + 镜面跳变",
    dropout_bursts: "连续回声丢失",
    noise_plus_dropout_bursts: "噪声 + 连续丢失",
    brief_passerbys: "路人短暂经过",
    bedside_walkbys: "床边短时干扰",
    brief_beam_miss: "短暂滚出波束",
    fast_crossing: "快速穿越 · 0.5s",
    fast_crossing_high_rate: "快速穿越 · 0.25s",
    slow_crossing: "慢速穿越",
    baseline_drift: "baseline 漂移",
    shallow_reversal: "浅层折返 · 0.5s",
    shallow_reversal_high_rate: "浅层折返 · 0.25s",
    tailgating_enter_pair: "尾随双人 · 0.5s",
    tailgating_enter_pair_high_rate: "尾随双人 · 0.25s",
    opposite_direction_overlap: "对向重叠 · 0.5s",
    opposite_direction_overlap_high_rate: "对向重叠 · 0.25s",
  };
  const rows = Object.entries(cases).map(([key, value]) => {
    const aggregate = value.aggregate || {};
    let primary = null;
    let detail = "";
    if (scenario.id === "desk_copilot") {
      primary = aggregate.presence_decision_accuracy?.mean ?? aggregate.presence_accuracy?.mean;
      const coverage = aggregate.presence_coverage?.mean;
      detail = `strict ${Math.round((aggregate.presence_accuracy?.mean || 0) * 100)}% · coverage ${Math.round((coverage || 0) * 100)}% · false occ ${formatMetricValue(aggregate.false_occupied_frames?.mean)}`;
    } else if (scenario.id === "nightguard_backrest") {
      primary = aggregate.bed_occupancy_decision_accuracy?.mean ?? aggregate.bed_occupancy_accuracy?.mean;
      const coverage = aggregate.bed_occupancy_coverage?.mean;
      detail = `strict ${Math.round((aggregate.bed_occupancy_accuracy?.mean || 0) * 100)}% · coverage ${Math.round((coverage || 0) * 100)}% · false exit ${formatMetricValue(aggregate.false_exit_frames?.mean)}`;
    } else {
      primary = aggregate.direction_accuracy?.mean;
      const abstain = aggregate.direction_abstention_rate?.mean;
      const occ = aggregate.mean_abs_occupancy_error?.mean;
      detail = `abstain ${Math.round((abstain || 0) * 100)}% · occ err ${formatMetricValue(occ)}`;
      if ((primary === null || primary === undefined) && aggregate.count_update_error) {
        const expected = Math.max(1, aggregate.expected_count_updates?.mean || 0);
        const error = aggregate.count_update_error.mean || 0;
        primary = clamp(1 - error / expected, 0, 1);
        detail = `count integrity · err ${formatMetricValue(error)} · occ err ${formatMetricValue(occ)}`;
      }
    }
    return {
      key,
      label: caseNames[key] || key.replaceAll("_", " "),
      primary,
      detail,
    };
  }).filter((row) => row.primary !== null && row.primary !== undefined);
  if (!rows.length) {
    target.innerHTML = `<div class="stress-note">当前场景没有可渲染的 stress benchmark。</div>`;
    return;
  }
  const stressNote = scenario.id === "roompulse_doorway"
    ? "conditional accuracy 只在方向置信度足够时计入；ambiguous/abstention 单独报告。多人重叠单点超声不可完备分辨：系统优先标记重叠/弃权，而不是伪造计数；阵列或毫米波是硬件升级路径。"
    : "压力屏主条显示 decision-only accuracy，detail 同时给出 strict accuracy 与 coverage：弃权不是错误，但会降低覆盖率。固定 seed 的合成压力只能暴露阈值脆弱性和传感健康退化，不能替代真实人体/真实安装数据。";
  target.innerHTML = rows.map((row) => `
    <div class="stress-row">
      <span class="stress-case">${escapeHtml(row.label)}</span>
      <span class="stress-bar" aria-hidden="true"><i style="--v:${clamp(row.primary || 0, 0, 1).toFixed(3)}"></i></span>
      <span class="stress-value">${Math.round(row.primary * 100)}% <small>${escapeHtml(row.detail)}</small></span>
    </div>`).join("") + `
    <div class="stress-note">${escapeHtml(stressNote)}</div>`;
}


function renderPolicyCalibration() {
  const target = $("#policy-summary");
  if (!target) return;
  if (!app.policy) {
    target.textContent = "正在加载 policy calibration…";
    return;
  }
  if (app.policy.error) {
    target.innerHTML = `<div class="stress-note">policy_calibration.json 尚未生成或加载失败：${escapeHtml(app.policy.error)}。运行 <code>python3 -m focusmate.policy_calibration</code> 可重新生成。</div>`;
    return;
  }
  const rows = app.policy.pareto_rows || [];
  if (!rows.length) {
    target.innerHTML = `<div class="stress-note">policy calibration 没有可渲染数据。</div>`;
    return;
  }
  const confidences = [...new Set(rows.map((row) => row.min_direction_confidence))].sort((a, b) => a - b);
  const peaks = [...new Set(rows.map((row) => row.min_peak_depletion_cm))].sort((a, b) => a - b);
  const costs = rows.map((row) => row.weighted_cost);
  const minCost = Math.min(...costs);
  const maxCost = Math.max(...costs);
  const lookup = new Map(rows.map((row) => [`${row.min_direction_confidence}|${row.min_peak_depletion_cm}`, row]));
  const best = app.policy.best || rows[0];
  const defaults = app.policy.default_coordinate || {};
  const head = `<tr><th>min peak ↓ / confidence →</th>${confidences.map((value) => `<th>${value.toFixed(2)}</th>`).join("")}</tr>`;
  const body = peaks.map((peak) => {
    const cells = confidences.map((confidence) => {
      const row = lookup.get(`${confidence}|${peak}`);
      if (!row) return `<td>—</td>`;
      const normalized = maxCost === minCost ? 0 : (row.weighted_cost - minCost) / (maxCost - minCost);
      const hue = Math.round(158 - 142 * normalized);
      const classes = [
        row.weighted_cost === best.weighted_cost ? "best-cell" : "",
        confidence === defaults.min_direction_confidence && peak === defaults.min_peak_depletion_cm ? "default-cell" : "",
      ].filter(Boolean).join(" ");
      const tags = [row.weighted_cost === best.weighted_cost ? "best" : "cost"].join(" ");
      return `<td class="${classes}" style="--cell-hue:${hue}"><strong>${formatMetricValue(row.weighted_cost)}</strong><small>${tags}</small></td>`;
    }).join("");
    return `<tr><th class="row-head">${formatMetricValue(peak)} cm</th>${cells}</tr>`;
  }).join("");
  const costChips = Object.entries(app.policy.cost_matrix || {}).map(([key, value]) => `<span class="cost-chip">${escapeHtml(COST_LABELS_ZH[key] || key)} ×${formatMetricValue(value)}</span>`).join("");
  const delta = Number.isFinite(Number(app.policy.default_weighted_cost)) ? app.policy.default_weighted_cost - best.weighted_cost : null;
  target.innerHTML = `
    <div class="policy-layout">
      <div class="policy-heatmap-wrap">
        <table class="policy-heatmap" aria-label="RoomPulse 计数决策阈值成本热力图">
          <thead>${head}</thead>
          <tbody>${body}</tbody>
        </table>
      </div>
      <div class="policy-side">
        <div class="policy-best">
          <strong>${best.min_direction_confidence?.toFixed(2)} / ${formatMetricValue(best.min_peak_depletion_cm)}cm</strong>
          <small>confidence / peak depletion · weighted cost ${formatMetricValue(best.weighted_cost)}${delta !== null ? ` · default Δ ${formatMetricValue(delta)}` : ""}</small>
        </div>
        <div class="cost-chip-grid">${costChips}</div>
        <div class="policy-note">热力图是显式成本矩阵下的合成验证先验：错误方向计数和虚假计数更新的代价高于弃权，但弃权不是免费。它用于暴露阈值敏感性，不在没有真实标注 replay 前宣称现场最优。</div>
      </div>
    </div>`;
}

function renderEvidence() {
  const scenario = currentScenario();
  const target = $("#evidence-copy");
  target.innerHTML = "";
  const paragraphs = [
    "超声测距观测的是波束内最近反射面；IMU 观测的是传感器或安装载体姿态，而不是人体关节。所有状态都是从距离时间序列间接推断的概率判断。",
    scenario.chain.algorithm,
    "当前数值来自 deterministic synthetic fixture：它用于验证实现逻辑、延迟与状态转移，不可直接作为真实人体性能宣称。",
  ];
  paragraphs.forEach((text) => {
    const p = document.createElement("p");
    p.textContent = text;
    target.appendChild(p);
  });
}

function seedParticles() {
  const scenario = currentScenario();
  const count = prefersReducedMotion.matches ? 0 : 72;
  app.particles = Array.from({ length: count }, (_, index) => {
    const u = (index + 0.5) / count;
    return {
      u,
      x: Math.random(),
      y: Math.random(),
      z: 0.35 + Math.random() * 0.65,
      phase: Math.random() * Math.PI * 2,
      speed: 0.12 + Math.random() * 0.32,
    };
  });
}

function tick(timestamp) {
  const dt = clamp((timestamp - app.lastTimestamp) / 1000, 0, 0.05);
  app.lastTimestamp = timestamp;
  const scenario = currentScenario();
  if (!scenario) return;

  if (app.playing && !app.scrubbing) {
    app.time += dt * app.speed;
    if (app.time > scenario.duration) {
      app.time = 0;
    }
    app.frameIndex = indexForTime(scenario, app.time);
  }

  updateInferenceDom(false);
  drawScene(timestamp / 1000);
  drawTimeline();
  updateTimelineDom(false);
  requestAnimationFrame(tick);
}

function updateInferenceDom(force) {
  const frame = frameAt();
  const truth = truthAt();
  const scenario = currentScenario();
  if (!frame || !truth || !scenario) return;
  if (!force && app.frameIndex === app.lastDomFrame) return;
  app.lastDomFrame = app.frameIndex;

  // Numeric inference is evidence, not decoration: keep values truthful to the
  // current frame and let CSS perform only light visual interpolation.
  const confidence = clamp(frame.confidence || 0, 0, 1);
  const score = clamp(frame.score || 0, 0, 100);
  $("#confidence-value").textContent = `${Math.round(confidence * 100)}%`;
  $("#confidence-dial").style.setProperty("--value", String(Math.round(confidence * 100)));
  $("#score-value").textContent = String(Math.round(score));
  $("#score-bar").style.width = `${score}%`;
  const stateText = frame.state_label || frame.state || "—";
  $("#state-label").textContent = stateText;
  if (app.announcedState !== frame.state) {
    app.announcedState = frame.state;
    $("#state-announce").textContent = `${scenario.title}：${stateText}，置信度 ${Math.round(confidence * 100)}%`;
  }
  $("#intervention-label").textContent = interventionCopy(frame.intervention);
  $("#time-readout").textContent = formatSeconds(frame.ts);
  const truthLabel = TRUTH_LABELS_ZH[truth.truth_state] || truth.truth_state || "—";
  $("#truth-readout").textContent = `truth · ${truthLabel}`;
  renderSignalList(frame, scenario);
}

function interventionCopy(value) {
  const copy = {
    none: "无需干预 · 继续观察",
    gentle_distance_nudge: "柔和距离提醒",
    micro_break_prompt: "建议微休息",
    mount_self_check: "建议安装自检",
    watchful_waiting: "watchful waiting",
    caregiver_check_suggested: "建议照护者确认",
    restlessness_trend_flag: "活动趋势标记",
    energy_control_recommendation: "节能控制建议",
  };
  return copy[value] || value || "—";
}

function renderSignalList(frame, scenario) {
  const rows = [];
  rows.push(["滤波距离", frame.distance, "cm", normalizeRange(frame.distance, 20, 220)]);
  rows.push(["速度", frame.velocity, "cm/s", normalizeRange(Math.abs(frame.velocity || 0), 0, 12)]);
  rows.push(["变点证据", frame.cp_probability, "posterior", clamp(frame.cp_probability || 0, 0, 1)]);
  rows.push(["有效回声", frame.valid_ratio_10s, "ratio", clamp(frame.valid_ratio_10s || 0, 0, 1)]);

  if (scenario.id === "desk_copilot") {
    rows.push(["在座信念", frame.presence_belief, "belief", clamp(frame.presence_belief || 0, 0, 1)]);
    rows.push(["久坐计时", frame.sedentary_seconds, "s", normalizeRange(frame.sedentary_seconds || 0, 0, 45)]);
  } else if (scenario.id === "nightguard_backrest") {
    rows.push(["夜间活动", frame.restlessness_index, "/100", normalizeRange(frame.restlessness_index || 0, 0, 100)]);
    rows.push(["靠背角度", frame.backrest_angle_deg, "°", normalizeRange(frame.backrest_angle_deg || 0, 0, 30)]);
  } else {
    rows.push(["波束遮挡", frame.depletion_cm, "cm", normalizeRange(frame.depletion_cm || 0, 0, 120)]);
    rows.push(["占用人数", frame.occupancy_count, "count", normalizeRange(frame.occupancy_count || 0, 0, 3)]);
  }

  const container = $("#signal-list");
  renderEvidenceChips(frame, scenario);
  container.innerHTML = rows.map(([label, value, unit, normalized]) => `
    <div class="signal-row">
      <dt>${escapeHtml(label)}</dt>
      <dd><div class="mini-bar"><i style="--v:${clamp(normalized || 0, 0, 1).toFixed(3)}"></i></div></dd>
      <dd class="signal-value">${escapeHtml(formatMetricValue(value))} ${escapeHtml(unit)}</dd>
    </div>`).join("");
}


function renderEvidenceChips(frame, scenario) {
  const chips = [];
  const push = (label, value, tone = "") => chips.push({ label, value, tone });
  if (frame.outlier) push("回声门控", "outlier", "warn");
  if ((frame.nis || 0) > 9.21) push("NIS", formatMetricValue(frame.nis), "warn");
  if (frame.cusum_alarm) push("CUSUM", "drift", "warn");
  if ((frame.mount_delta_deg || 0) >= 5) push("安装偏移", `${formatMetricValue(frame.mount_delta_deg)}°`, (frame.mount_delta_deg || 0) >= 10 ? "risk" : "warn");
  if (scenario.id === "desk_copilot") {
    push("占用确认", frame.presence_confirmed ? "confirmed" : "candidate", frame.presence_confirmed ? "" : "warn");
    push("候选/离开", `${formatMetricValue(frame.presence_candidate_seconds)}s / ${formatMetricValue(frame.away_candidate_seconds)}s`);
    push("近距离", `${formatMetricValue(frame.close_seconds)}s`);
    push("10s 微动", `${formatMetricValue(frame.f10_rms_delta)}cm`);
  } else if (scenario.id === "nightguard_backrest") {
    push("在床确认", frame.bed_occupancy_confirmed ? "confirmed" : "candidate", frame.bed_occupancy_confirmed ? "" : "warn");
    push("占用/空床", `${formatMetricValue(frame.occupied_candidate_seconds)}s / ${formatMetricValue(frame.empty_candidate_seconds)}s`);
    push("5s 趋势", `${formatMetricValue(frame.f5_slope)}cm/s`);
    push("稳健微动", `${formatMetricValue(frame.f5_trimmed_rms_delta)}cm`);
    push("噪声地板", `${formatMetricValue(frame.restlessness_noise_floor_cm)}cm`);
  } else {
    push("占用置信", `${Math.round((frame.occupancy_confidence || 0) * 100)}%`);
    if ((frame.count_mismatch_count || 0) > 0) push("计数矛盾", String(frame.count_mismatch_count), "risk");
    if (frame.doorway_blocked) push("门口状态", "遮挡/停留", "risk");
    push("能源模式", frame.energy_mode === "deep_setback" ? "deep setback" : frame.energy_mode === "grace_hold" ? "grace" : "comfort");
    if (frame.crossing_active) push("穿越中", "segmenting", "warn");
  }
  $("#evidence-chips").innerHTML = chips.map((chip) => `
    <span class="evidence-chip ${chip.tone}">${escapeHtml(chip.label)} <strong>${escapeHtml(chip.value)}</strong></span>
  `).join("");
}

function normalizeRange(value, min, max) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return 0;
  return clamp((Number(value) - min) / Math.max(1e-6, max - min), 0, 1);
}

function updateTimelineDom(force) {
  const scenario = currentScenario();
  if (!scenario) return;
  const progress = clamp(app.time / scenario.duration, 0, 1);
  const wrap = $("#timeline-wrap");
  const x = progress * wrap.clientWidth;
  $("#scrub-handle").style.transform = `translateX(${x}px)`;
  if (force || Math.abs(Number($("#scrub-range").value) - progress * 1000) > 2) {
    $("#scrub-range").value = String(Math.round(progress * 1000));
  }
}

function drawScene(timeSeconds) {
  const canvas = $("#scene-canvas");
  const ctx = fitCanvas(canvas, app.sceneSize);
  const { width, height } = app.sceneSize;
  const scenario = currentScenario();
  if (!scenario) return;
  if (app.needsStaticRender || !app.staticLayer) renderStaticSceneLayer(width, height, scenario);

  ctx.clearRect(0, 0, width, height);
  ctx.drawImage(app.staticLayer, 0, 0, width, height);
  drawParticles(ctx, width, height, timeSeconds, scenario);

  if (scenario.id === "desk_copilot") drawDeskScene(ctx, width, height, timeSeconds, scenario);
  else if (scenario.id === "nightguard_backrest") drawNightScene(ctx, width, height, timeSeconds, scenario);
  else drawRoomScene(ctx, width, height, timeSeconds, scenario);
}

function renderStaticSceneLayer(width, height, scenario) {
  const layer = document.createElement("canvas");
  const dpr = app.sceneSize.dpr;
  layer.width = Math.round(width * dpr);
  layer.height = Math.round(height * dpr);
  const ctx = layer.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const accent = scenario.accent;

  const gradient = ctx.createRadialGradient(width * 0.5, height * 0.16, 0, width * 0.5, height * 0.16, Math.max(width, height) * 0.75);
  gradient.addColorStop(0, alpha(accent, 0.14));
  gradient.addColorStop(0.45, "rgba(12, 20, 34, 0.20)");
  gradient.addColorStop(1, "rgba(3, 5, 10, 0.98)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, width, height);

  ctx.save();
  ctx.globalAlpha = 0.20;
  ctx.strokeStyle = "rgba(255,255,255,0.07)";
  ctx.lineWidth = 1;
  const grid = 42;
  for (let x = width % grid; x < width; x += grid) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
    ctx.stroke();
  }
  for (let y = height % grid; y < height; y += grid) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }
  ctx.restore();

  // Dark floor vignette gives all three scenes a shared spatial reference.
  const floor = ctx.createLinearGradient(0, height * 0.58, 0, height);
  floor.addColorStop(0, "rgba(255,255,255,0)");
  floor.addColorStop(1, "rgba(0,0,0,0.48)");
  ctx.fillStyle = floor;
  ctx.fillRect(0, height * 0.45, width, height * 0.55);

  app.staticLayer = layer;
  app.needsStaticRender = false;
}

function drawParticles(ctx, width, height, timeSeconds, scenario) {
  if (!app.particles.length || app.motionPaused || prefersReducedMotion.matches) return;
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  for (const particle of app.particles) {
    const drift = (timeSeconds * particle.speed + particle.u) % 1;
    const x = width * ((particle.x + drift * 0.08) % 1);
    const y = height * (0.16 + particle.y * 0.68) + Math.sin(timeSeconds * 0.8 + particle.phase) * 5;
    const radius = particle.z * 1.7;
    const opacity = 0.06 + 0.12 * particle.z * (0.5 + 0.5 * Math.sin(timeSeconds * 1.8 + particle.phase));
    ctx.fillStyle = alpha(scenario.accent, opacity);
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function drawBeam(ctx, originX, originY, endX, endY, spread, color, intensity = 1) {
  const dx = endX - originX;
  const dy = endY - originY;
  const angle = Math.atan2(dy, dx);
  const length = Math.hypot(dx, dy);
  const left = angle - spread / 2;
  const right = angle + spread / 2;
  const x1 = originX + Math.cos(left) * length;
  const y1 = originY + Math.sin(left) * length;
  const x2 = originX + Math.cos(right) * length;
  const y2 = originY + Math.sin(right) * length;

  const gradient = ctx.createLinearGradient(originX, originY, endX, endY);
  gradient.addColorStop(0, alpha(color, 0.26 * intensity));
  gradient.addColorStop(0.6, alpha(color, 0.09 * intensity));
  gradient.addColorStop(1, alpha(color, 0.015 * intensity));
  ctx.fillStyle = gradient;
  ctx.beginPath();
  ctx.moveTo(originX, originY);
  ctx.lineTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.closePath();
  ctx.fill();

  ctx.strokeStyle = alpha(color, 0.32 * intensity);
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(originX, originY);
  ctx.lineTo(x1, y1);
  ctx.moveTo(originX, originY);
  ctx.lineTo(x2, y2);
  ctx.stroke();
}

function drawSensorNode(ctx, x, y, color, label = "STC32") {
  ctx.save();
  ctx.shadowColor = alpha(color, 0.65);
  ctx.shadowBlur = 18;
  roundedRect(ctx, x - 23, y - 14, 46, 28, 9);
  ctx.fillStyle = "rgba(8,14,24,0.92)";
  ctx.fill();
  ctx.strokeStyle = alpha(color, 0.7);
  ctx.lineWidth = 1.2;
  ctx.stroke();
  ctx.shadowBlur = 0;
  ctx.fillStyle = alpha(color, 0.95);
  ctx.beginPath();
  ctx.arc(x - 8, y, 4, 0, Math.PI * 2);
  ctx.arc(x + 8, y, 4, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "rgba(255,255,255,0.66)";
  ctx.font = "8px ui-sans-serif, system-ui";
  ctx.textAlign = "center";
  ctx.fillText(label, x, y + 21);
  ctx.restore();
}

function drawHumanGlyph(ctx, x, floorY, scale, color, pose = "standing", opacity = 1) {
  ctx.save();
  ctx.globalAlpha = opacity;
  ctx.strokeStyle = alpha(color, 0.88);
  ctx.fillStyle = alpha(color, 0.16);
  ctx.lineWidth = 3 * scale;
  ctx.lineCap = "round";
  const headR = 10 * scale;
  if (pose === "lying") {
    ctx.beginPath();
    ctx.arc(x - 46 * scale, floorY - 17 * scale, headR, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    roundedRect(ctx, x - 34 * scale, floorY - 28 * scale, 88 * scale, 21 * scale, 10 * scale);
    ctx.fill();
    ctx.stroke();
  } else if (pose === "sitting") {
    ctx.beginPath();
    ctx.arc(x, floorY - 74 * scale, headR, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x, floorY - 62 * scale);
    ctx.lineTo(x, floorY - 28 * scale);
    ctx.lineTo(x + 25 * scale, floorY - 24 * scale);
    ctx.moveTo(x, floorY - 28 * scale);
    ctx.lineTo(x - 15 * scale, floorY - 6 * scale);
    ctx.stroke();
  } else {
    ctx.beginPath();
    ctx.arc(x, floorY - 88 * scale, headR, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x, floorY - 76 * scale);
    ctx.lineTo(x, floorY - 34 * scale);
    ctx.moveTo(x, floorY - 56 * scale);
    ctx.lineTo(x - 18 * scale, floorY - 42 * scale);
    ctx.moveTo(x, floorY - 56 * scale);
    ctx.lineTo(x + 18 * scale, floorY - 42 * scale);
    ctx.moveTo(x, floorY - 34 * scale);
    ctx.lineTo(x - 15 * scale, floorY);
    ctx.moveTo(x, floorY - 34 * scale);
    ctx.lineTo(x + 15 * scale, floorY);
    ctx.stroke();
  }
  ctx.restore();
}

function drawLyingOccupant(ctx, x, bedY, scale, color, wobble = 0, opacity = 1) {
  ctx.save();
  ctx.globalAlpha = opacity;
  ctx.translate(wobble, 0);
  ctx.lineCap = "round";
  ctx.strokeStyle = alpha(color, 0.86);
  ctx.fillStyle = alpha(color, 0.18);
  ctx.lineWidth = 2.5 * scale;

  // Head and shoulder are above the mattress; torso/legs are under a luminous blanket.
  ctx.beginPath();
  ctx.arc(x - 92 * scale, bedY - 23 * scale, 12 * scale, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();

  roundedRect(ctx, x - 72 * scale, bedY - 34 * scale, 150 * scale, 30 * scale, 15 * scale);
  ctx.fill();
  ctx.stroke();

  const blanket = ctx.createLinearGradient(x - 70 * scale, bedY - 34 * scale, x + 80 * scale, bedY - 2 * scale);
  blanket.addColorStop(0, alpha(color, 0.24));
  blanket.addColorStop(1, alpha(color, 0.06));
  roundedRect(ctx, x - 46 * scale, bedY - 32 * scale, 124 * scale, 28 * scale, 14 * scale);
  ctx.fillStyle = blanket;
  ctx.fill();

  ctx.strokeStyle = alpha(color, 0.34);
  ctx.lineWidth = 1.2 * scale;
  for (let i = 0; i < 4; i += 1) {
    ctx.beginPath();
    ctx.moveTo(x - (28 - i * 22) * scale, bedY - 29 * scale);
    ctx.lineTo(x - (20 - i * 22) * scale, bedY - 7 * scale);
    ctx.stroke();
  }
  ctx.restore();
}

function drawMeasurementRibbon(ctx, x1, y1, x2, y2, text, color) {
  ctx.save();
  ctx.strokeStyle = alpha(color, 0.58);
  ctx.fillStyle = alpha(color, 0.92);
  ctx.lineWidth = 1;
  ctx.setLineDash([5, 6]);
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.font = "12px ui-sans-serif, system-ui";
  ctx.textAlign = "center";
  ctx.fillText(text, (x1 + x2) / 2, (y1 + y2) / 2 - 8);
  ctx.restore();
}

function drawDeskScene(ctx, width, height, timeSeconds, scenario) {
  const frame = frameAt();
  const accent = scenario.accent;
  const floorY = height * 0.78;
  const sensorX = width * 0.74;
  const sensorY = height * 0.30;
  const distance = clamp(frame.distance || frame.median_distance || 120, 1, 220);
  const pxPerCm = (width * 0.52) / 170;
  const targetX = sensorX - distance * pxPerCm;
  const targetY = floorY - 70;

  drawDeskFurniture(ctx, width, height, floorY, sensorX, sensorY, accent);
  drawBeam(ctx, sensorX - 16, sensorY + 2, width * 0.20, floorY - 12, 0.28, accent, frame.valid ? 1 : 0.35);
  drawSensorNode(ctx, sensorX, sensorY, accent, "DESK");

  const state = frame.state;
  const presentish = !["away", "uncertain", "mount_check"].includes(state);
  const pose = state === "too_close" ? "sitting" : "sitting";
  const opacity = presentish ? 0.95 : 0.16;
  const bob = Math.sin(timeSeconds * 2.2) * (state === "active_focus" ? 2.5 : 0.7);
  drawHumanGlyph(ctx, targetX, floorY + bob, 1.05, accent, pose, opacity);

  const glow = ctx.createRadialGradient(targetX, targetY, 0, targetX, targetY, 56);
  glow.addColorStop(0, alpha(accent, presentish ? 0.20 : 0.03));
  glow.addColorStop(1, alpha(accent, 0));
  ctx.fillStyle = glow;
  ctx.beginPath();
  ctx.arc(targetX, targetY, 56, 0, Math.PI * 2);
  ctx.fill();

  drawMeasurementRibbon(ctx, sensorX - 12, sensorY + 18, targetX, floorY - 8, `${distance.toFixed(1)} cm`, accent);
  drawStateHalo(ctx, frame, width, height, accent);
}

function drawDeskFurniture(ctx, width, height, floorY, sensorX, sensorY, accent) {
  ctx.save();
  // Desk surface and legs.
  ctx.strokeStyle = "rgba(255,255,255,0.20)";
  ctx.lineWidth = 3;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(width * 0.55, floorY - 52);
  ctx.lineTo(width * 0.92, floorY - 52);
  ctx.moveTo(width * 0.60, floorY - 52);
  ctx.lineTo(width * 0.57, floorY);
  ctx.moveTo(width * 0.86, floorY - 52);
  ctx.lineTo(width * 0.90, floorY);
  ctx.stroke();

  // Monitor.
  roundedRect(ctx, width * 0.69, floorY - 190, width * 0.18, 104, 14);
  ctx.fillStyle = "rgba(10,16,28,0.88)";
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.18)";
  ctx.lineWidth = 1;
  ctx.stroke();
  const screenGlow = ctx.createLinearGradient(width * 0.69, floorY - 190, width * 0.87, floorY - 86);
  screenGlow.addColorStop(0, alpha(accent, 0.16));
  screenGlow.addColorStop(1, "rgba(255,255,255,0.02)");
  roundedRect(ctx, width * 0.70, floorY - 180, width * 0.16, 84, 10);
  ctx.fillStyle = screenGlow;
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.13)";
  ctx.beginPath();
  ctx.moveTo(width * 0.78, floorY - 86);
  ctx.lineTo(width * 0.78, floorY - 54);
  ctx.stroke();
  ctx.restore();
}

function drawStateHalo(ctx, frame, width, height, accent) {
  const x = width - 86;
  const y = 78;
  const cp = clamp(frame.cp_probability || 0, 0, 1);
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.strokeStyle = alpha(accent, 0.16 + cp * 0.55);
  ctx.lineWidth = 2;
  for (let i = 0; i < 3; i += 1) {
    const radius = 18 + i * 11 + cp * 12;
    ctx.globalAlpha = Math.max(0, 0.45 - i * 0.13) * (0.5 + cp);
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
}

function drawNightScene(ctx, width, height, timeSeconds, scenario) {
  const frame = frameAt();
  const accent = scenario.accent;
  const bedX = width * 0.20;
  const bedY = height * 0.69;
  const bedW = width * 0.58;
  const bedH = height * 0.12;
  const sensorX = bedX + bedW * 0.47;
  const sensorY = height * 0.13;
  const emptyDistance = 165;
  const distance = clamp(frame.distance || emptyDistance, 55, 190);
  const scale = (bedY - sensorY - 18) / emptyDistance;
  const echoY = sensorY + distance * scale;

  drawBed(ctx, bedX, bedY, bedW, bedH, frame.backrest_angle_deg || 0, accent);
  drawBeam(ctx, sensorX, sensorY + 10, sensorX, bedY + 10, 0.34, accent, frame.valid ? 1 : 0.35);
  drawSensorNode(ctx, sensorX, sensorY, accent, "BED");

  const occupied = ["occupied_quiet", "occupied_moving", "occupied_transition", "sit_up"].includes(frame.state);
  const out = frame.state === "out_of_bed";
  const moving = frame.state === "occupied_moving" || frame.state === "occupied_transition";
  const wobble = moving && !app.motionPaused ? Math.sin(timeSeconds * 6) * 4 : 0;
  if (occupied) {
    if (frame.state === "sit_up") {
      drawHumanGlyph(ctx, bedX + bedW * 0.33 + wobble, bedY + 44, 0.92, accent, "sitting", 0.92);
    } else {
      drawLyingOccupant(ctx, bedX + bedW * 0.52, bedY + 5, 1.0, accent, wobble, 0.94);
    }
  }
  if (out) {
    drawHumanGlyph(ctx, bedX + bedW + 52, bedY + 72, 0.82, accent, "standing", 0.34);
  }

  ctx.save();
  ctx.strokeStyle = alpha(accent, 0.35);
  ctx.fillStyle = alpha(accent, 0.8);
  ctx.setLineDash([4, 5]);
  ctx.beginPath();
  ctx.moveTo(sensorX + 58, sensorY + 18);
  ctx.lineTo(sensorX + 58, echoY);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.font = "12px ui-sans-serif, system-ui";
  ctx.fillText(`${distance.toFixed(1)} cm`, sensorX + 66, (sensorY + echoY) / 2);
  ctx.restore();
  drawStateHalo(ctx, frame, width, height, accent);
}

function drawBed(ctx, x, y, width, height, backrestAngle, accent) {
  ctx.save();
  // Bed frame and mattress.
  roundedRect(ctx, x, y, width, height, 18);
  ctx.fillStyle = "rgba(255,255,255,0.065)";
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.20)";
  ctx.lineWidth = 1.4;
  ctx.stroke();

  const pillowW = width * 0.18;
  roundedRect(ctx, x + 14, y - 16, pillowW, 28, 12);
  ctx.fillStyle = "rgba(255,255,255,0.11)";
  ctx.fill();

  // Backrest rotates around the left hinge; this is measured furniture attitude.
  const hingeX = x + width * 0.15;
  const hingeY = y + 5;
  const angle = -backrestAngle * Math.PI / 180;
  const length = width * 0.26;
  const endX = hingeX + Math.cos(angle) * length;
  const endY = hingeY + Math.sin(angle) * length;
  ctx.strokeStyle = alpha(accent, 0.72);
  ctx.lineWidth = 8;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(hingeX, hingeY);
  ctx.lineTo(endX, endY);
  ctx.stroke();

  ctx.strokeStyle = "rgba(255,255,255,0.18)";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(x + width * 0.08, y + height);
  ctx.lineTo(x + width * 0.08, y + height + 42);
  ctx.moveTo(x + width * 0.88, y + height);
  ctx.lineTo(x + width * 0.88, y + height + 42);
  ctx.stroke();
  ctx.restore();
}

function activeCrossings(scenario, time) {
  return (scenario.truth_events || []).filter((event) => typeof event.duration === "number" && time >= event.ts && time <= event.ts + event.duration + 1.2);
}

function drawRoomScene(ctx, width, height, timeSeconds, scenario) {
  const frame = frameAt();
  const truth = truthAt();
  const accent = scenario.accent;
  const floorY = height * 0.80;
  const beamX = width * 0.50;
  const ceilingY = height * 0.12;
  const crossings = activeCrossings(scenario, frame.ts);
  const baseline = frame.baseline_distance || 210;
  const distance = clamp(frame.distance || baseline, 60, 230);
  const personScale = clamp((baseline - distance) / 110, 0, 1);

  drawDoorway(ctx, width, height, floorY, beamX, ceilingY, accent);
  drawBeam(ctx, beamX, ceilingY + 8, beamX, floorY, 0.30, accent, frame.valid ? 1 : 0.35);
  drawSensorNode(ctx, beamX, ceilingY, accent, "DOOR");

  if (crossings.length) {
    crossings.slice(0, 2).forEach((crossing, crossingIndex) => {
      const u = clamp((frame.ts - crossing.ts) / crossing.duration, 0, 1);
      const directionSign = crossing.direction === "enter" ? 1 : -1;
      const travel = directionSign === 1 ? u : 1 - u;
      const stagger = crossingIndex * directionSign * -24;
      const personX = lerp(width * 0.24, width * 0.76, travel) + stagger;
      const scale = (0.82 + personScale * 0.24) * (crossingIndex ? 0.92 : 1);
      drawHumanGlyph(ctx, personX, floorY, scale, accent, "standing", crossingIndex ? 0.68 : 0.92);
      const trailColor = alpha(accent, crossingIndex ? 0.09 : 0.16);
      ctx.save();
      ctx.strokeStyle = trailColor;
      ctx.lineWidth = crossingIndex ? 6 : 9;
      ctx.lineCap = "round";
      ctx.beginPath();
      const tailX = personX - directionSign * 70;
      ctx.moveTo(tailX, floorY - 55);
      ctx.lineTo(personX - directionSign * 18, floorY - 58);
      ctx.stroke();
      ctx.restore();
    });
    if (crossings.length > 1) {
      ctx.save();
      ctx.fillStyle = alpha("#ffd38a", 0.92);
      ctx.font = "700 11px ui-sans-serif, system-ui";
      ctx.textAlign = "center";
      ctx.fillText("overlap evidence · not separable identity", width * 0.5, floorY - 178);
      ctx.restore();
    }
  } else if (frame.crossing_active || personScale > 0.22) {
    // Shallow reversal/static dwell has no trustworthy direction truth. Show a
    // deliberately faint unresolved reflector instead of inventing a walker.
    drawHumanGlyph(ctx, width * 0.50, floorY, 0.82 + personScale * 0.18, "#b69cff", "standing", 0.34 + personScale * 0.28);
    ctx.save();
    ctx.fillStyle = alpha("#b69cff", 0.86);
    ctx.font = "700 11px ui-sans-serif, system-ui";
    ctx.textAlign = "center";
    ctx.fillText("unresolved reflector", width * 0.5, floorY - 174);
    ctx.restore();
  } else if (truth.truth_state === "occupied") {
    ctx.save();
    ctx.fillStyle = alpha(accent, 0.09);
    ctx.strokeStyle = alpha(accent, 0.22);
    roundedRect(ctx, width * 0.70, floorY - 110, 92, 92, 24);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "rgba(255,255,255,0.52)";
    ctx.font = "12px ui-sans-serif, system-ui";
    ctx.textAlign = "center";
    ctx.fillText("occupied volume", width * 0.70 + 46, floorY - 60);
    ctx.restore();
  }

  const depletion = clamp(frame.depletion_cm || 0, 0, 130);
  const meterX = width * 0.12;
  const meterY = floorY - 150;
  ctx.save();
  roundedRect(ctx, meterX, meterY, 18, 150, 9);
  ctx.fillStyle = "rgba(255,255,255,0.06)";
  ctx.fill();
  const fillH = clamp(depletion / 130, 0, 1) * 150;
  roundedRect(ctx, meterX, meterY + 150 - fillH, 18, fillH, 9);
  ctx.fillStyle = alpha(accent, 0.68);
  ctx.fill();
  ctx.fillStyle = "rgba(255,255,255,0.68)";
  ctx.font = "11px ui-sans-serif, system-ui";
  ctx.textAlign = "center";
  ctx.fillText("depletion", meterX + 9, meterY - 10);
  ctx.restore();

  drawMeasurementRibbon(ctx, beamX + 26, ceilingY + 18, beamX + 26, floorY - personScale * 95, `${distance.toFixed(1)} cm`, accent);
  drawStateHalo(ctx, frame, width, height, accent);
}

function drawDoorway(ctx, width, height, floorY, beamX, ceilingY, accent) {
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,0.22)";
  ctx.lineWidth = 8;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(beamX - width * 0.14, floorY);
  ctx.lineTo(beamX - width * 0.14, ceilingY + 35);
  ctx.lineTo(beamX + width * 0.14, ceilingY + 35);
  ctx.lineTo(beamX + width * 0.14, floorY);
  ctx.stroke();

  const floorGradient = ctx.createLinearGradient(0, floorY - 12, 0, height);
  floorGradient.addColorStop(0, "rgba(255,255,255,0.08)");
  floorGradient.addColorStop(1, "rgba(255,255,255,0.01)");
  ctx.fillStyle = floorGradient;
  ctx.fillRect(width * 0.06, floorY, width * 0.88, height - floorY);
  ctx.strokeStyle = "rgba(255,255,255,0.20)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(width * 0.06, floorY);
  ctx.lineTo(width * 0.94, floorY);
  ctx.stroke();

  ctx.fillStyle = alpha(accent, 0.08);
  ctx.fillRect(beamX - width * 0.14, ceilingY + 36, width * 0.28, floorY - ceilingY - 36);
  ctx.restore();
}

function stateStripColor(state) {
  if (["out_of_bed", "mount_check", "doorway_blocked"].includes(state)) return "#ff7d9a";
  if (["too_close", "sedentary", "sit_up", "occupied_moving", "crossing"].includes(state)) return "#ffd38a";
  if (["uncertain", "initializing"].includes(state)) return "#b69cff";
  if (["away", "empty_bed", "vacant_grace", "vacant_setback"].includes(state)) return "#6d7d94";
  if (["occupied_transition", "occupied"].includes(state)) return "#69d2ff";
  return "#7ef0c1";
}

function drawTimeline() {
  const canvas = $("#timeline-canvas");
  const ctx = fitCanvas(canvas, app.timelineSize);
  const { width, height } = app.timelineSize;
  const scenario = currentScenario();
  if (!scenario) return;
  const accent = scenario.accent;

  ctx.clearRect(0, 0, width, height);
  const plot = { x: 42, y: 15, w: width - 56, h: height - 42 };
  drawTimelineGrid(ctx, plot, scenario);

  const maxDistance = scenario.id === "roompulse_doorway" ? 230 : 180;
  const minDistance = 20;
  const xFor = (ts) => plot.x + (ts / scenario.duration) * plot.w;
  const yFor = (distance) => plot.y + (1 - clamp((distance - minDistance) / (maxDistance - minDistance), 0, 1)) * plot.h * 0.72;

  // Truth-event bands are deliberately subtle: they are ground truth annotations,
  // not the model's answer.
  ctx.save();
  (scenario.truth_events || []).forEach((event) => {
    const x = xFor(event.ts || 0);
    ctx.strokeStyle = "rgba(255,255,255,0.13)";
    ctx.setLineDash([2, 5]);
    ctx.beginPath();
    ctx.moveTo(x, plot.y);
    ctx.lineTo(x, plot.y + plot.h * 0.78);
    ctx.stroke();
  });
  ctx.restore();

  // Detected doorway crossings are shown as evidence spans, not just text events:
  // enter/exit/ambiguous must remain visually distinguishable at a glance.
  if (scenario.id === "roompulse_doorway") {
    ctx.save();
    (scenario.events || []).filter((event) => event.type === "doorway_crossing").forEach((event) => {
      const x0 = xFor(event.start_ts || event.ts || 0);
      const x1 = xFor(event.ts || 0);
      const width = Math.max(2, x1 - x0);
      const isEnter = event.direction === "enter";
      const isExit = event.direction === "exit";
      const color = isEnter ? "#7ef0c1" : isExit ? "#ff9f43" : "#b69cff";
      ctx.fillStyle = alpha(color, event.count_updated === false ? 0.075 : 0.13);
      ctx.fillRect(x0, plot.y, width, plot.h * 0.72);
      ctx.strokeStyle = alpha(color, event.count_updated === false ? 0.45 : 0.78);
      ctx.lineWidth = event.count_updated === false ? 1 : 1.6;
      ctx.setLineDash(event.count_updated === false ? [3, 4] : []);
      ctx.strokeRect(x0, plot.y, width, plot.h * 0.72);
      ctx.setLineDash([]);
      ctx.fillStyle = alpha(color, 0.95);
      ctx.font = "700 9px ui-sans-serif, system-ui";
      ctx.textAlign = "center";
      const glyph = isEnter ? "IN" : isExit ? "OUT" : "ABS";
      ctx.fillText(glyph, x0 + width / 2, plot.y + 10);
      if (event.multi_person_overlap_suspected || event.static_obstruction_suspected) {
        ctx.fillStyle = "rgba(255,100,116,0.92)";
        ctx.beginPath();
        ctx.arc(x1 - 4, plot.y + 5, 2.5, 0, Math.PI * 2);
        ctx.fill();
      }
    });
    ctx.restore();
  }

  // Raw measurements.
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,0.19)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  let started = false;
  scenario.series.forEach((sample) => {
    if (sample.distance === null || sample.distance === undefined) {
      started = false;
      return;
    }
    const x = xFor(sample.ts);
    const y = yFor(sample.distance);
    if (!started) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
    started = true;
  });
  ctx.stroke();

  // Filtered distance.
  const gradient = ctx.createLinearGradient(plot.x, 0, plot.x + plot.w, 0);
  gradient.addColorStop(0, alpha(accent, 0.45));
  gradient.addColorStop(0.5, alpha(accent, 0.95));
  gradient.addColorStop(1, alpha("#7ef0c1", 0.75));
  ctx.strokeStyle = gradient;
  ctx.lineWidth = 2.2;
  ctx.shadowColor = alpha(accent, 0.5);
  ctx.shadowBlur = 8;
  ctx.beginPath();
  started = false;
  scenario.inference.forEach((sample) => {
    if (sample.distance === null || sample.distance === undefined) {
      started = false;
      return;
    }
    const x = xFor(sample.ts);
    const y = yFor(sample.distance);
    if (!started) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
    started = true;
  });
  ctx.stroke();
  ctx.restore();

  // Baseline for doorway.
  if (scenario.id === "roompulse_doorway") {
    ctx.save();
    ctx.strokeStyle = "rgba(126,240,193,0.35)";
    ctx.setLineDash([6, 6]);
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    scenario.inference.forEach((sample, index) => {
      if (!sample.baseline_distance) return;
      const x = xFor(sample.ts);
      const y = yFor(sample.baseline_distance);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.restore();
  }

  // Change posterior strip plus a compact inferred-state ribbon. The ribbon is
  // intentionally small: it aligns decisions with waveform evidence without
  // pretending that the state machine is the physical measurement itself.
  const stripY = plot.y + plot.h * 0.78;
  const stripH = plot.h * 0.13;
  const stateY = plot.y + plot.h * 0.925;
  const stateH = plot.h * 0.045;
  ctx.save();
  ctx.fillStyle = "rgba(255,255,255,0.035)";
  roundedRect(ctx, plot.x, stripY, plot.w, stripH, 8);
  ctx.fill();
  ctx.beginPath();
  ctx.moveTo(plot.x, stripY + stripH);
  scenario.inference.forEach((sample) => {
    const x = xFor(sample.ts);
    const y = stripY + stripH - clamp(sample.cp_probability || 0, 0, 1) * stripH;
    ctx.lineTo(x, y);
  });
  ctx.lineTo(plot.x + plot.w, stripY + stripH);
  ctx.closePath();
  const cpGradient = ctx.createLinearGradient(0, stripY, 0, stripY + stripH);
  cpGradient.addColorStop(0, alpha("#b69cff", 0.55));
  cpGradient.addColorStop(1, alpha("#b69cff", 0.02));
  ctx.fillStyle = cpGradient;
  ctx.fill();
  ctx.fillStyle = "rgba(255,255,255,0.36)";
  ctx.font = "9px ui-sans-serif, system-ui";
  ctx.textAlign = "left";
  ctx.fillText("ΔP", 8, stripY + stripH - 3);
  ctx.restore();

  // Inferred-state ribbon. Contiguous runs make abstention and risk states
  // visible as temporal evidence rather than isolated text events.
  ctx.save();
  roundedRect(ctx, plot.x, stateY, plot.w, stateH, 5);
  ctx.fillStyle = "rgba(255,255,255,0.035)";
  ctx.fill();
  scenario.inference.forEach((sample, index) => {
    const next = scenario.inference[index + 1];
    const x0 = xFor(sample.ts);
    const x1 = next ? xFor(next.ts) : xFor(Math.min(scenario.duration, sample.ts + scenario.dt));
    const color = stateStripColor(sample.state);
    ctx.fillStyle = alpha(color, sample.state === "uncertain" ? 0.64 : 0.78);
    ctx.fillRect(x0, stateY, Math.max(1, x1 - x0), stateH);
  });
  ctx.fillStyle = "rgba(255,255,255,0.42)";
  ctx.font = "9px ui-sans-serif, system-ui";
  ctx.textAlign = "left";
  ctx.fillText("state", 4, stateY + stateH - 1);
  ctx.restore();

  // Current cursor.
  const nowX = xFor(app.time);
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,0.88)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(nowX, plot.y);
  ctx.lineTo(nowX, stripY + stripH);
  ctx.stroke();
  ctx.fillStyle = alpha(accent, 0.95);
  ctx.beginPath();
  ctx.arc(nowX, yFor(frameAt()?.distance || minDistance), 4, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // Axis labels.
  ctx.save();
  ctx.fillStyle = "rgba(255,255,255,0.42)";
  ctx.font = "10px ui-sans-serif, system-ui";
  ctx.textAlign = "left";
  ctx.fillText(`${maxDistance}cm`, 6, plot.y + 8);
  ctx.fillText(`${minDistance}cm`, 8, plot.y + plot.h * 0.72);
  ctx.textAlign = "right";
  ctx.fillText("change", plot.x + plot.w, stripY + stripH + 11);
  ctx.restore();
}

function drawTimelineGrid(ctx, plot, scenario) {
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,0.065)";
  ctx.fillStyle = "rgba(255,255,255,0.34)";
  ctx.lineWidth = 1;
  ctx.font = "10px ui-sans-serif, system-ui";
  ctx.textAlign = "center";
  const ticks = 6;
  for (let i = 0; i <= ticks; i += 1) {
    const u = i / ticks;
    const x = plot.x + u * plot.w;
    ctx.beginPath();
    ctx.moveTo(x, plot.y);
    ctx.lineTo(x, plot.y + plot.h * 0.96);
    ctx.stroke();
    ctx.fillText(`${Math.round(u * scenario.duration)}s`, x, plot.y + plot.h + 7);
  }
  for (let i = 0; i <= 3; i += 1) {
    const y = plot.y + (i / 3) * plot.h * 0.72;
    ctx.beginPath();
    ctx.moveTo(plot.x, y);
    ctx.lineTo(plot.x + plot.w, y);
    ctx.stroke();
  }
  ctx.restore();
}

boot();
