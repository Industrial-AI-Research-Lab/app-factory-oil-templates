"""The hand-written example of the schedule format in `docs/` is a valid `ScheduleResult` of schema 1.1.

The document that tells a Gantt client what it will receive points at this file, so the file must not drift from the
model. (`test_computed_example.py` covers the example that SAMPO computed.)
"""

import json
from pathlib import Path


from planning_adapter.models import ScheduleResult  # noqa: E402

EXAMPLES = Path(__file__).resolve().parents[3] / "docs" / "contracts" / "mcp" / "examples"


def test_the_hand_written_example_is_a_valid_schedule_with_two_contractors():
    result = ScheduleResult.model_validate(
        json.loads((EXAMPLES / "oil-gas-schedule-example-1.1.json").read_text(encoding="utf-8"))
    )
    assert result.schema_version == "1.1" and len({contractor.id for contractor in result.contractors}) == 2
    # A milestone has no contractor (documented), every other work belongs to one of the two.
    assert {work.contractor_id for work in result.works} - {None} == {
        contractor.id for contractor in result.contractors
    }
    assert any(work.contractor_id is None for work in result.works)
    by_id = {work.id: work for work in result.works}
    for edge in result.edges:
        assert by_id[edge.successor_id].start >= by_id[edge.predecessor_id].finish
