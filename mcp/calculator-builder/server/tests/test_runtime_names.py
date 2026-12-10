import os
import tempfile
import unittest
from pathlib import Path

from calculator_builder.contract import Package
from calculator_builder.errors import BuildError
from calculator_builder.packaging import write_package
from calculator_builder.sandbox import verify_package
from test_contract import package


@unittest.skipUnless(os.getenv("RUN_DOCKER_TESTS") == "1", "requires Docker socket")
class RuntimeNameTests(unittest.IsolatedAsyncioTestCase):
    async def test_preflight_checks_all_runtime_dependencies_and_transitive_names(self):
        for name in (
            "numpy",
            "pandas",
            "transformers",
            "torch",
            "safetensors",
            "pytz",
            "dateutil",
        ):
            payload = Package.model_validate(package())
            payload.sources[f"{name}.py"] = (
                "def independent(inputs, context):\n    return inputs\n"
            )
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                write_package(payload, root)
                with self.assertRaises(BuildError) as caught:
                    await verify_package(root, payload, timeout=30)
                self.assertEqual(caught.exception.stage, "validate")
                self.assertIn(f"{name}.py", str(caught.exception))

    async def test_runtime_dependency_name_is_reported_before_importing_sources(self):
        payload = Package.model_validate(package())
        payload.sources = {
            "numpy.py": "def independent(inputs, context):\n    return inputs\n",
            "calculation.py": (
                "import pandas\ndef calculate(inputs, context):\n"
                "    return {'pressure': float(pandas.Series([inputs['rho']]).sum())}\n"
            ),
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(payload, root)
            with self.assertRaises(BuildError) as caught:
                await verify_package(root, payload, timeout=30)
        self.assertEqual(caught.exception.stage, "validate")
        self.assertIn("numpy.py", str(caught.exception))
        self.assertIn("reserved", str(caught.exception))
