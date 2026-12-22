# -*- coding: utf-8 -*-
"""Streaming signal primitives for FocusMate scenario inference.

The module intentionally uses only the Python standard library: the edge bridge
should remain deployable on a small macOS/Linux/Python runtime without forcing a
scientific-computing dependency onto the sensor gateway.
"""
from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, Iterable, List, Optional, Tuple


def finite_float(value: Any) -> Optional[float]:
    try:
        result = float(value)
    except Exception:
        return None
    if not math.isfinite(result):
        return None
    return result


@dataclass
class TrackerOutput:
    ts: float
    raw_distance: Optional[float]
    median_distance: Optional[float]
    distance: Optional[float]
    velocity: float
    variance: float
    innovation: float
    nis: float
    outlier: bool
    valid: bool
    valid_ratio_10s: float

    def public_dict(self) -> Dict[str, Any]:
        return {
            "ts": round(self.ts, 3),
            "raw_distance": round(self.raw_distance, 3) if self.raw_distance is not None else None,
            "median_distance": round(self.median_distance, 3) if self.median_distance is not None else None,
            "distance": round(self.distance, 3) if self.distance is not None else None,
            "velocity": round(self.velocity, 4),
            "variance": round(self.variance, 4),
            "innovation": round(self.innovation, 4),
            "nis": round(self.nis, 3),
            "outlier": self.outlier,
            "valid": self.valid,
            "valid_ratio_10s": round(self.valid_ratio_10s, 3),
        }


