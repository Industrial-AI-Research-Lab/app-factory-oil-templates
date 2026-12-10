import argparse
import asyncio

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, ToolAnnotations

from .control import verify
from .model import MAX_TIME_S, HeatOperator
from .profiles import GRID_SIZE


async def serve():
    model = HeatOperator()
    server = Server("heat-operator")
    tool = Tool(
        name="predict_temperature",
        description="Predict 17 temperatures in °C for a 10 cm rod with zero-temperature ends. "
        "Supply a mixture of the first two sine modes at equally spaced points. "
        "The control verdict checks the 100 °C first-mode case at 70.23 seconds.",
        inputSchema={
            "type": "object",
            "properties": {
                "profile": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": GRID_SIZE,
                    "maxItems": GRID_SIZE,
                },
                "time_s": {"type": "number", "minimum": 0, "maximum": MAX_TIME_S},
            },
            "required": ["profile", "time_s"],
            "additionalProperties": False,
        },
        annotations=ToolAnnotations(
            readOnlyHint=True, idempotentHint=True, openWorldHint=False
        ),
    )

    @server.list_tools()
    async def list_tools():
        return [tool]

    @server.call_tool()
    async def call_tool(name, arguments):
        if name != tool.name:
            raise ValueError(f"unknown tool: {name}")
        temperatures = model.predict(**arguments)
        return {
            "temperatures_c": temperatures,
            "control": verify(arguments["profile"], arguments["time_s"], temperatures),
        }

    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", choices=["stdio"], default="stdio")
    parser.parse_args()
    asyncio.run(serve())
