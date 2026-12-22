# -*- coding: utf-8 -*-
"""ThingsPanel MQTT adapter.

Topics follow the course deployment contract:
  up:   devices/telemetry
        devices/attributes/{mid}
        devices/event/{mid}
        devices/command/response/{mid}
  down: devices/command/{device_number}/{mid}
        devices/attributes/set/{device_number}/{mid}
        devices/telemetry/control/{device_number}
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable, Dict, Optional

import paho.mqtt.client as mqtt

TOPIC_TELEMETRY = "devices/telemetry"
TOPIC_ATTR_PUB = "devices/attributes/{mid}"
TOPIC_EVENT_PUB = "devices/event/{mid}"
TOPIC_CMD_RESP = "devices/command/response/{mid}"
TOPIC_ATTR_SET_RESP = "devices/attributes/set/response/{mid}"

CommandCallback = Callable[[str, Dict[str, Any], str, str], None]
LogCallback = Callable[[str], None]


def new_mid() -> str:
    return str(int(time.time() * 1000))[-7:]


class ThingsPanelMqtt:
    def __init__(self, on_command: Optional[CommandCallback] = None, on_log: Optional[LogCallback] = None):
        self.client: Optional[mqtt.Client] = None
        self.connected = False
        self.device_number = ""
        self.on_command = on_command
        self.on_log = on_log
        self.last_error = ""
        self.pub_count = 0

    def _log(self, text: str) -> None:
        if self.on_log:
            try:
                self.on_log(text)
            except Exception:
                pass

    def connect(self, host: str, port: int, username: str, password: str, device_number: str, client_id: str = "", keepalive: int = 30) -> None:
        self.disconnect()
        self.device_number = device_number or "IOT01"
        client_id = client_id or ("mqtt_%d" % int(time.time()))
        try:
            self.client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION1, client_id=client_id)
        except Exception:
            self.client = mqtt.Client(client_id=client_id)
        if username:
            self.client.username_pw_set(username, password or "")
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.connect_async(host, int(port), keepalive=int(keepalive))
        self.client.loop_start()
        self._log("MQTT connecting to %s:%s" % (host, port))

    def disconnect(self) -> None:
        client = self.client
        self.client = None
        self.connected = False
        if client is not None:
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:
                pass

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, rc: Any, *args: Any) -> None:
        rc_value = int(getattr(rc, "value", rc))
        if rc_value != 0:
            self.connected = False
            self.last_error = "rc=%s" % rc_value
            self._log("MQTT connect failed rc=%s" % rc_value)
            return
        self.connected = True
        self.last_error = ""
        dev = self.device_number
        for topic in (
            "devices/command/%s/+" % dev,
            "devices/attributes/set/%s/+" % dev,
            "devices/attributes/get/%s" % dev,
            "devices/telemetry/control/%s" % dev,
        ):
            try:
                client.subscribe(topic, qos=1)
            except Exception:
                pass
        self._log("MQTT connected; downlink topics subscribed")

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, *args: Any) -> None:
        self.connected = False
        self._log("MQTT disconnected; paho auto-reconnect is active")

    def _on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        try:
            text = msg.payload.decode("utf-8", "replace")
            payload = json.loads(text) if text.strip() else {}
        except Exception:
            self._log("Ignoring non-JSON MQTT payload on %s" % msg.topic)
            return
        if not isinstance(payload, dict):
            payload = {"value": payload}
        dev = self.device_number
        try:
            if msg.topic.startswith("devices/command/%s/" % dev):
                mid = msg.topic.rsplit("/", 1)[-1]
                method = str(payload.get("method") or "")
                params = payload.get("params")
                if params is None:
                    params = {k: v for k, v in payload.items() if k != "method"}
                if isinstance(params, str):
                    try:
                        params = json.loads(params)
                    except Exception:
                        params = {}
                if not isinstance(params, dict):
                    params = {}
                if self.on_command:
                    self.on_command(method, params, mid, "command")
            elif msg.topic.startswith("devices/attributes/set/%s/" % dev):
                mid = msg.topic.rsplit("/", 1)[-1]
                if self.on_command:
                    self.on_command("__attr_set__", payload, mid, "attr_set")
            elif msg.topic.startswith("devices/telemetry/control/%s" % dev):
                if self.on_command:
                    self.on_command("__tele_ctrl__", payload, "", "tele_ctrl")
            elif msg.topic.startswith("devices/attributes/get/%s" % dev):
                if self.on_command:
                    self.on_command("__attr_get__", {}, "", "attr_get")
        except Exception as exc:
            self._log("MQTT downlink handling error: %s" % exc)

    def publish_json(self, topic: str, obj: Dict[str, Any]) -> bool:
        if not self.connected or self.client is None:
            return False
        try:
            rc = self.client.publish(topic, json.dumps(obj, ensure_ascii=False), qos=1).rc
            if rc == 0:
                self.pub_count += 1
                return True
            self.last_error = "publish rc=%s" % rc
            return False
        except Exception as exc:
            self.last_error = str(exc)
            return False

    def publish_telemetry(self, values: Dict[str, Any]) -> bool:
        return self.publish_json(TOPIC_TELEMETRY, values)

    def publish_attributes(self, values: Dict[str, Any]) -> bool:
        return self.publish_json(TOPIC_ATTR_PUB.format(mid=new_mid()), values)

    def publish_event(self, method: str, params: Dict[str, Any]) -> bool:
        return self.publish_json(TOPIC_EVENT_PUB.format(mid=new_mid()), {"method": method, "params": params})

    def command_response(self, mid: str, result: int, message: str, method: str = "", errcode: Optional[str] = None) -> bool:
        body: Dict[str, Any] = {"result": result, "message": message, "ts": int(time.time())}
        if method:
            body["method"] = method
        if errcode:
            body["errcode"] = errcode
        return self.publish_json(TOPIC_CMD_RESP.format(mid=mid), body)

    def attr_set_response(self, mid: str, result: int, message: str, errcode: Optional[str] = None) -> bool:
        body: Dict[str, Any] = {"result": result, "message": message, "ts": int(time.time())}
        if errcode:
            body["errcode"] = errcode
        return self.publish_json(TOPIC_ATTR_SET_RESP.format(mid=mid), body)
