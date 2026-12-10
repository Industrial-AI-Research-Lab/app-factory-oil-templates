import copy

import pytest
from app.errors import ReportError
from app.rendering.news_broad_cards import with_cards
from app.rendering.news_coverage import merged_catalog_labels
from app.rendering.news_presentation import news_presentation
from app.rendering.source_reports import build_source_report
from broad_cards_support import FAILURE_CODES, cards_document
from reader_support import ENVELOPE

LABELS = {"ru-industry-media": "Отраслевые СМИ RU"}


def presentation(document, labels=LABELS):
    return with_cards(
        news_presentation(document), document, merged_catalog_labels(labels, document)
    )


def built(document):
    artifacts = [{"role": None, "sha256": "0" * 64, "document": document}]
    return build_source_report(ENVELOPE, "news", artifacts, None, "1.3.0")


def rejection(document):
    with pytest.raises(ReportError) as caught:
        built(document)
    return caught.value.code


def source(result, source_id):
    return next(item for item in result["sources"] if item["source_id"] == source_id)


def test_publication_carries_its_card_summary_keywords_and_entities():
    document = cards_document(publications=8, events=4)
    first = document["publications"][0]
    card = source(presentation(document), first["source_id"])["card"]
    assert card["summary"].startswith("Краткое содержание публикации 0.")
    assert card["keywords"] == ["ключ 0", "Нефтеотдача", "ПНП"]
    assert card["companies"] == ["Роснефть"]
    assert card["other_entities"] == ["Цифровой двойник", "машинное обучение"]
    assert card["relevance"] == "relevant"
    assert card["limitations"] == ["Мало технических деталей"]


def test_publication_without_a_card_has_none():
    document = cards_document(publications=8, events=4, carded=2)
    last = document["publications"][-1]
    assert source(presentation(document), last["source_id"])["card"] is None


def test_empty_card_list_leaves_every_publication_without_a_card():
    document = cards_document(publications=6, events=2, carded=0)
    assert document["cards"] == []
    assert all(item["card"] is None for item in presentation(document)["sources"])


def test_card_with_null_hints_is_rendered_from_its_required_fields():
    document = cards_document(publications=4, events=2)
    document["cards"][0]["category_hint"] = None
    document["cards"][0]["event_hint"] = {"present": False, "description": None}
    card = source(presentation(document), document["cards"][0]["source_id"])["card"]
    assert card["summary"] and card["keywords"]


def test_evidence_with_a_receipt_is_marked_signed_and_plain_quote_is_not():
    document = cards_document(publications=6, events=4)
    result = presentation(document)
    signed_source = source(result, document["publications"][0]["source_id"])
    plain_source = source(result, document["publications"][1]["source_id"])
    assert [item["signed"] for item in signed_source["evidence"]] == [True]
    assert [item["signed"] for item in plain_source["evidence"]] == [False]
    assert [item["signed"] for item in result["events"][0]["evidence"]] == [True]
    assert [item["signed"] for item in result["events"][1]["evidence"]] == [False]


def test_evidence_receipt_keys_do_not_reach_the_quote_view():
    document = cards_document(publications=4, events=2)
    evidence = presentation(document)["events"][0]["evidence"][0]
    assert set(evidence) == {"source_number", "quote", "preview", "truncated", "signed"}


def test_each_transport_failure_code_has_a_russian_label():
    failures = presentation(cards_document())["broad"]["failures"]
    labels = {item["code"]: item["label"] for item in failures}
    assert set(labels) == set(FAILURE_CODES)
    assert all(label != code for code, label in labels.items())
    assert labels["PROVIDER_UNAVAILABLE"] == "провайдер извлечения недоступен"


def test_unknown_failure_code_is_shown_verbatim():
    document = cards_document()
    document["source_bundle"]["failures"] = [
        {"url": "https://x.example/a", "code": "NEW_CODE"}
    ]
    failures = presentation(document)["broad"]["failures"]
    assert failures == [
        {
            "url": "https://x.example/a",
            "code": "NEW_CODE",
            "label": "NEW_CODE",
            "detail": None,
        }
    ]


def test_failure_limitation_names_the_labelled_reason():
    document = cards_document()
    document["source_bundle"]["failures"] = [
        {"url": "https://x.example/a", "code": "SOURCE_TOO_LARGE"}
    ]
    assert presentation(document)["limitations"] == [
        "Не удалось извлечь источник: https://x.example/a (превышен лимит размера снимка)"
    ]


