
from datetime import date, datetime
from types import SimpleNamespace

import planning_adapter.service as svc
from planning_adapter.models import PlanningRow, ScheduleProjectRequest

START = date(2026, 1, 5)
URL = "https://example.invalid/data.csv"


def req(**kw) -> ScheduleProjectRequest:
    base = {"csv_url": URL, "algorithm": "heft", "optimization_objective": "min_time"}
    base.update(kw)
    return ScheduleProjectRequest(**base)  # type: ignore[arg-type]


def rows2():
    return [
        PlanningRow(activity_id="A1", activity_name="Alpha", volume=1.0, measurement="pcs"),
        PlanningRow(activity_id="B1", activity_name="Beta", volume=2.0, measurement="pcs"),
    ]


def frame_row(tid: str, start: datetime, finish: datetime, workers, contractor="C1"):
    return SimpleNamespace(
        task_id=tid,
        start=start,
        finish=finish,
        workers=workers,
        contractor=contractor,
        scheduled_work_object=SimpleNamespace(contractor_id=contractor),
    )


class FakeFrame:
    """Minimal frame exposing itertuples like the source schedule."""

    def __init__(self, items):
        self._items = list(items)

    def itertuples(self, index=False):  # noqa: ANN001, ANN202
        return list(self._items)


def scheduled_with(items, dump=None, has_dump=True):
    sched = SimpleNamespace(merged_stages_datetime_df=lambda _dt: FakeFrame(items), full_schedule_df=FakeFrame(items))
    obj = SimpleNamespace(schedule=sched)
    if has_dump:
        obj.dumpd = lambda: dump
    return obj


def install(monkeypatch, *, items, dump=None, has_dump=True, fail_at=None, fail_exc=None):
    calls: list[str] = []
    seen: dict = {}
    made_rows = rows2()
    built = SimpleNamespace(
        work_graph=SimpleNamespace(tag="wg"), edges=(), activity_ids={row.activity_id: row.activity_id for row in made_rows}
    )

    def fake_load(csv_url, *, environ=None, s3_client=None):
        calls.append("load")
        seen["load"] = (csv_url, environ, s3_client)
        if fail_at == "load":
            raise fail_exc
        return made_rows

    def fake_catalog(environ):
        calls.append("catalog")
        seen["catalog"] = environ
        return SimpleNamespace(tag="catalog")

    class FakeEstimator:
        unmatched = frozenset()

        def __init__(self, catalog, wide_bounds=False):
            calls.append("estimator")
            seen["estimator"] = (catalog.tag, wide_bounds)

    def fake_build(r, e):
        calls.append("graph")
        seen["build"] = (r, e)
        if fail_at == "graph":
            raise fail_exc
        return built

    def fake_run(wg, est, request, start_date, scaler):
        calls.append("scheduler")
        seen["run"] = (wg, est, request, start_date, scaler)
        if fail_at == "scheduler":
            raise fail_exc
        return scheduled_with(items, dump=dump, has_dump=has_dump)

    monkeypatch.setattr(svc, "load_planning_rows", fake_load)
    monkeypatch.setattr(svc, "load_catalog", fake_catalog)
    monkeypatch.setattr(svc, "NormativeWorkEstimator", FakeEstimator)
    monkeypatch.setattr(svc, "build_work_graph", fake_build)
    monkeypatch.setattr(svc, "run_scheduling_pipeline", fake_run)
    return calls, seen, made_rows
