"""Store a finished schedule as one JSON file in operator-configured S3 and describe it.

Bucket and prefix are deployment configuration, never tool arguments. Credentials and
the endpoint come from the standard AWS_* variables. The returned reference holds an
`s3://` URI, a size and a SHA-256, never a signed or temporary URL.
"""

import hashlib
import json
import logging
import os
import re
from collections.abc import Mapping
from typing import NamedTuple
from uuid import uuid4

from .config import (
    E_RESULT_STORE_UNAVAILABLE,
    E_RESULT_TOO_LARGE,
    E_SCHEDULING_FAILED,
    PLANNING_DEFAULT_RESULT_PREFIX,
    PLANNING_RESULT_BUCKET,
    PLANNING_RESULT_MAX_BYTES,
    PLANNING_RESULT_MAX_BYTES_CEILING,
    PLANNING_RESULT_PREFIX,
    PLANNING_RESULT_S3_TIMEOUT_SECONDS,
)
from .errors import PlanningRuntimeError
from .result_fields import ScheduleArtifact

logger = logging.getLogger(__name__)

_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_PREFIX = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
_MIN_BYTES = 1024


class ResultStoreConfig(NamedTuple):
    bucket: str
    prefix: str
    max_bytes: int


def _misconfigured(name: str) -> PlanningRuntimeError:
    # Names only: values may sit next to credentials and never reach logs or clients.
    logger.warning("[RESULT_STORE] setting=%s — invalid; the result store is unavailable", name)
    return PlanningRuntimeError(E_RESULT_STORE_UNAVAILABLE)


def load_result_store_config(environ: Mapping[str, str] | None = None) -> ResultStoreConfig | None:
    """Read the store settings; `None` when no bucket is configured (inline-only deployment)."""
    env = environ if environ is not None else os.environ
    bucket = env.get(PLANNING_RESULT_BUCKET, "").strip()
    if not bucket:
        return None
    if _BUCKET.fullmatch(bucket) is None or ".." in bucket or ".-" in bucket or "-." in bucket:
        raise _misconfigured(PLANNING_RESULT_BUCKET)
    prefix = env.get(PLANNING_RESULT_PREFIX, "").strip().strip("/") or PLANNING_DEFAULT_RESULT_PREFIX
    if _PREFIX.fullmatch(prefix) is None or ".." in prefix.split("/"):
        raise _misconfigured(PLANNING_RESULT_PREFIX)
    raw = env.get(PLANNING_RESULT_MAX_BYTES, "").strip()
    try:
        max_bytes = int(raw) if raw else PLANNING_RESULT_MAX_BYTES_CEILING
    except ValueError:
        raise _misconfigured(PLANNING_RESULT_MAX_BYTES) from None
    if not _MIN_BYTES <= max_bytes <= PLANNING_RESULT_MAX_BYTES_CEILING:
        raise _misconfigured(PLANNING_RESULT_MAX_BYTES)
    return ResultStoreConfig(bucket, prefix, max_bytes)


def schedule_bytes(result, max_bytes: int) -> bytes:
    """Canonical JSON (sorted keys, no spaces), bounded while it is being built.

    The `artifact` field is excluded: the stored file is the schedule itself.
    """
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    payload = bytearray()
    for chunk in encoder.iterencode(result.model_dump(mode="json", exclude={"artifact"})):
        encoded = chunk.encode("utf-8")
        if len(payload) + len(encoded) > max_bytes:
            logger.warning("[RESULT_STORE] limit=%d — schedule file exceeds the limit", max_bytes)
            raise PlanningRuntimeError(E_RESULT_TOO_LARGE)
        payload.extend(encoded)
    return bytes(payload)


def _create_client():
    from mcp_transport.s3_operations import S3WriteClient

    return S3WriteClient(PLANNING_RESULT_S3_TIMEOUT_SECONDS)


def publish_schedule(result, config: ResultStoreConfig, *, s3_client=None, should_abort=None) -> ScheduleArtifact:
    payload = schedule_bytes(result, config.max_bytes)
    digest = hashlib.sha256(payload).hexdigest()
    publication = uuid4().hex
    key = f"{config.prefix}/{publication}/schedule.json"
    if should_abort is not None and should_abort():
        logger.warning("[RESULT_STORE] publication=%s — call aborted before S3 write", publication)
        raise PlanningRuntimeError(E_SCHEDULING_FAILED)
    client = s3_client
    try:
        if client is None:
            client = _create_client()
        client.put_object(
            Bucket=config.bucket,
            Key=key,
            Body=payload,
            ContentType="application/json",
            Metadata={"sha256": digest},
        )
    except Exception as exc:
        logger.error("[RESULT_STORE] publication=%s error_type=%s — write failed", publication, type(exc).__name__)
        raise PlanningRuntimeError(E_RESULT_STORE_UNAVAILABLE) from None
    finally:
        if client is not None and s3_client is None:
            try:
                client.close()
            except Exception as exc:
                logger.warning("[RESULT_STORE] error_type=%s — client close failed", type(exc).__name__)
    logger.info(
        "[RESULT_STORE] publication=%s works=%d bytes=%d — stored", publication, len(result.works), len(payload)
    )
    return ScheduleArtifact(
        artifact_id=f"{publication}:json",
        name="schedule.json",
        format="json",
        uri=f"s3://{config.bucket}/{key}",
        size_bytes=len(payload),
        sha256=digest,
        work_count=len(result.works),
    )
