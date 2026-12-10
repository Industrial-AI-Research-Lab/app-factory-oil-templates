import base64
from io import BytesIO

import pytest
from docx import Document
from pydantic import ValidationError

from app.errors import ReportError
from app.report_templates.build_outputs import compile_outputs
from app.report_templates.docx_archive import read_docx, write_docx
from app.report_templates.docx_templates import render_docx
from app.report_templates.xml_safety import parse_xml
from docx_template_support import blank_docx, docx_build_request


@pytest.mark.parametrize("count", [0, 1, 4])
def test_docx_preserves_styles_header_numbering_and_repeats_rows(tmp_path, count):
    source = blank_docx()
    request = docx_build_request(source)
    built = compile_outputs(source, request)
    template = base64.b64decode(built["docx"])
    original_parts, template_parts = read_docx(source), read_docx(template)
    for name in ("word/styles.xml", "word/numbering.xml", "word/header1.xml"):
        assert parse_xml(original_parts[name]).xpath("string()") == parse_xml(template_parts[name]).xpath("string()")
    assert template_parts["word/styles.xml"] == original_parts["word/styles.xml"]
    media = {name: payload for name, payload in original_parts.items() if name.startswith("word/media/")}
    assert media
    assert all(template_parts[name] == payload for name, payload in media.items())
    destination = tmp_path / "filled.docx"
    render_docx(template, {"number": "R<&42", "works": [
        {"name": f"Work {index} <&>", "amount": index + 10} for index in range(count)
    ]}, destination)
    document = Document(destination)
    assert document.paragraphs[0].text == "Report R<&42"
    assert document.paragraphs[0].style.name == "Heading 1"
    assert document.paragraphs[0].runs[1].italic is True
    assert document.sections[0].header.paragraphs[0].text == "Corporate header"
    assert len(document.inline_shapes) == 1
    assert len(document.tables[0].rows) == count + 1
    assert all("{{" not in cell.text and "{%" not in cell.text
               for row in document.tables[0].rows for cell in row.cells)
    if count:
        assert document.tables[0].cell(1, 0).text == "Work 0 <&>"


def test_docx_build_and_normalized_render_are_repeatable(tmp_path):
    source = blank_docx()
    request = docx_build_request(source)
    first, second = compile_outputs(source, request), compile_outputs(source, request)
    assert first == second
    template = base64.b64decode(first["docx"])
    outputs = [tmp_path / "one.docx", tmp_path / "two.docx"]
    for output in outputs:
        render_docx(template, {"number": "42", "works": []}, output)
    assert outputs[0].read_bytes() == outputs[1].read_bytes()


def template_with_runs(*runs):
    document = Document()
    paragraph = document.add_paragraph()
    for text in runs:
        paragraph.add_run(text)
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def test_docx_tag_split_between_word_runs(tmp_path):
    output = tmp_path / "split.docx"
    render_docx(template_with_runs("Customer: ", "{{ cus", "tomer", " }}"), {"customer": "Acme"}, output)
    assert Document(output).paragraphs[0].text == "Customer: Acme"


@pytest.mark.parametrize("runs,code,field", [
    (("{{ missing }}",), "TEMPLATE_VARIABLE_MISSING", "missing"),
    (("{{ bro", "ken"), "TEMPLATE_INVALID", "{{ broken"),
    (("{{ r customer }}",), "TEMPLATE_INVALID", "{{ r customer }}"),
    (("{{ ''.__class__ }}",), "TEMPLATE_INVALID", None),
])
def test_docx_rejects_bad_tags_and_undefined_values(tmp_path, runs, code, field):
    with pytest.raises(ReportError) as captured:
        render_docx(template_with_runs(*runs), {}, tmp_path / "bad.docx")
    assert captured.value.code == code
    if field:
        assert captured.value.details["field"] == field


def test_docx_requires_original_docx_and_dedicated_upload():
    source = blank_docx()
    with pytest.raises(ValidationError):
        docx_build_request(source, docx_template_upload_url=None)
    with pytest.raises(ValidationError):
        docx_build_request(source, source_format="html")


def test_docx_disallows_external_relationships_and_dtd():
    parts = read_docx(blank_docx())
    parts["word/_rels/document.xml.rels"] = b'''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="x" Type="x" Target="https://example.invalid/x" TargetMode="External"/></Relationships>'''
    with pytest.raises(ReportError):
        read_docx(write_docx(parts))
    parts.pop("word/_rels/document.xml.rels")
    parts["word/document.xml"] = b'<!DOCTYPE x [<!ENTITY a "boom">]><x>&a;</x>'
    with pytest.raises(ReportError) as captured:
        read_docx(write_docx(parts))
    assert captured.value.details["reason"] == "unsafe_or_invalid_xml"


def test_docx_worker_rejects_unsafe_zip_member_paths():
    parts = read_docx(blank_docx())
    parts["../outside.xml"] = b"<outside/>"
    with pytest.raises(ReportError) as captured:
        read_docx(write_docx(parts))
    assert captured.value.details["reason"] == "docx_archive_invalid"


def test_shared_templates_render_table_keys_that_match_dict_methods(tmp_path):
    from app.report_templates.validation import render_html

    source = blank_docx()
    request = docx_build_request(source)
    request.tables[0].columns["0"].field_name = "items"
    built = compile_outputs(source, request)
    data = {"number": "001", "works": [{"items": "Actual work", "amount": 10}]}
    assert "Actual work" in render_html(built["template"], data)
    output = tmp_path / "key.docx"
    render_docx(base64.b64decode(built["docx"]), data, output)
    assert Document(output).tables[0].cell(1, 0).text == "Actual work"


def test_docx_missing_table_column_exposes_column_name(tmp_path):
    source = blank_docx()
    built = compile_outputs(source, docx_build_request(source))
    with pytest.raises(ReportError) as captured:
        render_docx(base64.b64decode(built["docx"]), {"number": "001", "works": [{"name": "Check"}]}, tmp_path / "missing.docx")
    assert captured.value.code == "TEMPLATE_VARIABLE_MISSING"
    assert captured.value.details["field"] == "amount"
