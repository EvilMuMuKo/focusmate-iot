# -*- coding: utf-8 -*-
import unittest

from focusmate.collection import is_momentary_event_label, label_at, parse_label_list, parse_schedule, summarize_rows


class CollectionTests(unittest.TestCase):
    def test_parse_schedule_sorts_and_validates_transitions(self):
        schedule = parse_schedule("20=present,0=away,60.5=too_close")
        self.assertEqual(schedule, [(0.0, "away"), (20.0, "present"), (60.5, "too_close")])
        with self.assertRaises(ValueError):
            parse_schedule("bad-entry")

    def test_label_at_uses_latest_scheduled_transition(self):
        schedule = parse_schedule("0=away,20=present,40=too_close")
        self.assertEqual(label_at(schedule, 0.0), "away")
        self.assertEqual(label_at(schedule, 19.9), "away")
        self.assertEqual(label_at(schedule, 20.0), "present")
        self.assertEqual(label_at(schedule, 99.0), "too_close")

    def test_interactive_label_list_is_bounded(self):
        self.assertEqual(parse_label_list("away,present"), ["away", "present"])
        with self.assertRaises(ValueError):
            parse_label_list(",".join("l%d" % idx for idx in range(10)))


    def test_event_suffix_labels_are_momentary_not_state_intervals(self):
        self.assertTrue(is_momentary_event_label("enter_event"))
        self.assertTrue(is_momentary_event_label("out-of-bed event"))
        self.assertFalse(is_momentary_event_label("occupied"))

    def test_summary_counts_valid_distance_ratio_and_labels(self):
        rows = [
            {"type": "sample", "label": "away", "sample": {"distance": 150.0}},
            {"type": "sample", "label": "away", "sample": {"distance": None}},
            {"type": "sample", "label": "present", "sample": {"distance": 70.0}},
        ]
        summary = summarize_rows(rows)
        self.assertEqual(summary["samples"], 3)
        self.assertEqual(summary["label_counts"], {"away": 2, "present": 1})
        self.assertAlmostEqual(summary["valid_distance_ratio"], 2 / 3, places=4)
        self.assertEqual(summary["distance_min_cm"], 70.0)
        self.assertEqual(summary["distance_max_cm"], 150.0)


if __name__ == "__main__":
    unittest.main()
