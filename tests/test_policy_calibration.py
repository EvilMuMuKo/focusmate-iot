# -*- coding: utf-8 -*-
import unittest

from focusmate.policy_calibration import operating_cost


class PolicyCalibrationTests(unittest.TestCase):
    def test_operating_cost_penalizes_wrong_count_more_than_abstention(self):
        wrong = operating_cost({
            "final_occupancy_error": 1,
            "mean_abs_occupancy_error": 0.5,
            "wrong_direction_decisions": 1,
        })
        abstain = operating_cost({
            "final_occupancy_error": 1,
            "mean_abs_occupancy_error": 0.5,
            "direction_abstention_count": 1,
        })
        self.assertGreater(wrong, abstain)

    def test_operating_cost_is_zero_for_clean_replay(self):
        self.assertEqual(operating_cost({}), 0.0)


if __name__ == "__main__":
    unittest.main()
