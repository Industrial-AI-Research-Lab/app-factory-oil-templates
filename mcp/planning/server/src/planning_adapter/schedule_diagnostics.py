"""Deterministic, operator-safe post-schedule diagnostics for `ScheduleResult.warnings`.

No SAMPO imports and no raw work names in warning messages: only work counts, IDs, and metrics.
"""

from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
import logging
from typing import Final

from .input_models import PlanningEdge
from .models import ScheduledWork
from .result_fields import PlanningWarning

__all__ = (
    "W_SCHEDULE_INFLATION", "W_CONTRACTOR_HIGH_UTILIZATION", "W_UNASSIGNED_WORKS",
    "MIN_WORKS_FOR_INFLATION_WARNING", "INFLATION_RATIO_THRESHOLD", "HIGH_UTILIZATION_THRESHOLD",
    "compute_cpm_days", "diagnose_schedule",
)

logger = logging.getLogger(__name__)
W_SCHEDULE_INFLATION: Final[str] = "W_SCHEDULE_INFLATION"
W_CONTRACTOR_HIGH_UTILIZATION: Final[str] = "W_CONTRACTOR_HIGH_UTILIZATION"
W_UNASSIGNED_WORKS: Final[str] = "W_UNASSIGNED_WORKS"
MIN_WORKS_FOR_INFLATION_WARNING: Final[int] = 10
INFLATION_RATIO_THRESHOLD: Final[float] = 2.0
HIGH_UTILIZATION_THRESHOLD: Final[float] = 0.95


def compute_cpm_days(works: Sequence[ScheduledWork], edges: Sequence[PlanningEdge]) -> float:
    """Compute Critical Path Method lower bound (days) over scheduled durations and FS/SS/FF edges."""
    if not works:
        return 0.0
    durations = {work.id: max(0.0, float(work.duration_days)) for work in works}
    earliest_start = {wid: 0.0 for wid in durations}
    adjacency: dict[str, list[PlanningEdge]] = {wid: [] for wid in durations}
    indegree = {wid: 0 for wid in durations}
    for edge in edges:
        if edge.predecessor_id in durations and edge.successor_id in durations:
            adjacency[edge.predecessor_id].append(edge)
            indegree[edge.successor_id] += 1
    queue = deque(wid for wid in durations if indegree[wid] == 0)
    while queue:
        pred_id = queue.popleft()
        pred_start = earliest_start[pred_id]
        pred_finish = pred_start + durations[pred_id]
        for edge in adjacency[pred_id]:
            succ_id = edge.successor_id
            if edge.connection_type == "SS":
                bound = pred_start + edge.lag
            elif edge.connection_type == "FF":
                bound = pred_finish + edge.lag - durations[succ_id]
            else:
                bound = pred_finish + edge.lag
            if bound > earliest_start[succ_id]:
                earliest_start[succ_id] = bound
            indegree[succ_id] -= 1
            if indegree[succ_id] == 0:
                queue.append(succ_id)
    return max(earliest_start[wid] + durations[wid] for wid in durations)


def _scheduled_total_days(works: Sequence[ScheduledWork], project_start_date: date) -> float:
    origin = datetime(project_start_date.year, project_start_date.month, project_start_date.day, tzinfo=timezone.utc)
    finishes = (w.finish if w.finish.tzinfo is not None else w.finish.replace(tzinfo=timezone.utc) for w in works)
    return max(0.0, max((finish - origin).total_seconds() / 86400.0 for finish in finishes))


def _auto_pool_utilization_warnings(
    works: Sequence[ScheduledWork], pools: Mapping[str, Mapping[str, int]]
) -> list[PlanningWarning]:
    events: dict[tuple[str, str], dict[datetime, int]] = defaultdict(lambda: defaultdict(int))
    for work in works:
        cid = work.contractor_id
        if cid is None or cid not in pools or work.finish <= work.start:
            continue
        for res in work.resources:
            if res.count > 0:
                events[(cid, res.name)][work.start] += res.count
                events[(cid, res.name)][work.finish] -= res.count
    peaks: dict[tuple[str, str], int] = {}
    for key, timeline in events.items():
        used = peak = 0
        for instant in sorted(timeline):
            used += timeline[instant]
            peak = max(peak, used)
        peaks[key] = peak
    threshold_pct = int(round(HIGH_UTILIZATION_THRESHOLD * 100))
    warnings: list[PlanningWarning] = []
    for cid in sorted(pools):
        saturated, max_ratio = 0, 0.0
        for rname, cap in sorted(pools[cid].items()):
            if cap > 0 and peaks.get((cid, rname), 0) * 100 >= cap * threshold_pct:
                saturated += 1
                max_ratio = max(max_ratio, peaks[(cid, rname)] / cap)
        if saturated > 0:
            msg = (
                f"Auto-generated contractor '{cid}' hit {max_ratio * 100.0:.1f}% peak utilization on {saturated} "
                f"resource(s) (>= {threshold_pct}%); consider a larger contractor_size or explicit contractors."
            )
            warnings.append(PlanningWarning(code=W_CONTRACTOR_HIGH_UTILIZATION, field="contractor_size", message=msg))
    return warnings


def diagnose_schedule(
    works: Sequence[ScheduledWork],
    edges: Sequence[PlanningEdge],
    *,
    algorithm: str,
    project_start_date: date,
    auto_contractor_pools: Mapping[str, Mapping[str, int]] | None = None,
) -> list[PlanningWarning]:
    """Return deterministic, operator-safe warnings for a completed schedule."""
    if not works:
        return []
    warnings: list[PlanningWarning] = []
    cpm_days, total_days = compute_cpm_days(works, edges), _scheduled_total_days(works, project_start_date)
    if algorithm == "heft" and len(works) >= MIN_WORKS_FOR_INFLATION_WARNING and cpm_days > 0.0 and total_days > INFLATION_RATIO_THRESHOLD * cpm_days:
        msg = (
            f"Scheduled duration ({total_days:.1f}d) exceeds 2.0x CPM lower bound ({cpm_days:.1f}d, "
            f"ratio {total_days / cpm_days:.2f}x) across {len(works)} works under algorithm 'heft' "
            "(JustInTimeTimeline has no gap backfilling under resource contention); "
            "consider algorithm='heft_between' or expanding the contractor pool."
        )
        warnings.append(PlanningWarning(code=W_SCHEDULE_INFLATION, field="algorithm", message=msg))
    if auto_contractor_pools:
        warnings.extend(_auto_pool_utilization_warnings(works, auto_contractor_pools))
    unassigned = [work.id for work in works if work.contractor_id is None and work.duration_days > 0.0]
    if unassigned:
        activity_id = unassigned[0] if len(unassigned) == 1 else None
        detail = (
            f"1 work with nonzero duration has no assigned contractor (activity_id={unassigned[0]})."
            if len(unassigned) == 1
            else f"{len(unassigned)} works with nonzero duration have no assigned contractor (first IDs: {', '.join(unassigned[:5])})."
        )
        warnings.append(PlanningWarning(code=W_UNASSIGNED_WORKS, activity_id=activity_id, field="contractor_id", message=detail))
    if warnings:
        logger.warning("[DIAGNOSTICS] algorithm=%s works=%d cpm_days=%.1f total_days=%.1f warnings=%d -- emitted", algorithm, len(works), cpm_days, total_days, len(warnings))
    return warnings
