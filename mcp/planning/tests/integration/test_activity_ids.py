"""Activity ids are opaque: SAMPO rewrites number-like ids, splits on commas and reads `_stage_`, the service must not."""

import json
from datetime import date

import pytest

from planning_adapter.config import PLANNING_NORMATIVE_CATALOG
from planning_adapter.models import ContractorSpec, EnrichedUnit, PlanningRow, ResourceSpec, ScheduleOptions
from planning_adapter.service import schedule_rows

START = date(2026, 1, 5)
CATALOG = {
    "schema": "normative-catalog/v1", "catalog_id": "ids", "version": "1",
    "works": [
        {"work_id": f"D{days}", "unit": "m",
         "variants": [{"variant_id": "v", "crew": {"welder": 1}, "duration": {"basis": "fixed", "days": days}}]}
        for days in (2, 5, 10)
    ],
}


def _row(activity_id, days, *edges):
    return PlanningRow(
        activity_id=activity_id, activity_name="work", volume=1, measurement="m", edges=list(edges),
        enriched=EnrichedUnit(code=f"D{days}", name="work", measurement="m", category=""),
    )


def _spans(tmp_path, rows, algorithm="heft"):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(CATALOG), encoding="utf-8")
    options = ScheduleOptions(
        algorithm=algorithm, optimization_objective="min_time",
        contractors=[ContractorSpec(id="c", name="Crew", resources=[ResourceSpec(name="welder", count=4)])],
    )
    result = schedule_rows(
        options, rows, environ={PLANNING_NORMATIVE_CATALOG: str(path)}, project_start_date=START
    )
    return {work.id: ((work.start.date() - START).days, (work.finish.date() - START).days) for work in result.works}


@pytest.mark.parametrize("algorithm", ["heft", "heft_between", "topological", "randomized_topological", "genetic"])
def test_a_dotted_predecessor_is_not_confused_with_its_whole_number(tmp_path, algorithm):
    rows = [_row("1", 10), _row("1.2", 2), _row("X", 5, ("1.2", "FS", 0))]
    assert _spans(tmp_path, rows, algorithm) == {"1": (0, 10), "1.2": (0, 2), "X": (2, 7)}


@pytest.mark.parametrize(
    "first,second",
    [("1.1", "1.10"), ("1.0", "2.0"), ("01", "02"), ("001", "1"), ("nan", "x"), ("a,b", "c"), ("-1", "1"),
     ("12345678901234567890", "x"), ("w0", "w1"), ("A_stage_1", "A"), (" A ", "B")],
)
def test_a_link_survives_any_spelling_of_the_ids(tmp_path, first, second):
    assert _spans(tmp_path, [_row(first, 10), _row(second, 5, (first, "FS", 0))]) == {first: (0, 10), second: (10, 15)}


@pytest.mark.parametrize("algorithm", ["heft", "heft_between", "topological", "randomized_topological"])
def test_start_and_finish_links_of_one_pair_both_hold(tmp_path, algorithm):
    rows = [_row("A", 10), _row("B", 5, ("A", "SS", 2), ("A", "FF", 2))]
    assert _spans(tmp_path, rows, algorithm) == {"A": (0, 10), "B": (7, 12)}


def test_genetic_takes_finish_and_start_links_of_one_pair(tmp_path):
    rows = [_row("A", 10), _row("B", 5, ("A", "FS", 1), ("A", "SS", 0))]
    assert _spans(tmp_path, rows, "genetic") == {"A": (0, 10), "B": (11, 16)}


@pytest.mark.parametrize("lags", [(0, 0), (0, 3)])
def test_the_same_kind_of_link_twice_for_one_pair_is_an_input_error(tmp_path, lags):
    rows = [_row("A", 10), _row("B", 5, *[("A", "FS", lag) for lag in lags])]
    with pytest.raises(ValueError, match="^E_EDGE_INVALID"):
        _spans(tmp_path, rows)


def test_genetic_refuses_a_finish_to_start_overlap_as_an_unsupported_link(tmp_path):
    with pytest.raises(ValueError, match="^E_EDGE_INVALID$"):
        _spans(tmp_path, [_row("A", 10), _row("B", 5, ("A", "FS", -2))], "genetic")


def test_heuristics_accept_a_finish_to_start_overlap(tmp_path):
    assert _spans(tmp_path, [_row("A", 10), _row("B", 5, ("A", "FS", -2))])["B"] == (8, 13)
