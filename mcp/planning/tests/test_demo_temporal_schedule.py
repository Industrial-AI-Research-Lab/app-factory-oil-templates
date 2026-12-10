"""The original 70-work graph retains every SS/FF edge and schedules with resource constraints."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from planning_adapter.config import PLANNING_NORMATIVE_CATALOG
from planning_adapter.models import ContractorSpec, EnrichedUnit, PlanningRow, ResourceSpec, ScheduleOptions
from planning_adapter.service import schedule_rows

SAMPLES = Path(__file__).resolve().parents[2] / "shared_code" / "samples" / "oil-gas"


@pytest.mark.parametrize("algorithm", ["heft", "topological", "heft_between", "randomized_topological"])
def test_original_demo_dependencies_and_resource_capacity_are_preserved(tmp_path, algorithm):
    graph = json.loads((SAMPLES / "oil-gas-demo-70-graph.json").read_text(encoding="utf-8"))
    norms = []
    rows = []
    durations = {}
    for index, work in enumerate(graph["works"]):
        durations[work["id"]] = 3 + index % 7
        norms.append({"work_id": work["id"], "unit": work["measurement"], "variants": [
            {"variant_id": "crew", "crew": {"worker": 1},
             "duration": {"basis": "fixed", "days": durations[work["id"]]}}
        ]})
        rows.append(PlanningRow(activity_id=work["id"], activity_name=work["name"], volume=work["volume"],
                                measurement=work["measurement"], edges=work.get("edges", []),
                                enriched=EnrichedUnit(code=work["id"], name=work["name"],
                                                      measurement=work["measurement"], category="")))
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"schema": "normative-catalog/v1", "catalog_id": "demo-dates", "version": "1",
                                "works": norms}), encoding="utf-8")
    options = ScheduleOptions(algorithm=algorithm, optimization_objective="min_time", contractors=[
        ContractorSpec(id="crew", name="Crew", resources=[ResourceSpec(name="worker", count=3)])
    ])
    result = schedule_rows(options, rows, environ={PLANNING_NORMATIVE_CATALOG: str(path)},
                           project_start_date=date(2026, 1, 5))
    by_id = {work.id: work for work in result.works}
    expected = [(predecessor, work["id"], kind, lag) for work in graph["works"]
                for predecessor, kind, lag in work.get("edges", [])]
    assert [(edge.predecessor_id, edge.successor_id, edge.connection_type, edge.lag) for edge in result.edges] == expected
    assert set(by_id) == {work["id"] for work in graph["works"]}
    assert {kind for _, _, kind, _ in expected} == {"FS", "SS", "FF"}
    for predecessor, successor, kind, lag in expected:
        parent, child = by_id[predecessor], by_id[successor]
        before = parent.start if kind == "SS" else parent.finish
        after = child.finish if kind == "FF" else child.start
        assert after >= before + timedelta(days=lag)
    for work in result.works:
        assert work.duration_days == durations[work.id], "dependencies must not stretch work durations"
        usage = sum(resource.count for active in result.works if active.start <= work.start < active.finish
                    for resource in active.resources)
        assert usage <= 3, "overlapping works exceed the contractor's capacity"
