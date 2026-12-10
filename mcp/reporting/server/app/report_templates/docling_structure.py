"""Conservative, deterministic DoclingDocument JSON -> addressable HTML.

This is intentionally a *structural* representation, not a pixel-exact PDF
reconstruction. It never executes snippets from the source document. Unknown
body components are reported, not fabricated as content.
"""
from __future__ import annotations

import html as html_escape
import json
import re

from app.report_templates.html_structure import FormDocument, fail
from app.report_templates.html_budget import HtmlBudget, MAX_EXPANDED_HTML_BYTES

MAX_DOCLING_JSON_BYTES = 16 * 1024 * 1024
MAX_DOCLING_NODES = 5000
MAX_DOCLING_DEPTH = 64
MAX_DOCLING_TABLE_ROWS = 400
MAX_DOCLING_TABLE_COLS = 40
REF_PATTERN = re.compile(r"^#/(texts|groups|tables|pictures|key_value_items|form_items)/(0|[1-9][0-9]*)$")


def _attr(value):
    return html_escape.escape(str(value), quote=True)


def _int(value, default=0):
    return value if isinstance(value, int) and not isinstance(value, bool) else default


class DoclingConverter:
    def __init__(self, document: dict, max_html_bytes=MAX_EXPANDED_HTML_BYTES):
        self.output = HtmlBudget(max_html_bytes)
        self.document = document
        self.warnings: list[str] = []
        self._warn_set: set[str] = set()
        self.visited = 0
        self.active: set[str] = set()
        self.used: set[str] = set()
        self.source_version = str(document.get("version", "unknown"))[:32]

    def warn(self, message):
        if message not in self._warn_set:
            self._warn_set.add(message)
            self.warnings.append(message)

    def resolve(self, reference):
        if isinstance(reference, str):
            ref = reference
        elif isinstance(reference, dict):
            ref = reference.get("$ref")
        else:
            self.warn("invalid_reference_shape")
            return None, None
        match = REF_PATTERN.fullmatch(ref) if isinstance(ref, str) else None
        if not match:
            self.warn("unknown_reference")
            return None, None
        kind, index = match.group(1), int(match.group(2))
        collection = self.document.get(kind, [])
        if not isinstance(collection, list) or index >= len(collection) or not isinstance(collection[index], dict):
            self.warn("missing_reference:" + kind + "/" + str(index))
            return None, None
        return ref, collection[index]

    def convert(self):
        body = self.document.get("body")
        if not isinstance(body, dict) or not isinstance(body.get("children"), list):
            fail("docling_missing_body")
        for fragment in (
            '<!DOCTYPE html>', '<html lang="ru"><head><meta charset="UTF-8">',
            '<style>body{font-family:sans-serif;margin:32px}table{border-collapse:collapse;width:100%}'
            'td,th{border:1px solid #444;padding:6px;text-align:left}th{font-weight:bold}</style>',
            '</head><body>',
        ):
            self.output.append(fragment + "\n")
        for reference in body["children"]:
            self.visit(reference, 0)
            self.output.append("\n")
        self.output.append('</body></html>\n')
        return self.output.finish(), self.warnings

    def visit(self, reference, depth):
        if depth > MAX_DOCLING_DEPTH:
            fail("docling_tree_too_deep")
        self.visited += 1
        if self.visited > MAX_DOCLING_NODES:
            fail("docling_too_many_nodes")
        ref, item = self.resolve(reference)
        if not ref:
            return
        if ref in self.active:
            fail("docling_reference_cycle")
        if ref in self.used:
            self.warn("repeated_reference:" + ref)
            return
        self.active.add(ref)
        self.used.add(ref)
        try:
            # Even when furniture text accidentally appears in the body, omit it.
            if item.get("content_layer") == "furniture":
                self.warn("furniture_omitted")
                return
            kind = ref.split("/")[1]
            if kind == "groups":
                label = item.get("label", "")
                if label in ("list", "unordered_list"):
                    wrapper = "ul"
                elif label == "ordered_list":
                    wrapper = "ol"
                else:
                    wrapper = "div"
                children = item.get("children") or []
                if not isinstance(children, list):
                    self.warn("invalid_group_children:" + ref)
                    return
                self.output.append(f'<{wrapper} data-docling-ref="{_attr(ref)}">')
                for child in children:
                    self.visit(child, depth + 1)
                self.output.append(f'</{wrapper}>')
                return
            if kind == "tables":
                return self.table(item, ref)
            if kind == "pictures":
                self.warn("picture_omitted:" + ref)
                # Do not invent an image or import remote URLs. A warning is the contract.
                return
            if kind in ("key_value_items", "form_items"):
                children = item.get("children") or []
                if isinstance(children, list) and children:
                    self.output.append('<div data-docling-ref="' + _attr(ref) + '">')
                    for child in children:
                        self.visit(child, depth + 1)
                    self.output.append('</div>')
                    return
                self.warn("unsupported_component:" + ref)
                return
            if kind == "texts":
                return self.text_item(item, ref, depth)
            self.warn("unsupported_component:" + ref)
            return
        finally:
            self.active.remove(ref)

    def text_item(self, item, ref, depth):
        label = item.get("label", "")
        level = _int(item.get("level"), 1)
        if label in ("title", "document_title"):
            tag = "h1"
        elif label in ("section_header", "heading"):
            tag = "h" + str(min(6, max(1, level)))
        elif label == "list_item":
            tag = "li"
        elif label in ("caption", "table_caption", "picture_caption"):
            tag = "figcaption"
        elif label in ("code", "formula"):
            tag = "pre"
        else:
            tag = "p"
        # Escaped text is the only data carried into Jinja. Never use orig or URLs.
        raw_text = item.get("text")
        if not isinstance(raw_text, str):
            raw_text = item.get("orig", "")
        if isinstance(raw_text, str) and raw_text:
            page_no = None
            prov = item.get("prov")
            if isinstance(prov, list) and prov and isinstance(prov[0], dict):
                page_no = prov[0].get("page_no")
            page = f' data-docling-page="{page_no}"' if isinstance(page_no, int) else ""
            self.output.append(f'<{tag} data-docling-ref="{_attr(ref)}"{page}>')
            self.output.text(raw_text)
            self.output.append(f'</{tag}>')
        # Children follow the text tag: nesting blocks inside p/h1 makes HTML parsers auto-close it.
        children = item.get("children") or []
        if isinstance(children, list):
            for child in children:
                self.visit(child, depth + 1)
        else:
            self.warn("invalid_text_children:" + ref)

    def table(self, item, ref):
        data = item.get("data")
        if not isinstance(data, dict):
            fail("docling_table_missing_data", table=ref)
        cells = data.get("table_cells")
        grid = data.get("grid")
        if not isinstance(cells, list) or not cells:
            if not isinstance(grid, list) or not grid:
                fail("docling_table_missing_cells", table=ref)
            cells = []
            # grid may repeat the same origin cell for spanning positions.
            seen_origins = set()
            for r, row in enumerate(grid):
                if not isinstance(row, list):
                    fail("docling_invalid_grid", table=ref)
                for c, cell in enumerate(row):
                    if not isinstance(cell, dict):
                        continue
                    start_r = _int(cell.get("start_row_offset_idx"), r)
                    start_c = _int(cell.get("start_col_offset_idx"), c)
                    if (start_r, start_c) not in seen_origins:
                        cells.append({**cell, "start_row_offset_idx": start_r, "start_col_offset_idx": start_c})
                        seen_origins.add((start_r, start_c))
            self.warn("table_grid_fallback:" + ref)
        nrows = _int(data.get("num_rows")) or (len(grid) if isinstance(grid, list) else 0)
        ncols = _int(data.get("num_cols")) or (max((len(r) for r in grid if isinstance(r, list)), default=0) if isinstance(grid, list) else 0)
        if not nrows or not ncols:
            nrows = max((_int(c.get("end_row_offset_idx"), _int(c.get("start_row_offset_idx")) + 1) for c in cells if isinstance(c, dict)), default=0)
            ncols = max((_int(c.get("end_col_offset_idx"), _int(c.get("start_col_offset_idx")) + 1) for c in cells if isinstance(c, dict)), default=0)
        if not 0 < nrows <= MAX_DOCLING_TABLE_ROWS or not 0 < ncols <= MAX_DOCLING_TABLE_COLS:
            fail("docling_table_size_invalid", table=ref)
        starts = {}
        occupancy = set()
        header_rows = set()
        for cell in cells:
            if not isinstance(cell, dict):
                fail("docling_invalid_table_cell", table=ref)
            r = _int(cell.get("start_row_offset_idx"), -1)
            c = _int(cell.get("start_col_offset_idx"), -1)
            row_span = _int(cell.get("row_span"), _int(cell.get("end_row_offset_idx"), r + 1) - r)
            col_span = _int(cell.get("col_span"), _int(cell.get("end_col_offset_idx"), c + 1) - c)
            if min(r, c) < 0 or row_span < 1 or col_span < 1 or r + row_span > nrows or c + col_span > ncols:
                fail("docling_invalid_cell_span", table=ref)
            if (r, c) in starts:
                fail("docling_duplicate_cell", table=ref)
            for rr in range(r, r + row_span):
                for cc in range(c, c + col_span):
                    if (rr, cc) in occupancy:
                        fail("docling_overlapping_cells", table=ref)
                    occupancy.add((rr, cc))
            starts[(r, c)] = (cell, row_span, col_span)
            if cell.get("column_header"):
                header_rows.add(r)
        self.output.append(f'<table data-docling-ref="{_attr(ref)}">')
        # Keep the output predictable and prevent implicit table row reordering.
        contiguous_headers = 0
        while contiguous_headers in header_rows:
            contiguous_headers += 1
        for r in range(nrows):
            if r == 0 and contiguous_headers:
                self.output.append('<thead>')
            if r == contiguous_headers and contiguous_headers:
                self.output.append('</thead><tbody>')
            self.output.append('<tr>')
            for c in range(ncols):
                if (r, c) not in starts:
                    if (r, c) not in occupancy:
                        self.output.append('<td></td>')
                    continue
                cell, rs, cs = starts[(r, c)]
                tag = 'th' if cell.get('column_header') or cell.get('row_header') else 'td'
                attrs = (f' rowspan="{rs}"' if rs > 1 else '') + (f' colspan="{cs}"' if cs > 1 else '')
                value = cell.get("text")
                if not isinstance(value, str) or not value:
                    rich_ref = cell.get("ref")
                    if rich_ref:
                        linked_ref, linked_item = self.resolve(rich_ref)
                        if linked_ref and linked_item and linked_ref.startswith("#/texts/"):
                            value = linked_item.get("text") or linked_item.get("orig", "")
                        else:
                            self.warn("rich_table_cell_unresolved:" + ref)
                self.output.append(f'<{tag}{attrs}>')
                self.output.text(value)
                self.output.append(f'</{tag}>')
            self.output.append('</tr>')
        if contiguous_headers:
            self.output.append('</tbody>' if contiguous_headers < nrows else '</thead>')
        self.output.append('</table>')


def normalize_docling_document(source: bytes, *, max_html_bytes=MAX_EXPANDED_HTML_BYTES):
    if len(source) > MAX_DOCLING_JSON_BYTES:
        fail("docling_source_too_large")
    try:
        document = json.loads(source)
    except (ValueError, UnicodeDecodeError, RecursionError):
        fail("docling_json_invalid")
    if not isinstance(document, dict) or document.get("schema_name") != "DoclingDocument":
        fail("docling_schema_invalid")
    converter = DoclingConverter(document, max_html_bytes)
    html_bytes, warnings = converter.convert()
    # The existing HTML code validates resource safety and addressable bounds.
    FormDocument.parse(html_bytes)
    return html_bytes, warnings, converter.source_version
