import re

import pytest
from reader_support import KNOWLEDGE, fixture_json, html_1_4, pdf_1_4, without


@pytest.mark.asyncio
async def test_page_has_every_section_and_a_data_island():
    html = await html_1_4()
    for heading in (
        "Схема онтологии",
        "Граф извлечённых фактов",
        "Сопоставимость наблюдений",
        "Наблюдения по условиям",
        "Покрытие по книгам",
        "Пробелы в условиях",
    ):
        assert heading in html
    assert '<script type="application/json" id="graph-data">' in html
    assert 'data-facet="document"' in html and 'data-facet="group"' in html
    assert "Content-Security-Policy" in html and "'unsafe-inline'" in html


@pytest.mark.asyncio
async def test_chart_and_matrix_have_table_twins_and_no_series_colored_text():
    html = await html_1_4()
    assert html.count('class="chart-table"') >= 1
    assert 'class="matrix"' in html
    dots = re.findall(r'<g class="dot"[^>]*>(.*?)</g>', html)
    assert dots
    marks = [
        re.search(r'<circle class="mark" [^>]*fill="(#[0-9a-f]{6})"', d) for d in dots
    ]
    assert all(mark and mark.group(1) == "#2a78d6" for mark in marks)
    assert "color: var(--series" not in html


@pytest.mark.asyncio
async def test_zero_fact_document_is_listed_with_empty_bar():
    html = await html_1_4()
    assert "c.jsonl" in html
    assert 'data-coverage="source-c" style="--share: 0"' in html


@pytest.mark.asyncio
async def test_graph_note_states_hidden_counts_when_limited():
    graph = fixture_json(KNOWLEDGE / "fact-graph.json")
    first = graph["rows"][0]
    graph["source_refs"] = [
        r for r in graph["source_refs"] if r["source_id"] == first["source_id"]
    ]
    graph["rows"] = [
        {
            **first,
            "relation_id": f"relation:{i}",
            "source_node_id": f"recipe:{i}",
            "target_node_id": f"component:{i}",
        }
        for i in range(1502)
    ]
    html = await html_1_4(without("fact_graph") + [("fact_graph", graph)])
    assert "скрыто узлов —" in html


@pytest.mark.asyncio
async def test_page_without_facet_roles_still_renders_with_notes():
    html = await html_1_4(without("observations", "coverage", "schema_counts"))
    assert "Наблюдения не переданы в отчёт" in html
    assert "Покрытие по книгам не передано" in html


@pytest.mark.asyncio
async def test_page_without_fact_graph_has_no_force_canvas():
    html = await html_1_4(without("fact_graph"))
    assert 'id="fact-graph"' not in html
    assert "Граф извлечённых фактов не передан в отчёт." in html


@pytest.mark.asyncio
async def test_observation_rows_carry_every_facet_they_filter_by():
    html = await html_1_4()
    assert (
        'data-set="observation" data-f-document=\'["source-a"]\' '
        "data-f-observation_type='[\"cmc\"]' "
        "data-f-group='[\"cmc|cmc.temperature_c\"]' "
        "data-f-entity_type='[\"recipe\"]'"
    ) in html


@pytest.mark.asyncio
async def test_citations_point_at_the_fragment_appendix():
    html = await html_1_4()
    assert 'href="#source-' not in html
    assert 'class="cite" href="#ref-1"' in html and 'id="ref-1"' in html


@pytest.mark.asyncio
async def test_graph_script_registers_before_the_filter_engine_reads_it():
    html = await html_1_4()
    registered = html.index("window.__knowledgeGraph = { update: update }")
    assert registered < html.index("var graph = window.__knowledgeGraph || null;")


@pytest.mark.asyncio
async def test_coverage_bar_without_a_document_filter_is_not_a_button():
    html = await html_1_4()
    assert '<span class="bar is-static" data-coverage="source-c"' in html
    assert '<button type="button" class="bar" data-bar="source-a"' in html


@pytest.mark.asyncio
async def test_pdf_lists_sections_and_gap_rows():
    text, pages = await pdf_1_4()
    for heading in (
        "Сопоставимость наблюдений",
        "Наблюдения по условиям",
        "Покрытие по книгам",
        "Пробелы в условиях",
    ):
        assert heading in text
    assert "c.jsonl" in text and "Температура" in text
    assert pages <= 12


@pytest.mark.asyncio
async def test_pdf_without_facet_roles_prints_a_note_in_every_facet_section():
    text, _ = await pdf_1_4(without("observations", "coverage", "schema_counts"))
    assert text.count("Наблюдения не переданы в отчёт.") == 3
    assert "Покрытие по книгам не передано в отчёт." in text


@pytest.mark.asyncio
async def test_pdf_gaps_table_without_gaps_says_none_found():
    ontology = fixture_json(KNOWLEDGE / "ontology-1.4.json")
    for item in ontology["observation_types"]:
        for condition in item["condition_properties"]:
            condition["required"] = False
    text, _ = await pdf_1_4(without("ontology") + [("ontology", ontology)])
    assert "Пропусков обязательных условий не найдено." in text


@pytest.mark.asyncio
async def test_pdf_coverage_bar_label_is_clipped_to_forty_characters():
    coverage = fixture_json(KNOWLEDGE / "coverage.json")
    label = "Очень длинное название книги о поверхностно-активных веществах"
    coverage["rows"][0]["filename"] = label
    text, _ = await pdf_1_4(without("coverage") + [("coverage", coverage)])
    # pypdf drops the spaces between SVG glyph runs, so compare without them.
    assert (label[:39] + "…").replace(" ", "") in text.replace(" ", "")
