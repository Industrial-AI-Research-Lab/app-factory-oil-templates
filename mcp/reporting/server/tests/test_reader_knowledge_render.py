import io
import json

import pytest
from pypdf import PdfReader
from reader_support import KNOWLEDGE, fixture_json, knowledge_sources, render_sources

ALL_FORMATS = ("txt", "json", "html", "pdf", "docx", "xlsx")
DOCUMENT_A = "812535312c3a" + "a" * 52
DOCUMENT_B = "9d0f7c1e2b4a" + "b" * 52
NAMED = {DOCUMENT_A: "sample-a.txt", DOCUMENT_B: "sample-b.txt"}
HTML_DOCUMENT_LABELS = {
    "filter": ('data-facet-group="doc"', "</fieldset>"),
    "chart": ('data-chart="documents"', "</figure>"),
    "refs": ("<summary>Фрагменты-источники", "</table>"),
}


def answers():
    return fixture_json(KNOWLEDGE / "answers.json")


def with_attachment_ids(value):
    text = json.dumps(value, ensure_ascii=False)
    for fixture_id, attachment_id in (
        ("source-a", DOCUMENT_A),
        ("source-b", DOCUMENT_B),
    ):
        text = text.replace(f'"{fixture_id}"', f'"{attachment_id}"')
    return json.loads(text)


async def render_attachments(filenames, formats):
    envelope = {
        "answers": with_attachment_ids(answers()),
        "sources": [
            {"source_id": source_id, "filename": filename}
            for source_id, filename in filenames.items()
        ],
    }
    sources = [(role, with_attachment_ids(doc)) for role, doc in knowledge_sources()]
    _, uploads = await render_knowledge(
        sources=sources, formats=formats, envelope=envelope
    )
    return uploads


def between(text, start, end):
    head = text.index(start)
    return text[head : text.index(end, head)]


async def render_knowledge(sources=None, formats=("pdf", "html"), envelope=None):
    response, uploads = await render_sources(
        "knowledge",
        "1.3.0",
        knowledge_sources() if sources is None else sources,
        formats,
        envelope={"answers": answers()} if envelope is None else envelope,
    )
    return response, uploads


def pdf_words(uploads):
    reader = PdfReader(io.BytesIO(uploads["/report.pdf"]))
    return " ".join(" ".join(page.extract_text() for page in reader.pages).split())


@pytest.mark.asyncio
async def test_every_knowledge_format_is_ready():
    response, _ = await render_knowledge(formats=ALL_FORMATS)

    assert {fmt: result.status for fmt, result in response.formats.items()} == {
        fmt: "ready" for fmt in ALL_FORMATS
    }


@pytest.mark.asyncio
async def test_pdf_leads_with_questions_and_saved_answers():
    _, uploads = await render_knowledge(formats=("pdf",))
    text = pdf_words(uploads)

    assert text.index("Which recipes and components exist?") < text.index(
        "Схема онтологии"
    )
    assert "12.4 mN/m for Sample A at 75 °C" in text


@pytest.mark.asyncio
async def test_pdf_separates_ontology_types_from_extracted_facts():
    _, uploads = await render_knowledge(formats=("pdf",))
    text = pdf_words(uploads)

    assert "Схема онтологии: типы, а не факты" in text
    assert "Граф извлечённых фактов" in text
    assert "recipe:a" in text and "component:b" in text


@pytest.mark.asyncio
async def test_html_links_graph_nodes_to_relation_records():
    _, uploads = await render_knowledge(formats=("html",))
    html = uploads["/report.html"].decode()

    assert 'data-node="recipe:a"' in html
    assert (
        'data-set="relation"' in html
        and 'data-nodes=\'["recipe:a", "component:a"]\'' in html
    )
    assert 'data-facet="doc"' in html


@pytest.mark.asyncio
async def test_missing_ontology_and_graph_are_explained():
    _, uploads = await render_knowledge(sources=knowledge_sources(roles=()))
    html = uploads["/report.html"].decode()

    assert "Схема онтологии не передана в отчёт." in html
    assert "Граф извлечённых фактов не передан в отчёт." in html


@pytest.mark.asyncio
async def test_report_without_answers_says_so():
    _, uploads = await render_knowledge(envelope={})

    assert "Сохранённых ответов аналитика в отчёте нет" in pdf_words(uploads)


@pytest.mark.asyncio
async def test_linked_answer_prints_only_its_query_rows():
    values = answers()
    query_sha = (
        (await render_knowledge(formats=("json",)))[0].source_artifacts[1].sha256
    )
    values[1]["query_sha256"] = query_sha
    _, uploads = await render_knowledge(formats=("pdf",), envelope={"answers": values})
    text = pdf_words(uploads)

    assert "Строки запроса 2, на которые ссылается ответ" in text


@pytest.mark.asyncio
async def test_hostile_answer_text_is_escaped():
    values = answers()
    values[0]["answer"] = "<script>alert(1)</script> ответ"
    _, uploads = await render_knowledge(formats=("html",), envelope={"answers": values})
    html = uploads["/report.html"].decode()

    assert "<script>alert(1)" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; ответ" in html


@pytest.mark.asyncio
async def test_empty_relations_query_is_stated_instead_of_an_empty_graph():
    sources = knowledge_sources()
    graph = sources[3][1]
    graph["rows"], graph["source_refs"] = [], []
    _, uploads = await render_knowledge(sources=sources)

    assert "Запрос связей не вернул ни одной связи." in pdf_words(uploads)
    assert 'id="fact-graph-title"' not in uploads["/report.html"].decode()


@pytest.mark.asyncio
async def test_pdf_names_cited_documents_by_filename():
    uploads = await render_attachments(NAMED, formats=("pdf",))
    appendix = between(pdf_words(uploads), "Приложение Б", "Приложение В")

    assert "sample-a.txt" in appendix and "sample-b.txt" in appendix
    assert DOCUMENT_A[:12] not in appendix and DOCUMENT_B[:12] not in appendix


@pytest.mark.asyncio
@pytest.mark.parametrize("place", HTML_DOCUMENT_LABELS)
async def test_html_labels_documents_by_filename(place):
    uploads = await render_attachments(NAMED, formats=("html",))
    part = between(uploads["/report.html"].decode(), *HTML_DOCUMENT_LABELS[place])

    assert ">sample-a.txt<" in part
    assert f">{DOCUMENT_A}<" not in part


@pytest.mark.asyncio
async def test_unnamed_attachment_is_labelled_by_its_short_id():
    uploads = await render_attachments({DOCUMENT_B: "sample-b.txt"}, formats=("html",))
    refs = between(uploads["/report.html"].decode(), *HTML_DOCUMENT_LABELS["refs"])

    assert f">{DOCUMENT_A[:12]}…<" in refs and ">sample-b.txt<" in refs


@pytest.mark.asyncio
async def test_documents_without_filenames_keep_their_source_ids():
    _, uploads = await render_knowledge(formats=("pdf",))
    appendix = between(pdf_words(uploads), "Приложение Б", "Приложение В")

    assert "source-a" in appendix and "source-b" in appendix
