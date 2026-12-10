import pytest
from app.config import READER_VERSIONS, TEMPLATE_VERSIONS, is_reader
from app.models import RenderReportRequest
from app.rendering.reader_render import reader_files
from app.rendering.render import template_files
from reader_support import KNOWLEDGE, fixture_json, knowledge_sources, render_sources


def test_knowledge_has_two_reader_versions_and_news_one():
    assert READER_VERSIONS == {"news": ("1.2.0",), "knowledge": ("1.3.0", "1.4.0")}
    assert TEMPLATE_VERSIONS["knowledge"] == (
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
    )
    assert is_reader("knowledge", "1.4.0") and is_reader("knowledge", "1.3.0")
    assert not is_reader("knowledge", "1.2.0") and not is_reader("news", "1.4.0")


def test_reader_files_are_separate_per_version():
    old, new = reader_files("knowledge", "1.3.0"), reader_files("knowledge", "1.4.0")
    assert set(old) == {
        "template.html.j2",
        "template.print.html.j2",
        "reader/macros.html.j2",
        "reader/print.css",
        "reader/screen.css",
        "reader/explore.js",
    }
    assert set(new) == set(old) | {
        "reader/macros14.html.j2",
        "reader/graph.js",
        "reader/calc_formula.js",
        "reader/calc.js",
    }
    assert old["template.html.j2"] == "reader/knowledge.html.j2"
    assert new["template.html.j2"] == "reader/knowledge-1.4/knowledge.html.j2"
    assert new["reader/macros.html.j2"] == "reader/macros.html.j2"
    assert new["reader/macros14.html.j2"] == "reader/knowledge-1.4/macros14.html.j2"
    assert new["reader/graph.js"] == "reader/knowledge-1.4/graph.js"
    assert template_files("knowledge", "1.4.0") == new


def test_1_4_0_request_validates_with_roles():
    data = {
        "report_data": {
            "project_id": "p",
            "run_id": "r",
            "result_id": "x",
            "result_version": "1",
            "title": "t",
        },
        "template_id": "knowledge",
        "template_version": "1.4.0",
        "outputs": [
            {
                "format": "json",
                "filename": "r.json",
                "content_type": "application/json",
                "upload_url": "https://uploads.test/r.json",
            }
        ],
        "manifest_upload_url": "https://uploads.test/m",
        "source_artifacts": [
            {"url": "https://uploads.test/q", "expected_sha256": "a" * 64},
            {
                "url": "https://uploads.test/o",
                "expected_sha256": "b" * 64,
                "role": "ontology",
            },
        ],
        "expected_collection_sha256": "c" * 64,
    }
    assert RenderReportRequest.model_validate(data).template_version == "1.4.0"


@pytest.mark.asyncio
async def test_1_4_0_renders_json_with_snapshot_of_its_own_files():
    response, _ = await render_sources(
        "knowledge",
        "1.4.0",
        knowledge_sources(),
        ("json",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
    )
    assert response.formats["json"].status == "ready"
    assert set(response.template_snapshot) == {
        "template.json",
        "template.html.j2",
        "template.print.html.j2",
        "reader/macros.html.j2",
        "reader/macros14.html.j2",
        "reader/print.css",
        "reader/screen.css",
        "reader/explore.js",
        "reader/graph.js",
        "reader/calc_formula.js",
        "reader/calc.js",
    }


def test_calculator_role_is_accepted_only_by_1_4_0_and_up_to_four_times():
    from app.models import validate_source_roles, SourceArtifact

    def artifact(role):
        return SourceArtifact(
            url="https://uploads.test/x", expected_sha256="a" * 64, role=role
        )

    plain, calc = artifact(None), artifact("calculator")
    validate_source_roles("knowledge", "1.4.0", [plain, calc, calc, calc, calc])
    with pytest.raises(ValueError, match="Calculator role requires knowledge 1.4.0"):
        validate_source_roles("knowledge", "1.3.0", [plain, calc])
    with pytest.raises(ValueError, match="at most four"):
        validate_source_roles("knowledge", "1.4.0", [plain] + [calc] * 5)
    with pytest.raises(ValueError, match="Each source role may be used once"):
        validate_source_roles(
            "knowledge", "1.4.0", [plain, artifact("ontology"), artifact("ontology")]
        )
