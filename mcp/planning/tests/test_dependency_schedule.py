"""Exact day-based FS/SS/FF dates through real SAMPO timelines, with different work durations and signed lags.

The genetic decoder explicitly rejects temporal links that its upstream implementation cannot preserve.
"""

import json
from datetime import date, timedelta

import pytest

from planning_adapter.config import E_EDGE_INVALID, PLANNING_NORMATIVE_CATALOG  # noqa: E402
from planning_adapter.models import (  # noqa: E402
    ContractorSpec, EnrichedUnit, PlanningRow, ResourceSpec, ScheduleOptions,
)
from planning_adapter.service import schedule_rows  # noqa: E402

START = date(2026, 1, 5)
LONG_CODE, SHORT_CODE = "LONG", "SHORT"
CATALOG = {
    "schema": "normative-catalog/v1", "catalog_id": "dependency", "version": "1",
    "works": [
        {"work_id": LONG_CODE, "unit": "m",
         "variants": [{"variant_id": "v", "crew": {"welder": 1}, "duration": {"basis": "fixed", "days": 10}}]},
        {"work_id": SHORT_CODE, "unit": "m",
         "variants": [{"variant_id": "v", "crew": {"welder": 1}, "duration": {"basis": "fixed", "days": 2}}]},
    ],
}


def _run(tmp_path, b_code, edges, algorithm="heft"):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(CATALOG), encoding="utf-8")
    rows = [
        PlanningRow(activity_id="A", activity_name="A", volume=1, measurement="m", edges=[],
                    enriched=EnrichedUnit(code=LONG_CODE, name="A", measurement="m", category="")),
        PlanningRow(activity_id="B", activity_name="B", volume=1, measurement="m", edges=edges,
                    enriched=EnrichedUnit(code=b_code, name="B", measurement="m", category="")),
    ]
    pool = [ContractorSpec(id="c", name="Crew", resources=[ResourceSpec(name="welder", count=2)])]
    options = ScheduleOptions(algorithm=algorithm, optimization_objective="min_time", contractors=pool)
    result = schedule_rows(options, rows, environ={PLANNING_NORMATIVE_CATALOG: str(path)}, project_start_date=START)
    return {work.id: work for work in result.works}


def _day(offset):
    return START + timedelta(days=offset)


@pytest.mark.parametrize("algorithm", ["heft", "topological", "heft_between", "randomized_topological"])
@pytest.mark.parametrize(
    "b_code,connection,lag,b_start,b_finish",
    [
        (LONG_CODE, "FS", 3, 13, 23),   # B starts 3 days after A finishes (day 10)
        (LONG_CODE, "SS", 0, 0, 10),    # B starts with A
        (SHORT_CODE, "SS", 0, 0, 2),    # short B still starts with A and ends before it
        (LONG_CODE, "SS", 2, 2, 12),
        (LONG_CODE, "SS", -1, 0, 10),
        (LONG_CODE, "FF", 0, 0, 10),
        (SHORT_CODE, "FF", 0, 8, 10),
        (SHORT_CODE, "FF", 2, 10, 12),
        (SHORT_CODE, "FF", -2, 6, 8),
    ],
)
def test_accepted_connections_give_the_defined_dates(tmp_path, algorithm, b_code, connection, lag, b_start, b_finish):
    by_id = _run(tmp_path, b_code, [("A", connection, lag)], algorithm)
    assert (by_id["A"].start.date(), by_id["A"].finish.date()) == (_day(0), _day(10))
    assert (by_id["B"].start.date(), by_id["B"].finish.date()) == (_day(b_start), _day(b_finish))


@pytest.mark.parametrize(
    "b_code,connection,lag",
    [
        (LONG_CODE, "FF", 0),   # equal durations: would look right, still rejected
        (SHORT_CODE, "FF", 0),  # short B: SAMPO stretches it to 10 days, so FF is rejected
        (LONG_CODE, "FF", 2),
        (LONG_CODE, "SS", 2),   # SAMPO gives B start 0 instead of 2
    ],
)
def test_genetic_rejects_unsupported_temporal_connections(tmp_path, b_code, connection, lag):
    with pytest.raises(ValueError) as exc:
        _run(tmp_path, b_code, [("A", connection, lag)], algorithm="genetic")
    assert exc.value.args == (E_EDGE_INVALID,)
