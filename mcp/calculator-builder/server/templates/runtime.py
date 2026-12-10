import importlib
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from source_names import check_source_names


class Calculator:
    def __init__(self, root):
        self.root = Path(root)
        self.specification = json.loads((self.root / "calculator.json").read_text())
        self.methods = {
            method["name"]: method for method in self.specification["methods"]
        }
        check_source_names(path.name for path in (self.root / "sources").glob("*.py"))
        sys.path.insert(0, str(self.root / "sources"))

    def calculate(self, name, inputs):
        method = self.methods[name]
        Draft202012Validator(method["input_schema"]).validate(inputs)
        module_name, function_name = method["handler"].split(":")
        handler = getattr(importlib.import_module(module_name), function_name)
        result = handler(inputs, {"models_dir": str(self.root / "models")})
        json.dumps(result, allow_nan=False)
        Draft202012Validator(method["output_schema"]).validate(result)
        return result
