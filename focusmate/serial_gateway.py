# -*- coding: utf-8 -*-
"""Synchronous USB CDC gateway for the iot-dev/STC32 sensor node."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

import serial
from serial.tools import list_ports

from .protocol import build_command, cmd_get, cmd_ping, cmd_status, parse_line


@dataclass
class SerialTransaction:
    command: str
    line: str
    parsed: Dict[str, Any]
    latency_ms: float


class SerialGatewayError(RuntimeError):
    pass


class SerialGateway:
    """Owns the serial port and executes command-response transactions.

    The course firmware does not stream measurements spontaneously. A synchronous
    owner is therefore simpler and safer than a reader thread: every response is
    correlated with the command that caused it.
    """

    def __init__(self, port: str = "auto", baud: int = 115200, timeout: float = 0.35):
        self.requested_port = port
        self.baud = int(baud)
        self.timeout = float(timeout)
        self.port: Optional[str] = None
        self.serial: Optional[serial.Serial] = None
        # Ports that produced no valid sensor traffic or a wrong UID are
        # avoided on re-detection. Entries expire so a re-enumerating device
        # can still be rediscovered if its path changes back.
        self.port_blacklist: Dict[str, float] = {}

    def blacklist_port(self, port: Optional[str], seconds: float = 45.0) -> None:
        if port:
            self.port_blacklist[port] = time.monotonic() + float(seconds)

    def _blacklisted(self, device: str) -> bool:
        expiry = self.port_blacklist.get(device)
        if expiry is None:
            return False
        if time.monotonic() > expiry:
            self.port_blacklist.pop(device, None)
            return False
        return True

    @staticmethod
    def list_ports() -> List[Dict[str, str]]:
        rows = []
        for p in list_ports.comports():
            rows.append({
                "device": p.device,
                "description": p.description or "",
                "manufacturer": getattr(p, "manufacturer", "") or "",
                "product": getattr(p, "product", "") or "",
                "vid": getattr(p, "vid", None),
                "pid": getattr(p, "pid", None),
            })
        return rows

    # System noise ports that must never be opened as sensor links. macOS
    # exposes cu.debug-console / cu.incoming and bluetooth serial artifacts in
    # the same namespace; grabbing them silently wedges the data pipeline.
    NEVER_DEVICES = ("debug-console", "incoming", "bluetooth", "wlan")

    @classmethod
    def detect_port(cls, blacklist: Optional[Dict[str, float]] = None) -> Optional[str]:
        rows = cls.list_ports()
        def score(row: Dict[str, Any]) -> int:
            text = " ".join(str(row.get(k) or "") for k in ("device", "description", "manufacturer", "product")).lower()
            value = 0
            if "usbmodem" in row.get("device", "").lower():
                value += 4
            if "stc" in text:
                value += 5
            if row.get("vid") == 0x34BF:
                value += 8
            if "usb serial" in text:
                value += 2
            return value
        candidates = []
        for row in rows:
            device = row.get("device", "")
            lowered = device.lower()
            if any(tag in lowered for tag in cls.NEVER_DEVICES):
                continue
            if blacklist and device in blacklist and time.monotonic() < blacklist[device]:
                continue
            candidates.append((score(row), row))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        best_score, best = candidates[0]
        # No blind fallback: a low-confidence port is worse than no port,
        # because opening the wrong device makes the pipeline silently dead.
        return best["device"] if best_score >= 2 else None

    def open(self) -> str:
        self.close()
        port = self.requested_port
        if not port or port == "auto":
            detected = self.detect_port(blacklist=self.port_blacklist)
            if not detected:
                raise SerialGatewayError("no USB serial port found")
            port = detected
        self.serial = serial.Serial(port=port, baudrate=self.baud, timeout=self.timeout, write_timeout=1.0)
        self.port = port
        # Some USB CDC MCUs need a short settling window after open.
        time.sleep(0.08)
        return port

    def close(self) -> None:
        ser = self.serial
        self.serial = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    @property
    def is_open(self) -> bool:
        try:
            return self.serial is not None and bool(self.serial.is_open)
        except Exception:
            return False

    def transact(self, command: str, timeout: Optional[float] = None) -> SerialTransaction:
        if not self.is_open or self.serial is None:
            raise SerialGatewayError("serial port is not open")
        deadline = time.monotonic() + float(timeout if timeout is not None else max(0.6, self.timeout * 2))
        started = time.monotonic()
        ser = self.serial
        try:
            try:
                ser.reset_input_buffer()
            except Exception:
                pass
            ser.write(build_command(command))
            ser.flush()
            while time.monotonic() < deadline:
                raw = ser.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                parsed = parse_line(line)
                if parsed is None:
                    continue
                return SerialTransaction(
                    command=command,
                    line=line,
                    parsed=parsed,
                    latency_ms=(time.monotonic() - started) * 1000.0,
                )
        except (serial.SerialException, OSError) as exc:
            raise SerialGatewayError(str(exc)) from exc
        raise TimeoutError("timeout waiting for response to %s" % command)

    def ping(self) -> bool:
        try:
            result = self.transact(cmd_ping(), timeout=0.7)
            return result.parsed.get("kind") == "ok"
        except Exception:
            return False

    @staticmethod
    def _merge_fields(target: Dict[str, Any], typ: str, fields: Dict[str, Any]) -> None:
        if typ == "UID":
            target["uid"] = str(fields.get("id") or fields.get("uid") or "")
        elif typ == "TEMP":
            target["temperature"] = fields.get("t")
            target["humidity"] = fields.get("h")
        elif typ == "PRESS":
            target["pressure"] = fields.get("p")
            target["altitude"] = fields.get("alt")
        elif typ == "DIST":
            target["distance"] = fields.get("d")
        elif typ == "ACC":
            target["accel_x"] = fields.get("x")
            target["accel_y"] = fields.get("y")
            target["accel_z"] = fields.get("z")
        elif typ == "GYRO":
            target["gyro_x"] = fields.get("x")
            target["gyro_y"] = fields.get("y")
            target["gyro_z"] = fields.get("z")
        elif typ == "EULER":
            target["roll"] = fields.get("roll")
            target["pitch"] = fields.get("pitch")
            target["yaw"] = fields.get("yaw")
            target["gimbal_lock"] = fields.get("gl")
        elif typ == "KEY":
            target["key0"] = fields.get("k0")
            target["key1"] = fields.get("k1")
            target["ks0"] = fields.get("s0")
            target["ks1"] = fields.get("s1")
        elif typ == "STATUS":
            mask = fields.get("led")
            if mask is not None:
                target["led_mask"] = mask
                for idx in range(4):
                    target["led%d" % (idx + 1)] = 1 if (int(mask) >> idx) & 1 else 0
            target["beep"] = fields.get("beep")
            target["imu_ok"] = fields.get("imu")
            target["env_ok"] = fields.get("env")
            if fields.get("key0") is not None:
                target["key0"] = fields.get("key0")
            if fields.get("key1") is not None:
                target["key1"] = fields.get("key1")

    def sample_distance_fast(self) -> Dict[str, Any]:
        """Poll only the ultrasonic channel for high-rate doorway/event inference."""
        sample: Dict[str, Any] = {
            "sample_ts": time.time(),
            "port": self.port,
            "errors": {},
            "query_latencies_ms": {},
        }
        try:
            result = self.transact(cmd_get("DIST"), timeout=0.35)
            sample["query_latencies_ms"]["distance"] = round(result.latency_ms, 2)
            parsed = result.parsed
            if parsed.get("kind") == "err":
                sample["errors"]["distance"] = {"code": parsed.get("code"), "message": parsed.get("msg"), "raw": result.line}
                sample["distance"] = None
                sample["distance_error"] = parsed.get("msg") or "ERR"
            elif parsed.get("kind") in {"ok", "data"}:
                self._merge_fields(sample, parsed.get("type", ""), parsed.get("fields", {}))
            else:
                sample["errors"]["distance"] = {"message": "unparsed response", "raw": result.line}
        except TimeoutError as exc:
            sample["errors"]["distance"] = {"message": str(exc)}
            sample["hard_failure_count"] = 1
            raise
        return sample

    def sample(self, include_motion: bool = True) -> Dict[str, Any]:
        """Poll one complete measurement frame.

        Individual sensor failures are preserved in `errors`; a hard serial failure
        raises SerialGatewayError/TimeoutError so the caller can reconnect.
        """
        commands: List[Tuple[str, str]] = [
            ("uid", cmd_get("UID")),
            ("environment", cmd_get("TEMP")),
            ("pressure", cmd_get("PRESS")),
            ("distance", cmd_get("DIST")),
            ("euler", cmd_get("EULER")),
            ("keys", cmd_get("KEY")),
            ("status", cmd_status()),
        ]
        if include_motion:
            commands.insert(4, ("accel", cmd_get("ACC")))
            commands.insert(5, ("gyro", cmd_get("GYRO")))

        sample: Dict[str, Any] = {
            "sample_ts": time.time(),
            "port": self.port,
            "errors": {},
            "query_latencies_ms": {},
        }
        hard_failures = 0
        for label, command in commands:
            try:
                result = self.transact(command, timeout=0.9 if label == "distance" else 0.65)
                sample["query_latencies_ms"][label] = round(result.latency_ms, 2)
                parsed = result.parsed
                if parsed.get("kind") == "err":
                    sample["errors"][label] = {"code": parsed.get("code"), "message": parsed.get("msg"), "raw": result.line}
                    if label == "distance":
                        # NO_ECHO is meaningful: no sufficiently reflective target in range.
                        sample["distance"] = None
                        sample["distance_error"] = parsed.get("msg") or "ERR"
                elif parsed.get("kind") == "ok":
                    self._merge_fields(sample, parsed.get("type", ""), parsed.get("fields", {}))
                    if parsed.get("type") == "PONG":
                        sample["pong"] = True
                elif parsed.get("kind") == "data":
                    self._merge_fields(sample, parsed.get("type", ""), parsed.get("fields", {}))
                else:
                    sample["errors"][label] = {"message": "unparsed response", "raw": result.line}
            except TimeoutError as exc:
                hard_failures += 1
                sample["errors"][label] = {"message": str(exc)}
            except Exception as exc:
                hard_failures += 1
                sample["errors"][label] = {"message": str(exc)}
                if hard_failures >= 3:
                    raise
        sample["hard_failure_count"] = hard_failures
        return sample
