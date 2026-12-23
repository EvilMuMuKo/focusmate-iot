# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focusmate.ai_layer import AiLayer, validate_decision
from focusmate.ai_prompts import build_context, build_messages, parse_decision
from focusmate.state_store import StateStore


class FakeClient:
    def __init__(self, responses=None, error=None):
        self.responses = list(responses or [])
        self.error = error
        self.model = "fake-deepseek"
        self.calls = []

    def available(self):
        return True

    def chat(self, messages, max_tokens=320, temperature=0.2):
        self.calls.append({"messages": messages, "max_tokens": max_tokens})
        if self.error is not None:
            raise self.error
        content = self.responses.pop(0) if self.responses else json.dumps({
            "summary": "测试摘要", "confidence": 0.8, "abstain": False,
            "pattern": "static_obstruction", "evidence": ["e1"],
            "recommendations": ["r1"], "actions": [],
        })
        return {"content": content, "prompt_tokens": 500, "completion_tokens": 120,
                "cost_cny": 0.0013, "latency_seconds": 1.0, "model": "fake", "finish_reason": "stop"}


def make_snapshot(state="too_close", confidence=0.95):
    return {
        "scenario": {"state": state, "state_label": "距离过近", "confidence": confidence,
                     "scenario": "desk_copilot", "close_seconds": 600, "presence_confirmed": True,
                     "presence_belief": 0.9, "features_5s": {"std": 0.1}},
        "analysis": {"movement_range_15s_cm": 2.0},
        "raw": {"distance": 20.0, "roll": 1.0, "pitch": 2.0, "temperature": 25.0, "humidity": 40.0},
        "events": [{"ts": time.time(), "level": "scenario", "message": "too_close started", "details": {}}],
        "calibration": {"status": "not_calibrated"},
    }


class TestValidateDecision(unittest.TestCase):
    def test_accepts_valid_led_pulse(self):
        decision = {"confidence": 0.9, "abstain": False,
                    "actions": [{"type": "led_pulse", "led": 1, "duration_seconds": 5, "reason": "过近提醒"}]}
        actions, rejections = validate_decision(decision, "too_close", 0.9)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["type"], "led_pulse")
        self.assertEqual(actions[0]["led"], 1)
        self.assertEqual(rejections, [])

    def test_buzzer_action_never_whitelisted(self):
        decision = {"confidence": 0.99, "abstain": False,
                    "actions": [{"type": "beep", "ms": 100}, {"type": "play_music"}]}
        actions, rejections = validate_decision(decision, "too_close", 0.99)
        self.assertEqual(actions, [])
        self.assertEqual(len(rejections), 2)
        self.assertTrue(all(r["reason"] == "type_not_whitelisted" for r in rejections))

    def test_abstain_drops_everything(self):
        decision = {"confidence": 0.9, "abstain": True,
                    "actions": [{"type": "led_pulse", "led": 1, "duration_seconds": 5}]}
        actions, rejections = validate_decision(decision, "too_close", 0.9)
        self.assertEqual(actions, [])
        self.assertEqual(rejections[0]["reason"], "abstained")

    def test_low_engine_confidence_blocks_physical(self):
        decision = {"confidence": 0.9, "abstain": False,
                    "actions": [{"type": "led_pulse", "led": 1, "duration_seconds": 5}]}
        actions, rejections = validate_decision(decision, "uncertain", 0.3)
        self.assertEqual(actions, [])
        self.assertEqual(rejections[0]["reason"], "engine_evidence_insufficient")

    def test_low_ai_confidence_blocks_physical_but_allows_notify(self):
        decision = {"confidence": 0.3, "abstain": False,
                    "actions": [{"type": "led_pulse", "led": 1, "duration_seconds": 5},
                                {"type": "notify", "message": "注意观察", "level": "info"}]}
        actions, rejections = validate_decision(decision, "too_close", 0.9)
        self.assertEqual([a["type"] for a in actions], ["notify"])
        self.assertEqual(rejections[0]["reason"], "ai_confidence_below_floor")

    def test_led_out_of_range_rejected(self):
        decision = {"confidence": 0.9, "abstain": False,
                    "actions": [{"type": "led_set", "led": 9, "value": 1}]}
        actions, rejections = validate_decision(decision, "too_close", 0.9)
        self.assertEqual(actions, [])
        self.assertEqual(rejections[0]["reason"], "led_out_of_range")

    def test_pulse_duration_capped(self):
        decision = {"confidence": 0.9, "abstain": False,
                    "actions": [{"type": "led_pulse", "led": 2, "duration_seconds": 999}]}
        actions, _ = validate_decision(decision, "too_close", 0.9, max_pulse_seconds=20)
        self.assertEqual(actions[0]["duration_seconds"], 20.0)

    def test_max_two_actions(self):
        decision = {"confidence": 0.9, "abstain": False,
                    "actions": [{"type": "notify", "message": "a"}, {"type": "notify", "message": "b"},
                                {"type": "notify", "message": "c"}]}
        actions, rejections = validate_decision(decision, "too_close", 0.9)
        self.assertEqual(len(actions), 2)
        self.assertEqual(rejections[0]["reason"], "too_many_actions")


