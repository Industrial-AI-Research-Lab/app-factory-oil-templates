from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from well_pad_monitoring_mcp.calculations import WellPadCalculations  # noqa: E402
from well_pad_monitoring_mcp.dataset import WellPadDataset  # noqa: E402

DATA_DIR = ROOT / "data" / "pad-7"
AS_OF = "2026-03-31T23:00:00Z"
TREND_START = "2026-03-28T00:00:00Z"
THREE_DAY_START = "2026-03-29T00:00:00Z"
DATASET_START = "2026-01-01T00:00:00Z"


class CalculationTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dataset = WellPadDataset.from_directory(DATA_DIR)
        cls.calculations = WellPadCalculations(cls.dataset)
