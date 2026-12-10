"""database_error has no gold case: tests open an empty SQLite file for it."""

from __future__ import annotations

import math
from typing import Any

from supply_analytics_mcp.answer import format_user_answer

_ENGLISH_LEAKS = (
    "sufficient",
    "expected_delivery",
    "shortage",
    "insufficient_data",
    "on_hand",
    "incoming_by_date",
    "available_by_date",
    "earliest_delivery_date",
    "latest_delivery_date",
    "user_answer",
    "status",
)
_VERDICT = {
    "sufficient": "есть в наличии",
    "expected_delivery": "будет обеспечен поставкой",
    "shortage": "не хватает",
    "insufficient_data": "Нельзя подтвердить наличие",
    "error": "Нельзя подтвердить наличие",
}
COVERAGE_STATUSES = frozenset({"sufficient", "expected_delivery", "shortage"})
NON_COVERAGE_STATUSES = frozenset({"insufficient_data", "error"})


def _c(
    id: str,
    material_id: str,
    quantity: Any,
    unit: str,
    status: str,
    *,
    required_by: str = "2026-10-01",
    reason: str | None = None,
    **gold: Any,
) -> dict[str, Any]:
    case: dict[str, Any] = {
        "id": id,
        "material_id": material_id,
        "quantity": quantity,
        "unit": unit,
        "required_by": required_by,
        "status": status,
        "reason": reason,
    }
    case.update(gold)
    return case


CASES = [
    _c(
        "sufficient_stock", "MAT-PLATE-01", 100, "kg", "sufficient",
        on_hand=150.0, incoming_by_date=0.0, available_by_date=150.0, shortage=0.0,
        reference_ids={"STK-001", "STK-002"},
    ),
    _c(
        "sufficient_exact_on_hand", "MAT-PLATE-01", 150, "kg", "sufficient",
        on_hand=150.0, incoming_by_date=0.0, available_by_date=150.0, shortage=0.0,
        reference_ids={"STK-001", "STK-002"},
    ),
    _c(
        "shortage_above_stock", "MAT-PLATE-01", 151, "kg", "shortage",
        on_hand=150.0, incoming_by_date=0.0, available_by_date=150.0, shortage=1.0,
        reference_ids={"STK-001", "STK-002"},
    ),
    _c(
        "delivery_before_date", "MAT-PIPE-02", 40, "m", "expected_delivery",
        on_hand=10.0, incoming_by_date=40.0, available_by_date=50.0, shortage=0.0,
        earliest_delivery_date="2026-09-20", latest_delivery_date="2026-09-20",
        reference_ids={"STK-003", "DLV-001"},
    ),
    _c(
        "delivery_after_date", "MAT-VALVE-03", 10, "pcs", "shortage",
        on_hand=2.0, incoming_by_date=0.0, available_by_date=2.0, shortage=8.0,
        earliest_delivery_date=None, latest_delivery_date=None,
        reference_ids={"STK-004"}, forbidden_ids={"DLV-002"},
    ),
    _c(
        "delivery_on_date", "MAT-VALVE-03", 10, "pcs", "expected_delivery",
        required_by="2026-10-15",
        on_hand=2.0, incoming_by_date=20.0, available_by_date=22.0, shortage=0.0,
        earliest_delivery_date="2026-10-15", latest_delivery_date="2026-10-15",
        reference_ids={"STK-004", "DLV-002"},
    ),
    _c(
        "zero_stock_with_delivery", "MAT-GASKET-04", 5, "pcs", "expected_delivery",
        on_hand=0.0, incoming_by_date=5.0, available_by_date=5.0, shortage=0.0,
        earliest_delivery_date="2026-10-01", latest_delivery_date="2026-10-01",
        reference_ids={"STK-005", "DLV-003"},
    ),
    _c(
        "zero_stock_delivery_after_date", "MAT-GASKET-04", 5, "pcs", "shortage",
        required_by="2026-09-30",
        on_hand=0.0, incoming_by_date=0.0, available_by_date=0.0, shortage=5.0,
        earliest_delivery_date=None, latest_delivery_date=None,
        reference_ids={"STK-005"}, forbidden_ids={"DLV-003"},
    ),
    _c(
        "zero_stock_without_delivery", "MAT-EMPTY-05", 1, "pcs", "shortage",
        on_hand=0.0, incoming_by_date=0.0, available_by_date=0.0, shortage=1.0,
        reference_ids={"STK-006"},
    ),
    _c(
        "converted_units_sufficient", "MAT-STEEL-07", 0.4, "t", "sufficient",
        on_hand=0.5, incoming_by_date=0.0, available_by_date=0.5, shortage=0.0,
        reference_ids={"STK-008"},
    ),
    _c(
        "converted_units_exact", "MAT-STEEL-07", 0.5, "t", "sufficient",
        on_hand=0.5, incoming_by_date=0.0, available_by_date=0.5, shortage=0.0,
        reference_ids={"STK-008"},
    ),
    _c(
        "converted_units_shortage", "MAT-STEEL-07", 0.51, "t", "shortage",
        on_hand=0.5, incoming_by_date=0.0, available_by_date=0.5, shortage=0.01,
        reference_ids={"STK-008"},
    ),
    _c("missing_material", "MAT-UNKNOWN", 1, "kg", "insufficient_data", reason="unknown_material"),
    _c("invalid_quantity", "MAT-PLATE-01", "abc", "kg", "insufficient_data", reason="invalid_quantity"),
    _c("invalid_date", "MAT-PLATE-01", 10, "kg", "insufficient_data", reason="invalid_date", required_by="2026-13-40"),
    _c("incompatible_units", "MAT-CABLE-06", 10, "pcs", "insufficient_data", reason="incompatible_units"),
    _c(
        "two_deliveries_before_date", "MAT-BOLT-08", 120, "pcs", "expected_delivery",
        on_hand=10.0, incoming_by_date=130.0, available_by_date=140.0, shortage=0.0,
        earliest_delivery_date="2026-09-14", latest_delivery_date="2026-10-01",
        reference_ids={"STK-009", "DLV-004", "DLV-005"},
    ),
    _c(
        "exact_fractional_on_hand", "MAT-CAT-0001", "1775.332", "m", "sufficient",
        on_hand=1775.332, incoming_by_date=0.0, available_by_date=1775.332, shortage=0.0,
        reference_ids={"STK-CAT-00001", "STK-CAT-00002", "STK-CAT-00003", "STK-CAT-00004"},
    ),
    _c(
        "incompatible_unit_without_stock", "MAT-NONE-09", 1, "banana", "insufficient_data",
        reason="incompatible_units",
    ),
    _c(
        "no_stock_rows_shortage", "MAT-NONE-09", 1, "pcs", "shortage",
        on_hand=0.0, incoming_by_date=0.0, available_by_date=0.0, shortage=1.0,
        earliest_delivery_date=None, latest_delivery_date=None, reference_ids=set(),
    ),
]


