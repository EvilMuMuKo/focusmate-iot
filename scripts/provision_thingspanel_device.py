#!/usr/bin/env python3
"""Provision or reuse a ThingsPanel device and write config.local.json.

Secrets policy:
  * Read the ThingsPanel API key from THINGSPANEL_API_KEY or --api-key-file.
  * Never print the API key or MQTT voucher.
  * Write the generated local config with mode 0600; config.local.json is gitignored.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, Optional


def request(base: str, key: str, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = None
    headers = {"x-api-key": key, "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base.rstrip("/") + "/api/v1" + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8", "replace")
            payload = json.loads(text) if text else {}
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(text)
        except Exception:
            payload = {"raw": text[:500]}
        raise RuntimeError("%s %s failed HTTP %s: %s" % (method, path, exc.code, payload.get("message") or payload.get("raw")))
    if payload.get("code") != 200:
        raise RuntimeError("%s %s failed code=%s message=%s" % (method, path, payload.get("code"), payload.get("message")))
    return payload.get("data") or {}


def read_api_key(args: argparse.Namespace) -> str:
    if os.environ.get("THINGSPANEL_API_KEY"):
        return os.environ["THINGSPANEL_API_KEY"].strip()
    if args.api_key_file:
        text = pathlib.Path(args.api_key_file).expanduser().read_text(encoding="utf-8").strip()
        if text.startswith("{"):
            data = json.loads(text)
            for key in ("thingspanel_api_key", "api_key", "x_api_key"):
                if data.get(key):
                    return str(data[key]).strip()
        return text.splitlines()[0].strip()
    raise SystemExit("Missing API key: set THINGSPANEL_API_KEY or pass --api-key-file")


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision FocusMate device in ThingsPanel")
    parser.add_argument("--base-url", required=True, help="ThingsPanel base URL, e.g. http://<ECS_IP>:8080")
    parser.add_argument("--device-config-id", required=True, help="ThingsPanel device_config_id for the MQTT terminal template")
    parser.add_argument("--device-number", required=True, help="Device number, normally the MCU UID")
    parser.add_argument("--name", default="", help="Device display name")
    parser.add_argument("--label", default="focusmate,desktop")
    parser.add_argument("--location", default="")
    parser.add_argument("--output", default="config.local.json")
    parser.add_argument("--api-key-file", default="")
    parser.add_argument("--force", action="store_true", help="overwrite existing output config")
    args = parser.parse_args()

    output = pathlib.Path(args.output).expanduser().resolve()
    if output.exists() and not args.force:
        raise SystemExit("%s already exists; pass --force to overwrite" % output)
    api_key = read_api_key(args)
    base = args.base_url.rstrip("/")
    device_number = args.device_number.strip()
    name = args.name or ("FocusMate-STC32-" + device_number)

    listing = request(base, api_key, "GET", "/device?page=1&page_size=100")
    rows = (listing or {}).get("list") or []
    device_id = ""
    action = "create"
    for row in rows:
        if row.get("device_number") == device_number or row.get("name") == name:
            device_id = row.get("id") or ""
            action = "reuse"
            break

    if not device_id:
        body = {
            "name": name,
            "label": args.label,
            "device_config_id": args.device_config_id,
            "access_way": "A",
            "device_number": device_number,
        }
        if args.location:
            body["location"] = args.location
        created = request(base, api_key, "POST", "/device", body)
        device_id = created.get("id") or ""

    detail = request(base, api_key, "GET", "/device/detail/" + device_id)
    if detail.get("device_number") != device_number:
        request(base, api_key, "PUT", "/device", {
            "id": device_id,
            "name": name,
            "device_number": device_number,
            "label": args.label,
            "description": "FocusMate desktop presence/environment sensor node",
        })
        detail = request(base, api_key, "GET", "/device/detail/" + device_id)

    voucher = json.loads(detail.get("voucher") or "{}")
    if not voucher.get("username"):
        raise RuntimeError("Device voucher is missing; inspect the device in ThingsPanel")

    client_id = "mqtt_" + device_id.replace("-", "")[:12]
    try:
        connect_info = request(base, api_key, "GET", "/device/connect/info?device_id=" + device_id)
        for key, value in connect_info.items():
            if "ClientID" in str(key) and isinstance(value, str) and value:
                client_id = value
    except Exception:
        pass

    config = {
        "schema_version": 1,
        "device": {"name": name, "expected_uid": device_number, "platform_device_id": device_id},
        "serial": {"port": "auto", "baud": 115200},
        "mqtt": {
            "host": base.split("//", 1)[-1].split(":", 1)[0],
            "port": 1883,
            "username": voucher.get("username", ""),
            "password": voucher.get("password", ""),
            "device_number": device_number,
            "client_id": client_id,
            "keepalive": 30,
        },
        "cloud": {"thingspanel_base_url": base, "device_config_id": args.device_config_id},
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
            "too_close_hysteresis_cm": 3.0,
            "presence_confirm_seconds": 1.6,
            "warning_confirm_seconds": 2.2,
        },
        "alert_music": {
            "enabled": 0,
            "pattern": "senbonzakura_warning",
            "cooldown_seconds": 25,
            "tone_command_enabled": 0,
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(output, 0o600)
    print(json.dumps({
        "ok": True,
        "action": action,
        "device_id": device_id,
        "device_number": detail.get("device_number"),
        "config": str(output),
        "voucher": "written_to_local_config_not_printed",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
