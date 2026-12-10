from app.rendering.knowledge_filters import knowledge_filters


def _presentation(facets=None, nodes=(), edges=()):
    presentation = {
        "fact_graph": {"nodes": list(nodes), "edges": list(edges)} if nodes else None
    }
    if facets is not False:
        presentation["facets"] = facets
    return presentation


def _node(node_id, type_id, label):
    return {"id": node_id, "type": type_id, "type_label": label, "label": node_id}


def _observation(type_id, type_label, subject_type, subject_label):
    return {
        "type": type_id,
        "type_label": type_label,
        "subject_type": subject_type,
        "subject_type_label": subject_label,
    }


def test_no_graph_and_no_facets_give_empty_options():
    for presentation in (_presentation(), _presentation(facets=False)):
        assert knowledge_filters(presentation) == {
            "entity_types": [],
            "observation_types": [],
            "groups": [],
            "edge_entity_types": {},
        }


def test_entity_types_join_graph_nodes_and_observation_subjects_sorted_by_label():
    facets = {
        "observations": [_observation("ift", "IFT", "sample", "Образец")],
        "groups": [],
    }
    nodes = [_node("r1", "recipe", "Рецептура"), _node("c1", "component", "Компонент")]
    options = knowledge_filters(_presentation(facets, nodes))["entity_types"]
    assert options == [
        {"value": "component", "label": "Компонент"},
        {"value": "sample", "label": "Образец"},
        {"value": "recipe", "label": "Рецептура"},
    ]


def test_observation_types_are_listed_once_sorted_by_label():
    facets = {
        "observations": [
            _observation("ift", "IFT", "recipe", "Recipe"),
            _observation("ift", "IFT", "recipe", "Recipe"),
            _observation("cmc", "ККМ", "recipe", "Recipe"),
        ],
        "groups": [],
    }
    assert knowledge_filters(_presentation(facets))["observation_types"] == [
        {"value": "ift", "label": "IFT"},
        {"value": "cmc", "label": "ККМ"},
    ]


def test_group_label_names_conditions_or_their_absence():
    facets = {
        "observations": [],
        "groups": [
            {"key": "ift|t", "type_label": "IFT", "condition_labels": ["T", "S"]},
            {"key": "ift|", "type_label": "IFT", "condition_labels": []},
        ],
    }
    assert knowledge_filters(_presentation(facets))["groups"] == [
        {"value": "ift|t", "label": "IFT — T, S"},
        {"value": "ift|", "label": "IFT — условия не указаны"},
    ]


def test_edge_entity_types_hold_both_end_types_once():
    nodes = [_node("r1", "recipe", "R"), _node("r2", "recipe", "R")]
    nodes.append(_node("c1", "component", "C"))
    edges = [
        {"id": "e1", "source": "r1", "target": "c1"},
        {"id": "e2", "source": "r1", "target": "r2"},
    ]
    filters = knowledge_filters(_presentation(None, nodes, edges))
    assert filters["edge_entity_types"] == {
        "e1": ["component", "recipe"],
        "e2": ["recipe"],
    }
