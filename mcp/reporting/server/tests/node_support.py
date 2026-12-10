import json
import shutil
import subprocess
from pathlib import Path

import pytest
from app.rendering import reader_render

TEMPLATES = (
    Path(reader_render.__file__).parent / "templates" / "reader" / "knowledge-1.4"
)
CALC_FORMULA_JS = TEMPLATES / "calc_formula.js"
CALC_JS = TEMPLATES / "calc.js"
requires_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is not installed"
)


def run_node(tmp_path, harness, *arguments):
    script = tmp_path / "harness.js"
    script.write_text(harness, encoding="utf-8")
    completed = subprocess.run(
        ["node", str(script), *(str(argument) for argument in arguments)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)
