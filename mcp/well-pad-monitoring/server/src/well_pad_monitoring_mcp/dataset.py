from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
SERIES_NUMERIC_FIELDS = (
    "esp_frequency_hz",
    "esp_current_a",
    "intake_pressure_bar",
    "buffer_pressure_bar",
    "line_pressure_bar",
    "liquid_rate_m3_h",
    "water_cut",
)
WELL_NUMERIC_FIELDS = (
    "productivity_m3_per_h_per_hz_bar",
    "nominal_frequency_hz",
    "nominal_current_a",
    "nominal_intake_pressure_bar",
    "nominal_buffer_pressure_bar",
    "nominal_line_pressure_bar",
    "nominal_water_cut",
)


def parse_timestamp(value: str) -> datetime:
    parsed = datetime.strptime(value, TIME_FORMAT)
    if parsed.minute != 0 or parsed.second != 0 or format_timestamp(parsed) != value:
        raise ValueError(f"timestamp is not hourly: {value!r}")
    return parsed


def format_timestamp(value: datetime) -> str:
    return value.strftime(TIME_FORMAT)


def _decimal(value: str) -> Decimal | None:
    if value == "":
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"invalid decimal {value!r}") from exc
    if not parsed.is_finite():
        raise ValueError(f"invalid decimal {value!r}")
    return parsed


def _running(value: str) -> bool | None:
    if value == "":
        return None
    if value == "true":
        return True
    if value == "false":
        return False
    raise ValueError(f"invalid running value {value!r}")


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


@dataclass
class WellPadDataset:
    wells: list[dict[str, Any]]
    series_by_well: dict[str, list[dict[str, Any]]]
    events: list[dict[str, Any]]

    @classmethod
    def from_directory(cls, directory: Path) -> "WellPadDataset":
        wells = cls._load_wells(directory / "wells.csv")
        well_ids = {row["well_id"] for row in wells}
        series = cls._load_series(directory / "series.csv", well_ids)
        events = cls._load_events(directory / "events.csv", well_ids)
        return cls(wells=wells, series_by_well=series, events=events)

    @staticmethod
    def _load_wells(path: Path) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for raw in _read_rows(path):
            row: dict[str, Any] = dict(raw)
            for field in WELL_NUMERIC_FIELDS:
                value = _decimal(raw[field])
                if value is None:
                    raise ValueError(f"{path.name}: {field} is required")
                row[field] = value
            rows.append(row)
        rows.sort(key=lambda row: row["well_id"])
        if len({row["well_id"] for row in rows}) != len(rows):
            raise ValueError(f"{path.name}: duplicate well_id")
        return rows

    @staticmethod
    def _load_series(path: Path, well_ids: set[str]) -> dict[str, list[dict[str, Any]]]:
        grouped = {well_id: [] for well_id in well_ids}
        seen: set[tuple[str, str]] = set()
        for raw in _read_rows(path):
            well_id = raw["well_id"]
            if well_id not in grouped:
                raise ValueError(f"{path.name}: unknown well_id {well_id!r}")
            key = (well_id, raw["ts"])
            if key in seen:
                raise ValueError(f"{path.name}: duplicate row {key!r}")
            seen.add(key)
            row: dict[str, Any] = dict(raw)
            row["_timestamp"] = parse_timestamp(raw["ts"])
            for field in SERIES_NUMERIC_FIELDS:
                row[field] = _decimal(raw[field])
            row["running"] = _running(raw["running"])
            grouped[well_id].append(row)
        for rows in grouped.values():
            rows.sort(key=lambda row: row["_timestamp"])
        return grouped

    @staticmethod
    def _load_events(path: Path, well_ids: set[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        event_ids: set[str] = set()
        for raw in _read_rows(path):
            if raw["well_id"] not in well_ids:
                raise ValueError(f"{path.name}: unknown well_id {raw['well_id']!r}")
            if raw["event_id"] in event_ids:
                raise ValueError(f"{path.name}: duplicate event_id {raw['event_id']!r}")
            event_ids.add(raw["event_id"])
            row: dict[str, Any] = dict(raw)
            row["_timestamp"] = parse_timestamp(raw["ts"])
            rows.append(row)
        rows.sort(key=lambda row: (row["_timestamp"], row["event_id"]))
        return rows

    @property
    def well_ids(self) -> set[str]:
        return set(self.series_by_well)

    @property
    def pad_ids(self) -> set[str]:
        return {row["pad_id"] for row in self.wells}

    def well_ids_for_pad(self, pad_id: str) -> set[str]:
        return {row["well_id"] for row in self.wells if row["pad_id"] == pad_id}
