"""Catalog rules use small independently understood examples."""

import pytest
from planning_adapter.normative_catalog import (
    NormativeCatalog,
    admissible,
    duration_days,
    select_variant,
)
from pydantic import ValidationError


@pytest.mark.parametrize(
    "assigned,expected",
    [
        ({"welder": 2, "fitter": 1}, "v1"),
        ({"welder": 5, "fitter": 2}, "v2"),
        ({"welder": 2, "fitter": 0}, "v3"),
        ({"welder": 1, "fitter": 5}, None),
        ({}, None),
        ({"welder": 3, "fitter": 2, "crane": 4}, "v2"),
    ],
    ids=["exact", "oversupply", "no-fitter", "no-match", "empty", "unrelated-resource"],
)
def test_selection_rules(normative_catalog, assigned, expected):
    selected = select_variant(normative_catalog.works[0].variants, assigned, volume=100)

    assert (selected.variant_id if selected else None) == expected


def test_tie_breaks_on_time_then_variant_id(catalog_data):
    crew = {"welder": 2}
    catalog_data["works"][0]["variants"] = [
        {"variant_id": "b", "crew": crew, "duration": {"basis": "fixed", "days": 4}},
        {"variant_id": "a", "crew": crew, "duration": {"basis": "fixed", "days": 4}},
        {"variant_id": "c", "crew": crew, "duration": {"basis": "fixed", "days": 3}},
    ]
    variants = NormativeCatalog.model_validate(catalog_data).works[0].variants
    assert select_variant(variants, crew, volume=10).variant_id == "c"

    catalog_data["works"][0]["variants"][2]["duration"]["days"] = 4
    variants = NormativeCatalog.model_validate(catalog_data).works[0].variants
    assert select_variant(variants, crew, volume=10).variant_id == "a"


@pytest.mark.parametrize(
    "variant_id,volume,expected",
    [
        ("v1", 100, 5),
        ("v2", 100, 3),
        ("v3", 100, 9),
        ("v1", 1, 1),
        ("v3", 1, 9),
        ("v1", 0, 0),
    ],
)
def test_durations_are_whole_days(normative_catalog, variant_id, volume, expected):
    variants = {
        variant.variant_id: variant for variant in normative_catalog.works[0].variants
    }

    assert duration_days(variants[variant_id], volume) == expected


def test_exact_crew_is_admissible_but_a_missing_resource_is_not(normative_catalog):
    variant = normative_catalog.works[0].variants[0]

    assert admissible(variant, {"welder": 2, "fitter": 1})
    assert not admissible(variant, {"welder": 2})


@pytest.mark.parametrize(
    "mutate",
    [
        lambda data: data["works"].append(data["works"][0]),
        lambda data: data["works"][0]["variants"].append(
            data["works"][0]["variants"][0]
        ),
        lambda data: data["works"][0]["variants"][0].update(crew={}),
        lambda data: data["works"][0]["variants"][0].update(crew={"welder": -1}),
        lambda data: data["works"][0]["variants"][0].update(crew={"welder": 1.5}),
        lambda data: data["works"][0]["variants"][0]["duration"].update(days=-1),
        lambda data: data["works"][0]["variants"][0]["duration"].update(
            basis="quadratic"
        ),
        lambda data: data.update(schema="normative-catalog/v2"),
        lambda data: data["works"][0].update(extra=1),
        lambda data: data.update(catalog_id="   "),
        lambda data: data.update(version="\t"),
        lambda data: data["works"][0].update(work_id=" W-PIPE-WELD"),
        lambda data: data["works"][0].update(work_id="W-PIPE-WELD\n"),
        lambda data: data["works"][0].update(unit="   "),
        lambda data: data["works"][0]["variants"][0].update(variant_id="   "),
        lambda data: data["works"][0]["variants"][1].update(variant_id=" v1 "),
        lambda data: data["works"][0]["variants"][0].update(applies_when={"unit": "m"}),
    ],
    ids=[
        "duplicate-work",
        "duplicate-variant",
        "empty-crew",
        "negative-crew",
        "fractional-crew",
        "negative-days",
        "unknown-basis",
        "unknown-schema",
        "extra-field",
        "blank-catalog-id",
        "blank-version",
        "padded-work-id",
        "newline-work-id",
        "blank-unit",
        "blank-variant-id",
        "padded-duplicate-variant-id",
        "unknown-applies-when-key",
    ],
)
def test_invalid_catalogs_are_rejected(catalog_data, mutate):
    mutate(catalog_data)

    with pytest.raises(ValidationError):
        NormativeCatalog.model_validate(catalog_data)


def test_supported_applies_when_keys_are_accepted(catalog_data):
    catalog_data["works"][0]["variants"][0]["applies_when"] = {
        "code": "W-PIPE-WELD",
        "name": "Pipe welding",
        "category": "Pipes",
        "measurement": "m",
    }
    parsed = NormativeCatalog.model_validate(catalog_data)
    assert set(parsed.works[0].variants[0].applies_when) == {"code", "name", "category", "measurement"}


def test_duration_days_preserves_decimal_precision_on_exact_and_fractional_products():
    from planning_adapter.normative_catalog import Variant, duration_days

    variant = Variant.model_validate(
        {"variant_id": "v1", "crew": {"welder": 1}, "duration": {"basis": "per_unit", "days": 0.07}}
    )
    assert duration_days(variant, 100) == 7
    assert duration_days(variant, 100.01) == 8
