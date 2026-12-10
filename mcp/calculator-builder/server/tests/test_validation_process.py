import json
import sys
import unittest
from unittest.mock import patch

from calculator_builder import validation
from calculator_builder.errors import BuildError


def responder(response, exit_code=0):
    return [
        sys.executable,
        "-I",
        "-c",
        f"import sys; sys.stdin.buffer.read(); sys.stdout.write({response!r}); sys.exit({exit_code})",
    ]


class ValidationProcessTests(unittest.IsolatedAsyncioTestCase):
    async def test_response_byte_boundary_is_checked_before_decoding(self):
        limit = 128
        valid = json.dumps({"status": "valid"})
        with patch.object(validation, "MAX_VALIDATION_BYTES", limit):
            for size in (limit - 1, limit):
                result = await validation.run_json_process(
                    responder(valid.ljust(size)), {}, "validate"
                )
                self.assertEqual(result, {"status": "valid"})
            with self.assertRaisesRegex(BuildError, "response exceeds"):
                await validation.run_json_process(
                    responder(valid.ljust(limit + 1)), {}, "validate"
                )

    async def test_request_byte_boundary_and_nonfinite_data_fail_closed(self):
        command = responder('{"status":"valid"}')
        with patch.object(validation, "MAX_VALIDATION_BYTES", 128):
            for size in (127, 128):
                result = await validation.run_json_process(
                    command, "x" * (size - 2), "validate"
                )
                self.assertEqual(result["status"], "valid")
            for value in ("x" * 127, float("nan"), float("inf")):
                with self.subTest(value=value), self.assertRaises(BuildError):
                    await validation.run_json_process(command, value, "validate")

    async def test_broken_child_responses_and_nonzero_exit_never_pass(self):
        for response, code in (
            ("", 0),
            ("null", 0),
            ("{}", 0),
            ('{"status":null}', 0),
            ('{"status":"other"}', 0),
            ('{"status":"valid"}', 1),
        ):
            with self.subTest(response=response, code=code), self.assertRaises(
                BuildError
            ) as caught:
                await validation.run_json_process(
                    responder(response, code), {}, "smoke"
                )
            self.assertEqual(caught.exception.stage, "smoke")
