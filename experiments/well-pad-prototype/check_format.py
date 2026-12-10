"""Does not check scenario physics: a 96-hour sample and a 90-day generator
output both pass when the shape matches.
"""

from __future__ import annotations

import csv
import io
import sys
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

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
EVENT_TYPES = {"stop", "start", "regime_change", "repair"}
CHARACTERS = {"gradual", "step"}
CAUSES = {"esp_degradation", "manifold_backpressure", "flowmeter_error", "downtime"}
GAP_TOKENS = {"null", "none", "nan", "nil"}
PAD_ID = "7"
WELL_ROSTER = {
    "121": ("7-a", "esp-121"),
    "122": ("7-a", "esp-122"),
    "123": ("7-a", "esp-123"),
    "124": ("7-b", "esp-124"),
    "125": ("7-b", "esp-125"),
    "126": ("7-b", "esp-126"),
    "127": ("7-b", "esp-127"),
    "128": ("7-b", "esp-128"),
}
FILES = {
    "wells.csv": WELL_COLUMNS,
    "series.csv": SERIES_COLUMNS,
    "events.csv": EVENT_COLUMNS,
    "scenarios.csv": SCENARIO_COLUMNS,
}
UTF8_BOM = b"\xef\xbb\xbf"


def _utf8_lf_text(path: Path) -> tuple[str | None, list[str]]:
    raw = path.read_bytes()
    if raw.startswith(UTF8_BOM):
        return None, [f"{path.name}: UTF-8 BOM is not allowed"]
    if b"\r" in raw:
        return None, [f"{path.name}: CR is not allowed; use LF"]
    try:
        return raw.decode("utf-8"), []
    except UnicodeDecodeError:
        return None, [f"{path.name}: not UTF-8"]


def read_table(path: Path, columns: tuple[str, ...]) -> tuple[list[dict[str, str | None]], list[str]]:
    errors: list[str] = []
    if not path.is_file():
        return [], [f"{path.name}: file is missing"]
    text, encoding_errors = _utf8_lf_text(path)
    if text is None:
        return [], encoding_errors
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        return [], [f"{path.name}: header is missing"]
    if tuple(header) != columns:
        return [], [
            f"{path.name}: columns {header} do not match {list(columns)}"
        ]
    rows: list[dict[str, str | None]] = []
    for line_no, cells in enumerate(reader, start=2):
        if len(cells) != len(columns):
            errors.append(
                f"{path.name}:{line_no}: {len(cells)} cells, expected {len(columns)} columns"
            )
            continue
        parsed: dict[str, str | None] = {}
        for column, cell in zip(columns, cells):
            if cell != cell.strip():
                errors.append(
                    f"{path.name}:{line_no}: {column} has leading or trailing spaces"
                )
            if cell == "":
                parsed[column] = None
                continue
            if cell.lower() in GAP_TOKENS:
                errors.append(
                    f"{path.name}:{line_no}: {column} uses {cell!r}; a gap is an empty cell"
                )
                parsed[column] = None
                continue
            parsed[column] = cell
        rows.append(parsed)
    return rows, errors


def _require_id(table: str, line_no: int, column: str, value: str | None, errors: list[str]) -> None:
    if value is None or value == "":
        errors.append(f"{table}:{line_no}: {column} is empty")


def _decimal(table: str, line_no: int, column: str, value: str | None, errors: list[str]) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        errors.append(f"{table}:{line_no}: {column} is not a decimal ({value!r})")
        return None
    if not parsed.is_finite():
        errors.append(f"{table}:{line_no}: {column} is not a finite decimal")
        return None
    return parsed


def _require_decimal(table: str, line_no: int, column: str, value: str | None, errors: list[str]) -> Decimal | None:
    if value is None:
        errors.append(f"{table}:{line_no}: {column} is empty")
        return None
    return _decimal(table, line_no, column, value, errors)


def _hour_timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    if (
        parsed.minute != 0
        or parsed.second != 0
        or parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != value
    ):
        return None
    return parsed


def _timestamp(table: str, line_no: int, column: str, value: str | None, errors: list[str]) -> None:
    if value is None:
        errors.append(f"{table}:{line_no}: {column} is empty")
    elif _hour_timestamp(value) is None:
        errors.append(f"{table}:{line_no}: {column} is not an hourly UTC timestamp ({value!r})")


