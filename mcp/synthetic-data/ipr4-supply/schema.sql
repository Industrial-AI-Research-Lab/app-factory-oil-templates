PRAGMA foreign_keys = ON;

CREATE TABLE units (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE unit_conversions (
    from_unit TEXT NOT NULL REFERENCES units (id),
    to_unit TEXT NOT NULL REFERENCES units (id),
    factor REAL NOT NULL CHECK (factor > 0),
    PRIMARY KEY (from_unit, to_unit)
);

CREATE TABLE materials (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_unit TEXT NOT NULL REFERENCES units (id)
);

CREATE TABLE warehouses (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE stock (
    id TEXT PRIMARY KEY,
    material_id TEXT NOT NULL REFERENCES materials (id),
    warehouse_id TEXT NOT NULL REFERENCES warehouses (id),
    quantity REAL NOT NULL CHECK (quantity >= 0),
    unit TEXT NOT NULL REFERENCES units (id)
);

CREATE TABLE expected_deliveries (
    id TEXT PRIMARY KEY,
    material_id TEXT NOT NULL REFERENCES materials (id),
    warehouse_id TEXT NOT NULL REFERENCES warehouses (id),
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit TEXT NOT NULL REFERENCES units (id),
    expected_date TEXT NOT NULL
);
