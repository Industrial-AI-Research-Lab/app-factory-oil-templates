import asyncio
import sys
import unittest
from unittest.mock import patch

from calculator_builder.errors import BuildError
from test_contract import package


class ValidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_package_shapes_do_not_reconstruct_models(self):
        from calculator_builder.validation import validate_package

        for value in (None, {}, [], "", 0, {**package(), "methods": None}):
            with self.subTest(value=value), self.assertRaises(BuildError) as caught:
                await validate_package(value)
            self.assertEqual(caught.exception.stage, "validate")

    async def test_supported_nested_schemas_are_checked_independently(self):
        from calculator_builder.validation import validate_output, validate_package

        schema = {"type": "object"}
        for _ in range(3):
            schema = {
                "type": "object",
                "allOf": [schema],
                "unevaluatedProperties": True,
            }
        data = package()
        data["methods"][0]["output_schema"] = schema
        result = await validate_package(data)
        self.assertIsNone(await validate_output(result.methods[0], {}))

    async def test_complete_package_response_can_span_pipe_chunks(self):
        from calculator_builder.validation import validate_package

        data = package()
        data["sources"]["calculation.py"] += "\n# " + "x" * 100000
        result = await validate_package(data, timeout=2)
        self.assertEqual(result.sources, data["sources"])

    async def test_validates_package_and_output_without_running_source(self):
        from calculator_builder.validation import validate_output, validate_package

        data = package()
        data["sources"]["calculation.py"] += "\nraise RuntimeError('not executed')\n"
        validated = await validate_package(data)
        self.assertEqual(validated.methods[0].name, "calculate")
        self.assertEqual(validated.assets, [])
        self.assertIsNone(await validate_output(validated.methods[0], {"pressure": 0}))
        for value in (None, {}, "", 0, {"pressure": "bad"}):
            with self.subTest(value=value), self.assertRaises(BuildError) as caught:
                await validate_output(validated.methods[0], value)
            self.assertEqual(caught.exception.stage, "smoke")

    async def test_output_schema_violation_names_field_and_reason(self):
        from calculator_builder.validation import validate_output, validate_package

        validated = await validate_package(package())
        with self.assertRaises(BuildError) as caught:
            await validate_output(validated.methods[0], {"pressure": "bad"})
        self.assertEqual(
            str(caught.exception),
            "Method calculate violates its output schema: "
            "$.pressure: 'bad' is not of type 'number'",
        )

    async def test_long_output_schema_reason_is_truncated(self):
        from calculator_builder.errors import MAX_DETAIL_CHARS
        from calculator_builder.validation import validate_output, validate_package

        validated = await validate_package(package())
        prefix = "Method calculate violates its output schema: "
        with self.assertRaises(BuildError) as caught:
            await validate_output(validated.methods[0], {"pressure": "x" * 5000})
        message = str(caught.exception)
        self.assertTrue(message.startswith(prefix + "$.pressure: 'xxx"))
        self.assertEqual(len(message), len(prefix) + MAX_DETAIL_CHARS)

    async def test_validation_timeout_leaves_event_loop_responsive_and_reaps_child(
        self,
    ):
        from calculator_builder.validation import validate_package

        create = asyncio.create_subprocess_exec
        children = []
        started = asyncio.Event()

        async def finite_child(*args, **kwargs):
            child = await create(
                sys.executable, "-I", "-c", "import time; time.sleep(0.3)", **kwargs
            )
            children.append(child)
            started.set()
            return child

        with patch("asyncio.create_subprocess_exec", side_effect=finite_child):
            pending = asyncio.create_task(validate_package(package(), timeout=0.1))
            await started.wait()
            await asyncio.sleep(0.01)
            self.assertFalse(pending.done())
            with self.assertRaisesRegex(BuildError, "timed out") as caught:
                await pending
        self.assertEqual(caught.exception.stage, "validate")
        self.assertIsNotNone(children[0].returncode)

    async def test_cancelled_validation_reaps_child(self):
        from calculator_builder.validation import validate_package

        create = asyncio.create_subprocess_exec
        children = []
        started = asyncio.Event()

        async def finite_child(*args, **kwargs):
            child = await create(
                sys.executable, "-I", "-c", "import time; time.sleep(0.3)", **kwargs
            )
            children.append(child)
            started.set()
            return child

        with patch("asyncio.create_subprocess_exec", side_effect=finite_child):
            pending = asyncio.create_task(validate_package(package()))
            await started.wait()
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        self.assertIsNotNone(children[0].returncode)
