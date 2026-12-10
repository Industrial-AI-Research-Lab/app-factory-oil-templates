from __future__ import annotations

import argparse
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parent
SCHEMA = ROOT / "schema.sql"
SEED = 20260925
CATALOG_MATERIALS = 4000
WAREHOUSE_COUNT = 48
ANCHOR = date(2026, 10, 1)
FAMILIES = (
    ("plate", "kg", "Steel plate"),
    ("pipe", "m", "Process pipe"),
    ("valve", "pcs", "Gate valve"),
    ("gasket", "pcs", "Flange gasket"),
    ("cable", "m", "Power cable"),
    ("bar", "kg", "Steel bar"),
    ("bolt", "pcs", "Hex bolt"),
    ("flange", "pcs", "Pipe flange"),
)

UNITS = (
    ("kg", "kilogram"),
    ("t", "tonne"),
    ("m", "metre"),
    ("pcs", "piece"),
)
CONVERSIONS = (
    ("kg", "kg", 1.0),
    ("t", "t", 1.0),
    ("m", "m", 1.0),
    ("pcs", "pcs", 1.0),
    ("kg", "t", 0.001),
    ("t", "kg", 1000.0),
)
CONTROL_MATERIALS = (
    ("MAT-PLATE-01", "Steel plate", "kg"),
    ("MAT-PIPE-02", "Process pipe", "m"),
    ("MAT-VALVE-03", "Gate valve", "pcs"),
    ("MAT-GASKET-04", "Flange gasket", "pcs"),
    ("MAT-EMPTY-05", "Spare coupling", "pcs"),
    ("MAT-CABLE-06", "Power cable", "m"),
    ("MAT-STEEL-07", "Steel bar", "kg"),
    ("MAT-BOLT-08", "Hex bolt", "pcs"),
    ("MAT-NONE-09", "Unstocked spare", "pcs"),
)
CONTROL_STOCK = (
    ("STK-001", "MAT-PLATE-01", "WH-NORTH", 100.0, "kg"),
    ("STK-002", "MAT-PLATE-01", "WH-SOUTH", 50.0, "kg"),
    ("STK-003", "MAT-PIPE-02", "WH-NORTH", 10.0, "m"),
    ("STK-004", "MAT-VALVE-03", "WH-SOUTH", 2.0, "pcs"),
    ("STK-005", "MAT-GASKET-04", "WH-NORTH", 0.0, "pcs"),
    ("STK-006", "MAT-EMPTY-05", "WH-NORTH", 0.0, "pcs"),
    ("STK-007", "MAT-CABLE-06", "WH-SOUTH", 100.0, "m"),
    ("STK-008", "MAT-STEEL-07", "WH-NORTH", 500.0, "kg"),
    ("STK-009", "MAT-BOLT-08", "WH-NORTH", 10.0, "pcs"),
)
CONTROL_DELIVERIES = (
    ("DLV-001", "MAT-PIPE-02", "WH-NORTH", 40.0, "m", "2026-09-20"),
    ("DLV-002", "MAT-VALVE-03", "WH-SOUTH", 20.0, "pcs", "2026-10-15"),
    ("DLV-003", "MAT-GASKET-04", "WH-NORTH", 5.0, "pcs", "2026-10-01"),
    ("DLV-004", "MAT-BOLT-08", "WH-NORTH", 100.0, "pcs", "2026-09-14"),
    ("DLV-005", "MAT-BOLT-08", "WH-SOUTH", 30.0, "pcs", "2026-10-01"),
)


def default_database() -> Path:
    return ROOT / "data" / "supply.sqlite"


def build(database: Path | None = None) -> Path:
    target = Path(database) if database else default_database()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    connection = sqlite3.connect(target)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA.read_text(encoding="utf-8"))
        _load(connection, Random(SEED))
        connection.commit()
    finally:
        connection.close()
    return target


def _load(connection: sqlite3.Connection, rng: Random) -> None:
    connection.executemany("INSERT INTO units (id, name) VALUES (?, ?)", UNITS)
    connection.executemany(
        "INSERT INTO unit_conversions (from_unit, to_unit, factor) VALUES (?, ?, ?)",
        CONVERSIONS,
    )
    warehouses = [("WH-NORTH", "North warehouse"), ("WH-SOUTH", "South warehouse")]
    warehouses.extend(
        (f"WH-{index:03d}", f"Site warehouse {index:03d}")
        for index in range(1, WAREHOUSE_COUNT + 1)
    )
    connection.executemany(
        "INSERT INTO warehouses (id, name) VALUES (?, ?)", warehouses
    )
    warehouse_ids = [row[0] for row in warehouses]
    connection.executemany(
        "INSERT INTO materials (id, name, base_unit) VALUES (?, ?, ?)",
        CONTROL_MATERIALS,
    )
    catalog = []
    for index in range(1, CATALOG_MATERIALS + 1):
        family, unit, title = FAMILIES[index % len(FAMILIES)]
        material_id = f"MAT-CAT-{index:04d}"
        catalog.append((material_id, f"{title} {index:04d}", unit, family))
    connection.executemany(
        "INSERT INTO materials (id, name, base_unit) VALUES (?, ?, ?)",
        [(row[0], row[1], row[2]) for row in catalog],
    )
    connection.executemany(
        "INSERT INTO stock (id, material_id, warehouse_id, quantity, unit) VALUES (?, ?, ?, ?, ?)",
        CONTROL_STOCK,
    )
    connection.executemany(
        """
        INSERT INTO expected_deliveries (
            id, material_id, warehouse_id, quantity, unit, expected_date
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        CONTROL_DELIVERIES,
    )
    stock_rows = []
    delivery_rows = []
    stock_index = 1
    delivery_index = 1
    for material_id, _name, unit, _family in catalog:
        chosen = rng.sample(warehouse_ids, k=rng.randint(2, 5))
        for warehouse_id in chosen:
            quantity = 0.0 if rng.random() < 0.08 else round(rng.uniform(1.0, 800.0), 3)
            stock_rows.append(
                (
                    f"STK-CAT-{stock_index:05d}",
                    material_id,
                    warehouse_id,
                    quantity,
                    unit,
                )
            )
            stock_index += 1
        if rng.random() < 0.55:
            for _ in range(rng.randint(1, 3)):
                offset = rng.randint(-40, 50)
                delivery_rows.append(
                    (
                        f"DLV-CAT-{delivery_index:05d}",
                        material_id,
                        rng.choice(chosen),
                        round(rng.uniform(5.0, 200.0), 3),
                        unit,
                        (ANCHOR + timedelta(days=offset)).isoformat(),
                    )
                )
                delivery_index += 1
    connection.executemany(
        "INSERT INTO stock (id, material_id, warehouse_id, quantity, unit) VALUES (?, ?, ?, ?, ?)",
        stock_rows,
    )
    connection.executemany(
        """
        INSERT INTO expected_deliveries (
            id, material_id, warehouse_id, quantity, unit, expected_date
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        delivery_rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    print(build(args.out))
