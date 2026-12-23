# -*- coding: utf-8 -*-
import unittest

from focusmate.dsp import BayesianRunLengthDetector, RobustDistanceTracker, window_metrics
from focusmate.scenario_engine import ScenarioEngine
from focusmate.simulation import (
    build_catalog,
    run_engine,
    simulate_desk,
    simulate_desk_walkby,
    simulate_nightguard,
    simulate_nightguard_beam_miss,
    simulate_nightguard_walkby,
    simulate_roompulse,
    simulate_roompulse_opposite_overlap,
    simulate_roompulse_shallow_reversal,
    simulate_roompulse_tailgating,
)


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

    def test_consistent_level_transition_recovers_on_second_raw_sample(self):
        tracker = RobustDistanceTracker()
        values = [60.0] * 8 + [120.0, 120.0, 120.4, 119.8]
        outputs = [tracker.update(idx * 0.5, z) for idx, z in enumerate(values)]
        # The first jump may legitimately be ambiguous echo evidence. Once two
        # consecutive raw samples agree at the new level, however, the tracker
        # should treat it as a real nearest-reflector transition rather than
        # spending another sample in the stale constant-velocity gate.
        self.assertIsNotNone(outputs[9].distance)
        self.assertLess(abs(outputs[9].distance - 120.0), 15.0)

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



    def test_nightguard_bedside_walkbys_do_not_create_exit_alert(self):
        spec = simulate_nightguard_walkby(seed=9407)
        outputs, events = run_engine(spec)
        self.assertNotIn("out_of_bed", [out["state"] for out in outputs])
        self.assertFalse(any(event.get("state") == "out_of_bed" for event in events))
        self.assertTrue(any(out["state"] == "uncertain" for out in outputs))

    def test_nightguard_noise_floor_suppresses_sensor_noise_but_not_body_motion(self):
        spec = simulate_nightguard()
        outputs, _events = run_engine(spec)
        quiet = [out.get("restlessness_index", 0.0) for out in outputs if 35.0 <= float(out.get("ts") or 0.0) < 58.0]
        moving = [out.get("restlessness_index", 0.0) for out in outputs if 62.0 <= float(out.get("ts") or 0.0) < 75.0]
        self.assertTrue(quiet)
        self.assertTrue(moving)
        self.assertLessEqual(max(quiet), 5.0)
        self.assertGreater(sum(moving) / len(moving), 40.0)
        self.assertGreater(max(moving), 75.0)

    def test_nightguard_brief_beam_miss_does_not_create_exit_alert_or_false_restlessness(self):
        spec = simulate_nightguard_beam_miss(seed=9507)
        outputs, events = run_engine(spec)
        self.assertNotIn("out_of_bed", [out["state"] for out in outputs])
        self.assertFalse(any(event.get("state") == "out_of_bed" for event in events))
        self.assertTrue(any(out["state"] == "uncertain" for out in outputs))
        # A one/two-second specular beam miss is a level-transition artifact, not
        # oscillatory sleep activity. Robust restlessness features must trim that
        # transient instead of saturating at 100 for the next five seconds.
        beam_rows = [out for out in outputs if 42.0 <= float(out.get("ts") or 0.0) <= 56.0]
        self.assertTrue(beam_rows)
        self.assertLess(max(out.get("restlessness_index", 0.0) for out in beam_rows), 10.0)
        self.assertNotIn("occupied_moving", [out["state"] for out in beam_rows])

    def test_desk_close_release_recovers_within_one_sample_after_consistent_echo(self):
        spec = simulate_desk()
        outputs, _events = run_engine(spec)
        false_close_rows = [
            (row, out) for row, out in zip(spec["series"], outputs)
            if out["state"] == "too_close" and row["truth_state"] != "too_close"
        ]
        self.assertLessEqual(len(false_close_rows), 1)

    def test_desk_brief_passerbys_do_not_confirm_occupancy(self):
        spec = simulate_desk_walkby(seed=7501)
        outputs, _events = run_engine(spec)
        occupied_states = {"present", "active_focus", "too_close", "sedentary"}
        self.assertFalse(any(out["state"] in occupied_states for out in outputs))
        self.assertTrue(any(out["state"] == "uncertain" for out in outputs))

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


    def test_roompulse_shallow_reversal_abstains_from_count_update(self):
        spec = simulate_roompulse_shallow_reversal(seed=8304)
        outputs, events = run_engine(spec)
        crossings = [e for e in events if e.get("type") == "doorway_crossing"]
        self.assertTrue(crossings)
        self.assertTrue(all(not e.get("count_updated") for e in crossings))
        self.assertTrue(all(e.get("direction") == "ambiguous" for e in crossings))
        self.assertTrue(any(e.get("traversal_evidence_ok") is False for e in crossings))
        self.assertEqual(outputs[-1]["occupancy_count"], 0)



    def test_roompulse_obstruction_onset_and_release_do_not_manufacture_crossing_counts(self):
        engine = ScenarioEngine("roompulse_doorway", expected_dt=0.25)
        events = []
        ts = 0.0
        while ts < 2.0:
            engine.update({"ts": ts, "sample_ts": ts, "distance": 210.0, "roll": 0.0, "pitch": 0.0})
            ts += 0.25
        while ts < 11.0:
            result = engine.update({"ts": ts, "sample_ts": ts, "distance": 125.0, "roll": 0.0, "pitch": 0.0})
            events.extend(result["events"])
            ts += 0.25
        release_start = ts
        while ts < release_start + 2.0:
            u = (ts - release_start) / 2.0
            result = engine.update({"ts": ts, "sample_ts": ts, "distance": 125.0 + 85.0 * u, "roll": 0.0, "pitch": 0.0})
            events.extend(result["events"])
            ts += 0.25
        while ts < release_start + 5.0:
            result = engine.update({"ts": ts, "sample_ts": ts, "distance": 210.0, "roll": 0.0, "pitch": 0.0})
            events.extend(result["events"])
            ts += 0.25
        crossings = [event for event in events if event.get("type") == "doorway_crossing"]
        self.assertTrue(crossings)
        self.assertTrue(all(event.get("static_obstruction_suspected") for event in crossings))
        self.assertTrue(all(not event.get("count_updated") for event in crossings))
        self.assertEqual(engine.occupancy_count, 0)
        self.assertFalse(engine.doorway_blocked)


    def test_roompulse_high_rate_noise_does_not_manufacture_false_overlap(self):
        spec = simulate_roompulse(seed=8304, dt=0.25, noise_scale=1.6, outlier_scale=1.6)
        outputs, events = run_engine(spec)
        crossings = [e for e in events if e.get("type") == "doorway_crossing"]
        self.assertEqual(len(crossings), 4)
        self.assertTrue(all(not e.get("multi_person_overlap_suspected") for e in crossings))
        self.assertTrue(all(e.get("count_updated") for e in crossings))
        self.assertEqual(outputs[-1]["occupancy_count"], 0)

    def test_roompulse_tailgating_multi_peak_blocks_count_update_as_overlap_uncertainty(self):
        spec = simulate_roompulse_tailgating(seed=8304)
        outputs, events = run_engine(spec)
        crossings = [e for e in events if e.get("type") == "doorway_crossing"]
        self.assertTrue(crossings)
        self.assertTrue(any(e.get("multi_person_overlap_suspected") for e in crossings))
        self.assertTrue(any(e.get("overlap_blocked_count_update") for e in crossings))
        self.assertTrue(any(e.get("estimated_peak_count") == 2 for e in crossings))
        self.assertTrue(all(not e.get("count_updated") for e in crossings))
        self.assertEqual(outputs[-1]["occupancy_count"], 0)

    def test_roompulse_high_rate_opposite_overlap_abstains_and_preserves_signed_count(self):
        spec = simulate_roompulse_opposite_overlap(seed=8304, dt=0.25)
        outputs, events = run_engine(spec)
        crossings = [e for e in events if e.get("type") == "doorway_crossing"]
        self.assertGreaterEqual(len(crossings), 2)
        self.assertEqual(crossings[0]["direction"], "enter")
        self.assertEqual(crossings[-1]["direction"], "ambiguous")
        self.assertFalse(crossings[-1]["count_updated"])
        self.assertEqual(outputs[-1]["occupancy_count"], 1)

    def test_roompulse_reports_mount_check_after_attachment_attitude_shift(self):
        engine = ScenarioEngine("roompulse_doorway")
        out = None
        for idx in range(12):
            out = engine.update({"sample_ts": idx * 1.0, "distance": 210.0, "roll": 1.0, "pitch": -2.0})
        self.assertNotEqual(out["state"], "mount_check")
        out = engine.update({"sample_ts": 12.0, "distance": 210.0, "roll": 18.0, "pitch": -2.0})
        self.assertEqual(out["state"], "mount_check")

    # ---------------------------------------------------------- rear-mount desk
    def _drive_rear_desk(self, distances, dt=0.5):
        engine = ScenarioEngine("desk_copilot", overrides={"mount_mode": "rear"})
        ts = 1000.0
        outs = []
        for d in distances:
            out = engine.update({"sample_ts": ts, "distance": d, "roll": 0.0, "pitch": 1.0, "yaw": 90.0})
            outs.append(out)
            ts += dt
        return outs

    def test_rear_mount_close_range_sitting_is_not_flagged_too_close(self):
        # Rear-mounted sensor: the occupant's back is permanently at 18-30cm.
        # This must not raise any close-range or strain episode.
        outs = self._drive_rear_desk([22.0 + (i % 3) for i in range(240)])
        states = set(o["state"] for o in outs[40:])
        self.assertNotIn("too_close", states)
        self.assertNotIn("posture_strain", states)
        self.assertIn("sedentary", states, "constant still sitting should accumulate sedentary time at close range")
        last = outs[-1]
        self.assertIsNotNone(last["seat_baseline_cm"])
        self.assertAlmostEqual(last["seat_baseline_cm"], 23.0, delta=2.5)

    def test_rear_mount_sustained_forward_lean_raises_posture_strain(self):
        rows = [23.0] * 120  # learn baseline while seated upright
        rows += [23.0 + 16.0] * 40  # lean forward 16cm sustained
        outs = self._drive_rear_desk(rows)
        states = [o["state"] for o in outs]
        self.assertIn("posture_strain", states)
        strain_outs = [o for o in outs if o["state"] == "posture_strain"]
        self.assertGreaterEqual(strain_outs[0]["posture_deviation_cm"], 10.0)

    def test_rear_mount_brief_reach_does_not_raise_strain(self):
        rows = [23.0] * 120
        rows += [41.0] * 6  # 3 seconds reach for water, below confirm threshold
        rows += [23.0] * 60
        outs = self._drive_rear_desk(rows)
        self.assertNotIn("posture_strain", [o["state"] for o in outs])

    def test_rear_mount_away_resets_baseline_and_strain_recovers(self):
        rows = [23.0] * 120
        rows += [23.0 + 18.0] * 40  # strain episode
        rows += [23.0] * 30  # sit back: strain should release
        outs = self._drive_rear_desk(rows)
        tail = [o["state"] for o in outs[-20:]]
        self.assertNotIn("posture_strain", tail)

    def _drive_desktop_desk(self, distances, dt=0.5):
        engine = ScenarioEngine("desk_copilot", overrides={"mount_mode": "desktop"})
        ts = 1000.0
        outs = []
        for d in distances:
            out = engine.update({"sample_ts": ts, "distance": d, "roll": 0.0, "pitch": 1.0, "yaw": 90.0})
            outs.append(out)
            ts += dt
        return outs

    def test_desktop_in_band_continuous_seating_accumulates_bout(self):
        outs = self._drive_desktop_desk([22.5] * 200)
        tail = outs[-1]
        self.assertIn(tail["state"], {"present", "active_focus"})
        self.assertGreater(tail["sedentary_seconds"], 60.0, "sitting bout should accumulate while seated")
        self.assertGreater(tail["focus_score"], 70.0, "stable in-band work should charge the focus integrator")

    def test_desktop_typing_rest_alternation_never_reads_away(self):
        # his real pattern: typing 22cm plateaus alternating with rest 40cm
        rows = []
        for _i in range(6):
            rows += [22.5] * 60   # typing a while
            rows += [40.0] * 30   # hands off, reading
        outs = self._drive_desktop_desk(rows)
        states = [o["state"] for o in outs]
        self.assertNotIn("away", states)
        # and still counts one continuous bout: seated throughout
        self.assertGreater(outs[-1]["sedentary_seconds"], 200.0)

    def test_desktop_true_absence_needs_sustained_evidence(self):
        rows = [22.5] * 120  # seated
        rows += [170.0] * 8  # stands up and walks away — but only 4s so far
        outs = self._drive_desktop_desk(rows)
        self.assertNotIn("away", [o["state"] for o in outs[-8:]], "away must not fire on brief far readings")
        rows2 = [22.5] * 120 + [170.0] * 40
        outs2 = self._drive_desktop_desk(rows2)
        self.assertIn("away", [o["state"] for o in outs2[-10:]], "sustained far echo must eventually confirm away")

    def test_desktop_spike_drops_focus_but_never_flips_away_instantly(self):
        rows = [22.5] * 100
        rows += [3.0]  # one violent occlusion spike (hand slaps over sensor)
        rows += [22.5] * 30
        outs = self._drive_desktop_desk(rows)
        states = [o["state"] for o in outs]
        self.assertNotIn("away", states)
        before = outs[99]["focus_score"]
        after = outs[101]["focus_score"]
        self.assertLess(after, before, "disturbance spike should cost focus")

    def test_desktop_seated_calibration_sets_anchor_and_band(self):
        from focusmate.calibration import InstallationCalibration
        cal = InstallationCalibration(
            profile="desk_copilot", created_at=1.0, empty_distance_cm=24.0, distance_noise_cm=1.0,
            roll_deg=0.0, pitch_deg=1.0, yaw_deg=90.0, valid_samples=20, duration_seconds=20.0,
            source="seated_reference", seated_center_cm=24.0, seated_spread_cm=3.0,
        )
        engine = ScenarioEngine("desk_copilot", overrides={"mount_mode": "desktop"})
        engine.apply_calibration(cal)
        self.assertAlmostEqual(engine.anchor_center_cm, 24.0)
        self.assertGreaterEqual(engine.anchor_halfwidth_cm, 7.0)

    def test_front_mount_absolute_close_threshold_preserved(self):
        # Legacy front-mount semantics unchanged: no baseline logic interferes.
        engine = ScenarioEngine("desk_copilot")
        ts = 1000.0
        states = []
        for i in range(160):
            d = 60.0 if i < 80 else 30.0
            out = engine.update({"sample_ts": ts, "distance": d, "roll": 0.0, "pitch": 1.0, "yaw": 90.0})
            states.append(out["state"])
            ts += 0.5
        self.assertIn("too_close", states[80:])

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
