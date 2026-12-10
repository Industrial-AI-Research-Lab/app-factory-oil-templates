import json
import re

import pytest
from reader_support import KNOWLEDGE, fixture_json, html_1_4, replaced


def fact_graph(pairs):
    graph = fixture_json(KNOWLEDGE / "fact-graph.json")
    first = graph["rows"][0]
    graph["source_refs"] = [
        r for r in graph["source_refs"] if r["source_id"] == first["source_id"]
    ][: 1 if pairs else 0]
    graph["rows"] = [
        {
            **first,
            "relation_id": f"relation:{index}",
            "source_node_id": source,
            "target_node_id": target,
        }
        for index, (source, target) in enumerate(pairs)
    ]
    return graph


def island_of(html):
    match = re.search(
        r'<script type="application/json" id="graph-data">(.*?)</script>', html
    )
    return json.loads(match.group(1))


def row_of(html, row_id):
    return re.search(rf'<tr [^>]*id="{row_id}"[^>]*>', html).group(0)


@pytest.mark.asyncio
async def test_observation_rows_carry_their_subject_node():
    html = await html_1_4()
    assert "data-nodes='[\"recipe:a\"]'" in row_of(html, "obs-1")
    assert "data-nodes='[\"recipe:b\"]'" in row_of(html, "obs-2")


@pytest.mark.asyncio
async def test_island_lists_observations_of_graph_nodes():
    island = island_of(await html_1_4())
    listed = island["observations"]["recipe:a"]
    assert [item["value_text"] for item in listed] == ["12.5", "5.4", "9.9", "0.8"]
    assert listed[0] == {
        "type_label": "Interfacial tension",
        "value_text": "12.5",
        "unit": "mN/m",
        "condition_text": "Температура = 25",
        "ref": 1,
    }


def between(html, start, end):
    begin = html.index(start)
    return html[begin : html.index(end, begin)]


@pytest.mark.asyncio
async def test_legend_lists_the_two_types_on_the_graph():
    legend = between(await html_1_4(), '<ul class="legend">', "</ul>")
    assert legend.count("<li") == 2
    assert "Recipe" in legend and "Component" in legend and "Прочие" not in legend


@pytest.mark.asyncio
async def test_schema_nodes_wear_their_graph_slot_color():
    schema = between(await html_1_4(), '<svg class="graph schema-graph"', "</svg>")
    fills = re.findall(r'<circle class="node" [^>]*fill="([^"]+)"', schema)
    assert fills == ["var(--series-1)", "var(--series-2)"]


@pytest.mark.asyncio
async def test_accent_is_not_a_series_color_in_either_theme():
    html = await html_1_4()
    assert ":root { --accent: #3b6b45;" in html
    assert "--accent: #8fbf9a;" in html
    assert "--accent: #2a78d6" not in html


@pytest.mark.asyncio
async def test_canvas_names_its_zoom_gesture():
    html = await html_1_4()
    assert "Ctrl + колесо — масштаб, перетаскивание — сдвиг" in html
    assert "Колесо мыши масштабирует" not in html


@pytest.mark.asyncio
async def test_graph_of_1501_nodes_hides_one_in_note_and_island():
    pairs = [(f"recipe:{i}", f"component:{i}") for i in range(750)]
    graph = fact_graph(pairs + [("recipe:0", "component:750")])
    html = await html_1_4(replaced("fact_graph", graph))
    island = island_of(html)
    assert "скрыто узлов — 1, связей — 1." in html
    assert len(island["nodes"]) == 1500
    assert island["hidden_nodes"] == 1 and island["hidden_edges"] == 1


@pytest.mark.asyncio
async def test_fact_graph_without_edges_has_no_canvas_and_an_empty_island():
    html = await html_1_4(replaced("fact_graph", fact_graph([])))
    assert "Запрос связей не вернул ни одной связи." in html
    assert 'id="fact-graph"' not in html
    island = island_of(html)
    assert island["nodes"] == [] and island["hidden_nodes"] == 0
