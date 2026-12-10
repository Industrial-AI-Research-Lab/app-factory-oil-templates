import hashlib

from .query_documents import encoded, row_ref, validate_query_document
from .reader_labels import MISSING_REFS_TEXT, REFERENCE_COLUMN_LABELS
from .report_tables import table
from .schema import require

MISSING_REFS = (
    "часть строк не содержит source_id и fragment_id; адресная ссылка недоступна."
)


def knowledge_report(documents, collection_sha256, envelope, filenames, reader=False):
    tables, sources, limitations, seen_queries = [], {}, [], set()
    for index, document in enumerate(documents):
        expected_refs = validate_query_document(document, collection_sha256)
        sql, parameters = document["sql"], document["parameters"]
        identity = (sql, encoded(parameters))
        require(identity not in seen_queries, "source.duplicate_query")
        seen_queries.add(identity)
        columns, rows = document["columns"], document["rows"]
        ids = {}
        for source_id, fragment_id in sorted(expected_refs):
            identifier = hashlib.sha256(
                encoded([source_id, fragment_id]).encode()
            ).hexdigest()
            ids[(source_id, fragment_id)] = identifier
            sources[identifier] = {
                "id": identifier,
                "title": f"{filenames.get(source_id, source_id)} / {fragment_id}",
                "url": None,
                "source_id": source_id,
                "fragment_id": fragment_id,
            }
        citations = [[ids[row_ref(row)]] if row_ref(row) in ids else [] for row in rows]
        tables.append(
            table(
                f"query-{index + 1}",
                f"Запрос {index + 1}" if reader else sql,
                columns,
                rows,
                citations,
                REFERENCE_COLUMN_LABELS if reader else None,
            )
        )
        if document["truncated"]:
            limitations.append(
                f"Запрос {index + 1}: результат ограничен лимитом строк."
            )
        if rows and any(not refs for refs in citations):
            missing = MISSING_REFS_TEXT if reader else MISSING_REFS
            limitations.append(f"Запрос {index + 1}: {missing}")
    collection = collection_sha256 if reader else f"SHA-256 {collection_sha256}"
    return {
        "answer": f"Результаты {len(tables)} запросов к коллекции {collection}.",
        "tables": tables,
        "sources": list(sources.values()),
        "limitations": limitations,
        "metadata": {
            "question": envelope.get("metadata", {}).get(
                "question", envelope.get("title", "")
            ),
            "schema_version": "1",
            "collection_version": collection_sha256,
        },
    }
