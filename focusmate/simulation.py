# -*- coding: utf-8 -*-
"""Deterministic scenario simulations and demo-catalog generation.

The traces are not fake success stories: they include specular jumps, dropouts,
transition ambiguity, compressed sedentary timing, and imperfect direction inference.
They exist so algorithm changes can be regression-tested before touching hardware.
"""
from __future__ import annotations

import json
import math
import random
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .scenario_engine import ScenarioEngine


def _smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def _lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def _measurement(rng: random.Random, nominal: float, sigma: float = 0.42, outlier_p: float = 0.012, dropout_p: float = 0.004) -> Optional[float]:
    if rng.random() < dropout_p:
        return None
    value = nominal + rng.gauss(0.0, sigma)
    if rng.random() < outlier_p:
        # Specular reflection / edge alternation: a jump, not small Gaussian noise.
        value += rng.choice([-1.0, 1.0]) * rng.uniform(14.0, 42.0)
    return round(max(1.0, min(450.0, value)), 3)


def _sample(ts: float, distance: Optional[float], roll: float, pitch: float, truth_state: str, truth_event: Optional[str] = None, temperature: float = 24.0) -> Dict[str, Any]:
    return {
        "ts": round(ts, 2),
        "sample_ts": round(ts, 2),
        "distance": distance,
        "raw_distance": distance,
        "roll": round(roll, 3),
        "pitch": round(pitch, 3),
        "yaw": 0.0,
        "temperature": temperature,
        "humidity": 46.0,
        "truth_state": truth_state,
        "truth_event": truth_event,
    }


def desk_nominal(t: float) -> Tuple[float, str]:
    if t < 18.0:
        return 150.0, "away"
    if t < 24.0:
        return _lerp(150.0, 68.0, _smoothstep((t - 18.0) / 6.0)), "transition_in"
    if t < 58.0:
        return 63.0 + 1.15 * math.sin(t * 0.55) + 0.35 * math.sin(t * 1.7), "present"
    if t < 73.0:
        return 32.5 + 0.35 * math.sin(t * 1.1), "too_close"
    if t < 101.0:
        return 63.5 + 1.25 * math.sin(t * 0.5) + 0.25 * math.sin(t * 1.9), "present"
    if t < 146.0:
        return 63.4 + 0.05 * math.sin(t * 0.4), "sedentary"
    if t < 154.0:
        return _lerp(68.0, 150.0, _smoothstep((t - 146.0) / 8.0)), "transition_out"
    return 150.0, "away"


def simulate_desk_walkby(dt: float = 0.5, duration: float = 105.0, seed: int = 7401, noise_scale: float = 1.0, dropout_scale: float = 1.0, outlier_scale: float = 1.0) -> Dict[str, Any]:
    """Brief passers-by near an empty desk should not become occupancy evidence."""
    rng = random.Random(seed)
    pulses = [
        {"ts": 22.0, "duration": 4.0, "depth": 88.0},
        {"ts": 58.0, "duration": 6.0, "depth": 92.0},
    ]
    series: List[Dict[str, Any]] = []
    n = int(duration / dt) + 1
    for idx in range(n):
        t = idx * dt
        depletion = 0.0
        active = None
        for pulse in pulses:
            u = (t - pulse["ts"]) / pulse["duration"]
            if 0.0 <= u <= 1.0:
                attack, release = 0.30, 0.70
                shape = u / attack if u < attack else max(0.0, 1.0 - (u - attack) / release)
                value = pulse["depth"] * _smoothstep(max(0.0, min(1.0, shape)))
                if value > depletion:
                    depletion = value
                    active = pulse
        nominal = 150.0 - depletion
        distance = _measurement(rng, nominal, sigma=0.36 * noise_scale, outlier_p=0.014 * outlier_scale, dropout_p=0.004 * dropout_scale)
        truth = "walkby" if active else "away"
        series.append(_sample(t, distance, 0.8, -1.6, truth, "walkby" if active and abs(active["ts"] - t) < dt * 0.5 else None, temperature=24.2))
    return {
        "id": "desk_copilot",
        "duration": duration,
        "dt": dt,
        "series": series,
        "truth_events": [],
        "engine_overrides": {"sedentary_seconds": 34.0},
        "scenario_note": "two brief passers-by near an empty desk; truth remains unoccupied",
    }


def simulate_desk(dt: float = 0.5, duration: float = 210.0, seed: int = 7101, noise_scale: float = 1.0, dropout_scale: float = 1.0, outlier_scale: float = 1.0) -> Dict[str, Any]:
    rng = random.Random(seed)
    series: List[Dict[str, Any]] = []
    truth_events = [
        {"ts": 20.0, "type": "enter", "label": "回到座位"},
        {"ts": 58.0, "type": "close_start", "label": "开始近距离用眼"},
        {"ts": 73.0, "type": "close_end", "label": "距离恢复"},
        {"ts": 101.0, "type": "sedentary_start", "label": "低活动时段开始"},
        {"ts": 148.0, "type": "leave", "label": "离开座位"},
    ]
    n = int(duration / dt) + 1
    for idx in range(n):
        t = idx * dt
        nominal, truth = desk_nominal(t)
        # Small attachment drift remains below the warning threshold; a production
        # self-check should separate this slow drift from a real tamper event.
        roll = 1.2 + 0.35 * math.sin(t / 80.0)
        pitch = -2.0 + (1.2 if 118.0 <= t < 124.0 else 0.0)
        distance = _measurement(rng, nominal, sigma=0.36 * noise_scale, outlier_p=0.014 * outlier_scale, dropout_p=0.004 * dropout_scale)
        event = next((e["type"] for e in truth_events if abs(e["ts"] - t) < dt * 0.5), None)
        series.append(_sample(t, distance, roll, pitch, truth, event, temperature=24.2))
    return {
        "id": "desk_copilot",
        "duration": duration,
        "dt": dt,
        "series": series,
        "truth_events": truth_events,
        "engine_overrides": {"sedentary_seconds": 34.0},
        "time_compression_note": "演示将 45 分钟久坐压缩为 34 秒；真实部署阈值由配置控制。",
    }


