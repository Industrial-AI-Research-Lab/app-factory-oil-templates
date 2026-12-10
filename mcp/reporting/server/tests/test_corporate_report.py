import io
import json
from pathlib import Path

import pytest
from docx import Document
from lxml import etree
from pydantic import ValidationError
from pypdf import PdfReader

NS = {"r": "urn:reporting-mcp:report:1.0"}
KIND_HEADINGS = {
    "economics": "Технико-экономический отчёт",
    "technology": "Технологический отчёт",
    "environment": "Экологический отчёт",
    "technical": "Техническое описание",
    "project": "Проектная ведомость",
}


def fixture(**metadata):
    data = json.loads(
        (Path(__file__).parent / "fixtures" / "corporate.json").read_text()
    )
    data["metadata"].update(metadata)
    return data


def render(data, formats):
    from app.rendering.render import render_bytes

    rendered = render_bytes(data, "corporate", "1.0.0", formats)
    for fmt, item in rendered.formats.items():
        assert item.status == "generated", (fmt, item.error)
    return rendered.formats


def request_data(**overrides):
    return {
        "report_data": fixture(),
        "template_id": "corporate",
        "template_version": "1.0.0",
        "outputs": [
            {
                "format": "xml",
                "filename": "report.xml",
                "content_type": "application/xml",
                "upload_url": "https://uploads.test/xml?signature=secret",
            }
        ],
        "manifest_upload_url": "https://uploads.test/manifest?signature=secret",
        **overrides,
    }


@pytest.mark.parametrize("kind,heading", KIND_HEADINGS.items())
def test_each_report_kind_is_headed_by_its_name_in_word_pdf_and_xml(kind, heading):
    formats = render(fixture(report_kind=kind), ["docx", "pdf", "xml"])

    doc = Document(io.BytesIO(formats["docx"].payload))
    assert doc.paragraphs[0].text == heading
    pages = PdfReader(io.BytesIO(formats["pdf"].payload)).pages
    assert heading in "".join(page.extract_text() for page in pages)
    root = etree.fromstring(formats["xml"].payload)
    assert root.get("family") == "corporate"
    assert root.get("kind") == kind
    assert root.findtext("r:heading", namespaces=NS) == heading


def test_requisites_and_indicator_reach_word_pdf_and_xml():
    formats = render(fixture(), ["docx", "pdf", "xml"])

    doc = Document(io.BytesIO(formats["docx"].payload))
    word = "\n".join(paragraph.text for paragraph in doc.paragraphs)
    cells = [cell.text for row in doc.tables[0].rows for cell in row.cells]
    pdf = "".join(
        page.extract_text()
        for page in PdfReader(io.BytesIO(formats["pdf"].payload)).pages
    )
    for text in (
        "Организация: ООО «Учебная нефтяная компания»",
        "Объект: Площадка P-01",
        "Период: III квартал 2026 года",
        "Номер документа: ТЭО-2026-001",
    ):
        assert text in word
        assert text in pdf
    assert "42000" in cells
    assert "Значение (руб.)" in cells
    assert "42000" in pdf
    root = etree.fromstring(formats["xml"].payload)
    items = {
        item.get("key"): item.text for item in root.findall("r:metadata/r:item", NS)
    }
    assert items == {
        "organization": "ООО «Учебная нефтяная компания»",
        "object": "Площадка P-01",
        "period": "III квартал 2026 года",
        "document_number": "ТЭО-2026-001",
    }
    value = root.find("r:tables/r:table/r:rows/r:row/r:value[@column='value']", NS)
    assert value.text == "42000"
    unit = root.find("r:tables/r:table/r:columns/r:column[@key='value']", NS)
    assert unit.get("unit") == "руб."


@pytest.mark.parametrize(
    "metadata",
    [
        {"report_kind": "finance"},
        {"report_kind": None},
        {"organization": ""},
        {"object": "   "},
        {"period": 2026},
        {"document_number": None},
    ],
)
def test_unknown_kind_or_missing_requisite_is_rejected(metadata):
    from app.errors import ReportError
    from app.rendering.render import render_bytes

    with pytest.raises(ReportError) as raised:
        render_bytes(fixture(**metadata), "corporate", "1.0.0", ["xml"])

    assert raised.value.code == "INVALID_INPUT"


def test_corporate_request_is_accepted_without_source_artifacts():
    from app.models import RenderReportRequest

    accepted = RenderReportRequest.model_validate(request_data())

    assert accepted.template_id == "corporate"


def test_corporate_request_rejects_source_artifacts_and_other_versions():
    from app.models import RenderReportRequest

    source = {
        "url": "https://uploads.test/source?signature=secret",
        "expected_sha256": "a" * 64,
    }
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(request_data(source_artifacts=[source]))
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(request_data(template_version="1.1.0"))


def test_knowledge_xml_has_no_kind():
    from app.rendering.render import render_bytes

    data = json.loads((Path(__file__).parent / "fixtures" / "small.json").read_text())
    payload = render_bytes(data, "knowledge", "1.0.0", ["xml"]).formats["xml"].payload

    assert etree.fromstring(payload).get("kind") is None
