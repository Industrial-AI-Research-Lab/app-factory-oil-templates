import asyncio
import json

import httpx
import pytest
from report_support import request_fixture

from app.errors import ReportError
from app.models import RenderReportRequest
from app.report_tool import render_report_impl


@pytest.mark.asyncio
async def test_rendering_yields_event_loop_while_renderer_runs():
    def respond(request):
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        render_task = asyncio.create_task(render_report_impl(request_fixture(), client))
        await asyncio.sleep(0)
        yielded_before_completion = not render_task.done()
        response = await render_task

    assert yielded_before_completion
    assert response.formats["pdf"].status == "ready"


@pytest.mark.asyncio
async def test_snapshot_validation_yields_event_loop():
    data = request_fixture().model_dump(mode="json")
    data["report_data"] = {"padding": "x" * (8 * 1024 * 1024)}
    request = RenderReportRequest.model_validate(data)

    def respond(request):
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        render_task = asyncio.create_task(render_report_impl(request, client))
        await asyncio.sleep(0)
        yielded_before_completion = not render_task.done()
        with pytest.raises(ReportError) as captured:
            await render_task

    assert yielded_before_completion
    assert captured.value.code == "INVALID_INPUT"


@pytest.mark.asyncio
async def test_request_mutation_during_upload_cannot_change_later_targets():
    data = request_fixture().model_dump(mode="json")
    data["outputs"] = [
        {
            "format": "txt",
            "filename": "report.txt",
            "content_type": "text/plain",
            "upload_url": "https://uploads.test/txt?signature=secret-txt",
        },
        {
            "format": "json",
            "filename": "report.json",
            "content_type": "application/json",
            "upload_url": "https://uploads.test/json?signature=secret-json",
        },
    ]
    request = RenderReportRequest.model_validate(data)
    requests = []

    def respond(http_request):
        requests.append(http_request)
        if http_request.url.path == "/txt":
            request.outputs[1].upload_url = request.outputs[0].upload_url
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        await render_report_impl(request, client)

    assert [item.url.path for item in requests] == ["/txt", "/json", "/manifest"]


@pytest.mark.asyncio
async def test_slow_outputs_cannot_consume_manifest_upload_budget():
    data = request_fixture().model_dump(mode="json")
    content_types = {
        "txt": "text/plain",
        "json": "application/json",
        "csv": "text/csv",
        "html": "text/html",
        "pdf": "application/pdf",
        "docx": (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    data["outputs"] = [
        {
            "format": fmt,
            "filename": f"report.{fmt}",
            "content_type": content_type,
            "upload_url": f"https://uploads.test/{fmt}?signature={fmt}",
        }
        for fmt, content_type in content_types.items()
    ]
    attempts = []

    async def respond(request):
        attempts.append(request)
        if request.url.path != "/manifest":
            await asyncio.sleep(0.05)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        response = await render_report_impl(
            RenderReportRequest.model_validate(data),
            client,
            upload_deadline_seconds=0.001,
        )

    assert [request.url.path for request in attempts] == [
        "/txt",
        "/json",
        "/csv",
        "/html",
        "/pdf",
        "/docx",
        "/xlsx",
        "/manifest",
    ]
    assert all(item.status == "failed" for item in response.formats.values())
    manifest = json.loads(attempts[-1].content)
    assert all(item["status"] == "failed" for item in manifest["formats"].values())
