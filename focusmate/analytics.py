# -*- coding: utf-8 -*-
"""Edge-side presence and desk-state inference.

Important boundary: the IMU measures the sensor board, not the human body.
Human presence/leaning is inferred only from ultrasonic distance time series.
The inference layer therefore filters ultrasound before emitting events; raw
measurements remain available in telemetry for auditability.
"""
from __future__ import annotations

import statistics
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Tuple


PRESENCE_CODES = {"unknown": 0, "present": 1, "away": 2, "uncertain": 3}
POSTURE_CODES = {"unknown": 0, "normal": 1, "too_close": 2, "mount_tilted": 3, "no_target": 4}


@dataclass
class AnalysisResult:
    presence_state: str
    presence_code: int
    posture_state: str
    posture_code: int
    focus_score: float
    distance_valid: bool
    filtered_distance: Optional[float]
    too_close: bool
    mount_tilted: bool
    sedentary_seconds: float
    movement_range_15s_cm: float
    reasons: List[str] = field(default_factory=list)
    events: List[Dict[str, Any]] = field(default_factory=list)

    def public_dict(self) -> Dict[str, Any]:
        return {
            "presence_state": self.presence_state,
            "presence_code": self.presence_code,
            "posture_state": self.posture_state,
            "posture_code": self.posture_code,
            "focus_score": round(self.focus_score, 1),
            "distance_valid": self.distance_valid,
            "filtered_distance": round(self.filtered_distance, 2) if self.filtered_distance is not None else None,
            "too_close": self.too_close,
            "mount_tilted": self.mount_tilted,
            "sedentary_seconds": round(self.sedentary_seconds, 1),
            "movement_range_15s_cm": round(self.movement_range_15s_cm, 2),
            "reasons": list(self.reasons),
        }


def _angle_delta_deg(current: float, baseline: float) -> float:
    """Smallest absolute angular difference, robust to +/-180 roll wrap."""
    return abs((float(current) - float(baseline) + 180.0) % 360.0 - 180.0)


