import csv
import io

import pytest
from news_support import news_document
from reader_support import knowledge_sources, render_sources
from test_reader_knowledge_render import answers, pdf_words

RAW_NEWS_KEYS = (
    "source_id",
    "event_id",
    "evidence_level",
    "merge_reason",
    "selected_published_date",
    "include_domains",
    "project_id",
    "publications",
)


async def news_files(version="1.2.0", formats=("csv",), document=None):
    _, uploads = await render_sources(
        "news", version, [(None, document or news_document())], formats
    )
    return uploads


async def knowledge_files(formats, sources=None):
    _, uploads = await render_sources(
        "knowledge",
        "1.3.0",
        sources or knowledge_sources(),
        formats,
        envelope={"answers": answers()},
    )
    return uploads


def csv_rows(uploads):
    return list(csv.reader(io.StringIO(uploads["/report.csv"].decode("utf-8-sig"))))


def event_row(rows):
    header_index = next(i for i, row in enumerate(rows) if "Описание" in row)
    return dict(zip(rows[header_index], rows[header_index + 1]))


def labelled_graph_sources():
    sources = knowledge_sources()
    graph = sources[3][1]
    graph["columns"] += ["source_label", "target_label"]
    for row, (source, target) in zip(
        graph["rows"], (("Рецептура А", "Метанол"), ("Рецептура Б", "Вода"))
    ):
        row.update(source_label=source, target_label=target)
    return sources


@pytest.mark.asyncio
async def test_news_csv_names_columns_without_field_keys():
    text = "\n".join(",".join(row) for row in csv_rows(await news_files()))

    for key in RAW_NEWS_KEYS:
        assert key not in text
    assert "Уровень доказательности" in text


@pytest.mark.asyncio
async def test_news_csv_translates_codes_and_lists_quotes():
    row = event_row(csv_rows(await news_files()))

    assert row["Уровень доказательности"] == "Полевые испытания"
    assert row["Категории"] == "полимерное заводнение"
    assert row["Доказательства"].startswith("«Коэффициент извлечения вырос.»")


@pytest.mark.asyncio
async def test_news_csv_identity_row_is_labelled_in_russian():
    identity = csv_rows(await news_files())[1]

    assert identity[0::2] == ["Проект", "Запуск", "Результат", "Версия результата"]


@pytest.mark.asyncio
async def test_news_csv_describes_selection_conditions_in_words():
    rows = csv_rows(await news_files())
    conditions = next(row[1] for row in rows if row[0] == "Условия и основания отбора")

    assert conditions.startswith("Запрос: полимерное заводнение; режим поиска: новости")
    assert "включённые домены: не ограничены" in conditions


@pytest.mark.asyncio
async def test_earlier_news_template_keeps_field_keys_as_headers():
    text = "\n".join(",".join(row) for row in csv_rows(await news_files("1.1.0")))

    assert "evidence_level" in text and "project_id" in text


@pytest.mark.asyncio
async def test_news_xlsx_source_sheet_headers_are_russian():
    from openpyxl import load_workbook

    uploads = await news_files(formats=("xlsx",))
    sheet = load_workbook(io.BytesIO(uploads["/report.xlsx"]))["Источники"]

    assert [cell.value for cell in sheet[1]] == ["Идентификатор", "Источник", "Ссылка"]


@pytest.mark.asyncio
async def test_news_html_names_the_source_snapshot_in_russian():
    html = (await news_files(formats=("html",)))["/report.html"].decode()

    assert "Снимок источников" in html
    assert "napshot" not in html


@pytest.mark.asyncio
async def test_knowledge_text_titles_queries_by_number_without_sql():
    text = (await knowledge_files(("txt",)))["/report.txt"].decode()

    assert "\n\nЗапрос 1\n\n" in text
    assert "SELECT" not in text and "SHA-256" not in text


@pytest.mark.asyncio
async def test_knowledge_text_names_reference_columns_in_russian():
    text = (await knowledge_files(("txt",)))["/report.txt"].decode()
    header = next(line for line in text.split("\n\n") if line.endswith("| Источники"))

    assert "Источник | Фрагмент" in header
    assert "source_id" not in header and "fragment_id" not in header


@pytest.mark.asyncio
async def test_ontology_schema_names_endpoint_types_by_label():
    text = pdf_words(await knowledge_files(("pdf",)))

    assert "Contains component: Recipe → Component" in text
    assert "Interfacial tension (объект: Recipe)" in text


@pytest.mark.asyncio
async def test_ontology_coverage_lists_element_labels():
    text = pdf_words(await knowledge_files(("pdf",)))

    assert "compare-recipes — Interfacial tension, Temperature, Recipe" in text


@pytest.mark.asyncio
async def test_knowledge_header_names_ontology_by_version_only():
    html = (await knowledge_files(("html",)))["/report.html"].decode()
    header = html[html.index("<header>") : html.index("</header>")]

    assert "версия 1.1.0" in header
    assert "tmp-validation-knowledge-20260924" not in header


@pytest.mark.asyncio
async def test_fact_graph_rows_name_nodes_by_recorded_label():
    text = pdf_words(await knowledge_files(("pdf",), labelled_graph_sources()))
    section = text[text.index("Узлы — конкретные записи") : text.index("Приложение А")]

    assert "Contains component Рецептура А Метанол" in section
    assert "recipe:a" not in section


@pytest.mark.asyncio
async def test_printed_sql_moves_to_the_technical_appendix():
    text = pdf_words(await knowledge_files(("pdf",)))

    assert text.index("SELECT") > text.index("Приложение В")


@pytest.mark.asyncio
async def test_news_conditions_tolerate_non_text_domains():
    document = news_document()
    document["brief"]["include_domains"] = ["example.ru", 42]
    rows = csv_rows(await news_files(document=document))
    conditions = next(row[1] for row in rows if row[0] == "Условия и основания отбора")

    assert "включённые домены: example.ru, 42" in conditions