def test_group_label_comes_from_the_template_config():
    groups = presentation(cards_document())["broad"]["groups"]
    assert groups[0]["group"] == {
        "id": "ru-industry-media",
        "label": "Отраслевые СМИ RU",
        "known": True,
    }


def test_group_absent_from_every_label_map_is_outside_the_catalog():
    groups = presentation(cards_document())["broad"]["groups"]
    assert groups[1]["group"] == {
        "id": "custom-group",
        "label": "вне каталога",
        "known": False,
    }


def test_document_catalog_labels_override_the_template_config():
    document = cards_document(
        catalog_labels={"ru-industry-media": "СМИ", "custom-group": "Своя группа"}
    )
    groups = presentation(document)["broad"]["groups"]
    assert [item["group"]["label"] for item in groups] == ["СМИ", "Своя группа"]


def test_query_rows_carry_their_group_label():
    queries = presentation(cards_document())["broad"]["queries"]
    grouped = [row for row in queries if row["group"] is not None]
    assert grouped and all(
        row["group"]["label"] == "Отраслевые СМИ RU" for row in grouped
    )
    assert any(row["group"] is None for row in queries)


def test_card_count_comes_from_the_statistics():
    document = cards_document(publications=6, events=2)
    document["statistics"]["card_count"] = 5
    assert presentation(document)["broad"]["card_count"] == 5


def test_malformed_card_list_is_rejected_as_invalid_source():
    document = cards_document(publications=4, events=2)
    document["cards"] = {"source_id": "x"}
    assert rejection(document) == "SOURCE_INVALID"


def test_build_uses_the_template_catalog_labels_for_broad_documents():
    groups = built(cards_document())["presentation"]["broad"]["groups"]
    assert groups[0]["group"]["label"] == "Отраслевые СМИ RU"


def test_presentation_of_a_document_without_cards_has_no_broad_block():
    document = cards_document()
    document.pop("cards")
    data = built(document)
    assert "broad" not in data["presentation"]
    assert all("card" not in item for item in data["presentation"]["sources"])


def test_with_cards_leaves_the_base_presentation_untouched():
    document = cards_document(publications=4, events=2)
    base = news_presentation(document)
    snapshot = copy.deepcopy(base)
    with_cards(base, document, LABELS)
    assert base == snapshot


def test_card_for_a_source_without_a_publication_is_ignored():
    document = cards_document(publications=4, events=2)
    document["cards"].append({**document["cards"][0], "source_id": "f" * 64})
    result = presentation(document)
    assert "f" * 64 not in {item["source_id"] for item in result["sources"]}
    assert sum(item["card"] is not None for item in result["sources"]) == 4


def test_card_count_falls_back_to_the_card_list_length():
    document = cards_document(publications=6, events=2, carded=3)
    document["statistics"].pop("card_count")
    assert presentation(document)["broad"]["card_count"] == 3


@pytest.mark.parametrize("labels", [["ru-industry-media"], {"ru-industry-media": ""}])
def test_malformed_document_catalog_labels_are_rejected(labels):
    document = cards_document(publications=4, events=2, catalog_labels=labels)
    assert rejection(document) == "SOURCE_INVALID"


@pytest.mark.parametrize("rounds", [{"request_id": "disc-1"}, ["disc-1"]])
def test_malformed_rounds_are_rejected(rounds):
    document = cards_document(publications=4, events=2)
    document["discovery"]["rounds"] = rounds
    assert rejection(document) == "SOURCE_INVALID"


@pytest.mark.parametrize(
    "change",
    [
        {"keywords": "нефтеотдача"},
        {"summary": None},
        {
            "entities": {
                "companies": "Роснефть",
                "products": [],
                "objects": [],
                "technologies": [],
            }
        },
    ],
)
def test_card_field_of_the_wrong_type_is_rejected(change):
    document = cards_document(publications=4, events=2)
    document["cards"][0].update(change)
    assert rejection(document) == "SOURCE_INVALID"


def test_null_document_catalog_labels_fall_back_to_the_template_config():
    groups = presentation(cards_document(catalog_labels=None))["broad"]["groups"]
    assert [item["group"]["label"] for item in groups] == [
        "Отраслевые СМИ RU",
        "вне каталога",
    ]
