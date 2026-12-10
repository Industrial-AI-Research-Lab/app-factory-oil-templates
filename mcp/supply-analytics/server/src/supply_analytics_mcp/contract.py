from __future__ import annotations

from typing import Any, Literal

from supply_analytics_mcp.answer import format_user_answer

Status = Literal[
    "sufficient",
    "expected_delivery",
    "shortage",
    "insufficient_data",
    "error",
]


def result(
    status: Status,
    *,
    material_id: str,
    requested_quantity: float | None,
    requested_unit: str,
    required_by: str | None,
    on_hand: float | None = None,
    incoming_by_date: float | None = None,
    available_by_date: float | None = None,
    shortage: float | None = None,
    earliest_delivery_date: str | None = None,
    latest_delivery_date: str | None = None,
    references: list[dict[str, str]] | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": status,
        "material_id": material_id,
        "requested_quantity": requested_quantity,
        "requested_unit": requested_unit,
        "required_by": required_by,
        "on_hand": on_hand,
        "incoming_by_date": incoming_by_date,
        "available_by_date": available_by_date,
        "shortage": shortage,
        "earliest_delivery_date": earliest_delivery_date,
        "latest_delivery_date": latest_delivery_date,
        "references": references or [],
    }
    if reason:
        payload["reason"] = reason
    payload["user_answer"] = format_user_answer(payload)
    return payload
