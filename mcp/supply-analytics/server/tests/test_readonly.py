from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from supply_analytics_mcp.db import connect_readonly


def _gold(path: Path) -> tuple[int, float]:
    connection = sqlite3.connect(path)
    try:
        count = connection.execute("SELECT COUNT(*) FROM stock").fetchone()[0]
        plate = connection.execute(
            "SELECT SUM(quantity) FROM stock WHERE material_id = ?",
            ("MAT-PLATE-01",),
        ).fetchone()[0]
    finally:
        connection.close()
    return count, plate


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO stock VALUES ('STK-X', 'MAT-PLATE-01', 'WH-NORTH', 9, 'kg')",
        "UPDATE stock SET quantity = 0 WHERE material_id = 'MAT-PLATE-01'",
        "DELETE FROM stock WHERE material_id = 'MAT-PLATE-01'",
        "DROP TABLE stock",
    ],
)
def test_rejects_write_and_keeps_control_rows(supply_db: Path, sql: str):
    before_count, before_plate = _gold(supply_db)
    readonly = connect_readonly(supply_db)
    with pytest.raises(sqlite3.Error):
        readonly.execute(sql)
    readonly.close()
    after_count, after_plate = _gold(supply_db)
    assert after_count == before_count
    assert after_plate == before_plate == 150.0
