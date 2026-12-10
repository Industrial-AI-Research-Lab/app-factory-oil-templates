"""Planning adapter connecting the local core, SAMPO, and MCP transport.

This package is the public integration boundary for the Planning MCP. It owns
request/result models, configuration constants, source loading, the normative
catalog, graph construction, and scheduling orchestration. It never imports
FastMCP or the transport package.
"""

from .config import (
    E_INTERNAL,
    E_OPTIONS_INVALID,
    E_SCHEDULING_FAILED,
    E_URL_INVALID,
)
from .models import (
    ContractorInfo,
    ContractorSpec,
    ResourceSpec,
    ContractorSize,
    Edge,
    EnrichedUnit,
    PlanningAlgorithm,
    PlanningEdge,
    PlanningObjective,
    PlanningRow,
    PlanningWarning,
    ResourceAssignment,
    ScheduleProjectRequest,
    ScheduleResult,
    ScheduledWork,
    StructureItem,
)
from .file_mode import ScheduleFileResponse, schedule_project_file, schedule_project_stored
from .result_fields import ScheduleArtifact
from .service import generate_contractor, schedule_project

__all__ = (
    "ScheduleArtifact",
    "ScheduleFileResponse",
    "schedule_project_file",
    "schedule_project_stored",
    "ContractorInfo",
    "ContractorSpec",
    "ResourceSpec",
    "generate_contractor",
    "ContractorSize",
    "E_INTERNAL",
    "E_OPTIONS_INVALID",
    "E_SCHEDULING_FAILED",
    "E_URL_INVALID",
    "Edge",
    "EnrichedUnit",
    "PlanningAlgorithm",
    "PlanningEdge",
    "PlanningObjective",
    "PlanningRow",
    "PlanningWarning",
    "ResourceAssignment",
    "ScheduleProjectRequest",
    "ScheduleResult",
    "ScheduledWork",
    "StructureItem",
    "schedule_project",
)
