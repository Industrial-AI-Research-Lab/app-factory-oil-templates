from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from well_pad_monitoring_mcp import server  # noqa: E402


class ServerTests(unittest.TestCase):
    def test_packaged_data_serves_read_and_calculation_tools(self) -> None:
        series = asyncio.run(
            server.read_well_series(
                "124",
                "2026-03-29T00:00:00Z",
                "2026-03-29T00:00:00Z",
            )
        )
        events = asyncio.run(
            server.read_events(
                "2026-03-31T00:00:00Z",
                "2026-03-31T12:00:00Z",
                pad_id="7",
            )
        )
        topology = asyncio.run(server.read_pad_topology("7"))
        trend = asyncio.run(
            server.detect_trend_change(
                "124",
                "oil_rate",
                "2026-03-28T00:00:00Z",
                "2026-03-31T23:00:00Z",
            )
        )
        expected = asyncio.run(
            server.expected_liquid_rate("2026-03-31T23:00:00Z", well_id="124")
        )
        expected_pad = asyncio.run(
            server.expected_liquid_rate("2026-03-31T23:00:00Z", pad_id="7")
        )
        shortfall = asyncio.run(
            server.decompose_shortfall(
                "2026-03-29T00:00:00Z",
                "2026-03-31T23:00:00Z",
                well_id="124",
            )
        )

        self.assertEqual(series["status"], "ok")
        self.assertEqual(series["format"], "well-pad")
        self.assertEqual(series["source"], "pad-7-prototype")
        self.assertEqual(series["data"]["rows"][0]["oil_rate_m3_h"], 2.6648)
        self.assertEqual(events["status"], "ok")
        self.assertEqual(len(events["data"]["events"]), 2)
        self.assertEqual(topology["status"], "ok")
        self.assertEqual(len(topology["data"]["wells"]), 8)
        self.assertEqual(trend["data"]["character"], "gradual")
        self.assertAlmostEqual(expected["data"]["expected_liquid_m3_h"], 3.4, places=3)
        self.assertEqual(expected_pad["data"]["included_wells"], 8)
        self.assertAlmostEqual(shortfall["data"]["oil_shortfall_m3"], 40.4696, places=1)

    def test_packaged_three_day_window_has_twelve_six_hour_buckets(self) -> None:
        result = asyncio.run(
            server.read_well_series(
                "124",
                "2026-03-29T00:00:00Z",
                "2026-03-31T23:00:00Z",
                step_hours=6,
            )
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["data"]["rows"]), 12)
        self.assertTrue(all(row["total_hours"] == 6 for row in result["data"]["rows"]))

    def test_server_exposes_six_read_only_tools(self) -> None:
        expected = {
            "read_well_series",
            "read_events",
            "read_pad_topology",
            "detect_trend_change",
            "expected_liquid_rate",
            "decompose_shortfall",
        }
        for name in expected:
            self.assertTrue(callable(getattr(server, name)))
        self.assertEqual([name for name in dir(server) if "write" in name.lower()], [])

    def test_pad_tool_descriptions_require_the_prototype_identifier(self) -> None:
        for name in (
            "read_events",
            "read_pad_topology",
            "expected_liquid_rate",
            "decompose_shortfall",
        ):
            self.assertIn("pad_id", getattr(server, name).__doc__)
            self.assertIn('"7"', getattr(server, name).__doc__)


if __name__ == "__main__":
    unittest.main()
