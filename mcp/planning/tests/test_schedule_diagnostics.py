
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sampo.scheduler.timeline.just_in_time_timeline import JustInTimeTimeline
from sampo.scheduler.timeline.momentum_timeline import MomentumTimeline
from sampo.schemas.graph import EdgeType
from sampo.schemas.time import Time
from sampo.schemas.time_estimator import DefaultWorkEstimator

import planning_adapter.temporal_dependencies as td
from planning_adapter.config import E_SCHEDULING_FAILED, PLANNING_NORMATIVE_CATALOG
from planning_adapter.models import (
    ContractorSpec, EnrichedUnit, PlanningEdge, PlanningRow,
    ResourceAssignment, ResourceSpec, ScheduleOptions, ScheduledWork,
)
from planning_adapter.schedule_diagnostics import (
    W_CONTRACTOR_HIGH_UTILIZATION, W_SCHEDULE_INFLATION, W_UNASSIGNED_WORKS,
    compute_cpm_days, diagnose_schedule,
)
from planning_adapter.scheduler_adapter import build_scheduler
from planning_adapter.service import schedule_rows

START = date(2026, 1, 5)
SECRET_WORK_NAME = "CONFIDENTIAL-WELL-PAD-ALPHA"


def _work(
    wid: str, start_day: int, duration: int, *,
    contractor_id: str | None = "planning-contractor",
    resources: dict[str, int] | None = None, name: str = SECRET_WORK_NAME,
) -> ScheduledWork:
    origin = datetime(START.year, START.month, START.day, tzinfo=timezone.utc)
    start = origin + timedelta(days=start_day)
    finish = start + timedelta(days=duration)
    assigned = [ResourceAssignment(name=k, count=v) for k, v in sorted((resources or {}).items())]
    return ScheduledWork(
        id=wid, name=name, start=start, finish=finish, duration_days=float(duration),
        resources=assigned, contractor="Crew" if contractor_id is not None else None,
        contractor_id=contractor_id,
    )


def _edge(pred: str, succ: str, kind: str = "FS", lag: int = 0) -> PlanningEdge:
    return PlanningEdge(predecessor_id=pred, successor_id=succ, connection_type=kind, lag=lag)


def test_cpm_empty_and_parallel():
    assert compute_cpm_days([], []) == 0.0
    assert compute_cpm_days([_work("W1", 0, 4), _work("W2", 0, 9), _work("W3", 0, 6)], []) == 9.0


@pytest.mark.parametrize(
    "b_dur,kind,lag,expected_cpm",
    [
        (10, "FS", 3, 23.0),
        (10, "SS", 0, 10.0),
        (10, "SS", 2, 12.0),
        (10, "SS", -1, 10.0),
        (2, "FF", 0, 10.0),
        (2, "FF", 2, 12.0),
        (2, "FF", -2, 10.0),
        (15, "FF", 0, 15.0),
    ],
)
def test_cpm_fs_ss_ff_with_lags(b_dur, kind, lag, expected_cpm):
    works = [_work("A", 0, 10), _work("B", 0, b_dur)]
    assert compute_cpm_days(works, [_edge("A", "B", kind, lag)]) == expected_cpm


def test_cpm_mixed_diamond_graph():
    works = [_work("A", 0, 6), _work("B", 0, 4), _work("C", 0, 3), _work("D", 0, 5)]
    edges = [
        _edge("A", "B", "SS", 2),  # B earliest start = 2, finish = 6
        _edge("A", "C", "FF", 4),  # C earliest start = 6 + 4 - 3 = 7, finish = 10
        _edge("B", "D", "FS", 1),  # D >= 7
        _edge("C", "D", "FS", 0),  # D >= 10 -> finish = 15
    ]
    assert compute_cpm_days(works, edges) == 15.0


def test_inflation_warning_triggers_on_large_heft_and_redacts_work_names():
    # 10 parallel 5-day works (CPM = 5d), serialized to 23d under heft (4.6x > 2.0x).
    works = [_work(f"W{i}", i * 2, 5) for i in range(10)]
    warnings = diagnose_schedule(works, [], algorithm="heft", project_start_date=START)
    assert [w.code for w in warnings] == [W_SCHEDULE_INFLATION]
    assert warnings[0].field == "algorithm"
    assert "heft_between" in warnings[0].message
    assert SECRET_WORK_NAME not in warnings[0].message


