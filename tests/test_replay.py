# -*- coding: utf-8 -*-
import json
import tempfile
import unittest
from pathlib import Path

from focusmate.replay import binary_prediction, binary_truth, evaluate_binary_rows, load_jsonl, replay_rows, write_replay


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
