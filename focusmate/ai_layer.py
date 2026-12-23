# -*- coding: utf-8 -*-
"""FocusMate AI layer runtime.

Closes the backend AI loop locally:

    sensor frames -> deterministic scenario engine -> DeepSeek analysis
      -> guardrailed decision -> whitelisted actuation (LED/notify only)
      -> audit trail -> next-cycle feedback

Design constraints inherited from the repository:
  - semantic honesty: the model is told what ultrasonic/IMU evidence cannot mean
  - abstention respect: low-confidence engine states cannot produce physical actions
  - budget safety: cumulative cost cap, rate limits and backoff are first-class
  - the buzzer is intentionally absent from the action whitelist
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .ai_client import AiClientError, DeepSeekClient
from .ai_prompts import build_context, build_messages, parse_decision

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PHYSICAL_TYPES = {"led_pulse", "led_set"}
ACTION_WHITELIST = PHYSICAL_TYPES | {"notify", "none"}

DEFAULT_AI_CONFIG: Dict[str, Any] = {
    "enabled": 0,
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-chat",
    "api_key": "",
    "api_key_env": "DEEPSEEK_API_KEY",
    "max_output_tokens": 320,
    "temperature": 0.2,
    "min_interval_seconds": 180,
    "manual_cooldown_seconds": 60,
    "max_calls_per_hour": 12,
    "heartbeat_seconds": 1800,
    "max_cost_cny": 2.0,
    "input_cost_per_mtok": 2.0,
    "output_cost_per_mtok": 3.0,
    "physical_actions_per_hour": 6,
    "led_cooldown_seconds": 120,
    "max_pulse_seconds": 20,
    "confidence_floor": 0.4,
    "engine_confidence_floor": 0.5,
    "audit_path": "ai_audit.jsonl",
    "budget_path": "ai_budget.local.json",
}

INTERESTING_STATES = {"too_close", "sedentary", "mount_check", "uncertain"}


def validate_decision(decision: Dict[str, Any], engine_state: str, engine_confidence: float,
                      confidence_floor: float = 0.4, engine_confidence_floor: float = 0.5,
                      max_pulse_seconds: float = 20.0) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Whitelist validation of model-proposed actions.

    Returns (accepted_actions, rejections). Pure function: unit-testable
    without the runtime, the network or the hardware.
    """
    accepted: List[Dict[str, Any]] = []
    rejections: List[Dict[str, Any]] = []

    def reject(action: Any, reason: str) -> None:
        rejections.append({"action": action if isinstance(action, dict) else {"raw": str(action)[:80]}, "reason": reason})

    if not isinstance(decision, dict):
        return [], [{"action": {}, "reason": "decision_not_object"}]

    abstain = bool(decision.get("abstain"))
    try:
        ai_confidence = float(decision.get("confidence", 0.0))
    except Exception:
        ai_confidence = 0.0

    raw_actions = decision.get("actions")
    if raw_actions is None:
        raw_actions = []
    if not isinstance(raw_actions, list):
        reject(raw_actions, "actions_not_list")
        raw_actions = []

    for action in raw_actions[:4]:
        if not isinstance(action, dict):
            reject(action, "action_not_object")
            continue
        if len(accepted) >= 2:
            reject(action, "too_many_actions")
            continue
        atype = str(action.get("type") or "").strip()
        if atype not in ACTION_WHITELIST:
            reject(action, "type_not_whitelisted")
            continue
        if abstain:
            reject(action, "abstained")
            continue
        if atype == "none":
            continue
        if atype == "notify":
            message = str(action.get("message") or "").strip()[:120]
            if not message:
                reject(action, "notify_message_empty")
                continue
            accepted.append({
                "type": "notify",
                "level": str(action.get("level") or "info") if str(action.get("level") or "info") in ("info", "soft") else "info",
                "message": message,
                "reason": str(action.get("reason") or "")[:60],
            })
            continue
        # physical actions below
        if ai_confidence < confidence_floor:
            reject(action, "ai_confidence_below_floor")
            continue
        if engine_state in ("uncertain", "unknown", "") or float(engine_confidence or 0.0) < engine_confidence_floor:
            reject(action, "engine_evidence_insufficient")
            continue
        try:
            led = int(action.get("led"))
        except Exception:
            reject(action, "led_invalid")
            continue
        if led not in (1, 2, 3, 4):
            reject(action, "led_out_of_range")
            continue
        if atype == "led_pulse":
            try:
                duration = float(action.get("duration_seconds", 5))
            except Exception:
                duration = 5.0
            duration = max(1.0, min(float(max_pulse_seconds), duration))
            accepted.append({"type": "led_pulse", "led": led, "duration_seconds": duration,
                             "reason": str(action.get("reason") or "")[:60]})
        else:  # led_set
            value = 1 if action.get("value") in (1, True, "1", "on") else 0
            accepted.append({"type": "led_set", "led": led, "value": value,
                             "reason": str(action.get("reason") or "")[:60]})
    return accepted, rejections


