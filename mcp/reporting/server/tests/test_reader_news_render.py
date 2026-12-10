import io

import pytest
from pypdf import PdfReader
from news_support import news_document
from reader_support import news_sources, render_sources


def compact(text):
    return "".join(text.split())


async def render_news(document=None, formats=("pdf", "html")):
    sources = news_sources() if document is None else [(None, document)]
    response, uploads = await render_sources("news", "1.2.0", sources, formats)
    assert all(result.status == "ready" for result in response.formats.values())
    return response, uploads


def pdf_text(uploads):
    reader = PdfReader(io.BytesIO(uploads["/report.pdf"]))
    return reader, [page.extract_text() for page in reader.pages]


@pytest.mark.asyncio
async def test_nasa_event_reads_as_prose_on_the_first_page():
    _, uploads = await render_news(formats=("pdf",))
    reader, pages = pdf_text(uploads)

    assert len(pages) <= 5
    assert "DARTtestedasteroiddeflection" in compact(pages[0])
    assert "Kineticimpactor" in compact(pages[0])


@pytest.mark.asyncio
async def test_pdf_hides_raw_json_and_field_names():
    _, uploads = await render_news(formats=("pdf",))
    _, pages = pdf_text(uploads)
    text = " ".join(pages)

    assert "{" not in text and '["' not in text
    for name in ("source_id", "evidence_level", "merge_reason", "include_domains"):
        assert name not in text


@pytest.mark.asyncio
async def test_full_quotes_live_in_the_appendix():
    _, uploads = await render_news(formats=("pdf",))
    _, pages = pdf_text(uploads)
    appendix = compact(" ".join(pages[2:]))

    assert compact("This marks humanity’s first time purposely changing") in appendix
    assert "ПриложениеА" in appendix


@pytest.mark.asyncio
async def test_pdf_links_reach_sources_and_appendix_anchors():
    _, uploads = await render_news(formats=("pdf",))
    reader, _ = pdf_text(uploads)
    external, internal = set(), 0
    for page in reader.pages:
        for annotation in page.get("/Annots") or []:
            action = annotation.get_object().get("/A") or {}
            if "/URI" in action:
                external.add(action["/URI"])
            elif "/Dest" in annotation.get_object() or "/D" in action:
                internal += 1

    assert (
        "https://www.nasa.gov/solar-system/nasa-dart-imagery-shows-changed-orbit-of-target-asteroid"
        in external
    )
    assert internal >= 4


@pytest.mark.asyncio
async def test_html_is_self_contained_and_interactive():
    _, uploads = await render_news(formats=("html",))
    html = uploads["/report.html"].decode()

    assert "Content-Security-Policy" in html and "default-src 'none'" in html
    assert "<script src" not in html and "<link" not in html
    assert 'data-facet="level"' in html and "data-chart" in html
    assert 'data-node="event-1"' in html
    assert "Единица — публикация" in html


@pytest.mark.asyncio
async def test_hostile_source_text_is_escaped_and_unsafe_links_dropped():
    document = news_document(
        description="<script>alert(1)</script> событие",
        merge_reason="<img src=x onerror=alert(2)>",
    )
    document["publications"][0]["url"] = "javascript:alert(3)"
    document["publications"][1]["title"] = "</script><b>жирный</b>"
    _, uploads = await render_news(document)
    html = uploads["/report.html"].decode()

    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html
    assert "<img src=x" not in html and "&lt;/script&gt;&lt;b&gt;" in html
    assert 'href="javascript:' not in html


@pytest.mark.asyncio
async def test_empty_result_states_the_absence_of_events():
    document = news_document(event_count=0)
    _, uploads = await render_news(document)
    _, pages = pdf_text(uploads)

    assert len(pages) <= 3
    assert "нет событий" in pages[0]
    assert "Событий нет." in uploads["/report.html"].decode()


@pytest.mark.asyncio
async def test_unknown_company_and_date_are_marked_unspecified():
    _, uploads = await render_news(news_document(), formats=("pdf",))
    _, pages = pdf_text(uploads)

    assert "Компании не указано" in " ".join(" ".join(pages).split())


@pytest.mark.asyncio
async def test_recorded_company_and_adoption_are_printed_with_source():
    document = news_document()
    source_id = document["events"][0]["source_ids"][0]
    document["events"][0]["companies"] = [
        {
            "name": "Нефтяная компания",
            "role": "adopter",
            "source_id": source_id,
            "quote": "q",
        }
    ]
    document["events"][0]["adoption"] = {
        "stage": "pilot",
        "source_id": source_id,
        "quote": "p",
    }
    _, uploads = await render_news(document, formats=("html",))
    html = uploads["/report.html"].decode()

    assert "Нефтяная компания (внедряет" in html
    assert "Пилотное внедрение" in html
    assert 'data-facet="company"' in html


@pytest.mark.asyncio
async def test_large_graph_shows_a_limited_subgraph_with_hidden_counts():
    document = news_document(event_count=15, sources_per_event=1)
    _, uploads = await render_news(document, formats=("html",))
    html = uploads["/report.html"].decode()

    assert "Показан ограниченный подграф: скрыто узлов — 6" in html
    assert "(12 из 15)" in html


@pytest.mark.asyncio
async def test_search_metadata_date_is_labelled_with_its_limitation():
    document = news_document()
    publication = document["publications"][0]
    publication.update(
        published_date=None,
        search_published_date="2026-09-12",
        selected_published_date="2026-09-12",
        date_basis="search",
        date_limitation="Дата взята из метаданных поиска.",
    )
    _, uploads = await render_news(document, formats=("pdf",))
    _, pages = pdf_text(uploads)
    text = " ".join(" ".join(pages).split())

    assert "2026-09-12 (дата из метаданных поиска)" in text
    assert "Дата взята из метаданных поиска." in text


@pytest.mark.asyncio
async def test_template_snapshot_names_every_reader_file():
    response, _ = await render_news(formats=("json",))

    assert set(response.template_snapshot) == {
        "template.json",
        "template.html.j2",
        "template.print.html.j2",
        "reader/macros.html.j2",
        "reader/print.css",
        "reader/screen.css",
        "reader/explore.js",
    }
