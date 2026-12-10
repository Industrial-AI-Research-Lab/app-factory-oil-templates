"""Source loader contracts: isolated HTTPS dispatch, S3 bounds, and encoding behavior.

Worker-level HTTPS refusals (addresses, redirects, sizes) live in test_https_worker_security.py.
"""

import sys
import time
from types import ModuleType, SimpleNamespace

import pytest

import planning_adapter.source_loader as sl  # noqa: E402
from mcp_transport import s3_worker  # noqa: E402
from planning_adapter.config import (  # noqa: E402
    E_URL_FORBIDDEN,
    PLANNING_CSV_ALLOWED_HOSTS,
    PLANNING_CSV_ALLOWED_S3_BUCKETS,
    PLANNING_MAX_DOWNLOAD_BYTES,
)

GOOD_HOST = "allowed.invalid"


def _env(hosts: str | None = GOOD_HOST, buckets: str | None = "test") -> dict:
    env: dict = {}
    if hosts is not None:
        env[PLANNING_CSV_ALLOWED_HOSTS] = hosts
    if buckets is not None:
        env[PLANNING_CSV_ALLOWED_S3_BUCKETS] = buckets
    return env


def _https_returns(monkeypatch, raw: bytes) -> list:
    """Replace the isolated worker call; the calls list records (url, allowed, deadline)."""
    calls: list = []

    def fake(url, allowed, deadline):
        calls.append((url, allowed))
        return raw

    monkeypatch.setattr(sl, "download_https", fake)
    return calls


def test_https_is_fetched_only_through_the_isolated_worker(monkeypatch):
    calls = _https_returns(monkeypatch, b"a,b\n")
    out = sl.download_planning_csv(f"https://{GOOD_HOST}/a.csv", environ=_env())
    assert out.content == "a,b\n" and out.encoding == "utf-8-sig"
    assert calls == [(f"https://{GOOD_HOST}/a.csv", frozenset({GOOD_HOST}))]


def test_https_fail_closed_without_allowlist_and_no_worker_started(monkeypatch):
    calls = _https_returns(monkeypatch, b"a,b\n")
    for env in (_env(hosts=None), _env(hosts="  ")):
        with pytest.raises(Exception, match=E_URL_FORBIDDEN):
            sl.download_planning_csv(f"https://{GOOD_HOST}/a.csv", environ=env)
    assert calls == []


def test_empty_worker_payload_is_a_download_failure(monkeypatch):
    _https_returns(monkeypatch, b"")
    with pytest.raises(Exception, match="E_DOWNLOAD_FAILED"):
        sl.download_planning_csv(f"https://{GOOD_HOST}/a.csv", environ=_env())


def test_cp1251_fallback_and_label(monkeypatch):
    _https_returns(monkeypatch, "activity_id;name\nA1;Фундамент\n".encode("cp1251"))
    out = sl.download_planning_csv(f"https://{GOOD_HOST}/a.csv", environ=_env())
    assert out.encoding == "cp1251" and "Фундамент" in out.content


def test_cp1251_decodes_non_utf8_input(monkeypatch):
    _https_returns(monkeypatch, b"\xff\xfe\x00bad")
    assert sl.download_planning_csv(f"https://{GOOD_HOST}/a.csv", environ=_env()).encoding == "cp1251"


def test_ipv4_loopback_literal_is_refused_by_the_real_isolated_worker():
    """No stub and no lookup: a literal address is validated by the real subprocess and refused before any connection."""
    with pytest.raises(Exception, match=E_URL_FORBIDDEN):
        sl.download_planning_csv("https://127.0.0.1/x.csv", environ=_env(hosts="127.0.0.1"))


def test_ipv6_loopback_is_refused_by_the_real_isolated_worker():
    with pytest.raises(Exception, match=E_URL_FORBIDDEN):
        sl.download_planning_csv("https://[::1]/x.csv", environ=_env(hosts="::1"))


class _Body:
    def __init__(self, data: bytes):
        self._data = data

    def iter_content(self, size: int = 65536):
        yield self._data

    def close(self) -> None:
        pass


