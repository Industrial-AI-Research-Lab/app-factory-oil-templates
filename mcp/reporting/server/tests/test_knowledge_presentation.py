import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.errors import ReportError
from app.rendering.knowledge_presentation import knowledge_presentation

FIXTURES = Path(__file__).parent / "fixtures" / "knowledge-reader"
COLLECTION = "8c52e29ca936d4410469eae32ce713446712501842f964fddbad0dd1d3e99cd5"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def artifact(document):
    payload = json.dumps(document, sort_keys=True).encode()
    return {"sha256": hashlib.sha256(payload).hexdigest(), "document": document}


def inputs(**changes):
    values = {
        "queries": [artifact(load("query-1.json")), artifact(load("query-2.json"))],
        "ontology": artifact(load("ontology.json")),
        "fact_graph": artifact(load("fact-graph.json")),
        "answers": load("answers.json"),
        "collection_sha256": COLLECTION,
    }
    values.update(changes)
    return values


def present(**changes):
    return knowledge_presentation(**inputs(**changes))


def failure_code(**changes):
    with pytest.raises(ReportError) as error:
        present(**changes)
    return error.value.code


def test_answers_keep_saved_text_and_cite_numbered_fragments():
    answer = present()["answers"][0]

    assert answer["question"] == "Which recipes and components exist?"
    assert answer["answer"].startswith("The synthetic diagnostic samples contain")
    assert answer["ref_numbers"] == [1, 2]


def test_answer_linked_to_a_query_draws_evidence_rows_only_from_it():
    values = inputs()
    values["answers"][1]["query_sha256"] = values["queries"][1]["sha256"]

    answer = knowledge_presentation(**values)["answers"][1]

    assert {row["query_number"] for row in answer["evidence"]} == {2}
    assert answer["evidence"][0]["values"]["value_json"] == "12.4"


def test_unlinked_answer_draws_evidence_rows_from_every_query():
    answer = present()["answers"][0]

    assert {row["query_number"] for row in answer["evidence"]} == {1, 2}


def test_answer_citing_an_unknown_fragment_is_rejected():
    answers = load("answers.json")
    answers[0]["source_refs"].append({"source_id": "source-z", "fragment_id": "f"})

    assert failure_code(answers=answers) == "ANSWERS_INVALID"


def test_answer_linked_to_an_unknown_query_is_rejected():
    answers = load("answers.json")
    answers[0]["query_sha256"] = "0" * 64

    assert failure_code(answers=answers) == "ANSWERS_INVALID"


@pytest.mark.parametrize(
    "answers",
    [
        [{"question": "", "answer": "a", "source_refs": []}],
        [{"question": "q", "answer": 3, "source_refs": []}],
        [{"question": "q", "answer": "a", "source_refs": "source-a"}],
        [{"question": "q", "answer": "a"}],
        {"question": "q"},
    ],
)
def test_malformed_answers_are_rejected(answers):
    assert failure_code(answers=answers) == "ANSWERS_INVALID"


def test_more_than_twenty_answers_are_rejected():
    answers = [load("answers.json")[0]] * 21

    assert failure_code(answers=answers) == "ANSWERS_INVALID"


def test_missing_answers_render_as_an_empty_list():
    assert present(answers=None)["answers"] == []


def test_ontology_types_stay_separate_from_extracted_facts():
    presentation = present()

    assert [t["id"] for t in presentation["ontology"]["entity_types"]] == [
        "component",
        "recipe",
    ]
    assert presentation["ontology"]["relation_types"][0]["label"] == (
        "Contains component"
    )
    assert {node["id"] for node in presentation["fact_graph"]["nodes"]} == {
        "recipe:a",
        "recipe:b",
        "component:a",
        "component:b",
    }


def test_fact_graph_edges_use_ontology_labels_and_cite_fragments():
    edge = present()["fact_graph"]["edges"][0]

    assert edge["label"] == "Contains component"
    assert (edge["source"], edge["target"]) == ("recipe:a", "component:a")
    assert edge["ref_number"] == 1


@pytest.mark.parametrize(
    ("column", "value"),
    [("type_id", "unknown_relation"), ("source_type_id", "component")],
)
def test_fact_graph_outside_the_ontology_is_rejected(column, value):
    graph = load("fact-graph.json")
    graph["rows"][0][column] = value

    assert failure_code(fact_graph=artifact(graph)) == "ONTOLOGY_MISMATCH"


def test_fact_graph_without_required_columns_is_rejected():
    graph = load("fact-graph.json")
    graph["columns"].remove("target_type_id")
    for row in graph["rows"]:
        row.pop("target_type_id")

    assert failure_code(fact_graph=artifact(graph)) == "INVALID_INPUT"


def test_fact_graph_from_another_collection_is_rejected():
    graph = load("fact-graph.json")
    graph["collection_sha256"] = "f" * 64

    assert failure_code(fact_graph=artifact(graph)) == "INVALID_INPUT"


def test_fact_graph_without_ontology_keeps_type_ids_and_says_so():
    presentation = present(ontology=None)

    assert presentation["ontology"] is None
    assert presentation["fact_graph"]["edges"][0]["label"] == "contains_component"
    assert any("онтолог" in item for item in presentation["limitations"])


def test_truncated_fact_graph_is_reported_as_a_limitation():
    graph = load("fact-graph.json")
    graph["truncated"] = True

    presentation = present(fact_graph=artifact(graph))

    assert presentation["fact_graph"]["truncated"] is True
    assert any("граф" in item.casefold() for item in presentation["limitations"])


def test_optional_label_columns_name_fact_nodes():
    graph = load("fact-graph.json")
    graph["columns"] += ["source_label", "target_label"]
    for row in graph["rows"]:
        row["source_label"], row["target_label"] = "Образец", "Компонент"

    nodes = present(fact_graph=artifact(graph))["fact_graph"]["nodes"]

    assert {node["label"] for node in nodes} == {"Образец", "Компонент"}


@pytest.mark.parametrize("field", ["schema_version", "entity_types", "ontology_id"])
def test_invalid_ontology_document_is_rejected(field):
    ontology = load("ontology.json")
    ontology[field] = None

    assert failure_code(ontology=artifact(ontology)) == "INVALID_INPUT"


def test_queries_keep_sql_and_typed_values():
    query = copy.deepcopy(load("query-2.json"))
    query["rows"][0]["value_json"] = 12.4

    presentation = present(queries=[artifact(query)], answers=None)

    assert presentation["queries"][0]["sql"].startswith("WITH")
    assert presentation["queries"][0]["rows"][0]["values"]["value_json"] == 12.4
    assert presentation["queries"][0]["rows"][0]["ref_number"] == 1


def test_no_fact_graph_is_reported_as_missing():
    presentation = present(fact_graph=None)

    assert presentation["fact_graph"] is None


def test_rows_without_fragment_links_are_explained_in_plain_words():
    query = {
        "collection_sha256": COLLECTION,
        "sql": "SELECT name FROM nodes",
        "parameters": [],
        "columns": ["Название"],
        "rows": [{"Название": "метанол"}],
        "source_refs": [],
        "truncated": False,
    }

    limitations = present(queries=[artifact(query)], answers=None)["limitations"]

    assert "Запрос 1: часть строк не ссылается на источник и фрагмент" in " ".join(
        limitations
    )
    assert "source_id" not in " ".join(limitations)
