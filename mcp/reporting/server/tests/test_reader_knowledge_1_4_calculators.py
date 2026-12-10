import json
import re

import pytest
from reader_support import (
    KNOWLEDGE,
    calculator_sources,
    fixture_json,
    html_1_4,
    pdf_1_4,
    render_sources,
    requires_weasyprint,
    sources_1_4,
)


async def _html_without_answers(sources):
    _, uploads = await render_sources(
        "knowledge", "1.4.0", sources, ("html",), envelope={"answers": []}
    )
    return uploads["/report.html"].decode("utf-8")


@pytest.mark.asyncio
async def test_response_reports_calculator_checksums_only_when_role_is_sent():
    response, _ = await render_sources(
        "knowledge",
        "1.4.0",
        calculator_sources(),
        ("json",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
    )
    assert set(response.calculator_sha256s) == {"capillary_number"}
    assert "calculator_sha256s" in response.model_dump()
    plain, _ = await render_sources(
        "knowledge",
        "1.4.0",
        sources_1_4(),
        ("json",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
    )
    assert (
        plain.calculator_sha256s is None
        and "calculator_sha256s" not in plain.model_dump()
    )


async def _html(sources=None):
    return await html_1_4(sources or calculator_sources())


@pytest.mark.asyncio
async def test_screen_renders_calculator_section_controls_and_island():
    html = await _html()
    assert 'id="calculators-title"' in html and "Калькуляторы" in html
    assert 'data-calc="capillary_number"' in html
    assert (
        html.count('<select data-input="ift"') == 1
        and 'data-input="velocity"' in html
        and 'min="1e-08"' in html
    )
    assert (
        'data-output="nc"' in html
        and 'data-threshold="0"' in html
        and 'data-sens="capillary_number"' in html
    )
    island = json.loads(
        re.search(
            r'<script type="application/json" id="calculator-data">(.*?)</script>',
            html,
            re.S,
        ).group(1)
    )
    assert island[0]["inputs"][0]["rows"][0]["ref_number"] >= 1
    assert "AppFactoryCalc" in html and "calculator_sha256" not in html
    assert '<a href="#calculators-title">Калькуляторы (1)</a>' in html


@pytest.mark.asyncio
async def test_screen_without_calculators_has_no_section_but_still_inlines_calc_js():
    html = await _html(sources_1_4())
    assert 'id="calculators-title"' not in html and "AppFactoryCalc" in html
    assert "Калькуляторы (" not in html


@pytest.mark.asyncio
async def test_screen_summary_lists_calculators_even_without_saved_answers():
    html = await _html_without_answers(calculator_sources())
    assert '<a href="#calculators-title">Калькуляторы (1)</a>' in html
    assert "Сохранённых ответов аналитика в отчёте нет" not in html


@pytest.mark.asyncio
async def test_calculator_island_escapes_script_breakout():
    bundle = fixture_json(KNOWLEDGE / "calculator-capillary.json")
    bundle["spec"]["title"] = "</script><script>alert(1)</script>"
    bundle["dataset"]["inputs"]["ift"]["rows"][0]["quote"] = "<!--<script>"
    html = await _html(sources_1_4() + [("calculator", bundle)])
    assert "</script><script>alert" not in html and "<!--<script>" not in html


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_lists_formula_samples_sensitivity_and_sources():
    text, pages = await pdf_1_4(calculator_sources())
    assert "Калькуляторы" in text and "viscosity * velocity / (ift / 1000)" in text
    assert "порог мобилизации" in text and "Чувствительность" in text


def _bundle_without_sensitivity_and_with_a_null_unit_row():
    bundle = fixture_json(KNOWLEDGE / "calculator-capillary.json")
    bundle["dataset"]["sensitivity"] = None
    bundle["dataset"]["inputs"]["ift"]["rows"][0]["unit"] = None
    return bundle


@pytest.mark.asyncio
async def test_screen_omits_the_sensitivity_figure_when_sensitivity_is_null():
    bundle = _bundle_without_sensitivity_and_with_a_null_unit_row()
    html = await _html(sources_1_4() + [("calculator", bundle)])
    assert 'data-calc="capillary_number"' in html
    assert 'class="calc-figure"' not in html and "data-sens=" not in html
    assert "AppFactoryCalc" in html


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_renders_a_calculator_with_no_sensitivity_and_a_null_unit_row():
    bundle = _bundle_without_sensitivity_and_with_a_null_unit_row()
    text, _ = await pdf_1_4(sources_1_4() + [("calculator", bundle)])
    assert "Калькуляторы" in text
    assert "не вычислена: во входах нет параметра для варьирования" in text


def _bundle_with_a_truncated_and_partly_skipped_ift_input():
    bundle = fixture_json(KNOWLEDGE / "calculator-capillary.json")
    ift = bundle["dataset"]["inputs"]["ift"]
    ift["truncated"] = True
    ift["row_count"] = 3
    ift["skipped"] = {
        "unit": 2,
        "conditions": 1,
        "non_numeric": 0,
        "scanned": 6,
        "total": 6,
    }
    return bundle


@pytest.mark.asyncio
async def test_screen_shows_truncation_and_skipped_row_counts():
    bundle = _bundle_with_a_truncated_and_partly_skipped_ift_input()
    html = await _html(sources_1_4() + [("calculator", bundle)])
    assert "Строк: 3 из 6" in html
    assert "показаны первые 3" in html
    assert "пропущено: единица 2, условия 1, нечисловые 0" in html


@pytest.mark.asyncio
async def test_screen_omits_truncation_and_partial_count_phrases_for_the_shipped_fixture():
    html = await _html()
    assert "показаны первые" not in html
    assert "(подсчёт частичный)" not in html


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_shows_truncation_and_skipped_row_counts():
    bundle = _bundle_with_a_truncated_and_partly_skipped_ift_input()
    text, _ = await pdf_1_4(sources_1_4() + [("calculator", bundle)])
    assert "Строк: 3 из 6" in text
    assert "показаны первые 3" in text
    assert "пропущено: единица 2, условия 1, нечисловые 0" in text


@requires_weasyprint
@pytest.mark.asyncio
async def test_print_omits_truncation_and_partial_count_phrases_for_the_shipped_fixture():
    text, _ = await pdf_1_4(calculator_sources())
    assert "показаны первые" not in text
    assert "(подсчёт частичный)" not in text
