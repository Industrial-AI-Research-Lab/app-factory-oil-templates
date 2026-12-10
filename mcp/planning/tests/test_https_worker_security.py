"""The isolated HTTPS worker, which is planning's only HTTPS path: address refusals, redirects, bounds and the protocol.

Connections are fakes; DNS is `socket.getaddrinfo` replaced per test. ADDRESS_TABLE must match the copy in
mcp/works-csv/tests/test_download_https.py. Edit both or neither.
"""

import io
import socket
import time
from types import SimpleNamespace

import pytest

from planning_adapter import https_transfer
from planning_adapter import https_worker as worker
from planning_adapter.config import E_DOWNLOAD_FAILED, E_URL_FORBIDDEN, E_URL_INVALID


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch):
    """A lookup a test did not stub fails that test: results must not depend on the resolver."""

    def refuse(host, *args, **kwargs):
        pytest.fail(f"unstubbed DNS lookup for {host!r}")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)


PUBLIC = "8.8.8.8"
ALLOWED = ["example.com", "other.example"]

# Same table as works-csv's test_download_https.py::ADDRESS_TABLE.
ADDRESS_TABLE = [
    ("8.8.8.8", True),
    ("2001:4860:4860::8888", True),
    ("::ffff:8.8.8.8", True),
    ("10.0.0.5", False),
    ("172.16.0.1", False),
    ("192.168.1.1", False),
    ("127.0.0.1", False),
    ("::1", False),
    ("::ffff:127.0.0.1", False),
    ("169.254.169.254", False),
    ("fe80::1", False),
    ("100.64.0.1", False),
    ("224.0.0.1", False),
    ("0.0.0.0", False),
    ("::", False),
    ("fec0::1", False),
    ("64:ff9b::a00:1", False),
    ("64:ff9b::7f00:1", False),
    ("64:ff9b::808:808", True),
    ("2002:c0a8:101::1", False),
    ("2002:7f00:1::1", False),
    ("2002:808:808::1", True),
    ("240.0.0.1", False),
    ("bad", False),
    ("", False),
]


def _dns(monkeypatch, answers):
    """`answers` maps host -> list of addresses; every host gets PUBLIC when not listed."""
    monkeypatch.setattr(worker.socket, "getaddrinfo", lambda host, *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", (address, 443)) for address in answers.get(host, [PUBLIC])
    ])


class _Response:
    def __init__(self, status=200, headers=None, chunks=(b"a,b\n",)):
        self.status = status
        self._headers = headers or {}
        self._chunks = list(chunks)
        self.closed = False

    def getheader(self, name, default=None):
        return self._headers.get(name, default)

    def read1(self, size):
        return self._chunks.pop(0) if self._chunks else b""

    def close(self):
        self.closed = True


def _connections(monkeypatch, responses):
    """Fake `Connection` that serves `responses` in order and records (host, pinned address) for each connect."""
    pinned, script = [], list(responses)

    class FakeConnection:
        def __init__(self, host, address, port, timeout):
            pinned.append((host, address))

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return script.pop(0)

        def close(self):
            pass

    monkeypatch.setattr(worker, "Connection", FakeConnection)
    return pinned


def _download(url, *, allowed=ALLOWED, limit=100, redirects=2):
    return worker.download({"url": url, "allowed": allowed, "deadline": time.monotonic() + 10,
                            "limit": limit, "redirects": redirects})


@pytest.mark.parametrize("address", ["127.0.0.1", "169.254.169.254", "::1", "224.0.0.1", "bad"])
def test_worker_rejects_any_non_public_dns_answer(monkeypatch, address):
    monkeypatch.setattr(worker.socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", (address, 443)),
    ])
    monkeypatch.setattr(worker, "Connection", lambda *a: pytest.fail("connected before validation"))
    with pytest.raises(worker.Refused) as error:
        _download("https://example.com/a", allowed=["example.com"])
    assert error.value.status == worker.FORBIDDEN


@pytest.mark.parametrize("address,public", ADDRESS_TABLE)
def test_public_address_table(address, public):
    assert worker.public_address(address) is public


def test_worker_revalidates_redirect_and_pins_address(monkeypatch):
    _dns(monkeypatch, {"example.com": [PUBLIC], "other.example": ["127.0.0.1"]})
    pinned = _connections(monkeypatch, [_Response(302, {"Location": "https://other.example/a"})])
    with pytest.raises(worker.Refused) as error:
        _download("https://example.com/a")
    assert error.value.status == worker.FORBIDDEN
    assert pinned == [("example.com", PUBLIC)]


def test_redirect_to_a_host_outside_the_allowlist_is_refused_before_any_connection(monkeypatch):
    _dns(monkeypatch, {})
    pinned = _connections(monkeypatch, [_Response(302, {"Location": "https://evil.invalid/x.csv"})])
    with pytest.raises(worker.Refused) as error:
        _download("https://example.com/a")
    assert error.value.status == worker.FORBIDDEN
    assert pinned == [("example.com", PUBLIC)]


