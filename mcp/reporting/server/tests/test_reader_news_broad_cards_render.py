import json

import pytest
from broad_cards_support import cards_document, html_tree, text_of


def record_of(tree, document, index=0):
    source_id = document["publications"][index]["source_id"]
    (row,) = tree.xpath(f"//tr[td[@class='mono'][text()='{source_id}']]")
    number = row.xpath("td[1]")[0].text.strip("[]")
    (record,) = tree.xpath(f"//article[@id='source-{number}']")
    return record


@pytest.mark.asyncio
async def test_publication_record_shows_its_card_under_the_title():
    document = cards_document(publications=8, events=4)
    record = record_of(await html_tree(document), document)
    (summary,) = record.xpath(".//p[@class='card-summary']")
    assert summary.text.startswith("Краткое содержание публикации 0.")
    assert summary.getprevious().get("class") == "record-head"
    chips = record.xpath(".//ul[@class='keywords']/li")
    assert [text_of(chip) for chip in chips] == ["ключ 0", "Нефтеотдача", "ПНП"]


@pytest.mark.asyncio
async def test_card_entities_show_companies_in_bold():
    document = cards_document(publications=8, events=4)
    (entities,) = record_of(await html_tree(document), document).xpath(
        ".//p[@class='entities']"
    )
    assert [strong.text for strong in entities.xpath("strong")] == ["Роснефть"]
    assert text_of(entities) == "Роснефть · Цифровой двойник, машинное обучение"


@pytest.mark.asyncio
async def test_card_relevance_badge_and_limitations_are_shown():
    document = cards_document(publications=8, events=4)
    record = record_of(await html_tree(document), document)
    (badge,) = record.xpath(".//span[contains(@class, 'relevance')]")
    assert badge.text == "по теме"
    (limits,) = record.xpath(".//p[@class='card-limits']")
    assert text_of(limits) == "Ограничения карточки: Мало технических деталей"


@pytest.mark.asyncio
async def test_publication_without_a_card_has_no_card_block():
    document = cards_document(publications=8, events=4, carded=1)
    record = record_of(await html_tree(document), document, index=5)
    assert record.xpath(".//p[@class='card-summary']") == []
    assert record.xpath(".//span[contains(@class, 'relevance')]") == []
    assert json.loads(record.get("data-f-keyword")) == []


@pytest.mark.asyncio
async def test_keyword_and_company_facets_are_publication_scoped():
    tree = await html_tree(cards_document(publications=8, events=4))
    for key in ("keyword", "org"):
        (group,) = tree.xpath(f"//fieldset[@data-facet-group='{key}']")
        scopes = {i.get("data-scope") for i in group.xpath(".//input")}
        assert scopes == {"publication"}
    values = tree.xpath("//input[@data-facet='keyword']/@value")
    assert "нефтеотдача" in values


@pytest.mark.asyncio
async def test_publication_record_carries_its_facet_terms():
    document = cards_document(publications=8, events=4)
    record = record_of(await html_tree(document), document)
    assert json.loads(record.get("data-f-keyword")) == ["ключ 0", "нефтеотдача", "пнп"]
    assert json.loads(record.get("data-f-org")) == ["роснефть"]


@pytest.mark.asyncio
async def test_unicode_keywords_survive_the_facet_attribute():
    document = cards_document(publications=2, events=1)
    for card in document["cards"]:
        card["keywords"] = ["Ёмкость «ПНП»", "Wi‑Fi датчики", "水"]
    tree = await html_tree(document)
    records = tree.xpath("//article[@data-set='publication']")
    assert json.loads(records[0].get("data-f-keyword")) == sorted(
        ["ёмкость «пнп»", "wi‑fi датчики", "水"]
    )


@pytest.mark.asyncio
async def test_signed_quote_is_marked_and_plain_quote_is_not():
    document = cards_document(publications=8, events=4)
    tree = await html_tree(document)
    signed_record = record_of(tree, document, index=0)
    plain_record = record_of(tree, document, index=1)
    assert (
        len(signed_record.xpath(".//figure[@class='quote']//span[@class='signed']"))
        == 1
    )
    assert plain_record.xpath(".//span[@class='signed']") == []
    (event,) = tree.xpath("//article[@id='event-1']")
    assert text_of(event.xpath(".//span[@class='signed']")[0]) == "подтверждено"


