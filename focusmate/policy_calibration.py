# -*- coding: utf-8 -*-
"""Cost-aware operating-point calibration for RoomPulse count decisions.

The grid search is deliberately explicit about its cost matrix. It does not claim
that a synthetic optimum is field-calibrated; it makes the trade-off between wrong
counts, missed counts, abstentions, and occupancy error inspectable before real
labeled data replaces the synthetic validation set.
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .scenario_engine import SCENARIO_DEFAULTS
from .simulation import (
    evaluate_roompulse,
    run_engine,
    simulate_roompulse,
    simulate_roompulse_opposite_overlap,
    simulate_roompulse_shallow_reversal,
    simulate_roompulse_tailgating,
)

DEFAULT_COST_MATRIX = {
    "final_occupancy_error_per_person": 2.0,
    "mean_occupancy_error": 0.7,
    "wrong_direction_decision": 1.5,
    "truth_miss": 0.5,
    "matched_abstention": 0.25,
    "false_count_update": 1.0,
    "count_mismatch": 1.0,
}


def operating_cost(metrics: Dict[str, Any], costs: Optional[Dict[str, float]] = None) -> float:
    """Return the weighted decision cost for one replay.

    Abstention is neither free nor catastrophic: it costs less than a wrong signed
    count, but repeated abstention still prevents useful occupancy automation.
    """
    costs = costs or DEFAULT_COST_MATRIX
    final_error = float(metrics.get("final_occupancy_error") or 0.0)
    mean_error = float(metrics.get("mean_abs_occupancy_error") or 0.0)
    wrong_direction = float(metrics.get("wrong_direction_decisions") or 0.0)
    truth_miss = float(metrics.get("truth_miss_count") or 0.0)
    abstentions = float(metrics.get("direction_abstention_count") or 0.0)
    false_updates = float(metrics.get("false_crossing_count") or 0.0)
    mismatches = float(metrics.get("final_count_mismatch_count") or 0.0)
    return (
        costs["final_occupancy_error_per_person"] * final_error
        + costs["mean_occupancy_error"] * mean_error
        + costs["wrong_direction_decision"] * wrong_direction
        + costs["truth_miss"] * truth_miss
        + costs["matched_abstention"] * abstentions
        + costs["false_count_update"] * false_updates
        + costs["count_mismatch"] * mismatches
    )


def _case_builders() -> List[Dict[str, Any]]:
    return [
        {"case": "nominal_low_rate", "factory": simulate_roompulse, "kwargs": {}, "weight": 0.6},
        {"case": "nominal_high_rate", "factory": simulate_roompulse, "kwargs": {"dt": 0.25}, "weight": 2.0},
        {"case": "fast_high_rate", "factory": simulate_roompulse, "kwargs": {"dt": 0.25, "crossing_speed": 1.6}, "weight": 1.0},
        {"case": "noise_high_rate", "factory": simulate_roompulse, "kwargs": {"dt": 0.25, "noise_scale": 1.6, "outlier_scale": 1.6}, "weight": 1.0},
        {"case": "shallow_reversal_high_rate", "factory": simulate_roompulse_shallow_reversal, "kwargs": {"dt": 0.25}, "weight": 0.8},
        {"case": "tailgating_high_rate", "factory": simulate_roompulse_tailgating, "kwargs": {"dt": 0.25}, "weight": 1.0},
        {"case": "opposite_overlap_low_rate", "factory": simulate_roompulse_opposite_overlap, "kwargs": {}, "weight": 0.5},
        {"case": "opposite_overlap_high_rate", "factory": simulate_roompulse_opposite_overlap, "kwargs": {"dt": 0.25}, "weight": 1.2},
    ]


def _prepare_cases(seeds: List[int]) -> List[Dict[str, Any]]:
    prepared: List[Dict[str, Any]] = []
    for seed in seeds:
        for item in _case_builders():
            factory: Callable[..., Dict[str, Any]] = item["factory"]
            spec = factory(seed=seed, **(item.get("kwargs") or {}))
            prepared.append({
                "seed": seed,
                "case": item["case"],
                "weight": float(item.get("weight", 1.0)),
                "spec": spec,
            })
    return prepared


def evaluate_operating_point(prepared_cases: List[Dict[str, Any]], min_direction_confidence: float, min_peak_depletion_cm: float, costs: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    weighted_costs: List[float] = []
    case_rows: Dict[str, List[Dict[str, Any]]] = {}
    totals = {
        "final_occupancy_error": 0.0,
        "wrong_direction_decisions": 0.0,
        "truth_miss_count": 0.0,
        "direction_abstention_count": 0.0,
        "false_crossing_count": 0.0,
        "final_count_mismatch_count": 0.0,
    }
    for item in prepared_cases:
        spec = copy.copy(item["spec"])
        overrides = dict(spec.get("engine_overrides") or {})
        overrides.update({
            "min_direction_confidence": min_direction_confidence,
            "min_peak_depletion_cm": min_peak_depletion_cm,
        })
        spec["engine_overrides"] = overrides
        outputs, events = run_engine(spec)
        metrics = evaluate_roompulse(spec, outputs, events)
        cost = operating_cost(metrics, costs)
        weighted = cost * float(item["weight"])
        weighted_costs.append(weighted)
        row = {"seed": item["seed"], "cost": round(cost, 4), "weighted_cost": round(weighted, 4), "metrics": metrics}
        case_rows.setdefault(item["case"], []).append(row)
        for key in totals:
            totals[key] += float(metrics.get(key) or 0.0) * float(item["weight"])
    case_summary: Dict[str, Any] = {}
    for case, rows in case_rows.items():
        case_summary[case] = {
            "cost_mean": round(statistics.fmean(row["cost"] for row in rows), 4),
            "cost_max": round(max(row["cost"] for row in rows), 4),
            "final_occupancy_error_mean": round(statistics.fmean(float(row["metrics"].get("final_occupancy_error") or 0.0) for row in rows), 4),
            "direction_abstention_mean": round(statistics.fmean(float(row["metrics"].get("direction_abstention_count") or 0.0) for row in rows), 4),
        }
    return {
        "min_direction_confidence": min_direction_confidence,
        "min_peak_depletion_cm": min_peak_depletion_cm,
        "weighted_cost": round(sum(weighted_costs), 4),
        "mean_case_cost": round(statistics.fmean(weighted_costs), 4),
        "case_summary": case_summary,
        "weighted_error_totals": {key: round(value, 4) for key, value in totals.items()},
    }


def run_policy_calibration(
    confidence_grid: Optional[List[float]] = None,
    peak_grid: Optional[List[float]] = None,
    seeds: Optional[List[int]] = None,
) -> Dict[str, Any]:
    confidence_grid = confidence_grid or [0.5, 0.55, 0.6, 0.65, 0.7, 0.75]
    peak_grid = peak_grid or [35.0, 45.0, 55.0]
    seeds = seeds or [8304, 8405]
    started = time.time()
    prepared = _prepare_cases(seeds)
    rows = [
        evaluate_operating_point(prepared, confidence, peak)
        for confidence in confidence_grid
        for peak in peak_grid
    ]
    rows.sort(key=lambda row: row["weighted_cost"])
    default_cfg = SCENARIO_DEFAULTS["roompulse_doorway"]
    default_coordinate = {
        "min_direction_confidence": float(default_cfg.get("min_direction_confidence", 0.55)),
        "min_peak_depletion_cm": float(default_cfg.get("min_peak_depletion_cm", 45.0)),
    }
    default_row = min(
        rows,
        key=lambda row: abs(row["min_direction_confidence"] - default_coordinate["min_direction_confidence"]) + abs(row["min_peak_depletion_cm"] - default_coordinate["min_peak_depletion_cm"]) / 100.0,
    )
    return {
        "schema_version": 1,
        "generated_at": round(time.time(), 3),
        "generator": "focusmate.policy_calibration",
        "warning": "Synthetic validation only. The selected operating point is a engineering prior, not field calibration; replace validation cases with labeled replay data before product claims.",
        "cost_matrix": DEFAULT_COST_MATRIX,
        "case_weights": {item["case"]: item["weight"] for item in _case_builders()},
        "seeds": seeds,
        "default_coordinate": default_coordinate,
        "default_weighted_cost": default_row["weighted_cost"],
        "best": rows[0],
        "pareto_rows": rows,
        "runtime_seconds": round(time.time() - started, 3),
    }


def write_policy_calibration(path: Path, seeds: Optional[List[int]] = None) -> Dict[str, Any]:
    result = run_policy_calibration(seeds=seeds)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return result


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Grid-search RoomPulse count-decision operating points under an explicit cost matrix")
    parser.add_argument("--output", default="web/data/policy_calibration.json")
    parser.add_argument("--seeds", default="8304,8405")
    args = parser.parse_args(argv)
    seeds = [int(part) for part in str(args.seeds).split(",") if part.strip()]
    result = write_policy_calibration(Path(args.output), seeds=seeds)
    best = result["best"]
    print(json.dumps({
        "best": {
            "min_direction_confidence": best["min_direction_confidence"],
            "min_peak_depletion_cm": best["min_peak_depletion_cm"],
            "weighted_cost": best["weighted_cost"],
        },
        "default_weighted_cost": result["default_weighted_cost"],
        "runtime_seconds": result["runtime_seconds"],
    }, ensure_ascii=False, sort_keys=True))
    print("wrote %s" % args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
