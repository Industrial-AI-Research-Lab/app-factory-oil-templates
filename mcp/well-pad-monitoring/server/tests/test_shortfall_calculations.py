from __future__ import annotations

from copy import deepcopy

from calculation_fixtures import (
    AS_OF,
    DATASET_START,
    THREE_DAY_START,
    CalculationTestCase,
    WellPadCalculations,
)


class ShortfallCalculationTests(CalculationTestCase):
    def test_decomposition_reports_insufficient_training_history(self) -> None:
        result = self.calculations.decompose_shortfall(
            "2026-01-10T00:00:00Z",
            "2026-01-10T23:00:00Z",
            well_id="124",
        )

        self.assertEqual(
            (result["status"], result["reason"]),
            ("empty", "insufficient_history"),
        )

    def test_decomposition_rejects_windows_outside_available_history(self) -> None:
        cases = (
            ("2025-12-31T00:00:00Z", "2026-01-01T23:00:00Z"),
            ("2025-12-01T00:00:00Z", "2025-12-02T23:00:00Z"),
            ("2026-03-31T00:00:00Z", "2026-04-01T23:00:00Z"),
            ("2027-01-01T00:00:00Z", "2027-01-01T23:00:00Z"),
        )

        for start, end in cases:
            with self.subTest(start=start, end=end):
                result = self.calculations.decompose_shortfall(
                    start, end, well_id="124"
                )
                self.assertEqual(
                    (result["status"], result["reason"]),
                    ("empty", "insufficient_history"),
                )
                self.assertEqual(result["data"]["inputs"]["start"], start)
                self.assertEqual(result["data"]["inputs"]["end"], end)
                self.assertEqual(
                    result["data"]["inputs"]["available_start"], DATASET_START
                )
                self.assertEqual(result["data"]["inputs"]["available_end"], AS_OF)

        boundary = self.calculations.decompose_shortfall(
            "2026-03-31T00:00:00Z", AS_OF, well_id="124"
        )
        self.assertEqual(boundary["status"], "ok")
        self.assertEqual(boundary["data"]["inputs"]["end"], AS_OF)

        pad = self.calculations.decompose_shortfall(
            "2026-03-31T00:00:00Z", "2026-04-01T00:00:00Z", pad_id="7"
        )
        self.assertEqual(
            (pad["status"], pad["reason"]),
            ("empty", "insufficient_history"),
        )
        self.assertEqual(pad["data"]["inputs"]["pad_id"], "7")
        self.assertEqual(pad["data"]["inputs"]["available_end"], AS_OF)

    def test_decomposition_keeps_no_rows_for_an_internal_gap(self) -> None:
        dataset = deepcopy(self.dataset)
        missing_ts = "2026-02-15T12:00:00Z"
        dataset.series_by_well["124"] = [
            row for row in dataset.series_by_well["124"] if row["ts"] != missing_ts
        ]

        result = WellPadCalculations(dataset).decompose_shortfall(
            missing_ts, missing_ts, well_id="124"
        )

        self.assertEqual(
            (result["status"], result["reason"]),
            ("empty", "no_rows"),
        )

    def test_decomposition_matches_scenarios_and_components_sum(self) -> None:
        well = self.calculations.decompose_shortfall(
            THREE_DAY_START, AS_OF, well_id="124"
        )
        pad = self.calculations.decompose_shortfall(THREE_DAY_START, AS_OF, pad_id="7")

        self.assertEqual(well["status"], "ok")
        self.assertEqual(
            {
                field: well["data"][field]
                for field in (
                    "downtime_m3",
                    "regime_m3",
                    "performance_m3",
                    "oil_shortfall_m3",
                )
            },
            {
                "downtime_m3": 0.0,
                "regime_m3": 0.0072,
                "performance_m3": 40.4624,
                "oil_shortfall_m3": 40.4696,
            },
        )
        self.assertEqual(
            {
                field: pad["data"][field]
                for field in (
                    "downtime_m3",
                    "regime_m3",
                    "performance_m3",
                    "oil_shortfall_m3",
                )
            },
            {
                "downtime_m3": 32.64,
                "regime_m3": 25.9278,
                "performance_m3": 89.5007,
                "oil_shortfall_m3": 148.0685,
            },
        )
        self.assertAlmostEqual(
            pad["data"]["oil_shortfall_m3"],
            pad["data"]["downtime_m3"]
            + pad["data"]["regime_m3"]
            + pad["data"]["performance_m3"],
            places=4,
        )
        self.assertEqual(
            well["data"]["method"]["name"], "historical_expected_actual_v2"
        )
        self.assertEqual(well["data"]["training"]["required_hours"], 720)
        self.assertEqual(len(pad["data"]["by_well"]), 8)

    def test_pad_decomposition_equals_sum_of_wells(self) -> None:
        pad = self.calculations.decompose_shortfall(THREE_DAY_START, AS_OF, pad_id="7")
        totals = {
            field: sum(
                self.calculations.decompose_shortfall(
                    THREE_DAY_START, AS_OF, well_id=well_id
                )["data"][field]
                for well_id in sorted(self.dataset.well_ids)
            )
            for field in (
                "downtime_m3",
                "regime_m3",
                "performance_m3",
                "oil_shortfall_m3",
                "expected_oil_m3",
                "actual_oil_m3",
                "absolute_deviation_m3",
                "included_hours",
                "excluded_hours",
            )
        }

        for field, total in totals.items():
            with self.subTest(field=field):
                self.assertAlmostEqual(pad["data"][field], total, places=4)