def night_nominal(t: float) -> Tuple[float, str]:
    if t < 15.0:
        return 165.0, "empty_bed"
    if t < 23.0:
        return _lerp(165.0, 116.0, _smoothstep((t - 15.0) / 8.0)), "entering"
    if t < 60.0:
        return 116.0 + 0.45 * math.sin(t * 0.35), "occupied_quiet"
    if t < 75.0:
        return 116.0 + 3.2 * math.sin(t * 1.7) + 0.8 * math.sin(t * 4.1), "occupied_moving"
    if t < 94.0:
        return 116.2 + 0.35 * math.sin(t * 0.32), "occupied_quiet"
    if t < 105.0:
        return _lerp(116.0, 82.5, _smoothstep((t - 94.0) / 11.0)), "sit_up_transition"
    if t < 111.0:
        return 82.5 + 0.35 * math.sin(t * 0.8), "sit_up"
    if t < 116.0:
        return _lerp(82.5, 132.0, _smoothstep((t - 111.0) / 5.0)), "exit_transition"
    if t < 121.0:
        return _lerp(132.0, 165.0, _smoothstep((t - 116.0) / 5.0)), "exit_transition"
    return 165.0, "empty_after_exit"


def simulate_nightguard(dt: float = 0.5, duration: float = 180.0, seed: int = 9102, noise_scale: float = 1.0, dropout_scale: float = 1.0, outlier_scale: float = 1.0) -> Dict[str, Any]:
    rng = random.Random(seed)
    truth_events = [
        {"ts": 17.0, "type": "enter_bed", "label": "上床"},
        {"ts": 60.0, "type": "restlessness_start", "label": "活动增强"},
        {"ts": 96.0, "type": "sit_up_start", "label": "开始坐起"},
        {"ts": 116.0, "type": "exit_start", "label": "离床动作"},
        {"ts": 121.0, "type": "out_of_bed", "label": "床面为空"},
    ]
    series: List[Dict[str, Any]] = []
    n = int(duration / dt) + 1
    for idx in range(n):
        t = idx * dt
        nominal, truth = night_nominal(t)
        # Backrest raises from 28° to about 42° while the occupant sits up. This is
        # attachment attitude, not a spine-angle estimate.
        if t < 94.0:
            pitch = 28.0
        elif t < 106.0:
            pitch = _lerp(28.0, 42.0, _smoothstep((t - 94.0) / 12.0))
        else:
            pitch = 42.0
        roll = 0.8 + 0.2 * math.sin(t / 45.0)
        distance = _measurement(rng, nominal, sigma=0.5 * noise_scale, outlier_p=0.011 * outlier_scale, dropout_p=0.006 * dropout_scale)
        event = next((e["type"] for e in truth_events if abs(e["ts"] - t) < dt * 0.5), None)
        series.append(_sample(t, distance, roll, pitch, truth, event, temperature=22.8))
    return {
        "id": "nightguard_backrest",
        "duration": duration,
        "dt": dt,
        "series": series,
        "truth_events": truth_events,
        "engine_overrides": {"measurement_noise_cm": 0.5 * noise_scale},
        "time_compression_note": "夜间演示压缩为 3 分钟；真实系统关注分钟/小时级趋势。",
    }


def simulate_nightguard_walkby(dt: float = 0.5, duration: float = 105.0, seed: int = 9401, noise_scale: float = 1.0, dropout_scale: float = 1.0, outlier_scale: float = 1.0) -> Dict[str, Any]:
    """Caregiver-like bedside interactions on an initially empty bed.

    Short non-empty echoes are occupancy candidates, but must not be promoted to
    confirmed bed occupancy that later produces an out-of-bed alert.
    """
    rng = random.Random(seed)
    pulses = [
        {"ts": 24.0, "duration": 6.0, "depth": 78.0},
        {"ts": 62.0, "duration": 8.0, "depth": 82.0},
    ]
    series: List[Dict[str, Any]] = []
    n = int(duration / dt) + 1
    for idx in range(n):
        t = idx * dt
        depletion = 0.0
        active = None
        for pulse in pulses:
            u = (t - pulse["ts"]) / pulse["duration"]
            if 0.0 <= u <= 1.0:
                attack, release = 0.30, 0.70
                shape = u / attack if u < attack else max(0.0, 1.0 - (u - attack) / release)
                value = pulse["depth"] * _smoothstep(max(0.0, min(1.0, shape)))
                if value > depletion:
                    depletion = value
                    active = pulse
        distance = _measurement(rng, 165.0 - depletion, sigma=0.5 * noise_scale, outlier_p=0.011 * outlier_scale, dropout_p=0.006 * dropout_scale)
        truth = "bedside_walkby" if active else "empty_bed"
        series.append(_sample(t, distance, 0.7, 28.0, truth, "bedside_walkby" if active and abs(active["ts"] - t) < dt * 0.5 else None, temperature=22.8))
    return {
        "id": "nightguard_backrest",
        "duration": duration,
        "dt": dt,
        "series": series,
        "truth_events": [],
        "engine_overrides": {"measurement_noise_cm": 0.5 * noise_scale},
        "scenario_note": "brief caregiver/pass-by interactions beside an initially empty bed",
    }


