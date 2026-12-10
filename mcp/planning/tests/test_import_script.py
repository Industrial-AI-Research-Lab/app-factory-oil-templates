"""`scripts/import_joint_catalog.py`: an input that yields no usable work writes no catalog and fails."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
pytest.importorskip("sampo")

import import_joint_catalog  # noqa: E402

GOOD = {
    "id": "1",
    "job_name": "Weld",
    "measurement": "m",
    "perf": 2.0,
    "hierarchy": "Pipes",
    "resources": [{"id": "Р.СВАР5", "name": "Welder", "count": 2, "rank": 5.0, "perf": 1.0}],
}
BAD = {"id": "", "job_name": "", "measurement": "", "perf": 0}


def run(tmp_path, records):
    source, target = tmp_path / "in.json", tmp_path / "out.json"
    source.write_text(json.dumps(records), encoding="utf-8")
    code = import_joint_catalog.main(["--input", str(source), "--output", str(target)])
    return code, target


def test_an_input_with_no_usable_work_fails_and_writes_nothing(tmp_path, capsys):
    code, target = run(tmp_path, [BAD, BAD])
    assert code == 1 and not target.exists()
    assert "imported=0" in capsys.readouterr().err


def test_an_input_with_a_usable_work_writes_the_catalog(tmp_path):
    code, target = run(tmp_path, [GOOD, BAD])
    assert code == 0 and json.loads(target.read_text(encoding="utf-8"))["works"][0]["work_id"] == "1"
