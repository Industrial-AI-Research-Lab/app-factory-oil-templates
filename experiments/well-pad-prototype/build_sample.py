"""Write the contract sample and the four scenario goldens.

This is not the 90-day generator. It writes the 96-hour window the reading
tools and the agent use before that generator exists, plus the scenario
table the generator must reproduce.
"""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from formula import (
    AS_OF,
    BACKPRESSURE_ONSET,
    BACKPRESSURE_WELLS,
    CANONICAL_SEED,
    DOWNTIME_START,
    DOWNTIME_STOP,
    DOWNTIME_WELL,
    ESP_ONSET,
    ESP_WELL,
    FLOWMETER_ONSET,
    FLOWMETER_WELL,
    MANIFOLD_A,
    MANIFOLD_B,
    NOMINAL_BUFFER,
    NOMINAL_CURRENT,
    NOMINAL_FREQUENCY,
    NOMINAL_INTAKE,
    NOMINAL_LINE,
    NOMINAL_WATER_CUT,
    PRODUCTIVITY,
    SAMPLE_START,
    actual_oil,
    format_decimal,
    nominal_oil,
    quantize,
)
from series_builder import series_between

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "sample"
GOLDENS = ROOT / "goldens"

WELL_COLUMNS = (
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
)
SERIES_COLUMNS = (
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
EVENT_COLUMNS = ("event_id", "well_id", "ts", "event_type")
SCENARIO_COLUMNS = (
    "scenario_id",
    "well_ids",
    "onset",
    "character",
    "cause",
    "oil_shortfall_m3",
    "tolerance_m3",
)

TOLERANCE = "0.05"


def write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def wells() -> list[dict[str, str]]:
    rows = []
    for well_id in (*MANIFOLD_A, *MANIFOLD_B):
        manifold = "7-a" if well_id in MANIFOLD_A else "7-b"
        rows.append(
            {
                "well_id": well_id,
                "pad_id": "7",
                "manifold_id": manifold,
                "esp_id": f"esp-{well_id}",
                "productivity_m3_per_h_per_hz_bar": format_decimal(PRODUCTIVITY),
                "nominal_frequency_hz": format_decimal(NOMINAL_FREQUENCY),
                "nominal_current_a": format_decimal(NOMINAL_CURRENT),
                "nominal_intake_pressure_bar": format_decimal(NOMINAL_INTAKE),
                "nominal_buffer_pressure_bar": format_decimal(NOMINAL_BUFFER),
                "nominal_line_pressure_bar": format_decimal(NOMINAL_LINE),
                "nominal_water_cut": format_decimal(NOMINAL_WATER_CUT),
            }
        )
    return rows


def series() -> list[dict[str, str]]:
    return series_between(SAMPLE_START, AS_OF, CANONICAL_SEED)


def _cell(row: dict[str, str], column: str) -> str | None:
    value = row.get(column, "")
    return None if value == "" else value


def oil_of(row: dict[str, str]) -> Decimal | None:
    running_raw = _cell(row, "running")
    running = None if running_raw is None else running_raw == "true"
    liquid_raw = _cell(row, "liquid_rate_m3_h")
    water_raw = _cell(row, "water_cut")
    liquid = None if liquid_raw is None else Decimal(liquid_raw)
    water_cut = None if water_raw is None else Decimal(water_raw)
    return actual_oil(liquid, water_cut, running)


def shortfall(rows: list[dict[str, str]], well_ids: tuple[str, ...], onset: str) -> Decimal:
    total = Decimal("0")
    baseline = nominal_oil()
    for row in rows:
        if row["well_id"] not in well_ids or row["ts"] < onset or row["ts"] > AS_OF:
            continue
        actual = oil_of(row)
        if actual is None:
            continue
        total += baseline - actual
    return quantize(total)


def events() -> list[dict[str, str]]:
    return [
        {
            "event_id": "127-stop-20260331T000000Z",
            "well_id": DOWNTIME_WELL,
            "ts": DOWNTIME_STOP,
            "event_type": "stop",
        },
        {
            "event_id": "127-start-20260331T120000Z",
            "well_id": DOWNTIME_WELL,
            "ts": DOWNTIME_START,
            "event_type": "start",
        },
    ]


def scenarios(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    esp = shortfall(rows, (ESP_WELL,), ESP_ONSET)
    backpressure = shortfall(rows, BACKPRESSURE_WELLS, BACKPRESSURE_ONSET)
    flowmeter = shortfall(rows, (FLOWMETER_WELL,), FLOWMETER_ONSET)
    downtime = shortfall(rows, (DOWNTIME_WELL,), DOWNTIME_STOP)
    return [
        {
            "scenario_id": "esp-degradation-124",
            "well_ids": ESP_WELL,
            "onset": ESP_ONSET,
            "character": "gradual",
            "cause": "esp_degradation",
            "oil_shortfall_m3": format_decimal(esp),
            "tolerance_m3": TOLERANCE,
        },
        {
            "scenario_id": "manifold-backpressure-7-a",
            "well_ids": ";".join(BACKPRESSURE_WELLS),
            "onset": BACKPRESSURE_ONSET,
            "character": "gradual",
            "cause": "manifold_backpressure",
            "oil_shortfall_m3": format_decimal(backpressure),
            "tolerance_m3": TOLERANCE,
        },
        {
            "scenario_id": "flowmeter-error-126",
            "well_ids": FLOWMETER_WELL,
            "onset": FLOWMETER_ONSET,
            "character": "step",
            "cause": "flowmeter_error",
            "oil_shortfall_m3": format_decimal(flowmeter),
            "tolerance_m3": TOLERANCE,
        },
        {
            "scenario_id": "downtime-127",
            "well_ids": DOWNTIME_WELL,
            "onset": DOWNTIME_STOP,
            "character": "step",
            "cause": "downtime",
            "oil_shortfall_m3": format_decimal(downtime),
            "tolerance_m3": TOLERANCE,
        },
    ]


def main() -> None:
    built = series()
    write_csv(SAMPLE / "wells.csv", WELL_COLUMNS, wells())
    write_csv(SAMPLE / "series.csv", SERIES_COLUMNS, built)
    write_csv(SAMPLE / "events.csv", EVENT_COLUMNS, events())
    scenario_rows = scenarios(built)
    write_csv(GOLDENS / "scenarios.csv", SCENARIO_COLUMNS, scenario_rows)
    write_csv(SAMPLE / "scenarios.csv", SCENARIO_COLUMNS, scenario_rows)
    for row in scenario_rows:
        print(f"{row['scenario_id']} {row['oil_shortfall_m3']}")


if __name__ == "__main__":
    main()