class FocusAnalyzer:
    def __init__(self, thresholds: Optional[Dict[str, Any]] = None):
        t = thresholds or {}
        self.presence_max_cm = float(t.get("presence_max_cm", 90.0))
        self.away_min_cm = float(t.get("away_min_cm", 120.0))
        self.too_close_cm = float(t.get("too_close_cm", 35.0))
        self.mount_tilt_warn_deg = float(t.get("mount_tilt_warn_deg", 12.0))
        self.sedentary_minutes = float(t.get("sedentary_minutes", 45.0))
        self.absence_seconds = float(t.get("absence_seconds", 8.0))
        self.motion_range_cm = float(t.get("motion_range_cm", 1.2))
        self.too_close_hysteresis_cm = float(t.get("too_close_hysteresis_cm", 3.0))
        self.presence_confirm_seconds = float(t.get("presence_confirm_seconds", 1.6))
        self.warning_confirm_seconds = float(t.get("warning_confirm_seconds", 2.2))

        self.started_at = time.time()
        self.last_target_ts: Optional[float] = None
        self.last_motion_ts: Optional[float] = None
        self.raw_distance_window: Deque[Tuple[float, float]] = deque(maxlen=5)
        self.distance_window: Deque[Tuple[float, float]] = deque(maxlen=180)

        self.mount_baseline_roll: Optional[float] = None
        self.mount_baseline_pitch: Optional[float] = None

        self._presence_committed: Optional[str] = None
        self._presence_candidate: Optional[str] = None
        self._presence_candidate_since = 0.0
        self._too_close_committed: Optional[bool] = None
        self._too_close_candidate: Optional[bool] = None
        self._too_close_candidate_since = 0.0
        self._mount_committed: Optional[bool] = None
        self._mount_candidate: Optional[bool] = None
        self._mount_candidate_since = 0.0

    def update_thresholds(self, values: Dict[str, Any]) -> None:
        keys = (
            "presence_max_cm", "away_min_cm", "too_close_cm", "mount_tilt_warn_deg",
            "sedentary_minutes", "absence_seconds", "motion_range_cm",
            "too_close_hysteresis_cm", "presence_confirm_seconds", "warning_confirm_seconds",
        )
        for key in keys:
            if key in values:
                try:
                    setattr(self, key, float(values[key]))
                except Exception:
                    pass

    @staticmethod
    def _valid_distance(value: Any) -> bool:
        try:
            d = float(value)
        except Exception:
            return False
        return 1.0 <= d <= 450.0

    @staticmethod
    def _stable_value(candidate: Any, committed: Any, stored_candidate: Any, stored_since: float, now: float, confirm_seconds: float) -> Tuple[Any, bool, Any, float]:
        """Debounce a discrete value.

        First observation is accepted immediately to establish a baseline. Later
        changes must remain unchanged for `confirm_seconds` before becoming the
        committed value. Returns (committed, changed, candidate, candidate_since).
        """
        if committed is None:
            return candidate, True, None, 0.0
        if candidate == committed:
            return committed, False, None, 0.0
        if stored_candidate != candidate:
            return committed, False, candidate, now
        if now - stored_since >= confirm_seconds:
            return candidate, True, None, 0.0
        return committed, False, stored_candidate, stored_since

    def _filtered_distance(self, now: float) -> Optional[float]:
        recent = [d for ts, d in self.raw_distance_window if now - ts <= 5.0]
        if not recent:
            return None
        # Median of the last three valid echoes suppresses single-sample edge/multipath jumps.
        return float(statistics.median(recent[-3:]))

    def _movement_range(self, now: float, seconds: float) -> float:
        values = [d for ts, d in self.distance_window if now - ts <= seconds]
        if len(values) < 2:
            return 0.0
        return max(values) - min(values)

    def update(self, sample: Dict[str, Any]) -> AnalysisResult:
        now = float(sample.get("sample_ts") or time.time())
        raw_distance = sample.get("distance")
        raw_valid = self._valid_distance(raw_distance)
        events: List[Dict[str, Any]] = []
        reasons: List[str] = []

        if raw_valid:
            self.raw_distance_window.append((now, float(raw_distance)))
            self.last_target_ts = now
        while self.raw_distance_window and now - self.raw_distance_window[0][0] > 6.0:
            self.raw_distance_window.popleft()

        filtered_distance = self._filtered_distance(now)
        distance_valid = filtered_distance is not None
        if distance_valid and raw_valid:
            self.distance_window.append((now, float(filtered_distance)))
        while self.distance_window and now - self.distance_window[0][0] > 180:
            self.distance_window.popleft()

        # Presence candidate from filtered distance. A short ultrasonic dropout is
        # uncertain first, then away after absence_seconds; this avoids treating a
        # single NO_ECHO frame as a person leaving.
        if distance_valid and raw_valid:
            d = float(filtered_distance)
            if d <= self.presence_max_cm:
                presence_candidate = "present"
            elif d >= self.away_min_cm:
                presence_candidate = "away"
            else:
                presence_candidate = "uncertain"
                reasons.append("distance_between_presence_and_away_thresholds")
        else:
            if self.last_target_ts is None:
                presence_candidate = "unknown" if now - self.started_at < self.absence_seconds else "away"
            elif now - self.last_target_ts < self.absence_seconds:
                presence_candidate = "uncertain"
                reasons.append("temporarily_no_echo")
            else:
                presence_candidate = "away"
            if sample.get("distance_error"):
                reasons.append("distance_error:%s" % sample.get("distance_error"))

        presence, presence_changed, self._presence_candidate, self._presence_candidate_since = self._stable_value(
            presence_candidate,
            self._presence_committed,
            self._presence_candidate,
            self._presence_candidate_since,
            now,
            self.presence_confirm_seconds,
        )
        self._presence_committed = presence

        # Too-close candidate uses the committed state for hysteresis, then gets
        # time-confirmed. This prevents alert storms when a hand/body crosses the
        # acoustic edge and the echo alternates between near and far objects.
        if distance_valid and raw_valid and filtered_distance is not None:
            d = float(filtered_distance)
            if self._too_close_committed:
                close_candidate = not (d > self.too_close_cm + self.too_close_hysteresis_cm)
            else:
                close_candidate = d <= self.too_close_cm
        elif self._too_close_committed is not None:
            close_candidate = self._too_close_committed
        else:
            close_candidate = False
        too_close, close_changed, self._too_close_candidate, self._too_close_candidate_since = self._stable_value(
            close_candidate,
            self._too_close_committed,
            self._too_close_candidate,
            self._too_close_candidate_since,
            now,
            self.warning_confirm_seconds,
        )
        self._too_close_committed = too_close
        if too_close:
            reasons.append("distance_below_too_close_threshold")

        # Mount displacement is relative to the board orientation when the bridge
        # started. That supports vertical desktop mounting; absolute roll/pitch is
        # not assumed to be zero.
        mount_candidate = False
        try:
            roll = float(sample.get("roll"))
            pitch = float(sample.get("pitch"))
            if self.mount_baseline_roll is None or self.mount_baseline_pitch is None:
                self.mount_baseline_roll = roll
                self.mount_baseline_pitch = pitch
            roll_delta = _angle_delta_deg(roll, self.mount_baseline_roll)
            pitch_delta = _angle_delta_deg(pitch, self.mount_baseline_pitch)
            mount_candidate = max(roll_delta, pitch_delta) >= self.mount_tilt_warn_deg
        except Exception:
            mount_candidate = False
        mount_tilted, mount_changed, self._mount_candidate, self._mount_candidate_since = self._stable_value(
            mount_candidate,
            self._mount_committed,
            self._mount_candidate,
            self._mount_candidate_since,
            now,
            1.2,
        )
        self._mount_committed = mount_tilted
        if mount_tilted:
            reasons.append("sensor_board_tilted_relative_to_startup_baseline_not_body_tilt")

        movement_range_15 = self._movement_range(now, 15.0)
        if distance_valid and raw_valid and movement_range_15 >= self.motion_range_cm:
            self.last_motion_ts = now
        if self.last_motion_ts is None and distance_valid:
            self.last_motion_ts = now
        sedentary_seconds = 0.0
        if presence == "present" and self.last_motion_ts is not None:
            sedentary_seconds = max(0.0, now - self.last_motion_ts)
            if sedentary_seconds >= self.sedentary_minutes * 60.0:
                reasons.append("sedentary_threshold_exceeded")

        if presence == "away":
            score = 5.0
        elif presence in ("unknown", "uncertain"):
            score = 45.0
        else:
            score = 100.0
            if too_close:
                score -= 32.0
            sedentary_limit = max(60.0, self.sedentary_minutes * 60.0)
            score -= min(22.0, 22.0 * sedentary_seconds / sedentary_limit)
            if mount_tilted:
                score -= 6.0
        score = max(0.0, min(100.0, score))

        if too_close:
            posture = "too_close"
        elif not distance_valid:
            posture = "no_target"
        elif mount_tilted:
            posture = "mount_tilted"
        elif presence == "unknown":
            posture = "unknown"
        else:
            posture = "normal"

        if presence_changed and self._presence_committed is not None and self._presence_candidate is None:
            # Suppress the initial baseline creation event; emit only real transitions.
            if getattr(self, "_presence_baseline_done", False):
                events.append({
                    "method": "focus_state_change",
                    "params": {
                        "to_state": presence,
                        "distance": round(filtered_distance, 1) if filtered_distance is not None else -1,
                        "focus_score": round(score, 1),
                    },
                })
            self._presence_baseline_done = True

        if close_changed and getattr(self, "_close_baseline_done", False):
            events.append({
                "method": "distance_alarm",
                "params": {
                    "state": 1 if too_close else 0,
                    "distance": round(filtered_distance, 1) if filtered_distance is not None else -1,
                    "threshold": round(self.too_close_cm, 1),
                    "hysteresis": round(self.too_close_hysteresis_cm, 1),
                    "meaning": "desktop_too_close_or_leaning_forward_inference",
                },
            })
        if close_changed:
            self._close_baseline_done = True

        if mount_changed and getattr(self, "_mount_baseline_done", False):
            events.append({
                "method": "sensor_mount_warning",
                "params": {
                    "state": 1 if mount_tilted else 0,
                    "roll": sample.get("roll"),
                    "pitch": sample.get("pitch"),
                    "threshold_deg": self.mount_tilt_warn_deg,
                    "meaning": "imu_measures_sensor_board_displacement_not_human_body",
                },
            })
        if mount_changed:
            self._mount_baseline_done = True

        return AnalysisResult(
            presence_state=presence,
            presence_code=PRESENCE_CODES[presence],
            posture_state=posture,
            posture_code=POSTURE_CODES[posture],
            focus_score=score,
            distance_valid=distance_valid,
            filtered_distance=filtered_distance,
            too_close=too_close,
            mount_tilted=mount_tilted,
            sedentary_seconds=sedentary_seconds,
            movement_range_15s_cm=movement_range_15,
            reasons=reasons,
            events=events,
        )
