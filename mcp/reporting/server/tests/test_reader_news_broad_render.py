import pytest
from news_support import broad_news_document
from reader_support import render_sources


async def html(**kwargs):
    _, uploads = await render_sources(
        "news", "1.3.0", [(None, broad_news_document(**kwargs))], ("html",)
    )
    return uploads["/report.html"].decode()


@pytest.mark.asyncio
async def test_matrices_timeline_and_companies_are_rendered_with_filter_hooks():
    page = await html()
    assert 'data-matrix="levels"' in page and "data-cell" in page
    assert 'data-chart="timeline"' in page and 'data-bar="2026-04"' in page
    assert 'data-chart="companies"' in page and "Роснефть" in page
    assert 'data-facet="month"' in page and "data-f-month=" in page
    assert "дата не установлена" in page


@pytest.mark.asyncio
async def test_events_are_grouped_by_technology_with_table_toggle():
    page = await html()
    assert page.count('data-group="technology"') == 7
    assert "data-view-toggle" in page and "data-events-table" in page
    assert page.count('data-mirror="event-') == 30
    assert "data-expand-all" in page and "data-collapse-all" in page


@pytest.mark.asyncio
async def test_technology_groups_expose_count_hooks_for_the_script_to_update():
    page = await html()
    assert page.count('data-tech="tech-') == 7
    assert page.count('data-group-count="tech-') == 14


@pytest.mark.asyncio
async def test_excluded_publications_hidden_behind_toggle():
    page = await html()
    assert "data-show-excluded" in page
    assert "показать исключённые (12)" in page
    assert page.count('data-decision="exclude"') == 12


@pytest.mark.asyncio
async def test_all_excluded_document_renders():
    page = await html(publications=10, included=0, events=0)
    assert "показать исключённые (8)" in page
    assert "Событий нет" in page
