"""Focused regression checks for tenant Jinja report rendering."""
import hashlib
import json
from pathlib import Path

import httpx
import pytest

from app.errors import ReportError
from app.report_templates.models import RenderTemplatedRequest
from app.report_templates.render_tool import render_templated_impl
from app.report_templates.validation import render_html


@pytest.fixture(autouse=True)
def storage_origin(monkeypatch):
    monkeypatch.setenv("ALLOW_INSECURE_OBJECT_STORAGE", "true")
    monkeypatch.setenv("REPORTING_UPLOAD_ALLOWED_ORIGINS", "http://example.test")


def request_for(body):
    return RenderTemplatedRequest.model_validate({
        "template_url": "http://example.test/template",
        "template_sha256": hashlib.sha256(body).hexdigest(),
        "data": {"title": "<not markup>", "rows": [{"name": "First"}]},
        "outputs": [{"format": "html", "filename": "report.html", "content_type": "text/html", "upload_url": "http://example.test/report"}],
        "manifest_upload_url": "http://example.test/manifest",
    })


def test_template_escaping():
    assert "&lt;script&gt;" in render_html("<h1>{{ value }}</h1>", {"value": "<script>"})


@pytest.mark.parametrize("template,code", [
    ("{{ missing }}", "TEMPLATE_VARIABLE_MISSING"),
    ("{{ ''.__class__ }}", "TEMPLATE_INVALID"),
    ("<img src='https://example.org/a.png'>", "TEMPLATE_EXTERNAL_RESOURCE"),
    ("<style>@import url(https://example.org/x.css)</style>", "TEMPLATE_EXTERNAL_RESOURCE"),
])
def test_invalid_templates(template, code):
    with pytest.raises(ReportError) as exc:
        render_html(template, {})
    assert exc.value.code == code


@pytest.mark.asyncio
async def test_render_and_manifest_in_mock_storage():
    body = b"<h1>{{ title }}</h1>{% for row in rows %}<p>{{ row.name }}</p>{% endfor %}"
    uploads = {}

    def handler(request):
        if request.method == "GET" and request.url.path == "/template":
            return httpx.Response(200, content=body)
        if request.method == "PUT":
            uploads[request.url.path] = request.content
            return httpx.Response(200)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await render_templated_impl(request_for(body), client)
    assert result.formats["html"].status == "ready"
    assert b"&lt;not markup&gt;" in uploads["/report"]
    assert json.loads(uploads["/manifest"])["formats"]["html"]["status"] == "ready"


@pytest.mark.asyncio
async def test_missing_variable_does_not_upload():
    body = b"<p>{{ required }}</p>"
    uploads = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, content=body)
        uploads.append(request.url.path)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ReportError) as exc:
            await render_templated_impl(request_for(body), client)
    assert exc.value.code == "TEMPLATE_VARIABLE_MISSING"
    assert exc.value.details["field"] == "required"
    assert uploads == []


@pytest.mark.asyncio
async def test_pdf_output(monkeypatch):
    body = b"<html><body><h1>{{ title }}</h1></body></html>"
    request = request_for(body)
    request.outputs[0].format = "pdf"
    request.outputs[0].content_type = "application/pdf"
    request.outputs[0].filename = "report.pdf"
    uploads = {}

    # The PDF engine is an OS-level integration (Pango/GTK). This test covers
    # the tool's PDF routing, upload, and manifest without loading WeasyPrint.
    class FakeProcess:
        pid = 12345
        returncode = 0

        async def wait(self):
            return 0

    async def fake_create_subprocess_exec(*args, **kwargs):
        assert args[2] == "app.report_templates.worker"
        assert args[-1] == "pdf"
        Path(args[-2]).write_bytes(b"%PDF-1.7\n%%EOF\n")
        return FakeProcess()

    monkeypatch.setattr(
        "app.report_templates.render_tool.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )

    def handler(incoming):
        if incoming.method == "GET":
            return httpx.Response(200, content=body)
        uploads[incoming.url.path] = incoming.content
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        response = await render_templated_impl(request, client)
    assert response.formats["pdf"].status == "ready"
    assert uploads["/report"].startswith(b"%PDF")
