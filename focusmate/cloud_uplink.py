# -*- coding: utf-8 -*-
"""HTTPS uplink to the cloud relay.

The bridge's home network filters outbound traffic on non-standard ports, so
the MQTT path to the broker (port 1883) is dead in daily operation. HTTPS on
port 443 is the only dependable way out. This module ships each telemetry
payload to the relay's /api/ingest endpoint on a daemon thread: failures are
silent, retried naturally by the next report tick, and never block the sensor
loop.
"""
from __future__ import annotations

import json
import queue
import ssl
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any, Callable, Dict, Optional

# the relay terminates TLS with a private-CA certificate: public CAs cannot
# issue for this server at all — Let's Encrypt's validation traffic from
# outside mainland China gets TCP-reset before it ever reaches the box, and
# any domain-based SNI is killed by the ICP filter. trusting our own CA is
# the only certificate model that survives reality.
CA_FILE = Path(__file__).resolve().parent.parent / "cloud" / "ca.cer"


class CloudUplink:
    def __init__(self, url: str, token: str, on_event: Optional[Callable[[str, str], None]] = None) -> None:
        self.url = url.rstrip("/") + "/api/ingest"
        self.token = token
        self.on_event = on_event
        self._queue: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=4)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.ok = False
        self.last_error = ""
        self._backoff_until = 0.0
        self._fail_streak = 0

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="cloud-uplink", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def submit(self, telemetry: Dict[str, Any]) -> None:
        """Offer a telemetry payload. Drops silently when the queue is full —
        the next report tick is only a second away anyway."""
        try:
            self._queue.put_nowait(dict(telemetry))
        except queue.Full:
            pass

    def _emit(self, level: str, text: str) -> None:
        if self.on_event:
            try:
                self.on_event(level, text)
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                payload = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            # drain to the newest payload — telemetry is time-sensitive, a
            # stale snapshot is worthless
            while True:
                try:
                    payload = self._queue.get_nowait()
                except queue.Empty:
                    break
            now = time.monotonic()
            if now < self._backoff_until:
                continue
            self._post(payload)

    def _post(self, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=body,
            headers={"Content-Type": "application/json", "x-fm-token": self.token},
            method="POST",
        )
        try:
            ctx = getattr(self, "_ssl_ctx", None)
            if ctx is None:
                if CA_FILE.exists():
                    ctx = ssl.create_default_context(cafile=str(CA_FILE))
                else:
                    ctx = ssl.create_default_context()
                self._ssl_ctx = ctx
            with urllib.request.urlopen(req, timeout=4.0, context=ctx) as resp:
                ok = 200 <= resp.status < 300
            if ok:
                if not self.ok:
                    self._emit("cloud", "Cloud relay uplink connected")
                self.ok = True
                self.last_error = ""
                self._fail_streak = 0
        except urllib.error.HTTPError as exc:
            self._note_failure("http %d" % exc.code)
        except Exception as exc:
            self._note_failure(str(exc)[:80])

    def _note_failure(self, detail: str) -> None:
        self._fail_streak += 1
        self._backoff_until = time.monotonic() + min(30.0, 2.0 * self._fail_streak)
        if self.ok or self._fail_streak in (1, 5, 20):
            self._emit("warning", "Cloud relay uplink failed: " + detail)
        self.ok = False
        self.last_error = detail
