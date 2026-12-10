import math
import unittest

import numpy as np
from heat_operator import model


class ModelTests(unittest.TestCase):
    def test_each_mode_decays_at_its_own_rate(self):
        x = np.arange(17) * math.pi / 16
        for first, second in [(100, 0), (0, 80), (40, -30)]:
            profile = first * np.sin(x) + second * np.sin(2 * x)
            expected = first * np.sin(x) / 2 + second * np.sin(2 * x) / 16
            with self.subTest(first=first, second=second):
                output = model.HeatOperator().predict(profile.tolist(), 70.23)
                self.assertEqual(len(output), 17)
                np.testing.assert_allclose(output, expected, atol=1, rtol=0)
                self.assertEqual((output[0], output[-1]), (0, 0))

    def test_time_range_includes_both_endpoints(self):
        initial = (100 * np.sin(np.arange(17) * math.pi / 16)).tolist()
        operator = model.HeatOperator()
        np.testing.assert_allclose(operator.predict(initial, 0), initial, atol=1e-10)
        self.assertAlmostEqual(operator.predict(initial, 300)[8], 5.177, delta=0.1)
        for time_s in [-0.001, 300.001, math.nan, math.inf, None, True, "70.23"]:
            with self.subTest(time_s=time_s), self.assertRaises(ValueError):
                operator.predict(initial, time_s)

    def test_rejects_invalid_profiles_instead_of_projecting_them_silently(self):
        operator = model.HeatOperator()
        for profile in [
            None,
            [],
            [0] * 16,
            [0] * 18,
            [1] + [0] * 16,
            [0] * 8 + [20] + [0] * 8,
            *([0] * 16 + [value] for value in [None, True, "0", math.inf, math.nan]),
        ]:
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                operator.predict(profile, 10)
