from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from well_pad_monitoring_mcp.dataset import SERIES_NUMERIC_FIELDS, format_timestamp

FOUR_PLACES = Decimal("0.0001")
COVERAGE_TO_OUTPUTS = {
    **{field: (field,) for field in SERIES_NUMERIC_FIELDS},
    "liquid_rate_m3_h": ("liquid_rate_m3_h", "liquid_volume_m3"),
    "oil_rate_m3_h": ("oil_rate_m3_h", "oil_volume_m3"),
    "running": ("running_hours",),
}


def quantize(value: Decimal) -> Decimal:
    return value.quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def actual_oil(row: dict[str, Any]) -> Decimal | None:
    liquid = row["liquid_rate_m3_h"]
    water_cut = row["water_cut"]
    running = row["running"]
    if liquid is None or water_cut is None or running is None:
        return None
    if running is False:
        return Decimal("0")
    return quantize(liquid * (Decimal("1") - water_cut))


def json_number(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def mean(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    return quantize(sum(values, Decimal("0")) / Decimal(len(values)))


def total(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    return quantize(sum(values, Decimal("0")))


def aggregate_rows(
    rows: list[dict[str, Any]], start: datetime, step_hours: int
) -> tuple[list[dict[str, Any]], list[str]]:
    buckets: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        elapsed_hours = int((row["_timestamp"] - start).total_seconds() // 3600)
        buckets.setdefault(elapsed_hours // step_hours, []).append(row)

    result: list[dict[str, Any]] = []
    missing_fields: list[str] = []
    for result_index, bucket_index in enumerate(sorted(buckets)):
        bucket = buckets[bucket_index]
        bucket_start = start + timedelta(hours=bucket_index * step_hours)
        oil_values = [oil for row in bucket if (oil := actual_oil(row)) is not None]
        coverage = {
            field: sum(row[field] is not None for row in bucket)
            for field in SERIES_NUMERIC_FIELDS
        }
        coverage["running"] = sum(row["running"] is not None for row in bucket)
        coverage["oil_rate_m3_h"] = len(oil_values)

        aggregate: dict[str, Any] = {
            "ts": format_timestamp(bucket_start),
            "bucket_end": bucket[-1]["ts"],
            "total_hours": len(bucket),
        }
        for field in SERIES_NUMERIC_FIELDS:
            values = [row[field] for row in bucket if row[field] is not None]
            aggregate[field] = json_number(mean(values))
        aggregate["oil_rate_m3_h"] = json_number(mean(oil_values))
        liquid_values = [
            row["liquid_rate_m3_h"]
            for row in bucket
            if row["liquid_rate_m3_h"] is not None
        ]
        aggregate["liquid_volume_m3"] = json_number(total(liquid_values))
        aggregate["oil_volume_m3"] = json_number(total(oil_values))
        aggregate["running_hours"] = (
            sum(row["running"] is True for row in bucket)
            if coverage["running"]
            else None
        )
        aggregate["coverage"] = coverage
        result.append(aggregate)

        for coverage_field, output_fields in COVERAGE_TO_OUTPUTS.items():
            if coverage[coverage_field] == 0:
                missing_fields.extend(
                    f"rows[{result_index}].{field}" for field in output_fields
                )
    return result, missing_fields
