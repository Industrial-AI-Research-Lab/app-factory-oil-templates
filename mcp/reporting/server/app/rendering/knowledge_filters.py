NO_CONDITIONS = "условия не указаны"


def _options(labels):
    return [
        {"value": value, "label": label}
        for value, label in sorted(labels.items(), key=lambda kv: (kv[1], kv[0]))
    ]


def knowledge_filters(presentation):
    graph = presentation["fact_graph"]
    facets = presentation.get("facets")
    observations = facets["observations"] if facets else []
    groups = facets["groups"] if facets else []
    nodes = [] if graph is None else graph["nodes"]
    node_types = {n["id"]: n["type"] for n in nodes}
    entity_labels = {n["type"]: n["type_label"] for n in nodes}
    entity_labels.update(
        {o["subject_type"]: o["subject_type_label"] for o in observations}
    )
    return {
        "entity_types": _options(entity_labels),
        "observation_types": _options(
            {o["type"]: o["type_label"] for o in observations}
        ),
        "groups": [
            {
                "value": g["key"],
                "label": f"{g['type_label']} — "
                + (", ".join(g["condition_labels"]) or NO_CONDITIONS),
            }
            for g in groups
        ],
        "edge_entity_types": (
            {}
            if graph is None
            else {
                e["id"]: sorted({node_types[e["source"]], node_types[e["target"]]})
                for e in graph["edges"]
            }
        ),
    }
