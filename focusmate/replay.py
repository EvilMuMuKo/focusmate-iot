# -*- coding: utf-8 -*-
"""Replay labeled JSONL sessions through the scenario engine.

This closes the loop between real-world collection and algorithm iteration: collect
locally, replay offline, inspect errors, then update fixtures/thresholds with evidence.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .scenario_engine import ScenarioEngine
from .simulation import compact_inference


TRUTH_EVENT_ALIASES = {
    "desk_copilot": {
        "close_start_event": "too_close",
        "too_close_event": "too_close",
        "leave_event": "away",
        "away_event": "away",
    },
    "nightguard_backrest": {
        "sit_up_event": "sit_up",
        "out_of_bed_event": "out_of_bed",
    },
    "roompulse_doorway": {
        "enter_event": "enter",
        "exit_event": "exit",
    },
}

STATE_EVENT_TARGETS = {
    "desk_copilot": {"too_close", "away"},
    "nightguard_backrest": {"sit_up", "out_of_bed"},
    "roompulse_doorway": set(),
}


def normalize_event_label(label: Any) -> str:
    return str(label or "").strip().lower().replace("-", "_").replace(" ", "_")


def finite_number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except Exception:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def canonical_row_time(row: Dict[str, Any]) -> Optional[float]:
    # Label events and replay inference events both carry elapsed_seconds. Prefer
    # it over wall-clock ts so real sessions and offline replays use one clock.
    elapsed = finite_number(row.get("elapsed_seconds"))
    if elapsed is not None:
        return elapsed
    return finite_number(row.get("ts"))


def extract_truth_events(rows: Iterable[Dict[str, Any]], profile: str) -> List[Dict[str, Any]]:
    aliases = TRUTH_EVENT_ALIASES.get(profile, {})
    result: List[Dict[str, Any]] = []
    for row in rows:
        if row.get("type") != "label_event":
            continue
        kind = aliases.get(normalize_event_label(row.get("label")))
        ts = canonical_row_time(row)
        if kind and ts is not None:
            result.append({"ts": ts, "kind": kind, "label": row.get("label"), "source": row.get("source")})
    result.sort(key=lambda item: item["ts"])
    return result


def prediction_event_kind(profile: str, event: Dict[str, Any]) -> Optional[str]:
    event_type = str(event.get("type") or "")
    if profile == "roompulse_doorway" and event_type == "doorway_crossing":
        return str(event.get("direction") or "ambiguous")
    if event_type == "scenario_state_change":
        state = str(event.get("state") or "")
        if str(event.get("previous") or "") == "initializing":
            return None
        if state in STATE_EVENT_TARGETS.get(profile, set()):
            return state
    return None


def extract_predicted_events(rows: Iterable[Dict[str, Any]], profile: str) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    for row in rows:
        if row.get("type") != "inference_event":
            continue
        event = row.get("event") or {}
        kind = prediction_event_kind(profile, event)
        ts = canonical_row_time(row)
        if kind and ts is not None:
            result.append({"ts": ts, "kind": kind, "event_type": event.get("type"), "confidence": event.get("direction_confidence")})
    result.sort(key=lambda item: item["ts"])
    return result


def infer_beam_orientation(input_rows: Iterable[Dict[str, Any]], output_rows: Iterable[Dict[str, Any]], tolerance_seconds: float = 4.0) -> Dict[str, Any]:
    """Suggest RoomPulse beam orientation sign from labeled enter/exit crossings.

    The raw template margin is positive for the geometric "inside-tilted enter"
    waveform before the configured orientation flip is applied. Therefore labeled
    enter/exit events can audit whether `beam_tilted_inside` should be true or
    false without fitting a black-box model. This is a suggestion for an operator
    calibration step, not an automatic self-modifying parameter update.
    """
    input_rows = list(input_rows)
    output_rows = list(output_rows)
    truth = [event for event in extract_truth_events(input_rows, "roompulse_doorway") if event.get("kind") in {"enter", "exit"}]
    crossings: List[Dict[str, Any]] = []
    for row in output_rows:
        if row.get("type") != "inference_event":
            continue
        event = row.get("event") or {}
        if event.get("type") != "doorway_crossing":
            continue
        ts = canonical_row_time(row)
        if ts is not None:
            crossings.append({"ts": ts, "event": event})
    crossings.sort(key=lambda item: item["ts"])

    records: List[Dict[str, Any]] = []
    excluded = 0
    used = set()
    for truth_event in truth:
        candidates = [
            (abs(item["ts"] - truth_event["ts"]), index, item)
            for index, item in enumerate(crossings)
            if index not in used and abs(item["ts"] - truth_event["ts"]) <= tolerance_seconds
        ]
        if not candidates:
            continue
        _delta, index, item = sorted(candidates, key=lambda row: row[0])[0]
        used.add(index)
        event = item["event"]
        if event.get("multi_person_overlap_suspected") or event.get("static_obstruction_suspected") or event.get("traversal_evidence_ok") is False:
            excluded += 1
            continue
        margin = finite_number(event.get("template_margin"))
        if margin is None:
            excluded += 1
            continue
        expected_sign = 1.0 if truth_event["kind"] == "enter" else -1.0
        evidence = expected_sign * margin
        records.append({
            "ts": truth_event["ts"],
            "kind": truth_event["kind"],
            "template_margin": round(margin, 4),
            "orientation_evidence": round(evidence, 4),
        })

    enter_count = sum(1 for row in records if row["kind"] == "enter")
    exit_count = sum(1 for row in records if row["kind"] == "exit")
    if len(records) < 2 or enter_count == 0 or exit_count == 0:
        return {
            "status": "insufficient_labeled_crossings",
            "usable_pairs": len(records),
            "enter_pairs": enter_count,
            "exit_pairs": exit_count,
            "excluded_pairs": excluded,
        }
    evidence_values = [row["orientation_evidence"] for row in records]
    mean_evidence = sum(evidence_values) / len(evidence_values)
    sign = 1.0 if mean_evidence >= 0 else -1.0
    agreement = sum(1 for value in evidence_values if value * sign > 0) / len(evidence_values)
    strength = min(1.0, abs(mean_evidence) / 0.25)
    confidence = max(0.0, min(0.98, 0.25 + 0.45 * agreement + 0.30 * strength))
    return {
        "status": "suggestion",
        "suggested_beam_tilted_inside": bool(sign > 0),
        "mean_orientation_evidence": round(mean_evidence, 4),
        "agreement_ratio": round(agreement, 4),
        "confidence": round(confidence, 3),
        "usable_pairs": len(records),
        "enter_pairs": enter_count,
        "exit_pairs": exit_count,
        "excluded_pairs": excluded,
        "operator_action": "Verify with additional controlled crossings before writing beam_tilted_inside into local config.",
    }


def evaluate_event_rows(truth_events: List[Dict[str, Any]], predicted_events: List[Dict[str, Any]], profile: str, tolerance_seconds: float = 4.0) -> Dict[str, Any]:
    """Match sparse event annotations to inference events.

    RoomPulse treats any crossing as a detection candidate, then separately scores
    whether its direction agrees with the annotation. Other profiles match exact
    semantic kinds because state names are already directional.
    """
    used_predictions = set()
    matches: List[Tuple[Dict[str, Any], Dict[str, Any], float]] = []
    for truth in sorted(truth_events, key=lambda item: item["ts"]):
        candidates = []
        for index, prediction in enumerate(predicted_events):
            if index in used_predictions:
                continue
            if profile != "roompulse_doorway" and prediction.get("kind") != truth.get("kind"):
                continue
            latency = float(prediction["ts"]) - float(truth["ts"])
            if abs(latency) <= tolerance_seconds:
                candidates.append((abs(latency), index, prediction, latency))
        if not candidates:
            continue
        _abs_latency, index, prediction, latency = sorted(candidates, key=lambda item: item[0])[0]
        used_predictions.add(index)
        matches.append((truth, prediction, latency))

    latencies = [latency for _truth, _prediction, latency in matches]
    truth_count = len(truth_events)
    prediction_count = len(predicted_events)
    matched_count = len(matches)
    metrics: Dict[str, Any] = {
        "event_tolerance_seconds": round(float(tolerance_seconds), 3),
        "event_truth_count": truth_count,
        "event_prediction_count": prediction_count,
        "event_matches": matched_count,
        "event_false_alarms": max(0, prediction_count - matched_count),
        "event_misses": max(0, truth_count - matched_count),
        "event_precision": round(matched_count / max(1, prediction_count), 4) if prediction_count or truth_count else None,
        "event_recall": round(matched_count / max(1, truth_count), 4) if truth_count else None,
        "event_mean_abs_latency_seconds": round(sum(abs(v) for v in latencies) / len(latencies), 3) if latencies else None,
        "event_mean_signed_latency_seconds": round(sum(latencies) / len(latencies), 3) if latencies else None,
    }
    if profile == "roompulse_doorway":
        direction_correct = sum(1 for truth, prediction, _latency in matches if prediction.get("kind") == truth.get("kind"))
        ambiguous = sum(1 for prediction in predicted_events if prediction.get("kind") == "ambiguous")
        metrics.update({
            "event_direction_correct": direction_correct,
            "event_direction_accuracy": round(direction_correct / max(1, matched_count), 4) if matched_count else None,
            "event_ambiguous_predictions": ambiguous,
            "event_abstention_rate": round(ambiguous / max(1, prediction_count), 4) if prediction_count else None,
        })
    return metrics


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as fh:
        for line_number, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError("invalid JSONL at line %d: %s" % (line_number, exc)) from exc
    return rows


def binary_truth(profile: str, label: str) -> Optional[bool]:
    label = str(label or "").strip().lower()
    if profile == "desk_copilot":
        if label in {"present", "active_focus", "too_close", "sedentary", "occupied"}:
            return True
        if label in {"away", "empty", "vacant"}:
            return False
    elif profile == "nightguard_backrest":
        if label in {"occupied", "lying", "occupied_quiet", "occupied_moving", "sit_up", "present"}:
            return True
        if label in {"empty_bed", "out_of_bed", "away", "empty", "vacant"}:
            return False
    elif profile == "roompulse_doorway":
        if label in {"occupied", "present", "room_occupied"}:
            return True
        if label in {"vacant", "empty", "away", "room_vacant"}:
            return False
    return None


def binary_prediction(profile: str, state: str) -> Optional[bool]:
    state = str(state or "")
    if state in {"uncertain", "initializing", "mount_check"}:
        return None
    if profile == "desk_copilot":
        return state in {"present", "active_focus", "too_close", "sedentary"}
    if profile == "nightguard_backrest":
        return state in {"occupied_quiet", "occupied_moving", "occupied_transition", "sit_up"}
    return state in {"occupied", "crossing"}


def evaluate_binary_rows(rows: Iterable[Dict[str, Any]], profile: str) -> Dict[str, Any]:
    total = 0
    scored = 0
    correct = 0
    uncertain = 0
    confusion = {"tp": 0, "tn": 0, "fp": 0, "fn": 0}
    for row in rows:
        truth = binary_truth(profile, row.get("label", ""))
        if truth is None:
            continue
        total += 1
        prediction = binary_prediction(profile, ((row.get("inference") or {}).get("state")))
        if prediction is None:
            uncertain += 1
            continue
        scored += 1
        if prediction == truth:
            correct += 1
        if truth and prediction:
            confusion["tp"] += 1
        elif truth and not prediction:
            confusion["fn"] += 1
        elif not truth and prediction:
            confusion["fp"] += 1
        else:
            confusion["tn"] += 1
    precision = confusion["tp"] / max(1, confusion["tp"] + confusion["fp"])
    recall = confusion["tp"] / max(1, confusion["tp"] + confusion["fn"])
    return {
        "binary_labeled_frames": total,
        "binary_scored_frames": scored,
        "binary_uncertain_frames": uncertain,
        "binary_accuracy": round(correct / max(1, scored), 4),
        "binary_precision": round(precision, 4),
        "binary_recall": round(recall, 4),
        "confusion": confusion,
    }


def replay_rows(rows: Iterable[Dict[str, Any]], profile: str, overrides: Optional[Dict[str, Any]] = None, expected_dt: float = 0.5) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    input_rows = list(rows)
    engine = ScenarioEngine(profile, overrides=overrides or {}, expected_dt=expected_dt)
    output_rows: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    valid_count = 0
    sample_count = 0
    for row in input_rows:
        if row.get("type") != "sample":
            continue
        sample = dict(row.get("sample") or {})
        if sample.get("sample_ts") is None:
            sample["sample_ts"] = row.get("ts")
        result = engine.update(sample)
        public = compact_inference(dict(result))
        output_rows.append({
            "type": "inference",
            "ts": row.get("ts"),
            "elapsed_seconds": row.get("elapsed_seconds"),
            "label": row.get("label"),
            "inference": public,
        })
        for event in result.get("events") or []:
            output_rows.append({
                "type": "inference_event",
                "ts": row.get("ts"),
                "elapsed_seconds": row.get("elapsed_seconds"),
                "event": event,
            })
        events.extend(result.get("events") or [])
        sample_count += 1
        if sample.get("distance") is not None:
            valid_count += 1
    metrics = evaluate_binary_rows(output_rows, profile)
    truth_events = extract_truth_events(input_rows, profile)
    predicted_events = extract_predicted_events(output_rows, profile)
    metrics.update(evaluate_event_rows(truth_events, predicted_events, profile))
    if profile == "roompulse_doorway":
        metrics["beam_orientation"] = infer_beam_orientation(input_rows, output_rows)
    metrics.update({
        "profile": profile,
        "samples": sample_count,
        "valid_distance_ratio": round(valid_count / max(1, sample_count), 4),
        "event_count": len(events),
        "final_state": (output_rows[-1].get("inference") or {}).get("state") if output_rows else None,
    })
    return output_rows, metrics


def write_replay(input_path: Path, output_path: Path, profile: str, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    rows = load_jsonl(input_path)
    metadata = next((row for row in rows if row.get("type") == "metadata"), {})
    profile = profile or str(metadata.get("profile") or "desk_copilot")
    output_rows, metrics = replay_rows(rows, profile, overrides=overrides)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "metadata", "schema_version": 1, "source": str(input_path), "profile": profile}, ensure_ascii=False) + "\n")
        for row in output_rows:
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        fh.write(json.dumps({"type": "metrics", **metrics}, ensure_ascii=False, separators=(",", ":")) + "\n")
    return metrics


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Replay a labeled FocusMate JSONL session through scenario inference")
    parser.add_argument("input")
    parser.add_argument("--output", default="")
    parser.add_argument("--profile", default="", choices=["", "desk_copilot", "nightguard_backrest", "roompulse_doorway"])
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    input_path = Path(args.input).expanduser()
    output_path = Path(args.output).expanduser() if args.output else input_path.with_suffix(".inference.jsonl")
    metrics = write_replay(input_path, output_path, args.profile)
    print(json.dumps(metrics, ensure_ascii=False, sort_keys=True))
    print("wrote %s" % output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
