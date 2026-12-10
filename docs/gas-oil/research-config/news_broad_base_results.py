from news_broad_base_checks import (
    DATE,
    FORMATS,
    JSON_FILENAME,
    PROJECT_ID,
    SNAPSHOT_FIELDS,
    count,
    date_assessment_fields,
    decisions_schema,
    event_schema,
    choice,
    finding_fields,
    findings_schema,
    array,
    record,
    obj,
    text,
    typed,
    validator_node,
)
from news_broad_schemas import SHA, string
from news_broad_validators import relation, schema_check

RESULT = "web_research_result."
RENDER_DESCRIPTION = (
    "Получи GET web_final_result.final_result через attachment_presign_get и передай "
    "source_artifacts=[{url,expected_sha256:final_result.sha256}] в render_report "
    "вместе с report_data envelope. Используй news 1.3.0 и brief.formats, отдельный "
    "PUT для каждого файла и manifest. Сохрани точные source_artifacts renderer; не "
    "копируй факты через LLM. report_data.result_version — непустая JSON-строка. "
    "Факты renderer читает только из сохранённых source_artifacts; результат "
    "source_artifacts передай ссылкой на полный массив renderer. Технические значения "
    "в аргументах инструментов и итоговом JSON выбирай через выданные backend ссылки "
    '{"$value_ref":"<id>"}; backend подставляет исходные значения до проверки схемы и '
    "сохранения. Не реконструируй URL, SHA-256, receipt или сохранённые объекты. GET "
    "служит для чтения, PUT — только для загрузки; URL передаются ссылками в "
    "инструмент, а не в текст для пользователя."
)


def _critique():
    notes = record(
        {
            **finding_fields(),
            "resolution": choice("resolved", "unresolved"),
            "resolution_reason": text(),
        }
    )
    return record(
        {
            "reviewed_events": array(event_schema()),
            "date_assessments": array(record(date_assessment_fields())),
            "correction_cycle": {"maximum": 1, "minimum": 0, "type": "integer"},
            "notes": array(notes, max_items=100),
        },
        required=["correction_cycle", "notes", "date_assessments", "reviewed_events"],
    )


def _final_result():
    fields = {
        "attachment_id": string(),
        "filename": typed("string", JSON_FILENAME),
        "sha256": typed("string", SHA),
        "publication_count": count(),
        "event_count": count(),
        "request_id": string(),
    }
    return obj(list(fields), fields)


def _report_source():
    date = typed(["string", "null"], DATE)
    return obj(
        [
            "id",
            "title",
            "url",
            "published_date",
            "search_published_date",
            "selected_published_date",
            "date_basis",
            "date_limitation",
        ],
        {
            "id": string(),
            "title": string(),
            "url": {"type": ["string", "null"]},
            "date_basis": {"enum": ["extract", "search", None]},
            "date_limitation": {"type": ["string", "null"]},
            "published_date": date,
            "search_published_date": dict(date),
            "selected_published_date": dict(date),
        },
    )


def _report_data():
    metadata = {
        "topic": string(),
        "period": string(),
        "conditions": string(),
        "publication_count": count(),
        "event_count": count(),
        "categories": {"type": "array"},
    }
    return obj(
        ["project_id", "run_id", "result_id", "result_version", "title"],
        {
            "project_id": string(PROJECT_ID),
            "run_id": string(PROJECT_ID),
            "result_id": string(),
            "result_version": string(),
            "title": string(),
            "answer": {"type": "string"},
            "tables": {"type": "array"},
            "sources": {"type": "array", "items": _report_source()},
            "limitations": {"type": "array"},
            "metadata": obj(list(metadata), metadata),
        },
    )


def final_result_ready():
    properties = {
        "status": {"const": "ok"},
        "brief": {"type": "object"},
        "snapshot": {"type": "object", "required": list(SNAPSHOT_FIELDS)},
        "decisions": decisions_schema(),
        "reviewer_findings": findings_schema(),
        "critique": _critique(),
        "final_result": _final_result(),
        "report_data": _report_data(),
        "limitations": {"type": "array"},
    }
    return validator_node(
        "final_result_ready",
        [
            schema_check("web_research_result", obj(list(properties), properties)),
            relation(RESULT + "brief", "equals", "news_brief.brief"),
            relation(
                RESULT + "snapshot.sha256", "equals", "web_review.snapshot_sha256"
            ),
            relation(RESULT + "reviewer_findings", "equals", "web_review.findings"),
            relation(
                RESULT + "critique.notes",
                "same_item_ids",
                "web_review.findings",
                fields=["source_ids", "event_ids", "issue", "action"],
            ),
            relation(
                RESULT + "critique.date_assessments",
                "equals",
                "web_review.date_assessments",
            ),
            relation(
                RESULT + "critique.reviewed_events",
                "equals",
                "web_review.reviewed_events",
            ),
        ],
    )


def report_ready():
    ready = {
        name: {
            "type": "object",
            "required": ["status"],
            "properties": {"status": {"const": "ready"}},
        }
        for name in FORMATS
    }
    formats = {
        "type": "object",
        "required": list(FORMATS),
        "minProperties": 4,
        "maxProperties": 4,
        "properties": ready,
        "additionalProperties": False,
    }
    sha = typed("string", SHA)
    schema = obj(
        [
            "status",
            "template",
            "manifest_attachment_id",
            "formats",
            "result_sha256",
            "source_artifacts",
        ],
        {
            "status": {"const": "ok"},
            "template": obj(
                ["id", "version"],
                {"id": {"const": "news"}, "version": {"const": "1.2.0"}},
            ),
            "manifest_attachment_id": {"type": "string", "minLength": 1},
            "formats": formats,
            "result_sha256": sha,
            "source_artifacts": {
                "type": "array",
                "minItems": 1,
                "maxItems": 1,
                "items": obj(["sha256"], {"sha256": dict(sha)}),
            },
        },
    )
    return validator_node(
        "report_ready",
        [
            schema_check("report_result", schema),
            relation(
                "report_result.source_artifacts.0.sha256",
                "equals",
                RESULT + "final_result.sha256",
            ),
        ],
    )


def publish_report():
    return {
        "id": "publish_report",
        "type": "deploy",
        "label": "Публикация HTML-отчёта",
        "phase_label": "deployment",
        "html_from": "report_result.formats.html.attachment_id",
    }
