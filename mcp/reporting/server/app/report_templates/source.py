from app.report_templates.docling_structure import normalize_docling_document
from app.report_templates.html_budget import MAX_EXPANDED_HTML_BYTES
from app.report_templates.html_structure import fail


def normalize_source(source, source_format):
    if source_format == "docx":
        from app.report_templates.docx_source import DocxSource
        return DocxSource(source).html, [], None
    if source_format == "schema_json":
        fail("schema_is_not_a_document")
    if source_format == "docling_json":
        return normalize_docling_document(source)
    if len(source) > MAX_EXPANDED_HTML_BYTES:
        fail("expanded_html_too_large", limit_bytes=MAX_EXPANDED_HTML_BYTES)
    return source, [], None
