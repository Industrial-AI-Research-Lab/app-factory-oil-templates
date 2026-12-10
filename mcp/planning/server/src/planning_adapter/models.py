"""Public input/output models for the Planning MCP.

`ScheduleOptions`/`ScheduleProjectRequest` are the request contract; `ScheduleResult`
is the result contract (schema `1.1`), serialized to `docs/contracts/mcp/schedule.1.1.schema.json`.
Models are frozen and reject unknown fields, so the wire shape is the contract:
change fields deliberately and regenerate the contract file afterwards.
"""

from datetime import date, datetime, timezone
from typing import Any, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import PLANNING_MAX_CONTRACTORS
from .contractor_models import ContractorInfo, ContractorSpec, ResourceSpec
from .input_models import Edge, EnrichedUnit, PlanningEdge, PlanningRow, StructureItem
from .model_rules import reject_bool, require_finite, require_non_blank
from .result_fields import PlanningWarning, ResourceAssignment, ScheduleArtifact

__all__ = (
    "PlanningAlgorithm",
    "PlanningObjective",
    "ScheduleProjectRequest",
    "ContractorSize",
    "StructureItem",
    "Edge",
    "EnrichedUnit",
    "PlanningRow",
    "PlanningEdge",
    "ResourceAssignment",
    "ResourceSpec",
    "ContractorSpec",
    "ContractorInfo",
    "PlanningWarning",
    "ScheduleArtifact",
    "ScheduledWork",
    "ScheduleResult",
)

# `heft` uses SAMPO's JustInTimeTimeline (monotonic worker frontier, no gap backfilling — can inflate
# schedules 2-4x under resource contention). `heft_between` uses MomentumTimeline (supports backfilling
# into earlier idle resource gaps while preserving day-based FS/SS/FF dependencies via TemporalMomentum).
PlanningAlgorithm: TypeAlias = Literal["topological", "randomized_topological", "heft", "heft_between", "genetic"]
PlanningObjective: TypeAlias = Literal["min_time", "deadline", "resource_optimization"]
ContractorSize: TypeAlias = Literal["min", "mid", "max"]


class ScheduledWork(BaseModel):
    """Single scheduled work item."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    start: datetime
    finish: datetime
    duration_days: float
    resources: list[ResourceAssignment] = Field(default_factory=list)
    contractor: str | None = None
    contractor_id: str | None = None

    @field_validator("id", "name")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("start", "finish")
    @classmethod
    def _ensure_tz_aware(cls, value: datetime) -> datetime:
        """Attach UTC to naive datetimes for valid date-time output."""
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    @field_validator("duration_days", mode="before")
    @classmethod
    def _validate_duration(cls, value: Any) -> Any:
        reject_bool(value)
        require_finite(value)
        if isinstance(value, (int, float)) and value < 0:
            raise ValueError("must be >= 0")
        return value


class ScheduleResult(BaseModel):
    """Stable planning result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project_name: str
    project_start_date: date
    project_end_date: date | None = None
    schema_version: Literal["1.1"] = "1.1"
    contractors: list[ContractorInfo] = Field(default_factory=list)
    algorithm: PlanningAlgorithm
    optimization_objective: PlanningObjective
    execution_time: float
    contractor_size: ContractorSize | None = None
    works: list[ScheduledWork] = Field(default_factory=list)
    edges: list[PlanningEdge] = Field(default_factory=list)
    warnings: list[PlanningWarning] = Field(default_factory=list)
    sampo_dump: dict | None = None
    # Set only when the deployment configures a result store (PLANNING_RESULT_BUCKET);
    # the stored file itself is this result without this field.
    artifact: ScheduleArtifact | None = None

    @model_validator(mode="after")
    def _validate_integrity(self):
        # Deferred import: result_validation imports these models, so a module-level import would be a cycle.
        from .result_validation import validate_schedule

        return validate_schedule(self)

    @field_validator("project_name")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        return require_non_blank(value)

    @field_validator("execution_time", mode="before")
    @classmethod
    def _validate_execution_time(cls, value: Any) -> Any:
        reject_bool(value)
        require_finite(value)
        if isinstance(value, (int, float)) and value < 0:
            raise ValueError("must be >= 0")
        return value


class ScheduleOptions(BaseModel):
    """Source-independent scheduling options shared by URL and file inputs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    algorithm: PlanningAlgorithm
    optimization_objective: PlanningObjective
    genetic_generations: int | None = Field(default=None, ge=1, le=200)
    deadline: date | None = None
    contractors: list[ContractorSpec] | None = Field(default=None, max_length=PLANNING_MAX_CONTRACTORS)
    project_start_date: date | None = None
    contractor_size: ContractorSize = "mid"

    @field_validator("genetic_generations", mode="before")
    @classmethod
    def _validate_generations(cls, value: Any) -> Any:
        """Reject bool generations before coercion."""
        if value is None:
            return None
        return reject_bool(value)

    @model_validator(mode="after")
    def _validate_combinations(self) -> "ScheduleOptions":
        if self.contractors is not None:
            if not self.contractors:
                raise ValueError("contractors must not be empty")
            ids = [contractor.id for contractor in self.contractors]
            if len(ids) != len(set(ids)):
                raise ValueError("duplicate contractor ids")
        if self.genetic_generations is not None and self.algorithm != "genetic":
            raise ValueError("genetic_generations requires algorithm='genetic'")
        if self.optimization_objective == "deadline":
            if self.algorithm != "genetic":
                raise ValueError("objective 'deadline' requires algorithm='genetic'")
            if self.deadline is None:
                raise ValueError("deadline is required with objective='deadline'")
        elif self.deadline is not None:
            raise ValueError("deadline requires genetic algorithm with 'deadline'")
        return self


class ScheduleProjectRequest(ScheduleOptions):
    """URL-based request input."""

    csv_url: str

    @field_validator("csv_url")
    @classmethod
    def _validate_csv_url(cls, value: str) -> str:
        require_non_blank(value)
        if not value.strip().lower().startswith(("https://", "s3://")):
            raise ValueError("must use https:// or s3:// scheme")
        return value
