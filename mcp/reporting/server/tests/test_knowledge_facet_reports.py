import json

import pytest
from app.errors import ReportError
from app.rendering.knowledge_reader_view import knowledge_view
from app.rendering.source_reports import build_source_report
from pydantic import ValidationError
from reader_support import COLLECTION, ENVELOPE, knowledge_sources, render_sources

SAMPLE_FACET_ROLES = (
    "ontology",
    "fact_graph",
    "observations",
    "coverage",
    "schema_counts",
)


def _observation(facets, observation_id):
    return next(o for o in facets["observations"] if o["id"] == observation_id)


def _build(
    version, roles=SAMPLE_FACET_ROLES, ontology="ontology-1.4.json", changes=None
):
    artifacts = [
        {"role": role, "sha256": f"{index:064x}", "document": document}
        for index, (role, document) in enumerate(knowledge_sources(roles, ontology))
    ]
    for artifact in artifacts:
        if changes and artifact["role"] in changes:
            changes[artifact["role"]](artifact["document"])
    return build_source_report(ENVELOPE, "knowledge", artifacts, COLLECTION, version)


def test_1_4_0_presentation_numbers_observation_refs_and_merges_limitations():
    roles = ("fact_graph", "observations", "coverage", "schema_counts")
    presentation = _build("1.4.0", roles=roles)["presentation"]
    facets = presentation["facets"]
    assert _observation(facets, "observation:ift-50")["ref_number"] == 2
    assert facets["coverage"][0]["label"] == "a.jsonl"
    assert facets["limitations"]
    assert set(facets["limitations"]) <= set(presentation["limitations"])


def test_1_4_0_without_facet_roles_presents_facets_as_none():
    assert _build("1.4.0", roles=("ontology",))["presentation"]["facets"] is None


def test_1_3_0_presentation_has_no_facets_key():
    presentation = _build(
        "1.3.0", roles=("ontology", "fact_graph"), ontology="ontology.json"
    )
    assert "facets" not in presentation["presentation"]


def test_1_3_0_view_skips_the_graph_island_and_filters():
    presentation = _build(
        "1.3.0", roles=("ontology", "fact_graph"), ontology="ontology.json"
    )["presentation"]
    view = knowledge_view(presentation)
    assert view["graph_island"] is None and view["filters"] == {}


def test_1_4_0_view_without_facet_roles_still_builds_the_graph_island():
    presentation = _build("1.4.0", roles=("ontology", "fact_graph"))["presentation"]
    view = knowledge_view(presentation)
    assert len(view["graph_island"]["nodes"]) == 4
    assert view["graph_island"]["observations"] == {}
    assert view["filters"]["entity_types"]


def test_ontology_mismatch_passes_through_the_source_report():
    def ghost(document):
        document["rows"][0]["observation_type_id"] = "ghost"

    with pytest.raises(ReportError) as info:
        _build("1.4.0", changes={"observations": ghost})
    assert info.value.code == "ONTOLOGY_MISMATCH"


def test_facet_document_from_another_collection_is_rejected():
    def foreign(document):
        document["collection_sha256"] = "0" * 64

    with pytest.raises(ReportError) as info:
        _build("1.4.0", changes={"coverage": foreign})
    assert info.value.code == "SOURCE_INVALID"


@pytest.mark.asyncio
async def test_1_4_0_response_reports_facet_sha256s():
    sources = knowledge_sources(SAMPLE_FACET_ROLES, "ontology-1.4.json")
    response, uploads = await render_sources("knowledge", "1.4.0", sources, ("json",))
    assert set(response.facet_sha256s) == {"observations", "coverage", "schema_counts"}
    assert "facet_sha256s" in json.loads(uploads["/manifest"])


@pytest.mark.asyncio
async def test_1_4_0_response_without_facet_roles_omits_facet_sha256s():
    sources = knowledge_sources(("ontology",), "ontology-1.4.json")
    response, _ = await render_sources("knowledge", "1.4.0", sources, ("json",))
    assert "facet_sha256s" not in response.model_dump(mode="json")


@pytest.mark.asyncio
async def test_1_3_0_rejects_facet_roles():
    sources = knowledge_sources(SAMPLE_FACET_ROLES, "ontology-1.4.json")
    with pytest.raises(ValidationError, match="Facet roles require"):
        await render_sources("knowledge", "1.3.0", sources, ("json",))