@pytest.mark.asyncio
async def test_funnel_table_has_every_stage_and_a_row_per_round():
    (table,) = (await html_tree(cards_document())).xpath(
        "//table[@class='funnel-table']"
    )
    header = [text_of(th) for th in table.xpath("thead/tr/th")]
    assert header == [
        "Этап",
        "Выдача",
        "В окне",
        "Уникальные",
        "Кап",
        "Отобрано screener",
        "Сохранено",
        "Включено",
        "События",
    ]
    rows = {
        text_of(tr.xpath("th")[0]): [text_of(td) for td in tr.xpath("td")]
        for tr in table.xpath("tbody/tr")
    }
    assert rows == {
        "Раунд 1": ["300", "210", "140", "120", "—", "—", "—", "—"],
        "Раунд 2": ["60", "50", "30", "25", "—", "—", "—", "—"],
        "Итого": ["360", "260", "170", "145", "110", "60", "45", "30"],
    }


@pytest.mark.asyncio
async def test_funnel_without_rounds_has_only_the_totals_row():
    document = cards_document()
    document["discovery"].pop("rounds")
    (table,) = (await html_tree(document)).xpath("//table[@class='funnel-table']")
    assert [text_of(th) for th in table.xpath("tbody/tr/th")] == ["Итого"]


@pytest.mark.asyncio
async def test_group_outside_the_catalog_keeps_its_id_in_a_title():
    tree = await html_tree(cards_document())
    (outside,) = tree.xpath("//table[@class='groups-table']//span[@class='outside']")
    assert (outside.text, outside.get("title")) == ("вне каталога", "custom-group")


@pytest.mark.asyncio
async def test_catalog_group_is_shown_with_its_label_and_id():
    tree = await html_tree(cards_document())
    first = tree.xpath("//table[@class='groups-table']/tbody/tr[1]/td[1]")[0]
    assert text_of(first) == "Отраслевые СМИ RU ru-industry-media"


@pytest.mark.asyncio
async def test_document_label_names_a_group_outside_the_template_catalog():
    document = cards_document(catalog_labels={"custom-group": "Своя группа"})
    tree = await html_tree(document)
    second = tree.xpath("//table[@class='groups-table']/tbody/tr[2]/td[1]")[0]
    assert text_of(second) == "Своя группа custom-group"


@pytest.mark.asyncio
async def test_failed_sources_list_the_labelled_reason():
    tree = await html_tree(cards_document())
    rows = tree.xpath("//table[@class='failures-table']/tbody/tr")
    reasons = {
        text_of(tr.xpath("td[1]")[0]): text_of(tr.xpath("td[2]")[0]) for tr in rows
    }
    assert reasons["https://lost.example/provider_unavailable"] == (
        "провайдер извлечения недоступен"
    )


@pytest.mark.asyncio
async def test_card_count_tile_reports_the_statistics():
    tree = await html_tree(cards_document(publications=12, events=4))
    tiles = {
        text_of(div.xpath("dt")[0]): text_of(div.xpath("dd")[0])
        for div in tree.xpath("//dl[@class='tiles']/div")
    }
    assert tiles["Карточек публикаций"] == "12"


@pytest.mark.asyncio
async def test_timeline_point_is_a_button_without_a_nested_link():
    tree = await html_tree(cards_document())
    buttons = tree.xpath("//figure[@data-chart='timeline']//button")
    assert buttons and all(button.xpath(".//a") == [] for button in buttons)
    for button in buttons:
        links = button.getparent().xpath("./span[@class='dots']/a")
        assert links and all(a.get("href").startswith("#event-") for a in links)


@pytest.mark.asyncio
async def test_domain_group_counter_is_a_hook_the_script_updates():
    tree = await html_tree(cards_document())
    groups = tree.xpath("//details[@data-group='domain']")
    assert groups
    for group in groups:
        (counter,) = group.xpath("./summary//span[@data-domain-count]")
        records = group.xpath(".//article[@data-set='publication']")
        assert counter.text == str(len(records))
    scripts = [script.text for script in tree.xpath("//script")]
    assert len(scripts) == 2 and "data-domain-count" in scripts[1]
