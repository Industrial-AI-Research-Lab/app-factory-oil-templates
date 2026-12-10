import io

import pytest
from pypdf import PdfReader
from news_support import broad_news_document
from reader_support import render_sources


def compact(text):
    return "".join(text.split())


async def pdf_pages(**kwargs):
    _, uploads = await render_sources(
        "news", "1.3.0", [(None, broad_news_document(**kwargs))], ("pdf",)
    )
    reader = PdfReader(io.BytesIO(uploads["/report.pdf"]))
    return [page.extract_text() for page in reader.pages]


@pytest.mark.asyncio
async def test_print_version_has_coverage_matrices_and_timeline_tables():
    pages = await pdf_pages()
    text = compact(" ".join(pages))
    assert "Обзорохвата" in text
    assert "формулировка3" in text
    assert "Категория×уровеньдоказательности" in text
    assert "Технология×стадиявнедрения" in text
    assert "Месяц" in text and "2026-04" in text
    assert "датанеустановлена" in text


@pytest.mark.asyncio
async def test_print_groups_events_by_technology_and_hides_raw_fields():
    pages = await pdf_pages()
    text = " ".join(pages)
    assert "Технология 0" in text
    for name in ("source_id", "evidence_level", "matched_query_ids", "per_query"):
        assert name not in text


@pytest.mark.asyncio
async def test_print_of_sixty_publications_stays_within_page_budget():
    pages = await pdf_pages()
    assert len(pages) <= 60
