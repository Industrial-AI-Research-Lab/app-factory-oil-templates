from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Annotated, Any

import anyio
from mcp.server.fastmcp import FastMCP
from pydantic import WithJsonSchema
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from well_pad_monitoring_mcp.calculations import WellPadCalculations
from well_pad_monitoring_mcp.dataset import WellPadDataset
from well_pad_monitoring_mcp.readers import WellPadReaders

PORT = int(os.environ.get("FASTMCP_PORT") or os.environ.get("PORT", "8080"))
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "pad-7"
DATA_DIR = Path(os.environ.get("WELL_PAD_DATA_DIR", DEFAULT_DATA_DIR))

mcp = FastMCP("well-pad-monitoring", host="0.0.0.0", port=PORT)
dataset = WellPadDataset.from_directory(DATA_DIR)
readers = WellPadReaders(dataset)
calculations = WellPadCalculations(dataset)
StepHours = Annotated[
    Any,
    WithJsonSchema({"type": "integer", "enum": [1, 3, 6, 12, 24], "default": 1}),
]


@mcp.custom_route("/ping", methods=["GET"])
async def ping(_request: Request) -> PlainTextResponse:
    """AppFactory probes this route before connecting to the MCP endpoint."""
    return PlainTextResponse("ok")


@mcp.tool()
async def read_well_series(
    well_id: str,
    start: str,
    end: str,
    step_hours: StepHours = 1,
) -> dict[str, Any]:
    """Read hourly or aggregated measurements for one well. Read-only."""
    return await anyio.to_thread.run_sync(
        lambda: readers.read_well_series(well_id, start, end, step_hours)
    )


@mcp.tool()
async def read_events(
    start: str,
    end: str,
    well_id: str | None = None,
    pad_id: str | None = None,
) -> dict[str, Any]:
    """Read events for exactly one target; prototype pad target is pad_id="7"."""
    return await anyio.to_thread.run_sync(
        lambda: readers.read_events(start, end, well_id=well_id, pad_id=pad_id)
    )


@mcp.tool()
async def read_pad_topology(pad_id: str) -> dict[str, Any]:
    """Read wells, manifolds and ESPs; prototype pad_id must be exactly "7"."""
    return await anyio.to_thread.run_sync(lambda: readers.read_pad_topology(pad_id))


@mcp.tool()
async def detect_trend_change(
    well_id: str,
    signal: str,
    start: str,
    end: str,
) -> dict[str, Any]:
    """Detect a sustained decline; signal must be exactly ``oil_rate``."""
    return await anyio.to_thread.run_sync(
        lambda: calculations.detect_trend_change(well_id, signal, start, end)
    )


@mcp.tool()
async def expected_liquid_rate(
    ts: str,
    well_id: str | None = None,
    pad_id: str | None = None,
) -> dict[str, Any]:
    """Compare measured and 30-day expected rate for one well or pad_id="7"."""
    return await anyio.to_thread.run_sync(
        lambda: calculations.expected_liquid_rate(ts, well_id=well_id, pad_id=pad_id)
    )


@mcp.tool()
async def decompose_shortfall(
    start: str,
    end: str,
    well_id: str | None = None,
    pad_id: str | None = None,
) -> dict[str, Any]:
    """Split oil shortfall; for a pad target, pad_id must be exactly "7"."""
    return await anyio.to_thread.run_sync(
        lambda: calculations.decompose_shortfall(
            start, end, well_id=well_id, pad_id=pad_id
        )
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="well_pad_monitoring_mcp")
    parser.add_argument(
        "--transport",
        default="streamable-http",
        choices=("streamable-http", "stdio"),
        help="MCP transport",
    )
    args = parser.parse_args(argv)
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
