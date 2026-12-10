"""`docs/contracts/mcp/examples/oil-gas-schedule-computed-1.1.json`: a schedule with two contractors that the real SAMPO computed.

The hand-written example next to it proves nothing about the pipeline. This one is the output of
`scripts/make_computed_example.py`. Both the stored file and a fresh computation must keep the promises the document
makes to a Gantt client; exact values are not compared, because they legitimately change with the library or the model.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
pytest.importorskip("sampo")

from planning_adapter.models import ScheduleResult  # noqa: E402
import make_computed_example  # noqa: E402

EXAMPLE = ROOT.parents[1] / "docs" / "contracts" / "mcp" / "examples" / "oil-gas-schedule-computed-1.1.json"


def stored() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def assert_keeps_the_documented_promises(result: ScheduleResult) -> None:
    assert result.schema_version == "1.1"
    assert {work.contractor_id for work in result.works} == {contractor.id for contractor in result.contractors}
    by_id = {work.id: work for work in result.works}
    for edge in result.edges:
        assert by_id[edge.successor_id].start >= by_id[edge.predecessor_id].finish
    assert result.project_end_date == max(work.finish.date() for work in result.works)


def test_the_stored_example_keeps_the_documented_promises():
    assert_keeps_the_documented_promises(ScheduleResult.model_validate(stored()))


def test_a_fresh_computation_keeps_the_documented_promises_and_the_example_shape():
    fresh = make_computed_example.compute()
    assert_keeps_the_documented_promises(fresh)
    assert set(fresh.model_dump(mode="json")) >= set(stored()) - {"sampo_dump", "artifact"}, (
        "the result has lost a field the stored example shows: regenerate it with scripts/make_computed_example.py"
    )