def validate(directory: Path) -> list[str]:
    errors: list[str] = []
    tables: dict[str, list[dict[str, str | None]]] = {}
    for name, columns in FILES.items():
        rows, read_errors = read_table(directory / name, columns)
        errors.extend(read_errors)
        tables[name] = rows
    if any(
        error.endswith("file is missing")
        or "columns" in error
        or "header is missing" in error
        or "BOM is not allowed" in error
        or "CR is not allowed" in error
        or error.endswith("not UTF-8")
        for error in errors
    ):
        return errors

    wells = tables["wells.csv"]
    well_ids: set[str] = set()
    manifolds: dict[str, str] = {}
    esps: set[str] = set()
    for index, row in enumerate(wells, start=2):
        _require_id("wells.csv", index, "well_id", row["well_id"], errors)
        _require_id("wells.csv", index, "pad_id", row["pad_id"], errors)
        _require_id("wells.csv", index, "manifold_id", row["manifold_id"], errors)
        _require_id("wells.csv", index, "esp_id", row["esp_id"], errors)
        if row["well_id"] in well_ids:
            errors.append(f"wells.csv:{index}: duplicate well_id {row['well_id']}")
        if row["well_id"] is not None:
            well_ids.add(row["well_id"])
        if row["well_id"] is not None and row["well_id"] not in WELL_ROSTER:
            errors.append(f"wells.csv:{index}: well_id {row['well_id']} is outside pad 7")
        if row["pad_id"] is not None and row["pad_id"] != PAD_ID:
            errors.append(f"wells.csv:{index}: pad_id must be {PAD_ID}")
        roster = WELL_ROSTER.get(row["well_id"] or "")
        if roster is not None and (row["manifold_id"], row["esp_id"]) != roster:
            errors.append(
                f"wells.csv:{index}: manifold/esp {row['manifold_id']}/{row['esp_id']} "
                f"do not match {roster[0]}/{roster[1]}"
            )
        if row["esp_id"] in esps:
            errors.append(f"wells.csv:{index}: duplicate esp_id {row['esp_id']}")
        if row["esp_id"] is not None:
            esps.add(row["esp_id"])
        if row["manifold_id"] is not None and row["pad_id"] is not None:
            previous = manifolds.get(row["manifold_id"])
            if previous is not None and previous != row["pad_id"]:
                errors.append(
                    f"wells.csv:{index}: manifold {row['manifold_id']} is on pads {previous} and {row['pad_id']}"
                )
            manifolds[row["manifold_id"]] = row["pad_id"]
        productivity = _require_decimal(
            "wells.csv", index, "productivity_m3_per_h_per_hz_bar",
            row["productivity_m3_per_h_per_hz_bar"], errors,
        )
        if productivity is not None and productivity <= 0:
            errors.append(f"wells.csv:{index}: productivity must be positive")
        for column in (
            "nominal_frequency_hz",
            "nominal_current_a",
            "nominal_intake_pressure_bar",
            "nominal_buffer_pressure_bar",
            "nominal_line_pressure_bar",
        ):
            _require_decimal("wells.csv", index, column, row[column], errors)
        water_cut = _require_decimal("wells.csv", index, "nominal_water_cut", row["nominal_water_cut"], errors)
        if water_cut is not None and not Decimal("0") <= water_cut <= Decimal("1"):
            errors.append(f"wells.csv:{index}: nominal_water_cut is outside 0..1")

    if well_ids != set(WELL_ROSTER):
        errors.append(
            f"wells.csv: well_id set {sorted(well_ids)} does not match pad-7 roster "
            f"{sorted(WELL_ROSTER)}"
        )

    seen_hours: set[tuple[str, str]] = set()
    hours_by_well: dict[str, set[datetime]] = {well_id: set() for well_id in WELL_ROSTER}
    for index, row in enumerate(tables["series.csv"], start=2):
        _require_id("series.csv", index, "well_id", row["well_id"], errors)
        _timestamp("series.csv", index, "ts", row["ts"], errors)
        if row["well_id"] is not None and row["well_id"] not in well_ids:
            errors.append(f"series.csv:{index}: unknown well_id {row['well_id']}")
        if row["well_id"] is not None and row["ts"] is not None:
            key = (row["well_id"], row["ts"])
            if key in seen_hours:
                errors.append(f"series.csv:{index}: duplicate hour {row['well_id']} {row['ts']}")
            seen_hours.add(key)
        parsed_hour = _hour_timestamp(row["ts"])
        if row["well_id"] in hours_by_well and parsed_hour is not None:
            hours_by_well[row["well_id"]].add(parsed_hour)
        for column in (
            "esp_frequency_hz",
            "esp_current_a",
            "intake_pressure_bar",
            "buffer_pressure_bar",
            "line_pressure_bar",
            "liquid_rate_m3_h",
        ):
            _decimal("series.csv", index, column, row[column], errors)
        water_cut = _decimal("series.csv", index, "water_cut", row["water_cut"], errors)
        if water_cut is not None and not Decimal("0") <= water_cut <= Decimal("1"):
            errors.append(f"series.csv:{index}: water_cut is outside 0..1")
        if row["running"] not in (None, "true", "false"):
            errors.append(f"series.csv:{index}: running must be true, false, or empty")

    all_hours = set().union(*hours_by_well.values())
    if not all_hours:
        errors.append("series.csv: no valid hourly rows for pad 7")
    else:
        common_hours: set[datetime] = set()
        hour = min(all_hours)
        last_hour = max(all_hours)
        while hour <= last_hour:
            common_hours.add(hour)
            hour += timedelta(hours=1)
        for well_id, hours in hours_by_well.items():
            missing_hours = common_hours - hours
            if missing_hours:
                first_missing = min(missing_hours).strftime("%Y-%m-%dT%H:%M:%SZ")
                errors.append(
                    f"series.csv: well {well_id} is outside the common hourly grid: "
                    f"missing {len(missing_hours)} hour(s), first {first_missing}"
                )

    seen_events: set[str] = set()
    for index, row in enumerate(tables["events.csv"], start=2):
        _require_id("events.csv", index, "event_id", row["event_id"], errors)
        _require_id("events.csv", index, "well_id", row["well_id"], errors)
        _timestamp("events.csv", index, "ts", row["ts"], errors)
        if row["event_id"] in seen_events:
            errors.append(f"events.csv:{index}: duplicate event_id {row['event_id']}")
        if row["event_id"] is not None:
            seen_events.add(row["event_id"])
        if row["well_id"] is not None and row["well_id"] not in well_ids:
            errors.append(f"events.csv:{index}: unknown well_id {row['well_id']}")
        if row["event_type"] not in EVENT_TYPES:
            errors.append(f"events.csv:{index}: unknown event_type {row['event_type']!r}")

    seen_scenarios: set[str] = set()
    for index, row in enumerate(tables["scenarios.csv"], start=2):
        _require_id("scenarios.csv", index, "scenario_id", row["scenario_id"], errors)
        if row["scenario_id"] in seen_scenarios:
            errors.append(f"scenarios.csv:{index}: duplicate scenario_id {row['scenario_id']}")
        if row["scenario_id"] is not None:
            seen_scenarios.add(row["scenario_id"])
        if row["well_ids"] is None:
            errors.append(f"scenarios.csv:{index}: well_ids is empty")
        else:
            for well_id in row["well_ids"].split(";"):
                if well_id == "" or well_id not in well_ids:
                    errors.append(f"scenarios.csv:{index}: unknown well_id {well_id!r}")
        _timestamp("scenarios.csv", index, "onset", row["onset"], errors)
        if row["character"] not in CHARACTERS:
            errors.append(f"scenarios.csv:{index}: character must be gradual or step")
        if row["cause"] not in CAUSES:
            errors.append(f"scenarios.csv:{index}: unknown cause {row['cause']!r}")
        shortfall = _decimal("scenarios.csv", index, "oil_shortfall_m3", row["oil_shortfall_m3"], errors)
        tolerance = _decimal("scenarios.csv", index, "tolerance_m3", row["tolerance_m3"], errors)
        if shortfall is None:
            errors.append(f"scenarios.csv:{index}: oil shortfall is empty")
        elif shortfall < 0:
            errors.append(f"scenarios.csv:{index}: oil shortfall is negative")
        if tolerance is None:
            errors.append(f"scenarios.csv:{index}: tolerance is empty")
        elif tolerance < 0:
            errors.append(f"scenarios.csv:{index}: tolerance is negative")
    return errors


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    directory = Path(args[0]) if args else Path(__file__).resolve().parent / "sample"
    problems = validate(directory)
    if problems:
        for problem in problems:
            print(problem)
        return 1
    print(f"format ok: {directory}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
