import io

import pytest
from broad_cards_support import (
    MAX_SUMMARY_CHARS,
    cards_document,
    detailed_card,
    print_tree,
    render_cards,
    text_of,
)
from pypdf import PdfReader
from reader_support import requires_weasyprint

NOTE = (
    "Показаны первые 80 из 81 публикаций и 60 из 61 событий; "
    "полный список — в HTML-версии"
)


def shown(tree):
    return (
        len(tree.xpath("//ol[@class='source-list']/li")),
        len(tree.xpath("//article[@class='event']")),
        len(tree.xpath("//article[starts-with(@id, 'appendix-event-')]")),
        len(tree.xpath("//*[starts-with(@id, 'decision-')]")),
    )


def test_print_at_the_caps_shows_everything_without_a_note():
    tree = print_tree(cards_document(publications=80, events=60))
    assert shown(tree) == (80, 60, 60, 80)
    assert tree.xpath("//p[@class='print-note']") == []


def test_print_past_the_caps_cuts_lists_and_adds_the_note():
    tree = print_tree(cards_document(publications=81, events=61))
    assert shown(tree) == (80, 60, 60, 80)
    (note,) = tree.xpath("//p[@class='print-note']")
    assert text_of(note) == NOTE


def test_print_keeps_the_first_publications_and_events_in_canonical_order():
    tree = print_tree(cards_document(publications=81, events=61))
    ids = tree.xpath("//ol[@class='source-list']/li/@id")
    assert ids == [f"source-{n}" for n in range(1, 81)]
    events = sorted(
        int(i.removeprefix("event-"))
        for i in tree.xpath("//article[@class='event']/@id")
    )
    assert events == list(range(1, 61))


def test_print_timeline_links_only_printed_events():
    tree = print_tree(cards_document(publications=81, events=61))
    hrefs = tree.xpath(
        "//h3[text()='Таймлайн событий']/following-sibling::div[1]//a/@href"
    )
    assert "#event-61" not in hrefs and "#event-60" in hrefs


def test_print_cites_link_only_printed_publications():
    document = cards_document(publications=120, events=4)
    included = [
        p["source_id"] for p in document["publications"] if p["decision"] == "include"
    ]
    document["events"][0]["source_ids"] = included[:85]
    (first,) = print_tree(document).xpath("//section[@class='findings']/ol/li[1]")
    linked = first.xpath(".//a[@class='cite']/@href")
    unlinked = first.xpath(".//span[@class='cite']/text()")
    assert linked == [f"#source-{n}" for n in range(1, 81)]
    assert unlinked == [f"[{n}]" for n in range(81, 86)]


def test_print_of_an_empty_result_has_no_note():
    tree = print_tree(cards_document(publications=0, events=0))
    assert shown(tree) == (0, 0, 0, 0)
    assert tree.xpath("//p[@class='print-note']") == []


def test_print_publication_shows_card_summary_keywords_and_entities():
    tree = print_tree(cards_document(publications=8, events=4))
    (item,) = tree.xpath("//ol[@class='source-list']/li[@id='source-1']")
    assert item.xpath("p[@class='card-summary']")[0].text.startswith(
        "Краткое содержание публикации"
    )
    assert len(item.xpath("ul[@class='keywords']/li")) == 3
    assert item.xpath("p[@class='entities']/strong")
    assert item.xpath("span[contains(@class, 'relevance')]")


def test_print_marks_signed_evidence_in_the_appendix():
    tree = print_tree(cards_document(publications=8, events=4))
    (article,) = tree.xpath("//article[@id='appendix-event-1']")
    assert text_of(article.xpath(".//span[@class='signed']")[0]) == "подтверждено"


def test_print_has_the_funnel_table():
    tree = print_tree(cards_document())
    rows = tree.xpath("//table[@class='funnel-table']/tbody/tr/th/text()")
    assert rows == ["Раунд 1", "Раунд 2", "Итого"]


def test_detailed_card_summary_is_close_to_the_dr_limit():
    summary = detailed_card("a" * 64, 159)["summary"]
    assert MAX_SUMMARY_CHARS - 20 <= len(summary) <= MAX_SUMMARY_CHARS


@requires_weasyprint
@pytest.mark.asyncio
async def test_pdf_of_160_publications_and_100_events_stays_within_80_pages():
    document = cards_document(publications=160, events=100, make_card=detailed_card)
    uploads = await render_cards(document, ("pdf",))
    pages = len(PdfReader(io.BytesIO(uploads["/report.pdf"])).pages)
    # Regression guard for the 80/60 print caps with full-length cards, not a product limit.
    assert pages <= 80
