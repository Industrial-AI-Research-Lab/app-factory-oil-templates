import asyncio
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from test_contract import package


@unittest.skipUnless(
    os.getenv("RUN_DOCKER_TESTS") == "1", "requires Docker socket and runtime image"
)
class SandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_oversized_worker_frame_removes_container_and_image(self):
        from calculator_builder import worker_stdio
        from calculator_builder.contract import Package
        from calculator_builder.errors import BuildError
        from calculator_builder.packaging import write_package
        from calculator_builder.sandbox import verify_package

        identifier = uuid.uuid4()
        payload = Package.model_validate(package())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(payload, root)
            with patch.object(worker_stdio, "MAX_FRAME_BYTES", 256), patch(
                "calculator_builder.sandbox.uuid.uuid4", return_value=identifier
            ), self.assertRaises(BuildError) as caught:
                await verify_package(root, payload, timeout=30)
        self.assertEqual(caught.exception.stage, "smoke")
        for kind, name in (
            ("container", f"calculator-check-{identifier.hex}"),
            ("image", f"calculator-check:{identifier.hex}"),
        ):
            process = await asyncio.create_subprocess_exec(
                "docker",
                kind,
                "inspect",
                name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            self.assertEqual(await process.wait(), 1)

    async def test_worker_diagnostics_are_not_captured_on_disconnect(self):
        from calculator_builder.contract import Package
        from calculator_builder.errors import BuildError
        from calculator_builder.packaging import write_package
        from calculator_builder.sandbox import verify_package

        data = package()
        data["sources"]["calculation.py"] = (
            "import os\ndef calculate(inputs, context):\n"
            "    os.write(2, b'worker-private-diagnostic\\n')\n"
            "    os._exit(1)\n"
        )
        payload = Package.model_validate(data)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(payload, root)
            with self.assertRaises(BuildError) as caught:
                await verify_package(root, payload, timeout=30)
        self.assertEqual(str(caught.exception), "Calculator failed MCP verification")

    async def test_rejected_example_reports_handler_error(self):
        from calculator_builder.contract import Package
        from calculator_builder.errors import BuildError
        from calculator_builder.packaging import write_package
        from calculator_builder.sandbox import verify_package

        raising = package()
        raising["sources"]["calculation.py"] = (
            "import math\ndef calculate(inputs, context):\n"
            "    return {'pressure': math.sqrt(-1)}\n"
        )
        invalid_example = package()
        invalid_example["methods"][0]["example"] = {}
        for data, reason in (
            (raising, "math domain error"),
            (invalid_example, "'rho' is a required property"),
        ):
            with self.subTest(
                reason=reason
            ), tempfile.TemporaryDirectory() as directory:
                payload = Package.model_validate(data)
                root = Path(directory)
                write_package(payload, root)
                with self.assertRaises(BuildError) as caught:
                    await verify_package(root, payload, timeout=30)
                self.assertEqual(caught.exception.stage, "smoke")
                self.assertTrue(
                    str(caught.exception).startswith(
                        "Method calculate rejected its example: "
                    )
                )
                self.assertIn(reason, str(caught.exception))

    async def test_handler_stdout_does_not_break_stdio_verification(self):
        from calculator_builder.contract import Package
        from calculator_builder.packaging import write_package
        from calculator_builder.sandbox import verify_package

        data = package()
        data["sources"]["calculation.py"] = (
            "def calculate(inputs, context):\n"
            "    for step in range(2000):\n"
            "        print('debug step', step)\n"
            "    print('no newline at the end', end='')\n"
            "    return {'pressure': inputs['rho'] * 9.80665}\n"
        )
        payload = Package.model_validate(data)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(payload, root)
            report = await verify_package(root, payload, timeout=30)
        self.assertEqual(report["status"], "passed")

    async def test_checks_real_mcp_from_generated_container(self):
        try:
            from calculator_builder.sandbox import verify_package
        except ImportError:
            self.fail("Docker verification is not implemented")
        from calculator_builder.contract import Package
        from calculator_builder.packaging import write_package

        payload = Package.model_validate(package())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(payload, root)
            report = await verify_package(root, payload, timeout=30)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(
                report["methods"], [{"name": "calculate", "status": "passed"}]
            )

    async def test_timeout_removes_worker_and_wrong_outputs_do_not_pass(self):
        from calculator_builder.sandbox import verify_package
        from calculator_builder.contract import Package
        from calculator_builder.errors import BuildError
        from calculator_builder.packaging import write_package

        for source in (
            "def calculate(inputs, context):\n    return {'wrong': 1}\n",
            "def calculate(inputs, context):\n    while True:\n        pass\n",
        ):
            with self.subTest(
                source=source
            ), tempfile.TemporaryDirectory() as directory:
                data = package()
                data["sources"]["calculation.py"] = source
                payload = Package.model_validate(data)
                root = Path(directory)
                write_package(payload, root)
                with self.assertRaises(BuildError):
                    await verify_package(root, payload, timeout=4)
