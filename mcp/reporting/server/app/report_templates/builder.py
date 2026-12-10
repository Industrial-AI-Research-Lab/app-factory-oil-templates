"""Deterministic HTML form -> sandboxed Jinja + schema.

No model calls, no stored state. Agent provides explicit element IDs and rules.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

from app.config import RENDER_DEADLINE_SECONDS
from app.render_workers import render_slots
from app.report_templates.isolation import run_worker

from app.errors import ReportError
from app.report_templates.builder_models import BuildTemplateResponse
from app.report_templates.html_structure import FormDocument, fail, valid_name, _walk_text
from app.report_templates.docling_structure import MAX_DOCLING_JSON_BYTES
from app.report_templates.preparation import prepare_in_worker
from app.report_templates.admission import source_admission
from app.report_templates.render_tool import MAX_TEMPLATE_BYTES, download_limited
from app.report_templates.validation import render_html

MAX_SCHEMA_BYTES = 1024 * 1024


def _example(text, field_type):
    if field_type != "number":
        return text
    clean = re.sub(r"[\s\u00a0\u202f]", "", text.strip()).replace(",", ".")
    try:
        num = Decimal(clean)
    except InvalidOperation:
        fail("number_example_not_numeric", value=text[:100])
    if not num.is_finite():
        fail("number_example_not_finite")
    if num == num.to_integral_value():
        return int(num)
    return float(num)


def _field_def(field_type, label, example):
    return {"type": field_type, "label": label, "example": example}


def _apply_fields(doc, fields, schema_fields, sample):
    seen_slots = []
    for rule in fields:
        valid_name(rule.field_name)
        if rule.element_id not in doc.text_map:
            fail("unknown_element_id", element_id=rule.element_id)
        node, position = doc.text_map[rule.element_id]
        value = getattr(node, position)
        if value.count(rule.original_value) != 1:
            fail("original_value_not_unique", element_id=rule.element_id)
        # A single text node can have multiple distinct replacements. Reject
        # overlapping originals but allow distinct values in the same node.
        if any(rule.element_id == slot and rule.original_value in old for slot, old in seen_slots):
            fail("overlapping_replacement", element_id=rule.element_id)
        seen_slots.append((rule.element_id, rule.original_value))
        replacement = "{{ " + rule.field_name + " }}"
        setattr(node, position, value.replace(rule.original_value, replacement, 1))
        example = rule.example if rule.example is not None else _example(rule.original_value, rule.field_type)
        if rule.field_type == "number":
            if isinstance(example, bool) or not isinstance(example, (float, int)):
                example = _example(str(example), "number")
            if isinstance(example, float) and not math.isfinite(example):
                fail("non_finite_example", field=rule.field_name)
        elif not isinstance(example, str):
            fail("non_string_example", field=rule.field_name)
        definition = _field_def(rule.field_type, rule.label, example)
        if rule.field_name in schema_fields and schema_fields[rule.field_name] != definition:
            fail("conflicting_field_definition", field=rule.field_name)
        schema_fields[rule.field_name] = definition
        sample[rule.field_name] = example


def _apply_tables(doc, tables, schema_fields, sample, field_slots):
    selected_rows = set()
    # Wrap sample table rows with Jinja control directives via transient HTML
    # comment markers: direct Jinja blocks cannot be represented as DOM nodes.
    for index, rule in enumerate(tables, start=1):
        valid_name(rule.field_name)
        if rule.field_name in schema_fields:
            fail("duplicate_top_level_field", field=rule.field_name)
        if rule.table_id not in doc.tables:
            fail("unknown_table_id", table_id=rule.table_id)
        table, available_rows = doc.tables[rule.table_id]
        if len(set(rule.row_ids)) != len(rule.row_ids):
            fail("duplicate_row_ids", table_id=rule.table_id)
        if any(rid not in available_rows for rid in rule.row_ids):
            fail("row_not_in_table", table_id=rule.table_id)
        if selected_rows.intersection(rule.row_ids):
            fail("row_selected_by_multiple_tables", table_id=rule.table_id)
        selected_rows.update(rule.row_ids)
        # A spanning cell crossing a repeated row would become structurally
        # invalid after the prototype row is duplicated. Reject instead of
        # silently producing an incorrect HTML table.
        repeated_set = set(rule.row_ids)
        for row_index, existing_row_id in enumerate(available_rows):
            for cell in doc.rows[existing_row_id][2]:
                try:
                    rowspan = int(cell.get("rowspan", "1"))
                except (ValueError, TypeError):
                    fail("invalid_table_rowspan", table_id=rule.table_id)
                if rowspan < 1:
                    fail("invalid_table_rowspan", table_id=rule.table_id)
                if rowspan > 1 and repeated_set.intersection(available_rows[row_index:row_index + rowspan]):
                    fail("repeated_row_has_rowspan", table_id=rule.table_id)
        # Rows must be supplied in document order and share the same parent.
        if rule.row_ids != [rid for rid in available_rows if rid in set(rule.row_ids)]:
            fail("rows_out_of_order", table_id=rule.table_id)
        main = doc.rows[rule.row_ids[0]][1]
        parent = main.getparent()
        if any(doc.rows[rid][1].getparent() is not parent for rid in rule.row_ids):
            fail("rows_have_different_parents")
        if any(
            doc.rows[rid][1] is field_owner or doc.rows[rid][1] in field_owner.iterancestors()
            for rid in rule.row_ids for field_owner in field_slots
        ):
            fail("replacement_inside_repeated_rows")
        keys = {}
        for column_index, column in rule.columns.items():
            if not re.fullmatch(r"0|[1-9][0-9]{0,3}", column_index):
                fail("invalid_column_index", column=column_index)
            valid_name(column.field_name)
            if column.field_name in keys.values():
                fail("duplicate_column_field", field=column.field_name)
            keys[int(column_index)] = column.field_name
        if not keys:
            fail("empty_table_columns")
        row_examples = []
        for rid in rule.row_ids:
            cells = doc.rows[rid][2]
            if any(i >= len(cells) for i in keys):
                fail("column_out_of_range", row_id=rid)
            row_examples.append({
                column.field_name: _example(cells[int(k)].text_content().strip(), column.field_type)
                for k, column in rule.columns.items()
            })
        columns_schema = {col.field_name: _field_def(col.field_type, col.label, row_examples[0][col.field_name]) for col in rule.columns.values()}
        schema_fields[rule.field_name] = {
            "type": "table", "label": rule.label,
            "columns": columns_schema,
            "example": row_examples,
        }
        sample[rule.field_name] = row_examples
        first_cells = doc.rows[rule.row_ids[0]][2]
        for i, key in keys.items():
            cell = first_cells[i]
            slots = list(_walk_text(cell))
            if len(slots) > 1:
                fail("complex_table_cell", row_id=rule.row_ids[0], column=i)
            if len(slots) == 1:
                node, position = slots[0]
                old = getattr(node, position)
                prefix = old[:len(old)-len(old.lstrip())]
                suffix = old[len(old.rstrip()):]
                setattr(node, position, prefix + "{{ row['" + key + "'] }}" + suffix)
            else:
                # Empty cell: retain attributes, insert a Jinja value.
                cell.text = "{{ row['" + key + "'] }}"
        # Remove the rest of the sample rows; one row is the loop prototype.
        for rid in rule.row_ids[1:]:
            parent.remove(doc.rows[rid][1])
        from lxml import etree
        open_marker = "REPORTING_FOR_OPEN_%03d" % index
        close_marker = "REPORTING_FOR_CLOSE_%03d" % index
        parent.insert(parent.index(main), etree.Comment(open_marker))
        parent.insert(parent.index(main) + 1, etree.Comment(close_marker))
        # Materialize these markers in source after the DOM has been serialized.
        yield open_marker, close_marker, rule.field_name


def compile_html_template(source: bytes, request):
    doc = FormDocument.parse(source)
    schema_fields, sample = {}, {}
    field_owners = []
    for rule in request.fields:
        if rule.element_id not in doc.text_map:
            fail("unknown_element_id", element_id=rule.element_id)
        owner, position = doc.text_map[rule.element_id]
        field_owners.append(owner if position == "text" else owner.getparent())
    # Disallow duplicate instructions for the same source value.
    targets = [(x.element_id, x.original_value) for x in request.fields]
    if len(set(targets)) != len(targets):
        fail("duplicate_field_replacement")
    _apply_fields(doc, request.fields, schema_fields, sample)
    marker_pairs = list(_apply_tables(doc, request.tables, schema_fields, sample, field_owners))
    template = doc.serialize()
    for open_marker, close_marker, name in marker_pairs:
        template = template.replace("<!--" + open_marker + "-->", "{% for row in " + name + " %}")
        template = template.replace("<!--" + close_marker + "-->", "{% endfor %}")
    if len(template.encode("utf-8")) > MAX_TEMPLATE_BYTES:
        fail("generated_template_too_large")
    # One static, deterministic example per field. Validation includes a sample
    # render in strict Sandbox and resource guard. All before uploading.
    render_html(template, sample)
    schema = {
        "schema_version": "1.0",
        "template_name": request.template_name,
        "source_sha256": request.source_sha256,
        "fields": dict(sorted(schema_fields.items())),
    }
    schema_bytes = (json.dumps(schema, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(schema_bytes) > MAX_SCHEMA_BYTES:
        fail("generated_schema_too_large")
    return template.encode("utf-8"), schema_bytes, schema


async def _get_verified_document(url, checksum, client, source_format="html"):
    limit = MAX_DOCLING_JSON_BYTES if source_format in ("docling_json", "docx") else MAX_TEMPLATE_BYTES
    source = await download_limited(url, client, limit)
    try:
        if hashlib.sha256(source).hexdigest() != checksum:
            raise ReportError("SOURCE_CHECKSUM_MISMATCH", "validate", {})
        return source
    finally:
        source = None


async def prepare_template_impl(request, client, *, deadline_seconds=RENDER_DEADLINE_SECONDS):
    deadline = asyncio.get_running_loop().time() + deadline_seconds
    source = None
    async with source_admission(deadline):
        try:
            source = await _get_verified_document(request.source_url, request.source_sha256, client, request.source_format)
            return await prepare_in_worker(request, source, deadline)
        finally:
            source = None


async def build_template_impl(request, client, *, deadline_seconds=RENDER_DEADLINE_SECONDS):
    deadline = asyncio.get_running_loop().time() + deadline_seconds
    source = None
    async with source_admission(deadline):
        try:
            source = await _get_verified_document(request.source_url, request.source_sha256, client, request.source_format)
            async with render_slots():
                with TemporaryDirectory() as directory:
                    root = Path(directory)
                    source_path, request_path = root / "source", root / "request.json"
                    source_path.write_bytes(source)
                    source = None
                    request_path.write_text(request.model_dump_json(), encoding="utf-8")
                    if request.xsd_url:
                        request_path.with_suffix(".xsd").write_bytes(
                            await download_limited(request.xsd_url, client, MAX_SCHEMA_BYTES)
                        )
                    destination = root / "build.json"
                    await run_worker(source_path, request_path, destination, "build", deadline)
                    built = json.loads(destination.read_bytes())
                    template_bytes = built["template"].encode("utf-8")
                    schema_bytes = built["schema"].encode("utf-8")
                    schema = json.loads(schema_bytes)
                    warnings = built["warnings"]
        finally:
            source = None
    from app.report_templates.template_uploads import upload_templates
    docx_hash = await upload_templates(request, template_bytes, schema_bytes, built, client)
    return BuildTemplateResponse(
        template_id=request.template_name,
        template_sha256=hashlib.sha256(template_bytes).hexdigest(),
        schema_sha256=hashlib.sha256(schema_bytes).hexdigest(),
        schema=schema,
        variables_count=len(schema["fields"]),
        warnings=warnings,
        docx_template_sha256=docx_hash,
    )
