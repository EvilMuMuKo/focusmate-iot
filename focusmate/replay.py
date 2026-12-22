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
    engine = ScenarioEngine(profile, overrides=overrides or {}, expected_dt=expected_dt)
    output_rows: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    valid_count = 0
    sample_count = 0
    for row in rows:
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
        events.extend(result.get("events") or [])
        sample_count += 1
        if sample.get("distance") is not None:
            valid_count += 1
    metrics = evaluate_binary_rows(output_rows, profile)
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
