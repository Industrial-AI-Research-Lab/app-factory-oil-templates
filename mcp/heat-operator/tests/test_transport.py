import sys
import unittest
from pathlib import Path

from heat_operator.control import CONTROL_PROFILE, CONTROL_TIME_S
from mcp.client.stdio import stdio_client

from mcp import ClientSession, StdioServerParameters


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovered_tool_checks_the_prediction_before_returning_it(self):
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "heat_operator.server", "--transport", "stdio"],
            cwd=Path(__file__).resolve().parents[1] / "server",
        )
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            self.assertEqual([tool.name for tool in tools], ["predict_temperature"])
            arguments = {"profile": list(CONTROL_PROFILE), "time_s": CONTROL_TIME_S}
            result = await client.call_tool(tools[0].name, arguments)
            self.assertFalse(result.isError, result.content)
            data = result.structuredContent
            self.assertEqual(data["control"]["status"], "passed")
            actual = data["temperatures_c"]
            self.assertEqual(len(actual), 17)
            self.assertEqual((actual[0], actual[-1]), (0, 0))
            error = max(abs(a - b / 2) for a, b in zip(actual, CONTROL_PROFILE))
            self.assertEqual(data["control"]["max_error_c"], error)
            self.assertLessEqual(error, 1)

            other = await client.call_tool(
                tools[0].name, {**arguments, "profile": [0] * 17}
            )
            self.assertEqual(other.structuredContent["temperatures_c"], [0] * 17)
            self.assertEqual(
                other.structuredContent["control"]["reason"], "control_input_mismatch"
            )

            for invalid in [
                {},
                {**arguments, "time_s": True},
                {**arguments, "time_s": "70.23"},
                {**arguments, "profile": str(list(CONTROL_PROFILE))},
                {**arguments, "profile": [None] * 17},
            ]:
                with self.subTest(invalid=invalid):
                    failure = await client.call_tool(tools[0].name, invalid)
                    self.assertTrue(failure.isError)
                    self.assertTrue(failure.content[0].text)
