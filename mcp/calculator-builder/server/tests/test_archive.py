import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from calculator_builder.contract import Package
from calculator_builder.packaging import archive_package, write_package
from test_contract import package


class ArchiveTests(unittest.TestCase):
    def test_extracted_calculator_preserves_exact_portable_model_paths(self):
        paths = (
            "config.json",
            "Weights/config.json",
            "Weights/ENCODER/config.json",
            "Weights/ENCODER/tokenizer.json",
            "con.json",
            "con.meta/config.json",
        )
        payload = package()
        payload["sources"]["calculation.py"] = (
            "import json\nfrom pathlib import Path\n"
            "def calculate(inputs, context):\n"
            f"    paths = {paths!r}\n"
            "    models = Path(context['models_dir'])\n"
            "    return {'pressure': sum(json.loads((models / path).read_text())['factor'] for path in paths)}\n"
        )
        contents = {
            path: json.dumps({"factor": index}).encode()
            for index, path in enumerate(paths, 1)
        }
        payload["assets"] = [
            {
                "path": path,
                "url": "https://store.invalid/model",
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            for path, content in contents.items()
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "staged"
            write_package(Package.model_validate(payload), root)
            for path, content in contents.items():
                model = root / "models" / path
                model.parent.mkdir(parents=True, exist_ok=True)
                model.write_bytes(content)
            self.assertEqual(self.calculate(root), {"pressure": 21})
            archive_path = Path(directory) / "calculator.zip"
            archive_package(root, archive_path, {"status": "passed"})
            extracted = Path(directory) / "extracted"
            with zipfile.ZipFile(archive_path) as archive:
                self.assertTrue(
                    {f"models/{path}" for path in paths}.issubset(archive.namelist())
                )
                archive.extractall(extracted)
            self.assertEqual(self.calculate(extracted), {"pressure": 21})

    def test_extracted_calculator_keeps_optional_and_nested_models_usable(self):
        for model_path in (None, "", "config.json", "weights/config.json"):
            with (
                self.subTest(model_path=model_path),
                tempfile.TemporaryDirectory() as directory,
            ):
                payload = package()
                payload["sources"] = {
                    "optional_model.py": (
                        "import json\nfrom pathlib import Path\n"
                        "def calculate(inputs, context):\n"
                        "    model = next(Path(context['models_dir']).iterdir(), None)\n"
                        "    factor = 9.80665\n"
                        "    if model is not None:\n"
                        "        if model.is_dir():\n"
                        "            model = next(model.rglob('config.json'))\n"
                        "        factor = json.loads(model.read_text())['factor']\n"
                        "    return {'pressure': inputs['rho'] * factor}\n"
                    )
                }
                payload["methods"][0]["handler"] = "optional_model:calculate"
                content = b'{"factor": 2}'
                if model_path is not None:
                    payload["assets"] = []
                if model_path:
                    payload["assets"].append(
                        {
                            "path": model_path,
                            "url": "https://store.invalid/config.json",
                            "size": len(content),
                            "sha256": hashlib.sha256(content).hexdigest(),
                        }
                    )
                root = Path(directory) / "staged"
                write_package(Package.model_validate(payload), root)
                if model_path:
                    model = root / "models" / model_path
                    model.parent.mkdir(parents=True, exist_ok=True)
                    model.write_bytes(content)
                expected = {"pressure": 2000 if model_path else 9806.65}
                self.assertEqual(self.calculate(root), expected)
                archive_path = Path(directory) / "calculator.zip"
                archive_package(root, archive_path, {"status": "passed"})
                extracted = Path(directory) / "extracted"
                with zipfile.ZipFile(archive_path) as archive:
                    archive.extractall(extracted)
                self.assertEqual(self.calculate(extracted), expected)

    def calculate(self, root):
        process = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json; from pathlib import Path; from runtime import Calculator; "
                "calculator = Calculator(Path.cwd()); "
                "method = calculator.specification['methods'][0]; "
                "print(json.dumps(calculator.calculate(method['name'], method['example'])))",
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout)
