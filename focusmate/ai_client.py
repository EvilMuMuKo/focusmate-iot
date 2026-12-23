# -*- coding: utf-8 -*-
"""Minimal OpenAI-compatible chat client for the DeepSeek API.

Stdlib-only so the bridge keeps its dependency footprint. The client never
logs the API key and normalises errors into a small taxonomy the AI layer
can react to (auth/quota/network/parse/timeout).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


class AiClientError(Exception):
    def __init__(self, kind: str, message: str, status: int = 0):
        super().__init__(message)
        self.kind = kind
        self.status = status


class DeepSeekClient:
    def __init__(self, api_key: str, base_url: str = DEFAULT_BASE_URL, model: str = DEFAULT_MODEL,
                 timeout_seconds: float = 30.0, input_cost_per_mtok: float = 2.0,
                 output_cost_per_mtok: float = 3.0):
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or DEFAULT_MODEL
        self.timeout_seconds = max(5.0, float(timeout_seconds))
        self.input_cost_per_mtok = float(input_cost_per_mtok)
        self.output_cost_per_mtok = float(output_cost_per_mtok)

    def available(self) -> bool:
        return bool(self.api_key)

    def chat(self, messages: List[Dict[str, str]], max_tokens: int = 320,
             temperature: float = 0.2, json_mode: bool = True) -> Dict[str, Any]:
        if not self.api_key:
            raise AiClientError("auth", "api key missing")
        body: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "stream": False,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        payload = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=payload,
            headers={
                "Authorization": "Bearer " + self.api_key,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                detail = ""
            if exc.code in (401, 403):
                raise AiClientError("auth", "http %d: %s" % (exc.code, detail), exc.code)
            if exc.code == 402:
                raise AiClientError("quota", "http 402 insufficient balance", exc.code)
            if exc.code == 429:
                raise AiClientError("rate_limit", "http 429: %s" % detail, exc.code)
            raise AiClientError("http", "http %d: %s" % (exc.code, detail), exc.code)
        except urllib.error.URLError as exc:
            reason = str(exc.reason)
            kind = "timeout" if "timed out" in reason.lower() else "network"
            raise AiClientError(kind, reason)
        except Exception as exc:
            raise AiClientError("network", str(exc))
        latency = time.monotonic() - started
        try:
            data = json.loads(raw)
        except Exception:
            raise AiClientError("parse", "non-json response body")
        choices = data.get("choices") or []
        if not choices:
            raise AiClientError("parse", "response has no choices")
        content = ((choices[0] or {}).get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        cost_cny = (prompt_tokens * self.input_cost_per_mtok + completion_tokens * self.output_cost_per_mtok) / 1e6
        return {
            "content": content,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cost_cny": round(cost_cny, 6),
            "latency_seconds": round(latency, 2),
            "model": data.get("model") or self.model,
            "finish_reason": (choices[0] or {}).get("finish_reason") or "",
        }

    def balance(self) -> Dict[str, Any]:
        if not self.api_key:
            raise AiClientError("auth", "api key missing")
        req = urllib.request.Request(
            self.base_url + "/user/balance",
            headers={"Authorization": "Bearer " + self.api_key},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            raise AiClientError("network", str(exc))
