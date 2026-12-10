"""The discovery smoke script must expect exactly the tools the server registers.

A script that expects a stale tool set would fail a correct deployment, or pass a wrong one, so the expected set must
match the registered tools exactly.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

import planning_mcp.server as srv  # noqa: E402


def _smoke_module():
    spec = importlib.util.spec_from_file_location("planning_smoke", ROOT / "scripts" / "smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_smoke_expects_exactly_the_registered_tools() -> None:
    registered = {tool.name for tool in asyncio.run(srv.mcp.list_tools())}
    assert _smoke_module().EXPECTED_TOOLS == registered
