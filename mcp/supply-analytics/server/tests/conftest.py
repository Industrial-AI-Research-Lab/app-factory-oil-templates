from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
DATA = Path(__file__).resolve().parents[3] / "synthetic-data" / "ipr4-supply"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(DATA))

from generate import build  # noqa: E402
from supply_analytics_mcp.db import connect_readonly  # noqa: E402


@pytest.fixture(scope="session")
def supply_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build(tmp_path_factory.mktemp("supply") / "supply.sqlite")


@pytest.fixture
def connection(supply_db: Path):
    db = connect_readonly(supply_db)
    try:
        yield db
    finally:
        db.close()
