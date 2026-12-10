import hashlib
import json

import pytest
from app.errors import ReportError
from news_support import broad_news_document
from reader_support import render_sources


async def render(document, formats=("json", "csv", "html")):
    return await render_sources("news", "1.3.0", [(None, document)], formats)


@pytest.mark.asyncio
async def test_broad_report_exports_discovery_table_in_json_and_csv():
    document = broad_news_document()
    response, uploads = await render(document)
    assert all(result.status == "ready" for result in response.formats.values())

    assert response.result.sha256 == hashlib.sha256(uploads["/report.json"]).hexdigest()
    report = json.loads(uploads["/report.json"])
    assert "document" not in report
    discovery_table = next(
        table for table in report["tables"] if table["id"] == "discovery_queries"
    )
    assert len(discovery_table["rows"]) == len(document["discovery"]["per_query"])
    q12_row = next(
        row for row in discovery_table["rows"] if row["values"]["id"] == "q12"
    )
    assert q12_row["values"]["failed"] == "PROVIDER_UNAVAILABLE"

    csv = uploads["/report.csv"].decode("utf-8-sig")
    assert "Запросы плана и охват" in csv
    assert "формулировка 12" in csv and "PROVIDER_UNAVAILABLE" in csv

    lines = csv.splitlines()
    title_index = lines.index("Запросы плана и охват")
    header_line = lines[title_index + 1]
    assert "Запрос" in header_line and "Замечание" not in header_line


@pytest.mark.asyncio
async def test_broad_html_contains_coverage_overview():
    _, uploads = await render(broad_news_document(), formats=("html",))
    html = uploads["/report.html"].decode()
    assert "Обзор охвата" in html
    assert "формулировка 3" in html
    assert "ru-industry-media" in html
    assert "default-src 'none'" in html


@pytest.mark.asyncio
async def test_broad_docx_xlsx_pdf_txt_render_without_crashing():
    response, uploads = await render(
        broad_news_document(), formats=("docx", "xlsx", "pdf", "txt")
    )
    for fmt, result in response.formats.items():
        assert result.status == "ready", (fmt, result.error)


@pytest.mark.asyncio
async def test_schema_one_document_is_rejected_for_broad_template():
    document = broad_news_document()
    document["schema_version"] = 1
    document.pop("discovery")
    document["brief"].pop("query_plan")
    with pytest.raises(ReportError) as caught:
        await render(document, formats=("json",))
    assert caught.value.code == "SOURCE_INVALID"


@pytest.mark.asyncio
async def test_rejected_document_keeps_the_failing_field_in_the_error():
    document = broad_news_document()
    document["statistics"]["event_count"] += 1
    with pytest.raises(ReportError) as caught:
        await render(document, formats=("json",))
    assert (caught.value.code, caught.value.details) == (
        "SOURCE_INVALID",
        {"field": "source.statistics"},
    )


@pytest.mark.asyncio
async def test_document_missing_a_section_reports_the_exception_kind():
    document = broad_news_document()
    document.pop("critique")
    with pytest.raises(ReportError) as caught:
        await render(document, formats=("json",))
    assert (caught.value.code, caught.value.details) == (
        "SOURCE_INVALID",
        {"error": "KeyError"},
    )


@pytest.mark.asyncio
async def test_schema_two_document_is_rejected_for_old_template():
    with pytest.raises(ReportError) as caught:
        await render_sources(
            "news", "1.2.0", [(None, broad_news_document())], ("json",)
        )
    assert caught.value.code == "SOURCE_INVALID"


def test_old_reader_files_are_untouched():
    from app.rendering.reader_render import READER_FILES

    assert READER_FILES[("news", "1.2.0")] == {
        "template.html.j2": "reader/news.html.j2",
        "template.print.html.j2": "reader/news.print.html.j2",
        "reader/macros.html.j2": "reader/macros.html.j2",
        "reader/print.css": "reader/print.css",
        "reader/screen.css": "reader/screen.css",
        "reader/explore.js": "reader/explore.js",
    }
    broad = READER_FILES[("news", "1.3.0")]
    assert broad["reader/explore.js"] == "reader/explore-broad.js"
    assert broad["reader/screen.css"] == "reader/screen-broad.css"
