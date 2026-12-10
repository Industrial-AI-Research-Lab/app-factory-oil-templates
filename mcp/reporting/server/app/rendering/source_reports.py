from app.config import (
    CALCULATOR_ROLE,
    FACET_ROLES,
    has_calculators,
    has_facets,
    reader_variant,
)
from app.errors import ReportError

from .knowledge_presentation import knowledge_presentation
from .knowledge_tables import knowledge_report
from .news_broad_cards import with_cards
from .news_card_tables import CARD_KEYS, card_tables, carded_publications
from .news_coverage import merged_catalog_labels, template_catalog_labels
from .news_presentation import news_presentation
from .query_documents import encoded
from .reader_labels import NEWS_COLUMN_LABELS, brief_text, readable_rows
from .report_tables import table
from .schema import require

# These codes name a specific conflict; any other failure while reading the
# artifacts means an artifact itself is malformed.
SPECIFIC_ERRORS = ("ANSWERS_INVALID", "ONTOLOGY_MISMATCH")
MAX_NAMED_DOCUMENTS = 1000
MAX_SOURCE_ID_CHARS = 256
MAX_FILENAME_CHARS = 255
PUBLICATION_KEYS = [
    "source_id",
    "title",
    "decision",
    "reason",
    "categories",
    "selected_published_date",
]
EVENT_KEYS = [
    "event_id",
    "description",
    "technology",
    "task",
    "object",
    "time",
    "evidence_level",
    "categories",
    "evidence",
    "merge_reason",
    "limitations",
]
NOTE_KEYS = ["id", "event_ids", "issue", "action", "resolution", "resolution_reason"]
DISCOVERY_QUERY_LABELS = {**NEWS_COLUMN_LABELS, "id": "Запрос", "text": "Формулировка"}
DISCOVERY_QUERY_KEYS = (
    "id",
    "text",
    "language",
    "subtopic",
    "domain_group",
    "rows",
    "failed",
    "saved",
    "included",
)


def bounded_text(value, limit):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def document_filenames(sources):
    if sources is None:
        return {}
    require(
        isinstance(sources, list) and len(sources) <= MAX_NAMED_DOCUMENTS, "sources"
    )
    filenames = {}
    for item in sources:
        require(
            isinstance(item, dict)
            and bounded_text(item.get("source_id"), MAX_SOURCE_ID_CHARS)
            and bounded_text(item.get("filename"), MAX_FILENAME_CHARS)
            and item["source_id"] not in filenames,
            "sources",
        )
        filenames[item["source_id"]] = item["filename"]
    return filenames


def build_source_report(envelope, family, artifacts, collection_sha256, version=None):
    data = {
        key: envelope[key]
        for key in ("project_id", "run_id", "result_id", "result_version", "title")
        if key in envelope
    }
    variant = reader_variant(family, version)
    reader, broad = variant is not None, variant == "broad"
    filenames = (
        document_filenames(envelope.get("sources"))
        if reader and family == "knowledge"
        else {}
    )
    try:
        if family == "news":
            require(len(artifacts) == 1, "source_artifacts")
            document = artifacts[0]["document"]
            carded = broad and "cards" in document
            catalog_labels = (
                merged_catalog_labels(template_catalog_labels(version), document)
                if carded
                else None
            )
            data.update(
                news_report(
                    document,
                    reader,
                    schema_version=2 if broad else 1,
                    catalog_labels=catalog_labels,
                )
            )
            if reader:
                data["presentation"] = news_presentation(document)
            if carded:
                data["presentation"] = with_cards(
                    data["presentation"], document, catalog_labels
                )
        else:
            queries = [item for item in artifacts if item.get("role") is None]
            graph = [item for item in artifacts if item.get("role") == "fact_graph"]
            report = knowledge_report(
                [item["document"] for item in queries + graph],
                collection_sha256,
                envelope,
                filenames,
                reader,
            )
            data.update(report)
            if reader:
                roles = {a["role"]: a for a in artifacts if a.get("role")}
                calculators = [
                    item for item in artifacts if item.get("role") == CALCULATOR_ROLE
                ]
                data["presentation"] = knowledge_presentation(
                    queries,
                    roles.get("ontology"),
                    roles.get("fact_graph"),
                    envelope.get("answers"),
                    collection_sha256,
                    question=report["metadata"]["question"],
                    filenames=filenames,
                    facets=(
                        tuple(roles.get(role) for role in FACET_ROLES)
                        if has_facets(family, version)
                        else None
                    ),
                    calculators=(
                        calculators if has_calculators(family, version) else None
                    ),
                )
        return data
    except ReportError as error:
        if error.code in SPECIFIC_ERRORS:
            raise
        details = error.details if isinstance(error.details, dict) else {}
        raise ReportError("SOURCE_INVALID", "validate", details) from None
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise ReportError(
            "SOURCE_INVALID", "validate", {"error": type(error).__name__}
        ) from None


