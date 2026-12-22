# -*- coding: utf-8 -*-
import time
import unittest

from focusmate.analytics import FocusAnalyzer
from focusmate.buzzer_music import BuzzerMusicPlayer, MusicPattern, Note, get_pattern, public_patterns
from focusmate.protocol import parse_line


class ProtocolTests(unittest.TestCase):
    def test_parse_data_line(self):
        parsed = parse_line("DATA DIST d=42.5")
        self.assertEqual(parsed["kind"], "data")
        self.assertEqual(parsed["type"], "DIST")
        self.assertEqual(parsed["fields"]["d"], 42.5)

    def test_parse_uid_preserves_string(self):
        parsed = parse_line("DATA UID id=00ABC123")
        self.assertEqual(parsed["fields"]["id"], "00ABC123")

    def test_parse_status_hex_mask(self):
        parsed = parse_line("OK STATUS led=0x05 beep=0 key0=0 key1=1 imu=1 env=1")
        self.assertEqual(parsed["kind"], "ok")
        self.assertEqual(parsed["type"], "STATUS")
        self.assertEqual(parsed["fields"]["led"], 5)
        self.assertEqual(parsed["fields"]["imu"], 1)


class AnalyzerTests(unittest.TestCase):
    def test_alternating_ultrasound_edges_do_not_create_alert_storm(self):
        analyzer = FocusAnalyzer({"warning_confirm_seconds": 2.2, "presence_confirm_seconds": 1.5})
        events = []
        for idx in range(12):
            result = analyzer.update({
                "sample_ts": 1000 + idx,
                "distance": 25 if idx % 2 == 0 else 54,
                "roll": 0,
                "pitch": 0,
            })
            events.extend(result.events)
        distance_alarms = [e for e in events if e["method"] == "distance_alarm"]
        self.assertLessEqual(len(distance_alarms), 1)

    def test_persistent_far_distance_clears_close_state_once(self):
        analyzer = FocusAnalyzer({"warning_confirm_seconds": 1.0, "presence_confirm_seconds": 0.5})
        first = analyzer.update({"sample_ts": 1000, "distance": 20, "roll": 0, "pitch": 0})
        self.assertTrue(first.too_close)
        clear_events = []
        for idx in range(1, 7):
            result = analyzer.update({"sample_ts": 1000 + idx, "distance": 60, "roll": 0, "pitch": 0})
            clear_events.extend(result.events)
        alarms = [e for e in clear_events if e["method"] == "distance_alarm"]
        self.assertEqual(len(alarms), 1)
        self.assertEqual(alarms[0]["params"]["state"], 0)

    def test_mount_baseline_supports_non_level_installation(self):
        analyzer = FocusAnalyzer({"warning_confirm_seconds": 0.5})
        first = analyzer.update({"sample_ts": 1000, "distance": 60, "roll": 155.0, "pitch": -16.0})
        self.assertFalse(first.mount_tilted)
        moved = None
        for idx in range(1, 5):
            moved = analyzer.update({"sample_ts": 1000 + idx, "distance": 60, "roll": 175.0, "pitch": -16.0})
        self.assertTrue(moved.mount_tilted)


class BuzzerMusicTests(unittest.TestCase):
    def test_patterns_are_public_and_bounded(self):
        patterns = public_patterns()
        self.assertGreaterEqual(len(patterns), 2)
        pattern = get_pattern("senbonzakura_warning")
        self.assertEqual(pattern.bpm, 154)
        self.assertEqual(len(pattern.notes), 18)
        self.assertLess(pattern.total_ms, 6000)

    def test_player_emits_notes_without_blocking(self):
        pattern = MusicPattern("test", "test", 120, (Note(440, 5, 1), Note(550, 5, 1)), "test")
        player = BuzzerMusicPlayer()
        player.start(pattern)
        sent = []
        player.tick(lambda hz, ms: sent.append((hz, ms)) or True)
        time.sleep(0.015)
        player.tick(lambda hz, ms: sent.append((hz, ms)) or True)
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0][0], 440)
        self.assertEqual(sent[1][0], 550)


if __name__ == "__main__":
    unittest.main()
