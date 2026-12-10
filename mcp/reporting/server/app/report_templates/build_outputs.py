"""Compile format-specific templates inside the resource-limited worker."""
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.report_templates.builder import compile_html_template
from app.report_templates.html_structure import fail
from app.report_templates.source import normalize_source
from app.report_templates.xml_templates import build_xml, load_schema, render_xml


def compile_outputs(source, request, xsd=None):
    warnings = []
    if request.source_format == "schema_json":
        schema = load_schema(source)
        schema_bytes = (json.dumps(schema, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
        template = b""
    else:
        normalized, warnings, _ = normalize_source(source, request.source_format)
        template, schema_bytes, schema = compile_html_template(normalized, request)
    sample = {name: field.get("example", [] if field["type"] == "table" else "")
              for name, field in schema["fields"].items()}
    result = {"schema": schema_bytes.decode("utf-8"), "warnings": warnings}
    if request.target == "xml":
        template = build_xml(schema, xsd, request.xml_mapping, request.xml_root)
        # Examples need not satisfy the tenant's XSD business restrictions.
        # Validate template syntax now; validate actual data against XSD at render.
        render_xml(template, sample)
    elif request.source_format == "docx":
        from app.report_templates.docx_templates import build_docx, render_docx
        docx = build_docx(source, request)
        with TemporaryDirectory() as directory:
            render_docx(docx, sample, Path(directory) / "preflight.docx")
        result["docx"] = base64.b64encode(docx).decode("ascii")
    if len(template) > 2 * 1024 * 1024 or len(schema_bytes) > 1024 * 1024:
        fail("generated_template_too_large")
    result["template"] = template.decode("utf-8")
    return result
