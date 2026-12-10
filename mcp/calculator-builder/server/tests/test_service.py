import tempfile
import unittest
from pathlib import Path

from test_contract import package


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_publishes_verified_zip_and_reports_its_hash(self):
        try:
            from calculator_builder.service import Builder
        except ImportError:
            self.fail("Builder orchestration is not implemented")
        from calculator_builder.settings import Settings
        import hashlib
        import zipfile

        published = []

        async def verify(root, payload, **kwargs):
            return {
                "status": "passed",
                "methods": [{"name": "calculate", "status": "passed"}],
            }

        def publish(path, key):
            with zipfile.ZipFile(path) as archive:
                self.assertIn("verification.json", archive.namelist())
                self.assertIn("server.py", archive.namelist())
            published.append(path.read_bytes())
            return "https://storage.invalid/" + key

        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(work_dir=Path(directory))
            result = await Builder(settings, verifier=verify, publisher=publish).build(
                package()
            )
            self.assertEqual(result["status"], "ready")
            self.assertEqual(result["sha256"], hashlib.sha256(published[0]).hexdigest())
            self.assertEqual(result["size"], len(published[0]))
            self.assertEqual(list(Path(directory).iterdir()), [])

    async def test_failed_verification_never_publishes(self):
        from calculator_builder.service import Builder
        from calculator_builder.settings import Settings
        from calculator_builder.errors import BuildError

        async def verify(*args, **kwargs):
            raise BuildError("smoke", "bad example")

        def publish(*args):
            self.fail("Unverified package must not be published")

        with tempfile.TemporaryDirectory() as directory:
            builder = Builder(
                Settings(work_dir=Path(directory)), verifier=verify, publisher=publish
            )
            result = await builder.build(package())
            self.assertEqual(
                result, {"status": "error", "stage": "smoke", "message": "bad example"}
            )
            self.assertEqual(list(Path(directory).iterdir()), [])

    async def test_rejects_concurrent_build_without_overwriting_first_result(self):
        import asyncio
        from calculator_builder.service import Builder
        from calculator_builder.settings import Settings

        entered, release = asyncio.Event(), asyncio.Event()

        async def verify(*args, **kwargs):
            entered.set()
            await release.wait()
            return {"status": "passed", "methods": []}

        with tempfile.TemporaryDirectory() as directory:
            builder = Builder(
                Settings(work_dir=Path(directory)),
                verifier=verify,
                publisher=lambda *args: "https://store/result",
            )
            first = asyncio.create_task(builder.build(package()))
            await entered.wait()
            rejected = await builder.build(package())
            release.set()
            finished = await first
            self.assertEqual(rejected["stage"], "capacity")
            self.assertEqual(finished["status"], "ready")
