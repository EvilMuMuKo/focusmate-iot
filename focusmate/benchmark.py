# -*- coding: utf-8 -*-
"""Monte-Carlo style robustness benchmark for the three scenario engines.

The benchmark is still synthetic, but unlike the single deterministic fixture it
varies noise, dropout bursts, crossing speed, and baseline drift. Its purpose is
to expose brittle thresholds and failure modes before real-world data collection.
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .simulation import (
    evaluate_desk,
    evaluate_nightguard,
    evaluate_roompulse,
    run_engine,
    simulate_desk,
    simulate_desk_walkby,
    simulate_nightguard,
    simulate_nightguard_beam_miss,
    simulate_nightguard_walkby,
    simulate_roompulse,
    simulate_roompulse_opposite_overlap,
    simulate_roompulse_shallow_reversal,
    simulate_roompulse_tailgating,
)


def inject_dropout_bursts(spec: Dict[str, Any], period_seconds: float = 37.0, width_seconds: float = 2.5, phase_seconds: float = 11.0) -> Dict[str, Any]:
    """Return a copy with realistic contiguous echo-loss bursts."""
    stressed = copy.deepcopy(spec)
    for row in stressed["series"]:
        phase = (float(row["ts"]) - phase_seconds) % period_seconds
        if 0.0 <= phase <= width_seconds:
            row["distance"] = None
            row["raw_distance"] = None
    return stressed


def _simulate(scenario_id: str, seed: int, kwargs: Dict[str, Any], factory: Any = None) -> Dict[str, Any]:
    if factory is not None:
        return factory(seed=seed, **kwargs)
    if scenario_id == "desk_copilot":
        return simulate_desk(seed=seed, **kwargs)
    if scenario_id == "nightguard_backrest":
        return simulate_nightguard(seed=seed, **kwargs)
    if scenario_id == "roompulse_doorway":
        return simulate_roompulse(seed=seed, **kwargs)
    raise ValueError("unknown scenario: %s" % scenario_id)


def _evaluate(spec: Dict[str, Any], outputs: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> Dict[str, Any]:
    if spec["id"] == "desk_copilot":
        return evaluate_desk(spec, outputs, events)
    if spec["id"] == "nightguard_backrest":
        return evaluate_nightguard(spec, outputs, events)
    return evaluate_roompulse(spec, outputs, events)


def _case_specs() -> Dict[str, List[Dict[str, Any]]]:
    return {
        "desk_copilot": [
            {"case": "nominal", "kwargs": {}},
            {"case": "high_noise_outliers", "kwargs": {"noise_scale": 1.8, "outlier_scale": 2.0}},
            {"case": "dropout_bursts", "kwargs": {}, "dropout_bursts": True},
            {"case": "noise_plus_dropout_bursts", "kwargs": {"noise_scale": 1.6, "outlier_scale": 1.6}, "dropout_bursts": True},
            {"case": "brief_passerbys", "kwargs": {}, "factory": simulate_desk_walkby},
        ],
        "nightguard_backrest": [
            {"case": "nominal", "kwargs": {}},
            {"case": "high_noise_outliers", "kwargs": {"noise_scale": 1.8, "outlier_scale": 2.0}},
            {"case": "dropout_bursts", "kwargs": {}, "dropout_bursts": True},
            {"case": "noise_plus_dropout_bursts", "kwargs": {"noise_scale": 1.6, "outlier_scale": 1.6}, "dropout_bursts": True},
            {"case": "bedside_walkbys", "kwargs": {}, "factory": simulate_nightguard_walkby},
            {"case": "brief_beam_miss", "kwargs": {}, "factory": simulate_nightguard_beam_miss},
        ],
        "roompulse_doorway": [
            {"case": "nominal", "kwargs": {}},
            {"case": "high_noise_outliers", "kwargs": {"noise_scale": 1.8, "outlier_scale": 2.0}},
            {"case": "fast_crossing", "kwargs": {"crossing_speed": 1.6}},
            {"case": "fast_crossing_high_rate", "kwargs": {"crossing_speed": 1.6, "dt": 0.25}},
            {"case": "slow_crossing", "kwargs": {"crossing_speed": 0.65}},
            {"case": "baseline_drift", "kwargs": {"baseline_drift_cm": 8.0}},
            {"case": "dropout_bursts", "kwargs": {}, "dropout_bursts": True},
            {"case": "shallow_reversal", "kwargs": {}, "factory": simulate_roompulse_shallow_reversal},
            {"case": "shallow_reversal_high_rate", "kwargs": {"dt": 0.25}, "factory": simulate_roompulse_shallow_reversal},
            {"case": "tailgating_enter_pair", "kwargs": {}, "factory": simulate_roompulse_tailgating},
            {"case": "tailgating_enter_pair_high_rate", "kwargs": {"dt": 0.25}, "factory": simulate_roompulse_tailgating},
            {"case": "opposite_direction_overlap", "kwargs": {}, "factory": simulate_roompulse_opposite_overlap},
            {"case": "opposite_direction_overlap_high_rate", "kwargs": {"dt": 0.25}, "factory": simulate_roompulse_opposite_overlap},
        ],
    }


def _numeric_values(rows: Iterable[Dict[str, Any]], key: str) -> List[float]:
    values = []
    for row in rows:
        value = row.get(key)
        if isinstance(value, bool):
            values.append(1.0 if value else 0.0)
        elif isinstance(value, (int, float)):
            values.append(float(value))
    return values


def aggregate_runs(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    keys = sorted({key for row in rows for key in row["metrics"] if key != "frames"})
    aggregate: Dict[str, Any] = {"runs": len(rows)}
    for key in keys:
        values = _numeric_values((row["metrics"] for row in rows), key)
        if not values:
            continue
        aggregate[key] = {
            "mean": round(statistics.fmean(values), 4),
            "min": round(min(values), 4),
            "max": round(max(values), 4),
        }
        if len(values) >= 2:
            aggregate[key]["stdev"] = round(statistics.pstdev(values), 4)
    return aggregate


def run_benchmark(seeds: Optional[List[int]] = None) -> Dict[str, Any]:
    seeds = seeds or [101, 202, 303]
    started = time.time()
    scenarios: Dict[str, Any] = {}
    for scenario_id, cases in _case_specs().items():
        case_results: Dict[str, Any] = {}
        base_seed = {"desk_copilot": 7101, "nightguard_backrest": 9102, "roompulse_doorway": 8203}[scenario_id]
        for case in cases:
            rows: List[Dict[str, Any]] = []
            for offset, seed_suffix in enumerate(seeds):
                seed = base_seed + seed_suffix
                spec = _simulate(scenario_id, seed, case.get("kwargs") or {}, factory=case.get("factory"))
                if case.get("dropout_bursts"):
                    spec = inject_dropout_bursts(spec, phase_seconds=11.0 + offset * 3.0)
                outputs, events = run_engine(spec)
                metrics = _evaluate(spec, outputs, events)
                rows.append({"seed": seed, "metrics": metrics})
            case_results[case["case"]] = {
                "aggregate": aggregate_runs(rows),
                "runs": rows,
            }
        scenarios[scenario_id] = case_results
    return {
        "schema_version": 1,
        "generated_at": round(time.time(), 3),
        "generator": "focusmate.benchmark",
        "seeds": seeds,
        "warning": "Synthetic stress benchmark only; it is a regression/robustness screen, not real-world performance evidence.",
        "scenarios": scenarios,
        "runtime_seconds": round(time.time() - started, 3),
    }


def write_benchmark(path: Path, seeds: Optional[List[int]] = None) -> Dict[str, Any]:
    result = run_benchmark(seeds=seeds)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return result


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run synthetic scenario robustness benchmark")
    parser.add_argument("--output", default="web/data/stress_benchmark.json")
    parser.add_argument("--seeds", default="101,202,303", help="comma-separated seed offsets")
    args = parser.parse_args(argv)
    seeds = [int(part) for part in str(args.seeds).split(",") if part.strip()]
    result = write_benchmark(Path(args.output), seeds=seeds)
    for scenario_id, cases in result["scenarios"].items():
        print(scenario_id)
        for case_name, case in cases.items():
            aggregate = case["aggregate"]
            interesting = []
            for key in ("presence_accuracy", "bed_occupancy_accuracy", "direction_accuracy", "detected_crossing_count", "final_occupancy_error", "false_close_frames"):
                if key in aggregate:
                    interesting.append("%s=%s" % (key, aggregate[key]["mean"]))
            print("  %s: %s" % (case_name, ", ".join(interesting) or "metrics in JSON"))
    print("runtime_seconds: %.3f" % result["runtime_seconds"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