class ConstantVelocityKalman:
    """Constant-velocity range/velocity Kalman filter with innovation gating.

    State x=[range_cm, cm/s]. Process noise is a continuous white-noise
    acceleration model discretized per sample. NIS gating is not a complete
    robust filter, but it prevents specular/multipath jumps from being treated
    as high-confidence physical motion.
    """

    def __init__(self, accel_std_cm_s2: float = 3.0, measurement_std_cm: float = 0.9, gate_nis: float = 9.0):
        self.accel_var = float(accel_std_cm_s2) ** 2
        self.measurement_var = max(1e-6, float(measurement_std_cm) ** 2)
        self.gate_nis = float(gate_nis)
        self.x: Optional[List[float]] = None
        self.p: Optional[List[List[float]]] = None
        self.last_ts: Optional[float] = None
        self.last_innovation = 0.0
        self.last_nis = 0.0
        self.last_gated = False
        self.consecutive_gated = 0
        self.gate_recovery_samples = 2

    def _predict(self, ts: float) -> None:
        if self.x is None or self.p is None:
            return
        if self.last_ts is None:
            self.last_ts = ts
            return
        dt = max(0.05, min(3.0, ts - self.last_ts))
        self.last_ts = ts
        r, v = self.x
        self.x = [r + dt * v, v]
        p00, p01 = self.p[0]
        p10, p11 = self.p[1]
        # F P F^T for F=[[1,dt],[0,1]]
        fp00 = p00 + dt * p10 + dt * p01 + dt * dt * p11
        fp01 = p01 + dt * p11
        fp10 = p10 + dt * p11
        fp11 = p11
        dt2 = dt * dt
        dt3 = dt2 * dt
        dt4 = dt2 * dt2
        q00 = 0.25 * dt4 * self.accel_var
        q01 = 0.5 * dt3 * self.accel_var
        q11 = dt2 * self.accel_var
        self.p = [
            [fp00 + q00, fp01 + q01],
            [fp10 + q01, fp11 + q11],
        ]

    def update(self, ts: float, z: float, measurement_std_cm: Optional[float] = None) -> None:
        z = float(z)
        if self.x is None or self.p is None:
            self.x = [z, 0.0]
            self.p = [[25.0, 0.0], [0.0, 100.0]]
            self.last_ts = ts
            self.last_innovation = 0.0
            self.last_nis = 0.0
            self.last_gated = False
            self.consecutive_gated = 0
            return
        self._predict(ts)
        assert self.x is not None and self.p is not None
        r_var = max(1e-6, float(measurement_std_cm or math.sqrt(self.measurement_var)) ** 2)
        innovation = z - self.x[0]
        s = self.p[0][0] + r_var
        nis = innovation * innovation / max(1e-9, s)
        self.last_innovation = innovation
        self.last_nis = nis
        self.last_gated = nis > self.gate_nis
        if self.last_gated:
            self.consecutive_gated += 1
            if self.consecutive_gated < self.gate_recovery_samples:
                # Skip isolated specular jumps but keep covariance growth caused by prediction.
                return
            # Persistent one-sided innovation is usually a real level transition, not noise.
            # Reinitialize velocity rather than letting a stale constant-velocity prior diverge.
            self.x = [z, 0.0]
            self.p = [[max(9.0, r_var), 0.0], [0.0, 25.0]]
            self.consecutive_gated = 0
            return
        self.consecutive_gated = 0
        k0 = self.p[0][0] / s
        k1 = self.p[1][0] / s
        self.x[0] += k0 * innovation
        self.x[1] += k1 * innovation
        p00, p01 = self.p[0]
        p10, p11 = self.p[1]
        self.p = [
            [(1.0 - k0) * p00, (1.0 - k0) * p01],
            [p10 - k1 * p00, p11 - k1 * p01],
        ]
        # Physical range constraints for the ultrasonic hardware envelope.
        if self.x[0] < 1.0:
            self.x[0] = 1.0
            if self.x[1] < 0.0:
                self.x[1] = 0.0
        elif self.x[0] > 450.0:
            self.x[0] = 450.0
            if self.x[1] > 0.0:
                self.x[1] = 0.0

    def reset(self, ts: float, z: float, measurement_std_cm: Optional[float] = None) -> None:
        """Reinitialize at a corroborated nearest-reflector level transition."""
        z = float(z)
        prior = float(self.x[0]) if self.x is not None else z
        r_var = max(1e-6, float(measurement_std_cm or math.sqrt(self.measurement_var)) ** 2)
        self.x = [z, 0.0]
        self.p = [[max(9.0, r_var), 0.0], [0.0, 25.0]]
        self.last_ts = float(ts)
        self.last_innovation = z - prior
        self.last_nis = 0.0
        self.last_gated = False
        self.consecutive_gated = 0

    def state(self) -> Tuple[Optional[float], float, float]:
        if self.x is None or self.p is None:
            return None, 0.0, 0.0
        return float(self.x[0]), float(self.x[1]), float(max(0.0, self.p[0][0]))


