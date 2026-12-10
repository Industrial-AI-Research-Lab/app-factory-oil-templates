from __future__ import annotations

import sqlite3
from pathlib import Path

from cases import assert_russian_answer, case_by_id
from supply_analytics_mcp.availability import check_material_availability
from supply_analytics_mcp.db import connect_readonly


def test_user_answer_is_russian_reply_to_the_question(connection):
    case = case_by_id("sufficient_stock")
    payload = check_material_availability(
        connection,
        case["material_id"],
        case["quantity"],
        case["unit"],
        case["required_by"],
    )
    assert_russian_answer(payload)
    assert payload["user_answer"].startswith(
        "К дате 2026-10-01 материал MAT-PLATE-01 есть в наличии:"
    )
    assert "на остатке 150 kg при потребности 100 kg" in payload["user_answer"]
    assert "Основание: остаток STK-001, остаток STK-002" in payload["user_answer"]


def test_two_deliveries_do_not_date_the_sum_to_the_first(connection):
    case = case_by_id("two_deliveries_before_date")
    payload = check_material_availability(
        connection,
        case["material_id"],
        case["quantity"],
        case["unit"],
        case["required_by"],
    )
    assert_russian_answer(payload)
    answer = payload["user_answer"]
    assert payload["earliest_delivery_date"] == "2026-09-14"
    assert payload["latest_delivery_date"] == "2026-10-01"
    assert "ожидается 130 pcs, первая поставка 2026-09-14, последняя 2026-10-01" in answer
    assert "не позже 2026-09-14" not in answer
    assert "Основание: остаток STK-009, поставка DLV-004, поставка DLV-005" in answer


def test_exact_fractional_on_hand_does_not_say_zero_shortage(connection):
    case = case_by_id("exact_fractional_on_hand")
    payload = check_material_availability(
        connection,
        case["material_id"],
        case["quantity"],
        case["unit"],
        case["required_by"],
    )
    assert_russian_answer(payload)
    assert payload["status"] == "sufficient"
    assert "дефицит" not in payload["user_answer"]
    assert "на остатке 1775,332 m при потребности 1775,332 m" in payload["user_answer"]


def test_database_error_answer_does_not_claim_coverage(tmp_path: Path):
    empty = tmp_path / "empty.sqlite"
    sqlite3.connect(empty).close()
    connection = connect_readonly(empty)
    try:
        payload = check_material_availability(
            connection, "MAT-PLATE-01", 1, "kg", "2026-10-01"
        )
    finally:
        connection.close()
    assert payload["status"] == "error"
    assert payload["reason"] == "database_error"
    assert_russian_answer(payload)
    assert payload["user_answer"] == (
        "Нельзя подтвердить наличие материала MAT-PLATE-01 к дате 2026-10-01: "
        "источник данных недоступен."
    )
