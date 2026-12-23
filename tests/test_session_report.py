# -*- coding: utf-8 -*-
"""Contract tests for session-scale report aggregation."""
import unittest

from focusmate.session_report import build_session_report


def rows_for(pattern, start=1000.0, dt=0.5):
    """pattern: list of (seconds, state, focus, bout) — expands to timeline rows."""
    rows = []
    ts = start
    for seconds, state, focus, bout in pattern:
        steps = max(1, int(seconds / dt))
        for i in range(steps):
            rows.append({
                "ts": ts, "state": state, "focus": focus,
                "bout": bout + i * dt if state in {"present", "active_focus"} else 0.0,
                "seated": state in {"present", "active_focus", "disturbed"},
                "anchor": 22.0, "dev": 0.5, "disturb": state == "disturbed",
                "raw": 22.5,
            })
            ts += dt
    return rows, ts


class SessionReportTests(unittest.TestCase):
    def test_empty_window_is_honest(self):
        report = build_session_report([], window_seconds=600)
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"], "NO_DATA")

    def test_continuous_work_session_stats(self):
        rows, end = rows_for([(600, "active_focus", 80.0, 0.0)])
        report = build_session_report(rows, window_seconds=700, end_ts=end)
        self.assertTrue(report["ok"])
        self.assertAlmostEqual(report["occupancy"]["seated_ratio"], 1.0, places=2)
        self.assertEqual(report["focus"]["mean"], 80.0)
        self.assertEqual(report["sedentary"]["bout_count"], 1)
        self.assertGreater(report["sedentary"]["longest_bout_seconds"], 500.0)

    def test_away_breaks_bout_and_occupancy(self):
        rows, end = rows_for([
            (300, "active_focus", 82.0, 0.0),
            (120, "away", 40.0, 0.0),
            (300, "active_focus", 75.0, 0.0),
        ])
        report = build_session_report(rows, window_seconds=800, end_ts=end)
        self.assertEqual(report["sedentary"]["bout_count"], 2, "away break must split the bout")
        self.assertLess(report["occupancy"]["seated_ratio"], 0.9)
        self.assertGreater(report["occupancy"]["away_ratio"], 0.1)

    def test_disturbance_events_counted_on_entry_only(self):
        rows, end = rows_for([
            (100, "active_focus", 80.0, 0.0),
            (10, "disturbed", 60.0, 0.0),
            (100, "active_focus", 78.0, 0.0),
            (10, "disturbed", 62.0, 0.0),
            (60, "active_focus", 76.0, 0.0),
        ])
        report = build_session_report(rows, window_seconds=400, end_ts=end)
        self.assertEqual(report["disturbances"]["count"], 2)

    def test_window_trims_to_requested_span(self):
        rows, end = rows_for([(600, "active_focus", 80.0, 0.0)])
        report = build_session_report(rows, window_seconds=120, end_ts=end)
        self.assertLessEqual(report["window"]["actual_span_seconds"], 122.0)

    def test_focus_curve_downsampled(self):
        rows, end = rows_for([(600, "active_focus", 80.0, 0.0)])
        report = build_session_report(rows, window_seconds=700, end_ts=end)
        self.assertLessEqual(len(report["focus_curve"]), 65)
        self.assertGreater(len(report["focus_curve"]), 10)


if __name__ == "__main__":
    unittest.main()