class RobustDistanceTracker:
    """Median/Hampel prefilter followed by a constant-velocity Kalman filter."""

    def __init__(self, min_cm: float = 1.0, max_cm: float = 450.0, hampel_cm: float = 7.0):
        self.min_cm = float(min_cm)
        self.max_cm = float(max_cm)
        self.hampel_cm = float(hampel_cm)
        self.raw_window: Deque[Tuple[float, float, bool]] = deque(maxlen=40)
        self.kf = ConstantVelocityKalman()

    def valid_measurement(self, value: Any) -> bool:
        number = finite_float(value)
        return number is not None and self.min_cm <= number <= self.max_cm

    def update(self, ts: float, value: Any) -> TrackerOutput:
        raw = finite_float(value)
        valid = raw is not None and self.min_cm <= raw <= self.max_cm
        # Append one audit row per update, including missing/invalid samples.
        # Otherwise dropouts disappear from the denominator and valid_ratio_10s
        # can remain artificially high precisely when the sensor is unhealthy.
        self.raw_window.append((float(ts), raw if raw is not None else float("nan"), valid))
        while self.raw_window and float(ts) - self.raw_window[0][0] > 20.0:
            self.raw_window.popleft()

        recent_valid = [v for _ts, v, ok in self.raw_window if ok]
        median_distance: Optional[float] = None
        outlier = False
        if valid and recent_valid:
            median_distance = float(statistics.median(recent_valid[-3:]))
            outlier = abs(float(raw) - median_distance) > self.hampel_cm if raw is not None else False
            # A persistent nearest-reflector transition is not the same thing as
            # alternating specular noise. If the last two valid raw echoes agree
            # tightly with each other but disagree with the filtered level, reset
            # on the second corroborating sample instead of spending another
            # sample inside the constant-velocity gate. Random one-frame outliers
            # do not pass this agreement test.
            valid_rows = [row for row in self.raw_window if row[2]]
            corroborated_step = False
            if len(valid_rows) >= 2:
                prev_ts, prev_value, _prev_ok = valid_rows[-2]
                cur_ts, cur_value, _cur_ok = valid_rows[-1]
                kf_distance, _kf_velocity, _kf_variance = self.kf.state()
                agreement_cm = max(1.5, 0.25 * self.hampel_cm)
                transition_cm = max(8.0, 1.2 * self.hampel_cm)
                corroborated_step = (
                    0.0 < float(cur_ts) - float(prev_ts) <= 2.0
                    and abs(float(cur_value) - float(prev_value)) <= agreement_cm
                    and kf_distance is not None
                    and abs(float(cur_value) - float(kf_distance)) >= transition_cm
                )
            if corroborated_step:
                median_distance = float(raw)
                outlier = False
                self.kf.reset(float(ts), float(raw))
            else:
                # A two/three-sample median suppresses the common alternating echo edge case.
                self.kf.update(float(ts), median_distance)
        else:
            self.kf.last_gated = False
            self.kf.last_innovation = 0.0
            self.kf.last_nis = 0.0

        recent_10 = [row for row in self.raw_window if float(ts) - row[0] <= 10.0]
        valid_ratio = (sum(1 for row in recent_10 if row[2]) / len(recent_10)) if recent_10 else 0.0
        distance, velocity, variance = self.kf.state()
        return TrackerOutput(
            ts=float(ts),
            raw_distance=raw,
            median_distance=median_distance,
            distance=distance if valid else (distance if self.kf.x is not None and valid_ratio > 0.35 else None),
            velocity=velocity,
            variance=variance,
            innovation=self.kf.last_innovation,
            nis=self.kf.last_nis,
            outlier=outlier or self.kf.last_gated,
            valid=valid,
            valid_ratio_10s=valid_ratio,
        )


def window_rows(rows: Iterable[Tuple[float, float]], now: float, seconds: float) -> List[Tuple[float, float]]:
    return [(ts, value) for ts, value in rows if now - ts <= seconds]


