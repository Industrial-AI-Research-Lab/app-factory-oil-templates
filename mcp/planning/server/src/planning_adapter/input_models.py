"""Input-side models of the Planning contract: CSV rows, enrichment and normalized edges.

Models are frozen and reject unknown fields, like the rest of the public contract in `models.py`.
"""

from typing import Any, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from .model_rules import reject_bool, require_finite, require_non_blank

__all__ = ("StructureItem", "Edge", "EnrichedUnit", "PlanningRow", "PlanningEdge")

StructureItem: TypeAlias = tuple[str, str, StrictInt, StrictInt]
Edge: TypeAlias = tuple[str, Literal["FS", "SS", "FF", "SF"], StrictInt]


class EnrichedUnit(BaseModel):
    """Optional semantic enrichment trace."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str | None = None
    name: str | None = None
    measurement: str | None = None
    category: str | None = None
    distance: float | None = None
    rank: int | None = None

    @field_validator("distance", mode="before")
    @classmethod
    def _validate_distance(cls, value: Any) -> Any:
        """Reject bool and non-finite distance."""
        if value is None:
            return None
        reject_bool(value)
        require_finite(value)
        return value

    @field_validator("rank", mode="before")
    @classmethod
    def _validate_rank(cls, value: Any) -> Any:
        """Reject bool rank before coercion."""
        if value is None:
            return None
        reject_bool(value)
        return value


class PlanningRow(BaseModel):
    """Single planning input row, structurally compatible with CSV CsvRow."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    activity_id: str
    activity_name: str
    volume: float
    measurement: str
    structure: list[StructureItem] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    enriched: EnrichedUnit | None = None

    @field_validator("activity_id", "activity_name", "measurement")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        """Reject blank strings."""
        return require_non_blank(value)

    @field_validator("volume", mode="before")
    @classmethod
    def _validate_volume(cls, value: Any) -> Any:
        """Reject bool and non-finite/negative volume."""
        reject_bool(value)
        require_finite(value)
        if isinstance(value, (int, float)) and value < 0:
            raise ValueError("must be >= 0")
        return value


class PlanningEdge(BaseModel):
    """Normalized internal edge after validation, before graph build."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    predecessor_id: str
    successor_id: str
    connection_type: Literal["FS", "SS", "FF"]
    lag: int

    @field_validator("predecessor_id", "successor_id")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        """Reject blank strings."""
        return require_non_blank(value)

    @field_validator("lag", mode="before")
    @classmethod
    def _validate_lag(cls, value: Any) -> Any:
        """Reject bool lag before coercion."""
        reject_bool(value)
        return value
