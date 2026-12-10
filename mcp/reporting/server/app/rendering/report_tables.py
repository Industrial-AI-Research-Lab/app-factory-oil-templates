from .query_documents import encoded


def table(identifier, title, keys, records, citations, labels=None):
    columns = []
    for key in keys:
        values = [row[key] for row in records if row[key] is not None]
        kind = "string"
        if values and all(isinstance(v, bool) for v in values):
            kind = "boolean"
        elif values and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in values
        ):
            kind = "number"
        label = (labels or {}).get(key, key)
        columns.append({"key": key, "label": label, "type": kind, "unit": None})
    rows = []
    for record, source_ids in zip(records, citations, strict=True):
        values = {}
        for column in columns:
            value = record[column["key"]]
            if (
                column["type"] == "string"
                and value is not None
                and not isinstance(value, str)
            ):
                value = encoded(value)
            values[column["key"]] = value
        rows.append({"values": values, "source_ids": source_ids})
    return {"id": identifier, "title": title, "columns": columns, "rows": rows}
