import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import anyio

from calculator_builder.contract import Package
from calculator_builder.sandbox import verify_package
from calculator_builder.service import Builder
from calculator_builder.settings import Settings
from test_contract import package


class CancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_verification_finishes_both_cleanup_commands(self):
        completed = []
        with anyio.CancelScope() as request:

            async def cancel_during_name_check(*args):
                request.cancel()
                await anyio.sleep_forever()

            async def docker(*args, **kwargs):
                await anyio.lowlevel.checkpoint()
                completed.append(args)

            with tempfile.TemporaryDirectory() as directory, patch(
                "calculator_builder.sandbox.run_json_process", cancel_during_name_check
            ), patch("calculator_builder.sandbox.docker_command", docker):
                await verify_package(Path(directory), Package.model_validate(package()))

        self.assertEqual(
            [args[:-1] for args in completed], [("rm", "-f"), ("image", "rm", "-f")]
        )

    async def test_cancelled_build_keeps_archive_until_publisher_finishes(self):
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        with tempfile.TemporaryDirectory() as directory:

            async def verify(*args, **kwargs):
                return {"status": "passed", "methods": []}

            def publish(path, key):
                loop.call_soon_threadsafe(started.set)
                if not release.wait(10):
                    raise TimeoutError("publisher was not released")
                return path.as_uri()

            builder = Builder(Settings(work_dir=Path(directory)), verify, publish)
            request = anyio.CancelScope()

            async def build():
                with request:
                    await builder.build(package())

            task = asyncio.create_task(build())
            try:
                await asyncio.wait_for(started.wait(), 15)
                request.cancel()
                await anyio.wait_all_tasks_blocked()
                self.assertEqual(len(list(Path(directory).rglob("calculator.zip"))), 1)
            finally:
                release.set()
                await task
            self.assertTrue(request.cancelled_caught)
            self.assertEqual(list(Path(directory).iterdir()), [])
