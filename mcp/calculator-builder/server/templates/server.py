import argparse
import io
import os
import sys
from pathlib import Path
from typing import Annotated, Any

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.stdio import stdio_server
from pydantic import WithJsonSchema
from starlette.responses import PlainTextResponse

from runtime import Calculator


def create_server(root):
    calculator = Calculator(root)
    mcp = FastMCP(
        calculator.specification["id"],
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8080")),
    )

    @mcp.custom_route("/ping", methods=["GET"])
    async def ping(request):
        return PlainTextResponse("ok")

    @mcp.tool()
    def get_calculator_spec() -> dict:
        """Read methods, units, assumptions and model checksums before calculating."""
        return calculator.specification

    def register(method):
        async def invoke(inputs):
            return await anyio.to_thread.run_sync(
                calculator.calculate, method["name"], inputs
            )

        invoke.__annotations__ = {
            "inputs": Annotated[Any, WithJsonSchema(method["input_schema"])],
            "return": dict,
        }
        mcp.add_tool(invoke, name=method["name"], description=method["description"])

    for method in calculator.methods.values():
        register(method)
    return mcp


def run_stdio(mcp):
    # FastMCP's stdio runner writes frames to fd 1, where handler prints also land.
    protocol = io.TextIOWrapper(os.fdopen(os.dup(1), "wb"), encoding="utf-8")
    sys.stdout.flush()
    os.dup2(2, 1)

    async def serve():
        async with stdio_server(stdout=anyio.wrap_file(protocol)) as (read, write):
            server = mcp._mcp_server
            await server.run(read, write, server.create_initialization_options())

    anyio.run(serve)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--transport", choices=("stdio", "streamable-http"), default="streamable-http"
    )
    transport = parser.parse_args().transport
    mcp = create_server(Path(__file__).parent)
    if transport == "stdio":
        run_stdio(mcp)
    else:
        mcp.run(transport=transport)
