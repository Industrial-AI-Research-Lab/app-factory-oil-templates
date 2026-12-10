"""CSS resource policy applies to parsed names in every template entry point."""
import hashlib

import httpx
import pytest

from app.errors import ReportError
from app.report_templates.builder import compile_html_template, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest
from app.report_templates.html_structure import FormDocument
from app.report_templates.validation import render_html, verify_css


RESOURCE_CSS = [
    r"body { background-image: \75rl(https://example.invalid/pixel); }",
    r'body { background-image: \000075RL("https://example.invalid/pixel"); }',
    r'@\69mport "https://example.invalid/theme.css";',
    r'@IMPORT "https://example.invalid/theme.css" layer(report);',
    r'@media print { body { background: var(--image, \75rl("//example.invalid/p")); } }',
    r'body { --image: \75rl(file:///private/file); background: var(--image); }',
    r'@font-face { src: \75rl("https://example.invalid/font.woff2"); }',
    r'body { background: image-set("https://example.invalid/pixel" 1x); }',
    r'body { background: -webkit-image-set("https://example.invalid/pixel" 1x); }',
    r'body { background: \69mage-set("https://example.invalid/pixel" 1x); }',
    r'body { background: image("https://example.invalid/pixel"); }',
    r'body { background: src("https://example.invalid/pixel"); }',
    r'body { width: \65xpression(alert(1)); }',
    r'body { background: url("unterminated); }',
]


@pytest.mark.parametrize("css", RESOURCE_CSS)
def test_css_resources_rejected_after_tokenization(css):
    with pytest.raises(ReportError) as error:
        verify_css(css)
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"


@pytest.mark.parametrize("css", [
    "body { color: red; margin: 1cm; }",
    "@media print { table { border-collapse: collapse; } }",
    "body { width: calc(100% - var(--gap, 1cm)); }",
    'body::before { content: "url(https://example.invalid/text-only)"; }',
    '/* @import "https://example.invalid/comment"; */ body { color: blue; }',
    "body { background: linear-gradient(red, blue); }",
])
def test_non_loading_css_is_allowed(css):
    verify_css(css)


def test_rendered_css_variable_cannot_introduce_a_resource():
    with pytest.raises(ReportError) as error:
        render_html(
            "<style>body { background: {{ background }}; }</style><p>Report</p>",
            {"background": r"\75rl(https://example.invalid/pixel)"},
        )
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"


@pytest.mark.parametrize("markup", [
    r'<style>body { background-image: \75rl(https://example.invalid/pixel); }</style><p>123</p>',
    r'<p style="background-image: \75rl(https://example.invalid/pixel)">123</p>',
    r'<p style="background-image: &#92;75rl(https://example.invalid/pixel)">123</p>',
    '<style/>body { background: url(https://example.invalid/pixel); }</style><p>123</p>',
    '<STYLE />body { background: url(https://example.invalid/pixel); }</STYLE><p>123</p>',
    '<style media="print"/>body { background: url(https://example.invalid/pixel); }</style><p>123</p>',
    '<style\n/>body { background: url(https://example.invalid/pixel); }</style><p>123</p>',
])
@pytest.mark.parametrize("entry", ["render", "prepare_parse", "build"])
def test_shared_html_paths_reject_css_resources(markup, entry, monkeypatch):
    monkeypatch.setenv("REPORTING_UPLOAD_ALLOWED_ORIGINS", "https://uploads.test")
    source = markup.encode("utf-8")
    request = BuildTemplateRequest.model_validate({
        "source_url": "https://uploads.test/source",
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "template_name": "report",
        "fields": [{"element_id": "t0001", "original_value": "123",
                    "field_name": "number", "field_type": "string", "label": "Number"}],
        "tables": [],
        "template_upload_url": "https://uploads.test/template",
        "schema_upload_url": "https://uploads.test/schema",
    })
    with pytest.raises(ReportError) as error:
        if entry == "render":
            render_html(markup, {})
        elif entry == "prepare_parse":
            FormDocument.parse(source)
        else:
            compile_html_template(source, request)
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"


@pytest.mark.asyncio
async def test_prepare_rejects_css_resources_without_upload(monkeypatch):
    monkeypatch.setenv("REPORTING_UPLOAD_ALLOWED_ORIGINS", "https://uploads.test")
    source = (r'<style>body { background: \75rl(https://example.invalid/pixel); }</style>'
              '<p>123</p>').encode("utf-8")
    request = PrepareTemplateRequest(
        source_url="https://uploads.test/source",
        source_sha256=hashlib.sha256(source).hexdigest(),
    )
    calls = []

    def handler(incoming):
        calls.append((incoming.method, str(incoming.url)))
        return httpx.Response(200, content=source)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ReportError) as error:
            await prepare_template_impl(request, client)
    assert error.value.code == "TEMPLATE_EXTERNAL_RESOURCE"
    assert calls == [("GET", "https://uploads.test/source")]
