"""Works that follow one another on a pool that fits exactly one of them, scheduled by the real SAMPO.

SAMPO schedules the next work on the day the previous one finishes, so a capacity check that counts the finish day as
busy would refuse a valid schedule with `E_SCHEDULING_FAILED`; the finish day must stay free.
"""

import json
from datetime import date

import pytest

pytest.importorskip("sampo")

from planning_adapter.config import PLANNING_NORMATIVE_CATALOG  # noqa: E402
from planning_adapter.models import (
    ContractorSpec,
    EnrichedUnit,
    PlanningRow,
    ResourceSpec,
    ScheduleOptions,
)  # noqa: E402
from planning_adapter.service import schedule_rows  # noqa: E402

CATALOG = {
    "schema": "normative-catalog/v1",
    "catalog_id": "exact",
    "version": "1",
    "works": [
        {
            "work_id": "W",
            "unit": "m",
            "variants": [{"variant_id": "v", "crew": {"welder": 2}, "duration": {"basis": "fixed", "days": 3}}],
        }
    ],
}


def rows():
    unit = EnrichedUnit(code="W", name="Weld", measurement="m", category="Pipes")
    return [
        PlanningRow(
            activity_id=key,
            activity_name=key,
            volume=1,
            measurement="m",
            edges=[(before, "FS", 0)] if before else [],
            enriched=unit,
        )
        for key, before in (("A", None), ("B", "A"), ("C", "B"))
    ]


@pytest.mark.parametrize("algorithm", ["heft", "topological"])
def test_a_chain_on_a_pool_that_fits_exactly_one_work_is_scheduled(tmp_path, algorithm):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(CATALOG), encoding="utf-8")
    pool = [ContractorSpec(id="c", name="Crew", resources=[ResourceSpec(name="welder", count=2)])]
    options = ScheduleOptions(algorithm=algorithm, optimization_objective="min_time", contractors=pool)
    result = schedule_rows(
        options, rows(), environ={PLANNING_NORMATIVE_CATALOG: str(path)}, project_start_date=date(2026, 1, 5)
    )
    by_id = {work.id: work for work in result.works}
    assert by_id["B"].start == by_id["A"].finish and by_id["C"].start == by_id["B"].finish
    assert result.project_end_date == date(2026, 1, 14)
