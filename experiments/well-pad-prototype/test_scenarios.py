from __future__ import annotations

import csv
import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from formula import (
    AS_OF,
    BACKPRESSURE_ONSET,
    DOWNTIME_START,
    DOWNTIME_STOP,
    ESP_ONSET,
    FLOWMETER_ONSET,
    MEASUREMENT_NOISE_STEP,
    MEASUREMENT_NOISE_STEPS,
    nominal_oil,
    oil_rate,
    quantize,
)
from generate import write_dataset
from series_builder import background_point, parse_ts, series_row

NOISE_LIMIT = MEASUREMENT_NOISE_STEP * MEASUREMENT_NOISE_STEPS
NON_RATE_COLUMNS = (
    "well_id",
    "ts",
    "esp_frequency_hz",
    "esp_current_a",
    "intake_pressure_bar",
    "buffer_pressure_bar",
    "line_pressure_bar",
    "water_cut",
    "running",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _at(rows: list[dict[str, str]], well_id: str, ts: str) -> dict[str, str]:
    found = [row for row in rows if row["well_id"] == well_id and row["ts"] == ts]
    if len(found) != 1:
        raise AssertionError(f"{well_id} {ts}: {len(found)} rows")
    return found[0]


class ScenarioTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name) / "pad-7"
        write_dataset(self.out, 7)
        self.series = _read(self.out / "series.csv")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_all_scenarios_remain_visible_with_noise(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            alternate = Path(name) / "alternate"
            write_dataset(alternate, 8)
            rows = _read(alternate / "series.csv")

        esp_onset = _at(rows, "124", ESP_ONSET)
        esp_end = _at(rows, "124", AS_OF)
        self.assertGreater(
            Decimal(esp_end["esp_current_a"]),
            Decimal(esp_onset["esp_current_a"]),
        )
        self.assertLess(Decimal(esp_end["liquid_rate_m3_h"]), Decimal("2.41"))

        for well_id in ("121", "122", "123"):
            onset = _at(rows, well_id, BACKPRESSURE_ONSET)
            end = _at(rows, well_id, AS_OF)
            self.assertGreater(
                Decimal(end["line_pressure_bar"]),
                Decimal(onset["line_pressure_bar"]),
            )
            self.assertLessEqual(
                abs(Decimal(end["liquid_rate_m3_h"]) - Decimal("3")),
                NOISE_LIMIT,
            )

        flowmeter = _at(rows, "126", FLOWMETER_ONSET)
        self.assertEqual(flowmeter["esp_frequency_hz"], "50")
        self.assertEqual(flowmeter["line_pressure_bar"], "12")
        self.assertLessEqual(
            abs(Decimal(flowmeter["liquid_rate_m3_h"]) - Decimal("1.7")),
            NOISE_LIMIT,
        )

        stopped = [
            row for row in rows if row["well_id"] == "127" and row["running"] == "false"
        ]
        self.assertEqual(len(stopped), 12)
        self.assertTrue(all(row["liquid_rate_m3_h"] == "0" for row in stopped))

    def test_backpressure_onset_crosses_trend_threshold_for_many_seeds(self) -> None:
        onset = parse_ts(BACKPRESSURE_ONSET)
        threshold = quantize(nominal_oil() * Decimal("0.99"))
        for seed in range(200):
            for well_id in ("121", "122", "123"):
                with self.subTest(seed=seed, well_id=well_id):
                    before = series_row(well_id, onset - timedelta(hours=1), seed)
                    before_oil = oil_rate(
                        Decimal(before["liquid_rate_m3_h"]),
                        Decimal(before["water_cut"]),
                    )
                    self.assertGreater(before_oil, threshold)
                    for offset in range(6):
                        row = series_row(
                            well_id,
                            onset + timedelta(hours=offset),
                            seed,
                        )
                        measured_oil = oil_rate(
                            Decimal(row["liquid_rate_m3_h"]),
                            Decimal(row["water_cut"]),
                        )
                        self.assertLessEqual(measured_oil, threshold)

    def test_esp_degradation_is_visible_on_well_124_only(self) -> None:
        onset = _at(self.series, "124", ESP_ONSET)
        as_of = _at(self.series, "124", AS_OF)
        self.assertEqual(
            (
                onset["esp_frequency_hz"],
                onset["esp_current_a"],
                onset["line_pressure_bar"],
                onset["liquid_rate_m3_h"],
                onset["running"],
            ),
            ("50", "30.5333", "12", "3.331", "true"),
        )
        self.assertEqual(
            (
                as_of["esp_frequency_hz"],
                as_of["esp_current_a"],
                as_of["intake_pressure_bar"],
                as_of["buffer_pressure_bar"],
                as_of["line_pressure_bar"],
                as_of["liquid_rate_m3_h"],
                as_of["running"],
            ),
            ("50", "38", "80", "15", "12", "2.384", "true"),
        )
        neighbor = _at(self.series, "125", AS_OF)
        self.assertEqual(
            (
                neighbor["esp_current_a"],
                neighbor["line_pressure_bar"],
                neighbor["liquid_rate_m3_h"],
            ),
            ("30", "12", "3.41"),
        )
        for row in self.series:
            if row["well_id"] == "124":
                self.assertEqual(row["line_pressure_bar"], "12")
                self.assertEqual(row["esp_frequency_hz"], "50")

    def test_backpressure_rises_together_on_manifold_7a(self) -> None:
        for well_id in ("121", "122", "123"):
            onset = _at(self.series, well_id, BACKPRESSURE_ONSET)
            hour_31 = _at(self.series, well_id, "2026-03-31T07:00:00Z")
            as_of = _at(self.series, well_id, AS_OF)
            self.assertEqual(
                (
                    onset["line_pressure_bar"],
                    onset["buffer_pressure_bar"],
                    onset["liquid_rate_m3_h"],
                    onset["esp_current_a"],
                    onset["esp_frequency_hz"],
                ),
                (
                    "13",
                    "16",
                    {"121": "3.349", "122": "3.352", "123": "3.339"}[well_id],
                    "30",
                    "50",
                ),
            )
            self.assertEqual(
                (
                    hour_31["line_pressure_bar"],
                    hour_31["buffer_pressure_bar"],
                    hour_31["liquid_rate_m3_h"],
                ),
                (
                    "17.617",
                    "20.617",
                    {"121": "3.1322", "122": "3.1102", "123": "3.1152"}[
                        well_id
                    ],
                ),
            )
            self.assertEqual(
                (
                    as_of["line_pressure_bar"],
                    as_of["buffer_pressure_bar"],
                    as_of["liquid_rate_m3_h"],
                ),
                (
                    "20",
                    "23",
                    {"121": "3.011", "122": "3.012", "123": "3"}[well_id],
                ),
            )
        other = _at(self.series, "124", "2026-03-31T07:00:00Z")
        self.assertEqual(other["line_pressure_bar"], "12")

    def test_flowmeter_error_moves_only_the_measured_rate(self) -> None:
        before = _at(self.series, "126", "2026-03-30T11:00:00Z")
        onset = _at(self.series, "126", FLOWMETER_ONSET)
        as_of = _at(self.series, "126", AS_OF)
        self.assertEqual(before["liquid_rate_m3_h"], "3.406")
        for row, rate in ((onset, "1.694"), (as_of, "1.703")):
            self.assertEqual(
                (
                    row["esp_frequency_hz"],
                    row["esp_current_a"],
                    row["intake_pressure_bar"],
                    row["buffer_pressure_bar"],
                    row["line_pressure_bar"],
                    row["liquid_rate_m3_h"],
                    row["water_cut"],
                    row["running"],
                ),
                ("50", "30", "80", "15", "12", rate, "0.2", "true"),
            )

    def test_downtime_is_twelve_stopped_hours_with_stop_and_start(self) -> None:
        stopped = [
            row
            for row in self.series
            if row["well_id"] == "127" and row["running"] == "false"
        ]
        self.assertEqual(len(stopped), 12)
        self.assertEqual(stopped[0]["ts"], DOWNTIME_STOP)
        self.assertEqual(stopped[-1]["ts"], "2026-03-31T11:00:00Z")
        for row in stopped:
            self.assertEqual(
                (
                    row["esp_frequency_hz"],
                    row["esp_current_a"],
                    row["liquid_rate_m3_h"],
                    row["intake_pressure_bar"],
                    row["line_pressure_bar"],
                ),
                ("0", "0", "0", "80", "12"),
            )
        restarted = _at(self.series, "127", DOWNTIME_START)
        self.assertEqual(
            (
                restarted["running"],
                restarted["liquid_rate_m3_h"],
                restarted["esp_frequency_hz"],
            ),
            ("true", "3.392", "50"),
        )
        events = _read(self.out / "events.csv")
        self.assertEqual(
            [(row["event_id"], row["event_type"]) for row in events],
            [
                ("127-stop-20260331T000000Z", "stop"),
                ("127-start-20260331T120000Z", "start"),
            ],
        )

    def test_background_wells_stay_nominal(self) -> None:
        for well_id in ("125", "128"):
            for row in self.series:
                if row["well_id"] == well_id:
                    background = background_point(well_id, row["ts"])
                    self.assertEqual(
                        tuple(row[column] for column in NON_RATE_COLUMNS),
                        tuple(background[column] for column in NON_RATE_COLUMNS),
                    )
                    self.assertLessEqual(
                        abs(Decimal(row["liquid_rate_m3_h"]) - Decimal("3.4")),
                        NOISE_LIMIT,
                    )


if __name__ == "__main__":
    unittest.main()
