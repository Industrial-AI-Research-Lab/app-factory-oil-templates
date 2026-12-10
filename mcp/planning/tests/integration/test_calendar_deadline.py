import json
from datetime import date

import pytest
from planning_adapter import service
from planning_adapter.errors import PlanningRuntimeError
from planning_adapter.file_mode import schedule_project_file, schedule_project_stored
from planning_adapter.models import EnrichedUnit, PlanningRow, ScheduleProjectRequest


class ResultStore:
    def __init__(self):
        self.objects = {}

    def put_object(self, *, Bucket, Key, Body, **kwargs):
        self.objects[(Bucket, Key)] = Body


@pytest.mark.parametrize("mode", ["inline", "stored", "file"])
@pytest.mark.parametrize(
    "deadline", [date(2026, 1, 6), date(2026, 1, 7), date(2026, 1, 8)]
)
def test_calendar_deadline_is_enforced_before_publication(
    tmp_path, monkeypatch, mode, deadline
):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps(
            {
                "schema": "normative-catalog/v1",
                "catalog_id": "test",
                "version": "1",
                "works": [
                    {
                        "work_id": "W",
                        "unit": "m",
                        "variants": [
                            {
                                "variant_id": "fixed",
                                "crew": {"welder": 1},
                                "duration": {"basis": "fixed", "days": 2},
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    rows = [
        PlanningRow(
            activity_id="A",
            activity_name="Welding",
            volume=1,
            measurement="m",
            enriched=EnrichedUnit(code="W", measurement="m"),
        )
    ]
    monkeypatch.setattr(service, "load_planning_rows", lambda *args, **kwargs: rows)
    env = {"PLANNING_NORMATIVE_CATALOG": str(catalog)}
    if mode != "inline":
        env["PLANNING_RESULT_BUCKET"] = "results-bucket"
    request = ScheduleProjectRequest(
        csv_url="s3://input/works.csv",
        algorithm="genetic",
        optimization_objective="deadline",
        genetic_generations=1,
        project_start_date=date(2026, 1, 5),
        deadline=deadline,
        contractors=[
            {
                "id": "crew",
                "name": "Crew",
                "resources": [{"name": "welder", "count": 1}],
            }
        ],
    )
    store = ResultStore()
    schedule = schedule_project_file if mode == "file" else schedule_project_stored
    if deadline == date(2026, 1, 6):
        with pytest.raises(PlanningRuntimeError, match="^E_SCHEDULING_FAILED$"):
            schedule(request, environ=env, result_client=store)
        assert store.objects == {}
    else:
        result = schedule(request, environ=env, result_client=store)
        if mode == "file":
            assert result.summary["project_end_date"] == "2026-01-07"
        else:
            assert result.project_end_date == date(2026, 1, 7)
        assert len(store.objects) == (0 if mode == "inline" else 1)
