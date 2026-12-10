"""Result storage and the large-project file mode.

`schedule_project_stored` is the inline path plus a stored copy when the deployment has a
result store. `schedule_project_file` is the large-project path: the schedule is stored and
the response is a compact card with a summary, never the schedule itself.
"""

import logging
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .config import E_RESULT_STORE_UNAVAILABLE, E_SCHEDULING_FAILED, PLANNING_FILE_MAX_ROWS
from .errors import PlanningRuntimeError
from .models import ScheduleProjectRequest, ScheduleResult
from .result_fields import ScheduleArtifact
from .result_store import load_result_store_config, publish_schedule
from .service import schedule_project

logger = logging.getLogger(__name__)

__all__ = ("ScheduleFileResponse", "schedule_summary", "schedule_project_stored", "schedule_project_file")


class ScheduleFileResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["planning-file-result/v1"] = "planning-file-result/v1"
    artifact: ScheduleArtifact
    summary: dict


def schedule_summary(result: ScheduleResult) -> dict:
    return {
        "work_count": len(result.works),
        "project_start_date": result.project_start_date.isoformat(),
        "project_end_date": result.project_end_date.isoformat(),
        "duration_days": (result.project_end_date - result.project_start_date).days,  # [start, end): as for a work
        "contractor_count": len(result.contractors),
        "algorithm": result.algorithm,
        "optimization_objective": result.optimization_objective,
        "contractor_size": result.contractor_size,
    }


def _raise_if_aborted(should_abort) -> None:
    if should_abort is not None and should_abort():
        logger.warning("[RESULT_STORE] — call aborted before completion")
        raise PlanningRuntimeError(E_SCHEDULING_FAILED)


def schedule_project_stored(
    request: ScheduleProjectRequest, *, environ=None, result_client=None, should_abort=None, **options
) -> ScheduleResult:
    """Inline schedule; with PLANNING_RESULT_BUCKET set it also carries `artifact`.

    A broken store configuration fails before the (long) calculation starts, and a failed
    write fails the call: a response that promises a link must not come without one.
    """
    config = load_result_store_config(environ)
    _raise_if_aborted(should_abort)
    result = schedule_project(request, environ=environ, **options)
    if config is None:
        logger.warning("[RESULT_STORE] — no PLANNING_RESULT_BUCKET; the result carries no artifact link")
        return result
    _raise_if_aborted(should_abort)
    return result.model_copy(
        update={"artifact": publish_schedule(result, config, s3_client=result_client, should_abort=should_abort)}
    )


def schedule_project_file(
    request: ScheduleProjectRequest, *, environ=None, result_client=None, should_abort=None, **options
) -> ScheduleFileResponse:
    """Large-project schedule (up to PLANNING_FILE_MAX_ROWS works): store it, return a card."""
    config = load_result_store_config(environ)
    if config is None:
        logger.warning("[RESULT_STORE] — file mode needs PLANNING_RESULT_BUCKET; refusing")
        raise PlanningRuntimeError(E_RESULT_STORE_UNAVAILABLE)
    _raise_if_aborted(should_abort)
    result = schedule_project(request, environ=environ, max_rows=PLANNING_FILE_MAX_ROWS, **options)
    _raise_if_aborted(should_abort)
    artifact = publish_schedule(result, config, s3_client=result_client, should_abort=should_abort)
    return ScheduleFileResponse(artifact=artifact, summary=schedule_summary(result))
