import json
from copy import deepcopy
from pathlib import Path

from research.broad_bindings import DEFAULT_MAX_CANDIDATES as MAX_CANDIDATES
from research.broad_rounds import MAX_SELECTED

ROOT = Path(__file__).resolve().parents[3]
CARD_SCHEMA = (
    ROOT / "mcp/domain-research/server/tests/fixtures/publication_card_schema.json"
)
SHA = "^[0-9a-f]{64}(?![\\s\\S])"
TEXT = "^(?![\\s\\S]*\\x00)\\S(?:[\\s\\S]*\\S)?(?![\\s\\S])"
RECEIPT = "^v1\\.[A-Za-z0-9_-]{43}(?![\\s\\S])"
PLAN_QUERY_ID = "^q[0-9]{2}(?![\\s\\S])"
# Round 2 adds one seed search per term, s01..s30, after the plan's q01..q24.
QUERY_ID = "^[qs][0-9]{2}(?![\\s\\S])"
MAX_MATCHED_QUERIES = 24 + 30
MAX_EVENTS = 100
# Every candidate of both discovery rounds can end up rejected.
MAX_REJECTED = 2 * MAX_CANDIDATES
FAILURE_CODES = [
    "PROVIDER_FAILED",
    "PROVIDER_TIMEOUT",
    "PROVIDER_UNAVAILABLE",
    "PROVIDER_RESPONSE_INVALID",
    "PROVIDER_RESPONSE_TOO_LARGE",
    "SOURCE_TOO_LARGE",
]


def string(pattern=None, min_length=1, max_length=None):
    schema = {"type": "string", "minLength": min_length}
    if max_length is not None:
        schema["maxLength"] = max_length
    if pattern is not None:
        schema["pattern"] = pattern
    return schema


# uniqueItems compares domains as written while discovery refuses case
# variants as duplicates; lowercase-only keeps brief_ready from passing them.
def lowercase(pattern):
    return "^(?![\\s\\S]*[A-Z])" + pattern.removeprefix("^")


def ids(max_items, min_items=0):
    return {
        "type": "array",
        "minItems": min_items,
        "maxItems": max_items,
        "uniqueItems": True,
        "items": string(SHA),
    }


def card_schema():
    return json.loads(CARD_SCHEMA.read_text(encoding="utf-8"))


def plan_schema():
    label = string(TEXT, max_length=100)
    domains = {
        "type": "array",
        "maxItems": 20,
        "uniqueItems": True,
        "items": string(lowercase(TEXT), max_length=253),
    }
    query = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "id",
            "text",
            "language",
            "topic",
            "search_depth",
            "subtopic",
            "domain_group",
            "include_domains",
        ],
        "properties": {
            "id": string(PLAN_QUERY_ID),
            "text": string(
                "^[^\\s\\x00-\\x1f\\x7f](?:[^\\x00-\\x1f\\x7f]*[^\\x00-\\x1f\\x7f])?"
                "(?![\\s\\S])",
                max_length=400,
            ),
            "language": {"enum": ["ru", "en"]},
            "topic": {"enum": ["general", "news"]},
            "search_depth": {"enum": ["basic", "advanced"]},
            "subtopic": label,
            "domain_group": {"anyOf": [label, {"type": "null"}]},
            "include_domains": domains,
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["catalog_version", "queries"],
        "properties": {
            "catalog_version": string("^[0-9]+\\.[0-9]+\\.[0-9]+(?![\\s\\S])"),
            "time_slices": {"enum": ["none", "quarter", "month"]},
            "queries": {
                "type": "array",
                "minItems": 6,
                "maxItems": 24,
                "items": query,
            },
        },
    }


def evidence_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "request_id",
            "source_id",
            "url",
            "published_date",
            "search_receipt",
            "matched_query_ids",
            "discovery_receipt",
        ],
        "properties": {
            "request_id": string(max_length=128),
            "source_id": string(SHA),
            "url": string(max_length=8192),
            "published_date": {
                "type": ["string", "null"],
                "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}(?![\\s\\S])",
            },
            "search_receipt": string(RECEIPT),
            "matched_query_ids": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_MATCHED_QUERIES,
                "uniqueItems": True,
                "items": string(QUERY_ID),
            },
            "discovery_receipt": string(RECEIPT),
        },
    }


def rejected_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["source_id", "reason"],
        "properties": {
            "source_id": string(SHA),
            "reason": string(TEXT, max_length=4000),
            "request_id": string(max_length=128),
        },
    }


def screen_answer_schema():
    return {
        "type": "object",
        "required": ["selected", "rejected"],
        "properties": {
            "selected": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["source_id"],
                    "properties": {"source_id": string(SHA)},
                },
            },
            "rejected": {"type": "array", "items": rejected_schema()},
            "limitations": {"type": "array"},
        },
    }


def _receipted(item):
    unsigned = deepcopy(item)
    unsigned["properties"].setdefault("source_id", string(SHA))
    signed = deepcopy(unsigned)
    signed["properties"].update(
        quote=string(max_length=12000),
        start={"type": "integer", "minimum": 0},
        end={"type": "integer", "minimum": 0},
        quote_receipt=string(RECEIPT),
    )
    signed["required"] = [*signed["required"], "start", "end", "quote_receipt"]
    return {"anyOf": [unsigned, signed]}


def receipted_quotes(schema):
    """Every quoted object also takes the signed form: the raw slice may keep
    edge whitespace because its receipt, not trimming, proves it verbatim."""
    if isinstance(schema, list):
        return [receipted_quotes(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    properties = schema.get("properties")
    if (
        schema.get("additionalProperties") is False
        and isinstance(properties, dict)
        and "quote" in properties
        and "quote" in schema.get("required", [])
    ):
        return _receipted(schema)
    return {key: receipted_quotes(value) for key, value in schema.items()}


def explained_uncategorised(decisions):
    """Uncategorised content must say why, as the finalizer demands."""
    limited = {"then": {"properties": {"limitations": {"minItems": 1}}}}
    publications = decisions["properties"]["publications"]["items"]
    publications["allOf"] = [
        {
            "if": {
                "required": ["decision", "categories"],
                "properties": {
                    "decision": {"const": "include"},
                    "categories": {"maxItems": 0},
                },
            },
            **limited,
        }
    ]
    events = decisions["properties"]["events"]["items"]
    events["allOf"] = [
        {
            "if": {
                "required": ["categories"],
                "properties": {"categories": {"maxItems": 0}},
            },
            **limited,
        }
    ]
