import json
import os
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_exposes_builder_contract_and_rejects_empty_package(self):
        import importlib.util

        self.assertIsNotNone(
            importlib.util.find_spec("calculator_builder.server"),
            "Builder MCP is missing",
        )
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "calculator_builder.server", "--transport", "stdio"],
            env={"PYTHONPATH": os.getenv("PYTHONPATH", "")},
        )
        with tempfile.TemporaryFile(mode="w+") as log:
            async with stdio_client(params, errlog=log) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self.assertEqual(
                        {tool.name for tool in (await session.list_tools()).tools},
                        {"get_builder_spec", "build_calculator"},
                    )
                    spec = await session.call_tool("get_builder_spec", {})
                    self.assertIn("package_schema", json.loads(spec.content[0].text))
                    rejected = await session.call_tool(
                        "build_calculator", {"package": {}}
                    )
                    self.assertEqual(
                        json.loads(rejected.content[0].text)["stage"], "validate"
                    )
