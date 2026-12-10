"""Pure rules of the csv_url loader: allowlists, S3 URLs, size limits and encodings.

No clock, no network, no DNS. HTTPS checks live in the isolated worker (`https_worker`), not here.
"""

from collections.abc import Callable, Mapping
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from .config import (
    E_DOWNLOAD_FAILED,
    E_ENCODING_UNSUPPORTED,
    E_URL_INVALID,
    PLANNING_CSV_ENCODINGS,
    PLANNING_MAX_DOWNLOAD_BYTES,
)
from .errors import PlanningValidationError

__all__ = (
    "DownloadedPlanningCsv",
    "allowlist",
    "check_declared_length",
    "close_quietly",
    "decode_csv",
    "call_client",
    "fail",
    "push_chunk",
    "s3_body",
    "split_s3",
)


class DownloadedPlanningCsv(BaseModel):
    """Decoded Planning CSV payload with the exact encoding label (one of `PLANNING_CSV_ENCODINGS`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    content: str
    encoding: Literal["utf-8-sig", "cp1251"]


def fail(code: str, hint: str) -> PlanningValidationError:
    """A safe error without URL, body or exception text."""
    return PlanningValidationError(code, hint)


def allowlist(raw: object, *, lower: bool = True) -> frozenset[str]:
    """Comma-separated allowlist as a set; a non-string (unset variable) gives an empty set, which refuses everything."""
    if not isinstance(raw, str):
        return frozenset()
    return frozenset(p.strip().lower() if lower else p.strip() for p in raw.split(",") if p.strip())


def check_declared_length(raw: object) -> None:
    """Refuse a declared size that is malformed, negative or over the limit, before any byte is read."""
    try:
        size = int(str(raw).strip())
    except (ValueError, AttributeError):
        raise fail(E_DOWNLOAD_FAILED, "download failed") from None
    if size < 0:
        raise fail(E_DOWNLOAD_FAILED, "download failed")
    if size > PLANNING_MAX_DOWNLOAD_BYTES:
        raise fail(E_DOWNLOAD_FAILED, "download too large")


def push_chunk(out: bytearray, chunk: object) -> None:
    """Append one chunk, enforcing the size bound; E_DOWNLOAD_FAILED on a bad chunk or on overflow."""
    if not chunk:
        return
    if isinstance(chunk, str):
        chunk = chunk.encode("utf-8")
    if not isinstance(chunk, (bytes, bytearray)):
        raise fail(E_DOWNLOAD_FAILED, "download failed")
    out.extend(chunk)
    if len(out) > PLANNING_MAX_DOWNLOAD_BYTES:
        raise fail(E_DOWNLOAD_FAILED, "download too large")


def call_client(function: Callable, **arguments: str) -> object:
    """Call a method of an injected S3 client; its own failure becomes the safe error, a domain error passes."""
    try:
        return function(**arguments)
    except PlanningValidationError:
        raise
    except Exception:
        raise fail(E_DOWNLOAD_FAILED, "download failed") from None


def split_s3(url: str) -> tuple[str, str]:
    """`s3://bucket/key` as (bucket, key); E_URL_INVALID on a bad shape or credentials."""
    try:
        parts = urlsplit(url)
    except ValueError:
        raise fail(E_URL_INVALID, "invalid URL") from None
    if parts.scheme != "s3":
        raise fail(E_URL_INVALID, "unsupported URL scheme")
    if parts.username or parts.password or parts.fragment:
        raise fail(E_URL_INVALID, "URL must include bucket and key")
    bucket, key = parts.netloc, parts.path.lstrip("/")
    if not bucket or not key or not key.strip("/"):
        raise fail(E_URL_INVALID, "URL must include bucket and key")
    return bucket, key


def s3_body(response: object) -> object | None:
    """The streaming body of a mapping-style or SDK-style S3 response."""
    if isinstance(response, Mapping):
        return response.get("Body", response.get("body"))
    return getattr(response, "Body", None) or getattr(response, "body", None)


def close_quietly(resource: object | None) -> None:
    """Close a body without replacing the primary result or error."""
    close = getattr(resource, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def decode_csv(raw: bytes) -> tuple[str, str]:
    """(text, encoding): the first of `PLANNING_CSV_ENCODINGS` that decodes; E_ENCODING_UNSUPPORTED otherwise."""
    for encoding in PLANNING_CSV_ENCODINGS:
        try:
            return raw.decode(encoding), encoding
        except (UnicodeDecodeError, ValueError, LookupError):
            continue
    raise fail(E_ENCODING_UNSUPPORTED, "unsupported encoding")
