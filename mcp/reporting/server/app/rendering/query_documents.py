import json

from .schema import require


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def row_ref(row):
    source_id, fragment_id = row.get("source_id"), row.get("fragment_id")
    if isinstance(source_id, str) and isinstance(fragment_id, str):
        return source_id, fragment_id
    return None


def validate_query_document(document, collection_sha256, field="source"):
    require(
        document["collection_sha256"] == collection_sha256,
        f"{field}.collection_sha256",
    )
    sql, parameters = document["sql"], document["parameters"]
    require(
        isinstance(sql, str) and bool(sql.strip()) and isinstance(parameters, list),
        f"{field}.sql",
    )
    columns, rows = document["columns"], document["rows"]
    require(
        isinstance(columns, list)
        and bool(columns)
        and all(isinstance(c, str) and c for c in columns),
        f"{field}.columns",
    )
    require(
        len(columns) == len(set(columns)) and isinstance(rows, list), f"{field}.rows"
    )
    require(
        all(isinstance(r, dict) and set(r) == set(columns) for r in rows),
        f"{field}.rows",
    )
    expected_refs = {ref for ref in map(row_ref, rows) if ref is not None}
    refs = document["source_refs"]
    require(
        isinstance(refs, list) and len(refs) == len(expected_refs),
        f"{field}.source_refs",
    )
    require(
        {(r["source_id"], r["fragment_id"]) for r in refs} == expected_refs,
        f"{field}.source_refs",
    )
    require(isinstance(document["truncated"], bool), f"{field}.truncated")
    return expected_refs
