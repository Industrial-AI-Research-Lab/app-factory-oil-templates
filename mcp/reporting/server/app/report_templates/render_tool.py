import asyncio
import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from app.config import MAX_FORMAT_BYTES, MAX_REPORT_DATA_BYTES, MAX_TOTAL_OUTPUT_BYTES, RENDER_DEADLINE_SECONDS
from app.errors import ReportError
from app.models import FormatResult
from app.render_workers import render_slots
from app.report_templates.models import RenderTemplatedResponse
from app.report_templates.isolation import run_worker
from app.report_templates.admission import source_admission
from app.uploads import UploadError, put_bytes

MAX_TEMPLATE_BYTES = 2 * 1024 * 1024


async def download_limited(url, client, limit):
    chunks = []
    try:
        total = 0
        try:
            async with client.stream("GET", str(url), follow_redirects=False) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > limit:
                        raise ReportError("TEMPLATE_INVALID", "validate", {"reason": "source_too_large"})
                    chunks.append(chunk)
        except httpx.HTTPError:
            raise ReportError("SOURCE_DOWNLOAD_FAILED", "validate", {}) from None
        return b"".join(chunks)
    finally:
        chunks.clear()
        chunk = None


def checked_data(data):
    try:
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise ReportError("TEMPLATE_INVALID", "validate", {}) from None
    if len(payload) > MAX_REPORT_DATA_BYTES:
        raise ReportError("TEMPLATE_INVALID", "validate", {"reason": "data_too_large"})
    return payload


async def render_templated_impl(request, client, *, deadline_seconds=RENDER_DEADLINE_SECONDS):
    deadline = asyncio.get_running_loop().time() + deadline_seconds
    admission = source_admission(deadline) if request.outputs[0].format in ("docx", "xml") else nullcontext()
    source = xsd = data_bytes = None
    try:
        async with asyncio.timeout(deadline_seconds), admission:
            limit = 16 * 1024 * 1024 if request.outputs[0].format == "docx" else MAX_TEMPLATE_BYTES
            source = await download_limited(request.template_url, client, limit)
            if hashlib.sha256(source).hexdigest() != request.template_sha256:
                raise ReportError("SOURCE_CHECKSUM_MISMATCH", "validate", {})
            if request.outputs[0].format in ("html", "pdf"):
                try:
                    source.decode("utf-8")
                except UnicodeDecodeError:
                    raise ReportError("TEMPLATE_INVALID", "validate", {}) from None
            data_bytes = checked_data(request.data)
            xsd = await download_limited(request.xsd_url, client, 1024 * 1024) if request.xsd_url else None
            rendered = await _render_outputs(request, source, data_bytes, deadline, xsd)
    except TimeoutError:
        if request.outputs[0].format in ("docx", "xml"):
            raise ReportError("SOURCE_TIMEOUT", "processing", {"retryable": True}) from None
        raise ReportError("RENDER_TIMEOUT", "render", {}) from None
    finally:
        source = xsd = data_bytes = None

    # Render *all* formats before uploading any, to avoid partial output on render errors.
    statuses = {}
    for fmt, (output, payload) in rendered.items():
        digest = hashlib.sha256(payload).hexdigest()
        fields = dict(filename=output.filename, content_type=output.content_type, size_bytes=len(payload), sha256=digest)
        try:
            await put_bytes(output.upload_url, payload, output.content_type, client)
        except UploadError as exc:
            statuses[fmt] = FormatResult(status="failed", error={"code": exc.code, "stage": "upload", "message": "Upload failed"}, **fields)
        else:
            statuses[fmt] = FormatResult(status="ready", **fields)
    result = RenderTemplatedResponse(template_sha256=request.template_sha256, formats=statuses)
    manifest = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, sort_keys=True).encode("utf-8")
    try:
        await put_bytes(request.manifest_upload_url, manifest, "application/json", client)
    except UploadError as exc:
        raise ReportError(exc.code, "upload", {}) from None
    return result


async def _render_outputs(request, source, data_bytes, deadline, xsd=None):
    rendered = {}
    total = 0
    async with render_slots():
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            template_file = root / "template.html.j2"
            data_file = root / "data.json"
            await asyncio.to_thread(template_file.write_bytes, source)
            await asyncio.to_thread(data_file.write_bytes, data_bytes)
            if xsd is not None:
                data_file.with_suffix(".xsd").write_bytes(xsd)
            for output in request.outputs:
                dest = root / ("output." + output.format)
                try:
                    await run_worker(template_file, data_file, dest, output.format, deadline)
                    size = dest.stat().st_size
                    if size > MAX_FORMAT_BYTES or size + total > MAX_TOTAL_OUTPUT_BYTES:
                        raise ReportError("OUTPUT_TOO_LARGE", "render", {})
                    total += size
                    payload = await asyncio.to_thread(dest.read_bytes)
                    rendered[output.format] = (output, payload)
                except asyncio.CancelledError:
                    raise
    return rendered
