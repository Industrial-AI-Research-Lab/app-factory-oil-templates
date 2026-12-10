"""SAMPO scheduler and pipeline adapter for the Planning MCP.

Builds source-compatible schedulers and contractors, then runs the
SchedulingPipeline in the backend order. SAMPO imports are runtime here
because scheduler classes are instantiated, not just referenced.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from typing import Any

import pandas as pd
from sampo.api.genetic_api import ScheduleGenerationScheme
from sampo.generator.environment import ContractorGenerationMethod, get_contractor_by_wg
from sampo.pipeline import SchedulingPipeline
from sampo.pipeline.lag_optimization import LagOptimizationStrategy
from sampo.scheduler.base import Scheduler
from sampo.scheduler.genetic.base import GeneticScheduler
from sampo.scheduler.genetic.operators import SumOfResourcesPeaksFitness, TimeFitness
from sampo.scheduler.heft.base import HEFTBetweenScheduler, HEFTScheduler
from sampo.scheduler.topological.base import RandomizedTopologicalScheduler, TopologicalScheduler
from sampo.schemas import Contractor, ScheduledProject, WorkTimeEstimator
from sampo.schemas.graph import WorkGraph
from sampo.schemas.time import Time
from sampo.structurator.base import graph_restructuring

from .config import (
    ALL_CONNECTIONS,
    E_DEADLINE_INVALID,
    E_EDGE_INVALID,
    E_NO_CONTRACTORS,
    E_OPTIONS_INVALID,
    E_SCHEDULING_FAILED,
    ELIMINATE_RESOURCE_PEAKS_BY_OBJECTIVE,
    MAX_GENETIC_GENERATIONS,
    MIN_GENETIC_GENERATIONS,
)
from .models import ScheduleProjectRequest
from .contractors import build_explicit_contractors
from .schedule_conversion import is_domain_error
from .temporal_dependencies import configure_timeline, temporal_graph

__all__ = (
    "SCHEDULER_BY_ALGORITHM",
    "resolve_scheduler_class",
    "build_scheduler",
    "build_contractors",
    "capture_auto_contractor_pools",
    "run_scheduling_pipeline",
)

# Algorithm literals to SAMPO scheduler classes, same order as the backend.
# `heft` uses JustInTimeTimeline (no backfilling; can inflate under contention), while
# `heft_between` uses MomentumTimeline (backfills into idle gaps via TemporalMomentum).
SCHEDULER_BY_ALGORITHM: dict[str, type] = {
    "topological": TopologicalScheduler,
    "randomized_topological": RandomizedTopologicalScheduler,
    "heft": HEFTScheduler,
    "heft_between": HEFTBetweenScheduler,
    "genetic": GeneticScheduler,
}

_CONTRACTOR_ID = "planning-contractor"
_AUTO_POOL_SINK: ContextVar[dict[str, dict[str, int]] | None] = ContextVar("planning_auto_pool_sink", default=None)


@contextmanager
def capture_auto_contractor_pools():
    """Task-local sink populated by `run_scheduling_pipeline` when auto-generating contractor pools."""
    captured: dict[str, dict[str, int]] = {}
    token = _AUTO_POOL_SINK.set(captured)
    try:
        yield captured
    finally:
        _AUTO_POOL_SINK.reset(token)

_EMPTY_HISTORY_COLUMNS = (
    "work_id",
    "work_name",
    "granular_name",
    "first_day",
    "last_day",
    "upper_works",
)


logger = logging.getLogger(__name__)


def _scheduling_failed(stage: str, exc: BaseException) -> RuntimeError:
    """Safe code for the client; the failure class (SAMPO, pandas, numpy) goes to the log, never its text."""
    logger.error("[SCHEDULER] stage=%s error_type=%s -- failed", stage, type(exc).__name__)
    if is_domain_error(exc):
        return exc
    return RuntimeError(E_SCHEDULING_FAILED)


def resolve_scheduler_class(algorithm: str) -> type:
    try:
        return SCHEDULER_BY_ALGORITHM[algorithm]
    except KeyError:
        raise ValueError(E_OPTIONS_INVALID) from None


def _require_valid_generations(genetic_generations: Any) -> None:
    """Validate optional Genetic generation count against config bounds.

    `Any` because the value arrives unchecked from the request model;
    bools and non-ints are rejected before the range check.
    """
    if genetic_generations is None:
        return
    if isinstance(genetic_generations, bool) or not isinstance(genetic_generations, int):
        raise ValueError(E_OPTIONS_INVALID) from None
    if not MIN_GENETIC_GENERATIONS <= genetic_generations <= MAX_GENETIC_GENERATIONS:
        raise ValueError(E_OPTIONS_INVALID) from None


def build_scheduler(
    algorithm: str,
    objective: str,
    work_estimator: WorkTimeEstimator,
    genetic_generations: int | None = None,
    deadline: date | None = None,
    project_start_date: date | None = None,
) -> Scheduler:
    """Build a source scheduler instance with validated options.

    Non-Genetic accepts `min_time` only. Genetic uses Serial SGS,
    the supplied generation count, fitness by objective, and
    `optimize_resources` by objective mapping. Bad combinations raise
    `E_OPTIONS_INVALID` or `E_DEADLINE_INVALID`; a refused SAMPO setup raises
    `E_SCHEDULING_FAILED`.
    """
    scheduler_cls = resolve_scheduler_class(algorithm)
    if work_estimator is None:
        raise ValueError(E_OPTIONS_INVALID) from None

    if scheduler_cls is not GeneticScheduler:
        if objective != "min_time":
            raise ValueError(E_OPTIONS_INVALID) from None
        if genetic_generations is not None or deadline is not None:
            raise ValueError(E_OPTIONS_INVALID) from None
        try:
            return scheduler_cls(work_estimator=work_estimator)
        except Exception as exc:
            raise _scheduling_failed("scheduler", exc) from None

    _require_valid_generations(genetic_generations)
    if objective not in ("min_time", "deadline", "resource_optimization"):
        raise ValueError(E_OPTIONS_INVALID) from None
    if objective != "deadline" and deadline is not None:
        raise ValueError(E_OPTIONS_INVALID) from None

    scheduler_kwargs: dict[str, Any] = {"sgs_type": ScheduleGenerationScheme.Serial}
    if genetic_generations is not None:
        scheduler_kwargs["number_of_generation"] = genetic_generations

    deadline_days: int | None = None
    if objective == "min_time":
        scheduler_kwargs["fitness_constructor"] = TimeFitness()
    elif objective == "deadline":
        if deadline is None or project_start_date is None:
            raise ValueError(E_DEADLINE_INVALID) from None
        if not isinstance(deadline, date) or not isinstance(project_start_date, date):
            raise ValueError(E_DEADLINE_INVALID) from None
        deadline_days = (deadline - project_start_date).days
        if deadline_days < 0:
            raise ValueError(E_DEADLINE_INVALID) from None
        scheduler_kwargs["fitness_constructor"] = SumOfResourcesPeaksFitness()
    else:
        scheduler_kwargs["fitness_constructor"] = SumOfResourcesPeaksFitness()
    scheduler_kwargs["optimize_resources"] = ELIMINATE_RESOURCE_PEAKS_BY_OBJECTIVE[objective]
    scheduler_kwargs["work_estimator"] = work_estimator

    try:
        scheduler = scheduler_cls(**scheduler_kwargs)
    except Exception as exc:
        raise _scheduling_failed("scheduler", exc) from None
    if deadline_days is not None:
        try:
            scheduler.set_deadline(Time(deadline_days))
        except Exception as exc:
            raise _scheduling_failed("deadline", exc) from None
    return scheduler


def _genetic_keeps(edge) -> bool:
    """The genetic decoder ignores an FS overlap (negative lag) and cannot place SS lags or FF."""
    return edge.lag == 0 if edge.type.value == "SS" else edge.type.value != "FF" and edge.lag >= 0


def build_contractors(work_graph: WorkGraph, scaler: int) -> list[Contractor]:
    if work_graph is None:
        raise ValueError(E_OPTIONS_INVALID) from None
    if isinstance(scaler, bool) or not isinstance(scaler, int) or scaler <= 0:
        raise ValueError(E_OPTIONS_INVALID) from None
    try:
        contractor = get_contractor_by_wg(
            wg=work_graph,
            scaler=scaler,
            method=ContractorGenerationMethod.AVG,
            contractor_id=_CONTRACTOR_ID,
        )
    except Exception as exc:
        raise _scheduling_failed("contractors", exc) from None
    return [contractor]


def run_scheduling_pipeline(
    work_graph: WorkGraph,
    work_estimator: WorkTimeEstimator,
    request: ScheduleProjectRequest,
    project_start_date: date,
    contractor_scaler: int,
) -> ScheduledProject:
    if work_graph is None or work_estimator is None or request is None:
        raise ValueError(E_OPTIONS_INVALID) from None
    if not isinstance(project_start_date, date):
        raise ValueError(E_OPTIONS_INVALID) from None

    algorithm = getattr(request, "algorithm", None)
    objective = getattr(request, "optimization_objective", None)
    genetic_generations = getattr(request, "genetic_generations", None)
    deadline = getattr(request, "deadline", None)

    scheduler = build_scheduler(
        algorithm,
        objective,
        work_estimator,
        genetic_generations=genetic_generations,
        deadline=deadline,
        project_start_date=project_start_date,
    )
    contractors = (
        build_contractors(work_graph, contractor_scaler)
        if request.contractors is None
        else build_explicit_contractors(
            request.contractors, work_graph, resource_catalog=getattr(work_estimator, "known_resources", None)
        )
    )
    if len(contractors) == 0:
        raise RuntimeError(E_NO_CONTRACTORS) from None
    sink = _AUTO_POOL_SINK.get()
    if sink is not None and request.contractors is None:
        sink.clear()
        for contractor in contractors:
            sink[contractor.id] = {name: int(worker.count) for name, worker in contractor.workers.items()}

    history_frame = pd.DataFrame(columns=list(_EMPTY_HISTORY_COLUMNS))
    # Generic schedulers retain whole works and enforce day-based temporal links.
    # Genetic uses the upstream decoder and accepts only links it can preserve.
    # TRUE bypasses the pinned SAMPO pipeline's automatic graph restructuring.
    try:
        if algorithm == "genetic":
            if any(not _genetic_keeps(edge) for node in work_graph.nodes for edge in node.edges_to):
                raise ValueError(E_EDGE_INVALID)
            restructured = graph_restructuring(work_graph, True)
        else:
            restructured = temporal_graph(work_graph)
            configure_timeline(scheduler)
    except Exception as exc:
        raise _scheduling_failed("restructure", exc) from None

    try:
        scheduled = (
            SchedulingPipeline.create()
            .wg(wg=restructured, all_connections=ALL_CONNECTIONS)
            .contractors(contractors=contractors)
            .work_estimator(work_estimator)
            .history(history_frame)
            .lag_optimize(LagOptimizationStrategy.TRUE)
            .schedule(scheduler)
            .finish()
        )
    except Exception as exc:
        raise _scheduling_failed("pipeline", exc) from None
    try:
        return scheduled[0]
    except Exception as exc:
        raise _scheduling_failed("result", exc) from None
