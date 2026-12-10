#!/usr/bin/env python3

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import AsyncExitStack

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ENDPOINT = "http://127.0.0.1:18082/mcp"
_CONNECT_ATTEMPTS = 20
_CONNECT_SLEEP_S = 0.5


async def _run_once() -> None:
    async with AsyncExitStack() as stack:
        read, write, _ = await stack.enter_async_context(
            streamablehttp_client(ENDPOINT, timeout=30.0)
        )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        listed = await session.list_tools()
        names = {tool.name for tool in listed.tools}
        if names != {"check_material_availability"}:
            raise SystemExit(f"unexpected tools: {sorted(names)}")
        reply = await session.call_tool(
            "check_material_availability",
            {
                "material_id": "MAT-PLATE-01",
                "quantity": 100,
                "unit": "kg",
                "required_by": "2026-10-01",
            },
        )
        payload = json.loads(_tool_text(reply))
        if payload.get("status") != "sufficient":
            raise SystemExit(f"unexpected status: {payload!r}")
    print("smoke_ok streamable-http check_material_availability")


async def _run() -> None:
    last: BaseException | None = None
    for _ in range(_CONNECT_ATTEMPTS):
        try:
            await _run_once()
            return
        except SystemExit:
            raise
        except Exception as exc:
            last = exc
            await asyncio.sleep(_CONNECT_SLEEP_S)
    assert last is not None
    raise last


def _tool_text(result: object) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        parts.append(text if isinstance(text, str) else str(block))
    return "\n".join(parts).strip()


def main() -> None:
    try:
        asyncio.run(_run())
    except Exception as exc:
        print(f"smoke_failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
