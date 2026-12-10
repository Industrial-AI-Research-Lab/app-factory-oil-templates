import json

import pytest
from app.errors import ReportError
from app.rendering.knowledge_facets import facets_presentation
from app.rendering.knowledge_views import ontology_view
from reader_support import KNOWLEDGE, fixture_json

TEMPERATURE = "interfacial_tension.temperature_c"
SALINITY = "interfacial_tension.salinity_g_l"


def _artifact(name):
    document = fixture_json(KNOWLEDGE / name)
    return {"document": document, "sha256": "f" * 64, "role": name.split(".")[0]}


def _refs():
    return {
        (
            "source-a",
            "b58026b65d67159f2a4dfcfcf6c9c0e5e03123c26c93d0733f91f11536a13cdf",
        ): 1,
        (
            "source-b",
            "55aa16a9cef81c0bc118801d15350b98aa94c8e85bf9c1abdab893de8555afcb",
        ): 2,
    }


def _ontology(document=None):
    document = document or fixture_json(KNOWLEDGE / "ontology-1.4.json")
    return ontology_view({"document": document, "sha256": "e" * 64})


def _facets(**overrides):
    args = {
        "observations": _artifact("observations.json"),
        "coverage": _artifact("coverage.json"),
        "schema_counts": _artifact("schema-counts.json"),
        "ontology_model": _ontology(),
        "ref_numbers": _refs(),
        "filenames": {"source-a": "a.jsonl", "source-b": "b.jsonl"},
    }
    args.update(overrides)
    return facets_presentation(**args)


def _with_row(name, index, **changes):
    artifact = _artifact(name)
    artifact["document"]["rows"][index].update(changes)
    return artifact


def _failure(**overrides):
    with pytest.raises(ReportError) as info:
        _facets(**overrides)
    return info.value.code


def _observation(facets, observation_id):
    return next(o for o in facets["observations"] if o["id"] == observation_id)


def test_returns_none_without_any_facet_artifact():
    assert _facets(observations=None, coverage=None, schema_counts=None) is None


def test_groups_split_on_condition_key_set_and_ignore_null():
    facets = _facets()
    groups = {g["key"]: g for g in facets["groups"]}
    assert set(groups) == {
        f"interfacial_tension|{TEMPERATURE}",
        f"interfacial_tension|{SALINITY},{TEMPERATURE}",
        "interfacial_tension|",
        "cmc|cmc.temperature_c",
    }
    assert _observation(facets, "observation:ift-approx")["group"] == (
        f"interfacial_tension|{TEMPERATURE}"
    )
    assert groups[f"interfacial_tension|{TEMPERATURE}"]["comparable"] is True
    assert groups["interfacial_tension|"]["comparable"] is False


def test_group_carries_condition_labels():
    groups = {g["key"]: g for g in _facets()["groups"]}
    group = groups[f"interfacial_tension|{SALINITY},{TEMPERATURE}"]
    assert group["condition_labels"] == ["Минерализация", "Температура"]
    assert groups["interfacial_tension|"]["conditions"] == []


def test_condition_text_skips_null_conditions():
    observation = _observation(_facets(), "observation:ift-approx")
    assert observation["condition_text"] == "Температура = 25"


def test_non_numeric_values_stay_in_table_and_off_chart():
    facets = _facets()
    tilde = next(o for o in facets["observations"] if o["value_text"] == "~10")
    assert tilde["numeric"] is False
    chart = next(c for c in facets["charts"] if c["type"] == "interfacial_tension")
    assert all(p["observation_number"] != tilde["number"] for p in chart["points"])
    assert len(chart["points"]) == 3 and chart["x_condition"] == TEMPERATURE


def test_boolean_value_is_not_numeric():
    observations = _with_row("observations.json", 0, value_json="true")
    observation = _observation(_facets(observations=observations), "observation:ift-25")
    assert observation["numeric"] is False and observation["value_text"] == "true"


@pytest.mark.parametrize("value_json", ["NaN", "Infinity", "1e400", "{bad"])
def test_non_finite_or_malformed_value_is_rejected(value_json):
    observations = _with_row("observations.json", 0, value_json=value_json)
    assert _failure(observations=observations) == "SOURCE_INVALID"


def test_rejection_names_the_failing_field():
    observations = _with_row("observations.json", 0, value_json="{bad")
    with pytest.raises(ReportError) as info:
        _facets(observations=observations)
    assert info.value.details == {"field": "source.observations.value_json"}


def test_huge_integer_value_stays_off_chart():
    observations = _with_row("observations.json", 0, value_json="1" + "0" * 400)
    facets = _facets(observations=observations)
    chart = next(c for c in facets["charts"] if c["type"] == "interfacial_tension")
    assert _observation(facets, "observation:ift-25")["numeric"] is True
    assert len(chart["points"]) == 2


def test_gaps_list_missing_required_conditions_with_labels():
    facets = _facets()
    gap = next(
        g for g in facets["gaps"] if g["observation_id"] == "observation:no-conditions"
    )
    assert gap["missing"] == ["Температура"]
    assert gap["ref_number"] == 1


def test_required_condition_given_as_null_is_a_gap():
    observations = _with_row(
        "observations.json", 0, conditions_json=json.dumps({TEMPERATURE: None})
    )
    gaps = _facets(observations=observations)["gaps"]
    assert [g["observation_id"] for g in gaps] == [
        "observation:ift-25",
        "observation:no-conditions",
    ]


@pytest.mark.parametrize("conditions_json", ["null", "[]", '"x"', '{"a": [1]}'])
def test_conditions_that_are_not_a_flat_object_are_rejected(conditions_json):
    observations = _with_row("observations.json", 0, conditions_json=conditions_json)
    assert _failure(observations=observations) == "SOURCE_INVALID"


