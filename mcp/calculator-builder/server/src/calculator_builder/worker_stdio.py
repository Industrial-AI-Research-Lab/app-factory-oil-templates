import subprocess
from contextlib import asynccontextmanager

import anyio
from mcp.client.stdio import get_default_environment
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage

from .errors import BuildError

MAX_FRAME_BYTES = 4 * 1024 * 1024


async def read_frames(stream, max_bytes):
    buffer = bytearray()
    while True:
        try:
            chunk = await stream.receive(min(65536, max_bytes + 1 - len(buffer)))
        except anyio.EndOfStream:
            if buffer:
                raise BuildError("smoke", "Worker MCP frame is incomplete")
            return
        parts = chunk.split(b"\n")
        for index, part in enumerate(parts):
            if len(buffer) + len(part) > max_bytes:
                raise BuildError("smoke", "Worker MCP frame exceeds its byte limit")
            buffer.extend(part)
            if index < len(parts) - 1:
                yield bytes(buffer)
                buffer.clear()


@asynccontextmanager
async def stdio_client(server):
    process = await anyio.open_process(
        [server.command, *server.args],
        env={**get_default_environment(), **(server.env or {})},
        cwd=server.cwd,
        stderr=subprocess.DEVNULL,
    )
    incoming, read = anyio.create_memory_object_stream(0)
    write, outgoing = anyio.create_memory_object_stream(0)

    async def receive():
        async with incoming:
            async for frame in read_frames(process.stdout, MAX_FRAME_BYTES):
                await incoming.send(
                    SessionMessage(JSONRPCMessage.model_validate_json(frame))
                )

    async def send():
        async with outgoing:
            async for message in outgoing:
                encoded = message.message.model_dump_json(
                    by_alias=True, exclude_none=True
                )
                await process.stdin.send((encoded + "\n").encode("utf-8"))

    async with process, read, write, anyio.create_task_group() as group:
        group.start_soon(receive)
        group.start_soon(send)
        try:
            yield read, write
        finally:
            group.cancel_scope.cancel()
            with anyio.CancelScope(shield=True):
                await process.stdin.aclose()
                with anyio.move_on_after(2):
                    await process.wait()
                if process.returncode is None:
                    process.kill()
                    await process.wait()
