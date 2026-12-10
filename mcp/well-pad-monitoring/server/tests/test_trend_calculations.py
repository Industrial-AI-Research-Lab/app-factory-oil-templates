from __future__ import annotations

from copy import deepcopy

from calculation_fixtures import (
    AS_OF,
    DATASET_START,
    TREND_START,
    CalculationTestCase,
    WellPadCalculations,
)


class TrendCalculationTests(CalculationTestCase):
    def test_segmented_regression_detects_gradual_and_step_changes(self) -> None:
        gradual = self.calculations.detect_trend_change(
            "124", "oil_rate", TREND_START, AS_OF
        )
        step = self.calculations.detect_trend_change(
            "126", "oil_rate", TREND_START, AS_OF
        )
        backpressure = self.calculations.detect_trend_change(
            "121", "oil_rate", TREND_START, AS_OF
        )

        self.assertEqual(gradual["status"], "ok")
        self.assertEqual(gradual["data"]["onset"], "2026-03-29T00:00:00Z")
        self.assertEqual(gradual["data"]["character"], "gradual")
        self.assertEqual(step["status"], "ok")
        self.assertEqual(step["data"]["onset"], "2026-03-30T12:00:00Z")
        self.assertEqual(step["data"]["character"], "step")
        self.assertEqual(backpressure["status"], "ok")
        self.assertEqual(backpressure["data"]["onset"], "2026-03-30T00:00:00Z")
        self.assertEqual(backpressure["data"]["character"], "gradual")
        self.assertEqual(
            gradual["data"]["method"]["name"], "piecewise_linear_decline_v1"
        )

    def test_trend_change_rejects_unknown_signal_and_one_point(self) -> None:
        unsupported = self.calculations.detect_trend_change(
            "124", "liquid_rate", TREND_START, AS_OF
        )
        one_point = self.calculations.detect_trend_change(
            "124", "oil_rate", AS_OF, AS_OF
        )

        self.assertEqual(unsupported["reason"], "unsupported_signal")
        self.assertEqual(
            (one_point["status"], one_point["reason"]),
            ("empty", "insufficient_history"),
        )

    def test_trend_change_reports_no_change_for_stable_well(self) -> None:
        result = self.calculations.detect_trend_change(
            "125", "oil_rate", TREND_START, AS_OF
        )

        self.assertEqual(
            (result["status"], result["reason"]), ("empty", "no_trend_change")
        )

    def test_trend_change_rejects_onset_at_search_boundary(self) -> None:
        result = self.calculations.detect_trend_change(
            "124", "oil_rate", "2026-03-29T12:00:00Z", AS_OF
        )

        self.assertEqual(
            (result["status"], result["reason"]),
            ("empty", "onset_at_search_boundary"),
        )

    def test_trend_change_reports_requested_window_outside_history(self) -> None:
        before = self.calculations.detect_trend_change(
            "124", "oil_rate", "2025-01-01T00:00:00Z", AS_OF
        )
        after = self.calculations.detect_trend_change(
            "124", "oil_rate", TREND_START, "2026-04-01T00:00:00Z"
        )

        for result in (before, after):
            with self.subTest(result=result):
                self.assertEqual(
                    (result["status"], result["reason"]),
                    ("empty", "insufficient_history"),
                )
                self.assertEqual(
                    result["data"]["inputs"]["available_start"], DATASET_START
                )
                self.assertEqual(result["data"]["inputs"]["available_end"], AS_OF)

        exact = self.calculations.detect_trend_change(
            "124", "oil_rate", DATASET_START, AS_OF
        )
        self.assertEqual(exact["status"], "ok")
        self.assertEqual(exact["data"]["inputs"]["coverage"], 1.0)

    def test_trend_change_reports_low_coverage(self) -> None:
        dataset = deepcopy(self.dataset)
        candidates = [
            row
            for row in dataset.series_by_well["125"]
            if TREND_START <= row["ts"] <= AS_OF
        ]
        for row in candidates[:20]:
            row["liquid_rate_m3_h"] = None
        calculations = WellPadCalculations(dataset)

        result = calculations.detect_trend_change("125", "oil_rate", TREND_START, AS_OF)

        self.assertEqual(
            (result["status"], result["reason"]),
            ("empty", "insufficient_data"),
        )
        self.assertEqual(result["data"]["inputs"]["requested_hours"], 96)
        self.assertEqual(result["data"]["inputs"]["available_hours"], 96)
        self.assertEqual(result["data"]["inputs"]["evaluable_hours"], 76)
        self.assertAlmostEqual(result["data"]["inputs"]["coverage"], 76 / 96)
        self.assertEqual(len(result["missing_fields"]), 20)
