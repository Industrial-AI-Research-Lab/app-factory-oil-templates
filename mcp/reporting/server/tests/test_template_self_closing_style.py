"""Reject ambiguous style tags before template outputs reach storage."""
import hashlib
import sys

import httpx
import pytest

from app.errors import ReportError
from app.report_templates.builder import build_template_impl, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest
from app.report_templates.models import RenderTemplatedRequest
from app.report_templates.render_tool import render_templated_impl
from app.report_templates.validation import render_html, verify_html

SOURCE_URL = "https://uploads.test/source"


def test_self_closing_style_is_rejected_even_without_css():
    with pytest.raises(ReportError) as error:
        verify_html("<style/>")
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"


def test_substitution_cannot_create_self_closing_style():
    with pytest.raises(ReportError) as error:
        render_html("<style{{ ending }}>body { color: red; }</style>", {"ending": "/"})
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"


def test_normal_style_and_void_self_closing_tags_remain_allowed():
    source = (
        '<meta charset="utf-8"/><style>body { color: red; }</style>'
        '<p>Report<br/><img src="data:image/png;base64,AA=="/></p>'
    )
    assert render_html(source, {}) == source


def test_other_self_closing_tags_still_pass_through_resource_guard():
    with pytest.raises(ReportError) as error:
        verify_html('<img src="https://example.invalid/pixel"/>')
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["render", "prepare", "build"])
async def test_self_closing_style_fails_before_any_put(operation):
    if operation != "prepare" and sys.platform != "linux":
        pytest.skip("Real template workers require Linux resource limits")
    source = (
        '<style/>body { background-image: url(https://example.invalid/pixel); }'
        '</style><p>Report</p>'
    ).encode("utf-8")
    checksum = hashlib.sha256(source).hexdigest()
    calls = []

    def handler(request):
        calls.append((request.method, str(request.url)))
        if request.method == "GET" and str(request.url) == SOURCE_URL:
            return httpx.Response(200, content=source)
        raise AssertionError("Rejected source must not trigger PUT or external requests")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ReportError) as error:
            if operation == "render":
                request = RenderTemplatedRequest.model_validate({
                    "template_url": SOURCE_URL, "template_sha256": checksum,
                    "data": {},
                    "outputs": [{
                        "format": "html", "filename": "report.html",
                        "content_type": "text/html",
                        "upload_url": "https://uploads.test/report.html",
                    }],
                    "manifest_upload_url": "https://uploads.test/manifest",
                })
                await render_templated_impl(request, client)
            elif operation == "prepare":
                await prepare_template_impl(PrepareTemplateRequest(
                    source_url=SOURCE_URL, source_sha256=checksum,
                ), client)
            else:
                request = BuildTemplateRequest.model_validate({
                    "source_url": SOURCE_URL, "source_sha256": checksum,
                    "template_name": "report", "tables": [],
                    "fields": [{
                        "element_id": "t0001", "original_value": "Report",
                        "field_name": "title", "field_type": "string", "label": "Title",
                    }],
                    "template_upload_url": "https://uploads.test/template",
                    "schema_upload_url": "https://uploads.test/schema",
                })
                await build_template_impl(request, client)
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"
    assert calls == [("GET", SOURCE_URL)]
