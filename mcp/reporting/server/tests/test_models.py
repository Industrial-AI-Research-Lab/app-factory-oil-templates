import pytest
from models_support import request_data, single_output_request_data
from pydantic import ValidationError

from app.models import FormatResult, OutputTarget, RenderReportRequest


def test_output_destinations_must_be_unique_without_signature_query():
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(request_data())


def test_manifest_destination_must_not_overwrite_an_output():
    data = request_data()
    data["outputs"][1]["upload_url"] = "https://uploads.test/report.html?signature=html"
    data["manifest_upload_url"] = "https://uploads.test/report?signature=manifest"

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "ready", "sha256": None},
        {"status": "ready", "size_bytes": -1},
        {
            "status": "ready",
            "error": {"code": "UPLOAD_FAILED", "stage": "upload", "message": "x"},
        },
        {"status": "failed", "error": None},
        {
            "status": "failed",
            "error": {"code": "RENDER_FAILED", "stage": "render", "message": "x"},
        },
        {
            "status": "failed",
            "size_bytes": 0,
            "sha256": None,
            "error": {"code": "UPLOAD_FAILED", "stage": "upload", "message": "x"},
        },
    ],
)
def test_format_result_rejects_impossible_status_combinations(overrides):
    data = {
        "status": "ready",
        "filename": "report.pdf",
        "content_type": "application/pdf",
        "size_bytes": 1,
        "sha256": "a" * 64,
        "error": None,
    }

    with pytest.raises(ValidationError):
        FormatResult.model_validate({**data, **overrides})


def test_zero_outputs_are_rejected():
    data = single_output_request_data()
    data["outputs"] = []

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


def test_outputs_are_capped_at_one_per_format():
    data = single_output_request_data()
    content_types = {
        "txt": "text/plain",
        "json": "application/json",
        "csv": "text/csv",
        "html": "text/html",
        "pdf": "application/pdf",
        "docx": (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xml": "application/xml",
    }
    data["outputs"] = [
        {
            "format": fmt,
            "filename": f"report.{fmt}",
            "content_type": content_type,
            "upload_url": f"https://uploads.test/{fmt}?signature=secret-{fmt}",
        }
        for fmt, content_type in content_types.items()
    ]

    accepted = RenderReportRequest.model_validate(data)

    assert len(accepted.outputs) == 8
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(
            {**data, "outputs": data["outputs"] + [data["outputs"][0]]}
        )


def test_duplicate_formats_are_rejected():
    data = single_output_request_data()
    duplicate = {
        **data["outputs"][0],
        "filename": "duplicate.pdf",
        "upload_url": "https://uploads.test/duplicate?signature=secret-duplicate",
    }
    data["outputs"].append(duplicate)

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


def test_content_type_mismatch_is_rejected():
    data = single_output_request_data()
    data["outputs"][0]["content_type"] = "text/plain"

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


def test_request_schema_declares_supported_literals():
    output_schema = OutputTarget.model_json_schema()["properties"]
    request_schema = RenderReportRequest.model_json_schema()["properties"]

    assert output_schema["format"]["enum"] == [
        "txt",
        "json",
        "csv",
        "html",
        "pdf",
        "docx",
        "xlsx",
        "xml",
    ]
    assert request_schema["template_id"]["enum"] == ["news", "knowledge", "corporate"]
    assert request_schema["template_version"]["enum"] == [
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
    ]


def test_news_broad_version_requires_source_artifacts():
    data = single_output_request_data()
    data["template_id"] = "news"
    data["template_version"] = "1.3.0"

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


@pytest.mark.parametrize(
    "filename",
    [
        "",
        "report final.pdf",
        "../report.pdf",
        "folder/report.pdf",
        "\x00.pdf",
        "a" * 161,
    ],
)
def test_unsafe_filenames_are_rejected(filename):
    data = single_output_request_data()
    assert data["outputs"][0]["filename"] == "Отчёт.pdf"
    data["outputs"][0]["filename"] = filename

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


def test_filename_accepts_cyrillic_at_length_limit():
    data = single_output_request_data()
    data["outputs"][0]["filename"] = "Я" * 160

    accepted = RenderReportRequest.model_validate(data)

    assert accepted.outputs[0].filename == "Я" * 160


@pytest.mark.parametrize("location", ["request", "output"])
def test_unknown_request_fields_are_rejected(location):
    data = single_output_request_data()
    target = data if location == "request" else data["outputs"][0]
    target["unexpected"] = "value"

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


def test_request_accepts_expected_result_checksum():
    request = RenderReportRequest.model_validate(
        {**single_output_request_data(), "expected_result_sha256": "a" * 64}
    )

    assert request.expected_result_sha256 == "a" * 64


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({}, id="omitted"),
        pytest.param({"expected_result_sha256": None}, id="explicit_none"),
    ],
)
def test_request_accepts_missing_or_none_expected_result_checksum(overrides):
    request = RenderReportRequest.model_validate(
        {**single_output_request_data(), **overrides}
    )

    assert request.expected_result_sha256 is None


@pytest.mark.parametrize(
    "checksum",
    [
        pytest.param("", id="empty"),
        pytest.param("A" * 64, id="uppercase"),
        pytest.param("a" * 63, id="wrong_length"),
        pytest.param(b"a" * 64, id="coercible_bytes"),
    ],
)
def test_request_rejects_malformed_expected_result_checksum(checksum):
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(
            {**single_output_request_data(), "expected_result_sha256": checksum}
        )
