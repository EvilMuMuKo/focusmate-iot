# -*- coding: utf-8 -*-
import json
import tempfile
import unittest
from pathlib import Path

from focusmate.bridge import ControlRequest, FocusMateBridge, compute_loop_wait, load_config
from focusmate.calibration import load_calibration, save_calibration, summarize_empty_scene
from focusmate.scenario_engine import ScenarioEngine


class CalibrationTests(unittest.TestCase):
    def test_empty_scene_summary_estimates_baseline_noise_and_attitude(self):
        samples = []
        for idx in range(16):
            samples.append({
                "distance": 150.0 + (0.4 if idx % 2 else -0.4),
                "roll": 1.0 + idx * 0.01,
                "pitch": -2.0,
                "yaw": 3.0,
            })
        calibration = summarize_empty_scene("desk_copilot", samples, 8.0)
        self.assertAlmostEqual(calibration.empty_distance_cm, 150.0, delta=0.45)
        self.assertGreaterEqual(calibration.distance_noise_cm, 0.15)
        self.assertAlmostEqual(calibration.pitch_deg, -2.0, places=3)
        self.assertEqual(calibration.valid_samples, 16)

    def test_calibration_roundtrip_and_engine_threshold_scaling(self):
        samples = [{"distance": 180.0, "roll": 2.0, "pitch": -1.0, "yaw": 0.0} for _ in range(8)]
        calibration = summarize_empty_scene("desk_copilot", samples, 8.0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calibration.local.json"
            save_calibration(path, calibration)
            loaded = load_calibration(path, profile="desk_copilot")
        self.assertIsNotNone(loaded)
        engine = ScenarioEngine("desk_copilot")
        engine.apply_calibration(loaded)
        self.assertAlmostEqual(engine.cfg["presence_max_cm"], 108.0, places=3)
        self.assertAlmostEqual(engine.cfg["away_min_cm"], 144.0, places=3)
        self.assertEqual(engine.mount_baseline, (2.0, -1.0))

    def test_bridge_calibration_capture_writes_profile_and_applies_engine(self):
        class DummySerial:
            is_open = True

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calibration.local.json"
            bridge = FocusMateBridge({
                "calibration_path": str(path),
                "scenario": {"profile": "desk_copilot"},
                "dashboard": {"port": 0},
            }, local_only=True, no_dashboard=True)
            bridge.serial.serial = DummySerial()
            response = bridge._execute_control(ControlRequest(method="start_calibration", params={"duration_seconds": 5.0}, kind="local"))
            self.assertTrue(response["ok"])
            self.assertEqual(bridge.state.snapshot()["calibration"]["status"], "capturing")
            for idx in range(6):
                bridge._capture_calibration_sample({"distance": 180.0, "roll": 2.0, "pitch": -1.0, "yaw": 0.0})
            bridge._calibration_capture["started"] -= 6.0
            bridge._capture_calibration_sample({"distance": 180.0, "roll": 2.0, "pitch": -1.0, "yaw": 0.0})
            status = bridge.state.snapshot()["calibration"]
            self.assertEqual(status["status"], "loaded")
            self.assertTrue(path.exists())
            self.assertAlmostEqual(bridge.scenario_engine.cfg["presence_max_cm"], 108.0, places=3)

    def test_calibration_does_not_override_explicit_user_thresholds(self):
        engine = ScenarioEngine("desk_copilot", overrides={"presence_max_cm": 77.0})
        calibration = summarize_empty_scene(
            "desk_copilot",
            [{"distance": 180.0, "roll": 0.0, "pitch": 0.0, "yaw": 0.0} for _ in range(6)],
            6.0,
        )
        engine.apply_calibration(calibration)
        self.assertEqual(engine.cfg["presence_max_cm"], 77.0)
        self.assertNotEqual(engine.cfg["away_min_cm"], 87.0)

    def test_fast_distance_frame_preserves_cached_attitude_and_counts_queries(self):
        class FakeSerialPort:
            def __init__(self):
                self.full_calls = 0
                self.fast_calls = 0

            def sample(self, include_motion=True):
                self.full_calls += 1
                return {
                    "sample_ts": 1.0, "distance": 210.0, "roll": 1.0, "pitch": -2.0,
                    "errors": {}, "query_latencies_ms": {"distance": 1.0}, "port": "fake",
                }

            def sample_distance_fast(self):
                self.fast_calls += 1
                return {
                    "sample_ts": 1.25, "distance": 164.0, "errors": {},
                    "query_latencies_ms": {"distance": 0.5}, "port": "fake",
                }

        bridge = FocusMateBridge({
            "scenario": {"profile": "roompulse_doorway", "fast_distance": 1, "distance_poll_interval_ms": 250},
            "calibration_path": "/tmp/nonexistent-focusmate-test-calibration.json",
        }, local_only=True, no_dashboard=True)
        self.assertAlmostEqual(bridge.scenario_engine.expected_dt, 0.25, places=3)
        fake = FakeSerialPort()
        bridge.serial = fake
        first = bridge._sample_fast_distance_frame()
        second = bridge._sample_fast_distance_frame()
        self.assertEqual(fake.full_calls, 1)
        self.assertEqual(fake.fast_calls, 1)
        self.assertFalse(first.get("fast_distance_frame", False))
        self.assertTrue(second["fast_distance_frame"])
        self.assertEqual(second["distance"], 164.0)
        self.assertEqual(second["roll"], 1.0)
        self.assertEqual(second["pitch"], -2.0)

    def test_loop_wait_preserves_250ms_fast_distance_deadline(self):
        # After waking 200 ms into a 250 ms frame interval, the scheduler must
        # sleep only the remaining ~50 ms rather than another fixed 200 ms tick.
        self.assertAlmostEqual(compute_loop_wait(10.200, 10.250), 0.05, places=3)
        self.assertEqual(compute_loop_wait(10.200, 10.250, force_poll=True), 0.01)
        self.assertEqual(compute_loop_wait(10.200, 10.100), 0.01)

    def test_load_config_accepts_string_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"poll_interval_ms": 500}), encoding="utf-8")
            config = load_config(str(path))
        self.assertEqual(config["poll_interval_ms"], 500)
        self.assertIn("thresholds", config)


if __name__ == "__main__":
    unittest.main()
