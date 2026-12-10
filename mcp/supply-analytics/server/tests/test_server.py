from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from cases import NON_COVERAGE_STATUSES
from supply_analytics_mcp.server import check_material_availability, mcp


def _tool(*args, **kwargs):
    return asyncio.run(check_material_availability(*args, **kwargs))


def _structured(result: object) -> dict[str, Any]:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if isinstance(result, dict):
        return result
    raise AssertionError(f"unexpected call_tool result: {type(result)!r}")


def _call_tool(**arguments: Any) -> dict[str, Any]:
    return _structured(
        asyncio.run(mcp.call_tool("check_material_availability", arguments))
    )


def test_server_tool_reads_env_path(monkeypatch, supply_db: Path):
    monkeypatch.setenv("SUPPLY_DB_PATH", str(supply_db))
    monkeypatch.delenv("SUPPLY_DB_URL", raising=False)
    payload = _tool("MAT-PLATE-01", 100, "kg", "2026-10-01")
    assert payload["status"] == "sufficient"
    assert payload["on_hand"] == 150.0


def test_server_missing_database_is_error_not_coverage(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("SUPPLY_DB_PATH", str(tmp_path / "missing.sqlite"))
    monkeypatch.delenv("SUPPLY_DB_URL", raising=False)
    payload = _tool("MAT-PLATE-01", 100, "kg", "2026-10-01")
    assert payload["status"] == "error"
    assert payload["reason"] == "database_error"
    assert payload["status"] in NON_COVERAGE_STATUSES
    assert payload["on_hand"] is None


def test_server_missing_env_is_error_not_coverage(monkeypatch):
    monkeypatch.delenv("SUPPLY_DB_PATH", raising=False)
    monkeypatch.delenv("SUPPLY_DB_URL", raising=False)
    payload = _tool("MAT-PLATE-01", 100, "kg", "2026-10-01")
    assert payload["status"] == "error"
    assert payload["reason"] == "database_error"
    assert payload["on_hand"] is None


def test_server_invalid_quantity_is_not_coverage(monkeypatch, supply_db: Path):
    monkeypatch.setenv("SUPPLY_DB_PATH", str(supply_db))
    payload = _tool("MAT-PLATE-01", 0, "kg", "2026-10-01")
    assert payload["status"] == "insufficient_data"
    assert payload["reason"] == "invalid_quantity"
    assert payload["on_hand"] is None


@pytest.mark.parametrize("quantity", [True, False, "abc"])
def test_boolean_and_text_quantity_are_invalid_through_mcp(
    monkeypatch, supply_db: Path, quantity
):
    monkeypatch.setenv("SUPPLY_DB_PATH", str(supply_db))
    monkeypatch.delenv("SUPPLY_DB_URL", raising=False)
    payload = _call_tool(
        material_id="MAT-PLATE-01",
        quantity=quantity,
        unit="kg",
        required_by="2026-10-01",
    )
    assert payload["status"] == "insufficient_data"
    assert payload["reason"] == "invalid_quantity"
    assert payload["on_hand"] is None
    assert "есть в наличии" not in payload["user_answer"]


def test_tool_schema_advertises_number_quantity_and_units():
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    tool = tools["check_material_availability"]
    quantity = tool.inputSchema["properties"]["quantity"]
    assert quantity["type"] == "number"
    assert quantity["exclusiveMinimum"] == 0
    description = tool.description or ""
    assert "YYYY-MM-DD" in description
    assert "kg, t, m or pcs" in description
    assert "user_answer" in description
