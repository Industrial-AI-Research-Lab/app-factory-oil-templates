from news_broad_schemas import SHA, TEXT, string
from news_broad_validators import relation, schema_check

DATE = "^[0-9]{4}-[0-9]{2}-[0-9]{2}(?![\\s\\S])"
BRIEF_QUERY = (
    "^[^\\s\\x00-\\x1f\\x7f](?:[^\\x00-\\x1f\\x7f]*[^\\s\\x00-\\x1f\\x7f])?(?![\\s\\S])"
)
DOMAIN = "^(?=.*\\S)[^\\u0000-\\u001f\\u007f]+(?![\\s\\S])"
PROJECT_ID = "^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}(?![\\s\\S])"
JSON_FILENAME = "\\.json(?![\\s\\S])"
SNAPSHOT_FIELDS = [
    "attachment_id",
    "filename",
    "sha256",
    "bundle_receipt",
    "request_id",
    "source_ids",
]
FORMATS = ["json", "html", "csv", "pdf"]


def text(max_length=4000):
    return {"maxLength": max_length, "minLength": 1, "type": "string", "pattern": TEXT}


def sha():
    return {"pattern": SHA, "type": "string"}


def typed(kind, pattern):
    return {"type": kind, "pattern": pattern}


def choice(*values):
    return {"enum": list(values), "type": "string"}


def nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def count():
    return {"type": "integer", "minimum": 0}


def array(items, max_items=20, min_items=None, unique=False):
    schema = {"items": items, "maxItems": max_items}
    if min_items is not None:
        schema["minItems"] = min_items
    schema["type"] = "array"
    if unique:
        schema["uniqueItems"] = True
    return schema


def record(properties, required=None):
    return {
        "additionalProperties": False,
        "properties": properties,
        "required": list(properties) if required is None else required,
        "type": "object",
    }


def quoted(**properties):
    return record({**properties, "quote": text(12000)})


def event_schema():
    return record(
        {
            "event_id": text(),
            "description": text(),
            "technology": text(),
            "task": text(),
            "object": nullable(text()),
            "time": nullable(text()),
            "evidence_level": choice(
                "statement", "laboratory", "field", "operational", "not_established"
            ),
            "companies": array(
                quoted(
                    name=text(200),
                    role=choice("developer", "adopter", "partner"),
                    source_id=sha(),
                )
            ),
            "adoption": nullable(
                quoted(stage=choice("announced", "pilot", "deployed"), source_id=sha())
            ),
            "categories": array(text(200), unique=True),
            "limitations": array(text(), unique=True),
            "source_ids": array(sha(), min_items=1, unique=True),
            "evidence": array(quoted(source_id=sha()), min_items=1),
            "merge_reason": text(),
        },
        required=[
            "event_id",
            "description",
            "technology",
            "task",
            "object",
            "time",
            "evidence_level",
            "categories",
            "limitations",
            "source_ids",
            "evidence",
            "merge_reason",
        ],
    )


def decisions_schema():
    publication = record(
        {
            "source_id": sha(),
            "decision": choice("include", "exclude", "uncertain"),
            "reason": text(),
            "categories": array(text(200), unique=True),
            "evidence": array(quoted()),
            "limitations": array(text(), unique=True),
        }
    )
    return record({"publications": array(publication), "events": array(event_schema())})


def finding_fields():
    return {
        "id": text(),
        "source_ids": array(sha(), unique=True),
        "event_ids": array(text(), unique=True),
        "issue": text(),
        "action": text(),
    }


def findings_schema():
    return {"type": "array", "maxItems": 100, "items": record(finding_fields())}


def date_assessment_fields():
    return {
        "source_id": sha(),
        "assessment": choice("accepted", "rejected"),
        "reason": text(),
    }


def date_assessments_schema():
    item = {
        "type": "object",
        "required": ["source_id", "assessment", "reason"],
        "additionalProperties": False,
        "properties": {
            "source_id": typed("string", SHA),
            "assessment": choice("accepted", "rejected"),
            "reason": string(TEXT, max_length=4000),
        },
    }
    return {"type": "array", "maxItems": 20, "items": item}


def reviewed_events_schema():
    return {"type": "array", "maxItems": 20, "items": event_schema()}


def validator_node(node_id, checks):
    return {"id": node_id, "type": "validator", "checks": checks}


def obj(required, properties, **extra):
    return {"type": "object", "required": required, "properties": properties, **extra}


def brief_ready():
    domains = {
        "type": "array",
        "maxItems": 20,
        "uniqueItems": True,
        "items": string(DOMAIN, max_length=253),
    }
    fields = {
        "query": string(BRIEF_QUERY, max_length=400),
        "topic": {"enum": ["general", "news"]},
        "start_date": typed(["string", "null"], DATE),
        "end_date": typed(["string", "null"], DATE),
        "include_domains": domains,
        "exclude_domains": dict(domains, items=string(DOMAIN, max_length=253)),
        "formats": {
            "type": "array",
            "minItems": 4,
            "maxItems": 4,
            "uniqueItems": True,
            "items": {"enum": list(FORMATS)},
        },
    }
    brief = {**obj(list(fields), fields), "additionalProperties": False}
    schema = obj(
        ["status", "brief", "limitations"],
        {"status": {"const": "ok"}, "brief": brief, "limitations": {"type": "array"}},
    )
    prefix = "news_brief.brief."
    return validator_node(
        "brief_ready",
        [
            schema_check("news_brief", schema),
            relation(prefix + "start_date", "date_not_after", prefix + "end_date"),
            relation(
                prefix + "include_domains",
                "casefold_disjoint",
                prefix + "exclude_domains",
            ),
        ],
    )


def research_ready():
    snapshot = obj(
        list(SNAPSHOT_FIELDS),
        {
            "attachment_id": string(),
            "filename": typed("string", JSON_FILENAME),
            "sha256": typed("string", SHA),
            "bundle_receipt": string(),
            "request_id": string(),
            "source_ids": {
                "type": "array",
                "minItems": 0,
                "uniqueItems": True,
                "items": string(),
            },
        },
    )
    empty = {"maxItems": 0}
    schema = obj(
        ["status", "brief", "snapshot", "decisions", "limitations"],
        {
            "status": {"const": "ok"},
            "brief": {"type": "object"},
            "snapshot": snapshot,
            "decisions": decisions_schema(),
            "limitations": {"type": "array"},
        },
        allOf=[
            {
                "if": {
                    "properties": {"snapshot": {"properties": {"source_ids": empty}}}
                },
                "then": {
                    "properties": {
                        "decisions": {
                            "properties": {"publications": empty, "events": empty}
                        }
                    }
                },
            }
        ],
    )
    return validator_node(
        "research_ready",
        [
            schema_check("web_research_result", schema),
            relation("web_research_result.brief", "equals", "news_brief.brief"),
        ],
    )


def review_ready():
    properties = {
        "status": {"const": "ok"},
        "snapshot_sha256": typed("string", SHA),
        "findings": findings_schema(),
        "limitations": {"type": "array"},
        "date_assessments": date_assessments_schema(),
        "reviewed_events": reviewed_events_schema(),
    }
    return validator_node(
        "review_ready",
        [
            schema_check("web_review", obj(list(properties), properties)),
            relation(
                "web_review.snapshot_sha256",
                "equals",
                "web_research_result.snapshot.sha256",
            ),
            relation("web_review.findings", "same_item_ids", "web_review.findings"),
            relation(
                "web_review.reviewed_events",
                "equals",
                "web_research_result.decisions.events",
            ),
        ],
    )
