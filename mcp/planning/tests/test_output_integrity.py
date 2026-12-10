
from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from planning_adapter.contractor_models import ContractorInfo, ContractorSpec, ResourceSpec
from planning_adapter.gantt import finish_result
from planning_adapter.models import ScheduleResult, ScheduledWork


def work(wid="A", start_day=1, finish_day=2, count=1):
    return ScheduledWork(
        id=wid,
        name=wid,
        start=datetime(2026, 1, start_day, tzinfo=timezone.utc),
        finish=datetime(2026, 1, finish_day, tzinfo=timezone.utc),
        duration_days=finish_day - start_day,
        contractor_id="c",
        contractor="Crew",
        resources=[{"name": "crew", "count": count}],
    )


def data(works=None):
    return dict(
        project_name="project",
        project_start_date=date(2026, 1, 1),
        algorithm="heft",
        optimization_objective="min_time",
        execution_time=0,
        works=works or [work()],
    )


@pytest.mark.parametrize("broken", ["reference", "duplicate", "edge", "bounds", "duration"])
def test_persisted_schema_rejects_invalid_output(broken):
    value = data()
    value.update(contractors=[ContractorInfo(id="c", name="Crew")], project_end_date=date(2026, 1, 2))
    if broken == "reference":
        value["contractors"] = []
    elif broken == "duplicate":
        value["works"] *= 2
    elif broken == "edge":
        value["edges"] = [{"predecessor_id": "missing", "successor_id": "A", "connection_type": "FS", "lag": 0}]
    elif broken == "bounds":
        value["project_end_date"] = date(2026, 1, 3)
    else:
        value["works"] = [work().model_copy(update={"duration_days": 20})]
    with pytest.raises(ValidationError):
        ScheduleResult.model_validate(value)


def test_overlapping_work_cannot_exceed_pool():
    pool = ContractorSpec(id="c", name="Crew", resources=[ResourceSpec(name="crew", count=1)])
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        finish_result(data([work(), work("B", 1, 3)]), [pool])
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        finish_result(data([work(), work("B", 2, 4), work("C", 3, 5)]), [pool])  # B and C overlap on day 3


def test_resource_is_released_the_moment_the_work_finishes():
    """SAMPO starts the next work on the same crew at the previous finish; that is not an overlap."""
    pool = ContractorSpec(id="c", name="Crew", resources=[ResourceSpec(name="crew", count=1)])
    result = finish_result(data([work(), work("B", 2, 3), work("C", 3, 4)]), [pool])
    assert result.project_end_date == date(2026, 1, 4)
    assert ScheduleResult.model_validate_json(result.model_dump_json()) == result
