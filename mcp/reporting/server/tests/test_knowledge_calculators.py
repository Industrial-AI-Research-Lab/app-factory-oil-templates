import copy

import pytest
from app.errors import ReportError
from app.rendering.knowledge_calculators import (
    calculator_refs,
    calculators_presentation,
)
from app.rendering.knowledge_views import ontology_view
from reader_support import COLLECTION, KNOWLEDGE, fixture_json


def _bundle(**overrides):
    document = copy.deepcopy(fixture_json(KNOWLEDGE / "calculator-capillary.json"))
    document.update(overrides)
    return {"document": document, "sha256": "d" * 64, "role": "calculator"}


def _ontology():
    return ontology_view(
        {"document": fixture_json(KNOWLEDGE / "ontology-1.4.json"), "sha256": "e" * 64}
    )


def _refs(bundle):
    return {
        ref: index + 1
        for index, ref in enumerate(sorted(calculator_refs(bundle["document"])))
    }


def _present(bundles, ontology=True):
    refs = {}
    for bundle in bundles:
        refs.update({ref: number for ref, number in _refs(bundle).items()})
    return calculators_presentation(
        bundles,
        COLLECTION,
        _ontology() if ontology else None,
        refs,
        {"source-a": "a.jsonl", "source-b": "b.jsonl"},
    )


def test_presents_rows_with_labels_refs_and_quotes():
    [view] = _present([_bundle()])
    assert view["calculator_id"] == "capillary_number" and view["sha256"] == "d" * 64
    ift = view["inputs"][0]
    assert ift["rows"][0]["conditions"] == "Температура: 25"
    assert (
        ift["rows"][0]["source_label"] == "a.jsonl"
        and ift["rows"][0]["ref_number"] == 1
    )
    assert (
        view["output"]["id"] == "nc" and view["sensitivity"]["input_id"] == "velocity"
    )
    assert view["thresholds"][0]["source_label"] == "допущение"
    assert view["inputs"][1]["skipped"] is None


def test_calculator_refs_cover_every_row():
    bundle = _bundle()
    assert calculator_refs(bundle["document"]) == {
        (row["source_id"], row["fragment_id"])
        for row in bundle["document"]["dataset"]["inputs"]["ift"]["rows"]
    }


def test_calculator_bundle_from_another_collection_is_rejected():
    with pytest.raises(ReportError) as info:
        _present([_bundle(collection_sha256="f" * 64)])
    assert info.value.code == "SOURCE_INVALID"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(kind="fact_batch"),
        lambda d: d.update(schema_version=2),
        lambda d: d["dataset"].update(samples=[]),
        lambda d: d["dataset"]["inputs"].pop("ift"),
        lambda d: d["dataset"]["inputs"]["ift"]["rows"][0].update(value="12.5"),
        lambda d: d["dataset"]["inputs"]["ift"]["rows"][0].pop("fragment_id"),
        lambda d: d["spec"].update(outputs=[]),
        lambda d: d["dataset"].update(sensitivity={"input_id": "ift", "points": []}),
        lambda d: d["dataset"]["inputs"]["ift"].update(
            skipped={"unit": 0, "conditions": 1, "non_numeric": 1}
        ),
        lambda d: d["dataset"]["inputs"]["ift"]["skipped"].update(scanned=6, total=5),
    ],
)
def test_malformed_bundles_are_rejected(mutate):
    bundle = _bundle()
    mutate(bundle["document"])
    with pytest.raises(ReportError) as info:
        _present([bundle])
    assert info.value.code == "SOURCE_INVALID"


def test_duplicate_calculator_ids_are_rejected():
    with pytest.raises(ReportError) as info:
        _present([_bundle(), _bundle()])
    assert info.value.code == "SOURCE_INVALID"


def test_binding_type_missing_from_ontology_is_a_mismatch():
    bundle = _bundle()
    bundle["document"]["spec"]["inputs"][0]["binding"]["observation_type"] = "viscosity"
    with pytest.raises(ReportError) as info:
        _present([bundle])
    assert info.value.code == "ONTOLOGY_MISMATCH"
    assert _present([bundle], ontology=False)[0]["inputs"][0]["id"] == "ift"


def test_binding_subject_type_disagreeing_with_ontology_is_a_mismatch():
    bundle = _bundle()
    bundle["document"]["spec"]["inputs"][0]["binding"]["subject_type"] = "component"
    with pytest.raises(ReportError) as info:
        _present([bundle])
    assert info.value.code == "ONTOLOGY_MISMATCH"
    assert _present([bundle], ontology=False)[0]["inputs"][0]["id"] == "ift"