def window_metrics(rows: Iterable[Tuple[float, float]], now: float, seconds: float, expected_dt: float = 1.0) -> Dict[str, float]:
    subset = window_rows(rows, now, seconds)
    values = [v for _ts, v in subset]
    n_expected = max(1.0, seconds / max(0.05, expected_dt))
    if len(values) < 2:
        return {
            "count": float(len(values)), "valid_ratio": len(values) / n_expected,
            "mean": values[0] if values else 0.0, "std": 0.0, "min": values[0] if values else 0.0,
            "max": values[0] if values else 0.0, "range": 0.0, "rms_delta": 0.0,
            "trimmed_rms_delta": 0.0,
            "slope": 0.0, "movement_power": 0.0, "residual_rms": 0.0, "oscillation_power": 0.0,
        }
    deltas = [values[idx] - values[idx - 1] for idx in range(1, len(values))]
    mean = statistics.fmean(values)
    std = statistics.pstdev(values) if len(values) > 1 else 0.0
    duration = max(0.05, subset[-1][0] - subset[0][0])
    # Least-squares slope in cm/s; robust enough for short windows after prefiltering.
    t0 = subset[0][0]
    xs = [ts - t0 for ts, _v in subset]
    xmean = statistics.fmean(xs)
    denom = sum((x - xmean) ** 2 for x in xs)
    slope = sum((x - xmean) * (v - mean) for x, (_ts, v) in zip(xs, subset)) / denom if denom else 0.0
    rms_delta = math.sqrt(sum(d * d for d in deltas) / len(deltas)) if deltas else 0.0
    movement_power = sum(d * d for d in deltas) / duration
    residuals = [v - (mean + slope * (x - xmean)) for x, (_ts, v) in zip(xs, subset)]
    residual_rms = math.sqrt(sum(r * r for r in residuals) / len(residuals)) if residuals else 0.0
    residual_deltas = [residuals[idx] - residuals[idx - 1] for idx in range(1, len(residuals))]
    oscillation_power = sum(d * d for d in residual_deltas) / duration if residual_deltas else 0.0
    # Upper-trimmed first-difference power is a robust oscillatory-activity
    # feature: a one/two-sample specular level jump can dominate ordinary RMS for
    # the whole window, while sustained tossing/turning leaves many moderate
    # deltas. Normalize irregular sampling back to the expected sample interval.
    scaled_delta_power = []
    for prev, cur in zip(subset, subset[1:]):
        actual_dt = max(0.05, cur[0] - prev[0])
        scaled_delta = (cur[1] - prev[1]) * (max(0.05, expected_dt) / actual_dt)
        scaled_delta_power.append(scaled_delta * scaled_delta)
    if scaled_delta_power:
        scaled_delta_power.sort()
        keep = max(1, math.ceil(len(scaled_delta_power) * 0.80))
        trimmed_rms_delta = math.sqrt(sum(scaled_delta_power[:keep]) / keep)
    else:
        trimmed_rms_delta = 0.0
    return {
        "count": float(len(values)),
        "valid_ratio": min(1.0, len(values) / n_expected),
        "mean": float(mean),
        "std": float(std),
        "min": float(min(values)),
        "max": float(max(values)),
        "range": float(max(values) - min(values)),
        "rms_delta": float(rms_delta),
        "trimmed_rms_delta": float(trimmed_rms_delta),
        "slope": float(slope),
        "movement_power": float(movement_power),
        "residual_rms": float(residual_rms),
        "oscillation_power": float(oscillation_power),
    }


