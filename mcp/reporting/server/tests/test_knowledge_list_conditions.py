import copy
import json

import pytest
from app.errors import ReportError
from app.rendering.knowledge_calculators import calculators_presentation
from app.rendering.knowledge_facets import facets_presentation
from app.rendering.knowledge_views import ontology_view
from reader_support import COLLECTION, KNOWLEDGE, fixture_json

TEMPERATURE = "interfacial_tension.temperature_c"
IONS = "interfacial_tension.ions"


def _ontology():
    document = fixture_json(KNOWLEDGE / "ontology-1.4.json")
    ift = next(
        t for t in document["observation_types"] if t["id"] == "interfacial_tension"
    )
    ift["condition_properties"].append(
        {"id": IONS, "label": "Ионы", "required": False, "value_type": "string_list"}
    )
    return ontology_view({"document": document, "sha256": "e" * 64})


def _observations(conditions):
    document = fixture_json(KNOWLEDGE / "observations.json")
    document["rows"][0]["conditions_json"] = json.dumps(conditions)
    return {"document": document, "sha256": "f" * 64, "role": "observations"}


def _facets(conditions):
    return facets_presentation(
        observations=_observations(conditions),
        coverage=None,
        schema_counts=None,
        ontology_model=_ontology(),
        ref_numbers={},
        filenames={},
    )


def _first(facets):
    return next(o for o in facets["observations"] if o["id"] == "observation:ift-25")


def test_string_list_condition_is_shown_as_comma_separated_items():
    facets = _facets({TEMPERATURE: 25, IONS: ["Ca2+", "Mg2+"]})
    assert _first(facets)["condition_text"] == "Ионы = Ca2+, Mg2+; Температура = 25"


def test_string_list_condition_is_never_a_chart_axis():
    facets = _facets({IONS: ["seawater"]})
    charts = [c for c in facets["charts"] if c["type"] == "interfacial_tension"]
    assert charts and all(c["x_condition"] != IONS for c in charts)
    assert all(p["observation_number"] != 1 for c in charts for p in c["points"])


def test_empty_string_list_condition_is_accepted():
    assert _first(_facets({IONS: []}))["conditions"] == {IONS: []}


@pytest.mark.parametrize("value", [[1], [None], [["Ca2+"]], [True]])
def test_list_condition_with_non_string_items_is_rejected(value):
    with pytest.raises(ReportError) as info:
        _facets({IONS: value})
    assert info.value.details == {"field": "source.observations.conditions_json"}


def test_calculator_row_shows_string_list_condition_as_items():
    document = copy.deepcopy(fixture_json(KNOWLEDGE / "calculator-capillary.json"))
    row = document["dataset"]["inputs"]["ift"]["rows"][0]
    row["conditions"] = {**row["conditions"], IONS: ["seawater"]}
    bundle = {"document": document, "sha256": "d" * 64, "role": "calculator"}
    [view] = calculators_presentation([bundle], COLLECTION, _ontology(), {}, {})
    assert view["inputs"][0]["rows"][0]["conditions"] == (
        "Ионы: seawater; Температура: 25"
    )
