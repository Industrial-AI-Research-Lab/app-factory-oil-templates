from __future__ import annotations

import csv
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from check_format import validate
from formula import (
    AS_OF,
    BACKPRESSURE_ONSET,
    DATASET_START,
    DOWNTIME_STOP,
    ESP_ONSET,
    FLOWMETER_ONSET,
    MEASUREMENT_NOISE_STEP,
    MEASUREMENT_NOISE_STEPS,
    SAMPLE_START,
    measurement_noise,
    nominal_oil,
    oil_rate,
    quantize,
)
from generate import (
    MAX_SEED_DIGITS,
    catalog_sha256,
    file_sha256,
    main,
    parse_run,
    write_dataset,
)
from series_builder import background_point

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "sample"
GOLDENS = ROOT / "goldens" / "scenarios.csv"
HOURS_PER_WELL = 2160
WELLS = ("121", "122", "123", "124", "125", "126", "127", "128")
CANONICAL_SHA256 = "d541e1d745b1b0abedb43fba3ba5a1f1abd218109b0c2c60d59bc15de62ebc45"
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


class GeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name) / "pad-7"
        write_dataset(self.out, 7)
        self.series = _read(self.out / "series.csv")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_two_runs_with_the_same_seed_have_the_same_checksums(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            first = Path(name) / "first"
            second = Path(name) / "second"
            self.assertEqual(main(["pad-7", "--seed", "7", str(first)]), 0)
            self.assertEqual(main(["pad-7", "--seed", "7", str(second)]), 0)
            self.assertEqual(file_sha256(first), file_sha256(second))
            self.assertEqual(catalog_sha256(first), catalog_sha256(second))
            self.assertEqual(catalog_sha256(first), CANONICAL_SHA256)
            self.assertEqual(file_sha256(first), file_sha256(self.out))
            for filename in ("wells.csv", "series.csv", "events.csv", "scenarios.csv"):
                self.assertEqual(
                    (first / filename).read_bytes(),
                    (second / filename).read_bytes(),
                )

    def test_different_seeds_noise_the_background_and_recalculate_goldens(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            canonical = Path(name) / "canonical"
            alternate = Path(name) / "alternate"
            self.assertEqual(main(["pad-7", "--seed", "7", str(canonical)]), 0)
            self.assertEqual(main(["pad-7", "--seed", "8", str(alternate)]), 0)
            self.assertNotEqual(
                (canonical / "series.csv").read_bytes(),
                (alternate / "series.csv").read_bytes(),
            )
            alternate_series = _read(alternate / "series.csv")
            self.assertEqual(validate(alternate), [])
            canonical_series = _read(canonical / "series.csv")
            observed_noise = set()
            for canonical_row, alternate_row in zip(
                canonical_series,
                alternate_series,
                strict=True,
            ):
                self.assertEqual(
                    tuple(canonical_row[column] for column in NON_RATE_COLUMNS),
                    tuple(alternate_row[column] for column in NON_RATE_COLUMNS),
                )
                if canonical_row["running"] == "false":
                    self.assertEqual(canonical_row["liquid_rate_m3_h"], "0")
                    self.assertEqual(alternate_row["liquid_rate_m3_h"], "0")
                    continue
                canonical_noise = measurement_noise(
                    7,
                    canonical_row["well_id"],
                    canonical_row["ts"],
                )
                alternate_noise = measurement_noise(
                    8,
                    alternate_row["well_id"],
                    alternate_row["ts"],
                )
                observed_noise.add(canonical_noise)
                self.assertEqual(
                    Decimal(alternate_row["liquid_rate_m3_h"])
                    - Decimal(canonical_row["liquid_rate_m3_h"]),
                    alternate_noise - canonical_noise,
                )
            self.assertEqual(min(observed_noise), -NOISE_LIMIT)
            self.assertEqual(max(observed_noise), NOISE_LIMIT)
            self.assertTrue(
                all(noise % MEASUREMENT_NOISE_STEP == 0 for noise in observed_noise)
            )
            self.assertNotEqual(
                (alternate / "scenarios.csv").read_bytes(),
                GOLDENS.read_bytes(),
            )
            scenario_windows = {
                "esp-degradation-124": ({"124"}, ESP_ONSET),
                "manifold-backpressure-7-a": (
                    {"121", "122", "123"},
                    BACKPRESSURE_ONSET,
                ),
                "flowmeter-error-126": ({"126"}, FLOWMETER_ONSET),
                "downtime-127": ({"127"}, DOWNTIME_STOP),
            }
            for scenario in _read(alternate / "scenarios.csv"):
                wells, onset = scenario_windows[scenario["scenario_id"]]
                total = Decimal("0")
                for row in alternate_series:
                    if row["well_id"] not in wells or row["ts"] < onset:
                        continue
                    actual = oil_rate(
                        Decimal(row["liquid_rate_m3_h"]),
                        Decimal(row["water_cut"]),
                    )
                    total += nominal_oil() - actual
                self.assertEqual(
                    Decimal(scenario["oil_shortfall_m3"]),
                    quantize(total),
                )

    def test_programmatic_generation_requires_a_valid_seed(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            out = Path(name) / "pad-7"
            for seed in (-1, True, "7"):
                with self.assertRaises(ValueError):
                    write_dataset(out, seed)  # type: ignore[arg-type]

    def test_noncanonical_seed_uses_a_separate_default_directory(self) -> None:
        canonical = parse_run(["pad-7", "--seed", "7"])
        alternate = parse_run(["pad-7", "--seed", "8"])
        largest = parse_run(["pad-7", "--seed", "9" * MAX_SEED_DIGITS])
        self.assertIsNotNone(canonical)
        self.assertIsNotNone(alternate)
        self.assertIsNotNone(largest)
        self.assertEqual(canonical[1].name, "pad-7")
        self.assertEqual(alternate[1].name, "pad-7-seed-8")
        self.assertEqual(largest[0], int("9" * MAX_SEED_DIGITS))

    def test_only_the_acceptance_name_and_a_seed_write_a_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main(["pad-8", "--seed", "7", tmp]), 2)
            self.assertEqual(main(["pad-7", tmp]), 2)
            self.assertEqual(main(["pad-7", "--seed", "-1", tmp]), 2)
            self.assertEqual(main(["pad-7", "--seed", "²", tmp]), 2)
            self.assertEqual(
                main(["pad-7", "--seed", "9" * (MAX_SEED_DIGITS + 1), tmp]),
                2,
            )
            self.assertEqual(main(["pad-7", "--seed", "7", ""]), 2)
            self.assertEqual(main(["pad-7", "--seed", "7", "   "]), 2)
            self.assertEqual(main([]), 2)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_catalog_matches_the_contract_shape(self) -> None:
        self.assertEqual(validate(self.out), [])
        self.assertEqual(len(self.series), len(WELLS) * HOURS_PER_WELL)
        for well_id in WELLS:
            stamps = [
                row["ts"] for row in self.series if row["well_id"] == well_id
            ]
            self.assertEqual(stamps[0], DATASET_START)
            self.assertEqual(stamps[-1], AS_OF)
            self.assertEqual(len(stamps), HOURS_PER_WELL)
        for row in self.series:
            for column, value in row.items():
                self.assertNotEqual(value, "", column)

    def test_static_tables_match_the_sample_and_the_goldens(self) -> None:
        self.assertEqual(
            (self.out / "wells.csv").read_bytes(),
            (SAMPLE / "wells.csv").read_bytes(),
        )
        self.assertEqual(
            (self.out / "events.csv").read_bytes(),
            (SAMPLE / "events.csv").read_bytes(),
        )
        self.assertEqual(
            (self.out / "scenarios.csv").read_bytes(),
            GOLDENS.read_bytes(),
        )

    def test_sample_window_matches_the_example_series(self) -> None:
        overlap = [row for row in self.series if row["ts"] >= SAMPLE_START]
        self.assertEqual(overlap, _read(SAMPLE / "series.csv"))

    def test_hours_before_the_sample_are_nominal(self) -> None:
        early = [row for row in self.series if row["ts"] < SAMPLE_START]
        self.assertEqual(len(early), len(WELLS) * (HOURS_PER_WELL - 96))
        for row in early:
            background = background_point(row["well_id"], row["ts"])
            self.assertEqual(
                tuple(row[column] for column in NON_RATE_COLUMNS),
                tuple(background[column] for column in NON_RATE_COLUMNS),
            )
            self.assertLessEqual(
                abs(
                    Decimal(row["liquid_rate_m3_h"])
                    - Decimal(background["liquid_rate_m3_h"])
                ),
                NOISE_LIMIT,
            )


if __name__ == "__main__":
    unittest.main()
