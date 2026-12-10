from __future__ import annotations

import math

import pytest

from cases import CASES, assert_case_payload
from supply_analytics_mcp.availability import check_material_availability


def _check(connection, material_id, quantity, unit, required_by="2026-10-01"):
    return check_material_availability(
        connection, material_id, quantity, unit, required_by
    )


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_control_cases_match_gold(connection, case):
    payload = _check(
        connection,
        case["material_id"],
        case["quantity"],
        case["unit"],
        case["required_by"],
    )
    assert_case_payload(payload, case)


@pytest.mark.parametrize(
    "quantity",
    [
        0,
        -4,
        0.0,
        -0.1,
        "abc",
        "",
        " ",
        "0",
        "-4",
        None,
        True,
        False,
        math.inf,
        math.nan,
        "1" * 400,
        10**400,
    ],
)
def test_rejects_invalid_quantity_without_coverage(connection, quantity):
    payload = _check(connection, "MAT-PLATE-01", quantity, "kg")
    assert payload["status"] == "insufficient_data"
    assert payload["reason"] == "invalid_quantity"
    assert payload["status"] not in {"sufficient", "expected_delivery", "shortage"}
    assert payload["on_hand"] is None
    assert payload["requested_quantity"] is None
    assert payload["references"] == []
    assert "inf" not in payload["user_answer"].lower()
    assert "дефицит" not in payload["user_answer"]


@pytest.mark.parametrize("required_by", ["", "2026/10/01", "10-01-2026", "2026-13-40", "soon"])
def test_rejects_invalid_date_without_coverage(connection, required_by):
    payload = _check(connection, "MAT-PLATE-01", 10, "kg", required_by)
    assert payload["status"] == "insufficient_data"
    assert payload["reason"] == "invalid_date"
    assert payload["status"] not in {"sufficient", "expected_delivery", "shortage"}
    assert payload["on_hand"] is None


def test_rejects_unknown_and_empty_unit_without_coverage(connection):
    for unit in ("", "box"):
        payload = _check(connection, "MAT-PLATE-01", 10, unit)
        assert payload["status"] == "insufficient_data"
        assert payload["reason"] == "incompatible_units"
        assert payload["on_hand"] is None


@pytest.mark.parametrize("unit", ["banana", "kg"])
def test_incompatible_unit_without_stock_rows_is_not_shortage(connection, unit):
    payload = _check(connection, "MAT-NONE-09", 1, unit)
    assert payload["status"] == "insufficient_data"
    assert payload["reason"] == "incompatible_units"
    assert payload["on_hand"] is None
    assert payload["references"] == []
    assert "дефицит" not in payload["user_answer"]
    assert "есть в наличии" not in payload["user_answer"]


def test_trims_material_id(connection):
    payload = _check(connection, "  MAT-PLATE-01  ", 100, "kg")
    assert payload["status"] == "sufficient"
    assert payload["material_id"] == "MAT-PLATE-01"


def test_catalog_material_is_known(connection):
    payload = _check(connection, "MAT-CAT-0001", 0.001, "m")
    assert payload.get("reason") != "unknown_material"
    assert payload["status"] != "error"


@pytest.mark.parametrize("quantity", [1775.332, "1775.332"])
def test_exact_fractional_on_hand_is_sufficient_not_zero_shortage(
    connection, quantity
):
    payload = _check(connection, "MAT-CAT-0001", quantity, "m")
    assert payload["status"] == "sufficient"
    assert payload["shortage"] == 0.0
    assert "дефицит" not in payload["user_answer"]
    assert "есть в наличии" in payload["user_answer"]
