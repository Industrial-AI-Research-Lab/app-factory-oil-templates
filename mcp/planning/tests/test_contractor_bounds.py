"""Bounds of a caller-supplied contractor pool, and no control characters in what reaches the log.

A caller (possibly an LLM) supplies the pool. Its ids reach the log (`[CONTRACTOR] id=...`), where a newline could forge a
log line; its counts and lists reach SAMPO, so both need size bounds.
"""


import pytest
from pydantic import ValidationError


from planning_adapter.config import (  # noqa: E402
    PLANNING_MAX_CONTRACTORS,
    PLANNING_MAX_NAME_CHARS,
    PLANNING_MAX_RESOURCE_COUNT,
    PLANNING_MAX_RESOURCES_PER_CONTRACTOR,
)
from planning_adapter.contractor_models import ContractorSpec, ResourceSpec  # noqa: E402
from planning_adapter.models import ScheduleOptions  # noqa: E402


def spec(identifier="alpha", name="Alpha", resources=None):
    return ContractorSpec(id=identifier, name=name, resources=resources or [ResourceSpec(name="welder", count=2)])


def options(contractors):
    return ScheduleOptions(algorithm="heft", optimization_objective="min_time", contractors=contractors)


@pytest.mark.parametrize("field", ["id", "name"])
@pytest.mark.parametrize("bad", ["a\nb", "a\rb", "tab\there", "nul\x00", "esc\x1b[31m"])
def test_a_control_character_in_an_id_or_name_is_rejected(field, bad):
    with pytest.raises(ValidationError, match="control characters"):
        spec(**{"identifier" if field == "id" else "name": bad})


def test_a_control_character_in_a_resource_name_is_rejected():
    with pytest.raises(ValidationError, match="control characters"):
        ResourceSpec(name="wel\nder", count=1)


def test_ordinary_unicode_names_are_still_accepted():
    assert (
        spec("подрядчик-1", "Альфа, филиал «Север»", [ResourceSpec(name="Сварщик 6 разряда", count=3)]).id
        == "подрядчик-1"
    )


def test_every_bound_accepts_its_limit_and_refuses_one_more():
    spec("x" * PLANNING_MAX_NAME_CHARS, "y" * PLANNING_MAX_NAME_CHARS)
    with pytest.raises(ValidationError):
        spec("x" * (PLANNING_MAX_NAME_CHARS + 1))
    with pytest.raises(ValidationError):
        spec(name="y" * (PLANNING_MAX_NAME_CHARS + 1))
    ResourceSpec(name="w", count=PLANNING_MAX_RESOURCE_COUNT)
    with pytest.raises(ValidationError):
        ResourceSpec(name="w", count=PLANNING_MAX_RESOURCE_COUNT + 1)
    many = [ResourceSpec(name=f"r{i}", count=1) for i in range(PLANNING_MAX_RESOURCES_PER_CONTRACTOR)]
    spec(resources=many)
    with pytest.raises(ValidationError):
        spec(resources=[*many, ResourceSpec(name="one-more", count=1)])
    options([spec(f"c{i}") for i in range(PLANNING_MAX_CONTRACTORS)])
    with pytest.raises(ValidationError):
        options([spec(f"c{i}") for i in range(PLANNING_MAX_CONTRACTORS + 1)])
