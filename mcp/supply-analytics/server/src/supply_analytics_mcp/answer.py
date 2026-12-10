from __future__ import annotations

from typing import Any

_REASONS = {
    "invalid_quantity": "количество задано некорректно",
    "invalid_date": "дата задана некорректно",
    "unknown_material": "материал не найден",
    "incompatible_units": "единицы измерения несовместимы",
    "database_error": "источник данных недоступен",
}
_TABLES = {
    "stock": "остаток",
    "expected_deliveries": "поставка",
}


def format_user_answer(payload: dict[str, Any]) -> str:
    status = payload.get("status")
    material = payload.get("material_id") or "не указан"
    required_by = payload.get("required_by") or "не указана"
    unit = (payload.get("requested_unit") or "").strip()
    quantity = _qty(payload.get("requested_quantity"), unit)
    if status == "sufficient":
        text = (
            f"К дате {required_by} материал {material} есть в наличии: "
            f"на остатке {_qty(payload.get('on_hand'), unit)} "
            f"при потребности {quantity}."
        )
    elif status == "expected_delivery":
        text = (
            f"К дате {required_by} материал {material} будет обеспечен поставкой: "
            f"на остатке {_qty(payload.get('on_hand'), unit)}, "
            f"{_incoming_window(payload, unit, required_by)}, "
            f"вместе {_qty(payload.get('available_by_date'), unit)} "
            f"при потребности {quantity}."
        )
    elif status == "shortage":
        text = (
            f"К дате {required_by} материала {material} не хватает: "
            f"на остатке {_qty(payload.get('on_hand'), unit)}, "
            f"к дате доступно {_qty(payload.get('available_by_date'), unit)}, "
            f"дефицит {_qty(payload.get('shortage'), unit)}."
        )
    elif status == "insufficient_data":
        detail = _REASONS.get(str(payload.get("reason") or ""), "данных недостаточно")
        text = (
            f"Нельзя подтвердить наличие материала {material} к дате {required_by}: "
            f"{detail}."
        )
    elif status == "error":
        text = (
            f"Нельзя подтвердить наличие материала {material} к дате {required_by}: "
            f"{_REASONS['database_error']}."
        )
    else:
        text = (
            f"Нельзя подтвердить наличие материала {material} к дате {required_by}: "
            "неизвестный ответ источника."
        )
    refs = _refs(payload.get("references") or [])
    if refs:
        text = f"{text} Основание: {refs}."
    return text


def _incoming_window(payload: dict[str, Any], unit: str, required_by: str) -> str:
    incoming = _qty(payload.get("incoming_by_date"), unit)
    earliest = payload.get("earliest_delivery_date")
    latest = payload.get("latest_delivery_date")
    if earliest and latest and earliest != latest:
        return (
            f"ожидается {incoming}, первая поставка {earliest}, последняя {latest}"
        )
    when = latest or earliest or required_by
    return f"ожидается {incoming} не позже {when}"


def _qty(value: Any, unit: str) -> str:
    if value is None:
        return "нет данных"
    number = _num(float(value))
    return f"{number} {unit}".strip()


def _num(value: float) -> str:
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _refs(rows: list[dict[str, str]]) -> str:
    parts = []
    for row in rows:
        label = _TABLES.get(row.get("table", ""), row.get("table", ""))
        ident = row.get("id")
        if ident:
            parts.append(f"{label} {ident}".strip())
    return ", ".join(parts)
