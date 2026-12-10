import asyncio
import hashlib

import httpx
import pytest

from app.errors import ReportError
from app.render_workers import render_slots
from app.report_templates.models import RenderTemplatedRequest
from app.report_templates.render_tool import render_templated_impl
from app.report_templates.template_uploads import DOCX_MIME
from docx_template_support import ORIGIN, blank_docx


def request_for(body, fmt):
    return RenderTemplatedRequest(
        template_url=ORIGIN + "/template", template_sha256=hashlib.sha256(body).hexdigest(),
        data={}, outputs=[dict(format=fmt, filename="filled." + fmt,
                              content_type=DOCX_MIME if fmt == "docx" else "application/xml",
                              upload_url=ORIGIN + "/filled")],
        manifest_upload_url=ORIGIN + "/manifest",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["docx", "xml"])
async def test_new_formats_wait_for_source_capacity_before_get(fmt):
    body = blank_docx() if fmt == "docx" else b"<report/>"
    request = request_for(body, fmt)
    gets, tasks = [], []
    downloaded = asyncio.Event()

    def handler(http_request):
        if http_request.method == "GET":
            gets.append(http_request.url.path)
            if len(gets) == 2:
                downloaded.set()
            return httpx.Response(200, content=body)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        try:
            async with render_slots(), render_slots():
                tasks += [asyncio.create_task(render_templated_impl(request, client, deadline_seconds=15)) for _ in range(2)]
                await asyncio.wait_for(downloaded.wait(), 3)
                third = asyncio.create_task(render_templated_impl(request, client, deadline_seconds=15))
                tasks.append(third)
                await asyncio.sleep(.03)
                assert len(gets) == 2
                assert not third.done()
            results = await asyncio.wait_for(asyncio.gather(*tasks), 20)
            assert all(result.formats[fmt].status == "ready" for result in results)
            assert len(gets) == 3
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["docx", "xml"])
async def test_new_format_download_deadline_releases_source_capacity(fmt):
    cancelled = asyncio.Event()
    request = request_for(b"<report/>", fmt)

    class SlowSource(httpx.AsyncByteStream):
        async def __aiter__(self):
            try:
                await asyncio.sleep(10)
                yield b"never reached"
            finally:
                cancelled.set()

    async with httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, stream=SlowSource())
    )) as client:
        for _ in range(2):
            cancelled.clear()
            with pytest.raises(ReportError) as captured:
                await asyncio.wait_for(render_templated_impl(request, client, deadline_seconds=.03), 2)
            assert captured.value.code == "SOURCE_TIMEOUT"
            assert captured.value.details["retryable"] is True
            assert cancelled.is_set()
    body = blank_docx() if fmt == "docx" else b"<report/>"
    async with httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, content=body)
    )) as client:
        result = await asyncio.wait_for(render_templated_impl(request_for(body, fmt), client, deadline_seconds=8), 10)
    assert result.formats[fmt].status == "ready"
