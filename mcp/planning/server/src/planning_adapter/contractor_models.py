"""Public contractor pools; no SAMPO, storage, or environment access."""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from .config import (
    PLANNING_MAX_NAME_CHARS,
    PLANNING_MAX_RESOURCE_COUNT,
    PLANNING_MAX_RESOURCES_PER_CONTRACTOR,
)


def _printable(value: str) -> str:
    """Ids and names of a supplied pool reach the log: no control characters (a newline would forge a log line)."""
    if not value.isprintable():
        raise ValueError("must not contain control characters")
    return value


class ResourceSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=PLANNING_MAX_NAME_CHARS)
    count: StrictInt = Field(ge=0, le=PLANNING_MAX_RESOURCE_COUNT)

    @field_validator("name")
    @classmethod
    def non_blank(cls, value: str) -> str:
        if value != value.strip() or not value:
            raise ValueError("resource name must be non-empty and canonical")
        return _printable(value)


class ContractorInfo(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)

    @field_validator("id", "name")
    @classmethod
    def non_blank(cls, value: str) -> str:
        if value != value.strip() or not value:
            raise ValueError("contractor fields must be non-empty and canonical")
        return value


class ContractorSpec(ContractorInfo):
    """A pool supplied by the caller; unlike `ContractorInfo` (SAMPO's output) it is bounded and printable."""

    id: str = Field(min_length=1, max_length=PLANNING_MAX_NAME_CHARS)
    name: str = Field(min_length=1, max_length=PLANNING_MAX_NAME_CHARS)
    resources: list[ResourceSpec] = Field(min_length=1, max_length=PLANNING_MAX_RESOURCES_PER_CONTRACTOR)

    @field_validator("id", "name")
    @classmethod
    def printable(cls, value: str) -> str:
        return _printable(value)

    @model_validator(mode="after")
    def unique_resources(self) -> "ContractorSpec":
        names = [resource.name for resource in self.resources]
        if len(names) != len(set(names)):
            raise ValueError("duplicate resources")
        return self
