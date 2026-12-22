# -*- coding: utf-8 -*-
"""Installation calibration for empty-scene baseline and attachment attitude."""
from __future__ import annotations

import json
import math
import os
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional


class CalibrationError(ValueError):
    pass


@dataclass
class InstallationCalibration:
    profile: str
    created_at: float
    empty_distance_cm: float
    distance_noise_cm: float
    roll_deg: float
    pitch_deg: float
    yaw_deg: float
    valid_samples: int
    duration_seconds: float
    source: str = "empty_scene"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": 1,
            "profile": self.profile,
            "created_at": round(self.created_at, 3),
            "empty_distance_cm": round(self.empty_distance_cm, 3),
            "distance_noise_cm": round(self.distance_noise_cm, 3),
            "attitude": {
                "roll_deg": round(self.roll_deg, 3),
                "pitch_deg": round(self.pitch_deg, 3),
                "yaw_deg": round(self.yaw_deg, 3),
            },
            "valid_samples": self.valid_samples,
            "duration_seconds": round(self.duration_seconds, 3),
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "InstallationCalibration":
        attitude = data.get("attitude") or {}
        return cls(
            profile=str(data.get("profile") or ""),
            created_at=float(data.get("created_at") or 0.0),
            empty_distance_cm=float(data.get("empty_distance_cm")),
            distance_noise_cm=float(data.get("distance_noise_cm") or 1.0),
            roll_deg=float(attitude.get("roll_deg") or 0.0),
            pitch_deg=float(attitude.get("pitch_deg") or 0.0),
            yaw_deg=float(attitude.get("yaw_deg") or 0.0),
            valid_samples=int(data.get("valid_samples") or 0),
            duration_seconds=float(data.get("duration_seconds") or 0.0),
            source=str(data.get("source") or "empty_scene"),
        )


def _finite(value: Any) -> Optional[float]:
    try:
        result = float(value)
    except Exception:
        return None
    return result if math.isfinite(result) else None


def summarize_empty_scene(profile: str, samples: Iterable[Dict[str, Any]], duration_seconds: float) -> InstallationCalibration:
    rows = list(samples)
    distances = []
    rolls = []
    pitches = []
    yaws = []
    for row in rows:
        distance = _finite(row.get("distance"))
        if distance is not None and 1.0 <= distance <= 450.0:
            distances.append(distance)
        roll = _finite(row.get("roll"))
        pitch = _finite(row.get("pitch"))
        yaw = _finite(row.get("yaw"))
        if roll is not None:
            rolls.append(roll)
        if pitch is not None:
            pitches.append(pitch)
        if yaw is not None:
            yaws.append(yaw)
    if len(distances) < 5:
        raise CalibrationError("need at least 5 valid distance samples for empty-scene calibration")
    median_distance = float(statistics.median(distances))
    absolute_deviation = [abs(v - median_distance) for v in distances]
    noise = max(0.15, float(statistics.median(absolute_deviation)) * 1.4826)
    return InstallationCalibration(
        profile=profile,
        created_at=time.time(),
        empty_distance_cm=median_distance,
        distance_noise_cm=noise,
        roll_deg=float(statistics.median(rolls)) if rolls else 0.0,
        pitch_deg=float(statistics.median(pitches)) if pitches else 0.0,
        yaw_deg=float(statistics.median(yaws)) if yaws else 0.0,
        valid_samples=len(distances),
        duration_seconds=float(duration_seconds),
    )


def save_calibration(path: Path, calibration: InstallationCalibration) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(calibration.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_calibration(path: Path, profile: Optional[str] = None) -> Optional[InstallationCalibration]:
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        calibration = InstallationCalibration.from_dict(data)
    except Exception:
        return None
    if profile and calibration.profile != profile:
        return None
    return calibration
