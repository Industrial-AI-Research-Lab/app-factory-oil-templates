"""Make the service and the shared transport importable, so any single test file runs on its own."""

import json
import sys
from pathlib import Path



pytest_plugins = ("test_support.pytest_fixtures", "test_support.s3", "test_support.workers")

import pytest

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [
    str(ROOT / "server" / "src"),
    str(ROOT.parent / "shared_code"),
]


@pytest.fixture
def catalog_data():
    return json.loads(
        (ROOT / "tests" / "fixtures" / "normative_catalog.json").read_text(
            encoding="utf-8"
        )
    )


@pytest.fixture
def normative_catalog(catalog_data):
    from planning_adapter.normative_catalog import NormativeCatalog

    return NormativeCatalog.model_validate(catalog_data)
