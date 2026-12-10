
from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError


from planning_adapter.contractor_models import ContractorSpec, ResourceSpec
from planning_adapter.gantt import finish_result
from planning_adapter.models import ScheduleProjectRequest, ScheduledWork


def pool(cid="c1", name="Builder", count=2):
    return ContractorSpec(id=cid, name=name, resources=[ResourceSpec(name="crew", count=count)])


@pytest.mark.parametrize("count", [-1, True, 1.5, "2", None])
def test_resource_count_is_strict(count):
    with pytest.raises(ValidationError):
        ResourceSpec(name="crew", count=count)


def test_duplicate_resources_and_contractors():
    with pytest.raises(ValidationError):
        ContractorSpec(id="c1", name="Builder", resources=[ResourceSpec(name="crew", count=1)] * 2)
    with pytest.raises(ValidationError):
        ScheduleProjectRequest(
            csv_url="s3://fixture/input.csv",
            algorithm="heft",
            optimization_objective="min_time",
            contractors=[pool(), pool()],
        )


def result(cid="c1", name="Builder", count=1):
    return dict(
        project_name="fixture",
        project_start_date=date(2026, 1, 1),
        algorithm="heft",
        optimization_objective="min_time",
        execution_time=0,
        works=[
            ScheduledWork(
                id="A",
                name="Work",
                start=datetime(2026, 1, 1, tzinfo=timezone.utc),
                finish=datetime(2026, 1, 2, tzinfo=timezone.utc),
                duration_days=1,
                contractor_id=cid,
                contractor=name,
                resources=[] if count == 0 else [{"name": "crew", "count": count}],
            )
        ],
    )


def test_catalog_and_bounds():
    output = finish_result(result(), [pool("c2", "Other"), pool()])
    assert [item.id for item in output.contractors] == ["c1", "c2"]
    assert output.project_end_date == date(2026, 1, 2)
    assert output.schema_version == "1.1"


def test_unknown_contractor_is_rejected():
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        finish_result(result(cid="unknown"), [pool()])


def test_capacity_is_not_silently_increased():
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        finish_result(result(count=3), [pool(count=2)])


def test_missing_authoritative_id_is_not_guessed_from_name():
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        finish_result(result(cid=None), [pool()])


def test_unassigned_work_is_explicit():
    output = finish_result(result(cid=None, name=None, count=0), [pool()])
    assert output.works[0].contractor_id is None
