"""Real scheduling must respect the supplied catalog, graph and resource pool."""

import json
from datetime import date
from pathlib import Path

import pytest
from planning_adapter.config import (
    E_NO_CONTRACTORS,
    E_NORM_NO_VARIANT,
    MIN_GENETIC_GENERATIONS,
    PLANNING_NORMATIVE_CATALOG,
)
from planning_adapter.models import (
    ContractorSpec,
    EnrichedUnit,
    PlanningRow,
    ResourceSpec,
    ScheduleOptions,
)
from planning_adapter.service import schedule_rows

START = date(2026, 1, 5)
VOLUMES = {"A": 100, "B": 50, "C": 100}
CATALOG = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "normative_catalog.json").read_text(
        encoding="utf-8"
    )
)
# Independently calculated days for A/B/C, including rounding per-unit days upward.
DAYS_BY_CREW = {
    (2, 0): (9, 9, 9),
    (3, 0): (9, 9, 9),
    (2, 1): (5, 3, 5),
    (2, 2): (5, 3, 5),
    (3, 1): (5, 3, 5),
    (3, 2): (3, 2, 3),
}


def env(tmp_path, data=None):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(data or CATALOG), encoding="utf-8")
    return {PLANNING_NORMATIVE_CATALOG: str(path)}


def rows():
    unit = EnrichedUnit(
        code="W-PIPE-WELD", name="Pipe welding", measurement="m", category="Pipes"
    )
    edges = {"A": [], "B": [("A", "FS", 0)], "C": [("A", "FS", 0)]}
    return [
        PlanningRow(
            activity_id=key,
            activity_name=f"Weld {key}",
            volume=volume,
            measurement="m",
            edges=edges[key],
            enriched=unit,
        )
        for key, volume in VOLUMES.items()
    ]


def run(tmp_path, algorithm="heft", objective="min_time", data=None, **options):
    if algorithm == "genetic":
        options.setdefault("genetic_generations", MIN_GENETIC_GENERATIONS)
    request = ScheduleOptions(
        algorithm=algorithm, optimization_objective=objective, **options
    )
    return schedule_rows(
        request, rows(), environ=env(tmp_path, data), project_start_date=START
    )


def pool(**counts):
    return [
        ContractorSpec(
            id="c1",
            name="Crew",
            resources=[ResourceSpec(name=n, count=c) for n, c in counts.items()],
        )
    ]


@pytest.mark.parametrize("algorithm", ["heft", "topological"])
def test_heuristics_use_the_base_variant(tmp_path, algorithm):
    result = run(tmp_path, algorithm)
    assert result.contractor_size == "mid"
    assert [
        (w.id, w.duration_days, [(r.name, r.count) for r in w.resources])
        for w in result.works
    ] == [(key, 9.0, [("welder", 2)]) for key in VOLUMES]


@pytest.mark.parametrize("objective", ["min_time", "resource_optimization"])
def test_genetic_output_respects_catalog_dependencies_and_available_resources(
    tmp_path, objective
):
    (contractor,) = pool(welder=3, fitter=2)
    result = run(tmp_path, "genetic", objective, contractors=[contractor])
    assert sorted(work.id for work in result.works) == sorted(VOLUMES)
    works = {work.id: work for work in result.works}

    for work in result.works:
        assigned = {resource.name: resource.count for resource in work.resources}
        assert set(assigned) <= {"welder", "fitter"}
        crew = assigned.get("welder", 0), assigned.get("fitter", 0)
        assert (
            crew in DAYS_BY_CREW
        ), "crew is outside the supplied pool or fits no catalog variant"
        expected_days = dict(zip(VOLUMES, DAYS_BY_CREW[crew]))
        assert work.duration_days == expected_days[work.id]
    assert works["B"].start >= works["A"].finish
    assert works["C"].start >= works["A"].finish
    for instant in {work.start for work in result.works}:
        active = [work for work in result.works if work.start <= instant < work.finish]
        for available in contractor.resources:
            used = sum(
                resource.count
                for work in active
                for resource in work.resources
                if resource.name == available.name
            )
            assert (
                used <= available.count
            ), "overlapping work exceeds the supplied resource pool"


