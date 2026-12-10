import asyncio
import hashlib
import json
import logging

import httpx

from app.config import MAX_REPORT_DATA_BYTES
from app.errors import ReportError
from app.rendering.source_reports import build_source_report

logger = logging.getLogger(__name__)


async def resolve_source_report(request, client):
    if not request.source_artifacts:
        return request.report_data
    artifacts = []
    remaining = MAX_REPORT_DATA_BYTES
    for source in request.source_artifacts:
        try:
            async with client.stream(
                "GET", str(source.url), follow_redirects=False
            ) as response:
                response.raise_for_status()
                chunks = []
                async for chunk in response.aiter_bytes():
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ReportError("SOURCE_TOO_LARGE", "validate", {})
                    chunks.append(chunk)
        except httpx.HTTPError:
            raise ReportError("SOURCE_DOWNLOAD_FAILED", "validate", {}) from None
        payload = b"".join(chunks)
        if hashlib.sha256(payload).hexdigest() != source.expected_sha256:
            raise ReportError("SOURCE_CHECKSUM_MISMATCH", "validate", {})
        try:
            document = await asyncio.to_thread(json.loads, payload)
        except (ValueError, RecursionError):
            raise ReportError("SOURCE_INVALID", "validate", {}) from None
        artifacts.append(
            {
                "role": source.role,
                "sha256": source.expected_sha256,
                "document": document,
            }
        )
    data = await asyncio.to_thread(
        build_source_report,
        request.report_data,
        request.template_id,
        artifacts,
        request.expected_collection_sha256,
        request.template_version,
    )
    logger.info(
        "[REPORT] source_count=%s template_version=%s — report derived from verified artifacts",
        len(artifacts),
        request.template_version,
    )
    return data
