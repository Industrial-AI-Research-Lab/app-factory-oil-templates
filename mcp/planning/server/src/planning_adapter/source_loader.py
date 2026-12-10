"""Bounded csv_url loading. HTTPS runs only in the isolated worker (`https_transfer`); S3 in its own supervised worker.

Pure rules (allowlists, S3 URLs, size, encodings) live in `download_policy`.
"""

import logging
import os
import time
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit

from .config import (
    E_DOWNLOAD_FAILED,
    E_INTERNAL,
    E_URL_FORBIDDEN,
    E_URL_INVALID,
    PLANNING_CSV_ALLOWED_HOSTS,
    PLANNING_CSV_ALLOWED_S3_BUCKETS,
    PLANNING_FETCH_TIMEOUT_SECONDS,
    PLANNING_MAX_DOWNLOAD_BYTES,
)
from .download_policy import (
    DownloadedPlanningCsv,
    allowlist,
    call_client,
    check_declared_length,
    close_quietly,
    decode_csv,
    fail,
    push_chunk,
    s3_body,
    split_s3,
)
from .errors import PlanningRuntimeError, PlanningValidationError
from .https_transfer import download_https
from .s3_transfer import S3TransferTooLarge, download_s3

__all__ = ("DownloadedPlanningCsv", "download_planning_csv")


logger = logging.getLogger(__name__)


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise fail(E_DOWNLOAD_FAILED, "download timed out")
    return remaining


def _drain(src: object, deadline: float, *, arm: Callable[[float], object] | None = None) -> bytes:
    """Bounded body bytes. `arm`, when given, is called before each read with the time left; nothing is looked up on
    `src` to decide that. E_DOWNLOAD_FAILED on read error or overflow; the error class is logged."""
    out = bytearray()
    try:
        for attr in ("iter_content", "iter_chunks"):
            fn = getattr(src, attr, None)
            if callable(fn):
                chunks = iter(fn(65536))
                while True:
                    _remaining(deadline)
                    if arm is not None:
                        arm(_remaining(deadline))
                    try:
                        chunk = next(chunks)
                    except StopIteration:
                        return bytes(out)
                    _remaining(deadline)
                    push_chunk(out, chunk)
        read = getattr(src, "read", None)
        if not callable(read):
            raise fail(E_DOWNLOAD_FAILED, "download failed")
        while True:
            remaining = _remaining(deadline)
            if arm is not None:
                arm(remaining)
            chunk = read(65536)
            _remaining(deadline)
            if not chunk:
                return bytes(out)
            push_chunk(out, chunk)
    except PlanningValidationError:
        raise
    except Exception as exc:
        logger.warning("[SOURCE_LOADER] step=drain error_type=%s -- body read failed", type(exc).__name__)
        raise fail(E_DOWNLOAD_FAILED, "download failed") from None


def _fetch_s3(url: str, allowed: frozenset[str], s3: object | None, deadline: float) -> bytes:
    """S3 bytes after the allowlist and size checks; an injected `s3` runs in-process and must honor the deadline."""
    bucket, key = split_s3(url)
    if bucket not in allowed:
        raise fail(E_URL_FORBIDDEN, "bucket not allowlisted")
    _remaining(deadline)
    if s3 is None:
        try:
            return download_s3(bucket, key, deadline, PLANNING_MAX_DOWNLOAD_BYTES)
        except S3TransferTooLarge:
            raise fail(E_DOWNLOAD_FAILED, "download too large") from None
        except TimeoutError:
            raise fail(E_DOWNLOAD_FAILED, "download timed out") from None
        except Exception:
            raise fail(E_DOWNLOAD_FAILED, "download failed") from None
    head_fn = getattr(s3, "head_object", None)
    if callable(head_fn):
        _remaining(deadline)
        head = call_client(head_fn, Bucket=bucket, Key=key)
        _remaining(deadline)
        if isinstance(head, Mapping):
            declared = head.get("ContentLength", head.get("Content-Length"))
            if declared is not None:
                check_declared_length(declared)
    get_fn = getattr(s3, "get_object", None)
    if not callable(get_fn):
        raise fail(E_DOWNLOAD_FAILED, "download failed")
    _remaining(deadline)
    body = s3_body(call_client(get_fn, Bucket=bucket, Key=key))
    if body is None:
        raise fail(E_DOWNLOAD_FAILED, "download failed")
    try:
        _remaining(deadline)
        return _drain(body, deadline)
    finally:
        close_quietly(body)


def download_planning_csv(
    csv_url: object,
    *,
    environ: Mapping[str, str] | None = None,
    s3_client: object | None = None,
) -> DownloadedPlanningCsv:
    """Download within size and time bounds. Errors carry safe E_* codes only.

    HTTPS always runs in the isolated worker; `s3_client` is the only injectable seam.
    """
    try:
        deadline = time.monotonic() + PLANNING_FETCH_TIMEOUT_SECONDS
        if isinstance(csv_url, bool) or not isinstance(csv_url, str):
            raise fail(E_URL_INVALID, "invalid URL")
        target = csv_url.strip()
        if not target:
            raise fail(E_URL_INVALID, "invalid URL")
        env: Mapping[str, str] = environ if environ is not None else os.environ
        try:
            scheme = urlsplit(target).scheme
        except ValueError:
            raise fail(E_URL_INVALID, "invalid URL") from None
        if scheme == "https":
            hosts = allowlist(env.get(PLANNING_CSV_ALLOWED_HOSTS) if isinstance(env, Mapping) else None, lower=True)
            if not hosts:
                raise fail(E_URL_FORBIDDEN, "host not allowlisted")
            raw = download_https(target, hosts, deadline)
        elif scheme == "s3":
            buckets = allowlist(
                env.get(PLANNING_CSV_ALLOWED_S3_BUCKETS) if isinstance(env, Mapping) else None, lower=False
            )
            if not buckets:
                raise fail(E_URL_FORBIDDEN, "bucket not allowlisted")
            raw = _fetch_s3(target, buckets, s3_client, deadline)
        else:
            raise fail(E_URL_INVALID, "unsupported URL scheme")
        if not raw:
            raise fail(E_DOWNLOAD_FAILED, "download failed")
        text, encoding = decode_csv(raw)
        try:
            return DownloadedPlanningCsv(content=text, encoding=encoding)
        except Exception:
            raise PlanningRuntimeError(E_INTERNAL) from None
    except (PlanningValidationError, PlanningRuntimeError):
        raise
    except Exception:
        raise PlanningRuntimeError(E_INTERNAL) from None