def simulate_nightguard_beam_miss(dt: float = 0.5, duration: float = 88.0, seed: int = 9501, noise_scale: float = 1.0, dropout_scale: float = 1.0, outlier_scale: float = 1.0) -> Dict[str, Any]:
    """A confirmed occupant briefly rolls out of the ultrasonic beam.

    A sub-second/two-second beam miss must not be promoted to an out-of-bed alert.
    """
    rng = random.Random(seed)
    series: List[Dict[str, Any]] = []
    n = int(duration / dt) + 1
    for idx in range(n):
        t = idx * dt
        if t < 10.0:
            nominal, truth = 165.0, "empty_bed"
        elif t < 18.0:
            nominal, truth = _lerp(165.0, 116.0, _smoothstep((t - 10.0) / 8.0)), "entering"
        else:
            nominal, truth = 116.0 + 0.35 * math.sin(t * 0.35), "occupied_quiet"
        if 42.0 <= t < 43.5:
            nominal = 165.0
        distance = _measurement(rng, nominal, sigma=0.45 * noise_scale, outlier_p=0.008 * outlier_scale, dropout_p=0.004 * dropout_scale)
        series.append(_sample(t, distance, 0.8, 28.0, truth, "beam_miss" if abs(t - 42.0) < dt * 0.5 else None, temperature=22.8))
    return {
        "id": "nightguard_backrest",
        "duration": duration,
        "dt": dt,
        "series": series,
        "truth_events": [],
        "engine_overrides": {"measurement_noise_cm": 0.45 * noise_scale},
        "scenario_note": "confirmed occupant briefly rolls out of beam without leaving bed",
    }


def _crossing_value(t: float, start: float, duration: float, depth: float, direction: str) -> float:
    u = (t - start) / duration
    if u < 0.0 or u > 1.0:
        return 0.0
    if direction == "enter":
        attack, release = 0.30, 0.70
    else:
        attack, release = 0.70, 0.30
    if u < attack:
        shape = u / max(1e-6, attack)
    else:
        shape = max(0.0, 1.0 - (u - attack) / max(1e-6, release))
    # Smooth the triangle cusp enough to resemble beam convolution rather than a synthetic step.
    return depth * _smoothstep(max(0.0, min(1.0, shape)))


def simulate_roompulse_custom(
    waveform_events: List[Dict[str, Any]],
    truth_crossings: Optional[List[Dict[str, Any]]] = None,
    dt: float = 0.5,
    duration: float = 230.0,
    seed: int = 8203,
    noise_scale: float = 1.0,
    dropout_scale: float = 1.0,
    outlier_scale: float = 1.0,
    crossing_speed: float = 1.0,
    baseline_drift_cm: float = 0.0,
    initial_occupancy: int = 0,
    composition: str = "max",
    scenario_note: str = "",
) -> Dict[str, Any]:
    """Simulate doorway depletion with a nearest-reflector composition model.

    Overlapping bodies do not add ultrasonic depletion linearly: the receiver is
    dominated by the nearest strong reflector. `composition="max"` therefore uses
    the maximum per-person depletion, while `sum` remains available as a legacy
    stress perturbation.
    """
    rng = random.Random(seed)
    speed = max(0.35, float(crossing_speed))
    waves: List[Dict[str, Any]] = []
    for item in waveform_events:
        row = dict(item)
        row["duration"] = float(row.get("duration", 5.0)) / speed
        row["ts"] = float(row["ts"])
        row["depth"] = float(row.get("depth", 100.0))
        waves.append(row)
    truth = [dict(item) for item in (truth_crossings if truth_crossings is not None else waves)]
    for item in truth:
        item["duration"] = float(item.get("duration", 5.0)) / speed
        item["ts"] = float(item["ts"])
    series: List[Dict[str, Any]] = []
    n = int(duration / dt) + 1
    for idx in range(n):
        t = idx * dt
        baseline = 210.0 + 0.25 * math.sin(t / 70.0) + float(baseline_drift_cm) * (t / max(1.0, duration))
        values = [_crossing_value(t, c["ts"], c["duration"], c["depth"], c["direction"]) for c in waves]
        if composition == "sum":
            depletion = sum(values)
        else:
            depletion = max(values) if values else 0.0
        nominal = baseline - depletion
        active = next((c for c in waves if c["ts"] <= t <= c["ts"] + c["duration"]), None)
        entries = sum(1 for c in truth if c["direction"] == "enter" and c["ts"] + c["duration"] * 0.65 <= t)
        exits = sum(1 for c in truth if c["direction"] == "exit" and c["ts"] + c["duration"] * 0.65 <= t)
        occupancy = max(0, int(initial_occupancy) + entries - exits)
        truth_state = "crossing_" + active["direction"] if active else ("occupied" if occupancy else "vacant")
        distance = _measurement(rng, nominal, sigma=0.44 * noise_scale, outlier_p=0.009 * outlier_scale, dropout_p=0.004 * dropout_scale)
        event = next(("crossing_start_" + c["direction"] for c in truth if abs(c["ts"] - t) < dt * 0.5), None)
        row = _sample(t, distance, 0.4, -3.0, truth_state, event, temperature=25.0)
        row["truth_occupancy_count"] = occupancy
        series.append(row)
    return {
        "id": "roompulse_doorway",
        "duration": duration,
        "dt": dt,
        "series": series,
        "truth_events": truth,
        "truth_crossings": truth,
        "initial_occupancy": int(initial_occupancy),
        "composition": composition,
        "engine_overrides": {"vacancy_setback_seconds": 30.0},
        "time_compression_note": "门口事件为真实秒级尺度；演示将空置 setback 压缩为 30 秒，生产默认 180 秒。",
        "scenario_note": scenario_note,
    }


