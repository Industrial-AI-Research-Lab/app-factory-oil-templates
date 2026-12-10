import asyncio
import json
import hashlib
import sys

import httpx
import pytest

from app.errors import ReportError
from app.report_templates.builder import build_template_impl, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest
from app.report_templates.docling_structure import normalize_docling_document
from app.report_templates.html_budget import HtmlBudget


def repeated_cells(text, rows=4, columns=32):
    return json.dumps({
        "schema_name": "DoclingDocument", "version": "1.10.0",
        "body": {"children": [{"$ref": "#/tables/0"}]},
        "texts": [{"text": text}],
        "tables": [{"data": {
            "num_rows": rows, "num_cols": columns,
            "table_cells": [
                {"start_row_offset_idx": r, "start_col_offset_idx": c,
                 "row_span": 1, "col_span": 1, "ref": {"$ref": "#/texts/0"}}
                for r in range(rows) for c in range(columns)
            ],
        }}],
    }, ensure_ascii=False).encode("utf-8")


@pytest.mark.parametrize("text", ["plain", "Ж🙂", "<&>\"'"])
@pytest.mark.parametrize("headroom", [-1, 0, 1])
def test_expansion_budget_counts_exact_escaped_utf8_bytes(text, headroom):
    source = repeated_cells(text, rows=1, columns=2)
    baseline, warnings, version = normalize_docling_document(source)
    limit = len(baseline) + headroom
    if headroom < 0:
        with pytest.raises(ReportError) as captured:
            normalize_docling_document(source, max_html_bytes=limit)
        assert captured.value.code == "TEMPLATE_INVALID"
        assert captured.value.details["reason"] == "expanded_html_too_large"
    else:
        assert normalize_docling_document(source, max_html_bytes=limit) == (
            baseline, warnings, version
        )


def test_repeated_cell_references_fail_before_dom_allocation(monkeypatch):
    def unexpected_dom(*args, **kwargs):
        pytest.fail("Over-budget HTML must not reach the DOM parser")

    monkeypatch.setattr("lxml.html.document_fromstring", unexpected_dom)
    source = repeated_cells("x" * 65536)
    assert len(source) < 100000
    with pytest.raises(ReportError) as captured:
        normalize_docling_document(source)
    assert captured.value.details["reason"] == "expanded_html_too_large"


def test_escaping_one_large_text_is_bounded():
    source = repeated_cells("&" * 65536, rows=1, columns=1)
    with pytest.raises(ReportError) as captured:
        normalize_docling_document(source, max_html_bytes=10000)
    assert captured.value.details["reason"] == "expanded_html_too_large"


def test_overflow_does_not_accumulate_escaped_text():
    writer = HtmlBudget(100)
    writer.append("<p>")
    with pytest.raises(ReportError) as captured:
        writer.text("&" * 65536)
    assert captured.value.details["reason"] == "expanded_html_too_large"
    assert writer.finish() == b"<p>"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker resource limits")
@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["prepare", "build"])
async def test_repeated_references_fail_in_worker_without_put(operation):
    source = repeated_cells("x" * 65536)
    values = dict(source_url="https://uploads.test/source", source_format="docling_json",
                  source_sha256=hashlib.sha256(source).hexdigest())
    if operation == "prepare":
        request, invoke = PrepareTemplateRequest(**values), prepare_template_impl
    else:
        request = BuildTemplateRequest(**values, template_name="large",
            template_upload_url="https://uploads.test/template",
            schema_upload_url="https://uploads.test/schema", tables=[],
            fields=[dict(element_id="t0001", original_value="x", field_name="value",
                         field_type="string", label="Value")])
        invoke = build_template_impl
    calls = []
    small = b"<p>small</p>"
    small_request = PrepareTemplateRequest(source_url="https://uploads.test/small",
        source_sha256=hashlib.sha256(small).hexdigest())

    def respond(request):
        calls.append(request.method)
        return httpx.Response(200, content=small if request.url.path == "/small" else source)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        rejected, prepared = await asyncio.gather(
            invoke(request, client), prepare_template_impl(small_request, client),
            return_exceptions=True,
        )
    assert isinstance(rejected, ReportError)
    assert rejected.code == "TEMPLATE_INVALID"
    assert rejected.details["reason"] == "expanded_html_too_large"
    assert prepared["elements"][0]["text"] == "small"
    assert calls == ["GET", "GET"]
