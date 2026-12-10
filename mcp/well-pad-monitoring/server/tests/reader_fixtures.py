from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from well_pad_monitoring_mcp.dataset import WellPadDataset  # noqa: E402
from well_pad_monitoring_mcp.readers import WellPadReaders  # noqa: E402

SERIES_FIELDS = (
    "well_id",
    "ts",
    "esp_frequency_hz",
    "esp_current_a",
    "intake_pressure_bar",
    "buffer_pressure_bar",
    "line_pressure_bar",
    "liquid_rate_m3_h",
    "water_cut",
    "running",
)


def _write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _series_row(hour: int, *, well_id: str = "124") -> dict[str, str]:
    return {
        "well_id": well_id,
        "ts": f"2026-03-{29 + hour // 24:02d}T{hour % 24:02d}:00:00Z",
        "esp_frequency_hz": "50",
        "esp_current_a": "30",
        "intake_pressure_bar": "80",
        "buffer_pressure_bar": "15",
        "line_pressure_bar": "12",
        "liquid_rate_m3_h": "3.4",
        "water_cut": "0.2",
        "running": "true",
    }


class ReaderFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="well-pad-monitoring-")
        data_dir = Path(self.temp_dir.name)
        _write_csv(
            data_dir / "wells.csv",
            (
                "well_id",
                "pad_id",
                "manifold_id",
                "esp_id",
                "productivity_m3_per_h_per_hz_bar",
                "nominal_frequency_hz",
                "nominal_current_a",
                "nominal_intake_pressure_bar",
                "nominal_buffer_pressure_bar",
                "nominal_line_pressure_bar",
                "nominal_water_cut",
            ),
            [
                {
                    "well_id": "124",
                    "pad_id": "7",
                    "manifold_id": "7-b",
                    "esp_id": "esp-124",
                    "productivity_m3_per_h_per_hz_bar": "0.001",
                    "nominal_frequency_hz": "50",
                    "nominal_current_a": "30",
                    "nominal_intake_pressure_bar": "80",
                    "nominal_buffer_pressure_bar": "15",
                    "nominal_line_pressure_bar": "12",
                    "nominal_water_cut": "0.2",
                },
                {
                    "well_id": "127",
                    "pad_id": "7",
                    "manifold_id": "7-b",
                    "esp_id": "esp-127",
                    "productivity_m3_per_h_per_hz_bar": "0.001",
                    "nominal_frequency_hz": "50",
                    "nominal_current_a": "30",
                    "nominal_intake_pressure_bar": "80",
                    "nominal_buffer_pressure_bar": "15",
                    "nominal_line_pressure_bar": "12",
                    "nominal_water_cut": "0.2",
                },
            ],
        )
        rows = [_series_row(hour) for hour in range(25)]
        rows[1]["liquid_rate_m3_h"] = ""
        rows[2]["running"] = "false"
        rows[2]["liquid_rate_m3_h"] = "0"
        rows[2]["esp_frequency_hz"] = "0"
        _write_csv(data_dir / "series.csv", SERIES_FIELDS, rows)
        _write_csv(
            data_dir / "events.csv",
            ("event_id", "well_id", "ts", "event_type"),
            [
                {
                    "event_id": "127-stop",
                    "well_id": "127",
                    "ts": "2026-03-30T00:00:00Z",
                    "event_type": "stop",
                },
                {
                    "event_id": "127-start",
                    "well_id": "127",
                    "ts": "2026-03-30T12:00:00Z",
                    "event_type": "start",
                },
            ],
        )
        self.readers = WellPadReaders(WellPadDataset.from_directory(data_dir))

    def tearDown(self) -> None:
        self.temp_dir.cleanup()
