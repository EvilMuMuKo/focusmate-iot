#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FocusMate cloud relay — bridges MQTT telemetry to a read-only HTTPS API
for the GitHub Pages PWA, and forwards key events as Web Push notifications.

Design contracts:
- /api/state output mirrors the local bridge snapshot shape so the Pages
  frontend renders through the SAME pipeline with zero adaptation.
- Read-only: no control path exists here by design.
- Token gate is honesty, not security theatre: it stops casual access, and
  we say so. Nothing sensitive beyond presence telemetry is exposed.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import ssl
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, parse_qs

import paho.mqtt.client as mqtt

STATE: Dict[str, Any] = {
    "started_at": time.time(),
    "raw": {},
    "analysis": {},
    "scenario": {},
    "connections": {"cloud_relay": {"connected": True, "detail": "relay"}, "mqtt": {"connected": False, "detail": "connecting"}},
    "config_public": {},
    "calibration": {"status": "unknown"},
    "ai": {"enabled": False, "status": "cloud_remote", "note": "AI analysis runs on the home bridge; cloud exposes telemetry only"},
    "series": [],
    "events": [],
    "server_ts": time.time(),
    "cloud": True,
}
LOCK = threading.RLock()
SERIES: deque = deque(maxlen=360)
EVENTS: deque = deque(maxlen=60)
LAST_TELEMETRY_AT: float = 0.0

SUBSCRIPTIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "push_subscriptions.json")
VAPID_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vapid.json")

# ------------- push notification rules (deliberately conservative) -------------
NOTIFY_RULES = {
    # sedentary threshold breach is the product's core intervention
    "sedentary": {"cooldown_seconds": 1500, "title": "久坐提醒", "body": "已经连续坐了挺久了,起来活动一两分钟吧"},
    # returning after a confirmed absence is a gentle re-engagement moment
    "return": {"cooldown_seconds": 1800, "title": "欢迎回来", "body": "检测到你回到座位,专注计时继续"},
}
_last_notify: Dict[str, float] = {}