def test_explicit_pool_may_list_any_catalog_resource(tmp_path):
    result = run(tmp_path, "heft", contractors=pool(welder=6, fitter=2))
    assert {w.contractor_id for w in result.works} == {"c1"}
    assert result.contractor_size is None


def test_no_fitting_variant_is_a_structured_error(tmp_path):
    data = json.loads(json.dumps(CATALOG))
    data["works"][0]["variants"] = [
        {
            "variant_id": "a",
            "crew": {"welder": 2},
            "duration": {"basis": "fixed", "days": 3},
        },
        {
            "variant_id": "b",
            "crew": {"fitter": 3},
            "duration": {"basis": "fixed", "days": 4},
        },
    ]
    with pytest.raises(RuntimeError) as exc:
        run(tmp_path, "genetic", data=data, contractors=pool(welder=1, fitter=1))
    assert exc.value.args == (E_NORM_NO_VARIANT,)


def test_pool_smaller_than_the_base_variant_is_rejected_up_front(tmp_path):
    with pytest.raises(ValueError) as exc:
        run(tmp_path, "heft", contractors=pool(welder=1, fitter=1))
    assert str(exc.value).startswith(E_NO_CONTRACTORS)


def test_genetic_pool_check_runs_after_graph_validation_and_respects_applies_when(tmp_path):
    data = json.loads(json.dumps(CATALOG))
    data["works"][0]["variants"] = [
        {
            "variant_id": "small",
            "crew": {"welder": 1},
            "duration": {"basis": "fixed", "days": 4},
            "applies_when": {"category": "Small"},
        },
        {
            "variant_id": "large",
            "crew": {"welder": 5},
            "duration": {"basis": "fixed", "days": 2},
            "applies_when": {"category": "Pipes"},
        },
    ]
    bad_rows = rows()
    bad_rows[1] = PlanningRow(
        activity_id=" A ",
        activity_name="Duplicate",
        volume=10,
        measurement="m",
        enriched=bad_rows[0].enriched,
    )
    request = ScheduleOptions(
        algorithm="genetic",
        optimization_objective="min_time",
        genetic_generations=MIN_GENETIC_GENERATIONS,
        contractors=pool(welder=2),
    )
    with pytest.raises(ValueError, match="^E_DUPLICATE_ID"):
        schedule_rows(request, bad_rows, environ=env(tmp_path, data), project_start_date=START)
    with pytest.raises(RuntimeError) as exc:
        schedule_rows(request, rows(), environ=env(tmp_path, data), project_start_date=START)
    assert exc.value.args == (E_NORM_NO_VARIANT,)


def test_non_genetic_schedule_uses_the_same_base_variant_for_crew_and_duration(tmp_path):
    data = json.loads(json.dumps(CATALOG))
    data["works"][0]["variants"] = [
        {"variant_id": "a", "crew": {"welder": 2}, "duration": {"basis": "fixed", "days": 4}},
        {"variant_id": "c", "crew": {"welder": 2}, "duration": {"basis": "fixed", "days": 3}},
    ]
    one = [rows()[0]]
    result = schedule_rows(
        ScheduleOptions(algorithm="heft", optimization_objective="min_time"),
        one,
        environ=env(tmp_path, data),
        project_start_date=START,
    )
    assert result.works[0].duration_days == 4


@pytest.mark.parametrize("name", ["finish of project", "start of project", "finish of project_stage_1"])
def test_real_work_named_like_sampo_service_node_keeps_catalog_duration(tmp_path, name):
    named_row = [
        PlanningRow(
            activity_id="W1",
            activity_name=name,
            volume=100,
            measurement="m",
            enriched=rows()[0].enriched.model_copy(update={"name": name}),
        )
    ]
    result = schedule_rows(
        ScheduleOptions(algorithm="heft", optimization_objective="min_time"),
        named_row,
        environ=env(tmp_path, CATALOG),
        project_start_date=START,
    )
    assert result.works[0].duration_days > 0
