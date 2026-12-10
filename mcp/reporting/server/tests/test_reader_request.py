import pytest
from pydantic import ValidationError

from app.models import RenderReportRequest


def reader_request(template_id="news", version="1.2.0", sources=None):
    data = {
        "report_data": {
            "project_id": "p1",
            "run_id": "r1",
            "result_id": "result",
            "result_version": "1",
            "title": "Обзор",
        },
        "template_id": template_id,
        "template_version": version,
        "outputs": [
            {
                "format": "pdf",
                "filename": "report.pdf",
                "content_type": "application/pdf",
                "upload_url": "https://uploads.test/report.pdf?signature=pdf",
            }
        ],
        "manifest_upload_url": "https://uploads.test/manifest?signature=manifest",
        "source_artifacts": sources
        or [{"url": "https://uploads.test/source", "expected_sha256": "a" * 64}],
    }
    if template_id == "knowledge":
        data["expected_collection_sha256"] = "c" * 64
    return data


def artifact(index, role=None):
    item = {
        "url": f"https://uploads.test/source-{index}",
        "expected_sha256": f"{index:x}" * 64,
    }
    if role is not None:
        item["role"] = role
    return item


def test_news_reader_version_is_accepted_with_one_canonical_result():
    request = RenderReportRequest.model_validate(reader_request())

    assert request.template_version == "1.2.0"


@pytest.mark.parametrize(
    ("template_id", "version"),
    [
        ("news", "1.2.0"),
        ("news", "1.3.0"),
        ("knowledge", "1.3.0"),
        ("knowledge", "1.4.0"),
    ],
)
def test_reader_versions_reject_inline_report_data(template_id, version):
    data = reader_request(template_id, version)
    data.pop("source_artifacts")
    data.pop("expected_collection_sha256", None)

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


def test_knowledge_reader_accepts_ontology_and_fact_graph_roles():
    sources = [artifact(1), artifact(2, "ontology"), artifact(3, "fact_graph")]

    request = RenderReportRequest.model_validate(
        reader_request("knowledge", "1.3.0", sources)
    )

    assert [source.role for source in request.source_artifacts] == [
        None,
        "ontology",
        "fact_graph",
    ]


@pytest.mark.parametrize("role", ["ontology", "fact_graph"])
def test_knowledge_reader_rejects_a_repeated_role(role):
    sources = [artifact(1), artifact(2, role), artifact(3, role)]

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(
            reader_request("knowledge", "1.3.0", sources)
        )


def test_knowledge_reader_requires_a_query_result():
    sources = [artifact(2, "ontology"), artifact(3, "fact_graph")]

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(
            reader_request("knowledge", "1.3.0", sources)
        )


@pytest.mark.parametrize(
    ("template_id", "version"),
    [("knowledge", "1.2.0"), ("news", "1.2.0"), ("news", "1.0.0"), ("news", "1.3.0")],
)
def test_roles_are_rejected_outside_the_knowledge_reader(template_id, version):
    sources = [artifact(1, "ontology")]
    if template_id == "knowledge":
        sources.insert(0, artifact(2))

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(
            reader_request(template_id, version, sources)
        )


def test_unknown_role_is_rejected():
    sources = [artifact(1), artifact(2, "summary")]

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(
            reader_request("knowledge", "1.3.0", sources)
        )


def test_news_accepts_the_broad_reader_version_with_one_canonical_result():
    request = RenderReportRequest.model_validate(reader_request("news", "1.3.0"))

    assert request.template_version == "1.3.0"
