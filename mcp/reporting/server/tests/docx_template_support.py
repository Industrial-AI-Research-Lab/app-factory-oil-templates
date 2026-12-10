import hashlib
import base64
from io import BytesIO

from docx import Document
from docx.shared import Pt

from app.report_templates.builder_models import BuildTemplateRequest
from app.report_templates.docx_source import DocxSource

ORIGIN = "https://uploads.test"


def blank_docx():
    document = Document()
    document.styles["Heading 1"].font.name = "DejaVu Sans"
    document.styles["Heading 1"].font.size = Pt(19)
    document.sections[0].header.paragraphs[0].text = "Corporate header"
    title = document.add_paragraph(style="Heading 1")
    title.add_run("Report ").bold = True
    title.add_run("001").italic = True
    document.add_paragraph("Static numbered item", style="List Number")
    table = document.add_table(rows=2, cols=2, style="Table Grid")
    for cell, value in zip(table.rows[0].cells, ("Work", "Amount")):
        cell.text = value
    for cell, value in zip(table.rows[1].cells, ("Inspection", "100")):
        cell.text = value
    document.add_picture(BytesIO(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j/3sAAAAASUVORK5CYII="
    )))
    target = BytesIO()
    document.save(target)
    return target.getvalue()


def docx_build_request(source, **overrides):
    preview = DocxSource(source).form.preview()
    title_id = next(item["id"] for item in preview[0] if item["text"] == "Report 001")
    table = preview[1][0]
    values = dict(
        source_url=ORIGIN + "/blank.docx", source_sha256=hashlib.sha256(source).hexdigest(),
        source_format="docx", template_name="corporate",
        fields=[dict(element_id=title_id, original_value="001", field_name="number",
                     field_type="string", label="Report number")],
        tables=[dict(table_id=table["id"], row_ids=[table["rows"][1]["id"]],
                     field_name="works", label="Work", columns={
                         "0": dict(field_name="name", field_type="string", label="Work"),
                         "1": dict(field_name="amount", field_type="number", label="Amount"),
                     })],
        template_upload_url=ORIGIN + "/corporate.html.j2",
        schema_upload_url=ORIGIN + "/corporate.schema.json",
        docx_template_upload_url=ORIGIN + "/corporate.docx.j2",
    )
    values.update(overrides)
    return BuildTemplateRequest.model_validate(values)
