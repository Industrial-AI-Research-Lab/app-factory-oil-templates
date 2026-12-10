import pytest
from app.rendering.news_broad_cards import with_cards
from app.rendering.news_broad_view import news_broad_view
from app.rendering.news_card_view import MAX_TERM_OPTIONS
from app.rendering.news_presentation import news_presentation
from broad_cards_support import cards_document


def view(document):
    return news_broad_view(with_cards(news_presentation(document), document, {}))


def test_keyword_facet_merges_case_variants_and_counts_publications():
    document = cards_document(publications=6, events=2)
    document["cards"][1]["keywords"][1] = "НЕФТЕОТДАЧА"
    options = {o["value"]: o for o in view(document)["card_facets"]["keyword"]}
    assert options["нефтеотдача"]["label"] == "Нефтеотдача (6)"


def test_publication_terms_are_casefolded_facet_values():
    document = cards_document(publications=4, events=2)
    presentation = with_cards(news_presentation(document), document, {})
    number = next(
        s["number"]
        for s in presentation["sources"]
        if s["source_id"] == document["publications"][0]["source_id"]
    )
    assert news_broad_view(presentation)["card_terms"][number] == {
        "keyword": ["ключ 0", "нефтеотдача", "пнп"],
        "org": ["роснефть"],
    }


def test_publication_without_a_card_has_no_terms():
    document = cards_document(publications=4, events=2, carded=1)
    terms = view(document)["card_terms"]
    assert sorted(len(value["keyword"]) for value in terms.values()) == [0, 0, 0, 3]


def test_company_facet_lists_card_companies():
    options = view(cards_document(publications=10, events=2))["card_facets"]["org"]
    assert {o["value"] for o in options} == {
        "роснефть",
        "газпром нефть",
        "цифра",
        "татнефть",
        "schlumberger",
    }


def test_term_facet_keeps_the_most_frequent_terms():
    document = cards_document(publications=40, events=2)
    for index, card in enumerate(document["cards"]):
        card["keywords"] = [f"термин {index}", "общий", "ПНП"]
    options = view(document)["card_facets"]["keyword"]
    assert len(options) == MAX_TERM_OPTIONS
    assert [o["value"] for o in options[:2]] == ["общий", "пнп"]


def test_ten_keywords_and_ten_entities_per_card_are_all_kept():
    document = cards_document(publications=2, events=1)
    document["cards"][0]["keywords"] = [f"слово {n}" for n in range(10)]
    document["cards"][0]["entities"]["companies"] = [f"Компания {n}" for n in range(10)]
    terms = view(document)["card_terms"]
    assert max(len(value["keyword"]) for value in terms.values()) == 10
    assert max(len(value["org"]) for value in terms.values()) == 10


@pytest.mark.parametrize(
    ("publications", "events", "shown", "note"),
    [
        (0, 0, (0, 0), None),
        (80, 60, (80, 60), None),
        (
            81,
            61,
            (80, 60),
            "Показаны первые 80 из 81 публикаций и 60 из 61 событий; "
            "полный список — в HTML-версии",
        ),
        (
            81,
            10,
            (80, 10),
            "Показаны первые 80 из 81 публикаций и 10 из 10 событий; "
            "полный список — в HTML-версии",
        ),
    ],
)
def test_print_caps_publications_and_events_with_a_note_only_when_cut(
    publications, events, shown, note
):
    document = cards_document(publications=publications, events=events)
    caps = view(document)["print"]
    assert (caps["publications"], caps["events"], caps["note"]) == (*shown, note)


def test_print_technology_groups_keep_only_shown_events():
    caps = view(cards_document(publications=90, events=70))["print"]
    numbers = [e["number"] for g in caps["technology_groups"] for e in g["events"]]
    assert sorted(numbers) == list(range(1, 61))
    assert all(group["events"] for group in caps["technology_groups"])


def test_view_of_a_document_without_cards_has_no_card_keys():
    document = cards_document()
    document.pop("cards")
    result = news_broad_view(news_presentation(document))
    assert not {"card_facets", "card_terms", "print"} & set(result)
