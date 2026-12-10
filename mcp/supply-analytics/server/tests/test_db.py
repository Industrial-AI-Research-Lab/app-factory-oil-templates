from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from supply_analytics_mcp.db import resolve_database_path


class _Response:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_args: object) -> bool:
        return False


def test_url_is_fetched_once_then_cached(monkeypatch, tmp_path: Path, supply_db: Path):
    calls = {"n": 0}
    payload = supply_db.read_bytes()

    def fake_urlopen(url: str, timeout: int = 30) -> _Response:
        calls["n"] += 1
        assert url == "http://example.test/supply.sqlite"
        return _Response(payload)

    monkeypatch.setattr(
        "supply_analytics_mcp.db.urllib.request.urlopen", fake_urlopen
    )
    monkeypatch.delenv("SUPPLY_DB_PATH", raising=False)
    monkeypatch.setenv("SUPPLY_DB_URL", "http://example.test/supply.sqlite")
    first = resolve_database_path(tmp_path)
    second = resolve_database_path(tmp_path)
    assert calls["n"] == 1
    assert first == second == tmp_path / "supply.sqlite"
    assert first.read_bytes() == payload


def test_parallel_resolves_fetch_the_url_once(
    monkeypatch, tmp_path: Path, supply_db: Path
):
    calls = {"n": 0}
    payload = supply_db.read_bytes()

    def fake_urlopen(url: str, timeout: int = 30) -> _Response:
        calls["n"] += 1
        return _Response(payload)

    monkeypatch.setattr(
        "supply_analytics_mcp.db.urllib.request.urlopen", fake_urlopen
    )
    monkeypatch.delenv("SUPPLY_DB_PATH", raising=False)
    monkeypatch.setenv("SUPPLY_DB_URL", "http://example.test/supply.sqlite")
    with ThreadPoolExecutor(max_workers=8) as pool:
        paths = list(pool.map(lambda _: resolve_database_path(tmp_path), range(8)))
    assert calls["n"] == 1
    assert set(paths) == {tmp_path / "supply.sqlite"}
    assert paths[0].read_bytes() == payload
