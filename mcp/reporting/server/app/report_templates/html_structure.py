"""Deterministic, addressable HTML form structure (HTML-only phase).

We deliberately don't hand arbitrary Jinja source back from an agent. The agent
selects IDs/fields; this module preserves the source DOM and adds placeholders.
"""
from __future__ import annotations

import re
import keyword
from dataclasses import dataclass
from lxml import etree, html

from app.errors import ReportError
from app.report_templates.validation import verify_html
from app.report_templates.html_budget import MAX_EXPANDED_HTML_BYTES

MAX_SOURCE_ELEMENTS = 400
MAX_SOURCE_TABLES = 40
# Prevent existing Jinja directives in a tenant's *source* from executing.
JINJA_DELIMITERS = ("{{", "{%", "{#")
FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
RESERVED_NAMES = frozenset({
    "row", "loop", "self", "super", "true", "false", "none", "cycler",
    "joiner", "namespace", "lipsum", "range", "dict", "config", "request",
})


def fail(reason: str, **details):
    raise ReportError("TEMPLATE_INVALID", "validate", {"reason": reason, **details})


def valid_name(value: str):
    if not FIELD_NAME.fullmatch(value) or value in RESERVED_NAMES or keyword.iskeyword(value):
        fail("invalid_field_name", field=value)


def _is_node(element):
    return isinstance(element.tag, str)


def _walk_text(root):
    """Document order, including text following inline tags (tails)."""
    def visit(node):
        if _is_node(node) and node.tag in ("style", "script", "noscript"):
            return
        if _is_node(node) and node.text and node.text.strip():
            yield node, "text"
        for child in node:
            if _is_node(child):
                yield from visit(child)
            if child.tail and child.tail.strip():
                yield child, "tail"
    yield from visit(root)


def _owning_table(element):
    node = element
    while node is not None:
        if getattr(node, "tag", None) == "table":
            return node
        node = node.getparent()
    return None


def _owning_row(element):
    node = element
    while node is not None:
        if getattr(node, "tag", None) == "tr":
            return node
        node = node.getparent()
    return None


@dataclass
class FormDocument:
    root: object
    text_map: dict
    rows: dict
    tables: dict
    doctype: bool

    @classmethod
    def parse(cls, source: bytes):
        if len(source) > MAX_EXPANDED_HTML_BYTES:
            fail("expanded_html_too_large", limit_bytes=MAX_EXPANDED_HTML_BYTES)
        try:
            contents = source.decode("utf-8")
        except UnicodeDecodeError:
            fail("source_not_utf8")
        if any(mark in contents for mark in JINJA_DELIMITERS):
            fail("source_contains_jinja")
        if "\x00" in contents:
            fail("source_contains_nul")
        # Do not accept external or internal DTD subsets from untrusted HTML.
        for declaration in re.findall(r"(?is)<!doctype\b[^>]*>", contents):
            if not re.fullmatch(r"(?is)<!doctype\s+html\s*>", declaration):
                fail("unsupported_doctype")
        if re.search(r"(?is)<!entity\b", contents):
            fail("unsupported_entity")
        verify_html(contents)
        try:
            root = html.document_fromstring(contents)
        except (ValueError, etree.ParserError, TypeError):
            fail("malformed_html")

        # Check the exact normalized source that will become a Jinja template.
        normalized = html.tostring(root, encoding="unicode", method="html")
        if any(mark in normalized for mark in JINJA_DELIMITERS):
            fail("source_contains_jinja")

        text_map = {}
        for i, (element, position) in enumerate(_walk_text(root), start=1):
            if i > MAX_SOURCE_ELEMENTS:
                fail("too_many_text_elements")
            text_map[f"t{i:04d}"] = (element, position)

        tables, rows = {}, {}
        for table_index, table in enumerate(root.iter("table"), start=1):
            if table_index > MAX_SOURCE_TABLES:
                fail("too_many_tables")
            table_id = f"table_{table_index:03d}"
            table_rows = []
            for tr in table.iter("tr"):
                if _owning_table(tr) is not table:
                    continue
                row_id = f"r{len(rows) + 1:04d}"
                cells = [c for c in tr if c.tag in ("th", "td")]
                rows[row_id] = (table_id, tr, cells)
                table_rows.append(row_id)
                if len(rows) > MAX_SOURCE_ELEMENTS:
                    fail("too_many_rows")
            tables[table_id] = (table, table_rows)
        return cls(root, text_map, rows, tables, bool(re.match(r"(?is)^\s*<!doctype\s+html", contents)))

    def preview(self):
        elements = []
        for text_id, (element, position) in self.text_map.items():
            parent = element if position == "text" else element.getparent()
            row = _owning_row(parent)
            row_id = next((key for key, value in self.rows.items() if value[1] is row), None)
            entry = {
                "id": text_id,
                "tag": str(parent.tag) if parent is not None and _is_node(parent) else "unknown",
                "text": getattr(element, position),
                "row_id": row_id,
            }
            # Docling adapter annotates original nodes, but regular HTML
            # sources retain their exact existing preview shape.
            ancestry = []
            cursor = parent
            while cursor is not None:
                ancestry.append(cursor)
                cursor = cursor.getparent()
            source_node = next((n for n in ancestry if n.get("data-docling-ref")), None)
            page_node = next((n for n in ancestry if n.get("data-docling-page")), None)
            if source_node is not None:
                entry["source_ref"] = source_node.get("data-docling-ref")
            if page_node is not None:
                entry["page_no"] = int(page_node.get("data-docling-page"))
            elements.append(entry)
        tables = []
        for tid, (_, ids) in self.tables.items():
            tables.append({
                "id": tid,
                "rows": [{"id": rid, "cells": [c.text_content() for c in self.rows[rid][2]]} for rid in ids],
            })
        import json
        preview_size = len(json.dumps({"elements": elements, "tables": tables}, ensure_ascii=False).encode("utf-8"))
        if preview_size > 256 * 1024:
            fail("preview_too_large")
        return elements, tables

    def serialize(self):
        result = html.tostring(self.root, encoding="unicode", method="html")
        if self.doctype:
            result = "<!DOCTYPE html>\n" + result
        return result + "\n"
