# -*- coding: utf-8 -*-
"""FocusMate bridge executable.

Pipeline:
    STC32/iot-dev USB CDC sensor node
      -> synchronous serial polling and edge inference
      -> localhost HTML dashboard
      -> ThingsPanel MQTT telemetry/attributes/events/commands
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import queue
import signal
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from . import __version__
from .ai_layer import AiLayer
from .analytics import FocusAnalyzer
from .buzzer_music import BuzzerMusicPlayer, get_pattern, public_patterns
from .calibration import CalibrationError, load_calibration, save_calibration, summarize_empty_scene, summarize_seated_scene
from .dashboard import DashboardServer
from .cloud_uplink import CloudUplink
from .mqtt_gateway import ThingsPanelMqtt
from .protocol import cmd_beep, cmd_reset, cmd_set_key_state, cmd_set_led, cmd_set_led_all
from .scenario_engine import ScenarioEngine
from .serial_gateway import SerialGateway, SerialGatewayError
from .state_store import StateStore

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG: Dict[str, Any] = {
    "device": {"name": "FocusMate", "expected_uid": "", "platform_device_id": ""},
    "serial": {"port": "auto", "baud": 115200},
    "mqtt": {"host": "", "port": 1883, "username": "", "password": "", "device_number": "", "client_id": "", "keepalive": 30},
    "cloud": {"thingspanel_base_url": "", "device_config_id": "", "relay_url": "", "relay_token": ""},
    "dashboard": {"host": "127.0.0.1", "port": 8787},
    "poll_interval_ms": 1000,
    "report_interval_ms": 2000,
    "thresholds": {
        "presence_max_cm": 90.0,
        "away_min_cm": 120.0,
        "too_close_cm": 35.0,
        "mount_tilt_warn_deg": 12.0,
        "sedentary_minutes": 45,
        "absence_seconds": 8,
    },
}


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: Path) -> Dict[str, Any]:
    path = Path(path)
    if not path.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return deep_merge(DEFAULT_CONFIG, data)


def clamp_int(value: Any, low: int, high: int, fallback: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except Exception:
        return fallback


def as_onoff(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, str):
        return 1 if value.strip().lower() in ("1", "true", "on", "yes") else 0
    return 1 if value else 0


@dataclass
class ControlRequest:
    method: str
    params: Dict[str, Any]
    mid: str = ""
    kind: str = "command"
    local_action: str = ""
    done: threading.Event = field(default_factory=threading.Event)
    response: Dict[str, Any] = field(default_factory=dict)


def compute_loop_wait(now: float, next_poll: float, force_poll: bool = False) -> float:
    """Return the bridge loop sleep that preserves high-rate frame deadlines."""
    if force_poll:
        return 0.01
    wait_for = next_poll - float(now) if next_poll else 0.2
    return max(0.01, min(0.2, wait_for))


class FocusMateBridge:
    def __init__(self, config: Dict[str, Any], local_only: bool = False, no_dashboard: bool = False):
        self.config = config
        self.local_only = local_only
        self.no_dashboard = no_dashboard
        self.state = StateStore()
        self.analyzer = FocusAnalyzer(config.get("thresholds") or {})
        music_cfg = config.get("alert_music") or {}
        self.alert_music_enabled = bool(as_onoff(music_cfg.get("enabled", 1), 1))
        self.alert_music_cooldown_seconds = max(0.0, float(music_cfg.get("cooldown_seconds", 25.0) or 25.0))
        self.alert_music_pattern_key = str(music_cfg.get("pattern", "senbonzakura_warning") or "senbonzakura_warning")
        self.alert_music_tone_command = bool(as_onoff(music_cfg.get("tone_command_enabled", 0), 0))
        self.music_player = BuzzerMusicPlayer()
        self._music_cooldown_until = 0.0
        self._tone_command_unsupported = False
        self.serial = SerialGateway(
            port=str((config.get("serial") or {}).get("port") or "auto"),
            baud=clamp_int((config.get("serial") or {}).get("baud"), 9600, 921600, 115200),
        )
        self.mqtt = ThingsPanelMqtt(on_command=self._enqueue_mqtt_control, on_log=self._mqtt_log)
        cloud_cfg = config.get("cloud") or {}
        relay_url = str(cloud_cfg.get("relay_url") or "").strip()
        self.uplink: Optional[CloudUplink] = None
        if relay_url:
            self.uplink = CloudUplink(relay_url, str(cloud_cfg.get("relay_token") or ""), on_event=lambda level, text: self.state.add_event(level, text))
            self.uplink.start()
        self.dashboard: Optional[DashboardServer] = None
        self.control_queue: "queue.Queue[ControlRequest]" = queue.Queue()
        self.stop_event = threading.Event()
        self.poll_interval_ms = clamp_int(config.get("poll_interval_ms"), 200, 60000, 1000)
        self.report_interval_ms = clamp_int(config.get("report_interval_ms"), 500, 60000, 2000)
        scenario_cfg = config.get("scenario") or {}
        scenario_profile = str(scenario_cfg.get("profile") or "desk_copilot")
        try:
            self.scenario_engine = ScenarioEngine(
                scenario_profile,
                overrides=scenario_cfg.get("overrides") or {},
                expected_dt=max(0.2, self.poll_interval_ms / 1000.0),
            )
        except ValueError:
            scenario_profile = "desk_copilot"
            self.scenario_engine = ScenarioEngine(scenario_profile, expected_dt=max(0.2, self.poll_interval_ms / 1000.0))
        self.scenario_profile = scenario_profile
        self.ai_layer = AiLayer(config.get("ai") or {}, self.state, self.submit_local_control)
        fast_default = 1 if scenario_profile == "roompulse_doorway" else 0
        fast_raw = scenario_cfg.get("fast_distance")
        self.fast_distance_enabled = bool(fast_default if fast_raw is None or str(fast_raw).strip().lower() == "auto" else as_onoff(fast_raw, fast_default))
        self.fast_distance_interval_ms = clamp_int(scenario_cfg.get("distance_poll_interval_ms"), 120, 2000, 250)
        self.full_sample_interval_ms = max(float(self.poll_interval_ms), 800.0)
        self._last_full_sample_at = 0.0
        self._sample_cache: Dict[str, Any] = {}
        frame_interval = self.fast_distance_interval_ms if self.fast_distance_enabled else self.poll_interval_ms
        if self.fast_distance_enabled:
            self.scenario_engine.expected_dt = max(0.1, frame_interval / 1000.0)
        configured_calibration_path = config.get("calibration_path")
        calibration_path = Path(str(configured_calibration_path or "calibration.%s.local.json" % scenario_profile)).expanduser()
        if not calibration_path.is_absolute():
            calibration_path = PROJECT_ROOT / calibration_path
        self.calibration_path = calibration_path
        self.calibration = load_calibration(self.calibration_path, profile=self.scenario_profile)
        self._calibration_capture: Optional[Dict[str, Any]] = None
        if self.calibration is not None:
            self.scenario_engine.apply_calibration(self.calibration)
        self.last_sample: Dict[str, Any] = {}
        self.last_analysis: Dict[str, Any] = {}
        self.last_scenario: Dict[str, Any] = {}
        self.device_uid = ""
        self.device_online = False
        self._serial_retry_at = 0.0
        self._port_dead_since: Optional[float] = None
        self._mqtt_was_connected = False
        self._last_attr_report = 0.0
        self._key_edge: Dict[str, Any] = {}
        self._sensor_edge: Dict[str, Any] = {}
        self._uid_warning_done = False
        self._force_poll = False

        self.state.set_public_config(self._public_config())
        dev = config.get("device") or {}
        mqtt_cfg = config.get("mqtt") or {}
        self.state.set_cloud_identity(str(dev.get("platform_device_id") or ""), str(mqtt_cfg.get("device_number") or ""))
        self.state.set_calibration(self._calibration_status())

    def _public_config(self) -> Dict[str, Any]:
        cfg = copy.deepcopy(self.config)
        if isinstance(cfg.get("mqtt"), dict):
            cfg["mqtt"].pop("username", None)
            cfg["mqtt"].pop("password", None)
        if isinstance(cfg.get("cloud"), dict):
            cfg["cloud"].pop("relay_token", None)
        return cfg

    def _calibration_status(self) -> Dict[str, Any]:
        status: Dict[str, Any] = {"profile": self.scenario_profile, "status": "not_calibrated"}
        if self.calibration is not None:
            status.update(self.calibration.to_dict())
            status["status"] = "loaded"
        if self._calibration_capture is not None:
            status["status"] = "capturing"
            status["capture"] = {
                "started_monotonic": round(float(self._calibration_capture.get("started") or 0.0), 3),
                "duration_seconds": self._calibration_capture.get("duration"),
                "sample_count": len(self._calibration_capture.get("samples") or []),
            }
        return status

    def _capture_calibration_sample(self, sample: Dict[str, Any]) -> None:
        capture = self._calibration_capture
        if capture is None:
            return
        capture.setdefault("samples", []).append(copy.deepcopy(sample))
        # refresh capture progress so the dashboard progress bar moves
        self.state.set_calibration(self._calibration_status())
        elapsed = time.monotonic() - float(capture.get("started") or time.monotonic())
        if elapsed < float(capture.get("duration") or 8.0):
            return
        try:
            if capture.get("kind") == "seated":
                from .calibration import summarize_seated_scene
                calibration = summarize_seated_scene(self.scenario_profile, capture.get("samples") or [], float(capture.get("duration") or elapsed))
            else:
                calibration = summarize_empty_scene(self.scenario_profile, capture.get("samples") or [], float(capture.get("duration") or elapsed))
            save_calibration(self.calibration_path, calibration)
            self.calibration = calibration
            self.scenario_engine.apply_calibration(calibration)
            self._calibration_capture = None
            self.state.set_calibration(self._calibration_status())
            kind_label = "Seated-reference" if capture.get("kind") == "seated" else "Empty-scene"
            self.state.add_event("calibration", "%s calibration completed" % kind_label, calibration.to_dict())
            if self.mqtt.connected:
                self.mqtt.publish_attributes(self.build_attributes())
        except CalibrationError as exc:
            self._calibration_capture = None
            failed = self._calibration_status()
            failed["status"] = "failed"
            failed["error"] = str(exc)
            self.state.set_calibration(failed)
            self.state.add_event("error", "Empty-scene calibration failed", {"error": str(exc)})

    def start_alert_music(self, reason: str = "manual", force: bool = False) -> bool:
        now = time.monotonic()
        if self.music_player.active:
            return False
        if not force:
            if not self.alert_music_enabled:
                return False
            if now < self._music_cooldown_until:
                return False
        pattern = get_pattern(self.alert_music_pattern_key)
        self.music_player.start(pattern)
        self._music_cooldown_until = now + pattern.total_ms / 1000.0 + self.alert_music_cooldown_seconds
        self.state.add_event("music", "Alert music started", {"reason": reason, "pattern": pattern.key, "fixed_frequency_backend": not self.alert_music_tone_command})
        return True

    def _send_music_note(self, frequency_hz: int, duration_ms: int) -> bool:
        if not self.serial.is_open:
            return False
        if self.alert_music_tone_command and not self._tone_command_unsupported:
            result = self.serial.transact("TONE %d %d" % (int(frequency_hz), int(duration_ms)), timeout=0.65)
            if result.parsed.get("kind") != "err":
                return True
            self._tone_command_unsupported = True
            self.state.add_event("warning", "TONE command unsupported by firmware; falling back to fixed-frequency BEEP rhythm")
        result = self.serial.transact(cmd_beep(duration_ms), timeout=0.65)
        return result.parsed.get("kind") != "err"

    def _mqtt_configured(self) -> bool:
        if self.local_only:
            return False
        m = self.config.get("mqtt") or {}
        host = str(m.get("host") or "")
        return bool(host and "<" not in host and m.get("device_number") and (m.get("username") or m.get("password") or m.get("username") == ""))

    def _mqtt_log(self, text: str) -> None:
        self.state.add_event("mqtt", text)

    def _enqueue_mqtt_control(self, method: str, params: Dict[str, Any], mid: str, kind: str) -> None:
        self.control_queue.put(ControlRequest(method=method, params=params or {}, mid=mid, kind=kind))

    def submit_local_control(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        action = str(payload.get("action") or "").strip()
        mapping = {
            "beep": ("beep", {"ms": payload.get("ms", 120)}),
            "led_all": ("set_led_all", {"value": payload.get("on", payload.get("value", 0))}),
            "led": ("set_led", {"led": payload.get("led"), "value": payload.get("on", payload.get("value", 0))}),
            "query": ("query_all", {}),
            "play_music": ("play_alert_music", {}),
            "start_calibration": ("start_calibration", {"duration_seconds": payload.get("duration_seconds", payload.get("duration", 8))}),
            "start_seated_calibration": ("start_seated_calibration", {"duration_seconds": payload.get("duration_seconds", payload.get("duration", 20))}),
            "cancel_calibration": ("cancel_calibration", {}),
            "calibration_status": ("calibration_status", {}),
            "reset_occupancy": ("reset_occupancy", {"count": payload.get("count", 0)}),
            "ai_analyze": ("ai_analyze", {"reason": payload.get("reason", "manual")}),
        }
        if action not in mapping:
            return {"ok": False, "error": "unsupported_action", "supported": sorted(mapping)}
        method, params = mapping[action]
        req = ControlRequest(method=method, params=params, kind="local", local_action=action)
        self.control_queue.put(req)
        if not req.done.wait(timeout=3.0):
            return {"ok": False, "error": "timeout", "message": "control queued but not completed within 3s"}
        return req.response

    def start(self) -> None:
        dash_cfg = self.config.get("dashboard") or {}
        if not self.no_dashboard:
            try:
                self.dashboard = DashboardServer(
                    str(dash_cfg.get("host") or "127.0.0.1"),
                    int(dash_cfg.get("port") or 8787),
                    PROJECT_ROOT / "web",
                    self.state,
                    control_callback=self.submit_local_control,
                    music_provider=public_patterns,
                )
                self.dashboard.start()
                self.state.add_event("info", "Dashboard listening on http://%s:%s" % (dash_cfg.get("host") or "127.0.0.1", dash_cfg.get("port") or 8787))
            except Exception as exc:
                self.state.add_event("error", "Dashboard failed to start", {"error": str(exc)})
                self.dashboard = None

        if self._mqtt_configured():
            m = self.config.get("mqtt") or {}
            try:
                self.mqtt.connect(
                    str(m.get("host") or ""), int(m.get("port") or 1883),
                    str(m.get("username") or ""), str(m.get("password") or ""),
                    str(m.get("device_number") or ""), str(m.get("client_id") or ""),
                    int(m.get("keepalive") or 30),
                )
            except Exception as exc:
                self.state.set_connection("mqtt", False, "connect_start_failed")
                self.state.add_event("error", "MQTT connect failed to start", {"error": str(exc)})
        else:
            self.state.set_connection("mqtt", False, "disabled_or_incomplete_config")
            self.state.add_event("warning", "MQTT disabled or incomplete config; running local-only bridge")

        try:
            self.ai_layer.start()
            if self.ai_layer.enabled:
                self.state.add_event("ai", "AI layer started", {"model": self.ai_layer.client.model})
        except Exception as exc:
            self.state.add_event("error", "AI layer failed to start", {"error": str(exc)})

    def stop(self) -> None:
        self.stop_event.set()
        try:
            self.ai_layer.stop()
        except Exception:
            pass
        if self.dashboard is not None:
            self.dashboard.stop()
        self.serial.close()
        self.mqtt.disconnect()

    def _ensure_serial(self) -> bool:
        if self.serial.is_open:
            return True
        now = time.monotonic()
        if now < self._serial_retry_at:
            return False
        try:
            port = self.serial.open()
            self.state.set_connection("serial", True, "open", port=port)
            self.state.add_event("info", "Serial connected", {"port": port, "baud": self.serial.baud})
            return True
        except Exception as exc:
            self.state.set_connection("serial", False, str(exc))
            self._serial_retry_at = now + 3.0
            return False

    def _mark_sensor_online(self, online: bool) -> None:
        if online == self.device_online:
            return
        self.device_online = online
        if online:
            self.state.add_event("device", "Sensor node online", {"uid": self.device_uid})
            if self.mqtt.connected:
                self.mqtt.publish_event("device_online", {"uid": self.device_uid})
        else:
            self.state.add_event("device", "Sensor node offline", {"uid": self.device_uid})
            if self.mqtt.connected:
                self.mqtt.publish_event("device_offline", {"uid": self.device_uid})

    def _sample_fast_distance_frame(self) -> Dict[str, Any]:
        now = time.monotonic()
        need_full = not self._sample_cache or (now - self._last_full_sample_at) >= self.full_sample_interval_ms / 1000.0
        if need_full:
            sample = self.serial.sample(include_motion=True)
            self._last_full_sample_at = now
            self._sample_cache = copy.deepcopy(sample)
            return sample

        fast = self.serial.sample_distance_fast()
        sample = copy.deepcopy(self._sample_cache)
        cached_errors = dict(sample.get("errors") or {})
        cached_errors.pop("distance", None)
        sample.update({
            "sample_ts": fast.get("sample_ts", time.time()),
            "distance": fast.get("distance"),
            "errors": cached_errors,
            "query_latencies_ms": dict(sample.get("query_latencies_ms") or {}),
        })
        sample["query_latencies_ms"]["distance"] = (fast.get("query_latencies_ms") or {}).get("distance")
        if fast.get("distance_error"):
            sample["distance_error"] = fast.get("distance_error")
        else:
            sample.pop("distance_error", None)
        sample["errors"].update(fast.get("errors") or {})
        sample["hard_failure_count"] = fast.get("hard_failure_count", 0)
        sample["fast_distance_frame"] = True
        return sample

    def _drop_serial_port(self, reason: str, blacklist_seconds: float = 0.0) -> bool:
        port = self.serial.port
        if blacklist_seconds:
            self.serial.blacklist_port(port, blacklist_seconds)
        self.serial.close()
        self.state.set_connection("serial", False, reason, port=port)
        self.state.add_event("warning", "Serial port dropped", {"port": port, "reason": reason})
        self._serial_retry_at = time.monotonic() + 1.0
        self._mark_sensor_online(False)
        self._port_dead_since = None
        return False

    def _poll_once(self) -> bool:
        if not self._ensure_serial():
            return False
        # Re-enumeration watchdog: after unplug/replug the device node moves
        # (usbmodem1101 -> usbmodem2101). Writes to the stale handle can keep
        # "succeeding" forever on macOS, so existence of the node is the only
        # trustworthy liveness probe.
        current_port = self.serial.port
        if current_port and current_port.startswith("/dev/") and not os.path.exists(current_port):
            return self._drop_serial_port("device_node_vanished")
        try:
            sample = self._sample_fast_distance_frame() if self.fast_distance_enabled else self.serial.sample(include_motion=True)
        except Exception as exc:
            self.serial.close()
            self.state.set_connection("serial", False, "serial_error: %s" % exc)
            self.state.add_event("error", "Serial polling failed", {"error": str(exc)})
            self._serial_retry_at = time.monotonic() + 3.0
            self._mark_sensor_online(False)
            return False

        # Liveness watchdog: a port that never answers uid/environment queries
        # is the wrong device regardless of what detection scored. Blacklist
        # it so re-detection moves on instead of oscillating on the dead port.
        core_alive = bool(sample.get("uid")) or sample.get("temperature") is not None
        if core_alive:
            self._port_dead_since = None
        else:
            if self._port_dead_since is None:
                self._port_dead_since = time.monotonic()
            elif time.monotonic() - self._port_dead_since > 6.0:
                return self._drop_serial_port("no_sensor_traffic", blacklist_seconds=45.0)

        # UID gate: when the deployment pins an expected UID, a mismatching
        # device is by definition the wrong board on the wrong port.
        expected_uid = str((self.config.get("device") or {}).get("expected_uid") or "").strip().upper()
        uid = str(sample.get("uid") or "").strip().upper()
        if expected_uid and uid and uid != expected_uid:
            return self._drop_serial_port("uid_mismatch", blacklist_seconds=60.0)

        uid = str(sample.get("uid") or "")
        if uid:
            if not self.device_uid:
                self.state.add_event("device", "MCU UID detected", {"uid": uid})
            self.device_uid = uid
            expected = str((self.config.get("device") or {}).get("expected_uid") or "")
            if expected and uid != expected and not self._uid_warning_done:
                self._uid_warning_done = True
                self.state.add_event("warning", "Connected MCU UID does not match cloud device_number", {"expected": expected, "actual": uid})
        online = bool(uid or sample.get("distance") is not None or sample.get("roll") is not None or sample.get("temperature") is not None)
        self._mark_sensor_online(online)
        self._capture_calibration_sample(sample)

        analysis = self.analyzer.update(sample)
        scenario_result = self.scenario_engine.update(sample)
        self.last_sample = sample
        self.last_analysis = analysis.public_dict()
        self.last_scenario = {key: value for key, value in scenario_result.items() if key != "events"}
        self.state.update_sample(sample, self.last_analysis, self.last_scenario)
        self._publish_analysis_events(analysis)
        self._publish_scenario_events(scenario_result)
        self._publish_edge_events(sample)
        return True

    def _publish_analysis_events(self, analysis: Any) -> None:
        for event in analysis.events:
            method = event.get("method", "")
            params = event.get("params", {})
            self.state.add_event("event", method, params)
            if self.mqtt.connected:
                self.mqtt.publish_event(method, params)
            if method == "distance_alarm" and params.get("state") == 1:
                self.start_alert_music("distance_alarm", force=False)

    def _publish_scenario_events(self, scenario_result: Dict[str, Any]) -> None:
        for event in scenario_result.get("events") or []:
            method = str(event.get("type") or "scenario_event")
            params = {
                key: value for key, value in event.items()
                if key != "type" and isinstance(value, (str, int, float, bool))
            }
            params["profile"] = self.scenario_profile
            self.state.add_event("scenario", method, params)
            if self.mqtt.connected:
                self.mqtt.publish_event(method, params)

    def _publish_edge_events(self, sample: Dict[str, Any]) -> None:
        for key, idx in (("key0", 0), ("key1", 1)):
            value = sample.get(key)
            prev = self._key_edge.get(key)
            if prev == 0 and value == 1:
                params = {"key": idx, "state": 1}
                self.state.add_event("event", "key_press", params)
                if self.mqtt.connected:
                    self.mqtt.publish_event("key_press", params)
            if value is not None:
                self._key_edge[key] = value

        for key, sensor in (("imu_ok", "IMU"), ("env_ok", "ENV")):
            value = sample.get(key)
            prev = self._sensor_edge.get(key)
            if prev == 1 and value == 0:
                params = {"sensor": sensor}
                self.state.add_event("event", "sensor_fault", params)
                if self.mqtt.connected:
                    self.mqtt.publish_event("sensor_fault", params)
            if value is not None:
                self._sensor_edge[key] = value

    def build_telemetry(self) -> Dict[str, Any]:
        sample = self.last_sample or {}
        analysis = self.last_analysis or {}
        telemetry: Dict[str, Any] = {}
        for key in (
            "temperature", "humidity", "pressure", "altitude", "distance",
            "accel_x", "accel_y", "accel_z", "gyro_x", "gyro_y", "gyro_z",
            "roll", "pitch", "yaw", "key0", "key1", "ks0", "ks1", "beep", "imu_ok", "env_ok",
        ):
            value = sample.get(key)
            if value is not None:
                telemetry[key] = value
        for idx in range(1, 5):
            value = sample.get("led%d" % idx)
            if value is not None:
                telemetry["led%d" % idx] = bool(value)
        telemetry["online"] = 1 if self.device_online else 0
        telemetry["calibration_capturing"] = 1 if self._calibration_capture is not None else 0
        if self.calibration is not None:
            telemetry["calibration_empty_distance_cm"] = round(float(self.calibration.empty_distance_cm), 2)
        scenario = self.last_scenario or {}
        if scenario:
            telemetry.update({
                "scenario_profile": self.scenario_profile,
                "scenario_state": scenario.get("state"),
                "scenario_state_label": scenario.get("state_label"),
                "scenario_confidence": scenario.get("confidence"),
                "scenario_score": scenario.get("score"),
                "scenario_risk_score": scenario.get("risk_score"),
                "scenario_intervention": scenario.get("intervention"),
                "scenario_cp_posterior": scenario.get("cp_probability"),
            })
            for key in ("presence_belief", "restlessness_index", "postural_activity_index", "backrest_angle_deg", "occupancy_count", "occupancy_confidence", "count_mismatch_count", "occupancy_count_trusted", "vacancy_seconds", "doorway_blocked",
                        "focus_score", "sedentary_seconds", "sedentary_alert", "anchor_center_cm", "anchor_halfwidth_cm", "anchor_source", "posture_deviation_cm", "disturbance_active", "presence_confirmed", "presence_candidate_seconds", "away_candidate_seconds"):
                if scenario.get(key) is not None:
                    telemetry["scenario_" + key] = scenario.get(key)
            if scenario.get("energy_mode"):
                telemetry["scenario_energy_mode"] = scenario.get("energy_mode")
        if analysis:
            telemetry.update({
                "filtered_distance": analysis.get("filtered_distance"),
                "presence_code": analysis.get("presence_code", 0),
                "posture_code": analysis.get("posture_code", 0),
                "focus_score": analysis.get("focus_score", 0),
                "sedentary_seconds": round(float(analysis.get("sedentary_seconds") or 0), 1),
                "distance_valid": 1 if analysis.get("distance_valid") else 0,
                "too_close": 1 if analysis.get("too_close") else 0,
                "mount_tilted": 1 if analysis.get("mount_tilted") else 0,
                "alert_music_playing": 1 if self.music_player.active else 0,
            })
        return telemetry

    def build_attributes(self) -> Dict[str, Any]:
        t = self.config.get("thresholds") or {}
        return {
            "firmware_version": "focusmate-bridge/%s" % __version__,
            "device_uid": self.device_uid,
            "online": 1 if self.device_online else 0,
            "poll_interval_ms": int(self.poll_interval_ms),
            "report_interval_ms": int(self.report_interval_ms),
            "presence_max_cm": float(t.get("presence_max_cm", 90.0)),
            "away_min_cm": float(t.get("away_min_cm", 120.0)),
            "too_close_cm": float(t.get("too_close_cm", 35.0)),
            "mount_tilt_warn_deg": float(t.get("mount_tilt_warn_deg", 12.0)),
            "sedentary_minutes": float(t.get("sedentary_minutes", 45.0)),
            "alert_music_enabled": 1 if self.alert_music_enabled else 0,
            "alert_music_cooldown_seconds": float(self.alert_music_cooldown_seconds),
            "alert_music_pattern": self.alert_music_pattern_key,
            "scenario_profile": self.scenario_profile,
            "calibration_status": str((self._calibration_status() or {}).get("status") or "not_calibrated"),
            "fast_distance_enabled": 1 if self.fast_distance_enabled else 0,
            "distance_poll_interval_ms": int(self.fast_distance_interval_ms),
        }

    def _apply_led(self, number: int, on: bool) -> str:
        number = int(number)
        if number == 1:
            result = self.serial.transact(cmd_set_key_state(0, on))
        elif number == 4:
            result = self.serial.transact(cmd_set_key_state(1, on))
        elif number in (2, 3):
            result = self.serial.transact(cmd_set_led(number, on))
        else:
            raise ValueError("led must be 1..4")
        return result.line

    def _apply_led_params(self, params: Dict[str, Any]) -> bool:
        changed = False
        for idx in range(1, 5):
            key = "led%d" % idx
            if key in params:
                self._apply_led(idx, bool(as_onoff(params[key], 0)))
                changed = True
        return changed

    def _update_thresholds(self, params: Dict[str, Any]) -> bool:
        allowed = {"presence_max_cm", "away_min_cm", "too_close_cm", "mount_tilt_warn_deg", "sedentary_minutes", "absence_seconds", "motion_range_cm"}
        updates = {k: params[k] for k in allowed if k in params}
        if not updates:
            return False
        self.analyzer.update_thresholds(updates)
        self.config.setdefault("thresholds", {}).update(updates)
        self.state.set_public_config(self._public_config())
        return True

    def _execute_control(self, req: ControlRequest) -> Dict[str, Any]:
        method = req.method
        params = req.params or {}
        if not self.serial.is_open and method not in ("query_all", "cancel_calibration", "calibration_status", "reset_occupancy"):
            raise SerialGatewayError("serial port is not connected")

        if req.kind == "attr_set":
            changed = False
            if "report_interval_ms" in params:
                self.report_interval_ms = clamp_int(params.get("report_interval_ms"), 500, 60000, self.report_interval_ms)
                changed = True
            if "poll_interval_ms" in params:
                self.poll_interval_ms = clamp_int(params.get("poll_interval_ms"), 200, 60000, self.poll_interval_ms)
                changed = True
            if self._update_thresholds(params):
                changed = True
            if "alert_music_enabled" in params:
                self.alert_music_enabled = bool(as_onoff(params.get("alert_music_enabled"), 1))
                changed = True
            if "alert_music_cooldown_seconds" in params:
                self.alert_music_cooldown_seconds = max(0.0, float(params.get("alert_music_cooldown_seconds")))
                changed = True
            if "alert_music_pattern" in params:
                self.alert_music_pattern_key = str(params.get("alert_music_pattern") or self.alert_music_pattern_key)
                changed = True
            if self._apply_led_params(params):
                changed = True
            if not changed:
                return {"ok": True, "message": "no writable attribute matched"}
            if self.mqtt.connected:
                self.mqtt.publish_attributes(self.build_attributes())
            return {"ok": True, "message": "attributes applied"}

        if req.kind == "tele_ctrl":
            changed = self._apply_led_params(params)
            if "report_interval_ms" in params:
                self.report_interval_ms = clamp_int(params.get("report_interval_ms"), 500, 60000, self.report_interval_ms)
                changed = True
            if "poll_interval_ms" in params:
                self.poll_interval_ms = clamp_int(params.get("poll_interval_ms"), 200, 60000, self.poll_interval_ms)
                changed = True
            if self._update_thresholds(params):
                changed = True
            return {"ok": True, "message": "telemetry control applied" if changed else "no supported key"}

        if req.kind == "attr_get":
            if self.mqtt.connected:
                self.mqtt.publish_attributes(self.build_attributes())
            return {"ok": True, "message": "attributes published"}

        if method == "beep":
            ms = clamp_int(params.get("ms", params.get("duration", 200)), 1, 2000, 200)
            result = self.serial.transact(cmd_beep(ms))
            return {"ok": True, "message": result.line}
        if method == "set_led":
            number = params.get("led", params.get("n", params.get("number")))
            value = params.get("value", params.get("on", params.get("state", 0)))
            line = self._apply_led(int(number), bool(as_onoff(value, 0)))
            return {"ok": True, "message": line}
        if method == "set_led_all":
            value = params.get("value", params.get("on", params.get("state", 0)))
            result = self.serial.transact(cmd_set_led_all(bool(as_onoff(value, 0))))
            return {"ok": True, "message": result.line}
        if method == "play_alert_music":
            if self.music_player.active:
                return {"ok": True, "message": "alert music already playing"}
            started = self.start_alert_music("manual", force=True)
            return {"ok": bool(started), "message": "alert music started" if started else "alert music unavailable"}
        if method == "get_sensor":
            sensor = str(params.get("sensor", params.get("name", "DIST"))).upper()
            result = self.serial.transact("GET %s" % sensor)
            return {"ok": True, "message": result.line}
        if method == "query_all":
            self._force_poll = True
            return {"ok": True, "message": "poll scheduled"}
        if method == "reset":
            result = self.serial.transact(cmd_reset(), timeout=1.2)
            return {"ok": True, "message": result.line}
        if method == "set_report_interval":
            self.report_interval_ms = clamp_int(params.get("interval_ms", params.get("value")), 500, 60000, self.report_interval_ms)
            return {"ok": True, "message": "report_interval_ms=%d" % self.report_interval_ms}
        if method == "set_poll_interval":
            self.poll_interval_ms = clamp_int(params.get("interval_ms", params.get("value")), 200, 60000, self.poll_interval_ms)
            return {"ok": True, "message": "poll_interval_ms=%d" % self.poll_interval_ms}
        if method == "start_calibration":
            if self._calibration_capture is not None:
                return {"ok": False, "error": "CALIBRATION_ACTIVE", "message": "empty-scene calibration is already capturing"}
            try:
                duration = max(5.0, min(30.0, float(params.get("duration_seconds", 8.0))))
            except Exception:
                duration = 8.0
            self._calibration_capture = {"started": time.monotonic(), "duration": duration, "samples": []}
            self.state.set_calibration(self._calibration_status())
            self.state.add_event("calibration", "Empty-scene calibration started", {"duration_seconds": duration, "profile": self.scenario_profile})
            return {"ok": True, "message": "empty-scene calibration capturing for %.1fs" % duration}
        if method == "start_seated_calibration":
            if self._calibration_capture is not None:
                return {"ok": False, "error": "CALIBRATION_ACTIVE", "message": "a calibration capture is already running"}
            try:
                duration = max(10.0, min(40.0, float(params.get("duration_seconds", 20.0))))
            except Exception:
                duration = 20.0
            self._calibration_capture = {"started": time.monotonic(), "duration": duration, "samples": [], "kind": "seated"}
            self.state.set_calibration(self._calibration_status())
            self.state.add_event("calibration", "Seated-reference calibration started", {"duration_seconds": duration, "profile": self.scenario_profile})
            return {"ok": True, "message": "seated-reference calibration capturing for %.1fs — work naturally" % duration}
        if method == "cancel_calibration":
            if self._calibration_capture is None:
                return {"ok": True, "message": "no calibration capture active"}
            self._calibration_capture = None
            self.state.set_calibration(self._calibration_status())
            self.state.add_event("calibration", "Empty-scene calibration cancelled", {"profile": self.scenario_profile})
            return {"ok": True, "message": "calibration capture cancelled"}
        if method == "reset_occupancy":
            count = clamp_int(params.get("count", 0), 0, 20, 0)
            self.scenario_engine.reset_occupancy(count)
            self.state.add_event("control", "RoomPulse occupancy counter reset", {"count": count, "profile": self.scenario_profile})
            return {"ok": True, "message": "occupancy counter reset to %d" % count, "occupancy_count": count}
        if method == "ai_analyze":
            result = self.ai_layer.request_manual(str(params.get("reason") or "manual"))
            if result.get("ok"):
                self.state.add_event("ai", "Manual AI analysis requested", {})
            return result
        if method == "calibration_status":
            return {"ok": True, "calibration": self._calibration_status()}
        if self._apply_led_params(params):
            return {"ok": True, "message": "led parameters applied"}
        return {"ok": False, "error": "UNSUPPORTED_METHOD", "message": "unsupported: %s" % method}

    def _process_control_queue(self) -> None:
        while True:
            try:
                req = self.control_queue.get_nowait()
            except queue.Empty:
                return
            try:
                response = self._execute_control(req)
            except Exception as exc:
                response = {"ok": False, "error": "CONTROL_FAILED", "message": str(exc)}

            self.state.add_event("control", req.method or req.kind, {
                "kind": req.kind,
                "ok": bool(response.get("ok")),
                "message": response.get("message") or response.get("error") or "",
            })

            if req.kind == "command" and req.mid and self.mqtt.connected:
                self.mqtt.command_response(
                    req.mid,
                    0 if response.get("ok") else 1,
                    str(response.get("message") or response.get("error") or ""),
                    method=req.method,
                    errcode=None if response.get("ok") else str(response.get("error") or "CONTROL_FAILED"),
                )
            elif req.kind == "attr_set" and req.mid and self.mqtt.connected:
                self.mqtt.attr_set_response(
                    req.mid,
                    0 if response.get("ok") else 1,
                    str(response.get("message") or response.get("error") or ""),
                    errcode=None if response.get("ok") else str(response.get("error") or "CONTROL_FAILED"),
                )

            if req.kind == "local":
                req.response = response
                req.done.set()

    def run(self) -> int:
        self.start()
        next_poll = 0.0
        next_report = time.monotonic() + 1.0
        try:
            while not self.stop_event.is_set():
                loop_start = time.monotonic()
                self._process_control_queue()
                self.music_player.tick(self._send_music_note)

                now = time.monotonic()
                if self._force_poll or now >= next_poll:
                    self._force_poll = False
                    self._poll_once()
                    frame_interval_ms = self.fast_distance_interval_ms if self.fast_distance_enabled else self.poll_interval_ms
                    next_poll = time.monotonic() + frame_interval_ms / 1000.0

                mqtt_connected = self.mqtt.connected
                if mqtt_connected != self._mqtt_was_connected:
                    self.state.set_connection("mqtt", mqtt_connected, "connected" if mqtt_connected else "disconnected")
                    self._mqtt_was_connected = mqtt_connected
                    if mqtt_connected:
                        self.mqtt.publish_attributes(self.build_attributes())

                if now >= next_report and self.uplink is not None:
                    uplink_telemetry = self.build_telemetry()
                    if uplink_telemetry:
                        self.uplink.submit(uplink_telemetry)
                if mqtt_connected and now >= next_report:
                    telemetry = self.build_telemetry()
                    if telemetry:
                        self.mqtt.publish_telemetry(telemetry)
                    if time.monotonic() - self._last_attr_report > 15.0:
                        self.mqtt.publish_attributes(self.build_attributes())
                        self._last_attr_report = time.monotonic()
                if now >= next_report:
                    next_report = time.monotonic() + self.report_interval_ms / 1000.0

                # Sleep until the next scheduled frame instead of using a fixed
                # 200 ms tick. A fixed tick can just miss a 250 ms fast-distance
                # deadline and turn the effective period into ~400 ms.
                self.stop_event.wait(compute_loop_wait(time.monotonic(), next_poll, self._force_poll))
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
        return 0


def probe(config: Dict[str, Any]) -> Dict[str, Any]:
    serial_cfg = config.get("serial") or {}
    gateway = SerialGateway(str(serial_cfg.get("port") or "auto"), int(serial_cfg.get("baud") or 115200))
    port = gateway.open()
    try:
        sample = gateway.sample(include_motion=True)
        sample["opened_port"] = port
        sample["ping"] = gateway.ping()
        return sample
    finally:
        gateway.close()


def default_config_path() -> Path:
    local = PROJECT_ROOT / "config.local.json"
    if local.exists():
        return local
    return PROJECT_ROOT / "config.example.json"


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="FocusMate STC32 -> ThingsPanel bridge")
    parser.add_argument("--config", default=str(default_config_path()), help="path to config JSON")
    parser.add_argument("--probe", action="store_true", help="query the sensor once and print sanitized JSON; do not start services")
    parser.add_argument("--local-only", action="store_true", help="disable MQTT even if configured")
    parser.add_argument("--no-dashboard", action="store_true", help="disable localhost dashboard")
    args = parser.parse_args(argv)

    config_path = Path(args.config).expanduser().resolve()
    config = load_config(config_path)
    if args.probe:
        try:
            print(json.dumps(probe(config), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 2

    bridge = FocusMateBridge(config, local_only=args.local_only, no_dashboard=args.no_dashboard)

    def handle_signal(signum: int, frame: Any) -> None:
        bridge.stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    return bridge.run()


if __name__ == "__main__":
    sys.exit(main())
