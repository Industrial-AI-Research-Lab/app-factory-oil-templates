import asyncio
import json
import os
import sys
import unittest
from builtins import ExceptionGroup
from unittest.mock import patch

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.types import JSONRPCMessage

from calculator_builder import worker_stdio
from calculator_builder.errors import BuildError


class ByteChunks:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    async def receive(self, max_bytes):
        if not self.chunks:
            raise anyio.EndOfStream
        chunk = self.chunks.pop(0)
        if len(chunk) > max_bytes:
            self.chunks.insert(0, chunk[max_bytes:])
        return chunk[:max_bytes]


class WorkerStdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_a_frame_by_bytes_before_json_decoding(self):
        limit = 128
        frame = json.dumps(
            {"jsonrpc": "2.0", "method": "notify", "params": {"text": "я" * 64}},
            ensure_ascii=False,
        ).encode()
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", f"import os; os.write(1, {frame + bytes([10])!r})"],
        )
        received = []
        failure = None
        with patch.object(worker_stdio, "MAX_FRAME_BYTES", limit):
            try:
                async with asyncio.timeout(5):
                    async with worker_stdio.stdio_client(params) as (read, write):
                        received.append(await read.receive())
            except Exception as exc:
                failure = exc
        self.assertEqual(received, [], "Oversized frame reached the MCP decoder")
        self.assert_frame_limit_error(failure)

    def assert_frame_limit_error(self, failure):
        self.assertIsInstance(failure, ExceptionGroup)
        self.assertIsNotNone(
            failure.subgroup(
                lambda exc: isinstance(exc, BuildError)
                and str(exc) == "Worker MCP frame exceeds its byte limit"
            )
        )

    async def test_accepts_complete_frames_at_the_byte_boundary(self):
        for data, expected in (
            (b"", []),
            (b"\n", [b""]),
            (b"1234567\n", [b"1234567"]),
            (b"12345678\n", [b"12345678"]),
            (b"one\ntwo\n", [b"one", b"two"]),
        ):
            with self.subTest(data=data):
                frames = [
                    frame
                    async for frame in worker_stdio.read_frames(
                        ByteChunks([data] if data else []), 8
                    )
                ]
                self.assertEqual(frames, expected)

    async def test_rejects_oversized_and_unterminated_frames(self):
        for data, message in (
            (b"123456789\n", "byte limit"),
            (b"123456789", "byte limit"),
            (b"123", "incomplete"),
        ):
            with self.subTest(data=data), self.assertRaisesRegex(BuildError, message):
                _ = [
                    frame
                    async for frame in worker_stdio.read_frames(ByteChunks([data]), 8)
                ]

    async def test_keeps_fragmented_utf8_and_multiple_notifications(self):
        frame = json.dumps(
            {"jsonrpc": "2.0", "method": "notify", "params": {"text": "я"}},
            ensure_ascii=False,
        ).encode()
        chunks = [bytes([value]) for value in (frame + b"\n") * 2]
        frames = [
            item
            async for item in worker_stdio.read_frames(ByteChunks(chunks), len(frame))
        ]
        self.assertEqual(len(frames), 2)
        self.assertEqual(
            [JSONRPCMessage.model_validate_json(item).root.params for item in frames],
            [{"text": "я"}] * 2,
        )

    async def test_bounds_tool_list_and_tool_call_responses(self):
        script = """import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if 'id' not in request:
        continue
    result = {'protocolVersion': '2025-06-18', 'capabilities': {}, 'serverInfo': {'name': 'fixture', 'version': '1'}}
    if request['method'] != 'initialize':
        result = {'padding': 'x' * 257}
    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)
"""
        params = StdioServerParameters(command=sys.executable, args=["-c", script])
        for method in ("list", "spec", "calculate"):
            failure = None
            with self.subTest(method=method), patch.object(
                worker_stdio, "MAX_FRAME_BYTES", 256
            ):
                try:
                    async with asyncio.timeout(5):
                        async with worker_stdio.stdio_client(params) as (read, write):
                            async with ClientSession(read, write) as session:
                                await session.initialize()
                                if method == "list":
                                    await session.list_tools()
                                else:
                                    await session.call_tool(
                                        (
                                            "get_calculator_spec"
                                            if method == "spec"
                                            else "calculate"
                                        ),
                                        {},
                                    )
                except Exception as exc:
                    failure = exc
                self.assert_frame_limit_error(failure)

    async def test_cancellation_closes_and_reaps_the_process(self):
        script = "import json, os, sys; print(json.dumps({'jsonrpc': '2.0', 'method': 'notify', 'params': {'pid': os.getpid()}}), flush=True); sys.stdin.read()"
        params = StdioServerParameters(command=sys.executable, args=["-c", script])
        started = asyncio.Future()

        async def wait_for_worker():
            async with worker_stdio.stdio_client(params) as (read, write):
                message = await read.receive()
                started.set_result(message.message.root.params["pid"])
                await read.receive()

        task = asyncio.create_task(wait_for_worker())
        pid = await asyncio.wait_for(started, 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 5)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
