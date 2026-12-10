import argparse
import logging
import os
from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette.responses import PlainTextResponse

from .contract import Package
from .errors import MAX_DETAIL_CHARS
from .packaging import TEMPLATES
from .service import Builder
from .settings import Settings
from .worker_stdio import MAX_FRAME_BYTES


def create_server(settings=None):
    settings = settings or Settings.from_env()
    builder = Builder(settings)
    mcp = FastMCP(
        "calculator-builder", host="0.0.0.0", port=int(os.getenv("PORT", "8080"))
    )

    @mcp.custom_route("/ping", methods=["GET"])
    async def ping(request):
        return PlainTextResponse("ok")

    @mcp.tool()
    def get_builder_spec() -> dict:
        """Get the package schema and Python handler interface before writing calculator code."""
        return {
            "format_version": "1",
            "package_schema": Package.model_json_schema(),
            "handler": "def calculate(inputs: dict, context: dict) -> dict",
            "context": {
                "models_dir": "Absolute path to bundled model files; never fetch models at runtime"
            },
            "sources": "Map filenames to code strings, e.g. {'calculation.py': 'def calculate(inputs, context): ...'}. Use lowercase snake_case filenames ending in .py, without directories; server.py, runtime.py, source_names.py, Python standard-library and installed dependency module names are reserved (e.g. json.py, mcp.py, numpy.py). Syntax and builder names are checked first; names installed in the configured runtime image are checked before execution. Handler is calculation:calculate, without .py. Handlers are synchronous top-level functions; classes can be used internally.",
            "schemas": "JSON Schema 2020-12 objects only, including nested schemas. Reference and regex keywords ($ref, $dynamicRef, $recursiveRef, pattern, patternProperties) are forbidden in schema positions; property names and literal data may use these names. State units and assumptions in descriptions.",
            "call_example": {
                "name": "your_method",
                "arguments": {"inputs": {"value": 1}},
            },
            "dependencies": (TEMPLATES / "requirements.txt").read_text(),
            "limits": {
                "metadata_bytes": 1048576,
                "model_bytes": 104857600,
                "methods": 16,
                "sources": 16,
                "worker_frame_bytes": MAX_FRAME_BYTES,
            },
            "verification": "Every method is called with example inputs in a network-disabled CPU container. Package validation and independent output-schema validation each run in a trusted subprocess limited to 5 seconds wall time, 3 seconds CPU and 512 MiB address space. Worker stdout frames are bounded before JSON decoding; handler print output goes to stderr, which is discarded. "
            f"A rejected example or output-schema violation returns the method name and up to {MAX_DETAIL_CHARS} characters of the handler error or schema reason. Numerical accuracy is not certified.",
            "build_timeout_seconds": settings.build_timeout,
            "delivery": "A ready response includes a signed ZIP URL, size, sha256 and verification report. No automatic deployment.",
        }

    @mcp.tool()
    async def build_calculator(package: dict[str, Any]) -> dict:
        """Build and verify a calculator package. Model URLs must use an operator-allowed origin. Use an extended call timeout."""
        return await builder.build(package)

    return mcp


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--transport", choices=("stdio", "streamable-http"), default="streamable-http"
    )
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    create_server().run(transport=parser.parse_args().transport)


if __name__ == "__main__":
    main()
