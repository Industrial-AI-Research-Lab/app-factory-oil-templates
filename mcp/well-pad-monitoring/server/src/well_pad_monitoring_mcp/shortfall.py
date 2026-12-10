from __future__ import annotations

from decimal import Decimal
from typing import Any

from well_pad_monitoring_mcp.aggregation import actual_oil, json_number, quantize
from well_pad_monitoring_mcp.operating_model import OperatingModelFit, predict_liquid

ONE = Decimal("1")
SHORTFALL_METHOD = {
    "name": "historical_expected_actual_v2",
    "expected_rate_method": "thirty_day_operating_regression_v1",
    "components": {
        "downtime_m3": "nominal_oil - actual_oil while stopped",
        "regime_m3": "nominal_oil - expected_oil while running",
        "performance_m3": "expected_oil - actual_oil while running",
    },
}


def nominal_oil(well: dict[str, Any]) -> Decimal:
    drawdown = max(
        well["nominal_intake_pressure_bar"] - well["nominal_line_pressure_bar"],
        Decimal("0"),
    )
    liquid = quantize(
        well["productivity_m3_per_h_per_hz_bar"]
        * well["nominal_frequency_hz"]
        * drawdown
    )
    return quantize(liquid * (ONE - well["nominal_water_cut"]))


def _oil(liquid: Decimal | None, water_cut: Decimal | None) -> Decimal | None:
    if liquid is None or water_cut is None:
        return None
    return quantize(liquid * (ONE - water_cut))


def _missing_source_fields(row: dict[str, Any], fields: tuple[str, ...]) -> list[str]:
    return [
        f"series.{row['well_id']}.{row['ts']}.{field}"
        for field in fields
        if row[field] is None
    ]


def summarize(
    *,
    downtime: Decimal,
    regime: Decimal,
    performance: Decimal,
    expected_oil: Decimal,
    actual_oil_value: Decimal,
    included_hours: int,
    excluded_hours: int,
) -> dict[str, Any]:
    downtime = quantize(downtime)
    regime = quantize(regime)
    performance = quantize(performance)
    shortfall = quantize(downtime + regime + performance)
    expected_oil = quantize(expected_oil)
    actual_oil_value = quantize(actual_oil_value)
    absolute_deviation = quantize(expected_oil - actual_oil_value)
    relative_deviation = (
        quantize(absolute_deviation / expected_oil) if expected_oil != 0 else None
    )
    if relative_deviation == 0:
        relative_deviation = Decimal("0")
    return {
        "downtime_m3": json_number(downtime),
        "regime_m3": json_number(regime),
        "performance_m3": json_number(performance),
        "oil_shortfall_m3": json_number(shortfall),
        "expected_oil_m3": json_number(expected_oil),
        "actual_oil_m3": json_number(actual_oil_value),
        "absolute_deviation_m3": json_number(absolute_deviation),
        "relative_deviation": json_number(relative_deviation),
        "included_hours": included_hours,
        "excluded_hours": excluded_hours,
    }


def empty_summary(*, excluded_hours: int) -> dict[str, Any]:
    return {
        "downtime_m3": None,
        "regime_m3": None,
        "performance_m3": None,
        "oil_shortfall_m3": None,
        "expected_oil_m3": None,
        "actual_oil_m3": None,
        "absolute_deviation_m3": None,
        "relative_deviation": None,
        "included_hours": 0,
        "excluded_hours": excluded_hours,
    }


def decompose_well(
    well_id: str,
    rows: list[dict[str, Any]],
    well: dict[str, Any],
    fit: OperatingModelFit,
) -> tuple[dict[str, Any], list[str]]:
    assert fit.beta is not None
    downtime = Decimal("0")
    regime = Decimal("0")
    performance = Decimal("0")
    expected_oil = Decimal("0")
    actual_oil_value = Decimal("0")
    missing_fields: list[str] = []
    included_hours = 0
    excluded_hours = 0
    nominal = nominal_oil(well)

    for row in rows:
        missing_actual = _missing_source_fields(
            row, ("liquid_rate_m3_h", "water_cut", "running")
        )
        if missing_actual:
            missing_fields.extend(missing_actual)
            excluded_hours += 1
            continue
        actual = actual_oil(row)
        assert actual is not None
        if row["running"] is False:
            downtime += nominal - actual
            actual_oil_value += actual
            included_hours += 1
            continue
        missing_mode = _missing_source_fields(
            row,
            ("esp_frequency_hz", "intake_pressure_bar", "line_pressure_bar"),
        )
        if missing_mode:
            missing_fields.extend(missing_mode)
            excluded_hours += 1
            continue
        expected = _oil(predict_liquid(row, fit.beta), row["water_cut"])
        assert expected is not None
        regime += nominal - expected
        performance += expected - actual
        expected_oil += expected
        actual_oil_value += actual
        included_hours += 1

    if included_hours == 0:
        return empty_summary(excluded_hours=excluded_hours), list(
            dict.fromkeys(missing_fields)
        )
    return (
        summarize(
            downtime=downtime,
            regime=regime,
            performance=performance,
            expected_oil=expected_oil,
            actual_oil_value=actual_oil_value,
            included_hours=included_hours,
            excluded_hours=excluded_hours,
        ),
        list(dict.fromkeys(missing_fields)),
    )
