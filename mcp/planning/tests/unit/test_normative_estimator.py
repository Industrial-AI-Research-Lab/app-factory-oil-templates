"""The estimator preserves catalog units, durations and feasible crews."""

import logging
from types import SimpleNamespace

import pytest
from planning_adapter.config import E_MEASUREMENT_MISMATCH, E_NORM_MISSING
from planning_adapter.errors import PlanningRuntimeError, PlanningValidationError
from planning_adapter.normative_catalog import NormativeCatalog
import planning_adapter.normative_estimator as estimator_module
from planning_adapter.normative_estimator import NormativeWorkEstimator
from sampo.schemas import Worker


def unit(code="W-PIPE-WELD", volume=100, name="Weld", measurement="m"):
    return SimpleNamespace(
        model_name={
            "code": code,
            "name": name,
            "category": "",
            "measurement": measurement,
        },
        name=name,
        volume=volume,
    )


def workers(**counts):
    return [Worker(id=name, name=name, count=count) for name, count in counts.items()]


@pytest.mark.parametrize(
    "crew,days",
    [
        ({"welder": 2, "fitter": 1}, 5),
        ({"welder": 3, "fitter": 2}, 3),
        ({"welder": 2}, 9),
    ],
)
def test_estimate_time_uses_the_selected_variant(normative_catalog, crew, days):
    estimator = NormativeWorkEstimator(normative_catalog, wide_bounds=True)

    assert estimator.estimate_time(unit(), workers(**crew)).value == days
    assert not estimator.unmatched


def test_no_fitting_variant_is_infeasible_not_zero(normative_catalog):
    estimator = NormativeWorkEstimator(normative_catalog)

    result = estimator.estimate_time(unit(), workers(welder=1))

    assert result.is_inf()
    assert result.value != 0
    assert estimator.unmatched == {"W-PIPE-WELD"}


def test_zero_volume_and_service_works_take_no_time(normative_catalog):
    estimator = NormativeWorkEstimator(normative_catalog)

    assert estimator.estimate_time(unit(volume=0), []).value == 0
    assert (
        estimator.estimate_time(unit(code="", name="start of project"), []).value == 0
    )
    assert estimator.find_work_resources({"name": "finish of project"}, 1) == []


def test_unknown_work_is_a_missing_norm(normative_catalog):
    estimator = NormativeWorkEstimator(normative_catalog)

    with pytest.raises(PlanningRuntimeError, match=E_NORM_MISSING):
        estimator.estimate_time(unit(code="W-UNKNOWN"), workers(welder=2))
    with pytest.raises(PlanningRuntimeError, match=E_NORM_MISSING):
        estimator.find_work_resources({"code": "", "name": "unknown"}, 1)


@pytest.mark.parametrize(
    "wide_bounds,expected",
    [(False, [("welder", 2, 2)]), (True, [("fitter", 0, 2), ("welder", 2, 3)])],
    ids=["base-variant", "all-variants"],
)
def test_resource_bounds_follow_the_requested_variant_policy(
    normative_catalog, wide_bounds, expected
):
    estimator = NormativeWorkEstimator(normative_catalog, wide_bounds=wide_bounds)

    requirements = estimator.find_work_resources(unit().model_name, 100)

    assert [
        (item.kind, item.min_count, item.max_count) for item in requirements
    ] == expected


@pytest.mark.parametrize("wide_bounds", [False, True])
def test_zero_volume_has_no_worker_requirements(normative_catalog, wide_bounds):
    estimator = NormativeWorkEstimator(normative_catalog, wide_bounds=wide_bounds)

    requirements = estimator.find_work_resources(unit().model_name, 0)

    assert requirements == []


