import asyncio
import json
import sys
from pathlib import Path

from .contract import Asset, Method, Package
from .errors import BuildError, PackageValidationError

MAX_VALIDATION_BYTES = 2 * 1024 * 1024
VALIDATION_TIMEOUT = 5


async def run_json_process(command, payload, stage, timeout=VALIDATION_TIMEOUT):
    try:
        request = json.dumps(payload, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError) as exc:
        raise BuildError(stage, "Validation requires finite JSON data") from exc
    if len(request) > MAX_VALIDATION_BYTES:
        raise BuildError(stage, "Validation request exceeds 2 MiB")
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise BuildError(stage, "Cannot start validation process") from exc
    try:
        async with asyncio.timeout(timeout):
            process.stdin.write(request)
            await process.stdin.drain()
            process.stdin.close()
            response = bytearray()
            while chunk := await process.stdout.read(
                min(65536, MAX_VALIDATION_BYTES + 1 - len(response))
            ):
                response.extend(chunk)
                if len(response) > MAX_VALIDATION_BYTES:
                    raise BuildError(stage, "Validation response exceeds 2 MiB")
            await process.wait()
            if process.returncode:
                raise BuildError(
                    stage, "Validation process failed or exceeded its budget"
                )
            result = json.loads(response)
            if not isinstance(result, dict) or result.get("status") not in (
                "valid",
                "invalid",
            ):
                raise BuildError(stage, "Invalid validation response")
            return result
    except TimeoutError as exc:
        raise BuildError(stage, "Validation timed out") from exc
    except (ValueError, OSError) as exc:
        raise BuildError(stage, "Validation process failed") from exc
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await process.wait()


async def validate_package(payload, timeout=VALIDATION_TIMEOUT):
    result = await run_json_process(
        [sys.executable, "-I", str(Path(__file__).with_name("validation_worker.py"))],
        {"operation": "package", "payload": payload},
        "validate",
        timeout,
    )
    if result["status"] != "valid":
        raise PackageValidationError(result["errors"])
    data = result["package"]
    return Package.model_construct(
        **{
            **data,
            "methods": [Method.model_construct(**method) for method in data["methods"]],
            "assets": [Asset.model_construct(**asset) for asset in data["assets"]],
        }
    )


async def validate_output(method, value, timeout=VALIDATION_TIMEOUT):
    result = await run_json_process(
        [sys.executable, "-I", str(Path(__file__).with_name("validation_worker.py"))],
        {"operation": "output", "schema": method.output_schema, "value": value},
        "smoke",
        timeout,
    )
    if result["status"] != "valid":
        raise BuildError(
            "smoke",
            f"Method {method.name} violates its output schema: {result['error']}",
        )