def simulate_roompulse(dt: float = 0.5, duration: float = 230.0, seed: int = 8203, noise_scale: float = 1.0, dropout_scale: float = 1.0, outlier_scale: float = 1.0, crossing_speed: float = 1.0, baseline_drift_cm: float = 0.0) -> Dict[str, Any]:
    speed = max(0.35, float(crossing_speed))
    crossings = [
        {"ts": 26.0, "duration": 5.3 / speed, "depth": 96.0, "direction": "enter", "label": "第 1 人进入"},
        {"ts": 78.0, "duration": 4.9 / speed, "depth": 108.0, "direction": "enter", "label": "第 2 人进入"},
        {"ts": 130.0, "duration": 5.2 / speed, "depth": 101.0, "direction": "exit", "label": "1 人离开"},
        {"ts": 181.0, "duration": 5.0 / speed, "depth": 98.0, "direction": "exit", "label": "最后 1 人离开"},
    ]
    return simulate_roompulse_custom(
        crossings,
        dt=dt,
        duration=duration,
        seed=seed,
        noise_scale=noise_scale,
        dropout_scale=dropout_scale,
        outlier_scale=outlier_scale,
        crossing_speed=1.0,
        baseline_drift_cm=baseline_drift_cm,
    )


def simulate_roompulse_shallow_reversal(**kwargs: Any) -> Dict[str, Any]:
    """A person enters the beam shallowly, turns around, and never crosses.

    This is an observability trap: a deep symmetric reversal is indistinguishable
    from a full crossing for one nearest-reflector range channel. The shallow case
    should at least abstain from count updates because traversal evidence is weak.
    """
    waves = [{"ts": 52.0, "duration": 4.4, "depth": 42.0, "direction": "enter", "label": "浅层折返"}]
    spec = simulate_roompulse_custom(waves, truth_crossings=[], duration=115.0, scenario_note="shallow reversal: no true occupancy change", **kwargs)
    spec["expected_count_updates"] = 0
    return spec


def simulate_roompulse_tailgating(**kwargs: Any) -> Dict[str, Any]:
    waves = [
        {"ts": 42.0, "duration": 5.0, "depth": 98.0, "direction": "enter", "label": "尾随者 1"},
        {"ts": 43.4, "duration": 5.1, "depth": 104.0, "direction": "enter", "label": "尾随者 2"},
    ]
    spec = simulate_roompulse_custom(waves, duration=105.0, scenario_note="same-direction tailgating overlap", **kwargs)
    spec["expected_count_updates"] = 2
    return spec


def simulate_roompulse_opposite_overlap(**kwargs: Any) -> Dict[str, Any]:
    waves = [
        {"ts": 22.0, "duration": 5.0, "depth": 100.0, "direction": "enter", "label": "先进入 1 人"},
        {"ts": 58.0, "duration": 5.0, "depth": 102.0, "direction": "exit", "label": "1 人离开"},
        {"ts": 59.2, "duration": 5.0, "depth": 98.0, "direction": "enter", "label": "同时另 1 人进入"},
    ]
    spec = simulate_roompulse_custom(waves, duration=125.0, scenario_note="opposite-direction overlap near the doorway", **kwargs)
    spec["expected_count_updates"] = 3
    return spec


def _round_dict(obj: Any) -> Any:
    if isinstance(obj, float):
        return round(obj, 4)
    if isinstance(obj, list):
        return [_round_dict(item) for item in obj]
    if isinstance(obj, dict):
        return {key: _round_dict(value) for key, value in obj.items()}
    return obj