def test_resource_bounds_do_not_make_an_infeasible_combination_valid(catalog_data):
    catalog_data["works"][0]["variants"] = [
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
    estimator = NormativeWorkEstimator(
        NormativeCatalog.model_validate(catalog_data), wide_bounds=True
    )

    requirements = estimator.find_work_resources(unit().model_name, 100)
    assert {item.kind: (item.min_count, item.max_count) for item in requirements} == {
        "fitter": (0, 3),
        "welder": (0, 2),
    }
    assert estimator.estimate_time(unit(), workers(welder=0, fitter=0)).is_inf()
    assert estimator.estimate_time(unit(), workers(welder=2, fitter=0)).value == 3


def test_recreated_estimator_has_equivalent_behavior(normative_catalog):
    original = NormativeWorkEstimator(normative_catalog, wide_bounds=True)
    estimator_type, arguments = original.get_recreate_info()
    restored = estimator_type(*arguments)

    assert restored.estimate_time(unit(), workers(welder=3, fitter=2)).value == 3


@pytest.mark.parametrize("measurement", ["km", "M", "", None])
def test_mismatched_units_are_refused_without_implicit_conversion(
    normative_catalog, measurement
):
    estimator = NormativeWorkEstimator(normative_catalog)
    work = unit(measurement=measurement)

    with pytest.raises(PlanningValidationError) as refused:
        estimator.find_work_resources(work.model_name, work.volume)
    assert refused.value.code == E_MEASUREMENT_MISMATCH
    with pytest.raises(PlanningValidationError):
        estimator.estimate_time(work, workers(welder=2))


def test_unit_mismatch_diagnostics_identify_the_work_without_private_input(
    normative_catalog, caplog
):
    estimator = NormativeWorkEstimator(normative_catalog)
    work = unit(measurement="km")

    with caplog.at_level("WARNING"), pytest.raises(PlanningValidationError):
        estimator.find_work_resources(work.model_name, work.volume)

    warnings = [r for r in caplog.records if r.name == estimator_module.logger.name and r.levelno == logging.WARNING]
    assert [r.args[0] for r in warnings] == ["W-PIPE-WELD"]
    assert "km" not in caplog.text


def test_whitespace_around_a_valid_unit_is_accepted(normative_catalog):
    estimator = NormativeWorkEstimator(normative_catalog)

    assert estimator.find_work_resources(unit(measurement=" m ").model_name, 100)


def test_pool_check_is_per_variant_not_per_kind(normative_catalog):
    """Fixture variants: welder2+fitter1, welder3+fitter2, welder2. A pool of welder1+fitter2 fits none of them,
    although the per-kind minimum over variants (welder 2, fitter 1) would look satisfied."""
    estimator = NormativeWorkEstimator(normative_catalog, wide_bounds=True)
    assert estimator.works_without_fitting_variant(["W-PIPE-WELD"], [{"welder": 1, "fitter": 2}]) == ["W-PIPE-WELD"]
    assert estimator.works_without_fitting_variant(["W-PIPE-WELD"], [{"welder": 2, "fitter": 0}]) == []
    assert estimator.works_without_fitting_variant(["W-PIPE-WELD"], [{"welder": 1}, {"welder": 3, "fitter": 2}]) == []


def test_pool_check_leaves_unknown_codes_to_the_missing_norm_error(normative_catalog):
    estimator = NormativeWorkEstimator(normative_catalog, wide_bounds=True)
    assert estimator.works_without_fitting_variant(["UNKNOWN"], [{}]) == []


def test_pool_check_filters_variants_by_applies_when(catalog_data):
    catalog_data["works"][0]["variants"] = [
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
            "applies_when": {"category": "Large"},
        },
    ]
    estimator = NormativeWorkEstimator(NormativeCatalog.model_validate(catalog_data), wide_bounds=True)
    large_context = {"code": "W-PIPE-WELD", "name": "Pipe welding", "category": "Large", "measurement": "m"}
    small_context = {**large_context, "category": "Small"}
    assert estimator.works_without_fitting_variant([large_context], [{"welder": 2}]) == ["W-PIPE-WELD"]
    assert estimator.works_without_fitting_variant([small_context], [{"welder": 2}]) == []


def test_fixed_crew_mode_uses_the_same_base_variant_for_resources_and_duration(catalog_data):
    catalog_data["works"][0]["variants"] = [
        {"variant_id": "a", "crew": {"welder": 2}, "duration": {"basis": "fixed", "days": 4}},
        {"variant_id": "c", "crew": {"welder": 2}, "duration": {"basis": "fixed", "days": 3}},
    ]
    estimator = NormativeWorkEstimator(NormativeCatalog.model_validate(catalog_data), wide_bounds=False)
    reqs = estimator.find_work_resources(unit().model_name, 100)
    assert [(r.kind, r.min_count, r.max_count, r.volume.value) for r in reqs] == [("welder", 2, 2, 8)]
    assert estimator.estimate_time(unit(), workers(welder=2)).value == 4


@pytest.mark.parametrize("work_name", ["finish of project", "start of project", "finish of project_stage_1"])
def test_real_work_with_service_like_name_keeps_its_norm(normative_catalog, work_name):
    estimator = NormativeWorkEstimator(normative_catalog)
    real = unit(code="W-PIPE-WELD", name=work_name, volume=100)
    assert estimator.find_work_resources(real.model_name, 100) != []
    assert estimator.estimate_time(real, workers(welder=2)).value == 9
