from copy import deepcopy

from news_broad_schemas import (
    FAILURE_CODES,
    MAX_CANDIDATES,
    MAX_REJECTED,
    MAX_SELECTED,
    RECEIPT,
    SHA,
    card_schema,
    evidence_schema,
    ids,
    lowercase,
    plan_schema,
    rejected_schema,
    string,
)

QUERIES = "news_brief.brief.query_plan.queries"
SNAPSHOT_IDS = "web_snapshot.snapshot.source_ids"


def relation(key, operator, other_key=None, **params):
    check = {"kind": "value_relation", "key": key}
    if other_key is not None:
        check["other_key"] = other_key
    return {**check, "operator": operator, **params}


def validator(node_id, retries, checks):
    return {
        "id": node_id,
        "type": "validator",
        "max_reject_retries": retries,
        "checks": checks,
    }


def schema_check(key, schema):
    return {"kind": "json_schema", "key": key, "json_schema": schema}


def brief_ready(base, catalog):
    node = deepcopy(base)
    brief = node["checks"][0]["json_schema"]["properties"]["brief"]
    brief["required"].extend(["snowball_round", "query_plan"])
    brief["properties"]["snowball_round"] = {"type": "boolean"}
    brief["properties"]["max_candidates"] = {
        "type": "integer",
        "minimum": 20,
        "maximum": MAX_CANDIDATES,
    }
    brief["properties"]["query_plan"] = plan_schema()
    for name in ("include_domains", "exclude_domains"):
        domain = brief["properties"][name]["items"]
        domain["pattern"] = lowercase(domain["pattern"])
    groups = [group["id"] for group in catalog["groups"]]
    node["checks"].extend(
        [
            relation(
                QUERIES,
                "field_casefold_subset",
                "news_brief.brief.include_domains",
                field="include_domains",
            ),
            relation(
                "news_brief.brief.query",
                "contained_in_field",
                QUERIES,
                field="text",
            ),
            relation(QUERIES, "same_item_ids", QUERIES),
            relation(
                QUERIES, "unique_pairs_casefold", fields=["text", "include_domains"]
            ),
            relation(
                QUERIES,
                "disjoint_from_field",
                "news_brief.brief.exclude_domains",
                field="include_domains",
            ),
            relation(
                QUERIES,
                "field_in_set",
                field="domain_group",
                allow_null=True,
                values=groups,
            ),
            relation(
                QUERIES,
                "min_count_by_field",
                field="domain_group",
                min=2,
                values=groups,
            ),
            relation(
                QUERIES, "first_item_equals", "news_brief.brief.query", field="text"
            ),
        ]
    )
    return {**node, "max_reject_retries": 3}


def discovery_ready():
    query = {
        "type": "object",
        "required": ["id", "failed"],
        "properties": {"failed": {"type": "null"}},
    }
    schema = {
        "type": "object",
        "required": [
            "status",
            "round",
            "request_id",
            "plan_sha256",
            "candidates",
            "stats",
            "stats_receipt",
        ],
        "properties": {
            "status": {"const": "ok"},
            "round": {"const": 1},
            "request_id": string(),
            "plan_sha256": string(SHA),
            "candidates": {
                "type": "array",
                "maxItems": MAX_CANDIDATES,
                "items": {
                    "type": "object",
                    "required": ["source_id", "url", "title", "snippet"],
                    "properties": {"source_id": string(SHA)},
                },
            },
            "stats": {
                "type": "object",
                "required": ["queries"],
                "properties": {"queries": {"type": "array", "contains": query}},
            },
            "stats_receipt": string(RECEIPT),
        },
    }
    return validator("discovery_ready", 0, [schema_check("web_discovery", schema)])


def candidates_ready(node_id):
    discovery_round = {
        "type": "object",
        "required": ["request_id", "plan_sha256", "stats", "stats_receipt"],
        "properties": {
            "request_id": string(),
            "plan_sha256": string(SHA),
            "stats": {"type": "object"},
            "stats_receipt": string(RECEIPT),
        },
    }
    discovery = deepcopy(discovery_round)
    discovery["required"].append("rounds")
    discovery["properties"]["rounds"] = {
        "type": "array",
        "minItems": 1,
        "maxItems": 2,
        "items": discovery_round,
    }
    schema = {
        "type": "object",
        "required": ["status", "discovery", "selected", "rejected", "limitations"],
        "properties": {
            "status": {"const": "ok"},
            "discovery": discovery,
            "selected": {
                "type": "array",
                "maxItems": MAX_SELECTED,
                "items": evidence_schema(),
            },
            "rejected": {
                "type": "array",
                "maxItems": MAX_REJECTED,
                "items": rejected_schema(),
            },
            "limitations": {"type": "array"},
        },
    }
    return validator(
        node_id,
        1,
        [
            schema_check("web_candidates", schema),
            relation(
                "web_candidates.selected",
                "field_unique_disjoint",
                "web_candidates.rejected",
                field="source_id",
            ),
        ],
    )


def snapshot_ready(node_id):
    failure = {
        "type": "object",
        "required": ["url", "code"],
        "properties": {
            "url": string(),
            "code": {"enum": FAILURE_CODES},
            "detail": {"type": "string"},
        },
    }
    snapshot = {
        "type": "object",
        "required": [
            "attachment_id",
            "filename",
            "sha256",
            "bundle_receipt",
            "request_id",
            "source_ids",
            "query_plan_sha256",
            "failures",
            "input_digest",
            "copied_source_ids",
            "new_source_ids",
        ],
        "properties": {
            "attachment_id": string(),
            "filename": string("\\.json(?![\\s\\S])"),
            "sha256": string(SHA),
            "bundle_receipt": string(RECEIPT),
            "request_id": string(),
            "source_ids": ids(MAX_SELECTED, min_items=1),
            "query_plan_sha256": string(SHA),
            "failures": {"type": "array", "items": failure},
            "input_digest": string(),
            "copied_source_ids": ids(MAX_SELECTED),
            "new_source_ids": ids(MAX_SELECTED),
        },
    }
    schema = {
        "type": "object",
        "required": ["status", "round", "snapshot"],
        "properties": {
            "status": {"const": "ok"},
            "round": {"enum": [1, 2]},
            "snapshot": snapshot,
            "base": {"type": "object"},
        },
    }
    return validator(
        node_id,
        0,
        [
            schema_check("web_snapshot", schema),
            relation(
                "web_snapshot.snapshot.query_plan_sha256",
                "equals",
                "web_candidates.discovery.rounds.0.plan_sha256",
            ),
        ],
    )


def cards_ready(node_id):
    card = card_schema()
    schema = {
        "$defs": card.pop("$defs"),
        "type": "array",
        "maxItems": MAX_SELECTED,
        "items": card,
    }
    return validator(
        node_id,
        1,
        [
            schema_check("source_cards", schema),
            relation(
                "source_cards", "field_set_equals", SNAPSHOT_IDS, field="source_id"
            ),
        ],
    )
