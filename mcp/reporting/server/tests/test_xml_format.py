import json
from pathlib import Path

import pytest
from lxml import etree

NS = {"r": "urn:reporting-mcp:report:1.0"}
SCHEMA = Path(__file__).parents[1] / "app" / "rendering" / "schemas" / "report-1.0.xsd"


def fixture(name="small.json"):
    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def render_xml(data, template_id="knowledge", template_version="1.0.0"):
    from app.rendering.render import render_bytes

    return render_bytes(data, template_id, template_version, ["xml"]).formats["xml"]


def parsed(data, **kwargs):
    item = render_xml(data, **kwargs)
    assert item.status == "generated", item.error
    return etree.fromstring(item.payload)


def test_xml_is_valid_against_the_shipped_schema():
    item = render_xml(fixture())

    assert item.status == "generated", item.error
    assert item.filename == "report.xml"
    assert item.content_type == "application/xml"
    etree.XMLSchema(etree.parse(str(SCHEMA))).assertValid(
        etree.fromstring(item.payload)
    )


def test_xml_carries_identity_title_answer_and_metadata():
    root = parsed(fixture())

    assert root.get("schemaVersion") == "1.0"
    assert root.get("family") == "knowledge"
    assert dict(root.find("r:identity", NS).attrib) == {
        "projectId": "report-demo",
        "runId": "run-001",
        "resultId": "result-001",
        "resultVersion": "1",
    }
    assert root.findtext("r:title", namespaces=NS) == "Контрольный отчёт"
    assert (
        root.findtext("r:answer", namespaces=NS) == "Проверенный ответ <без догадок>."
    )
    items = {
        item.get("key"): (item.get("label"), item.text)
        for item in root.findall("r:metadata/r:item", NS)
    }
    assert items["question"] == ("Вопрос", "Каково значение?")


def test_xml_table_values_keep_units_numbers_and_sources():
    root = parsed(fixture())

    columns = {
        column.get("key"): dict(column.attrib)
        for column in root.findall("r:tables/r:table/r:columns/r:column", NS)
    }
    assert columns["value"] == {
        "key": "value",
        "label": "Значение",
        "type": "number",
        "unit": "м",
    }
    assert "unit" not in columns["name"]
    first, second = root.findall("r:tables/r:table/r:rows/r:row", NS)
    values = {value.get("column"): value.text for value in first.findall("r:value", NS)}
    assert values == {"name": "Глубина", "value": "12.5"}
    assert [ref.get("id") for ref in first.findall("r:sourceRef", NS)] == ["s1"]
    missing = second.find("r:value[@column='value']", NS)
    assert missing.text is None
    assert missing.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true"
    assert second.findall("r:sourceRef", NS) == []


def test_xml_lists_sources_and_limitations():
    root = parsed(fixture())

    source = root.find("r:sources/r:source", NS)
    assert source.get("id") == "s1"
    assert source.findtext("r:title", namespaces=NS) == "Контрольный источник"
    assert source.findtext("r:url", namespaces=NS) == "https://example.org/source"
    assert [item.text for item in root.findall("r:limitations/r:limitation", NS)] == [
        "Нет измерения во второй строке"
    ]


def test_xml_with_no_tables_sources_or_limitations_is_still_valid():
    data = fixture()
    data.update(tables=[], sources=[], limitations=[], answer="")

    root = parsed(data)

    etree.XMLSchema(etree.parse(str(SCHEMA))).assertValid(root)
    assert root.findall("r:tables/r:table", NS) == []
    assert root.findtext("r:answer", namespaces=NS) == ""


def test_xml_writes_booleans_integers_and_a_source_without_url():
    data = fixture()
    data["tables"][0]["columns"].append(
        {"key": "ok", "label": "Проверено", "type": "boolean", "unit": None}
    )
    data["tables"][0]["rows"] = [
        {"values": {"name": "Число", "value": 42000, "ok": True}, "source_ids": []},
        {"values": {"name": "Ноль", "value": 0, "ok": False}, "source_ids": []},
    ]
    data["sources"][0]["url"] = None

    root = parsed(data)

    texts = [
        [value.text for value in row.findall("r:value", NS)]
        for row in root.findall("r:tables/r:table/r:rows/r:row", NS)
    ]
    assert texts == [["Число", "42000", "true"], ["Ноль", "0", "false"]]
    assert root.find("r:sources/r:source/r:url", NS) is None


def test_xml_repeated_renders_have_stable_bytes():
    first = render_xml(fixture())
    second = render_xml(fixture())

    assert first.payload == second.payload


def test_text_xml_cannot_hold_fails_only_the_xml_format():
    from app.rendering.render import render_bytes

    data = fixture()
    data["title"] = "Отчёт\x00"

    rendered = render_bytes(data, "knowledge", "1.0.0", ["txt", "xml"])

    assert rendered.formats["txt"].status == "generated"
    assert rendered.formats["xml"].status == "failed"
    assert rendered.formats["xml"].error["code"] == "RENDER_FAILED"


@pytest.mark.parametrize("fixture_name", ["news.json"])
def test_news_xml_is_valid_and_names_its_family(fixture_name):
    root = parsed(fixture(fixture_name), template_id="news")

    etree.XMLSchema(etree.parse(str(SCHEMA))).assertValid(root)
    assert root.get("family") == "news"
    keys = [item.get("key") for item in root.findall("r:metadata/r:item", NS)]
    assert keys == [
        "topic",
        "period",
        "conditions",
        "publication_count",
        "event_count",
        "categories",
    ]
