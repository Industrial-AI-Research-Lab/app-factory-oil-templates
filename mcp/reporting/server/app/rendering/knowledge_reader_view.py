from collections import Counter

from .graph import graph_view
from .graph_island import graph_island, graph_legend, type_slots
from .knowledge_filters import knowledge_filters
from .knowledge_print_view import print_view
from .reader_labels import short_sha
from .reader_layout import layered
from .reader_view import NO_VALUE, counted, options

SCHEMA_PAD_X = 190
SCHEMA_PAD_Y = 70


def fitted(diagram):
    if diagram is None:
        return None
    xs = [node["x"] for node in diagram["nodes"]]
    ys = [node["y"] for node in diagram["nodes"]]
    left, top = min(xs) - SCHEMA_PAD_X, min(ys) - SCHEMA_PAD_Y
    if any(edge["source"] == edge["target"] for edge in diagram["edges"]):
        top -= SCHEMA_PAD_Y
    return {
        **diagram,
        "view_box": (
            f"{left} {top} {max(xs) - left + SCHEMA_PAD_X} "
            f"{max(ys) - top + SCHEMA_PAD_Y}"
        ),
    }


def ontology_diagram(ontology):
    if ontology is None:
        return None
    entity_ids = {item["id"] for item in ontology["entity_types"]}
    return fitted(
        graph_view(
            {
                "nodes": [
                    {
                        "id": t["id"],
                        "label": t["label"],
                        "type": "entity",
                        "source_ids": [],
                    }
                    for t in ontology["entity_types"]
                ],
                "edges": [
                    {
                        "id": r["id"],
                        "source": r["source_type"],
                        "target": r["target_type"],
                        "label": r["label"],
                        "source_ids": [],
                    }
                    for r in ontology["relation_types"]
                    if r["source_type"] in entity_ids and r["target_type"] in entity_ids
                ],
            }
        )
    )


def fact_graph_layout(graph):
    if graph is None:
        return None
    columns = {}
    for node in graph["nodes"]:
        columns.setdefault(node["type_label"], []).append(node)
    return layered(list(columns.items()), graph["edges"])


def document_labels(refs):
    filenames = {ref["source_id"]: ref.get("filename") for ref in refs}
    uses = Counter(filenames.values())
    labels = {}
    for source_id, filename in filenames.items():
        label = short_sha(source_id)
        if filename:
            label = filename if uses[filename] == 1 else f"{filename} · {label}"
        labels[source_id] = label
    return labels


def knowledge_view(presentation):
    labels = document_labels(presentation["refs"])
    refs = {ref["number"]: ref["source_id"] for ref in presentation["refs"]}
    row_documents = [
        refs.get(row["ref_number"], NO_VALUE)
        for query in presentation["queries"]
        for row in query["rows"]
    ]
    graph = presentation["fact_graph"]
    relation_types = [edge["label"] for edge in graph["edges"]] if graph else []
    return {
        "answer_documents": {
            a["number"]: sorted({refs[n] for n in a["ref_numbers"]})
            for a in presentation["answers"]
        },
        "row_documents": {
            f"{query['number']}-{row['number']}": (
                [refs[row["ref_number"]]] if row["ref_number"] else [NO_VALUE]
            )
            for query in presentation["queries"]
            for row in query["rows"]
        },
        "edge_documents": (
            {edge["id"]: [refs[edge["ref_number"]]] for edge in graph["edges"]}
            if graph
            else {}
        ),
        "document_labels": labels,
        "documents": options(set(refs.values()), labels),
        "relation_types": options(set(relation_types)),
        "charts": {
            "documents": counted(
                row_documents, sorted(set(refs.values())), labels, "Без ссылки"
            ),
            "relations": counted(relation_types, sorted(set(relation_types)), {}),
        },
        "ontology_diagram": ontology_diagram(presentation["ontology"]),
        "fact_graph": fact_graph_layout(graph),
        **facet_reader_view(presentation),
        **calculator_reader_view(presentation),
    }


def _island_row(row):
    return {
        "observation_id": row["observation_id"],
        "value": row["value"],
        "unit": row["unit"],
        "conditions": row["conditions"],
        "subject_label": row["subject_label"],
        "ref_number": row["ref_number"],
        "quote": row["quote"],
        "source_label": row["source_label"],
    }


def _island_input(item):
    return {
        "id": item["id"],
        "label": item["label"],
        "unit": item["unit"],
        "source": item["source"],
        "default": item["default"],
        "range": item["range"],
        "rows": [_island_row(row) for row in item["rows"]],
    }


# Island entries carry only what the DOM needs on the wire: no sha256
# (rendered server-side in the provenance appendix), no row locator.
def island_payload(calc):
    return {
        "calculator_id": calc["calculator_id"],
        "formula": calc["formula"],
        "inputs": [_island_input(item) for item in calc["inputs"]],
        "output": dict(calc["output"]),
        "thresholds": [
            {
                "compare": t["compare"],
                "value": t["value"],
                "label": t["label"],
            }
            for t in calc["thresholds"]
        ],
        "samples": [dict(sample) for sample in calc["samples"]],
    }


def calculator_reader_view(presentation):
    calculators = presentation.get("calculators") or []
    return {
        "calculators": calculators,
        "calculators_island": [island_payload(calc) for calc in calculators],
    }


# Only 1.4.0 presentations carry the "facets" key (None when no facet role was
# sent); 1.3.0 templates never read the graph island, legend or filters.
def facet_reader_view(presentation):
    if "facets" not in presentation:
        return {
            "graph_island": None,
            "graph_legend": [],
            "schema_slots": {},
            "filters": {},
        }
    island = graph_island(
        presentation["fact_graph"], presentation["ontology"], presentation["facets"]
    )
    return {
        "graph_island": island,
        "graph_legend": graph_legend(island),
        "schema_slots": type_slots(presentation["ontology"], ()),
        "filters": knowledge_filters(presentation),
        "printed": print_view(presentation),
    }
