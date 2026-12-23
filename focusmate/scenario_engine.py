# -*- coding: utf-8 -*-
"""Scenario-specific inference engines built on the shared DSP layer.

The engines are deliberately explicit about uncertainty. They do not claim body-pose
measurement from a single ultrasonic echo; they infer occupancy, range behavior,
motion intensity, doorway events, and attachment attitude as separate layers.
"""
from __future__ import annotations

import math
import statistics
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

from .dsp import BayesianRunLengthDetector, CuSumChangeDetector, RobustDistanceTracker, finite_float, window_metrics


SCENARIO_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "desk_copilot": {
        "presence_max_cm": 90.0,
        "away_min_cm": 120.0,
        "too_close_cm": 35.0,
        "close_hysteresis_cm": 4.0,
        "close_confirm_seconds": 1.5,
        "presence_response_seconds": 2.0,
        "presence_confirm_seconds": 4.0,
        "away_confirm_seconds": 3.0,
        "sedentary_seconds": 45.0,  # short demo default; production default is 45 minutes
        "sedentary_range_cm": 2.0,
        "active_rms_cm": 0.65,
        "mount_warn_deg": 10.0,
        # Mount-geometry awareness. "front": sensor faces the occupant, small
        # absolute range means leaning into the desk. "rear": sensor sits behind
        # the chair back, so the seated range is short by construction and
        # postural strain appears as a sustained positive deviation from the
        # adaptively learned seated baseline, not as an absolute threshold.
        "mount_mode": "front",
        # --- desktop anchored-occupancy model (mount_mode=desktop) ---
        # seated band half-width floor; the effective band also scales with
        # the calibration noise estimate (median absolute deviation)
        "desk_band_min_cm": 7.0,
        "desk_band_mad_scale": 3.5,
        # away evidence: readings sustained beyond band_upper*far_factor or
        # invalid/echo-less frames, accumulating continuously
        "desk_far_factor": 1.45,
        # away evidence requires distance beyond anchor by at least this
        # absolute margin — in desktop geometry the resting torso echoes at
        # +20cm over the typing position and must never count as absence;
        # true absence reads as ceiling/far-wall/no-echo far beyond this
        "desk_far_margin_min_cm": 45.0,
        "desk_seated_confirm_seconds": 4.0,
        "desk_away_confirm_seconds": 10.0,
        "desk_uncertain_valid_ratio": 0.3,
        # continuous focus integrator: charges during stable seated work,
        # discharged by disturbance events and sustained disturbance
        "focus_charge_per_s": 1.6,
        "focus_disturb_drop": 4.0,
        "focus_disturb_discharge_per_s": 2.2,
        "focus_away_decay_per_s": 1.5,
        "focus_spike_innovation_cm": 9.0,
        "seat_baseline_time_constant_seconds": 75.0,
        "seat_baseline_max_jump_cm": 25.0,
        "strain_min_deviation_cm": 11.0,
        "strain_relative_deviation": 0.32,
        "strain_confirm_seconds": 6.0,
        "strain_release_seconds": 2.0,
    },
    "nightguard_backrest": {
        "empty_distance_cm": 165.0,
        "lying_distance_cm": 116.0,
        "situp_distance_cm": 84.0,
        "empty_margin_cm": 9.0,
        "situp_margin_cm": 11.0,
        "moving_rms_cm": 0.9,
        "moving_trimmed_rms_cm": 0.42,
        "measurement_noise_cm": 0.5,
        "restlessness_noise_floor_ratio": 0.48,
        "restlessness_full_scale_cm": 1.55,
        "moving_range_cm": 5.0,
        "exit_window_seconds": 10.0,
        "bed_entry_confirm_seconds": 10.0,
        "exit_confirm_seconds": 2.0,
        "uncertain_valid_ratio": 0.35,
        "mount_warn_deg": 10.0,
    },
    "roompulse_doorway": {
        "baseline_distance_cm": 210.0,
        "baseline_adaptation": 0.006,
        "trigger_depletion_cm": 28.0,
        "end_depletion_cm": 12.0,
        "end_hold_seconds": 0.8,
        "min_event_seconds": 0.9,
        "max_event_seconds": 8.0,
        "vacancy_setback_seconds": 180.0,
        "beam_tilted_inside": True,
        "min_direction_confidence": 0.55,
        "min_peak_depletion_cm": 45.0,
        "overlap_policy": "abstain",
        "overlap_peak_prominence_cm": 8.0,
        "overlap_peak_separation_seconds": 1.0,
    },
}


def _merge_defaults(profile: str, overrides: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cfg = dict(SCENARIO_DEFAULTS[profile])
    if overrides:
        cfg.update(overrides)
    return cfg


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _linear_slope(rows: List[Tuple[float, float]]) -> float:
    if len(rows) < 2:
        return 0.0
    t0 = rows[0][0]
    xs = [ts - t0 for ts, _v in rows]
    ys = [v for _ts, v in rows]
    xm = statistics.fmean(xs)
    ym = statistics.fmean(ys)
    denom = sum((x - xm) ** 2 for x in xs)
    if denom <= 1e-9:
        return 0.0
    return sum((x - xm) * (y - ym) for x, y in zip(xs, ys)) / denom


def _pearson(xs: List[float], ys: List[float]) -> float:
    if len(xs) < 3 or len(xs) != len(ys):
        return 0.0
    xm = statistics.fmean(xs)
    ym = statistics.fmean(ys)
    num = sum((x - xm) * (y - ym) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - xm) ** 2 for x in xs) * sum((y - ym) ** 2 for y in ys))
    return num / den if den > 1e-12 else 0.0


def _triangle_template(u: float, attack: float) -> float:
    if u <= 0.0 or u >= 1.0:
        return 0.0
    if u < attack:
        return u / max(1e-6, attack)
    return max(0.0, 1.0 - (u - attack) / max(1e-6, 1.0 - attack))


def estimate_depletion_peak_count(rows: List[Tuple[float, float]], baseline_distance: float, min_prominence_cm: float = 8.0, separation_seconds: float = 0.7) -> Dict[str, Any]:
    """Estimate significant depletion-peak multiplicity from raw microshape rows.

    This is not a people-counting oracle. It only detects peak–valley–peak evidence
    that a single nearest-reflector waveform is unlikely to represent one isolated
    crossing. The caller should treat multiplicity as an overlap/uncertainty flag,
    not as proof that all peaks moved in the same direction.
    """
    clean: List[Tuple[float, float]] = []
    for ts, distance in rows:
        value = finite_float(distance)
        if value is not None:
            clean.append((float(ts), float(baseline_distance) - value))
    if len(clean) < 5:
        return {"peak_count": 1, "peak_valley_dip_cm": 0.0, "secondary_peak_ratio": 0.0, "peaks": []}
    raw_values = [value for _ts, value in clean]
    # Multiplicity evidence should use the least-processed waveform that still
    # suppresses impulse noise. A 3-point median preserves sub-second human-scale
    # peak separation at 250 ms sampling while removing single-frame ultrasonic
    # speckle that would otherwise look like a phantom extra person.
    spacings = [b[0] - a[0] for a, b in zip(clean, clean[1:])]
    median_spacing = float(statistics.median(spacings)) if spacings else 1.0
    if median_spacing <= 0.3:
        values = []
        for idx in range(len(raw_values)):
            window = raw_values[max(0, idx - 1):min(len(raw_values), idx + 2)]
            values.append(float(statistics.median(window)))
    else:
        # At 500 ms sampling a 3-point median spans a full second and can erase
        # the very valley that evidences tailgating. Keep the raw microshape and
        # rely on peak-separation/prominence gates instead.
        values = list(raw_values)
    peak_value = max(values)
    if peak_value < 20.0:
        return {"peak_count": 1, "peak_valley_dip_cm": 0.0, "secondary_peak_ratio": 0.0, "peaks": []}
    candidates: List[Tuple[float, float, int]] = []
    for idx in range(1, len(values) - 1):
        if values[idx] >= values[idx - 1] and values[idx] >= values[idx + 1] and values[idx] >= 0.55 * peak_value:
            candidates.append((clean[idx][0], values[idx], idx))
    merged: List[Tuple[float, float, int]] = []
    for candidate in candidates:
        if merged and candidate[0] - merged[-1][0] < separation_seconds:
            if candidate[1] > merged[-1][1]:
                merged[-1] = candidate
        else:
            merged.append(candidate)
    extra_peaks = 0
    max_dip = 0.0
    secondary_ratio = 0.0
    for first, second in zip(merged, merged[1:]):
        left_idx = first[2]
        right_idx = second[2]
        valley = min(values[left_idx:right_idx + 1])
        dip = min(first[1], second[1]) - valley
        max_dip = max(max_dip, dip)
        secondary_ratio = max(secondary_ratio, min(first[1], second[1]) / max(1e-6, max(first[1], second[1])))
        if dip >= min_prominence_cm:
            extra_peaks += 1
    return {
        "peak_count": max(1, min(3, 1 + extra_peaks)),
        "peak_valley_dip_cm": round(max_dip, 3),
        "secondary_peak_ratio": round(secondary_ratio, 3),
        "peaks": [{"ts": round(ts, 3), "depletion_cm": round(value, 3)} for ts, value, _idx in merged],
    }


