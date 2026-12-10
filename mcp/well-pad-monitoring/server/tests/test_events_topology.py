from __future__ import annotations

from reader_fixtures import ReaderFixture


class EventsAndTopologyTests(ReaderFixture):
    def test_events_support_exactly_one_target(self) -> None:
        by_pad = self.readers.read_events(
            start="2026-03-30T00:00:00Z",
            end="2026-03-30T12:00:00Z",
            pad_id="7",
        )
        by_well = self.readers.read_events(
            start="2026-03-30T00:00:00Z",
            end="2026-03-30T12:00:00Z",
            well_id="127",
        )
        ambiguous = self.readers.read_events(
            start="2026-03-30T00:00:00Z",
            end="2026-03-30T12:00:00Z",
            well_id="127",
            pad_id="7",
        )
        missing = self.readers.read_events(
            start="2026-03-30T00:00:00Z",
            end="2026-03-30T12:00:00Z",
        )

        self.assertEqual(len(by_pad["data"]["events"]), 2)
        self.assertEqual(by_pad, by_well)
        self.assertEqual(ambiguous["reason"], "ambiguous_target")
        self.assertEqual(missing["reason"], "missing_target")

    def test_events_distinguish_unknown_target_from_no_rows(self) -> None:
        unknown = self.readers.read_events(
            start="2026-03-30T00:00:00Z",
            end="2026-03-30T12:00:00Z",
            well_id="999",
        )
        unknown_pad = self.readers.read_events(
            start="2026-03-30T00:00:00Z",
            end="2026-03-30T12:00:00Z",
            pad_id="9",
        )
        empty = self.readers.read_events(
            start="2026-03-29T00:00:00Z",
            end="2026-03-29T12:00:00Z",
            well_id="124",
        )

        self.assertEqual(unknown["reason"], "unknown_well")
        self.assertEqual(unknown_pad["reason"], "unknown_pad")
        self.assertEqual(empty["status"], "empty")
        self.assertEqual(empty["data"], {"events": []})

    def test_topology_returns_wells_in_identifier_order(self) -> None:
        result = self.readers.read_pad_topology("7")
        unknown = self.readers.read_pad_topology("9")

        self.assertEqual(result["status"], "ok")
        self.assertEqual(
            [row["well_id"] for row in result["data"]["wells"]], ["124", "127"]
        )
        self.assertEqual(result["data"]["wells"][0]["manifold_id"], "7-b")
        self.assertEqual(result["data"]["wells"][0]["esp_id"], "esp-124")
        self.assertEqual(unknown["reason"], "unknown_pad")
