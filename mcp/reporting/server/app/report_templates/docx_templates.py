import io
import re

from jinja2 import TemplateError, UndefinedError
from lxml import etree

from app.errors import ReportError
from app.rendering.formats import normalize_ooxml
from app.report_templates.docx_archive import NS, WORD, read_docx, word_parts, write_docx
from app.report_templates.docx_source import DocxSource
from app.report_templates.html_structure import fail
from app.report_templates.validation import environment, missing_field
from app.report_templates.xml_safety import parse_xml


def replace_range(paragraph, start, end, replacement):
    position = 0
    inserted = False
    for node in paragraph.xpath(".//w:t", namespaces=NS):
        value = node.text or ""
        stop = position + len(value)
        if position < end and stop > start:
            prefix = value[:max(0, start - position)]
            suffix = value[max(0, end - position):]
            node.text = prefix + (replacement if not inserted else "") + suffix
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            inserted = True
        position = stop
    if not inserted:
        fail("docx_replacement_not_found")


def control_row(text):
    row = etree.Element(f"{{{WORD}}}tr")
    cell = etree.SubElement(row, f"{{{WORD}}}tc")
    paragraph = etree.SubElement(cell, f"{{{WORD}}}p")
    run = etree.SubElement(paragraph, f"{{{WORD}}}r")
    etree.SubElement(run, f"{{{WORD}}}t").text = text
    return row


def build_docx(source, request):
    document = DocxSource(source)
    replacements = {}
    for field in request.fields:
        paragraph = document.bindings[field.element_id]
        if paragraph.xpath(".//w:fldChar | .//w:fldSimple | .//w:instrText | .//w:tab | .//w:br | .//w:drawing | .//w:pict", namespaces=NS):
            fail("docx_complex_paragraph_unsupported", element_id=field.element_id)
        text = "".join(paragraph.xpath(".//w:t/text()", namespaces=NS))
        start = text.index(field.original_value)
        replacements.setdefault(field.element_id, []).append(
            (start, start + len(field.original_value), "{{ " + field.field_name + " }}")
        )
    for element_id, ranges in replacements.items():
        for start, end, replacement in sorted(ranges, reverse=True):
            replace_range(document.bindings[element_id], start, end, replacement)
    for table in request.tables:
        rows = [document.row_bindings[row_id] for row_id in table.row_ids]
        if any(row.xpath(".//w:vMerge | .//w:gridSpan", namespaces=NS) for row in rows):
            fail("docx_dynamic_merged_cells_unsupported")
        parent = rows[0].getparent()
        prototype = rows[0]
        for index, column in table.columns.items():
            cell = prototype.findall("w:tc", NS)[int(index)]
            paragraphs = cell.findall("w:p", NS)
            nonempty = [p for p in paragraphs if p.xpath(".//w:t/text()", namespaces=NS)]
            if len(nonempty) > 1:
                fail("complex_table_cell")
            paragraph = nonempty[0] if nonempty else (paragraphs[0] if paragraphs else None)
            if paragraph is None:
                paragraph = etree.SubElement(cell, f"{{{WORD}}}p")
            text = "".join(paragraph.xpath(".//w:t/text()", namespaces=NS))
            placeholder = "{{ row['" + column.field_name + "'] }}"
            if text:
                start, end = (len(text) - len(text.lstrip()), len(text.rstrip())) if text.strip() else (0, len(text))
                replace_range(paragraph, start, end, placeholder)
            else:
                run = etree.SubElement(paragraph, f"{{{WORD}}}r")
                etree.SubElement(run, f"{{{WORD}}}t").text = placeholder
        offset = parent.index(prototype)
        parent.insert(offset, control_row("{%tr for row in " + table.field_name + " %}"))
        parent.insert(parent.index(prototype) + 1, control_row("{%tr endfor %}"))
        for row in rows[1:]:
            parent.remove(row)
    for name, root in document.roots.items():
        document.parts[name] = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
    return write_docx(document.parts)


def render_docx(source, data, destination):
    from docxtpl import DocxTemplate

    parts = read_docx(source)
    candidate = ""
    for name in word_parts(parts):
        root = parse_xml(parts[name], "TEMPLATE_INVALID")
        for paragraph in root.xpath("//w:p", namespaces=NS):
            text = "".join(paragraph.xpath(".//w:t/text()", namespaces=NS))
            ranges = []
            position = 0
            while match := re.search(r"{{|{%|{#", text[position:]):
                start = position + match.start()
                close = {"{{": "}}", "{%": "%}", "{#": "#}"}[match[0]]
                end = text.find(close, start + 2)
                tag = text[start:end + 2] if end >= 0 else text[start:]
                if end < 0:
                    fail("docx_malformed_tag", field=tag[:200])
                candidate = candidate or tag[:200]
                if re.match(r"{{\s*r\s|{%\s*(p|tc|r)\s", tag):
                    fail("docx_rich_content_unsupported", field=tag[:200])
                ranges.append((start, end + 2, tag))
                position = end + 2
            # Word may split a tag across runs when editing formatting. Move
            # each complete tag into its first run before docxtpl sees the XML.
            for start, end, tag in reversed(ranges):
                replace_range(paragraph, start, end, tag)
        parts[name] = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
    try:
        template = DocxTemplate(io.BytesIO(write_docx(parts)))
        template.render(data, jinja_env=environment(), autoescape=True)
        template.save(destination)
        read_docx(destination.read_bytes(), max_bytes=64 * 1024 * 1024)
        normalize_ooxml(destination)
    except UndefinedError as exc:
        raise ReportError("TEMPLATE_VARIABLE_MISSING", "render", {
            "field": missing_field(exc),
        }) from None
    except (TemplateError, ValueError, TypeError, KeyError) as exc:
        if isinstance(exc, ReportError):
            raise
        raise ReportError("TEMPLATE_INVALID", "validate", {"field": candidate}) from None