def compact_inference(result: Dict[str, Any]) -> Dict[str, Any]:
    """Keep the browser payload small while retaining explainability signals."""
    common_keys = (
        "ts", "state", "state_label", "confidence", "score", "focus_score", "safety_score", "risk_score", "intervention",
        "raw_distance", "median_distance", "distance", "velocity", "variance", "innovation", "nis", "outlier", "valid",
        "valid_ratio_10s", "cp_probability", "map_run_length", "cusum_alarm", "cusum_statistic", "mount_delta_deg",
        "roll", "pitch", "state_age_seconds",
        "presence_belief", "presence_confirmed", "presence_candidate_seconds", "away_candidate_seconds", "close_seconds", "sedentary_seconds",
        "restlessness_index", "postural_activity_index", "movement_power", "residual_rms", "trimmed_rms_delta", "restlessness_noise_floor_cm", "backrest_angle_deg",
        "bed_occupancy_confirmed", "occupied_candidate_seconds", "empty_candidate_seconds",
        "baseline_distance", "depletion_cm", "enter_count", "exit_count", "occupancy_count", "occupancy_confidence", "count_mismatch_count", "occupancy_count_trusted",
        "vacancy_seconds", "energy_mode", "crossing_active", "doorway_blocked",
    )
    compact = {key: result[key] for key in common_keys if key in result}
    # Flatten only the feature scalars used for explanation/debugging. Nested
    # per-frame objects repeat key names hundreds of times and dominate payload size.
    feature_map = {
        "f5_residual_rms": ("features_5s", "residual_rms"),
        "f5_trimmed_rms_delta": ("features_5s", "trimmed_rms_delta"),
        "f5_slope": ("features_5s", "slope"),
        "f10_range": ("features_10s", "range"),
        "f10_rms_delta": ("features_10s", "rms_delta"),
        "f10_movement_power": ("features_10s", "movement_power"),
        "f15_range": ("features_15s", "range"),
    }
    for target, (feature_key, source_key) in feature_map.items():
        source = result.get(feature_key) or {}
        if source_key in source:
            compact[target] = source[source_key]
    return compact