class ScenarioEngine:
    """Stateful edge inference for one ultrasonic+IMU node."""

    def __init__(self, profile: str = "desk_copilot", overrides: Optional[Dict[str, Any]] = None, expected_dt: float = 1.0):
        if profile not in SCENARIO_DEFAULTS:
            raise ValueError("unknown scenario profile: %s" % profile)
        self.profile = profile
        self.user_overrides = dict(overrides or {})
        self.cfg = _merge_defaults(profile, overrides)
        self.expected_dt = max(0.1, float(expected_dt))
        self.tracker = RobustDistanceTracker()
        self.cpd = BayesianRunLengthDetector(hazard=0.012, mu0=1.2, beta0=0.02)
        self.cusum = CuSumChangeDetector(drift_allowance=0.015, threshold=0.11, adaptation=0.025)
        self.filtered_rows: Deque[Tuple[float, float]] = deque(maxlen=600)
        self.events: List[Dict[str, Any]] = []
        self.last_ts: Optional[float] = None
        self.last_cp = {"cp_probability": 0.0, "map_run_length": 0.0, "expected_run_length": 0.0, "run_length_entropy": 0.0}
        self.last_cusum = {"alarm": False, "statistic": 0.0, "mean": 0.0}
        self.mount_baseline: Optional[Tuple[float, float]] = None
        self.mount_delta_deg = 0.0

        # Desk state
        self.presence_belief = 0.5
        self.presence_confirmed = False
        self.presence_candidate_seconds = 0.0
        self.away_candidate_seconds = 0.0
        self.close_seconds = 0.0
        self.close_active = False
        self.sedentary_seconds = 0.0
        self.seat_baseline_cm: Optional[float] = None
        self.posture_deviation_cm: Optional[float] = None
        self.strain_seconds = 0.0
        self.strain_release_timer = 0.0
        self.strain_active = False
        # anchored-occupancy model state (desktop)
        self.anchor_center_cm: Optional[float] = None
        self.anchor_halfwidth_cm: float = 8.0
        self.anchor_source: str = ""
        self.seated_evidence_seconds = 0.0
        self.away_evidence_seconds = 0.0
        self.seated_confirmed = False
        self.seated_bout_seconds = 0.0
        self.focus_level = 50.0
        self.disturbance_active = False
        self.disturbance_seconds = 0.0

        # NightGuard state
        self.last_occupied_ts: Optional[float] = None
        self.bed_occupancy_confirmed = False
        self.occupied_candidate_seconds = 0.0
        self.empty_candidate_seconds = 0.0
        self.backrest_baseline_pitch: Optional[float] = None
        self.out_of_bed_latch = False
        self.measurement_noise_cm = float(self.cfg.get("measurement_noise_cm", 0.5))

        # RoomPulse state
        self.baseline_distance = float(self.cfg.get("baseline_distance_cm", 210.0)) if profile == "roompulse_doorway" else 0.0
        self.crossing_active = False
        self.crossing_start = 0.0
        self.crossing_rows: List[Tuple[float, float]] = []
        self.crossing_raw_rows: List[Tuple[float, float]] = []
        self.crossing_below_since: Optional[float] = None
        self.enter_count = 0
        self.exit_count = 0
        self.occupancy_count = 0
        self.occupancy_confidence = 0.5
        self.count_mismatch_count = 0
        self.doorway_blocked = False
        self.last_count_update_ts: Optional[float] = None
        self.vacancy_since: Optional[float] = None
        self.completed_crossings: List[Dict[str, Any]] = []
        self.shape_rows: Deque[Tuple[float, float]] = deque(maxlen=120)
        self.raw_shape_rows: Deque[Tuple[float, float]] = deque(maxlen=120)

        self.state = "initializing"
        self.state_since: Optional[float] = None

    def _set_state(self, ts: float, state: str, reason: str, extra: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        if self.state_since is None:
            self.state_since = ts
        if state == self.state:
            return None
        previous = self.state
        self.state = state
        self.state_since = ts
        event = {
            "type": "scenario_state_change",
            "scenario": self.profile,
            "state": state,
            "previous": previous,
            "reason": reason,
            "ts": round(ts, 3),
        }
        if extra:
            event.update(extra)
        self.events.append(event)
        return event

    def _state_age(self, ts: float) -> float:
        return max(0.0, ts - (self.state_since if self.state_since is not None else ts))

    def _base_update(self, sample: Dict[str, Any]) -> Dict[str, Any]:
        sample_ts = finite_float(sample.get("sample_ts"))
        ts = sample_ts if sample_ts is not None else time.time()
        track = self.tracker.update(ts, sample.get("distance"))
        dt = max(0.05, min(3.0, ts - self.last_ts)) if self.last_ts is not None else self.expected_dt
        self.last_ts = ts
        if track.distance is not None:
            self.filtered_rows.append((ts, track.distance))
            scaled = track.distance / 100.0
            self.last_cp = self.cpd.update(scaled)
            self.last_cusum = self.cusum.update(scaled)

        roll = finite_float(sample.get("roll"))
        pitch = finite_float(sample.get("pitch"))
        if roll is not None and pitch is not None:
            if self.mount_baseline is None:
                self.mount_baseline = (roll, pitch)
            self.mount_delta_deg = math.sqrt((roll - self.mount_baseline[0]) ** 2 + (pitch - self.mount_baseline[1]) ** 2)

        base = track.public_dict()
        now = ts
        base.update({
            "ts": round(ts, 3),
            "dt": round(dt, 3),
            "raw_distance": finite_float(sample.get("distance")),
            "cp_probability": round(float(self.last_cp.get("cp_probability", 0.0)), 4),
            "map_run_length": round(float(self.last_cp.get("map_run_length", 0.0)), 2),
            "cusum_alarm": bool(self.last_cusum.get("alarm", False)),
            "cusum_statistic": round(float(self.last_cusum.get("statistic", 0.0)), 4),
            "features_5s": window_metrics(self.filtered_rows, now, 5.0, self.expected_dt),
            "features_10s": window_metrics(self.filtered_rows, now, 10.0, self.expected_dt),
            "features_15s": window_metrics(self.filtered_rows, now, 15.0, self.expected_dt),
            "mount_delta_deg": round(self.mount_delta_deg, 3),
            "roll": round(roll, 3) if roll is not None else None,
            "pitch": round(pitch, 3) if pitch is not None else None,
        })
        return base

    def apply_calibration(self, calibration: Any) -> None:
        """Apply empty-scene distance and attachment-attitude calibration.

        Ratio scaling is a first-run geometric prior, not a replacement for human
        validation. It makes the default thresholds move coherently across desk,
        bed, and doorway installations with different empty-scene distances.
        """
        empty = float(getattr(calibration, "empty_distance_cm"))
        roll = float(getattr(calibration, "roll_deg", 0.0))
        pitch = float(getattr(calibration, "pitch_deg", 0.0))
        self.mount_baseline = (roll, pitch)
        self.measurement_noise_cm = max(0.15, float(getattr(calibration, "distance_noise_cm", self.measurement_noise_cm)))
        seated_center = getattr(calibration, "seated_center_cm", None)
        if seated_center is not None and self.profile == "desk_copilot":
            self.anchor_center_cm = float(seated_center)
            spread = float(getattr(calibration, "seated_spread_cm", None) or 2.0)
            self.anchor_halfwidth_cm = max(float(self.cfg.get("desk_band_min_cm", 7.0)), float(self.cfg.get("desk_band_mad_scale", 3.5)) * spread)
            self.anchor_source = "calibration"
        if self.profile == "desk_copilot":
            if "presence_max_cm" not in self.user_overrides:
                self.cfg["presence_max_cm"] = max(35.0, empty * 0.60)
            if "away_min_cm" not in self.user_overrides:
                self.cfg["away_min_cm"] = max(float(self.cfg["presence_max_cm"]) + 10.0, empty * 0.80)
            if "too_close_cm" not in self.user_overrides:
                self.cfg["too_close_cm"] = max(15.0, empty * 0.23)
        elif self.profile == "nightguard_backrest":
            if "empty_distance_cm" not in self.user_overrides:
                self.cfg["empty_distance_cm"] = empty
            if "lying_distance_cm" not in self.user_overrides:
                self.cfg["lying_distance_cm"] = empty * 0.70
            if "situp_distance_cm" not in self.user_overrides:
                self.cfg["situp_distance_cm"] = empty * 0.51
        elif self.profile == "roompulse_doorway":
            if "baseline_distance_cm" not in self.user_overrides:
                self.cfg["baseline_distance_cm"] = empty
            self.baseline_distance = empty

    def reset_occupancy(self, count: int = 0) -> None:
        """Operator-reset the signed doorway counter after a known mismatch.

        This is intentionally explicit user sovereignty, not an automatic drift
        correction pretending that the sensor can observe the room interior.
        """
        self.occupancy_count = max(0, int(count))
        self.enter_count = int(self.occupancy_count)
        self.exit_count = 0
        self.count_mismatch_count = 0
        self.occupancy_confidence = 0.62
        self.vacancy_since = None

    def update(self, sample: Dict[str, Any]) -> Dict[str, Any]:
        self.events = []
        base = self._base_update(sample)
        if self.profile == "desk_copilot":
            result = self._update_desk(base)
        elif self.profile == "nightguard_backrest":
            result = self._update_nightguard(base)
        else:
            result = self._update_roompulse(base)
        result.update(base)
        result["scenario"] = self.profile
        result["state_age_seconds"] = round(self._state_age(float(base["ts"])), 2)
        result["events"] = list(self.events)
        return result

    # ------------------------------------------------------------------ desk
    def _update_desk(self, base: Dict[str, Any]) -> Dict[str, Any]:
        ts = float(base["ts"])
        dt = float(base["dt"])
        distance = base.get("distance")
        cfg = self.cfg
        if str(cfg.get("mount_mode") or "front") == "desktop":
            return self._update_desk_anchored(base)
        if distance is not None:
            # Logistic range evidence. This is a calibrated proxy, not a body-pose posterior.
            evidence = _sigmoid((float(cfg["presence_max_cm"]) - float(distance)) / 8.0)
            if float(distance) >= float(cfg["away_min_cm"]):
                evidence = min(evidence, 0.08)
            alpha = _clamp(dt / max(0.1, float(cfg["presence_response_seconds"])), 0.03, 0.8)
            self.presence_belief += alpha * (evidence - self.presence_belief)
        else:
            self.presence_belief += 0.03 * (0.5 - self.presence_belief)

        # Presence itself is duration-aware, not just an exponentially smoothed
        # range value. A passer-by can create a strong but brief depletion; only a
        # sustained candidate may enter the occupied state machine. Leaving also
        # requires dwell evidence so one specular dropout does not erase presence.
        presence_confirm = float(cfg["presence_confirm_seconds"])
        if self.presence_belief >= 0.52:
            # This is a contiguous-evidence timer, not a lifetime integral. Cap it
            # just above the confirmation threshold so a long occupied episode does
            # not take minutes to decay after the person leaves.
            self.presence_candidate_seconds = min(presence_confirm + 1.0, self.presence_candidate_seconds + dt)
            self.away_candidate_seconds = 0.0
        elif self.presence_belief <= 0.28:
            self.away_candidate_seconds += dt
            self.presence_candidate_seconds = max(0.0, self.presence_candidate_seconds - dt * 2.5)
        else:
            self.presence_candidate_seconds = max(0.0, self.presence_candidate_seconds - dt * 0.8)
            self.away_candidate_seconds = max(0.0, self.away_candidate_seconds - dt * 0.5)
        if self.presence_candidate_seconds >= presence_confirm:
            self.presence_confirmed = True
        if self.away_candidate_seconds >= float(cfg["away_confirm_seconds"]):
            self.presence_confirmed = False

        mount_mode = str(cfg.get("mount_mode") or "front")

        # Adaptive seated baseline: while occupancy is confirmed, fold stable
        # in-range readings into a slow robust estimate of the person's neutral
        # seated distance. Readings jumping further than the max jump are
        # treated as occluders/passers-by and do not drag the baseline.
        baseline_tau = max(20.0, float(cfg["seat_baseline_time_constant_seconds"]))
        neutral_band = float(cfg["strain_min_deviation_cm"]) * 0.5
        if self.presence_confirmed and distance is not None:
            if self.seat_baseline_cm is None:
                self.seat_baseline_cm = float(distance)
            elif abs(float(distance) - self.seat_baseline_cm) <= min(float(cfg["seat_baseline_max_jump_cm"]), neutral_band) and not self.strain_active:
                # The baseline tracks only the neutral seated posture. Leaning
                # episodes must not contaminate the reference they are measured
                # against, or strain detection would erode itself.
                alpha = _clamp(dt / baseline_tau, 0.002, 0.2)
                self.seat_baseline_cm += alpha * (float(distance) - self.seat_baseline_cm)
        if not self.presence_confirmed:
            # Baseline belongs to a seated episode; long absence resets it so a
            # different sitter or chair position re-learns quickly.
            if self.away_candidate_seconds >= float(cfg["away_confirm_seconds"]):
                self.seat_baseline_cm = None
        if distance is not None and self.seat_baseline_cm is not None:
            self.posture_deviation_cm = float(distance) - self.seat_baseline_cm
        else:
            self.posture_deviation_cm = None

        close_candidate = False
        close_confirmed = False
        strain_candidate = False
        if mount_mode == "desktop":
            # Desktop upward-facing placement beside the keyboard: the echo
            # is the hand/forearm while typing (short range) or the torso at
            # rest (longer range). Hunching over the desk brings the chest or
            # face into the beam — a sustained NEGATIVE deviation from the
            # personal baseline. Positive deviations are benign (hands away)
            # and never raise strain in this geometry.
            if self.posture_deviation_cm is not None and self.seat_baseline_cm:
                threshold = max(float(cfg["strain_min_deviation_cm"]), float(cfg["strain_relative_deviation"]) * self.seat_baseline_cm)
                if self.strain_active:
                    strain_candidate = self.posture_deviation_cm < -threshold * 0.6
                else:
                    strain_candidate = self.posture_deviation_cm < -threshold
            if strain_candidate:
                self.strain_seconds += dt
                self.strain_release_timer = 0.0
            else:
                self.strain_seconds = max(0.0, self.strain_seconds - dt * 1.5)
                self.strain_release_timer += dt
            if not self.strain_active and self.strain_seconds >= float(cfg["strain_confirm_seconds"]):
                self.strain_active = True
            elif self.strain_active and not strain_candidate and self.strain_release_timer >= float(cfg["strain_release_seconds"]):
                self.strain_active = False
                self.strain_seconds = 0.0
        elif mount_mode == "rear":
            # Rear-mount: strain is a sustained positive deviation from the
            # personal seated baseline (leaning forward, away from the chair
            # back). Momentary reaches do not count; hysteresis on release.
            if self.posture_deviation_cm is not None and self.seat_baseline_cm:
                threshold = max(float(cfg["strain_min_deviation_cm"]), float(cfg["strain_relative_deviation"]) * self.seat_baseline_cm)
                if self.strain_active:
                    strain_candidate = self.posture_deviation_cm > threshold * 0.6
                else:
                    strain_candidate = self.posture_deviation_cm > threshold
            if strain_candidate:
                self.strain_seconds += dt
                self.strain_release_timer = 0.0
            else:
                self.strain_seconds = max(0.0, self.strain_seconds - dt * 1.5)
                self.strain_release_timer += dt
            if not self.strain_active and self.strain_seconds >= float(cfg["strain_confirm_seconds"]):
                self.strain_active = True
            elif self.strain_active and not strain_candidate and self.strain_release_timer >= float(cfg["strain_release_seconds"]):
                self.strain_active = False
                self.strain_seconds = 0.0
        else:
            if distance is not None:
                threshold = float(cfg["too_close_cm"]) + (float(cfg["close_hysteresis_cm"]) if self.close_active else 0.0)
                close_candidate = float(distance) <= threshold
            if close_candidate:
                self.close_seconds += dt
            else:
                self.close_seconds = 0.0
            close_confirmed = self.close_seconds >= float(cfg["close_confirm_seconds"]) or (self.close_active and close_candidate)
            self.close_active = close_confirmed

        f15 = base["features_15s"]
        f10 = base["features_10s"]
        occupied = self.presence_confirmed
        # Sedentary accumulation depends only on occupancy and movement
        # variability. Posture episodes (close or strain) must not gate it:
        # a person can be simultaneously sedentary and badly positioned, and
        # rear-mounted deployments are permanently inside the legacy close
        # threshold, which previously froze the timer at zero forever.
        low_motion = f15["valid_ratio"] > 0.45 and f15["range"] <= float(cfg["sedentary_range_cm"])
        if occupied and low_motion:
            self.sedentary_seconds += dt
        elif not occupied or f15["range"] > float(cfg["sedentary_range_cm"]) * 1.8:
            self.sedentary_seconds = max(0.0, self.sedentary_seconds - dt * 2.0)

        active_motion = f10["rms_delta"] >= float(cfg["active_rms_cm"]) or f10["range"] >= 4.0
        mount_warning = self.mount_delta_deg >= float(cfg["mount_warn_deg"])

        if mount_warning:
            next_state = "mount_check"
            reason = "attachment attitude changed beyond configured tolerance"
        elif float(base["valid_ratio_10s"]) < 0.35:
            next_state = "uncertain"
            reason = "valid echo ratio too low for trustworthy desk-state inference"
        elif not self.presence_confirmed and self.presence_candidate_seconds > 0.35:
            next_state = "uncertain"
            reason = "presence candidate has not sustained long enough to confirm occupancy"
        elif self.presence_belief < 0.30 and not self.presence_confirmed:
            next_state = "away"
            reason = "range evidence inconsistent with a seated occupant"
        elif self.presence_confirmed and self.presence_belief < 0.30:
            next_state = "uncertain"
            reason = "presence is fading but away dwell has not confirmed departure"
        elif close_confirmed:
            next_state = "too_close"
            reason = "confirmed close-range episode with hysteresis"
        elif self.strain_active:
            next_state = "posture_strain"
            reason = "sustained forward deviation from personal seated baseline"
        elif self.sedentary_seconds >= float(cfg["sedentary_seconds"]):
            next_state = "sedentary"
            reason = "low movement variability sustained beyond duration threshold"
        elif occupied and active_motion:
            next_state = "active_focus"
            reason = "occupied with normal micro-movement"
        elif occupied:
            next_state = "present"
            reason = "occupied with stable range evidence"
        else:
            next_state = "uncertain"
            reason = "insufficient range evidence"
        event = self._set_state(ts, next_state, reason)

        confidence = _clamp(abs(self.presence_belief - 0.5) * 1.8 + 0.1, 0.15, 0.97)
        if next_state in {"too_close", "posture_strain", "sedentary", "mount_check"}:
            confidence = _clamp(confidence + 0.12, 0.0, 0.98)
        if base["valid_ratio_10s"] < 0.45:
            confidence *= 0.55

        if next_state == "away":
            focus_score = 18.0
        elif next_state == "mount_check":
            focus_score = 35.0
        elif next_state == "too_close":
            focus_score = 58.0
        elif next_state == "posture_strain":
            excess = min(1.0, self.strain_seconds / 30.0)
            focus_score = 66.0 - 10.0 * excess
        elif next_state == "sedentary":
            excess = min(1.0, max(0.0, (self.sedentary_seconds - float(cfg["sedentary_seconds"])) / max(1.0, float(cfg["sedentary_seconds"]))))
            focus_score = 72.0 - 24.0 * excess
        elif next_state == "active_focus":
            focus_score = 88.0
        elif next_state == "present":
            focus_score = 94.0
        else:
            focus_score = 48.0
        focus_score *= _clamp(0.72 + confidence * 0.28, 0.72, 1.0)

        intervention = "none"
        if next_state == "too_close":
            intervention = "gentle_distance_nudge"
        elif next_state == "posture_strain":
            intervention = "posture_reset_nudge"
        elif next_state == "sedentary":
            intervention = "micro_break_prompt"
        elif next_state == "mount_check":
            intervention = "mount_self_check"

        return {
            "state": next_state,
            "state_label": {
                "away": "离开", "present": "在座", "active_focus": "活跃专注", "too_close": "距离过近",
                "posture_strain": "坐姿前倾", "sedentary": "久坐", "mount_check": "安装自检", "uncertain": "不确定", "initializing": "初始化",
            }.get(next_state, next_state),
            "confidence": round(confidence, 3),
            "score": round(focus_score, 1),
            "focus_score": round(focus_score, 1),
            "presence_belief": round(self.presence_belief, 3),
            "presence_confirmed": bool(self.presence_confirmed),
            "presence_candidate_seconds": round(self.presence_candidate_seconds, 2),
            "away_candidate_seconds": round(self.away_candidate_seconds, 2),
            "close_seconds": round(self.close_seconds, 2),
            "mount_mode": mount_mode,
            "seat_baseline_cm": round(self.seat_baseline_cm, 2) if self.seat_baseline_cm is not None else None,
            "posture_deviation_cm": round(self.posture_deviation_cm, 2) if self.posture_deviation_cm is not None else None,
            "strain_seconds": round(self.strain_seconds, 2),
            "strain_active": bool(self.strain_active),
            "sedentary_seconds": round(self.sedentary_seconds, 1),
            "risk_score": round(100.0 - focus_score, 1),
            "intervention": intervention,
            "event": event,
        }

    # --------------------------------------------- desktop anchored occupancy
    def _update_desk_anchored(self, base: Dict[str, Any]) -> Dict[str, Any]:
        """Anchored-occupancy model for desktop upward-facing placement.

        Design, following dual-threshold counting occupancy literature and
        sitting-bout sedentary research:
        - one calibrated (or bootstrapped) seated anchor with a noise-scaled
          band; everything inside the band is continuously seated
        - away evidence accumulates ONLY from far readings or sustained invalid
          echo — near-side excursions mean something physical is close, which
          is never evidence of absence
        - a wide mid-zone between band edge and far threshold acts as designed
          redundancy: state never flips on transient readings
        - focus is a continuous integrator, not a state lookup: it charges
          during stable seated work and takes discrete hits on disturbance
          events (innovation spikes), decaying gently while disturbed/away
        - sedentary time is the sitting-bout length, per bout-based research:
          any continuous seated occupancy accumulates it, confirmed absence
          resets it
        """
        ts = float(base["ts"])
        dt = float(base["dt"])
        distance = base.get("distance")
        cfg = self.cfg

        # anchor bootstrap: before any calibration, seed the anchor only from
        # a STABLE window of readings — anchoring on a single first frame can
        # capture a transient empty scene and poison every later judgment.
        if self.anchor_center_cm is None:
            raw = base.get("raw_distance")
            win = getattr(self, "_boot_window", None)
            if win is None:
                win = self._boot_window = []
            if raw is not None:
                win.append((ts, float(raw)))
            # count-based window, rate-agnostic: last 12 samples spanning at
            # least 4 seconds of real time
            self._boot_window = win = win[-12:]
            span = (win[-1][0] - win[0][0]) if len(win) > 1 else 0.0
            if len(win) >= 8 and span >= 4.0:
                vals = sorted(v for (_t, v) in win)
                med = vals[len(vals) // 2]
                mad = sorted(abs(v - med) for v in vals)[len(vals) // 2]
                # MAD is the right stability statistic: oscillation around the
                # modal working position does not inflate it, unlike spread.
                if mad <= 8.0:
                    self.anchor_center_cm = med
                    self.anchor_halfwidth_cm = max(float(cfg["desk_band_min_cm"]), float(cfg["desk_band_mad_scale"]) * max(mad, 1.0), 4.0 * self.measurement_noise_cm + 3.0)
                    self.anchor_source = "bootstrap"
                    self._boot_window = []
            if self.anchor_center_cm is None:
                # still waiting for a stable scene: honest uncertainty
                event = self._set_state(ts, "uncertain", "waiting for a stable scene to bootstrap the seated anchor")
                return {
                    "state": "uncertain", "state_label": "不确定", "confidence": 0.3,
                    "score": round(self.focus_level, 1), "focus_score": round(self.focus_level, 1),
                    "presence_belief": 0.2, "presence_confirmed": False,
                    "presence_candidate_seconds": 0.0, "away_candidate_seconds": 0.0, "close_seconds": 0.0,
                    "mount_mode": "desktop", "anchor_center_cm": None, "anchor_halfwidth_cm": None,
                    "anchor_source": None, "seat_baseline_cm": None, "posture_deviation_cm": None,
                    "disturbance_active": False, "strain_seconds": 0.0, "strain_active": False,
                    "sedentary_seconds": round(self.seated_bout_seconds, 1), "sedentary_alert": False,
                    "risk_score": round(100.0 - self.focus_level, 1), "intervention": "none", "event": event,
                }

        center = self.anchor_center_cm
        halfwidth = self.anchor_halfwidth_cm
        dev = (float(distance) - center) if (distance is not None and center is not None) else None
        if dev is not None:
            self.posture_deviation_cm = dev
            if self.seat_baseline_cm is None:
                self.seat_baseline_cm = center
            else:
                self.seat_baseline_cm = center
        else:
            self.posture_deviation_cm = None

        far_threshold = center + max(halfwidth * float(cfg["desk_far_factor"]), float(cfg["desk_far_margin_min_cm"])) if center is not None else 1e9

        # evidence classification
        in_band = dev is not None and abs(dev) <= halfwidth
        far_reading = distance is not None and float(distance) > far_threshold
        invalid = distance is None
        near_outlier = dev is not None and dev < -halfwidth  # something very close: occlusion/hunch, never absence

        seated_confirm = float(cfg["desk_seated_confirm_seconds"])
        away_confirm = float(cfg["desk_away_confirm_seconds"])

        if in_band:
            self.seated_evidence_seconds = min(seated_confirm + 2.0, self.seated_evidence_seconds + dt)
            self.away_evidence_seconds = max(0.0, self.away_evidence_seconds - dt * 2.5)
        elif near_outlier:
            # something physically close — hand, hunched chest, object. It is
            # real occupancy evidence (weaker: ambiguous who/what) and never
            # absence evidence.
            self.seated_evidence_seconds = min(seated_confirm + 2.0, self.seated_evidence_seconds + dt * 0.7)
            self.away_evidence_seconds = max(0.0, self.away_evidence_seconds - dt * 1.0)
        elif far_reading:
            self.away_evidence_seconds = min(away_confirm + 2.0, self.away_evidence_seconds + dt)
            self.seated_evidence_seconds = max(0.0, self.seated_evidence_seconds - dt * 1.2)
        elif invalid:
            # invalid echo is weak away evidence at half rate — in desktop
            # geometry it can mean an extremely close hand or an empty beam
            self.away_evidence_seconds = min(away_confirm + 2.0, self.away_evidence_seconds + dt * 0.5)
            self.seated_evidence_seconds = max(0.0, self.seated_evidence_seconds - dt * 0.4)
        else:
            # mid-zone redundancy: hold both clocks, slow decay only
            self.seated_evidence_seconds = max(0.0, self.seated_evidence_seconds - dt * 0.3)
            self.away_evidence_seconds = max(0.0, self.away_evidence_seconds - dt * 0.3)

        if not self.seated_confirmed and self.seated_evidence_seconds >= seated_confirm:
            self.seated_confirmed = True
        if self.seated_confirmed and self.away_evidence_seconds >= away_confirm:
            self.seated_confirmed = False
        # from cold start away can also be established, but slowly
        away_confirmed = self.away_evidence_seconds >= away_confirm

        # sitting bout: continuous seated occupancy accumulates; confirmed
        # absence resets. Movement inside the bout does not reset it — that is
        # exactly what bout-based sedentary research measures.
        if self.seated_confirmed:
            self.seated_bout_seconds += dt
        elif away_confirmed:
            self.seated_bout_seconds = 0.0
        self.sedentary_seconds = self.seated_bout_seconds

        # disturbance model: discrete events, not sustained positions. The
        # event channel is deliberately independent of the smoothing tracker —
        # raw frame-to-frame jumps catch occlusions and slaps that the Kalman
        # gate correctly rejects from the state estimate. Resting sustained
        # in the mid-zone is a neutral valid working posture, never drained.
        raw_now = base.get("raw_distance")
        raw_prev = getattr(self, "_prev_raw_distance", None)
        raw_delta = abs(raw_now - raw_prev) if (raw_now is not None and raw_prev is not None) else 0.0
        self._prev_raw_distance = raw_now
        spike = raw_delta >= float(cfg["focus_spike_innovation_cm"])
        was_in_band = getattr(self, "_prev_in_band", None)
        band_crossing = was_in_band is not None and was_in_band != in_band and dev is not None
        self._prev_in_band = in_band if dev is not None else was_in_band
        event_hit = spike or (band_crossing and self.seated_confirmed)
        if event_hit:
            self.disturbance_seconds = min(2.5, self.disturbance_seconds + 1.2)
        else:
            self.disturbance_seconds = max(0.0, self.disturbance_seconds - dt * 1.2)
        self.disturbance_active = self.disturbance_seconds > 0.5

        # focus integrator: charges only during stable in-band seated work,
        # holds in neutral mid-zone, takes discrete hits on disturbance
        # events, decays gently while away is confirmed
        if self.seated_confirmed and in_band and not self.disturbance_active:
            self.focus_level += float(cfg["focus_charge_per_s"]) * dt
        if event_hit and self.seated_confirmed:
            self.focus_level -= float(cfg["focus_disturb_drop"])
        if self.disturbance_active:
            self.focus_level -= float(cfg["focus_disturb_discharge_per_s"]) * dt * 0.5
        if away_confirmed:
            self.focus_level -= float(cfg["focus_away_decay_per_s"]) * dt
        self.focus_level = _clamp(self.focus_level, 5.0, 97.0)
        focus_score = self.focus_level

        # state selection
        valid_ratio = float(base["valid_ratio_10s"])
        mount_warning = self.mount_delta_deg >= float(cfg["mount_warn_deg"])
        f10 = base["features_10s"]
        active_motion = f10["rms_delta"] >= float(cfg["active_rms_cm"]) or f10["range"] >= 4.0

        if mount_warning:
            next_state = "mount_check"
            reason = "attachment attitude changed beyond configured tolerance"
        elif valid_ratio < float(cfg["desk_uncertain_valid_ratio"]) and not away_confirmed:
            next_state = "uncertain"
            reason = "valid echo ratio too low for trustworthy occupancy inference"
        elif away_confirmed and not self.seated_confirmed:
            next_state = "away"
            reason = "sustained far or absent echo beyond redundancy dwell"
        elif not self.seated_confirmed:
            next_state = "uncertain"
            reason = "occupancy evidence still accumulating within redundancy window"
        elif self.disturbance_active:
            next_state = "disturbed"
            reason = "disturbance events inside a seated bout"
        elif active_motion:
            next_state = "active_focus"
            reason = "seated in-band with active micro-movement"
        else:
            next_state = "present"
            reason = "seated in-band, stable"

        event = self._set_state(ts, next_state, reason)

        confidence = 0.55
        if next_state in {"present", "active_focus"}:
            confidence = _clamp(0.6 + min(0.3, self.seated_evidence_seconds * 0.05), 0.0, 0.95)
        elif next_state == "away":
            confidence = _clamp(0.55 + min(0.35, self.away_evidence_seconds * 0.03), 0.0, 0.95)
        elif next_state == "disturbed":
            confidence = 0.5
        if valid_ratio < 0.45:
            confidence *= 0.7

        presence_like = self.seated_confirmed or next_state in {"present", "active_focus", "disturbed"}
        self.presence_confirmed = self.seated_confirmed
        self.presence_belief = 0.85 if self.seated_confirmed else max(0.1, 0.5 - self.away_evidence_seconds * 0.05)

        intervention = "none"
        if next_state == "sedentary":
            intervention = "micro_break_prompt"
        elif next_state == "mount_check":
            intervention = "mount_self_check"
        if self.seated_bout_seconds >= float(cfg["sedentary_seconds"]) and next_state in {"present", "active_focus", "disturbed"}:
            intervention = "micro_break_prompt"

        sedentary_alert = self.seated_bout_seconds >= float(cfg["sedentary_seconds"])
        return {
            "state": next_state,
            "state_label": {
                "away": "离开", "present": "在座", "active_focus": "活跃专注", "disturbed": "扰动",
                "mount_check": "安装自检", "uncertain": "不确定", "initializing": "初始化",
            }.get(next_state, next_state),
            "confidence": round(confidence, 3),
            "score": round(focus_score, 1),
            "focus_score": round(focus_score, 1),
            "presence_belief": round(self.presence_belief, 3),
            "presence_confirmed": bool(self.seated_confirmed),
            "presence_candidate_seconds": round(self.seated_evidence_seconds, 2),
            "away_candidate_seconds": round(self.away_evidence_seconds, 2),
            "close_seconds": 0.0,
            "mount_mode": "desktop",
            "anchor_center_cm": round(center, 2) if center is not None else None,
            "anchor_halfwidth_cm": round(halfwidth, 2),
            "anchor_source": self.anchor_source,
            "seat_baseline_cm": round(center, 2) if center is not None else None,
            "posture_deviation_cm": round(dev, 2) if dev is not None else None,
            "disturbance_active": bool(self.disturbance_active),
            "strain_seconds": 0.0,
            "strain_active": False,
            "sedentary_seconds": round(self.seated_bout_seconds, 1),
            "sedentary_alert": bool(sedentary_alert),
            "risk_score": round(100.0 - focus_score, 1),
            "intervention": intervention,
            "event": event,
        }

    # --------------------------------------------------------------- nightguard
    def _update_nightguard(self, base: Dict[str, Any]) -> Dict[str, Any]:
        ts = float(base["ts"])
        dt = float(base["dt"])
        distance = base.get("distance")
        cfg = self.cfg
        f5 = base["features_5s"]
        f10 = base["features_10s"]
        f15 = base["features_15s"]
        valid_ratio = float(base["valid_ratio_10s"])
        noise_floor = min(0.8, float(cfg.get("restlessness_noise_floor_ratio", 0.48)) * float(self.measurement_noise_cm))
        moving_threshold = float(cfg.get("moving_trimmed_rms_cm", 0.42)) + 0.30 * noise_floor
        moving = f5.get("trimmed_rms_delta", 0.0) >= moving_threshold

        if distance is not None:
            empty_threshold = float(cfg["empty_distance_cm"]) - float(cfg["empty_margin_cm"])
            situp_threshold = float(cfg["situp_distance_cm"]) + float(cfg["situp_margin_cm"])
            near_empty = float(distance) >= empty_threshold
            near_situp = float(distance) <= situp_threshold
        else:
            near_empty = False
            near_situp = False

        currently_occupied = distance is not None and not near_empty
        bed_entry_confirm = float(cfg["bed_entry_confirm_seconds"])
        if currently_occupied:
            self.last_occupied_ts = ts
            self.occupied_candidate_seconds = min(bed_entry_confirm + 1.0, self.occupied_candidate_seconds + dt)
            self.empty_candidate_seconds = 0.0
            if self.occupied_candidate_seconds >= bed_entry_confirm:
                if not self.bed_occupancy_confirmed:
                    self.bed_occupancy_confirmed = True
                self.out_of_bed_latch = False
        elif near_empty:
            self.empty_candidate_seconds += dt
            # Dropouts/specular misses should erode, not instantly erase, occupancy evidence.
            self.occupied_candidate_seconds = max(0.0, self.occupied_candidate_seconds - dt * 0.5)
            if self.empty_candidate_seconds >= float(cfg["exit_window_seconds"]):
                self.bed_occupancy_confirmed = False
        else:
            self.occupied_candidate_seconds = max(0.0, self.occupied_candidate_seconds - dt * 0.25)
            self.empty_candidate_seconds = max(0.0, self.empty_candidate_seconds - dt)

        if valid_ratio < float(cfg["uncertain_valid_ratio"]):
            next_state = "uncertain"
            reason = "valid echo ratio too low for bed-state inference"
        elif near_empty:
            recently_occupied = (
                self.bed_occupancy_confirmed
                and self.last_occupied_ts is not None
                and (ts - self.last_occupied_ts) <= float(cfg["exit_window_seconds"])
            )
            if (recently_occupied or self.out_of_bed_latch) and self.empty_candidate_seconds >= float(cfg["exit_confirm_seconds"]):
                next_state = "out_of_bed"
                self.out_of_bed_latch = True
                reason = "bed remains empty after confirmed occupancy" if self.out_of_bed_latch else "confirmed occupied echo collapsed to empty-bed baseline"
            elif recently_occupied or self.out_of_bed_latch:
                next_state = "uncertain"
                reason = "empty-bed echo has not persisted long enough to confirm exit"
            else:
                next_state = "empty_bed"
                reason = "range matches empty-bed baseline"
        elif not self.bed_occupancy_confirmed:
            next_state = "uncertain"
            reason = "bed occupancy candidate has not sustained long enough to confirm presence"
        elif near_situp:
            next_state = "sit_up"
            reason = "target moved toward ceiling-mounted sensor consistent with sitting up"
        elif abs(float(f5.get("slope", 0.0))) >= 0.45 and float(base["cp_probability"]) >= 0.025:
            next_state = "occupied_transition"
            reason = "dominant range trend indicates enter/sit/exit transition rather than oscillatory movement"
        elif moving:
            next_state = "occupied_moving"
            reason = "elevated detrended oscillation power"
        else:
            next_state = "occupied_quiet"
            reason = "stable occupied range"
        event = self._set_state(ts, next_state, reason)

        movement_power = float(f10["movement_power"])
        full_scale = max(noise_floor + 0.25, float(cfg.get("restlessness_full_scale_cm", 1.55)))
        oscillatory_activity = _clamp(((float(f5.get("trimmed_rms_delta", 0.0)) - noise_floor) / max(0.1, full_scale - noise_floor)) * 100.0, 0.0, 100.0)
        if next_state in {"occupied_quiet", "occupied_moving"}:
            restlessness = oscillatory_activity
        else:
            # During enter/sit/exit transitions residual range motion is dominated by
            # the level change itself. It is transition evidence, not restlessness.
            # A confirmed sit-up is also not sleep restlessness; retain the same
            # residual as postural instability/agitation evidence for risk scoring,
            # but do not semantically mix it into the restlessness index.
            restlessness = 0.0
        postural_activity = oscillatory_activity if next_state == "sit_up" else 0.0
        state_age = self._state_age(ts)
        exit_risk = 0.0
        if next_state == "sit_up":
            exit_risk = 45.0 + min(35.0, state_age * 3.0) + min(20.0, postural_activity * 0.2)
        elif next_state == "occupied_moving":
            exit_risk = 22.0 + restlessness * 0.35 + float(base["cp_probability"]) * 20.0
        elif next_state == "out_of_bed":
            exit_risk = 88.0
        elif next_state == "occupied_quiet":
            exit_risk = 8.0 + restlessness * 0.1
        elif next_state == "empty_bed":
            exit_risk = 5.0
        else:
            exit_risk = 30.0
        exit_risk = _clamp(exit_risk, 0.0, 100.0)

        pitch = finite_float((base or {}).get("pitch"))
        # _base_update intentionally does not copy attitude into output; derive it in update caller when available.
        # Backrest delta is therefore calculated in _update_common_attitude below.
        distance_to_lying = abs(float(distance) - float(cfg["lying_distance_cm"])) if distance is not None else 30.0
        confidence = _clamp(0.92 - distance_to_lying / 90.0, 0.28, 0.94)
        if valid_ratio < 0.6:
            confidence *= 0.72
        if next_state in {"sit_up", "out_of_bed"} and float(base["cp_probability"]) > 0.12:
            confidence = min(0.97, confidence + 0.08)

        pitch = finite_float(base.get("pitch"))
        if pitch is not None and self.backrest_baseline_pitch is None and ts <= 10.0:
            self.backrest_baseline_pitch = pitch
        backrest_angle = (pitch - self.backrest_baseline_pitch) if pitch is not None and self.backrest_baseline_pitch is not None else None

        intervention = "none"
        if next_state == "sit_up" and state_age >= 3.0:
            intervention = "watchful_waiting"
        if next_state == "out_of_bed":
            intervention = "caregiver_check_suggested"
        elif next_state == "occupied_moving" and restlessness >= 55.0:
            intervention = "restlessness_trend_flag"

        return {
            "state": next_state,
            "state_label": {
                "empty_bed": "空床", "occupied_quiet": "在床·安静", "occupied_moving": "在床·活动",
                "sit_up": "坐起", "occupied_transition": "在床·转移", "out_of_bed": "离床", "uncertain": "不确定", "initializing": "初始化",
            }.get(next_state, next_state),
            "confidence": round(confidence, 3),
            "score": round(100.0 - exit_risk, 1),
            "safety_score": round(100.0 - exit_risk, 1),
            "risk_score": round(exit_risk, 1),
            "bed_occupancy_confirmed": bool(self.bed_occupancy_confirmed),
            "occupied_candidate_seconds": round(self.occupied_candidate_seconds, 2),
            "empty_candidate_seconds": round(self.empty_candidate_seconds, 2),
            "restlessness_index": round(restlessness, 1),
            "postural_activity_index": round(postural_activity, 1),
            "movement_power": round(movement_power, 3),
            "residual_rms": round(float(f5.get("residual_rms", 0.0)), 3),
            "trimmed_rms_delta": round(float(f5.get("trimmed_rms_delta", 0.0)), 3),
            "restlessness_noise_floor_cm": round(noise_floor, 3),
            "backrest_angle_deg": round(backrest_angle, 2) if backrest_angle is not None else None,
            "intervention": intervention,
            "event": event,
        }

    # --------------------------------------------------------------- roompulse
    def _update_roompulse(self, base: Dict[str, Any]) -> Dict[str, Any]:
        ts = float(base["ts"])
        cfg = self.cfg
        distance = base.get("distance")
        valid_distance = distance is not None and bool(base.get("valid"))
        shape_distance = base.get("median_distance") if valid_distance else None
        if shape_distance is None and valid_distance:
            shape_distance = distance
        if shape_distance is not None:
            self.shape_rows.append((ts, float(shape_distance)))
        raw_shape_distance = base.get("raw_distance") if valid_distance else None
        if raw_shape_distance is not None:
            self.raw_shape_rows.append((ts, float(raw_shape_distance)))
        trigger = float(cfg["trigger_depletion_cm"])
        end_threshold = float(cfg["end_depletion_cm"])
        event = None
        crossing_event: Optional[Dict[str, Any]] = None

        if valid_distance:
            d = float(distance)
            depletion = self.baseline_distance - d
            if not self.crossing_active and depletion < trigger * 0.45:
                adapt = float(cfg["baseline_adaptation"])
                self.baseline_distance = (1.0 - adapt) * self.baseline_distance + adapt * d

            if not self.crossing_active and depletion >= trigger:
                self.crossing_active = True
                self.crossing_start = ts
                pretrigger = [(row_ts, row_d) for row_ts, row_d in list(self.shape_rows) if 0.0 <= ts - row_ts <= 2.0]
                raw_pretrigger = [(row_ts, row_d) for row_ts, row_d in list(self.raw_shape_rows) if 0.0 <= ts - row_ts <= 2.0]
                shape_now = float(shape_distance) if shape_distance is not None else d
                raw_now = float(raw_shape_distance) if raw_shape_distance is not None else d
                self.crossing_rows = list(pretrigger)
                if not self.crossing_rows or self.crossing_rows[-1][0] != ts:
                    self.crossing_rows.append((ts, shape_now))
                self.crossing_raw_rows = list(raw_pretrigger)
                if not self.crossing_raw_rows or self.crossing_raw_rows[-1][0] != ts:
                    self.crossing_raw_rows.append((ts, raw_now))
                self.crossing_below_since = None
            elif self.crossing_active:
                self.crossing_rows.append((ts, float(shape_distance) if shape_distance is not None else d))
                if raw_shape_distance is not None:
                    self.crossing_raw_rows.append((ts, float(raw_shape_distance)))
                if depletion <= end_threshold:
                    if self.crossing_below_since is None:
                        self.crossing_below_since = ts
                    if ts - self.crossing_below_since >= float(cfg["end_hold_seconds"]):
                        crossing_event = self._complete_crossing(ts, "depletion_end")
                else:
                    self.crossing_below_since = None
                if self.crossing_active and ts - self.crossing_start >= float(cfg["max_event_seconds"]):
                    crossing_event = self._complete_crossing(ts, "max_duration")
        elif self.crossing_active and ts - self.crossing_start >= float(cfg["max_event_seconds"]):
            crossing_event = self._complete_crossing(ts, "validity_timeout")

        if crossing_event:
            event = crossing_event

        vacancy_seconds = 0.0
        if self.occupancy_count <= 0:
            if self.vacancy_since is None:
                self.vacancy_since = ts
            vacancy_seconds = ts - self.vacancy_since
        else:
            self.vacancy_since = None

        mount_warning = self.mount_delta_deg >= float(cfg.get("mount_warn_deg", 10.0))
        if float(base["valid_ratio_10s"]) < 0.25:
            next_state = "uncertain"
            reason = "valid echo ratio too low for trustworthy occupancy inference"
        elif mount_warning:
            next_state = "mount_check"
            reason = "doorway sensor attachment attitude changed beyond tolerance"
        elif self.doorway_blocked:
            next_state = "doorway_blocked"
            reason = "sustained flat depletion indicates doorway obstruction or someone dwelling in the beam"
        elif self.crossing_active:
            next_state = "crossing"
            reason = "range depletion exceeds doorway trigger"
        elif self.occupancy_count > 0:
            next_state = "occupied"
            reason = "signed doorway count indicates occupied room"
        elif vacancy_seconds < float(cfg["vacancy_setback_seconds"]):
            next_state = "vacant_grace"
            reason = "room empty but within energy setback delay"
        else:
            next_state = "vacant_setback"
            reason = "vacancy duration exceeds energy setback delay"
        transition = self._set_state(ts, next_state, reason)
        if event is None:
            event = transition

        if self.occupancy_count > 0:
            energy_mode = "comfort_active"
        elif vacancy_seconds >= float(cfg["vacancy_setback_seconds"]):
            energy_mode = "deep_setback"
        else:
            energy_mode = "grace_hold"

        confidence = self.occupancy_confidence
        if self.crossing_active:
            confidence = min(0.95, confidence + 0.08)
        if base["valid_ratio_10s"] < 0.45:
            confidence *= 0.65
        if next_state == "mount_check":
            confidence *= 0.55
        score = _clamp(100.0 * confidence, 0.0, 100.0)
        control_evidence_ok = (
            energy_mode == "deep_setback"
            and not self.crossing_active
            and next_state not in {"uncertain", "mount_check", "doorway_blocked"}
            and self.count_mismatch_count == 0
            and self.occupancy_confidence >= 0.5
            and float(base["valid_ratio_10s"]) >= 0.45
        )

        return {
            "state": next_state,
            "state_label": {
                "crossing": "门口穿越", "occupied": "房间占用", "vacant_grace": "空置宽限",
                "vacant_setback": "节能 setback", "doorway_blocked": "门口遮挡/停留", "mount_check": "安装自检", "uncertain": "不确定", "initializing": "初始化",
            }.get(next_state, next_state),
            "confidence": round(_clamp(confidence, 0.05, 0.98), 3),
            "score": round(score, 1),
            "risk_score": round(100.0 - score, 1),
            "baseline_distance": round(self.baseline_distance, 2),
            "depletion_cm": round(self.baseline_distance - float(distance), 2) if distance is not None else None,
            "enter_count": self.enter_count,
            "exit_count": self.exit_count,
            "occupancy_count": self.occupancy_count,
            "occupancy_confidence": round(self.occupancy_confidence, 3),
            "count_mismatch_count": self.count_mismatch_count,
            "occupancy_count_trusted": self.count_mismatch_count == 0,
            "vacancy_seconds": round(vacancy_seconds, 1),
            "energy_mode": energy_mode,
            "crossing_active": self.crossing_active,
            "doorway_blocked": self.doorway_blocked,
            "intervention": "energy_control_recommendation" if control_evidence_ok else "none",
            "event": event,
        }

    def _complete_crossing(self, ts: float, termination: str) -> Optional[Dict[str, Any]]:
        rows = list(self.crossing_rows)
        raw_rows = list(self.crossing_raw_rows)
        self.crossing_active = False
        self.crossing_below_since = None
        self.crossing_raw_rows = []
        # Trim pre-trigger baseline and end-hold samples before estimating shape
        # features; otherwise the hold timer artificially moves the peak earlier.
        active_indices = [idx for idx, (_ts, value) in enumerate(rows) if self.baseline_distance - value >= max(8.0, float(self.cfg["end_depletion_cm"]) * 0.8)]
        if active_indices:
            start_idx = max(0, active_indices[0] - 1)
            end_idx = min(len(rows), active_indices[-1] + 2)
            rows = rows[start_idx:end_idx]
        duration = rows[-1][0] - rows[0][0] if len(rows) >= 2 else 0.0
        if len(rows) < 4 or duration < float(self.cfg["min_event_seconds"]):
            return None

        values = [v for _ts, v in rows]
        midpoint = len(rows) // 2
        entry_slope = abs(_linear_slope(rows[:max(2, midpoint)]))
        exit_slope = abs(_linear_slope(rows[max(1, midpoint):]))
        denom = max(1e-6, entry_slope + exit_slope)
        slope_asymmetry = (entry_slope - exit_slope) / denom
        min_row = min(rows, key=lambda row: row[1])
        peak_position = (min_row[0] - rows[0][0]) / max(1e-6, duration)
        peak_asymmetry = _clamp((0.55 - peak_position) / 0.55, -1.0, 1.0)

        # Geometry-specific waveform template matching. For an inward-tilted beam,
        # entering produces a fast attack / slow release in depletion space, while
        # exiting produces the reverse. Pearson correlation is scale invariant and
        # more robust than threshold-crossing slopes under median-filter lag.
        depletion_rows = [(row_ts, self.baseline_distance - value) for row_ts, value in rows]
        depletion_values = [value for _ts, value in depletion_rows]
        peak_depletion_wave = max(depletion_values)
        waveform_span = max(depletion_values) - min(depletion_values) if depletion_values else 0.0
        peak_index = depletion_values.index(peak_depletion_wave) if depletion_values else 0
        before_peak = depletion_values[:peak_index + 1] or depletion_values
        after_peak = depletion_values[peak_index:] or depletion_values
        peak_floor = max(1e-6, peak_depletion_wave)
        rise_ratio = _clamp((peak_depletion_wave - min(before_peak)) / peak_floor, 0.0, 1.0)
        release_ratio = _clamp((peak_depletion_wave - min(after_peak)) / peak_floor, 0.0, 1.0)
        # A traversal pulse must both enter and leave the beam. A step into a
        # statically obstructed beam has a rising edge but no release; removing
        # that obstruction has release but no rise. Neither is crossing evidence.
        pulse_completeness = math.sqrt(max(0.0, rise_ratio) * max(0.0, release_ratio))
        span_quality = _clamp(waveform_span / max(8.0, peak_depletion_wave * 0.35), 0.0, 1.0)
        shape_quality = _clamp(0.78 * pulse_completeness + 0.22 * span_quality, 0.0, 1.0)
        significant = [idx for idx, (_ts, value) in enumerate(depletion_rows) if value >= peak_depletion_wave * 0.08]
        template_margin = 0.0
        corr_enter = 0.0
        corr_exit = 0.0
        if len(significant) >= 4:
            t0 = depletion_rows[significant[0]][0]
            t1 = depletion_rows[significant[-1]][0]
            span = max(1e-6, t1 - t0)
            observed: List[float] = []
            enter_template: List[float] = []
            exit_template: List[float] = []
            for row_ts, value in depletion_rows[significant[0]:significant[-1] + 1]:
                u = (row_ts - t0) / span
                observed.append(value)
                enter_template.append(_triangle_template(u, 0.30))
                exit_template.append(_triangle_template(u, 0.70))
            corr_enter = _pearson(observed, enter_template)
            corr_exit = _pearson(observed, exit_template)
            template_margin = corr_enter - corr_exit
        if shape_quality < 0.25:
            # A flat depletion segment is static obstruction/standing-in-beam
            # evidence, not a traversing pulse. Tie-breaks such as "first equal
            # minimum" otherwise manufacture a false enter direction.
            slope_asymmetry = 0.0
            peak_asymmetry = 0.0
            template_margin = 0.0
            corr_enter = 0.0
            corr_exit = 0.0
        if raw_rows and rows:
            start_ts = rows[0][0]
            end_ts = rows[-1][0]
            raw_rows = [(row_ts, value) for row_ts, value in raw_rows if start_ts <= row_ts <= end_ts]
        peak_info = estimate_depletion_peak_count(
            raw_rows or rows,
            self.baseline_distance,
            min_prominence_cm=float(self.cfg.get("overlap_peak_prominence_cm", 8.0)),
            separation_seconds=float(self.cfg.get("overlap_peak_separation_seconds", 1.0)),
        )
        overlap_suspected = int(peak_info.get("peak_count") or 1) > 1
        asymmetry = _clamp(0.72 * template_margin + 0.18 * slope_asymmetry + 0.10 * peak_asymmetry, -1.0, 1.0)
        if not bool(self.cfg.get("beam_tilted_inside", True)):
            asymmetry = -asymmetry
        direction_guess = "enter" if asymmetry >= 0.0 else "exit"
        direction_strength = _clamp(abs(asymmetry) / 0.30, 0.0, 1.0)
        quality = _clamp((duration / 2.5) * 0.45 + (len(rows) / 8.0) * 0.25 + direction_strength * 0.3, 0.0, 1.0)
        quality *= 0.35 + 0.65 * shape_quality
        direction_confidence = _clamp(0.35 + 0.62 * direction_strength * quality, 0.35, 0.93)
        peak_depletion = self.baseline_distance - min(values)
        traversal_evidence_ok = peak_depletion >= float(self.cfg.get("min_peak_depletion_cm", 45.0))
        count_updated = direction_confidence >= float(self.cfg.get("min_direction_confidence", 0.55)) and traversal_evidence_ok
        overlap_blocked = bool(overlap_suspected and str(self.cfg.get("overlap_policy", "abstain")).lower() == "abstain")
        if overlap_blocked:
            count_updated = False
        direction = direction_guess if count_updated else "ambiguous"

        mismatch_now = False
        if count_updated:
            self.last_count_update_ts = ts
            if direction == "enter":
                self.enter_count += 1
                self.occupancy_count += 1
            else:
                self.exit_count += 1
                if self.occupancy_count > 0:
                    self.occupancy_count -= 1
                else:
                    # An exit from an already-empty room means either an entry was
                    # missed or this exit is false. Clamping without recording that
                    # would hide signed-count drift.
                    self.count_mismatch_count += 1
                    mismatch_now = True
        # Counting confidence decays with ambiguous events and hard count
        # contradictions; it never pretends certainty.
        ambiguity_penalty = 0.0 if count_updated else 0.16
        mismatch_penalty = 0.20 * self.count_mismatch_count + (0.08 if mismatch_now else 0.0)
        self.occupancy_confidence = _clamp(
            0.45 + 0.5 * direction_confidence - ambiguity_penalty - mismatch_penalty - 0.04 * max(0, self.enter_count + self.exit_count - 1),
            0.18 if self.count_mismatch_count else 0.3,
            0.93,
        )
        if self.count_mismatch_count:
            self.occupancy_confidence = min(self.occupancy_confidence, max(0.18, 0.38 - 0.06 * (self.count_mismatch_count - 1)))

        # A max-duration flat segment means the beam remained occluded/dwelled-in
        # for the whole event window. Treat it as a blockage state rather than an
        # endless sequence of crossings. Any later non-flat completion clears the latch.
        self.doorway_blocked = bool(shape_quality < 0.25 and termination in {"max_duration", "validity_timeout"})
        crossing = {
            "type": "doorway_crossing",
            "scenario": self.profile,
            "ts": round(ts, 3),
            "start_ts": round(rows[0][0], 3),
            "duration_seconds": round(duration, 2),
            "direction": direction,
            "direction_guess": direction_guess,
            "count_updated": bool(count_updated),
            "direction_confidence": round(direction_confidence, 3),
            "asymmetry": round(asymmetry, 3),
            "slope_asymmetry": round(slope_asymmetry, 3),
            "template_margin": round(template_margin, 3),
            "template_corr_enter": round(corr_enter, 3),
            "template_corr_exit": round(corr_exit, 3),
            "peak_position": round(peak_position, 3),
            "peak_asymmetry": round(peak_asymmetry, 3),
            "entry_slope_cm_s": round(entry_slope, 2),
            "exit_slope_cm_s": round(exit_slope, 2),
            "min_distance_cm": round(min(values), 2),
            "peak_depletion_cm": round(peak_depletion, 2),
            "traversal_evidence_ok": bool(traversal_evidence_ok),
            "min_peak_depletion_cm": round(float(self.cfg.get("min_peak_depletion_cm", 45.0)), 2),
            "waveform_span_cm": round(waveform_span, 2),
            "shape_quality": round(shape_quality, 3),
            "pulse_rise_ratio": round(rise_ratio, 3),
            "pulse_release_ratio": round(release_ratio, 3),
            "pulse_completeness": round(pulse_completeness, 3),
            "estimated_peak_count": int(peak_info.get("peak_count") or 1),
            "peak_valley_dip_cm": round(float(peak_info.get("peak_valley_dip_cm") or 0.0), 2),
            "secondary_peak_ratio": round(float(peak_info.get("secondary_peak_ratio") or 0.0), 3),
            "multi_person_overlap_suspected": bool(overlap_suspected),
            "overlap_blocked_count_update": bool(overlap_blocked),
            "overlap_policy": str(self.cfg.get("overlap_policy", "abstain")),
            "static_obstruction_suspected": bool(shape_quality < 0.25),
            "termination": termination,
            "enter_count": self.enter_count,
            "exit_count": self.exit_count,
            "occupancy_count": self.occupancy_count,
            "count_mismatch_count": self.count_mismatch_count,
            "occupancy_count_trusted": self.count_mismatch_count == 0,
        }
        self.completed_crossings.append(crossing)
        self.events.append(crossing)
        return crossing