def test_without_ontology_unknown_types_pass_and_gaps_are_not_computed():
    observations = _with_row(
        "observations.json", 0, observation_type_id="ghost", conditions_json='{"x": 1}'
    )
    facets = _facets(observations=observations, ontology_model=None)
    assert facets["gaps"] == []
    assert _observation(facets, "observation:ift-25")["type_label"] == "ghost"
    assert any("онтологии" in note for note in facets["limitations"])


@pytest.mark.parametrize(
    "changes",
    [
        {"observation_type_id": "ghost"},
        {"subject_type_id": "component"},
        {"conditions_json": json.dumps({"interfacial_tension.pressure": 1})},
    ],
)
def test_observation_outside_the_ontology_is_rejected(changes):
    observations = _with_row("observations.json", 0, **changes)
    assert _failure(observations=observations) == "ONTOLOGY_MISMATCH"


def test_ontology_without_observation_types_rejects_every_observation():
    document = fixture_json(KNOWLEDGE / "ontology-1.4.json")
    document["observation_types"] = []
    assert _failure(ontology_model=_ontology(document)) == "ONTOLOGY_MISMATCH"


def test_coverage_keeps_zero_fact_documents_and_labels():
    coverage = {c["source_id"]: c for c in _facets()["coverage"]}
    assert (
        coverage["source-c"]["total"] == 0
        and coverage["source-c"]["label"] == "c.jsonl"
    )
    assert coverage["source-a"]["total"] == 8
    assert coverage["source-a"]["label"] == "a.jsonl"


@pytest.mark.parametrize("nodes", [-1, 1.5, "3", True, None])
def test_coverage_count_must_be_a_non_negative_integer(nodes):
    coverage = _with_row("coverage.json", 0, nodes=nodes)
    assert _failure(coverage=coverage) == "SOURCE_INVALID"


def test_coverage_rejects_a_repeated_document():
    coverage = _with_row("coverage.json", 1, source_id="source-a")
    assert _failure(coverage=coverage) == "SOURCE_INVALID"


def test_schema_counts_keyed_by_kind_and_checked_against_ontology():
    facets = _facets()
    assert facets["schema_counts"]["entity"] == {"recipe": 3, "component": 1}
    assert facets["schema_counts"]["observation"] == {
        "interfacial_tension": 5,
        "cmc": 1,
    }
    bad = _with_row("schema-counts.json", 0, type_id="ghost")
    assert _failure(schema_counts=bad) == "ONTOLOGY_MISMATCH"


@pytest.mark.parametrize(
    "changes", [{"kind": "property"}, {"count": -1}, {"count": False}, {"type_id": 7}]
)
def test_schema_count_row_shape_is_validated(changes):
    bad = _with_row("schema-counts.json", 0, **changes)
    assert _failure(schema_counts=bad) == "SOURCE_INVALID"


def test_schema_counts_reject_a_repeated_type():
    bad = _with_row("schema-counts.json", 1, type_id="recipe")
    assert _failure(schema_counts=bad) == "SOURCE_INVALID"


def test_missing_facet_column_is_rejected():
    observations = _artifact("observations.json")
    observations["document"]["columns"].remove("unit")
    assert _failure(observations=observations) == "SOURCE_INVALID"


def test_chart_points_have_pixel_positions_inside_plot():
    chart = next(c for c in _facets()["charts"] if c["type"] == "interfacial_tension")
    left = chart["plot"]["left"]
    right = chart["width"] - chart["plot"]["right"]
    for point in chart["points"]:
        assert left <= point["cx"] <= right
        assert (
            chart["plot"]["top"]
            <= point["cy"]
            <= chart["height"] - chart["plot"]["bottom"]
        )
    assert chart["x_ticks"][0]["px"] >= left and chart["x_ticks"][-1]["px"] <= right
    assert chart["x_label"] == "Температура" and chart["unit"] == "mN/m"


def test_single_point_chart_is_drawn_inside_plot():
    chart = next(c for c in _facets()["charts"] if c["type"] == "cmc")
    [point] = chart["points"]
    assert chart["plot"]["left"] < point["cx"] < chart["width"] - chart["plot"]["right"]


def test_type_without_numeric_conditions_has_no_chart():
    observations = _artifact("observations.json")
    observations["document"]["rows"][5]["conditions_json"] = "{}"
    charts = _facets(observations=observations)["charts"]
    assert [c["type"] for c in charts] == ["interfacial_tension"]


def test_facet_sha256s_follow_the_given_artifacts():
    facets = _facets(coverage=None)
    assert set(facets["sha256"]) == {"observations", "schema_counts"}
    assert facets["coverage"] == []


def test_empty_subject_label_falls_back_to_the_node_id():
    observations = _with_row("observations.json", 0, subject_label="", unit=None)
    observation = _observation(_facets(observations=observations), "observation:ift-25")
    assert observation["subject_label"] == "recipe:a" and observation["unit"] is None


@pytest.mark.parametrize("changes", [{"observation_id": ""}, {"subject_label": 5}])
def test_observation_row_shape_is_validated(changes):
    observations = _with_row("observations.json", 0, **changes)
    assert _failure(observations=observations) == "SOURCE_INVALID"


def test_chart_beyond_the_point_cap_is_clipped_and_noted():
    observations = _artifact("observations.json")
    template = observations["document"]["rows"][0]
    observations["document"]["rows"] = [
        {**template, "observation_id": f"observation:{index}"} for index in range(401)
    ]
    facets = _facets(observations=observations)
    assert len(facets["charts"][0]["points"]) == 400
    assert any("400" in note for note in facets["limitations"])
