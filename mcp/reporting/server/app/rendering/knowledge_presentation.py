from app.errors import ReportError

from .knowledge_calculators import calculator_refs, calculators_presentation
from .knowledge_facets import facets_presentation
from .knowledge_views import fact_graph_view, ontology_view
from .query_documents import row_ref, validate_query_document
from .reader_labels import MISSING_REFS_TEXT

MAX_ANSWERS = 20
MAX_QUESTION_CHARS = 2000
MAX_ANSWER_CHARS = 20000
MAX_ANSWER_REFS = 200


def require(condition, field):
    if not condition:
        raise ReportError("ANSWERS_INVALID", "validate", {"field": field})


def validated_answers(answers, known_refs, query_numbers):
    if answers is None:
        return []
    require(isinstance(answers, list) and len(answers) <= MAX_ANSWERS, "answers")
    for answer in answers:
        require(isinstance(answer, dict), "answers")
        question, text = answer.get("question"), answer.get("answer")
        require(
            isinstance(question, str)
            and question.strip()
            and len(question) <= MAX_QUESTION_CHARS,
            "answers.question",
        )
        require(
            isinstance(text, str) and text.strip() and len(text) <= MAX_ANSWER_CHARS,
            "answers.answer",
        )
        refs = answer.get("source_refs")
        require(
            isinstance(refs, list) and len(refs) <= MAX_ANSWER_REFS,
            "answers.source_refs",
        )
        for ref in refs:
            require(
                isinstance(ref, dict)
                and (ref.get("source_id"), ref.get("fragment_id")) in known_refs,
                "answers.source_refs",
            )
        if "query_sha256" in answer:
            require(answer["query_sha256"] in query_numbers, "answers.query_sha256")
    return answers


def query_view(number, artifact, ref_numbers):
    document = artifact["document"]
    return {
        "number": number,
        "sha256": artifact["sha256"],
        "sql": document["sql"],
        "parameters": document["parameters"],
        "columns": list(document["columns"]),
        "rows": [
            {
                "number": index + 1,
                "values": row,
                "ref_number": ref_numbers.get(row_ref(row)),
            }
            for index, row in enumerate(document["rows"])
        ],
        "truncated": document["truncated"],
    }


def answer_view(number, answer, queries, ref_numbers, query_numbers):
    cited = {
        ref_numbers[(r["source_id"], r["fragment_id"])] for r in answer["source_refs"]
    }
    linked = query_numbers.get(answer.get("query_sha256"))
    evidence = [
        {
            "query_number": query["number"],
            "row_number": row["number"],
            "ref_number": row["ref_number"],
            "values": row["values"],
        }
        for query in queries
        if linked in (None, query["number"])
        for row in query["rows"]
        if row["ref_number"] in cited
    ]
    return {
        "number": number,
        "question": answer["question"],
        "answer": answer["answer"],
        "ref_numbers": sorted(cited),
        "query_number": linked,
        "evidence": evidence,
    }


def query_limitations(queries):
    notes = []
    for query in queries:
        if query["truncated"]:
            notes.append(
                f"Запрос {query['number']}: результат ограничен лимитом строк."
            )
        if any(row["ref_number"] is None for row in query["rows"]):
            notes.append(f"Запрос {query['number']}: {MISSING_REFS_TEXT}")
    return notes


def graph_limitations(ontology, fact_graph):
    notes = []
    if fact_graph is None:
        notes.append("Граф извлечённых фактов не передан в отчёт.")
    elif fact_graph["truncated"]:
        notes.append(
            "Граф извлечённых фактов ограничен лимитом строк запроса; "
            "показаны не все связи коллекции."
        )
    if ontology is None:
        notes.append(
            "Схема онтологии не передана в отчёт: типы показаны идентификаторами "
            "и не сверены со схемой."
        )
    return notes


def ref_view(ref, number, filenames):
    view = {"number": number, "source_id": ref[0], "fragment_id": ref[1]}
    if ref[0] in filenames:
        view["filename"] = filenames[ref[0]]
    return view


def knowledge_presentation(
    queries,
    ontology,
    fact_graph,
    answers,
    collection_sha256,
    question="",
    filenames=None,
    facets=None,
    calculators=None,
):
    documents = [item["document"] for item in queries]
    if fact_graph is not None:
        documents.append(fact_graph["document"])
    documents += [item["document"] for item in facets or () if item is not None]
    refs = set()
    for index, document in enumerate(documents):
        refs |= validate_query_document(document, collection_sha256, f"source.{index}")
    for bundle in calculators or ():
        refs |= calculator_refs(bundle["document"])
    ref_numbers = {ref: index + 1 for index, ref in enumerate(sorted(refs))}
    query_numbers = {item["sha256"]: index + 1 for index, item in enumerate(queries)}
    ontology_model = None if ontology is None else ontology_view(ontology)
    graph = (
        None
        if fact_graph is None
        else fact_graph_view(fact_graph, ontology_model, ref_numbers)
    )
    query_views = [
        query_view(index + 1, item, ref_numbers) for index, item in enumerate(queries)
    ]
    answer_views = [
        answer_view(index + 1, answer, query_views, ref_numbers, query_numbers)
        for index, answer in enumerate(validated_answers(answers, refs, query_numbers))
    ]
    presentation = {
        "kind": "knowledge",
        "question": question,
        "collection_sha256": collection_sha256,
        "ontology": ontology_model,
        "answers": answer_views,
        "queries": query_views,
        "refs": [
            ref_view(ref, number, filenames or {})
            for ref, number in ref_numbers.items()
        ],
        "fact_graph": graph,
        "counts": {
            "answers": len(answer_views),
            "queries": len(query_views),
            "rows": sum(len(query["rows"]) for query in query_views),
            "refs": len(ref_numbers),
            "nodes": 0 if graph is None else len(graph["nodes"]),
            "edges": 0 if graph is None else len(graph["edges"]),
        },
        "limitations": query_limitations(query_views)
        + graph_limitations(ontology_model, graph),
    }
    if facets is not None:
        facet_view = facets_presentation(
            *facets, ontology_model, ref_numbers, filenames or {}
        )
        presentation["facets"] = facet_view
        if facet_view is not None:
            presentation["limitations"] += facet_view["limitations"]
    if calculators is not None:
        presentation["calculators"] = calculators_presentation(
            calculators, collection_sha256, ontology_model, ref_numbers, filenames or {}
        )
    return presentation
