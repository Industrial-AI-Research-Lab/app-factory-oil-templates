from __future__ import annotations

from copy import deepcopy

from calculation_fixtures import AS_OF, CalculationTestCase, WellPadCalculations


class ExpectedRateCalculationTests(CalculationTestCase):
    def test_expected_rate_uses_robust_thirty_day_regression(self) -> None:
        expected = {
            "124": (3.3998, 2.384, 1.0158),
            "121": (3.0003, 3.011, -0.0107),
            "126": (3.3997, 1.703, 1.6967),
            "127": (3.4001, 3.402, -0.0019),
        }

        for well_id, values in expected.items():
            with self.subTest(well_id=well_id):
                result = self.calculations.expected_liquid_rate(AS_OF, well_id=well_id)
                self.assertEqual(result["status"], "ok")
                self.assertEqual(
                    (
                        result["data"]["expected_liquid_m3_h"],
                        result["data"]["measured_liquid_m3_h"],
                        result["data"]["gap_m3_h"],
                    ),
                    values,
                )
                self.assertEqual(
                    result["data"]["method"]["name"],
                    "thirty_day_operating_regression_v1",
                )
                self.assertEqual(result["data"]["inputs"]["well_id"], well_id)
                self.assertEqual(result["data"]["training"]["required_hours"], 720)
                self.assertGreaterEqual(result["data"]["training"]["inlier_hours"], 576)

        flowmeter = self.calculations.expected_liquid_rate(AS_OF, well_id="126")
        self.assertGreater(flowmeter["data"]["training"]["outlier_hours"], 0)

    def test_expected_rate_returns_pad_totals_and_well_manifolds(self) -> None:
        result = self.calculations.expected_liquid_rate(AS_OF, pad_id="7")
        by_well = {item["well_id"]: item for item in result["data"]["by_well"]}

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["data"]["included_wells"], 8)
        self.assertEqual(result["data"]["excluded_wells"], 0)
        self.assertEqual(len(by_well), 8)
        self.assertEqual(by_well["121"]["manifold_id"], "7-a")
        self.assertEqual(by_well["124"]["manifold_id"], "7-b")
        self.assertEqual(result["data"]["expected_liquid_m3_h"], 26.0)
        self.assertEqual(result["data"]["measured_liquid_m3_h"], 23.318)
        self.assertEqual(result["data"]["gap_m3_h"], 2.682)
        self.assertEqual(result["data"]["relative_deviation"], 0.1032)

    def test_expected_rate_reports_short_and_incomplete_training_history(self) -> None:
        short = self.calculations.expected_liquid_rate(
            "2026-01-10T00:00:00Z", well_id="124"
        )
        boundary_dataset = deepcopy(self.dataset)
        boundary_training = [
            row
            for row in boundary_dataset.series_by_well["125"]
            if "2026-03-01T23:00:00Z" <= row["ts"] <= "2026-03-31T22:00:00Z"
        ]
        for row in boundary_training[:144]:
            row["liquid_rate_m3_h"] = None
        boundary = WellPadCalculations(boundary_dataset).expected_liquid_rate(
            AS_OF, well_id="125"
        )
        incomplete_dataset = deepcopy(boundary_dataset)
        next_row = next(
            row
            for row in incomplete_dataset.series_by_well["125"]
            if row["ts"] == boundary_training[144]["ts"]
        )
        next_row["liquid_rate_m3_h"] = None
        incomplete = WellPadCalculations(incomplete_dataset).expected_liquid_rate(
            AS_OF, well_id="125"
        )

        self.assertEqual(
            (short["status"], short["reason"]),
            ("empty", "insufficient_history"),
        )
        self.assertEqual(
            (incomplete["status"], incomplete["reason"]),
            ("empty", "insufficient_data"),
        )
        self.assertEqual(boundary["status"], "ok")
        self.assertEqual(boundary["data"]["training"]["usable_hours"], 576)
        self.assertEqual(incomplete["data"]["training"]["usable_hours"], 575)

    def test_missing_target_input_is_not_replaced_with_zero(self) -> None:
        dataset = deepcopy(self.dataset)
        target = next(
            row for row in dataset.series_by_well["124"] if row["ts"] == AS_OF
        )
        target["intake_pressure_bar"] = None
        calculations = WellPadCalculations(dataset)

        expected = calculations.expected_liquid_rate(AS_OF, well_id="124")
        decomposition = calculations.decompose_shortfall(AS_OF, AS_OF, well_id="124")

        self.assertIsNone(expected["data"]["expected_liquid_m3_h"])
        self.assertIsNone(expected["data"]["gap_m3_h"])
        self.assertIn(
            f"series.124.{AS_OF}.intake_pressure_bar", expected["missing_fields"]
        )
        self.assertEqual(
            (decomposition["status"], decomposition["reason"]),
            ("empty", "insufficient_data"),
        )

    def test_stopped_hour_has_zero_expected_rate_without_mode_inputs(self) -> None:
        dataset = deepcopy(self.dataset)
        stopped_ts = "2026-03-31T00:00:00Z"
        target = next(
            row for row in dataset.series_by_well["127"] if row["ts"] == stopped_ts
        )
        target["esp_frequency_hz"] = None
        target["intake_pressure_bar"] = None
        target["line_pressure_bar"] = None
        calculations = WellPadCalculations(dataset)

        expected = calculations.expected_liquid_rate(stopped_ts, well_id="127")
        decomposition = calculations.decompose_shortfall(
            stopped_ts, stopped_ts, well_id="127"
        )

        self.assertEqual(expected["data"]["expected_liquid_m3_h"], 0.0)
        self.assertEqual(expected["data"]["measured_liquid_m3_h"], 0.0)
        self.assertEqual(expected["data"]["gap_m3_h"], 0.0)
        self.assertEqual(decomposition["data"]["downtime_m3"], 2.72)
        self.assertEqual(decomposition["missing_fields"], [])

    def test_targets_have_explicit_states(self) -> None:
        ambiguous = self.calculations.expected_liquid_rate(
            AS_OF, well_id="124", pad_id="7"
        )
        unknown = self.calculations.expected_liquid_rate(AS_OF, well_id="999")

        self.assertEqual(ambiguous["reason"], "ambiguous_target")
        self.assertEqual(unknown["reason"], "unknown_well")
