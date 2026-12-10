from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
import urllib.request
from pathlib import Path

_FETCH_LOCK = threading.Lock()


class DatabaseError(RuntimeError):
    pass


def _authorizer(action: int, *_args: object) -> int:
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_TRANSACTION,
    }
    if action in allowed:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _cache_dir() -> Path:
    return Path(os.environ.get("SUPPLY_DB_CACHE", "/tmp/supply-analytics"))


def resolve_database_path(cache_dir: Path | None = None) -> Path:
    local = (os.environ.get("SUPPLY_DB_PATH") or "").strip()
    if local:
        path = Path(local)
        if not path.is_file():
            raise DatabaseError(f"database file is missing: {path}")
        return path
    url = (os.environ.get("SUPPLY_DB_URL") or "").strip()
    if not url:
        raise DatabaseError("SUPPLY_DB_PATH or SUPPLY_DB_URL is required")
    folder = cache_dir or _cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "supply.sqlite"
    with _FETCH_LOCK:
        if target.is_file():
            return target
        handle, tmp_name = tempfile.mkstemp(
            prefix="supply-", suffix=".sqlite", dir=folder
        )
        os.close(handle)
        tmp_path = Path(tmp_name)
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                tmp_path.write_bytes(response.read())
            os.replace(tmp_path, target)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise DatabaseError(f"failed to fetch database: {exc}") from exc
        return target


def connect_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise DatabaseError(str(exc)) from exc
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    connection.set_authorizer(_authorizer)
    return connection
