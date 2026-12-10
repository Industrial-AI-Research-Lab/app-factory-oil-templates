import csv
import io
import json

import pytest
from broad_cards_support import cards_document, render_cards
from reader_support import render_sources

OLD_PUBLICATION_HEADERS = [
    "Источник",
    "Заголовок",
    "Решение",
    "Причина",
    "Категории",
    "Дата публикации",
]


async def csv_tables(document):
    uploads = await render_cards(document, ("csv",))
    records = list(
        csv.reader(io.StringIO(uploads["/report.csv"].decode("utf-8-sig"), newline=""))
    )
    tables, current = {}, None
    for record in records:
        if len(record) == 1 and record[0] in TITLES:
            current = tables.setdefault(record[0], [])
        elif current is not None and record and record[0] in STOP:
            current = None
        elif current is not None:
            current.append(record)
    return tables


TITLES = (
    "Публикации и решения",
    "События",
    "Группы сайтов",
    "Раунды discovery",
)
STOP = TITLES + ("Запросы плана и охват", "Замечания рецензента", "Источники")


def by_column(table):
    header, *rows = table
    return [dict(zip(header, row)) for row in rows]


@pytest.mark.asyncio
async def test_publication_columns_are_appended_after_the_old_ones():
    header = (await csv_tables(cards_document()))["Публикации и решения"][0]
    assert header[:6] == OLD_PUBLICATION_HEADERS
    assert header[6:] == [
        "Краткое содержание",
        "Ключевые слова",
        "Релевантность",
        "Источники",
    ]


@pytest.mark.asyncio
async def test_publication_row_carries_summary_joined_keywords_and_relevance():
    document = cards_document(publications=8, events=4)
    rows = by_column((await csv_tables(document))["Публикации и решения"])
    first = next(
        row
        for row in rows
        if row["Источник"] == document["publications"][0]["source_id"]
    )
    assert first["Краткое содержание"].startswith("Краткое содержание публикации 0.")
    assert first["Ключевые слова"] == "ключ 0; Нефтеотдача; ПНП"
    assert first["Релевантность"] == "по теме"


@pytest.mark.asyncio
async def test_card_columns_are_empty_without_a_card():
    document = cards_document(publications=6, events=2, carded=0)
    rows = by_column((await csv_tables(document))["Публикации и решения"])
    assert {
        (row["Краткое содержание"], row["Ключевые слова"], row["Релевантность"])
        for row in rows
    } == {("", "", "")}


@pytest.mark.asyncio
async def test_discovery_groups_table_labels_each_group():
    rows = by_column((await csv_tables(cards_document()))["Группы сайтов"])
    assert rows == [
        {
            "Группа сайтов": "ru-industry-media",
            "Название группы": "Отраслевые СМИ RU",
            "Сохранено": "24",
            "Включено": "18",
            "Источники": "Нет данных",
        },
        {
            "Группа сайтов": "custom-group",
            "Название группы": "вне каталога",
            "Сохранено": "3",
            "Включено": "1",
            "Источники": "Нет данных",
        },
    ]


@pytest.mark.asyncio
async def test_discovery_rounds_table_has_one_row_per_round():
    rows = by_column((await csv_tables(cards_document()))["Раунды discovery"])
    assert [
        (row["Раунд"], row["Запрос discovery"], row["Строк выдачи"], row["Возвращено"])
        for row in rows
    ] == [("1", "disc-1", "300", "120"), ("2", "disc-2", "60", "25")]
    assert rows[0]["Вне окна"] == "90" and rows[0]["Уникальных"] == "140"


@pytest.mark.asyncio
async def test_rounds_table_is_left_out_without_rounds():
    document = cards_document()
    document["discovery"].pop("rounds")
    assert "Раунды discovery" not in await csv_tables(document)


@pytest.mark.asyncio
async def test_new_tables_follow_every_older_table_in_the_json_report():
    uploads = await render_cards(cards_document(), ("json",))
    ids = [table["id"] for table in json.loads(uploads["/report.json"])["tables"]]
    assert ids == [
        "publications",
        "events",
        "discovery_queries",
        "discovery_groups",
        "discovery_rounds",
    ]


@pytest.mark.asyncio
async def test_signed_evidence_exports_only_the_quote():
    document = cards_document(publications=4, events=2)
    rows = by_column((await csv_tables(document))["События"])
    assert (
        rows[0]["Доказательства"]
        == f"«{document['events'][0]['evidence'][0]['quote']}»"
    )


@pytest.mark.asyncio
async def test_every_format_renders_a_document_with_cards():
    formats = ("json", "csv", "html", "txt", "docx", "xlsx", "pdf")
    response, _ = await render_sources(
        "news", "1.3.0", [(None, cards_document())], formats
    )
    assert {fmt: item.status for fmt, item in response.formats.items()} == {
        fmt: "ready" for fmt in formats
    }
