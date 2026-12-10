import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_contract import package


class PackageTests(unittest.TestCase):
    def test_generated_runtime_rejects_reserved_names_before_importing_sources(self):
        from calculator_builder.contract import Package
        from calculator_builder.packaging import write_package

        payload = Package.model_validate(package())
        payload.sources["numpy.py"] = "raise AssertionError('source must not run')\n"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(payload, root)
            spec = importlib.util.spec_from_file_location(
                "generated_runtime", root / "runtime.py"
            )
            runtime = importlib.util.module_from_spec(spec)
            with patch.object(sys, "path", [str(root), *sys.path]):
                spec.loader.exec_module(runtime)
                before = list(sys.path)
                with self.assertRaisesRegex(ValueError, "numpy.py.*reserved"):
                    runtime.Calculator(root)
                self.assertEqual(sys.path, before)

    def test_handler_supports_dataclasses_and_lazy_sibling_imports(self):
        from calculator_builder.contract import Package
        from calculator_builder.packaging import write_package

        payload = package()
        payload["sources"] = {
            "record_handler.py": 'from __future__ import annotations\nfrom dataclasses import dataclass\n@dataclass\nclass Reading:\n    value: float\ndef calculate(inputs, context):\n    from pressure_factor import GRAVITY\n    return {"pressure": Reading(inputs["rho"]).value * GRAVITY}\n',
            "pressure_factor.py": "GRAVITY = 9.80665\n",
        }
        payload["methods"][0]["handler"] = "record_handler:calculate"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(Package.model_validate(payload), root)
            spec = importlib.util.spec_from_file_location(
                "generated_runtime", root / "runtime.py"
            )
            runtime = importlib.util.module_from_spec(spec)
            with patch.object(sys, "path", [str(root), *sys.path]):
                spec.loader.exec_module(runtime)
            self.assertEqual(
                runtime.Calculator(root).calculate("calculate", {"rho": 1000}),
                {"pressure": 9806.65},
            )

    def test_generated_runtime_calculates_and_keeps_model_urls_out(self):
        try:
            from calculator_builder.packaging import write_package
        except ImportError:
            self.fail("Package generation is not implemented")
        from calculator_builder.contract import Package

        payload = package()
        payload["assets"] = [
            {
                "path": "config.json",
                "url": "https://store.invalid/a?secret=token",
                "size": 2,
                "sha256": "0" * 64,
            }
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_package(Package.model_validate(payload), root)
            manifest = json.loads((root / "calculator.json").read_text())
            self.assertNotIn("url", manifest["assets"][0])
            self.assertNotIn("sources", manifest)
            spec = importlib.util.spec_from_file_location(
                "generated_runtime", root / "runtime.py"
            )
            runtime = importlib.util.module_from_spec(spec)
            with patch.object(sys, "path", [str(root), *sys.path]):
                spec.loader.exec_module(runtime)
            result = runtime.Calculator(root).calculate("calculate", {"rho": 1000})
            self.assertEqual(result, {"pressure": 9806.65})
            self.assertTrue((root / "Dockerfile").is_file())


if __name__ == "__main__":
    unittest.main()
