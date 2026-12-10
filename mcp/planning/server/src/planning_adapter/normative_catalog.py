"""Normative catalog: data model, crew selection and loading from file.

Only load_catalog does I/O.
"""

import json
import logging
import math
import os
from collections.abc import Mapping
from decimal import Decimal, ROUND_CEILING
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator, model_validator

from .config import E_NORM_CATALOG_INVALID, PLANNING_MAX_CATALOG_BYTES, PLANNING_NORMATIVE_CATALOG
from .errors import PlanningRuntimeError

__all__ = ("NormativeCatalog", "Variant", "WorkNorm", "admissible", "duration_days", "load_catalog", "select_variant")

logger = logging.getLogger(__name__)


class _TooLarge(ValueError):
    """The catalog file is over PLANNING_MAX_CATALOG_BYTES."""


def _unusable_reason(exc: Exception) -> str:
    """Fixed reason for a failed catalog load; the path and content never reach the log."""
    if isinstance(exc, FileNotFoundError):
        return "not_found"
    if isinstance(exc, PermissionError):
        return "not_readable"
    if isinstance(exc, _TooLarge):
        return "too_large"
    if isinstance(exc, json.JSONDecodeError):
        return "invalid_json"
    if isinstance(exc, ValidationError):
        return "invalid_schema"
    return "io_error" if isinstance(exc, OSError) else "invalid"


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


_APPLIES_WHEN_KEYS = frozenset({"code", "name", "category", "measurement"})


class Duration(_Record):
    basis: Literal["fixed", "per_unit"]
    days: float = Field(ge=0)

    @field_validator("days")
    @classmethod
    def finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("days must be finite")
        return value


class Variant(_Record):
    variant_id: str = Field(min_length=1)
    crew: dict[str, StrictInt]
    duration: Duration
    applies_when: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_crew(self):
        if not self.variant_id.strip():
            raise ValueError("blank variant_id")
        if not set(self.applies_when) <= _APPLIES_WHEN_KEYS:
            raise ValueError("unsupported applies_when key")
        if not self.crew or any(not name.strip() or count < 0 for name, count in self.crew.items()):
            raise ValueError("crew needs named resources with non-negative counts")
        if not any(self.crew.values()):
            raise ValueError("crew must contain at least one worker")
        return self


class WorkNorm(_Record):
    work_id: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    variants: list[Variant] = Field(min_length=1)
    # Used only for the semantic mapping reference list; selection ignores them.
    name: str | None = None
    category: str | None = None

    @model_validator(mode="after")
    def unique_variants(self):
        if self.work_id != self.work_id.strip():
            raise ValueError("padded work_id")
        if not self.unit.strip():
            raise ValueError("blank unit")
        ids = [variant.variant_id.strip() for variant in self.variants]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate variant_id")
        return self


class NormativeCatalog(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    schema_name: Literal["normative-catalog/v1"] = Field(alias="schema")
    catalog_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    works: list[WorkNorm]
    resource_names: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_works(self):
        if not self.catalog_id.strip() or not self.version.strip():
            raise ValueError("blank catalog header")
        ids = [work.work_id for work in self.works]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate work_id")
        return self


def applicable(variants: list[Variant], context: Mapping[str, str]) -> list[Variant]:
    return [v for v in variants if all(context.get(key) == value for key, value in v.applies_when.items())]


def admissible(variant: Variant, assigned: Mapping[str, int]) -> bool:
    """True when every crew count is at most the assigned count; an unassigned resource counts as 0.

    Non-strict on purpose: a crew that exactly matches the assignment must stay usable, otherwise the largest
    catalog variant could never be chosen.
    """
    return all(count <= assigned.get(name, 0) for name, count in variant.crew.items())


def _excess(variant: Variant, assigned: Mapping[str, int]) -> float:
    return sum((count - variant.crew.get(name, 0)) / max(count, 1) for name, count in assigned.items())


def duration_days(variant: Variant, volume: float) -> int:
    """Days * volume for per_unit, days for fixed, rounded up; 0 if volume <= 0, else at least 1."""
    if volume <= 0:
        return 0
    base = Decimal(str(variant.duration.days))
    days = base * Decimal(str(volume)) if variant.duration.basis == "per_unit" else base
    return max(1, int(days.to_integral_value(rounding=ROUND_CEILING)))


def select_variant(variants: list[Variant], assigned: Mapping[str, int], volume: float) -> Variant | None:
    """Admissible variant with the least excess, then fewer days, then smaller variant_id; None if none fits."""
    fitting = [v for v in variants if admissible(v, assigned)]
    if not fitting:
        return None
    return min(fitting, key=lambda v: (_excess(v, assigned), duration_days(v, volume), v.variant_id))


_CACHED: dict[tuple, "NormativeCatalog"] = {}  # at most one entry: a deployment has one catalog file


def load_catalog(environ: Mapping[str, str] | None = None) -> NormativeCatalog:
    """Catalog from the file named in PLANNING_NORMATIVE_CATALOG.

    The parsed catalog is reused while the file's path, size, mtime and inode are unchanged; failures are not cached.
    An unset variable and a missing, oversized or invalid file raise E_NORM_CATALOG_INVALID.
    """
    path = (environ if environ is not None else os.environ).get(PLANNING_NORMATIVE_CATALOG, "").strip()
    if not path:
        logger.warning("[NORM] reason=unset -- normative catalog is not configured: %s", E_NORM_CATALOG_INVALID)
        raise PlanningRuntimeError(E_NORM_CATALOG_INVALID)
    try:
        status = os.stat(path)
        if status.st_size > PLANNING_MAX_CATALOG_BYTES:
            raise _TooLarge()
        key = (path, status.st_size, status.st_mtime_ns, status.st_ino)
        cached = _CACHED.get(key)
        if cached is not None:
            return cached
        with open(path, "rb") as handle:
            catalog = NormativeCatalog.model_validate(json.loads(handle.read()))
        _CACHED.clear()
        _CACHED[key] = catalog
        return catalog
    except (OSError, ValueError, ValidationError) as exc:
        # Path and content must reach neither the client nor the log; only a fixed reason and the class.
        logger.warning(
            "[NORM] reason=%s error_type=%s -- configured normative catalog could not be loaded: %s",
            _unusable_reason(exc),
            type(exc).__name__,
            E_NORM_CATALOG_INVALID,
        )
        raise PlanningRuntimeError(E_NORM_CATALOG_INVALID) from None
