import json

import pytest
from lxml import etree

from app.errors import ReportError
from app.report_templates.xml_safety import validate_xml
from app.report_templates.xml_templates import build_xml, load_schema, render_xml

from xml_template_support import MAPPING, SCHEMA, XSD


@pytest.mark.parametrize("count", [0, 1, 3])
def test_xml_without_xsd_escapes_values_and_repeats_table(count):
    source = build_xml(SCHEMA)
    rendered = render_xml(source, {"number": '<&"', "works": [
        {"name": "A<&>", "amount": 10} for _ in range(count)
    ]})
    root = etree.fromstring(rendered)
    assert root.findtext("number") == '<&"'
    assert len(root.findall("works/row")) == count
    assert b"&lt;" in rendered and b"&amp;" in rendered
    if count:
        assert root.findtext("works/row/name") == "A<&>"


def test_xml_uses_xsd_structure_and_explicit_mapping():
    template = build_xml(SCHEMA, XSD, MAPPING)
    rendered = render_xml(template, {"number": "001", "works": [{"name": "Check", "amount": 12.5}]}, XSD)
    root = validate_xml(rendered, XSD)
    assert root.tag == "Report"
    assert root.findtext("Number") == "001"
    assert root.findtext("Work/Description") == "Check"
    assert root.findtext("Work/Price") == "12.5"


def test_xml_xsd_failure_exposes_element_path():
    with pytest.raises(ReportError) as captured:
        render_xml(build_xml(SCHEMA, XSD, MAPPING), {
            "number": "001", "works": [{"name": "Check", "amount": "not a decimal"}],
        }, XSD)
    assert captured.value.code == "XML_SCHEMA_INVALID"
    assert captured.value.details["path"].endswith("/Price")


@pytest.mark.parametrize("source", [
    b'<!DOCTYPE report><report/>',
    b'<!DOCTYPE report [<!ENTITY x SYSTEM "file:///etc/passwd">]><report>&x;</report>',
    b'<?xml-stylesheet href="https://example.invalid/x"?><report/>',
    b'<report><broken></report>',
])
def test_xml_rejects_dtd_entities_processing_instructions_and_malformed_xml(source):
    with pytest.raises(ReportError) as captured:
        render_xml(source, {})
    assert captured.value.code == "XML_INVALID"


@pytest.mark.parametrize("xsd", [
    b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:include schemaLocation="file:///tmp/x.xsd"/></xs:schema>',
    b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:import namespace="urn:external"/></xs:schema>',
    b'<!DOCTYPE x><x/>',
])
def test_xsd_cannot_fetch_other_schemas(xsd):
    with pytest.raises(ReportError) as captured:
        build_xml(SCHEMA, xsd)
    assert captured.value.code == "XML_SCHEMA_INVALID"


def test_xsd_namespaces_and_attributes():
    xsd = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="urn:corporate" elementFormDefault="qualified">
    <xs:element name="report"><xs:complexType><xs:attribute name="number" type="xs:string" use="required"/></xs:complexType></xs:element></xs:schema>'''
    template = build_xml(SCHEMA, xsd, {"number": "/report/@number"})
    root = validate_xml(render_xml(template, {"number": '<&"'}, xsd), xsd)
    assert root.tag == "{urn:corporate}report"
    assert root.get("number") == '<&"'


def test_xsd_unqualified_child_inside_namespaced_root():
    xsd = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="urn:corporate">
    <xs:element name="report"><xs:complexType><xs:sequence><xs:element name="number" type="xs:string"/></xs:sequence></xs:complexType></xs:element></xs:schema>'''
    template = build_xml(SCHEMA, xsd)
    root = validate_xml(render_xml(template, {"number": "001"}, xsd), xsd)
    assert root.tag == "{urn:corporate}report"
    assert root.find("number").text == "001"


def test_xsd_named_complex_type_and_mixed_element_namespaces():
    xsd = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:r="urn:corporate" targetNamespace="urn:corporate">
    <xs:complexType name="Header"><xs:sequence><xs:element name="number" type="xs:string" form="qualified"/></xs:sequence></xs:complexType>
    <xs:element name="report"><xs:complexType><xs:sequence><xs:element name="header" type="r:Header"/></xs:sequence></xs:complexType></xs:element></xs:schema>'''
    template = build_xml(SCHEMA, xsd, {"number": "/report/header/number"})
    root = validate_xml(render_xml(template, {"number": "001"}, xsd), xsd)
    assert root.find("header/{urn:corporate}number").text == "001"


@pytest.mark.parametrize("schema", [None, {}, {"fields": []}, {"fields": {"bad-name": {"type": "string"}}},
    {"fields": {"rows": {"type": "table", "columns": {}}}}])
def test_existing_schema_is_checked_before_generating_xml(schema):
    with pytest.raises(ReportError):
        load_schema(json.dumps(schema).encode())


def test_xml_missing_variable_and_unsafe_jinja():
    with pytest.raises(ReportError) as captured:
        render_xml(b'<report>{{ missing }}</report>', {})
    assert captured.value.code == "TEMPLATE_VARIABLE_MISSING"
    with pytest.raises(ReportError):
        render_xml(b'<report>{{ "".__class__.__mro__ }}</report>', {})


def test_unsupported_xsd_choice_fails_explicitly():
    xsd = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="report"><xs:complexType><xs:choice><xs:element name="number" type="xs:string"/></xs:choice></xs:complexType></xs:element></xs:schema>'''
    with pytest.raises(ReportError) as captured:
        build_xml(SCHEMA, xsd)
    assert captured.value.code == "XML_SCHEMA_INVALID"
    assert captured.value.details["reason"] == "unsupported_xsd_structure"


def test_xml_table_key_is_a_value_even_when_named_items():
    schema = {"fields": {"works": {"type": "table", "columns": {"items": {"type": "string"}}}}}
    result = render_xml(build_xml(schema), {"works": [{"items": "Actual work"}]})
    assert etree.fromstring(result).findtext("works/row/items") == "Actual work"


@pytest.mark.parametrize("count", [0, 1])
def test_xsd_table_with_at_most_one_row(count):
    xsd = XSD.replace(b'maxOccurs="unbounded"', b'maxOccurs="1"')
    template = build_xml(SCHEMA, xsd, MAPPING)
    result = render_xml(template, {"number": "001", "works": [
        {"name": "Check", "amount": 10} for _ in range(count)
    ]}, xsd)
    assert len(etree.fromstring(result).findall("Work")) == count


def test_xsd_column_mapping_cannot_escape_its_table_loop():
    xsd = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="report"><xs:complexType><xs:sequence><xs:element name="name" type="xs:string"/></xs:sequence></xs:complexType></xs:element></xs:schema>'''
    with pytest.raises(ReportError) as captured:
        build_xml(SCHEMA, xsd, {"works.name": "/report/name"})
    assert captured.value.code == "XML_SCHEMA_INVALID"
    assert captured.value.details["reason"] == "column_outside_its_table"


def test_xml_missing_table_column_exposes_column_name():
    with pytest.raises(ReportError) as captured:
        render_xml(build_xml(SCHEMA), {"number": "001", "works": [{"name": "Check"}]})
    assert captured.value.code == "TEMPLATE_VARIABLE_MISSING"
    assert captured.value.details["field"] == "amount"
