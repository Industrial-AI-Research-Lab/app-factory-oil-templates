from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ENDPOINT = os.environ.get("MCP_ENDPOINT", "http://127.0.0.1:18084/mcp")
EXPECTED_TOOLS = {
    "read_well_series",
    "read_events",
    "read_pad_topology",
    "detect_trend_change",
    "expected_liquid_rate",
    "decompose_shortfall",
}
CONNECT_ATTEMPTS = 20
CONNECT_SLEEP_SECONDS = 1


def _payload(result: object) -> dict:
    text = "\n".join(
        getattr(block, "text", str(block))
        for block in (getattr(result, "content", None) or [])
    ).strip()
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise SystemExit(f"tool result is not an object: {payload!r}")
    return payload


async def _run_once() -> None:
    async with AsyncExitStack() as stack:
        read, write, _ = await stack.enter_async_context(
            streamablehttp_client(ENDPOINT, timeout=30.0)
        )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        listed = await session.list_tools()
        names = {tool.name for tool in listed.tools}
        if names != EXPECTED_TOOLS:
            raise SystemExit(f"unexpected tools: {sorted(names)!r}")

        series = _payload(
            await session.call_tool(
                "read_well_series",
                {
                    "well_id": "124",
                    "start": "2026-03-29T00:00:00Z",
                    "end": "2026-03-29T02:00:00Z",
                    "step_hours": 3,
                },
            )
        )
        events = _payload(
            await session.call_tool(
                "read_events",
                {
                    "pad_id": "7",
                    "start": "2026-03-31T00:00:00Z",
                    "end": "2026-03-31T12:00:00Z",
                },
            )
        )
        topology = _payload(
            await session.call_tool("read_pad_topology", {"pad_id": "7"})
        )
        trend = _payload(
            await session.call_tool(
                "detect_trend_change",
                {
                    "well_id": "124",
                    "signal": "oil_rate",
                    "start": "2026-03-28T00:00:00Z",
                    "end": "2026-03-31T23:00:00Z",
                },
            )
        )
        expected = _payload(
            await session.call_tool(
                "expected_liquid_rate",
                {"well_id": "124", "ts": "2026-03-31T23:00:00Z"},
            )
        )
        shortfall = _payload(
            await session.call_tool(
                "decompose_shortfall",
                {
                    "pad_id": "7",
                    "start": "2026-03-31T00:00:00Z",
                    "end": "2026-03-31T23:00:00Z",
                },
            )
        )
        if series.get("status") != "ok" or len(series["data"]["rows"]) != 1:
            raise SystemExit(f"series unexpected: {series!r}")
        if events.get("status") != "ok" or len(events["data"]["events"]) != 2:
            raise SystemExit(f"events unexpected: {events!r}")
        if topology.get("status") != "ok" or len(topology["data"]["wells"]) != 8:
            raise SystemExit(f"topology unexpected: {topology!r}")
        trend_data = trend.get("data", {})
        if (
            trend_data.get("onset") != "2026-03-29T00:00:00Z"
            or trend_data.get("character") != "gradual"
            or trend_data.get("method", {}).get("name") != "piecewise_linear_decline_v1"
        ):
            raise SystemExit(f"trend unexpected: {trend!r}")
        expected_data = expected.get("data", {})
        if (
            abs(expected_data.get("expected_liquid_m3_h", 0) - 3.4) > 0.001
            or expected_data.get("method", {}).get("name")
            != "thirty_day_operating_regression_v1"
        ):
            raise SystemExit(f"expected rate unexpected: {expected!r}")
        by_well = {
            item["well_id"]: item
            for item in shortfall.get("data", {}).get("by_well", [])
        }
        if (
            len(by_well) != 8
            or by_well.get("126", {}).get("absolute_deviation_m3") != 32.6288
            or by_well.get("126", {}).get("relative_deviation") != 0.4999
        ):
            raise SystemExit(f"shortfall unexpected: {shortfall!r}")

    print("smoke_ok", " ".join(sorted(EXPECTED_TOOLS)))


async def _run() -> None:
    last_error: Exception | None = None
    for _ in range(CONNECT_ATTEMPTS):
        try:
            await _run_once()
            return
        except SystemExit:
            raise
        except Exception as exc:
            last_error = exc
            await asyncio.sleep(CONNECT_SLEEP_SECONDS)
    assert last_error is not None
    raise last_error


def main() -> None:
    try:
        asyncio.run(_run())
    except Exception as exc:
        print(f"smoke_failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
