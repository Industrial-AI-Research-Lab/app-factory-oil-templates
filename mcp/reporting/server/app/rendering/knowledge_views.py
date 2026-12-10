from app.errors import ReportError

from .schema import require

FIELD = "source.ontology"
FACT_GRAPH_COLUMNS = (
    "relation_id",
    "type_id",
    "source_node_id",
    "source_type_id",
    "target_node_id",
    "target_type_id",
    "source_id",
    "fragment_id",
)


def text(value, nullable=False):
    return (nullable and value is None) or (isinstance(value, str) and bool(value))


def items(value, keys, field, minimum=0):
    require(isinstance(value, list) and len(value) >= minimum, field)
    for item in value:
        require(isinstance(item, dict) and all(key in item for key in keys), field)
    return value


def property_views(values, field):
    return [
        {
            "id": item["id"],
            "label": item["label"],
            "value_type": item["value_type"],
            "required": item["required"] is True,
        }
        for item in items(values, ("id", "label", "value_type", "required"), field)
    ]


def ontology_view(artifact):
    document = artifact["document"]
    require(isinstance(document, dict), FIELD)
    version = document.get("schema_version")
    require(version == 1 and not isinstance(version, bool), FIELD)
    require(
        text(document.get("ontology_id"))
        and text(document.get("version"))
        and text(document.get("base_version"), nullable=True),
        FIELD,
    )
    entities = items(
        document.get("entity_types"), ("id", "label", "properties"), FIELD, 1
    )
    relations = items(
        document.get("relation_types"),
        ("id", "label", "source_type", "target_type"),
        FIELD,
    )
    observations = items(
        document.get("observation_types"),
        ("id", "label", "subject_type", "value_type", "condition_properties"),
        FIELD,
    )
    coverage = items(
        document.get("coverage"), ("question_id", "schema_element_ids"), FIELD
    )
    view = {
        "sha256": artifact["sha256"],
        "ontology_id": document["ontology_id"],
        "version": document["version"],
        "base_version": document["base_version"],
        "entity_types": [
            {
                "id": item["id"],
                "label": item["label"],
                "properties": property_views(item["properties"], FIELD),
            }
            for item in entities
        ],
        "relation_types": [
            {key: item[key] for key in ("id", "label", "source_type", "target_type")}
            for item in relations
        ],
        "observation_types": [
            {
                "id": item["id"],
                "label": item["label"],
                "subject_type": item["subject_type"],
                "value_type": item["value_type"],
                "unit_required": item.get("unit_required") is True,
                "conditions": property_views(item["condition_properties"], FIELD),
            }
            for item in observations
        ],
        "coverage": [
            {
                "question_id": item["question_id"],
                "schema_element_ids": list(item["schema_element_ids"]),
            }
            for item in coverage
        ],
    }
    view["labels"] = schema_labels(view)
    return view


def schema_labels(view):
    labels = {}
    for kind in ("entity_types", "relation_types", "observation_types"):
        for item in view[kind]:
            labels[item["id"]] = item["label"]
            for field in item.get("properties", []) + item.get("conditions", []):
                labels[field["id"]] = field["label"]
    return labels


def check_against_ontology(rows, ontology):
    entity_types = {item["id"] for item in ontology["entity_types"]}
    relation_types = {item["id"]: item for item in ontology["relation_types"]}
    for row in rows:
        declared = relation_types.get(row["type_id"])
        if (
            declared is None
            or declared["source_type"] != row["source_type_id"]
            or declared["target_type"] != row["target_type_id"]
            or row["source_type_id"] not in entity_types
            or row["target_type_id"] not in entity_types
        ):
            raise ReportError(
                "ONTOLOGY_MISMATCH",
                "validate",
                {"relation_id": str(row["relation_id"])},
            )


def fact_graph_view(artifact, ontology, ref_numbers):
    document = artifact["document"]
    require(
        all(column in document["columns"] for column in FACT_GRAPH_COLUMNS),
        "source.fact_graph.columns",
    )
    rows = document["rows"]
    for row in rows:
        require(
            all(isinstance(row[column], str) for column in FACT_GRAPH_COLUMNS),
            "source.fact_graph.rows",
        )
    if ontology is not None:
        check_against_ontology(rows, ontology)
    type_labels = {}
    if ontology is not None:
        for kind in ("entity_types", "relation_types"):
            type_labels.update({t["id"]: t["label"] for t in ontology[kind]})
    nodes = {}
    for row in rows:
        for end in ("source", "target"):
            node_id, type_id = row[f"{end}_node_id"], row[f"{end}_type_id"]
            label = row.get(f"{end}_label")
            known = nodes.setdefault(
                node_id,
                {
                    "id": node_id,
                    "type": type_id,
                    "type_label": type_labels.get(type_id, type_id),
                    "label": label if isinstance(label, str) and label else node_id,
                },
            )
            require(known["type"] == type_id, "source.fact_graph.rows")
    return {
        "sha256": artifact["sha256"],
        "nodes": list(nodes.values()),
        "edges": [
            {
                "id": row["relation_id"],
                "type": row["type_id"],
                "label": type_labels.get(row["type_id"], row["type_id"]),
                "source": row["source_node_id"],
                "target": row["target_node_id"],
                "source_label": nodes[row["source_node_id"]]["label"],
                "target_label": nodes[row["target_node_id"]]["label"],
                "ref_number": ref_numbers[(row["source_id"], row["fragment_id"])],
            }
            for row in rows
        ],
        "truncated": document["truncated"],
        "row_count": len(rows),
    }
