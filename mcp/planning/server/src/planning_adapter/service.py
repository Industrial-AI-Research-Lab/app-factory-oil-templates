"""Single deterministic `schedule_project` entry point over the adapters.

Pipeline order: options, start date, CSV rows, normative catalog, estimator,
work graph, scheduler, then conversion to the `ScheduleResult` contract.
"""

import logging
import time
from collections.abc import Mapping
from datetime import date, datetime
from typing import Callable

from .config import (
    CONTRACTOR_SCALERS,
    DEFAULT_CONTRACTOR_SIZE,
    DEFAULT_INCLUDE_SAMPO_DUMP,
    DEFAULT_PROJECT_NAME,
    E_INTERNAL,
    E_NORM_NO_VARIANT,
    E_OPTIONS_INVALID,
    E_SCHEDULING_FAILED,
)
from .errors import PlanningRuntimeError, PlanningValidationError
from .graph_adapter import build_work_graph, work_context
from .input_loader import load_planning_rows
from .models import ScheduleProjectRequest, ScheduleOptions, ScheduleResult
from .scheduler_adapter import capture_auto_contractor_pools, run_scheduling_pipeline
from .schedule_conversion import convert_works as _convert_works, is_domain_error as _is_domain_error
from .schedule_diagnostics import diagnose_schedule
from .gantt import finish_result
from .normative_catalog import load_catalog
from .normative_estimator import NormativeWorkEstimator

__all__ = ("schedule_project", "generate_contractor")

logger = logging.getLogger(__name__)


def _is_infinite(scheduled: object) -> bool:
    try:
        return bool(scheduled.schedule.execution_time.is_inf())
    except Exception:
        return False


def _resolve_start_date(start: date | None, provider: Callable[[], date] | None) -> date:
    """Explicit start date, else the provider's, else today; bad values raise an `E_*` error."""
    if start is not None:
        if type(start) is not date:
            raise PlanningValidationError(E_OPTIONS_INVALID, "invalid start date") from None
        return start
    if provider is not None:
        try:
            resolved = provider()
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        if type(resolved) is not date:
            raise RuntimeError(E_INTERNAL) from None
        return resolved
    return date.today()


def _resolve_scaler(contractor_size: str) -> int:
    try:
        return CONTRACTOR_SCALERS[contractor_size]
    except Exception:
        raise PlanningValidationError(E_OPTIONS_INVALID, "invalid contractor size") from None


def _validate_options(size: str, name: str, dump: bool) -> None:
    if not isinstance(size, str) or size not in CONTRACTOR_SCALERS:
        raise PlanningValidationError(E_OPTIONS_INVALID, "invalid contractor size") from None
    if not isinstance(name, str) or not name.strip():
        raise PlanningValidationError(E_OPTIONS_INVALID, "invalid project name") from None
    if type(dump) is not bool:
        raise PlanningValidationError(E_OPTIONS_INVALID, "invalid dump flag") from None


def schedule_project(
    request: ScheduleProjectRequest, *, environ=None, s3_client=None, **options
) -> ScheduleResult:
    if not isinstance(request, ScheduleProjectRequest):
        raise PlanningRuntimeError(E_INTERNAL)
    _validate_options(
        options.get("contractor_size", request.contractor_size),
        options.get("project_name", DEFAULT_PROJECT_NAME),
        options.get("include_sampo_dump", DEFAULT_INCLUDE_SAMPO_DUMP),
    )
    try:
        row_limit = options.get("max_rows")
        extra = {} if row_limit is None else {"max_rows": row_limit}
        rows = load_planning_rows(
            request.csv_url, environ=environ, s3_client=s3_client, **extra
        )
        return schedule_rows(request, rows, environ=environ, **options)
    except (ValueError, RuntimeError) as exc:
        if _is_domain_error(exc):
            raise
        logger.error("[PLANNING_MCP] op=load — failed error_type=%s", type(exc).__name__)
        raise PlanningRuntimeError(E_INTERNAL) from None
    except Exception as exc:
        logger.error("[PLANNING_MCP] op=load — failed error_type=%s", type(exc).__name__)
        raise PlanningRuntimeError(E_INTERNAL) from None


