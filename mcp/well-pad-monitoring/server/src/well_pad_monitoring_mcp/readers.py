from __future__ import annotations

from datetime import datetime
from typing import Any

from well_pad_monitoring_mcp.aggregation import actual_oil, aggregate_rows, json_number
from well_pad_monitoring_mcp.contract import envelope
from well_pad_monitoring_mcp.dataset import (
    SERIES_NUMERIC_FIELDS,
    WELL_NUMERIC_FIELDS,
    WellPadDataset,
    parse_timestamp,
)

ALLOWED_STEPS = (1, 3, 6, 12, 24)
MAX_HOURLY_WINDOW_HOURS = 168


def _interval(start: str, end: str) -> tuple[datetime, datetime] | None:
    try:
        parsed_start = parse_timestamp(start)
        parsed_end = parse_timestamp(end)
    except (TypeError, ValueError):
        return None
    if parsed_end < parsed_start:
        return None
    return parsed_start, parsed_end


def _raw_row(row: dict[str, Any]) -> dict[str, Any]:
    result = {"well_id": row["well_id"], "ts": row["ts"]}
    for field in SERIES_NUMERIC_FIELDS:
        result[field] = json_number(row[field])
    result["running"] = row["running"]
    result["oil_rate_m3_h"] = json_number(actual_oil(row))
    return result


def _topology_row(row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    for field in WELL_NUMERIC_FIELDS:
        result[field] = json_number(row[field])
    return result


class WellPadReaders:
    def __init__(self, dataset: WellPadDataset) -> None:
        self.dataset = dataset

    def read_well_series(
        self,
        well_id: str,
        start: str,
        end: str,
        step_hours: int = 1,
    ) -> dict[str, Any]:
        if (
            not isinstance(step_hours, int)
            or isinstance(step_hours, bool)
            or step_hours not in ALLOWED_STEPS
        ):
            return envelope(status="error", reason="invalid_aggregation_step")
        interval = _interval(start, end)
        if interval is None:
            return envelope(status="error", reason="invalid_interval")
        if well_id not in self.dataset.well_ids:
            return envelope(status="error", reason="unknown_well")
        parsed_start, parsed_end = interval
        requested_hours = int(
            (parsed_end - parsed_start).total_seconds() // 3600
        ) + 1
        if step_hours == 1 and requested_hours > MAX_HOURLY_WINDOW_HOURS:
            return envelope(
                status="error",
                reason="window_too_large",
                data={
                    "requested_hours": requested_hours,
                    "max_hours": MAX_HOURLY_WINDOW_HOURS,
                    "step_hours": step_hours,
                },
            )
        rows = [
            row
            for row in self.dataset.series_by_well[well_id]
            if parsed_start <= row["_timestamp"] <= parsed_end
        ]
        if not rows:
            return envelope(status="empty", reason="no_rows", data={"rows": []})
        if step_hours == 1:
            data_rows = [_raw_row(row) for row in rows]
            missing = [
                f"rows[{index}].{field}"
                for index, row in enumerate(rows)
                for field in (*SERIES_NUMERIC_FIELDS, "running", "oil_rate_m3_h")
                if (
                    actual_oil(row) is None
                    if field == "oil_rate_m3_h"
                    else row[field] is None
                )
            ]
        else:
            data_rows, missing = aggregate_rows(rows, parsed_start, step_hours)
        return envelope(
            status="ok",
            data={"rows": data_rows},
            missing_fields=missing,
        )

    def read_events(
        self,
        start: str,
        end: str,
        well_id: str | None = None,
        pad_id: str | None = None,
    ) -> dict[str, Any]:
        if well_id is not None and pad_id is not None:
            return envelope(status="error", reason="ambiguous_target")
        if well_id is None and pad_id is None:
            return envelope(status="error", reason="missing_target")
        interval = _interval(start, end)
        if interval is None:
            return envelope(status="error", reason="invalid_interval")
        if well_id is not None:
            if well_id not in self.dataset.well_ids:
                return envelope(status="error", reason="unknown_well")
            target_wells = {well_id}
        else:
            assert pad_id is not None
            if pad_id not in self.dataset.pad_ids:
                return envelope(status="error", reason="unknown_pad")
            target_wells = self.dataset.well_ids_for_pad(pad_id)
        parsed_start, parsed_end = interval
        events = [
            {key: value for key, value in row.items() if key != "_timestamp"}
            for row in self.dataset.events
            if row["well_id"] in target_wells
            and parsed_start <= row["_timestamp"] <= parsed_end
        ]
        if not events:
            return envelope(status="empty", reason="no_rows", data={"events": []})
        return envelope(status="ok", data={"events": events})

    def read_pad_topology(self, pad_id: str) -> dict[str, Any]:
        if pad_id not in self.dataset.pad_ids:
            return envelope(status="error", reason="unknown_pad")
        wells = [
            _topology_row(row) for row in self.dataset.wells if row["pad_id"] == pad_id
        ]
        return envelope(status="ok", data={"wells": wells})
