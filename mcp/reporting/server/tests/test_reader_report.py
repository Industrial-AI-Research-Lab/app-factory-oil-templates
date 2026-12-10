import json

import pytest
from reader_support import (
    KNOWLEDGE,
    fixture_json,
    knowledge_sources,
    news_sources,
    render_sources,
    response_sources,
)

from app.errors import ReportError


@pytest.mark.asyncio
async def test_response_reports_ontology_and_fact_graph_apart_from_queries():
    response, _ = await render_sources("knowledge", "1.3.0", knowledge_sources())

    dumped = response.model_dump(mode="json")
    requested = [
        item["expected_sha256"] for item in response_sources(knowledge_sources())
    ]

    assert [item["sha256"] for item in dumped["source_artifacts"]] == requested[:2]
    assert dumped["ontology_sha256"] == requested[2]
    assert dumped["fact_graph_sha256"] == requested[3]


@pytest.mark.asyncio
async def test_earlier_versions_keep_their_response_shape():
    response, _ = await render_sources(
        "knowledge", "1.2.0", knowledge_sources(roles=())
    )

    dumped = response.model_dump(mode="json")

    assert "ontology_sha256" not in dumped and "fact_graph_sha256" not in dumped
    assert all(set(item) == {"sha256"} for item in dumped["source_artifacts"])


@pytest.mark.asyncio
async def test_reader_without_role_artifacts_omits_their_checksums():
    response, _ = await render_sources(
        "knowledge", "1.3.0", knowledge_sources(roles=())
    )

    dumped = response.model_dump(mode="json")

    assert "ontology_sha256" not in dumped and "fact_graph_sha256" not in dumped


@pytest.mark.asyncio
async def test_knowledge_reader_json_carries_the_presentation():
    answers = fixture_json(KNOWLEDGE / "answers.json")
    _, uploads = await render_sources(
        "knowledge", "1.3.0", knowledge_sources(), envelope={"answers": answers}
    )

    report = json.loads(uploads["/report.json"])

    assert report["presentation"]["answers"][0]["question"] == answers[0]["question"]
    assert report["presentation"]["ontology"]["version"] == "1.1.0"
    assert len(report["presentation"]["fact_graph"]["edges"]) == 2


@pytest.mark.asyncio
async def test_earlier_versions_do_not_gain_a_presentation():
    _, news = await render_sources("news", "1.0.0", news_sources())
    _, knowledge = await render_sources(
        "knowledge", "1.2.0", knowledge_sources(roles=())
    )

    assert "presentation" not in json.loads(news["/report.json"])
    assert "presentation" not in json.loads(knowledge["/report.json"])


@pytest.mark.asyncio
async def test_news_reader_json_keeps_structured_evidence():
    _, uploads = await render_sources("news", "1.2.0", news_sources())

    event = json.loads(uploads["/report.json"])["presentation"]["events"][0]

    assert isinstance(event["evidence"], list)
    assert event["evidence"][0]["source_number"] == 1


@pytest.mark.asyncio
async def test_fact_graph_outside_the_ontology_blocks_the_report():
    sources = knowledge_sources()
    sources[3][1]["rows"][0]["type_id"] = "undeclared"

    with pytest.raises(ReportError) as error:
        await render_sources("knowledge", "1.3.0", sources)

    assert error.value.code == "ONTOLOGY_MISMATCH"


@pytest.mark.asyncio
async def test_answer_citing_an_unknown_fragment_fails_as_invalid_answers():
    answers = fixture_json(KNOWLEDGE / "answers.json")
    answers[0]["source_refs"] = [{"source_id": "source-z", "fragment_id": "f"}]

    with pytest.raises(ReportError) as error:
        await render_sources(
            "knowledge", "1.3.0", knowledge_sources(), envelope={"answers": answers}
        )

    assert error.value.code == "ANSWERS_INVALID"