def schedule_rows(
    request: ScheduleOptions,
    rows,
    *,
    max_rows=None,
    environ: Mapping[str, str] | None = None,
    contractor_size: str | None = None,
    project_name: str = DEFAULT_PROJECT_NAME,
    project_start_date: date | None = None,
    start_date_provider: Callable[[], date] | None = None,
    include_sampo_dump: bool = DEFAULT_INCLUDE_SAMPO_DUMP,
) -> ScheduleResult:
    """Run the full pipeline and return the schedule result.

    All five algorithms and three objectives flow through
    `run_scheduling_pipeline`; works keep deterministic input order.
    Failures surface as safe `E_*` codes.
    """
    try:
        if not isinstance(request, ScheduleOptions):
            raise RuntimeError(E_INTERNAL) from None
        logger.info(
            "[PLANNING_MCP][ADAPTER] op=schedule_project algorithm=%s objective=%s -- start",
            request.algorithm,
            request.optimization_objective,
        )
        contractor_size = request.contractor_size if contractor_size is None else contractor_size
        _validate_options(contractor_size, project_name, include_sampo_dump)
        start = request.project_start_date if project_start_date is None else project_start_date
        start_date = _resolve_start_date(start, start_date_provider)
        scaler = _resolve_scaler(contractor_size)
        started = time.perf_counter()
        estimator = NormativeWorkEstimator(load_catalog(environ), wide_bounds=request.algorithm == "genetic")
        built = (
            build_work_graph(rows, estimator)
            if max_rows is None
            else build_work_graph(rows, estimator, max_rows=max_rows)
        )
        if request.algorithm == "genetic" and request.contractors is not None:
            pools = [{resource.name: resource.count for resource in spec.resources} for spec in request.contractors]
            # Zero-volume works need no crew; graph building already validated every norm and unit.
            contexts = [work_context(row) for row in rows if row.volume > 0]
            missing = estimator.works_without_fitting_variant(contexts, pools)
            if missing:
                logger.warning("[NORM] algorithm=genetic works=%d -- no catalog variant fits any supplied pool", len(missing))
                raise PlanningRuntimeError(E_NORM_NO_VARIANT)
        with capture_auto_contractor_pools() as auto_pools:
            scheduled = run_scheduling_pipeline(built.work_graph, estimator, request, start_date, scaler)
        # Only an infinite schedule means an assignment had no variant; a random
        # search may visit unmatched sets and still return a finite schedule.
        if estimator.unmatched and _is_infinite(scheduled):
            logger.warning("[NORM] algorithm=%s -- no catalog variant fits the scheduled assignment", request.algorithm)
            raise PlanningRuntimeError(E_NORM_NO_VARIANT)
        names = {row.activity_id: row.activity_name for row in rows}
        start_datetime = datetime(start_date.year, start_date.month, start_date.day)
        works = _convert_works(scheduled, built.activity_ids, names, start_datetime)
        from .temporal_dependencies import validate_dependency_dates

        validate_dependency_dates(works, built.edges)
        warnings = diagnose_schedule(
            works,
            built.edges,
            algorithm=request.algorithm,
            project_start_date=start_date,
            auto_contractor_pools=auto_pools or None,
        )
        dump_dict: dict | None = None
        if include_sampo_dump:
            dump = getattr(scheduled, "dumpd", None)
            if not callable(dump):
                raise RuntimeError(E_INTERNAL) from None
            try:
                produced = dump()
            except Exception:
                raise RuntimeError(E_INTERNAL) from None
            if not isinstance(produced, dict):
                raise RuntimeError(E_INTERNAL) from None
            dump_dict = produced
        elapsed = float(time.perf_counter() - started)
        try:
            result = dict(
                project_name=project_name,
                project_start_date=start_date,
                algorithm=request.algorithm,
                optimization_objective=request.optimization_objective,
                execution_time=elapsed,
                contractor_size=contractor_size if request.contractors is None else None,
                works=works,
                edges=list(built.edges),
                warnings=warnings,
                sampo_dump=dump_dict,
            )
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        result = finish_result(result, request.contractors)
        if request.deadline is not None and result.project_end_date > request.deadline:
            logger.warning(
                "[PLANNING_MCP][ADAPTER] deadline=%s finish=%s -- calculated schedule exceeds requested deadline",
                request.deadline,
                result.project_end_date,
            )
            raise PlanningRuntimeError(E_SCHEDULING_FAILED)
        logger.info(
            "[PLANNING_MCP][ADAPTER] op=schedule_project -- finished works=%d elapsed=%.1fs",
            len(works),
            elapsed,
        )
        return result
    except ValueError as exc:
        if _is_domain_error(exc):
            raise
        logger.error("[PLANNING_MCP][ADAPTER] op=schedule_project -- failed error_type=%s", type(exc).__name__)
        raise RuntimeError(E_INTERNAL) from None
    except RuntimeError as exc:
        if _is_domain_error(exc):
            raise
        logger.error("[PLANNING_MCP][ADAPTER] op=schedule_project -- failed error_type=%s", type(exc).__name__)
        raise RuntimeError(E_INTERNAL) from None
    except Exception as exc:
        logger.error("[PLANNING_MCP][ADAPTER] op=schedule_project -- failed error_type=%s", type(exc).__name__)
        raise RuntimeError(E_INTERNAL) from None


def generate_contractor(
    csv_url: str,
    contractor_size: str = DEFAULT_CONTRACTOR_SIZE,
    *,
    environ=None,
    s3_client=None,
):
    """Compatibility export; generator implementation has its own module."""
    from .contractor_service import generate_contractor as generate

    return generate(
        csv_url,
        contractor_size,
        environ=environ,
        s3_client=s3_client,
    )
