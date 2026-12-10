"""Error codes that the service hands to the client for normative-catalog runs.

A genetic search over a wide catalog visits assignments with no fitting variant, so `unmatched` is non-empty
even when the pipeline fails for an unrelated reason. Only an infinite schedule may become E_NORM_NO_VARIANT.
"""

import logging
from datetime import date
from types import SimpleNamespace

import pytest

import planning_adapter.service as svc  # noqa: E402
from planning_adapter.config import E_NORM_NO_VARIANT, E_SCHEDULING_FAILED  # noqa: E402
from planning_adapter.models import PlanningRow, ScheduleOptions  # noqa: E402

START = date(2026, 1, 5)


def _rows():
    return [PlanningRow(activity_id="A1", activity_name="Alpha", volume=1.0, measurement="pcs")]


def _estimator_with_unmatched(*args, **kwargs):
    return SimpleNamespace(unmatched={"work"})


def _infinite_schedule():
    return SimpleNamespace(schedule=SimpleNamespace(execution_time=SimpleNamespace(is_inf=lambda: True)))


@pytest.fixture
def catalog_run(monkeypatch):
    monkeypatch.setattr(svc, "load_catalog", lambda _env: object())
    monkeypatch.setattr(svc, "NormativeWorkEstimator", _estimator_with_unmatched)
    monkeypatch.setattr(svc, "build_work_graph", lambda rows, est, **kw: SimpleNamespace(work_graph=None, edges=()))

    def run(scheduled):
        monkeypatch.setattr(svc, "run_scheduling_pipeline", lambda *args, **kwargs: scheduled)
        return svc.schedule_rows(ScheduleOptions(algorithm="genetic", optimization_objective="min_time"), _rows(),
                                 project_start_date=START)

    return run


def test_infinite_schedule_with_unmatched_variant_is_no_variant(catalog_run, caplog):
    caplog.set_level(logging.WARNING, logger=svc.logger.name)
    with pytest.raises(RuntimeError) as exc:
        catalog_run(_infinite_schedule())
    assert exc.value.args == (E_NORM_NO_VARIANT,)
    warnings = [r for r in caplog.records if r.name == svc.logger.name and r.levelno == logging.WARNING]
    assert [record.args for record in warnings] == [("genetic",)]


def test_unrelated_pipeline_failure_stays_scheduling_failed(monkeypatch):
    monkeypatch.setattr(svc, "load_catalog", lambda _env: object())
    monkeypatch.setattr(svc, "NormativeWorkEstimator", _estimator_with_unmatched)
    monkeypatch.setattr(svc, "build_work_graph", lambda rows, est, **kw: SimpleNamespace(work_graph=None, edges=()))

    def fail(*args, **kwargs):
        raise RuntimeError(E_SCHEDULING_FAILED)

    monkeypatch.setattr(svc, "run_scheduling_pipeline", fail)
    with pytest.raises(RuntimeError) as exc:
        svc.schedule_rows(ScheduleOptions(algorithm="genetic", optimization_objective="min_time"), _rows(),
                          project_start_date=START)
    assert exc.value.args == (E_SCHEDULING_FAILED,)