class _S3:
    def __init__(self, data: bytes = b"a,b\n", length=None):
        self._data = data
        self._length = length

    def head_object(self, Bucket: str, Key: str):
        return {} if self._length is None else {"ContentLength": self._length}

    def get_object(self, Bucket: str, Key: str):
        return {"Body": _Body(self._data)}


def test_s3_bucket_outside_allowlist_forbidden():
    with pytest.raises(Exception, match="E_URL_FORBIDDEN"):
        sl.download_planning_csv("s3://other/x.csv", environ=_env(buckets="test"), s3_client=_S3())


@pytest.mark.parametrize(
    "env", [_env(hosts=None, buckets=None), _env(hosts="  ", buckets=" , ")], ids=["unset", "blank"]
)
def test_an_unset_or_blank_s3_allowlist_closes_the_source(env):
    """Documented fail-closed: with no allow-list nothing is fetched from a bucket nobody allowed."""
    with pytest.raises(Exception, match="E_URL_FORBIDDEN"):
        sl.download_planning_csv("s3://test/x.csv", environ=env, s3_client=_S3())


def test_s3_head_lie_rejected():
    with pytest.raises(Exception, match="E_DOWNLOAD_FAILED"):
        sl.download_planning_csv("s3://test/x.csv", environ=_env(), s3_client=_S3(length=PLANNING_MAX_DOWNLOAD_BYTES + 1))


def test_s3_roundtrip_ok():
    out = sl.download_planning_csv("s3://test/x.csv", environ=_env(), s3_client=_S3(data="Фундамент\n".encode("cp1251")))
    assert out.encoding == "cp1251" and "Фундамент" in out.content


def test_s3_deadline_checked_after_head_before_get(monkeypatch):
    now = [10.0]
    monkeypatch.setattr(sl, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(sl, "PLANNING_FETCH_TIMEOUT_SECONDS", 5)

    class SlowHead(_S3):
        get_called = False

        def head_object(self, Bucket: str, Key: str):
            now[0] += 5.1
            return {}

        def get_object(self, Bucket: str, Key: str):
            self.get_called = True
            return super().get_object(Bucket=Bucket, Key=Key)

    client = SlowHead()
    with pytest.raises(Exception, match="download timed out"):
        sl.download_planning_csv("s3://test/x.csv", environ=_env(), s3_client=client)
    assert client.get_called is False


def test_s3_deadline_checked_after_get_and_closes_body(monkeypatch):
    now = [20.0]
    monkeypatch.setattr(sl, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(sl, "PLANNING_FETCH_TIMEOUT_SECONDS", 5)

    class TrackedBody(_Body):
        closed = False

        def close(self) -> None:
            self.closed = True

    class SlowGet(_S3):
        body = TrackedBody(b"a,b\n")

        def get_object(self, Bucket: str, Key: str):
            now[0] += 5.1
            return {"Body": self.body}

    client = SlowGet()
    with pytest.raises(Exception, match="download timed out"):
        sl.download_planning_csv("s3://test/x.csv", environ=_env(), s3_client=client)
    assert client.body.closed is True


def test_drain_updates_streaming_socket_timeout():
    timeout_values = []

    assert sl._drain(_Body(b"chunk"), time.monotonic() + 5, arm=timeout_values.append) == b"chunk"
    assert timeout_values and all(timeout > 0 for timeout in timeout_values)


def test_s3_client_uses_remaining_timeout_without_retries(monkeypatch):
    """The SDK client that the S3 worker builds: one attempt, the same timeout for connect and read."""
    configs = []
    client = object()

    class Config:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    boto3 = ModuleType("boto3")
    boto3.client = lambda service, *, config: (configs.append((service, config)) or client)
    botocore = ModuleType("botocore")
    botocore.config = ModuleType("botocore.config")
    botocore.config.Config = Config
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "botocore", botocore)
    monkeypatch.setitem(sys.modules, "botocore.config", botocore.config)

    assert s3_worker.create_client(2.0) is client
    service, config = configs[0]
    assert service == "s3"
    assert config.kwargs["connect_timeout"] == 2.0
    assert config.kwargs["read_timeout"] == 2.0
    assert config.kwargs["retries"]["total_max_attempts"] == 1
