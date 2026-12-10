import json

from jinja2 import TemplateError, UndefinedError
from lxml import etree

from app.errors import ReportError
from app.report_templates.html_structure import fail, valid_name
from app.report_templates.validation import environment, missing_field
from app.report_templates.xml_safety import validate_xml


def load_schema(source):
    try:
        schema = json.loads(source, parse_constant=lambda value: fail("invalid_data_schema"))
    except (ValueError, UnicodeDecodeError):
        fail("invalid_data_schema")
    fields = schema.get("fields") if isinstance(schema, dict) else None
    if not isinstance(fields, dict) or not fields or len(fields) > 240:
        fail("invalid_data_schema")
    for name, field in fields.items():
        valid_name(name)
        if not isinstance(field, dict) or field.get("type") not in ("string", "number", "date", "table"):
            fail("invalid_data_schema")
        if field["type"] == "table":
            columns = field.get("columns")
            if not isinstance(columns, dict) or not 1 <= len(columns) <= 40:
                fail("invalid_data_schema")
            for key, value in columns.items():
                valid_name(key)
                if not isinstance(value, dict) or value.get("type") not in ("string", "number", "date"):
                    fail("invalid_data_schema")
    return schema


def serialize_template(root, loops):
    source = etree.tostring(root, encoding="unicode")
    for index, field in enumerate(loops):
        source = source.replace(f"<!--REPORT_LOOP_OPEN_{index}-->", "{% for row in " + field + " %}")
        source = source.replace(f"<!--REPORT_LOOP_CLOSE_{index}-->", "{% endfor %}")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + source + '\n').encode("utf-8")


def add_loop(parent, field, loops):
    index = len(loops)
    loops.append(field)
    parent.append(etree.Comment(f"REPORT_LOOP_OPEN_{index}"))
    return index


def build_xml(schema, xsd=None, mapping=None, root_name=None):
    schema = load_schema(json.dumps(schema).encode("utf-8"))
    if xsd is not None:
        from app.report_templates.xsd_template import build_from_xsd
        return build_from_xsd(schema, xsd, mapping or {}, root_name)
    if mapping:
        fail("xml_mapping_requires_xsd")
    try:
        root = etree.Element(root_name or "report")
    except ValueError:
        fail("invalid_xml_root")
    loops = []
    for name, field in schema["fields"].items():
        element = etree.SubElement(root, name)
        if field["type"] == "table":
            index = add_loop(element, name, loops)
            row = etree.SubElement(element, "row")
            for key in field["columns"]:
                etree.SubElement(row, key).text = "{{ row['" + key + "'] }}"
            element.append(etree.Comment(f"REPORT_LOOP_CLOSE_{index}"))
        else:
            element.text = "{{ " + name + " }}"
    return serialize_template(root, loops)


def render_xml(source, data, xsd=None):
    try:
        rendered = environment().from_string(source.decode("utf-8")).render(data).encode("utf-8")
    except UndefinedError as exc:
        raise ReportError("TEMPLATE_VARIABLE_MISSING", "render", {"field": missing_field(exc)}) from None
    except (TemplateError, ValueError, UnicodeError, TypeError):
        raise ReportError("XML_INVALID", "render", {}) from None
    validate_xml(rendered, xsd)
    return rendered
