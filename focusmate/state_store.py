# -*- coding: utf-8 -*-
"""Thread-safe runtime state exposed to the local dashboard."""
from __future__ import annotations

import copy
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional


class StateStore:
    def __init__(self, series_size: int = 360, event_size: int = 80, timeline_size: int = 18000):
        self._lock = threading.RLock()
        self._series: Deque[Dict[str, Any]] = deque(maxlen=series_size)
        self._timeline: Deque[Dict[str, Any]] = deque(maxlen=timeline_size)
        self._timeline_last_ts: float = 0.0
        self._events: Deque[Dict[str, Any]] = deque(maxlen=event_size)
        self._state: Dict[str, Any] = {
            "started_at": time.time(),
            "raw": {},
            "analysis": {},
            "scenario": {},
            "connections": {
                "serial": {"connected": False, "detail": "not_started"},
                "mqtt": {"connected": False, "detail": "not_started"},
                "cloud": {"device_id": "", "device_number": ""},
            },
            "config_public": {},
            "calibration": {"status": "not_calibrated"},
            "ai": {"enabled": False, "status": "disabled"},
        }

    def timeline_rows(self, since_ts: float = 0.0) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._timeline if float(r.get("ts") or 0.0) >= float(since_ts)]

    def set_connection(self, name: str, connected: bool, detail: str = "", **extra: Any) -> None:
        with self._lock:
            item = self._state["connections"].setdefault(name, {})
            item.update({"connected": bool(connected), "detail": detail, "updated_at": time.time()})
            item.update(extra)

    def set_cloud_identity(self, device_id: str, device_number: str) -> None:
        with self._lock:
            self._state["connections"]["cloud"].update({
                "device_id": device_id or "",
                "device_number": device_number or "",
                "updated_at": time.time(),
            })

    def set_public_config(self, config: Dict[str, Any]) -> None:
        safe = copy.deepcopy(config or {})
        if isinstance(safe.get("mqtt"), dict):
            safe["mqtt"].pop("username", None)
            safe["mqtt"].pop("password", None)
        with self._lock:
            self._state["config_public"] = safe

    def set_ai(self, ai: Dict[str, Any]) -> None:
        with self._lock:
            self._state["ai"] = copy.deepcopy(ai or {})
            self._state["ai"]["updated_at"] = time.time()

    def set_calibration(self, calibration: Dict[str, Any]) -> None:
        with self._lock:
            self._state["calibration"] = copy.deepcopy(calibration or {"status": "not_calibrated"})
            self._state["calibration"]["updated_at"] = time.time()

    def update_sample(self, sample: Dict[str, Any], analysis: Dict[str, Any], scenario: Optional[Dict[str, Any]] = None) -> None:
        clean_sample = copy.deepcopy(sample)
        scenario = scenario or {}
        with self._lock:
            ts_val = clean_sample.get("sample_ts", time.time())
            try:
                tsf = float(ts_val)
            except (TypeError, ValueError):
                tsf = time.time()
            if tsf - self._timeline_last_ts >= 0.95:
                self._timeline_last_ts = tsf
                self._timeline.append({
                    "ts": tsf,
                    "state": scenario.get("state"),
                    "focus": scenario.get("focus_score"),
                    "bout": scenario.get("sedentary_seconds"),
                    "seated": scenario.get("presence_confirmed"),
                    "anchor": scenario.get("anchor_center_cm"),
                    "dev": scenario.get("posture_deviation_cm"),
                    "disturb": scenario.get("disturbance_active"),
                    "raw": clean_sample.get("distance"),
                })
            self._state["raw"] = clean_sample
            self._state["analysis"] = copy.deepcopy(analysis)
            self._state["scenario"] = copy.deepcopy(scenario or {})
            self._series.append({
                "ts": clean_sample.get("sample_ts", time.time()),
                "distance": clean_sample.get("distance"),
                "filtered_distance": analysis.get("filtered_distance"),
                "roll": clean_sample.get("roll"),
                "pitch": clean_sample.get("pitch"),
                "focus_score": analysis.get("focus_score"),
                "presence_code": analysis.get("presence_code"),
                "scenario_state": (scenario or {}).get("state"),
                "scenario_confidence": (scenario or {}).get("confidence"),
                "scenario_score": (scenario or {}).get("score"),
            })

    def add_event(self, level: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            self._events.appendleft({
                "ts": time.time(),
                "level": level,
                "message": message,
                "details": copy.deepcopy(details or {}),
            })

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            data = copy.deepcopy(self._state)
            data["series"] = list(self._series)
            data["events"] = list(self._events)
            data["server_ts"] = time.time()
            return data