def load_json_file(path: str, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def save_json_file(path: str, obj: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    os.replace(tmp, path)


def vapid_keys() -> Dict[str, str]:
    keys = load_json_file(VAPID_FILE, None)
    if keys and keys.get("public_key") and keys.get("private_key"):
        return keys
    try:
        from pywebpush import webpush  # noqa: F401 — just checking availability
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        import base64
        priv = ec.generate_private_key(ec.SECP256R1())
        priv_bytes = priv.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        pub_bytes = priv.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        keys = {
            "private_key": base64.urlsafe_b64encode(priv_bytes).decode().rstrip("="),
            "public_key": base64.urlsafe_b64encode(pub_bytes).decode().rstrip("="),
        }
        save_json_file(VAPID_FILE, keys)
        return keys
    except Exception as exc:
        print("VAPID generation failed (need cryptography lib):", exc)
        return {"private_key": "", "public_key": ""}


def send_push(kind: str) -> None:
    now = time.time()
    rule = NOTIFY_RULES.get(kind)
    if not rule:
        return
    if now - _last_notify.get(kind, 0) < rule["cooldown_seconds"]:
        return
    subs = load_json_file(SUBSCRIPTIONS_FILE, [])
    if not subs:
        return
    keys = vapid_keys()
    if not keys.get("private_key"):
        return
    try:
        from pywebpush import webpush, WebPushException
    except Exception:
        print("pywebpush not installed; push disabled")
        return
    payload = json.dumps({"title": rule["title"], "body": rule["body"], "tag": "fm-" + kind, "url": "./"}, ensure_ascii=False)
    dead: List[int] = []
    sent = 0
    for idx, sub in enumerate(subs):
        try:
            webpush(
                subscription_info=sub,
                data=payload,
                vapid_private_key=keys["private_key"],
                vapid_claims={"sub": "mailto:focusmate@localhost"},
            )
            sent += 1
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):
                dead.append(idx)
            else:
                print("push error:", str(exc)[:120])
    if dead:
        subs = [s for i, s in enumerate(subs) if i not in dead]
        save_json_file(SUBSCRIPTIONS_FILE, subs)
    if sent:
        _last_notify[kind] = now
        print("push sent:", kind, "to", sent, "subscription(s)")


def _bool01(value: Any) -> bool:
    return str(value) in ("1", "true", "True", "1.0")


def ingest_telemetry(payload: Dict[str, Any]) -> None:
    global LAST_TELEMETRY_AT
    now = time.time()
    with LOCK:
        LAST_TELEMETRY_AT = now
        p = payload
        raw = {
            "sample_ts": now,
            "distance": p.get("distance"), "temperature": p.get("temperature"),
            "humidity": p.get("humidity"), "pressure": p.get("pressure"),
            "roll": p.get("roll"), "pitch": p.get("pitch"), "yaw": p.get("yaw"),
        }
        scenario = {
            "state": p.get("scenario_state"),
            "state_label": p.get("scenario_state_label"),
            "confidence": p.get("scenario_confidence"),
            "score": p.get("scenario_score"),
            "focus_score": p.get("scenario_focus_score") if p.get("scenario_focus_score") is not None else p.get("scenario_score"),
            "risk_score": p.get("scenario_risk_score"),
            "intervention": p.get("scenario_intervention"),
            "presence_belief": p.get("scenario_presence_belief"),
            "presence_confirmed": _bool01(p.get("scenario_presence_confirmed")) if p.get("scenario_presence_confirmed") is not None else None,
            "sedentary_seconds": p.get("scenario_sedentary_seconds"),
            "sedentary_alert": _bool01(p.get("scenario_sedentary_alert")) if p.get("scenario_sedentary_alert") is not None else False,
            "anchor_center_cm": p.get("scenario_anchor_center_cm"),
            "anchor_halfwidth_cm": p.get("scenario_anchor_halfwidth_cm"),
            "anchor_source": p.get("scenario_anchor_source"),
            "posture_deviation_cm": p.get("scenario_posture_deviation_cm"),
            "disturbance_active": _bool01(p.get("scenario_disturbance_active")) if p.get("scenario_disturbance_active") is not None else False,
        }
        STATE["raw"] = raw
        STATE["scenario"] = {k: v for k, v in scenario.items() if v is not None}
        STATE["server_ts"] = now
        STATE["connections"]["mqtt"] = {"connected": True, "detail": "telemetry flowing"}
        STATE["calibration"] = {"status": "loaded" if p.get("calibration_empty_distance_cm") else "unknown",
                                "empty_distance_cm": p.get("calibration_empty_distance_cm"),
                                "capturing": bool(p.get("calibration_capturing"))}
        SERIES.append({
            "ts": now, "distance": p.get("distance"), "filtered_distance": p.get("filtered_distance"),
            "roll": p.get("roll"), "pitch": p.get("pitch"),
            "scenario_state": p.get("scenario_state"), "scenario_score": p.get("scenario_score"),
        })
        STATE["series"] = list(SERIES)[-120:]
        # sedentary alert edge → push
        if scenario["sedentary_alert"] and not getattr(ingest_telemetry, "_prev_sed_alert", False):
            threading.Thread(target=send_push, args=("sedentary",), daemon=True).start()
        ingest_telemetry._prev_sed_alert = bool(scenario["sedentary_alert"])


def ingest_event(payload: Dict[str, Any]) -> None:
    now = time.time()
    method = str(payload.get("method") or "event")
    params = payload.get("params") or {}
    with LOCK:
        EVENTS.appendleft({"ts": now, "level": "info", "message": method, "params": params})
        STATE["events"] = list(EVENTS)[:40]
    # return-after-absence push: scenario state flips to a seated state
    if method == "scenario_state_change":
        new_state = str(params.get("state") or "")
        if new_state in ("present", "active_focus"):
            threading.Thread(target=send_push, args=("return",), daemon=True).start()


class RelayHandler(BaseHTTPRequestHandler):
    server_version = "FocusMateRelay/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "content-type,x-fm-token")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")

    def _json(self, obj: Any, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _token_ok(self) -> bool:
        expected = getattr(self.server, "relay_token", "")  # type: ignore[attr-defined]
        if not expected:
            return True
        query = parse_qs(urlparse(self.path).query)
        provided = (query.get("token") or [""])[0] or self.headers.get("x-fm-token", "")
        return provided == expected

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            self._json({"ok": True, "ts": time.time(), "telemetry_age_seconds": round(time.time() - LAST_TELEMETRY_AT, 1) if LAST_TELEMETRY_AT else None})
            return
        if path == "/api/push/vapid-key":
            self._json({"ok": True, "public_key": vapid_keys().get("public_key", "")})
            return
        if path == "/api/state":
            if not self._token_ok():
                self._json({"ok": False, "error": "unauthorized"}, status=401)
                return
            with LOCK:
                snap = copy.deepcopy(STATE)
                snap["server_ts"] = time.time()
                snap["telemetry_age_seconds"] = round(time.time() - LAST_TELEMETRY_AT, 1) if LAST_TELEMETRY_AT else None
            self._json(snap)
            return
        self._json({"ok": False, "error": "not_found"}, status=404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/ingest":
            # bridge uplink: same JSON shape as devices/telemetry MQTT payload.
            # this path exists because the bridge's home network filters
            # non-standard outbound ports — HTTPS on 443 is the only reliable
            # way out, so telemetry arrives here instead of via the broker.
            if not self._token_ok():
                self._json({"ok": False, "error": "unauthorized"}, status=401)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > 65536:
                    raise ValueError("payload too large")
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict) or body.get("distance") is None and not body.get("scenario_state"):
                    raise ValueError("not a telemetry payload")
                ingest_telemetry(body)
                with LOCK:
                    STATE["connections"]["mqtt"] = {"connected": True, "detail": "https ingest uplink"}
                self._json({"ok": True, "ts": time.time()})
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)[:120]}, status=400)
            return
        if path == "/api/push/subscribe":
            if not self._token_ok():
                self._json({"ok": False, "error": "unauthorized"}, status=401)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                sub = body.get("subscription")
                if not isinstance(sub, dict) or not sub.get("endpoint"):
                    raise ValueError("invalid subscription")
                subs = load_json_file(SUBSCRIPTIONS_FILE, [])
                if not any(s.get("endpoint") == sub["endpoint"] for s in subs):
                    subs.append(sub)
                    save_json_file(SUBSCRIPTIONS_FILE, subs)
                self._json({"ok": True, "subscriptions": len(subs)})
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)[:120]}, status=400)
            return
        self._json({"ok": False, "error": "not_found"}, status=404)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "relay_config.json"))
    parser.add_argument("--listen", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--cert", default="")
    parser.add_argument("--key", default="")
    args = parser.parse_args()

    cfg = load_json_file(args.config, {})
    mqtt_cfg = cfg.get("mqtt") or {}
    token = str(cfg.get("relay_token") or "")

    client = mqtt.Client(client_id="focusmate-cloud-relay", clean_session=True)
    if mqtt_cfg.get("username"):
        client.username_pw_set(str(mqtt_cfg.get("username")), str(mqtt_cfg.get("password") or ""))

    def on_connect(cl: mqtt.Client, userdata: Any, flags: Any, rc: Any, *extra: Any) -> None:
        if int(getattr(rc, "value", rc)) == 0:
            cl.subscribe("devices/telemetry", qos=1)
            cl.subscribe("devices/event/+", qos=1)
            with LOCK:
                STATE["connections"]["mqtt"] = {"connected": True, "detail": "broker connected"}
            print("mqtt connected")
        else:
            print("mqtt connect rc=", rc)

    def on_message(cl: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8", "replace") or "{}")
        except Exception:
            return
        if not isinstance(payload, dict):
            return
        if msg.topic == "devices/telemetry":
            ingest_telemetry(payload)
        elif msg.topic.startswith("devices/event/"):
            ingest_event(payload)

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=2, max_delay=30)
    try:
        client.connect_async(str(mqtt_cfg.get("host") or "127.0.0.1"), int(mqtt_cfg.get("port") or 1883), keepalive=30)
        client.loop_start()
    except Exception as exc:
        print("mqtt connect_async failed:", exc)

    httpd = ThreadingHTTPServer((args.listen, args.port), RelayHandler)
    httpd.relay_token = token  # type: ignore[attr-defined]
    if args.cert and args.key:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(args.cert, args.key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        print("relay TLS on port", args.port)
    else:
        print("relay plain HTTP on port", args.port, "(terminate TLS upstream or pass --cert/--key)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
