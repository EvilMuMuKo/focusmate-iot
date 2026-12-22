# -*- coding: utf-8 -*-
import unittest

from focusmate.dsp import BayesianRunLengthDetector, RobustDistanceTracker, window_metrics
from focusmate.scenario_engine import ScenarioEngine
from focusmate.simulation import build_catalog, run_engine, simulate_desk, simulate_nightguard, simulate_roompulse


class RobustTrackerTests(unittest.TestCase):
    def test_recovers_from_real_level_transition_without_diverging(self):
        tracker = RobustDistanceTracker()
        out = None
        for idx in range(24):
            z = 150.0 if idx < 8 else 65.0
            out = tracker.update(idx * 0.5, z)
        self.assertIsNotNone(out.distance)
        self.assertLess(abs(out.distance - 65.0), 15.0)
        self.assertGreaterEqual(out.distance, 1.0)

    def test_isolated_specular_jump_is_suppressed(self):
        tracker = RobustDistanceTracker()
        values = [60.0] * 8 + [135.0] + [60.0] * 8
        output = None
        for idx, z in enumerate(values):
            output = tracker.update(idx * 0.5, z)
        self.assertIsNotNone(output.distance)
        self.assertLess(abs(output.distance - 60.0), 8.0)

    def test_valid_ratio_counts_missing_samples_as_sensor_health_dropout(self):
        tracker = RobustDistanceTracker()
        for idx in range(10):
            tracker.update(idx * 1.0, 100.0)
        for idx in range(10, 20):
            out = tracker.update(idx * 1.0, None)
        self.assertLessEqual(out.valid_ratio_10s, 0.65)

    def test_window_metrics_detrends_ramp_for_restlessness(self):
        ramp = [(idx * 0.5, 100.0 + idx * 2.0) for idx in range(20)]
        metrics = window_metrics(ramp, 10.0, 10.0, expected_dt=0.5)
        self.assertLess(metrics["residual_rms"], 0.01)
        self.assertGreater(metrics["movement_power"], 1.0)


class BayesianChangepointTests(unittest.TestCase):
    def test_step_change_increases_short_run_posterior(self):
        detector = BayesianRunLengthDetector(hazard=0.02, mu0=1.0, beta0=0.01)
        before = 0.0
        after = 0.0
        for idx in range(70):
            value = 1.0 if idx < 35 else 0.65
            result = detector.update(value)
            if idx == 34:
                before = result["short_run_mass"]
            if idx == 39:
                after = result["short_run_mass"]
        self.assertGreater(after, before + 0.05)

    def test_bounded_tail_keeps_probability_and_parameter_arrays_aligned(self):
        detector = BayesianRunLengthDetector(hazard=0.01, mu0=1.0, beta0=0.01, max_run_length=12)
        for idx in range(40):
            detector.update(1.0)
        self.assertEqual(len(detector.run_probs), len(detector.params))
        self.assertLessEqual(len(detector.run_probs), 12)
        self.assertAlmostEqual(sum(detector.run_probs), 1.0, places=8)


