# -*- coding: utf-8 -*-
import json
import tempfile
import unittest
from pathlib import Path

from focusmate.replay import (
    binary_prediction,
    binary_truth,
    evaluate_binary_rows,
    evaluate_event_rows,
    infer_beam_orientation,
    load_jsonl,
    replay_rows,
    write_replay,
)
from focusmate.simulation import simulate_roompulse


class ReplayTests(unittest.TestCase):
    def test_binary_truth_and_prediction_semantics(self):
        self.assertTrue(binary_truth("desk_copilot", "present"))
        self.assertFalse(binary_truth("desk_copilot", "away"))
        self.assertIsNone(binary_truth("desk_copilot", "walking_past"))
        self.assertTrue(binary_prediction("desk_copilot", "active_focus"))
        self.assertFalse(binary_prediction("desk_copilot", "away"))
        self.assertIsNone(binary_prediction("desk_copilot", "uncertain"))

    def test_evaluate_binary_rows_reports_confusion(self):
        rows = [
            {"label": "present", "inference": {"state": "present"}},
            {"label": "present", "inference": {"state": "away"}},
            {"label": "away", "inference": {"state": "away"}},
            {"label": "away", "inference": {"state": "uncertain"}},
        ]
        metrics = evaluate_binary_rows(rows, "desk_copilot")
        self.assertEqual(metrics["binary_labeled_frames"], 4)
        self.assertEqual(metrics["binary_scored_frames"], 3)
        self.assertEqual(metrics["binary_uncertain_frames"], 1)
        self.assertAlmostEqual(metrics["binary_accuracy"], 2 / 3, places=4)
        self.assertEqual(metrics["confusion"]["fn"], 1)


    def test_roompulse_event_matching_scores_detection_direction_and_latency(self):
        truth = [
            {"ts": 10.0, "kind": "enter"},
            {"ts": 20.0, "kind": "exit"},
        ]
        predicted = [
            {"ts": 11.2, "kind": "enter"},
            {"ts": 19.5, "kind": "ambiguous"},
            {"ts": 30.0, "kind": "exit"},
        ]
        metrics = evaluate_event_rows(truth, predicted, "roompulse_doorway", tolerance_seconds=3.0)
        self.assertEqual(metrics["event_truth_count"], 2)
        self.assertEqual(metrics["event_prediction_count"], 3)
        self.assertEqual(metrics["event_matches"], 2)
        self.assertEqual(metrics["event_false_alarms"], 1)
        self.assertAlmostEqual(metrics["event_mean_abs_latency_seconds"], 0.85, places=3)
        self.assertEqual(metrics["event_direction_correct"], 1)
        self.assertEqual(metrics["event_direction_accuracy"], 0.5)
        self.assertEqual(metrics["event_ambiguous_predictions"], 1)


    def test_beam_orientation_inference_uses_signed_template_evidence(self):
        input_rows = [
            {"type": "label_event", "elapsed_seconds": 10.0, "label": "enter_event"},
            {"type": "label_event", "elapsed_seconds": 20.0, "label": "enter_event"},
            {"type": "label_event", "elapsed_seconds": 30.0, "label": "exit_event"},
            {"type": "label_event", "elapsed_seconds": 40.0, "label": "exit_event"},
        ]
        output_rows = []
        for ts, margin in [(10.5, 0.4), (20.5, 0.3), (30.5, -0.35), (40.5, -0.45)]:
            output_rows.append({
                "type": "inference_event",
                "elapsed_seconds": ts,
                "event": {"type": "doorway_crossing", "template_margin": margin, "traversal_evidence_ok": True},
            })
        result = infer_beam_orientation(input_rows, output_rows)
        self.assertEqual(result["status"], "suggestion")
        self.assertTrue(result["suggested_beam_tilted_inside"])
        self.assertEqual(result["usable_pairs"], 4)
        self.assertGreater(result["confidence"], 0.8)

    def test_beam_orientation_requires_both_enter_and_exit_pairs(self):
        result = infer_beam_orientation([], [])
        self.assertEqual(result["status"], "insufficient_labeled_crossings")
        self.assertEqual(result["usable_pairs"], 0)

    def test_replay_roompulse_fixture_writes_inference_events_and_event_metrics(self):
        spec = simulate_roompulse(duration=90.0)
        rows = [{"type": "metadata", "profile": "roompulse_doorway"}]
        for crossing in spec["truth_crossings"]:
            if crossing["ts"] >= 90.0:
                continue
            rows.append({
                "type": "label_event",
                "ts": crossing["ts"],
                "elapsed_seconds": crossing["ts"],
                "label": crossing["direction"] + "_event",
                "source": "fixture",
            })
        for sample in spec["series"]:
            if sample["ts"] > 90.0:
                continue
            rows.append({
                "type": "sample",
                "ts": sample["ts"],
                "elapsed_seconds": sample["ts"],
                "label": sample.get("truth_state"),
                "sample": sample,
            })
        output_rows, metrics = replay_rows(rows, "roompulse_doorway", overrides=spec.get("engine_overrides"), expected_dt=spec["dt"])
        event_rows = [row for row in output_rows if row.get("type") == "inference_event"]
        self.assertTrue(any((row.get("event") or {}).get("type") == "doorway_crossing" for row in event_rows))
        self.assertEqual(metrics["event_truth_count"], 2)
        self.assertGreaterEqual(metrics["event_prediction_count"], 1)
        self.assertIn("event_mean_abs_latency_seconds", metrics)
        self.assertIn("event_direction_accuracy", metrics)

    def test_replay_jsonl_roundtrip_writes_metrics(self):
        rows = [{"type": "metadata", "profile": "desk_copilot"}]
        for idx in range(12):
            ts = idx * 0.5
            rows.append({
                "type": "sample", "ts": ts, "elapsed_seconds": ts, "label": "away" if idx < 6 else "present",
                "sample": {"sample_ts": ts, "distance": 150.0 if idx < 6 else 65.0, "roll": 0.0, "pitch": 0.0, "yaw": 0.0},
            })
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "session.jsonl"
            source.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            loaded = load_jsonl(source)
            self.assertEqual(len(loaded), len(rows))
            output = Path(tmp) / "session.inference.jsonl"
            metrics = write_replay(source, output, "")
            self.assertTrue(output.exists())
            self.assertEqual(metrics["profile"], "desk_copilot")
            self.assertEqual(metrics["samples"], 12)
            self.assertGreater(metrics["valid_distance_ratio"], 0.99)


if __name__ == "__main__":
    unittest.main()
