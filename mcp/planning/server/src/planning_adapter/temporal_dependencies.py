"""Day-based SS/FF constraints at SAMPO's resource-assignment boundary.

SAMPO's graph restructuring interprets lags as volumes. These nodes retain whole works and evaluate the
original temporal inequalities for the candidate crew, whose estimated duration is scoped to each timeline call.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import timedelta
from functools import lru_cache
import inspect
import logging

from sampo.schemas.graph import EdgeType, GraphNode, WorkGraph
from sampo.schemas.time import Time
from sampo.schemas.time_estimator import DefaultWorkEstimator
from sampo.scheduler.timeline.just_in_time_timeline import JustInTimeTimeline
from sampo.scheduler.timeline.momentum_timeline import MomentumTimeline

from .config import E_SCHEDULING_FAILED

logger = logging.getLogger(__name__)
_DURATION = ContextVar("planning_candidate_duration", default=None)


def _is_inf_time(value) -> bool:
    checker = getattr(value, "is_inf", None)
    return bool(checker()) if callable(checker) else False


@lru_cache(maxsize=16)
def _cached_signature(func):
    return inspect.signature(func)


def _call_with_candidate_duration(owner, super_method, args, kwargs):
    """Bind SAMPO timeline arguments dynamically so `_DURATION` is set regardless of parameter order."""
    func = getattr(super_method, "__func__", None)
    if func is not None:
        bound = _cached_signature(func).bind(owner, *args, **kwargs)
    else:
        bound = inspect.signature(super_method).bind(*args, **kwargs)
    bound.apply_defaults()
    arguments = bound.arguments
    node = arguments.get("node")
    if node is None:
        return super_method(*args, **kwargs)
    spec = arguments.get("spec")
    assigned_time = arguments.get("exec_time")
    if assigned_time is None:
        assigned_time = arguments.get("assigned_time")
    if assigned_time is None:
        assigned_time = getattr(spec, "assigned_time", None)
    workers = arguments.get("worker_team")
    if workers is None:
        workers = arguments.get("workers")
    work_estimator = arguments.get("work_estimator")
    if work_estimator is None:
        work_estimator = DefaultWorkEstimator()
    with candidate_duration(node, workers, work_estimator, assigned_time):
        return super_method(*args, **kwargs)


class TemporalNode(GraphNode):
    def min_start_time(self, node2swork):
        bounds = [Time(0)]
        candidate = _DURATION.get()
        for edge in self.edges_to:
            parent = node2swork.get(edge.start)
            if parent is None:
                continue
            if edge.type == EdgeType.StartStart:
                bound = parent.start_time + int(edge.lag)
            elif edge.type == EdgeType.FinishFinish:
                # Prioritization may ask before a crew is known. The timeline
                # supplies the actual candidate duration before placing work.
                if candidate is None or candidate[0] != self.id:
                    continue
                if _is_inf_time(parent.finish_time):
                    bounds.append(parent.finish_time)
                    continue
                if _is_inf_time(candidate[1]):
                    continue
                bound = parent.finish_time + int(edge.lag) - candidate[1]
            else:
                bound = parent.finish_time + int(edge.lag)
            bounds.append(bound)
        return max(bounds)


def temporal_graph(graph):
    nodes = {node.id: TemporalNode(deepcopy(node.work_unit), []) for node in graph.nodes}
    for node in graph.nodes:
        nodes[node.id].add_parents([(nodes[edge.start.id], edge.lag, edge.type) for edge in node.edges_to])
    return WorkGraph(nodes[graph.start.id], nodes[graph.finish.id])


@contextmanager
def candidate_duration(node, workers, estimator, assigned_time=None):
    duration = assigned_time
    if duration is None:
        duration = estimator.estimate_time(node.work_unit, workers) if node.work_unit.worker_reqs else Time(0)
    token = _DURATION.set((node.id, duration))
    try:
        yield
    finally:
        _DURATION.reset(token)


class TemporalTimeline:
    """Mixin ensuring `_DURATION` is scoped around every SAMPO timeline entry point for FF bounds."""

    def find_min_start_time_with_additional(
        self,
        node,
        worker_team,
        node2swork,
        spec,
        assigned_start_time=None,
        assigned_parent_time=Time(0),
        work_estimator=DefaultWorkEstimator(),
    ):
        with candidate_duration(node, worker_team, work_estimator, getattr(spec, "assigned_time", None)):
            return super().find_min_start_time_with_additional(
                node, worker_team, node2swork, spec, assigned_start_time, assigned_parent_time, work_estimator
            )

    def find_min_start_time(self, *args, **kwargs):
        return _call_with_candidate_duration(self, super().find_min_start_time, args, kwargs)

    def can_schedule_at_the_moment(self, *args, **kwargs):
        return _call_with_candidate_duration(self, super().can_schedule_at_the_moment, args, kwargs)

    def schedule(
        self,
        node,
        node2swork,
        workers,
        contractor,
        spec,
        assigned_start_time=None,
        assigned_time=None,
        assigned_parent_time=Time(0),
        work_estimator=DefaultWorkEstimator(),
    ):
        resolved_time = assigned_time if assigned_time is not None else getattr(spec, "assigned_time", None)
        with candidate_duration(node, workers, work_estimator, resolved_time):
            return super().schedule(
                node,
                node2swork,
                workers,
                contractor,
                spec,
                assigned_start_time,
                assigned_time,
                assigned_parent_time,
                work_estimator,
            )


class TemporalJustInTime(TemporalTimeline, JustInTimeTimeline):
    pass


class TemporalMomentum(TemporalTimeline, MomentumTimeline):
    pass


_TIMELINE_MAP = {
    JustInTimeTimeline: TemporalJustInTime,
    TemporalJustInTime: TemporalJustInTime,
    MomentumTimeline: TemporalMomentum,
    TemporalMomentum: TemporalMomentum,
}


def configure_timeline(scheduler):
    """Wrap a GenericScheduler's timeline with TemporalTimeline idempotently and fail-closed."""
    # The pinned SAMPO GenericScheduler has no public timeline setter.
    current = getattr(scheduler, "_timeline_type", None)
    target = _TIMELINE_MAP.get(current)
    if target is None and isinstance(current, type):
        if issubclass(current, JustInTimeTimeline):
            target = TemporalJustInTime
        elif issubclass(current, MomentumTimeline):
            target = TemporalMomentum
    if target is None:
        logger.error(
            "[TIMELINE] scheduler=%s timeline_type=%r -- unsupported timeline type",
            type(scheduler).__name__,
            current,
        )
        raise RuntimeError(E_SCHEDULING_FAILED)
    scheduler._timeline_type = target
    logger.debug("[TIMELINE] scheduler=%s timeline=%s -- configured", type(scheduler).__name__, target.__name__)


def validate_dependency_dates(works, edges):
    by_id = {work.id: work for work in works}
    for edge in edges:
        parent, child = by_id[edge.predecessor_id], by_id[edge.successor_id]
        predecessor_time = parent.start if edge.connection_type == "SS" else parent.finish
        successor_time = child.finish if edge.connection_type == "FF" else child.start
        if successor_time < predecessor_time + timedelta(days=edge.lag):
            logger.error(
                "[EDGE] predecessor=%s successor=%s type=%s -- scheduled dates violate dependency",
                edge.predecessor_id,
                edge.successor_id,
                edge.connection_type,
            )
            raise RuntimeError(E_SCHEDULING_FAILED)
