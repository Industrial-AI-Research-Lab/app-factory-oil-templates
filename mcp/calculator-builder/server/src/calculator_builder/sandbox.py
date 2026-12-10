import asyncio
import json
import logging
import os
import re
import tempfile
import uuid
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters

from .errors import MAX_DETAIL_CHARS, BuildError
from .validation import run_json_process, validate_output
from .worker_stdio import stdio_client

logger = logging.getLogger(__name__)


def tool_error(response):
    texts = (item.text for item in response.content if item.type == "text")
    return " ".join(texts)[:MAX_DETAIL_CHARS]


async def docker_command(*arguments, timeout=120, stdin=None):
    with tempfile.TemporaryFile() as log:
        process = await asyncio.create_subprocess_exec(
            "docker",
            *arguments,
            stdin=asyncio.subprocess.PIPE if stdin else None,
            stdout=log,
            stderr=log,
        )
        try:
            async with asyncio.timeout(timeout):
                await process.communicate(stdin)
        except BaseException:
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise
        if process.returncode:
            raise BuildError(
                "sandbox",
                "Docker command failed; check the configured runtime image and daemon",
            )


async def verify_package(
    root: Path, package, timeout=60, runtime_image="calculator-runtime:1"
):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@-]{0,200}", runtime_image):
        raise BuildError("sandbox", "Invalid runtime image")
    identifier = uuid.uuid4().hex
    image_name = f"calculator-check:{identifier}"
    container_name = f"calculator-check-{identifier}"
    dockerfile = f"FROM {runtime_image}\nCOPY . /app/\n"
    report = {"status": "passed", "methods": []}
    try:
        names = await run_json_process(
            [
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "-i",
                "--name",
                container_name,
                "--network",
                "none",
                "--read-only",
                "--user",
                "65534:65534",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--pids-limit",
                "32",
                "--memory",
                "256m",
                "--cpus",
                "1",
                "--log-driver",
                "none",
                "--entrypoint",
                "python",
                runtime_image,
                "-I",
                "-c",
                Path(__file__).with_name("source_names.py").read_text(),
            ],
            list(package.sources),
            "validate",
            min(timeout, 5),
        )
        if names["status"] != "valid":
            raise BuildError(
                "validate",
                f"Source filenames {', '.join(names['conflicts'])} are reserved",
            )
        await docker_command(
            "build",
            "--network",
            "none",
            "--pull=false",
            "-q",
            "-t",
            image_name,
            "-f",
            "-",
            str(root),
            stdin=dockerfile.encode(),
        )
        parameters = StdioServerParameters(
            command="docker",
            env={
                key: os.environ[key]
                for key in (
                    "DOCKER_HOST",
                    "DOCKER_CONTEXT",
                    "DOCKER_CONFIG",
                    "DOCKER_TLS",
                    "DOCKER_TLS_VERIFY",
                    "DOCKER_CERT_PATH",
                    "DOCKER_API_VERSION",
                    "DOCKER_DEFAULT_PLATFORM",
                    "SSH_AUTH_SOCK",
                    "XDG_RUNTIME_DIR",
                )
                if key in os.environ
            },
            args=[
                "run",
                "--rm",
                "--pull=never",
                "-i",
                "--name",
                container_name,
                "--network",
                "none",
                "--read-only",
                "--user",
                "65534:65534",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--pids-limit",
                "128",
                "--memory",
                "2g",
                "--cpus",
                "2",
                "--log-driver",
                "none",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,size=64m",
                image_name,
                "--transport",
                "stdio",
            ],
        )
        async with asyncio.timeout(timeout):
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    expected = {method.name for method in package.methods} | {
                        "get_calculator_spec"
                    }
                    if {tool.name for tool in listed.tools} != expected:
                        raise BuildError(
                            "smoke",
                            "Generated MCP tool list does not match specification",
                        )
                    spec = await session.call_tool("get_calculator_spec", {})
                    if spec.isError:
                        raise BuildError(
                            "smoke",
                            "Generated MCP specification is unavailable: "
                            + tool_error(spec),
                        )
                    for method in package.methods:
                        response = await session.call_tool(
                            method.name, {"inputs": method.example}
                        )
                        if response.isError:
                            raise BuildError(
                                "smoke",
                                f"Method {method.name} rejected its example: "
                                + tool_error(response),
                            )
                        texts = [
                            item.text
                            for item in response.content
                            if item.type == "text"
                        ]
                        if len(texts) != 1 or len(texts[0]) > 1024 * 1024:
                            raise BuildError(
                                "smoke",
                                f"Method {method.name} returned invalid or oversized JSON",
                            )
                        value = json.loads(texts[0])
                        json.dumps(value, allow_nan=False)
                        await validate_output(method, value)
                        report["methods"].append(
                            {"name": method.name, "status": "passed"}
                        )
        return report
    except TimeoutError as exc:
        raise BuildError("smoke", "Calculator verification timed out") from exc
    except BuildError:
        raise
    except ExceptionGroup as group:
        failure = group.subgroup(BuildError)
        if failure is None:
            raise BuildError("smoke", "Calculator failed MCP verification") from group
        while isinstance(failure, ExceptionGroup):
            failure = failure.exceptions[0]
        raise failure from group
    except Exception as exc:
        raise BuildError("smoke", "Calculator failed MCP verification") from exc
    finally:
        with anyio.CancelScope(shield=True):
            for arguments in (
                ("rm", "-f", container_name),
                ("image", "rm", "-f", image_name),
            ):
                try:
                    await docker_command(*arguments, timeout=20)
                except (BuildError, TimeoutError):
                    logger.warning(
                        "[CALCULATOR_SANDBOX] worker=%s operation=%s cleanup=failed",
                        container_name,
                        arguments[0],
                    )
