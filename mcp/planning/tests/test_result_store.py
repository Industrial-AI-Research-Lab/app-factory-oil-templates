"""Result store and file mode contracts: stored schedule bytes, artifact cards and the large-project mode,
against a fake S3 client."""

import hashlib
import json
from datetime import date, datetime, timezone

import pytest

import planning_adapter.file_mode as fm
from planning_adapter.config import (
    E_RESULT_STORE_UNAVAILABLE,
    E_RESULT_TOO_LARGE,
    PLANNING_FILE_MAX_ROWS,
)
from planning_adapter.errors import PlanningRuntimeError
from planning_adapter.models import ContractorInfo, ScheduleProjectRequest, ScheduleResult, ScheduledWork
from planning_adapter.result_store import (
    ResultStoreConfig,
    load_result_store_config,
    publish_schedule,
    schedule_bytes,
)

ENV = {"PLANNING_RESULT_BUCKET": "results-bucket", "PLANNING_RESULT_PREFIX": "planning-results/"}


class FakeS3:
    def __init__(self, fail=False):
        self.puts, self.fail = [], fail

    def put_object(self, **kwargs):
        if self.fail:
            raise OSError("secret-endpoint.internal refused")
        self.puts.append(kwargs)


def _result(works=1):
    start = datetime(2026, 1, 5, tzinfo=timezone.utc)
    finish = datetime(2026, 1, 9, tzinfo=timezone.utc)
    return ScheduleResult(
        project_name="p",
        project_start_date=date(2026, 1, 5),
        project_end_date=date(2026, 1, 9),
        contractors=[ContractorInfo(id="alpha", name="Alpha")],
        algorithm="heft",
        optimization_objective="min_time",
        execution_time=0.1,
        works=[
            ScheduledWork(
                id=f"W{i}",
                name="w",
                start=start,
                finish=finish,
                duration_days=4.0,
                contractor="Alpha",
                contractor_id="alpha",
            )
            for i in range(works)
        ],
    )


def _request():
    return ScheduleProjectRequest(csv_url="s3://in-bucket/p.csv", algorithm="heft", optimization_objective="min_time")


def test_config_absent_means_no_store():
    assert load_result_store_config({}) is None
    assert load_result_store_config({"PLANNING_RESULT_BUCKET": "  "}) is None


def test_config_defaults_and_prefix_normalized():
    cfg = load_result_store_config({"PLANNING_RESULT_BUCKET": "results-bucket"})
    assert cfg == ResultStoreConfig("results-bucket", "planning-results", 10_000_000)
    assert load_result_store_config(ENV).prefix == "planning-results"


@pytest.mark.parametrize(
    "env",
    [
        {"PLANNING_RESULT_BUCKET": "Bad_Bucket"},
        {"PLANNING_RESULT_BUCKET": "ok-bucket", "PLANNING_RESULT_PREFIX": "../escape"},
        {"PLANNING_RESULT_BUCKET": "ok-bucket", "PLANNING_RESULT_MAX_BYTES": "abc"},
        {"PLANNING_RESULT_BUCKET": "ok-bucket", "PLANNING_RESULT_MAX_BYTES": "10"},
        {"PLANNING_RESULT_BUCKET": "ok-bucket", "PLANNING_RESULT_MAX_BYTES": "99999999999"},
    ],
)
def test_invalid_config_is_unavailable_without_leaking_values(env):
    with pytest.raises(PlanningRuntimeError) as exc:
        load_result_store_config(env)
    assert exc.value.code == E_RESULT_STORE_UNAVAILABLE
    assert all(value not in str(exc.value) for value in env.values())


@pytest.mark.parametrize(
    "value,accepted",
    [
        ("1023", False),
        ("1024", True),
        ("10000000", True),
        ("10000001", False),
    ],
    ids=["min-1", "min", "ceiling", "ceiling+1"],
)
def test_result_size_limit_is_accepted_exactly_between_1024_and_10_million(value, accepted):
    """The accepted PLANNING_RESULT_MAX_BYTES range: both edges in, one past either edge out."""
    env = {"PLANNING_RESULT_BUCKET": "ok-bucket", "PLANNING_RESULT_MAX_BYTES": value}
    if accepted:
        assert load_result_store_config(env).max_bytes == int(value)
    else:
        with pytest.raises(PlanningRuntimeError) as exc:
            load_result_store_config(env)
        assert exc.value.code == E_RESULT_STORE_UNAVAILABLE


