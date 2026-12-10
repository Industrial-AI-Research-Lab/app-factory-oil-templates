import pytest
from app.rendering.knowledge_facets import facets_presentation
from app.rendering.knowledge_views import ontology_view
from reader_support import KNOWLEDGE, fixture_json, html_1_4, replaced

IFT = "interfacial_tension"
MIXED_UNITS = "Наблюдения типа «Interfacial tension» приведены в разных единицах"


def _observations(**units):
    document = fixture_json(KNOWLEDGE / "observations.json")
    for row in document["rows"]:
        if row["observation_id"] in units:
            row["unit"] = units[row["observation_id"]]
    return document


def _facets(document):
    ontology = fixture_json(KNOWLEDGE / "ontology-1.4.json")
    return facets_presentation(
        {"document": document, "sha256": "f" * 64},
        None,
        None,
        ontology_view({"document": ontology, "sha256": "e" * 64}),
        {},
        {},
    )


def _type_charts(facets, type_id=IFT):
    return [c for c in facets["charts"] if c["type"] == type_id]


def test_two_units_of_one_type_make_two_charts():
    facets = _facets(_observations(**{"observation:ift-50": "dyn/cm"}))
    charts = {c["unit"]: c for c in _type_charts(facets)}
    assert set(charts) == {"dyn/cm", "mN/m"}
    assert [p["y"] for p in charts["dyn/cm"]["points"]] == [8.1]
    assert sorted(p["y"] for p in charts["mN/m"]["points"]) == [5.4, 12.5]
    assert charts["dyn/cm"]["id"] != charts["mN/m"]["id"]


def test_split_type_is_noted_once_in_limitations():
    facets = _facets(
        _observations(**{"observation:ift-50": "dyn/cm", "observation:ift-75": "Pa"})
    )
    assert len(_type_charts(facets)) == 3
    assert [n for n in facets["limitations"] if MIXED_UNITS in n] == [
        f"{MIXED_UNITS}; приведение единиц не выполняется."
    ]


def test_null_and_given_unit_make_two_charts():
    facets = _facets(_observations(**{"observation:ift-25": None}))
    charts = {c["unit"]: c for c in _type_charts(facets)}
    assert set(charts) == {None, "mN/m"}
    assert charts[None]["unit_text"] == "—"
    assert charts[None]["id"] == "obs-interfacial_tension-none"


def test_empty_unit_counts_as_no_unit():
    facets = _facets(
        _observations(**{"observation:ift-25": "", "observation:ift-50": None})
    )
    assert {c["unit"] for c in _type_charts(facets)} == {None, "mN/m"}


def test_single_unit_type_has_one_chart_and_no_unit_note():
    facets = _facets(_observations())
    [chart] = _type_charts(facets)
    assert chart["id"] == "obs-interfacial_tension-mn-m"
    assert not [n for n in facets["limitations"] if "разных единицах" in n]


def test_unit_slugs_that_collide_keep_distinct_ids():
    facets = _facets(
        _observations(**{"observation:ift-50": "mN m", "observation:ift-75": "mN/m"})
    )
    ids = [c["id"] for c in _type_charts(facets)]
    assert len(ids) == len(set(ids)) == 2


def test_unit_chart_without_points_on_the_type_axis_is_not_drawn():
    document = _observations(**{"observation:no-conditions": "dyn/cm"})
    assert {c["unit"] for c in _type_charts(_facets(document))} == {"mN/m"}


@pytest.mark.asyncio
async def test_chart_table_twin_header_carries_exactly_one_unit():
    document = _observations(**{"observation:ift-50": "dyn/cm"})
    html = await html_1_4(replaced("observations", document))
    assert "<th>Значение, dyn/cm</th>" in html
    assert "<th>Значение, mN/m</th>" in html
    assert "dyn/cm, mN/m" not in html
    assert 'data-chart="obs-interfacial_tension-dyn-cm"' in html


@pytest.mark.asyncio
async def test_every_scatter_notes_that_other_conditions_may_differ():
    html = await html_1_4()
    caption = (
        "Точки одного типа могут отличаться другими условиями; "
        "сопоставимые группы — в матрице выше"
    )
    assert html.count(caption) == html.count('<svg class="scatter"') == 2
