import json
import math

from app.errors import ReportError

from .query_documents import row_ref

OBSERVATION_COLUMNS = (
    "observation_id",
    "observation_type_id",
    "subject_node_id",
    "subject_type_id",
    "subject_label",
    "value_json",
    "unit",
    "conditions_json",
    "source_id",
    "fragment_id",
)
COVERAGE_COLUMNS = ("source_id", "filename", "nodes", "relations", "observations")
COVERAGE_COUNTS = ("nodes", "relations", "observations")
SCHEMA_COUNT_COLUMNS = ("kind", "type_id", "count")
KINDS = {
    "entity": "entity_types",
    "relation": "relation_types",
    "observation": "observation_types",
}
SCALARS = (str, int, float, bool, type(None))


def require(condition, field):
    if not condition:
        raise ReportError("SOURCE_INVALID", "validate", {"field": field})


def mismatch(field, value):
    raise ReportError("ONTOLOGY_MISMATCH", "validate", {field: str(value)})


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def text(value):
    return isinstance(value, str) and bool(value)


def optional_text(value):
    return value is None or isinstance(value, str)


def count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def facet_rows(artifact, expected, field):
    document = artifact["document"]
    require(all(column in document["columns"] for column in expected), field)
    return document["rows"]


def _finite_float(literal):
    value = float(literal)
    if not math.isfinite(value):
        raise ValueError(literal)
    return value


def _reject_constant(literal):
    raise ValueError(literal)


def decoded(value, field):
    require(isinstance(value, str), field)
    try:
        return json.loads(
            value, parse_float=_finite_float, parse_constant=_reject_constant
        )
    except ValueError:
        require(False, field)


def display(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def is_string_list(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def condition_display(value):
    if is_string_list(value) and value:
        return ", ".join(value)
    return display(value)


def condition_text(conditions, labels):
    return "; ".join(
        f"{labels.get(key, key)} = {condition_display(value)}"
        for key, value in sorted(conditions.items())
        if value is not None
    )


def _checked_conditions(row, declared, ontology_model):
    conditions = decoded(row["conditions_json"], "source.observations.conditions_json")
    require(
        isinstance(conditions, dict)
        and all(
            isinstance(v, SCALARS) or is_string_list(v) for v in conditions.values()
        ),
        "source.observations.conditions_json",
    )
    if ontology_model is None:
        return conditions
    if declared is None or declared["subject_type"] != row["subject_type_id"]:
        mismatch("observation_id", row["observation_id"])
    if not set(conditions) <= {c["id"] for c in declared["conditions"]}:
        mismatch("observation_id", row["observation_id"])
    return conditions


def observation_views(artifact, ontology_model, ref_numbers):
    rows = facet_rows(artifact, OBSERVATION_COLUMNS, "source.observations.columns")
    types, labels = {}, {}
    if ontology_model is not None:
        types = {item["id"]: item for item in ontology_model["observation_types"]}
        labels = ontology_model["labels"]
    views = []
    for number, row in enumerate(rows, 1):
        require(
            all(
                text(row[key])
                for key in (
                    "observation_id",
                    "observation_type_id",
                    "subject_node_id",
                    "subject_type_id",
                )
            )
            and optional_text(row["subject_label"])
            and optional_text(row["unit"]),
            "source.observations.rows",
        )
        declared = types.get(row["observation_type_id"])
        conditions = _checked_conditions(row, declared, ontology_model)
        value = decoded(row["value_json"], "source.observations.value_json")
        present = sorted(k for k, v in conditions.items() if v is not None)
        missing = []
        if declared is not None:
            missing = [
                c["label"]
                for c in declared["conditions"]
                if c["required"] and conditions.get(c["id"]) is None
            ]
        type_id = row["observation_type_id"]
        views.append(
            {
                "number": number,
                "id": row["observation_id"],
                "type": type_id,
                "type_label": labels.get(type_id, type_id),
                "subject_id": row["subject_node_id"],
                "subject_label": row["subject_label"] or row["subject_node_id"],
                "subject_type": row["subject_type_id"],
                "subject_type_label": labels.get(
                    row["subject_type_id"], row["subject_type_id"]
                ),
                "value": value,
                "value_text": display(value),
                "numeric": is_number(value),
                "unit": row["unit"],
                "conditions": conditions,
                "condition_text": condition_text(conditions, labels),
                "group": f"{type_id}|{','.join(present)}",
                "missing_required": missing,
                "ref_number": ref_numbers.get(row_ref(row)),
                "source_id": row["source_id"],
            }
        )
    return views


def coverage_views(artifact, filenames):
    rows = facet_rows(artifact, COVERAGE_COLUMNS, "source.coverage.columns")
    views = []
    for row in rows:
        counts = {key: row[key] for key in COVERAGE_COUNTS}
        require(
            text(row["source_id"])
            and optional_text(row["filename"])
            and all(count(v) for v in counts.values()),
            "source.coverage.rows",
        )
        label = filenames.get(row["source_id"]) or row["filename"] or row["source_id"]
        views.append(
            {
                "source_id": row["source_id"],
                "label": label,
                **counts,
                "total": sum(counts.values()),
            }
        )
    require(len({v["source_id"] for v in views}) == len(views), "source.coverage.rows")
    return sorted(views, key=lambda c: (-c["total"], c["label"]))


def schema_count_views(artifact, ontology_model):
    rows = facet_rows(artifact, SCHEMA_COUNT_COLUMNS, "source.schema_counts.columns")
    counts = {kind: {} for kind in KINDS}
    for row in rows:
        kind, type_id = row["kind"], row["type_id"]
        require(
            kind in KINDS
            and text(type_id)
            and count(row["count"])
            and type_id not in counts[kind],
            "source.schema_counts.rows",
        )
        if ontology_model is not None:
            if type_id not in {item["id"] for item in ontology_model[KINDS[kind]]}:
                mismatch("type_id", type_id)
        counts[kind][type_id] = row["count"]
    return counts
