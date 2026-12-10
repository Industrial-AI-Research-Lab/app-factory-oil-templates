import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class ExampleTests(unittest.TestCase):
    def test_examples_match_independent_values(self):
        source = Path(__file__).parents[2] / "examples" / "packages.py"
        self.assertTrue(source.exists(), "Example packages are missing")
        spec = importlib.util.spec_from_file_location("examples", source)
        examples = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(examples)
        from calculator_builder.contract import Package
        from calculator_builder.packaging import write_package

        expected = {
            "pressure": ("pressure_pa", 9906650.0),
            "pump": ("power_w", 14009.5),
            "dupuit": ("flow_m3_s", 0.0009095842358945608),
        }
        for name, (field, value) in expected.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                payload = Package.model_validate(examples.packages()[name])
                root = Path(directory)
                write_package(payload, root)
                spec = importlib.util.spec_from_file_location(
                    "runtime", root / "runtime.py"
                )
                runtime = importlib.util.module_from_spec(spec)
                with patch.object(sys, "path", [str(root), *sys.path]):
                    spec.loader.exec_module(runtime)
                result = runtime.Calculator(root).calculate(
                    payload.methods[0].name, payload.methods[0].example
                )
                self.assertAlmostEqual(result[field], value, places=8)

    def test_hall_returns_cumulative_volume_and_pressure_integral(self):
        source = Path(__file__).parents[2] / "examples" / "packages.py"
        self.assertTrue(source.exists(), "Example packages are missing")
        spec = importlib.util.spec_from_file_location("examples", source)
        examples = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(examples)
        payload = examples.packages()["hall"]
        namespace = {}
        exec(payload["sources"]["hall.py"], namespace)
        result = namespace["calculate"](payload["methods"][0]["example"], {})
        self.assertEqual(result["cumulative_volume_m3"], [10, 30, 60])
        self.assertEqual(
            result["pressure_integral_pa_s"], [360000000, 1080000000, 2160000000]
        )
