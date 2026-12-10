from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from well_pad_monitoring_mcp.aggregation import actual_oil, json_number
from well_pad_monitoring_mcp.contract import envelope
from well_pad_monitoring_mcp.dataset import parse_timestamp

MIN_LEFT_HOURS = 24
MIN_RIGHT_HOURS = 6
LOCAL_SEGMENT_HOURS = 24
MIN_DATA_COVERAGE = Decimal("0.80")
MIN_DECLINE_FRACTION = Decimal("0.01")
MIN_SSE_IMPROVEMENT = Decimal("0.25")
STEP_LIMIT = Decimal("0.15")

TREND_METHOD = {
    "name": "piecewise_linear_decline_v1",
    "left_segment_hours": LOCAL_SEGMENT_HOURS,
    "right_segment_hours": LOCAL_SEGMENT_HOURS,
    "minimum_right_hours": MIN_RIGHT_HOURS,
    "minimum_data_coverage": float(MIN_DATA_COVERAGE),
    "minimum_decline_fraction": float(MIN_DECLINE_FRACTION),
    "minimum_sse_improvement": float(MIN_SSE_IMPROVEMENT),
    "step_threshold_fraction": float(STEP_LIMIT),
}


@dataclass(frozen=True)
class LineFit:
    slope: Decimal
    intercept: Decimal
    sse: Decimal

    def at(self, x: Decimal) -> Decimal:
        return self.intercept + self.slope * x


def _line_fit(points: list[tuple[Decimal, Decimal]]) -> LineFit:
    count = Decimal(len(points))
    sum_x = sum((point[0] for point in points), Decimal("0"))
    sum_y = sum((point[1] for point in points), Decimal("0"))
    sum_xx = sum((point[0] * point[0] for point in points), Decimal("0"))
    sum_xy = sum((point[0] * point[1] for point in points), Decimal("0"))
    denominator = count * sum_xx - sum_x * sum_x
    if denominator == 0:
        slope = Decimal("0")
        intercept = sum_y / count
    else:
        slope = (count * sum_xy - sum_x * sum_y) / denominator
        intercept = (sum_y - slope * sum_x) / count
    sse = sum(((y - (intercept + slope * x)) ** 2 for x, y in points), Decimal("0"))
    return LineFit(slope=slope, intercept=intercept, sse=sse)


def _nominal_oil(well: dict[str, Any]) -> Decimal:
    drawdown = max(
        well["nominal_intake_pressure_bar"] - well["nominal_line_pressure_bar"],
        Decimal("0"),
    )
    liquid = (
        well["productivity_m3_per_h_per_hz_bar"]
        * well["nominal_frequency_hz"]
        * drawdown
    )
    return liquid * (Decimal("1") - well["nominal_water_cut"])


def _missing_source_fields(row: dict[str, Any]) -> list[str]:
    return [
        f"series.{row['well_id']}.{row['ts']}.{field}"
        for field in ("liquid_rate_m3_h", "water_cut", "running")
        if row[field] is None
    ]


def detect_trend_change(
    rows: list[dict[str, Any]],
    well: dict[str, Any],
    *,
    well_id: str,
    signal: str,
    start: str,
    end: str,
) -> dict[str, Any]:
    nominal = _nominal_oil(well)
    metadata = {
        "method": TREND_METHOD,
        "inputs": {
            "well_id": well_id,
            "signal": signal,
            "start": start,
            "end": end,
            "nominal_oil_rate_m3_h": json_number(nominal),
            "available_hours": len(rows),
        },
    }
    if len(rows) < MIN_LEFT_HOURS + MIN_RIGHT_HOURS:
        return envelope(status="empty", reason="insufficient_history", data=metadata)

    missing_fields: list[str] = []
    points: list[tuple[Decimal, Decimal, dict[str, Any]]] = []
    origin = rows[0]["_timestamp"]
    for row in rows:
        value = actual_oil(row)
        if value is None:
            missing_fields.extend(_missing_source_fields(row))
            continue
        elapsed = Decimal(int((row["_timestamp"] - origin).total_seconds() // 3600))
        points.append((elapsed, value, row))

    requested_hours = int(
        (parse_timestamp(end) - parse_timestamp(start)).total_seconds() // 3600
    ) + 1
    coverage = Decimal(len(points)) / Decimal(requested_hours)
    metadata["inputs"]["requested_hours"] = requested_hours
    metadata["inputs"]["evaluable_hours"] = len(points)
    metadata["inputs"]["coverage"] = json_number(coverage)
    if len(points) < MIN_LEFT_HOURS + MIN_RIGHT_HOURS or coverage < MIN_DATA_COVERAGE:
        return envelope(
            status="empty",
            reason="insufficient_data",
            data=metadata,
            missing_fields=list(dict.fromkeys(missing_fields)),
        )

    best: tuple[Decimal, int, Decimal, Decimal] | None = None
    for split in range(MIN_LEFT_HOURS, len(points) - MIN_RIGHT_HOURS + 1):
        left_start = max(0, split - LOCAL_SEGMENT_HOURS)
        right_end = min(len(points), split + LOCAL_SEGMENT_HOURS)
        left = [(x, y) for x, y, _ in points[left_start:split]]
        right = [(x, y) for x, y, _ in points[split:right_end]]
        combined = left + right
        left_fit = _line_fit(left)
        right_fit = _line_fit(right)
        baseline_fit = _line_fit(combined)
        if baseline_fit.sse == 0:
            continue
        improvement = (
            baseline_fit.sse - left_fit.sse - right_fit.sse
        ) / baseline_fit.sse
        onset_x = points[split][0]
        left_at_onset = left_fit.at(onset_x)
        right_at_onset = right_fit.at(onset_x)
        right_at_end = right_fit.at(right[-1][0])
        step_fraction = max((left_at_onset - right_at_onset) / nominal, Decimal("0"))
        decline_fraction = max(
            (left_at_onset - min(right_at_onset, right_at_end)) / nominal,
            Decimal("0"),
        )
        if improvement < MIN_SSE_IMPROVEMENT:
            continue
        if decline_fraction < MIN_DECLINE_FRACTION:
            continue
        if right_fit.slope >= 0 and step_fraction < MIN_DECLINE_FRACTION:
            continue
        score = improvement * decline_fraction
        if best is None or score > best[0]:
            best = (score, split, step_fraction, improvement)

    if best is None:
        return envelope(
            status="empty",
            reason="no_trend_change",
            data=metadata,
            missing_fields=list(dict.fromkeys(missing_fields)),
        )
    _, split, step_fraction, improvement = best
    if split == MIN_LEFT_HOURS:
        boundary_left = [(x, y) for x, y, _ in points[:split]]
        boundary_left_fit = _line_fit(boundary_left)
        left_decline_fraction = max(
            (
                boundary_left_fit.at(boundary_left[0][0])
                - boundary_left_fit.at(points[split][0])
            )
            / nominal,
            Decimal("0"),
        )
        if left_decline_fraction >= MIN_DECLINE_FRACTION:
            return envelope(
                status="empty",
                reason="onset_at_search_boundary",
                data=metadata,
                missing_fields=list(dict.fromkeys(missing_fields)),
            )
    return envelope(
        status="ok",
        data={
            "onset": points[split][2]["ts"],
            "character": "step" if step_fraction >= STEP_LIMIT else "gradual",
            "fit": {
                "sse_improvement": json_number(improvement),
                "step_fraction": json_number(step_fraction),
            },
            **metadata,
        },
        missing_fields=list(dict.fromkeys(missing_fields)),
    )
