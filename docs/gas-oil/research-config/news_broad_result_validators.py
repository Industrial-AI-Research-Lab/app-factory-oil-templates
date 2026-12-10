from copy import deepcopy

from news_broad_schemas import (
    MAX_EVENTS,
    MAX_SELECTED,
    explained_uncategorised,
    receipted_quotes,
)
from news_broad_validators import SNAPSHOT_IDS, relation


def v2_decisions(decisions):
    decisions["properties"]["publications"]["maxItems"] = MAX_SELECTED
    decisions["properties"]["events"]["maxItems"] = MAX_EVENTS
    explained_uncategorised(decisions)
    return receipted_quotes(decisions)


def v2_critique(critique):
    critique["properties"]["reviewed_events"]["maxItems"] = MAX_EVENTS
    critique["properties"]["date_assessments"]["maxItems"] = MAX_SELECTED
    return receipted_quotes(critique)


def research_ready(base):
    node = deepcopy(base)
    properties = node["checks"][0]["json_schema"]["properties"]
    properties["snapshot"]["properties"]["source_ids"]["maxItems"] = MAX_SELECTED
    properties["decisions"] = v2_decisions(properties["decisions"])
    publications = "web_research_result.decisions.publications"
    node["checks"].extend(
        [
            relation(publications, "field_set_equals", SNAPSHOT_IDS, field="source_id"),
            relation(
                publications,
                "field_covered_by",
                "web_research_result.decisions.events",
                field="source_ids",
                item_field="source_id",
                where={"decision": "include"},
            ),
        ]
    )
    return {**node, "max_reject_retries": 2}


def review_ready(base):
    node = deepcopy(base)
    node["checks"][0]["json_schema"] = v2_critique(node["checks"][0]["json_schema"])
    node["checks"].extend(
        [
            relation(
                "web_review.findings",
                "field_casefold_subset",
                SNAPSHOT_IDS,
                field="source_ids",
            ),
            relation(
                "web_review.findings",
                "field_in_set",
                "web_review.reviewed_events",
                field="event_ids",
                other_field="event_id",
            ),
            relation(
                "web_review.date_assessments",
                "field_in_set",
                SNAPSHOT_IDS,
                field="source_id",
            ),
        ]
    )
    return {**node, "max_reject_retries": 2}


def _final_key(key):
    prefix = "web_research_result"
    return "web_final_result" + key[len(prefix) :] if key.startswith(prefix) else key


def final_result_ready(base):
    node = deepcopy(base)
    for check in node["checks"]:
        check["key"] = _final_key(check["key"])
    properties = node["checks"][0]["json_schema"]["properties"]
    decisions = v2_decisions(properties["decisions"])
    decisions["properties"]["cards"] = {
        "type": "array",
        "maxItems": MAX_SELECTED,
        "items": {"type": "object", "required": ["source_id"]},
    }
    properties["decisions"] = decisions
    properties["critique"] = v2_critique(properties["critique"])
    return {**node, "max_reject_retries": 1}


def report_ready(base):
    node = deepcopy(base)
    schema = node["checks"][0]["json_schema"]["properties"]["template"]
    schema["properties"]["version"] = {"const": "1.3.0"}
    for check in node["checks"][1:]:
        check["other_key"] = _final_key(check["other_key"])
    return {**node, "max_reject_retries": 1}