def case_by_id(case_id: str) -> dict[str, Any]:
    for case in CASES:
        if case["id"] == case_id:
            return case
    raise KeyError(case_id)


def assert_russian_answer(payload: dict[str, Any]) -> None:
    answer = payload.get("user_answer") or ""
    if not answer:
        raise AssertionError("user_answer is missing")
    if answer != format_user_answer(payload):
        raise AssertionError(f"user_answer mismatch: {answer}")
    leaked = [token for token in _ENGLISH_LEAKS if token in answer]
    if leaked:
        raise AssertionError(f"English fields in user answer: {leaked}")
    material = payload.get("material_id") or ""
    if material and material not in answer:
        raise AssertionError("answer does not name the material")


def assert_case_payload(payload: dict[str, Any], case: dict[str, Any]) -> None:
    assert payload["status"] == case["status"]
    assert payload["material_id"] == case["material_id"].strip()
    if case["reason"]:
        assert payload.get("reason") == case["reason"]
        assert payload["status"] not in COVERAGE_STATUSES
        assert payload["on_hand"] is None
        _assert_verdict(payload, case)
        return
    for key in (
        "on_hand",
        "incoming_by_date",
        "available_by_date",
        "shortage",
        "earliest_delivery_date",
        "latest_delivery_date",
    ):
        if key not in case:
            continue
        value = payload[key]
        expected = case[key]
        if isinstance(expected, float):
            assert math.isclose(value, expected, rel_tol=0, abs_tol=1e-9)
        else:
            assert value == expected
    ids = {item["id"] for item in payload["references"]}
    assert case.get("reference_ids", set()) <= ids
    assert ids.isdisjoint(case.get("forbidden_ids", set()))
    _assert_verdict(payload, case)


def _assert_verdict(payload: dict[str, Any], case: dict[str, Any]) -> None:
    assert_russian_answer(payload)
    answer = payload["user_answer"]
    assert _VERDICT[case["status"]] in answer
    if case["status"] in NON_COVERAGE_STATUSES:
        assert "есть в наличии" not in answer
        assert "будет обеспечен" not in answer