@pytest.mark.parametrize(
    "url",
    ["http://example.com/a", "https://user:pw@example.com/a", "https://example.com:0/a", "https://example.com/",
     "https://example.com:notaport/a", "https://example.com#frag/a"],
)
def test_malformed_urls_are_invalid_and_never_resolved(monkeypatch, url):
    monkeypatch.setattr(worker.socket, "getaddrinfo", lambda *a, **k: pytest.fail("resolved an invalid URL"))
    with pytest.raises(worker.Refused) as error:
        _download(url)
    assert error.value.status == worker.INVALID


@pytest.mark.parametrize(
    "responses,status",
    [
        ([_Response(404)], worker.FAILED),
        ([_Response(304)], worker.FAILED),
        ([_Response(302, {})], worker.FAILED),
        ([_Response(200, {"Content-Length": "-1"})], worker.FAILED),
        ([_Response(200, {"Content-Length": "101"})], worker.TOO_LARGE),
        ([_Response(200, chunks=[b"x" * 60, b"x" * 60])], worker.TOO_LARGE),
        ([_Response(302, {"Location": "https://example.com/r"})] * 3, worker.FAILED),
    ],
    ids=["404", "304", "redirect-without-location", "negative-length", "declared-too-large", "body-too-large",
         "redirect-loop"],
)
def test_status_and_size_refusals(monkeypatch, responses, status):
    _dns(monkeypatch, {})
    _connections(monkeypatch, responses)
    with pytest.raises(worker.Refused) as error:
        _download("https://example.com/a")
    assert error.value.status == status


def test_body_exactly_at_the_limit_is_returned(monkeypatch):
    _dns(monkeypatch, {})
    _connections(monkeypatch, [_Response(200, chunks=[b"x" * 50, b"x" * 50])])
    assert _download("https://example.com/a", limit=100) == b"x" * 100


def test_protocol_success_writes_status_zero_then_body(monkeypatch):
    _dns(monkeypatch, {})
    _connections(monkeypatch, [_Response(200, chunks=[b"a,b\n"])])
    out = io.BytesIO()
    monkeypatch.setattr(worker.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(
        b'{"url": "https://example.com/a", "allowed": ["example.com"], "deadline": %f, "limit": 100, "redirects": 2}'
        % (time.monotonic() + 10))))
    monkeypatch.setattr(worker.sys, "stdout", SimpleNamespace(buffer=out))
    worker.main()
    assert out.getvalue() == worker.SUCCESS + b"a,b\n"


def test_protocol_refusal_writes_only_the_forbidden_status(monkeypatch):
    out = io.BytesIO()
    monkeypatch.setattr(worker.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(
        b'{"url": "https://evil.invalid/a", "allowed": ["example.com"], "deadline": %f, "limit": 100, "redirects": 2}'
        % (time.monotonic() + 10))))
    monkeypatch.setattr(worker.sys, "stdout", SimpleNamespace(buffer=out))
    monkeypatch.setattr(worker.socket, "getaddrinfo", lambda *a, **k: pytest.fail("resolved a refused host"))
    worker.main()
    assert out.getvalue() == worker.FORBIDDEN


@pytest.mark.parametrize(
    "raw,expected",
    [
        (worker.SUCCESS + b"a,b\n", b"a,b\n"),
        (worker.FORBIDDEN, E_URL_FORBIDDEN),
        (worker.INVALID, E_URL_INVALID),
        (worker.TOO_LARGE, E_DOWNLOAD_FAILED),
        (worker.TIMED_OUT, E_DOWNLOAD_FAILED),
        (worker.FAILED, E_DOWNLOAD_FAILED),
        (b"", E_DOWNLOAD_FAILED),
    ],
    ids=["success", "forbidden", "invalid", "too-large", "timed-out", "failed", "no-output"],
)
def test_the_parent_maps_each_worker_status_to_a_safe_code(monkeypatch, raw, expected):
    monkeypatch.setattr(https_transfer, "run_isolated", lambda *a, **k: raw)
    if isinstance(expected, bytes):
        assert https_transfer.download_https("https://example.com/a", frozenset(ALLOWED), time.monotonic() + 5) == expected
    else:
        with pytest.raises(Exception, match=expected):
            https_transfer.download_https("https://example.com/a", frozenset(ALLOWED), time.monotonic() + 5)


def test_the_parent_maps_a_timeout_to_a_download_failure(monkeypatch):
    def timed_out(*a, **k):
        raise TimeoutError

    monkeypatch.setattr(https_transfer, "run_isolated", timed_out)
    with pytest.raises(Exception, match=E_DOWNLOAD_FAILED):
        https_transfer.download_https("https://example.com/a", frozenset(ALLOWED), time.monotonic() + 5)


def test_every_redirect_hop_is_resolved_and_pinned_separately(monkeypatch):
    lookups = []

    def resolver(host, *args, **kwargs):
        lookups.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (PUBLIC, 443))]

    monkeypatch.setattr(worker.socket, "getaddrinfo", resolver)
    pinned = _connections(monkeypatch, [_Response(302, {"Location": "https://other.example/b"}), _Response(200, chunks=[b"ok"])])
    assert _download("https://example.com/a") == b"ok"
    assert lookups == ["example.com", "other.example"]
    assert pinned == [("example.com", PUBLIC), ("other.example", PUBLIC)]
