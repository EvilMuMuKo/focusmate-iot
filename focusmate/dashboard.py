# -*- coding: utf-8 -*-
"""Localhost dashboard/API server."""
from __future__ import annotations

import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

from .state_store import StateStore

ControlCallback = Callable[[Dict[str, Any]], Dict[str, Any]]


class DashboardHandler(SimpleHTTPRequestHandler):
    server_version = "FocusMateDashboard/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep the bridge log clean; API health is visible in /api/state.
        return

    def _send_json(self, obj: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        store: StateStore = self.server.state_store  # type: ignore[attr-defined]
        if path == "/api/session_report":
            self._handle_session_report(path)
            return
        if path == "/api/state":
            self._send_json(store.snapshot())
            return
        if path == "/api/music":
            provider = getattr(self.server, "music_provider", None)  # type: ignore[attr-defined]
            self._send_json({"ok": True, "patterns": provider() if provider else []})
            return
        if path == "/api/health":
            snap = store.snapshot()
            self._send_json({
                "ok": True,
                "serial": snap["connections"].get("serial", {}).get("connected", False),
                "mqtt": snap["connections"].get("mqtt", {}).get("connected", False),
                "server_ts": snap.get("server_ts"),
            })
            return
        if path == "/":
            self.path = "/index.html"
        elif path == "/lab":
            self.path = "/lab.html"
        super().do_GET()

    def _handle_session_report(self, path: str) -> None:
        try:
            import time as _time
            from urllib.parse import urlparse as _urlparse, parse_qs as _parse_qs
            from .session_report import build_session_report
            store: StateStore = self.server.state_store  # type: ignore[attr-defined]
            query = _parse_qs(_urlparse(self.path).query)
            minutes = float((query.get("minutes") or [60])[0])
            minutes = max(5.0, min(300.0, minutes))
            end_ts = _time.time()
            rows = store.timeline_rows(end_ts - minutes * 60.0 - 5.0)
            snap = store.snapshot()
            threshold = float((((snap.get("config_public") or {}).get("scenario") or {}).get("overrides") or {}).get("sedentary_seconds") or 1800.0)
            report = build_session_report(rows, window_seconds=minutes * 60.0, end_ts=end_ts, sedentary_threshold_seconds=threshold)
            report["generated_at"] = round(end_ts, 1)
            self._send_json(report)
        except Exception as exc:
            self._send_json({"ok": False, "error": "REPORT_FAILED", "message": str(exc)}, status=500)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/api/control":
            self._send_json({"ok": False, "error": "not_found"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
            if length < 0 or length > 8192:
                raise ValueError("invalid content length")
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("JSON object required")
        except Exception as exc:
            self._send_json({"ok": False, "error": "bad_request", "message": str(exc)}, 400)
            return
        callback: Optional[ControlCallback] = self.server.control_callback  # type: ignore[attr-defined]
        if callback is None:
            self._send_json({"ok": False, "error": "control_unavailable"}, 503)
            return
        try:
            result = callback(payload)
            self._send_json(result, 200 if result.get("ok") else 400)
        except Exception as exc:
            self._send_json({"ok": False, "error": "control_failed", "message": str(exc)}, 500)


class DashboardServer:
    def __init__(self, host: str, port: int, web_root: Path, state_store: StateStore, control_callback: Optional[ControlCallback] = None, music_provider: Optional[Callable[[], Any]] = None):
        self.host = host
        self.port = int(port)
        self.web_root = str(web_root)
        self.state_store = state_store
        self.control_callback = control_callback
        self.music_provider = music_provider
        self.httpd: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        handler = partial(DashboardHandler, directory=self.web_root)
        self.httpd = ThreadingHTTPServer((self.host, self.port), handler)
        self.httpd.state_store = self.state_store  # type: ignore[attr-defined]
        self.httpd.control_callback = self.control_callback  # type: ignore[attr-defined]
        self.httpd.music_provider = self.music_provider  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        if self.thread is not None:
            self.thread.join(timeout=1.5)
