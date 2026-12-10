"""Service pipeline contracts for the Planning MCP

Verifies exact adapter order, dependency injection, algorithm and
objective propagation, deterministic work and resource ordering,
synthetic-node filtering, safe exception mapping with redaction, and
optional SAMPO dump behavior. No real network, S3, DB, or SAMPO runs.
"""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pytest

import planning_adapter.service as svc  # noqa: E402
from planning_adapter.config import E_INTERNAL, E_OPTIONS_INVALID, E_SCHEDULING_FAILED  # noqa: E402
from service_fakes import START, URL, frame_row, install, req  # noqa: E402


def test_public_options_reach_scheduler_and_result(monkeypatch):
    items = [frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"a": 1}),
             frame_row("B1", datetime(2026, 1, 6), datetime(2026, 1, 7), {"b": 1})]
    _, seen, _ = install(monkeypatch, items=items)
    result = svc.schedule_project(req(project_start_date=START, contractor_size="max"))
    assert seen["run"][3:] == (START, 10)
    assert (result.project_start_date, result.contractor_size) == (START, "max")


def test_a_missing_catalog_is_a_configuration_failure(monkeypatch):
    _, _, rows = install(monkeypatch, items=[])
    monkeypatch.undo()
    with pytest.raises(RuntimeError, match="^E_NORM_CATALOG_INVALID$"):
        svc.schedule_rows(req(), rows, environ={}, project_start_date=START)


def test_unrelated_scheduling_failure_is_not_reclassified_after_unmatched_variant(monkeypatch):
    _, _, rows = install(monkeypatch, items=[])
    monkeypatch.setattr(svc, "load_catalog", lambda _: object())
    monkeypatch.setattr(svc, "NormativeWorkEstimator", lambda *args, **kwargs: SimpleNamespace(unmatched={"work"}))
    def fail(*args):
        raise RuntimeError(E_SCHEDULING_FAILED)
    monkeypatch.setattr(svc, "run_scheduling_pipeline", fail)
    with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
        svc.schedule_rows(req(), rows, project_start_date=START)


def test_pipeline_order_and_injection(monkeypatch) -> None:
    items = [
        frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"a": 1}),
        frame_row("B1", datetime(2026, 1, 6), datetime(2026, 1, 7), {"b": 1}),
    ]
    env = {"K": "v"}
    s3 = object()
    calls, seen, _ = install(monkeypatch, items=items)
    out = svc.schedule_project(
        req(),
        environ=env,
        s3_client=s3,
        project_start_date=START,
    )
    assert calls == ["load", "catalog", "estimator", "graph", "scheduler"]
    assert seen["load"] == (URL, env, s3)
    assert seen["catalog"] is env
    assert seen["estimator"] == ("catalog", False)
    assert out.project_start_date == START and out.sampo_dump is None


def test_propagates_algorithm_objective_generations_deadline(monkeypatch) -> None:
    items = [
        frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"a": 1}),
        frame_row("B1", datetime(2026, 1, 6), datetime(2026, 1, 8), {"b": 1}),
    ]
    calls, seen, _ = install(monkeypatch, items=items)
    request = req(
        algorithm="genetic", optimization_objective="deadline", genetic_generations=7, deadline=date(2026, 2, 1)
    )
    out = svc.schedule_project(request, project_start_date=START, contractor_size="max")
    assert calls[-1] == "scheduler"
    assert seen["run"][2] is request
    assert seen["run"][3] == START and seen["run"][4] == 10
    assert out.algorithm == "genetic" and out.optimization_objective == "deadline"


def test_deterministic_work_and_resource_ordering(monkeypatch) -> None:
    # Frame is reversed relative to input; workers dict is unsorted.
    items = [
        frame_row("B1", datetime(2026, 1, 6), datetime(2026, 1, 7), {"z": 1, "a": 2}),
        frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"m": 1}),
    ]
    install(monkeypatch, items=items)
    out = svc.schedule_project(req(), project_start_date=START)
    assert [w.id for w in out.works] == ["A1", "B1"]
    assert [r.name for r in out.works[1].resources] == ["a", "z"]
    assert out.edges == []


def test_synthetic_nodes_filtered(monkeypatch) -> None:
    items = [
        frame_row("SYNTH", datetime(2026, 1, 5), datetime(2026, 1, 6), {"a": 1}),
        frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"a": 1}),
        frame_row("B1", datetime(2026, 1, 6), datetime(2026, 1, 7), {"a": 1}),
    ]
    install(monkeypatch, items=items)
    out = svc.schedule_project(req(), project_start_date=START)
    assert [w.id for w in out.works] == ["A1", "B1"]
    install(monkeypatch, items=[frame_row("GHOST", datetime(2026, 1, 5), datetime(2026, 1, 6), {})])
    with pytest.raises(RuntimeError) as ctx:
        svc.schedule_project(req(), project_start_date=START)
    assert str(ctx.value) == E_SCHEDULING_FAILED


def test_safe_exception_mapping_and_redaction(monkeypatch) -> None:
    secret = "SECRET-TOKEN-xyz"
    install(monkeypatch, items=[], fail_at="load", fail_exc=RuntimeError("E_SCHEDULING_FAILED"))
    with pytest.raises(RuntimeError) as ctx:
        svc.schedule_project(req(), project_start_date=START)
    assert str(ctx.value) == E_SCHEDULING_FAILED
    for exc in (ValueError(f"oops {secret}"), RuntimeError(f"boom {secret}"), OSError("disk gone")):
        install(monkeypatch, items=[], fail_at="scheduler", fail_exc=exc)
        with pytest.raises(RuntimeError) as ctx2:
            svc.schedule_project(req(), project_start_date=START)
        assert str(ctx2.value) == E_INTERNAL
        assert secret not in str(ctx2.value)
        assert ctx2.value.__cause__ is None


def test_dump_behavior(monkeypatch) -> None:
    items = [
        frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {}),
        frame_row("B1", datetime(2026, 1, 6), datetime(2026, 1, 7), {}),
    ]
    install(monkeypatch, items=items, dump={"k": 1}, has_dump=True)
    assert svc.schedule_project(req(), project_start_date=START).sampo_dump is None
    install(monkeypatch, items=items, dump={"k": 1}, has_dump=True)
    out = svc.schedule_project(req(), project_start_date=START, include_sampo_dump=True)
    assert out.sampo_dump == {"k": 1}
    install(monkeypatch, items=items, has_dump=False)
    with pytest.raises(RuntimeError) as ctx:
        svc.schedule_project(req(), project_start_date=START, include_sampo_dump=True)
    assert str(ctx.value) == E_INTERNAL
    install(monkeypatch, items=items, dump=["not-a-dict"], has_dump=True)
    with pytest.raises(RuntimeError) as ctx2:
        svc.schedule_project(req(), project_start_date=START, include_sampo_dump=True)
    assert str(ctx2.value) == E_INTERNAL


def test_invalid_options_rejected(monkeypatch) -> None:
    items = [frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {})]
    install(monkeypatch, items=items)
    with pytest.raises(ValueError) as ctx2:
        svc.schedule_project(req(), project_start_date=START, contractor_size="huge")
    assert str(ctx2.value).split(":")[0] == E_OPTIONS_INVALID
    with pytest.raises(ValueError) as ctx3:
        svc.schedule_project(req(), project_start_date=START, include_sampo_dump="yes")  # type: ignore[arg-type]
    assert str(ctx3.value).split(":")[0] == E_OPTIONS_INVALID
