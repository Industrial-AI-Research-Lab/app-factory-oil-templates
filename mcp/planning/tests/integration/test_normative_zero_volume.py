"""Zero-volume works need no crew, but still require a valid norm and unit."""

import json
from datetime import date, timedelta

import pytest

from planning_adapter.config import (
    E_MEASUREMENT_MISMATCH,
    E_NORM_NO_VARIANT,
    E_NORM_MISSING,
    MIN_GENETIC_GENERATIONS,
    PLANNING_NORMATIVE_CATALOG,
)
from planning_adapter.errors import PlanningValidationError
from planning_adapter.models import (
    ContractorSpec,
    EnrichedUnit,
    PlanningRow,
    ResourceSpec,
    ScheduleOptions,
)
from planning_adapter.service import schedule_rows

CODE = "W-PIPE-WELD"


def _row(activity_id="A", volume=0, code=CODE, measurement="m", unit="m", edges=()):
    return PlanningRow(
        activity_id=activity_id,
        activity_name="Weld",
        volume=volume,
        measurement=measurement,
        enriched=EnrichedUnit(code=code, name="Weld", measurement=unit),
        edges=list(edges),
    )


def _run(tmp_path, catalog_data, rows):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog_data), encoding="utf-8")
    options = ScheduleOptions(
        algorithm="genetic",
        optimization_objective="min_time",
        genetic_generations=MIN_GENETIC_GENERATIONS,
        contractors=[
            ContractorSpec(
                id="crew",
                name="Crew",
                resources=[ResourceSpec(name="welder", count=1)],
            )
        ],
    )
    return schedule_rows(
        options,
        rows,
        environ={PLANNING_NORMATIVE_CATALOG: str(path)},
        project_start_date=date(2026, 1, 5),
    )


@pytest.mark.parametrize("basis", ["fixed", "per_unit"])
def test_zero_volume_needs_no_positive_volume_crew(tmp_path, catalog_data, basis):
    catalog_data["works"][0]["variants"] = [
        {
            "variant_id": "two-welders",
            "crew": {"welder": 2},
            "duration": {"basis": basis, "days": 3},
        }
    ]

    result = _run(tmp_path, catalog_data, [_row()])

    (work,) = result.works
    assert work.id == "A"
    assert work.duration_days == 0
    assert work.start == work.finish
    assert work.resources == []


@pytest.mark.parametrize("volume", [1, 0.001])
def test_positive_volume_still_needs_a_fitting_crew(tmp_path, catalog_data, volume):
    with pytest.raises(RuntimeError) as caught:
        _run(tmp_path, catalog_data, [_row(volume=volume)])

    assert caught.value.args == (E_NORM_NO_VARIANT,)


@pytest.mark.parametrize("zero_first", [False, True])
def test_zero_volume_does_not_exempt_other_rows_with_the_same_code(
    tmp_path, catalog_data, zero_first
):
    rows = [_row("A", volume=0), _row("B", volume=1)]
    if not zero_first:
        rows.reverse()

    with pytest.raises(RuntimeError) as caught:
        _run(tmp_path, catalog_data, rows)

    assert caught.value.args == (E_NORM_NO_VARIANT,)


@pytest.mark.parametrize("code", [None, "UNKNOWN"])
def test_zero_volume_still_requires_a_known_norm(tmp_path, catalog_data, code):
    with pytest.raises(RuntimeError) as caught:
        _run(tmp_path, catalog_data, [_row(code=code)])

    assert caught.value.args == (E_NORM_MISSING,)


@pytest.mark.parametrize("measurement,unit", [("m", "km"), ("km", "km")])
def test_zero_volume_still_requires_matching_units(
    tmp_path, catalog_data, measurement, unit
):
    with pytest.raises(PlanningValidationError) as caught:
        _run(tmp_path, catalog_data, [_row(measurement=measurement, unit=unit)])

    assert caught.value.code == E_MEASUREMENT_MISMATCH


def test_zero_volume_work_remains_in_a_mixed_schedule(tmp_path, catalog_data):
    catalog_data["works"].append(
        {
            "work_id": "W-ACTIVE",
            "unit": "m",
            "variants": [
                {
                    "variant_id": "one-welder",
                    "crew": {"welder": 1},
                    "duration": {"basis": "fixed", "days": 3},
                }
            ],
        }
    )
    rows = [
        _row("A", volume=0),
        _row("B", volume=1, code="W-ACTIVE", edges=[("A", "FS", 2)]),
    ]

    result = _run(tmp_path, catalog_data, rows)

    assert [work.id for work in result.works] == ["A", "B"]
    zero, active = result.works
    assert zero.duration_days == 0
    assert zero.start == zero.finish
    assert zero.resources == []
    assert active.duration_days == 3
    assert active.start >= zero.finish + timedelta(days=2)
    assert len(result.edges) == 1
    assert result.edges[0].predecessor_id == "A"
    assert result.edges[0].successor_id == "B"