def test_inflation_warning_silent_on_small_schedules_and_non_heft_and_boundary():
    # Small 6-work schedule: 5x inflation stays silent to avoid noise on tiny graphs.
    small = [_work(f"W{i}", i * 5, 5) for i in range(6)]
    assert diagnose_schedule(small, [], algorithm="heft", project_start_date=START) == []
    # Exact 2.0x boundary (CPM = 5d, total = 10d): strict '>' so silent.
    boundary = [_work(f"W{i}", 5 if i == 9 else 0, 5) for i in range(10)]
    assert diagnose_schedule(boundary, [], algorithm="heft", project_start_date=START) == []
    # Same inflated schedule under heft_between: silent.
    inflated = [_work(f"W{i}", i * 2, 5) for i in range(10)]
    assert diagnose_schedule(inflated, [], algorithm="heft_between", project_start_date=START) == []
    # Zero-duration milestones (CPM = 0d): no ZeroDivisionError.
    milestones = [_work(f"M{i}", 0, 0, contractor_id=None) for i in range(10)]
    assert diagnose_schedule(milestones, [], algorithm="heft", project_start_date=START) == []


def test_auto_pool_high_utilization_warning_and_half_open_release():
    pools = {"planning-contractor": {"welder": 20}}
    # Overlapping [0, 5): 19 / 20 = 95.0% -> warning emitted without leaking raw work names.
    overlapping = [_work("W1", 0, 5, resources={"welder": 10}), _work("W2", 0, 5, resources={"welder": 9})]
    warnings = diagnose_schedule(
        overlapping, [], algorithm="heft_between", project_start_date=START, auto_contractor_pools=pools
    )
    assert [w.code for w in warnings] == [W_CONTRACTOR_HIGH_UTILIZATION]
    assert "95.0%" in warnings[0].message and SECRET_WORK_NAME not in warnings[0].message
    # Half-open [0, 5) then [5, 10): peak is 10 / 20 = 50% -> silent.
    sequential = [_work("W1", 0, 5, resources={"welder": 10}), _work("W2", 5, 5, resources={"welder": 10})]
    assert diagnose_schedule(
        sequential, [], algorithm="heft_between", project_start_date=START, auto_contractor_pools=pools
    ) == []
    # Below 95% (18 / 20 = 90%) or explicit pools (None) -> silent.
    below = [_work("W1", 0, 5, resources={"welder": 18})]
    assert diagnose_schedule(below, [], algorithm="heft", project_start_date=START, auto_contractor_pools=pools) == []
    assert diagnose_schedule(overlapping, [], algorithm="heft_between", project_start_date=START) == []


def test_unassigned_nonzero_works_warning():
    single = [_work("W1", 0, 4, contractor_id=None), _work("M0", 4, 0, contractor_id=None)]
    w_single = diagnose_schedule(single, [], algorithm="heft", project_start_date=START)
    assert [w.code for w in w_single] == [W_UNASSIGNED_WORKS]
    assert w_single[0].activity_id == "W1" and SECRET_WORK_NAME not in w_single[0].message

    multi = [_work(f"U{i}", 0, 3, contractor_id=None) for i in range(3)]
    w_multi = diagnose_schedule(multi, [], algorithm="heft", project_start_date=START)
    assert [w.code for w in w_multi] == [W_UNASSIGNED_WORKS]
    assert w_multi[0].activity_id is None
    assert "3 works" in w_multi[0].message and SECRET_WORK_NAME not in w_multi[0].message


def test_configure_timeline_selects_and_is_idempotent_and_fail_closed():
    est = DefaultWorkEstimator()
    heft = build_scheduler("heft", "min_time", est)
    between = build_scheduler("heft_between", "min_time", est)
    topo = build_scheduler("topological", "min_time", est)
    rand_topo = build_scheduler("randomized_topological", "min_time", est)
    assert heft._timeline_type is JustInTimeTimeline and between._timeline_type is MomentumTimeline
    assert topo._timeline_type is MomentumTimeline and rand_topo._timeline_type is MomentumTimeline

    td.configure_timeline(heft)
    assert heft._timeline_type is td.TemporalJustInTime
    td.configure_timeline(heft)
    assert heft._timeline_type is td.TemporalJustInTime  # idempotent: must not flip to TemporalMomentum

    td.configure_timeline(between)
    assert between._timeline_type is td.TemporalMomentum
    td.configure_timeline(between)
    assert between._timeline_type is td.TemporalMomentum

    td.configure_timeline(topo)
    td.configure_timeline(rand_topo)
    assert topo._timeline_type is td.TemporalMomentum and rand_topo._timeline_type is td.TemporalMomentum

    with pytest.raises(RuntimeError, match=f"^{E_SCHEDULING_FAILED}$"):
        td.configure_timeline(SimpleNamespace(_timeline_type=object))


@dataclass(frozen=True)
class _NodeStub:
    id: str


