from app.report_templates.docx_archive import NS, read_docx, word_parts
from app.report_templates.html_budget import HtmlBudget
from app.report_templates.html_structure import FormDocument, fail
from app.report_templates.xml_safety import parse_xml


class DocxSource:
    def __init__(self, source):
        self.parts = read_docx(source)
        self.roots = {name: parse_xml(self.parts[name], "TEMPLATE_INVALID")
                      for name in word_parts(self.parts)}
        self.paragraphs, self.rows = {}, []
        self.output = HtmlBudget()
        self.output.append('<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>')
        for name, root in self.roots.items():
            container = root.find("w:body", NS) if name == "word/document.xml" else root
            if container is None:
                fail("docx_body_missing")
            self.walk(container)
        self.output.append('</body></html>')
        self.html = self.output.finish()
        self.form = FormDocument.parse(self.html)
        self.bindings = {}
        for element_id, (node, position) in self.form.text_map.items():
            if position != "text" or node.get("data-docx-id") not in self.paragraphs:
                fail("docx_binding_invalid")
            self.bindings[element_id] = self.paragraphs[node.get("data-docx-id")]
        self.row_bindings = dict(zip(self.form.rows, self.rows, strict=True))

    def walk(self, container):
        for node in container:
            kind = node.tag.rsplit("}", 1)[-1]
            if kind == "p":
                self.paragraph(node)
            elif kind == "tbl":
                self.table(node)
            elif kind in ("sdt", "sdtContent", "customXml"):
                self.walk(node)

    def paragraph(self, node):
        key = f"p{len(self.paragraphs) + 1:04d}"
        self.paragraphs[key] = node
        self.output.append(f'<p data-docx-id="{key}">')
        self.output.text("".join(node.xpath(".//w:t/text()", namespaces=NS)))
        self.output.append('</p>')

    def table(self, node):
        if node.xpath(".//w:tbl", namespaces=NS):
            fail("docx_nested_table_unsupported")
        self.output.append('<table>')
        for row in node.findall("w:tr", NS):
            self.rows.append(row)
            self.output.append('<tr>')
            for cell in row.findall("w:tc", NS):
                self.output.append('<td>')
                self.walk(cell)
                self.output.append('</td>')
            self.output.append('</tr>')
        self.output.append('</table>')
