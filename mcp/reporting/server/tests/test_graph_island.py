import json

from app.rendering.graph_island import (
    GRAPH_RENDER_LIMIT,
    NODE_OBSERVATION_LIMIT,
    graph_island,
    graph_legend,
    island_json,
)


def _graph(node_count, edges_per_node=1):
    nodes = [
        {
            "id": f"n{i}",
            "type": "recipe" if i % 2 else "component",
            "type_label": "T",
            "label": f"Node {i}",
        }
        for i in range(node_count)
    ]
    edges = [
        {
            "id": f"e{i}",
            "type": "contains_component",
            "label": "содержит",
            "source": f"n{i}",
            "target": f"n{(i + 1) % node_count}",
            "source_label": "",
            "target_label": "",
            "ref_number": 1,
        }
        for i in range(node_count * edges_per_node)
    ]
    return {"nodes": nodes, "edges": edges, "truncated": False, "row_count": len(edges)}


def _ontology(types):
    return {
        "entity_types": [
            {"id": t, "label": t.title(), "properties": []} for t in types
        ],
        "labels": {},
    }


def test_slots_follow_ontology_order_and_fold_past_eight():
    island = graph_island(
        _graph(4), _ontology([f"t{i}" for i in range(10)] + ["recipe", "component"])
    )
    slots = {s["type"]: s["slot"] for s in island["slots"]}
    assert (
        slots["t0"] == 1
        and slots["t7"] == 8
        and slots["t8"] == 0
        and slots["recipe"] == 0
    )


def test_graph_render_limit_hides_lowest_degree_nodes():
    graph = _graph(GRAPH_RENDER_LIMIT + 1)
    graph["edges"].append(
        {
            "id": "hub1",
            "type": "x",
            "label": "x",
            "source": "n0",
            "target": "n2",
            "source_label": "",
            "target_label": "",
            "ref_number": 1,
        }
    )
    island = graph_island(graph, None)
    assert len(island["nodes"]) == GRAPH_RENDER_LIMIT
    assert island["hidden_nodes"] == 1
    kept = {n["id"] for n in island["nodes"]}
    assert "n0" in kept and "n2" in kept
    assert all(e["source"] in kept and e["target"] in kept for e in island["edges"])
    assert island["hidden_edges"] == len(graph["edges"]) - len(island["edges"])


def test_island_json_never_closes_a_script_tag():
    data = {"nodes": [{"label": "</script><b>x"}]}
    text = island_json(data)
    assert "</script" not in text and json.loads(text) == data


def test_island_json_never_opens_a_comment_that_swallows_the_closing_tag():
    data = {"nodes": [{"label": "<!--<script> компонент"}]}
    text = island_json(data)
    assert "<" not in text and json.loads(text) == data


def test_empty_graph_gives_empty_island():
    island = graph_island(None, None)
    assert island == {
        "nodes": [],
        "edges": [],
        "hidden_nodes": 0,
        "hidden_edges": 0,
        "slots": [],
        "observations": {},
        "observations_more": {},
    }


def test_slot_labels_come_from_ontology_when_type_absent_from_graph():
    island = graph_island(_graph(2), _ontology(["recipe", "component", "sample"]))
    labels = {s["type"]: s["type_label"] for s in island["slots"]}
    assert labels == {"recipe": "T", "component": "T", "sample": "Sample"}


def _facets(subjects):
    return {
        "observations": [
            {
                "number": number,
                "subject_id": subject,
                "type_label": "IFT",
                "value_text": str(number),
                "unit": "mN/m",
                "condition_text": "Температура = 25",
                "ref_number": number,
                "source_id": "source-a",
            }
            for number, subject in enumerate(subjects, 1)
        ]
    }


def test_island_lists_node_observations_capped_at_twenty():
    island = graph_island(_graph(4), None, _facets(["n0"] * 25 + ["n1"]))
    assert len(island["observations"]["n0"]) == NODE_OBSERVATION_LIMIT == 20
    assert island["observations_more"] == {"n0": 5}
    assert island["observations"]["n1"] == [
        {
            "type_label": "IFT",
            "value_text": "26",
            "unit": "mN/m",
            "condition_text": "Температура = 25",
            "ref": 26,
        }
    ]
    assert "n2" not in island["observations"]


def test_island_observations_skip_nodes_outside_the_rendered_graph():
    island = graph_island(_graph(4), None, _facets(["n3", "ghost", "n0"]), limit=3)
    assert "n3" not in {n["id"] for n in island["nodes"]}
    assert set(island["observations"]) == {"n0"}


def test_island_without_facets_has_no_observations():
    island = graph_island(_graph(2), None, None)
    assert island["observations"] == {} and island["observations_more"] == {}


def _typed_graph(node_count):
    graph = _graph(node_count)
    for node in graph["nodes"]:
        node["type_label"] = node["type"].title()
    return graph


def test_legend_lists_only_types_present_in_the_graph():
    island = graph_island(_typed_graph(4), _ontology(["recipe", "sample", "component"]))
    assert graph_legend(island) == [
        {"slot": 1, "label": "Recipe", "title": ""},
        {"slot": 3, "label": "Component", "title": ""},
    ]


def test_legend_folds_every_other_slot_type_into_one_entry():
    types = [f"t{i}" for i in range(8)] + ["recipe", "component"]
    island = graph_island(_typed_graph(4), _ontology(types))
    assert graph_legend(island) == [
        {"slot": 0, "label": "Прочие", "title": "Component, Recipe"}
    ]


def test_legend_of_an_empty_graph_is_empty():
    assert graph_legend(graph_island(None, None)) == []