def test_temporal_timeline_scopes_duration_across_all_methods_and_handles_inf():
    pred_node = _NodeStub(id="A")
    succ_node = SimpleNamespace(
        id="B",
        work_unit=SimpleNamespace(worker_reqs=[object()]),
        edges_to=[SimpleNamespace(start=pred_node, type=EdgeType.FinishFinish, lag=2)],
    )
    node2swork = {pred_node: SimpleNamespace(start_time=Time(0), finish_time=Time(10))}
    est = SimpleNamespace(estimate_time=lambda _wu, _workers: Time(3))

    class _BaseTimeline:
        def __init__(self):
            self.seen = {}

        def find_min_start_time_with_additional(
            self, node, worker_team, n2s, spec, assigned_start_time=None,
            assigned_parent_time=Time(0), work_estimator=DefaultWorkEstimator(),
        ):
            self.seen["with_additional"] = (td._DURATION.get(), td.TemporalNode.min_start_time(node, n2s))
            return Time(9), Time(12), {}

        def find_min_start_time(
            self, node, worker_team, n2s, spec, assigned_start_time=None,
            assigned_parent_time=Time(0), work_estimator=DefaultWorkEstimator(),
        ):
            self.seen["find_min_start_time"] = (td._DURATION.get(), td.TemporalNode.min_start_time(node, n2s))
            return Time(9)

        def can_schedule_at_the_moment(self, node, worker_team, spec, n2s, start_time, exec_time):
            bound = td.TemporalNode.min_start_time(node, n2s)
            self.seen["can_schedule"] = (td._DURATION.get(), bound)
            return start_time >= bound

        def schedule(
            self, node, n2s, workers, contractor, spec, assigned_start_time=None,
            assigned_time=None, assigned_parent_time=Time(0), work_estimator=DefaultWorkEstimator(),
        ):
            self.seen["schedule"] = (td._DURATION.get(), td.TemporalNode.min_start_time(node, n2s))
            return Time(12)

    class _Wrapped(td.TemporalTimeline, _BaseTimeline):
        pass

    tl = _Wrapped()
    spec_none = SimpleNamespace(assigned_time=None)
    tl.find_min_start_time_with_additional(succ_node, [], node2swork, spec_none, work_estimator=est)
    tl.find_min_start_time(succ_node, [], node2swork, spec_none, work_estimator=est)
    assert tl.can_schedule_at_the_moment(succ_node, [], spec_none, node2swork, Time(8), Time(3)) is False
    assert tl.can_schedule_at_the_moment(succ_node, [], spec_none, node2swork, Time(9), Time(3)) is True
    tl.schedule(succ_node, node2swork, [], None, SimpleNamespace(assigned_time=Time(4)), assigned_time=None, work_estimator=est)

    assert tl.seen["with_additional"] == (("B", Time(3)), Time(9))
    assert tl.seen["find_min_start_time"] == (("B", Time(3)), Time(9))
    assert tl.seen["can_schedule"] == (("B", Time(3)), Time(9))
    assert tl.seen["schedule"] == (("B", Time(4)), Time(8))
    assert td._DURATION.get() is None

    # Infinite candidate duration or infinite parent finish must not fail with inf - inf.
    with td.candidate_duration(succ_node, [], est, Time.inf()):
        assert td.TemporalNode.min_start_time(succ_node, node2swork) == Time(0)
    inf_parent = {pred_node: SimpleNamespace(start_time=Time(0), finish_time=Time.inf())}
    with td.candidate_duration(succ_node, [], est, Time(3)):
        assert td.TemporalNode.min_start_time(succ_node, inf_parent).is_inf()


def test_heft_between_end_to_end_ss_ff_contention_and_clean_warnings(tmp_path):
    catalog = {
        "schema": "normative-catalog/v1", "catalog_id": "diag-test", "version": "1",
        "works": [
            {"work_id": "LONG", "unit": "m", "variants": [{"variant_id": "v", "crew": {"welder": 1}, "duration": {"basis": "fixed", "days": 10}}]},
            {"work_id": "SHORT", "unit": "m", "variants": [{"variant_id": "v", "crew": {"welder": 1}, "duration": {"basis": "fixed", "days": 2}}]},
        ],
    }
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    rows = [
        PlanningRow(activity_id="A", activity_name="A", volume=1, measurement="m", edges=[], enriched=EnrichedUnit(code="LONG", name="A", measurement="m", category="")),
        PlanningRow(activity_id="B", activity_name="B", volume=1, measurement="m", edges=[("A", "SS", 2)], enriched=EnrichedUnit(code="SHORT", name="B", measurement="m", category="")),
        PlanningRow(activity_id="C", activity_name="C", volume=1, measurement="m", edges=[("A", "FF", 2)], enriched=EnrichedUnit(code="SHORT", name="C", measurement="m", category="")),
    ]
    pool = [ContractorSpec(id="c1", name="Crew", resources=[ResourceSpec(name="welder", count=2)])]
    options = ScheduleOptions(algorithm="heft_between", optimization_objective="min_time", contractors=pool)
    result = schedule_rows(options, rows, environ={PLANNING_NORMATIVE_CATALOG: str(path)}, project_start_date=START)
    by_id = {w.id: w for w in result.works}
    assert by_id["B"].start >= by_id["A"].start + timedelta(days=2)
    assert by_id["C"].finish >= by_id["A"].finish + timedelta(days=2)
    assert result.warnings == []