class ScenarioEngineTests(unittest.TestCase):
    def test_desk_detects_close_and_sedentary_without_alert_storm(self):
        spec = simulate_desk()
        outputs, events = run_engine(spec)
        states = [out["state"] for out in outputs]
        self.assertIn("too_close", states)
        self.assertIn("sedentary", states)
        close_transitions = [e for e in events if e.get("state") == "too_close"]
        self.assertLessEqual(len(close_transitions), 2)

    def test_nightguard_latches_out_of_bed_and_reports_backrest_angle(self):
        spec = simulate_nightguard()
        outputs, events = run_engine(spec)
        states = [out["state"] for out in outputs]
        self.assertIn("sit_up", states)
        self.assertIn("out_of_bed", states)
        self.assertEqual(outputs[-1]["state"], "out_of_bed")
        situp = next(out for out in outputs if out["state"] == "sit_up")
        self.assertIsNotNone(situp.get("backrest_angle_deg"))

    def test_nightguard_situp_keeps_postural_activity_out_of_sleep_restlessness(self):
        spec = simulate_nightguard()
        outputs, _events = run_engine(spec)
        situp_rows = [out for out in outputs if out["state"] == "sit_up"]
        self.assertTrue(situp_rows)
        self.assertTrue(all(out.get("restlessness_index") == 0.0 for out in situp_rows))
        self.assertTrue(any((out.get("postural_activity_index") or 0.0) > 0.0 for out in situp_rows))

    def test_roompulse_waits_for_deep_setback_before_energy_control_recommendation(self):
        engine = ScenarioEngine("roompulse_doorway", overrides={"vacancy_setback_seconds": 2.0})
        outputs = []
        for idx in range(6):
            ts = idx * 0.5
            outputs.append(engine.update({"ts": ts, "sample_ts": ts, "distance": 210.0, "roll": 0.0, "pitch": 0.0, "yaw": 0.0}))
        self.assertEqual(outputs[3]["energy_mode"], "grace_hold")
        self.assertEqual(outputs[3]["intervention"], "none")
        self.assertEqual(outputs[4]["energy_mode"], "deep_setback")
        self.assertEqual(outputs[4]["intervention"], "energy_control_recommendation")

    def test_roompulse_exit_from_empty_marks_signed_count_mismatch_and_reset_restores_trust(self):
        engine = ScenarioEngine("roompulse_doorway", expected_dt=0.5)
        engine.baseline_distance = 210.0
        engine.crossing_rows = [
            (0.0, 210.0), (0.5, 190.0), (1.0, 160.0), (1.5, 130.0),
            (2.0, 125.0), (2.5, 180.0), (3.0, 209.0),
        ]
        event = engine._complete_crossing(3.0, "test_exit_from_empty")
        self.assertEqual(event["direction"], "exit")
        self.assertEqual(event["occupancy_count"], 0)
        self.assertEqual(event["count_mismatch_count"], 1)
        self.assertFalse(event["occupancy_count_trusted"])
        self.assertLessEqual(engine.occupancy_confidence, 0.45)
        engine.reset_occupancy(0)
        self.assertEqual(engine.count_mismatch_count, 0)
        self.assertGreaterEqual(engine.occupancy_confidence, 0.6)

    def test_roompulse_count_mismatch_blocks_energy_control_until_reset(self):
        engine = ScenarioEngine("roompulse_doorway", overrides={"vacancy_setback_seconds": 2.0}, expected_dt=0.5)
        engine.baseline_distance = 210.0
        engine.crossing_rows = [
            (0.0, 210.0), (0.5, 190.0), (1.0, 160.0), (1.5, 130.0),
            (2.0, 125.0), (2.5, 180.0), (3.0, 209.0),
        ]
        engine._complete_crossing(3.0, "test_exit_from_empty")
        out = None
        for idx in range(4, 10):
            ts = idx * 0.5
            out = engine.update({"ts": ts, "sample_ts": ts, "distance": 210.0, "roll": 0.0, "pitch": 0.0})
        self.assertEqual(out["energy_mode"], "deep_setback")
        self.assertEqual(out["intervention"], "none")
        engine.reset_occupancy(0)
        # Manual reset verifies the current count, not how long the room has
        # already been empty; the vacancy clock conservatively restarts.
        for idx in range(10, 15):
            ts = idx * 0.5
            out = engine.update({"ts": ts, "sample_ts": ts, "distance": 210.0, "roll": 0.0, "pitch": 0.0})
        self.assertEqual(out["energy_mode"], "deep_setback")
        self.assertEqual(out["intervention"], "energy_control_recommendation")

    def test_roompulse_counts_four_crossings_and_correct_directions_in_fixture(self):
        spec = simulate_roompulse()
        _outputs, events = run_engine(spec)
        crossings = [e for e in events if e.get("type") == "doorway_crossing"]
        self.assertEqual(len(crossings), 4)
        self.assertEqual([e["direction"] for e in crossings], ["enter", "enter", "exit", "exit"])
        self.assertEqual(crossings[-1]["occupancy_count"], 0)

    def test_roompulse_abstains_from_counting_ambiguous_direction(self):
        engine = ScenarioEngine("roompulse_doorway")
        engine.baseline_distance = 210.0
        engine.crossing_rows = [
            (0.0, 210.0), (0.6, 178.0), (1.2, 151.0), (1.8, 178.0), (2.4, 209.0),
        ]
        event = engine._complete_crossing(2.4, "test_symmetric")
        self.assertIsNotNone(event)
        self.assertEqual(event["direction"], "ambiguous")
        self.assertFalse(event["count_updated"])
        self.assertEqual(engine.occupancy_count, 0)
        self.assertEqual(engine.enter_count, 0)
        self.assertEqual(engine.exit_count, 0)

    def test_roompulse_flat_obstruction_abstains_instead_of_repeated_false_enter(self):
        engine = ScenarioEngine("roompulse_doorway")
        engine.baseline_distance = 210.0
        engine.crossing_rows = [(idx * 0.25, 125.0) for idx in range(16)]
        event = engine._complete_crossing(4.0, "test_flat_obstruction")
        self.assertIsNotNone(event)
        self.assertEqual(event["direction"], "ambiguous")
        self.assertFalse(event["count_updated"])
        self.assertTrue(event["static_obstruction_suspected"])
        self.assertEqual(engine.occupancy_count, 0)
        self.assertEqual(engine.enter_count, 0)

    def test_roompulse_flat_obstruction_enters_blocked_state_and_blocks_energy_control(self):
        engine = ScenarioEngine("roompulse_doorway", overrides={"vacancy_setback_seconds": 1.0}, expected_dt=0.25)
        engine.baseline_distance = 210.0
        for idx in range(8):
            ts = idx * 0.25
            engine.update({"ts": ts, "sample_ts": ts, "distance": 125.0, "roll": 0.0, "pitch": 0.0})
        engine.crossing_rows = [(idx * 0.25, 125.0) for idx in range(16)]
        engine._complete_crossing(4.0, "max_duration")
        out = engine.update({"ts": 4.25, "sample_ts": 4.25, "distance": 125.0, "roll": 0.0, "pitch": 0.0})
        self.assertEqual(out["state"], "doorway_blocked")
        self.assertTrue(out["doorway_blocked"])
        self.assertEqual(out["intervention"], "none")

    def test_roompulse_reports_mount_check_after_attachment_attitude_shift(self):
        engine = ScenarioEngine("roompulse_doorway")
        out = None
        for idx in range(12):
            out = engine.update({"sample_ts": idx * 1.0, "distance": 210.0, "roll": 1.0, "pitch": -2.0})
        self.assertNotEqual(out["state"], "mount_check")
        out = engine.update({"sample_ts": 12.0, "distance": 210.0, "roll": 18.0, "pitch": -2.0})
        self.assertEqual(out["state"], "mount_check")

    def test_desk_low_valid_echo_ratio_abstains_instead_of_occupancy_claim(self):
        engine = ScenarioEngine("desk_copilot")
        out = None
        for idx in range(12):
            out = engine.update({"sample_ts": idx * 1.0, "distance": 70.0, "roll": 0.0, "pitch": 0.0})
        self.assertIn(out["state"], {"present", "active_focus", "sedentary"})
        for idx in range(12, 24):
            out = engine.update({"sample_ts": idx * 1.0, "distance": None, "roll": 0.0, "pitch": 0.0})
        self.assertEqual(out["state"], "uncertain")

    def test_roompulse_low_valid_echo_ratio_disables_energy_recommendation(self):
        engine = ScenarioEngine("roompulse_doorway")
        for idx in range(6):
            engine.update({"sample_ts": idx * 1.0, "distance": 210.0, "roll": 0.0, "pitch": 0.0})
        out = None
        for idx in range(6, 20):
            out = engine.update({"sample_ts": idx * 1.0, "distance": None, "roll": 0.0, "pitch": 0.0})
        self.assertEqual(out["state"], "uncertain")
        self.assertEqual(out["intervention"], "none")

    def test_catalog_contains_three_complete_scenario_chains(self):
        catalog = build_catalog()
        self.assertEqual(len(catalog["scenarios"]), 3)
        for scenario in catalog["scenarios"]:
            self.assertIn("series", scenario)
            self.assertIn("inference", scenario)
            self.assertIn("metrics", scenario)
            self.assertEqual(set(scenario["chain"].keys()), {"demand", "scene", "design", "algorithm", "deployment", "monitoring"})


if __name__ == "__main__":
    unittest.main()