class BayesianRunLengthDetector:
    """Small online Bayesian changepoint detector for univariate Gaussian data.

    This is a practical implementation of the Adams & MacKay run-length message
    passing idea with a Normal-Gamma predictive model. It is intended for
    filtered distance in metres (or scaled units), not raw centimetre noise.
    """

    def __init__(self, hazard: float = 0.01, mu0: float = 1.0, kappa0: float = 1.0, alpha0: float = 2.0, beta0: float = 0.01, max_run_length: int = 180):
        self.hazard = float(hazard)
        self.max_run_length = int(max_run_length)
        self.prior = {"mu": float(mu0), "kappa": float(kappa0), "alpha": float(alpha0), "beta": float(beta0)}
        self.params: List[Dict[str, float]] = [dict(self.prior)]
        self.run_probs: List[float] = [1.0]

    @staticmethod
    def _student_t_logpdf(x: float, df: float, loc: float, scale: float) -> float:
        scale = max(1e-9, scale)
        z = (x - loc) / scale
        return (
            math.lgamma((df + 1.0) / 2.0)
            - math.lgamma(df / 2.0)
            - 0.5 * math.log(df * math.pi)
            - math.log(scale)
            - ((df + 1.0) / 2.0) * math.log1p(z * z / df)
        )

    @staticmethod
    def _posterior_update(p: Dict[str, float], x: float) -> Dict[str, float]:
        kappa = p["kappa"] + 1.0
        mu = (p["kappa"] * p["mu"] + x) / kappa
        alpha = p["alpha"] + 0.5
        beta = p["beta"] + p["kappa"] * (x - p["mu"]) ** 2 / (2.0 * kappa)
        return {"mu": mu, "kappa": kappa, "alpha": alpha, "beta": max(1e-9, beta)}

    def update(self, x: float) -> Dict[str, float]:
        x = float(x)
        predictive: List[float] = []
        for p in self.params:
            df = 2.0 * p["alpha"]
            scale2 = p["beta"] * (p["kappa"] + 1.0) / max(1e-9, p["alpha"] * p["kappa"])
            predictive.append(math.exp(self._student_t_logpdf(x, df, p["mu"], math.sqrt(max(1e-12, scale2)))))
        hazard = min(0.5, max(1e-6, self.hazard))
        cp_prob = sum(prob * pred * hazard for prob, pred in zip(self.run_probs, predictive))
        growth = [prob * pred * (1.0 - hazard) for prob, pred in zip(self.run_probs, predictive)]
        new_probs = [cp_prob] + growth
        total = sum(new_probs)
        if total <= 0.0 or not math.isfinite(total):
            new_probs = [1.0] + [0.0] * len(growth)
        else:
            new_probs = [p / total for p in new_probs]

        new_params = [self._posterior_update(self.prior, x)]
        new_params.extend(self._posterior_update(p, x) for p in self.params)
        if len(new_probs) > self.max_run_length:
            # Bounded-memory approximation: the final bin represents run lengths
            # >= max_run_length-1. Keep the oldest sufficient statistic for that
            # tail bin rather than silently pairing it with a younger posterior.
            tail_mass = sum(new_probs[self.max_run_length - 1:])
            tail_param = new_params[-1]
            new_probs = new_probs[:self.max_run_length - 1] + [tail_mass]
            new_params = new_params[:self.max_run_length - 1] + [tail_param]
            total = sum(new_probs)
            new_probs = [p / total for p in new_probs]
        self.run_probs = new_probs
        self.params = new_params[:len(new_probs)]
        map_run = max(range(len(new_probs)), key=lambda idx: new_probs[idx])
        expected_run = sum(idx * prob for idx, prob in enumerate(new_probs))
        # With constant hazard, posterior mass exactly at run-length zero is the
        # prior hazard by construction. Operationally useful evidence is instead
        # the posterior mass in short runs plus the reset/drop of the MAP run.
        short_run_mass = sum(new_probs[:5])
        return {
            "cp_probability": float(short_run_mass),
            "exact_zero_run_probability": float(new_probs[0]),
            "short_run_mass": float(short_run_mass),
            "map_run_length": float(map_run),
            "expected_run_length": float(expected_run),
            "run_length_entropy": float(-sum(p * math.log(max(1e-12, p)) for p in new_probs)),
        }


class CuSumChangeDetector:
    """Lightweight one-sided/two-sided CUSUM drift detector."""

    def __init__(self, drift_allowance: float = 0.02, threshold: float = 0.12, adaptation: float = 0.04):
        self.mean: Optional[float] = None
        self.k = float(drift_allowance)
        self.h = float(threshold)
        self.alpha = float(adaptation)
        self.pos = 0.0
        self.neg = 0.0

    def update(self, x: float) -> Dict[str, float | bool]:
        x = float(x)
        if self.mean is None:
            self.mean = x
            return {"alarm": False, "statistic": 0.0, "mean": x}
        deviation = x - self.mean
        self.pos = max(0.0, self.pos + deviation - self.k)
        self.neg = max(0.0, self.neg - deviation - self.k)
        statistic = max(self.pos, self.neg)
        alarm = statistic >= self.h
        if alarm:
            # Rebaseline quickly after the detected transition.
            self.mean = x
            self.pos = 0.0
            self.neg = 0.0
        else:
            self.mean += self.alpha * deviation
        return {"alarm": alarm, "statistic": statistic, "mean": float(self.mean)}
