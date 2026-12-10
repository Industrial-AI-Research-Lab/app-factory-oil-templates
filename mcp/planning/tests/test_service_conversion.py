"""Service conversion contracts: SAMPO frames to the public result, and the output date format.

Malformed frames (duplicate, partial, bad counts) must fail with a safe code; no run is reported complete.
"""

from datetime import datetime

import pytest

import planning_adapter.service as svc  # noqa: E402
from service_fakes import START, frame_row, install, req  # noqa: E402


def test_convert_duplicate_task_id_fails(monkeypatch):
    install(
        monkeypatch,
        items=[
            frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"c": 1}),
            frame_row("A1", datetime(2026, 1, 6), datetime(2026, 1, 7), {"c": 1}),
        ],
    )
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        svc.schedule_project(req())


def test_convert_partial_frame_rejected(monkeypatch):
    # Only A1 of [A1, B1] scheduled: never report a complete project.
    install(monkeypatch, items=[frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 8), {"c": 2})])
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        svc.schedule_project(req())


def test_convert_workers_string_cell(monkeypatch):
    install(
        monkeypatch,
        items=[
            frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), "{'a': 2}"),
            frame_row("B1", datetime(2026, 1, 6), datetime(2026, 1, 7), {}),
        ],
    )
    out = svc.schedule_project(req(), project_start_date=START)
    assert [(r.name, r.count) for r in out.works[0].resources] == [("a", 2)]


def test_convert_workers_bad_count_internal(monkeypatch):
    install(monkeypatch, items=[frame_row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"a": True})])
    with pytest.raises(RuntimeError, match="E_INTERNAL"):
        svc.schedule_project(req())


def test_is_domain_error_two_args_is_internal():
    assert svc._is_domain_error(RuntimeError("E_SCHEDULING_FAILED", "extra")) is False
    assert svc._is_domain_error(ValueError("E_SCHEDULING_FAILED")) is True


def test_works_datetimes_serialize_as_rfc3339():
    from datetime import datetime

    from planning_adapter.models import ScheduledWork

    w = ScheduledWork(id="A", name="n", start=datetime(2026, 1, 5), finish=datetime(2026, 1, 6), duration_days=1.0)
    dumped = w.model_dump(mode="json")
    assert dumped["start"] == "2026-01-05T00:00:00Z"
    assert dumped["finish"] == "2026-01-06T00:00:00Z"
