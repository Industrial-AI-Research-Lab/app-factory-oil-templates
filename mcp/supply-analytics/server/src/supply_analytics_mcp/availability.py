from __future__ import annotations

import math
import re
import sqlite3
from datetime import date
from decimal import Decimal
from typing import Any

from supply_analytics_mcp.contract import result

_QUANTITY = re.compile(r"\d+(?:\.\d+)?$")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}$")
_ZERO = Decimal("0")


def check_material_availability(
    connection: sqlite3.Connection,
    material_id: str,
    quantity: Any,
    unit: str,
    required_by: str,
) -> dict[str, Any]:
    material = (material_id or "").strip()
    requested_unit = (unit or "").strip()
    required = (required_by or "").strip()
    parsed_quantity = _parse_quantity(quantity)
    if parsed_quantity is None:
        return result(
            "insufficient_data",
            material_id=material,
            requested_quantity=None,
            requested_unit=requested_unit,
            required_by=required,
            reason="invalid_quantity",
        )
    if not _DATE.fullmatch(required):
        return result(
            "insufficient_data",
            material_id=material,
            requested_quantity=_number(parsed_quantity),
            requested_unit=requested_unit,
            required_by=required,
            reason="invalid_date",
        )
    try:
        date.fromisoformat(required)
    except ValueError:
        return result(
            "insufficient_data",
            material_id=material,
            requested_quantity=_number(parsed_quantity),
            requested_unit=requested_unit,
            required_by=required,
            reason="invalid_date",
        )
    try:
        row = connection.execute(
            "SELECT id, name, base_unit FROM materials WHERE id = ?",
            (material,),
        ).fetchone()
        if row is None:
            return result(
                "insufficient_data",
                material_id=material,
                requested_quantity=_number(parsed_quantity),
                requested_unit=requested_unit,
                required_by=required,
                reason="unknown_material",
            )
        base_unit = str(row["base_unit"])
        if _factor(connection, requested_unit, base_unit) is None:
            return result(
                "insufficient_data",
                material_id=material,
                requested_quantity=_number(parsed_quantity),
                requested_unit=requested_unit,
                required_by=required,
                reason="incompatible_units",
            )
        stock_rows = connection.execute(
            """
            SELECT id, quantity, unit
            FROM stock
            WHERE material_id = ?
            """,
            (material,),
        ).fetchall()
        delivery_rows = connection.execute(
            """
            SELECT id, quantity, unit, expected_date
            FROM expected_deliveries
            WHERE material_id = ? AND expected_date <= ?
            """,
            (material, required),
        ).fetchall()
        on_hand, stock_refs = _sum_rows(connection, stock_rows, requested_unit)
        incoming, delivery_refs = _sum_rows(connection, delivery_rows, requested_unit)
    except sqlite3.Error:
        return result(
            "error",
            material_id=material,
            requested_quantity=_number(parsed_quantity),
            requested_unit=requested_unit,
            required_by=required,
            reason="database_error",
        )
    if on_hand is None or incoming is None:
        return result(
            "insufficient_data",
            material_id=material,
            requested_quantity=_number(parsed_quantity),
            requested_unit=requested_unit,
            required_by=required,
            reason="incompatible_units",
        )
    available = on_hand + incoming
    shortage = max(parsed_quantity - available, _ZERO)
    if on_hand >= parsed_quantity:
        status = "sufficient"
    elif available >= parsed_quantity:
        status = "expected_delivery"
    else:
        status = "shortage"
    dates = [str(item["expected_date"]) for item in delivery_rows]
    earliest = min(dates, default=None)
    latest = max(dates, default=None)
    return result(
        status,
        material_id=material,
        requested_quantity=_number(parsed_quantity),
        requested_unit=requested_unit,
        required_by=required,
        on_hand=_number(on_hand),
        incoming_by_date=_number(incoming),
        available_by_date=_number(available),
        shortage=_number(shortage),
        earliest_delivery_date=earliest,
        latest_delivery_date=latest,
        references=stock_refs + delivery_refs,
    )


def _parse_quantity(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    text: str | None = None
    if isinstance(value, int):
        try:
            number = float(value)
        except OverflowError:
            return None
    elif isinstance(value, float):
        number = value
    elif isinstance(value, str):
        text = value.strip()
        if not _QUANTITY.fullmatch(text):
            return None
        try:
            number = float(text)
        except OverflowError:
            return None
    else:
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    if text is not None:
        return Decimal(text)
    if isinstance(value, int):
        return Decimal(value)
    return Decimal(str(number))


def _sum_rows(
    connection: sqlite3.Connection,
    rows: list[sqlite3.Row],
    requested_unit: str,
) -> tuple[Decimal | None, list[dict[str, str]]]:
    total = _ZERO
    references: list[dict[str, str]] = []
    table = "expected_deliveries" if rows and "expected_date" in rows[0].keys() else "stock"
    for row in rows:
        factor = _factor(connection, str(row["unit"]), requested_unit)
        if factor is None:
            return None, []
        total += Decimal(str(row["quantity"])) * factor
        references.append({"table": table, "id": str(row["id"])})
    return total, references


def _factor(connection: sqlite3.Connection, from_unit: str, to_unit: str) -> Decimal | None:
    row = connection.execute(
        """
        SELECT factor
        FROM unit_conversions
        WHERE from_unit = ? AND to_unit = ?
        """,
        (from_unit, to_unit),
    ).fetchone()
    if row is None:
        return None
    return Decimal(str(row["factor"]))


def _number(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value)