class TestPrompts(unittest.TestCase):
    def test_context_compact_and_semantic(self):
        ctx = build_context(make_snapshot(), "state_transition")
        blob = json.dumps(ctx, ensure_ascii=False)
        self.assertLess(len(blob), 2000)
        self.assertEqual(ctx["engine"]["state"], "too_close")
        self.assertIn("trigger", ctx)

    def test_messages_include_boundaries(self):
        messages = build_messages(build_context(make_snapshot(), "manual"))
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("最近反射面", messages[0]["content"])
        self.assertIn("json", messages[0]["content"].lower())

    def test_parse_decision_tolerates_fences(self):
        data = parse_decision("```json\n{\"summary\": \"x\", \"confidence\": 0.5}\n```")
        self.assertEqual(data["summary"], "x")

    def test_parse_decision_rejects_garbage(self):
        with self.assertRaises(ValueError):
            parse_decision("no json here")


class TestAiLayerRuntime(unittest.TestCase):
    def make_layer(self, client, tmpdir, config_extra=None):
        cfg = {"enabled": 1, "min_interval_seconds": 0, "manual_cooldown_seconds": 0,
               "heartbeat_seconds": 0, "audit_path": os.path.join(tmpdir, "audit.jsonl"),
               "budget_path": os.path.join(tmpdir, "budget.json"), "max_cost_cny": 2.0}
        cfg.update(config_extra or {})
        state = StateStore()
        submitted = []
        layer = AiLayer(cfg, state, lambda payload: submitted.append(payload) or {"ok": True}, client=client)
        return layer, state, submitted

    def test_manual_analysis_full_loop_executes_led(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            good = json.dumps({"summary": "检测到持续过近", "confidence": 0.85, "abstain": False,
                               "pattern": "too_close_person", "evidence": ["close_seconds=600"],
                               "recommendations": ["调整坐姿"],
                               "actions": [{"type": "led_pulse", "led": 1, "duration_seconds": 3, "reason": "过近提示"}]})
            client = FakeClient(responses=[good])
            layer, state, submitted = self.make_layer(client, tmpdir)
            layer.enabled = True
            scenario = make_snapshot()["scenario"]
            state.update_sample(make_snapshot()["raw"], {}, scenario)
            layer._run_analysis(state.snapshot(), "manual")
            self.assertIsNotNone(layer.last_analysis)
            self.assertEqual(layer.last_analysis["pattern"], "too_close_person")
            self.assertEqual(len(layer.last_analysis["actions_executed"]), 1)
            self.assertTrue(any(p.get("led") == 1 and p.get("value") == 1 for p in submitted))
            self.assertEqual(len(layer._led_off_timers), 1)
            self.assertGreater(layer.total_cost_cny, 0)
            audit = (Path(tmpdir) / "audit.jsonl").read_text(encoding="utf-8")
            self.assertIn("analysis", audit)
            # led-off timer fires
            layer._led_off_timers[0] = (0.0, 1)
            layer._tick()
            self.assertTrue(any(p.get("led") == 1 and p.get("value") == 0 for p in submitted))

    def test_parse_failure_drops_actions_but_survives(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeClient(responses=["totally not json"])
            layer, state, submitted = self.make_layer(client, tmpdir)
            layer.enabled = True
            layer._run_analysis(make_snapshot(), "manual")
            self.assertIsNone(layer.last_analysis)
            self.assertEqual(submitted, [])

    def test_api_error_backs_off(self):
        from focusmate.ai_client import AiClientError
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeClient(error=AiClientError("network", "boom"))
            layer, state, _ = self.make_layer(client, tmpdir)
            layer.enabled = True
            layer._run_analysis(make_snapshot(), "manual")
            self.assertGreater(layer._backoff_until, 0)

    def test_budget_cap_blocks_calls(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeClient()
            layer, state, _ = self.make_layer(client, tmpdir, {"max_cost_cny": 0.0001})
            layer.enabled = True
            layer.total_cost_cny = 0.5
            self.assertEqual(layer._rate_block(), "budget_exhausted")

    def test_hourly_cap(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeClient()
            layer, state, _ = self.make_layer(client, tmpdir, {"max_calls_per_hour": 2})
            layer.enabled = True
            now = time.monotonic()
            layer._call_history = [now - 10, now - 5]
            layer._last_call_at = 0
            self.assertEqual(layer._rate_block(), "hourly_cap")


if __name__ == "__main__":
    unittest.main()
