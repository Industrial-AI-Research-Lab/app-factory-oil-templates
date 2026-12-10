from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from well_pad_monitoring_mcp.aggregation import json_number, quantize
from well_pad_monitoring_mcp.dataset import format_timestamp

LOOKBACK_HOURS = 30 * 24
MIN_TRAINING_COVERAGE = Decimal("0.80")
MIN_TRAINING_ROWS = int(LOOKBACK_HOURS * MIN_TRAINING_COVERAGE)
MAD_MULTIPLIER = Decimal("6")

EXPECTED_METHOD = {
    "name": "thirty_day_operating_regression_v1",
    "formula": (
        "liquid_rate = beta * frequency * " "max(intake_pressure - line_pressure, 0)"
    ),
    "intercept": 0,
    "lookback_hours": LOOKBACK_HOURS,
    "minimum_training_coverage": float(MIN_TRAINING_COVERAGE),
    "outlier_filter": {
        "name": "median_absolute_deviation",
        "threshold": float(MAD_MULTIPLIER),
    },
}


@dataclass(frozen=True)
class OperatingModelFit:
    beta: Decimal | None
    reason: str
    training_start: datetime
    training_end: datetime
    available_hours: int
    usable_hours: int
    inlier_hours: int
    stopped_hours: int
    missing_fields: tuple[str, ...]

    @property
    def is_valid(self) -> bool:
        return self.beta is not None

    def metadata(self) -> dict[str, Any]:
        coverage = Decimal(self.usable_hours) / Decimal(LOOKBACK_HOURS)
        return {
            "start": format_timestamp(self.training_start),
            "end": format_timestamp(self.training_end),
            "required_hours": LOOKBACK_HOURS,
            "available_hours": self.available_hours,
            "usable_hours": self.usable_hours,
            "inlier_hours": self.inlier_hours,
            "outlier_hours": self.usable_hours - self.inlier_hours,
            "stopped_hours": self.stopped_hours,
            "coverage": json_number(quantize(coverage)),
            "beta": (
                None
                if self.beta is None
                else float(self.beta.quantize(Decimal("0.00000001")))
            ),
        }


def operating_index(row: dict[str, Any]) -> Decimal | None:
    if row["running"] is False:
        return Decimal("0")
    frequency = row["esp_frequency_hz"]
    intake = row["intake_pressure_bar"]
    line = row["line_pressure_bar"]
    if frequency is None or intake is None or line is None or row["running"] is None:
        return None
    return frequency * max(intake - line, Decimal("0"))


def predict_liquid(row: dict[str, Any], beta: Decimal) -> Decimal | None:
    index = operating_index(row)
    if index is None:
        return None
    return quantize(beta * index)


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    midpoint = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[midpoint]
    return (ordered[midpoint - 1] + ordered[midpoint]) / Decimal("2")


def _missing_source_fields(row: dict[str, Any], fields: tuple[str, ...]) -> list[str]:
    return [
        f"series.{row['well_id']}.{row['ts']}.{field}"
        for field in fields
        if row[field] is None
    ]


def fit_operating_model(
    rows: list[dict[str, Any]], as_of: datetime
) -> OperatingModelFit:
    training_end = as_of - timedelta(hours=1)
    training_start = as_of - timedelta(hours=LOOKBACK_HOURS)
    candidates = [
        row for row in rows if training_start <= row["_timestamp"] <= training_end
    ]
    missing_fields: list[str] = []
    usable: list[tuple[Decimal, Decimal]] = []
    stopped_hours = 0

    for row in candidates:
        if row["running"] is False:
            stopped_hours += 1
            continue
        required = (
            "running",
            "esp_frequency_hz",
            "intake_pressure_bar",
            "line_pressure_bar",
            "liquid_rate_m3_h",
        )
        missing = _missing_source_fields(row, required)
        if missing:
            missing_fields.extend(missing)
            continue
        index = operating_index(row)
        measured = row["liquid_rate_m3_h"]
        if index is None or index <= 0 or measured is None:
            continue
        usable.append((index, measured))

    common = {
        "training_start": training_start,
        "training_end": training_end,
        "available_hours": len(candidates),
        "usable_hours": len(usable),
        "stopped_hours": stopped_hours,
        "missing_fields": tuple(dict.fromkeys(missing_fields)),
    }
    if len(candidates) < LOOKBACK_HOURS:
        return OperatingModelFit(
            beta=None, reason="insufficient_history", inlier_hours=0, **common
        )
    if len(usable) < MIN_TRAINING_ROWS:
        return OperatingModelFit(
            beta=None, reason="insufficient_data", inlier_hours=0, **common
        )

    ratios = [measured / index for index, measured in usable]
    center = _median(ratios)
    mad = _median([abs(value - center) for value in ratios])
    inliers = [
        pair
        for pair, ratio in zip(usable, ratios)
        if abs(ratio - center) <= MAD_MULTIPLIER * mad
        if mad != 0 or ratio == center
    ]
    if len(inliers) < MIN_TRAINING_ROWS:
        return OperatingModelFit(
            beta=None,
            reason="insufficient_data",
            inlier_hours=len(inliers),
            **common,
        )

    denominator = sum((index * index for index, _ in inliers), Decimal("0"))
    if denominator == 0:
        return OperatingModelFit(
            beta=None,
            reason="insufficient_data",
            inlier_hours=len(inliers),
            **common,
        )
    numerator = sum((index * measured for index, measured in inliers), Decimal("0"))
    return OperatingModelFit(
        beta=numerator / denominator,
        reason="",
        inlier_hours=len(inliers),
        **common,
    )
