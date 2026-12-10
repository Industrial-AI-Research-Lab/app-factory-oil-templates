
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator


class ScheduleArtifact(BaseModel):
    """Reference to a stored schedule file. Never holds a signed or temporary URL."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    artifact_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    format: Literal["json"]
    uri: str = Field(pattern=r"^s3://")
    size_bytes: StrictInt = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    work_count: StrictInt = Field(ge=1, le=5000)


class ResourceAssignment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str
    count: StrictInt

    @field_validator("name")
    @classmethod
    def non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must be non-empty")
        return value

    @field_validator("count", mode="before")
    @classmethod
    def valid_count(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("must not be a boolean")
        if isinstance(value, (int, float)) and (not math.isfinite(value) or value < 0):
            raise ValueError("must be finite and >= 0")
        return value


class PlanningWarning(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    code: str
    activity_id: str | None = None
    field: str | None = None
    message: str

    @field_validator("code", "message")
    @classmethod
    def non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must be non-empty")
        return value
