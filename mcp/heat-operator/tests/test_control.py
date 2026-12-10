import math
import unittest

from heat_operator import control


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.profile = [round(100 * math.sin(i * math.pi / 16), 6) for i in range(17)]
        self.expected = [x / 2 for x in self.profile]

    def test_maximum_error_includes_every_point_and_accepts_the_limit(self):
        for error, status in [(1.0, "passed"), (1.00001, "failed")]:
            with self.subTest(error=error):
                actual = self.expected.copy()
                actual[3] += error
                check = control.verify(self.profile, 70.23, actual)
                self.assertEqual(check["status"], status)
                self.assertAlmostEqual(check["max_error_c"], error)
                if status == "failed":
                    self.assertEqual(check["reason"], "tolerance_exceeded")

    def test_correct_output_cannot_mask_a_different_request(self):
        for profile, time_s in [(self.profile, 70), ([0] * 17, 70.23)]:
            with self.subTest(time_s=time_s):
                check = control.verify(profile, time_s, self.expected)
                self.assertEqual(check["status"], "failed")
                self.assertEqual(check["reason"], "control_input_mismatch")

    def test_incomplete_or_non_numeric_output_fails(self):
        for actual in [
            None,
            [],
            self.expected[:-1],
            self.expected + [0],
            *([x] + self.expected[1:] for x in [True, "0", None, math.nan, math.inf]),
        ]:
            with self.subTest(actual=actual):
                check = control.verify(self.profile, 70.23, actual)
                self.assertEqual(check["status"], "failed")
                self.assertEqual(check["reason"], "invalid_temperature_profile")
