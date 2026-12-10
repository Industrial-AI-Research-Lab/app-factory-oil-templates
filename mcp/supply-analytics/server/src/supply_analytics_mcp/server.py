from __future__ import annotations

import argparse
import os
from typing import Annotated, Any

import anyio
from mcp.server.fastmcp import FastMCP
from pydantic import WithJsonSchema

from supply_analytics_mcp.availability import (
    check_material_availability as evaluate_availability,
)
from supply_analytics_mcp.contract import result
from supply_analytics_mcp.db import DatabaseError, connect_readonly, resolve_database_path

PORT = int(os.environ.get("PORT", "8080"))

mcp = FastMCP(
    "ipr4-sql-supply-analytics",
    host="0.0.0.0",
    port=PORT,
)

Quantity = Annotated[
    Any,
    WithJsonSchema({"type": "number", "exclusiveMinimum": 0}),
]


def _check_material_availability(
    material_id: str,
    quantity: Any,
    unit: str,
    required_by: str,
) -> dict[str, Any]:
    try:
        path = resolve_database_path()
        connection = connect_readonly(path)
    except DatabaseError as exc:
        payload = result(
            "error",
            material_id=material_id,
            requested_quantity=None,
            requested_unit=unit,
            required_by=required_by,
            reason="database_error",
        )
        payload["detail"] = str(exc)
        return payload
    try:
        return evaluate_availability(
            connection, material_id, quantity, unit, required_by
        )
    finally:
        connection.close()


@mcp.tool()
async def check_material_availability(
    material_id: str,
    quantity: Quantity,  # not float: FastMCP would coerce JSON true to 1.0
    unit: str,
    required_by: str,
) -> dict[str, Any]:
    """Read-only. Stock in all warehouses plus deliveries dated on or before required_by (YYYY-MM-DD). unit: kg, t, m or pcs; only kg and t convert. Reply to the user with user_answer."""
    return await anyio.to_thread.run_sync(
        _check_material_availability,
        material_id,
        quantity,
        unit,
        required_by,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="supply_analytics_mcp")
    parser.add_argument(
        "--transport",
        default="streamable-http",
        choices=("streamable-http", "stdio"),
    )
    args = parser.parse_args(argv)
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
