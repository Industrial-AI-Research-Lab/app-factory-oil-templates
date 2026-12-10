from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from well_pad_monitoring_mcp.aggregation import json_number, quantize
from well_pad_monitoring_mcp.contract import envelope
from well_pad_monitoring_mcp.dataset import WellPadDataset, parse_timestamp
from well_pad_monitoring_mcp.operating_model import (
    EXPECTED_METHOD,
    fit_operating_model,
    predict_liquid,
)


def _missing_source_fields(row: dict[str, Any], fields: tuple[str, ...]) -> list[str]:
    return [
        f"series.{row['well_id']}.{row['ts']}.{field}"
        for field in fields
        if row[field] is None
    ]


def _relative_deviation(
    expected: Decimal | None, measured: Decimal | None
) -> Decimal | None:
    if expected is None or measured is None or expected == 0:
        return None
    deviation = quantize((expected - measured) / expected)
    return Decimal("0") if deviation == 0 else deviation


def _expected_well(
    dataset: WellPadDataset, well_id: str, timestamp: datetime
) -> tuple[str, str, dict[str, Any], list[str]]:
    row = next(
        (
            item
            for item in dataset.series_by_well[well_id]
            if item["_timestamp"] == timestamp
        ),
        None,
    )
    if row is None:
        return "empty", "no_rows", {}, []
    fit = fit_operating_model(dataset.series_by_well[well_id], timestamp)
    training = fit.metadata()
    if not fit.is_valid:
        return "empty", fit.reason, {"training": training}, list(fit.missing_fields)
    assert fit.beta is not None
    expected = predict_liquid(row, fit.beta)
    measured = row["liquid_rate_m3_h"]
    gap = (
        quantize(expected - measured)
        if expected is not None and measured is not None
        else None
    )
    mode_fields = (
        ()
        if row["running"] is False
        else (
            "esp_frequency_hz",
            "intake_pressure_bar",
            "line_pressure_bar",
            "running",
        )
    )
    missing_fields = _missing_source_fields(row, mode_fields)
    missing_fields.extend(_missing_source_fields(row, ("liquid_rate_m3_h",)))
    return (
        "ok",
        "",
        {
            "expected_liquid_m3_h": json_number(expected),
            "measured_liquid_m3_h": json_number(measured),
            "gap_m3_h": json_number(gap),
            "absolute_deviation_m3_h": json_number(gap),
            "relative_deviation": json_number(_relative_deviation(expected, measured)),
            "training": training,
            "operating_inputs": {
                "esp_frequency_hz": json_number(row["esp_frequency_hz"]),
                "intake_pressure_bar": json_number(row["intake_pressure_bar"]),
                "line_pressure_bar": json_number(row["line_pressure_bar"]),
                "running": row["running"],
            },
        },
        list(dict.fromkeys([*fit.missing_fields, *missing_fields])),
    )


def calculate_expected_rate(
    dataset: WellPadDataset,
    wells: dict[str, dict[str, Any]],
    ts: str,
    *,
    well_id: str | None,
    pad_id: str | None,
) -> dict[str, Any]:
    try:
        timestamp = parse_timestamp(ts)
    except (TypeError, ValueError):
        return envelope(status="error", reason="invalid_interval")
    if well_id is not None and pad_id is not None:
        return envelope(status="error", reason="ambiguous_target")
    if well_id is None and pad_id is None:
        return envelope(status="error", reason="missing_target")
    if well_id is not None:
        if well_id not in dataset.well_ids:
            return envelope(status="error", reason="unknown_well")
        target_wells = {well_id}
    else:
        assert pad_id is not None
        if pad_id not in dataset.pad_ids:
            return envelope(status="error", reason="unknown_pad")
        target_wells = dataset.well_ids_for_pad(pad_id)

    results: list[dict[str, Any]] = []
    missing_fields: list[str] = []
    for target_well in sorted(target_wells):
        status, reason, values, missing = _expected_well(
            dataset, target_well, timestamp
        )
        results.append(
            {
                "well_id": target_well,
                "manifold_id": wells[target_well]["manifold_id"],
                "status": status,
                "reason": reason,
                **values,
            }
        )
        missing_fields.extend(missing)

    inputs = {
        "ts": ts,
        **({"well_id": well_id} if well_id is not None else {"pad_id": pad_id}),
    }
    if well_id is not None:
        result = results[0]
        if result["status"] != "ok":
            return envelope(
                status="empty",
                reason=result["reason"],
                data={
                    "method": EXPECTED_METHOD,
                    "inputs": inputs,
                    **(
                        {"training": result["training"]} if "training" in result else {}
                    ),
                },
                missing_fields=list(dict.fromkeys(missing_fields)),
            )
        return envelope(
            status="ok",
            data={
                **{
                    key: value
                    for key, value in result.items()
                    if key not in {"status", "reason", "well_id", "manifold_id"}
                },
                "method": EXPECTED_METHOD,
                "inputs": inputs,
            },
            missing_fields=list(dict.fromkeys(missing_fields)),
        )

    complete = [
        item
        for item in results
        if item["status"] == "ok"
        and item["expected_liquid_m3_h"] is not None
        and item["measured_liquid_m3_h"] is not None
    ]
    if not complete:
        reasons = {item["reason"] for item in results if item["reason"]}
        reason = reasons.pop() if len(reasons) == 1 else "insufficient_data"
        return envelope(
            status="empty",
            reason=reason,
            data={"method": EXPECTED_METHOD, "inputs": inputs, "by_well": results},
            missing_fields=list(dict.fromkeys(missing_fields)),
        )
    expected = sum(
        (Decimal(str(item["expected_liquid_m3_h"])) for item in complete),
        Decimal("0"),
    )
    measured = sum(
        (Decimal(str(item["measured_liquid_m3_h"])) for item in complete),
        Decimal("0"),
    )
    gap = quantize(expected - measured)
    return envelope(
        status="ok",
        data={
            "expected_liquid_m3_h": json_number(quantize(expected)),
            "measured_liquid_m3_h": json_number(quantize(measured)),
            "gap_m3_h": json_number(gap),
            "absolute_deviation_m3_h": json_number(gap),
            "relative_deviation": json_number(_relative_deviation(expected, measured)),
            "included_wells": len(complete),
            "excluded_wells": len(results) - len(complete),
            "by_well": results,
            "method": EXPECTED_METHOD,
            "inputs": inputs,
        },
        missing_fields=list(dict.fromkeys(missing_fields)),
    )
