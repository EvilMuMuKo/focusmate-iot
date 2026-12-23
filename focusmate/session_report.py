# -*- coding: utf-8 -*-
"""Session-scale aggregation: turn the inference timeline into a period report.

Pure functions over plain rows so the logic is unit-testable without the
bridge. A timeline row is a compact dict:
  ts, state, focus, bout, seated (bool), anchor, dev, disturb (bool), raw
The report is descriptive statistics only — no hidden inference, every
number in the output can be traced back to the rows.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def _f(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def build_session_report(rows: List[Dict[str, Any]], events: Optional[List[Dict[str, Any]]] = None,
                         window_seconds: float = 3600.0, end_ts: Optional[float] = None,
                         sedentary_threshold_seconds: float = 1800.0) -> Dict[str, Any]:
    rows = [r for r in rows if _f(r.get("ts")) is not None]
    if not rows:
        return {"ok": False, "error": "NO_DATA", "message": "no timeline samples in window"}
    end_ts = float(end_ts if end_ts is not None else max(_f(r["ts"]) for r in rows))
    start_ts = end_ts - float(window_seconds)
    win = [r for r in rows if start_ts <= _f(r["ts"]) <= end_ts]
    if not win:
        return {"ok": False, "error": "NO_DATA_IN_WINDOW", "message": "window contains no samples"}
    win.sort(key=lambda r: _f(r["ts"]))

    actual_span = max(1.0, _f(win[-1]["ts"]) - _f(win[0]["ts"]))
    n = len(win)

    # ---- state histogram (time-weighted by uniform sampling assumption)
    state_counts: Dict[str, int] = {}
    for r in win:
        st = str(r.get("state") or "unknown")
        state_counts[st] = state_counts.get(st, 0) + 1
    state_ratio = {k: round(v / n, 4) for k, v in sorted(state_counts.items(), key=lambda kv: -kv[1])}

    # ---- occupancy episodes: contiguous runs of seated truthiness
    def seated_of(r: Dict[str, Any]) -> bool:
        return bool(r.get("seated")) or str(r.get("state")) in {"present", "active_focus", "disturbed"}

    episodes: List[Dict[str, float]] = []
    cur: Optional[Dict[str, float]] = None
    for r in win:
        ts = _f(r["ts"])
        if seated_of(r):
            if cur is None:
                cur = {"start": ts, "end": ts}
            else:
                cur["end"] = ts
        else:
            if cur is not None:
                episodes.append(cur)
                cur = None
    if cur is not None:
        episodes.append(cur)
    ep_durations = [max(1.0, e["end"] - e["start"]) for e in episodes]
    seated_ratio = round(sum(ep_durations) / actual_span, 4) if actual_span else 0.0

    away_rows = [r for r in win if str(r.get("state")) == "away"]
    away_ratio = round(len(away_rows) / n, 4)

    # ---- focus statistics
    focus_vals = [_f(r.get("focus")) for r in win]
    focus_vals = [v for v in focus_vals if v is not None]
    focus_stats = None
    longest_streak = 0.0
    if focus_vals:
        focus_stats = {
            "mean": round(sum(focus_vals) / len(focus_vals), 1),
            "min": round(min(focus_vals), 1),
            "max": round(max(focus_vals), 1),
            "end": round(focus_vals[-1], 1),
        }
        # longest continuous streak of focus >= 70 while seated
        streak_start: Optional[float] = None
        prev_ts: Optional[float] = None
        for r in win:
            ts = _f(r["ts"])
            good = seated_of(r) and (_f(r.get("focus")) or 0.0) >= 70.0
            if good:
                if streak_start is None:
                    streak_start = ts
                longest_streak = max(longest_streak, ts - streak_start)
            else:
                streak_start = None
            prev_ts = ts

    # ---- disturbance events: count transitions into disturbed state
    disturbances = 0
    prev_disturb = False
    disturbance_times: List[float] = []
    for r in win:
        d = bool(r.get("disturb")) or str(r.get("state")) == "disturbed"
        if d and not prev_disturb:
            disturbances += 1
            disturbance_times.append(round(_f(r["ts"]), 1))
        prev_disturb = d
    disturb_per_hour = round(disturbances / max(actual_span / 3600.0, 1e-6), 1)

    # ---- sedentary bouts from the bout clock: a bout is a maximal interval
    # where the bout value keeps increasing; resets mark bout boundaries.
    # In the real engine the bout clock reads 0 only under confirmed absence,
    # so a bout is simply a maximal contiguous run of positive bout values.
    bouts: List[Dict[str, float]] = []
    bout_start: Optional[float] = None
    bout_last_ts: Optional[float] = None
    max_bout_seen = 0.0
    for r in win:
        ts = _f(r["ts"])
        b = _f(r.get("bout")) or 0.0
        if b > 0.0:
            if bout_start is None:
                bout_start = ts
                max_bout_seen = 0.0
            max_bout_seen = max(max_bout_seen, b)
            bout_last_ts = ts
        else:
            if bout_start is not None and bout_last_ts is not None:
                bouts.append({"start": round(bout_start, 1), "end": round(bout_last_ts, 1),
                              "duration": round(bout_last_ts - bout_start, 1), "peak": round(max_bout_seen, 1)})
            bout_start = None
            bout_last_ts = None
            max_bout_seen = 0.0
    if bout_start is not None and bout_last_ts is not None:
        bouts.append({"start": round(bout_start, 1), "end": round(bout_last_ts, 1),
                      "duration": round(bout_last_ts - bout_start, 1), "peak": round(max_bout_seen, 1)})
    longest_bout = max((b["duration"] for b in bouts), default=0.0)
    over_threshold = sum(1 for b in bouts if b["duration"] >= sedentary_threshold_seconds)

    # ---- data quality: gaps > 5s
    gaps = 0
    for a, b in zip(win, win[1:]):
        if _f(b["ts"]) - _f(a["ts"]) > 5.0:
            gaps += 1
    expected_samples = actual_span * 1.0  # timeline is decimated to ~1 Hz by design
    coverage = round(min(1.0, n / max(expected_samples, 1.0)), 3)

    # ---- downsampled focus curve for charting (~60 points)
    curve = []
    step = max(1, n // 60)
    for r in win[::step]:
        fv = _f(r.get("focus"))
        curve.append({"ts": round(_f(r["ts"]), 1), "focus": round(fv, 1) if fv is not None else None,
                      "state": str(r.get("state") or "unknown")})

    anchor_vals = [_f(r.get("anchor")) for r in win if _f(r.get("anchor")) is not None]
    report = {
        "ok": True,
        "window": {"start": round(start_ts, 1), "end": round(end_ts, 1), "requested_seconds": round(float(window_seconds), 1), "actual_span_seconds": round(actual_span, 1)},
        "samples": n,
        "coverage": coverage,
        "gap_count": gaps,
        "state_ratio": state_ratio,
        "occupancy": {
            "seated_ratio": seated_ratio,
            "away_ratio": away_ratio,
            "episodes": len(episodes),
            "longest_episode_seconds": round(max(ep_durations), 1) if ep_durations else 0.0,
        },
        "focus": focus_stats,
        "longest_focus_streak_seconds": round(longest_streak, 1),
        "disturbances": {"count": disturbances, "per_hour": disturb_per_hour, "times": disturbance_times[:40]},
        "sedentary": {
            "bouts": bouts[-20:],
            "bout_count": len(bouts),
            "longest_bout_seconds": round(longest_bout, 1),
            "over_threshold_count": over_threshold,
            "threshold_seconds": sedentary_threshold_seconds,
        },
        "anchor_cm": round(anchor_vals[-1], 2) if anchor_vals else None,
        "focus_curve": curve,
    }
    return report
