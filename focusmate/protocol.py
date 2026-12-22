# -*- coding: utf-8 -*-
"""iot-dev/STC32 USB CDC text protocol helpers.

The MCU protocol is command-response based:
    host:  GET DIST\r\n
    node:  DATA DIST d=42.5\r\n

Response forms documented by the course firmware:
    OK <content>          successful command/control response
    DATA <TYPE> k=v ...   measurement response
    ERR <code> <msg>      error response
"""
from __future__ import annotations

from typing import Any, Dict, Optional


def build_command(text: str) -> bytes:
    return (text.strip() + "\r\n").encode("ascii", "ignore")


def _num(value: str) -> Any:
    try:
        low = value.lower()
        if low.startswith("0x"):
            return int(value, 16)
        if "." in value or "e" in low:
            return float(value)
        return int(value)
    except Exception:
        try:
            return float(value)
        except Exception:
            return value


def parse_line(line: str) -> Optional[Dict[str, Any]]:
    line = line.strip()
    if not line:
        return None
    upper = line.upper()
    result: Dict[str, Any] = {"kind": "raw", "type": "", "fields": {}, "text": line}

    if upper.startswith("DATA"):
        tokens = line.split()
        if len(tokens) >= 2:
            result["kind"] = "data"
            result["type"] = tokens[1].upper()
            for item in tokens[2:]:
                if "=" not in item:
                    continue
                key, value = item.split("=", 1)
                if key.lower() in ("id", "uid", "chipid", "sn"):
                    result["fields"][key] = value
                else:
                    result["fields"][key] = _num(value)
        return result

    if upper.startswith("OK"):
        result["kind"] = "ok"
        rest = line[2:].strip()
        result["msg"] = rest
        tokens = rest.split()
        if tokens:
            result["type"] = tokens[0].upper()
            for item in tokens[1:]:
                if "=" in item:
                    key, value = item.split("=", 1)
                    result["fields"][key] = _num(value)
        return result

    if upper.startswith("ERR"):
        result["kind"] = "err"
        tokens = line.split()
        try:
            result["code"] = int(tokens[1]) if len(tokens) >= 2 else -1
        except Exception:
            result["code"] = -1
        result["msg"] = " ".join(tokens[2:]) if len(tokens) > 2 else ""
        return result

    return result


def cmd_get(what: str) -> str:
    return "GET %s" % what.upper()


def cmd_status() -> str:
    return "STATUS"


def cmd_ping() -> str:
    return "PING"


def cmd_set_led(number: int, on: bool) -> str:
    return "SET LED %d %d" % (int(number), 1 if on else 0)


def cmd_set_key_state(number: int, on: bool) -> str:
    return "SET KSTATE %d %d" % (int(number), 1 if on else 0)


def cmd_set_led_all(on: bool) -> str:
    return "SET LEDALL %d" % (1 if on else 0)


def cmd_beep(milliseconds: int) -> str:
    return "BEEP %d" % max(1, int(milliseconds))


def cmd_reset() -> str:
    return "RESET"
