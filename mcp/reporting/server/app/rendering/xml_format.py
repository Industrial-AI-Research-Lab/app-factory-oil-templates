import json
from pathlib import Path

from .content import metadata_items

NAMESPACE = "urn:reporting-mcp:report:1.0"
SCHEMA_VERSION = "1.0"
SCHEMA_PATH = Path(__file__).parent / "schemas" / f"report-{SCHEMA_VERSION}.xsd"
XSI = "http://www.w3.org/2001/XMLSchema-instance"


def cell_text(value):
    # JSON spelling keeps 12.5 and true readable by any XML consumer without
    # a locale; display() would write "Да" and "Нет данных" instead.
    return value if isinstance(value, str) else json.dumps(value)


def report_tree(data, style, family):
    from lxml import etree

    def child(parent, name, text=None, **attributes):
        element = etree.SubElement(parent, f"{{{NAMESPACE}}}{name}", attributes)
        element.text = text
        return element

    root = etree.Element(
        f"{{{NAMESPACE}}}report",
        {
            "schemaVersion": SCHEMA_VERSION,
            "family": family,
            **(
                {"kind": data["metadata"]["report_kind"]}
                if family == "corporate"
                else {}
            ),
        },
        nsmap={None: NAMESPACE, "xsi": XSI},
    )
    child(root, "heading", style["heading"])
    child(root, "title", data["title"])
    child(
        root,
        "identity",
        projectId=data["project_id"],
        runId=data["run_id"],
        resultId=data["result_id"],
        resultVersion=data["result_version"],
    )
    meta = child(root, "metadata")
    for key, label, value in metadata_items(data, family):
        child(meta, "item", str(value), key=key, label=label)
    child(root, "answer", data["answer"])
    tables = child(root, "tables")
    for table in data["tables"]:
        node = child(tables, "table", id=table["id"], title=table["title"])
        columns = child(node, "columns")
        for column in table["columns"]:
            attributes = {key: column[key] for key in ("key", "label", "type")}
            if column["unit"] is not None:
                attributes["unit"] = column["unit"]
            child(columns, "column", **attributes)
        rows = child(node, "rows")
        for row in table["rows"]:
            row_node = child(rows, "row")
            for column in table["columns"]:
                value = row["values"][column["key"]]
                cell = child(row_node, "value", column=column["key"])
                if value is None:
                    cell.set(f"{{{XSI}}}nil", "true")
                else:
                    cell.text = cell_text(value)
            for identifier in row["source_ids"]:
                child(row_node, "sourceRef", id=identifier)
    sources = child(root, "sources")
    for source in data["sources"]:
        node = child(sources, "source", id=source["id"])
        child(node, "title", source["title"])
        if source["url"] is not None:
            child(node, "url", source["url"])
    limitations = child(root, "limitations")
    for value in data["limitations"]:
        child(limitations, "limitation", value)
    return root


def write_xml(path, data, style, family):
    from lxml import etree

    root = report_tree(data, style, family)
    etree.XMLSchema(etree.parse(str(SCHEMA_PATH))).assertValid(root)
    path.write_bytes(
        etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    )
