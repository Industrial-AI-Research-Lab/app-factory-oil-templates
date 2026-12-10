from __future__ import annotations

import csv
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from check_format import validate
from formula import (
    AS_OF,
    actual_oil,
    expected_liquid_rate,
    backpressure_pressures,
    nominal_oil,
    NOMINAL_FREQUENCY,
    NOMINAL_INTAKE,
)

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "sample"


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _hour_oil(row: dict[str, str]) -> Decimal | None:
    running_raw = row.get("running", "")
    running = None if running_raw == "" else running_raw == "true"
    liquid_raw = row.get("liquid_rate_m3_h", "")
    water_raw = row.get("water_cut", "")
    liquid = None if liquid_raw == "" else Decimal(liquid_raw)
    water_cut = None if water_raw == "" else Decimal(water_raw)
    return actual_oil(liquid, water_cut, running)


class SampleTests(unittest.TestCase):
    def test_sample_matches_the_shared_format(self) -> None:
        self.assertEqual(validate(SAMPLE), [])

    def test_zero_is_kept_and_a_word_for_gap_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            series = directory / "series.csv"
            rows = _read(series)
            rows[0]["liquid_rate_m3_h"] = "0"
            rows[1]["liquid_rate_m3_h"] = "NULL"
            _write(series, rows)
            errors = validate(directory)
        self.assertTrue(any("NULL" in error for error in errors))
        self.assertFalse(any("not a decimal ('0')" in error for error in errors))

    def test_empty_cell_is_a_gap_and_not_a_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            series = directory / "series.csv"
            rows = _read(series)
            rows[0]["intake_pressure_bar"] = ""
            _write(series, rows)
            self.assertEqual(validate(directory), [])
            reread = _read(series)
        self.assertEqual(reread[0]["intake_pressure_bar"], "")
        self.assertNotEqual(reread[0]["intake_pressure_bar"], "0")

    def test_missing_hour_for_one_well_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            series = directory / "series.csv"
            rows = [
                row for row in _read(series)
                if not (row["well_id"] == "127" and row["ts"] == "2026-03-31T06:00:00Z")
            ]
            _write(series, rows)
            errors = validate(directory)
        self.assertTrue(any("well 127" in error and "missing 1 hour" in error for error in errors))

    def test_hour_missing_from_every_well_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            series = directory / "series.csv"
            rows = [
                row for row in _read(series)
                if row["ts"] != "2026-03-31T06:00:00Z"
            ]
            _write(series, rows)
            errors = validate(directory)
        self.assertTrue(any("common hourly grid" in error for error in errors))

    def test_impossible_calendar_day_is_rejected(self) -> None:
        for stamp in ("2026-02-31T00:00:00Z", "2026-02-29T00:00:00Z", "2026-03-28T12:30:00Z"):
            with self.subTest(stamp=stamp):
                with tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
                    series = directory / "series.csv"
                    rows = _read(series)
                    rows[0]["ts"] = stamp
                    _write(series, rows)
                    errors = validate(directory)
                self.assertTrue(any("not an hourly UTC timestamp" in error for error in errors))

    def test_empty_scenario_shortfall_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            scenarios = _read(directory / "scenarios.csv")
            scenarios[0]["oil_shortfall_m3"] = ""
            _write(directory / "scenarios.csv", scenarios)
            errors = validate(directory)
        self.assertTrue(any("oil shortfall is empty" in error for error in errors))

    def test_empty_well_nominal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            wells = _read(directory / "wells.csv")
            wells[0]["nominal_frequency_hz"] = ""
            wells[0]["productivity_m3_per_h_per_hz_bar"] = ""
            _write(directory / "wells.csv", wells)
            errors = validate(directory)
        self.assertTrue(any("nominal_frequency_hz is empty" in error for error in errors))
        self.assertTrue(
            any("productivity_m3_per_h_per_hz_bar is empty" in error for error in errors)
        )

    def test_stopped_hour_with_empty_rate_is_not_summed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            series = directory / "series.csv"
            rows = _read(series)
            for row in rows:
                if row["well_id"] == "125" and row["ts"] == AS_OF:
                    row["running"] = "false"
                    row["liquid_rate_m3_h"] = ""
                    row["water_cut"] = ""
            _write(series, rows)
            self.assertEqual(validate(directory), [])
        self.assertIsNone(actual_oil(None, None, False))
        self.assertEqual(actual_oil(Decimal("0"), Decimal("0.2"), False), Decimal("0"))

    def test_missing_column_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            series = directory / "series.csv"
            rows = _read(series)
            for row in rows:
                del row["running"]
            _write(series, rows)
            errors = validate(directory)
        self.assertTrue(any("columns" in error for error in errors))

    def test_short_and_extra_cells_are_rejected(self) -> None:
        first = "121,2026-03-28T00:00:00Z,50,30,80,15,12,3.4,0.2,true"
        for line, expected in (
            ("121,2026-03-28T00:00:00Z", "2 cells, expected 10 columns"),
            (first + ",999", "11 cells, expected 10 columns"),
        ):
            with self.subTest(line=line):
                with tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
                    series = directory / "series.csv"
                    lines = series.read_text(encoding="utf-8").splitlines()
                    lines[1] = line
                    series.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
                    errors = validate(directory)
                self.assertTrue(any(expected in error for error in errors))

    def test_padded_cells_are_rejected(self) -> None:
        first = "121,2026-03-28T00:00:00Z,50,30,80,15,12,3.4,0.2,true"
        for line in (
            " 121,2026-03-28T00:00:00Z,50,30,80,15,12,3.4,0.2,true",
            first.replace(",80,", ",   ,"),
        ):
            with self.subTest(line=line):
                with tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
                    series = directory / "series.csv"
                    lines = series.read_text(encoding="utf-8").splitlines()
                    lines[1] = line
                    series.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
                    errors = validate(directory)
                self.assertTrue(any("leading or trailing spaces" in error for error in errors))

    def test_crlf_and_bom_are_rejected(self) -> None:
        source = (SAMPLE / "series.csv").read_bytes()
        cases = (
            (source.replace(b"\n", b"\r\n"), "CR is not allowed"),
            (b"\xef\xbb\xbf" + source, "UTF-8 BOM is not allowed"),
        )
        for payload, expected in cases:
            with self.subTest(expected=expected):
                with tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
                    (directory / "series.csv").write_bytes(payload)
                    errors = validate(directory)
                self.assertTrue(any(expected in error for error in errors))

    def test_well_outside_pad_7_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            shutil.copytree(SAMPLE, directory, dirs_exist_ok=True)
            wells = _read(directory / "wells.csv")
            extra = dict(wells[0])
            extra["well_id"] = "129"
            extra["esp_id"] = "esp-129"
            extra["manifold_id"] = "7-b"
            wells.append(extra)
            _write(directory / "wells.csv", wells)
            errors = validate(directory)
        self.assertTrue(any("outside pad 7" in error for error in errors))

    def test_scenario_shortfalls_match_the_sample_hours(self) -> None:
        series = _read(SAMPLE / "series.csv")
        scenarios = {row["scenario_id"]: row for row in _read(SAMPLE / "scenarios.csv")}
        baseline = nominal_oil()
        self.assertEqual(baseline, Decimal("2.72"))
        self.assertEqual(len(series), 8 * 96)
        self.assertEqual(
            {row["well_id"] for row in _read(SAMPLE / "wells.csv")},
            {str(well) for well in range(121, 129)},
        )
        for scenario_id, wells, onset in (
            ("esp-degradation-124", {"124"}, "2026-03-29T00:00:00Z"),
            ("manifold-backpressure-7-a", {"121", "122", "123"}, "2026-03-30T00:00:00Z"),
            ("flowmeter-error-126", {"126"}, "2026-03-30T12:00:00Z"),
            ("downtime-127", {"127"}, "2026-03-31T00:00:00Z"),
        ):
            total = Decimal("0")
            for row in series:
                if row["well_id"] not in wells or row["ts"] < onset:
                    continue
                actual = _hour_oil(row)
                if actual is None:
                    continue
                total += baseline - actual
            reported = Decimal(scenarios[scenario_id]["oil_shortfall_m3"])
            tolerance = Decimal(scenarios[scenario_id]["tolerance_m3"])
            self.assertLessEqual(abs(total - reported), tolerance)
            self.assertGreater(reported, Decimal("0"))

    def test_step_scenarios_include_measurement_noise_in_shortfalls(self) -> None:
        goldens = {row["scenario_id"]: row for row in _read(ROOT / "goldens" / "scenarios.csv")}
        self.assertEqual(Decimal(goldens["flowmeter-error-126"]["oil_shortfall_m3"]), Decimal("48.9488"))
        self.assertEqual(Decimal(goldens["downtime-127"]["oil_shortfall_m3"]), Decimal("32.6232"))
        self.assertEqual(nominal_oil() * Decimal("0.5") * 36, Decimal("48.96"))
        self.assertEqual(nominal_oil() * 12, Decimal("32.64"))

    def test_sample_scenario_rows_match_the_golden_file(self) -> None:
        sample = _read(SAMPLE / "scenarios.csv")
        goldens = {row["scenario_id"]: row for row in _read(ROOT / "goldens" / "scenarios.csv")}
        self.assertEqual([row["scenario_id"] for row in sample], [
            "esp-degradation-124",
            "manifold-backpressure-7-a",
            "flowmeter-error-126",
            "downtime-127",
        ])
        events = _read(SAMPLE / "events.csv")
        self.assertEqual([row["event_id"] for row in events], [
            "127-stop-20260331T000000Z",
            "127-start-20260331T120000Z",
        ])
        for row in sample:
            self.assertEqual(row, goldens[row["scenario_id"]])

    def test_pad_overview_uses_the_last_three_days(self) -> None:
        series = _read(SAMPLE / "series.csv")
        goldens = {row["scenario_id"]: row for row in _read(ROOT / "goldens" / "scenarios.csv")}
        baseline = nominal_oil()
        last_three_days = "2026-03-29T00:00:00Z"
        last_day = "2026-03-31T00:00:00Z"

        def shortfall(well_ids: set[str], start: str) -> Decimal:
            total = Decimal("0")
            for row in series:
                if row["well_id"] not in well_ids or row["ts"] < start or row["ts"] > AS_OF:
                    continue
                actual = _hour_oil(row)
                if actual is None:
                    continue
                total += baseline - actual
            return total

        three_day = [
            shortfall({"124"}, last_three_days),
            shortfall({"127"}, last_three_days),
            shortfall({"121", "122", "123"}, last_three_days),
        ]
        self.assertEqual(three_day[0], Decimal(goldens["esp-degradation-124"]["oil_shortfall_m3"]))
        self.assertEqual(three_day[1], Decimal("32.5784"))
        self.assertEqual(three_day[2], Decimal("25.9845"))
        self.assertEqual(three_day, sorted(three_day, reverse=True))
        as_of_127 = [
            row for row in series
            if row["well_id"] == "127" and row["ts"] == AS_OF
        ][0]
        self.assertEqual(as_of_127["running"], "true")
        self.assertEqual(as_of_127["liquid_rate_m3_h"], "3.402")
        self.assertGreater(shortfall({"127"}, last_day), shortfall({"124"}, last_day))

    def test_backpressure_rate_uses_rounded_line_pressure(self) -> None:
        line, buffer = backpressure_pressures(31)
        self.assertEqual(line, Decimal("17.617"))
        self.assertEqual(buffer, Decimal("20.617"))
        self.assertEqual(
            expected_liquid_rate(NOMINAL_FREQUENCY, NOMINAL_INTAKE, line, True),
            Decimal("3.1192"),
        )
        hour = [
            row for row in _read(SAMPLE / "series.csv")
            if row["well_id"] == "121" and row["ts"] == "2026-03-31T07:00:00Z"
        ][0]
        self.assertEqual(hour["line_pressure_bar"], "17.617")
        self.assertEqual(hour["buffer_pressure_bar"], "20.617")
        self.assertEqual(hour["liquid_rate_m3_h"], "3.1322")


def _write(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
