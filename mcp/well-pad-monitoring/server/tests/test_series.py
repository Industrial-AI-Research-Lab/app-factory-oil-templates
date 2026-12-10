from __future__ import annotations

from reader_fixtures import ReaderFixture


class SeriesReaderTests(ReaderFixture):
    def test_raw_series_preserves_missing_value_and_measured_zero(self) -> None:
        result = self.readers.read_well_series(
            "124",
            "2026-03-29T00:00:00Z",
            "2026-03-29T02:00:00Z",
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["data"]["rows"]), 3)
        self.assertEqual(result["data"]["rows"][0]["oil_rate_m3_h"], 2.72)
        self.assertIsNone(result["data"]["rows"][1]["liquid_rate_m3_h"])
        self.assertIsNone(result["data"]["rows"][1]["oil_rate_m3_h"])
        self.assertEqual(result["data"]["rows"][2]["esp_frequency_hz"], 0.0)
        self.assertEqual(result["data"]["rows"][2]["oil_rate_m3_h"], 0.0)
        self.assertEqual(
            result["missing_fields"],
            ["rows[1].liquid_rate_m3_h", "rows[1].oil_rate_m3_h"],
        )
        self.assertEqual(result["reason"], "")

    def test_aggregation_reports_coverage_and_keeps_partial_bucket(self) -> None:
        result = self.readers.read_well_series(
            "124",
            "2026-03-29T00:00:00Z",
            "2026-03-29T03:00:00Z",
            step_hours=3,
        )

        first, second = result["data"]["rows"]
        self.assertEqual(first["total_hours"], 3)
        self.assertEqual(first["liquid_rate_m3_h"], 1.7)
        self.assertEqual(first["liquid_volume_m3"], 3.4)
        self.assertEqual(first["oil_rate_m3_h"], 1.36)
        self.assertEqual(first["oil_volume_m3"], 2.72)
        self.assertEqual(first["running_hours"], 2)
        self.assertEqual(first["coverage"]["liquid_rate_m3_h"], 2)
        self.assertEqual(first["coverage"]["oil_rate_m3_h"], 2)
        self.assertEqual(second["ts"], "2026-03-29T03:00:00Z")
        self.assertEqual(second["bucket_end"], "2026-03-29T03:00:00Z")
        self.assertEqual(second["total_hours"], 1)

    def test_aggregation_buckets_start_at_requested_start(self) -> None:
        result = self.readers.read_well_series(
            "124",
            "2026-03-29T01:00:00Z",
            "2026-03-29T04:00:00Z",
            step_hours=3,
        )

        first, second = result["data"]["rows"]
        self.assertEqual(first["ts"], "2026-03-29T01:00:00Z")
        self.assertEqual(first["bucket_end"], "2026-03-29T03:00:00Z")
        self.assertEqual(second["ts"], "2026-03-29T04:00:00Z")
        self.assertEqual(second["total_hours"], 1)

    def test_all_missing_values_do_not_become_zero(self) -> None:
        row = self.readers.dataset.series_by_well["124"][0]
        row["liquid_rate_m3_h"] = None
        row["water_cut"] = None
        row["running"] = None

        result = self.readers.read_well_series(
            "124",
            "2026-03-29T00:00:00Z",
            "2026-03-29T00:00:00Z",
            step_hours=3,
        )

        aggregate = result["data"]["rows"][0]
        self.assertIsNone(aggregate["liquid_volume_m3"])
        self.assertIsNone(aggregate["oil_volume_m3"])
        self.assertIsNone(aggregate["running_hours"])
        self.assertIn("rows[0].liquid_rate_m3_h", result["missing_fields"])
        self.assertIn("rows[0].liquid_volume_m3", result["missing_fields"])
        self.assertIn("rows[0].oil_rate_m3_h", result["missing_fields"])
        self.assertIn("rows[0].oil_volume_m3", result["missing_fields"])
        self.assertIn("rows[0].running_hours", result["missing_fields"])
        self.assertNotIn("rows[0].running", result["missing_fields"])
        for path in result["missing_fields"]:
            field = path.rsplit(".", 1)[1]
            self.assertIn(field, aggregate)
            self.assertIsNone(aggregate[field])

    def test_confirmed_stopped_hour_stays_zero(self) -> None:
        result = self.readers.read_well_series(
            "124",
            "2026-03-29T02:00:00Z",
            "2026-03-29T02:00:00Z",
            step_hours=3,
        )

        aggregate = result["data"]["rows"][0]
        self.assertEqual(aggregate["oil_rate_m3_h"], 0.0)
        self.assertEqual(aggregate["oil_volume_m3"], 0.0)
        self.assertEqual(aggregate["running_hours"], 0)
        self.assertEqual(aggregate["coverage"]["running"], 1)
        self.assertEqual(result["missing_fields"], [])

    def test_all_allowed_steps_are_accepted(self) -> None:
        expected_lengths = {1: 25, 3: 9, 6: 5, 12: 3, 24: 2}
        for step, expected_length in expected_lengths.items():
            with self.subTest(step=step):
                result = self.readers.read_well_series(
                    "124",
                    "2026-03-29T00:00:00Z",
                    "2026-03-30T00:00:00Z",
                    step_hours=step,
                )
                self.assertEqual(result["status"], "ok")
                self.assertEqual(len(result["data"]["rows"]), expected_length)

    def test_hourly_window_is_limited_to_seven_days(self) -> None:
        boundary = self.readers.read_well_series(
            "124",
            "2026-03-25T00:00:00Z",
            "2026-03-31T23:00:00Z",
            step_hours=1,
        )
        too_large = self.readers.read_well_series(
            "124",
            "2026-03-24T23:00:00Z",
            "2026-03-31T23:00:00Z",
            step_hours=1,
        )
        aggregated = self.readers.read_well_series(
            "124",
            "2026-03-24T23:00:00Z",
            "2026-03-31T23:00:00Z",
            step_hours=3,
        )

        self.assertEqual(boundary["status"], "ok")
        self.assertEqual(
            (too_large["status"], too_large["reason"]),
            ("error", "window_too_large"),
        )
        self.assertEqual(
            too_large["data"],
            {"requested_hours": 169, "max_hours": 168, "step_hours": 1},
        )
        self.assertEqual(aggregated["status"], "ok")

    def test_invalid_step_is_explicit_error(self) -> None:
        for step in (None, "1", 1.0, 0, 2, 25, True):
            with self.subTest(step=step):
                result = self.readers.read_well_series(
                    "124",
                    "2026-03-29T00:00:00Z",
                    "2026-03-29T00:00:00Z",
                    step_hours=step,
                )
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["reason"], "invalid_aggregation_step")

    def test_unknown_well_and_empty_window_are_distinct(self) -> None:
        unknown = self.readers.read_well_series(
            "999",
            "2026-03-29T00:00:00Z",
            "2026-03-29T00:00:00Z",
        )
        empty = self.readers.read_well_series(
            "124",
            "2026-04-01T00:00:00Z",
            "2026-04-01T01:00:00Z",
        )

        self.assertEqual(
            (unknown["status"], unknown["reason"]), ("error", "unknown_well")
        )
        self.assertEqual((empty["status"], empty["reason"]), ("empty", "no_rows"))
        self.assertEqual(empty["data"], {"rows": []})

    def test_invalid_interval_is_explicit_error(self) -> None:
        for start, end in (
            ("2026-03-29T01:00:00Z", "2026-03-29T00:00:00Z"),
            ("2026-03-29T00:30:00Z", "2026-03-29T01:00:00Z"),
            ("2026-02-29T00:00:00Z", "2026-03-01T00:00:00Z"),
            ("2026-3-29T00:00:00Z", "2026-03-29T01:00:00Z"),
        ):
            with self.subTest(start=start, end=end):
                result = self.readers.read_well_series("124", start, end)
                self.assertEqual(result["reason"], "invalid_interval")