class AiLayer:
    def __init__(self, config: Dict[str, Any], state: Any, submit_control: Callable[[Dict[str, Any]], Dict[str, Any]],
                 client: Optional[DeepSeekClient] = None, monotonic: Callable[[], float] = time.monotonic):
        merged = dict(DEFAULT_AI_CONFIG)
        merged.update(config or {})
        self.config = merged
        self.state = state
        self.submit_control = submit_control
        self.now = monotonic

        api_key = str(merged.get("api_key") or "").strip()
        if not api_key:
            api_key = os.environ.get(str(merged.get("api_key_env") or "DEEPSEEK_API_KEY"), "").strip()
        self.client = client or DeepSeekClient(
            api_key=api_key,
            base_url=str(merged.get("base_url") or ""),
            model=str(merged.get("model") or ""),
            input_cost_per_mtok=float(merged.get("input_cost_per_mtok") or 2.0),
            output_cost_per_mtok=float(merged.get("output_cost_per_mtok") or 3.0),
        )

        self.enabled = bool(int(merged.get("enabled") or 0)) and self.client.available()
        self.status = "disabled"
        self.status_detail = ""
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._manual_request: Optional[str] = None
        self._last_call_at = 0.0
        self._last_manual_at = 0.0
        self._call_history: List[float] = []
        self._physical_history: List[float] = []
        self._led_last_action: Dict[int, float] = {}
        self._led_off_timers: List[Tuple[float, int]] = []
        self._backoff_until = 0.0
        self._backoff_seconds = 30.0
        self._last_state: Optional[str] = None
        self._last_presence: Optional[bool] = None
        self._sedentary_signalled = False
        self.last_analysis: Optional[Dict[str, Any]] = None
        self.total_calls = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_cost_cny = self._load_budget()
        self._audit_path = PROJECT_ROOT / str(merged.get("audit_path") or "ai_audit.jsonl")
        self._budget_path = PROJECT_ROOT / str(merged.get("budget_path") or "ai_budget.local.json")

    # ---------- lifecycle ----------

    def start(self) -> None:
        if not self.enabled:
            self.status = "disabled"
            self._publish_status()
            return
        self.status = "running"
        self._publish_status()
        self._thread = threading.Thread(target=self._loop, name="focusmate-ai", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)

    def request_manual(self, reason: str = "manual") -> Dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "error": "ai_disabled"}
        if self.now() - self._last_manual_at < float(self.config.get("manual_cooldown_seconds") or 60):
            return {"ok": False, "error": "manual_cooldown", "message": "manual analysis cooling down"}
        self._manual_request = reason
        self._last_manual_at = self.now()
        return {"ok": True, "message": "ai analysis scheduled"}

    # ---------- budget persistence ----------

    def _load_budget(self) -> float:
        try:
            path = PROJECT_ROOT / str(self.config.get("budget_path") or "ai_budget.local.json")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.total_calls = int(data.get("total_calls") or 0)
            self.total_prompt_tokens = int(data.get("total_prompt_tokens") or 0)
            self.total_completion_tokens = int(data.get("total_completion_tokens") or 0)
            return float(data.get("total_cost_cny") or 0.0)
        except Exception:
            return 0.0

    def _save_budget(self) -> None:
        try:
            self._budget_path.write_text(json.dumps({
                "total_cost_cny": round(self.total_cost_cny, 6),
                "total_calls": self.total_calls,
                "total_prompt_tokens": self.total_prompt_tokens,
                "total_completion_tokens": self.total_completion_tokens,
                "updated_at": time.time(),
            }, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    # ---------- audit ----------

    def _audit(self, record: Dict[str, Any]) -> None:
        try:
            record = dict(record)
            record["ts"] = time.time()
            with self._audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass

    # ---------- trigger detection ----------

    def _detect_trigger(self, scenario: Dict[str, Any]) -> Optional[str]:
        if self._manual_request is not None:
            return "manual"
        state = str(scenario.get("state") or "")
        presence = bool(scenario.get("presence_confirmed"))
        trigger: Optional[str] = None
        if state != self._last_state:
            if state in INTERESTING_STATES:
                trigger = "state_transition"
            self._last_state = state
            if state != "sedentary":
                self._sedentary_signalled = False
        if state == "sedentary" and not self._sedentary_signalled:
            trigger = trigger or "sedentary_onset"
            self._sedentary_signalled = True
        if presence != self._last_presence:
            if self._last_presence is not None:
                trigger = trigger or "presence_change"
            self._last_presence = presence
        heartbeat = float(self.config.get("heartbeat_seconds") or 1800)
        if heartbeat > 0 and self._last_call_at and self.now() - self._last_call_at >= heartbeat:
            trigger = trigger or "heartbeat"
        return trigger

    # ---------- rate limiting ----------

    def _rate_block(self) -> Optional[str]:
        now = self.now()
        if now < self._backoff_until:
            return "error_backoff"
        if now - self._last_call_at < float(self.config.get("min_interval_seconds") or 180):
            return "min_interval"
        hour_ago = now - 3600.0
        self._call_history = [t for t in self._call_history if t > hour_ago]
        if len(self._call_history) >= int(self.config.get("max_calls_per_hour") or 12):
            return "hourly_cap"
        if self.total_cost_cny >= float(self.config.get("max_cost_cny") or 2.0):
            return "budget_exhausted"
        return None

    # ---------- main loop ----------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as exc:
                self._audit({"kind": "runtime_error", "error": str(exc)[:200]})
            self._stop.wait(2.0)

    def _tick(self) -> None:
        now = self.now()
        due = [t for t in self._led_off_timers if t[0] <= now]
        if due:
            self._led_off_timers = [t for t in self._led_off_timers if t[0] > now]
            for _, led in due:
                try:
                    self.submit_control({"action": "led", "led": led, "value": 0})
                except Exception:
                    pass

        snapshot = self.state.snapshot() if hasattr(self.state, "snapshot") else {}
        scenario = snapshot.get("scenario") or {}
        if not scenario.get("state"):
            return
        trigger = self._detect_trigger(scenario)
        if trigger is None:
            return
        if trigger != "manual":
            block = self._rate_block()
            if block:
                if block == "budget_exhausted" and self.status != "budget_exhausted":
                    self.status = "budget_exhausted"
                    self._publish_status()
                    self.state.add_event("ai", "AI layer paused: cost budget exhausted", {"cost_cny": round(self.total_cost_cny, 4)})
                return
        else:
            if self.total_cost_cny >= float(self.config.get("max_cost_cny") or 2.0):
                self.state.add_event("ai", "Manual AI analysis rejected: budget exhausted", {})
                self._manual_request = None
                return
        self._manual_request = None
        self._run_analysis(snapshot, trigger)

    # ---------- analysis pipeline ----------

    def _run_analysis(self, snapshot: Dict[str, Any], trigger: str) -> None:
        started = self.now()
        self._last_call_at = started
        self._call_history.append(started)
        scenario = snapshot.get("scenario") or {}
        context = build_context(snapshot, trigger)
        messages = build_messages(context)
        try:
            response = self.client.chat(
                messages,
                max_tokens=int(self.config.get("max_output_tokens") or 320),
                temperature=float(self.config.get("temperature") or 0.2),
            )
        except AiClientError as exc:
            self._handle_error(exc, trigger, context)
            return
        except Exception as exc:
            self._handle_error(AiClientError("network", str(exc)), trigger, context)
            return

        self._backoff_seconds = 30.0
        self.total_calls += 1
        self.total_prompt_tokens += int(response.get("prompt_tokens") or 0)
        self.total_completion_tokens += int(response.get("completion_tokens") or 0)
        self.total_cost_cny += float(response.get("cost_cny") or 0.0)
        self._save_budget()

        try:
            decision = parse_decision(str(response.get("content") or ""))
        except Exception as exc:
            self._audit({"kind": "parse_failure", "trigger": trigger, "error": str(exc)[:120],
                         "raw": str(response.get("content") or "")[:300],
                         "prompt_tokens": response.get("prompt_tokens"), "completion_tokens": response.get("completion_tokens")})
            self.state.add_event("ai", "AI response unparseable; actions dropped", {"trigger": trigger})
            self._publish_status()
            return

        engine_state = str(scenario.get("state") or "")
        try:
            engine_confidence = float(scenario.get("confidence") or 0.0)
        except Exception:
            engine_confidence = 0.0
        actions, rejections = validate_decision(
            decision, engine_state, engine_confidence,
            confidence_floor=float(self.config.get("confidence_floor") or 0.4),
            engine_confidence_floor=float(self.config.get("engine_confidence_floor") or 0.5),
            max_pulse_seconds=float(self.config.get("max_pulse_seconds") or 20),
        )
        executed = self._execute_actions(actions, trigger)

        analysis_record = {
            "ts": time.time(),
            "trigger": trigger,
            "summary": str(decision.get("summary") or decision.get("narrative") or "")[:200],
            "headline": str(decision.get("headline") or "")[:60],
            "narrative": str(decision.get("narrative") or "")[:400],
            "user_action": str(decision.get("user_action") or "")[:80],
            "mood": str(decision.get("mood") or "calm")[:20],
            "confidence": decision.get("confidence"),
            "abstain": bool(decision.get("abstain")),
            "pattern": str(decision.get("pattern") or "")[:60],
            "evidence": [str(e)[:120] for e in (decision.get("evidence") or [])[:3] if e],
            "recommendations": [str(r)[:120] for r in (decision.get("recommendations") or [])[:2] if r],
            "engine_state": engine_state,
            "engine_confidence": engine_confidence,
            "actions_executed": executed,
            "actions_rejected": rejections,
            "prompt_tokens": response.get("prompt_tokens"),
            "completion_tokens": response.get("completion_tokens"),
            "cost_cny": response.get("cost_cny"),
            "latency_seconds": response.get("latency_seconds"),
        }
        self.last_analysis = analysis_record
        self._audit(dict(analysis_record, kind="analysis"))
        self.state.add_event("ai", "AI analysis: %s" % (analysis_record.get("headline") or analysis_record["summary"] or trigger),
                             {"trigger": trigger, "pattern": analysis_record["pattern"], "confidence": analysis_record["confidence"]})
        for rejection in rejections:
            self.state.add_event("ai", "AI action rejected: %s" % rejection.get("reason"),
                                 {"reason": rejection.get("reason"), "trigger": trigger})
        self._publish_status()

    def _execute_actions(self, actions: List[Dict[str, Any]], trigger: str) -> List[Dict[str, Any]]:
        executed: List[Dict[str, Any]] = []
        now = self.now()
        hour_ago = now - 3600.0
        self._physical_history = [t for t in self._physical_history if t > hour_ago]
        physical_cap = int(self.config.get("physical_actions_per_hour") or 6)
        led_cooldown = float(self.config.get("led_cooldown_seconds") or 120)
        for action in actions:
            atype = action.get("type")
            if atype == "notify":
                self.state.add_event("ai_notify", action.get("message") or "", {"level": action.get("level"), "reason": action.get("reason"), "trigger": trigger})
                executed.append(dict(action, result="delivered"))
                continue
            if atype in PHYSICAL_TYPES:
                if len(self._physical_history) >= physical_cap:
                    self.state.add_event("ai", "Physical action dropped: hourly cap", {"action": atype})
                    continue
                led = int(action.get("led"))
                if now - self._led_last_action.get(led, 0.0) < led_cooldown:
                    self.state.add_event("ai", "LED action dropped: led cooldown", {"led": led})
                    continue
                try:
                    if atype == "led_pulse":
                        resp = self.submit_control({"action": "led", "led": led, "value": 1})
                        if resp.get("ok"):
                            self._led_off_timers.append((now + float(action.get("duration_seconds") or 5.0), led))
                    else:
                        resp = self.submit_control({"action": "led", "led": led, "value": int(action.get("value") or 0)})
                    if resp.get("ok"):
                        self._led_last_action[led] = now
                        self._physical_history.append(now)
                        executed.append(dict(action, result="executed"))
                        self.state.add_event("ai", "AI physical action executed: %s led%d" % (atype, led), {"reason": action.get("reason"), "trigger": trigger})
                    else:
                        self.state.add_event("ai", "AI physical action failed at control layer", {"action": atype, "led": led})
                except Exception as exc:
                    self.state.add_event("ai", "AI physical action error", {"error": str(exc)[:120]})
        return executed

    def _handle_error(self, exc: AiClientError, trigger: str, context: Dict[str, Any]) -> None:
        self._audit({"kind": "api_error", "trigger": trigger, "error_kind": exc.kind, "error": str(exc)[:200]})
        if exc.kind in ("auth", "quota"):
            self.status = "error_" + exc.kind
            self.state.add_event("ai", "AI layer halted: %s" % exc.kind, {"error": str(exc)[:120]})
            self._backoff_until = self.now() + 3600.0
        else:
            self._backoff_until = self.now() + self._backoff_seconds
            self._backoff_seconds = min(300.0, self._backoff_seconds * 2)
            self.state.add_event("ai", "AI API error (%s); backing off" % exc.kind, {"error": str(exc)[:100]})
        self._publish_status()

    # ---------- state publishing ----------

    def public_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "status": self.status,
            "model": self.client.model,
            "total_calls": self.total_calls,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_cost_cny": round(self.total_cost_cny, 5),
            "budget_cap_cny": float(self.config.get("max_cost_cny") or 2.0),
            "last_analysis": self.last_analysis,
        }

    def _publish_status(self) -> None:
        if hasattr(self.state, "set_ai"):
            self.state.set_ai(self.public_dict())
