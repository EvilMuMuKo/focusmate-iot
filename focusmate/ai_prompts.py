# -*- coding: utf-8 -*-
"""Prompt construction and compact context building for the FocusMate AI layer.

The system prompt hard-codes the repository's semantic boundaries so the
model cannot silently upgrade one-dimensional ultrasonic evidence into
body-level claims. Context building is deliberately compact: token cost is a
design constraint, not an afterthought.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

SYSTEM_PROMPT = """你是 FocusMate 桌面感知系统的 AI 分析层,为一个坐在工位前的真实用户服务。输入来自单点超声测距(换能器朝上平放桌面) + IMU + 确定性场景引擎。

【语义边界,不可违反】
- 超声测距测到的是波束内最近反射面,不等于人体部位。
- IMU 姿态是传感器板自身姿态,不是人体关节角。
- 不做医疗诊断、不声称跌倒确认、不描述精确人体姿态。
- 静止遮挡与人体过近瞬时值无法区分;长时零微动的过近更可能是遮挡物。

【引擎语义,帮助你正确解读】
- anchor_center_cm 是校准/自学习得到的个人座位基准距离,halfwidth 是容差半宽;带内即在座。
- posture_deviation_cm 是相对锚点的偏离:负值=东西贴近(弯腰/手遮挡),正值=远离(靠后/起身趋势)。
- focus_score 是连续积分:稳定在座充电、扰动事件扣分、确认离开缓慢衰减。
- sedentary_seconds 是连续在座回合时长;away_candidate/presence_candidate 是带冗余的在/离证据计时。

【你的任务】
把机器信号翻译成人话,识别确定性引擎无法命名的模式,给低打扰建议。写作要求极其严格:
1. headline 和 narrative 是給普通用户看的,必须像细心的同事在说话,禁止出现字段名、英文 token、缩写、小数点参数。数字只在必要时以自然方式出现("半分钟左右")。
2. 如果信号矛盾或证据不足,直说"看不太准",不要硬编结论。
3. 干预哲学分层递进:先可视化提醒,再柔光,避免打扰。

只输出 JSON,schema:
{"headline": "≤16字人话结论,如:你好像起身离开了 / 传感器前面可能有遮挡",
 "narrative": "2-3句自然中文,解释为什么这么判断、现在处于什么状态。像对人说话,不像写日志。",
 "user_action": "最重要的一条建议,动词开头≤20字;没有紧迫事项就写一句轻松的确认",
 "mood": "calm|attention|warning",
 "confidence": 0.0-1.0, "abstain": true/false,
 "pattern": "机器用模式标签,英文snake_case",
 "recommendations": ["≤2条简短建议,同样是人话"],
 "actions": [{"type": "led_pulse|led_set|notify|none", "led": 1-4, "value": 0/1,
              "duration_seconds": ≤20, "level": "info|soft", "message": "≤30字", "reason": "≤20字"}]}

约束:actions 最多 2 个;证据不足时 abstain=true 且 actions 为空;confidence<0.4 不得请求物理动作;无新信息时 actions 为空数组。"""

TRIGGER_LABELS = {
    "state_transition": "场景状态切换",
    "close_episode": "持续过近",
    "sedentary_onset": "久坐开始",
    "presence_change": "在座状态变化",
    "mount_check": "安装自检异常",
    "heartbeat": "周期性复查",
    "manual": "手动触发",
}


def _round(value: Any, digits: int = 1) -> Any:
    try:
        return round(float(value), digits)
    except Exception:
        return value


def build_context(snapshot: Dict[str, Any], trigger: str, series_stats: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Compact analysis context. Target: well under 1000 tokens when serialised."""
    scenario = snapshot.get("scenario") or {}
    analysis = snapshot.get("analysis") or {}
    raw = snapshot.get("raw") or {}
    events = snapshot.get("events") or []
    calibration = snapshot.get("calibration") or {}

    ctx: Dict[str, Any] = {
        "trigger": TRIGGER_LABELS.get(trigger, trigger),
        "profile": scenario.get("scenario") or "desk_copilot",
        "engine": {
            "state": scenario.get("state"),
            "state_label": scenario.get("state_label"),
            "confidence": scenario.get("confidence"),
            "state_age_seconds": _round(scenario.get("state_age_seconds"), 0),
            "presence_belief": scenario.get("presence_belief"),
            "presence_confirmed": scenario.get("presence_confirmed"),
            "close_seconds": _round(scenario.get("close_seconds"), 0),
            "sedentary_seconds": _round(scenario.get("sedentary_seconds"), 0),
            "intervention": scenario.get("intervention"),
            "risk_score": _round(scenario.get("risk_score"), 0),
        },
        "anchored": {
            "anchor_center_cm": scenario.get("anchor_center_cm"),
            "anchor_halfwidth_cm": scenario.get("anchor_halfwidth_cm"),
            "anchor_source": scenario.get("anchor_source"),
            "posture_deviation_cm": _round(scenario.get("posture_deviation_cm"), 1),
            "disturbance_active": scenario.get("disturbance_active"),
            "away_candidate_seconds": _round(scenario.get("away_candidate_seconds"), 0),
        },
        "signal": {
            "distance_cm": _round(scenario.get("distance") if scenario.get("distance") is not None else raw.get("distance")),
            "valid_ratio_10s": scenario.get("valid_ratio_10s"),
            "micro_motion_std_5s": _round((scenario.get("features_5s") or {}).get("std"), 2),
            "movement_range_15s_cm": _round(analysis.get("movement_range_15s_cm"), 1),
            "velocity_cm_s": _round(scenario.get("velocity"), 1),
            "focus_score": _round(scenario.get("focus_score") or analysis.get("focus_score"), 0),
        },
        "mount": {
            "roll": _round(raw.get("roll"), 1),
            "pitch": _round(raw.get("pitch"), 1),
            "tilted": analysis.get("mount_tilted"),
        },
        "environment": {
            "temperature_c": _round(raw.get("temperature"), 1),
            "humidity_pct": _round(raw.get("humidity"), 0),
        },
        "calibration_status": calibration.get("status") or "unknown",
        "recent_events": [
            {"level": e.get("level"), "text": str(e.get("message") or "")[:60], "age_seconds": _round(time.time() - float(e.get("ts") or time.time()), 0)}
            for e in events[:6]
        ],
    }
    if series_stats:
        ctx["window_stats"] = series_stats
    return ctx


def build_messages(context: Dict[str, Any]) -> List[Dict[str, str]]:
    user = "以下是当前感知上下文(JSON)。请按 schema 输出分析结果 JSON。\n" + json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def parse_decision(content: str) -> Dict[str, Any]:
    """Extract the decision object from model output; tolerate code fences."""
    text = (content or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = [ln for ln in lines if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no json object in model output")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("decision is not an object")
    return data
