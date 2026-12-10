import pytest
from pydantic import ValidationError

from app.report_templates.builder_models import BuildTemplateRequest
from app.report_templates.models import RenderTemplatedRequest
from app.report_templates.template_uploads import DOCX_MIME

ORIGIN = "https://uploads.test"


@pytest.mark.parametrize("formats", [["docx", "html"], ["xml", "pdf"], ["docx", "xml"]])
def test_one_template_cannot_render_incompatible_formats(formats):
    mimes = {"docx": DOCX_MIME, "xml": "application/xml", "html": "text/html", "pdf": "application/pdf"}
    with pytest.raises(ValidationError):
        RenderTemplatedRequest(
            template_url=ORIGIN + "/template", template_sha256="a" * 64, data={},
            outputs=[dict(format=fmt, filename="report." + fmt, content_type=mimes[fmt],
                          upload_url=ORIGIN + "/" + fmt) for fmt in formats],
            manifest_upload_url=ORIGIN + "/manifest",
        )


@pytest.mark.parametrize("changes", [
    {"target": "html"}, {"docx_template_upload_url": ORIGIN + "/docx"},
    {"xsd_url": ORIGIN + "/source"}, {"xml_root": "123invalid"},
])
def test_existing_schema_xml_build_rejects_incompatible_settings(changes):
    values = dict(source_url=ORIGIN + "/source", source_sha256="a" * 64,
                  source_format="schema_json", target="xml", template_name="exchange",
                  fields=[], tables=[], template_upload_url=ORIGIN + "/template",
                  schema_upload_url=ORIGIN + "/schema")
    values.update(changes)
    with pytest.raises(ValidationError):
        BuildTemplateRequest(**values)