def news_report(document, reader=False, schema_version=1, catalog_labels=None):
    require(
        document["kind"] == "news-result"
        and document["schema_version"] == schema_version,
        "source.kind",
    )
    publications, events = document["publications"], document["events"]
    require(isinstance(publications, list) and isinstance(events, list), "source.news")
    sources = [
        {
            "id": item["source_id"],
            "title": item["title"],
            "url": item["url"],
            **{
                key: item[key]
                for key in (
                    "published_date",
                    "search_published_date",
                    "selected_published_date",
                    "date_basis",
                    "date_limitation",
                )
            },
        }
        for item in publications
    ]

    def news_table(
        identifier, title, keys, records, citations, labels=NEWS_COLUMN_LABELS
    ):
        if not reader:
            return table(identifier, title, keys, records, citations)
        rows = readable_rows(records, keys)
        return table(identifier, title, keys, rows, citations, labels)

    carded = catalog_labels is not None
    tables = [
        news_table(
            "publications",
            "Публикации и решения",
            PUBLICATION_KEYS + CARD_KEYS if carded else PUBLICATION_KEYS,
            carded_publications(document) if carded else publications,
            [[p["source_id"]] for p in publications],
        ),
        news_table(
            "events",
            "События",
            EVENT_KEYS,
            events,
            [e["source_ids"] for e in events],
        ),
    ]
    if schema_version == 2:
        discovery = document["discovery"]
        require(isinstance(discovery.get("per_query"), list), "source.discovery")
        tables.append(
            news_table(
                "discovery_queries",
                "Запросы плана и охват",
                DISCOVERY_QUERY_KEYS,
                discovery["per_query"],
                [[] for _ in discovery["per_query"]],
                DISCOVERY_QUERY_LABELS,
            )
        )
    notes = document["critique"]["notes"]
    if notes:
        tables.append(
            news_table(
                "review",
                "Замечания рецензента",
                NOTE_KEYS,
                notes,
                [n["source_ids"] for n in notes],
            )
        )
    if carded:
        tables.extend(card_tables(news_table, document["discovery"], catalog_labels))
    limitations = list(document["limitations"])
    for item in publications:
        limitations.extend(item["limitations"])
    for failure in document["source_bundle"]["failures"]:
        limitations.append("Не удалось извлечь источник: " + failure["url"])
    brief, stats = document["brief"], document["statistics"]
    count = sum(p["decision"] == "include" for p in publications)
    require(
        stats["publication_count"] == count and stats["event_count"] == len(events),
        "source.statistics",
    )
    return {
        "answer": f"Включено публикаций: {count}. Событий: {len(events)}.",
        "tables": tables,
        "sources": sources,
        "limitations": sorted(set(limitations)),
        "metadata": {
            "topic": brief["query"],
            "period": f"{brief['start_date'] or 'Без начала'} — {brief['end_date'] or 'Без окончания'}",
            "conditions": brief_text(brief) if reader else encoded(brief),
            "publication_count": count,
            "event_count": len(events),
            "categories": sorted(stats["categories"]),
        },
    }
