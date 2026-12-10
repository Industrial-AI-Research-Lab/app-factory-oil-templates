import json
from collections import Counter

GRAPH_RENDER_LIMIT = 1500
NODE_OBSERVATION_LIMIT = 20
CATEGORICAL_SLOTS = 8
OTHER_SLOT = 0
OTHER_LABEL = "Прочие"


def type_slots(ontology_model, types_in_graph):
    ordered = (
        []
        if ontology_model is None
        else [t["id"] for t in ontology_model["entity_types"]]
    )
    ordered += sorted(t for t in types_in_graph if t not in ordered)
    return {
        type_id: (index + 1 if index < CATEGORICAL_SLOTS else OTHER_SLOT)
        for index, type_id in enumerate(ordered)
    }


def node_observations(facets, kept):
    listed, more = {}, {}
    for o in facets["observations"] if facets else ():
        node = o["subject_id"]
        if node not in kept:
            continue
        items = listed.setdefault(node, [])
        if len(items) == NODE_OBSERVATION_LIMIT:
            more[node] = more.get(node, 0) + 1
            continue
        items.append(
            {
                "type_label": o["type_label"],
                "value_text": o["value_text"],
                "unit": o["unit"],
                "condition_text": o["condition_text"],
                "ref": o["ref_number"],
            }
        )
    return {"observations": listed, "observations_more": more}


def graph_island(graph, ontology_model, facets=None, limit=GRAPH_RENDER_LIMIT):
    if graph is None or not graph["nodes"]:
        return {
            "nodes": [],
            "edges": [],
            "hidden_nodes": 0,
            "hidden_edges": 0,
            "slots": [],
            **node_observations(None, set()),
        }
    degree = Counter()
    for edge in graph["edges"]:
        degree[edge["source"]] += 1
        degree[edge["target"]] += 1
    ranked = sorted(graph["nodes"], key=lambda n: (-degree[n["id"]], n["id"]))
    kept = {n["id"] for n in ranked[:limit]}
    slots = type_slots(ontology_model, {n["type"] for n in graph["nodes"]})
    labels = (
        {}
        if ontology_model is None
        else {t["id"]: t["label"] for t in ontology_model["entity_types"]}
    )
    labels.update({n["type"]: n["type_label"] for n in graph["nodes"]})
    edges = [
        {
            "id": e["id"],
            "source": e["source"],
            "target": e["target"],
            "label": e["label"],
            "ref": e["ref_number"],
        }
        for e in graph["edges"]
        if e["source"] in kept and e["target"] in kept
    ]
    return {
        "nodes": [
            {
                "id": n["id"],
                "label": n["label"],
                "type": n["type"],
                "type_label": n["type_label"],
                "slot": slots[n["type"]],
                "degree": degree[n["id"]],
            }
            for n in ranked[:limit]
        ],
        "edges": edges,
        "hidden_nodes": len(graph["nodes"]) - len(kept),
        "hidden_edges": len(graph["edges"]) - len(edges),
        "slots": [
            {"type": t, "type_label": labels.get(t, t), "slot": s}
            for t, s in sorted(
                slots.items(), key=lambda kv: (kv[1] == OTHER_SLOT, kv[1])
            )
        ],
        **node_observations(facets, kept),
    }


def graph_legend(island):
    present = {n["type"] for n in island["nodes"]}
    shown = [s for s in island["slots"] if s["type"] in present]
    legend = [
        {"slot": s["slot"], "label": s["type_label"], "title": ""}
        for s in shown
        if s["slot"] != OTHER_SLOT
    ]
    folded = sorted({s["type_label"] for s in shown if s["slot"] == OTHER_SLOT})
    if folded:
        legend.append(
            {"slot": OTHER_SLOT, "label": OTHER_LABEL, "title": ", ".join(folded)}
        )
    return legend


def island_json(data):
    # Escaping every "<" rather than only "</": a "<!--<script" inside a
    # <script> element makes the parser skip the element's real closing tag.
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