def test_publish_card_matches_stored_bytes_and_has_no_signed_url():
    client, cfg = FakeS3(), load_result_store_config(ENV)
    card = publish_schedule(_result(), cfg, s3_client=client)
    (put,) = client.puts
    body = put["Body"]
    assert put["Bucket"] == "results-bucket" and put["Key"].startswith("planning-results/")
    assert card.uri == f"s3://results-bucket/{put['Key']}"
    assert card.sha256 == hashlib.sha256(body).hexdigest() == put["Metadata"]["sha256"]
    assert card.size_bytes == len(body) and card.work_count == 1 and card.format == "json"
    assert "X-Amz" not in card.model_dump_json() and "http" not in card.model_dump_json()
    stored = json.loads(body)
    assert "artifact" not in stored and stored["schema_version"] == "1.1"


def test_schedule_bytes_is_deterministic_and_bounded():
    assert schedule_bytes(_result(), 10_000_000) == schedule_bytes(_result(), 10_000_000)
    with pytest.raises(PlanningRuntimeError) as exc:
        schedule_bytes(_result(works=50), 1024)
    assert exc.value.code == E_RESULT_TOO_LARGE


def test_too_large_never_writes():
    client = FakeS3()
    with pytest.raises(PlanningRuntimeError) as exc:
        publish_schedule(_result(works=50), ResultStoreConfig("results-bucket", "p", 1024), s3_client=client)
    assert exc.value.code == E_RESULT_TOO_LARGE and client.puts == []


def test_write_failure_is_structured_and_safe():
    with pytest.raises(PlanningRuntimeError) as exc:
        publish_schedule(_result(), load_result_store_config(ENV), s3_client=FakeS3(fail=True))
    assert exc.value.code == E_RESULT_STORE_UNAVAILABLE
    assert "secret-endpoint" not in str(exc.value)


def test_inline_result_gets_artifact_only_when_store_is_configured(monkeypatch):
    monkeypatch.setattr(fm, "schedule_project", lambda request, **kw: _result())
    client = FakeS3()
    stored = fm.schedule_project_stored(_request(), environ=ENV, result_client=client)
    assert stored.artifact is not None and len(client.puts) == 1
    plain = fm.schedule_project_stored(_request(), environ={})
    assert plain.artifact is None


def test_inline_write_failure_fails_the_call(monkeypatch):
    monkeypatch.setattr(fm, "schedule_project", lambda request, **kw: _result())
    with pytest.raises(PlanningRuntimeError) as exc:
        fm.schedule_project_stored(_request(), environ=ENV, result_client=FakeS3(fail=True))
    assert exc.value.code == E_RESULT_STORE_UNAVAILABLE


def test_broken_store_config_fails_before_calculation(monkeypatch):
    calls = []
    monkeypatch.setattr(fm, "schedule_project", lambda request, **kw: calls.append(1) or _result())
    with pytest.raises(PlanningRuntimeError):
        fm.schedule_project_stored(_request(), environ={"PLANNING_RESULT_BUCKET": "Bad_Bucket"})
    assert calls == []


def test_file_mode_returns_card_and_summary_with_the_raised_row_limit(monkeypatch):
    seen = {}

    def fake(request, **kw):
        seen.update(kw)
        return _result()

    monkeypatch.setattr(fm, "schedule_project", fake)
    response = fm.schedule_project_file(_request(), environ=ENV, result_client=FakeS3())
    assert seen["max_rows"] == PLANNING_FILE_MAX_ROWS
    assert response.schema_version == "planning-file-result/v1"
    assert response.summary["work_count"] == 1 and response.summary["contractor_count"] == 1
    # One meaning of "duration" in the whole contract: finish minus start, for the project as for its only work
    # (5 to 9 January).
    assert response.summary["duration_days"] == 4 == _result().works[0].duration_days
    assert "works" not in response.model_dump()  # the schedule itself is not in the response


def test_file_mode_without_store_refuses_before_calculation(monkeypatch):
    calls = []
    monkeypatch.setattr(fm, "schedule_project", lambda request, **kw: calls.append(1) or _result())
    with pytest.raises(PlanningRuntimeError) as exc:
        fm.schedule_project_file(_request(), environ={})
    assert exc.value.code == E_RESULT_STORE_UNAVAILABLE and calls == []


def test_aborted_before_publish_skips_s3_write(monkeypatch):
    from planning_adapter.config import E_SCHEDULING_FAILED

    client = FakeS3()
    with pytest.raises(PlanningRuntimeError) as exc:
        publish_schedule(_result(), load_result_store_config(ENV), s3_client=client, should_abort=lambda: True)
    assert exc.value.code == E_SCHEDULING_FAILED and client.puts == []

    aborted = [False]

    def calc(request, **kw):
        aborted[0] = True
        return _result()

    monkeypatch.setattr(fm, "schedule_project", calc)
    for fn in (fm.schedule_project_stored, fm.schedule_project_file):
        aborted[0] = False
        with pytest.raises(PlanningRuntimeError) as exc:
            fn(_request(), environ=ENV, result_client=client, should_abort=lambda: aborted[0])
        assert exc.value.code == E_SCHEDULING_FAILED and client.puts == []