def run_engine(spec: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    engine = ScenarioEngine(spec["id"], overrides=spec.get("engine_overrides") or {}, expected_dt=spec["dt"])
    outputs: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    for sample in spec["series"]:
        result = engine.update(sample)
        public = compact_inference(dict(result))
        emitted = result.get("events", [])
        outputs.append(_round_dict(public))
        events.extend(copy for copy in emitted)
    return outputs, events


def evaluate_desk(spec: Dict[str, Any], outputs: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> Dict[str, Any]:
    rows = spec["series"]
    occupied_truth = {"present", "too_close", "sedentary"}
    paired = [(row, out) for row, out in zip(rows, outputs) if row["truth_state"] in occupied_truth or row["truth_state"] == "away"]
    abstain_states = {"uncertain", "initializing", "mount_check"}
    decided = [(row, out) for row, out in paired if out["state"] not in abstain_states]
    correct = sum(1 for row, out in paired if (row["truth_state"] in occupied_truth) == (out["state"] not in {"away", "uncertain", "mount_check"}))
    decided_correct = sum(1 for row, out in decided if (row["truth_state"] in occupied_truth) == (out["state"] != "away"))
    close_truth_start = next((row["ts"] for row in rows if row["truth_state"] == "too_close"), None)
    close_detect_ts = next((out["ts"] for out in outputs if out["state"] == "too_close" and close_truth_start is not None and out["ts"] >= close_truth_start), None)
    false_close = sum(1 for row, out in zip(rows, outputs) if out["state"] == "too_close" and row["truth_state"] != "too_close")
    false_occupied = sum(
        1
        for row, out in zip(rows, outputs)
        if row["truth_state"] in {"away", "walkby"} and out["state"] in {"present", "active_focus", "too_close", "sedentary"}
    )
    sedentary_events = sum(1 for e in events if e.get("state") == "sedentary")
    return {
        "presence_accuracy": round(correct / max(1, len(paired)), 3),
        "presence_decision_accuracy": round(decided_correct / max(1, len(decided)), 3),
        "presence_coverage": round(len(decided) / max(1, len(paired)), 3),
        "presence_abstained_frames": len(paired) - len(decided),
        "false_occupied_frames": false_occupied,
        "close_latency_seconds": round(close_detect_ts - close_truth_start, 2) if close_detect_ts is not None and close_truth_start is not None else None,
        "false_close_frames": false_close,
        "sedentary_transition_events": sedentary_events,
        "frames": len(outputs),
    }


def evaluate_nightguard(spec: Dict[str, Any], outputs: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> Dict[str, Any]:
    rows = spec["series"]
    truth_occupied = {"occupied_quiet", "occupied_moving", "sit_up", "sit_up_transition"}
    pred_occupied = {"occupied_quiet", "occupied_moving", "occupied_transition", "sit_up"}
    paired = [(row, out) for row, out in zip(rows, outputs) if row["truth_state"] in truth_occupied or row["truth_state"] in {"empty_bed", "empty_after_exit"}]
    abstain_states = {"uncertain", "initializing"}
    decided = [(row, out) for row, out in paired if out["state"] not in abstain_states]
    correct = sum(1 for row, out in paired if (row["truth_state"] in truth_occupied) == (out["state"] in pred_occupied))
    decided_correct = sum(1 for row, out in decided if (row["truth_state"] in truth_occupied) == (out["state"] in pred_occupied))
    exit_truth_start = next((row["ts"] for row in rows if row["truth_state"] == "empty_after_exit"), None)
    exit_detect = next((out["ts"] for out in outputs if out["state"] == "out_of_bed"), None)
    situp_detect = next((out["ts"] for out in outputs if out["state"] == "sit_up"), None)
    signed_exit_offset = round(exit_detect - exit_truth_start, 2) if exit_detect is not None and exit_truth_start is not None else None
    false_exit_frames = sum(
        1
        for row, out in zip(rows, outputs)
        if row["truth_state"] in {"empty_bed", "bedside_walkby", "occupied_quiet", "occupied_moving", "entering"} and out["state"] == "out_of_bed"
    )
    return {
        "bed_occupancy_accuracy": round(correct / max(1, len(paired)), 3),
        "bed_occupancy_decision_accuracy": round(decided_correct / max(1, len(decided)), 3),
        "bed_occupancy_coverage": round(len(decided) / max(1, len(paired)), 3),
        "bed_occupancy_abstained_frames": len(paired) - len(decided),
        "false_exit_frames": false_exit_frames,
        "exit_latency_seconds": max(0.0, signed_exit_offset) if signed_exit_offset is not None else None,
        "exit_lead_seconds": max(0.0, -signed_exit_offset) if signed_exit_offset is not None else None,
        "exit_signed_offset_seconds": signed_exit_offset,
        "situp_detected": situp_detect is not None,
        "situp_first_ts": situp_detect,
        "restlessness_peak": max((out.get("restlessness_index", 0.0) for out in outputs), default=0.0),
        "frames": len(outputs),
    }


def evaluate_roompulse(spec: Dict[str, Any], outputs: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> Dict[str, Any]:
    truth = spec.get("truth_crossings") or []
    detected = [e for e in events if e.get("type") == "doorway_crossing"]
    direction_matches = 0
    decision_count = 0
    abstention_count = 0
    latencies: List[float] = []
    used = set()
    for truth_event in truth:
        candidates = sorted(
            (e for e in detected if id(e) not in used),
            key=lambda e: abs(e.get("start_ts", 0.0) - truth_event["ts"]),
        )
        if candidates:
            best = candidates[0]
            if abs(best.get("start_ts", 0.0) - truth_event["ts"]) <= 2.0:
                used.add(id(best))
                latencies.append(best.get("ts", 0.0) - truth_event["ts"])
                if best.get("direction") == "ambiguous":
                    abstention_count += 1
                else:
                    decision_count += 1
                    if best.get("direction") == truth_event["direction"]:
                        direction_matches += 1
    final = outputs[-1] if outputs else {}
    truth_final = 0
    if spec.get("series") and spec["series"][-1].get("truth_occupancy_count") is not None:
        truth_final = int(spec["series"][-1].get("truth_occupancy_count") or 0)
    elif truth:
        entries = sum(1 for e in truth if e["direction"] == "enter")
        exits = sum(1 for e in truth if e["direction"] == "exit")
        truth_final = max(0, int(spec.get("initial_occupancy") or 0) + entries - exits)
    unmatched_detected = [e for e in detected if id(e) not in used]
    false_count_updating = sum(1 for e in unmatched_detected if e.get("count_updated"))
    unmatched_ambiguous = sum(1 for e in unmatched_detected if e.get("direction") == "ambiguous")
    wrong_direction_decisions = max(0, decision_count - direction_matches)
    truth_miss_count = max(0, len(truth) - len(used))
    count_updating = sum(1 for e in detected if e.get("count_updated"))
    overlap_suspected = sum(1 for e in detected if e.get("multi_person_overlap_suspected"))
    overlap_blocked = sum(1 for e in detected if e.get("overlap_blocked_count_update"))
    static_obstruction = sum(1 for e in detected if e.get("static_obstruction_suspected"))
    occupancy_errors = [
        abs(float(out.get("occupancy_count") or 0.0) - float(row.get("truth_occupancy_count") or 0.0))
        for row, out in zip(spec.get("series") or [], outputs)
        if row.get("truth_occupancy_count") is not None
    ]
    return {
        "truth_crossing_count": len(truth),
        "detected_crossing_count": len(detected),
        # A waveform event that correctly abstains is not a false count. The
        # operationally harmful false positive is an unmatched event that still
        # updates the signed occupancy counter.
        "false_crossing_count": false_count_updating,
        "unmatched_crossing_count": len(unmatched_detected),
        "unmatched_ambiguous_crossing_count": unmatched_ambiguous,
        "truth_miss_count": truth_miss_count,
        "wrong_direction_decisions": wrong_direction_decisions,
        "count_updating_crossing_count": count_updating,
        "overlap_suspected_count": overlap_suspected,
        "overlap_blocked_count": overlap_blocked,
        "static_obstruction_count": static_obstruction,
        "expected_count_updates": spec.get("expected_count_updates"),
        "count_update_error": abs(count_updating - int(spec["expected_count_updates"])) if spec.get("expected_count_updates") is not None else None,
        "direction_decision_count": decision_count,
        "direction_abstention_count": abstention_count,
        "direction_abstention_rate": round(abstention_count / max(1, len(truth)), 3),
        "direction_accuracy": round(direction_matches / max(1, decision_count), 3) if decision_count else None,
        "final_occupancy_count": final.get("occupancy_count"),
        "final_count_mismatch_count": final.get("count_mismatch_count"),
        "truth_final_occupancy_count": truth_final,
        "final_occupancy_error": abs((final.get("occupancy_count") or 0) - truth_final),
        "mean_abs_occupancy_error": round(statistics.fmean(occupancy_errors), 3) if occupancy_errors else None,
        "max_abs_occupancy_error": round(max(occupancy_errors), 3) if occupancy_errors else None,
        "mean_completion_latency_seconds": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "frames": len(outputs),
    }


SCENARIO_COPY: Dict[str, Dict[str, Any]] = {
    "desk_copilot": {
        "title": "FocusMate Desk Copilot",
        "short_title": "Desk Copilot",
        "subtitle": "隐私友好的桌面专注、距离与久坐闭环",
        "accent": "#69d2ff",
        "persona": "高强度知识工作者 / 学生",
        "outcome": "减少近距离用眼和无意识久坐，同时不记录图像或声音。",
        "chain": {
            "demand": "桌面学习/办公人群普遍需要近距离用眼提醒、久坐打断和专注节律反馈；摄像头方案存在隐私与接受度阻力。",
            "scene": "传感器固定于显示器下缘或桌面侧缘，波束覆盖胸前/座位区域；IMU 只测量安装载体姿态。",
            "design": "非惩罚式 copilot：先静默可视化，再用柔和灯光/声音提示；所有状态带置信度和原因。",
            "algorithm": "Hampel/中值预滤波 + 恒速 Kalman 距离/速度估计 + logistic range evidence + duration-aware occupancy/close/sedentary 状态层 + BOCPD/CUSUM 变点审计。",
            "deployment": "本地 Python edge gateway → localhost dashboard / ThingsPanel MQTT；scenario.profile=desk_copilot。",
            "monitoring": "presence accuracy、close latency、false close frames、valid echo ratio、mount delta、告警风暴率和用户 snooze 率。",
        },
    },
    "nightguard_backrest": {
        "title": "NightGuard Bed+Backrest",
        "short_title": "NightGuard",
        "subtitle": "在床趋势、restlessness、离床风险与靠背姿态感知",
        "accent": "#b69cff",
        "persona": "居家照护者 / 康养机构运营者",
        "outcome": "提前发现坐起/离床风险和夜间活动趋势，不承诺确认跌倒或医疗诊断。",
        "chain": {
            "demand": "夜间离床是跌倒和照护响应的重要前置风险；家属需要趋势和预警，而非侵入式视频。",
            "scene": "顶棚/床头侧装超声看向床面；传感板也可附着在靠背/床架上，IMU 直接测量被附着物姿态。",
            "design": "分层告警：坐起先 watchful waiting，离床再 caregiver check；避免夜间误报扰民。",
            "algorithm": "空床 baseline + robust range tracking + detrended residual restlessness/postural activity separation + BOCPD 变点 + duration-aware bed-state transitions + backrest attitude channel。",
            "deployment": "边缘节点本地判断，云端只上传状态、风险分数和事件，不上传原始连续人体波形。",
            "monitoring": "bed occupancy accuracy、exit lead/latency、sit-up recall、restlessness trend、夜间误报/漏报、传感器遮挡与 baseline drift。",
        },
    },
    "roompulse_doorway": {
        "title": "RoomPulse Doorway Energy",
        "short_title": "RoomPulse",
        "subtitle": "门口穿越计数、占用推断与照明/HVAC 节能闭环",
        "accent": "#7ef0c1",
        "persona": "空间运营者 / 家庭能源用户",
        "outcome": "用隐私友好的占用计数减少空房间照明、空调和新风浪费。",
        "chain": {
            "demand": "建筑能耗中空房间过度照明/温控是普遍浪费；occupants 不愿接受摄像头式 occupancy sensing。",
            "scene": "传感器安装于门框上方并略向室内倾斜；单节点可检测穿越，方向识别依赖安装几何和标定，不声称无条件可靠。",
            "design": "先 recommendation mode，再 supervised control；展示 occupancy confidence 和手动 override。",
            "algorithm": "250 ms fast-distance sampling + 空门洞 baseline adaptation + depletion event segmentation + waveform template correlation + confidence-aware/static-obstruction abstention + signed occupancy mismatch/reset + deep-setback gated vacancy policy。",
            "deployment": "边缘节点输出 crossing/occupancy/energy_mode；执行器接入必须保留人工 override 与 failsafe。",
            "monitoring": "crossing precision/recall、conditional direction accuracy、abstention rate、count mismatch/reset、signed count drift、occupancy error、节能 kWh、override rate。",
        },
    },
}


def evaluate_spec(spec: Dict[str, Any], outputs: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> Dict[str, Any]:
    if spec["id"] == "desk_copilot":
        return evaluate_desk(spec, outputs, events)
    if spec["id"] == "nightguard_backrest":
        return evaluate_nightguard(spec, outputs, events)
    return evaluate_roompulse(spec, outputs, events)


def build_adversarial_variant(spec: Dict[str, Any], variant_key: str, title: str, subtitle: str, insight: str, focus_ts: Optional[float] = None) -> Dict[str, Any]:
    """Package a full adversarial replay so the lab can inspect edge-case evidence."""
    outputs, events = run_engine(spec)
    return {
        "variant_key": variant_key,
        "variant_of": spec["id"],
        "title": title,
        "subtitle": subtitle,
        "insight": insight,
        "badge": "ADVERSARIAL FIXTURE",
        "duration": spec["duration"],
        "dt": spec["dt"],
        "series": spec["series"],
        "inference": outputs,
        "events": events,
        "truth_events": spec.get("truth_events") or [],
        "metrics": evaluate_spec(spec, outputs, events),
        "scenario_note": spec.get("scenario_note"),
        "focus_ts": focus_ts,
    }


def roompulse_variant_spec(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Keep adversarial counting fixtures focused on crossing evidence.

    The nominal demo compresses vacancy setback to 30 s for product exposition.
    Overlap/reversal fixtures often start their first crossing later than that;
    letting deep-setback appear before the event would visually mix two unrelated
    policy questions. Use a longer setback here so the state panel remains an
    occupancy/counting demonstration.
    """
    overrides = dict(spec.get("engine_overrides") or {})
    overrides["vacancy_setback_seconds"] = 90.0
    spec["engine_overrides"] = overrides
    return spec


def adversarial_variants_for(scenario_id: str) -> List[Dict[str, Any]]:
    if scenario_id == "desk_copilot":
        return [
            build_adversarial_variant(
                simulate_desk_walkby(seed=7501),
                "brief_passerbys",
                "路人短暂经过",
                "4–6 秒近距离 pass-by 不得确认 occupancy",
                "duration-confirmed occupancy 把短干扰留在 uncertain，而不是把路过者算成在座。",
                focus_ts=20.0,
            )
        ]
    if scenario_id == "nightguard_backrest":
        return [
            build_adversarial_variant(
                simulate_nightguard_walkby(seed=9407),
                "bedside_walkbys",
                "床边短时干扰",
                "空床旁的护理/路过 echo 不得制造 out-of-bed latch",
                "confirmed-entry 层要求非空 echo 持续足够久；短干扰只形成候选，不形成照护语义上的在床。",
                focus_ts=22.0,
            ),
            build_adversarial_variant(
                simulate_nightguard_beam_miss(seed=9507),
                "brief_beam_miss",
                "短暂滚出波束",
                "confirmed occupant 的 1.5 秒 beam miss 不得误报离床",
                "confirmed-exit dwell 把瞬时 specular/bedding miss 与真正离床分开；系统可以 abstain，但不能 catastrophically false-alarm。",
                focus_ts=39.5,
            ),
        ]
    if scenario_id == "roompulse_doorway":
        return [
            build_adversarial_variant(
                roompulse_variant_spec(simulate_roompulse_shallow_reversal(seed=8304, dt=0.25)),
                "shallow_reversal",
                "浅层折返",
                "未完整穿越的浅 depletion 折返不得更新人数",
                "traversal gate 依据 peak depth 与完整 pulse evidence 区分“靠近后折返”和真正穿越。",
                focus_ts=50.0,
            ),
            build_adversarial_variant(
                roompulse_variant_spec(simulate_roompulse_tailgating(seed=8304, dt=0.25)),
                "tailgating_pair",
                "同向尾随双人",
                "双峰 overlap 被标记并阻止计数更新",
                "系统承认 multiplicity evidence 但不能可靠拆分人数；保守 undercount 比伪造 signed count 更可审计。",
                focus_ts=40.0,
            ),
            build_adversarial_variant(
                roompulse_variant_spec(simulate_roompulse_opposite_overlap(seed=8304, dt=0.25)),
                "opposite_overlap_high_rate",
                "对向重叠 · 250ms",
                "高采样下反方向重叠更可分，但仍允许 abstention",
                "250ms fast-distance 不只是性能噱头：它让模板相位和多峰结构有足够时间分辨率。",
                focus_ts=56.0,
            ),
        ]
    return []


def variant_shell(variant: Dict[str, Any]) -> Dict[str, Any]:
    """Small metadata shell embedded in the initial catalog.

    Full adversarial waveforms are lazy-loaded from a sibling JSON file so the
    first paint does not pay for megabytes of edge-case replays.
    """
    return {
        key: variant.get(key)
        for key in ("variant_key", "variant_of", "title", "subtitle", "insight", "badge", "duration", "dt", "scenario_note", "focus_ts")
        if variant.get(key) is not None
    } | {"frame_count": len(variant.get("inference") or [])}


def build_catalog_pair() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    specs = [simulate_desk(), simulate_nightguard(), simulate_roompulse()]
    scenarios: List[Dict[str, Any]] = []
    adversarial_by_scenario: Dict[str, List[Dict[str, Any]]] = {}
    for spec in specs:
        outputs, events = run_engine(spec)
        metrics = evaluate_spec(spec, outputs, events)
        copy = dict(SCENARIO_COPY[spec["id"]])
        variants = adversarial_variants_for(spec["id"])
        adversarial_by_scenario[spec["id"]] = variants
        scenarios.append({
            **copy,
            "id": spec["id"],
            "duration": spec["duration"],
            "dt": spec["dt"],
            "series": spec["series"],
            "inference": outputs,
            "events": events,
            "truth_events": spec["truth_events"],
            "metrics": metrics,
            "time_compression_note": spec["time_compression_note"],
            "variants": [variant_shell(variant) for variant in variants],
        })
    generated_at = round(time.time(), 3)
    catalog = {
        "schema_version": 1,
        "generated_at": generated_at,
        "generator": "focusmate.simulation",
        "semantic_boundary": "Ultrasonic range observes the nearest reflective surface in the beam; IMU observes the sensor attachment, not human joints.",
        "scenarios": scenarios,
    }
    adversarial = {
        "schema_version": 1,
        "generated_at": generated_at,
        "generator": "focusmate.simulation",
        "lazy_loaded_by": "scenario_demos.json",
        "variants_by_scenario": adversarial_by_scenario,
    }
    return catalog, adversarial


def build_catalog() -> Dict[str, Any]:
    return build_catalog_pair()[0]


def write_catalog(path: Path) -> Dict[str, Any]:
    catalog, adversarial = build_catalog_pair()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    adversarial_path = path.with_name("scenario_adversarial.json")
    adversarial_path.write_text(json.dumps(adversarial, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return catalog


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    catalog = write_catalog(root / "web" / "data" / "scenario_demos.json")
    for scenario in catalog["scenarios"]:
        print("%s: %s" % (scenario["id"], json.dumps(scenario["metrics"], ensure_ascii=False, sort_keys=True)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
